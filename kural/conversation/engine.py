"""Conversation Engine: the channel-agnostic core of a conversation with Kural.

Every channel (PWA REST/WebSocket, WhatsApp, phone) calls these functions; a channel
only translates input and output. This is the v1 runs logic moved out of the HTTP
router unchanged, so the v1 guarantees hold on every channel by construction:

* the planner only proposes and the dialog asks authored questions (``start``);
* confirmation is the deterministic matcher, and only the Guard mints, with its own
  values hash (``confirm`` / ``guard_check``);
* a secret takes one path into the executor (``store_secret``);
* a cancelled run never gets another token (``confirm``, ``cancel``).

Errors are ``ConversationError(status, detail)``; the HTTP layer maps them to the same
status codes and messages as v1.
"""

from __future__ import annotations

import base64
import json
import uuid
from datetime import timedelta
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from kural.api import dialogs
from kural.api import guardian_service as gs
from kural.api.guard_service import guard_binding, guard_helper_view, guard_scope, hashes_match
from kural.api.routers.files import challenge_urls, signed_path
from kural.api.state import AppState
from kural.consent.service import has_current
from kural.contracts.account import CancelResult
from kural.contracts.common import Bilingual
from kural.contracts.events import RunEvent
from kural.contracts.form import FormView
from kural.contracts.run import ConfirmRequest, StartRunRequest, StartRunResponse
from kural.conversation import explore as explore_offer
from kural.core.errors import KuralError, PolicyError
from kural.core.i18n import t
from kural.core.observability import GUARD_MISMATCH, PLANNER_OUTCOMES, TOKENS_MINTED
from kural.core.spend import spending_as
from kural.db.models import Run
from kural.dialog.engine import Context as DialogContext
from kural.dialog.engine import Dialog
from kural.executor.channels import (
    RUN_FILE_FIELD,
    RedisChannels,
    k_cancel,
    k_confirm_tries,
    k_decline,
    k_file,
    k_pending,
    k_secret,
    k_token,
)
from kural.forms import service as forms
from kural.guard.allowlist import read_allowlist
from kural.guard.confirm import MAX_SILENCES, MAX_UNCLEAR, classify
from kural.guard.policy import check_rate
from kural.planner.llm import LLMError
from kural.profile.service import list_masked
from kural.skills.catalog import to_catalog
from kural.skills.repository import all_published, latest_published

TERMINAL = ("succeeded", "blocked", "failed", "cancelled")
SecretActor = Literal["user", "guardian"]


class ConversationError(Exception):
    """A refusal with the HTTP status and message v1 gave for it."""

    def __init__(self, status: int, detail: str | None = None) -> None:
        super().__init__(detail or str(status))
        self.status = status
        self.detail = detail


async def own_run(s: AsyncSession, run_id: str, user_id: uuid.UUID) -> Run:
    try:
        run = await s.get(Run, uuid.UUID(run_id))
    except ValueError as e:
        raise ConversationError(404) from e
    # Same 404 for "missing" and "not yours": no cross-user existence oracle.
    if run is None or run.user_id != user_id:
        raise ConversationError(404)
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
        raise ConversationError(409, "cannot confirm this step") from e
    if not hashes_match(guard_hash, rec.get("values_hash")):
        await st.redis.set(k_decline(str(run.id), step_id), "1", ex=60)
        GUARD_MISMATCH.inc()
        await st.audit.append("guard", "guard.mismatch", {"step_id": step_id}, run_id=str(run.id))
        raise ConversationError(409, "values do not match what was read back; run stopped")
    return guard_hash, read_back


