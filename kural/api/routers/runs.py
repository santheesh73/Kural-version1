"""Runs: start (planner proposes), events (WS), confirm (Guard mints), secret (one-time)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.deps import CurrentUser, current_user, get_session, get_state, user_from_token
from kural.api.state import AppState
from kural.contracts.run import ConfirmRequest, SecretRequest, StartRunRequest
from kural.core.errors import PlannerValidationError, PolicyError
from kural.db.models import Run
from kural.executor.channels import k_decline, k_events, k_pending, k_secret, k_token
from kural.guard.allowlist import read_allowlist
from kural.guard.confirm import classify
from kural.guard.policy import check_rate
from kural.skills.catalog import to_catalog
from kural.skills.repository import all_published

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


@router.post("")
async def start_run(
    body: StartRunRequest,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    skills = await all_published(s, st.skill_ring, read_allowlist(st.settings.proxy_allowlist_path))
    catalog = to_catalog(ls.skill for ls in skills)
    try:
        proposal = st.planner.propose(body.utterance, catalog)
    except (LookupError, PlannerValidationError):
        return {
            "status": "no_match",
            "say": {"ta": "மன்னிக்கவும், அது எனக்குப் புரியவில்லை.", "en": "Sorry, I didn't understand."},
        }
    if proposal.missing_slots:
        return {
            "status": "needs_input",
            "skill_id": proposal.skill_id,
            "missing_slots": proposal.missing_slots,
            "say": proposal.clarifying_question.model_dump()
            if proposal.clarifying_question
            else None,
        }
    try:
        domain = next(
            ls.skill.domain_allowlist[0] for ls in skills if ls.skill.id == proposal.skill_id
        )
        await check_rate(st.limiter, str(user.id), domain)
    except PolicyError as e:
        raise HTTPException(429, "rate limited") from e
    run = Run(
        user_id=user.id,
        skill_id=proposal.skill_id,
        lang=body.lang,
        slots_ciphertext=st.cipher.encrypt("run_slots", json.dumps(proposal.slots)),
    )
    s.add(run)
    await s.commit()
    await st.audit.append(
        "user", "run.requested", {"skill_id": proposal.skill_id}, run_id=str(run.id)
    )
    st.dispatcher.dispatch(str(run.id))
    return {"status": "started", "run_id": str(run.id), "skill_id": proposal.skill_id}


@router.get("/{run_id}")
async def run_status(
    run_id: str,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    run = await _own_run(s, run_id, user)
    events = [json.loads(e) for e in await st.redis.lrange(k_events(run_id), 0, -1)]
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
        user = user_from_token(st, token)
    except HTTPException:
        await ws.close(code=4401)
        return
    async with st.sm() as s:
        try:
            await _own_run(s, run_id, user)
        except HTTPException:
            await ws.close(code=4404)
            return
    await ws.accept(subprotocol="kural.bearer")
    pubsub = st.redis.pubsub()
    await pubsub.subscribe(f"kural:run:{run_id}")
    sent = 0
    try:
        # Replay history first (events are already sanitised by the executor).
        for raw in await st.redis.lrange(k_events(run_id), 0, -1):
            await ws.send_text(raw.decode() if isinstance(raw, bytes) else raw)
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
            await ws.send_text(data)
            if json.loads(data)["type"] in ("run.finished", "run.blocked"):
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
    await _own_run(s, run_id, user)
    rec = await _pending(st, run_id, step_id, "confirm")
    if rec["user_id"] != str(user.id):
        raise HTTPException(404)
    verdict = classify(body.utterance)  # deterministic matcher, never an LLM
    await st.audit.append(
        "guard", "confirm.heard", {"step_id": step_id, "verdict": verdict}, run_id=run_id
    )
    if verdict == "no":
        await st.redis.set(k_decline(run_id, step_id), "1", ex=60)
        return {"confirmed": False, "status": "declined"}
    if verdict == "unclear":
        return {
            "confirmed": False,
            "status": "ask_again",
            "say": {"ta": "ஆம் அல்லது இல்லை என்று மட்டும் சொல்லுங்கள்.", "en": "Please say only yes or no."},
        }
    if st.minter is None:
        raise HTTPException(503, "guard key not loaded")
    tok = st.minter.mint(
        user_id=str(user.id),
        run_id=run_id,
        step_id=step_id,
        skill_id=rec["skill_id"],
        skill_version=rec["skill_version"],
        values_hash=rec["values_hash"],
        kind="user",
    )
    await st.redis.set(k_token(run_id, step_id, "user"), tok, ex=st.settings.token_ttl_s)
    await st.audit.append(
        "guard",
        "token.minted",
        {"step_id": step_id, "kind": "user", "values_hash": rec["values_hash"]},
        run_id=run_id,
    )
    if "guardian" in rec.get("requires", []):
        from kural.contracts.common import Bilingual

        st.notifier.request_approval(
            "paired-guardian", run_id, step_id, Bilingual.model_validate(rec["read_back"])
        )
        return {"confirmed": True, "status": "awaiting_guardian"}
    return {"confirmed": True, "status": "token_issued"}


@router.post("/{run_id}/steps/{step_id}/secret", status_code=204)
async def submit_secret(
    run_id: str,
    step_id: str,
    body: SecretRequest,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> None:
    await _own_run(s, run_id, user)
    await _pending(st, run_id, step_id, "secret")
    # Secret lives only in Redis, 30 s TTL, read-once by the executor. Never logged,
    # never in events, never in the DB, never sent to the planner.
    await st.redis.set(k_secret(run_id, step_id), body.value, ex=st.settings.secret_ttl_s)
    await st.audit.append("user", "secret.submitted", {"step_id": step_id}, run_id=run_id)
