#!/usr/bin/env python3
"""Deterministic NTAG 424 DNA mock NFC tap generator (zero hardware required).

Usage:
    cd apps/api && uv run python ../../tools/mock_tap.py --uid 04123456789ABC --counter 1
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[1] / "apps" / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.config import get_settings
from app.crypto.sdm import generate_mock_sdm_payload
from app.crypto.telegram import sign_telegram_init_data


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate real AES-128-CBC PICCData + truncated SDMMAC mock NFC tap payloads."
    )
    parser.add_argument(
        "--uid",
        required=True,
        help="7-byte card UID as 14 hex chars (e.g. 04123456789ABC)",
    )
    parser.add_argument(
        "--counter",
        required=True,
        type=int,
        help="24-bit unsigned SDM read counter (0..16777215)",
    )
    parser.add_argument(
        "--meta-key",
        default=None,
        help="16-byte SDMMetaReadKey (Key 1) as 32 hex chars (defaults to active key from env)",
    )
    parser.add_argument(
        "--file-key",
        default="FFEEDDCCBBAA99887766554433221100",
        help="16-byte per-card SDMFileReadKey (Key 2) as 32 hex chars",
    )
    parser.add_argument(
        "--padding",
        default="0102030405",
        help="5-byte deterministic PICCData random padding as 10 hex chars",
    )
    parser.add_argument(
        "--bot-username",
        default=None,
        help="Telegram bot username without @ (defaults to TELEGRAM_BOT_USERNAME)",
    )
    parser.add_argument(
        "--bot-token",
        default=None,
        help="Telegram bot token for signing optional dev initData",
    )
    parser.add_argument(
        "--telegram-id",
        type=int,
        default=None,
        help="If provided, also emit a signed Telegram WebApp initData string for this user ID",
    )
    parser.add_argument(
        "--username",
        default="devcustomer",
        help="Username embedded in optional signed initData",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Output machine-readable JSON",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = get_settings()

    if args.meta_key is not None:
        meta_key = bytes.fromhex(args.meta_key)
    else:
        # Use latest configured version in SDM_META_KEYS_JSON
        meta_key = list(settings.sdm_meta_keys.values())[-1]

    file_key = bytes.fromhex(args.file_key)
    padding = bytes.fromhex(args.padding)
    bot_username = args.bot_username or settings.telegram_bot_username

    payload = generate_mock_sdm_payload(
        uid_hex=args.uid,
        counter=args.counter,
        meta_key=meta_key,
        file_read_key=file_key,
        padding=padding,
    )
    tme_url = f"https://t.me/{bot_username}?startapp={payload.start_param}"

    init_data: str | None = None
    if args.telegram_id is not None:
        bot_token = args.bot_token or settings.telegram_bot_token
        init_data = sign_telegram_init_data(
            bot_token=bot_token,
            telegram_id=args.telegram_id,
            start_param=payload.start_param,
            username=args.username,
        )

    result = {
        "uid_hex": payload.uid_hex,
        "counter": payload.counter,
        "enc_picc": payload.enc_picc_hex,
        "sdmmac": payload.cmac_hex,
        "start_param": payload.start_param,
        "tme_url": tme_url,
    }
    if init_data is not None:
        result["init_data"] = init_data

    if args.as_json:
        print(json.dumps(result, indent=2))
    else:
        for k, v in result.items():
            print(f"{k}: {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