async def with_guard_readback(
    st: AppState, s: AsyncSession, run: Run, ev: dict[str, Any]
) -> dict[str, Any]:
    """Prepare a run event for any channel.

    confirm.required events carry the GUARD's read-back, never the executor's.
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


async def start(
    st: AppState, s: AsyncSession, user_id: uuid.UUID, body: StartRunRequest
) -> StartRunResponse:
    """Start a run, or carry on the conversation that leads to one.

    The planner only proposes; the dialog asks for anything missing one question at a
    time (authored questions, deterministic yes/no). Only when every slot is known is a
    run created and queued.
    """
    if not await has_current(s, user_id):
        # No run (and no planner call) without consent to the current notice.
        return StartRunResponse(status="consent_required", say=t("consent.required"))
    uid = str(user_id)
    if not await st.limiter.hit(f"planner:{uid}", limit=st.settings.planner_per_min, window_s=60):
        PLANNER_OUTCOMES.labels(outcome="rate_limited").inc()
        return StartRunResponse(status="busy", say=t("dialog.busy"))
    skills = await all_published(s, st.skill_ring, read_allowlist(st.settings.proxy_allowlist_path))
    catalog = to_catalog(ls.skill for ls in skills)
    saved = {f: l4 for f, l4, _ in await list_masked(s, user_id) if l4}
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
    if body.dialog_id:
        offered = await explore_offer.pending(st, uid, body.dialog_id)
        if offered is not None:
            return await explore_offer.answer(
                st,
                s,
                user_id,
                body.dialog_id,
                offered,
                body.utterance,
                body.lang,
                confidence=body.confidence,
                silence=body.silence,
            )
    try:
        # Whatever model calls the planner makes are charged to this user's daily cap (K-10).
        with spending_as(uid):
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
    no_skill = (out.state is not None and out.state.expect == "rephrase") or (
        out.status == "no_match" and out.say == t("dialog.no_match")
    )
    if no_skill:
        # No skill fits. If an official site in the signed registry does, offer to look
        # there (read only); otherwise carry on as before (rephrase, then give up).
        offered_now = await explore_offer.offer(st, uid, body.utterance)
        if offered_now is not None:
            await dialogs.drop(st, uid, dialog_id)
            return offered_now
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
    if out.status == "form" and out.skill_id is not None:
        return await start_form(st, s, user_id, out.skill_id, body.lang)
    if out.status != "started":
        return StartRunResponse(status=out.status, say=out.say)
    assert out.skill_id is not None and out.run_slots is not None
    try:
        domain = next(ls.skill.domain_allowlist[0] for ls in skills if ls.skill.id == out.skill_id)
        await check_rate(st.limiter, uid, domain)
    except PolicyError as e:
        raise ConversationError(429, "rate limited") from e
    run = Run(
        user_id=user_id,
        skill_id=out.skill_id,
        lang=body.lang,
        slots_ciphertext=st.cipher.encrypt("run_slots", json.dumps(out.run_slots)),
    )
    s.add(run)
    await s.commit()
    await st.audit.append("user", "run.requested", {"skill_id": out.skill_id}, run_id=str(run.id))
    st.dispatcher.dispatch(str(run.id))
    return StartRunResponse(status="started", run_id=str(run.id), skill_id=out.skill_id)


async def open_form(
    st: AppState, s: AsyncSession, user_id: uuid.UUID, skill_id: str, lang: str
) -> FormView:
    """Start a form (or carry on its open draft): the copilot asks every field."""
    if not await has_current(s, user_id):
        raise ConversationError(403, "consent required")
    if not await st.limiter.hit(
        f"forms:{user_id}", limit=st.settings.forms_per_hour, window_s=3600
    ):
        raise ConversationError(429, "too many forms")
    try:
        return await forms.start(st, s, user_id, skill_id, lang)
    except forms.FormError as e:
        raise ConversationError(e.status, e.code) from e


async def start_form(
    st: AppState, s: AsyncSession, user_id: uuid.UUID, skill_id: str, lang: str
) -> StartRunResponse:
    """The planner picked a form skill (any channel)."""
    try:
        view = await open_form(st, s, user_id, skill_id, lang)
    except ConversationError as e:
        if e.status == 429:
            return StartRunResponse(status="busy", say=t("dialog.busy"))
        raise
    return StartRunResponse(status="form", form_id=view.id, skill_id=skill_id, say=view.say)


async def submit_form(st: AppState, s: AsyncSession, user_id: uuid.UUID, form_id: str) -> str:
    """The user said "ready": the checked answers become a run, created exactly as any
    other. Nothing is sent here: the executor fills the page, and at the submit step
    the Guard reads the WHOLE form back and mints one form-scoped token on the user's
    yes (and the helper's, if the form needs it). Returns the run id."""
    if not await has_current(s, user_id):
        raise ConversationError(403, "consent required")
    try:
        claimed = await forms.claim(st, s, user_id, form_id)
    except forms.FormError as e:
        raise ConversationError(e.status, e.code) from e
    try:
        await check_rate(st.limiter, str(user_id), claimed.skill.domain_allowlist[0])
    except PolicyError as e:
        raise ConversationError(429, "rate limited") from e
    run = Run(
        user_id=user_id,
        skill_id=claimed.skill.id,
        lang=claimed.row.lang,
        slots_ciphertext=st.cipher.encrypt("run_slots", json.dumps(claimed.slots)),
    )
    s.add(run)
    await s.flush()
    ttl = st.settings.form_attachment_hours * 3600
    for slot, data in claimed.files.items():
        # Re-encrypted under the run's key name: only this run's executor reads it, once.
        ct = st.cipher.encrypt(RUN_FILE_FIELD, base64.b64encode(data).decode())
        await st.redis.set(k_file(str(run.id), slot), ct, ex=ttl)
    await forms.consumed(st, s, claimed, run.id)
    await s.commit()
    await st.audit.append(
        "user", "run.requested", {"skill_id": claimed.skill.id, "form": True}, run_id=str(run.id)
    )
    st.dispatcher.dispatch(str(run.id))
    return str(run.id)


async def pending(st: AppState, run_id: str, step_id: str, kind: str) -> dict[str, Any]:
    raw = await st.redis.get(k_pending(run_id, step_id))
    if not raw:
        raise ConversationError(409, "step is not awaiting input")
    rec: dict[str, Any] = json.loads(raw)
    if rec.get("kind") != kind:
        raise ConversationError(409, "step is not awaiting this input")
    return rec


async def confirm(
    st: AppState,
    s: AsyncSession,
    user_id: uuid.UUID,
    run_id: str,
    step_id: str,
    body: ConfirmRequest,
) -> dict[str, Any]:
    """The user's answer to a read-back. Only a clear yes, from the run's owner, for the
    values the Guard itself derived, mints a token."""
    run = await own_run(s, run_id, user_id)
    if await st.redis.exists(k_cancel(run_id)):
        # A cancelled run never gets another token, even for a step already pending.
        raise ConversationError(409, "run was cancelled")
    rec = await pending(st, run_id, step_id, "confirm")
    if rec["user_id"] != str(user_id):
        raise ConversationError(404)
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
        raise ConversationError(503, "guard key not loaded")
    guard_hash, read_back = await guard_check(st, s, run, step_id, rec)
    scope = await guard_scope(st, s, run, step_id, rec)
    TOKENS_MINTED.labels("user").inc()
    tok = st.minter.mint(
        user_id=str(user_id),
        run_id=run_id,
        step_id=step_id,
        skill_id=rec["skill_id"],
        skill_version=rec["skill_version"],
        values_hash=guard_hash,  # the Guard's own hash, never the executor's claim
        kind="user",
        scope=scope,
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


async def store_secret(
    st: AppState, run_id: str, step_id: str, value: str, actor: SecretActor
) -> None:
    """THE path by which a secret reaches the executor, whatever channel it came from.

    The caller has already authenticated the actor and checked that this step is
    pending a secret. The value lives only in Redis, for ``secret_ttl_s`` (30 s), and the
    executor reads it once (GETDEL). It is never logged, never in events, never in the
    DB, never sent to the planner.
    """
    await st.redis.set(k_secret(run_id, step_id), value, ex=st.settings.secret_ttl_s)
    await st.audit.append(actor, "secret.submitted", {"step_id": step_id}, run_id=run_id)
    if actor == "guardian":
        await RedisChannels(st.redis).emit(
            RunEvent(
                type="progress.say",
                run_id=run_id,
                step_id=step_id,
                say=t("guardian.secret_entered"),
            )
        )


async def ask_helper_for_secret(
    st: AppState, s: AsyncSession, user_id: uuid.UUID, run_id: str, step_id: str
) -> dict[str, Any]:
    """ "Ask my helper to type it": e.g. the OTP went to the helper's phone, or the user
    can't see the keypad. Sends a secret-entry link to each active helper."""
    run = await own_run(s, run_id, user_id)
    rec = await pending(st, run_id, step_id, "secret")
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


async def cancel(st: AppState, s: AsyncSession, user_id: uuid.UUID, run_id: str) -> CancelResult:
    """Stop a run. Safe at any point: the executor checks the flag before every action
    and while waiting for a confirmation or secret, and no token is minted after it."""
    await own_run(s, run_id, user_id)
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
