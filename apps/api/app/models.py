from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    Text,
    UniqueConstraint,
    desc,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Shop(Base):
    __tablename__ = "shops"
    __table_args__ = (
        CheckConstraint("stamps_required >= 1", name="ck_shops_stamps_required"),
        CheckConstraint("burst_max_stamps >= 1", name="ck_shops_burst_max_stamps"),
        CheckConstraint("burst_window_seconds >= 1", name="ck_shops_burst_window_seconds"),
        CheckConstraint("cooldown_seconds >= 0", name="ck_shops_cooldown_seconds"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    slug: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    theme_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    quests_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    stamps_required: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("10")
    )
    reward_title: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'Free Coffee'")
    )
    burst_max_stamps: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("4")
    )
    burst_window_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("60")
    )
    cooldown_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("7200")
    )
    totp_secret_enc: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    totp_secret_nonce: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    totp_kek_version: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("1")
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class User(Base):
    __tablename__ = "users"

    telegram_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    username: Mapped[str | None] = mapped_column(Text, nullable=True)
    first_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    bot_write_access: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    is_platform_admin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class ShopAdmin(Base):
    __tablename__ = "shop_admins"
    __table_args__ = (
        CheckConstraint("role IN ('owner', 'manager')", name="ck_shop_admins_role"),
        Index("idx_shop_admins_telegram_id", "telegram_id"),
    )

    shop_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shops.id", ondelete="CASCADE"), primary_key=True
    )
    telegram_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.telegram_id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class BaristaKioskToken(Base):
    __tablename__ = "barista_kiosk_tokens"
    __table_args__ = (
        Index(
            "idx_kiosk_tokens_shop",
            "shop_id",
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    shop_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shops.id", ondelete="CASCADE"), nullable=False
    )
    label: Mapped[str] = mapped_column(Text, nullable=False)
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.telegram_id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class MerchantMagicLink(Base):
    __tablename__ = "merchant_magic_links"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    telegram_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.telegram_id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class NfcCard(Base):
    __tablename__ = "nfc_cards"
    __table_args__ = (
        CheckConstraint(
            "status IN ('UNASSIGNED', 'ACTIVE', 'REVOKED')", name="ck_nfc_cards_status"
        ),
        CheckConstraint("last_counter >= 0", name="ck_nfc_cards_last_counter"),
        Index("idx_nfc_cards_shop_status", "shop_id", "status"),
    )

    uid_hex: Mapped[str] = mapped_column(CHAR(14), primary_key=True)
    shop_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shops.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'UNASSIGNED'")
    )
    meta_key_version: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'v1'")
    )
    file_read_key_enc: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    file_read_key_nonce: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    kek_version: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("1")
    )
    last_counter: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    last_claimed_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.telegram_id"), nullable=True
    )
    last_claimed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    batch_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class CardAssignment(Base):
    __tablename__ = "card_assignments"
    __table_args__ = (
        Index(
            "uq_card_assignments_active",
            "uid_hex",
            unique=True,
            postgresql_where=text("unassigned_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    uid_hex: Mapped[str] = mapped_column(
        CHAR(14), ForeignKey("nfc_cards.uid_hex", ondelete="CASCADE"), nullable=False
    )
    shop_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shops.id", ondelete="CASCADE"), nullable=False
    )
    assigned_by: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.telegram_id"), nullable=False
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    unassigned_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class LoyaltyBalance(Base):
    __tablename__ = "loyalty_balances"
    __table_args__ = (
        UniqueConstraint("shop_id", "telegram_id", name="uq_loyalty_balances_shop_user"),
        CheckConstraint("stamps >= 0", name="ck_loyalty_balances_stamps"),
        CheckConstraint("rewards_available >= 0", name="ck_loyalty_balances_rewards"),
        CheckConstraint("total_stamps_earned >= 0", name="ck_loyalty_balances_total_stamps"),
        CheckConstraint("verified_visits_count >= 0", name="ck_loyalty_balances_verified_visits"),
        CheckConstraint("burst_count >= 0", name="ck_loyalty_balances_burst_count"),
        Index("idx_loyalty_balances_telegram_id", "telegram_id", desc("updated_at")),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    shop_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shops.id", ondelete="CASCADE"), nullable=False
    )
    telegram_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.telegram_id", ondelete="CASCADE"), nullable=False
    )
    stamps: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    rewards_available: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    total_stamps_earned: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    verified_visits_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    burst_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    burst_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    last_stamped_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class StampEvent(Base):
    __tablename__ = "stamp_events"
    __table_args__ = (
        CheckConstraint("source IN ('nfc', 'totp_qr', 'quest')", name="ck_stamp_events_source"),
        CheckConstraint("stamps_delta >= 0", name="ck_stamp_events_delta"),
        CheckConstraint(
            "outcome IN ('STAMPED', 'REWARD_EARNED', 'COOLDOWN_ACTIVE', 'BURST_LIMIT_REACHED')",
            name="ck_stamp_events_outcome",
        ),
        Index(
            "uq_stamp_events_nfc_counter",
            "uid_hex",
            "nfc_counter",
            unique=True,
            postgresql_where=text("uid_hex IS NOT NULL AND nfc_counter IS NOT NULL"),
        ),
        Index("idx_stamp_events_shop_created", "shop_id", desc("created_at")),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    shop_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shops.id", ondelete="CASCADE"), nullable=False
    )
    telegram_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.telegram_id", ondelete="CASCADE"), nullable=False
    )
    source: Mapped[str] = mapped_column(Text, nullable=False)
    uid_hex: Mapped[str | None] = mapped_column(
        CHAR(14), ForeignKey("nfc_cards.uid_hex"), nullable=True
    )
    nfc_counter: Mapped[int | None] = mapped_column(Integer, nullable=True)
    totp_time_step: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    quest_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    stamps_delta: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    triggered_reward: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    outcome: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class TotpClaim(Base):
    __tablename__ = "totp_claims"
    __table_args__ = (
        UniqueConstraint(
            "shop_id", "telegram_id", "totp_time_step", name="uq_totp_claims_shop_user_step"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    shop_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shops.id", ondelete="CASCADE"), nullable=False
    )
    telegram_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.telegram_id", ondelete="CASCADE"), nullable=False
    )
    totp_time_step: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Redemption(Base):
    __tablename__ = "redemptions"
    __table_args__ = (
        Index("idx_redemptions_active_user", "shop_id", "telegram_id", desc("expires_at")),
        Index("idx_redemptions_barista_strip", "shop_id", desc("created_at")),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    shop_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shops.id", ondelete="CASCADE"), nullable=False
    )
    telegram_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.telegram_id", ondelete="CASCADE"), nullable=False
    )
    reward_title: Mapped[str] = mapped_column(Text, nullable=False)
    verification_code: Mapped[str] = mapped_column(CHAR(4), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class QuestClaim(Base):
    __tablename__ = "quest_claims"
    __table_args__ = (
        UniqueConstraint("shop_id", "telegram_id", "quest_id", name="uq_quest_claims_shop_user"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    shop_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shops.id", ondelete="CASCADE"), nullable=False
    )
    telegram_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.telegram_id", ondelete="CASCADE"), nullable=False
    )
    quest_id: Mapped[str] = mapped_column(Text, nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


ALL_TABLE_NAMES: tuple[str, ...] = (
    "shops",
    "users",
    "shop_admins",
    "barista_kiosk_tokens",
    "merchant_magic_links",
    "nfc_cards",
    "card_assignments",
    "loyalty_balances",
    "stamp_events",
    "totp_claims",
    "redemptions",
    "quest_claims",
)
