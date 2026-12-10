"""Guardian (trusted helper): pairing, approval/secret links, revoke, activity.

User endpoints need a session. Helper endpoints (`/helper/*`) need no account: they
are authorised only by a pairing ticket or a signed single-use link, and every failure
returns the same generic error (no oracle for codes, numbers or links).
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api import guardian_service as gs
from kural.api.deps import (
    CurrentUser,
    current_user,
    get_session,
    get_state,
    recently_authenticated,
)
from kural.api.guard_service import guard_helper_view, guard_scope, hashes_match
from kural.api.routers.files import challenge_urls
from kural.api.state import AppState
from kural.contracts.common import Bilingual
from kural.contracts.skill import Action
from kural.core.i18n import t
from kural.core.observability import TOKENS_MINTED
from kural.db.models import Guardian, GuardianRequest, Run, User
from kural.executor.channels import k_decline, k_pending, k_token
from kural.guard.allowlist import read_allowlist
from kural.guard.confirm import classify
from kural.guardian.notify import FakeNotifier
from kural.skills.repository import latest_published

router = APIRouter()

NO = HTTPException(400, "not possible")  # one answer for every helper-side failure


# ------------------------------------------------------------------ models


class PairRequest(BaseModel):
    helper_contact: str = Field(min_length=3, max_length=32)


class Answer(BaseModel):
    """A spoken or typed yes/no, judged by the deterministic Guard matcher."""

    utterance: str = Field(max_length=200)
    confidence: float | None = Field(default=None, ge=0, le=1)
    spoken: bool = False


class GuardianView(BaseModel):
    id: str
    status: Literal["pending", "helper_verified", "active"]
    last4: str
    paired_at: datetime | None
    push: bool
    say: Bilingual | None = None


class ActivityItem(BaseModel):
    kind: str
    status: str
    run_id: str
    step_id: str
    created_at: datetime
    decided_at: datetime | None


class HelperStart(BaseModel):
    phone: str = Field(min_length=3, max_length=32)
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class HelperVerify(BaseModel):
    ticket: str = Field(min_length=10, max_length=64)
    otp: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")
    push: dict[str, Any] | None = None


class LinkBody(BaseModel):
    token: str = Field(min_length=20, max_length=1024)
    kind: Literal["approve", "secret"] = "approve"


class Decide(BaseModel):
    token: str = Field(min_length=20, max_length=1024)
    decision: Literal["approve", "deny"]


class LinkView(BaseModel):
    kind: Literal["approve", "secret"]
    summary: Bilingual
    expires_at: datetime
    for_name: str
    # The helper's page posts the secret to /runs/{run_id}/steps/{step_id}/secret with
    # the link as its only credential (ids are not secrets; the link is).
    run_id: str
    step_id: str
    # CAPTCHA help only: signed short-lived links to the challenge picture/audio (no user
    # data: just the site's puzzle, captured as that element alone).
    challenge: dict[str, str] | None = None


# ------------------------------------------------------------------ user side


def _view(g: Guardian, say: Bilingual | None = None) -> GuardianView:
    return GuardianView(
        id=str(g.id),
        status=g.status,
        last4=g.contact_last4 or "",
        paired_at=g.paired_at,
        push=g.push_ciphertext is not None,
        say=say,
    )


def _spaced(last4: str) -> str:
    return " ".join(last4)


async def _mine(s: AsyncSession, gid: str, user: CurrentUser) -> Guardian:
    try:
        g = await s.get(Guardian, uuid.UUID(gid), with_for_update=True)
    except ValueError as e:
        raise HTTPException(404) from e
    if g is None or g.user_id != user.id or g.revoked_at is not None:
        raise HTTPException(404)
    return g


@router.get("/guardians")
async def get_guardian(
    user: CurrentUser = Depends(current_user),
    s: AsyncSession = Depends(get_session),
) -> GuardianView | None:
    g = await gs.current(s, user.id)
    if g is None:
        return None
    say = None
    if g.status == "helper_verified":
        say = gs.fmt(t("guardian.confirm_pair"), last4=_spaced(g.contact_last4 or ""))
    return _view(g, say)


@router.post("/guardians/pair")
async def pair(
    body: PairRequest,
    # Adding the person who approves irreversible actions is sensitive: fresh re-auth.
    user: CurrentUser = Depends(recently_authenticated),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    u = await s.get(User, user.id)
    try:
        g, code = await gs.start_pairing(st, s, user.id, body.helper_contact, u.lang if u else "ta")
    except gs.GuardianError as e:
        raise HTTPException(409, "cannot start pairing") from e
    # The code is shown/spoken once; only its HMAC is stored.
    return {
        "guardian_id": str(g.id),
        "pairing_code": code,
        "expires_at": g.pairing_expires_at,
        "say": gs.fmt(t("guardian.pair_started"), code=_spaced(code)),
    }


@router.post("/guardians/{gid}/confirm")
async def confirm_pairing(
    gid: str,
    body: Answer,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    g = await _mine(s, gid, user)
    if g.status != "helper_verified":
        raise HTTPException(409, "helper has not verified yet")
    verdict = classify(body.utterance, confidence=body.confidence if body.spoken else None)
    if verdict == "yes":
        await gs.user_confirm(st, s, g)
        return {"status": "active", "say": t("guardian.paired_user")}
    if verdict == "no":
        await gs.revoke(st, s, g)
        return {"status": "cancelled", "say": t("guardian.revoked_user")}
    return {"status": "ask_again", "say": t("confirm.ask_yes_no")}


@router.post("/guardians/{gid}/revoke")
async def revoke(
    gid: str,
    body: Answer,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Voice revoke: removing a helper never needs re-auth (it only removes access;
    irreversible steps then fail closed), but it needs a clear yes."""
    g = await _mine(s, gid, user)
    verdict = classify(body.utterance, confidence=body.confidence if body.spoken else None)
    if verdict == "yes":
        await gs.revoke(st, s, g)
        return {"status": "revoked", "say": t("guardian.revoked_user")}
    if verdict == "no":
        return {"status": "kept"}
    return {"status": "ask_again", "say": t("confirm.ask_yes_no")}


