from __future__ import annotations

import time
import urllib.parse
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings, get_settings
from app.crypto.envelope import encrypt_secret
from app.crypto.sdm import generate_mock_sdm_payload
from app.crypto.telegram import sign_telegram_init_data
from app.db import get_db
from app.main import create_app
from app.models import LoyaltyBalance, NfcCard, QuestClaim, TotpClaim, User
from app.services.bot import send_telegram_message, send_telegram_photo
from tests.conftest import TEST_FILE_KEY_HEX, TEST_KEK_HEX, TEST_KEK_KEYS, TEST_META_KEY_HEX

BOT_TOKEN = "123456789:INTEGRATION_TEST_BOT_TOKEN"
WEBHOOK_SECRET = "test_webhook_secret_xyz"
PLATFORM_ADMIN_ID = 900001
OWNER_ID = 900002
CUSTOMER_A_ID = 900010
CUSTOMER_B_ID = 900011


def _build_test_settings(*, env: str = "development") -> Settings:
    return Settings(
        env=env,  # type: ignore[arg-type]
        dev_disable_init_data_expiry=False,
        app_base_url="https://app.example.com",
        jwt_secret="integration_test_jwt_secret_at_least_32_bytes_long",
        telegram_bot_token=BOT_TOKEN,
        telegram_bot_username="CafeStampBot",
        telegram_webhook_secret=WEBHOOK_SECRET,
        platform_admin_telegram_ids=str(PLATFORM_ADMIN_ID),
        sdm_meta_keys_json=f'{{"v1":"{TEST_META_KEY_HEX}"}}',
        kek_keys_json=f'{{"1":"{TEST_KEK_HEX}"}}',
        active_kek_version=1,
    )


