"""One phone call (docs/channels.md, "Phone"): language → link code → PIN → conversation.

```
greeting ──1/2 or "English"──▶ language
   │ unlinked number ──▶ link: 6-digit code from the PWA (DTMF)
   ▼
 PIN (DTMF + #, Argon2id, lockout, helper alert) ──▶ talk (assurance "pin")
```

What keeps it safe:

* **Nothing personal before the PIN.** Caller ID can be spoofed, so a linked number alone
  only reaches the greeting and the PIN prompt. No run starts before the PIN (stricter
  than the plan's "public lookups without a PIN": no skill is classified as public yet).
* **Digits never go through speech.** Link codes, PINs and secrets are DTMF only. While
  one of them is expected, speech is not sent to STT at all, so a spoken PIN never
  reaches a transcript or a provider. DTMF digits live in memory until used and are
  never logged.
* **Secrets** go through ``engine.store_secret`` (the one secret path) only when the
  provider keeps DTMF out of recordings and transcripts and ``PHONE_DTMF_SECRETS`` is on
  (D4); otherwise the session sends the secret step to the PWA or the helper.
* **Confirmation** is the shared session: "yes" or DTMF 1 is a word for the deterministic
  matcher; the Guard mints the token.
* **No recording.** Audio is decoded in memory, cut into utterances by a VAD, sent to
  STT, and dropped.
* **Cost controls**: calls per number per hour, call seconds per user per day, a global
  daily budget (also a metric), a maximum call length, and silence handling.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import time
import uuid
from array import array
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.state import AppState
from kural.channels import identity
from kural.channels.base import Lang
from kural.channels.phone.adapter import PhoneAdapter, capabilities
from kural.channels.phone.audio import Vad, upsample_2x, wav_bytes
from kural.channels.phone.providers import Frame, Provider
from kural.contracts.channel import ChannelMessage
from kural.contracts.common import Bilingual
from kural.conversation import engine, linking, phone_pin, session
from kural.conversation.inbound import conversation_lock, follow_soon
from kural.core import languages
from kural.core.i18n import pick, t
from kural.core.observability import CALL_SECONDS, CALLS
from kural.core.spend import spending_as
from kural.db.models import UsageQuota, User

Stage = Literal["language", "link", "pin", "talk"]
_LANG_KEYS: dict[str, Lang] = {"1": "ta", "2": "en"}
_EXTRA_KEYS: dict[str, languages.ExtraLang] = {"3": "ml", "4": "te", "5": "kn"}
_LANGUAGE_WAIT_S = 6.0
_MAX_SILENCES = 3


def _token_key(token: str) -> str:
    return "call:tok:" + hashlib.sha256(token.encode()).hexdigest()


async def mint_stream_token(st: AppState, call_id: str, caller: str) -> str:
    """After a verified answer webhook: a single-use, 60 s token for the media socket."""
    token = secrets.token_urlsafe(24)
    await st.redis.set(_token_key(token), json.dumps({"c": call_id, "n": caller}), ex=60)
    return token


async def redeem_stream_token(st: AppState, token: str) -> tuple[str, str] | None:
    if not 16 <= len(token) <= 64:
        return None
    raw = await st.redis.getdel(_token_key(token))
    if not raw:
        return None
    d = json.loads(raw)
    return str(d["c"]), str(d["n"])


def _day() -> datetime:
    now = datetime.now(UTC)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def _global_key() -> str:
    return f"phone:global:{_day():%Y%m%d}"


class Call:
    def __init__(
        self,
        st: AppState,
        provider: Provider,
        send: Callable[[str], Awaitable[None]],
        call_id: str,
        caller: str,
        stream_id: str,
    ) -> None:
        self.st, self.provider, self.send = st, provider, send
        self.call_id, self.caller, self.stream_id = call_id, caller, stream_id
        secure = provider.dtmf_private and st.settings.phone_dtmf_secrets
        self.adapter = PhoneAdapter(capabilities(secure))
        self.ref_h = identity.ref_hash(st.settings.audit_pepper, "phone", caller)
        self.user_id: uuid.UUID | None = None
        self.lang: Lang = "ta"
        self.stage: Stage = "language"
        # DTMF being collected (link code, PIN, secret). Memory only; never logged.
        self._digits = ""
        self.vad = Vad()
        self.started = time.monotonic()
        self.stage_at = self.started
        self.last_activity = self.started
        self.silences = 0
        self.link_tries = 0
        self.done = False
        self.outcome = "completed"

    # ------------------------------------------------------------------ speaking

    def _spender(self) -> str:
        """Who a call's model spend is charged to: the user once known, else the caller hash
        (so the stage before the PIN is capped too; K-10)."""
        return str(self.user_id) if self.user_id is not None else self.ref_h

    async def say(self, text: Bilingual | str) -> None:
        words = text if isinstance(text, str) else pick(text, self.lang)
        with spending_as(self._spender()):
            speech = await self.st.tts.synthesize(words, self.lang)
        await self.adapter.send_audio(self.caller, speech.audio, speech.content_type)

    async def finish(self, text: Bilingual, outcome: str, *, both: bool = False) -> None:
        # ``both``: turned away before choosing a language, so say it in Tamil, then English.
        await self.say(f"{text.ta} {text.en}" if both else text)
        self.done, self.outcome = True, outcome

    # ------------------------------------------------------------------ lifecycle

    async def begin(self) -> None:
        st = self.st
        if not await st.limiter.hit(
            f"phone:calls:{self.ref_h}",
            limit=st.settings.phone_calls_per_number_per_hour,
            window_s=3600,
        ):
            return await self.finish(t("phone.busy"), "rate_limited", both=True)
        if int(await st.redis.get(_global_key()) or 0) >= st.settings.phone_global_daily_seconds:
            return await self.finish(t("phone.busy"), "global_budget", both=True)
        async with st.sm() as s:
            self.user_id = await identity.resolve(s, "phone", self.ref_h)
            if self.user_id is not None:
                if await self._used_today(s) >= st.settings.phone_daily_seconds_per_user:
                    return await self.finish(t("phone.over_quota"), "user_quota")
                lang = await s.scalar(select(User.lang).where(User.id == self.user_id))
                self.lang = "en" if lang == "en" else "ta"
        await st.audit.append("system", "call.started", {"provider": self.provider.name})
        await self.say(t("phone.greeting"))

    async def _used_today(self, s: AsyncSession) -> int:
        used = await s.scalar(
            select(UsageQuota.used).where(
                UsageQuota.user_id == self.user_id,
                UsageQuota.scope == "call_seconds",
                UsageQuota.channel == "phone",
                UsageQuota.period_start == _day(),
            )
        )
        return int(used or 0)

    async def end(self) -> None:
        seconds = int(time.monotonic() - self.started) + 1
        st = self.st
        CALL_SECONDS.labels(self.provider.name).inc(seconds)
        CALLS.labels(self.provider.name, self.outcome).inc()
        if await st.redis.incrby(_global_key(), seconds) == seconds:
            await st.redis.expire(_global_key(), 2 * 86400)
        if self.user_id is not None:
            async with st.sm() as s:
                stmt = insert(UsageQuota).values(
                    id=uuid.uuid4(),
                    user_id=self.user_id,
                    scope="call_seconds",
                    channel="phone",
                    period_start=_day(),
                    used=seconds,
                )
                await s.execute(
                    stmt.on_conflict_do_update(
                        constraint="usage_quotas_user_id_scope_channel_period_start_key",
                        set_={"used": UsageQuota.used + seconds},
                    )
                )
                await s.commit()
        await self._stop_waiting_run()
        # A call is its own conversation: nothing carries over to the next call.
        await st.redis.delete(f"conv:phone:{self.ref_h}")
        await st.audit.append("system", "call.ended", {"seconds": seconds, "outcome": self.outcome})

    async def _stop_waiting_run(self) -> None:
        """Hanging up is the caller leaving: a run still waiting on them is stopped.

        Why: the next call starts a fresh conversation, so nobody could answer that
        run's confirmation or secret prompt; leaving it would hold a browser (and the
        user's run slot) until its timeout. engine.cancel is the same path as "stop".
        """
        if self.user_id is None:
            return
        state = await session.load(self.st, "phone", self.ref_h)
        if state is None or state.run_id is None:
            return
        async with self.st.sm() as s:
            await engine.cancel(self.st, s, self.user_id, state.run_id)

    # ------------------------------------------------------------------ input

    async def on_frame(self, frame: Frame) -> None:
        if self.done:
            return
        if frame.kind == "media" and frame.audio:
            was = self.vad.speaking
            utterance = self.vad.feed(frame.audio)
            if not was and self.vad.speaking and self.adapter.playing():
                # Barge-in: the caller talks over Kural, so Kural stops talking.
                self.adapter.clear()
                await self.send(self.provider.clear(self.stream_id))
            if utterance is not None:
                self.last_activity = time.monotonic()
                await self.on_speech(utterance)
        elif frame.kind == "dtmf" and frame.digit:
            self.last_activity, self.silences = time.monotonic(), 0
            await self.on_digit(frame.digit)

    async def on_digit(self, d: str) -> None:
        if self.stage == "language":
            if d == "*":
                return await self.say(t("phone.greeting"))
            if d in _LANG_KEYS:
                self.lang = _LANG_KEYS[d]
            elif d in _EXTRA_KEYS:
                # Not reviewed yet (docs/languages.md): say so, carry on in Tamil.
                await self.say(languages.unavailable_message(_EXTRA_KEYS[d]))
            return await self.after_language()
        if self.stage == "link":
            return await self._link_digit(d)
        if self.stage == "pin":
            return await self._pin_digit(d)
        await self._talk_digit(d)

    async def after_language(self) -> None:
        self.stage_at = time.monotonic()
        if self.user_id is None:
            self.stage = "link"
            return await self.say(t("phone.enter_link_code"))
        async with self.st.sm() as s:
            has, locked = await phone_pin.status(self.st, s, self.user_id)
        if not has:
            return await self.finish(t("phone.no_pin"), "no_pin")
        if locked:
            return await self.finish(t("phone.pin_locked"), "pin_locked")
        self.stage = "pin"
        await self.say(t("phone.enter_pin"))

    async def _link_digit(self, d: str) -> None:
        if not d.isdigit():
            self._digits = ""
            return await self.say(t("phone.enter_link_code"))
        self._digits += d
        if len(self._digits) < 6:
            return
        code, self._digits = self._digits, ""
        async with self.st.sm() as s:
            self.user_id = await linking.redeem(self.st, s, "phone", self.caller, self.ref_h, code)
        if self.user_id is None:
            self.link_tries += 1
            if self.link_tries >= 3:
                return await self.finish(t("channel.link_failed"), "link_failed")
            return await self.say(t("channel.link_failed"))
        await self.say(t("channel.linked"))
        await self.after_language()

    async def _pin_digit(self, d: str) -> None:
        if d == "*":
            self._digits = ""
            return await self.say(t("phone.enter_pin"))
        if d != "#":
            self._digits = (self._digits + d)[:8]
            if len(self._digits) < 6:
                return
        pin, self._digits = self._digits, ""
        assert self.user_id is not None
        async with self.st.sm() as s:
            result = await phone_pin.verify(self.st, s, self.user_id, pin)
        del pin
        if result == "ok":
            self.stage = "talk"
            return await self.say(t("phone.ready"))
        if result == "wrong":
            return await self.say(t("phone.pin_wrong"))
        await self.finish(t("phone.pin_locked"), "pin_locked")

    async def _secret_pending(self) -> bool:
        state = await session.load(self.st, "phone", self.ref_h)
        return state is not None and state.phase == "secret"

    async def _talk_digit(self, d: str) -> None:
        if await self._secret_pending():
            if d == "*":
                self._digits = ""
                return
            if d != "#":
                self._digits = (self._digits + d)[:16]
                if len(self._digits) < 16:
                    return
            digits, self._digits = self._digits, ""
            if digits:
                await self._to_session(kind="dtmf", dtmf=digits)
            return
        await self._to_session(kind="dtmf", dtmf=d)

    async def on_speech(self, pcm8k: array[int]) -> None:
        if self.stage in ("link", "pin"):
            # A code or PIN is keyed, never said: the audio isn't transcribed at all.
            key = "phone.enter_link_code" if self.stage == "link" else "phone.enter_pin"
            return await self.say(t(key))
        if self.stage == "talk" and await self._secret_pending():
            return await self.say(t("phone.secret_keys"))
        wav = wav_bytes(upsample_2x(pcm8k), 16000)
        try:
            with spending_as(self._spender()):
                heard = await self.st.stt.transcribe(wav, self.lang, "audio/wav")
        except Exception:
            return await self.say(t("phone.didnt_hear"))
        finally:
            del wav
        text = heard.text.strip()[:500]
        if self.stage == "language":
            req = languages.language_request(text) if text else None
            if req == "ta" or req == "en":
                self.lang = req
            return await self.after_language()
        if not text:
            return await self.say(t("phone.didnt_hear"))
        await self._to_session(kind="audio", text=text, confidence=heard.confidence)

    async def _to_session(self, **kw: object) -> None:
        assert self.user_id is not None
        msg = ChannelMessage(
            channel="phone",
            channel_user_ref=self.caller,
            received_at=self.st.clock.now(),
            language=self.lang,
            **kw,
        )
        async with conversation_lock(self.st, "phone", self.ref_h), self.st.sm() as s:
            await session.handle(self.st, s, self.adapter, msg, self.ref_h, self.user_id, "pin")
        follow_soon(self.st, self.adapter, self.caller, self.ref_h, self.user_id, "pin")

    # ------------------------------------------------------------------ loops

    async def play(self, close: Callable[[], Awaitable[None]]) -> None:
        """Send queued audio at real time; close the call once the goodbye has played."""
        while True:
            if self.done and not self.adapter.playing():
                await asyncio.sleep(0.2)
                return await close()
            try:
                frame = await asyncio.wait_for(self.adapter.frames.get(), timeout=0.2)
            except TimeoutError:
                continue
            await self.send(self.provider.media(self.stream_id, frame))
            if not self.adapter.playing():
                self.last_activity = time.monotonic()
            await asyncio.sleep(0.018)

    async def tick(self) -> None:
        """Time limits and silence, checked twice a second."""
        st = self.st
        while not self.done:
            await asyncio.sleep(0.5)
            now = time.monotonic()
            if now - self.started > st.settings.phone_max_call_s:
                return await self.finish(t("phone.time_up"), "time_limit")
            if self.adapter.playing() or self.vad.speaking:
                continue
            if self.stage == "language" and now - self.stage_at > _LANGUAGE_WAIT_S:
                await self.after_language()
                continue
            if now - self.last_activity < st.settings.phone_silence_prompt_s:
                continue
            state = await session.load(st, "phone", self.ref_h)
            if state is not None and state.run_id is not None and state.phase == "running":
                continue  # Kural is working; its progress is said as it comes
            self.silences += 1
            self.last_activity = now
            if self.silences >= _MAX_SILENCES:
                return await self.finish(t("phone.goodbye"), "silence")
            await self.say(t("phone.still_there"))
