from __future__ import annotations

import pytest

from app.crypto.telegram import (
    TelegramAuthError,
    mint_session_jwt,
    sign_telegram_init_data,
    verify_session_jwt,
    verify_telegram_init_data,
)
from app.crypto.totp import build_kiosk_qr_steps, generate_totp_code, verify_totp_code


def test_telegram_init_data_valid_and_verified_start_param(test_bot_token: str) -> None:
    now = 1_765_000_000
    init_data = sign_telegram_init_data(
        bot_token=test_bot_token,
        telegram_id=424242,
        start_param="F6C7EC2B2134DDBC52CAE0C0AC9C3062_C54992BA782A760D",
        username="alice",
        first_name="Alice",
        auth_date=now - 10,
    )
    verified = verify_telegram_init_data(init_data, test_bot_token, now=now)
    assert verified.user.telegram_id == 424242
    assert verified.user.username == "alice"
    assert verified.start_param == "F6C7EC2B2134DDBC52CAE0C0AC9C3062_C54992BA782A760D"


def test_telegram_init_data_rejects_tampering_and_expiry(test_bot_token: str) -> None:
    now = 1_765_000_000
    valid = sign_telegram_init_data(
        bot_token=test_bot_token,
        telegram_id=424242,
        start_param="qr_roast-lab_123456",
        auth_date=now - 5,
    )

    # Tampering start_param breaks HMAC
    tampered = valid.replace("123456", "999999")
    with pytest.raises(TelegramAuthError) as exc_info:
        verify_telegram_init_data(tampered, test_bot_token, now=now)
    assert exc_info.value.code == "INVALID_INIT_DATA"

    # Expired auth_date (> 300s)
    expired = sign_telegram_init_data(
        bot_token=test_bot_token,
        telegram_id=424242,
        auth_date=now - 301,
    )
    with pytest.raises(TelegramAuthError) as exc_exp:
        verify_telegram_init_data(expired, test_bot_token, now=now)
    assert exc_exp.value.code == "INIT_DATA_EXPIRED"

    # Future skew beyond 30s rejected
    future = sign_telegram_init_data(
        bot_token=test_bot_token,
        telegram_id=424242,
        auth_date=now + 60,
    )
    with pytest.raises(TelegramAuthError) as exc_fut:
        verify_telegram_init_data(future, test_bot_token, now=now)
    assert exc_fut.value.code == "INIT_DATA_EXPIRED"


def test_session_jwt_mint_and_verify() -> None:
    secret = "test_secret_32_bytes_minimum_length_12345"
    token = mint_session_jwt(987654321, secret, ttl_seconds=7200)
    assert verify_session_jwt(token, secret) == 987654321

    with pytest.raises(TelegramAuthError) as exc_wrong:
        verify_session_jwt(token, "wrong_secret_32_bytes_minimum_length_999")
    assert exc_wrong.value.code == "INVALID_SESSION_TOKEN"


def test_totp_accepts_t_and_t_minus_1_never_t_plus_1() -> None:
    secret = b"01234567890123456789"
    now = 1_765_000_020  # step T = 58833334
    step_t = now // 30

    code_t = generate_totp_code(secret, step_t)
    code_prev = generate_totp_code(secret, step_t - 1)
    code_next = generate_totp_code(secret, step_t + 1)
    code_old = generate_totp_code(secret, step_t - 2)

    assert verify_totp_code(secret, code_t, now=now) == step_t
    assert verify_totp_code(secret, code_prev, now=now) == step_t - 1
    assert verify_totp_code(secret, code_next, now=now) is None
    assert verify_totp_code(secret, code_old, now=now) is None

    kiosk_steps = build_kiosk_qr_steps(secret, "roast-lab", "CafeStampBot", now=now)
    assert [s.step for s in kiosk_steps] == [step_t, step_t + 1, step_t + 2]
    assert kiosk_steps[0].startapp_url == f"https://t.me/CafeStampBot?startapp=qr_roast-lab_{code_t}"
