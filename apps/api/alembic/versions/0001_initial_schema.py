"""Initial 12-table schema with constraints, partial unique indexes, and default-deny RLS.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-14
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None

ALL_TABLES = (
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


def upgrade() -> None:
    op.create_table(
        "shops",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("slug", sa.Text(), nullable=False, unique=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "theme_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "quests_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("stamps_required", sa.Integer(), nullable=False, server_default=sa.text("10")),
        sa.Column(
            "reward_title", sa.Text(), nullable=False, server_default=sa.text("'Free Coffee'")
        ),
        sa.Column("burst_max_stamps", sa.Integer(), nullable=False, server_default=sa.text("4")),
        sa.Column(
            "burst_window_seconds", sa.Integer(), nullable=False, server_default=sa.text("60")
        ),
        sa.Column(
            "cooldown_seconds", sa.Integer(), nullable=False, server_default=sa.text("7200")
        ),
        sa.Column("totp_secret_enc", sa.LargeBinary(), nullable=False),
        sa.Column("totp_secret_nonce", sa.LargeBinary(), nullable=False),
        sa.Column(
            "totp_kek_version", sa.SmallInteger(), nullable=False, server_default=sa.text("1")
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("stamps_required >= 1", name="ck_shops_stamps_required"),
        sa.CheckConstraint("burst_max_stamps >= 1", name="ck_shops_burst_max_stamps"),
        sa.CheckConstraint("burst_window_seconds >= 1", name="ck_shops_burst_window_seconds"),
        sa.CheckConstraint("cooldown_seconds >= 0", name="ck_shops_cooldown_seconds"),
    )

    op.create_table(
        "users",
        sa.Column("telegram_id", sa.BigInteger(), primary_key=True),
        sa.Column("username", sa.Text(), nullable=True),
        sa.Column("first_name", sa.Text(), nullable=True),
        sa.Column("last_name", sa.Text(), nullable=True),
        sa.Column(
            "bot_write_access", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "is_platform_admin", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    op.create_table(
        "shop_admins",
        sa.Column(
            "shop_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("shops.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "telegram_id",
            sa.BigInteger(),
            sa.ForeignKey("users.telegram_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("role IN ('owner', 'manager')", name="ck_shop_admins_role"),
    )
    op.create_index("idx_shop_admins_telegram_id", "shop_admins", ["telegram_id"])

    op.create_table(
        "barista_kiosk_tokens",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "shop_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("shops.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("token_hash", sa.Text(), nullable=False, unique=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by",
            sa.BigInteger(),
            sa.ForeignKey("users.telegram_id"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "idx_kiosk_tokens_shop",
        "barista_kiosk_tokens",
        ["shop_id"],
        postgresql_where=sa.text("revoked_at IS NULL"),
    )

    op.create_table(
        "merchant_magic_links",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "telegram_id",
            sa.BigInteger(),
            sa.ForeignKey("users.telegram_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.Text(), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    op.create_table(
        "nfc_cards",
        sa.Column("uid_hex", sa.CHAR(14), primary_key=True),
        sa.Column(
            "shop_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("shops.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'UNASSIGNED'")),
        sa.Column(
            "meta_key_version", sa.Text(), nullable=False, server_default=sa.text("'v1'")
        ),
        sa.Column("file_read_key_enc", sa.LargeBinary(), nullable=False),
        sa.Column("file_read_key_nonce", sa.LargeBinary(), nullable=False),
        sa.Column("kek_version", sa.SmallInteger(), nullable=False, server_default=sa.text("1")),
        sa.Column("last_counter", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "last_claimed_by",
            sa.BigInteger(),
            sa.ForeignKey("users.telegram_id"),
            nullable=True,
        ),
        sa.Column("last_claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("batch_label", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "status IN ('UNASSIGNED', 'ACTIVE', 'REVOKED')", name="ck_nfc_cards_status"
        ),
        sa.CheckConstraint("last_counter >= 0", name="ck_nfc_cards_last_counter"),
    )
    op.create_index("idx_nfc_cards_shop_status", "nfc_cards", ["shop_id", "status"])

    op.create_table(
        "card_assignments",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "uid_hex",
            sa.CHAR(14),
            sa.ForeignKey("nfc_cards.uid_hex", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "shop_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("shops.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "assigned_by",
            sa.BigInteger(),
            sa.ForeignKey("users.telegram_id"),
            nullable=False,
        ),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("unassigned_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "uq_card_assignments_active",
        "card_assignments",
        ["uid_hex"],
        unique=True,
        postgresql_where=sa.text("unassigned_at IS NULL"),
    )

    op.create_table(
        "loyalty_balances",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "shop_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("shops.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "telegram_id",
            sa.BigInteger(),
            sa.ForeignKey("users.telegram_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("stamps", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("rewards_available", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "total_stamps_earned", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column(
            "verified_visits_count", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column("burst_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("burst_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_stamped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("shop_id", "telegram_id", name="uq_loyalty_balances_shop_user"),
        sa.CheckConstraint("stamps >= 0", name="ck_loyalty_balances_stamps"),
        sa.CheckConstraint("rewards_available >= 0", name="ck_loyalty_balances_rewards"),
        sa.CheckConstraint("total_stamps_earned >= 0", name="ck_loyalty_balances_total_stamps"),
        sa.CheckConstraint(
            "verified_visits_count >= 0", name="ck_loyalty_balances_verified_visits"
        ),
        sa.CheckConstraint("burst_count >= 0", name="ck_loyalty_balances_burst_count"),
    )
    op.create_index(
        "idx_loyalty_balances_telegram_id",
        "loyalty_balances",
        ["telegram_id", sa.text("updated_at DESC")],
    )

    op.create_table(
        "stamp_events",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "shop_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("shops.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "telegram_id",
            sa.BigInteger(),
            sa.ForeignKey("users.telegram_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("uid_hex", sa.CHAR(14), sa.ForeignKey("nfc_cards.uid_hex"), nullable=True),
        sa.Column("nfc_counter", sa.Integer(), nullable=True),
        sa.Column("totp_time_step", sa.BigInteger(), nullable=True),
        sa.Column("quest_id", sa.Text(), nullable=True),
        sa.Column("stamps_delta", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column(
            "triggered_reward", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("source IN ('nfc', 'totp_qr', 'quest')", name="ck_stamp_events_source"),
        sa.CheckConstraint("stamps_delta >= 0", name="ck_stamp_events_delta"),
        sa.CheckConstraint(
            "outcome IN ('STAMPED', 'REWARD_EARNED', 'COOLDOWN_ACTIVE', 'BURST_LIMIT_REACHED')",
            name="ck_stamp_events_outcome",
        ),
    )
    op.create_index(
        "uq_stamp_events_nfc_counter",
        "stamp_events",
        ["uid_hex", "nfc_counter"],
        unique=True,
        postgresql_where=sa.text("uid_hex IS NOT NULL AND nfc_counter IS NOT NULL"),
    )
    op.create_index(
        "idx_stamp_events_shop_created",
        "stamp_events",
        ["shop_id", sa.text("created_at DESC")],
    )

    op.create_table(
        "totp_claims",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "shop_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("shops.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "telegram_id",
            sa.BigInteger(),
            sa.ForeignKey("users.telegram_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("totp_time_step", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "shop_id", "telegram_id", "totp_time_step", name="uq_totp_claims_shop_user_step"
        ),
    )

    op.create_table(
        "redemptions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "shop_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("shops.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "telegram_id",
            sa.BigInteger(),
            sa.ForeignKey("users.telegram_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("reward_title", sa.Text(), nullable=False),
        sa.Column("verification_code", sa.CHAR(4), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "idx_redemptions_active_user",
        "redemptions",
        ["shop_id", "telegram_id", sa.text("expires_at DESC")],
    )
    op.create_index(
        "idx_redemptions_barista_strip",
        "redemptions",
        ["shop_id", sa.text("created_at DESC")],
    )

    op.create_table(
        "quest_claims",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "shop_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("shops.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "telegram_id",
            sa.BigInteger(),
            sa.ForeignKey("users.telegram_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("quest_id", sa.Text(), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("shop_id", "telegram_id", "quest_id", name="uq_quest_claims_shop_user"),
    )

    # Enable default-deny Row Level Security on every table for Supabase PostgREST safety.
    for table_name in ALL_TABLES:
        op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY;")


def downgrade() -> None:
    for table_name in reversed(ALL_TABLES):
        op.drop_table(table_name)
