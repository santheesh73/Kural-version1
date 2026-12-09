"""v2 channels: channel identities, phone PINs, channel message metadata, usage quotas

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def _ts(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "channel_identities",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("channel_ref_hash", sa.String(64), nullable=False),
        sa.Column("verification_method", sa.String(24), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="active"),
        _ts("verified_at"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        _ts("revoked_at", nullable=True),
    )
    op.create_index("ix_channel_identities_user_id", "channel_identities", ["user_id"])
    # One active account per channel address (a number can't be linked to two people).
    op.create_index(
        "uq_channel_identities_active",
        "channel_identities",
        ["channel", "channel_ref_hash"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_table(
        "phone_pins",
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("pin_hash", sa.Text(), nullable=False),
        sa.Column("failed_attempts", sa.Integer(), nullable=False, server_default="0"),
        _ts("locked_until", nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_table(
        "channel_messages",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("channel_ref_hash", sa.String(64), nullable=False),
        sa.Column("direction", sa.String(3), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("language", sa.String(2), nullable=True),
        sa.Column("content_ref", sa.String(128), nullable=True),
        sa.Column("provider_msg_hash", sa.String(64), nullable=True, unique=True),
        sa.Column(
            "received_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        _ts("expires_at"),
    )
    op.create_index("ix_channel_messages_user_id", "channel_messages", ["user_id"])
    op.create_index("ix_channel_messages_expires_at", "channel_messages", ["expires_at"])
    op.create_table(
        "usage_quotas",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("scope", sa.String(32), nullable=False),
        sa.Column("channel", sa.String(16), nullable=False, server_default="any"),
        _ts("period_start"),
        sa.Column("used", sa.BigInteger(), nullable=False, server_default="0"),
        sa.UniqueConstraint("user_id", "scope", "channel", "period_start"),
    )
    op.create_index("ix_usage_quotas_user_id", "usage_quotas", ["user_id"])


def downgrade() -> None:
    op.drop_table("usage_quotas")
    op.drop_table("channel_messages")
    op.drop_table("phone_pins")
    op.drop_index("uq_channel_identities_active", table_name="channel_identities")
    op.drop_table("channel_identities")
