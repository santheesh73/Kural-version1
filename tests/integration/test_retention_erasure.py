"""The retention sweep and account erasure reach the rows the audit found they missed
(K-12, K-13), under the real database roles."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import psycopg
import pytest
from psycopg import errors

from tests.integration.conftest import ENV, owner_dsn

pytestmark = pytest.mark.integration


def _api() -> str:
    return ENV["DATABASE_URL"].replace("+asyncpg", "")


def _maint(stack: dict[str, Any]) -> str:
    u = urlsplit(stack["proc_envs"]["maintenance"]["DATABASE_URL"].replace("+asyncpg", ""))
    return f"postgresql://{u.username}:{u.password}@{u.hostname}:{u.port}{u.path}"


def _user(c: psycopg.Connection[Any], name: str) -> uuid.UUID:
    row = c.execute(
        "INSERT INTO users (id, display_name, lang, is_admin) "
        "VALUES (gen_random_uuid(), %s, 'ta', false) RETURNING id",
        (name,),
    ).fetchone()
    assert row is not None
    return row[0]  # type: ignore[no-any-return]


def test_the_sweep_removes_expired_login_records_and_keeps_live_ones(
    client: Any, stack: dict[str, Any]
) -> None:
    from kural.core.config import get_settings
    from kural.executor import tasks

    get_settings.cache_clear()
    tag = uuid.uuid4().hex[:8]
    with psycopg.connect(owner_dsn(), autocommit=True) as c:
        uid = _user(c, f"k12-{tag}")
        # sessions: one long expired, one live
        for label, delta in (("old", "- interval '3 days'"), ("live", "+ interval '3 days'")):
            c.execute(
                "INSERT INTO sessions (id, user_id, created_at, expires_at, refresh_hash) "
                f"VALUES (gen_random_uuid(), %s, now(), now() {delta}, %s)",
                (uid, f"{label}-{tag}"),
            )
        # OTP attempts: expired and free, expired but still locking the contact out, live
        for label, expires, locked in (
            ("free", "now() - interval '2 days'", "NULL"),
            ("locked", "now() - interval '2 days'", "now() + interval '1 hour'"),
            ("live", "now() + interval '5 minutes'", "NULL"),
        ):
            c.execute(
                "INSERT INTO otp_attempts (id, contact_hash, code_hash, attempts, created_at, "
                "expires_at, locked_until) "
                f"VALUES (gen_random_uuid(), %s, 'x', 0, now(), {expires}, {locked})",
                (f"{label}-{tag}",),
            )
    asyncio.run(tasks.purge_expired())
    with psycopg.connect(owner_dsn()) as c:
        sessions = {
            r[0] for r in c.execute("SELECT refresh_hash FROM sessions WHERE user_id = %s", (uid,))
        }
        otp = {
            r[0]
            for r in c.execute(
                "SELECT contact_hash FROM otp_attempts WHERE contact_hash LIKE %s", (f"%-{tag}",)
            )
        }
        c.execute("DELETE FROM sessions WHERE user_id = %s", (uid,))
        c.execute("DELETE FROM otp_attempts WHERE contact_hash LIKE %s", (f"%-{tag}",))
        c.commit()
    assert sessions == {f"live-{tag}"}
    assert otp == {f"locked-{tag}", f"live-{tag}"}


def test_the_maintenance_role_can_run_the_sweep_but_not_read_session_secrets(
    stack: dict[str, Any],
) -> None:
    with psycopg.connect(_maint(stack), autocommit=True) as c:
        # exactly what purge_expired() sends (K-12): needs DELETE and SELECT on the WHERE columns
        c.execute("DELETE FROM sessions WHERE expires_at < now()")
        c.execute("DELETE FROM guardian_requests WHERE expires_at < now() - interval '7 days'")
        c.execute(
            "DELETE FROM otp_attempts WHERE expires_at < now() "
            "AND (locked_until IS NULL OR locked_until < now())"
        )
        with pytest.raises(errors.InsufficientPrivilege):
            c.execute("SELECT refresh_hash FROM sessions LIMIT 1")
        with pytest.raises(errors.InsufficientPrivilege):
            c.execute("SELECT csrf_hash FROM sessions LIMIT 1")


def test_erasing_a_contributor_removes_their_recordings(client: Any) -> None:
    from kural.consent import deletion, service
    from kural.db.session import sessionmaker

    with psycopg.connect(owner_dsn(), autocommit=True) as c:
        uid = _user(c, "k13-contrib")
        other = _user(c, "k13-other")
        for who in (uid, uid, other):
            c.execute(
                "INSERT INTO forge_recordings "
                "(id, author_id, target_host, steps, status, created_at) VALUES "
                "(gen_random_uuid(), %s, 'practice.kural.local', '[]'::jsonb, 'recording', now())",
                (who,),
            )

    async def erase() -> dict[str, int]:
        async with sessionmaker()() as s, s.begin():
            job = await service.request_deletion(s, uid)
            await s.flush()
            return await deletion.erase_user(s, job.id, datetime.now(UTC))

    counts = client.portal.call(erase)
    assert counts["forge_recordings"] == 2
    with psycopg.connect(owner_dsn(), autocommit=True) as c:
        mine = c.execute("SELECT count(*) FROM forge_recordings WHERE author_id = %s", (uid,))
        theirs = c.execute("SELECT count(*) FROM forge_recordings WHERE author_id = %s", (other,))
        assert mine.fetchone() == (0,)
        assert theirs.fetchone() == (1,)  # someone else's recording is untouched
        c.execute("DELETE FROM forge_recordings WHERE author_id = %s", (other,))
        c.execute("DELETE FROM users WHERE id = %s", (other,))
