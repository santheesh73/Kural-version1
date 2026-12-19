"""A conversation on a non-PWA channel (WhatsApp, phone): turn state and rendering.

The PWA keeps its own client-side state and calls ``kural.conversation.engine`` over
HTTP. Other channels are stateless message streams, so this module keeps the turn state
per channel address (encrypted in Redis) and moves it through:

    listening → clarifying → running → confirming | secret | guardian → running → listening

Everything that decides still happens in the engine; this module only chooses which
engine call a message is, and how run events are said back. The rules it adds are the
per-channel ones from docs/v2-plan.md:

* Buttons and DTMF ``1``/``2`` become the words "yes"/"no" and go through the same
  deterministic matcher and Guard token flow as a spoken answer. They are never a
  shortcut to a token.
* ``assurance == "channel"`` (only the channel address is known, e.g. a linked WhatsApp
  number) can't confirm a write: the read-back is said, and the user is sent to the PWA
  or their helper to confirm (D3).
* A secret is taken only from a channel's secure input (phone DTMF) at ``pin``/
  ``session`` assurance. Anything typed or said while a secret is pending is dropped,
  never echoed, logged or stored, and the user is told to use the PWA or their helper.
* Signed file and CAPTCHA links are never sent over a channel: they are bearer links,
  and chat history outlives their 5-minute life on a shared phone. On a channel that
  can show links (WhatsApp), a secret step sends a link that only opens the PWA, which
  needs the user's own sign-in (``kural.conversation.app_link``); a write to confirm
  sends the same kind of link with the read-back.
* "Unlink this number" works on any linked channel, after a yes/no question.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import timedelta
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.state import AppState
from kural.channels import identity
from kural.channels.base import ChannelAdapter, Lang
from kural.contracts.channel import Assurance, ChannelMessage
from kural.contracts.common import Bilingual
from kural.contracts.run import ConfirmRequest, StartRunRequest
from kural.conversation import app_link, engine
from kural.core import languages
from kural.core.i18n import pick, t
from kural.core.spend import spending_as
from kural.db.models import ChannelMessageRow, User
from kural.documents import service as documents
from kural.executor.channels import k_events
from kural.forms import service as forms
from kural.guard.confirm import classify
from kural.guard.confirm import normalise as confirm_words
from kural.reminders import service as reminders
from kural.reminders import text as reminder_text
from kural.voice.commands import detect

Phase = Literal[
    "listening",
    "clarifying",
    "running",
    "confirming",
    "secret",
    "guardian",
    "unlinking",
    "reminding",
    "form",
]
ReplyKind = Literal["say", "confirm", "secret"]

# DTMF keys on a phone call (docs/channels.md). 1/2 answer a yes/no question; * repeats.
_DTMF_WORDS = {"1": "yes", "2": "no"}
_DTMF_COMMANDS = {"*": "repeat", "0": "slower"}
_LINK_TEXTS = (t("channel.secret_link"), t("channel.confirm_link"))
# Whole-utterance phrases (after the confirm matcher's normalisation) that start
# unlinking this channel address. A fixed list: never inferred by a model.
_UNLINK = {
    ("unlink",),
    ("unlink", "this", "number"),
    ("unlink", "me"),
    ("remove", "this", "number"),
    ("stop", "using", "this", "number"),
    ("இணைப்பை", "நீக்கு"),
    ("இணைப்பை", "நீக்குங்கள்"),
    ("இந்த", "எண்ணை", "நீக்கு"),
    ("இந்த", "எண்ணை", "நீக்குங்கள்"),
}


# Whole-utterance phrases that delete the last document read on this channel.
_DELETE_DOCUMENT = {
    ("delete", "that", "document"),
    ("delete", "this", "document"),
    ("delete", "the", "document"),
    ("delete", "document"),
    ("அந்த", "ஆவணத்தை", "நீக்கு"),
    ("இந்த", "ஆவணத்தை", "நீக்கு"),
    ("ஆவணத்தை", "நீக்கு"),
    ("ஆவணத்தை", "நீக்குங்கள்"),
}


# Whole-utterance phrases that cancel every reminder (docs/reminders.md).
_STOP_REMINDERS = {
    ("stop", "reminders"),
    ("stop", "all", "reminders"),
    ("stop", "my", "reminders"),
    ("cancel", "reminders"),
    ("cancel", "my", "reminders"),
    ("நினைவூட்டல்களை", "நிறுத்து"),
    ("நினைவூட்டல்களை", "நிறுத்துங்கள்"),
    ("நினைவூட்டல்", "வேண்டாம்"),
}


@dataclass
class Reply:
    kind: ReplyKind
    say: Bilingual


@dataclass
class ConvState:
    lang: Lang = "ta"
    phase: Phase = "listening"
    dialog_id: str | None = None
    run_id: str | None = None
    step_id: str | None = None
    # How many of the run's events have already been said on this channel.
    seen: int = 0
    # The last thing said, for "repeat" (Guard read-backs are masked; never a secret).
    last: list[dict[str, Any]] = field(default_factory=list)
    # The user asked for a language: per-turn detection no longer changes it.
    lang_locked: bool = False

    # Set when this address was just unlinked: its state is deleted, not saved.
    unlinked: bool = False
    # Speech rate on calls and voice notes ("slower" / DTMF 0 lowers it).
    rate: float = 1.0
    # The last document read here, for "delete that document".
    last_document_id: str | None = None
    # A reminder offer waiting for yes/no: {"kind", "id", "field"}. The date is read
    # again from the source on yes, never kept here.
    offer: dict[str, str] | None = None
    # The form being filled on this channel (its answers live in the encrypted draft).
    form_id: str | None = None

    def reset_run(self) -> None:
        self.phase, self.run_id, self.step_id, self.seen = "listening", None, None, 0


def _key(channel: str, ref_h: str) -> str:
    return f"conv:{channel}:{ref_h}"


async def load(st: AppState, channel: str, ref_h: str) -> ConvState | None:
    raw = await st.redis.get(_key(channel, ref_h))
    if not raw:
        return None
    data = json.loads(
        st.cipher.decrypt("conv_state", raw.decode() if isinstance(raw, bytes) else raw)
    )
    return ConvState(**data)


async def save(st: AppState, channel: str, ref_h: str, state: ConvState) -> None:
    # Encrypted like v1 dialog state: it holds the dialog id and run id for this address.
    blob = st.cipher.encrypt("conv_state", json.dumps(asdict(state)))
    await st.redis.set(_key(channel, ref_h), blob, ex=st.settings.channel_conversation_ttl_s)


async def log_message(
    st: AppState,
    s: AsyncSession,
    adapter: ChannelAdapter,
    ref_h: str,
    user_id: uuid.UUID | None,
    direction: Literal["in", "out"],
    kind: str,
    language: str | None,
    provider_msg_hash: str | None = None,
) -> None:
    """Metadata only: never the words, digits or media of a message."""
    now = st.clock.now()
    s.add(
        ChannelMessageRow(
            user_id=user_id,
            channel=adapter.name,
            channel_ref_hash=ref_h,
            direction=direction,
            kind=kind,
            language=language,
            provider_msg_hash=provider_msg_hash,
            received_at=now,
            expires_at=now + timedelta(days=st.settings.channel_message_retention_days),
        )
    )


async def _account_lang(s: AsyncSession, user_id: uuid.UUID) -> Lang:
    """A new conversation starts in the account's language (Tamil or English until the
    other languages are reviewed: docs/languages.md)."""
    lang = await s.scalar(select(User.lang).where(User.id == user_id))
    return "en" if lang == "en" else "ta"


def _words(msg: ChannelMessage, phase: Phase) -> str:
    if msg.kind == "button" and msg.button is not None:
        return msg.button
    if msg.kind == "dtmf" and msg.dtmf is not None:
        # 1/2 answer any yes/no question (a read-back, "use your saved number?", unlink);
        # they are only words for the deterministic matcher.
        if phase in ("confirming", "unlinking", "clarifying", "reminding"):
            return _DTMF_WORDS.get(msg.dtmf, msg.dtmf)
        return _DTMF_COMMANDS.get(msg.dtmf, "")
    return (msg.text or "").strip()


async def handle(
    st: AppState,
    s: AsyncSession,
    adapter: ChannelAdapter,
    msg: ChannelMessage,
    ref_h: str,
    user_id: uuid.UUID,
    assurance: Assurance,
    provider_msg_hash: str | None = None,
) -> list[Reply]:
    """One inbound message from a linked user. Returns what to say (also delivered)."""
    state = await load(st, adapter.name, ref_h)
    if state is None:
        lang: Lang = await _account_lang(s, user_id)
        if msg.language == "ta" or msg.language == "en":
            lang = msg.language
        state = ConvState(lang=lang)
    # Only the kind and language are logged: in a secret phase the words are a secret.
    await log_message(
        st, s, adapter, ref_h, user_id, "in", msg.kind, msg.language, provider_msg_hash
    )
    replies = await _turn(st, s, adapter, msg, state, user_id, assurance, ref_h)
    if state.run_id is not None:
        replies += await sync_state(st, s, adapter, state, user_id, assurance)
    if replies:
        state.last = [{"kind": r.kind, "say": r.say.model_dump()} for r in replies]
    if state.unlinked:
        await st.redis.delete(_key(adapter.name, ref_h))
    else:
        await save(st, adapter.name, ref_h, state)
    await s.commit()
    await deliver(
        st, s, adapter, msg.channel_user_ref, ref_h, user_id, state.lang, replies, state.rate
    )
    return replies


async def _turn(
    st: AppState,
    s: AsyncSession,
    adapter: ChannelAdapter,
    msg: ChannelMessage,
    state: ConvState,
    user_id: uuid.UUID,
    assurance: Assurance,
    ref_h: str,
) -> list[Reply]:
    if state.phase == "secret":
        if msg.kind in ("text", "audio") and detect(msg.text or "") == "stop":
            return await _stop(st, s, state, user_id)
        return await _secret_turn(st, adapter, msg, state, assurance)
    words = _words(msg, state.phase)
    command = detect(words) if words else None
    if command in ("repeat", "slower"):
        if command == "slower":
            state.rate = max(0.7, round(state.rate - 0.15, 2))
        return [Reply(r["kind"], Bilingual(**r["say"])) for r in state.last]
    if command == "stop" and state.run_id is not None:
        return await _stop(st, s, state, user_id)
    if state.phase == "form" and state.form_id is not None:
        return await _form_turn(st, s, adapter, words, command, state, user_id)
    if state.phase == "confirming" and state.run_id and state.step_id:
        return await _confirm_turn(st, s, msg, words, state, user_id, assurance)
    if state.phase == "unlinking":
        return await _unlink_turn(st, s, adapter, msg, words, state, user_id, ref_h)
    if state.phase == "reminding":
        answered = await _reminder_turn(st, s, adapter, msg, words, state, user_id)
        if answered is not None:
            return answered
    if tuple(confirm_words(words)) in _STOP_REMINDERS:
        n = await reminders.cancel_all(st, s, user_id)
        return [Reply("say", t("reminder.stopped" if n else "reminder.none_to_stop"))]
    if tuple(confirm_words(words)) in _DELETE_DOCUMENT:
        return await _delete_document(st, s, state, user_id)
    if tuple(confirm_words(words)) in _UNLINK and state.run_id is None:
        state.phase = "unlinking"
        return [Reply("say", t("channel.unlink_ask"))]
    lang_reply = _language_turn(words, state)
    if lang_reply is not None:
        return lang_reply
    if state.run_id is not None:
        # A run is going and isn't waiting for this person: nothing new starts.
        return [Reply("say", t("channel.still_working"))]
    if not words:
        return []
    try:
        resp = await engine.start(
            st,
            s,
            user_id,
            StartRunRequest(
                utterance=words,
                lang=state.lang,
                dialog_id=state.dialog_id,
                confidence=msg.confidence,
            ),
        )
    except engine.ConversationError:
        state.dialog_id, state.phase = None, "listening"
        return [Reply("say", t("error.generic"))]
    if resp.status == "needs_input":
        state.dialog_id, state.phase = resp.dialog_id, "clarifying"
    elif resp.status == "form" and resp.form_id:
        state.dialog_id, state.form_id, state.phase = None, resp.form_id, "form"
        if adapter.name == "phone" and resp.say is not None:
            return await _form_said(st, s, adapter, state, user_id, resp.form_id)
    elif resp.status == "started" and resp.run_id:
        state.dialog_id, state.run_id, state.phase, state.seen = None, resp.run_id, "running", 0
    else:
        state.dialog_id, state.phase = None, "listening"
    return [Reply("say", resp.say)] if resp.say else []


def _language_turn(words: str, state: ConvState) -> list[Reply] | None:
    """Language requests and per-turn detection (docs/languages.md).

    A language that isn't reviewed yet is never used: the user is told, in Tamil and
    English, and the text is not sent to the planner (it can't be served safely).
    """
    if not words:
        return None
    req = languages.language_request(words)
    if req is not None:
        if req == "ta" or req == "en":
            state.lang, state.lang_locked = req, True
            return [Reply("say", t("lang.switched"))]
        # Rendering a reviewed extra language on a channel arrives with its review.
        return [Reply("say", languages.unavailable_message(req))]
    script = languages.detect_script(words)
    if script is not None and script != "ta" and script != "en":
        return [Reply("say", languages.unavailable_message(script))]
    if script == "ta" and not state.lang_locked:
        state.lang = "ta"
    return None


async def _unlink_turn(
    st: AppState,
    s: AsyncSession,
    adapter: ChannelAdapter,
    msg: ChannelMessage,
    words: str,
    state: ConvState,
    user_id: uuid.UUID,
    ref_h: str,
) -> list[Reply]:
    # The same deterministic matcher as a confirmation. Unlinking only removes access,
    # so it needs no token: the worst a borrowed phone can do is cut itself off.
    verdict = classify(words, confidence=msg.confidence, silence=not words)
    state.phase = "listening"
    if verdict != "yes":
        return [Reply("say", t("channel.unlink_kept"))]
    await identity.unlink(s, user_id, st.clock.now(), channel=adapter.name, ref_h=ref_h)
    await st.audit.append("user", "channel.unlinked", {"channel": adapter.name, "by": "voice"})
    state.unlinked = True
    return [Reply("say", t("channel.unlinked"))]


async def _reminder_turn(
    st: AppState,
    s: AsyncSession,
    adapter: ChannelAdapter,
    msg: ChannelMessage,
    words: str,
    state: ConvState,
    user_id: uuid.UUID,
) -> list[Reply] | None:
    """Yes or no to "Shall I remind you?". The same deterministic matcher as a
    confirmation; anything else drops the offer and is handled as a new request."""
    offer, state.offer, state.phase = state.offer, None, "listening"
    verdict = classify(words, confidence=msg.confidence, silence=not words)
    if offer is None or verdict not in ("yes", "no"):
        return None
    if verdict == "no":
        return [Reply("say", t("reminder.declined"))]
    channel = None
    if adapter.name == "whatsapp":
        # Agreed on WhatsApp: send it back here. The number is kept (encrypted) only for
        # reminders and only while it is an active link of this user (D11).
        await reminders.set_whatsapp(st, s, user_id, msg.channel_user_ref)
        channel = "whatsapp"
    try:
        _, _ = await reminders.create(
            st,
            s,
            user_id,
            offer["kind"],
            offer["id"],
            offer["field"],
            reminders.DEFAULT_DAYS_BEFORE,
            f"voice:{adapter.name}",
            state.lang,
            channel,
        )
    except reminders.ReminderError as e:
        key = f"reminder.{e}"
        return [Reply("say", t(key if key in _REMINDER_KEYS else "reminder.failed"))]
    o = (
        await reminders.offer_for_document(st, s, user_id, offer["id"], dedupe=False)
        if (offer["kind"] == "document")
        else await reminders.offer_for_run(st, s, user_id, offer["id"], dedupe=False)
    )
    if o is None:
        return [Reply("say", t("reminder.failed"))]
    return [Reply("say", reminder_text.created(o.due_date, reminders.DEFAULT_DAYS_BEFORE))]


_REMINDER_KEYS = {
    "reminder.no_safe_word",
    "reminder.no_address",
    "reminder.too_late",
    "reminder.too_many",
}


async def _offer_replies(
    st: AppState, s: AsyncSession, state: ConvState, user_id: uuid.UUID, kind: str, source: str
) -> list[Reply]:
    """After a due date is read out: ask once whether to remind. Only a grounded date
    (a document field or a skill's reminder_hints extract) is ever offered."""
    if kind == "document":
        o = await reminders.offer_for_document(st, s, user_id, source)
    else:
        # The executor says "finished" just before it stores the receipt the date is
        # read from: give it a moment.
        o = None
        for _ in range(12):
            o = await reminders.offer_for_run(st, s, user_id, source)
            if o is not None or not await reminders.run_pending(s, source):
                break
            await asyncio.sleep(0.25)
    if o is None:
        return []
    state.offer = {"kind": o.source_kind, "id": o.source_id, "field": o.field}
    state.phase = "reminding"
    return [Reply("confirm", o.say)]


async def _delete_document(
    st: AppState, s: AsyncSession, state: ConvState, user_id: uuid.UUID
) -> list[Reply]:
    doc_id, state.last_document_id = state.last_document_id, None
    if doc_id is None:
        return [Reply("say", t("document.none"))]
    try:
        await documents.remove(st, s, user_id, doc_id)
    except LookupError:
        return [Reply("say", t("document.none"))]
    return [Reply("say", t("document.deleted"))]


async def tell_document(
    st: AppState,
    s: AsyncSession,
    adapter: ChannelAdapter,
    channel_user_ref: str,
    ref_h: str,
    user_id: uuid.UUID,
    explanation: Bilingual,
    doc_id: str,
) -> None:
    """Say a document's template explanation. It is only said: a document never starts a
    run, a reminder or a message (docs/document-reader.md)."""
    state = await load(st, adapter.name, ref_h) or ConvState(lang=await _account_lang(s, user_id))
    state.last_document_id = doc_id
    replies = [Reply("say", explanation)]
    replies += await _offer_replies(st, s, state, user_id, "document", doc_id)
    state.last = [{"kind": r.kind, "say": r.say.model_dump()} for r in replies]
    await save(st, adapter.name, ref_h, state)
    await deliver(st, s, adapter, channel_user_ref, ref_h, user_id, state.lang, replies, state.rate)


def _leave_form(state: ConvState) -> None:
    state.form_id, state.phase = None, "listening"


async def _form_said(
    st: AppState,
    s: AsyncSession,
    adapter: ChannelAdapter,
    state: ConvState,
    user_id: uuid.UUID,
    form_id: str,
) -> list[Reply]:
    """The current question of a form (after it started or resumed on this channel)."""
    try:
        view = await forms.get(st, s, user_id, form_id)
    except forms.FormError:
        _leave_form(state)
        return [Reply("say", t("form.expired"))]
    return _form_replies(adapter, state, view.event, view.say)


def _form_replies(
    adapter: ChannelAdapter, state: ConvState, event: str | None, say: Bilingual | None
) -> list[Reply]:
    replies = [Reply("say", say)] if say is not None else []
    if event == "need_file" and adapter.name == "phone":
        # A call can't carry a file: the draft waits for the app or WhatsApp.
        _leave_form(state)
        replies.append(Reply("say", t("form.attach_elsewhere")))
    return replies


async def _form_turn(
    st: AppState,
    s: AsyncSession,
    adapter: ChannelAdapter,
    words: str,
    command: str | None,
    state: ConvState,
    user_id: uuid.UUID,
) -> list[Reply]:
    """One answer to the form copilot. Commands come from fixed word lists; "ready"
    only creates the run: nothing is sent until the Guard's whole-form read-back is
    confirmed through the same token flow as every write (docs/form-copilot.md)."""
    assert state.form_id is not None
    if command == "stop":
        # Stopping a form keeps the draft: it can be carried on later, on any channel.
        _leave_form(state)
        days = str(st.settings.form_draft_days)
        saved = t("form.saved")
        return [
            Reply(
                "say",
                Bilingual(ta=saved.ta.format(days=days), en=saved.en.format(days=days)),
            )
        ]
    if not words:
        return await _form_said(st, s, adapter, state, user_id, state.form_id)
    try:
        view = await forms.say(st, s, user_id, state.form_id, words)
    except forms.FormError:
        _leave_form(state)
        return [Reply("say", t("form.expired"))]
    if view.event != "ready":
        return _form_replies(adapter, state, view.event, view.say)
    try:
        run_id = await engine.submit_form(st, s, user_id, state.form_id)
    except engine.ConversationError as e:
        if e.detail in ("file_missing", "form_incomplete"):
            said = await _form_said(st, s, adapter, state, user_id, state.form_id)
            lead = t("form.file_missing") if e.detail == "file_missing" else t("form.retry")
            return [Reply("say", lead), *said]
        _leave_form(state)
        return [Reply("say", t("error.generic"))]
    state.form_id = None
    state.run_id, state.phase, state.seen = run_id, "running", 0
    return [Reply("say", view.say)] if view.say else []


async def attach_to_form(
    st: AppState,
    s: AsyncSession,
    adapter: ChannelAdapter,
    channel_user_ref: str,
    ref_h: str,
    user_id: uuid.UUID,
    data: bytes,
) -> bool:
    """A photo or PDF sent while a form is open on this channel is that form's
    attachment (scanned; never read out, never sent to a model). False: no open form."""
    state = await load(st, adapter.name, ref_h)
    if state is None or state.phase != "form" or state.form_id is None:
        return False
    try:
        view = await forms.attach(st, s, user_id, state.form_id, data)
        replies = _form_replies(adapter, state, view.event, view.say)
    except forms.FormError as e:
        if e.code == "no_such_form" or e.code.startswith("form_"):
            _leave_form(state)
            replies = [Reply("say", t("form.expired"))]
        else:
            replies = [Reply("say", t("form.file_refused"))]
    state.last = [{"kind": r.kind, "say": r.say.model_dump()} for r in replies]
    await save(st, adapter.name, ref_h, state)
    await s.commit()
    await deliver(st, s, adapter, channel_user_ref, ref_h, user_id, state.lang, replies, state.rate)
    return True


async def _stop(st: AppState, s: AsyncSession, state: ConvState, user_id: uuid.UUID) -> list[Reply]:
    assert state.run_id is not None
    res = await engine.cancel(st, s, user_id, state.run_id)
    if res.status != "cancelling":
        state.reset_run()
    return [Reply("say", res.say)] if res.say else []


async def _confirm_turn(
    st: AppState,
    s: AsyncSession,
    msg: ChannelMessage,
    words: str,
    state: ConvState,
    user_id: uuid.UUID,
    assurance: Assurance,
) -> list[Reply]:
    assert state.run_id is not None and state.step_id is not None
    if assurance == "channel":
        # Knowing the number is not knowing the person (SIM swap, a borrowed phone):
        # a write is confirmed only in the PWA or by the helper (docs/v2-plan.md D3).
        return [Reply("say", t("channel.confirm_elsewhere"))]
    body = ConfirmRequest(
        utterance=words,
        confidence=msg.confidence,
        silence=not words,
        spoken=msg.kind == "audio",
    )
    try:
        res = await engine.confirm(st, s, user_id, state.run_id, state.step_id, body)
    except engine.ConversationError:
        state.phase = "running"
        return [Reply("say", t("error.generic"))]
    status = res.get("status")
    if status == "awaiting_guardian":
        state.phase = "guardian"
    elif status in ("token_issued", "declined"):
        # The executor carries on (or stops) and says so through its events.
        state.phase, state.step_id = "running", None
    say = res.get("say")
    return [Reply("say", say)] if isinstance(say, Bilingual) else []


async def _secret_turn(
    st: AppState,
    adapter: ChannelAdapter,
    msg: ChannelMessage,
    state: ConvState,
    assurance: Assurance,
) -> list[Reply]:
    assert state.run_id is not None and state.step_id is not None
    secure = (
        msg.kind == "dtmf"
        and adapter.capabilities.secure_input
        and assurance != "channel"
        and msg.dtmf is not None
    )
    if not secure:
        # Typed or spoken in chat: drop it unread. It is not echoed, stored or logged;
        # chat history and transcripts are not a secure path.
        return [Reply("say", t("channel.secret_elsewhere"))]
    assert msg.dtmf is not None
    try:
        await engine.pending(st, state.run_id, state.step_id, "secret")
    except engine.ConversationError:
        state.phase = "running"
        return []
    # The single secret path: Redis (30 s TTL) -> executor GETDEL -> typed.
    await engine.store_secret(st, state.run_id, state.step_id, msg.dtmf.rstrip("#"), "user")
    state.phase, state.step_id = "running", None
    return []


async def sync(
    st: AppState,
    s: AsyncSession,
    adapter: ChannelAdapter,
    channel_user_ref: str,
    ref_h: str,
    user_id: uuid.UUID,
    assurance: Assurance,
) -> list[Reply]:
    """Say any new run events on this channel (called when the executor emits)."""
    state = await load(st, adapter.name, ref_h)
    if state is None or state.run_id is None:
        return []
    replies = await sync_state(st, s, adapter, state, user_id, assurance)
    if replies:
        state.last = [{"kind": r.kind, "say": r.say.model_dump()} for r in replies]
    await save(st, adapter.name, ref_h, state)
    await s.commit()
    await deliver(st, s, adapter, channel_user_ref, ref_h, user_id, state.lang, replies, state.rate)
    return replies


async def sync_state(
    st: AppState,
    s: AsyncSession,
    adapter: ChannelAdapter,
    state: ConvState,
    user_id: uuid.UUID,
    assurance: Assurance,
) -> list[Reply]:
    assert state.run_id is not None
    rid = state.run_id
    run = await engine.own_run(s, state.run_id, user_id)
    raws = await st.redis.lrange(k_events(state.run_id), state.seen, -1)
    out: list[Reply] = []
    for raw in raws:
        state.seen += 1
        ev = await engine.with_guard_readback(st, s, run, json.loads(raw))
        for r in _render(ev, state, adapter, assurance):
            # Only Kural's own link messages get a link (never text from a read-back).
            if r.say in _LINK_TEXTS and state.run_id and state.step_id:
                link = await app_link.issue(st, user_id, state.run_id, state.step_id)
                r = Reply(r.kind, Bilingual(**{k: v.replace("{link}", link) for k, v in r.say}))
            out.append(r)
        if state.run_id is None:
            break
    if state.run_id is None and any(json.loads(r).get("type") == "result.ready" for r in raws):
        out += await _offer_replies(st, s, state, user_id, "run", rid)
    return out


def _bi(v: Any) -> Bilingual | None:
    return Bilingual(**v) if isinstance(v, dict) and "ta" in v and "en" in v else None


def _render(
    ev: dict[str, Any], state: ConvState, adapter: ChannelAdapter, assurance: Assurance
) -> list[Reply]:
    kind = ev.get("type")
    said = _bi(ev.get("speak")) or _bi(ev.get("say"))
    if kind == "progress.say" and said:
        return [Reply("say", said)]
    if kind == "confirm.required":
        state.phase, state.step_id = "confirming", ev.get("step_id")
        read_back = _bi(ev.get("read_back"))
        if read_back is None:
            return []
        if assurance == "channel":
            elsewhere = (
                "channel.confirm_link"
                if adapter.capabilities.app_links
                else ("channel.confirm_elsewhere")
            )
            return [Reply("say", read_back), Reply("say", t(elsewhere))]
        return [Reply("confirm", read_back)]
    if kind == "secret.required":
        state.phase, state.step_id = "secret", ev.get("step_id")
        label = _bi(ev.get("label")) or t("channel.secret_elsewhere")
        if adapter.capabilities.secure_input and assurance != "channel":
            return [Reply("secret", label)]
        if adapter.capabilities.app_links:
            return [Reply("say", t("channel.secret_link"))]
        return [Reply("say", t("channel.secret_elsewhere"))]
    if kind == "captcha.required":
        # Never the signed challenge links: they are bearer links (module docstring).
        return [Reply("say", t("channel.picture_elsewhere"))]
    if kind == "download.ready":
        return [Reply("say", t("channel.file_in_app"))]
    if kind == "guardian.pending":
        state.phase = "guardian"
        return [Reply("say", t("guardian.waiting"))]
    if kind == "guardian.result":
        state.phase = "running"
        return [Reply("say", said)] if said else []
    if kind in ("result.ready", "handoff.required", "clarify.required") and said:
        return [Reply("say", said)]
    if kind in ("run.finished", "run.blocked", "run.cancelled"):
        state.reset_run()
        return [Reply("say", said)] if said else []
    return []


async def deliver(
    st: AppState,
    s: AsyncSession,
    adapter: ChannelAdapter,
    channel_user_ref: str,
    ref_h: str,
    user_id: uuid.UUID,
    lang: Lang,
    replies: list[Reply],
    rate: float = 1.0,
) -> None:
    for r in replies:
        text = pick(r.say, lang)
        if adapter.capabilities.dtmf and r.kind in ("confirm", "secret"):
            # On a call, say which keys answer (the keys are words for the matcher).
            hint = "phone.confirm_keys" if r.kind == "confirm" else "phone.secret_keys"
            text = f"{text} {pick(t(hint), lang)}"
        if r.kind == "confirm":
            await adapter.request_confirmation(channel_user_ref, text, lang)
        elif r.kind == "secret":
            await adapter.request_secret(channel_user_ref, text, lang)
        else:
            await adapter.send_text(channel_user_ref, text, lang)
        if adapter.capabilities.audio_out and st.tts is not None:
            with spending_as(str(user_id)):  # one user, one daily TTS cap on every channel (K-10)
                speech = await st.tts.synthesize(text, lang, rate)
            await adapter.send_audio(channel_user_ref, speech.audio, speech.content_type)
        await log_message(st, s, adapter, ref_h, user_id, "out", "text", lang)
    if replies:
        await s.commit()
