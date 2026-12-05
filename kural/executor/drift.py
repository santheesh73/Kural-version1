"""Record that a step drifted (post-condition/locator failure) for later repair review.

This is a plain queue insert. The executor never calls the repair module itself (enforced
by import-linter): repair proposals are produced elsewhere, reviewed by a human, and only
reach the executor as a newly signed and published skill version.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from kural.db.models import RepairQueue


async def record_drift(
    s: AsyncSession,
    *,
    skill_id: str,
    version: int,
    step_id: str,
    run_id: uuid.UUID | None,
    reason: str,
) -> None:
    s.add(
        RepairQueue(
            skill_id=skill_id,
            skill_version=version,
            step_id=step_id,
            run_id=run_id,
            reason=reason[:200],
        )
    )
    await s.flush()
