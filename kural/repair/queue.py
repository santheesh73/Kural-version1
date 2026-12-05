"""Repair queue: records post-condition failures for human/LLM review.

TODO(next session): Repair LLM that proposes a patched skill -> draft -> human review
-> re-sign. A repaired skill can NEVER auto-publish.
"""

from __future__ import annotations

import uuid
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from kural.db.models import RepairQueue


class RepairProposer(Protocol):
    def propose(self, skill_yaml: str, step_id: str, dom_snapshot: str) -> str: ...


async def enqueue(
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
