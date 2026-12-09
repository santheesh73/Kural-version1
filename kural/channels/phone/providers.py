"""Telephony providers: how a call is answered, authenticated and streamed.

Both supported providers answer a call by opening a bidirectional media WebSocket to
Kural (Twilio Media Streams, Exotel Voicebot). This module turns each provider's
messages into ``Frame``s carrying 20 ms of 8 kHz μ-law audio, and back.

Authentication differs, and is the security-relevant part:

* **Twilio** signs the answer webhook (``X-Twilio-Signature``: base64 HMAC-SHA1 of the
  public URL plus the sorted form fields, keyed with the auth token). Only after that
  check does Kural mint a single-use, 60-second stream token and hand it back in the
  TwiML ``<Parameter>``; the media socket is accepted only with that token. The caller
  number therefore comes from the signed webhook, never from the stream.
* **Exotel** connects the stream directly from the call flow. The stream URL carries a
  static secret (``EXOTEL_STREAM_SECRET``) configured in the Exotel flow; the caller
  number comes from the stream's start message. This is weaker (a leaked URL lets
  someone claim any caller id), which is one more reason a caller still needs their
  PIN for anything personal.
* **Fake** (dev/test only): a JSON answer webhook and the same token flow as Twilio.

``dtmf_private`` says whether the provider keeps DTMF digits out of recordings and
transcripts *given Kural's configuration* (no recording, no provider transcription).
Phone secrets also need ``PHONE_DTMF_SECRETS=true`` (D4); otherwise secret steps go to
the PWA or the helper.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from array import array
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal, Protocol
from xml.sax.saxutils import escape, quoteattr

from kural.channels.phone.audio import pcm_to_ulaw, ulaw_to_pcm

FrameKind = Literal["start", "media", "dtmf", "stop", "other"]


@dataclass(frozen=True)
class Frame:
    kind: FrameKind
    stream_id: str = ""
    audio: bytes = b""  # μ-law, 8 kHz
    digit: str = ""
    params: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Answer:
    body: str
    media_type: str


class Provider(Protocol):
    name: str
    dtmf_private: bool
    # True: the answer webhook is signed and mints the stream token (Twilio, fake).
    token_flow: bool

    def verify_webhook(
        self, url: str, form: Mapping[str, str], headers: Mapping[str, str]
    ) -> bool: ...

    def call_of(self, form: Mapping[str, str]) -> tuple[str, str] | None: ...

    def answer(self, stream_url: str, token: str) -> Answer: ...

    def busy(self, text: str) -> Answer: ...

    def parse(self, raw: str) -> Frame: ...

    def media(self, stream_id: str, ulaw: bytes) -> str: ...

    def clear(self, stream_id: str) -> str: ...


def _digits(number: str) -> str:
    return "".join(c for c in number if c.isdigit())


def _dtmf(d: object) -> str:
    s = str(d or "")
    return s if len(s) == 1 and s in "0123456789*#" else ""


@dataclass
class Twilio:
    auth_token: str
    name: str = "twilio"
    dtmf_private: bool = True
    token_flow: bool = True

    def verify_webhook(self, url: str, form: Mapping[str, str], headers: Mapping[str, str]) -> bool:
        sig = headers.get("x-twilio-signature", "")
        if not self.auth_token or not sig:
            return False
        data = url + "".join(k + form[k] for k in sorted(form))
        want = base64.b64encode(
            hmac.new(self.auth_token.encode(), data.encode(), hashlib.sha1).digest()
        ).decode()
        return hmac.compare_digest(want, sig)

    def call_of(self, form: Mapping[str, str]) -> tuple[str, str] | None:
        call, caller = form.get("CallSid", ""), _digits(form.get("From", ""))
        return (call, caller) if call and caller else None

    def answer(self, stream_url: str, token: str) -> Answer:
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?><Response><Connect>'
            f"<Stream url={quoteattr(stream_url)}>"
            f'<Parameter name="token" value={quoteattr(token)}/>'
            "</Stream></Connect><Hangup/></Response>"
        )
        return Answer(xml, "application/xml")

    def busy(self, text: str) -> Answer:
        return Answer(
            f'<?xml version="1.0" encoding="UTF-8"?><Response><Say>{escape(text)}</Say>'
            "<Hangup/></Response>",
            "application/xml",
        )

    def parse(self, raw: str) -> Frame:
        m = json.loads(raw)
        ev, sid = m.get("event"), str(m.get("streamSid", ""))
        if ev == "start":
            st = m.get("start") or {}
            params = {str(k): str(v) for k, v in (st.get("customParameters") or {}).items()}
            return Frame("start", str(st.get("streamSid", sid)), params=params)
        if ev == "media":
            media = m.get("media") or {}
            if media.get("track", "inbound") != "inbound":
                return Frame("other", sid)
            return Frame("media", sid, audio=base64.b64decode(media.get("payload", "")))
        if ev == "dtmf":
            return Frame("dtmf", sid, digit=_dtmf((m.get("dtmf") or {}).get("digit")))
        if ev == "stop":
            return Frame("stop", sid)
        return Frame("other", sid)

    def media(self, stream_id: str, ulaw: bytes) -> str:
        payload = base64.b64encode(ulaw).decode()
        return json.dumps({"event": "media", "streamSid": stream_id, "media": {"payload": payload}})

    def clear(self, stream_id: str) -> str:
        return json.dumps({"event": "clear", "streamSid": stream_id})


@dataclass
class Exotel:
    """Exotel Voicebot streams carry 16-bit linear PCM (``raw/slin``) at 8 kHz."""

    stream_secret: str
    name: str = "exotel"
    dtmf_private: bool = True
    token_flow: bool = False

    def verify_webhook(self, url: str, form: Mapping[str, str], headers: Mapping[str, str]) -> bool:
        return False  # no answer webhook: the flow opens the stream itself

    def stream_ok(self, query: Mapping[str, str]) -> bool:
        got = query.get("s", "")
        return bool(self.stream_secret) and hmac.compare_digest(got, self.stream_secret)

    def call_of(self, form: Mapping[str, str]) -> tuple[str, str] | None:
        return None

    def answer(self, stream_url: str, token: str) -> Answer:
        raise NotImplementedError("Exotel streams are opened by the call flow")

    def busy(self, text: str) -> Answer:
        raise NotImplementedError("Exotel streams are opened by the call flow")

    def parse(self, raw: str) -> Frame:
        m = json.loads(raw)
        ev = m.get("event")
        sid = str(m.get("stream_sid", m.get("streamSid", "")))
        if ev == "start":
            st = m.get("start") or {}
            params = {
                "call_id": str(st.get("call_sid", "")),
                "caller": _digits(str(st.get("from", ""))),
            }
            return Frame("start", str(st.get("stream_sid", sid)), params=params)
        if ev == "media":
            raw_pcm = base64.b64decode((m.get("media") or {}).get("payload", ""))
            pcm = array("h")
            pcm.frombytes(raw_pcm[: len(raw_pcm) // 2 * 2])
            return Frame("media", sid, audio=pcm_to_ulaw(pcm))
        if ev == "dtmf":
            return Frame("dtmf", sid, digit=_dtmf((m.get("dtmf") or {}).get("digit")))
        if ev == "stop":
            return Frame("stop", sid)
        return Frame("other", sid)

    def media(self, stream_id: str, ulaw: bytes) -> str:
        payload = base64.b64encode(ulaw_to_pcm(ulaw).tobytes()).decode()
        return json.dumps(
            {"event": "media", "stream_sid": stream_id, "media": {"payload": payload}}
        )

    def clear(self, stream_id: str) -> str:
        return json.dumps({"event": "clear", "stream_sid": stream_id})


@dataclass
class FakeProvider(Twilio):
    """Dev/test stand-in: Twilio's stream format, a JSON answer webhook, no signature."""

    auth_token: str = ""
    name: str = "fake"

    def verify_webhook(self, url: str, form: Mapping[str, str], headers: Mapping[str, str]) -> bool:
        return True

    def call_of(self, form: Mapping[str, str]) -> tuple[str, str] | None:
        call, caller = form.get("call_id", ""), _digits(form.get("caller", ""))
        return (call, caller) if call and caller else None

    def answer(self, stream_url: str, token: str) -> Answer:
        return Answer(json.dumps({"stream_url": stream_url, "token": token}), "application/json")

    def busy(self, text: str) -> Answer:
        return Answer(json.dumps({"busy": text}), "application/json")
