"""v2 Phase 9: explore runs and accessibility reports.

Revision ID: 0014
Revises: 0013
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def _now() -> sa.Column[sa.DateTime]:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def _json(name: str) -> sa.Column[JSONB]:
    return sa.Column(name, JSONB, nullable=False, server_default=sa.text("'[]'::jsonb"))


def upgrade() -> None:
    op.create_table(
        "a11y_reports",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("host", sa.String(253), nullable=False),
        sa.Column("url_path", sa.String(200), nullable=False),
        sa.Column("trigger", sa.String(16), nullable=False),
        sa.Column("skill_id", sa.String(64)),
        _json("violations"),
        sa.Column("snapshot", sa.Text, nullable=False, server_default=""),
        sa.Column("axe_ran", sa.Boolean, nullable=False, server_default=sa.false()),
        _now(),
    )
    op.create_index("ix_a11y_reports_host", "a11y_reports", ["host"])
    op.create_table(
        "explore_runs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("run_id", UUID(as_uuid=True), sa.ForeignKey("runs.id"), nullable=False),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id")),
        sa.Column("origin", sa.String(260), nullable=False),
        _json("topics"),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        _json("steps"),
        _json("facts"),
        _json("refused"),
        sa.Column("report_id", UUID(as_uuid=True), sa.ForeignKey("a11y_reports.id")),
        _now(),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("run_id"),
    )
    op.create_index("ix_explore_runs_user_id", "explore_runs", ["user_id"])
    op.create_index("ix_explore_runs_status", "explore_runs", ["status"])


def downgrade() -> None:
    op.drop_table("explore_runs")
    op.drop_table("a11y_reports")
