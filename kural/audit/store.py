"""Postgres-backed audit sink. Serialised with a transaction-scoped advisory lock."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from kural.audit.chain import GENESIS, build_event, payload_hash, verify_chain
from kural.contracts.audit import Actor, AuditEvent
from kural.core.clock import Clock, SystemClock
from kural.core.redaction import redact_obj
from kural.db.models import AuditLog

_LOCK_KEY = 0x4B5552414C  # "KURAL"


class DbAudit:
    def __init__(
        self, sm: async_sessionmaker[AsyncSession], pepper: bytes, clock: Clock | None = None
    ) -> None:
        self._sm = sm
        self._pepper = pepper
        self._clock = clock or SystemClock()

    async def append(
        self,
        actor: Actor,
        event_type: str,
        payload: Mapping[str, Any],
        run_id: str | None = None,
    ) -> AuditEvent:
        async with self._sm() as s, s.begin():
            await s.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
            last = (
                await s.execute(select(AuditLog).order_by(AuditLog.seq.desc()).limit(1))
            ).scalar_one_or_none()
            ev = build_event(
                seq=(last.seq + 1) if last else 1,
                ts=self._clock.now(),
                actor=actor,
                event_type=event_type,
                run_id=run_id,
                p_hash=payload_hash(self._pepper, payload),
                prev_hash=last.hash if last else GENESIS,
            )
            s.add(AuditLog(**ev.model_dump(), detail=redact_obj(dict(payload))))
        return ev

    async def all_events(self, s: AsyncSession) -> list[AuditEvent]:
        rows = (await s.execute(select(AuditLog).order_by(AuditLog.seq))).scalars().all()
        return [
            AuditEvent(
                seq=r.seq,
                ts=r.ts,
                actor=r.actor,
                event_type=r.event_type,
                run_id=r.run_id,
                payload_hash=r.payload_hash,
                prev_hash=r.prev_hash,
                hash=r.hash,
            )
            for r in rows
        ]

    async def verify(self) -> int:
        async with self._sm() as s:
            return verify_chain(await self.all_events(s))
