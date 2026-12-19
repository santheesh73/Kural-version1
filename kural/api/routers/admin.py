"""Admin API. Reads need an admin token; every change also needs a recent re-auth
(``admin_recent``) and is audited. Nothing here returns secrets or decrypted PII:
users are listed by display name and id, runs without slots, audit rows as stored
(they are PII-free by construction).

Publishing (and re-publishing a retired skill) stays with the two-person review flow
(phase 9); admins can always *retire* a skill at once - a kill switch must be fast.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api import readiness
from kural.api.deps import CurrentUser, admin_recent, admin_user, get_session, get_state
from kural.api.state import AppState
from kural.audit.anchor import read_anchors
from kural.auth import sessions
from kural.core.config import get_settings
from kural.core.errors import AuditChainError, KuralError
from kural.crypto.signing import verify_skill
from kural.db.models import AuditLog, DeletionJob, RepairQueue, Run, Session, SkillRow, User

router = APIRouter(prefix="/admin")


@router.get("/health")
async def health(
    request: Request,
    _: CurrentUser = Depends(admin_user),
    st: AppState = Depends(get_state),
) -> dict[str, Any]:
    """Which checks pass and which providers and features are on (K-16: the public
    ``/readyz`` says only ready or not). Names and on/off only, never keys or hosts."""
    return readiness.detail(await readiness.report(request.app, st))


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
    # Heads published by the maintenance process: they show a cut-off tail, which a chain
    # alone cannot (K-07). Empty when no anchor file is configured (a local dev stack).
    path = get_settings().audit_anchor_path
    try:
        anchors = read_anchors(Path(path)) if path else []
        return {"ok": True, "events": await st.audit.verify(anchors), "anchors": len(anchors)}
    except (AuditChainError, ValueError) as e:  # ValueError: a damaged anchor file
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------- skills


@router.get("/skills/{skill_id}/{version}")
async def skill_detail(
    skill_id: str,
    version: int,
    _: CurrentUser = Depends(admin_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    r = await s.get(SkillRow, (skill_id, version))
    if r is None:
        raise HTTPException(404)
    try:
        verify_skill(r.yaml, r.signature, st.skill_ring)
        ok = True
    except KuralError:
        ok = False
    return {
        "id": r.id,
        "version": r.version,
        "status": r.status,
        "signature_valid": ok,
        "yaml": r.yaml,
        "author_id": str(r.author_id) if r.author_id else None,
        "reviewer_id": str(r.reviewer_id) if r.reviewer_id else None,
        "published_at": r.published_at.isoformat() if r.published_at else None,
    }


@router.post("/skills/{skill_id}/{version}/retire")
async def retire_skill(
    skill_id: str,
    version: int,
    admin: CurrentUser = Depends(admin_recent),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    r = await s.get(SkillRow, (skill_id, version), with_for_update=True)
    if r is None:
        raise HTTPException(404)
    r.status = "retired"  # executor refuses anything not "published"
    await s.commit()
    await st.audit.append(
        "admin", "skill.retired", {"skill_id": skill_id, "version": version, "by": str(admin.id)}
    )
    return {"id": skill_id, "status": r.status}


# ---------------------------------------------------------------- repair queue


@router.get("/repair-queue/{item_id}")
async def repair_item(
    item_id: uuid.UUID,
    _: CurrentUser = Depends(admin_user),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    r = await s.get(RepairQueue, item_id)
    if r is None:
        raise HTTPException(404)
    return {
        "id": str(r.id),
        "skill_id": r.skill_id,
        "skill_version": r.skill_version,
        "step_id": r.step_id,
        "run_id": str(r.run_id) if r.run_id else None,
        "reason": r.reason,
        "status": r.status,
        "old_locator": r.old_locator,
        "new_locator": r.new_locator,
        "evidence": r.evidence,  # masked accessibility snippet only
        "created_at": r.created_at.isoformat(),
        "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
    }


@router.post("/repair-queue/{item_id}/dismiss")
async def dismiss_repair(
    item_id: uuid.UUID,
    admin: CurrentUser = Depends(admin_recent),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    r = await s.get(RepairQueue, item_id, with_for_update=True)
    if r is None:
        raise HTTPException(404)
    r.status, r.reviewer_id, r.reviewed_at = "dismissed", admin.id, st.clock.now()
    await s.commit()
    await st.audit.append("admin", "repair.dismissed", {"item": str(item_id)})
    return {"id": str(item_id), "status": r.status}


# ---------------------------------------------------------------- users


@router.get("/users")
async def users(
    _: CurrentUser = Depends(admin_user),
    s: AsyncSession = Depends(get_session),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> list[dict[str, Any]]:
    rows = (
        await s.execute(select(User).order_by(User.created_at).limit(limit).offset(offset))
    ).scalars()
    return [
        {
            "id": str(u.id),
            "display_name": u.display_name,
            "is_admin": u.is_admin,
            "created_at": u.created_at.isoformat(),
            "deleted": u.deleted_at is not None,
        }
        for u in rows
    ]


class UserPatch(BaseModel):
    is_admin: bool


@router.patch("/users/{user_id}")
async def patch_user(
    user_id: uuid.UUID,
    body: UserPatch,
    admin: CurrentUser = Depends(admin_recent),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    if user_id == admin.id:
        raise HTTPException(409, "admins cannot change their own role")
    u = await s.get(User, user_id, with_for_update=True)
    if u is None or u.deleted_at is not None:
        raise HTTPException(404)
    u.is_admin = body.is_admin
    # Role lives in the access token: sign the user out so the change applies now.
    await sessions.revoke_where(
        s, st.redis, st.clock.now(), st.settings.jwt_ttl_seconds, Session.user_id == user_id
    )
    await s.commit()
    await st.audit.append(
        "admin", "user.role_changed", {"user": str(user_id), "is_admin": body.is_admin}
    )
    return {"id": str(user_id), "is_admin": u.is_admin}


@router.post("/users/{user_id}/sessions/revoke")
async def revoke_user_sessions(
    user_id: uuid.UUID,
    _: CurrentUser = Depends(admin_recent),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, int]:
    n = await sessions.revoke_where(
        s, st.redis, st.clock.now(), st.settings.jwt_ttl_seconds, Session.user_id == user_id
    )
    await s.commit()
    await st.audit.append("admin", "user.sessions_revoked", {"user": str(user_id), "n": n})
    return {"revoked": n}


# ---------------------------------------------------------------- runs / audit / erasure


@router.get("/runs")
async def runs(
    _: CurrentUser = Depends(admin_user),
    s: AsyncSession = Depends(get_session),
    status: Literal["queued", "running", "succeeded", "blocked", "failed", "cancelled"]
    | None = None,
    limit: int = Query(50, ge=1, le=200),
) -> list[dict[str, Any]]:
    q = select(Run).order_by(Run.created_at.desc()).limit(limit)
    if status is not None:
        q = q.where(Run.status == status)
    return [
        {
            "id": str(r.id),
            "user_id": str(r.user_id),
            "skill_id": r.skill_id,
            "skill_version": r.skill_version,
            "status": r.status,
            "block_reason": r.block_reason,
            "created_at": r.created_at.isoformat(),
            "ended_at": r.ended_at.isoformat() if r.ended_at else None,
        }
        for r in (await s.execute(q)).scalars()
    ]


@router.get("/audit")
async def audit_events(
    _: CurrentUser = Depends(admin_user),
    s: AsyncSession = Depends(get_session),
    before: int | None = Query(None, ge=1),
    limit: int = Query(100, ge=1, le=500),
) -> list[dict[str, Any]]:
    q = select(AuditLog).order_by(AuditLog.seq.desc()).limit(limit)
    if before is not None:
        q = q.where(AuditLog.seq < before)
    return [
        {
            "seq": r.seq,
            "ts": r.ts,
            "actor": r.actor,
            "event_type": r.event_type,
            "run_id": r.run_id,
            "detail": r.detail,
        }
        for r in (await s.execute(q)).scalars()
    ]


@router.get("/deletion-jobs")
async def deletion_jobs(
    _: CurrentUser = Depends(admin_user), s: AsyncSession = Depends(get_session)
) -> list[dict[str, Any]]:
    rows = (
        await s.execute(select(DeletionJob).order_by(DeletionJob.requested_at.desc()).limit(100))
    ).scalars()
    return [
        {
            "id": str(j.id),
            "status": j.status,
            "requested_at": j.requested_at.isoformat(),
            "completed_at": j.completed_at.isoformat() if j.completed_at else None,
            "detail": j.detail,
        }
        for j in rows
    ]
