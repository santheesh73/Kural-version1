"""Runs: start (planner proposes), events (WS), confirm (Guard mints), secret (one-time)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import uuid
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api import dialogs
from kural.api import guardian_service as gs
from kural.api.deps import (
    CurrentUser,
    bearer,
    current_user,
    get_session,
    get_state,
    user_from_token,
)
from kural.api.guard_service import guard_binding, guard_helper_view, hashes_match
from kural.api.routers.files import challenge_urls, signed_path
from kural.api.state import AppState
from kural.consent.service import has_current
from kural.contracts.account import CancelResult
from kural.contracts.common import Bilingual
from kural.contracts.events import RunEvent
from kural.contracts.run import (
    ConfirmRequest,
    SecretRequest,
    StartRunRequest,
    StartRunResponse,
)
from kural.core.errors import KuralError, PolicyError
from kural.core.i18n import t
from kural.core.observability import GUARD_MISMATCH, PLANNER_OUTCOMES, TOKENS_MINTED
from kural.db.models import Run
from kural.dialog.engine import Context as DialogContext
from kural.dialog.engine import Dialog
from kural.executor.channels import (
    RedisChannels,
    k_cancel,
    k_confirm_tries,
    k_decline,
    k_events,
    k_pending,
    k_secret,
    k_token,
)
from kural.guard.allowlist import read_allowlist
from kural.guard.confirm import MAX_SILENCES, MAX_UNCLEAR, classify
from kural.guard.policy import check_rate
from kural.planner.llm import LLMError
from kural.profile.service import list_masked
from kural.skills.catalog import to_catalog
from kural.skills.repository import all_published, latest_published

router = APIRouter(prefix="/runs")


async def _own_run(s: AsyncSession, run_id: str, user: CurrentUser) -> Run:
    try:
        run = await s.get(Run, uuid.UUID(run_id))
    except ValueError as e:
        raise HTTPException(404) from e
    # Same 404 for "missing" and "not yours": no cross-user existence oracle.
    if run is None or run.user_id != user.id:
        raise HTTPException(404)
    return run


async def guard_check(
    st: AppState, s: AsyncSession, run: Run, step_id: str, rec: dict[str, Any]
) -> tuple[str, Bilingual]:
    """Guard derives hash + read-back itself. If the executor's hash disagrees, the
    executor is about to type something other than what the user heard: refuse, and
    stop the run."""
    try:
        guard_hash, read_back = await guard_binding(st, s, run, step_id, rec)
    except (KuralError, KeyError) as e:
        raise HTTPException(409, "cannot confirm this step") from e
    if not hashes_match(guard_hash, rec.get("values_hash")):
        await st.redis.set(k_decline(str(run.id), step_id), "1", ex=60)
        GUARD_MISMATCH.inc()
        await st.audit.append("guard", "guard.mismatch", {"step_id": step_id}, run_id=str(run.id))
        raise HTTPException(409, "values do not match what was read back; run stopped")
    return guard_hash, read_back


async def _with_guard_readback(
    st: AppState, s: AsyncSession, run: Run, ev: dict[str, Any]
) -> dict[str, Any]:
    """confirm.required events carry the GUARD's read-back, never the executor's.

    download.ready events get a fresh signed link (5 min) to the user's own file;
    captcha.required events get signed links to the challenge picture/audio.
    """
    if ev.get("type") == "captcha.required":
        urls = challenge_urls(st.settings.jwt_secret, ev.get("data"), str(run.user_id))
        return {**ev, "data": urls}
    if ev.get("type") == "download.ready" and isinstance(ev.get("data"), dict):
        ref = str(ev["data"].get("ref", ""))
        url = signed_path(st.settings.jwt_secret, ref, str(run.user_id))
        return {**ev, "data": {**ev["data"], "url": url}}
    if ev.get("type") != "confirm.required" or not ev.get("step_id"):
        return ev
    raw = await st.redis.get(k_pending(str(run.id), ev["step_id"]))
    if not raw:
        return ev
    try:
        _, read_back = await guard_binding(st, s, run, ev["step_id"], json.loads(raw))
    except (KuralError, KeyError):
        return ev
    return {**ev, "read_back": read_back.model_dump()}


@router.post("", response_model=StartRunResponse, response_model_exclude_none=True)
async def start_run(
    body: StartRunRequest,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> StartRunResponse:
    """Start a run, or carry on the conversation that leads to one.

    The planner only proposes; the dialog asks for anything missing one question at a
    time (authored questions, deterministic yes/no). Only when every slot is known is a
    run created and queued.
    """
    if not await has_current(s, user.id):
        # No run (and no planner call) without consent to the current notice.
        return StartRunResponse(status="consent_required", say=t("consent.required"))
    uid = str(user.id)
    if not await st.limiter.hit(f"planner:{uid}", limit=st.settings.planner_per_min, window_s=60):
        PLANNER_OUTCOMES.labels(outcome="rate_limited").inc()
        return StartRunResponse(status="busy", say=t("dialog.busy"))
    skills = await all_published(s, st.skill_ring, read_allowlist(st.settings.proxy_allowlist_path))
    catalog = to_catalog(ls.skill for ls in skills)
    saved = {f: l4 for f, l4, _ in await list_masked(s, user.id) if l4}
    dialog = Dialog(
        DialogContext(
            catalog,
            st.planner,
            saved,
            high=st.settings.planner_confidence_high,
            low=st.settings.planner_confidence_low,
        )
    )
    dialog_id = body.dialog_id or dialogs.new_id()
    try:
        if body.dialog_id:
            state = await dialogs.load(st, uid, body.dialog_id)
            if state is None:
                return StartRunResponse(status="no_match", say=t("dialog.expired"))
            out = await dialog.reply(
                state, body.utterance, confidence=body.confidence, silence=body.silence
            )
        else:
            out = await dialog.begin(body.utterance, body.lang)
    except LLMError:
        # Provider down and no keyword fallback configured: nothing happens.
        PLANNER_OUTCOMES.labels(outcome="llm_error").inc()
        return StartRunResponse(status="busy", say=t("dialog.busy"))
    PLANNER_OUTCOMES.labels(outcome=out.status).inc()
    if out.state is not None:
        await dialogs.save(st, uid, dialog_id, out.state)
        return StartRunResponse(
            status=out.status,
            dialog_id=dialog_id,
            skill_id=out.skill_id,
            expect=out.state.expect,
            say=out.say,
        )
    await dialogs.drop(st, uid, dialog_id)
    if out.status != "started":
        return StartRunResponse(status=out.status, say=out.say)
    assert out.skill_id is not None and out.run_slots is not None
    try:
        domain = next(ls.skill.domain_allowlist[0] for ls in skills if ls.skill.id == out.skill_id)
        await check_rate(st.limiter, uid, domain)
    except PolicyError as e:
        raise HTTPException(429, "rate limited") from e
    run = Run(
        user_id=user.id,
        skill_id=out.skill_id,
        lang=body.lang,
        slots_ciphertext=st.cipher.encrypt("run_slots", json.dumps(out.run_slots)),
    )
    s.add(run)
    await s.commit()
    await st.audit.append("user", "run.requested", {"skill_id": out.skill_id}, run_id=str(run.id))
    st.dispatcher.dispatch(str(run.id))
    return StartRunResponse(status="started", run_id=str(run.id), skill_id=out.skill_id)


@router.get("/{run_id}")
async def run_status(
    run_id: str,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    run = await _own_run(s, run_id, user)
    events = [
        await _with_guard_readback(st, s, run, json.loads(e))
        for e in await st.redis.lrange(k_events(run_id), 0, -1)
    ]
    return {
        "run_id": run_id,
        "skill_id": run.skill_id,
        "status": run.status,
        "block_reason": run.block_reason,
        "events": events,
    }


@router.websocket("/{run_id}/events")
async def run_events(ws: WebSocket, run_id: str) -> None:
    st: AppState = ws.app.state.kural
    # Token travels in Sec-WebSocket-Protocol ("kural.bearer, <jwt>"), never in the URL,
    # so it can't end up in access logs or proxies.
    protos = [p.strip() for p in ws.headers.get("sec-websocket-protocol", "").split(",")]
    token = protos[1] if len(protos) == 2 and protos[0] == "kural.bearer" else ""
    try:
        user = await user_from_token(st, token)
    except HTTPException:
        await ws.close(code=4401)
        return
    async with st.sm() as s0:
        try:
            run = await _own_run(s0, run_id, user)
        except HTTPException:
            await ws.close(code=4404)
            return

    async def relay(raw: str) -> None:
        ev = json.loads(raw)
        if ev.get("type") in ("confirm.required", "download.ready", "captcha.required"):
            async with st.sm() as s1:
                ev = await _with_guard_readback(st, s1, run, ev)
        await ws.send_text(json.dumps(ev, ensure_ascii=False))

    await ws.accept(subprotocol="kural.bearer")
    pubsub = st.redis.pubsub()
    await pubsub.subscribe(f"kural:run:{run_id}")
    sent = 0
    try:
        # Replay history first (events are already sanitised by the executor).
        for raw in await st.redis.lrange(k_events(run_id), 0, -1):
            await relay(raw.decode() if isinstance(raw, bytes) else raw)
            sent += 1
        while True:
            msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if msg is None:
                await asyncio.sleep(0.05)
                continue
            data = msg["data"].decode() if isinstance(msg["data"], bytes) else msg["data"]
            if json.loads(data).get("seq", 0) <= sent:
                continue
            sent = json.loads(data).get("seq", sent)
            await relay(data)
            if json.loads(data)["type"] in ("run.finished", "run.blocked", "run.cancelled"):
                break
    except WebSocketDisconnect:
        pass
    finally:
        await pubsub.unsubscribe()
        await pubsub.aclose()
        with contextlib.suppress(RuntimeError):
            await ws.close()


async def _pending(st: AppState, run_id: str, step_id: str, kind: str) -> dict[str, Any]:
    raw = await st.redis.get(k_pending(run_id, step_id))
    if not raw:
        raise HTTPException(409, "step is not awaiting input")
    rec: dict[str, Any] = json.loads(raw)
    if rec.get("kind") != kind:
        raise HTTPException(409, "step is not awaiting this input")
    return rec


@router.post("/{run_id}/steps/{step_id}/confirm")
async def confirm_step(
    run_id: str,
    step_id: str,
    body: ConfirmRequest,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    run = await _own_run(s, run_id, user)
    if await st.redis.exists(k_cancel(run_id)):
        # A cancelled run never gets another token, even for a step already pending.
        raise HTTPException(409, "run was cancelled")
    rec = await _pending(st, run_id, step_id, "confirm")
    if rec["user_id"] != str(user.id):
        raise HTTPException(404)
    # Deterministic matcher, never an LLM. Low-confidence "yes" and silence never confirm.
    verdict = classify(body.utterance, confidence=body.confidence, silence=body.silence)
    await st.audit.append(
        "guard",
        "confirm.heard",
        {
            "step_id": step_id,
            "verdict": verdict,
            "spoken": body.spoken or body.confidence is not None,
        },
        run_id=run_id,
    )
    if verdict != "yes":
        await st.redis.delete(k_confirm_tries(run_id, step_id, "yes_unscored"))
    if verdict in ("silence", "unclear"):
        key = k_confirm_tries(run_id, step_id, verdict)
        n = int(await st.redis.incr(key))
        await st.redis.expire(key, st.settings.confirm_timeout_s + 10)
        limit = MAX_SILENCES if verdict == "silence" else MAX_UNCLEAR
        if n >= limit:
            # Fail closed: repeated silence/unclear answers decline; nothing is submitted.
            await st.redis.set(k_decline(run_id, step_id), "1", ex=60)
            return {"confirmed": False, "status": "declined", "say": t("confirm.gave_up")}
        return {
            "confirmed": False,
            "status": "ask_again",
            "say": t("confirm.silence" if verdict == "silence" else "confirm.ask_yes_no"),
        }
    if verdict == "no":
        await st.redis.set(k_decline(run_id, step_id), "1", ex=60)
        return {"confirmed": False, "status": "declined"}
    if body.spoken and body.confidence is None:
        # Speech without a confidence score: we can't tell a clear "yes" from a
        # misheard one, so require two spoken yeses in a row before minting.
        key = k_confirm_tries(run_id, step_id, "yes_unscored")
        if int(await st.redis.incr(key)) < 2:
            await st.redis.expire(key, st.settings.confirm_timeout_s + 10)
            return {"confirmed": False, "status": "ask_again", "say": t("confirm.say_yes_again")}
    if st.minter is None:
        raise HTTPException(503, "guard key not loaded")
    guard_hash, read_back = await guard_check(st, s, run, step_id, rec)
    TOKENS_MINTED.labels("user").inc()
    tok = st.minter.mint(
        user_id=str(user.id),
        run_id=run_id,
        step_id=step_id,
        skill_id=rec["skill_id"],
        skill_version=rec["skill_version"],
        values_hash=guard_hash,  # the Guard's own hash, never the executor's claim
        kind="user",
    )
    await st.redis.set(k_token(run_id, step_id, "user"), tok, ex=st.settings.token_ttl_s)
    await st.audit.append(
        "guard",
        "token.minted",
        {"step_id": step_id, "kind": "user", "values_hash": guard_hash},
        run_id=run_id,
    )
    if "guardian" in rec.get("requires", []):
        # A second human must approve. Each active helper gets a signed single-use
        # link showing masked values; no helper (or no delivery) = fail closed.
        _, summary = await guard_helper_view(st, s, run, step_id, rec)
        expires = st.clock.now() + timedelta(seconds=st.settings.confirm_timeout_s)
        asked = await gs.request_links(st, s, run, step_id, "approve", guard_hash, summary, expires)
        if asked == 0:
            await st.redis.set(k_decline(run_id, step_id), "1", ex=60)
            await st.audit.append("guard", "guardian.none", {"step_id": step_id}, run_id=run_id)
            return {"confirmed": False, "status": "declined", "say": t("guardian.none")}
        return {"confirmed": True, "status": "awaiting_guardian", "say": t("guardian.waiting")}
    return {"confirmed": True, "status": "token_issued"}


@router.post("/{run_id}/steps/{step_id}/secret", status_code=204)
async def submit_secret(
    run_id: str,
    step_id: str,
    body: SecretRequest,
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    x_guardian_link: str | None = Header(default=None, max_length=1024),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> None:
    """The ONE way a secret reaches the executor. The user authenticates with their
    session; a helper with a signed single-use secret link bound to this exact run and
    step (and nothing else: it can't approve, read or reuse)."""
    if x_guardian_link is not None:
        try:
            link = await gs.open_link(st, s, x_guardian_link, "secret", lock=True)
        except gs.GuardianError as e:
            raise HTTPException(400, "not possible") from e
        if str(link.run.id) != run_id or link.req.step_id != step_id:
            raise HTTPException(400, "not possible")
        await _pending(st, run_id, step_id, "secret")
        await gs.consume(st, s, link, "used")
        actor = "guardian"
    else:
        if creds is None:
            raise HTTPException(401, "not authenticated")
        user = await user_from_token(st, creds.credentials)
        await _own_run(s, run_id, user)
        await _pending(st, run_id, step_id, "secret")
        actor = "user"
    # Secret lives only in Redis, 30 s TTL, read-once by the executor. Never logged,
    # never in events, never in the DB, never sent to the planner.
    await st.redis.set(k_secret(run_id, step_id), body.value, ex=st.settings.secret_ttl_s)
    await st.audit.append(actor, "secret.submitted", {"step_id": step_id}, run_id=run_id)  # type: ignore[arg-type]
    if actor == "guardian":
        await RedisChannels(st.redis).emit(
            RunEvent(
                type="progress.say",
                run_id=run_id,
                step_id=step_id,
                say=t("guardian.secret_entered"),
            )
        )


@router.post("/{run_id}/steps/{step_id}/secret/helper")
async def ask_helper_for_secret(
    run_id: str,
    step_id: str,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """ "Ask my helper to type it": e.g. the OTP went to the helper's phone, or the user
    can't see the keypad. Sends a secret-entry link to each active helper."""
    run = await _own_run(s, run_id, user)
    rec = await _pending(st, run_id, step_id, "secret")
    title = await _skill_title(st, s, run)
    # A CAPTCHA waits longer than a PIN (the helper has to look at it first).
    wait = st.settings.captcha_timeout_s if rec.get("captcha") else st.settings.secret_timeout_s
    expires = st.clock.now() + timedelta(seconds=wait)
    asked = await gs.request_links(st, s, run, step_id, "secret", "", title, expires)
    if asked == 0:
        return {"status": "no_helper", "say": t("guardian.none")}
    return {"status": "asked", "say": t("guardian.secret_asked")}


async def _skill_title(st: AppState, s: AsyncSession, run: Run) -> Bilingual:
    assert run.skill_id is not None
    ls = await latest_published(
        s, run.skill_id, st.skill_ring, read_allowlist(st.settings.proxy_allowlist_path)
    )
    return ls.skill.title


TERMINAL = ("succeeded", "blocked", "failed", "cancelled")


@router.post("/{run_id}/cancel")
async def cancel_run(
    run_id: str,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> CancelResult:
    """Stop a run. Safe at any point: the executor checks the flag before every action
    and while waiting for a confirmation or secret, and no token is minted after it."""
    await _own_run(s, run_id, user)
    # Lock the row so we race cleanly with the worker picking the run up.
    run = await s.get(Run, uuid.UUID(run_id), with_for_update=True)
    assert run is not None
    if run.status in TERMINAL:
        status = run.status
        await s.rollback()
        return CancelResult(status=status, cancelled=status == "cancelled")
    was = run.status
    await st.redis.set(k_cancel(run_id), "1", ex=86400)
    say = t("run.cancelled")
    if run.status == "queued":
        # The worker has not started: end it here; the worker will see a non-queued
        # run and do nothing.
        run.status = "cancelled"
        run.block_reason = "cancelled_by_user"
        run.ended_at = st.clock.now()
        await s.commit()
        await RedisChannels(st.redis).emit(RunEvent(type="run.cancelled", run_id=run_id, speak=say))
    else:
        await s.commit()
    await st.audit.append("user", "run.cancel_requested", {"was": was}, run_id=run_id)
    return CancelResult(
        status="cancelled" if run.status == "cancelled" else "cancelling", cancelled=True, say=say
    )
