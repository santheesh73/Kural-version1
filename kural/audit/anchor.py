"""Publish the audit log's head hash outside the database (audit K-07).

A keyed chain shows that no row was changed, but it cannot show that the newest rows were cut
off: what is left is still a valid chain. So now and then the head ``(seq, hash)`` is written
somewhere the database role cannot reach, and ``verify_chain`` insists that the log still
contains every head ever published. Two places, because either alone can be lost:

* a structured log line (``audit_head``), which a deployment forwards to its log store;
* an append-only file (``AUDIT_ANCHOR_PATH``), one JSON line per new head, on a volume only the
  maintenance process can write.

A head carries no personal data: a sequence number and a hash.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from kural.audit.chain import Anchor
from kural.db.models import AuditLog

log = logging.getLogger("kural.audit.anchor")


def read_anchors(path: Path) -> list[Anchor]:
    """Every head published to ``path``. A line that is not a head is an error, not skipped:
    silently ignoring one would let a damaged file weaken the check."""
    if not path.exists():
        return []
    out: list[Anchor] = []
    for n, line in enumerate(path.read_text().splitlines(), start=1):
        if not line.strip():
            continue
        try:
            d = json.loads(line)
            out.append(Anchor(seq=int(d["seq"]), hash=str(d["hash"])))
        except (ValueError, KeyError, TypeError) as e:
            raise ValueError(f"{path}:{n} is not an audit head") from e
    return out


async def publish_head(
    sm: async_sessionmaker[AsyncSession], path: Path | None, now: datetime | None = None
) -> Anchor | None:
    """Log the current head and append it to ``path`` if it moved. None for an empty log."""
    async with sm() as s:
        last = await _head(s)
    if last is None:
        return None
    head = Anchor(seq=last.seq, hash=last.hash)
    log.info("audit_head", extra={"audit_seq": head.seq, "audit_hash": head.hash})
    if path is not None:
        known = read_anchors(path) if path.exists() else []
        if not known or known[-1].seq < head.seq:
            path.parent.mkdir(parents=True, exist_ok=True)
            line = {"seq": head.seq, "hash": head.hash, "at": (now or datetime.now(UTC)).isoformat()}
            with path.open("a") as f:
                f.write(json.dumps(line, sort_keys=True) + "\n")
    return head


async def _head(s: AsyncSession) -> AuditLog | None:
    return (await s.execute(select(AuditLog).order_by(AuditLog.seq.desc()).limit(1))).scalar_one_or_none()
