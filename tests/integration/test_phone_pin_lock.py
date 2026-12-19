"""Phone PIN locks (K-14), against the real database and the real hash.

The lock stays per account (docs/channels.md, "Why per account": the caller number is what a
spoofer copies, so it cannot tell attacker from owner). What is bounded instead:

* the first lock is short, and each lock in a row lasts twice as long, up to a cap;
* a right PIN, a new PIN, or a quiet day sets the count back;
* the helper hears about an attack once per window, not once per lock;
* one account's lock never touches another's.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from kural.conversation import phone_pin
from kural.core.clock import FixedClock
from kural.core.config import Settings, get_settings
from tests.integration.conftest import ENV, owner_dsn

pytestmark = pytest.mark.integration

RIGHT = "593741"
WRONG = "135790"


@pytest.fixture(autouse=True)
def _migrated_database(client: Any) -> None:
    """The stack fixture creates and migrates the database; these tests only need that."""


class _Audit:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    async def append(self, actor: str, kind: str, detail: dict[str, Any]) -> None:
        self.events.append((kind, detail))


@dataclass
class _St:
    settings: Settings
    clock: FixedClock
    audit: _Audit = field(default_factory=_Audit)


def _user(name: str) -> uuid.UUID:
    with psycopg.connect(owner_dsn(), autocommit=True) as c:
        row = c.execute(
            "INSERT INTO users (id, display_name, lang, is_admin) "
            "VALUES (gen_random_uuid(), %s, 'ta', false) RETURNING id",
            (f"{name}-{uuid.uuid4().hex[:6]}",),
        ).fetchone()
    assert row is not None
    uid: uuid.UUID = row[0]
    return uid


def _run(
    body: Callable[[_St, async_sessionmaker[AsyncSession], list[int]], Awaitable[None]],
    **overrides: int,
) -> list[int]:
    """Run ``body`` with a fixed clock, the real database, and a count of helper messages."""
    get_settings.cache_clear()
    st = _St(
        settings=get_settings().model_copy(update=overrides),
        clock=FixedClock(datetime(2027, 3, 1, 10, 0, tzinfo=UTC)),
    )
    told: list[int] = []

    async def main() -> None:
        engine = create_async_engine(ENV["DATABASE_URL"])
        sm = async_sessionmaker(engine, expire_on_commit=False)

        async def spy(st_: Any, s: AsyncSession, user_id: uuid.UUID) -> None:
            told.append(1)

        try:
            with pytest.MonkeyPatch.context() as mp:
                mp.setattr(phone_pin, "_tell_helper", spy)
                await body(st, sm, told)
        finally:
            await engine.dispose()

    asyncio.run(main())
    return told


async def _tries(
    st: _St, sm: async_sessionmaker[AsyncSession], uid: uuid.UUID, pin: str, n: int
) -> str:
    last = ""
    for _ in range(n):
        async with sm() as s:
            last = await phone_pin.verify(st, s, uid, pin)  # type: ignore[arg-type]
    return last


async def _lock_for(sm: async_sessionmaker[AsyncSession], st: _St, uid: uuid.UUID) -> int:
    from kural.db.models import PhonePin

    async with sm() as s:
        row = await s.get(PhonePin, uid)
        assert row is not None and row.locked_until is not None
        return round((row.locked_until - st.clock.now()).total_seconds())


async def _set(st: _St, sm: async_sessionmaker[AsyncSession], uid: uuid.UUID) -> None:
    async with sm() as s:
        await phone_pin.set_pin(st, s, uid, RIGHT)  # type: ignore[arg-type]


def test_each_lock_in_a_row_lasts_twice_as_long_up_to_the_cap() -> None:
    uid = _user("k14-backoff")

    async def body(st: _St, sm: async_sessionmaker[AsyncSession], _: list[int]) -> None:
        await _set(st, sm, uid)
        got = []
        for _lock in range(5):
            assert await _tries(st, sm, uid, WRONG, 5) == "locked"
            got.append(await _lock_for(sm, st, uid))
            st.clock.advance(got[-1] + 1)  # wait it out
        assert got == [300, 600, 1000, 1000, 1000]  # base 300, cap 1000 (set below)

    _run(body, phone_pin_lockout_s=300, phone_pin_lockout_max_s=1000)


def test_a_locked_pin_refuses_even_the_right_one_and_does_not_grow_while_locked() -> None:
    uid = _user("k14-locked")

    async def body(st: _St, sm: async_sessionmaker[AsyncSession], _: list[int]) -> None:
        await _set(st, sm, uid)
        await _tries(st, sm, uid, WRONG, 5)
        first = await _lock_for(sm, st, uid)
        st.clock.advance(60)
        assert await _tries(st, sm, uid, RIGHT, 1) == "locked"
        assert await _tries(st, sm, uid, WRONG, 3) == "locked"
        assert await _lock_for(sm, st, uid) == first - 60  # same end time, not pushed out
        st.clock.advance(first)
        assert await _tries(st, sm, uid, RIGHT, 1) == "ok"

    _run(body)


def test_a_right_pin_or_a_new_pin_or_a_quiet_day_sets_the_count_back() -> None:
    uid = _user("k14-reset")

    async def body(st: _St, sm: async_sessionmaker[AsyncSession], _: list[int]) -> None:
        await _set(st, sm, uid)
        await _tries(st, sm, uid, WRONG, 5)
        assert await _lock_for(sm, st, uid) == 300
        st.clock.advance(301)
        await _tries(st, sm, uid, WRONG, 5)
        assert await _lock_for(sm, st, uid) == 600  # the second in a row
        # a right PIN
        st.clock.advance(601)
        assert await _tries(st, sm, uid, RIGHT, 1) == "ok"
        await _tries(st, sm, uid, WRONG, 5)
        assert await _lock_for(sm, st, uid) == 300
        # a quiet day (longer than the decay) after the last lock ended
        st.clock.advance(301 + 86_400 + 1)
        await _tries(st, sm, uid, WRONG, 5)
        assert await _lock_for(sm, st, uid) == 300
        # a new PIN from the app ends a lock at once
        await _set(st, sm, uid)
        assert await _tries(st, sm, uid, RIGHT, 1) == "ok"

    _run(body)


def test_the_helper_hears_about_one_attack_once_per_window() -> None:
    uid = _user("k14-helper")

    async def body(st: _St, sm: async_sessionmaker[AsyncSession], told: list[int]) -> None:
        await _set(st, sm, uid)
        for _lock in range(4):  # an attacker who keeps coming back
            await _tries(st, sm, uid, WRONG, 5)
            st.clock.advance(await _lock_for(sm, st, uid) + 1)
        assert len(told) == 1  # four locks, one message
        st.clock.advance(86_400)  # a day later it is news again
        await _tries(st, sm, uid, WRONG, 5)
        assert len(told) == 2
        # a new PIN starts clean: the next attack is told again at once
        await _set(st, sm, uid)
        await _tries(st, sm, uid, WRONG, 5)
        assert len(told) == 3

    _run(body, phone_pin_lockout_s=60, phone_pin_lockout_max_s=120)


def test_wrong_pins_for_one_account_never_lock_another() -> None:
    a, b = _user("k14-a"), _user("k14-b")

    async def body(st: _St, sm: async_sessionmaker[AsyncSession], told: list[int]) -> None:
        await _set(st, sm, a)
        await _set(st, sm, b)
        assert await _tries(st, sm, a, WRONG, 5) == "locked"
        assert await _tries(st, sm, b, RIGHT, 1) == "ok"  # B is untouched
        assert await _tries(st, sm, b, WRONG, 4) == "wrong"  # and has its own count
        assert told == [1]  # only A's attack was reported

    _run(body)
