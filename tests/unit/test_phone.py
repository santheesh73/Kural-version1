"""Phone channel units: μ-law codec, resampling, VAD, provider frames and signatures,
PIN rules and the adapter's secure-input switch (docs/channels.md, "Phone")."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import random
from array import array
from typing import Any

import pytest

from kural.channels.phone import audio
from kural.channels.phone.adapter import PhoneAdapter, capabilities
from kural.channels.phone.providers import Exotel, FakeProvider, Twilio
from kural.conversation.phone_pin import PinRejectedError, check_shape
from kural.voice.fakes import silent_wav

# ------------------------------------------------------------------ audio


def test_ulaw_round_trip_keeps_speech_quality() -> None:
    sig = audio.tone(440, 200)
    back = audio.ulaw_to_pcm(audio.pcm_to_ulaw(sig))
    noise = sum((a - b) ** 2 for a, b in zip(sig, back, strict=True)) / len(sig)
    power = sum(a * a for a in sig) / len(sig)
    assert 10 * math.log10(power / noise) > 30  # G.711 gives ~38 dB on a clean tone
    assert audio.pcm_to_ulaw(array("h", [0])) == b"\xff"  # μ-law silence


def test_resampling_and_framing() -> None:
    pcm = audio.tone(300, 100)  # 800 samples at 8 kHz
    assert len(audio.upsample_2x(pcm)) == 1600
    assert len(audio.downsample(audio.tone(300, 100, rate=16000), 16000)) == 800
    frames = audio.tts_to_frames(silent_wav(0.2))  # 16 kHz WAV → 8 kHz μ-law
    assert len(frames) == 10 and all(len(f) == audio.FRAME_BYTES for f in frames)
    wav = audio.wav_bytes(pcm, 8000)
    assert audio.read_wav(wav) == (pcm, 8000)


def test_vad_finds_an_utterance_and_ignores_steady_noise() -> None:
    v = audio.Vad()
    quiet = audio.frames_of(array("h", [40, -40] * 800))  # 200 ms of hiss
    speech = audio.frames_of(audio.tone(250, 600))
    silence = audio.frames_of(array("h", [0] * 8000))  # 1 s
    got = [u for f in quiet * 5 + speech + silence if (u := v.feed(f)) is not None]
    assert len(got) == 1
    assert 4800 <= len(got[0]) <= 4800 + 8000  # the speech (+ lead-in and tail)
    v2 = audio.Vad()
    assert all(v2.feed(f) is None for f in quiet * 20)


def test_vad_caps_a_long_utterance() -> None:
    v = audio.Vad(max_ms=1000)
    line = audio.frames_of(array("h", [0] * 2400))  # the stream's first 300 ms
    frames = line + audio.frames_of(audio.tone(250, 3000))
    got = [u for f in frames if (u := v.feed(f)) is not None]
    assert got and all(len(u) <= 8000 + 160 for u in got)


def test_vad_learns_a_noisy_line_instead_of_hearing_it_as_speech() -> None:
    # Regression: the floor used to start low and only adapt below the threshold, so a
    # line noisier than that was "speech" from the first frame, for ever (STT cost,
    # no silence handling). The warm-up measures the line first.
    rng = random.Random(7)
    noise = array("h", (int(rng.gauss(0, 700)) for _ in range(8000 * 40)))
    v = audio.Vad()
    assert all(v.feed(f) is None for f in audio.frames_of(noise))
    assert not v.speaking
    # Speech well above that line is still heard.
    loud = audio.tone(250, 900, level=9000)
    mixed = array("h", (max(-32767, min(32767, a + int(rng.gauss(0, 700)))) for a in loud))
    pause = array("h", (int(rng.gauss(0, 700)) for _ in range(8000)))
    got = [u for f in audio.frames_of(mixed) + audio.frames_of(pause) if (u := v.feed(f))]
    assert len(got) == 1


# ------------------------------------------------------------------ Twilio


def _twilio_sig(token: str, url: str, form: dict[str, str]) -> str:
    data = url + "".join(k + form[k] for k in sorted(form))
    return base64.b64encode(hmac.new(token.encode(), data.encode(), hashlib.sha1).digest()).decode()


def test_twilio_signature() -> None:
    t = Twilio("auth-token")
    url = "https://kural.example/channels/phone/twilio/webhook"
    form = {"CallSid": "CA1", "From": "+919876543210", "To": "+914400000000"}
    sig = _twilio_sig("auth-token", url, form)
    assert t.verify_webhook(url, form, {"x-twilio-signature": sig})
    assert not t.verify_webhook(url, {**form, "From": "+911111111111"}, {"x-twilio-signature": sig})
    assert not t.verify_webhook(url + "?x=1", form, {"x-twilio-signature": sig})
    assert not t.verify_webhook(url, form, {})
    assert not Twilio("").verify_webhook(
        url, form, {"x-twilio-signature": _twilio_sig("", url, form)}
    )
    assert t.call_of(form) == ("CA1", "919876543210")


def test_twilio_answer_escapes_and_carries_the_token() -> None:
    ans = Twilio("x").answer('wss://k.example/m?a="b"&c', "tok<&>")
    assert ans.media_type == "application/xml"
    assert """url='wss://k.example/m?a="b"&amp;c'""" in ans.body  # quoted, & escaped
    assert 'value="tok&lt;&amp;&gt;"' in ans.body
    assert ans.body.endswith("<Hangup/></Response>")
    assert "<Record" not in ans.body and "record" not in ans.body.lower()  # never recorded


def test_twilio_frames() -> None:
    t = Twilio("x")
    start = t.parse(
        json.dumps(
            {"event": "start", "start": {"streamSid": "MZ1", "customParameters": {"token": "abc"}}}
        )
    )
    assert (start.kind, start.stream_id, start.params["token"]) == ("start", "MZ1", "abc")
    ulaw = audio.pcm_to_ulaw(audio.tone(300, 20))
    media = {
        "event": "media",
        "streamSid": "MZ1",
        "media": {"track": "inbound", "payload": base64.b64encode(ulaw).decode()},
    }
    assert t.parse(json.dumps(media)).audio == ulaw
    media["media"]["track"] = "outbound"  # type: ignore[index]
    assert t.parse(json.dumps(media)).kind == "other"
    assert t.parse(json.dumps({"event": "dtmf", "dtmf": {"digit": "5"}})).digit == "5"
    assert t.parse(json.dumps({"event": "dtmf", "dtmf": {"digit": "55"}})).digit == ""
    assert t.parse(json.dumps({"event": "stop"})).kind == "stop"
    out = json.loads(t.media("MZ1", ulaw))
    assert base64.b64decode(out["media"]["payload"]) == ulaw
    assert json.loads(t.clear("MZ1")) == {"event": "clear", "streamSid": "MZ1"}


def test_exotel_secret_and_linear_pcm() -> None:
    e = Exotel("stream-secret")
    assert e.stream_ok({"s": "stream-secret"}) and not e.stream_ok({"s": "guess"})
    assert not Exotel("").stream_ok({"s": ""})
    assert not e.token_flow and not e.verify_webhook("u", {}, {})
    pcm = audio.tone(300, 20)
    start = e.parse(
        json.dumps(
            {
                "event": "start",
                "stream_sid": "S1",
                "start": {"call_sid": "C1", "from": "09876543210"},
            }
        )
    )
    assert start.params == {"call_id": "C1", "caller": "09876543210"}
    f = e.parse(
        json.dumps(
            {
                "event": "media",
                "stream_sid": "S1",
                "media": {"payload": base64.b64encode(pcm.tobytes()).decode()},
            }
        )
    )
    assert f.audio == audio.pcm_to_ulaw(pcm)
    back = base64.b64decode(json.loads(e.media("S1", f.audio))["media"]["payload"])
    assert len(back) == len(pcm) * 2


def test_fake_provider_is_unsigned_but_uses_tokens() -> None:
    f = FakeProvider()
    assert f.token_flow and f.verify_webhook("u", {}, {})
    assert f.call_of({"call_id": "c", "caller": "+91 98765 43210"}) == ("c", "919876543210")
    assert json.loads(f.answer("ws://x/m", "t").body) == {"stream_url": "ws://x/m", "token": "t"}


# ------------------------------------------------------------------ PIN and adapter


@pytest.mark.parametrize("pin", ["482193", "593741", "908274", "246813"])
def test_good_pins(pin: str) -> None:
    check_shape(pin)


@pytest.mark.parametrize(
    "pin",
    [
        # K-14: only 6 digits are accepted now (4 and 5 fall to a leaked hash in seconds)
        "4821", "48219", "1234567", "12a456", "",
        # the first things anyone tries
        "123456", "654321", "456789", "000000", "777777", "121212", "123123", "909090",
    ],
)  # fmt: skip
def test_rejected_pins(pin: str) -> None:
    with pytest.raises(PinRejectedError):
        check_shape(pin)


def test_lock_lengths_double_up_to_the_cap() -> None:
    """K-14: the first lock is short, each one in a row doubles, and none passes the cap."""
    from types import SimpleNamespace

    from kural.conversation.phone_pin import lock_seconds

    st: Any = SimpleNamespace(
        settings=SimpleNamespace(phone_pin_lockout_s=300, phone_pin_lockout_max_s=21_600)
    )
    got = [lock_seconds(st, n) for n in range(9)]
    assert got == [300, 600, 1200, 2400, 4800, 9600, 19_200, 21_600, 21_600]
    assert lock_seconds(st, 10**6) == 21_600  # no overflow however long an attack runs


async def test_phone_secrets_only_when_enabled() -> None:
    off = PhoneAdapter(capabilities(False))
    assert off.capabilities.dtmf and not off.capabilities.secure_input
    with pytest.raises(RuntimeError):
        await off.request_secret("919876543210", "PIN", "en")
    on = PhoneAdapter(capabilities(True))
    await on.request_secret("919876543210", "PIN", "en")
    await on.send_audio("919876543210", silent_wav(0.2), "audio/wav")
    assert on.playing()
    on.clear()
    assert not on.playing()
