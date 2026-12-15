from __future__ import annotations

import os
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_platform_admin, serialize_card, serialize_shop_detail
from app.config import Settings, get_settings
from app.crypto.envelope import encrypt_secret
from app.db import get_db
from app.errors import ApiError
from app.models import NfcCard, Shop, ShopAdmin, User
from app.schemas import (
    CardListResponse,
    MerchantShopListResponse,
    PlatformShopCreateRequest,
    ShopResponse,
    ThemeSchema,
)

router = APIRouter(prefix="/platform", tags=["platform"])


@router.post("/shops", response_model=ShopResponse, status_code=status.HTTP_201_CREATED)
async def create_shop(
    body: PlatformShopCreateRequest,
    _admin: User = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ShopResponse:
    existing = (
        await session.execute(select(Shop.id).where(Shop.slug == body.slug))
    ).scalar_one_or_none()
    if existing is not None:
        raise ApiError(400, "SLUG_ALREADY_EXISTS", f"Shop slug '{body.slug}' is already taken")

    shop_id = uuid.uuid4()
    raw_totp_secret = os.urandom(20)
    kek_version = settings.active_kek_version
    kek = settings.kek_keys[kek_version]
    totp_enc, totp_nonce = encrypt_secret(raw_totp_secret, aad=str(shop_id), kek=kek)

    shop = Shop(
        id=shop_id,
        slug=body.slug,
        name=body.name,
        theme_json=ThemeSchema().to_theme_dict(),
        quests_json=[],
        stamps_required=body.stamps_required,
        reward_title=body.reward_title,
        totp_secret_enc=totp_enc,
        totp_secret_nonce=totp_nonce,
        totp_kek_version=kek_version,
        is_active=True,
    )
    session.add(shop)
    await session.flush()

    # Ensure owner user row exists before linking shop_admins
    await session.execute(
        pg_insert(User)
        .values(telegram_id=body.owner_telegram_id)
        .on_conflict_do_nothing(index_elements=[User.telegram_id])
    )
    session.add(
        ShopAdmin(
            shop_id=shop.id,
            telegram_id=body.owner_telegram_id,
            role="owner",
        )
    )
    await session.commit()
    await session.refresh(shop)
    return ShopResponse(shop=serialize_shop_detail(shop))


@router.get("/shops", response_model=MerchantShopListResponse)
async def list_all_shops(
    _admin: User = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> MerchantShopListResponse:
    shops = (await session.execute(select(Shop).order_by(Shop.created_at.desc()))).scalars().all()
    return MerchantShopListResponse(shops=[serialize_shop_detail(s) for s in shops])


@router.get("/cards", response_model=CardListResponse)
async def list_platform_cards(
    card_status: Literal["UNASSIGNED", "ACTIVE", "REVOKED"] | None = Query(
        default=None, alias="status"
    ),
    _admin: User = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> CardListResponse:
    stmt = select(NfcCard).order_by(NfcCard.created_at.desc())
    if card_status is not None:
        stmt = stmt.where(NfcCard.status == card_status)
    cards = (await session.execute(stmt)).scalars().all()
    return CardListResponse(cards=[serialize_card(c) for c in cards])
