from __future__ import annotations

import hashlib
import hmac
import time
from dataclasses import dataclass
from datetime import UTC, datetime

TOTP_PERIOD_SECONDS = 30
TOTP_DIGITS = 6


@dataclass(frozen=True, slots=True)
class KioskQrStep:
    step: int
    valid_from: datetime
    valid_until: datetime
    code: str
    startapp_url: str


def current_time_step(now: int | None = None) -> int:
    ts = int(time.time()) if now is None else now
    return ts // TOTP_PERIOD_SECONDS


def generate_totp_code(secret: bytes, step: int) -> str:
    """Compute RFC 6238 6-digit HMAC-SHA1 TOTP code for the given 30-second step."""
    digest = hmac.new(secret, step.to_bytes(8, "big"), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    binary = int.from_bytes(digest[offset : offset + 4], "big") & 0x7FFFFFFF
    return f"{binary % (10**TOTP_DIGITS):0{TOTP_DIGITS}d}"


def verify_totp_code(
    secret: bytes,
    provided_code: str,
    *,
    now: int | None = None,
) -> int | None:
    """Verify 6-digit TOTP against current step T and previous step T-1 (never T+1).

    Returns matched totp_time_step or None.
    """
    if len(provided_code) != TOTP_DIGITS or not provided_code.isdigit():
        return None
    step_t = current_time_step(now)
    for candidate_step in (step_t, step_t - 1):
        expected = generate_totp_code(secret, candidate_step)
        if hmac.compare_digest(expected, provided_code):
            return candidate_step
    return None


def build_kiosk_qr_steps(
    secret: bytes,
    shop_slug: str,
    bot_username: str,
    *,
    now: int | None = None,
) -> list[KioskQrStep]:
    """Generate T, T+1, T+2 QR steps for ~60s Barista Kiosk Wi-Fi resilience."""
    step_t = current_time_step(now)
    steps: list[KioskQrStep] = []
    for s in (step_t, step_t + 1, step_t + 2):
        code = generate_totp_code(secret, s)
        valid_from = datetime.fromtimestamp(s * TOTP_PERIOD_SECONDS, tz=UTC)
        valid_until = datetime.fromtimestamp((s + 1) * TOTP_PERIOD_SECONDS, tz=UTC)
        url = f"https://t.me/{bot_username}?startapp=qr_{shop_slug}_{code}"
        steps.append(
            KioskQrStep(
                step=s,
                valid_from=valid_from,
                valid_until=valid_until,
                code=code,
                startapp_url=url,
            )
        )
    return steps
