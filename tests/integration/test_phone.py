"""Phone calls end to end: the fake provider's answer webhook and media WebSocket (Twilio's
stream format), the real worker, Chromium and practice site (docs/channels.md, "Phone").

* the stream needs the single-use token from the answer webhook;
* a new number links with a code; then nothing runs before the PIN;
* the PIN is keyed (speech during the PIN is never transcribed); wrong PINs lock it;
* a read by speech; keypad 1 answers yes/no questions;
* a write: the DTMF secret takes the one secret path (only when phone secrets are on,
  D4) and DTMF 1 confirms through the Guard; with secrets off, the step goes elsewhere;
* barge-in clears playback; calls per number are limited.
"""

from __future__ import annotations

import asyncio
import base64
import json
import random
import time
import uuid
from array import array
from collections.abc import Iterator
from typing import Any

import pytest

from kural.channels.phone.audio import frames_of, tone
from tests.integration.conftest import LOGS, submissions, wait_for
from tests.integration.test_channels import CANARY_DTMF, _db_dump, _latest_run, _tokens_minted
from tests.integration.test_slice import _redis_dump

pytestmark = pytest.mark.integration


class SpyTTS:
    """Records what Kural says on the call; returns a short silent WAV."""

    name = "spy"

    def __init__(self) -> None:
        self.said: list[str] = []
        self.seconds = 0.06

    async def synthesize(self, text: str, lang: str, rate: float = 1.0) -> Any:
        from kural.voice.fakes import silent_wav
        from kural.voice.interfaces import Speech

        self.said.append(text)
        return Speech(silent_wav(self.seconds), "audio/wav", self.name)


class HeardSTT:
    name = "heard"

    def __init__(self) -> None:
        self.text = ""
        self.calls = 0

    async def transcribe(self, audio: bytes, lang: str, content_type: str) -> Any:
        from kural.voice.interfaces import Transcript

        self.calls += 1
        return Transcript(self.text, "en", 0.95, self.name)


@pytest.fixture(scope="module")
def voice(client: Any) -> Iterator[tuple[SpyTTS, HeardSTT]]:
    st = client.app.state.kural
    before = (st.tts, st.stt)
    st.tts, st.stt = SpyTTS(), HeardSTT()
    yield st.tts, st.stt
    st.tts, st.stt = before


@pytest.fixture(scope="module")
def user(client: Any) -> dict[str, str]:
    from scripts.seed import PRACTICE_PROFILE

    tok = client.post("/auth/dev-login", json={"display_name": "phone"}).json()
    h = {"Authorization": f"Bearer {tok['access_token']}"}
    assert client.post("/me/consent", headers=h, json={"version": "v1"}).status_code == 200
    for field, value in PRACTICE_PROFILE.items():
        r = client.put(f"/me/profile/{field}", headers=h, json={"value": value})
        assert r.status_code in (200, 204), r.text
    assert client.put("/me/phone-pin", headers=h, json={"pin": "482619"}).status_code == 204
    return h


def _number() -> str:
    return "9198" + "".join(random.choice("0123456789") for _ in range(8))


class Phone:
    def __init__(self, client: Any, caller: str) -> None:
        r = client.post(
            "/channels/phone/fake/webhook", json={"call_id": uuid.uuid4().hex, "caller": caller}
        )
        assert r.status_code == 200, r.text
        self.token = r.json()["token"]
        self._cm = client.websocket_connect("/channels/phone/fake/media")
        self.ws = self._cm.__enter__()
        self.ws.send_text(json.dumps({"event": "connected"}))
        start = {"streamSid": "MZ1", "customParameters": {"token": self.token}}
        self.ws.send_text(json.dumps({"event": "start", "start": start}))
        # Providers stream frames from the start; the VAD measures the line on them.
        self._media(frames_of(array("h", [0] * 3200)))

    def _media(self, frames: list[bytes]) -> None:
        for f in frames:
            payload = base64.b64encode(f).decode()
            self.ws.send_text(
                json.dumps({"event": "media", "streamSid": "MZ1", "media": {"payload": payload}})
            )

    def key(self, digits: str) -> None:
        for d in digits:
            self.ws.send_text(
                json.dumps({"event": "dtmf", "streamSid": "MZ1", "dtmf": {"digit": d}})
            )
            time.sleep(0.05)

    def speak(self, stt: HeardSTT, text: str) -> None:
        stt.text = text
        self._media(frames_of(tone(250, 600)) + frames_of(array("h", [0] * 8800)))

    def hang_up(self) -> None:
        try:
            self.ws.send_text(json.dumps({"event": "stop", "streamSid": "MZ1"}))
        finally:
            self._cm.__exit__(None, None, None)


