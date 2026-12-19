"""Inbound messages from real channels (WhatsApp now, phone in Phase 4).

The webhook route has already checked the provider's signature. This module:

1. drops replays: every provider message id is remembered for 7 days (Meta retries
   deliveries for up to that long), and a message older than
   ``whatsapp_max_message_age_s`` is not acted on, so a delayed retry can't start a run;
2. finds the linked account, or redeems a link code, or tells an unlinked number how to
   link (and nothing else);
3. turns a voice note into text (sandboxed transcode, then STT), drops the audio;
4. hands the message to ``kural.conversation.session`` with assurance ``channel``: a
   linked number is never enough to confirm a write or give a secret (D3);
5. follows the run's events and says them as they happen (``follow``).

Messages for one address are handled one at a time (a Redis lock), so a voice note and
a button press arriving together can't race on the conversation state.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.state import AppState
from kural.channels import identity
from kural.channels.base import ChannelAdapter, Lang
from kural.channels.whatsapp import media
from kural.channels.whatsapp.adapter import WhatsAppAdapter, msg_hash
from kural.channels.whatsapp.webhook import Inbound, parse
from kural.contracts.channel import Assurance, ChannelMessage
from kural.contracts.common import Bilingual
from kural.conversation import linking, session
from kural.core.i18n import t
from kural.core.spend import spending_as
from kural.documents import service as documents
from kural.documents.sniff import DocumentRejectedError
from kural.executor.channels import k_events

log = logging.getLogger("kural.conversation.inbound")

_SEEN_TTL_S = 7 * 24 * 3600
_LOCK_TTL_MS = 30_000
_RELEASE = (
    "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) "
    "else return 0 end"
)


@asynccontextmanager
async def conversation_lock(st: AppState, channel: str, ref_h: str) -> AsyncIterator[None]:
    """One message (or event relay) at a time per channel address."""
    key, me = f"convlock:{channel}:{ref_h}", secrets.token_hex(8)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + _LOCK_TTL_MS / 1000
    while not await st.redis.set(key, me, nx=True, px=_LOCK_TTL_MS):
        if loop.time() > deadline:
            # A crashed holder: its lock expires on its own; carry on rather than drop.
            break
        await asyncio.sleep(0.05)
    try:
        yield
    finally:
        await st.redis.eval(_RELEASE, 1, key, me)


def _both(text: Bilingual) -> str:
    """For an unlinked number we don't know the language: Tamil first, then English."""
    return f"{text.ta}\n\n{text.en}"


async def whatsapp_delivery(st: AppState, adapter: WhatsAppAdapter, body: bytes) -> None:
    for m in parse(body):
        try:
            await whatsapp_message(st, adapter, m)
        except Exception:
            # Type only: the exception text could carry message content.
            log.exception("whatsapp message failed")


async def _first_time(st: AppState, msg_id: str) -> bool:
    return bool(await st.redis.set(f"wa:seen:{msg_hash(msg_id)}", 1, nx=True, ex=_SEEN_TTL_S))


async def whatsapp_message(st: AppState, adapter: WhatsAppAdapter, m: Inbound) -> None:
    if not await _first_time(st, m.msg_id):
        return
    await adapter.open_window(m.wa_id)
    ref_h = identity.ref_hash(st.settings.audit_pepper, "whatsapp", m.wa_id)
    age = (st.clock.now() - m.sent_at).total_seconds()
    async with conversation_lock(st, "whatsapp", ref_h), st.sm() as s:
        user_id = await identity.resolve(s, "whatsapp", ref_h)
        if age > st.settings.whatsapp_max_message_age_s:
            await adapter.send_text(m.wa_id, _both(t("channel.late")), "ta")
            return
        if user_id is None:
            code = linking.looks_like_code(m.text) if m.kind == "text" else None
            linked = await linking.redeem(st, s, "whatsapp", m.wa_id, ref_h, code) if code else None
            reply = (
                t("channel.linked")
                if linked
                else t("channel.link_failed" if code else "channel.not_linked")
            )
            await adapter.send_text(m.wa_id, _both(reply), "ta")
            return
        state = await session.load(st, "whatsapp", ref_h)
        lang: Lang = state.lang if state else "ta"
        if m.kind == "media":
            # A photo or PDF goes to the document reader: read, explained, never acted on.
            return await _document(st, s, adapter, m, ref_h, user_id, lang)
        msg = await _to_message(st, adapter, m, lang, user_id)
        if isinstance(msg, Bilingual):
            text = msg.ta if lang == "ta" else msg.en
            await adapter.send_text(m.wa_id, text, lang)
            return
        await session.handle(
            st, s, adapter, msg, ref_h, user_id, "channel", provider_msg_hash=msg_hash(m.msg_id)
        )
    follow_soon(st, adapter, m.wa_id, ref_h, user_id)