@pytest_asyncio.fixture
async def api_client(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncGenerator[tuple[httpx.AsyncClient, Settings], None]:
    settings = _build_test_settings(env="development")
    app = create_app(settings)

    async def _override_db() -> AsyncGenerator[AsyncSession, None]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings

    transport = httpx.ASGITransport(app=app)
    with patch("app.services.bot.send_telegram_photo", new=AsyncMock(return_value=200)):
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            yield client, settings


async def _auth_as(
    client: httpx.AsyncClient,
    telegram_id: int,
    username: str = "tester",
) -> dict[str, object]:
    init_data = sign_telegram_init_data(
        bot_token=BOT_TOKEN,
        telegram_id=telegram_id,
        username=username,
        first_name=username.title(),
    )
    resp = await client.post("/api/v1/auth/telegram", json={"init_data": init_data})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _seed_unassigned_card(
    session_factory: async_sessionmaker[AsyncSession],
    uid_hex: str,
) -> bytes:
    file_key = bytes.fromhex(TEST_FILE_KEY_HEX)
    key_enc, key_nonce = encrypt_secret(file_key, aad=uid_hex.upper(), kek=TEST_KEK_KEYS[1])
    async with session_factory() as sess:
        sess.add(
            NfcCard(
                uid_hex=uid_hex.upper(),
                shop_id=None,
                status="UNASSIGNED",
                meta_key_version="v1",
                file_read_key_enc=key_enc,
                file_read_key_nonce=key_nonce,
                kek_version=1,
                last_counter=0,
                batch_label="batch-01",
            )
        )
        await sess.commit()
    return file_key


@pytest.mark.asyncio
async def test_health_and_auth_error_boundaries(
    api_client: tuple[httpx.AsyncClient, Settings],
) -> None:
    client, _ = api_client

    r_health = await client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json() == {"status": "ok"}

    # Invalid initData signature -> 401 INVALID_INIT_DATA
    bad_init = await client.post("/api/v1/auth/telegram", json={"init_data": "foo=bar&hash=dead"})
    assert bad_init.status_code == 401
    assert bad_init.json()["error"]["code"] == "INVALID_INIT_DATA"

    # Expired auth_date -> 401 INIT_DATA_EXPIRED
    expired_init = sign_telegram_init_data(
        bot_token=BOT_TOKEN,
        telegram_id=CUSTOMER_A_ID,
        auth_date=int(time.time()) - 400,
    )
    r_exp = await client.post("/api/v1/auth/telegram", json={"init_data": expired_init})
    assert r_exp.status_code == 401
    assert r_exp.json()["error"]["code"] == "INIT_DATA_EXPIRED"

    # Missing Bearer JWT -> 401 INVALID_SESSION_TOKEN
    r_wallet = await client.get("/api/v1/wallet")
    assert r_wallet.status_code == 401
    assert r_wallet.json()["error"]["code"] == "INVALID_SESSION_TOKEN"

    # Non-platform-admin calling platform endpoint -> 403 FORBIDDEN_ROLE
    cust_auth = await _auth_as(client, CUSTOMER_A_ID, "alice")
    r_plat = await client.get(
        "/api/v1/platform/shops", headers=_bearer(str(cust_auth["session_token"]))
    )
    assert r_plat.status_code == 403
    assert r_plat.json()["error"]["code"] == "FORBIDDEN_ROLE"


@pytest.mark.asyncio
async def test_full_e2e_onboarding_nfc_tap_redeem_and_barista_kiosk(
    api_client: tuple[httpx.AsyncClient, Settings],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    client, _ = api_client
    uid_hex = "04123456789ABC"
    file_key = await _seed_unassigned_card(session_factory, uid_hex)

    # 1. Platform Admin creates shop and assigns OWNER_ID
    plat_auth = await _auth_as(client, PLATFORM_ADMIN_ID, "opsadmin")
    plat_headers = _bearer(str(plat_auth["session_token"]))

    r_create = await client.post(
        "/api/v1/platform/shops",
        headers=plat_headers,
        json={
            "slug": "roast-lab",
            "name": "Roast Lab",
            "owner_telegram_id": OWNER_ID,
            "stamps_required": 3,
            "reward_title": "Free Flat White",
        },
    )
    assert r_create.status_code == 201, r_create.text
    shop_id = r_create.json()["shop"]["id"]

    # Platform admin sees unassigned card
    r_pcards = await client.get("/api/v1/platform/cards?status=UNASSIGNED", headers=plat_headers)
    assert r_pcards.status_code == 200
    assert [c["uid_hex"] for c in r_pcards.json()["cards"]] == [uid_hex]

    # 2. Regular customer taps UNASSIGNED card -> CARD_UNASSIGNED with can_bind=False
    p0 = generate_mock_sdm_payload(uid_hex, 1, bytes.fromhex(TEST_META_KEY_HEX), file_key)
    cust_tap_init = sign_telegram_init_data(
        bot_token=BOT_TOKEN, telegram_id=CUSTOMER_A_ID, start_param=p0.start_param, username="alice"
    )
    r_unassigned_cust = await client.post("/api/v1/tap", json={"init_data": cust_tap_init})
    assert r_unassigned_cust.status_code == 200
    assert r_unassigned_cust.json()["status"] == "CARD_UNASSIGNED"
    assert r_unassigned_cust.json()["bind_context"]["can_bind"] is False
    assert r_unassigned_cust.json()["bind_context"]["uid_hex"] is None

    # 3. Merchant Owner taps UNASSIGNED card -> CARD_UNASSIGNED with can_bind=True + bindable shop
    owner_tap_init = sign_telegram_init_data(
        bot_token=BOT_TOKEN, telegram_id=OWNER_ID, start_param=p0.start_param, username="owner"
    )
    r_unassigned_owner = await client.post("/api/v1/tap", json={"init_data": owner_tap_init})
    assert r_unassigned_owner.status_code == 200
    owner_body = r_unassigned_owner.json()
    assert owner_body["status"] == "CARD_UNASSIGNED"
    assert owner_body["bind_context"]["can_bind"] is True
    assert owner_body["bind_context"]["uid_hex"] == uid_hex
    assert owner_body["bind_context"]["shops"][0]["id"] == shop_id
    owner_headers = _bearer(owner_body["session_token"])

    # 4. Merchant 1-tap binds card & customizes theme
    r_bind = await client.post(
        f"/api/v1/merchant/shops/{shop_id}/cards/bind",
        headers=owner_headers,
        json={"uid_hex": uid_hex},
    )
    assert r_bind.status_code == 200
    assert r_bind.json()["card"]["status"] == "ACTIVE"

    r_patch = await client.patch(
        f"/api/v1/merchant/shops/{shop_id}",
        headers=owner_headers,
        json={
            "theme_json": {
                "design_id": "matcha_house",
            }
        },
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["shop"]["theme_json"]["design_id"] == "matcha_house"
    assert r_patch.json()["shop"]["theme_json"]["accent_color"] == "#2F5D3A"
    assert r_patch.json()["shop"]["theme_json"]["stamp_icon"] == "leaf"

    # Unknown ready-made preset is rejected
    r_bad_design = await client.patch(
        f"/api/v1/merchant/shops/{shop_id}",
        headers=owner_headers,
        json={"theme_json": {"design_id": "neon_rainbow"}},
    )
    assert r_bad_design.status_code == 422

    # 5. Customer A taps counters 1, 2, 3 -> STAMPED, STAMPED, REWARD_EARNED
    cust_token = ""
    for ctr, expected_status in [(1, "STAMPED"), (2, "STAMPED"), (3, "REWARD_EARNED")]:
        p = generate_mock_sdm_payload(uid_hex, ctr, bytes.fromhex(TEST_META_KEY_HEX), file_key)
        init_d = sign_telegram_init_data(
            bot_token=BOT_TOKEN, telegram_id=CUSTOMER_A_ID, start_param=p.start_param, username="alice"
        )
        r = await client.post("/api/v1/tap", json={"init_data": init_d})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == expected_status
        cust_token = r.json()["session_token"]

    cust_headers = _bearer(cust_token)

    # Customer A replays counter 3 -> ALREADY_CLAIMED; Customer B opens counter 3 -> EXPIRED_TAP
    p3 = generate_mock_sdm_payload(uid_hex, 3, bytes.fromhex(TEST_META_KEY_HEX), file_key)
    r_dup = await client.post(
        "/api/v1/tap",
        json={
            "init_data": sign_telegram_init_data(
                bot_token=BOT_TOKEN, telegram_id=CUSTOMER_A_ID, start_param=p3.start_param
            )
        },
    )
    assert r_dup.json()["status"] == "ALREADY_CLAIMED"

    r_other = await client.post(
        "/api/v1/tap",
        json={
            "init_data": sign_telegram_init_data(
                bot_token=BOT_TOKEN, telegram_id=CUSTOMER_B_ID, start_param=p3.start_param
            )
        },
    )
    assert r_other.json()["status"] == "EXPIRED_TAP"
    assert r_other.json()["card"]["stamps"] == 0

    # 6. Customer A redeems reward -> 60s resumable redemption; 2nd redeem -> ACTIVE_REDEMPTION_EXISTS
    r_redeem = await client.post("/api/v1/shops/roast-lab/redeem", headers=cust_headers)
    assert r_redeem.status_code == 200, r_redeem.text
    redemption = r_redeem.json()["redemption"]
    assert len(redemption["verification_code"]) == 4
    assert r_redeem.json()["card"]["rewards_available"] == 0

    r_redeem2 = await client.post("/api/v1/shops/roast-lab/redeem", headers=cust_headers)
    assert r_redeem2.status_code == 400
    assert r_redeem2.json()["error"]["code"] == "ACTIVE_REDEMPTION_EXISTS"

    # Re-opening wallet & card resumes active_redemption
    r_wallet = await client.get("/api/v1/wallet", headers=cust_headers)
    assert r_wallet.status_code == 200
    assert (
        r_wallet.json()["cards"][0]["active_redemption"]["verification_code"]
        == redemption["verification_code"]
    )

    r_card = await client.get("/api/v1/shops/roast-lab/card", headers=cust_headers)
    assert r_card.status_code == 200
    assert (
        r_card.json()["active_redemption"]["verification_code"] == redemption["verification_code"]
    )

    # 7. Merchant creates Barista Kiosk token -> Barista fetches 3 QR steps + matching redemption strip
    r_ktok = await client.post(
        f"/api/v1/merchant/shops/{shop_id}/kiosk-tokens",
        headers=owner_headers,
        json={"label": "Counter iPad"},
    )
    assert r_ktok.status_code == 201
    kiosk_token_id = r_ktok.json()["id"]
    raw_kiosk_token = r_ktok.json()["raw_token"]
    assert f"/barista?kiosk={raw_kiosk_token}" in r_ktok.json()["kiosk_url"]

    r_kstate = await client.get(
        "/api/v1/barista/kiosk-state", headers={"X-Kiosk-Token": raw_kiosk_token}
    )
    assert r_kstate.status_code == 200
    kstate = r_kstate.json()
    assert len(kstate["qr_steps"]) == 3
    assert "totp_secret" not in r_kstate.text
    assert kstate["recent_redemptions"][0]["verification_code"] == redemption["verification_code"]

    # 8. Customer B scans Barista QR -> STAMPED; scanning same step again -> ALREADY_CLAIMED
    first_qr_url = kstate["qr_steps"][0]["startapp_url"]
    qr_start_param = urllib.parse.parse_qs(urllib.parse.urlparse(first_qr_url).query)["startapp"][0]
    r_qr1 = await client.post(
        "/api/v1/tap",
        json={
            "init_data": sign_telegram_init_data(
                bot_token=BOT_TOKEN, telegram_id=CUSTOMER_B_ID, start_param=qr_start_param
            )
        },
    )
    assert r_qr1.status_code == 200
    assert r_qr1.json()["status"] == "STAMPED"

    r_qr2 = await client.post(
        "/api/v1/tap",
        json={
            "init_data": sign_telegram_init_data(
                bot_token=BOT_TOKEN, telegram_id=CUSTOMER_B_ID, start_param=qr_start_param
            )
        },
    )
    assert r_qr2.json()["status"] == "ALREADY_CLAIMED"

    # Bad TOTP code -> 400 INVALID_TOTP_CODE
    r_bad_qr = await client.post(
        "/api/v1/tap",
        json={
            "init_data": sign_telegram_init_data(
                bot_token=BOT_TOKEN, telegram_id=CUSTOMER_B_ID, start_param="qr_roast-lab_000000"
            )
        },
    )
    assert r_bad_qr.status_code == 400
    assert r_bad_qr.json()["error"]["code"] == "INVALID_TOTP_CODE"

    # 9. Revoking Barista Kiosk token immediately invalidates it
    r_del = await client.delete(
        f"/api/v1/merchant/shops/{shop_id}/kiosk-tokens/{kiosk_token_id}",
        headers=owner_headers,
    )
    assert r_del.status_code == 200
    r_krevoked = await client.get(
        "/api/v1/barista/kiosk-state", headers={"X-Kiosk-Token": raw_kiosk_token}
    )
    assert r_krevoked.status_code == 401
    assert r_krevoked.json()["error"]["code"] == "INVALID_KIOSK_TOKEN"

    # 10. Analytics reflect stamps & redemptions
    r_stats = await client.get(
        f"/api/v1/merchant/shops/{shop_id}/analytics", headers=owner_headers
    )
    assert r_stats.status_code == 200
    stats = r_stats.json()
    assert stats["taps_today"] == 4  # 3 NFC by A + 1 QR by B
    assert stats["unique_customers"] == 2
    assert stats["redemptions_30d"] == 1


@pytest.mark.asyncio
async def test_google_maps_quest_trust_gate_and_cooldown_bypass(
    api_client: tuple[httpx.AsyncClient, Settings],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    client, _ = api_client
    uid_hex = "04AABBCCDDEEFF"
    file_key = await _seed_unassigned_card(session_factory, uid_hex)

    plat_auth = await _auth_as(client, PLATFORM_ADMIN_ID, "ops")
    plat_headers = _bearer(str(plat_auth["session_token"]))

    r_shop = await client.post(
        "/api/v1/platform/shops",
        headers=plat_headers,
        json={"slug": "bean-bar", "name": "Bean Bar", "owner_telegram_id": OWNER_ID},
    )
    shop_id = r_shop.json()["shop"]["id"]

    await client.post(
        f"/api/v1/merchant/shops/{shop_id}/cards/bind",
        headers=plat_headers,
        json={"uid_hex": uid_hex},
    )
    await client.patch(
        f"/api/v1/merchant/shops/{shop_id}",
        headers=plat_headers,
        json={
            "quests_json": [
                {
                    "id": "google_maps_review",
                    "type": "google_maps_review",
                    "title": "Leave a Google Maps Review",
                    "description": "Rate us for +1 stamp",
                    "url": "https://g.page/r/example/review",
                    "reward_stamps": 1,
                    "min_visits": 2,
                    "delay_seconds": 25,
                    "enabled": True,
                }
            ]
        },
    )

    cust_auth = await _auth_as(client, CUSTOMER_A_ID, "alice")
    cust_headers = _bearer(str(cust_auth["session_token"]))

    # 0 visits -> QUEST_INSUFFICIENT_VISITS
    r_insuff = await client.post(
        "/api/v1/shops/bean-bar/quests/google_maps_review/start", headers=cust_headers
    )
    assert r_insuff.status_code == 400
    assert r_insuff.json()["error"]["code"] == "QUEST_INSUFFICIENT_VISITS"
    assert r_insuff.json()["error"]["details"] == {"required_visits": 2, "current_visits": 0}

    # Tap twice (2 verified visits)
    for ctr in (1, 2):
        p = generate_mock_sdm_payload(uid_hex, ctr, bytes.fromhex(TEST_META_KEY_HEX), file_key)
        r = await client.post(
            "/api/v1/tap",
            json={
                "init_data": sign_telegram_init_data(
                    bot_token=BOT_TOKEN, telegram_id=CUSTOMER_A_ID, start_param=p.start_param
                )
            },
        )
        assert r.json()["status"] == "STAMPED"

    # Claim before start -> QUEST_NOT_STARTED
    r_nostart = await client.post(
        "/api/v1/shops/bean-bar/quests/google_maps_review/claim", headers=cust_headers
    )
    assert r_nostart.status_code == 400
    assert r_nostart.json()["error"]["code"] == "QUEST_NOT_STARTED"

    # Start quest -> immediate claim fails with QUEST_TOO_EARLY
    r_start = await client.post(
        "/api/v1/shops/bean-bar/quests/google_maps_review/start", headers=cust_headers
    )
    assert r_start.status_code == 200
    r_early = await client.post(
        "/api/v1/shops/bean-bar/quests/google_maps_review/claim", headers=cust_headers
    )
    assert r_early.status_code == 400
    assert r_early.json()["error"]["code"] == "QUEST_TOO_EARLY"
    assert r_early.json()["error"]["details"]["wait_seconds"] >= 1

    # Simulate 30s elapsed AND customer locked in NFC shop cooldown (burst_started_at = now - 120s)
    async with session_factory() as sess:
        qc = (
            await sess.execute(
                select(QuestClaim).where(
                    QuestClaim.telegram_id == CUSTOMER_A_ID,
                    QuestClaim.quest_id == "google_maps_review",
                )
            )
        ).scalar_one()
        qc.started_at = datetime.now(UTC) - timedelta(seconds=30)

        bal = (
            await sess.execute(
                select(LoyaltyBalance).where(LoyaltyBalance.telegram_id == CUSTOMER_A_ID)
            )
        ).scalar_one()
        bal.burst_started_at = datetime.now(UTC) - timedelta(seconds=120)
        bal.burst_count = 4
        await sess.commit()

    # Quest claim MUST bypass NFC cooldown and NOT bump verified_visits_count
    r_claim = await client.post(
        "/api/v1/shops/bean-bar/quests/google_maps_review/claim", headers=cust_headers
    )
    assert r_claim.status_code == 200, r_claim.text
    assert r_claim.json()["status"] == "STAMPED"
    assert r_claim.json()["card"]["stamps"] == 3
    assert r_claim.json()["card"]["verified_visits_count"] == 2

    # Claiming twice -> QUEST_ALREADY_COMPLETED
    r_again = await client.post(
        "/api/v1/shops/bean-bar/quests/google_maps_review/claim", headers=cust_headers
    )
    assert r_again.status_code == 400
    assert r_again.json()["error"]["code"] == "QUEST_ALREADY_COMPLETED"


@pytest.mark.asyncio
async def test_card_reassignment_preserves_counter_and_revoke_blocks_taps(
    api_client: tuple[httpx.AsyncClient, Settings],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    client, _ = api_client
    uid_hex = "045566778899AA"
    file_key = await _seed_unassigned_card(session_factory, uid_hex)

    plat_auth = await _auth_as(client, PLATFORM_ADMIN_ID, "ops")
    plat_headers = _bearer(str(plat_auth["session_token"]))

    shop1_id = (
        await client.post(
            "/api/v1/platform/shops",
            headers=plat_headers,
            json={"slug": "cafe-one", "name": "Cafe One", "owner_telegram_id": OWNER_ID},
        )
    ).json()["shop"]["id"]
    shop2_id = (
        await client.post(
            "/api/v1/platform/shops",
            headers=plat_headers,
            json={"slug": "cafe-two", "name": "Cafe Two", "owner_telegram_id": OWNER_ID},
        )
    ).json()["shop"]["id"]

    await client.post(
        f"/api/v1/merchant/shops/{shop1_id}/cards/bind",
        headers=plat_headers,
        json={"uid_hex": uid_hex},
    )

    # Customer taps counter=5 at Cafe One
    p5 = generate_mock_sdm_payload(uid_hex, 5, bytes.fromhex(TEST_META_KEY_HEX), file_key)
    r_tap1 = await client.post(
        "/api/v1/tap",
        json={
            "init_data": sign_telegram_init_data(
                bot_token=BOT_TOKEN, telegram_id=CUSTOMER_A_ID, start_param=p5.start_param
            )
        },
    )
    assert r_tap1.json()["status"] == "STAMPED"

    # Unassign from Cafe One -> last_counter MUST stay 5
    r_unassign = await client.post(
        f"/api/v1/merchant/shops/{shop1_id}/cards/{uid_hex}/unassign", headers=plat_headers
    )
    assert r_unassign.status_code == 200
    assert r_unassign.json()["card"]["status"] == "UNASSIGNED"
    assert r_unassign.json()["card"]["last_counter"] == 5

    # Rebind to Cafe Two -> counter 5 rejected as replay; counter 6 stamps Cafe Two
    await client.post(
        f"/api/v1/merchant/shops/{shop2_id}/cards/bind",
        headers=plat_headers,
        json={"uid_hex": uid_hex},
    )
    p6 = generate_mock_sdm_payload(uid_hex, 6, bytes.fromhex(TEST_META_KEY_HEX), file_key)
    r_tap2 = await client.post(
        "/api/v1/tap",
        json={
            "init_data": sign_telegram_init_data(
                bot_token=BOT_TOKEN, telegram_id=CUSTOMER_A_ID, start_param=p6.start_param
            )
        },
    )
    assert r_tap2.json()["status"] == "STAMPED"
    assert r_tap2.json()["shop"]["slug"] == "cafe-two"

    # Cafe One still retains its historical tap in analytics
    stats1 = (
        await client.get(f"/api/v1/merchant/shops/{shop1_id}/analytics", headers=plat_headers)
    ).json()
    assert stats1["taps_today"] == 1

    # Revoke card -> subsequent tap returns 400 CARD_REVOKED
    r_rev = await client.post(
        f"/api/v1/merchant/shops/{shop2_id}/cards/{uid_hex}/revoke", headers=plat_headers
    )
    assert r_rev.status_code == 200
    assert r_rev.json()["card"]["status"] == "REVOKED"

    p7 = generate_mock_sdm_payload(uid_hex, 7, bytes.fromhex(TEST_META_KEY_HEX), file_key)
    r_tap3 = await client.post(
        "/api/v1/tap",
        json={
            "init_data": sign_telegram_init_data(
                bot_token=BOT_TOKEN, telegram_id=CUSTOMER_A_ID, start_param=p7.start_param
            )
        },
    )
    assert r_tap3.status_code == 400
    assert r_tap3.json()["error"]["code"] == "CARD_REVOKED"


@pytest.mark.asyncio
async def test_webhook_magic_link_bot_403_and_dev_endpoint_gating(
    api_client: tuple[httpx.AsyncClient, Settings],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    client, _ = api_client

    # Wrong webhook secret -> 401
    r_bad_wh = await client.post(
        "/api/v1/telegram/webhook",
        headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
        json={},
    )
    assert r_bad_wh.status_code == 401

    # Provision shop so OWNER_ID is a merchant owner
    plat_auth = await _auth_as(client, PLATFORM_ADMIN_ID, "ops")
    await client.post(
        "/api/v1/platform/shops",
        headers=_bearer(str(plat_auth["session_token"])),
        json={"slug": "magic-cafe", "name": "Magic Cafe", "owner_telegram_id": OWNER_ID},
    )

    sent_messages: list[tuple[int, str]] = []

    async def _fake_send(bot_token: str, chat_id: int, text: str, **kwargs: object) -> int:
        sent_messages.append((chat_id, text))
        return 200

    with patch("app.services.bot.send_telegram_message", side_effect=_fake_send):
        # /start marks bot_write_access=True
        r_start = await client.post(
            "/api/v1/telegram/webhook",
            headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET},
            json={"message": {"text": "/start", "from": {"id": OWNER_ID, "username": "owner"}}},
        )
        assert r_start.status_code == 200

        # /id replies with numeric Telegram ID
        r_id = await client.post(
            "/api/v1/telegram/webhook",
            headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET},
            json={"message": {"text": "/id", "from": {"id": OWNER_ID, "username": "owner"}}},
        )
        assert r_id.status_code == 200
        assert sent_messages[-1] == (OWNER_ID, f"Your Telegram ID: {OWNER_ID}")

        # /merchant issues 1-time Merchant Admin magic link for shop owner
        r_merchant = await client.post(
            "/api/v1/telegram/webhook",
            headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET},
            json={"message": {"text": "/merchant", "from": {"id": OWNER_ID, "username": "owner"}}},
        )
        assert r_merchant.status_code == 200
        merchant_magic_msg = sent_messages[-1][1]
        assert "https://app.example.com/admin?magic=" in merchant_magic_msg

        # /admin is restricted strictly to platform admins (shop owner is denied)
        r_owner_admin = await client.post(
            "/api/v1/telegram/webhook",
            headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET},
            json={"message": {"text": "/admin", "from": {"id": OWNER_ID, "username": "owner"}}},
        )
        assert r_owner_admin.status_code == 200
        assert "restricted to platform administrators" in sent_messages[-1][1]

        # /admin issues 1-time Platform Admin magic link for platform admin
        r_plat_admin = await client.post(
            "/api/v1/telegram/webhook",
            headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET},
            json={
                "message": {"text": "/admin", "from": {"id": PLATFORM_ADMIN_ID, "username": "ops"}}
            },
        )
        assert r_plat_admin.status_code == 200
        plat_magic_msg = sent_messages[-1][1]
        assert "https://app.example.com/platform?magic=" in plat_magic_msg

    async with session_factory() as sess:
        owner_row = (
            await sess.execute(select(User).where(User.telegram_id == OWNER_ID))
        ).scalar_one()
        assert owner_row.bot_write_access is True

    raw_magic = merchant_magic_msg.split("magic=", 1)[1].strip()
    raw_plat_magic = plat_magic_msg.split("magic=", 1)[1].strip()

    # Exchange merchant magic link -> valid JWT; 2nd exchange -> 401 MAGIC_LINK_EXPIRED
    r_ex1 = await client.post("/api/v1/auth/magic-link/exchange", json={"token": raw_magic})
    assert r_ex1.status_code == 200
    assert r_ex1.json()["user"]["telegram_id"] == OWNER_ID

    r_ex2 = await client.post("/api/v1/auth/magic-link/exchange", json={"token": raw_magic})
    assert r_ex2.status_code == 401
    assert r_ex2.json()["error"]["code"] == "MAGIC_LINK_EXPIRED"

    # Exchange platform admin magic link -> valid platform admin JWT
    r_plat_ex = await client.post(
        "/api/v1/auth/magic-link/exchange", json={"token": raw_plat_magic}
    )
    assert r_plat_ex.status_code == 200
    assert r_plat_ex.json()["user"]["telegram_id"] == PLATFORM_ADMIN_ID
    assert r_plat_ex.json()["user"]["is_platform_admin"] is True

    # Bot 403 Forbidden is cleanly swallowed for both text and photo
    mock_http = AsyncMock(spec=httpx.AsyncClient)
    mock_http.post.return_value = httpx.Response(403, json={"ok": False})
    code = await send_telegram_message(BOT_TOKEN, CUSTOMER_A_ID, "hi", client=mock_http)
    assert code == 403
    photo_code = await send_telegram_photo(
        BOT_TOKEN, CUSTOMER_A_ID, b"\x89PNG\r\n\x1a\nfake", "Stamped!", client=mock_http
    )
    assert photo_code == 403

    # Dev-only /api/v1/dev/mock-tap works in development and is 404 in production
    uid_hex = "04DEADBEEF0001"
    await _seed_unassigned_card(session_factory, uid_hex)
    r_dev = await client.post(
        "/api/v1/dev/mock-tap",
        json={"uid_hex": uid_hex, "counter": 1, "telegram_id": CUSTOMER_A_ID},
    )
    assert r_dev.status_code == 200
    assert "startapp=" in r_dev.json()["tme_url"]

    prod_app = create_app(_build_test_settings(env="production"))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=prod_app), base_url="http://testserver"
    ) as prod_client:
        r_prod_dev = await prod_client.post(
            "/api/v1/dev/mock-tap",
            json={"uid_hex": uid_hex, "counter": 1, "telegram_id": CUSTOMER_A_ID},
        )
        assert r_prod_dev.status_code == 404


