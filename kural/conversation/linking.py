"""Linking a WhatsApp number or phone line to a Kural account (docs/channels.md).

A phone number alone is not identity. The user proves the link from the passkey-
authenticated PWA: it issues a 6-digit code, and the user sends (WhatsApp) or keys in
(phone) that code from the number being linked. The code:

* lives ``channel_link_code_ttl_s`` (10 min) and is single-use (GETDEL);
* is bound to one channel and one account; a new code replaces the old one;
* is stored only as an HMAC, so a Redis dump doesn't reveal live codes;
* can be guessed at most ``channel_link_max_attempts`` times per address per hour, and
  across all addresses at most ``_GLOBAL_MISSES`` misses per hour, so 10^6 codes can't
  be swept from many numbers.
"""

from __future__ import annotations

import hmac
import re
import secrets
import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.state import AppState
from kural.channels import identity
from kural.contracts.channel import ChannelName
from kural.voice.normalise import NUMERALS

_CODE = re.compile(r"^\D{0,24}(\d{6})\D{0,24}$")
_GLOBAL_MISSES = 200
_MISSES = "link:misses"


@dataclass(frozen=True)
class Issued:
    code: str
    expires_in_s: int


def _code_key(st: AppState, channel: str, code: str) -> str:
    h = hmac.new(st.settings.audit_pepper.encode(), f"link:{channel}:{code}".encode(), "sha256")
    return f"link:code:{h.hexdigest()}"


async def issue(st: AppState, user_id: uuid.UUID, channel: ChannelName) -> Issued:
    ttl = st.settings.channel_link_code_ttl_s
    code = f"{secrets.randbelow(1_000_000):06d}"
    mine = f"link:user:{user_id}:{channel}"
    old = await st.redis.getdel(mine)
    if old:
        await st.redis.delete(old.decode() if isinstance(old, bytes) else old)
    key = _code_key(st, channel, code)
    await st.redis.set(key, str(user_id), ex=ttl)
    await st.redis.set(mine, key, ex=ttl)
    await st.audit.append("user", "channel.link_code_issued", {"channel": channel})
    return Issued(code, ttl)


def looks_like_code(text: str | None) -> str | None:
    """The 6 digits if a message is just a link code (Tamil/Indic digits accepted)."""
    if not text:
        return None
    m = _CODE.match(text.translate(NUMERALS).strip())
    return m.group(1) if m else None


async def redeem(
    st: AppState,
    s: AsyncSession,
    channel: ChannelName,
    ref: str,
    ref_h: str,
    code: str,
) -> uuid.UUID | None:
    """Link ``ref`` to the account that issued ``code``; None if wrong or rate limited."""
    tries_ok = await st.limiter.hit(
        f"link:tries:{channel}:{ref_h}", limit=st.settings.channel_link_max_attempts, window_s=3600
    )
    if not tries_ok:
        return None
    # Under a sweep from many numbers, linking pauses for everyone for up to an hour:
    # the account holder can retry, while the attacker's guesses stop counting.
    if int(await st.redis.get(_MISSES) or 0) >= _GLOBAL_MISSES:
        return None
    raw = await st.redis.getdel(_code_key(st, channel, code))
    if not raw:
        if await st.redis.incr(_MISSES) == 1:
            await st.redis.expire(_MISSES, 3600)
        await st.audit.append("system", "channel.link_failed", {"channel": channel})
        return None
    user_id = uuid.UUID(raw.decode() if isinstance(raw, bytes) else raw)
    await st.redis.delete(f"link:user:{user_id}:{channel}")
    await identity.link(
        s, user_id, channel, ref_h, "link_code", st.clock.now(), last4=identity.last4(ref)
    )
    await s.commit()
    await st.audit.append("user", "channel.linked", {"channel": channel, "user": str(user_id)})
    return user_id
