"""K-01: the maintenance login can clear `users.is_admin` (account erasure) but never set it.

Revision ID: 0015
Revises: 0014

Account erasure anonymises a user in place and must clear the admin flag, so the
maintenance role has UPDATE on that column. A column grant cannot say "only to false", so
this trigger does: a compromised maintenance process cannot make anyone an admin.
"""

from __future__ import annotations

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION users_no_privilege_grant() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF current_user = 'kural_maint' AND NEW.is_admin AND NOT OLD.is_admin THEN
                RAISE EXCEPTION 'the maintenance role may not grant admin' USING ERRCODE = '42501';
            END IF;
            RETURN NEW;
        END $$
        """
    )
    op.execute(
        "CREATE TRIGGER users_no_privilege_grant BEFORE UPDATE OF is_admin ON users "
        "FOR EACH ROW EXECUTE FUNCTION users_no_privilege_grant()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER users_no_privilege_grant ON users")
    op.execute("DROP FUNCTION users_no_privilege_grant()")
