from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import Depends, Header
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.crypto.telegram import mint_session_jwt, verify_session_jwt
from app.db import get_db
from app.errors import ApiError
from app.models import BaristaKioskToken, LoyaltyBalance, NfcCard, Redemption, Shop, ShopAdmin, User
from app.schemas import (
    ActiveRedemptionOut,
    AuthResponse,
    CardBalanceOut,
    NfcCardOut,
    ShopDetailOut,
    ShopSummaryOut,
    UserProfileOut,
)
from app.services.bot import hash_opaque_token


@dataclass(slots=True)
class KioskContext:
    token: BaristaKioskToken
    shop: Shop


async def get_current_user(
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise ApiError(401, "INVALID_SESSION_TOKEN", "Missing Bearer session token")
    raw_jwt = authorization.split(" ", 1)[1].strip()
    telegram_id = verify_session_jwt(raw_jwt, settings.jwt_secret)

    user = (
        await session.execute(select(User).where(User.telegram_id == telegram_id))
    ).scalar_one_or_none()
    if user is None:
        raise ApiError(401, "INVALID_SESSION_TOKEN", "Session user not found")
    return user


async def require_platform_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_platform_admin:
        raise ApiError(403, "FORBIDDEN_ROLE", "Platform admin privileges required")
    return user


async def require_shop_admin(
    shop_id: uuid.UUID,
    user: User,
    session: AsyncSession,
) -> Shop:
    shop = (await session.execute(select(Shop).where(Shop.id == shop_id))).scalar_one_or_none()
    if shop is None:
        raise ApiError(404, "SHOP_NOT_FOUND", "Shop not found")

    if user.is_platform_admin:
        return shop

    admin_row = (
        await session.execute(
            select(ShopAdmin).where(
                ShopAdmin.shop_id == shop_id,
                ShopAdmin.telegram_id == user.telegram_id,
            )
        )
    ).scalar_one_or_none()
    if admin_row is None:
        raise ApiError(403, "FORBIDDEN_ROLE", "Merchant admin privileges required for this shop")
    return shop


async def get_kiosk_context(
    x_kiosk_token: str | None = Header(default=None, alias="X-Kiosk-Token"),
    session: AsyncSession = Depends(get_db),
) -> KioskContext:
    if not x_kiosk_token:
        raise ApiError(401, "INVALID_KIOSK_TOKEN", "Missing X-Kiosk-Token header")

    token_hash = hash_opaque_token(x_kiosk_token.strip())
    kiosk_token = (
        await session.execute(
            select(BaristaKioskToken).where(
                BaristaKioskToken.token_hash == token_hash,
                BaristaKioskToken.revoked_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if kiosk_token is None:
        raise ApiError(401, "INVALID_KIOSK_TOKEN", "Invalid or revoked kiosk token")

    shop = (
        await session.execute(select(Shop).where(Shop.id == kiosk_token.shop_id))
    ).scalar_one_or_none()
    if shop is None or not shop.is_active:
        raise ApiError(400, "SHOP_INACTIVE", "Shop is inactive or unavailable")

    kiosk_token.last_used_at = datetime.now(UTC)
    await session.commit()
    return KioskContext(token=kiosk_token, shop=shop)


async def build_auth_response(
    session: AsyncSession,
    user: User,
    settings: Settings,
) -> AuthResponse:
    admin_shop_ids = list(
        (
            await session.execute(
                select(ShopAdmin.shop_id).where(ShopAdmin.telegram_id == user.telegram_id)
            )
        ).scalars()
    )
    token = mint_session_jwt(
        user.telegram_id,
        settings.jwt_secret,
        ttl_seconds=settings.jwt_ttl_seconds,
    )
    return AuthResponse(
        session_token=token,
        expires_in=settings.jwt_ttl_seconds,
        user=UserProfileOut(
            telegram_id=user.telegram_id,
            username=user.username,
            first_name=user.first_name,
            bot_write_access=user.bot_write_access,
            is_platform_admin=user.is_platform_admin,
            admin_shop_ids=admin_shop_ids,
        ),
    )


def serialize_shop_summary(shop: Shop) -> ShopSummaryOut:
    return ShopSummaryOut(
        id=shop.id,
        slug=shop.slug,
        name=shop.name,
        theme_json=shop.theme_json or {},
        stamps_required=shop.stamps_required,
        reward_title=shop.reward_title,
    )


def serialize_shop_detail(shop: Shop) -> ShopDetailOut:
    return ShopDetailOut(
        id=shop.id,
        slug=shop.slug,
        name=shop.name,
        theme_json=shop.theme_json or {},
        quests_json=shop.quests_json or [],
        stamps_required=shop.stamps_required,
        reward_title=shop.reward_title,
        burst_max_stamps=shop.burst_max_stamps,
        burst_window_seconds=shop.burst_window_seconds,
        cooldown_seconds=shop.cooldown_seconds,
        is_active=shop.is_active,
        created_at=shop.created_at,
    )


def serialize_balance(balance: LoyaltyBalance | None) -> CardBalanceOut:
    if balance is None:
        return CardBalanceOut(
            stamps=0,
            rewards_available=0,
            total_stamps_earned=0,
            verified_visits_count=0,
        )
    return CardBalanceOut(
        stamps=balance.stamps,
        rewards_available=balance.rewards_available,
        total_stamps_earned=balance.total_stamps_earned,
        verified_visits_count=balance.verified_visits_count,
    )


def serialize_redemption(redemption: Redemption | None, shop_name: str) -> ActiveRedemptionOut | None:
    if redemption is None:
        return None
    return ActiveRedemptionOut(
        id=redemption.id,
        shop_name=shop_name,
        reward_title=redemption.reward_title,
        verification_code=redemption.verification_code.strip(),
        created_at=redemption.created_at,
        expires_at=redemption.expires_at,
    )


def serialize_card(card: NfcCard) -> NfcCardOut:
    return NfcCardOut(
        uid_hex=card.uid_hex.strip(),
        shop_id=card.shop_id,
        status=card.status,
        last_counter=card.last_counter,
        last_claimed_at=card.last_claimed_at,
        batch_label=card.batch_label,
        created_at=card.created_at,
    )
