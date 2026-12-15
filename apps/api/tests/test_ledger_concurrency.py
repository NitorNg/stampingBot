from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.crypto.sdm import generate_mock_sdm_payload
from app.crypto.telegram import VerifiedTelegramUser
from app.crypto.totp import current_time_step, generate_totp_code
from app.models import ALL_TABLE_NAMES, LoyaltyBalance, NfcCard, StampEvent
from app.services.ledger import (
    LedgerError,
    process_nfc_tap,
    process_totp_tap,
    redeem_reward,
)
from tests.conftest import TEST_KEK_KEYS, TEST_META_KEYS, seed_shop_and_card


def _make_user(telegram_id: int) -> VerifiedTelegramUser:
    return VerifiedTelegramUser(
        telegram_id=telegram_id,
        username=f"user_{telegram_id}",
        first_name="Tester",
        last_name=None,
    )


@pytest.mark.asyncio
async def test_rls_enabled_on_all_tables(db_session: AsyncSession) -> None:
    result = await db_session.execute(
        text(
            "SELECT relname, relrowsecurity FROM pg_class "
            "WHERE relkind = 'r' AND relnamespace = 'public'::regnamespace"
        )
    )
    rls_map = {row[0]: row[1] for row in result.all()}
    for table in ALL_TABLE_NAMES:
        assert rls_map.get(table) is True, f"RLS must be enabled on table '{table}'"


