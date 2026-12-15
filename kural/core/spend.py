"""Global daily spend caps for paid model calls (v2 Phase 11 cost pass).

Per-user rate limits (``voice_*_per_min``, ``planner_per_min``) stop one account from
running up a bill; these caps stop *all* accounts together (many accounts, a bot, a
loop) from doing so. Each STT, TTS and LLM call takes one unit from a Redis counter for
the day (UTC); past the cap the call is refused before it reaches the provider:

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
from collections.abc import Awaitable
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

from kural.core.observability import SPEND_REFUSED, SPEND_USED

log = logging.getLogger("kural.spend")

Kind = Literal["stt", "tts", "llm"]


class _Redis(Protocol):
    def incr(self, name: str) -> Awaitable[Any]: ...
    def expire(self, name: str, time: int) -> Awaitable[Any]: ...


class SpendCap:
    def __init__(self, redis: _Redis, limits: dict[Kind, int]) -> None:
        self.redis, self.limits = redis, limits

    def _key(self, kind: Kind) -> str:
        return f"spend:{kind}:{datetime.now(UTC):%Y%m%d}"

    async def take(self, kind: Kind) -> bool:
        """Count one call; False (and nothing sent) once today's cap is reached."""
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