def _hears(tts: SpyTTS, want: str, after: int = 0, timeout: float = 40) -> int:
    deadline = time.time() + timeout
    while time.time() < deadline:
        for i, t in enumerate(tts.said[after:], start=after):
            if want in t:
                return i + 1
        time.sleep(0.1)
    raise TimeoutError(f"never said {want!r}: {tts.said[after:]}")


def _linked_call(client: Any, user: dict[str, str], tts: SpyTTS) -> tuple[Phone, int]:
    """A new number: English, link code, PIN. Returns the call and the speech index."""
    code = client.post("/me/channels/link-code", headers=user, json={"channel": "phone"}).json()
    p = Phone(client, _number())
    n = _hears(tts, "For English, press 2")
    p.key("2")
    n = _hears(tts, "isn't linked", n)
    p.key(code["code"])
    n = _hears(tts, "now linked", n)
    n = _hears(tts, "Key in your phone PIN", n)
    p.key("482619")
    n = _hears(tts, "Tell me what you'd like to do", n)
    return p, n


# ------------------------------------------------------------------ stream security


def test_stream_needs_the_answer_token_once(client: Any) -> None:
    from starlette.websockets import WebSocketDisconnect

    with client.websocket_connect("/channels/phone/fake/media") as ws:
        ws.send_text(
            json.dumps(
                {
                    "event": "start",
                    "start": {"streamSid": "M", "customParameters": {"token": "x" * 32}},
                }
            )
        )
        with pytest.raises(WebSocketDisconnect):
            ws.receive_text()
    p = Phone(client, _number())
    p.hang_up()
    with client.websocket_connect("/channels/phone/fake/media") as ws:  # same token again
        ws.send_text(
            json.dumps(
                {
                    "event": "start",
                    "start": {"streamSid": "M", "customParameters": {"token": p.token}},
                }
            )
        )
        with pytest.raises(WebSocketDisconnect):
            ws.receive_text()
    # Other providers' routes don't exist when they aren't configured.
    assert client.post("/channels/phone/twilio/webhook", data={"CallSid": "C"}).status_code == 404


# ------------------------------------------------------------------ linking and the PIN


def test_nothing_runs_before_the_pin_and_speech_there_is_never_transcribed(
    client: Any, user: dict[str, str], voice: tuple[SpyTTS, HeardSTT]
) -> None:
    tts, stt = voice
    code = client.post("/me/channels/link-code", headers=user, json={"channel": "phone"}).json()
    p = Phone(client, _number())
    n = _hears(tts, "For English, press 2")
    p.key("2")
    n = _hears(tts, "isn't linked", n)
    p.key(code["code"])
    n = _hears(tts, "Key in your phone PIN", n)
    calls = stt.calls
    p.speak(stt, "four eight two six")  # said aloud: not transcribed, asked to key it
    n = _hears(tts, "Key in your phone PIN", n)
    assert stt.calls == calls
    p.key("111111")
    n = _hears(tts, "isn't right", n)
    p.key("482619")
    _hears(tts, "Tell me what you'd like to do", n)
    p.hang_up()
    links = client.get("/me/channels", headers=user).json()
    assert any(link["channel"] == "phone" for link in links)


def test_wrong_pins_lock_and_the_next_call_is_turned_away(
    client: Any, voice: tuple[SpyTTS, HeardSTT]
) -> None:
    tts, _ = voice
    tok = client.post("/auth/dev-login", json={"display_name": "phone-lock"}).json()
    h = {"Authorization": f"Bearer {tok['access_token']}"}
    assert client.put("/me/phone-pin", headers=h, json={"pin": "123456"}).status_code == 422  # weak
    assert client.put("/me/phone-pin", headers=h, json={"pin": "593741"}).status_code == 204
    code = client.post("/me/channels/link-code", headers=h, json={"channel": "phone"}).json()
    number = _number()
    p = Phone(client, number)
    n = _hears(tts, "For English, press 2")
    p.key("2")
    n = _hears(tts, "isn't linked", n)
    p.key(code["code"])
    n = _hears(tts, "Key in your phone PIN", n)
    for _ in range(4):
        p.key("010101")
        n = _hears(tts, "isn't right", n)
    p.key("010101")
    n = _hears(tts, "PIN is locked", n)
    p.hang_up()
    assert client.get("/me/phone-pin", headers=h).json() == {"set": True, "locked": True}
    p = Phone(client, number)
    n = _hears(tts, "For English, press 2", n)
    p.key("2")
    _hears(tts, "PIN is locked", n)
    p.hang_up()


