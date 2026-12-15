from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models import MerchantMagicLink, ShopAdmin, User
from app.services.card_renderer import render_stamp_card_png

logger = logging.getLogger(__name__)
MAGIC_LINK_TTL_SECONDS = 300

# Commands shown in Telegram's "/" suggestion menu (/admin intentionally omitted)
PUBLIC_BOT_COMMANDS: list[dict[str, str]] = [
    {"command": "start", "description": "Start and view wallet info"},
    {"command": "id", "description": "Show your Telegram ID"},
    {"command": "merchant", "description": "Get a 1-time Merchant Admin login link"},
]


def hash_opaque_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


async def sync_telegram_bot_commands(
    bot_token: str,
    *,
    client: httpx.AsyncClient | None = None,
) -> int:
    """Register public slash commands in Telegram's '/' menu (excludes /admin)."""
    url = f"https://api.telegram.org/bot{bot_token}/setMyCommands"
    payload = {"commands": PUBLIC_BOT_COMMANDS}
    try:
        if client is not None:
            resp = await client.post(url, json=payload, timeout=5.0)
        else:
            async with httpx.AsyncClient(timeout=5.0) as owned_client:
                resp = await owned_client.post(url, json=payload)
        if resp.status_code >= 400:
            logger.warning("Telegram setMyCommands failed status=%s", resp.status_code)
        return resp.status_code
    except httpx.HTTPError as exc:
        logger.warning("Telegram setMyCommands transport error: %s", exc)
        return 0


async def send_telegram_message(
    bot_token: str,
    chat_id: int,
    text: str,
    *,
    client: httpx.AsyncClient | None = None,
) -> int:
    """Send a Telegram Bot API message, swallowing 403 Forbidden & transport errors.

    Returns HTTP status code (or 0 on transport failure).
    """
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {"chat_id": chat_id, "text": text}
    try:
        if client is not None:
            resp = await client.post(url, json=payload, timeout=5.0)
        else:
            async with httpx.AsyncClient(timeout=5.0) as owned_client:
                resp = await owned_client.post(url, json=payload)
        if resp.status_code == 403:
            logger.info("Telegram sendMessage 403 Forbidden for chat_id=%s (swallowed)", chat_id)
        elif resp.status_code >= 400:
            logger.warning(
                "Telegram sendMessage failed status=%s chat_id=%s", resp.status_code, chat_id
            )
        return resp.status_code
    except httpx.HTTPError as exc:
        logger.warning("Telegram sendMessage transport error for chat_id=%s: %s", chat_id, exc)
        return 0


async def send_telegram_photo(
    bot_token: str,
    chat_id: int,
    photo_bytes: bytes,
    caption: str,
    *,
    reply_markup: dict[str, Any] | None = None,
    filename: str = "stamp-card.png",
    client: httpx.AsyncClient | None = None,
) -> int:
    """Send a Telegram Bot API photo, swallowing 403 Forbidden & transport errors.

    Returns HTTP status code (or 0 on transport failure).
    """
    url = f"https://api.telegram.org/bot{bot_token}/sendPhoto"
    data: dict[str, str] = {"chat_id": str(chat_id), "caption": caption}
    if reply_markup is not None:
        data["reply_markup"] = json.dumps(reply_markup)
    files = {"photo": (filename, photo_bytes, "image/png")}

    try:
        if client is not None:
            resp = await client.post(url, data=data, files=files, timeout=10.0)
        else:
            async with httpx.AsyncClient(timeout=10.0) as owned_client:
                resp = await owned_client.post(url, data=data, files=files)
        if resp.status_code == 403:
            logger.info("Telegram sendPhoto 403 Forbidden for chat_id=%s (swallowed)", chat_id)
        elif resp.status_code >= 400:
            logger.warning(
                "Telegram sendPhoto failed status=%s chat_id=%s", resp.status_code, chat_id
            )
        return resp.status_code
    except httpx.HTTPError as exc:
        logger.warning("Telegram sendPhoto transport error for chat_id=%s: %s", chat_id, exc)
        return 0


async def send_stamp_receipt_background(
    *,
    bot_token: str,
    telegram_id: int,
    shop_name: str,
    status: str,
    stamps: int,
    stamps_required: int,
    rewards_available: int,
    reward_title: str,
    theme_json: dict[str, Any] | None = None,
    total_stamps_earned: int = 0,
    stamps_delta: int = 1,
    app_base_url: str = "",
) -> None:
    """Post-commit background task rendering and sending the stamped card PNG to Telegram."""
    delta = max(1, stamps_delta)
    if status == "REWARD_EARNED":
        caption = (
            f"{shop_name}: You unlocked a {reward_title}! "
            f"Rewards ready: {rewards_available}."
        )
    else:
        stamp_word = "stamp" if delta == 1 else "stamps"
        caption = (
            f"{shop_name}: +{delta} {stamp_word}! "
            f"Progress: {stamps}/{stamps_required}."
        )

    reply_markup: dict[str, Any] | None = None
    clean_base = app_base_url.strip().rstrip("/")
    if clean_base.startswith("https://"):
        reply_markup = {
            "inline_keyboard": [
                [{"text": "Open Loyalty Wallet", "web_app": {"url": clean_base}}]
            ]
        }

    try:
        photo_bytes = await asyncio.to_thread(
            render_stamp_card_png,
            shop_name=shop_name,
            reward_title=reward_title,
            theme_json=theme_json,
            stamps=stamps,
            stamps_required=stamps_required,
            rewards_available=rewards_available,
            total_stamps_earned=total_stamps_earned,
            status=status,
            stamps_delta=delta,
        )
    except (OSError, ValueError, RuntimeError) as exc:  # pragma: no cover - defensive fallback
        logger.warning("Failed to render stamp card PNG, falling back to text: %s", exc)
        await send_telegram_message(bot_token, telegram_id, caption)
        return

    await send_telegram_photo(
        bot_token,
        telegram_id,
        photo_bytes,
        caption,
        reply_markup=reply_markup,
    )


