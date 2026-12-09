"""v2 phone channel: the provider's answer webhook, the call media socket, and the phone
PIN (docs/channels.md, "Phone").

* ``POST /channels/phone/{provider}/webhook``: Twilio (signed form post) or the dev/test
  fake. A verified call gets TwiML that opens the media stream with a single-use,
  60-second token; the caller number comes from this signed request only.
* ``WS /channels/phone/{provider}/media``: accepted only with that token (Twilio, fake) or
  the flow's stream secret (Exotel); then ``kural.conversation.call`` runs the call.
* ``GET/PUT /me/phone-pin``: whether a PIN is set or locked; setting one needs a recent
  re-auth.
"""

from __future__ import annotations

import asyncio
import contextlib
import json

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.websockets import WebSocketDisconnect

from kural.api.deps import CurrentUser, current_user, get_session, get_state, recently_authenticated
from kural.api.state import AppState
from kural.channels.phone.providers import Exotel, Provider
from kural.contracts.channel import PhonePinStatus, SetPhonePinRequest
from kural.conversation import call as calls
from kural.conversation import phone_pin

router = APIRouter()


def _provider(st: AppState, name: str) -> Provider:
    p = st.phone
    if p is None or p.name != name:
        raise HTTPException(404)
    return p


def _base(st: AppState, request_base: str) -> str:
    # Signatures cover the exact public URL; behind a proxy that is configured, not the
    # Host header (which a caller controls).
    return (st.settings.phone_public_base_url or request_base).rstrip("/")


@router.post("/channels/phone/{provider}/webhook")
async def answer_call(provider: str, request: Request) -> Response:
    st: AppState = request.app.state.kural
    p = _provider(st, provider)
    if p.name == "fake":
        form = {k: str(v) for k, v in (await request.json()).items()}
    else:
        form = {k: str(v) for k, v in (await request.form()).items()}
    base = _base(st, str(request.base_url))
    url = f"{base}{request.url.path}"
    if request.url.query:
        url += f"?{request.url.query}"
    if not p.verify_webhook(url, form, {k.lower(): v for k, v in request.headers.items()}):
        raise HTTPException(401, "bad signature")
    who = p.call_of(form)
    if who is None:
        raise HTTPException(422)
    call_id, caller = who
    token = await calls.mint_stream_token(st, call_id, caller)
    ws_base = base.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
    ans = p.answer(f"{ws_base}/channels/phone/{p.name}/media", token)
    return Response(ans.body, media_type=ans.media_type)


@router.websocket("/channels/phone/{provider}/media")
async def call_media(ws: WebSocket, provider: str) -> None:
    st: AppState = ws.app.state.kural
    p = st.phone
    if p is None or p.name != provider:
        await ws.close(code=1008)
        return
    if isinstance(p, Exotel) and not p.stream_ok(ws.query_params):
        await ws.close(code=1008)
        return
    await ws.accept()
    try:
        start = None
        for _ in range(5):  # "connected" comes first on Twilio
            frame = p.parse(await asyncio.wait_for(ws.receive_text(), timeout=10))
            if frame.kind == "start":
                start = frame
                break
        if start is None:
            await ws.close(code=1008)
            return
        if p.token_flow:
            who = await calls.redeem_stream_token(st, start.params.get("token", ""))
        else:
            cid, num = start.params.get("call_id", ""), start.params.get("caller", "")
            who = (cid, num) if cid and num else None
        if who is None:
            await ws.close(code=1008)
            return
        await _run(st, p, ws, who[0], who[1], start.stream_id)
    except (WebSocketDisconnect, TimeoutError, json.JSONDecodeError):
        return


async def _run(
    st: AppState, p: Provider, ws: WebSocket, call_id: str, caller: str, stream_id: str
) -> None:
    c = calls.Call(st, p, ws.send_text, call_id, caller, stream_id)

    async def close() -> None:
        with contextlib.suppress(RuntimeError):
            await ws.close()

    await c.begin()
    player = asyncio.create_task(c.play(close))
    ticker = asyncio.create_task(c.tick())
    try:
        while not (c.done and player.done()):
            try:
                raw = await asyncio.wait_for(ws.receive_text(), timeout=0.5)
            except TimeoutError:
                continue
            frame = p.parse(raw)
            if frame.kind == "stop":
                c.outcome = "hung_up" if c.outcome == "completed" and not c.done else c.outcome
                break
            await c.on_frame(frame)
    except (WebSocketDisconnect, RuntimeError):
        c.outcome = "hung_up" if not c.done else c.outcome
    finally:
        for task in (player, ticker):
            task.cancel()
        # Shielded: a hang-up can cancel this handler, but the call must still be
        # counted against the quotas and a run left waiting on the caller stopped.
        ending = asyncio.ensure_future(c.end())
        st.background.add(ending)
        ending.add_done_callback(st.background.discard)
        await asyncio.shield(ending)


@router.get("/me/phone-pin", response_model=PhonePinStatus)
async def pin_status(
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> PhonePinStatus:
    has, locked = await phone_pin.status(st, s, user.id)
    return PhonePinStatus(set=has, locked=locked)


@router.put("/me/phone-pin", status_code=204)
async def set_pin(
    body: SetPhonePinRequest,
    user: CurrentUser = Depends(recently_authenticated),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> None:
    try:
        await phone_pin.set_pin(st, s, user.id, body.pin)
    except phone_pin.PinRejectedError as e:
        raise HTTPException(422, str(e)) from e
