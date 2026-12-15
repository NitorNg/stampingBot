from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
HEX_COLOR_PATTERN = re.compile(r"^#[0-9A-Fa-f]{6}$")


class ThemeSchema(BaseModel):
    bg_color: str = "#FAFAFA"
    card_color: str = "#111111"
    accent_color: str = "#E05A2B"
    text_color: str = "#FFFFFF"
    logo_url: str | None = None
    stamp_icon: str = "coffee"

    @field_validator("bg_color", "card_color", "accent_color", "text_color")
    @classmethod
    def _validate_hex_color(cls, v: str) -> str:
        if not HEX_COLOR_PATTERN.match(v):
            raise ValueError("Colors must be 6-digit hex codes like #111111")
        return v


class QuestConfigSchema(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    type: str = "google_maps_review"
    title: str = Field(min_length=1, max_length=120)
    description: str = ""
    url: str = Field(min_length=1)
    reward_stamps: int = Field(default=1, ge=1, le=5)
    min_visits: int = Field(default=2, ge=0)
    delay_seconds: int = Field(default=25, ge=5, le=300)
    enabled: bool = True


# ---------------------------------------------------------------------------
# Auth & User
# ---------------------------------------------------------------------------


class TelegramAuthRequest(BaseModel):
    init_data: str = Field(min_length=1)


class UserProfileOut(BaseModel):
    telegram_id: int
    username: str | None = None
    first_name: str | None = None
    bot_write_access: bool
    is_platform_admin: bool
    admin_shop_ids: list[uuid.UUID]


class AuthResponse(BaseModel):
    session_token: str
    expires_in: int
    user: UserProfileOut


class MagicLinkExchangeRequest(BaseModel):
    token: str = Field(min_length=1)


class WriteAccessRequest(BaseModel):
    granted: bool = True


class WriteAccessResponse(BaseModel):
    bot_write_access: bool


# ---------------------------------------------------------------------------
# Shop, Card, Tap, Wallet, Quests, Redemptions
# ---------------------------------------------------------------------------


class ShopSummaryOut(BaseModel):
    id: uuid.UUID
    slug: str
    name: str
    theme_json: dict[str, Any]
    stamps_required: int
    reward_title: str


class ShopDetailOut(ShopSummaryOut):
    quests_json: list[dict[str, Any]]
    burst_max_stamps: int
    burst_window_seconds: int
    cooldown_seconds: int
    is_active: bool
    created_at: datetime


class CardBalanceOut(BaseModel):
    stamps: int
    rewards_available: int
    total_stamps_earned: int
    verified_visits_count: int


class ActiveRedemptionOut(BaseModel):
    id: uuid.UUID
    shop_name: str
    reward_title: str
    verification_code: str
    created_at: datetime
    expires_at: datetime


class BindableShopOut(BaseModel):
    id: uuid.UUID
    name: str
    slug: str


class BindContextOut(BaseModel):
    can_bind: bool
    uid_hex: str | None = None
    shops: list[BindableShopOut] = Field(default_factory=list)


class TapRequest(BaseModel):
    init_data: str = Field(min_length=1)


class TapResponse(BaseModel):
    status: Literal[
        "STAMPED",
        "REWARD_EARNED",
        "ALREADY_CLAIMED",
        "EXPIRED_TAP",
        "BURST_LIMIT_REACHED",
        "COOLDOWN_ACTIVE",
        "CARD_UNASSIGNED",
    ]
    session_token: str
    retry_after_seconds: int | None = None
    shop: ShopSummaryOut | None = None
    card: CardBalanceOut | None = None
    active_redemption: ActiveRedemptionOut | None = None
    bind_context: BindContextOut | None = None


class WalletCardItemOut(BaseModel):
    shop: ShopSummaryOut
    card: CardBalanceOut
    active_redemption: ActiveRedemptionOut | None = None


class WalletResponse(BaseModel):
    cards: list[WalletCardItemOut]


class QuestStatusOut(BaseModel):
    id: str
    type: str
    title: str
    description: str
    url: str
    reward_stamps: int
    min_visits: int
    delay_seconds: int
    status: Literal["LOCKED", "AVAILABLE", "STARTED", "COMPLETED"]
    started_at: datetime | None = None


class ShopCardResponse(BaseModel):
    shop: ShopSummaryOut
    card: CardBalanceOut
    active_redemption: ActiveRedemptionOut | None = None
    quests: list[QuestStatusOut]


class QuestStartResponse(BaseModel):
    quest_id: str
    started_at: datetime
    delay_seconds: int


class QuestClaimResponse(BaseModel):
    status: Literal["STAMPED", "REWARD_EARNED"]
    card: CardBalanceOut


class RedeemResponse(BaseModel):
    redemption: ActiveRedemptionOut
    card: CardBalanceOut


# ---------------------------------------------------------------------------
# Barista Kiosk
# ---------------------------------------------------------------------------


class KioskShopOut(BaseModel):
    id: uuid.UUID
    slug: str
    name: str
    theme_json: dict[str, Any]


class KioskQrStepOut(BaseModel):
    valid_from: datetime
    valid_until: datetime
    startapp_url: str


class KioskRecentRedemptionOut(BaseModel):
    id: uuid.UUID
    verification_code: str
    reward_title: str
    created_at: datetime
    expires_at: datetime


class KioskStateResponse(BaseModel):
    shop: KioskShopOut
    server_time: datetime
    qr_steps: list[KioskQrStepOut]
    recent_redemptions: list[KioskRecentRedemptionOut]


# ---------------------------------------------------------------------------
# Merchant & Platform Admin
# ---------------------------------------------------------------------------


class MerchantShopListResponse(BaseModel):
    shops: list[ShopDetailOut]


class MerchantShopPatchRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    theme_json: ThemeSchema | None = None
    quests_json: list[QuestConfigSchema] | None = None
    stamps_required: int | None = Field(default=None, ge=1, le=50)
    reward_title: str | None = Field(default=None, min_length=1, max_length=120)
    burst_max_stamps: int | None = Field(default=None, ge=1, le=20)
    burst_window_seconds: int | None = Field(default=None, ge=10, le=600)
    cooldown_seconds: int | None = Field(default=None, ge=0, le=86400)


class ShopResponse(BaseModel):
    shop: ShopDetailOut


class RecentStampEventOut(BaseModel):
    id: uuid.UUID
    telegram_id: int
    source: str
    outcome: str
    stamps_delta: int
    triggered_reward: bool
    created_at: datetime


class AnalyticsResponse(BaseModel):
    taps_today: int
    taps_7d: int
    taps_30d: int
    unique_customers: int
    redemptions_30d: int
    recent_events: list[RecentStampEventOut]


class NfcCardOut(BaseModel):
    uid_hex: str
    shop_id: uuid.UUID | None = None
    status: str
    last_counter: int
    last_claimed_at: datetime | None = None
    batch_label: str | None = None
    created_at: datetime


class CardListResponse(BaseModel):
    cards: list[NfcCardOut]


class CardSingleResponse(BaseModel):
    card: NfcCardOut


class CardBindRequest(BaseModel):
    uid_hex: str = Field(min_length=14, max_length=14)


class KioskTokenOut(BaseModel):
    id: uuid.UUID
    label: str
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None
    created_at: datetime


class KioskTokenListResponse(BaseModel):
    tokens: list[KioskTokenOut]


class KioskTokenCreateRequest(BaseModel):
    label: str = Field(min_length=1, max_length=80)


class KioskTokenCreatedResponse(BaseModel):
    id: uuid.UUID
    label: str
    raw_token: str
    kiosk_url: str


class KioskTokenRevokedResponse(BaseModel):
    revoked: bool


class PlatformShopCreateRequest(BaseModel):
    slug: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    owner_telegram_id: int = Field(gt=0)
    stamps_required: int = Field(default=10, ge=1, le=50)
    reward_title: str = Field(default="Free Coffee", min_length=1, max_length=120)

    @field_validator("slug")
    @classmethod
    def _validate_slug(cls, v: str) -> str:
        slug = v.strip().lower()
        if not SLUG_PATTERN.match(slug):
            raise ValueError("slug must be lowercase alphanumeric with hyphens")
        return slug


# ---------------------------------------------------------------------------
# Dev-Only Mock Tap
# ---------------------------------------------------------------------------


class DevMockTapRequest(BaseModel):
    uid_hex: str = Field(min_length=14, max_length=14)
    counter: int = Field(ge=0, le=0xFFFFFF)
    telegram_id: int = Field(gt=0)
    username: str = "devcustomer"


class DevMockTapResponse(BaseModel):
    start_param: str
    tme_url: str
    init_data: str
