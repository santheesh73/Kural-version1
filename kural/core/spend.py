"""Per-user and global daily spend caps for paid model calls (v2 Phase 11, audit K-10).

Per-user rate limits (``voice_*_per_min``, ``planner_per_min``) stop a burst, but 40 STT
calls a minute is 57,600 a day: more than the whole global budget, so one free account
could use it up and leave nobody a voice. Two caps therefore apply to every STT, TTS and
LLM call, each a Redis counter for the day (UTC):

* a **per-user** cap, checked first and spanning every paid provider of that kind (they
  share one counter, so falling back from one paid provider to another cannot be used to
  spend twice). Past it the call is refused before it reaches a provider and, importantly,
  before it touches the global count, so one user over the line costs everyone else nothing;
* the **global** cap across all users (many accounts, a bot, a loop).

Who is spending comes from ``spending_as`` (a context variable set where the call is made,
for the PWA, WhatsApp and phone alike; before a phone caller is identified it is the
caller-number hash, so the stage before the PIN is capped too). A call made with nobody set
is counted against the global cap only and shows up in ``kural_spend_unattributed_total``.

Past a cap:

* STT/TTS raise ``VoiceError``, so the fallback chain moves on to the next provider
  (for example a self-hosted one) and, if none is left, callers take their existing
  "voice failed" path (text on the PWA, "please say that again" on a call).
* The LLM raises ``LLMError``, so ``FallbackPlanner`` uses the keyword planner.

Refusals are counted in ``kural_spend_refused_total{kind}`` and usage in
``kural_spend_used{kind}``, so an operator can alert on them from metrics; Kural sends
no alerts itself. A cap of 0 turns that cap off. Telephony has its own caps
(``phone_global_daily_seconds``, ``kural/conversation/call.py``).
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

from kural.core.observability import (
    SPEND_REFUSED,
    SPEND_UNATTRIBUTED,
    SPEND_USED,
    SPEND_USER_REFUSED,
)

log = logging.getLogger("kural.spend")

Kind = Literal["stt", "tts", "llm"]


# Who the current call is paid for: a user id, or a caller/sender hash before sign-in.
_spender: ContextVar[str | None] = ContextVar("kural_spender", default=None)


@contextmanager
def spending_as(who: str | None) -> Iterator[None]:
    """Attribute model calls made inside the block to ``who`` (never a phone number)."""
    token = _spender.set(who)
    try:
        yield
    finally:
        _spender.reset(token)


class _Redis(Protocol):
    def incr(self, name: str) -> Awaitable[Any]: ...
    def expire(self, name: str, time: int) -> Awaitable[Any]: ...


class SpendCap:
    def __init__(
        self, redis: _Redis, limits: dict[Kind, int], user_limits: dict[Kind, int] | None = None
    ) -> None:
        self.redis, self.limits = redis, limits
        self.user_limits = user_limits or {}

    def _key(self, kind: Kind) -> str:
        return f"spend:{kind}:{datetime.now(UTC):%Y%m%d}"

    async def _take_user(self, kind: Kind, who: str, limit: int) -> bool:
        key = f"{self._key(kind)}:u:{who}"
        n = int(await self.redis.incr(key))
        if n == 1:
            await self.redis.expire(key, 2 * 86400)
        if n > limit:
            SPEND_USER_REFUSED.labels(kind).inc()
            return False
        return True

    async def take(self, kind: Kind) -> bool:
        """Count one call; False (and nothing sent) once today's cap is reached."""
        who = _spender.get()
        user_limit = self.user_limits.get(kind, 0)
        if user_limit > 0:
            if who is None:
                SPEND_UNATTRIBUTED.labels(kind).inc()
            elif not await self._take_user(kind, who, user_limit):
                return False  # before the global counter: others are not charged for this
        limit = self.limits.get(kind, 0)
        if limit <= 0:
            return True
        key = self._key(kind)
        n = int(await self.redis.incr(key))
        if n == 1:
            await self.redis.expire(key, 2 * 86400)
        SPEND_USED.labels(kind).set(n)
        if n > limit:
            SPEND_REFUSED.labels(kind).inc()
            if n == limit + 1:
                log.warning("daily %s cap of %d reached; refusing until tomorrow", kind, limit)
            return False
        return True