async def _to_message(
    st: AppState, adapter: WhatsAppAdapter, m: Inbound, lang: Lang, user_id: uuid.UUID
) -> ChannelMessage | Bilingual:
    def msg(**kw: Any) -> ChannelMessage:
        return ChannelMessage(
            channel="whatsapp", channel_user_ref=m.wa_id, received_at=m.sent_at, **kw
        )

    if m.kind == "text":
        return msg(kind="text", text=m.text)
    if m.kind == "button":
        return msg(kind="button", button=m.button)
    if m.kind != "audio" or m.media_id is None:
        return t("channel.unsupported")
    try:
        raw = await adapter.fetch_audio(m.media_id)
        wav = await media.to_wav(raw)
        del raw
        with spending_as(str(user_id)):  # the voice note's STT counts against this user (K-10)
            heard = await st.stt.transcribe(wav.data, lang, wav.content_type)
    except media.MediaError as e:
        log.warning("whatsapp voice note refused: %s", e)
        return t("channel.voice_failed")
    except Exception:
        log.warning("whatsapp voice note: STT failed")
        return t("channel.voice_failed")
    if not heard.text.strip():
        return t("channel.voice_failed")
    return msg(
        kind="audio", text=heard.text[:500], confidence=heard.confidence, language=heard.lang
    )


async def _document(
    st: AppState,
    s: AsyncSession,
    adapter: WhatsAppAdapter,
    m: Inbound,
    ref_h: str,
    user_id: uuid.UUID,
    lang: Lang,
) -> None:
    h = msg_hash(m.msg_id)
    await session.log_message(st, s, adapter, ref_h, user_id, "in", "media", None, h)
    try:
        if m.media_id is None:
            raise DocumentRejectedError("no_media")
        data = await adapter.fetch_media(m.media_id, st.settings.document_max_bytes)
        # While a form is open here, a file is its attachment, not a document to read.
        if await session.attach_to_form(st, s, adapter, m.wa_id, ref_h, user_id, data):
            return
        view = await documents.process(st, s, user_id, data, "whatsapp_media")
        del data
    except (DocumentRejectedError, media.MediaError) as e:
        log.warning("whatsapp document refused: %s", e)  # a reason code, never content
        text = t("document.refused")
        await adapter.send_text(m.wa_id, text.ta if lang == "ta" else text.en, lang)
        return
    await session.tell_document(
        st, s, adapter, m.wa_id, ref_h, user_id, view.explanation, view.document.id
    )
    await s.commit()


def follow_soon(
    st: AppState,
    adapter: ChannelAdapter,
    ref: str,
    ref_h: str,
    user_id: uuid.UUID,
    assurance: Assurance = "channel",
) -> None:
    """Start following run events in the background (kept referenced until done)."""
    task = asyncio.get_running_loop().create_task(
        follow(st, adapter, ref, ref_h, user_id, assurance)
    )
    st.background.add(task)
    task.add_done_callback(st.background.discard)


async def follow(
    st: AppState,
    adapter: ChannelAdapter,
    ref: str,
    ref_h: str,
    user_id: uuid.UUID,
    assurance: Assurance = "channel",
) -> None:
    """Say a run's events on the channel as the executor emits them.

    One follower per address (a Redis flag); it stops when the conversation has no run,
    or ``channel_relay_timeout_s`` after it started (the user can say "repeat" later).
    """
    timeout = st.settings.channel_relay_timeout_s
    flag = f"relay:{adapter.name}:{ref_h}"
    if not await st.redis.set(flag, 1, nx=True, ex=timeout):
        return
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    try:
        while loop.time() < deadline:
            state = await session.load(st, adapter.name, ref_h)
            if state is None or state.run_id is None:
                return
            if await st.redis.llen(k_events(state.run_id)) <= state.seen:
                await asyncio.sleep(0.3)
                continue
            async with conversation_lock(st, adapter.name, ref_h), st.sm() as s:
                await session.sync(st, s, adapter, ref, ref_h, user_id, assurance)
    except Exception:
        log.exception("channel follow failed")
    finally:
        await st.redis.delete(flag)
