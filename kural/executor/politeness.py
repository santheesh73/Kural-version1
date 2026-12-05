"""Be a polite client of public-service websites.

- One run at a time per site (Redis lock), so a burst of users never hammers a small
  government server, and the site never sees parallel sessions from us.
- Identical read-only requests within a short TTL reuse the last result instead of
  loading the site again. The cache is per user, encrypted, and keyed by an HMAC so no
  slot value ever appears in a Redis key.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from kural.contracts.skill import Action, Risk, Skill
from kural.core.canonical import canonical_json
from kural.core.errors import PolicyError
from kural.crypto.fields import FieldCipher

LOCK_TTL_S = 300
READ_CACHE_TTL_S = 60

# Compare-and-delete: only the holder's token may release the lock.
_RELEASE = """
if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) end
return 0
"""


@asynccontextmanager
async def site_slot(
    redis: Any, host: str, wait_s: float, poll_s: float = 0.5
) -> AsyncIterator[None]:
    key = f"kural:site-lock:{host}"
    token = secrets.token_hex(16)
    deadline = asyncio.get_running_loop().time() + wait_s
    while not await redis.set(key, token, nx=True, ex=LOCK_TTL_S):
        if asyncio.get_running_loop().time() >= deadline:
            raise PolicyError("site_busy")
        await asyncio.sleep(poll_s)
    try:
        yield
    finally:
        await redis.eval(_RELEASE, 1, key, token)


def cacheable(skill: Skill) -> bool:
    """Only pure reads: no secrets, no downloads, no confirmation steps."""
    return all(
        s.risk == Risk.READ and not s.secret and s.action != Action.DOWNLOAD for s in skill.steps
    )


def cache_key(pepper: bytes, user_id: str, skill: Skill, slots: dict[str, str]) -> str:
    material = canonical_json({"u": user_id, "s": skill.id, "v": skill.version, "slots": slots})
    return "kural:read-cache:" + hmac.new(pepper, material, hashlib.sha256).hexdigest()


async def cache_get(redis: Any, cipher: FieldCipher, key: str) -> dict[str, Any] | None:
    raw = await redis.get(key)
    if raw is None:
        return None
    out: dict[str, Any] = json.loads(cipher.decrypt("read_cache", raw.decode()))
    return out


async def cache_put(redis: Any, cipher: FieldCipher, key: str, value: dict[str, Any]) -> None:
    await redis.set(key, cipher.encrypt("read_cache", json.dumps(value)), ex=READ_CACHE_TTL_S)
