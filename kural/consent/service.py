"""Consent versioning and the deletion-job skeleton.

Consent is per-version: when the notice changes, CURRENT_VERSION is bumped and every
user must grant again before any run starts. Withdrawal is immediate.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from kural.db.models import Consent, DeletionJob

CURRENT_VERSION = "v1"


async def grant(
    s: AsyncSession, user_id: UUID, channel: str, version: str = CURRENT_VERSION
) -> None:
    if version != CURRENT_VERSION:
        # Never record consent to a notice the user was not shown.
        raise ValueError("unknown consent version")
    s.add(Consent(user_id=user_id, version=version, channel=channel))


async def withdraw(s: AsyncSession, user_id: UUID) -> int:
    res = await s.execute(
        update(Consent)
        .where(Consent.user_id == user_id, Consent.withdrawn_at.is_(None))
        .values(withdrawn_at=datetime.now(UTC))
    )
    return int(res.rowcount or 0)  # type: ignore[attr-defined]  # CursorResult at runtime


async def has_current(s: AsyncSession, user_id: UUID) -> bool:
    row = (
        await s.execute(
            select(Consent.id).where(
                Consent.user_id == user_id,
                Consent.version == CURRENT_VERSION,
                Consent.withdrawn_at.is_(None),
            )
        )
    ).first()
    return row is not None


async def request_deletion(s: AsyncSession, user_id: UUID) -> DeletionJob:
    """Queue erasure; the worker (phase 4) deletes PII and writes tombstones.

    Consent is withdrawn at once so nothing new runs while the job is pending.
    """
    await withdraw(s, user_id)
    job = DeletionJob(user_id=user_id)
    s.add(job)
    await s.flush()
    return job
