"""Every table with an expiry column is swept, or says why not (audit K-12)."""

from __future__ import annotations

from kural.db.models import Base
from kural.executor.tasks import EXPIRY_NOT_SWEPT, SWEPT_TABLES

_EXPIRY_NAMES = ("expires_at", "retention_until", "pairing_expires_at")


def _tables_with_an_expiry() -> set[str]:
    return {
        t.name for t in Base.metadata.tables.values() if any(c.name in _EXPIRY_NAMES for c in t.c)
    }


def test_every_expiry_table_is_swept_or_explained() -> None:
    expiring = _tables_with_an_expiry()
    undecided = expiring - SWEPT_TABLES - set(EXPIRY_NOT_SWEPT)
    assert not undecided, (
        f"{sorted(undecided)} have an expiry column but are neither purged in purge_expired() "
        "nor listed in EXPIRY_NOT_SWEPT with a reason"
    )


def test_the_lists_name_real_tables_and_do_not_overlap() -> None:
    expiring = _tables_with_an_expiry()
    assert expiring >= SWEPT_TABLES, f"not expiring tables: {sorted(SWEPT_TABLES - expiring)}"
    assert set(EXPIRY_NOT_SWEPT) <= expiring
    assert not SWEPT_TABLES & set(EXPIRY_NOT_SWEPT)
    assert all(reason.strip() for reason in EXPIRY_NOT_SWEPT.values())


def test_the_maintenance_role_may_delete_what_the_sweep_deletes() -> None:
    # A DELETE needs DELETE on the table, and SELECT on the columns its WHERE reads.
    from kural.db.roles import MAINT

    grants = MAINT.grants
    for table in SWEPT_TABLES:
        assert table in grants, f"kural_maint has no grant on {table}"
        privs = {p for p, _cols in grants[table]}
        assert "DELETE" in privs and "SELECT" in privs, table
    session_select = next(cols for p, cols in grants["sessions"] if p == "SELECT")
    assert session_select is not None and "expires_at" in session_select