@router.get("/guardians/activity")
async def activity(
    user: CurrentUser = Depends(current_user),
    s: AsyncSession = Depends(get_session),
) -> list[ActivityItem]:
    """Everything the user's helpers were asked and did (the user is always told)."""
    rows = (
        await s.execute(
            select(GuardianRequest)
            .join(Guardian, Guardian.id == GuardianRequest.guardian_id)
            .where(Guardian.user_id == user.id)
            .order_by(GuardianRequest.created_at.desc())
            .limit(50)
        )
    ).scalars()
    return [
        ActivityItem(
            kind=r.kind,
            status=r.status,
            run_id=str(r.run_id),
            step_id=r.step_id,
            created_at=r.created_at,
            decided_at=r.decided_at,
        )
        for r in rows
    ]


# ------------------------------------------------------------------ helper side


@router.get("/helper/vapid")
async def vapid(st: AppState = Depends(get_state)) -> dict[str, str]:
    return {"public_key": st.settings.vapid_public_key}


@router.post("/helper/pair/start", status_code=202)
async def helper_pair_start(
    body: HelperStart, st: AppState = Depends(get_state), s: AsyncSession = Depends(get_session)
) -> dict[str, str]:
    try:
        return {"ticket": await gs.helper_start(st, s, body.phone, body.code)}
    except gs.GuardianError as e:
        raise NO from e


@router.post("/helper/pair/verify")
async def helper_pair_verify(
    body: HelperVerify, st: AppState = Depends(get_state), s: AsyncSession = Depends(get_session)
) -> dict[str, str]:
    try:
        await gs.helper_verify(st, s, body.ticket, body.otp, body.push)
    except gs.GuardianError as e:
        raise NO from e
    return {"status": "helper_verified"}


async def _for_name(s: AsyncSession, run: Run) -> str:
    u = await s.get(User, run.user_id)
    return u.display_name if u else ""


async def _secret_label(st: AppState, s: AsyncSession, run: Run, step_id: str) -> Bilingual:
    assert run.skill_id is not None
    ls = await latest_published(
        s, run.skill_id, st.skill_ring, read_allowlist(st.settings.proxy_allowlist_path)
    )
    step = ls.skill.step(step_id)
    if step.action == Action.CAPTCHA:
        label = t("captcha.label")
    else:
        label = step.secret_prompt or Bilingual(ta="ரகசிய எண்", en="Secret PIN")
    return Bilingual(ta=f"{ls.skill.title.ta}. {label.ta}", en=f"{ls.skill.title.en}. {label.en}")


