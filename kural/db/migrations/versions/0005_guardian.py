"""guardian: pairing state, push subscription, request kind

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("guardians", sa.Column("contact_last4", sa.String(length=4), nullable=True))
    op.add_column(
        "guardians", sa.Column("pairing_expires_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "guardians",
        sa.Column("pairing_attempts", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("guardians", sa.Column("push_ciphertext", sa.Text(), nullable=True))
    op.add_column(
        "guardians", sa.Column("lang", sa.String(length=2), nullable=False, server_default="ta")
    )
    op.add_column(
        "guardian_requests",
        sa.Column("kind", sa.String(length=16), nullable=False, server_default="approve"),
    )
    op.create_index("ix_guardian_requests_status", "guardian_requests", ["status"])


def downgrade() -> None:
    op.drop_index("ix_guardian_requests_status", "guardian_requests")
    op.drop_column("guardian_requests", "kind")
    for c in ("lang", "push_ciphertext", "pairing_attempts", "pairing_expires_at", "contact_last4"):
        op.drop_column("guardians", c)
