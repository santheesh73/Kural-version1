"""Forge community workflow: submit → sandbox → review → sign (docs/forge-community.md).

Who may do what is decided here, on the server, for every call:

* **Contributors** submit a skill version with fixture pages and fake test inputs. It
  becomes an unsigned draft (``skills`` row, status ``review``), is scanned for personal
  data, and is tested in the sandbox before anyone reviews it.
* **Reviewers** approve, ask for changes or reject, with a checklist. Never their own.
* **Maintainers** sign and publish through ``kural.skills.publishing.approve`` (the one
  place skills are signed), never their own, only after an approving review by someone
  else, a clean personal-data scan and a passing sandbox run, and only after naming
  every host the version adds. Signing needs a fresh passkey check (API layer).
* Maintainers can pull a published skill at once (one person: a kill switch must be
  fast), and handle reports from users.

So nobody can ship a skill alone: the author can't review or sign it, and the signer
needs someone else's approval. Every step is audited.
"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.audit.chain import AuditSink
from kural.contracts.forge import (
    MemberIn,
    PullReason,
    ReportIn,
    ReportResolution,
    ReviewIn,
    SignIn,
    SubmissionIn,
)
from kural.core.errors import KuralError
from kural.crypto.keyring import KeyRing
from kural.db.models import (
    ForgeContributor,
    ForgeReport,
    ForgeReview,
    ForgeRole,
    ForgeSubmission,
    SkillRow,
    User,
)
from kural.forge import pii, risk
from kural.forge.errors import ForgeRuleError
from kural.skills import publishing
from kural.skills.loader import parse_skill

OPEN = ("testing", "in_review", "test_failed", "pii_found")
SUBMISSIONS_PER_DAY = 10
REPORTS_PER_DAY = 10
MAX_FIXTURE_TOTAL = 1024 * 1024


# ---------------------------------------------------------------- members


async def roles_of(s: AsyncSession, user_id: uuid.UUID, *, include_admin: bool = True) -> set[str]:
    """Every role comes from the database, per call: the Forge roles and `users.is_admin`.
    Nothing here (or in the callers) trusts a flag from a token or the client (audit K-04)."""
    rows = (await s.execute(select(ForgeRole.role).where(ForgeRole.user_id == user_id))).all()
    out = {r for (r,) in rows}
    admin = await s.scalar(
        select(User.is_admin).where(User.id == user_id, User.deleted_at.is_(None))
    )
    if admin and include_admin:
        out.add("admin")
    return out


async def handle_of(s: AsyncSession, user_id: uuid.UUID | None) -> str | None:
    if user_id is None:
        return None
    c = await s.get(ForgeContributor, user_id)
    return c.handle if c else None


async def set_member(
    s: AsyncSession, user_id: uuid.UUID, body: MemberIn, by: uuid.UUID, audit: AuditSink
) -> None:
    taken = await s.scalar(
        select(ForgeContributor.user_id).where(
            ForgeContributor.handle == body.handle, ForgeContributor.user_id != user_id
        )
    )
    if taken is not None:
        raise ForgeRuleError("that handle is taken")
    c = await s.get(ForgeContributor, user_id)
    if c is None:
        s.add(ForgeContributor(user_id=user_id, handle=body.handle, languages=body.languages))
    else:
        c.handle, c.languages = body.handle, list(body.languages)
    await s.execute(delete(ForgeRole).where(ForgeRole.user_id == user_id))
    for r in sorted(set(body.roles)):
        s.add(ForgeRole(user_id=user_id, role=r, granted_by=by))
    await s.flush()
    await audit.append(
        "admin",
        "forge.member_set",
        {"member": body.handle, "roles": sorted(set(body.roles)), "languages": body.languages},
    )


# ---------------------------------------------------------------- submit


def _scan(body: SubmissionIn) -> list[dict[str, str]]:
    found: list[pii.Finding] = []
    for f in body.fixtures:
        found += pii.scan_html(f.html, f"fixture {f.method} {f.path}")
    for k, v in body.test_inputs.slots.items():
        found += pii.scan_text(v, f"test input {k}")
    for k, v in body.test_inputs.secrets.items():
        found += pii.scan_text(v, f"test secret {k}")
    found += pii.scan_text(body.note, "note")
    found += pii.scan_text(body.yaml, "skill")
    return [f.as_dict() for f in found]


async def _latest_published(s: AsyncSession, skill_id: str) -> SkillRow | None:
    return (
        await s.execute(
            select(SkillRow)
            .where(SkillRow.id == skill_id, SkillRow.status == "published")
            .order_by(SkillRow.version.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def _close_draft(s: AsyncSession, sub: ForgeSubmission, status: str) -> None:
    sub.status = status
    row = await s.get(SkillRow, (sub.skill_id, sub.skill_version), with_for_update=True)
    if row is not None and row.status == "review":
        row.status = "rejected"


async def submit(
    s: AsyncSession, author: uuid.UUID, body: SubmissionIn, audit: AuditSink, now: datetime
) -> ForgeSubmission:
    recent = await s.scalar(
        select(func.count()).where(
            ForgeSubmission.author_id == author,
            ForgeSubmission.created_at >= now - timedelta(days=1),
        )
    )
    if int(recent or 0) >= SUBMISSIONS_PER_DAY:
        raise ForgeRuleError("too many submissions today", 429)
    if sum(len(f.html.encode()) for f in body.fixtures) > MAX_FIXTURE_TOTAL:
        raise ForgeRuleError("fixtures are too large (1 MB in all)", 413)
    try:
        skill = parse_skill(body.yaml)
    except (KuralError, ValueError) as e:
        raise ForgeRuleError("invalid skill", 422) from e
    if skill.reviewers:
        # Review is recorded by the Forge itself; an author can't claim one.
        raise ForgeRuleError("leave 'reviewers' empty: the Forge records reviews", 422)
    if not body.fixtures:
        raise ForgeRuleError("add the fixture pages the sandbox should run on", 422)
    others = (
        await s.execute(
            select(ForgeSubmission).where(
                ForgeSubmission.skill_id == skill.id, ForgeSubmission.status.in_(OPEN)
            )
        )
    ).scalars()
    for prev in others:
        if prev.author_id != author:
            raise ForgeRuleError("another submission for this skill is still open")
        await _close_draft(s, prev, "withdrawn")
    await s.flush()
    try:
        draft = await publishing.create_draft(s, body.yaml, author, audit, origin="forge")
    except publishing.PublishError as e:
        raise ForgeRuleError(str(e)) from e
    old_row = await _latest_published(s, skill.id)
    old = parse_skill(old_row.yaml) if old_row is not None else None
    findings = _scan(body)
    sub = ForgeSubmission(
        skill_id=draft.id,
        skill_version=draft.version,
        author_id=author,
        status="pii_found" if findings else "testing",
        fixtures=[f.model_dump() for f in body.fixtures],
        test_inputs=body.test_inputs.model_dump(),
        note=body.note,
        minutes_claimed=body.minutes,
        pii_findings=findings,
        risk=risk.summarise(old, skill),
        updated_at=now,
    )
    s.add(sub)
    await s.flush()
    await audit.append(
        "admin",
        "forge.submitted",
        {
            "submission": str(sub.id),
            "skill_id": sub.skill_id,
            "version": sub.skill_version,
            "pii_findings": len(findings),
            "hosts_added": _strs(sub.risk.get("hosts_added")),
        },
    )
    return sub


async def withdraw(
    s: AsyncSession, sub_id: uuid.UUID, user: uuid.UUID, audit: AuditSink, now: datetime
) -> None:
    sub = await _get(s, sub_id)
    if sub.author_id != user:
        raise ForgeRuleError("only the author can withdraw a submission", 403)
    if sub.status not in OPEN:
        raise ForgeRuleError("this submission is closed")
    await _close_draft(s, sub, "withdrawn")
    sub.updated_at = now
    await audit.append("admin", "forge.withdrawn", {"submission": str(sub.id)})


async def _get(s: AsyncSession, sub_id: uuid.UUID) -> ForgeSubmission:
    sub = await s.get(ForgeSubmission, sub_id, with_for_update=True)
    if sub is None:
        raise ForgeRuleError("no such submission", 404)
    return sub


# ---------------------------------------------------------------- review and sign


async def _latest_verdicts(s: AsyncSession, sub_id: uuid.UUID) -> dict[uuid.UUID, ForgeReview]:
    rows = (
        await s.execute(
            select(ForgeReview)
            .where(ForgeReview.submission_id == sub_id)
            .order_by(ForgeReview.created_at)
        )
    ).scalars()
    out: dict[uuid.UUID, ForgeReview] = {}
    for r in rows:
        if r.reviewer_id is not None:
            out[r.reviewer_id] = r
    return out


async def review(
    s: AsyncSession,
    sub_id: uuid.UUID,
    reviewer: uuid.UUID,
    body: ReviewIn,
    audit: AuditSink,
    now: datetime,
) -> ForgeSubmission:
    sub = await _get(s, sub_id)
    if sub.author_id == reviewer:
        raise ForgeRuleError("you can't review your own submission", 403)
    if sub.status not in ("in_review", "test_failed", "pii_found"):
        raise ForgeRuleError("this submission is not open for review")
    if body.verdict == "approve":
        if sub.status != "in_review":
            raise ForgeRuleError("only a submission that passed the sandbox can be approved")
        missing = [k for k, v in body.checklist.model_dump().items() if not v]
        if missing:
            raise ForgeRuleError(f"tick every checklist item first: {missing}", 422)
    s.add(
        ForgeReview(
            submission_id=sub.id,
            reviewer_id=reviewer,
            verdict=body.verdict,
            checklist=body.checklist.model_dump(),
            minutes_confirmed=body.minutes_confirmed if body.verdict == "approve" else None,
            note=body.note,
        )
    )
    if body.verdict == "reject":
        await _close_draft(s, sub, "rejected")
    sub.updated_at = now
    await s.flush()
    await audit.append(
        "admin",
        "forge.reviewed",
        {"submission": str(sub.id), "verdict": body.verdict},
    )
    return sub


async def sign(
    s: AsyncSession,
    sub_id: uuid.UUID,
    maintainer: uuid.UUID,
    body: SignIn,
    *,
    signing_ring: KeyRing | None,
    public_ring: KeyRing,
    acl: set[str],
    audit: AuditSink,
    now: datetime,
) -> ForgeSubmission:
    sub = await _get(s, sub_id)
    if sub.author_id == maintainer:
        raise ForgeRuleError("you can't sign your own submission", 403)
    if sub.status != "in_review":
        raise ForgeRuleError("only a submission in review can be signed")
    if sub.pii_findings:
        raise ForgeRuleError("personal data was found in this submission")
    if not (sub.test_report or {}).get("passed"):
        raise ForgeRuleError("the sandbox run did not pass")
    verdicts = await _latest_verdicts(s, sub.id)
    approvals = [
        r for uid, r in verdicts.items() if r.verdict == "approve" and uid != sub.author_id
    ]
    if not approvals:
        raise ForgeRuleError("needs an approving review by someone other than the author")
    if any(r.verdict == "changes" for r in verdicts.values()):
        raise ForgeRuleError("a reviewer asked for changes")
    added = sorted(_strs(sub.risk.get("hosts_added")))
    if sorted({h.lower() for h in body.approve_hosts}) != added:
        # A contributor alone never widens where the browser may go: the maintainer
        # names every new host, and the egress ACL must already allow it.
        raise ForgeRuleError(f"approve exactly the new hosts: {added}", 422)
    try:
        await publishing.approve(
            s,
            sub.skill_id,
            sub.skill_version,
            maintainer,
            signing_ring=signing_ring,
            public_ring=public_ring,
            acl=acl,
            allow_solo=False,
            audit=audit,
        )
    except publishing.PublishError as e:
        raise ForgeRuleError(str(e)) from e
    sub.status, sub.signed_by, sub.signed_at, sub.updated_at = "published", maintainer, now, now
    await audit.append(
        "admin",
        "forge.signed",
        {"submission": str(sub.id), "skill_id": sub.skill_id, "version": sub.skill_version},
    )
    return sub


# ---------------------------------------------------------------- pull and reports


async def pull(
    s: AsyncSession,
    skill_id: str,
    maintainer: uuid.UUID,
    reason: PullReason,
    audit: AuditSink,
    now: datetime,
) -> int:
    """Retire every published version of a skill at once. Runs stop picking it up
    straight away (the executor refuses anything not published)."""
    rows = list(
        (
            await s.execute(
                select(SkillRow)
                .where(SkillRow.id == skill_id, SkillRow.status == "published")
                .with_for_update()
            )
        ).scalars()
    )
    if not rows:
        raise ForgeRuleError("no published version of that skill", 404)
    for r in rows:
        r.status = "retired"
    for rep in (
        await s.execute(
            select(ForgeReport).where(
                ForgeReport.skill_id == skill_id, ForgeReport.status == "open"
            )
        )
    ).scalars():
        rep.status, rep.resolution, rep.resolved_by, rep.resolved_at = (
            "resolved",
            "pulled",
            maintainer,
            now,
        )
    await audit.append(
        "admin",
        "forge.pulled",
        {"skill_id": skill_id, "versions": [r.version for r in rows], "reason": reason},
    )
    return len(rows)


async def report(
    s: AsyncSession, user: uuid.UUID, skill_id: str, body: ReportIn, audit: AuditSink, now: datetime
) -> ForgeReport:
    recent = await s.scalar(
        select(func.count()).where(
            ForgeReport.reporter_id == user, ForgeReport.created_at >= now - timedelta(days=1)
        )
    )
    if int(recent or 0) >= REPORTS_PER_DAY:
        raise ForgeRuleError("too many reports today", 429)
    exists = await s.scalar(
        select(func.count()).where(SkillRow.id == skill_id, SkillRow.status == "published")
    )
    if not exists:
        raise ForgeRuleError("no such skill", 404)
    rep = ForgeReport(
        skill_id=skill_id,
        skill_version=body.skill_version,
        reporter_id=user,
        reason=body.reason,
    )
    s.add(rep)
    await s.flush()
    await audit.append("user", "forge.reported", {"skill_id": skill_id, "reason": body.reason})
    return rep


async def resolve(
    s: AsyncSession,
    report_id: uuid.UUID,
    maintainer: uuid.UUID,
    resolution: ReportResolution,
    audit: AuditSink,
    now: datetime,
) -> None:
    rep = await s.get(ForgeReport, report_id, with_for_update=True)
    if rep is None:
        raise ForgeRuleError("no such report", 404)
    if rep.status != "open":
        raise ForgeRuleError("already resolved")
    if resolution == "pulled":
        await pull(s, rep.skill_id, maintainer, "other", audit, now)
    rep.status, rep.resolution, rep.resolved_by, rep.resolved_at = (
        "resolved",
        resolution,
        maintainer,
        now,
    )
    await audit.append(
        "admin", "forge.report_resolved", {"report": str(rep.id), "resolution": resolution}
    )


# ---------------------------------------------------------------- reputation and hours


async def reputation(s: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    subs = list(
        (
            await s.execute(select(ForgeSubmission).where(ForgeSubmission.author_id == user_id))
        ).scalars()
    )
    reviews = list(
        (await s.execute(select(ForgeReview).where(ForgeReview.reviewer_id == user_id))).scalars()
    )
    outcome = {
        sub.id: sub.status
        for sub in (
            await s.execute(
                select(ForgeSubmission).where(
                    ForgeSubmission.id.in_([r.submission_id for r in reviews])
                )
            )
        ).scalars()
    }
    decided = [r for r in reviews if outcome.get(r.submission_id) in ("published", "rejected")]
    agreed = sum(
        (r.verdict == "approve") == (outcome[r.submission_id] == "published") for r in decided
    )
    return {
        "submitted": len(subs),
        "accepted": sum(sub.status == "published" for sub in subs),
        "reviews": len(reviews),
        # How often a member's review matched what finally happened (review quality).
        "review_agreement": round(agreed / len(decided), 2) if decided else None,
        "minutes_confirmed": await _confirmed_minutes(s, [sub.id for sub in subs]),
    }


async def _confirmed_minutes(s: AsyncSession, sub_ids: list[uuid.UUID]) -> int:
    if not sub_ids:
        return 0
    rows = (
        await s.execute(
            select(ForgeReview.submission_id, func.max(ForgeReview.minutes_confirmed))
            .where(ForgeReview.submission_id.in_(sub_ids), ForgeReview.verdict == "approve")
            .group_by(ForgeReview.submission_id)
        )
    ).all()
    return int(sum(m or 0 for _, m in rows))


async def hours_csv(s: AsyncSession, user_id: uuid.UUID, handle: str) -> str:
    """A member's own contribution hours (e.g. for an NSS certificate): only time a
    reviewer confirmed counts as confirmed."""
    subs = list(
        (
            await s.execute(
                select(ForgeSubmission)
                .where(ForgeSubmission.author_id == user_id)
                .order_by(ForgeSubmission.created_at)
            )
        ).scalars()
    )
    confirmed: dict[uuid.UUID, int] = {}
    for sub in subs:
        confirmed[sub.id] = await _confirmed_minutes(s, [sub.id])
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["handle", "date", "skill", "version", "status", "hours_claimed", "hours_confirmed"])
    for sub in subs:
        w.writerow(
            [
                handle,
                sub.created_at.date().isoformat(),
                sub.skill_id,
                sub.skill_version,
                sub.status,
                f"{sub.minutes_claimed / 60:.1f}",
                f"{confirmed[sub.id] / 60:.1f}",
            ]
        )
    return out.getvalue()


def _strs(v: object) -> list[str]:
    return [str(x) for x in v] if isinstance(v, list) else []
