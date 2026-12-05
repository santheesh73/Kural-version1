"""Append-only, hash-chained audit log.

hash = sha256(prev_hash || canonical_json(event_without_hash)).
payload_hash = sha256(pepper || canonical_json(payload)) — peppered so
low-entropy payloads (e.g. a 4-digit last4) can't be brute-forced from the log.
The DB additionally rejects UPDATE/DELETE via trigger (migration 0001).
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any, Protocol

from kural.contracts.audit import Actor, AuditEvent
from kural.core.canonical import canonical_json, sha256_hex
from kural.core.clock import Clock, SystemClock
from kural.core.errors import AuditChainError
from kural.core.redaction import redact_obj

GENESIS = "0" * 64


def payload_hash(pepper: bytes, payload: Mapping[str, Any]) -> str:
    return hmac.new(pepper, canonical_json(dict(payload)), hashlib.sha256).hexdigest()


def event_hash(prev_hash: str, body: Mapping[str, Any]) -> str:
    return sha256_hex(prev_hash.encode() + canonical_json(dict(body)))


def build_event(
    *,
    seq: int,
    ts: datetime,
    actor: Actor,
    event_type: str,
    run_id: str | None,
    p_hash: str,
    prev_hash: str,
) -> AuditEvent:
    body = {
        "seq": seq,
        "ts": ts.isoformat(),
        "actor": actor,
        "event_type": event_type,
        "run_id": run_id,
        "payload_hash": p_hash,
        "prev_hash": prev_hash,
    }
    return AuditEvent(**body, hash=event_hash(prev_hash, body))


def verify_chain(events: Iterable[AuditEvent]) -> int:
    """Raises AuditChainError on any mutation, deletion or reorder. Returns count."""
    prev = GENESIS
    expected_seq = 1
    n = 0
    for ev in events:
        if ev.seq != expected_seq:
            raise AuditChainError(f"sequence gap/reorder at seq {ev.seq}")
        if ev.prev_hash != prev:
            raise AuditChainError(f"broken link at seq {ev.seq}")
        body = ev.model_dump(exclude={"hash"})
        if not hmac.compare_digest(event_hash(prev, body), ev.hash):
            raise AuditChainError(f"hash mismatch at seq {ev.seq}")
        prev = ev.hash
        expected_seq += 1
        n += 1
    return n


class AuditSink(Protocol):
    async def append(
        self,
        actor: Actor,
        event_type: str,
        payload: Mapping[str, Any],
        run_id: str | None = None,
    ) -> AuditEvent: ...


class MemoryAudit:
    def __init__(self, pepper: bytes, clock: Clock | None = None) -> None:
        self.events: list[AuditEvent] = []
        self.details: list[dict[str, Any]] = []
        self._pepper = pepper
        self._clock = clock or SystemClock()

    async def append(
        self,
        actor: Actor,
        event_type: str,
        payload: Mapping[str, Any],
        run_id: str | None = None,
    ) -> AuditEvent:
        prev = self.events[-1].hash if self.events else GENESIS
        ev = build_event(
            seq=len(self.events) + 1,
            ts=self._clock.now(),
            actor=actor,
            event_type=event_type,
            run_id=run_id,
            p_hash=payload_hash(self._pepper, payload),
            prev_hash=prev,
        )
        self.events.append(ev)
        self.details.append(redact_obj(dict(payload)))
        return ev
