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
    # How `hash` was made (kural/audit/chain.py). 1 = the original unkeyed SHA-256 (rows written
    # before the keyed chain); 2 = HMAC-SHA256 under a key the database never holds, over the
    # whole event including `scheme` and `detail_digest`. A forger without the key can only make 1.
    scheme: int = 2
    # sha256 of the stored (redacted) `detail`, so editing what "what did you do?" shows breaks
    # the chain. Recomputed from the row on verify; it is hashed, not stored.
    detail_digest: str = ""
