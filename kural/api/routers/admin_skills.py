"""Admin: Skill Forge, drafts and two-person review, repair proposals, skill health,
eval results and the egress ACL.

Every change needs a recent re-auth (``admin_recent``) and is audited. Rules live in
``kural.skills.publishing`` (review, signing), ``kural.forge.compiler`` (recordings) and
``kural.repair`` (proposals); this module only wires them to HTTP.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.deps import (
    CurrentUser,
    admin_recent,
    admin_user,
    get_session,
    get_state,
    is_admin_now,
    passkey_stepup,
)
from kural.api.state import AppState
from kural.contracts.skill import Locator, Skill
from kural.core.errors import KuralError
from kural.crypto.signing import verify_skill
from kural.db.models import EvalRun, ForgeRecording, ForgeSubmission, RepairQueue, Run, SkillRow
from kural.forge import risk
from kural.forge.compiler import ForgeError, Recording, compile_draft, validate_recording
from kural.guard.allowlist import missing_from_acl, read_allowlist
from kural.llm.factory import build_llm
from kural.repair.queue import HeuristicProposer, LlmProposer
from kural.skills import publishing
from kural.skills.edit import replace_locator
from kural.skills.loader import parse_skill

router = APIRouter(prefix="/admin")


def _acl(st: AppState) -> set[str]:
    return read_allowlist(st.settings.proxy_allowlist_path)


def _refuse(e: Exception) -> HTTPException:
    # Messages from our own rule checks are safe to show an admin; nothing else is.
    if isinstance(e, publishing.PublishError | ForgeError):
        return HTTPException(409, str(e))
    if isinstance(e, KuralError | ValidationError | ValueError):
        return HTTPException(422, "invalid skill")
    raise e


# ---------------------------------------------------------------- drafts + review


class DraftIn(BaseModel):
    yaml: str = Field(max_length=publishing.MAX_YAML)


@router.post("/skills/drafts")
async def create_draft(
    body: DraftIn,
    admin: CurrentUser = Depends(admin_recent),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        d = await publishing.create_draft(s, body.yaml, admin.id, st.audit, origin="upload")
    except (KuralError, ValueError) as e:
        raise _refuse(e) from None
    await s.commit()
    return {"id": d.id, "version": d.version, "status": "review"}


@router.get("/skills/{skill_id}/{version}/review")
async def review_view(
    skill_id: str,
    version: int,
    admin: CurrentUser = Depends(admin_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    row = await s.get(SkillRow, (skill_id, version))
    if row is None:
        raise HTTPException(404)
    old = await publishing.previous_yaml(s, skill_id, version)
    try:
        missing = publishing.hosts_missing(row.yaml, _acl(st))
    except KuralError:
        missing = []
    solo = st.settings.allow_solo_review and st.settings.is_dev
    # The same risk summary the Forge shows, so a plain admin review can't miss a
    # lowered risk, a changed secret/allow-list/helper rule, or a new `lookup` click.
    risk_summary: dict[str, Any] | None = None
    try:
        prev: Skill | None = None
        old_unreadable = False
        if old:
            try:
                prev = parse_skill(old)
            except KuralError:
                # An older version the stricter schema no longer accepts: compare against
                # nothing, and say so, rather than hiding the review's risk summary.
                old_unreadable = True
        risk_summary = risk.summarise(prev, parse_skill(row.yaml))
        risk_summary["previous_unreadable"] = old_unreadable
    except KuralError:
        risk_summary = None
    return {
        "id": skill_id,
        "version": version,
        "status": row.status,
        "yaml": row.yaml,
        "diff": publishing.diff(old, row.yaml, f"v{version - 1}", f"v{version}"),
        "hosts_missing_from_acl": missing,
        "has_todo": "TODO:" in row.yaml,
        "you_are_author": row.author_id == admin.id,
        "solo_review_allowed": solo,
        "risk": risk_summary,
    }


async def admin_stepup(
    u: CurrentUser = Depends(passkey_stepup), s: AsyncSession = Depends(get_session)
) -> CurrentUser:
    """Signing needs admin (from the database) + a fresh passkey check, as Forge
    maintainers do."""
    if not await is_admin_now(s, u.id):
        raise HTTPException(403, "admin only")
    return u


@router.post("/skills/{skill_id}/{version}/approve")
async def approve(
    skill_id: str,
    version: int,
    admin: CurrentUser = Depends(admin_stepup),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    forge = await s.scalar(
        select(ForgeSubmission.id).where(
            ForgeSubmission.skill_id == skill_id, ForgeSubmission.skill_version == version
        )
    )
    if forge is not None:
        # A Forge draft must go through its sandbox run, personal-data scan, reviewer
        # checklist and host approval: never around them.
        raise HTTPException(409, "this draft is a Forge submission: review and sign it there")
    try:
        await publishing.approve(
            s,
            skill_id,
            version,
            admin.id,
            signing_ring=st.skill_signing_ring,
            public_ring=st.skill_ring,
            acl=_acl(st),
            # The override only ever works in dev/test, whatever the setting says.
            allow_solo=st.settings.allow_solo_review and st.settings.is_dev,
            audit=st.audit,
        )
    except (KuralError, ValueError) as e:
        raise _refuse(e) from None
    await s.commit()
    return {"id": skill_id, "status": "published"}


@router.post("/skills/{skill_id}/{version}/reject")
async def reject(
    skill_id: str,
    version: int,
    admin: CurrentUser = Depends(admin_recent),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    try:
        await publishing.reject(s, skill_id, version, admin.id, st.audit)
    except KuralError as e:
        raise _refuse(e) from None
    await s.commit()
    return {"id": skill_id, "status": "rejected"}


# ---------------------------------------------------------------- Skill Forge


@router.post("/forge/recordings")
async def upload_recording(
    body: Recording,
    admin: CurrentUser = Depends(admin_recent),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        host = validate_recording(body)
    except ForgeError as e:
        raise _refuse(e) from None
    rec = ForgeRecording(
        author_id=admin.id,
        target_host=host,
        start_url=body.start_url,
        steps=[x.model_dump(mode="json", exclude_none=True) for x in body.steps],
        status="uploaded",
    )
    s.add(rec)
    await s.commit()
    await st.audit.append(
        "admin", "forge.uploaded", {"recording": str(rec.id), "steps": len(body.steps)}
    )
    return {"id": str(rec.id), "target_host": host, "steps": len(body.steps)}


@router.get("/forge/recordings")
async def recordings(
    _: CurrentUser = Depends(admin_user), s: AsyncSession = Depends(get_session)
) -> list[dict[str, Any]]:
    rows = (
        await s.execute(select(ForgeRecording).order_by(ForgeRecording.created_at.desc()).limit(50))
    ).scalars()
    return [
        {
            "id": str(r.id),
            "target_host": r.target_host,
            "steps": len(r.steps),
            "status": r.status,
            "draft_skill_id": r.draft_skill_id,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


class CompileIn(BaseModel):
    skill_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    title_en: str = Field(min_length=1, max_length=120)


@router.post("/forge/recordings/{rec_id}/compile")
async def compile_recording(
    rec_id: uuid.UUID,
    body: CompileIn,
    _: CurrentUser = Depends(admin_recent),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    rec = await s.get(ForgeRecording, rec_id, with_for_update=True)
    if rec is None or not rec.start_url:
        raise HTTPException(404)
    try:
        # Re-validated on the way out too: the stored steps are never trusted blindly.
        recording = Recording.model_validate({"start_url": rec.start_url, "steps": rec.steps})
        version = await publishing.latest_version(s, body.skill_id) + 1
        text = compile_draft(body.skill_id, version, body.title_en, recording)
    except (ForgeError, ValidationError, ValueError) as e:
        raise _refuse(e) from None
    rec.status, rec.draft_skill_id = "compiled", body.skill_id
    await s.commit()
    await st.audit.append("admin", "forge.compiled", {"recording": str(rec_id)})
    # Returned for editing; it becomes a draft only via POST /admin/skills/drafts.
    return {"yaml": text}


# ---------------------------------------------------------------- repair


def _proposer(st: AppState) -> HeuristicProposer | LlmProposer:
    llm = build_llm(st.settings)
    return LlmProposer(llm) if llm is not None else HeuristicProposer()


@router.post("/repair-queue/{item_id}/propose")
async def propose_repair(
    item_id: uuid.UUID,
    _: CurrentUser = Depends(admin_recent),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    item = await s.get(RepairQueue, item_id, with_for_update=True)
    if item is None:
        raise HTTPException(404)
    if item.status not in ("open", "check_failed") or not item.old_locator:
        raise HTTPException(409, "nothing to propose for this item")
    snapshot = str((item.evidence or {}).get("snapshot") or "")
    row = await s.get(SkillRow, (item.skill_id, item.skill_version))
    action = parse_skill(row.yaml).step(item.step_id).action.value if row else "click"
    old = Locator.model_validate(item.old_locator)
    proposer = _proposer(st)
    new = await proposer.propose(old, action, snapshot)
    if new is None and isinstance(proposer, LlmProposer):
        new = await HeuristicProposer().propose(old, action, snapshot)
    if new is None or new == old:
        item.status = "no_proposal"
        await s.commit()
        return {"id": str(item_id), "status": item.status}
    item.new_locator = new.model_dump(exclude_none=True)
    item.status = "proposed"
    await s.commit()
    await st.audit.append("admin", "repair.proposed", {"item": str(item_id)})
    st.dispatcher.dispatch_probe(str(item_id))
    return {"id": str(item_id), "status": "proposed", "new_locator": item.new_locator}


@router.post("/repair-queue/{item_id}/accept")
async def accept_repair(
    item_id: uuid.UUID,
    admin: CurrentUser = Depends(admin_recent),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    item = await s.get(RepairQueue, item_id, with_for_update=True)
    if item is None:
        raise HTTPException(404)
    # Only a re-checked proposal, or one a human must check by hand (write skills).
    if item.status not in ("verified", "needs_manual_check") or not item.new_locator:
        raise HTTPException(409, "proposal is not checked")
    row = await s.get(SkillRow, (item.skill_id, item.skill_version))
    if row is None:
        raise HTTPException(404)
    try:
        version = await publishing.latest_version(s, item.skill_id) + 1
        text = replace_locator(
            row.yaml, item.step_id, Locator.model_validate(item.new_locator), version=version
        )
        d = await publishing.create_draft(s, text, admin.id, st.audit, origin="repair")
    except (KuralError, ValueError) as e:
        raise _refuse(e) from None
    item.status, item.reviewer_id, item.reviewed_at = "accepted", admin.id, st.clock.now()
    await s.commit()
    await st.audit.append(
        "admin", "repair.accepted", {"item": str(item_id), "draft_version": d.version}
    )
    return {"id": str(item_id), "status": "accepted", "draft": {"id": d.id, "version": d.version}}


# ---------------------------------------------------------------- health, evals, ACL


@router.get("/health/skills")
async def skill_health(
    _: CurrentUser = Depends(admin_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    """Per published skill: does it still load (signature, schema, ACL), how did its
    recent runs end, and how many drifts wait for repair."""
    acl = _acl(st)
    since = st.clock.now() - timedelta(days=7)
    out = []
    rows = (
        await s.execute(
            select(SkillRow).where(SkillRow.status == "published").order_by(SkillRow.id)
        )
    ).scalars()
    for r in rows:
        try:
            verify_skill(r.yaml, r.signature, st.skill_ring)
            missing = missing_from_acl(parse_skill(r.yaml), acl)
            loads = not missing
        except (KuralError, ValueError):
            loads, missing = False, []
        counts = dict(
            (
                await s.execute(
                    select(Run.status, func.count())
                    .where(Run.skill_id == r.id, Run.created_at >= since)
                    .group_by(Run.status)
                )
            ).all()
        )
        drifts = await s.scalar(
            select(func.count()).where(
                RepairQueue.skill_id == r.id, RepairQueue.status.in_(("open", "proposed"))
            )
        )
        total = sum(counts.values())
        out.append(
            {
                "id": r.id,
                "version": r.version,
                "loads": loads,
                "hosts_missing_from_acl": missing,
                "runs_7d": total,
                "succeeded_7d": counts.get("succeeded", 0),
                "failed_7d": counts.get("failed", 0) + counts.get("blocked", 0),
                "open_drifts": int(drifts or 0),
            }
        )
    return out


@router.get("/evals")
async def evals(
    _: CurrentUser = Depends(admin_user), s: AsyncSession = Depends(get_session)
) -> list[dict[str, Any]]:
    rows = (
        await s.execute(select(EvalRun).order_by(EvalRun.created_at.desc()).limit(50))
    ).scalars()
    return [
        {
            "id": str(e.id),
            "suite": e.suite,
            "git_sha": e.git_sha,
            "passed": e.passed,
            "metrics": e.metrics,
            "created_at": e.created_at.isoformat(),
        }
        for e in rows
    ]


@router.get("/acl")
async def acl_status(
    _: CurrentUser = Depends(admin_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, list[str]]:
    """Hosts the egress proxy allows now vs. what published + in-review skills need.
    Regenerate with ``scripts/gen_proxy_acl.py --from-db`` and reload the proxy."""
    current = _acl(st)
    needed: set[str] = set()
    for r in (
        await s.execute(select(SkillRow).where(SkillRow.status.in_(("published", "review"))))
    ).scalars():
        try:
            needed.update(h.lower() for h in parse_skill(r.yaml).domain_allowlist)
        except KuralError:
            continue
    return {
        "current": sorted(current),
        "needed": sorted(needed),
        "missing": sorted(needed - current),
    }
