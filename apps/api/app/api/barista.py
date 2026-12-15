from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import KioskContext, get_kiosk_context
from app.config import Settings, get_settings
from app.crypto.envelope import EnvelopeDecryptionError, decrypt_secret
from app.crypto.totp import build_kiosk_qr_steps
from app.db import get_db
from app.errors import ApiError
from app.models import Redemption
from app.schemas import (
    KioskQrStepOut,
    KioskRecentRedemptionOut,
    KioskShopOut,
    KioskStateResponse,
)

router = APIRouter(prefix="/barista", tags=["barista"])
RECENT_REDEMPTION_WINDOW_MINUTES = 5


@router.get("/kiosk-state", response_model=KioskStateResponse)
async def get_barista_kiosk_state(
    ctx: KioskContext = Depends(get_kiosk_context),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> KioskStateResponse:
    """Return 3-step server-computed TOTP QR payloads (T, T+1, T+2) + recent 5-min redemptions.

    HARD INVARIANT: Raw totp_secret is NEVER returned to any client.
    """
    shop = ctx.shop
    kek = settings.kek_keys.get(shop.totp_kek_version)
    if kek is None:
        raise ApiError(500, "KEK_NOT_FOUND", "Missing KEK version for shop TOTP secret")
    try:
        totp_secret = decrypt_secret(
            shop.totp_secret_enc,
            shop.totp_secret_nonce,
            aad=str(shop.id),
            kek=kek,
        )
    except EnvelopeDecryptionError as exc:
        raise ApiError(500, "KEY_DECRYPTION_FAILED", "Unable to decrypt TOTP secret") from exc

    now = datetime.now(UTC)
    steps = build_kiosk_qr_steps(
        totp_secret,
        shop.slug,
        settings.telegram_bot_username,
        now=int(now.timestamp()),
    )

    cutoff = now - timedelta(minutes=RECENT_REDEMPTION_WINDOW_MINUTES)
    recent_rows = (
        await session.execute(
            select(Redemption)
            .where(Redemption.shop_id == shop.id, Redemption.created_at >= cutoff)
            .order_by(Redemption.created_at.desc())
            .limit(20)
        )
    ).scalars().all()

    return KioskStateResponse(
        shop=KioskShopOut(
            id=shop.id,
            slug=shop.slug,
            name=shop.name,
            theme_json=shop.theme_json or {},
        ),
        server_time=now,
        qr_steps=[
            KioskQrStepOut(
                valid_from=s.valid_from,
                valid_until=s.valid_until,
                startapp_url=s.startapp_url,
            )
            for s in steps
        ],
        recent_redemptions=[
            KioskRecentRedemptionOut(
                id=r.id,
                verification_code=r.verification_code.strip(),
                reward_title=r.reward_title,
                created_at=r.created_at,
                expires_at=r.expires_at,
            )
            for r in recent_rows
        ],
    )
