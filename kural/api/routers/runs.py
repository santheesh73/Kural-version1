"""Runs over HTTP (the PWA channel): start, events (WS), confirm, secret, cancel.

A thin adapter: the decisions live in the channel-agnostic Conversation Engine
(``kural.conversation.engine``), which every channel shares. This module only
authenticates the caller, maps engine refusals to HTTP errors, and streams events.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import Awaitable
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api import guardian_service as gs
from kural.api.deps import (
    CurrentUser,
    bearer,
    current_user,
    get_session,
    get_state,
    user_from_token,
)
from kural.api.state import AppState
from kural.contracts.account import CancelResult
from kural.contracts.run import (
    ConfirmRequest,
    SecretRequest,
    StartRunRequest,
    StartRunResponse,
)
from kural.conversation import engine
from kural.conversation.engine import ConversationError
from kural.executor.channels import k_events

router = APIRouter(prefix="/runs")


async def _http[T](call: Awaitable[T]) -> T:
    """Engine refusals become the HTTP errors v1 returned for them."""
    try:
        return await call
    except ConversationError as e:
        raise HTTPException(e.status, e.detail) from e


@router.post("", response_model=StartRunResponse, response_model_exclude_none=True)
async def start_run(
    body: StartRunRequest,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> StartRunResponse:
    """Start a run, or carry on the conversation that leads to one (see
    ``engine.start``)."""
    return await _http(engine.start(st, s, user.id, body))


@router.get("/{run_id}")
async def run_status(
    run_id: str,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    run = await _http(engine.own_run(s, run_id, user.id))
    events = [
        await engine.with_guard_readback(st, s, run, json.loads(e))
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
            run = await engine.own_run(s0, run_id, user.id)
        except ConversationError:
            await ws.close(code=4404)
            return

    async def relay(raw: str) -> None:
        ev = json.loads(raw)
        if ev.get("type") in ("confirm.required", "download.ready", "captcha.required"):
            async with st.sm() as s1:
                ev = await engine.with_guard_readback(st, s1, run, ev)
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


@router.post("/{run_id}/steps/{step_id}/confirm")
async def confirm_step(
    run_id: str,
    step_id: str,
    body: ConfirmRequest,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _http(engine.confirm(st, s, user.id, run_id, step_id, body))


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
    """A secret from the PWA. The user authenticates with their session; a helper with a
    signed single-use secret link bound to this exact run and step (and nothing else: it
    can't approve, read or reuse). Either way it goes through ``engine.store_secret``."""
    if x_guardian_link is not None:
        try:
            link = await gs.open_link(st, s, x_guardian_link, "secret", lock=True)
        except gs.GuardianError as e:
            raise HTTPException(400, "not possible") from e
        if str(link.run.id) != run_id or link.req.step_id != step_id:
            raise HTTPException(400, "not possible")
        await _http(engine.pending(st, run_id, step_id, "secret"))
        await gs.consume(st, s, link, "used")
        await engine.store_secret(st, run_id, step_id, body.value, "guardian")
        return
    if creds is None:
        raise HTTPException(401, "not authenticated")
    user = await user_from_token(st, creds.credentials)
    await _http(engine.own_run(s, run_id, user.id))
    await _http(engine.pending(st, run_id, step_id, "secret"))
    await engine.store_secret(st, run_id, step_id, body.value, "user")


@router.post("/{run_id}/steps/{step_id}/secret/helper")
async def ask_helper_for_secret(
    run_id: str,
    step_id: str,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _http(engine.ask_helper_for_secret(st, s, user.id, run_id, step_id))


@router.post("/{run_id}/cancel")
async def cancel_run(
    run_id: str,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> CancelResult:
    return await _http(engine.cancel(st, s, user.id, run_id))
