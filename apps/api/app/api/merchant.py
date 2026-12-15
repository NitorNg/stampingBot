from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    build_auth_response,
    get_current_user,
    require_shop_admin,
    serialize_card,
    serialize_shop_detail,
)
from app.config import Settings, get_settings
from app.db import get_db
from app.errors import ApiError
from app.models import (
    BaristaKioskToken,
    LoyaltyBalance,
    MerchantMagicLink,
    NfcCard,
    Redemption,
    Shop,
    ShopAdmin,
    StampEvent,
    User,
)
from app.schemas import (
    AnalyticsResponse,
    AuthResponse,
    CardBindRequest,
    CardListResponse,
    CardSingleResponse,
    KioskTokenCreatedResponse,
    KioskTokenCreateRequest,
    KioskTokenListResponse,
    KioskTokenOut,
    KioskTokenRevokedResponse,
    MagicLinkExchangeRequest,
    MerchantShopListResponse,
    MerchantShopPatchRequest,
    RecentStampEventOut,
    ShopResponse,
)
from app.services.bot import hash_opaque_token
from app.services.cards import bind_card_to_shop, revoke_card, unassign_card_from_shop

router = APIRouter(tags=["merchant"])


@router.post("/auth/magic-link/exchange", response_model=AuthResponse)
async def exchange_magic_link(
    body: MagicLinkExchangeRequest,
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthResponse:
    now = datetime.now(UTC)
    token_hash = hash_opaque_token(body.token.strip())
    link = (
        await session.execute(
            select(MerchantMagicLink)
            .where(MerchantMagicLink.token_hash == token_hash)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if link is None or link.used_at is not None or link.expires_at <= now:
        raise ApiError(401, "MAGIC_LINK_EXPIRED", "Magic login link is invalid, expired, or used")

    link.used_at = now
    user = (
        await session.execute(select(User).where(User.telegram_id == link.telegram_id))
    ).scalar_one_or_none()
    if user is None:
        raise ApiError(401, "MAGIC_LINK_EXPIRED", "User associated with magic link no longer exists")

    await session.commit()
    return await build_auth_response(session, user, settings)


@router.get("/merchant/shops", response_model=MerchantShopListResponse)
async def list_merchant_shops(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> MerchantShopListResponse:
    if user.is_platform_admin:
        shops = (await session.execute(select(Shop).order_by(Shop.created_at.desc()))).scalars().all()
    else:
        stmt = (
            select(Shop)
            .join(ShopAdmin, ShopAdmin.shop_id == Shop.id)
            .where(ShopAdmin.telegram_id == user.telegram_id)
            .order_by(Shop.created_at.desc())
        )
        shops = (await session.execute(stmt)).scalars().all()
    return MerchantShopListResponse(shops=[serialize_shop_detail(s) for s in shops])


@router.patch("/merchant/shops/{shop_id}", response_model=ShopResponse)
async def patch_merchant_shop(
    shop_id: uuid.UUID,
    body: MerchantShopPatchRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ShopResponse:
    shop = await require_shop_admin(shop_id, user, session)
    if body.name is not None:
        shop.name = body.name
    if body.theme_json is not None:
        shop.theme_json = body.theme_json.to_theme_dict()
    if body.quests_json is not None:
        shop.quests_json = [q.model_dump() for q in body.quests_json]
    if body.stamps_required is not None:
        shop.stamps_required = body.stamps_required
    if body.reward_title is not None:
        shop.reward_title = body.reward_title
    if body.burst_max_stamps is not None:
        shop.burst_max_stamps = body.burst_max_stamps
    if body.burst_window_seconds is not None:
        shop.burst_window_seconds = body.burst_window_seconds
    if body.cooldown_seconds is not None:
        shop.cooldown_seconds = body.cooldown_seconds
    shop.updated_at = datetime.now(UTC)

    await session.commit()
    await session.refresh(shop)
    return ShopResponse(shop=serialize_shop_detail(shop))


@router.get("/merchant/shops/{shop_id}/analytics", response_model=AnalyticsResponse)
async def get_shop_analytics(
    shop_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> AnalyticsResponse:
    await require_shop_admin(shop_id, user, session)
    now = datetime.now(UTC)
    start_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    since_7d = now - timedelta(days=7)
    since_30d = now - timedelta(days=30)

    valid_outcomes = ("STAMPED", "REWARD_EARNED")

    taps_today = (
        await session.execute(
            select(func.count(StampEvent.id)).where(
                StampEvent.shop_id == shop_id,
                StampEvent.outcome.in_(valid_outcomes),
                StampEvent.created_at >= start_today,
            )
        )
    ).scalar_one()

    taps_7d = (
        await session.execute(
            select(func.count(StampEvent.id)).where(
                StampEvent.shop_id == shop_id,
                StampEvent.outcome.in_(valid_outcomes),
                StampEvent.created_at >= since_7d,
            )
        )
    ).scalar_one()

    taps_30d = (
        await session.execute(
            select(func.count(StampEvent.id)).where(
                StampEvent.shop_id == shop_id,
                StampEvent.outcome.in_(valid_outcomes),
                StampEvent.created_at >= since_30d,
            )
        )
    ).scalar_one()

    unique_customers = (
        await session.execute(
            select(func.count(LoyaltyBalance.id)).where(LoyaltyBalance.shop_id == shop_id)
        )
    ).scalar_one()

    redemptions_30d = (
        await session.execute(
            select(func.count(Redemption.id)).where(
                Redemption.shop_id == shop_id,
                Redemption.created_at >= since_30d,
            )
        )
    ).scalar_one()

    recent_events = (
        await session.execute(
            select(StampEvent)
            .where(StampEvent.shop_id == shop_id)
            .order_by(StampEvent.created_at.desc())
            .limit(20)
        )
    ).scalars().all()

    return AnalyticsResponse(
        taps_today=int(taps_today),
        taps_7d=int(taps_7d),
        taps_30d=int(taps_30d),
        unique_customers=int(unique_customers),
        redemptions_30d=int(redemptions_30d),
        recent_events=[
            RecentStampEventOut(
                id=e.id,
                telegram_id=e.telegram_id,
                source=e.source,
                outcome=e.outcome,
                stamps_delta=e.stamps_delta,
                triggered_reward=e.triggered_reward,
                created_at=e.created_at,
            )
            for e in recent_events
        ],
    )


@router.get("/merchant/shops/{shop_id}/cards", response_model=CardListResponse)
async def list_shop_cards(
    shop_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> CardListResponse:
    await require_shop_admin(shop_id, user, session)
    cards = (
        await session.execute(
            select(NfcCard)
            .where(NfcCard.shop_id == shop_id)
            .order_by(NfcCard.created_at.desc())
        )
    ).scalars().all()
    return CardListResponse(cards=[serialize_card(c) for c in cards])


@router.post("/merchant/shops/{shop_id}/cards/bind", response_model=CardSingleResponse)
async def bind_shop_card(
    shop_id: uuid.UUID,
    body: CardBindRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> CardSingleResponse:
    await require_shop_admin(shop_id, user, session)
    card = await bind_card_to_shop(
        session,
        shop_id=shop_id,
        uid_hex=body.uid_hex,
        actor_telegram_id=user.telegram_id,
    )
    await session.commit()
    return CardSingleResponse(card=serialize_card(card))


@router.post(
    "/merchant/shops/{shop_id}/cards/{uid_hex}/unassign", response_model=CardSingleResponse
)
async def unassign_shop_card(
    shop_id: uuid.UUID,
    uid_hex: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> CardSingleResponse:
    await require_shop_admin(shop_id, user, session)
    card = await unassign_card_from_shop(session, shop_id=shop_id, uid_hex=uid_hex)
    await session.commit()
    return CardSingleResponse(card=serialize_card(card))


@router.post("/merchant/shops/{shop_id}/cards/{uid_hex}/revoke", response_model=CardSingleResponse)
async def revoke_shop_card(
    shop_id: uuid.UUID,
    uid_hex: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> CardSingleResponse:
    await require_shop_admin(shop_id, user, session)
    card = await revoke_card(session, shop_id=shop_id, uid_hex=uid_hex)
    await session.commit()
    return CardSingleResponse(card=serialize_card(card))


@router.get("/merchant/shops/{shop_id}/kiosk-tokens", response_model=KioskTokenListResponse)
async def list_kiosk_tokens(
    shop_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> KioskTokenListResponse:
    await require_shop_admin(shop_id, user, session)
    rows = (
        await session.execute(
            select(BaristaKioskToken)
            .where(BaristaKioskToken.shop_id == shop_id)
            .order_by(BaristaKioskToken.created_at.desc())
        )
    ).scalars().all()
    return KioskTokenListResponse(
        tokens=[
            KioskTokenOut(
                id=t.id,
                label=t.label,
                last_used_at=t.last_used_at,
                revoked_at=t.revoked_at,
                created_at=t.created_at,
            )
            for t in rows
        ]
    )


@router.post(
    "/merchant/shops/{shop_id}/kiosk-tokens",
    response_model=KioskTokenCreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_kiosk_token(
    shop_id: uuid.UUID,
    body: KioskTokenCreateRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> KioskTokenCreatedResponse:
    await require_shop_admin(shop_id, user, session)
    raw_token = secrets.token_urlsafe(32)
    token_row = BaristaKioskToken(
        shop_id=shop_id,
        label=body.label,
        token_hash=hash_opaque_token(raw_token),
        created_by=user.telegram_id,
    )
    session.add(token_row)
    await session.commit()
    await session.refresh(token_row)

    base = settings.app_base_url.rstrip("/")
    return KioskTokenCreatedResponse(
        id=token_row.id,
        label=token_row.label,
        raw_token=raw_token,
        kiosk_url=f"{base}/barista?kiosk={raw_token}",
    )


@router.delete(
    "/merchant/shops/{shop_id}/kiosk-tokens/{token_id}",
    response_model=KioskTokenRevokedResponse,
)
async def revoke_kiosk_token(
    shop_id: uuid.UUID,
    token_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> KioskTokenRevokedResponse:
    await require_shop_admin(shop_id, user, session)
    token_row = (
        await session.execute(
            select(BaristaKioskToken).where(
                BaristaKioskToken.id == token_id,
                BaristaKioskToken.shop_id == shop_id,
            )
        )
    ).scalar_one_or_none()
    if token_row is None:
        raise ApiError(404, "KIOSK_TOKEN_NOT_FOUND", "Kiosk token not found")
    token_row.revoked_at = datetime.now(UTC)
    await session.commit()
    return KioskTokenRevokedResponse(revoked=True)
