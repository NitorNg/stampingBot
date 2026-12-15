from __future__ import annotations

import subprocess
import sys
import urllib.parse
from pathlib import Path

import pytest

from provisioner.apdu import (
    FACTORY_AES_KEY,
    ApduError,
    MockNtag424CardTransport,
    Ntag424ProvisionerClient,
)
from provisioner.keys import (
    derive_app_master_key_0,
    encrypt_file_read_key_at_rest,
    generate_random_file_read_key_2,
)
from provisioner.ndef import build_change_file_settings_payload, build_ndef_file_02

# Import apps/api crypto directly to prove byte-for-byte cross-compatibility
REPO_ROOT = Path(__file__).resolve().parents[3]
API_DIR = REPO_ROOT / "apps" / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.crypto.envelope import decrypt_secret
from app.crypto.sdm import decrypt_picc_data, parse_nfc_start_param, verify_sdmmac


def test_an10922_key0_diversification_is_deterministic_and_unique_per_uid() -> None:
    master = bytes.fromhex("AABBCCDDEEFF00112233445566778899")
    uid1 = bytes.fromhex("04123456789ABC")
    uid2 = bytes.fromhex("04DE5F1EACC040")

    k0_a = derive_app_master_key_0(master, uid1)
    k0_b = derive_app_master_key_0(master, uid1)
    k0_other = derive_app_master_key_0(master, uid2)

    assert len(k0_a) == 16
    assert k0_a == k0_b
    assert k0_a != k0_other
    assert k0_a != FACTORY_AES_KEY

    with pytest.raises(ValueError):
        derive_app_master_key_0(b"short", uid1)


@pytest.mark.parametrize(
    ("bot_username", "expected_nlen", "expected_len", "expected_picc", "expected_mac"),
    [
        ("CafeStampBot", 81, 83, 34, 67),
        ("stampbot", 77, 79, 30, 63),
        ("a_longer_cafe_loyalty_bot", 94, 96, 47, 80),
    ],
)
def test_ndef_file_02_exact_offsets_across_bot_usernames(
    bot_username: str,
    expected_nlen: int,
    expected_len: int,
    expected_picc: int,
    expected_mac: int,
) -> None:
    layout = build_ndef_file_02(bot_username)
    assert layout.nlen == expected_nlen
    assert len(layout.ndef_bytes) == expected_len
    assert layout.picc_data_offset == expected_picc
    assert layout.sdm_mac_input_offset == expected_mac
    assert layout.sdm_mac_offset == expected_mac
    assert layout.ndef_bytes[:2] == expected_nlen.to_bytes(2, "big")
    assert layout.ndef_bytes[2:7] == bytes([0xD1, 0x01, layout.plen, 0x55, 0x04])


def test_change_file_settings_payload_encoding() -> None:
    layout = build_ndef_file_02("CafeStampBot")
    payload = build_change_file_settings_payload(layout)
    assert len(payload) == 15
    # FileOption=0x40, AccessRights=00 E0, SDMOptions=0xC1, SDMAccessRights=FF 12
    assert payload[:6] == bytes.fromhex("4000E0C1FF12")
    # PICCDataOffset=34 (0x220000 LE), SDMMACInputOffset=SDMMACOffset=67 (0x430000 LE)
    assert payload[6:9] == bytes.fromhex("220000")
    assert payload[9:12] == bytes.fromhex("430000")
    assert payload[12:15] == bytes.fromhex("430000")


def test_full_dry_run_provision_pipeline_decodes_cleanly_in_api_verifier() -> None:
    master_key = bytes.fromhex("AABBCCDDEEFF00112233445566778899")
    meta_key_1 = bytes.fromhex("00112233445566778899AABBCCDDEEFF")
    kek = bytes.fromhex("0123456789ABCDEF0123456789ABCDEF0123456789ABCDEF0123456789ABCDEF")
    file_key_2 = generate_random_file_read_key_2()
    uid = bytes.fromhex("04D42411223344")

    layout = build_ndef_file_02("CafeStampBot")
    mock_card = MockNtag424CardTransport(uid)
    client = Ntag424ProvisionerClient(mock_card)

    res = client.provision_blank_card(
        layout=layout,
        provisioner_master_key=master_key,
        meta_read_key_1=meta_key_1,
        file_read_key_2=file_key_2,
        derive_key_0_fn=derive_app_master_key_0,
    )

    assert res.uid_hex == "04D42411223344"
    assert mock_card.keys[1] == meta_key_1
    assert mock_card.keys[2] == file_key_2
    assert mock_card.keys[0] == derive_app_master_key_0(master_key, uid)

    # Factory Key 0 MUST no longer authenticate the locked card; derived Key 0 MUST succeed
    recheck = Ntag424ProvisionerClient(mock_card)
    recheck.select_application()
    with pytest.raises(ApduError):
        recheck.auth_ev2_first(key_no=0, key=FACTORY_AES_KEY)
    recheck.auth_ev2_first(key_no=0, key=res.app_master_key_0)

    # Envelope-encrypted Key 2 MUST decrypt identically via apps/api/app/crypto/envelope.py
    enc_k2, nonce_k2 = encrypt_file_read_key_at_rest(res.file_read_key_2, res.uid_hex, kek)
    decrypted_k2 = decrypt_secret(enc_k2, nonce_k2, aad=res.uid_hex, kek=kek)
    assert decrypted_k2 == file_key_2

    # Simulated phone taps MUST decode & verify cleanly through apps/api/app/crypto/sdm.py
    for ctr in (1, 42, 999):
        tap_url = mock_card.simulate_tap(counter=ctr)
        assert tap_url.startswith("https://t.me/CafeStampBot?startapp=")
        start_param = urllib.parse.parse_qs(urllib.parse.urlparse(tap_url).query)["startapp"][0]
        enc_picc, provided_cmac = parse_nfc_start_param(start_param)
        picc = decrypt_picc_data(enc_picc, meta_key_1)
        assert picc.uid_hex == "04D42411223344"
        assert picc.counter == ctr
        assert verify_sdmmac(decrypted_k2, picc.uid, picc.ctr_lsb, provided_cmac) is True


def test_cli_dry_run_batch_3_cards() -> None:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "provisioner",
            "--dry-run",
            "--count",
            "3",
            "--bot-username",
            "CafeStampBot",
        ],
        cwd=str(REPO_ROOT / "tools" / "provisioner"),
        check=True,
        capture_output=True,
        text=True,
    )
    assert "PICCDataOffset=34" in proc.stdout
    assert "SDMMACOffset=67" in proc.stdout
    assert "04D42400000001" in proc.stdout
    assert "04D42400000002" in proc.stdout
    assert "04D42400000003" in proc.stdout
    assert proc.stdout.count("https://t.me/CafeStampBot?startapp=") == 3
