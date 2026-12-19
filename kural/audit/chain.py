"""Append-only, keyed, hash-chained audit log (audit K-07).

hash = HMAC-SHA256(chain_key, prev_hash || canonical_json(event_without_hash)), where the event
includes ``scheme`` and ``detail_digest`` (the digest of the stored detail), so a row cannot be
changed, dropped, reordered or re-hashed by anyone who holds only the database: the key lives in
the application's environment, never in a table or a backup. ``chain_key`` is derived from the
audit pepper, which every process that writes events already has; no new secret is spread.
payload_hash = HMAC(pepper, canonical_json(payload)): peppered so low-entropy payloads (e.g. a
4-digit last4) can't be brute-forced from the log.

A keyed chain cannot show that the NEWEST rows were cut off (the remaining prefix is still
valid), so the head hash is also published outside the database (``kural.audit.anchor``) and
``verify_chain`` checks the log against those anchors.

The DB additionally rejects UPDATE/DELETE via trigger (migration 0001) and the roles that write
events cannot switch it off (kural/db/roles.py).
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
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


SCHEME_LEGACY = 1
SCHEME_KEYED = 2


def chain_key(pepper: bytes) -> bytes:
    """The HMAC key of the chain, separated from the payload pepper by a fixed label."""
    return hmac.new(pepper, b"kural/audit-chain/v1", hashlib.sha256).digest()


def detail_digest(detail: Mapping[str, Any]) -> str:
    return sha256_hex(canonical_json(dict(detail)))


_LEGACY_FIELDS = (
    "seq",
    "ts",
    "actor",
    "event_type",
    "run_id",
    "payload_hash",
    "prev_hash",
)


def event_hash(prev_hash: str, body: Mapping[str, Any], key: bytes | None = None) -> str:
    """Keyed (scheme 2) when ``key`` is given, else the legacy unkeyed hash (scheme 1)."""
    if key is None:
        legacy = {k: body[k] for k in _LEGACY_FIELDS}
        return sha256_hex(prev_hash.encode() + canonical_json(legacy))
    return hmac.new(key, prev_hash.encode() + canonical_json(dict(body)), hashlib.sha256).hexdigest()


def build_event(
    *,
    seq: int,
    ts: datetime,
    actor: Actor,
    event_type: str,
    run_id: str | None,
    p_hash: str,
    prev_hash: str,
    key: bytes | None = None,
    d_digest: str = "",
) -> AuditEvent:
    """``key=None`` builds a legacy (scheme 1) event: what someone WITHOUT the key can make."""
    body: dict[str, Any] = {
        "seq": seq,
        "ts": ts.isoformat(),
        "actor": actor,
        "event_type": event_type,
        "run_id": run_id,
        "payload_hash": p_hash,
        "prev_hash": prev_hash,
        "scheme": SCHEME_KEYED if key is not None else SCHEME_LEGACY,
        "detail_digest": d_digest if key is not None else "",
    }
    return AuditEvent(**body, hash=event_hash(prev_hash, body, key))


@dataclass(frozen=True)
class Anchor:
    """A head hash published outside the database: (seq, hash) as it stood at some moment."""

    seq: int
    hash: str


def verify_chain(
    events: Iterable[AuditEvent],
    key: bytes,
    *,
    legacy_through: int = 0,
    anchors: Sequence[Anchor] = (),
) -> int:
    """Raises AuditChainError on any mutation, deletion, reorder, re-hash or truncation.

    ``key`` is the chain key (``chain_key(pepper)``). A scheme-1 (unkeyed) event is accepted only
    at ``seq <= legacy_through``: rows written before the keyed chain existed, which nobody can
    vouch for beyond what the anchors say. Everything after must be keyed, so a forger who
    rebuilds the log without the key is rejected at the first row. ``anchors`` are head hashes
    published earlier (``kural.audit.anchor``): the log must still contain each one, which is
    what shows that the newest rows were not cut off.
    """
    prev = GENESIS
    expected_seq = 1
    seen: dict[int, str] = {}
    for ev in events:
        if ev.seq != expected_seq:
            raise AuditChainError(f"sequence gap/reorder at seq {ev.seq}")
        if ev.prev_hash != prev:
            raise AuditChainError(f"broken link at seq {ev.seq}")
        if ev.scheme == SCHEME_KEYED:
            use_key: bytes | None = key
        elif ev.scheme == SCHEME_LEGACY and ev.seq <= legacy_through:
            use_key = None
        else:
            raise AuditChainError(f"unkeyed event at seq {ev.seq}")
        body = ev.model_dump(exclude={"hash"})
        if not hmac.compare_digest(event_hash(prev, body, use_key), ev.hash):
            raise AuditChainError(f"hash mismatch at seq {ev.seq}")
        seen[ev.seq] = ev.hash
        prev = ev.hash
        expected_seq += 1
    n = expected_seq - 1
    for a in anchors:
        if a.seq > n:
            raise AuditChainError(f"log ends at seq {n}, but seq {a.seq} was published")
        if not hmac.compare_digest(seen[a.seq], a.hash):
            raise AuditChainError(f"seq {a.seq} differs from what was published")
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
        self.key = chain_key(pepper)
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
            key=self.key,
            d_digest=detail_digest(redact_obj(dict(payload))),
        )
        self.events.append(ev)
        self.details.append(redact_obj(dict(payload)))
        return ev
