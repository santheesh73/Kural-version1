"""Dev-only fake channels: drive a WhatsApp-like or phone-like conversation in tests.

Real channels arrive with their own authenticated webhooks (WhatsApp in v2 Phase 3,
phone in Phase 4). Until then, and afterwards for tests and evals, these endpoints feed
messages to ``kural.conversation.session`` through ``kural.channels.fake`` so every v1
guarantee can be tested per channel against the real worker. They answer 404 outside
``APP_ENV=dev``.

``assurance`` is chosen by the caller here only because the fake has no PIN or link
flow of its own: a real adapter derives it (a PIN entered on this call, or only a
linked number). The rules the session applies to each level are what is under test.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.deps import CurrentUser, current_user, get_session, get_state
from kural.api.state import AppState
from kural.channels import identity
from kural.channels.fake import FakeChannel, phone_like, whatsapp_like
from kural.contracts.channel import Assurance, ChannelMessage
from kural.contracts.common import Strict
from kural.conversation import session
from kural.core.i18n import t

router = APIRouter(prefix="/dev/channels")

FakeName = Literal["whatsapp", "phone"]
_CHANNELS: dict[str, FakeChannel] = {"whatsapp": whatsapp_like(), "phone": phone_like()}


class FakeLink(Strict):
    ref: str = Field(min_length=1, max_length=64)


class FakeIn(Strict):
    ref: str = Field(min_length=1, max_length=64)
    kind: Literal["text", "audio", "button", "dtmf"] = "text"
    text: str | None = Field(default=None, max_length=500)
    button: Literal["yes", "no"] | None = None
    dtmf: str | None = Field(default=None, pattern=r"^[0-9*#]{1,16}$")
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    language: Literal["ta", "en"] | None = None
    assurance: Assurance = "channel"


class FakeSync(Strict):
    ref: str = Field(min_length=1, max_length=64)
    assurance: Assurance = "channel"


class FakeOut(Strict):
    sent: list[dict[str, str]]


def _dev(st: AppState) -> None:
    if not st.settings.is_dev:
        raise HTTPException(404)


def _drain(ch: FakeChannel, ref: str) -> FakeOut:
    mine = [m for m in ch.outbox if m.ref == ref]
    ch.outbox[:] = [m for m in ch.outbox if m.ref != ref]
    return FakeOut(sent=[{"kind": m.kind, "text": m.text} for m in mine])


@router.post("/{channel}/link", status_code=204)
async def fake_link(
    channel: FakeName,
    body: FakeLink,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> None:
    """Link a fake address to the signed-in user (stands in for the link-code flow)."""
    _dev(st)
    ref_h = identity.ref_hash(st.settings.audit_pepper, channel, body.ref)
    await identity.link(s, user.id, channel, ref_h, "link_code", st.clock.now())
    await s.commit()


@router.post("/{channel}/message", response_model=FakeOut)
async def fake_message(
    channel: FakeName,
    body: FakeIn,
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> FakeOut:
    _dev(st)
    ch = _CHANNELS[channel]
    ref_h = identity.ref_hash(st.settings.audit_pepper, channel, body.ref)
    msg = ChannelMessage(
        channel=channel,
        channel_user_ref=body.ref,
        kind=body.kind,
        text=body.text,
        button=body.button,
        dtmf=body.dtmf,
        confidence=body.confidence,
        language=body.language,
        received_at=st.clock.now(),
    )
    user_id = await identity.resolve(s, channel, ref_h)
    if user_id is None:
        await ch.send_text(body.ref, t("channel.not_linked").en, "en")
        return _drain(ch, body.ref)
    await session.handle(st, s, ch, msg, ref_h, user_id, body.assurance)
    return _drain(ch, body.ref)


@router.post("/{channel}/sync", response_model=FakeOut)
async def fake_sync(
    channel: FakeName,
    body: FakeSync,
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> FakeOut:
    """Say any new run events (a real channel does this when the executor emits)."""
    _dev(st)
    ch = _CHANNELS[channel]
    ref_h = identity.ref_hash(st.settings.audit_pepper, channel, body.ref)
    user_id = await identity.resolve(s, channel, ref_h)
    if user_id is None:
        raise HTTPException(404)
    await session.sync(st, s, ch, body.ref, ref_h, user_id, body.assurance)
    return _drain(ch, body.ref)