# ------------------------------------------------------------------ reads and writes


def test_read_by_speech_and_keypad_yes(
    client: Any, user: dict[str, str], voice: tuple[SpyTTS, HeardSTT]
) -> None:
    tts, stt = voice
    p, n = _linked_call(client, user, tts)
    p.speak(stt, "what is my current bill")
    n = _hears(tts, "ending 9 0 1 2", n)
    p.key("1")  # yes to "use your saved number?"
    _hears(tts, "nine zero one two", n)
    assert wait_for(client, user, _latest_run())["status"] == "succeeded"
    p.hang_up()


def test_dtmf_secret_and_dtmf_confirm_when_phone_secrets_are_on(
    client: Any, user: dict[str, str], voice: tuple[SpyTTS, HeardSTT]
) -> None:
    tts, stt = voice
    settings = client.app.state.kural.settings
    settings.phone_dtmf_secrets = True
    try:
        before = submissions()
        p, n = _linked_call(client, user, tts)
        p.speak(stt, "submit a meter check request")
        n = _hears(tts, "ending 9 0 1 2", n)
        p.key("1")
        n = _hears(tts, "on the keypad", n)
        run_id = _latest_run()
        calls = stt.calls
        p.speak(stt, CANARY_DTMF)  # said aloud while a secret is due: not transcribed
        n = _hears(tts, "on the keypad", n)
        assert stt.calls == calls
        p.key(CANARY_DTMF + "#")
        n = _hears(tts, "Press 1 or say yes", n)
        assert "nine zero one two" in tts.said[n - 1]  # the Guard's read-back
        assert _tokens_minted(run_id) == 0
        p.key("1")
        assert wait_for(client, user, run_id)["status"] == "succeeded"
        assert _tokens_minted(run_id) == 1 and submissions() == before + 1
        p.hang_up()
    finally:
        settings.phone_dtmf_secrets = False
    for f in LOGS.glob("*.log"):
        assert CANARY_DTMF not in f.read_text(errors="ignore"), f
    assert CANARY_DTMF not in _db_dump()
    assert CANARY_DTMF not in asyncio.run(_redis_dump())
    assert all(CANARY_DTMF not in t for t in tts.said)


def test_with_phone_secrets_off_the_secret_goes_elsewhere(
    client: Any, user: dict[str, str], voice: tuple[SpyTTS, HeardSTT]
) -> None:
    tts, stt = voice
    before = submissions()
    p, n = _linked_call(client, user, tts)
    p.speak(stt, "submit a meter check request")
    n = _hears(tts, "ending 9 0 1 2", n)
    p.key("1")
    _hears(tts, "secret numbers", n)  # "enter it in the Kural app, or ask your helper"
    run_id = _latest_run()
    p.key("4821#")
    time.sleep(1)
    assert submissions() == before
    p.hang_up()
    # Hanging up stops the run that was waiting on the caller: nobody else can answer it.
    assert wait_for(client, user, run_id, status=("cancelled",))["status"] == "cancelled"
    assert submissions() == before


# ------------------------------------------------------------------ call handling


def test_barge_in_clears_playback(client: Any, voice: tuple[SpyTTS, HeardSTT]) -> None:
    tts, stt = voice
    st = client.app.state.kural
    cleared: list[str] = []
    real = st.phone.clear

    def spy(sid: str) -> str:
        cleared.append(sid)
        return str(real(sid))

    st.phone.clear = spy
    tts.seconds = 3.0  # a long prompt, still playing when the caller talks
    try:
        p = Phone(client, _number())
        _hears(tts, "For English, press 2")
        time.sleep(0.3)
        p.speak(stt, "english")
        deadline = time.time() + 10
        while not cleared and time.time() < deadline:
            time.sleep(0.1)
        p.hang_up()
    finally:
        st.phone.clear = real
        tts.seconds = 0.06
    assert cleared[:1] == ["MZ1"]


def test_calls_per_number_are_limited(client: Any, voice: tuple[SpyTTS, HeardSTT]) -> None:
    tts, _ = voice
    settings = client.app.state.kural.settings
    settings.phone_calls_per_number_per_hour = 1
    try:
        number = _number()
        p = Phone(client, number)
        n = _hears(tts, "For English, press 2")
        p.hang_up()
        p = Phone(client, number)
        _hears(tts, "busy right now", n)
        p.hang_up()
    finally:
        settings.phone_calls_per_number_per_hour = 10
