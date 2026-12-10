"""v2 Phase 8: Forge community (roles, submissions, reviews, reports, translation reviews).

Revision ID: 0013
Revises: 0012
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def _now() -> sa.Column[sa.DateTime]:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def _user(name: str, nullable: bool = True) -> sa.Column[UUID]:
    return sa.Column(name, UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "forge_contributors",
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("handle", sa.String(32), nullable=False, unique=True),
        sa.Column("languages", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        _now(),
    )
    op.create_table(
        "forge_roles",
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("role", sa.String(16), primary_key=True),
        _user("granted_by"),
        sa.Column(
            "granted_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_table(
        "forge_submissions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("skill_id", sa.String(64), nullable=False),
        sa.Column("skill_version", sa.Integer, nullable=False),
        _user("author_id"),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("fixtures", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("test_inputs", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("note", sa.Text, nullable=False, server_default=""),
        sa.Column("minutes_claimed", sa.Integer, nullable=False, server_default="0"),
        sa.Column("pii_findings", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("risk", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("test_report", JSONB),
        _user("signed_by"),
        sa.Column("signed_at", sa.DateTime(timezone=True)),
        _now(),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_forge_submissions_skill_id", "forge_submissions", ["skill_id"])
    op.create_index("ix_forge_submissions_author_id", "forge_submissions", ["author_id"])
    op.create_index("ix_forge_submissions_status", "forge_submissions", ["status"])
    op.create_table(
        "forge_reviews",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "submission_id",
            UUID(as_uuid=True),
            sa.ForeignKey("forge_submissions.id"),
            nullable=False,
        ),
        _user("reviewer_id"),
        sa.Column("verdict", sa.String(16), nullable=False),
        sa.Column("checklist", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("minutes_confirmed", sa.Integer),
        sa.Column("note", sa.Text, nullable=False, server_default=""),
        _now(),
    )
    op.create_index("ix_forge_reviews_submission_id", "forge_reviews", ["submission_id"])
    op.create_index("ix_forge_reviews_reviewer_id", "forge_reviews", ["reviewer_id"])
    op.create_table(
        "forge_reports",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("skill_id", sa.String(64), nullable=False),
        sa.Column("skill_version", sa.Integer),
        _user("reporter_id"),
        sa.Column("reason", sa.String(24), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("resolution", sa.String(24)),
        _user("resolved_by"),
        _now(),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_forge_reports_skill_id", "forge_reports", ["skill_id"])
    op.create_index("ix_forge_reports_status", "forge_reports", ["status"])
    op.create_table(
        "translation_reviews",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("lang", sa.String(2), nullable=False),
        sa.Column("entry", sa.String(96), nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("text_sha", sa.String(64), nullable=False),
        _user("reviewer_id"),
        sa.Column("verdict", sa.String(8), nullable=False),
        _now(),
    )
    for col in ("lang", "entry", "text_sha", "reviewer_id"):
        op.create_index(f"ix_translation_reviews_{col}", "translation_reviews", [col])


def downgrade() -> None:
    for t in (
        "translation_reviews",
        "forge_reports",
        "forge_reviews",
        "forge_submissions",
        "forge_roles",
        "forge_contributors",
    ):
        op.drop_table(t)
