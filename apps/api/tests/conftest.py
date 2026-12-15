from __future__ import annotations

import os
import uuid
from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.config import get_settings
from app.crypto.envelope import encrypt_secret
from app.db import create_engine_for_url
from app.models import ALL_TABLE_NAMES, NfcCard, Shop

TEST_META_KEY_HEX = "00112233445566778899AABBCCDDEEFF"
TEST_FILE_KEY_HEX = "FFEEDDCCBBAA99887766554433221100"
TEST_KEK_HEX = "0123456789ABCDEF0123456789ABCDEF0123456789ABCDEF0123456789ABCDEF"
TEST_META_KEYS = {"v1": bytes.fromhex(TEST_META_KEY_HEX)}
TEST_KEK_KEYS = {1: bytes.fromhex(TEST_KEK_HEX)}


@pytest_asyncio.fixture
async def db_engine() -> AsyncGenerator[AsyncEngine, None]:
    settings = get_settings()
    engine = create_engine_for_url(settings.database_url)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def session_factory(
    db_engine: AsyncEngine,
) -> AsyncGenerator[async_sessionmaker[AsyncSession], None]:
    factory = async_sessionmaker(
        bind=db_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    # Clean all 12 tables before each DB test
    table_list = ", ".join(ALL_TABLE_NAMES)
    async with factory() as session:
        await session.execute(text(f"TRUNCATE TABLE {table_list} RESTART IDENTITY CASCADE"))
        await session.commit()
    yield factory


@pytest_asyncio.fixture
async def db_session(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncGenerator[AsyncSession, None]:
    async with session_factory() as session:
        yield session


async def seed_shop_and_card(
    session: AsyncSession,
    *,
    slug: str = "roast-lab",
    name: str = "Roast Lab",
    uid_hex: str = "04123456789ABC",
    file_key: bytes | None = None,
    totp_secret: bytes | None = None,
    stamps_required: int = 10,
    burst_max_stamps: int = 4,
    burst_window_seconds: int = 60,
    cooldown_seconds: int = 7200,
    card_status: str = "ACTIVE",
) -> tuple[Shop, NfcCard, bytes, bytes]:
    raw_file_key = file_key or bytes.fromhex(TEST_FILE_KEY_HEX)
    raw_totp_secret = totp_secret or os.urandom(20)
    shop_id = uuid.uuid4()
    totp_enc, totp_nonce = encrypt_secret(
        raw_totp_secret, aad=str(shop_id), kek=TEST_KEK_KEYS[1]
    )

    shop = Shop(
        id=shop_id,
        slug=slug,
        name=name,
        stamps_required=stamps_required,
        reward_title="Free Latte",
        burst_max_stamps=burst_max_stamps,
        burst_window_seconds=burst_window_seconds,
        cooldown_seconds=cooldown_seconds,
        totp_secret_enc=totp_enc,
        totp_secret_nonce=totp_nonce,
        totp_kek_version=1,
        is_active=True,
    )
    session.add(shop)
    await session.flush()

    key_enc, key_nonce = encrypt_secret(
        raw_file_key, aad=uid_hex.upper(), kek=TEST_KEK_KEYS[1]
    )
    card = NfcCard(
        uid_hex=uid_hex.upper(),
        shop_id=shop.id if card_status == "ACTIVE" else None,
        status=card_status,
        meta_key_version="v1",
        file_read_key_enc=key_enc,
        file_read_key_nonce=key_nonce,
        kek_version=1,
        last_counter=0,
    )
    session.add(card)
    await session.commit()
    return shop, card, raw_file_key, raw_totp_secret


@pytest.fixture
def test_bot_token() -> str:
    return "123456789:TEST_BOT_TOKEN_FOR_PYTEST"
