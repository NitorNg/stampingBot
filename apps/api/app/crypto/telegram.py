from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode

import jwt


class TelegramAuthError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class VerifiedTelegramUser:
    telegram_id: int
    username: str | None
    first_name: str | None
    last_name: str | None


@dataclass(frozen=True, slots=True)
class VerifiedInitData:
    user: VerifiedTelegramUser
    auth_date: int
    start_param: str | None
    raw_params: dict[str, str]


def verify_telegram_init_data(
    init_data: str,
    bot_token: str,
    *,
    now: int | None = None,
    max_age_seconds: int | None = 300,
    max_future_skew_seconds: int = 30,
) -> VerifiedInitData:
    """Verify raw Telegram WebApp initData via HMAC-SHA256 and auth_date freshness.

    Never trust initDataUnsafe; extract user and start_param strictly from the verified payload.
    """
    if not init_data or not bot_token:
        raise TelegramAuthError("INVALID_INIT_DATA", "Missing initData or bot token")

    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except ValueError as exc:
        raise TelegramAuthError("INVALID_INIT_DATA", "Malformed initData query string") from exc

    params: dict[str, str] = {}
    for k, v in pairs:
        if k in params:
            raise TelegramAuthError("INVALID_INIT_DATA", f"Duplicate initData parameter: {k}")
        params[k] = v

    provided_hash = params.pop("hash", None)
    if not provided_hash:
        raise TelegramAuthError("INVALID_INIT_DATA", "Missing hash in initData")

    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(params.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    expected_hash = hmac.new(
        secret_key, data_check_string.encode("utf-8"), hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(expected_hash, provided_hash.lower()):
        raise TelegramAuthError("INVALID_INIT_DATA", "Invalid initData HMAC signature")

    auth_date_raw = params.get("auth_date")
    if not auth_date_raw:
        raise TelegramAuthError("INVALID_INIT_DATA", "Missing auth_date in initData")
    try:
        auth_date = int(auth_date_raw)
    except ValueError as exc:
        raise TelegramAuthError("INVALID_INIT_DATA", "Invalid auth_date integer") from exc

    now_ts = int(time.time()) if now is None else now
    age = now_ts - auth_date
    if (max_age_seconds is not None and age > max_age_seconds) or age < -max_future_skew_seconds:
        raise TelegramAuthError(
            "INIT_DATA_EXPIRED",
            f"initData auth_date expired or skewed (age={age}s, max={max_age_seconds}s)",
        )

    user_raw = params.get("user")
    if not user_raw:
        raise TelegramAuthError("INVALID_INIT_DATA", "Missing user JSON in initData")
    try:
        user_obj = json.loads(user_raw)
        telegram_id = int(user_obj["id"])
    except (ValueError, KeyError, TypeError) as exc:
        raise TelegramAuthError("INVALID_INIT_DATA", "Invalid user JSON in initData") from exc

    user = VerifiedTelegramUser(
        telegram_id=telegram_id,
        username=user_obj.get("username"),
        first_name=user_obj.get("first_name"),
        last_name=user_obj.get("last_name"),
    )
    return VerifiedInitData(
        user=user,
        auth_date=auth_date,
        start_param=params.get("start_param"),
        raw_params=params,
    )


def sign_telegram_init_data(
    *,
    bot_token: str,
    telegram_id: int,
    start_param: str | None = None,
    username: str | None = "testuser",
    first_name: str | None = "Test",
    last_name: str | None = None,
    auth_date: int | None = None,
    query_id: str = "AAHdF6IQAAAAAN0XohDhrOrc",
) -> str:
    """Create a cryptographically valid Telegram WebApp initData string for tests & local dev."""
    user_payload: dict[str, object] = {"id": telegram_id}
    if username is not None:
        user_payload["username"] = username
    if first_name is not None:
        user_payload["first_name"] = first_name
    if last_name is not None:
        user_payload["last_name"] = last_name

    params: dict[str, str] = {
        "auth_date": str(int(time.time()) if auth_date is None else auth_date),
        "query_id": query_id,
        "user": json.dumps(user_payload, separators=(",", ":")),
    }
    if start_param is not None:
        params["start_param"] = start_param

    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(params.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    sig = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    params["hash"] = sig
    return urlencode(params)


def mint_session_jwt(
    telegram_id: int,
    jwt_secret: str,
    *,
    ttl_seconds: int = 7200,
    now: int | None = None,
) -> str:
    """Mint a 2-hour HS256 session JWT scoped to telegram_id."""
    issued_at = int(time.time()) if now is None else now
    payload = {
        "sub": str(telegram_id),
        "iat": issued_at,
        "exp": issued_at + ttl_seconds,
    }
    return jwt.encode(payload, jwt_secret, algorithm="HS256")


def verify_session_jwt(token: str, jwt_secret: str) -> int:
    """Verify HS256 session JWT and return telegram_id."""
    try:
        payload = jwt.decode(token, jwt_secret, algorithms=["HS256"])
        return int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise TelegramAuthError(
            "INVALID_SESSION_TOKEN", "Invalid or expired session token"
        ) from exc
