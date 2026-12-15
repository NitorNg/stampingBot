from __future__ import annotations

import json
import os
from pathlib import Path

import typer


def _load_dotenv_defaults() -> None:
    repo_root = Path(__file__).resolve().parents[3]
    for env_path in (repo_root / "apps" / "api" / ".env", repo_root / ".env"):
        if not env_path.is_file():
            continue
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            os.environ.setdefault(key, val)


_load_dotenv_defaults()

from provisioner.apdu import (
    MockNtag424CardTransport,
    Ntag424ProvisionerClient,
    PyscardTransport,
)
from provisioner.db import insert_unassigned_card
from provisioner.keys import (
    derive_app_master_key_0,
    encrypt_file_read_key_at_rest,
    generate_random_file_read_key_2,
)
from provisioner.ndef import build_ndef_file_02

app = typer.Typer(add_completion=False, help="NTAG 424 DNA batch provisioner for ACS ACR1252U.")


def _resolve_meta_key(meta_key_hex: str | None, meta_key_version: str) -> bytes:
    if meta_key_hex:
        return bytes.fromhex(meta_key_hex)
    raw_json = os.getenv("SDM_META_KEYS_JSON", '{"v1":"00112233445566778899AABBCCDDEEFF"}')
    mapping: dict[str, str] = json.loads(raw_json)
    if meta_key_version not in mapping:
        raise typer.BadParameter(f"Version '{meta_key_version}' not found in SDM_META_KEYS_JSON")
    return bytes.fromhex(mapping[meta_key_version])


def _resolve_kek(kek_hex: str | None, kek_version: int) -> bytes:
    if kek_hex:
        return bytes.fromhex(kek_hex)
    raw_json = os.getenv(
        "KEK_KEYS_JSON",
        '{"1":"0123456789ABCDEF0123456789ABCDEF0123456789ABCDEF0123456789ABCDEF"}',
    )
    mapping: dict[str, str] = json.loads(raw_json)
    if str(kek_version) not in mapping:
        raise typer.BadParameter(f"KEK version '{kek_version}' not found in KEK_KEYS_JSON")
    return bytes.fromhex(mapping[str(kek_version)])


def _resolve_master_key(master_key_hex: str | None, dry_run: bool) -> bytes:
    raw = master_key_hex or os.getenv("PROVISIONER_MASTER_KEY")
    if raw:
        return bytes.fromhex(raw)
    if dry_run:
        return bytes.fromhex("AABBCCDDEEFF00112233445566778899")
    raise typer.BadParameter(
        "PROVISIONER_MASTER_KEY is required for hardware provisioning (never share with apps/api)."
    )


@app.command()
def provision(
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Simulate blank NTAG 424 DNA cards in memory without ACR1252U hardware.",
    ),
    count: int = typer.Option(1, "--count", min=1, help="Number of cards to provision in batch."),
    bot_username: str = typer.Option(
        os.getenv("TELEGRAM_BOT_USERNAME", "CafeStampBot"),
        "--bot-username",
        help="Telegram bot username without @.",
    ),
    batch_label: str | None = typer.Option(
        None, "--batch-label", help="Optional inventory batch label stored in nfc_cards."
    ),
    write_db: bool = typer.Option(
        False,
        "--write-db",
        help="Insert provisioned cards into DIRECT_DATABASE_URL (always enabled in hardware mode).",
    ),
    reader_index: int = typer.Option(0, "--reader-index", help="PC/SC reader index for ACR1252U."),
    meta_key_hex: str | None = typer.Option(None, "--meta-key", help="32-hex Key 1 override."),
    meta_key_version: str = typer.Option(
        os.getenv("ACTIVE_SDM_META_KEY_VERSION", "v1"), "--meta-key-version"
    ),
    kek_hex: str | None = typer.Option(None, "--kek", help="64-hex AES-256-GCM KEK override."),
    kek_version: int = typer.Option(
        int(os.getenv("ACTIVE_KEK_VERSION", "1")), "--kek-version"
    ),
    master_key_hex: str | None = typer.Option(
        None, "--master-key", help="32-hex PROVISIONER_MASTER_KEY override (offline Key 0 KDF)."
    ),
) -> None:
    layout = build_ndef_file_02(bot_username)
    meta_key = _resolve_meta_key(meta_key_hex, meta_key_version)
    kek = _resolve_kek(kek_hex, kek_version)
    master_key = _resolve_master_key(master_key_hex, dry_run)
    should_write_db = (not dry_run) or write_db
    direct_db_url = os.getenv(
        "DIRECT_DATABASE_URL",
        "postgresql://stampingbot:stampingbot_dev_password@localhost:5432/stampingbot",
    )

    typer.echo(
        f"Provisioning {count} card(s) | bot=@{layout.bot_username} | "
        f"NDEF={len(layout.ndef_bytes)}B | PICCDataOffset={layout.picc_data_offset} | "
        f"SDMMACOffset={layout.sdm_mac_offset} | mode={'DRY-RUN' if dry_run else 'HARDWARE'}"
    )

    for idx in range(1, count + 1):
        if dry_run:
            mock_uid = bytes.fromhex(f"04D424000000{idx:02X}")
            transport: MockNtag424CardTransport | PyscardTransport = MockNtag424CardTransport(
                mock_uid
            )
        else:
            typer.echo(f"\n[{idx}/{count}] Place blank NTAG 424 DNA card on ACR1252U and press Enter...")
            input()
            transport = PyscardTransport(reader_index=reader_index)

        client = Ntag424ProvisionerClient(transport)
        file_key_2 = generate_random_file_read_key_2()
        result = client.provision_blank_card(
            layout=layout,
            provisioner_master_key=master_key,
            meta_read_key_1=meta_key,
            file_read_key_2=file_key_2,
            derive_key_0_fn=derive_app_master_key_0,
        )

        key_enc, key_nonce = encrypt_file_read_key_at_rest(
            result.file_read_key_2, result.uid_hex, kek
        )

        db_status = "skipped (dry-run)"
        if should_write_db:
            inserted = insert_unassigned_card(
                direct_db_url,
                uid_hex=result.uid_hex,
                meta_key_version=meta_key_version,
                file_read_key_enc=key_enc,
                file_read_key_nonce=key_nonce,
                kek_version=kek_version,
                batch_label=batch_label,
            )
            db_status = "inserted UNASSIGNED" if inserted else "already existed"

        line = f"[{idx}/{count}] UID={result.uid_hex} | DB={db_status}"
        if isinstance(transport, MockNtag424CardTransport):
            tap_url = transport.simulate_tap(counter=1)
            line += f" | simulated_tap_1={tap_url}"
        typer.echo(line)


if __name__ == "__main__":
    app()
