"""v2 languages: skill text translations awaiting (or past) native-speaker review

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "skill_translations",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("skill_id", sa.String(64), nullable=False),
        sa.Column("skill_version", sa.Integer, nullable=False),
        sa.Column("lang", sa.String(2), nullable=False),
        sa.Column("field", sa.String(128), nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending_review"),
        sa.Column("drafted_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("reviewed_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint(
            "skill_id", "skill_version", "lang", "field", name="uq_skill_translations_field"
        ),
        # Two-person rule in the database too: nobody reviews their own draft.
        sa.CheckConstraint(
            "reviewed_by IS NULL OR drafted_by IS NULL OR reviewed_by <> drafted_by",
            name="ck_skill_translations_not_self_reviewed",
        ),
        sa.CheckConstraint(
            "status IN ('pending_review', 'reviewed', 'rejected')",
            name="ck_skill_translations_status",
        ),
        sa.CheckConstraint("lang IN ('ml', 'te', 'kn')", name="ck_skill_translations_lang"),
    )
    op.create_index("ix_skill_translations_skill_id", "skill_translations", ["skill_id"])
    op.create_index("ix_skill_translations_status", "skill_translations", ["status"])


def downgrade() -> None:
    op.drop_index("ix_skill_translations_status", table_name="skill_translations")
    op.drop_index("ix_skill_translations_skill_id", table_name="skill_translations")
    op.drop_table("skill_translations")
