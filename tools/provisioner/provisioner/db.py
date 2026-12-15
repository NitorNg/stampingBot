from __future__ import annotations

import psycopg


def normalize_psycopg_url(direct_database_url: str) -> str:
    """Convert SQLAlchemy 'postgresql+psycopg://' URL to plain libpq 'postgresql://'."""
    if direct_database_url.startswith("postgresql+psycopg://"):
        return "postgresql://" + direct_database_url[len("postgresql+psycopg://") :]
    return direct_database_url


def insert_unassigned_card(
    direct_database_url: str,
    *,
    uid_hex: str,
    meta_key_version: str,
    file_read_key_enc: bytes,
    file_read_key_nonce: bytes,
    kek_version: int,
    batch_label: str | None = None,
) -> bool:
    """Insert a newly provisioned card into nfc_cards as UNASSIGNED inventory.

    Returns True if inserted, False if uid_hex already existed.
    """
    conninfo = normalize_psycopg_url(direct_database_url)
    with psycopg.connect(conninfo) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO nfc_cards (
                    uid_hex,
                    shop_id,
                    status,
                    meta_key_version,
                    file_read_key_enc,
                    file_read_key_nonce,
                    kek_version,
                    last_counter,
                    batch_label
                )
                VALUES (%s, NULL, 'UNASSIGNED', %s, %s, %s, %s, 0, %s)
                ON CONFLICT (uid_hex) DO NOTHING
                RETURNING uid_hex
                """,
                (
                    uid_hex.strip().upper(),
                    meta_key_version,
                    file_read_key_enc,
                    file_read_key_nonce,
                    kek_version,
                    batch_label,
                ),
            )
            inserted = cur.fetchone() is not None
        conn.commit()
    return inserted
