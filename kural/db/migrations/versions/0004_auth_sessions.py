"""auth: refresh-token families, device keys, user tombstones

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("login_phone_hash", sa.String(length=64), nullable=True))
    op.create_unique_constraint("uq_users_login_phone_hash", "users", ["login_phone_hash"])
    op.add_column("devices", sa.Column("key_hash", sa.String(length=64), nullable=True))
    op.add_column("devices", sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("devices", sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_devices_key_hash", "devices", ["key_hash"])
    op.add_column("sessions", sa.Column("family_id", sa.UUID(), nullable=True))
    op.add_column("sessions", sa.Column("refresh_hash", sa.String(length=64), nullable=True))
    op.add_column("sessions", sa.Column("csrf_hash", sa.String(length=64), nullable=True))
    op.add_column("sessions", sa.Column("auth_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("sessions", sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_sessions_family_id", "sessions", ["family_id"])
    op.create_unique_constraint("uq_sessions_refresh_hash", "sessions", ["refresh_hash"])


def downgrade() -> None:
    op.drop_constraint("uq_sessions_refresh_hash", "sessions")
    op.drop_index("ix_sessions_family_id", "sessions")
    for c in ("rotated_at", "auth_at", "csrf_hash", "refresh_hash", "family_id"):
        op.drop_column("sessions", c)
    op.drop_index("ix_devices_key_hash", "devices")
    for c in ("revoked_at", "last_seen_at", "key_hash"):
        op.drop_column("devices", c)
    op.drop_constraint("uq_users_login_phone_hash", "users")
    op.drop_column("users", "login_phone_hash")
    op.drop_column("users", "deleted_at")
