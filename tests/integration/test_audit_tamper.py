"""The audit log really is tamper-evident, against someone who can edit the database (K-07).

Two things are shown on the live database, not on in-memory events:

* the API's own role cannot switch the append-only triggers off, rewrite, or delete a row;
* an attacker who DOES get the owner login, switches the trigger off, edits a row and switches
  it back on, is caught by ``verify`` (the row's hash no longer matches), and one who cuts the
  newest rows off is caught by the published head hashes.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import errors
from psycopg.types.json import Jsonb

from kural.core.errors import AuditChainError
from tests.integration.conftest import ENV, owner_dsn

pytestmark = pytest.mark.integration


def _api_dsn() -> str:
    return ENV["DATABASE_URL"].replace("+asyncpg", "")


def _verify(anchors: list[Any] | None = None) -> int:
    from kural.audit.store import DbAudit
    from kural.db.session import sessionmaker

    return asyncio.run(DbAudit(sessionmaker(), ENV["AUDIT_PEPPER"].encode()).verify(anchors or ()))


def _some_seq(c: psycopg.Connection[Any]) -> int:
    row = c.execute("SELECT seq FROM audit_log WHERE detail <> '{}'::jsonb ORDER BY seq LIMIT 1")
    found = row.fetchone()
    if found is None:  # not every log has a detail row yet; any row will do for a payload edit
        found = c.execute("SELECT seq FROM audit_log ORDER BY seq LIMIT 1").fetchone()
    assert found is not None, "the log is empty: run after the other integration tests"
    return int(found[0])


def test_the_api_role_cannot_switch_off_or_rewrite_the_log(client: Any, auth: Any) -> None:
    with psycopg.connect(_api_dsn(), autocommit=True) as c:
        for sql in (
            "ALTER TABLE audit_log DISABLE TRIGGER USER",
            "ALTER TABLE audit_log DISABLE TRIGGER ALL",
            "DROP TRIGGER audit_log_no_update_delete ON audit_log",
            "UPDATE audit_log SET actor = 'x' WHERE seq = 1",
            "DELETE FROM audit_log WHERE seq = 1",
            "TRUNCATE audit_log",
        ):
            with pytest.raises(
                (errors.InsufficientPrivilege, errors.UndefinedObject, errors.WrongObjectType)
            ):
                c.execute(sql)  # type: ignore[arg-type]
        # ...while appending and reading, all it needs, still work.
        assert c.execute("SELECT count(*) FROM audit_log").fetchone()[0] > 0  # type: ignore[index]


def test_an_edited_detail_is_caught_even_when_the_trigger_was_switched_off(
    client: Any, auth: Any
) -> None:
    assert _verify() > 0  # honest log: verifies
    with psycopg.connect(owner_dsn(), autocommit=True) as o:
        seq = _some_seq(o)
        before = o.execute("SELECT detail FROM audit_log WHERE seq = %s", (seq,)).fetchone()
        assert before is not None
        o.execute("ALTER TABLE audit_log DISABLE TRIGGER USER")
        try:
            o.execute(
                "UPDATE audit_log SET detail = detail || '{\"tampered\": true}'::jsonb "
                "WHERE seq = %s",
                (seq,),
            )
            with pytest.raises(AuditChainError, match=f"hash mismatch at seq {seq}"):
                _verify()
        finally:
            # put the row back and the triggers on, so the rest of the suite sees a clean log
            o.execute("UPDATE audit_log SET detail = %s WHERE seq = %s", (Jsonb(before[0]), seq))
            o.execute("ALTER TABLE audit_log ENABLE TRIGGER USER")
    assert _verify() > 0


def test_a_cut_off_tail_is_caught_by_the_published_head(
    client: Any, auth: Any, tmp_path: Path
) -> None:
    from kural.audit.anchor import publish_head, read_anchors
    from kural.db.session import sessionmaker

    anchor_file = tmp_path / "heads.jsonl"
    head = asyncio.run(publish_head(sessionmaker(), anchor_file))
    assert head is not None
    anchors = read_anchors(anchor_file)
    assert [a.seq for a in anchors] == [head.seq]
    assert _verify(anchors) >= head.seq  # untouched: fine

    # A claimed longer history than the log holds (what a cut tail looks like to the check).
    from kural.audit.chain import Anchor

    with pytest.raises(AuditChainError, match="published"):
        _verify([*anchors, Anchor(seq=head.seq + 1, hash="0" * 64)])
    # And rewritten history under the same seq number differs from what was published.
    with pytest.raises(AuditChainError, match="published"):
        _verify([Anchor(seq=head.seq, hash="f" * 64)])
