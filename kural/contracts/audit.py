from __future__ import annotations

from typing import Literal

from kural.contracts.common import Strict

Actor = Literal["user", "guard", "executor", "admin", "system", "guardian", "repair"]


class AuditEvent(Strict):
    seq: int
    ts: str  # ISO-8601 UTC, string so the hash input is stable
    actor: Actor
    event_type: str
    run_id: str | None
    payload_hash: str
    prev_hash: str
    hash: str