@pytest.mark.asyncio
async def test_tap_preview_claim_and_telegram_photo_delivery(
    api_client: tuple[httpx.AsyncClient, Settings],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Verify preview-before-claim (NFC + TOTP), Invariant 4 counter burn, and sendPhoto."""
    client, _ = api_client

    plat_auth = await _auth_as(client, PLATFORM_ADMIN_ID, "ops")
    plat_headers = _bearer(str(plat_auth["session_token"]))
    r_shop = await client.post(
        "/api/v1/platform/shops",
        headers=plat_headers,
        json={
            "slug": "photo-cafe",
            "name": "Photo Cafe",
            "owner_telegram_id": OWNER_ID,
            "stamps_required": 4,
            "reward_title": "Free Matcha",
        },
    )
    assert r_shop.status_code == 201
    shop_id = r_shop.json()["shop"]["id"]

    owner_auth = await _auth_as(client, OWNER_ID, "owner")
    owner_headers = _bearer(str(owner_auth["session_token"]))

    # Configure preset design, tight burst limit (1), and enabled quest
    r_cfg = await client.patch(
        f"/api/v1/merchant/shops/{shop_id}",
        headers=owner_headers,
        json={
            "theme_json": {"design_id": "roastery_cobalt"},
            "burst_max_stamps": 1,
            "burst_window_seconds": 60,
            "cooldown_seconds": 3600,
            "quests_json": [
                {
                    "id": "review_bonus",
                    "type": "google_maps_review",
                    "title": "Leave a Review",
                    "description": "+1 bonus stamp",
                    "url": "https://maps.google.com/?q=photo+cafe",
                    "reward_stamps": 1,
                    "min_visits": 1,
                    "delay_seconds": 5,
                    "enabled": True,
                }
            ],
        },
    )
    assert r_cfg.status_code == 200

    uid_hex = "04AABBCCDDEE77"
    file_key = await _seed_unassigned_card(session_factory, uid_hex)
    r_bind = await client.post(
        f"/api/v1/merchant/shops/{shop_id}/cards/bind",
        headers=owner_headers,
        json={"uid_hex": uid_hex},
    )
    assert r_bind.status_code == 200

    sent_photos: list[dict[str, object]] = []

    async def _capture_photo(
        bot_token: str,
        chat_id: int,
        photo_bytes: bytes,
        caption: str,
        *,
        reply_markup: dict[str, object] | None = None,
        filename: str = "stamp-card.png",
        client: object = None,
    ) -> int:
        sent_photos.append(
            {
                "chat_id": chat_id,
                "photo_bytes": photo_bytes,
                "caption": caption,
                "reply_markup": reply_markup,
            }
        )
        return 200

    with patch("app.services.bot.send_telegram_photo", side_effect=_capture_photo):
        # 1. NFC preview -> READY_TO_CLAIM, counter NOT burned, no photo sent yet
        p1 = generate_mock_sdm_payload(uid_hex, 1, bytes.fromhex(TEST_META_KEY_HEX), file_key)
        init_1 = sign_telegram_init_data(
            bot_token=BOT_TOKEN,
            telegram_id=CUSTOMER_A_ID,
            start_param=p1.start_param,
            username="alice",
        )
        r_prev = await client.post("/api/v1/tap/preview", json={"init_data": init_1})
        assert r_prev.status_code == 200, r_prev.text
        prev_body = r_prev.json()
        assert prev_body["status"] == "READY_TO_CLAIM"
        assert prev_body["card"]["stamps"] == 0
        assert prev_body["bot_write_access"] is False
        assert len(sent_photos) == 0

        async with session_factory() as sess:
            card_row = (
                await sess.execute(select(NfcCard).where(NfcCard.uid_hex == uid_hex))
            ).scalar_one()
            assert card_row.last_counter == 0

        # 2. Explicit claim via POST /api/v1/tap -> STAMPED + sendPhoto dispatched (best-effort)
        r_claim = await client.post("/api/v1/tap", json={"init_data": init_1})
        assert r_claim.status_code == 200, r_claim.text
        assert r_claim.json()["status"] == "STAMPED"
        assert r_claim.json()["card"]["stamps"] == 1
        cust_headers = _bearer(r_claim.json()["session_token"])

        assert len(sent_photos) == 1
        assert sent_photos[0]["chat_id"] == CUSTOMER_A_ID
        assert bytes(sent_photos[0]["photo_bytes"]).startswith(b"\x89PNG\r\n\x1a\n")  # type: ignore[arg-type]
        assert "Photo Cafe" in str(sent_photos[0]["caption"])
        assert "1/4" in str(sent_photos[0]["caption"])
        assert sent_photos[0]["reply_markup"] is not None

        # 3. Preview during burst limit -> BURST_LIMIT_REACHED AND burns counter=2 (Invariant 4)
        p2 = generate_mock_sdm_payload(uid_hex, 2, bytes.fromhex(TEST_META_KEY_HEX), file_key)
        init_2 = sign_telegram_init_data(
            bot_token=BOT_TOKEN,
            telegram_id=CUSTOMER_A_ID,
            start_param=p2.start_param,
            username="alice",
        )
        r_burst = await client.post("/api/v1/tap/preview", json={"init_data": init_2})
        assert r_burst.status_code == 200
        assert r_burst.json()["status"] == "BURST_LIMIT_REACHED"
        assert len(sent_photos) == 1  # No photo on rejected tap

        async with session_factory() as sess:
            card_row = (
                await sess.execute(select(NfcCard).where(NfcCard.uid_hex == uid_hex))
            ).scalar_one()
            assert card_row.last_counter == 2

        # 4. Barista TOTP QR preview (Customer B) -> READY_TO_CLAIM (no TotpClaim row) -> claim -> photo
        r_ktok = await client.post(
            f"/api/v1/merchant/shops/{shop_id}/kiosk-tokens",
            headers=owner_headers,
            json={"label": "Tablet"},
        )
        assert r_ktok.status_code == 201
        raw_ktok = r_ktok.json()["raw_token"]
        r_kstate = await client.get(
            "/api/v1/barista/kiosk-state", headers={"X-Kiosk-Token": raw_ktok}
        )
        qr_url = r_kstate.json()["qr_steps"][0]["startapp_url"]
        qr_start_param = urllib.parse.parse_qs(urllib.parse.urlparse(qr_url).query)["startapp"][0]

        init_qr = sign_telegram_init_data(
            bot_token=BOT_TOKEN,
            telegram_id=CUSTOMER_B_ID,
            start_param=qr_start_param,
            username="bob",
        )
        r_qr_prev = await client.post("/api/v1/tap/preview", json={"init_data": init_qr})
        assert r_qr_prev.status_code == 200
        assert r_qr_prev.json()["status"] == "READY_TO_CLAIM"

        async with session_factory() as sess:
            totp_rows = (await sess.execute(select(TotpClaim))).scalars().all()
            assert len(totp_rows) == 0

        r_qr_claim = await client.post("/api/v1/tap", json={"init_data": init_qr})
        assert r_qr_claim.status_code == 200
        assert r_qr_claim.json()["status"] == "STAMPED"
        assert len(sent_photos) == 2
        assert sent_photos[1]["chat_id"] == CUSTOMER_B_ID

        # 5. Bonus quest claim (Customer A) -> also sends updated stamped card PNG
        r_qs = await client.post(
            "/api/v1/shops/photo-cafe/quests/review_bonus/start", headers=cust_headers
        )
        assert r_qs.status_code == 200
        async with session_factory() as sess:
            qc = (
                await sess.execute(
                    select(QuestClaim).where(
                        QuestClaim.telegram_id == CUSTOMER_A_ID,
                        QuestClaim.quest_id == "review_bonus",
                    )
                )
            ).scalar_one()
            qc.started_at = datetime.now(UTC) - timedelta(seconds=30)
            await sess.commit()

        r_qc = await client.post(
            "/api/v1/shops/photo-cafe/quests/review_bonus/claim", headers=cust_headers
        )
        assert r_qc.status_code == 200
        assert r_qc.json()["card"]["stamps"] == 2
        assert len(sent_photos) == 3
        assert sent_photos[2]["chat_id"] == CUSTOMER_A_ID
        assert bytes(sent_photos[2]["photo_bytes"]).startswith(b"\x89PNG\r\n\x1a\n")  # type: ignore[arg-type]
        assert "2/4" in str(sent_photos[2]["caption"])
