"""v2 channels: the WhatsApp webhook, and the PWA side of linking (docs/channels.md).

Webhook: Meta checks the URL once with ``GET`` (verify token), then ``POST``s signed
deliveries. A delivery is verified (``X-Hub-Signature-256``) before it is parsed, the
route answers 200 at once (Meta retries slow hooks), and the messages are handled in
the background, one at a time per number (``kural.conversation.inbound``).

Linking: only a passkey/OTP-authenticated PWA session with a recent re-auth can issue
a link code; any session of the user can list or unlink.
"""

from __future__ import annotations

import asyncio
import hmac
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.deps import (
    CurrentUser,
    current_user,
    get_session,
    get_state,
    recently_authenticated,
)
from kural.api.state import AppState
from kural.channels import identity
from kural.channels.whatsapp.webhook import verify_signature
from kural.contracts.channel import (
    ChannelLinkView,
    ContinueRequest,
    ContinueView,
    LinkCodeRequest,
    LinkCodeView,
)
from kural.conversation import app_link, inbound, linking

router = APIRouter()

_MAX_WEBHOOK_BYTES = 256 * 1024


@router.get("/channels/whatsapp/webhook", response_class=PlainTextResponse)
async def whatsapp_verify(request: Request, st: AppState = Depends(get_state)) -> str:
    q = request.query_params
    want = st.settings.whatsapp_verify_token
    token, challenge = q.get("hub.verify_token", ""), q.get("hub.challenge", "")
    if (
        not want
        or q.get("hub.mode") != "subscribe"
        or not hmac.compare_digest(token.encode(), want.encode())
        or not (0 < len(challenge) <= 64 and challenge.isalnum())
    ):
        raise HTTPException(403)
    return challenge


@router.post("/channels/whatsapp/webhook")
async def whatsapp_webhook(request: Request, st: AppState = Depends(get_state)) -> dict[str, bool]:
    adapter = st.whatsapp
    if adapter is None:
        raise HTTPException(503, "whatsapp channel not configured")
    body = await request.body()
    if len(body) > _MAX_WEBHOOK_BYTES:
        raise HTTPException(413)
    # Before parsing anything: an unsigned body is never read.
    if not verify_signature(
        st.settings.whatsapp_app_secret, body, request.headers.get("X-Hub-Signature-256")
    ):
        raise HTTPException(401, "bad signature")
    task = asyncio.get_running_loop().create_task(inbound.whatsapp_delivery(st, adapter, body))
    st.background.add(task)
    task.add_done_callback(st.background.discard)
    return {"ok": True}


@router.get("/me/channels", response_model=list[ChannelLinkView])
async def my_channels(
    user: CurrentUser = Depends(current_user),
    s: AsyncSession = Depends(get_session),
) -> list[ChannelLinkView]:
    return [
        ChannelLinkView(
            id=str(r.id),
            channel="phone" if r.channel == "phone" else "whatsapp",
            last4=r.ref_last4,
            linked_at=r.verified_at,
            method="guardian_assisted"
            if r.verification_method == "guardian_assisted"
            else ("link_code"),
        )
        for r in await identity.active_links(s, user.id)
    ]


@router.post("/me/channels/link-code", response_model=LinkCodeView)
async def link_code(
    body: LinkCodeRequest,
    user: CurrentUser = Depends(recently_authenticated),
    st: AppState = Depends(get_state),
) -> LinkCodeView:
    # A fresh passkey/OTP check: a borrowed unlocked phone can't link a stranger's
    # number to this account (that number could then read the user's data).
    if not await st.limiter.hit(f"link:issue:{user.id}", limit=10, window_s=3600):
        raise HTTPException(429, "too many link codes")
    issued = await linking.issue(st, user.id, body.channel)
    return LinkCodeView(channel=body.channel, code=issued.code, expires_in_s=issued.expires_in_s)


@router.post("/me/channels/{link_id}/unlink", status_code=204)
async def unlink(
    link_id: uuid.UUID,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> None:
    n = await identity.unlink(s, user.id, st.clock.now(), link_id=link_id)
    if n == 0:
        raise HTTPException(404)
    await s.commit()
    await st.audit.append("user", "channel.unlinked", {"by": "app"})


@router.post("/me/channels/continue", response_model=ContinueView)
async def continue_in_app(
    body: ContinueRequest,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
) -> ContinueView:
    """Open the run a channel link points to, for its owner only (single-use)."""
    target = await app_link.resolve(st, user.id, body.link)
    if target is None:
        raise HTTPException(404, "link expired or not yours")
    return ContinueView(run_id=target.run_id)
