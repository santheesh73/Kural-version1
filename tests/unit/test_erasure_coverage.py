"""Account erasure decides about every column that points at a user (audit K-13)."""

from __future__ import annotations

from kural.consent.deletion import ERASED, KEPT
from kural.db.models import Base


def _user_links() -> set[str]:
    return {
        f"{t.name}.{c.name}"
        for t in Base.metadata.tables.values()
        for c in t.columns
        for fk in c.foreign_keys
        if fk.column.table.name == "users"
    }


def test_every_user_linked_column_is_erased_or_kept_with_a_reason() -> None:
    undecided = _user_links() - set(ERASED) - set(KEPT)
    assert not undecided, (
        f"{sorted(undecided)} point at a user but erase_user() neither clears them nor lists "
        "them in KEPT with a reason (kural/consent/deletion.py)"
    )


def test_the_lists_name_real_columns_and_do_not_overlap() -> None:
    links = _user_links()
    assert set(ERASED) <= links, f"unknown: {sorted(set(ERASED) - links)}"
    assert set(KEPT) <= links, f"unknown: {sorted(set(KEPT) - links)}"
    assert not set(ERASED) & set(KEPT)
    assert all(v.strip() for v in (*ERASED.values(), *KEPT.values()))


def test_a_contributors_recordings_are_erased() -> None:
    assert "forge_recordings.author_id" in ERASED


def test_the_maintenance_role_may_delete_the_recordings() -> None:
    from kural.db.roles import MAINT

    assert "DELETE" in {p for p, _c in MAINT.grants["forge_recordings"]}
