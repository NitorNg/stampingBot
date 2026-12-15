from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db import get_db
from app.errors import ApiError
from app.services.bot import handle_telegram_webhook_update

router = APIRouter(prefix="/telegram", tags=["webhook"])


@router.post("/webhook")
async def telegram_webhook(
    update: dict[str, Any],
    x_telegram_secret: str | None = Header(
        default=None, alias="X-Telegram-Bot-Api-Secret-Token"
    ),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, bool]:
    if not x_telegram_secret or not hmac.compare_digest(
        x_telegram_secret, settings.telegram_webhook_secret
    ):
        raise ApiError(401, "INVALID_WEBHOOK_SECRET", "Invalid Telegram webhook secret")

    await handle_telegram_webhook_update(session, update, settings)
    return {"ok": True}
