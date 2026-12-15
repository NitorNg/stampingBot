from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import ApiError
from app.models import LoyaltyBalance, QuestClaim, Shop, StampEvent
from app.services.ledger import apply_stamp_and_rollover, ensure_and_lock_balance


def _find_quest(shop: Shop, quest_id: str) -> dict[str, Any]:
    for item in shop.quests_json or []:
        if item.get("id") == quest_id and item.get("enabled", True):
            return item
    raise ApiError(404, "QUEST_NOT_FOUND", f"Quest '{quest_id}' not found or disabled")


async def list_quests_with_status(
    session: AsyncSession,
    shop: Shop,
    balance: LoyaltyBalance | None,
    telegram_id: int,
) -> list[dict[str, Any]]:
    claims_rows = (
        await session.execute(
            select(QuestClaim).where(
                QuestClaim.shop_id == shop.id,
                QuestClaim.telegram_id == telegram_id,
            )
        )
    ).scalars().all()
    claims_by_id = {c.quest_id: c for c in claims_rows}
    visits = balance.verified_visits_count if balance is not None else 0

    results: list[dict[str, Any]] = []
    for q in shop.quests_json or []:
        if not q.get("enabled", True):
            continue
        qid = str(q["id"])
        min_visits = int(q.get("min_visits", 0))
        claim = claims_by_id.get(qid)
        if claim is not None and claim.completed_at is not None:
            status = "COMPLETED"
        elif claim is not None:
            status = "STARTED"
        elif visits < min_visits:
            status = "LOCKED"
        else:
            status = "AVAILABLE"

        results.append(
            {
                "id": qid,
                "type": str(q.get("type", "google_maps_review")),
                "title": str(q.get("title", "")),
                "description": str(q.get("description", "")),
                "url": str(q.get("url", "")),
                "reward_stamps": int(q.get("reward_stamps", 1)),
                "min_visits": min_visits,
                "delay_seconds": int(q.get("delay_seconds", 25)),
                "status": status,
                "started_at": claim.started_at if claim is not None else None,
            }
        )
    return results


async def start_quest(
    session: AsyncSession,
    *,
    shop_slug: str,
    quest_id: str,
    telegram_id: int,
    now: datetime | None = None,
) -> tuple[dict[str, Any], datetime]:
    ts_now = now or datetime.now(UTC)
    shop = (await session.execute(select(Shop).where(Shop.slug == shop_slug))).scalar_one_or_none()
    if shop is None:
        raise ApiError(404, "SHOP_NOT_FOUND", f"Unknown shop slug: {shop_slug}")
    if not shop.is_active:
        raise ApiError(400, "SHOP_INACTIVE", "This shop is currently inactive")

    quest = _find_quest(shop, quest_id)

    balance = (
        await session.execute(
            select(LoyaltyBalance).where(
                LoyaltyBalance.shop_id == shop.id,
                LoyaltyBalance.telegram_id == telegram_id,
            )
        )
    ).scalar_one_or_none()
    current_visits = balance.verified_visits_count if balance is not None else 0
    min_visits = int(quest.get("min_visits", 0))
    if current_visits < min_visits:
        raise ApiError(
            400,
            "QUEST_INSUFFICIENT_VISITS",
            f"Complete at least {min_visits} verified visits to unlock this quest",
            details={"required_visits": min_visits, "current_visits": current_visits},
        )

    # Idempotent insert: re-clicking never resets started_at
    insert_stmt = (
        pg_insert(QuestClaim)
        .values(
            shop_id=shop.id,
            telegram_id=telegram_id,
            quest_id=quest_id,
            started_at=ts_now,
        )
        .on_conflict_do_nothing(constraint="uq_quest_claims_shop_user")
    )
    await session.execute(insert_stmt)

    claim = (
        await session.execute(
            select(QuestClaim).where(
                QuestClaim.shop_id == shop.id,
                QuestClaim.telegram_id == telegram_id,
                QuestClaim.quest_id == quest_id,
            )
        )
    ).scalar_one()

    if claim.completed_at is not None:
        raise ApiError(400, "QUEST_ALREADY_COMPLETED", "You have already claimed this quest")

    return quest, claim.started_at


async def claim_quest(
    session: AsyncSession,
    *,
    shop_slug: str,
    quest_id: str,
    telegram_id: int,
    now: datetime | None = None,
) -> tuple[str, LoyaltyBalance, Shop, int]:
    """Claim a quest stamp bypassing NFC shop cooldown while sharing atomic rollover."""
    ts_now = now or datetime.now(UTC)
    shop = (await session.execute(select(Shop).where(Shop.slug == shop_slug))).scalar_one_or_none()
    if shop is None:
        raise ApiError(404, "SHOP_NOT_FOUND", f"Unknown shop slug: {shop_slug}")
    if not shop.is_active:
        raise ApiError(400, "SHOP_INACTIVE", "This shop is currently inactive")

    quest = _find_quest(shop, quest_id)

    # Lock loyalty_balances FOR UPDATE first (canonical order)
    balance = await ensure_and_lock_balance(session, shop.id, telegram_id)

    min_visits = int(quest.get("min_visits", 0))
    if balance.verified_visits_count < min_visits:
        raise ApiError(
            400,
            "QUEST_INSUFFICIENT_VISITS",
            f"Complete at least {min_visits} verified visits to claim this quest",
            details={
                "required_visits": min_visits,
                "current_visits": balance.verified_visits_count,
            },
        )

    claim = (
        await session.execute(
            select(QuestClaim)
            .where(
                QuestClaim.shop_id == shop.id,
                QuestClaim.telegram_id == telegram_id,
                QuestClaim.quest_id == quest_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()

    if claim is None:
        raise ApiError(400, "QUEST_NOT_STARTED", "Start the quest before claiming it")
    if claim.completed_at is not None:
        raise ApiError(400, "QUEST_ALREADY_COMPLETED", "You have already claimed this quest")

    delay_seconds = int(quest.get("delay_seconds", 25))
    elapsed = (ts_now - claim.started_at).total_seconds()
    if elapsed < delay_seconds:
        wait_seconds = max(1, math.ceil(delay_seconds - elapsed))
        raise ApiError(
            400,
            "QUEST_TOO_EARLY",
            f"Please wait {wait_seconds} more seconds before claiming this quest",
            details={"wait_seconds": wait_seconds},
        )

    claim.completed_at = ts_now
    reward_stamps = int(quest.get("reward_stamps", 1))
    any_reward = False
    for _ in range(reward_stamps):
        _, triggered = apply_stamp_and_rollover(balance, shop, source="quest", now=ts_now)
        if triggered:
            any_reward = True

    outcome = "REWARD_EARNED" if any_reward else "STAMPED"
    session.add(
        StampEvent(
            shop_id=shop.id,
            telegram_id=telegram_id,
            source="quest",
            quest_id=quest_id,
            stamps_delta=reward_stamps,
            triggered_reward=any_reward,
            outcome=outcome,
        )
    )
    return outcome, balance, shop, reward_stamps
