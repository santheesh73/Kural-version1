"""Forge community API: members, submissions, reviews, signing, pulls, reports and
translation review. The rules live in ``kural.forge.community`` and
``kural.forge.translations``; this module checks roles and wires them to HTTP.

Roles are read from the database on every request (``forge_roles``), so revoking one
takes effect at once. Every change needs a recent sign-in check; signing needs a fresh
passkey check (``passkey_stepup``).
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.deps import (
    CurrentUser,
    admin_recent,
    admin_user,
    current_user,
    get_session,
    get_state,
    passkey_stepup,
    recently_authenticated,
)
from kural.api.state import AppState
from kural.contracts.forge import (
    MemberIn,
    PullIn,
    ReportIn,
    ResolveIn,
    ReviewIn,
    SignIn,
    SubmissionIn,
    SubmissionView,
    TranslationReviewIn,
)
from kural.db.models import ForgeContributor, ForgeReport, ForgeReview, ForgeSubmission, SkillRow
from kural.forge import community, translations
from kural.forge.errors import ForgeRuleError
from kural.forge.roles import Role, holds
from kural.guard.allowlist import read_allowlist
from kural.skills import publishing

router = APIRouter()


@dataclass(frozen=True)
class Member:
    user: CurrentUser
    roles: frozenset[str]


def member(need: Role, *, recent: bool = False) -> Callable[..., Awaitable[Member]]:
    base = recently_authenticated if recent else current_user

    async def dep(u: CurrentUser = Depends(base), s: AsyncSession = Depends(get_session)) -> Member:
        roles = await community.roles_of(s, u.id, u.admin)
        if not holds(roles, need):
            raise HTTPException(403, f"{need} only")
        return Member(u, frozenset(roles))

    return dep


async def maintainer_signing(
    u: CurrentUser = Depends(passkey_stepup), s: AsyncSession = Depends(get_session)
) -> Member:
    roles = await community.roles_of(s, u.id, u.admin)
    if not holds(roles, "maintainer"):
        raise HTTPException(403, "maintainer only")
    return Member(u, frozenset(roles))


def _keys(v: object) -> list[str]:
    return sorted(str(k) for k in v) if isinstance(v, dict) else []


def _refuse(e: ForgeRuleError) -> HTTPException:
    return HTTPException(e.status, str(e))


# ---------------------------------------------------------------- members


@router.get("/forge/me")
async def forge_me(
    u: CurrentUser = Depends(current_user), s: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    roles = await community.roles_of(s, u.id, u.admin)
    c = await s.get(ForgeContributor, u.id)
    return {
        "handle": c.handle if c else None,
        "languages": c.languages if c else [],
        "roles": sorted(roles),
        "reputation": await community.reputation(s, u.id) if c else None,
    }


@router.get("/forge/members")
async def forge_members(
    _: CurrentUser = Depends(admin_user), s: AsyncSession = Depends(get_session)
) -> list[dict[str, Any]]:
    out = []
    for c in (
        await s.execute(select(ForgeContributor).order_by(ForgeContributor.handle))
    ).scalars():
        out.append(
            {
                "user_id": str(c.user_id),
                "handle": c.handle,
                "languages": c.languages,
                "roles": sorted(await community.roles_of(s, c.user_id, False)),
            }
        )
    return out


@router.put("/forge/members/{user_id}", status_code=204)
async def forge_set_member(
    user_id: uuid.UUID,
    body: MemberIn,
    admin: CurrentUser = Depends(admin_recent),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> None:
    try:
        await community.set_member(s, user_id, body, admin.id, st.audit)
    except ForgeRuleError as e:
        raise _refuse(e) from None
    await s.commit()


@router.get("/forge/me/hours.csv", response_class=PlainTextResponse)
async def forge_hours(
    m: Member = Depends(member("contributor")), s: AsyncSession = Depends(get_session)
) -> PlainTextResponse:
    handle = await community.handle_of(s, m.user.id) or "member"
    return PlainTextResponse(
        await community.hours_csv(s, m.user.id, handle),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="kural-forge-hours.csv"'},
    )


# ---------------------------------------------------------------- submissions


async def _view(s: AsyncSession, sub: ForgeSubmission, viewer: uuid.UUID) -> SubmissionView:
    reviews = (
        await s.execute(
            select(ForgeReview)
            .where(ForgeReview.submission_id == sub.id)
            .order_by(ForgeReview.created_at)
        )
    ).scalars()
    return SubmissionView(
        id=str(sub.id),
        skill_id=sub.skill_id,
        skill_version=sub.skill_version,
        author=await community.handle_of(s, sub.author_id),
        status=sub.status,
        note=sub.note,
        minutes_claimed=sub.minutes_claimed,
        pii_findings=sub.pii_findings,
        risk=sub.risk,
        test_report=sub.test_report,
        reviews=[
            {
                "reviewer": await community.handle_of(s, r.reviewer_id),
                "verdict": r.verdict,
                "checklist": r.checklist,
                "minutes_confirmed": r.minutes_confirmed,
                "note": r.note,
                "at": r.created_at.isoformat(),
            }
            for r in reviews
        ],
        you_are_author=sub.author_id == viewer,
        created_at=sub.created_at,
    )


@router.post("/forge/submissions")
async def forge_submit(
    body: SubmissionIn,
    m: Member = Depends(member("contributor", recent=True)),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> SubmissionView:
    try:
        sub = await community.submit(s, m.user.id, body, st.audit, st.clock.now())
    except ForgeRuleError as e:
        raise _refuse(e) from None
    await s.commit()
    if sub.status == "testing":
        st.dispatcher.dispatch_sandbox(str(sub.id))
    return await _view(s, sub, m.user.id)


@router.get("/forge/submissions")
async def forge_submissions(
    m: Member = Depends(member("contributor")), s: AsyncSession = Depends(get_session)
) -> list[dict[str, Any]]:
    q = select(ForgeSubmission).order_by(ForgeSubmission.created_at.desc()).limit(100)
    if not holds(m.roles, "reviewer"):
        q = q.where(ForgeSubmission.author_id == m.user.id)  # contributors see their own
    return [
        {
            "id": str(sub.id),
            "skill_id": sub.skill_id,
            "skill_version": sub.skill_version,
            "author": await community.handle_of(s, sub.author_id),
            "status": sub.status,
            "needs_attention": bool(sub.risk.get("needs_attention")),
            "you_are_author": sub.author_id == m.user.id,
            "created_at": sub.created_at.isoformat(),
        }
        for sub in (await s.execute(q)).scalars()
    ]


async def _visible(s: AsyncSession, sub_id: uuid.UUID, m: Member) -> ForgeSubmission:
    sub = await s.get(ForgeSubmission, sub_id)
    # A contributor sees only their own; another's is "not found", not "forbidden".
    if sub is None or (sub.author_id != m.user.id and not holds(m.roles, "reviewer")):
        raise HTTPException(404)
    return sub


@router.get("/forge/submissions/{sub_id}")
async def forge_submission(
    sub_id: uuid.UUID,
    m: Member = Depends(member("contributor")),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    sub = await _visible(s, sub_id, m)
    row = await s.get(SkillRow, (sub.skill_id, sub.skill_version))
    yaml_text = row.yaml if row else ""
    old = await publishing.previous_yaml(s, sub.skill_id, sub.skill_version)
    view = await _view(s, sub, m.user.id)
    return {
        **view.model_dump(mode="json"),
        "yaml": yaml_text,
        "diff": publishing.diff(
            old, yaml_text, f"v{sub.skill_version - 1}", f"v{sub.skill_version}"
        ),
        "fixtures": [
            {"n": i, "method": f["method"], "path": f["path"], "bytes": len(str(f["html"]))}
            for i, f in enumerate(sub.fixtures)
        ],
        "test_inputs": {
            # Names only: the fake values stay with the sandbox.
            "slots": _keys(sub.test_inputs.get("slots")),
            "secret_steps": _keys(sub.test_inputs.get("secrets")),
        },
    }


@router.get("/forge/submissions/{sub_id}/fixtures/{n}", response_class=PlainTextResponse)
async def forge_fixture(
    sub_id: uuid.UUID,
    n: int,
    m: Member = Depends(member("contributor")),
    s: AsyncSession = Depends(get_session),
) -> PlainTextResponse:
    sub = await _visible(s, sub_id, m)
    if not 0 <= n < len(sub.fixtures):
        raise HTTPException(404)
    # Plain text, never rendered: a captured page is untrusted markup.
    return PlainTextResponse(
        str(sub.fixtures[n]["html"]),
        headers={"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox"},
    )


@router.post("/forge/submissions/{sub_id}/withdraw", status_code=204)
async def forge_withdraw(
    sub_id: uuid.UUID,
    m: Member = Depends(member("contributor", recent=True)),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> None:
    try:
        await community.withdraw(s, sub_id, m.user.id, st.audit, st.clock.now())
    except ForgeRuleError as e:
        raise _refuse(e) from None
    await s.commit()


@router.post("/forge/submissions/{sub_id}/reviews")
async def forge_review(
    sub_id: uuid.UUID,
    body: ReviewIn,
    m: Member = Depends(member("reviewer", recent=True)),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> SubmissionView:
    try:
        sub = await community.review(s, sub_id, m.user.id, body, st.audit, st.clock.now())
    except ForgeRuleError as e:
        raise _refuse(e) from None
    await s.commit()
    return await _view(s, sub, m.user.id)


@router.post("/forge/submissions/{sub_id}/sign")
async def forge_sign(
    sub_id: uuid.UUID,
    body: SignIn,
    m: Member = Depends(maintainer_signing),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> SubmissionView:
    try:
        sub = await community.sign(
            s,
            sub_id,
            m.user.id,
            body,
            signing_ring=st.skill_signing_ring,
            public_ring=st.skill_ring,
            acl=read_allowlist(st.settings.proxy_allowlist_path),
            audit=st.audit,
            now=st.clock.now(),
        )
    except ForgeRuleError as e:
        raise _refuse(e) from None
    await s.commit()
    return await _view(s, sub, m.user.id)


@router.post("/forge/skills/{skill_id}/pull")
async def forge_pull(
    skill_id: str,
    body: PullIn,
    m: Member = Depends(member("maintainer", recent=True)),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        n = await community.pull(s, skill_id, m.user.id, body.reason, st.audit, st.clock.now())
    except ForgeRuleError as e:
        raise _refuse(e) from None
    await s.commit()
    return {"skill_id": skill_id, "retired_versions": n}


# ---------------------------------------------------------------- reports


@router.post("/skills/{skill_id}/report", status_code=202)
async def forge_report(
    skill_id: str,
    body: ReportIn,
    u: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    try:
        rep = await community.report(s, u.id, skill_id, body, st.audit, st.clock.now())
    except ForgeRuleError as e:
        raise _refuse(e) from None
    await s.commit()
    return {"id": str(rep.id), "status": "open"}


@router.get("/forge/reports")
async def forge_reports(
    _: Member = Depends(member("maintainer")), s: AsyncSession = Depends(get_session)
) -> list[dict[str, Any]]:
    rows = (
        await s.execute(select(ForgeReport).order_by(ForgeReport.created_at.desc()).limit(200))
    ).scalars()
    return [
        {
            "id": str(r.id),
            "skill_id": r.skill_id,
            "skill_version": r.skill_version,
            "reason": r.reason,
            "status": r.status,
            "resolution": r.resolution,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.post("/forge/reports/{report_id}/resolve", status_code=204)
async def forge_resolve(
    report_id: uuid.UUID,
    body: ResolveIn,
    m: Member = Depends(member("maintainer", recent=True)),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> None:
    try:
        await community.resolve(s, report_id, m.user.id, body.resolution, st.audit, st.clock.now())
    except ForgeRuleError as e:
        raise _refuse(e) from None
    await s.commit()


# ---------------------------------------------------------------- translations


@router.get("/forge/translations/{lang}")
async def forge_translation_list(
    lang: str,
    _: Member = Depends(member("reviewer")),
    s: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    try:
        return await translations.listing(s, lang)
    except ForgeRuleError as e:
        raise _refuse(e) from None


@router.post("/forge/translations/{lang}/reviews", status_code=204)
async def forge_translation_review(
    lang: str,
    body: TranslationReviewIn,
    m: Member = Depends(member("reviewer", recent=True)),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> None:
    try:
        await translations.review(s, lang, m.user.id, body, st.audit)
    except ForgeRuleError as e:
        raise _refuse(e) from None
    await s.commit()


@router.get("/forge/translations/{lang}/export")
async def forge_translation_export(
    lang: str,
    _: Member = Depends(member("maintainer")),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        return await translations.export(s, lang)
    except ForgeRuleError as e:
        raise _refuse(e) from None
