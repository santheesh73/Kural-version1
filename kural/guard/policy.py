"""Policy gate: what may run at all, and where."""

from __future__ import annotations

from typing import Protocol

from kural.contracts.skill import Skill, host_of
from kural.core.errors import PolicyError


def check_skill_runnable(status: str, signature_valid: bool) -> None:
    if status != "published":
        raise PolicyError("skill is not published")
    if not signature_valid:
        raise PolicyError("skill signature invalid")


def check_host(url: str, skill: Skill) -> None:
    host = host_of(url)
    if host not in {h.lower() for h in skill.domain_allowlist}:
        raise PolicyError("navigation outside skill domain_allowlist")


def check_runtime_url(current_url: str, skill: Skill) -> None:
    """After every step the page must still be on an allow-listed host (redirect guard)."""
    if current_url.startswith(("about:", "data:")):
        return
    check_host(current_url, skill)


class RateLimiter(Protocol):
    async def hit(self, key: str, limit: int, window_s: int) -> bool: ...


class RedisRateLimiter:
    def __init__(self, redis: object) -> None:
        self._r = redis

    async def hit(self, key: str, limit: int, window_s: int) -> bool:
        k = f"kural:rl:{key}"
        n = await self._r.incr(k)  # type: ignore[attr-defined]
        if n == 1:
            await self._r.expire(k, window_s)  # type: ignore[attr-defined]
        return int(n) <= limit


class MemoryRateLimiter:
    def __init__(self) -> None:
        self.counts: dict[str, int] = {}

    async def hit(self, key: str, limit: int, window_s: int) -> bool:
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key] <= limit


async def check_rate(limiter: RateLimiter, user_id: str, domain: str) -> None:
    if not await limiter.hit(f"user:{user_id}", limit=30, window_s=3600):
        raise PolicyError("rate limit: user")
    if not await limiter.hit(f"domain:{domain}", limit=600, window_s=3600):
        raise PolicyError("rate limit: domain")
