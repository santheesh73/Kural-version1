"""Run coordination channels between API (Guard) and executor, via Redis.

Keys (all TTL'd):
  kural:run:{id}:events          list of event JSON (history for WS replay)
  kural:run:{id}                 pub/sub channel for live events
  kural:run:{id}:pending:{step}  pending confirmation (values_hash, read_back, requires)
  kural:run:{id}:tok:{step}:{k}  minted token (executor GETDELs)
  kural:run:{id}:secret:{step}   one-time secret, 30 s TTL (executor GETDELs)
  kural:run:{id}:decline:{step}  user said no
  kural:run:{id}:cancel          user cancelled the whole run (checked between steps
                                 and while waiting for a confirmation or a secret)
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Protocol

from kural.contracts.events import RunEvent
from kural.core.redaction import redact_obj
from kural.guard.tokens import TokenKind

_NO_REDACT = {
    "type",
    "run_id",
    "step_id",
    "seq",
    "input_kind",
    "requires",
    "expires_at",
    "decision",
}


def sanitise_event(ev: RunEvent) -> dict[str, Any]:
    # JSON mode: datetimes (expires_at) must serialise to ISO strings for Redis/WS.
    d = ev.model_dump(mode="json", exclude_none=True)
    out = {k: (v if k in _NO_REDACT else redact_obj(v)) for k, v in d.items()}
    if ev.type == "download.ready" and ev.data is not None:
        # Built only by the engine from a file UUID, a scanned kind and a size: no user
        # data. Redacting it would mangle the UUID (digit runs look like phone numbers).
        out["data"] = {k: str(ev.data[k]) for k in ("ref", "kind", "size") if k in ev.data}
    if ev.type == "captcha.required" and ev.data is not None:
        # File ids of the stored challenge media, set by the engine only.
        out["data"] = {k: str(ev.data[k]) for k in ("image", "audio") if k in ev.data}
    return out


def k_events(run: str) -> str:
    return f"kural:run:{run}:events"


def k_pending(run: str, step: str) -> str:
    return f"kural:run:{run}:pending:{step}"


def k_token(run: str, step: str, kind: str) -> str:
    return f"kural:run:{run}:tok:{step}:{kind}"


def k_secret(run: str, step: str) -> str:
    return f"kural:run:{run}:secret:{step}"


def k_confirm_tries(run: str, step: str, kind: str) -> str:
    return f"kural:run:{run}:confirm_tries:{step}:{kind}"


def k_decline(run: str, step: str) -> str:
    return f"kural:run:{run}:decline:{step}"


def k_cancel(run: str) -> str:
    return f"kural:run:{run}:cancel"


def k_file(run: str, slot: str) -> str:
    """A form attachment handed to one run (encrypted; GETDEL by the executor)."""
    return f"kural:run:{run}:file:{slot}"


RUN_FILE_FIELD = "run:file"


class Channels(Protocol):
    async def emit(self, ev: RunEvent) -> None: ...
    async def set_pending(self, run: str, step: str, record: dict[str, Any], ttl: int) -> None: ...
    async def clear_pending(self, run: str, step: str) -> None: ...
    async def wait_tokens(
        self, run: str, step: str, kinds: list[TokenKind], timeout_s: float
    ) -> dict[TokenKind, str] | None: ...
    async def wait_secret(self, run: str, step: str, timeout_s: float) -> str | None: ...
    async def cancelled(self, run: str) -> bool: ...


class RedisChannels:
    POLL_S = 0.2

    def __init__(self, redis: Any) -> None:
        self.r = redis
        self._seq = 0

    async def emit(self, ev: RunEvent) -> None:
        self._seq += 1
        data = json.dumps(
            sanitise_event(ev.model_copy(update={"seq": self._seq})), ensure_ascii=False
        )
        await self.r.rpush(k_events(ev.run_id), data)
        await self.r.expire(k_events(ev.run_id), 86400)
        await self.r.publish(f"kural:run:{ev.run_id}", data)

    async def set_pending(self, run: str, step: str, record: dict[str, Any], ttl: int) -> None:
        await self.r.set(k_pending(run, step), json.dumps(record), ex=ttl)

    async def clear_pending(self, run: str, step: str) -> None:
        await self.r.delete(k_pending(run, step))

    async def wait_tokens(
        self, run: str, step: str, kinds: list[TokenKind], timeout_s: float
    ) -> dict[TokenKind, str] | None:
        got: dict[TokenKind, str] = {}
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if await self.r.getdel(k_decline(run, step)) or await self.cancelled(run):
                return None
            for kind in kinds:
                if kind not in got:
                    tok = await self.r.getdel(k_token(run, step, kind))
                    if tok:
                        got[kind] = tok.decode() if isinstance(tok, bytes) else tok
            if len(got) == len(kinds):
                return got
            await asyncio.sleep(self.POLL_S)
        return got or None

    async def wait_secret(self, run: str, step: str, timeout_s: float) -> str | None:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if await self.cancelled(run):
                return None
            # GETDEL: read-once; the secret never sits in Redis after use.
            v = await self.r.getdel(k_secret(run, step))
            if v:
                return v.decode() if isinstance(v, bytes) else str(v)
            await asyncio.sleep(self.POLL_S)
        return None

    async def cancelled(self, run: str) -> bool:
        return bool(await self.r.exists(k_cancel(run)))
