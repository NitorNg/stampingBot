from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.crypto.envelope import decrypt_secret
from app.crypto.sdm import generate_mock_sdm_payload
from app.crypto.telegram import sign_telegram_init_data
from app.db import get_db
from app.errors import ApiError
from app.models import NfcCard
from app.schemas import DevMockTapRequest, DevMockTapResponse

router = APIRouter(prefix="/dev", tags=["dev"])


@router.post("/mock-tap", response_model=DevMockTapResponse)
async def dev_mock_tap(
    body: DevMockTapRequest,
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> DevMockTapResponse:
    """Development-only helper to generate valid NFC tap links & initData without hardware."""
    uid_hex = body.uid_hex.strip().upper()
    card = (
        await session.execute(select(NfcCard).where(NfcCard.uid_hex == uid_hex))
    ).scalar_one_or_none()
    if card is None:
        raise ApiError(404, "CARD_NOT_FOUND", f"Card {uid_hex} not found")

    meta_key = settings.sdm_meta_keys[card.meta_key_version]
    file_key = decrypt_secret(
        card.file_read_key_enc,
        card.file_read_key_nonce,
        aad=uid_hex,
        kek=settings.kek_keys[card.kek_version],
    )
    payload = generate_mock_sdm_payload(
        uid_hex=uid_hex,
        counter=body.counter,
        meta_key=meta_key,
        file_read_key=file_key,
    )
    init_data = sign_telegram_init_data(
        bot_token=settings.telegram_bot_token,
        telegram_id=body.telegram_id,
        start_param=payload.start_param,
        username=body.username,
    )
    tme_url = f"https://t.me/{settings.telegram_bot_username}?startapp={payload.start_param}"
    return DevMockTapResponse(
        start_param=payload.start_param,
        tme_url=tme_url,
        init_data=init_data,
    )
