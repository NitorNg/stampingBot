from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    build_auth_response,
    get_current_user,
    serialize_balance,
    serialize_redemption,
    serialize_shop_summary,
)
from app.config import Settings, get_settings
from app.crypto.telegram import mint_session_jwt, verify_telegram_init_data
from app.db import get_db
from app.errors import ApiError
from app.models import LoyaltyBalance, Shop, User
from app.schemas import (
    AuthResponse,
    BindableShopOut,
    BindContextOut,
    QuestClaimResponse,
    QuestStartResponse,
    QuestStatusOut,
    RedeemResponse,
    ShopCardResponse,
    TapRequest,
    TapResponse,
    TelegramAuthRequest,
    WalletCardItemOut,
    WalletResponse,
    WriteAccessRequest,
    WriteAccessResponse,
)
from app.services.bot import send_stamp_receipt_background
from app.services.ledger import (
    TapResult,
    get_active_redemption,
    preview_nfc_tap,
    preview_totp_tap,
    process_nfc_tap,
    process_totp_tap,
    redeem_reward,
    upsert_user,
)
from app.services.quests import claim_quest, list_quests_with_status, start_quest

router = APIRouter(tags=["customer"])


@router.post("/auth/telegram", response_model=AuthResponse)
async def auth_telegram(
    body: TelegramAuthRequest,
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthResponse:
    verified = verify_telegram_init_data(
        body.init_data,
        settings.telegram_bot_token,
        max_age_seconds=settings.init_data_max_age_seconds,
    )
    user = await upsert_user(session, verified.user, settings.platform_admin_ids)
    await session.commit()
    return await build_auth_response(session, user, settings)


def _build_tap_response(
    result: TapResult,
    session_token: str,
    *,
    bot_write_access: bool,
) -> TapResponse:
    bind_context: BindContextOut | None = None
    if result.status == "CARD_UNASSIGNED":
        bind_context = BindContextOut(
            can_bind=result.can_bind,
            uid_hex=result.uid_hex if result.can_bind else None,
            shops=[
                BindableShopOut(id=s.id, name=s.name, slug=s.slug)
                for s in (result.bindable_shops or [])
            ],
        )

    return TapResponse(
        status=result.status,  # type: ignore[arg-type]
        session_token=session_token,
        retry_after_seconds=result.retry_after_seconds,
        shop=serialize_shop_summary(result.shop) if result.shop is not None else None,
        card=serialize_balance(result.balance) if result.balance is not None else None,
        active_redemption=(
            serialize_redemption(result.active_redemption, result.shop.name)
            if result.shop is not None
            else None
        ),
        bind_context=bind_context,
        bot_write_access=bot_write_access,
    )


@router.post("/tap/preview", response_model=TapResponse)
async def post_tap_preview(
    body: TapRequest,
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TapResponse:
    verified = verify_telegram_init_data(
        body.init_data,
        settings.telegram_bot_token,
        max_age_seconds=settings.init_data_max_age_seconds,
    )
    start_param = (verified.start_param or "").strip()
    if not start_param:
        raise ApiError(400, "INVALID_START_PARAM", "Missing start_param in verified initData")

    if start_param.startswith("qr_"):
        remainder = start_param[3:]
        parts = remainder.rsplit("_", 1)
        if len(parts) != 2 or not parts[0] or not parts[1]:
            raise ApiError(400, "INVALID_START_PARAM", "Malformed QR start_param")
        shop_slug, totp_code = parts[0], parts[1]
        result = await preview_totp_tap(
            session,
            shop_slug=shop_slug,
            totp_code=totp_code,
            tg_user=verified.user,
            kek_keys=settings.kek_keys,
            platform_admin_ids=settings.platform_admin_ids,
        )
    else:
        if "_" not in start_param:
            raise ApiError(400, "INVALID_START_PARAM", "Unrecognized start_param format")
        result = await preview_nfc_tap(
            session,
            start_param=start_param,
            tg_user=verified.user,
            meta_keys=settings.sdm_meta_keys,
            kek_keys=settings.kek_keys,
            platform_admin_ids=settings.platform_admin_ids,
        )

    db_user = (
        await session.execute(select(User).where(User.telegram_id == verified.user.telegram_id))
    ).scalar_one()
    await session.commit()

    session_token = mint_session_jwt(
        db_user.telegram_id,
        settings.jwt_secret,
        ttl_seconds=settings.jwt_ttl_seconds,
    )

    return _build_tap_response(
        result,
        session_token,
        bot_write_access=db_user.bot_write_access,
    )


@router.post("/tap", response_model=TapResponse)
async def post_tap(
    body: TapRequest,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TapResponse:
    verified = verify_telegram_init_data(
        body.init_data,
        settings.telegram_bot_token,
        max_age_seconds=settings.init_data_max_age_seconds,
    )
    start_param = (verified.start_param or "").strip()
    if not start_param:
        raise ApiError(400, "INVALID_START_PARAM", "Missing start_param in verified initData")

    if start_param.startswith("qr_"):
        remainder = start_param[3:]
        parts = remainder.rsplit("_", 1)
        if len(parts) != 2 or not parts[0] or not parts[1]:
            raise ApiError(400, "INVALID_START_PARAM", "Malformed QR start_param")
        shop_slug, totp_code = parts[0], parts[1]
        result = await process_totp_tap(
            session,
            shop_slug=shop_slug,
            totp_code=totp_code,
            tg_user=verified.user,
            kek_keys=settings.kek_keys,
            platform_admin_ids=settings.platform_admin_ids,
        )
    else:
        if "_" not in start_param:
            raise ApiError(400, "INVALID_START_PARAM", "Unrecognized start_param format")
        result = await process_nfc_tap(
            session,
            start_param=start_param,
            tg_user=verified.user,
            meta_keys=settings.sdm_meta_keys,
            kek_keys=settings.kek_keys,
            platform_admin_ids=settings.platform_admin_ids,
        )

    db_user = (
        await session.execute(select(User).where(User.telegram_id == verified.user.telegram_id))
    ).scalar_one()
    await session.commit()

    session_token = mint_session_jwt(
        db_user.telegram_id,
        settings.jwt_secret,
        ttl_seconds=settings.jwt_ttl_seconds,
    )

    # Dispatch best-effort Telegram Bot stamped card image asynchronously AFTER DB commit
    if (
        result.status in ("STAMPED", "REWARD_EARNED")
        and result.shop is not None
        and result.balance is not None
    ):
        background_tasks.add_task(
            send_stamp_receipt_background,
            bot_token=settings.telegram_bot_token,
            telegram_id=db_user.telegram_id,
            shop_name=result.shop.name,
            status=result.status,
            stamps=result.balance.stamps,
            stamps_required=result.shop.stamps_required,
            rewards_available=result.balance.rewards_available,
            reward_title=result.shop.reward_title,
            theme_json=result.shop.theme_json,
            total_stamps_earned=result.balance.total_stamps_earned,
            stamps_delta=1,
            app_base_url=settings.app_base_url,
        )

    return _build_tap_response(
        result,
        session_token,
        bot_write_access=db_user.bot_write_access,
    )


@router.get("/wallet", response_model=WalletResponse)
async def get_wallet(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> WalletResponse:
    now = datetime.now(UTC)
    stmt = (
        select(LoyaltyBalance, Shop)
        .join(Shop, Shop.id == LoyaltyBalance.shop_id)
        .where(
            LoyaltyBalance.telegram_id == user.telegram_id,
            Shop.is_active.is_(True),
        )
        .order_by(LoyaltyBalance.updated_at.desc())
    )
    rows = (await session.execute(stmt)).all()
    items: list[WalletCardItemOut] = []
    for balance, shop in rows:
        active_redemption = await get_active_redemption(session, shop.id, user.telegram_id, now)
        items.append(
            WalletCardItemOut(
                shop=serialize_shop_summary(shop),
                card=serialize_balance(balance),
                active_redemption=serialize_redemption(active_redemption, shop.name),
            )
        )
    return WalletResponse(cards=items)


@router.get("/shops/{slug}/card", response_model=ShopCardResponse)
async def get_shop_card(
    slug: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ShopCardResponse:
    now = datetime.now(UTC)
    shop = (await session.execute(select(Shop).where(Shop.slug == slug))).scalar_one_or_none()
    if shop is None:
        raise ApiError(404, "SHOP_NOT_FOUND", f"Unknown shop slug: {slug}")
    if not shop.is_active:
        raise ApiError(400, "SHOP_INACTIVE", "This shop is currently inactive")

    balance = (
        await session.execute(
            select(LoyaltyBalance).where(
                LoyaltyBalance.shop_id == shop.id,
                LoyaltyBalance.telegram_id == user.telegram_id,
            )
        )
    ).scalar_one_or_none()
    active_redemption = await get_active_redemption(session, shop.id, user.telegram_id, now)
    quests = await list_quests_with_status(session, shop, balance, user.telegram_id)

    return ShopCardResponse(
        shop=serialize_shop_summary(shop),
        card=serialize_balance(balance),
        active_redemption=serialize_redemption(active_redemption, shop.name),
        quests=[QuestStatusOut(**q) for q in quests],
    )


@router.post("/users/me/write-access", response_model=WriteAccessResponse)
async def set_write_access(
    body: WriteAccessRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> WriteAccessResponse:
    user.bot_write_access = body.granted
    user.updated_at = datetime.now(UTC)
    await session.commit()
    return WriteAccessResponse(bot_write_access=user.bot_write_access)


@router.post("/shops/{slug}/quests/{quest_id}/start", response_model=QuestStartResponse)
async def post_quest_start(
    slug: str,
    quest_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> QuestStartResponse:
    quest, started_at = await start_quest(
        session,
        shop_slug=slug,
        quest_id=quest_id,
        telegram_id=user.telegram_id,
    )
    await session.commit()
    return QuestStartResponse(
        quest_id=quest_id,
        started_at=started_at,
        delay_seconds=int(quest.get("delay_seconds", 25)),
    )


@router.post("/shops/{slug}/quests/{quest_id}/claim", response_model=QuestClaimResponse)
async def post_quest_claim(
    slug: str,
    quest_id: str,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> QuestClaimResponse:
    outcome, balance, shop, reward_stamps = await claim_quest(
        session,
        shop_slug=slug,
        quest_id=quest_id,
        telegram_id=user.telegram_id,
    )
    await session.commit()

    background_tasks.add_task(
        send_stamp_receipt_background,
        bot_token=settings.telegram_bot_token,
        telegram_id=user.telegram_id,
        shop_name=shop.name,
        status=outcome,
        stamps=balance.stamps,
        stamps_required=shop.stamps_required,
        rewards_available=balance.rewards_available,
        reward_title=shop.reward_title,
        theme_json=shop.theme_json,
        total_stamps_earned=balance.total_stamps_earned,
        stamps_delta=reward_stamps,
        app_base_url=settings.app_base_url,
    )

    return QuestClaimResponse(
        status=outcome,  # type: ignore[arg-type]
        card=serialize_balance(balance),
    )


@router.post("/shops/{slug}/redeem", response_model=RedeemResponse)
async def post_redeem(
    slug: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> RedeemResponse:
    redemption, balance, shop = await redeem_reward(
        session,
        shop_slug=slug,
        telegram_id=user.telegram_id,
    )
    await session.commit()
    serialized_redemption = serialize_redemption(redemption, shop.name)
    assert serialized_redemption is not None
    return RedeemResponse(
        redemption=serialized_redemption,
        card=serialize_balance(balance),
    )
