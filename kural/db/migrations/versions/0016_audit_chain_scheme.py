"""K-07: audit rows say how their hash was made (1 = unkeyed legacy, 2 = keyed).

Revision ID: 0016
Revises: 0015

Rows already in the table were hashed without a key and stay `scheme = 1` (the column default);
the application writes every new row as `scheme = 2`. The append-only triggers are untouched:
adding a column with a constant default rewrites no row.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "audit_log",
        sa.Column("scheme", sa.SmallInteger(), nullable=False, server_default="1"),
    )


def downgrade() -> None:
    op.drop_column("audit_log", "scheme")