async def handle_telegram_webhook_update(
    session: AsyncSession,
    update: dict[str, Any],
    settings: Settings,
    *,
    now: datetime | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> str | None:
    """Process Telegram webhook /start, /id, /merchant, and /admin commands. Returns reply text if sent."""
    message = update.get("message")
    if not isinstance(message, dict):
        return None
    text_body = (message.get("text") or "").strip()
    from_user = message.get("from")
    if not isinstance(from_user, dict) or "id" not in from_user:
        return None

    telegram_id = int(from_user["id"])
    ts_now = now or datetime.now(UTC)
    command = text_body.split()[0].split("@")[0].lower() if text_body else ""
    is_bootstrap_admin = telegram_id in settings.platform_admin_ids

    # Upsert user and mark bot_write_access=True since user initiated bot chat
    stmt = (
        pg_insert(User)
        .values(
            telegram_id=telegram_id,
            username=from_user.get("username"),
            first_name=from_user.get("first_name"),
            last_name=from_user.get("last_name"),
            bot_write_access=True,
            is_platform_admin=is_bootstrap_admin,
        )
        .on_conflict_do_update(
            index_elements=[User.telegram_id],
            set_={
                "username": from_user.get("username"),
                "first_name": from_user.get("first_name"),
                "last_name": from_user.get("last_name"),
                "bot_write_access": True,
                "is_platform_admin": User.is_platform_admin | is_bootstrap_admin,
                "updated_at": ts_now,
            },
        )
        .returning(User)
    )
    user = (await session.execute(stmt)).scalar_one()

    if command == "/start":
        reply = (
            "Welcome! Tap any participating cafe's NFC loyalty card to collect stamps "
            "and open your wallet."
        )
        await session.commit()
        await send_telegram_message(
            settings.telegram_bot_token, telegram_id, reply, client=http_client
        )
        return reply

    if command == "/id":
        reply = f"Your Telegram ID: {telegram_id}"
        await session.commit()
        await send_telegram_message(
            settings.telegram_bot_token, telegram_id, reply, client=http_client
        )
        return reply

    if command == "/merchant":
        admin_shop = (
            await session.execute(
                select(ShopAdmin.shop_id).where(ShopAdmin.telegram_id == telegram_id).limit(1)
            )
        ).scalar_one_or_none()
        if not user.is_platform_admin and admin_shop is None:
            reply = "This Telegram account is not assigned to any shop admin role."
            await session.commit()
            await send_telegram_message(
                settings.telegram_bot_token, telegram_id, reply, client=http_client
            )
            return reply

        raw_token = secrets.token_urlsafe(32)
        session.add(
            MerchantMagicLink(
                telegram_id=telegram_id,
                token_hash=hash_opaque_token(raw_token),
                expires_at=ts_now + timedelta(seconds=MAGIC_LINK_TTL_SECONDS),
            )
        )
        await session.commit()

        base = settings.app_base_url.rstrip("/")
        login_url = f"{base}/admin?magic={raw_token}"
        reply = f"Your 1-time Merchant Admin login link (valid 5 minutes):\n{login_url}"
        await send_telegram_message(
            settings.telegram_bot_token, telegram_id, reply, client=http_client
        )
        return reply

    if command == "/admin":
        if not user.is_platform_admin:
            reply = "This command is restricted to platform administrators."
            await session.commit()
            await send_telegram_message(
                settings.telegram_bot_token, telegram_id, reply, client=http_client
            )
            return reply

        raw_token = secrets.token_urlsafe(32)
        session.add(
            MerchantMagicLink(
                telegram_id=telegram_id,
                token_hash=hash_opaque_token(raw_token),
                expires_at=ts_now + timedelta(seconds=MAGIC_LINK_TTL_SECONDS),
            )
        )
        await session.commit()

        base = settings.app_base_url.rstrip("/")
        login_url = f"{base}/platform?magic={raw_token}"
        reply = f"Your 1-time Platform Admin login link (valid 5 minutes):\n{login_url}"
        await send_telegram_message(
            settings.telegram_bot_token, telegram_id, reply, client=http_client
        )
        return reply

    return None
