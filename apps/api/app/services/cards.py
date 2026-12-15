from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import ApiError
from app.models import CardAssignment, NfcCard, Shop


async def bind_card_to_shop(
    session: AsyncSession,
    *,
    shop_id: uuid.UUID,
    uid_hex: str,
    actor_telegram_id: int,
    now: datetime | None = None,
) -> NfcCard:
    ts_now = now or datetime.now(UTC)
    normalized_uid = uid_hex.strip().upper()

    shop = (await session.execute(select(Shop).where(Shop.id == shop_id))).scalar_one_or_none()
    if shop is None:
        raise ApiError(404, "SHOP_NOT_FOUND", "Shop not found")

    card = (
        await session.execute(
            select(NfcCard).where(NfcCard.uid_hex == normalized_uid).with_for_update()
        )
    ).scalar_one_or_none()
    if card is None:
        raise ApiError(404, "CARD_NOT_FOUND", f"Card {normalized_uid} not found")
    if card.status == "REVOKED":
        raise ApiError(400, "CARD_REVOKED", "Revoked cards cannot be bound")
    if card.status != "UNASSIGNED" or card.shop_id is not None:
        raise ApiError(400, "CARD_ALREADY_ASSIGNED", "Card is already assigned to a shop")

    # Never touch last_counter — preserve monotonic hardware read counter
    card.shop_id = shop.id
    card.status = "ACTIVE"
    card.updated_at = ts_now

    session.add(
        CardAssignment(
            uid_hex=card.uid_hex,
            shop_id=shop.id,
            assigned_by=actor_telegram_id,
            assigned_at=ts_now,
            unassigned_at=None,
        )
    )
    return card


async def unassign_card_from_shop(
    session: AsyncSession,
    *,
    shop_id: uuid.UUID,
    uid_hex: str,
    now: datetime | None = None,
) -> NfcCard:
    ts_now = now or datetime.now(UTC)
    normalized_uid = uid_hex.strip().upper()

    card = (
        await session.execute(
            select(NfcCard).where(NfcCard.uid_hex == normalized_uid).with_for_update()
        )
    ).scalar_one_or_none()
    if card is None or card.shop_id != shop_id:
        raise ApiError(404, "CARD_NOT_FOUND", f"Card {normalized_uid} not assigned to this shop")
    if card.status == "REVOKED":
        raise ApiError(400, "CARD_REVOKED", "Revoked cards cannot be unassigned")

    open_assignment = (
        await session.execute(
            select(CardAssignment).where(
                CardAssignment.uid_hex == card.uid_hex,
                CardAssignment.unassigned_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if open_assignment is not None:
        open_assignment.unassigned_at = ts_now

    # Preserve last_counter strictly!
    card.shop_id = None
    card.status = "UNASSIGNED"
    card.updated_at = ts_now
    return card


async def revoke_card(
    session: AsyncSession,
    *,
    shop_id: uuid.UUID,
    uid_hex: str,
    now: datetime | None = None,
) -> NfcCard:
    ts_now = now or datetime.now(UTC)
    normalized_uid = uid_hex.strip().upper()

    card = (
        await session.execute(
            select(NfcCard).where(NfcCard.uid_hex == normalized_uid).with_for_update()
        )
    ).scalar_one_or_none()
    if card is None or card.shop_id != shop_id:
        raise ApiError(404, "CARD_NOT_FOUND", f"Card {normalized_uid} not found for this shop")

    open_assignment = (
        await session.execute(
            select(CardAssignment).where(
                CardAssignment.uid_hex == card.uid_hex,
                CardAssignment.unassigned_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if open_assignment is not None:
        open_assignment.unassigned_at = ts_now

    card.status = "REVOKED"
    card.updated_at = ts_now
    return card