@router.post("/helper/links/view")
async def view_link(
    body: LinkBody, st: AppState = Depends(get_state), s: AsyncSession = Depends(get_session)
) -> LinkView:
    """What the helper is asked, masked (the token is POSTed, never in a URL)."""
    try:
        link = await gs.open_link(st, s, body.token, body.kind)
    except gs.GuardianError as e:
        raise NO from e
    challenge: dict[str, str] | None = None
    if body.kind == "secret":
        summary = await _secret_label(st, s, link.run, link.req.step_id)
        raw = await st.redis.get(k_pending(str(link.run.id), link.req.step_id))
        rec: dict[str, Any] = json.loads(raw) if raw else {}
        if rec.get("kind") == "secret" and rec.get("captcha"):
            challenge = challenge_urls(
                st.settings.jwt_secret, rec.get("media"), str(link.run.user_id)
            )
    else:
        raw = await st.redis.get(k_pending(str(link.run.id), link.req.step_id))
        if not raw:
            raise NO
        try:
            vh, summary = await guard_helper_view(
                st, s, link.run, link.req.step_id, json.loads(raw)
            )
        except Exception as e:
            raise NO from e
        if not hashes_match(vh, link.req.values_hash):
            raise NO
    return LinkView(
        kind=body.kind,
        summary=summary,
        expires_at=link.req.expires_at,
        for_name=await _for_name(s, link.run),
        run_id=str(link.run.id),
        step_id=link.req.step_id,
        challenge=challenge,
    )


@router.post("/helper/links/decide")
async def decide(
    body: Decide, st: AppState = Depends(get_state), s: AsyncSession = Depends(get_session)
) -> dict[str, str]:
    try:
        link = await gs.open_link(st, s, body.token, "approve", lock=True)
    except gs.GuardianError as e:
        raise NO from e
    run_id, step_id = str(link.run.id), link.req.step_id
    raw = await st.redis.get(k_pending(run_id, step_id))
    rec: dict[str, Any] = json.loads(raw) if raw else {}
    if rec.get("kind") != "confirm" or "guardian" not in rec.get("requires", []):
        raise NO
    if body.decision == "deny":
        await gs.consume(st, s, link, "denied")
        await st.redis.set(k_decline(run_id, step_id), "1", ex=60)
        await st.audit.append("guardian", "guardian.denied", {"step_id": step_id}, run_id=run_id)
        await gs.tell_user(st, run_id, step_id, "denied", t("guardian.denied"))
        return {"status": "denied"}
    if st.minter is None:
        raise HTTPException(503, "guard key not loaded")
    # Re-derive the values now: the helper approves exactly what the user approved,
    # or nothing (values changed / executor disagrees → refuse, run stops).
    try:
        vh, _ = await guard_helper_view(st, s, link.run, step_id, rec)
        scope = await guard_scope(st, s, link.run, step_id, rec)
    except Exception as e:
        raise NO from e
    if not (hashes_match(vh, link.req.values_hash) and hashes_match(vh, rec.get("values_hash"))):
        await st.redis.set(k_decline(run_id, step_id), "1", ex=60)
        await st.audit.append("guard", "guard.mismatch", {"step_id": step_id}, run_id=run_id)
        raise NO
    await gs.consume(st, s, link, "approved")
    TOKENS_MINTED.labels("guardian").inc()
    tok = st.minter.mint(
        user_id=rec["user_id"],
        run_id=run_id,
        step_id=step_id,
        skill_id=rec["skill_id"],
        skill_version=rec["skill_version"],
        values_hash=vh,
        kind="guardian",
        scope=scope,
    )
    await st.redis.set(k_token(run_id, step_id, "guardian"), tok, ex=st.settings.token_ttl_s)
    await st.audit.append(
        "guard",
        "token.minted",
        {"step_id": step_id, "kind": "guardian", "guardian_id": str(link.guardian.id)},
        run_id=run_id,
    )
    await gs.tell_user(st, run_id, step_id, "approved", t("guardian.approved"))
    return {"status": "approved"}


# ------------------------------------------------------------------ dev only


@router.get("/dev/guardian/outbox")
async def dev_outbox(
    user: CurrentUser = Depends(current_user), st: AppState = Depends(get_state)
) -> list[dict[str, Any]]:
    """DEV ONLY: messages the fake notifier would have sent (codes and links), so local
    E2E can play the helper. 404 outside dev, and when a real notifier is configured."""
    if not st.settings.is_dev or not isinstance(st.notifier, FakeNotifier):
        raise HTTPException(404)
    return [
        {"kind": m.kind, "code": m.code, "link": m.link, "phone_last4": (c.phone or "")[-4:]}
        for c, m in st.notifier.sent
    ]