@pytest.mark.asyncio
async def test_20_parallel_identical_nfc_taps_only_one_stamped(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as seed_sess:
        shop, card, file_key, _ = await seed_shop_and_card(seed_sess)

    payload = generate_mock_sdm_payload(
        card.uid_hex, 1, TEST_META_KEYS["v1"], file_key
    )
    user = _make_user(10001)
    t0 = datetime(2026, 12, 14, 10, 0, 0, tzinfo=UTC)

    async def _run_tap() -> str:
        async with session_factory() as sess:
            res = await process_nfc_tap(
                sess,
                start_param=payload.start_param,
                tg_user=user,
                meta_keys=TEST_META_KEYS,
                kek_keys=TEST_KEK_KEYS,
                now=t0,
            )
            await sess.commit()
            return res.status

    outcomes = await asyncio.gather(*(_run_tap() for _ in range(20)))
    assert outcomes.count("STAMPED") == 1
    assert outcomes.count("ALREADY_CLAIMED") == 19

    async with session_factory() as check_sess:
        bal = (
            await check_sess.execute(
                select(LoyaltyBalance).where(
                    LoyaltyBalance.shop_id == shop.id,
                    LoyaltyBalance.telegram_id == user.telegram_id,
                )
            )
        ).scalar_one()
        refreshed_card = (
            await check_sess.execute(select(NfcCard).where(NfcCard.uid_hex == card.uid_hex))
        ).scalar_one()
        assert bal.stamps == 1
        assert refreshed_card.last_counter == 1


@pytest.mark.asyncio
async def test_10_parallel_distinct_taps_enforce_burst_cap_and_burn_counters(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Test both 10-way parallel distinct cards on the same shop (exact 4/6 burst race)
    and 10 sequential taps on one card (exact 4/6 burst + counter burn anti-stockpiling)."""
    from app.crypto.envelope import encrypt_secret

    async with session_factory() as seed_sess:
        shop, first_card, file_key, _ = await seed_shop_and_card(
            seed_sess,
            uid_hex="04123456789A01",
            burst_max_stamps=4,
            burst_window_seconds=60,
            cooldown_seconds=7200,
        )
        # Seed 9 additional active cards bound to the same shop so all 10 taps race concurrently
        # on loyalty_balances FOR UPDATE without single-card counter ordering skips.
        cards = [first_card]
        for idx in range(2, 11):
            uid_hex = f"04123456789A{idx:02X}"
            key_enc, key_nonce = encrypt_secret(file_key, aad=uid_hex, kek=TEST_KEK_KEYS[1])
            c = NfcCard(
                uid_hex=uid_hex,
                shop_id=shop.id,
                status="ACTIVE",
                meta_key_version="v1",
                file_read_key_enc=key_enc,
                file_read_key_nonce=key_nonce,
                kek_version=1,
                last_counter=0,
            )
            seed_sess.add(c)
            cards.append(c)
        await seed_sess.commit()

    user = _make_user(10002)
    t0 = datetime(2026, 12, 14, 11, 0, 0, tzinfo=UTC)
    parallel_payloads = [
        generate_mock_sdm_payload(c.uid_hex, 1, TEST_META_KEYS["v1"], file_key)
        for c in cards
    ]

    async def _tap(start_param: str) -> str:
        async with session_factory() as sess:
            res = await process_nfc_tap(
                sess,
                start_param=start_param,
                tg_user=user,
                meta_keys=TEST_META_KEYS,
                kek_keys=TEST_KEK_KEYS,
                now=t0,
            )
            await sess.commit()
            return res.status

    outcomes = await asyncio.gather(*(_tap(p.start_param) for p in parallel_payloads))
    assert outcomes.count("STAMPED") == 4
    assert outcomes.count("BURST_LIMIT_REACHED") == 6

    async with session_factory() as check_sess:
        bal = (
            await check_sess.execute(
                select(LoyaltyBalance).where(
                    LoyaltyBalance.shop_id == shop.id,
                    LoyaltyBalance.telegram_id == user.telegram_id,
                )
            )
        ).scalar_one()
        refreshed_cards = (
            await check_sess.execute(select(NfcCard).where(NfcCard.shop_id == shop.id))
        ).scalars().all()
        assert bal.stamps == 4
        assert len(refreshed_cards) == 10
        # EVERY valid tap (including the 6 BURST_LIMIT_REACHED ones) MUST have burned last_counter=1
        assert all(c.last_counter == 1 for c in refreshed_cards)

    # Also verify exact 4-stamped + 6-burst-rejected + anti-stockpile replay on a single card
    async with session_factory() as seed_sess:
        _, card2, file_key2, _ = await seed_shop_and_card(
            seed_sess,
            slug="roast-lab-2",
            uid_hex="04123456789ABD",
            burst_max_stamps=4,
            burst_window_seconds=60,
            cooldown_seconds=7200,
        )

    seq_outcomes = []
    for ctr in range(1, 11):
        p = generate_mock_sdm_payload(card2.uid_hex, ctr, TEST_META_KEYS["v1"], file_key2)
        async with session_factory() as sess:
            r = await process_nfc_tap(
                sess,
                start_param=p.start_param,
                tg_user=user,
                meta_keys=TEST_META_KEYS,
                kek_keys=TEST_KEK_KEYS,
                now=t0 + timedelta(seconds=ctr),
            )
            await sess.commit()
            seq_outcomes.append(r.status)

    assert seq_outcomes == ["STAMPED"] * 4 + ["BURST_LIMIT_REACHED"] * 6

    # Replaying counter 5 after 2h cooldown expires MUST NOT grant a stamp (counter was burned!)
    p5 = generate_mock_sdm_payload(card2.uid_hex, 5, TEST_META_KEYS["v1"], file_key2)
    async with session_factory() as sess:
        replay = await process_nfc_tap(
            sess,
            start_param=p5.start_param,
            tg_user=user,
            meta_keys=TEST_META_KEYS,
            kek_keys=TEST_KEK_KEYS,
            now=t0 + timedelta(hours=3),
        )
        await sess.commit()
        assert replay.status == "ALREADY_CLAIMED"


@pytest.mark.asyncio
async def test_cooldown_burns_counter_and_forwarded_link_returns_expired_tap(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as seed_sess:
        shop, card, file_key, _ = await seed_shop_and_card(
            seed_sess, burst_max_stamps=4, burst_window_seconds=60, cooldown_seconds=7200
        )

    alice = _make_user(20001)
    bob = _make_user(20002)
    t0 = datetime(2026, 12, 14, 12, 0, 0, tzinfo=UTC)

    p1 = generate_mock_sdm_payload(card.uid_hex, 1, TEST_META_KEYS["v1"], file_key)
    p2 = generate_mock_sdm_payload(card.uid_hex, 2, TEST_META_KEYS["v1"], file_key)
    p3 = generate_mock_sdm_payload(card.uid_hex, 3, TEST_META_KEYS["v1"], file_key)

    async with session_factory() as sess:
        r1 = await process_nfc_tap(
            sess,
            start_param=p1.start_param,
            tg_user=alice,
            meta_keys=TEST_META_KEYS,
            kek_keys=TEST_KEK_KEYS,
            now=t0,
        )
        await sess.commit()
        assert r1.status == "STAMPED"

    # Bob opens Alice's forwarded URL -> EXPIRED_TAP with Bob's own 0-stamp card
    async with session_factory() as sess:
        r_bob = await process_nfc_tap(
            sess,
            start_param=p1.start_param,
            tg_user=bob,
            meta_keys=TEST_META_KEYS,
            kek_keys=TEST_KEK_KEYS,
            now=t0 + timedelta(seconds=5),
        )
        await sess.commit()
        assert r_bob.status == "EXPIRED_TAP"
        assert r_bob.balance is not None and r_bob.balance.stamps == 0

    # Alice taps counter=2 after 120s (outside 60s burst, inside 2h cooldown) -> COOLDOWN_ACTIVE & counter burned
    async with session_factory() as sess:
        r2 = await process_nfc_tap(
            sess,
            start_param=p2.start_param,
            tg_user=alice,
            meta_keys=TEST_META_KEYS,
            kek_keys=TEST_KEK_KEYS,
            now=t0 + timedelta(seconds=120),
        )
        await sess.commit()
        assert r2.status == "COOLDOWN_ACTIVE"
        assert r2.retry_after_seconds is not None and r2.retry_after_seconds > 7000

    # Alice tries to replay stockpiled counter=2 after cooldown expires -> ALREADY_CLAIMED!
    async with session_factory() as sess:
        r2_replay = await process_nfc_tap(
            sess,
            start_param=p2.start_param,
            tg_user=alice,
            meta_keys=TEST_META_KEYS,
            kek_keys=TEST_KEK_KEYS,
            now=t0 + timedelta(seconds=7300),
        )
        await sess.commit()
        assert r2_replay.status == "ALREADY_CLAIMED"

    # Fresh counter=3 after cooldown succeeds
    async with session_factory() as sess:
        r3 = await process_nfc_tap(
            sess,
            start_param=p3.start_param,
            tg_user=alice,
            meta_keys=TEST_META_KEYS,
            kek_keys=TEST_KEK_KEYS,
            now=t0 + timedelta(seconds=7305),
        )
        await sess.commit()
        assert r3.status == "STAMPED"
        assert r3.balance is not None and r3.balance.stamps == 2
        assert r3.shop is not None and r3.shop.id == shop.id


@pytest.mark.asyncio
async def test_concurrent_nfc_and_totp_race_serializes_rollover_without_deadlock(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as seed_sess:
        shop, card, file_key, totp_secret = await seed_shop_and_card(
            seed_sess, stamps_required=10, burst_max_stamps=4, burst_window_seconds=60
        )

    user = _make_user(30001)
    t0 = datetime(2026, 12, 14, 13, 0, 0, tzinfo=UTC)

    # Seed user with 9 stamps right at the rollover boundary
    async with session_factory() as prep_sess:
        p_init = generate_mock_sdm_payload(card.uid_hex, 1, TEST_META_KEYS["v1"], file_key)
        await process_nfc_tap(
            prep_sess,
            start_param=p_init.start_param,
            tg_user=user,
            meta_keys=TEST_META_KEYS,
            kek_keys=TEST_KEK_KEYS,
            now=t0 - timedelta(hours=3),
        )
        bal = (
            await prep_sess.execute(
                select(LoyaltyBalance).where(
                    LoyaltyBalance.shop_id == shop.id,
                    LoyaltyBalance.telegram_id == user.telegram_id,
                )
            )
        ).scalar_one()
        bal.stamps = 9
        bal.total_stamps_earned = 9
        bal.verified_visits_count = 9
        await prep_sess.commit()

    p_nfc = generate_mock_sdm_payload(card.uid_hex, 2, TEST_META_KEYS["v1"], file_key)
    totp_code = generate_totp_code(totp_secret, current_time_step(int(t0.timestamp())))

    async def _run_nfc() -> str:
        async with session_factory() as sess:
            r = await process_nfc_tap(
                sess,
                start_param=p_nfc.start_param,
                tg_user=user,
                meta_keys=TEST_META_KEYS,
                kek_keys=TEST_KEK_KEYS,
                now=t0,
            )
            await sess.commit()
            return r.status

    async def _run_totp() -> str:
        async with session_factory() as sess:
            r = await process_totp_tap(
                sess,
                shop_slug=shop.slug,
                totp_code=totp_code,
                tg_user=user,
                kek_keys=TEST_KEK_KEYS,
                now=t0,
            )
            await sess.commit()
            return r.status

    res_nfc, res_totp = await asyncio.gather(_run_nfc(), _run_totp())
    assert sorted([res_nfc, res_totp]) == ["REWARD_EARNED", "STAMPED"]

    async with session_factory() as check_sess:
        bal = (
            await check_sess.execute(
                select(LoyaltyBalance).where(
                    LoyaltyBalance.shop_id == shop.id,
                    LoyaltyBalance.telegram_id == user.telegram_id,
                )
            )
        ).scalar_one()
        assert bal.stamps == 1
        assert bal.rewards_available == 1
        assert bal.total_stamps_earned == 11
        assert bal.verified_visits_count == 11


@pytest.mark.asyncio
async def test_totp_allows_two_customers_same_step_blocks_single_customer_duplicate(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as seed_sess:
        shop, _, _, totp_secret = await seed_shop_and_card(seed_sess)

    t0 = datetime(2026, 12, 14, 14, 0, 0, tzinfo=UTC)
    code = generate_totp_code(totp_secret, current_time_step(int(t0.timestamp())))
    alice = _make_user(40001)
    bob = _make_user(40002)

    async with session_factory() as sess:
        r_a1 = await process_totp_tap(
            sess, shop_slug=shop.slug, totp_code=code, tg_user=alice, kek_keys=TEST_KEK_KEYS, now=t0
        )
        await sess.commit()
        assert r_a1.status == "STAMPED"

    async with session_factory() as sess:
        r_b1 = await process_totp_tap(
            sess, shop_slug=shop.slug, totp_code=code, tg_user=bob, kek_keys=TEST_KEK_KEYS, now=t0
        )
        await sess.commit()
        assert r_b1.status == "STAMPED"

    async with session_factory() as sess:
        r_a2 = await process_totp_tap(
            sess, shop_slug=shop.slug, totp_code=code, tg_user=alice, kek_keys=TEST_KEK_KEYS, now=t0
        )
        await sess.commit()
        assert r_a2.status == "ALREADY_CLAIMED"


@pytest.mark.asyncio
async def test_10_parallel_redemptions_only_one_succeeds(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as seed_sess:
        shop, card, file_key, _ = await seed_shop_and_card(seed_sess, stamps_required=1)

    user = _make_user(50001)
    t0 = datetime(2026, 12, 14, 15, 0, 0, tzinfo=UTC)

    # Earn exactly 1 reward (stamps_required=1)
    p1 = generate_mock_sdm_payload(card.uid_hex, 1, TEST_META_KEYS["v1"], file_key)
    async with session_factory() as prep_sess:
        r = await process_nfc_tap(
            prep_sess,
            start_param=p1.start_param,
            tg_user=user,
            meta_keys=TEST_META_KEYS,
            kek_keys=TEST_KEK_KEYS,
            now=t0,
        )
        await prep_sess.commit()
        assert r.status == "REWARD_EARNED"

    async def _try_redeem() -> str:
        async with session_factory() as sess:
            try:
                redemption, _, _ = await redeem_reward(
                    sess, shop_slug=shop.slug, telegram_id=user.telegram_id, now=t0
                )
                await sess.commit()
                assert len(redemption.verification_code) == 4
                return "OK"
            except LedgerError as exc:
                await sess.rollback()
                return exc.code

    results = await asyncio.gather(*(_try_redeem() for _ in range(10)))
    assert results.count("OK") == 1
    assert all(r in ("ACTIVE_REDEMPTION_EXISTS", "NO_REWARDS_AVAILABLE") for r in results if r != "OK")

    async with session_factory() as check_sess:
        bal = (
            await check_sess.execute(
                select(LoyaltyBalance).where(
                    LoyaltyBalance.shop_id == shop.id,
                    LoyaltyBalance.telegram_id == user.telegram_id,
                )
            )
        ).scalar_one()
        events = (
            await check_sess.execute(select(StampEvent).where(StampEvent.shop_id == shop.id))
        ).scalars().all()
        assert bal.rewards_available == 0
        assert len(events) == 1
