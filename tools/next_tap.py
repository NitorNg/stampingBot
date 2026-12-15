#!/usr/bin/env python3
"""Print the next N live Telegram NFC tap links directly from the database.

Usage:
    cd apps/api && uv run python ../../tools/next_tap.py
    cd apps/api && uv run python ../../tools/next_tap.py --uid 04D42400000001 --count 5
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[1] / "apps" / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from sqlalchemy import select

from app.config import get_settings
from app.crypto.envelope import decrypt_secret
from app.crypto.sdm import generate_mock_sdm_payload
from app.db import AsyncSessionLocal
from app.models import NfcCard


async def _run(uid: str | None, count: int) -> int:
    settings = get_settings()
    async with AsyncSessionLocal() as db:
        if uid:
            stmt = select(NfcCard).where(NfcCard.uid_hex == uid.strip().upper())
        else:
            stmt = (
                select(NfcCard)
                .where(NfcCard.status == "ACTIVE")
                .order_by(NfcCard.uid_hex.asc())
            )
        card = (await db.execute(stmt)).scalars().first()
        if card is None:
            print("No matching NFC card found in database.", file=sys.stderr)
            return 1

        meta_key = settings.sdm_meta_keys[card.meta_key_version]
        file_key = decrypt_secret(
            card.file_read_key_enc,
            card.file_read_key_nonce,
            aad=card.uid_hex,
            kek=settings.kek_keys[card.kek_version],
        )

        print(f"Card {card.uid_hex} ({card.status}) | current last_counter={card.last_counter}")
        for offset in range(1, count + 1):
            ctr = card.last_counter + offset
            payload = generate_mock_sdm_payload(
                uid_hex=card.uid_hex,
                counter=ctr,
                meta_key=meta_key,
                file_read_key=file_key,
            )
            print(
                f"  [counter={ctr}] https://t.me/{settings.telegram_bot_username}?startapp={payload.start_param}"
            )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate next live Telegram NFC tap links from DB.")
    parser.add_argument("--uid", default=None, help="Specific card UID (defaults to first ACTIVE card)")
    parser.add_argument("--count", type=int, default=3, help="Number of sequential tap links to generate")
    args = parser.parse_args()
    return asyncio.run(_run(args.uid, args.count))


if __name__ == "__main__":
    raise SystemExit(main())
