from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from pydantic import ValidationError

from app.card_designs import CARD_DESIGN_LIST
from app.schemas import TapResponse, ThemeSchema
from app.services.bot import (
    PUBLIC_BOT_COMMANDS,
    send_stamp_receipt_background,
    send_telegram_photo,
    sync_telegram_bot_commands,
)


def test_theme_schema_only_accepts_ready_made_presets() -> None:
    for preset in CARD_DESIGN_LIST:
        schema = ThemeSchema(design_id=preset.id)
        dumped = schema.to_theme_dict()
        assert dumped["design_id"] == preset.id
        assert dumped["accent_color"] == preset.accent_color
        assert dumped["card_color"] == preset.card_color
        assert dumped["stamp_icon"] == preset.stamp_icon
        assert dumped["logo_url"] is None

    with pytest.raises(ValidationError):
        ThemeSchema(design_id="invalid_custom_theme")  # type: ignore[arg-type]


def test_tap_response_supports_ready_to_claim_and_write_access() -> None:
    resp = TapResponse(
        status="READY_TO_CLAIM",
        session_token="jwt.token.here",
        bot_write_access=False,
    )
    assert resp.status == "READY_TO_CLAIM"
    assert resp.bot_write_access is False


@pytest.mark.asyncio
async def test_send_telegram_photo_multipart_and_error_swallowing() -> None:
    mock_http = AsyncMock(spec=httpx.AsyncClient)
    mock_http.post.return_value = httpx.Response(200, json={"ok": True})

    markup = {"inline_keyboard": [[{"text": "Open", "web_app": {"url": "https://app.example.com"}}]]}
    status_ok = await send_telegram_photo(
        "123:TOKEN",
        999001,
        b"\x89PNG\r\n\x1a\nDATA",
        "Test Cafe: +1 stamp!",
        reply_markup=markup,
        client=mock_http,
    )
    assert status_ok == 200
    call_args = mock_http.post.call_args
    assert call_args.args[0] == "https://api.telegram.org/bot123:TOKEN/sendPhoto"
    assert call_args.kwargs["data"]["chat_id"] == "999001"
    assert call_args.kwargs["data"]["caption"] == "Test Cafe: +1 stamp!"
    assert json.loads(call_args.kwargs["data"]["reply_markup"]) == markup
    filename, raw_bytes, content_type = call_args.kwargs["files"]["photo"]
    assert filename == "stamp-card.png"
    assert raw_bytes == b"\x89PNG\r\n\x1a\nDATA"
    assert content_type == "image/png"

    # 403 Forbidden is swallowed cleanly
    mock_http.post.return_value = httpx.Response(403, json={"ok": False})
    status_403 = await send_telegram_photo(
        "123:TOKEN", 999001, b"\x89PNG\r\n\x1a\n", "hi", client=mock_http
    )
    assert status_403 == 403

    # Transport error returns 0 cleanly
    mock_http.post.side_effect = httpx.ConnectError("network down")
    status_err = await send_telegram_photo(
        "123:TOKEN", 999001, b"\x89PNG\r\n\x1a\n", "hi", client=mock_http
    )
    assert status_err == 0


@pytest.mark.asyncio
async def test_send_stamp_receipt_background_renders_and_sends_photo() -> None:
    captured: list[dict[str, object]] = []

    async def _fake_send_photo(
        bot_token: str,
        chat_id: int,
        photo_bytes: bytes,
        caption: str,
        *,
        reply_markup: dict[str, object] | None = None,
        filename: str = "stamp-card.png",
        client: object = None,
    ) -> int:
        captured.append(
            {
                "bot_token": bot_token,
                "chat_id": chat_id,
                "photo_bytes": photo_bytes,
                "caption": caption,
                "reply_markup": reply_markup,
            }
        )
        return 200

    with patch("app.services.bot.send_telegram_photo", side_effect=_fake_send_photo):
        await send_stamp_receipt_background(
            bot_token="123:TOKEN",
            telegram_id=4242,
            shop_name="Matcha House",
            status="STAMPED",
            stamps=4,
            stamps_required=10,
            rewards_available=0,
            reward_title="Free Matcha",
            theme_json={"design_id": "matcha_house"},
            total_stamps_earned=14,
            stamps_delta=1,
            app_base_url="https://app.example.com/",
        )
        await send_stamp_receipt_background(
            bot_token="123:TOKEN",
            telegram_id=4242,
            shop_name="Matcha House",
            status="REWARD_EARNED",
            stamps=0,
            stamps_required=10,
            rewards_available=1,
            reward_title="Free Matcha",
            theme_json={"design_id": "matcha_house"},
            total_stamps_earned=20,
            stamps_delta=1,
            app_base_url="http://localhost:5173",
        )

    assert len(captured) == 2
    first, second = captured
    assert bytes(first["photo_bytes"]).startswith(b"\x89PNG\r\n\x1a\n")  # type: ignore[arg-type]
    assert first["caption"] == "Matcha House: +1 stamp! Progress: 4/10."
    assert first["reply_markup"] == {
        "inline_keyboard": [
            [{"text": "Open Loyalty Wallet", "web_app": {"url": "https://app.example.com"}}]
        ]
    }
    assert bytes(second["photo_bytes"]).startswith(b"\x89PNG\r\n\x1a\n")  # type: ignore[arg-type]
    assert "Free Matcha" in str(second["caption"])
    # Non-HTTPS localhost URL omits web_app reply_markup so Telegram accepts sendPhoto
    assert second["reply_markup"] is None


@pytest.mark.asyncio
async def test_public_bot_commands_include_merchant_and_hide_admin() -> None:
    names = [c["command"] for c in PUBLIC_BOT_COMMANDS]
    assert "merchant" in names
    assert "admin" not in names

    mock_http = AsyncMock(spec=httpx.AsyncClient)
    mock_http.post.return_value = httpx.Response(200, json={"ok": True, "result": True})
    code = await sync_telegram_bot_commands("123:TOKEN", client=mock_http)
    assert code == 200
    call_args = mock_http.post.call_args
    assert call_args.args[0] == "https://api.telegram.org/bot123:TOKEN/setMyCommands"
    assert call_args.kwargs["json"] == {"commands": PUBLIC_BOT_COMMANDS}
