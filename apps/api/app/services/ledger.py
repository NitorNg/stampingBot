from __future__ import annotations

import math
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.crypto.envelope import EnvelopeDecryptionError, decrypt_secret
from app.crypto.sdm import (
    SdmCryptoError,
    decrypt_picc_with_keyring,
    parse_nfc_start_param,
    verify_sdmmac,
)
from app.crypto.telegram import VerifiedTelegramUser
from app.crypto.totp import verify_totp_code
from app.models import (
    LoyaltyBalance,
    NfcCard,
    Redemption,
    Shop,
    ShopAdmin,
    StampEvent,
    TotpClaim,
    User,
)

VERIFICATION_CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
REDEMPTION_TTL_SECONDS = 60


class LedgerError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}


@dataclass(slots=True)
class TapResult:
    status: str
    shop: Shop | None = None
    balance: LoyaltyBalance | None = None
    active_redemption: Redemption | None = None
    retry_after_seconds: int | None = None
    uid_hex: str | None = None
    can_bind: bool = False
    bindable_shops: list[Shop] | None = None


def _utcnow(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(UTC)
    return now if now.tzinfo is not None else now.replace(tzinfo=UTC)


def generate_verification_code() -> str:
    return "".join(secrets.choice(VERIFICATION_CODE_ALPHABET) for _ in range(4))


async def upsert_user(
    session: AsyncSession,
    tg_user: VerifiedTelegramUser,
    platform_admin_ids: set[int] | None = None,
) -> User:
    is_bootstrap_admin = bool(platform_admin_ids and tg_user.telegram_id in platform_admin_ids)
    stmt = (
        pg_insert(User)
        .values(
            telegram_id=tg_user.telegram_id,
            username=tg_user.username,
            first_name=tg_user.first_name,
            last_name=tg_user.last_name,
            is_platform_admin=is_bootstrap_admin,
        )
        .on_conflict_do_update(
            index_elements=[User.telegram_id],
            set_={
                "username": tg_user.username,
                "first_name": tg_user.first_name,
                "last_name": tg_user.last_name,
                "is_platform_admin": User.is_platform_admin | is_bootstrap_admin,
                "updated_at": datetime.now(UTC),
            },
        )
        .returning(User)
    )
    result = await session.execute(stmt)
    return result.scalar_one()


async def ensure_and_lock_balance(
    session: AsyncSession,
    shop_id: uuid.UUID,
    telegram_id: int,
) -> LoyaltyBalance:
    """Idempotently ensure loyalty_balances row exists and lock it FOR UPDATE.

    Canonical lock order: MUST always be called AFTER nfc_cards FOR UPDATE (if NFC).
    """
    insert_stmt = (
        pg_insert(LoyaltyBalance)
        .values(shop_id=shop_id, telegram_id=telegram_id)
        .on_conflict_do_nothing(constraint="uq_loyalty_balances_shop_user")
    )
    await session.execute(insert_stmt)

    lock_stmt = (
        select(LoyaltyBalance)
        .where(
            LoyaltyBalance.shop_id == shop_id,
            LoyaltyBalance.telegram_id == telegram_id,
        )
        .with_for_update()
    )
    result = await session.execute(lock_stmt)
    return result.scalar_one()


async def get_active_redemption(
    session: AsyncSession,
    shop_id: uuid.UUID,
    telegram_id: int,
    now: datetime,
) -> Redemption | None:
    stmt = (
        select(Redemption)
        .where(
            Redemption.shop_id == shop_id,
            Redemption.telegram_id == telegram_id,
            Redemption.expires_at > now,
        )
        .order_by(Redemption.expires_at.desc())
        .limit(1)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


def _inspect_burst_and_cooldown(
    balance: LoyaltyBalance,
    shop: Shop,
    now: datetime,
) -> tuple[str | None, int | None]:
    """Read-only burst window + shop cooldown check (does not mutate balance)."""
    if balance.burst_started_at is None:
        return None, None

    elapsed = (now - balance.burst_started_at).total_seconds()
    if elapsed >= shop.cooldown_seconds:
        return None, None

    if elapsed <= shop.burst_window_seconds:
        if balance.burst_count < shop.burst_max_stamps:
            return None, None
        retry_after = max(1, math.ceil(shop.cooldown_seconds - elapsed))
        return "BURST_LIMIT_REACHED", retry_after

    retry_after = max(1, math.ceil(shop.cooldown_seconds - elapsed))
    return "COOLDOWN_ACTIVE", retry_after


def _evaluate_burst_and_cooldown(
    balance: LoyaltyBalance,
    shop: Shop,
    now: datetime,
) -> tuple[str | None, int | None]:
    """Apply burst window + shop cooldown rules to locked loyalty_balances row.

    Returns (None, None) if allowed, or (rejection_code, retry_after_seconds).
    """
    if balance.burst_started_at is None:
        balance.burst_started_at = now
        balance.burst_count = 1
        return None, None

    elapsed = (now - balance.burst_started_at).total_seconds()
    if elapsed >= shop.cooldown_seconds:
        balance.burst_started_at = now
        balance.burst_count = 1
        return None, None

    if elapsed <= shop.burst_window_seconds:
        if balance.burst_count < shop.burst_max_stamps:
            balance.burst_count += 1
            return None, None
        retry_after = max(1, math.ceil(shop.cooldown_seconds - elapsed))
        return "BURST_LIMIT_REACHED", retry_after

    retry_after = max(1, math.ceil(shop.cooldown_seconds - elapsed))
    return "COOLDOWN_ACTIVE", retry_after


def apply_stamp_and_rollover(
    balance: LoyaltyBalance,
    shop: Shop,
    *,
    source: str,
    now: datetime,
) -> tuple[str, bool]:
    """Atomically increment stamp balance with reward rollover."""
    new_stamps = balance.stamps + 1
    triggered_reward = False
    if new_stamps >= shop.stamps_required:
        new_stamps -= shop.stamps_required
        balance.rewards_available += 1
        triggered_reward = True

    balance.stamps = new_stamps
    balance.total_stamps_earned += 1
    if source in ("nfc", "totp_qr"):
        balance.verified_visits_count += 1
    balance.last_stamped_at = now
    balance.updated_at = now
    outcome = "REWARD_EARNED" if triggered_reward else "STAMPED"
    return outcome, triggered_reward


async def process_nfc_tap(
    session: AsyncSession,
    *,
    start_param: str,
    tg_user: VerifiedTelegramUser,
    meta_keys: dict[str, bytes],
    kek_keys: dict[int, bytes],
    platform_admin_ids: set[int] | None = None,
    now: datetime | None = None,
) -> TapResult:
    """Atomically verify NTAG 424 DNA SDM tap and update ledger inside current transaction."""
    return await _handle_nfc_tap(
        session,
        start_param=start_param,
        tg_user=tg_user,
        meta_keys=meta_keys,
        kek_keys=kek_keys,
        platform_admin_ids=platform_admin_ids,
        now=now,
        commit_stamp=True,
    )


async def preview_nfc_tap(
    session: AsyncSession,
    *,
    start_param: str,
    tg_user: VerifiedTelegramUser,
    meta_keys: dict[str, bytes],
    kek_keys: dict[int, bytes],
    platform_admin_ids: set[int] | None = None,
    now: datetime | None = None,
) -> TapResult:
    """Verify NTAG 424 DNA SDM tap and return READY_TO_CLAIM without claiming.

    Invariant 4: if cooldown/burst limit is active, last_counter is still burned
    immediately so cooldown tap URLs cannot be stockpiled and claimed later.
    """
    return await _handle_nfc_tap(
        session,
        start_param=start_param,
        tg_user=tg_user,
        meta_keys=meta_keys,
        kek_keys=kek_keys,
        platform_admin_ids=platform_admin_ids,
        now=now,
        commit_stamp=False,
    )


async def _handle_nfc_tap(
    session: AsyncSession,
    *,
    start_param: str,
    tg_user: VerifiedTelegramUser,
    meta_keys: dict[str, bytes],
    kek_keys: dict[int, bytes],
    platform_admin_ids: set[int] | None = None,
    now: datetime | None = None,
    commit_stamp: bool = True,
) -> TapResult:
    ts_now = _utcnow(now)
    try:
        enc_picc, provided_cmac = parse_nfc_start_param(start_param)
    except SdmCryptoError as exc:
        raise LedgerError(400, "INVALID_NFC_PAYLOAD", str(exc)) from exc

    candidates = decrypt_picc_with_keyring(enc_picc, meta_keys)
    if not candidates:
        raise LedgerError(400, "INVALID_NFC_PAYLOAD", "Failed to decrypt PICCData")

    db_user = await upsert_user(session, tg_user, platform_admin_ids)

    matched_card: NfcCard | None = None
    matched_picc = None

    for meta_version, picc in candidates:
        # Canonical lock #1: nfc_cards FOR UPDATE
        card_stmt = (
            select(NfcCard)
            .where(NfcCard.uid_hex == picc.uid_hex)
            .with_for_update()
        )
        card = (await session.execute(card_stmt)).scalar_one_or_none()
        if card is None or card.meta_key_version != meta_version:
            continue

        kek = kek_keys.get(card.kek_version)
        if kek is None:
            raise LedgerError(500, "KEK_NOT_FOUND", f"Missing KEK version {card.kek_version}")

        try:
            file_read_key = decrypt_secret(
                card.file_read_key_enc,
                card.file_read_key_nonce,
                aad=picc.uid_hex,
                kek=kek,
            )
        except EnvelopeDecryptionError as exc:
            raise LedgerError(500, "KEY_DECRYPTION_FAILED", "Failed to decrypt card key") from exc

        if verify_sdmmac(file_read_key, picc.uid, picc.ctr_lsb, provided_cmac):
            matched_card = card
            matched_picc = picc
            break

    if matched_card is None or matched_picc is None:
        raise LedgerError(400, "INVALID_NFC_PAYLOAD", "Invalid NFC card or SDMMAC signature")

    if matched_card.status == "REVOKED":
        raise LedgerError(400, "CARD_REVOKED", "This NFC card has been revoked")

    if matched_card.status == "UNASSIGNED" or matched_card.shop_id is None:
        bindable_shops: list[Shop] = []
        if db_user.is_platform_admin:
            bindable_shops = list(
                (await session.execute(select(Shop).where(Shop.is_active.is_(True)))).scalars()
            )
        else:
            admin_stmt = (
                select(Shop)
                .join(ShopAdmin, ShopAdmin.shop_id == Shop.id)
                .where(
                    ShopAdmin.telegram_id == db_user.telegram_id,
                    Shop.is_active.is_(True),
                )
            )
            bindable_shops = list((await session.execute(admin_stmt)).scalars())

        return TapResult(
            status="CARD_UNASSIGNED",
            uid_hex=matched_card.uid_hex,
            can_bind=len(bindable_shops) > 0,
            bindable_shops=bindable_shops if bindable_shops else None,
        )

    shop = (
        await session.execute(select(Shop).where(Shop.id == matched_card.shop_id))
    ).scalar_one_or_none()
    if shop is None:
        raise LedgerError(404, "SHOP_NOT_FOUND", "Assigned shop not found")
    if not shop.is_active:
        raise LedgerError(400, "SHOP_INACTIVE", "This shop is currently inactive")

    # Canonical lock #2: loyalty_balances FOR UPDATE
    balance = await ensure_and_lock_balance(session, shop.id, db_user.telegram_id)
    active_redemption = await get_active_redemption(session, shop.id, db_user.telegram_id, ts_now)

    # Anti-replay check: ctr <= last_counter
    if matched_picc.counter <= matched_card.last_counter:
        prior_event = (
            await session.execute(
                select(StampEvent).where(
                    StampEvent.uid_hex == matched_card.uid_hex,
                    StampEvent.nfc_counter == matched_picc.counter,
                )
            )
        ).scalar_one_or_none()

        claimed_by_caller = (
            prior_event is not None and prior_event.telegram_id == db_user.telegram_id
        ) or (
            prior_event is None
            and matched_picc.counter == matched_card.last_counter
            and matched_card.last_claimed_by == db_user.telegram_id
        )
        return TapResult(
            status="ALREADY_CLAIMED" if claimed_by_caller else "EXPIRED_TAP",
            shop=shop,
            balance=balance,
            active_redemption=active_redemption,
            uid_hex=matched_card.uid_hex,
        )

    if not commit_stamp:
        rejection_code, retry_after = _inspect_burst_and_cooldown(balance, shop, ts_now)
        if rejection_code is not None:
            # Invariant 4: burn counter immediately on cooldown/burst rejection
            matched_card.last_counter = matched_picc.counter
            matched_card.last_claimed_by = db_user.telegram_id
            matched_card.last_claimed_at = ts_now
            matched_card.updated_at = ts_now
            session.add(
                StampEvent(
                    shop_id=shop.id,
                    telegram_id=db_user.telegram_id,
                    source="nfc",
                    uid_hex=matched_card.uid_hex,
                    nfc_counter=matched_picc.counter,
                    stamps_delta=0,
                    triggered_reward=False,
                    outcome=rejection_code,
                )
            )
            return TapResult(
                status=rejection_code,
                shop=shop,
                balance=balance,
                active_redemption=active_redemption,
                retry_after_seconds=retry_after,
                uid_hex=matched_card.uid_hex,
            )

        return TapResult(
            status="READY_TO_CLAIM",
            shop=shop,
            balance=balance,
            active_redemption=active_redemption,
            uid_hex=matched_card.uid_hex,
        )

    # Valid new counter -> ALWAYS burn last_counter (even on cooldown/burst rejection)
    matched_card.last_counter = matched_picc.counter
    matched_card.last_claimed_by = db_user.telegram_id
    matched_card.last_claimed_at = ts_now
    matched_card.updated_at = ts_now

    rejection_code, retry_after = _evaluate_burst_and_cooldown(balance, shop, ts_now)
    if rejection_code is not None:
        session.add(
            StampEvent(
                shop_id=shop.id,
                telegram_id=db_user.telegram_id,
                source="nfc",
                uid_hex=matched_card.uid_hex,
                nfc_counter=matched_picc.counter,
                stamps_delta=0,
                triggered_reward=False,
                outcome=rejection_code,
            )
        )
        return TapResult(
            status=rejection_code,
            shop=shop,
            balance=balance,
            active_redemption=active_redemption,
            retry_after_seconds=retry_after,
            uid_hex=matched_card.uid_hex,
        )

    outcome, triggered_reward = apply_stamp_and_rollover(
        balance, shop, source="nfc", now=ts_now
    )
    session.add(
        StampEvent(
            shop_id=shop.id,
            telegram_id=db_user.telegram_id,
            source="nfc",
            uid_hex=matched_card.uid_hex,
            nfc_counter=matched_picc.counter,
            stamps_delta=1,
            triggered_reward=triggered_reward,
            outcome=outcome,
        )
    )
    return TapResult(
        status=outcome,
        shop=shop,
        balance=balance,
        active_redemption=active_redemption,
        uid_hex=matched_card.uid_hex,
    )


async def process_totp_tap(
    session: AsyncSession,
    *,
    shop_slug: str,
    totp_code: str,
    tg_user: VerifiedTelegramUser,
    kek_keys: dict[int, bytes],
    platform_admin_ids: set[int] | None = None,
    now: datetime | None = None,
) -> TapResult:
    """Atomically verify Barista backup TOTP QR tap and update ledger."""
    return await _handle_totp_tap(
        session,
        shop_slug=shop_slug,
        totp_code=totp_code,
        tg_user=tg_user,
        kek_keys=kek_keys,
        platform_admin_ids=platform_admin_ids,
        now=now,
        commit_stamp=True,
    )


async def preview_totp_tap(
    session: AsyncSession,
    *,
    shop_slug: str,
    totp_code: str,
    tg_user: VerifiedTelegramUser,
    kek_keys: dict[int, bytes],
    platform_admin_ids: set[int] | None = None,
    now: datetime | None = None,
) -> TapResult:
    """Verify Barista backup TOTP QR tap and return READY_TO_CLAIM without claiming."""
    return await _handle_totp_tap(
        session,
        shop_slug=shop_slug,
        totp_code=totp_code,
        tg_user=tg_user,
        kek_keys=kek_keys,
        platform_admin_ids=platform_admin_ids,
        now=now,
        commit_stamp=False,
    )


async def _handle_totp_tap(
    session: AsyncSession,
    *,
    shop_slug: str,
    totp_code: str,
    tg_user: VerifiedTelegramUser,
    kek_keys: dict[int, bytes],
    platform_admin_ids: set[int] | None = None,
    now: datetime | None = None,
    commit_stamp: bool = True,
) -> TapResult:
    ts_now = _utcnow(now)
    db_user = await upsert_user(session, tg_user, platform_admin_ids)

    shop = (await session.execute(select(Shop).where(Shop.slug == shop_slug))).scalar_one_or_none()
    if shop is None:
        raise LedgerError(404, "SHOP_NOT_FOUND", f"Unknown shop slug: {shop_slug}")
    if not shop.is_active:
        raise LedgerError(400, "SHOP_INACTIVE", "This shop is currently inactive")

    kek = kek_keys.get(shop.totp_kek_version)
    if kek is None:
        raise LedgerError(500, "KEK_NOT_FOUND", f"Missing KEK version {shop.totp_kek_version}")
    try:
        totp_secret = decrypt_secret(
            shop.totp_secret_enc,
            shop.totp_secret_nonce,
            aad=str(shop.id),
            kek=kek,
        )
    except EnvelopeDecryptionError as exc:
        raise LedgerError(500, "KEY_DECRYPTION_FAILED", "Failed to decrypt shop TOTP secret") from exc

    matched_step = verify_totp_code(totp_secret, totp_code, now=int(ts_now.timestamp()))
    if matched_step is None:
        raise LedgerError(400, "INVALID_TOTP_CODE", "QR code expired or invalid")

    # Lock loyalty_balances FOR UPDATE before checking totp_claims (canonical order)
    balance = await ensure_and_lock_balance(session, shop.id, db_user.telegram_id)
    active_redemption = await get_active_redemption(session, shop.id, db_user.telegram_id, ts_now)

    if not commit_stamp:
        existing_claim = (
            await session.execute(
                select(TotpClaim.id).where(
                    TotpClaim.shop_id == shop.id,
                    TotpClaim.telegram_id == db_user.telegram_id,
                    TotpClaim.totp_time_step == matched_step,
                )
            )
        ).scalar_one_or_none()
        if existing_claim is not None:
            return TapResult(
                status="ALREADY_CLAIMED",
                shop=shop,
                balance=balance,
                active_redemption=active_redemption,
            )

        rejection_code, retry_after = _inspect_burst_and_cooldown(balance, shop, ts_now)
        if rejection_code is not None:
            return TapResult(
                status=rejection_code,
                shop=shop,
                balance=balance,
                active_redemption=active_redemption,
                retry_after_seconds=retry_after,
            )

        return TapResult(
            status="READY_TO_CLAIM",
            shop=shop,
            balance=balance,
            active_redemption=active_redemption,
        )

    claim_stmt = (
        pg_insert(TotpClaim)
        .values(
            shop_id=shop.id,
            telegram_id=db_user.telegram_id,
            totp_time_step=matched_step,
        )
        .on_conflict_do_nothing(constraint="uq_totp_claims_shop_user_step")
        .returning(TotpClaim.id)
    )
    claimed_id = (await session.execute(claim_stmt)).scalar_one_or_none()
    if claimed_id is None:
        return TapResult(
            status="ALREADY_CLAIMED",
            shop=shop,
            balance=balance,
            active_redemption=active_redemption,
        )

    rejection_code, retry_after = _evaluate_burst_and_cooldown(balance, shop, ts_now)
    if rejection_code is not None:
        session.add(
            StampEvent(
                shop_id=shop.id,
                telegram_id=db_user.telegram_id,
                source="totp_qr",
                totp_time_step=matched_step,
                stamps_delta=0,
                triggered_reward=False,
                outcome=rejection_code,
            )
        )
        return TapResult(
            status=rejection_code,
            shop=shop,
            balance=balance,
            active_redemption=active_redemption,
            retry_after_seconds=retry_after,
        )

    outcome, triggered_reward = apply_stamp_and_rollover(
        balance, shop, source="totp_qr", now=ts_now
    )
    session.add(
        StampEvent(
            shop_id=shop.id,
            telegram_id=db_user.telegram_id,
            source="totp_qr",
            totp_time_step=matched_step,
            stamps_delta=1,
            triggered_reward=triggered_reward,
            outcome=outcome,
        )
    )
    return TapResult(
        status=outcome,
        shop=shop,
        balance=balance,
        active_redemption=active_redemption,
    )


async def redeem_reward(
    session: AsyncSession,
    *,
    shop_slug: str,
    telegram_id: int,
    now: datetime | None = None,
) -> tuple[Redemption, LoyaltyBalance, Shop]:
    """Atomically decrement rewards_available and create a resumable 60s redemption."""
    ts_now = _utcnow(now)
    shop = (await session.execute(select(Shop).where(Shop.slug == shop_slug))).scalar_one_or_none()
    if shop is None:
        raise LedgerError(404, "SHOP_NOT_FOUND", f"Unknown shop slug: {shop_slug}")
    if not shop.is_active:
        raise LedgerError(400, "SHOP_INACTIVE", "This shop is currently inactive")

    balance = await ensure_and_lock_balance(session, shop.id, telegram_id)

    existing = await get_active_redemption(session, shop.id, telegram_id, ts_now)
    if existing is not None:
        raise LedgerError(
            400,
            "ACTIVE_REDEMPTION_EXISTS",
            "You already have an active reward countdown for this shop",
            details={"expires_at": existing.expires_at.isoformat()},
        )

    if balance.rewards_available < 1:
        raise LedgerError(400, "NO_REWARDS_AVAILABLE", "No rewards available to redeem")

    balance.rewards_available -= 1
    balance.updated_at = ts_now

    redemption = Redemption(
        shop_id=shop.id,
        telegram_id=telegram_id,
        reward_title=shop.reward_title,
        verification_code=generate_verification_code(),
        created_at=ts_now,
        expires_at=ts_now + timedelta(seconds=REDEMPTION_TTL_SECONDS),
    )
    session.add(redemption)
    await session.flush()
    return redemption, balance, shop
