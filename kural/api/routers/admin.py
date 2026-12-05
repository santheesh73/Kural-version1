from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.deps import CurrentUser, admin_user, get_session, get_state
from kural.api.state import AppState
from kural.core.errors import AuditChainError, KuralError
from kural.crypto.signing import verify_skill
from kural.db.models import RepairQueue, SkillRow

router = APIRouter(prefix="/admin")


@router.get("/skills")
async def skills(
    _: CurrentUser = Depends(admin_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    out = []
    for r in (await s.execute(select(SkillRow).order_by(SkillRow.id))).scalars():
        try:
            verify_skill(r.yaml, r.signature, st.skill_ring)
            ok = True
        except KuralError:
            ok = False
        out.append(
            {
                "id": r.id,
                "version": r.version,
                "status": r.status,
                "signature_valid": ok,
                "published_at": r.published_at.isoformat() if r.published_at else None,
            }
        )
    return out


@router.get("/repair-queue")
async def repair_queue(
    _: CurrentUser = Depends(admin_user), s: AsyncSession = Depends(get_session)
) -> list[dict[str, Any]]:
    rows = (
        await s.execute(select(RepairQueue).order_by(RepairQueue.created_at.desc()).limit(100))
    ).scalars()
    return [
        {
            "id": str(r.id),
            "skill_id": r.skill_id,
            "skill_version": r.skill_version,
            "step_id": r.step_id,
            "reason": r.reason,
            "status": r.status,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.get("/audit/verify")
async def audit_verify(
    _: CurrentUser = Depends(admin_user), st: AppState = Depends(get_state)
) -> dict[str, Any]:
    try:
        return {"ok": True, "events": await st.audit.verify()}
    except AuditChainError as e:
        return {"ok": False, "error": str(e)}
