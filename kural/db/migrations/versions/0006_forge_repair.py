"""forge + repair: recording start URL, repair queue status index

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("forge_recordings", sa.Column("start_url", sa.String(500), nullable=True))
    op.create_index("ix_repair_queue_status", "repair_queue", ["status"])
    op.create_index("ix_skills_status", "skills", ["status"])


def downgrade() -> None:
    op.drop_index("ix_skills_status", table_name="skills")
    op.drop_index("ix_repair_queue_status", table_name="repair_queue")
    op.drop_column("forge_recordings", "start_url")
