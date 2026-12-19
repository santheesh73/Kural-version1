"""K-14: phone PIN locks back off, and the helper hears about one attack once.

Revision ID: 0017
Revises: 0016

Two columns on ``phone_pins``: ``lock_strikes`` (consecutive locks; each lock lasts longer
than the one before) and ``helper_notified_at`` (so a long attack is one message, not one
per lock). Existing rows start at 0 / never notified; no PIN hash changes.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "phone_pins",
        sa.Column("lock_strikes", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "phone_pins", sa.Column("helper_notified_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("phone_pins", "helper_notified_at")
    op.drop_column("phone_pins", "lock_strikes")
