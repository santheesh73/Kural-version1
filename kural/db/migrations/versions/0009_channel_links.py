"""v2 Phase 3: last 4 digits of a linked channel address (for the Channels screen).

Revision ID: 0009
Revises: 0008
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("channel_identities", sa.Column("ref_last4", sa.String(4), nullable=True))


def downgrade() -> None:
    op.drop_column("channel_identities", "ref_last4")
