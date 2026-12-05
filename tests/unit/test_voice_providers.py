"""Provider adapters: Sarvam (respx, synthetic fixtures), voice-local (contract test
against the real server module in fake mode), fallback, and no-leak logging."""

from __future__ import annotations

import asyncio
import importlib
import json
import logging
import sys
from pathlib import Path

import httpx
import pytest
import respx

from kural.core.observability import VOICE_FALLBACKS
from kural.voice.fakes import FakeSTT, FakeTTS, silent_wav
from kural.voice.fallback import FallbackSTT, FallbackTTS
from kural.voice.interfaces import MAX_AUDIO_BYTES, Speech, Transcript, VoiceError
from kural.voice.local import LocalSTT, LocalTTS
from kural.voice.sarvam import KEY_HEADER, SarvamSTT, SarvamTTS

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "sarvam"
BASE = "https://sarvam.test"
KEY = "sk-test-not-a-real-key-123"


def fixture(name: str) -> dict[str, object]:
    data: dict[str, object] = json.loads((FIX / name).read_text())
    return data


@respx.mock
async def test_sarvam_stt_request_shape_and_parse() -> None:
    route = respx.post(f"{BASE}/speech-to-text").mock(
        return_value=httpx.Response(200, json=fixture("stt_ok.json"))
    )
    tr = await SarvamSTT(BASE, KEY, "saarika:v2.5").transcribe(b"RIFFaudio", "ta", "audio/wav")
    assert tr == Transcript("என் மின் கட்டணம் எவ்வளவு", "ta", None, "sarvam")
    req = route.calls.last.request
    assert req.headers[KEY_HEADER] == KEY
    body = req.content
    assert b'name="model"' in body and b"saarika:v2.5" in body
    assert b'name="language_code"' in body and b"ta-IN" in body
    assert b'name="file"' in body


@respx.mock
async def test_sarvam_tts_request_shape_and_wav() -> None:
    route = respx.post(f"{BASE}/text-to-speech").mock(
        return_value=httpx.Response(200, json=fixture("tts_ok.json"))
    )
    sp = await SarvamTTS(BASE, KEY, "bulbul:v2", "anushka").synthesize("வணக்கம்", "ta", rate=3.0)
    assert sp.content_type == "audio/wav" and sp.audio[:4] == b"RIFF"
    sent = json.loads(route.calls.last.request.content)
    assert sent == {
        "text": "வணக்கம்",
        "target_language_code": "ta-IN",
        "speaker": "anushka",
        "pace": 1.5,  # clamped
        "model": "bulbul:v2",
    }


@pytest.mark.parametrize(
    "resp",
    [
        httpx.Response(429, json=fixture("error_429.json")),
        httpx.Response(500, text="boom"),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"audios": ["!!notbase64!!"]}),
        httpx.Response(200, json={"audios": ["aGVsbG8="]}),  # valid base64, not WAV
        httpx.Response(302, headers={"location": "https://evil.test/steal"}),
    ],
)
@respx.mock
async def test_sarvam_tts_failures_are_voice_errors(resp: httpx.Response) -> None:
    respx.post(f"{BASE}/text-to-speech").mock(return_value=resp)
    evil = respx.post("https://evil.test/steal").mock(return_value=httpx.Response(200))
    with pytest.raises(VoiceError) as e:
        await SarvamTTS(BASE, KEY, "bulbul:v2", "anushka").synthesize("hi", "en")
    assert KEY not in str(e.value) and "hi" not in str(e.value)
    assert not evil.called  # the key is never sent to a redirect target


async def test_sarvam_without_key_fails_closed() -> None:
    with pytest.raises(VoiceError):
        await SarvamSTT(BASE, "", "m").transcribe(b"x", "ta", "audio/wav")


async def test_audio_and_text_caps() -> None:
    with pytest.raises(ValueError):
        await FakeSTT().transcribe(b"", "ta", "audio/wav")
    with pytest.raises(ValueError):
        await FakeSTT().transcribe(b"x" * (MAX_AUDIO_BYTES + 1), "ta", "audio/wav")
    with pytest.raises(ValueError):
        await SarvamTTS(BASE, KEY, "m", "s").synthesize("x" * 501, "ta")


class Boom:
    name = "boom"

    async def transcribe(self, audio: bytes, lang: str, content_type: str) -> Transcript:
        raise VoiceError("down")

    async def synthesize(self, text: str, lang: str, rate: float = 1.0) -> Speech:
        raise VoiceError("down")


class Slow:
    name = "slow"

    async def transcribe(self, audio: bytes, lang: str, content_type: str) -> Transcript:
        await asyncio.sleep(5)
        raise AssertionError("should have timed out")


async def test_fallback_on_error_and_timeout() -> None:
    before = VOICE_FALLBACKS.labels("stt", "boom")._value.get()
    tr = await FallbackSTT([Boom(), Slow(), FakeSTT()], timeout_s=0.05).transcribe(  # type: ignore[list-item]
        b"hello", "en", "audio/wav"
    )
    assert tr.text == "hello" and tr.provider == "fake"
    assert VOICE_FALLBACKS.labels("stt", "boom")._value.get() == before + 1
    sp = await FallbackTTS([Boom(), FakeTTS()], timeout_s=1).synthesize("hi", "ta")  # type: ignore[list-item]
    assert sp.provider == "fake"
    with pytest.raises(VoiceError):
        await FallbackSTT([Boom()], timeout_s=1).transcribe(b"x", "ta", "audio/wav")  # type: ignore[list-item]


@pytest.fixture
def voice_local_app(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    monkeypatch.setenv("VOICE_LOCAL_FAKE", "1")
    root = Path(__file__).resolve().parents[2] / "infra" / "voice_local"
    monkeypatch.syspath_prepend(str(root))
    sys.modules.pop("server", None)
    return importlib.import_module("server").app


async def test_local_adapters_match_voice_local_contract(voice_local_app) -> None:  # type: ignore[no-untyped-def]
    transport = httpx.ASGITransport(app=voice_local_app)
    tr = await LocalSTT("http://voice-local", transport=transport).transcribe(
        "சரி".encode(), "ta", "audio/wav"
    )
    assert tr.text == "சரி" and tr.confidence == 0.9 and tr.provider == "local"
    sp = await LocalTTS("http://voice-local", transport=transport).synthesize("hi", "en", 0.8)
    assert sp.audio[:4] == b"RIFF"


async def test_nothing_heard_or_spoken_reaches_logs(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    secret_words = "my consumer number is 123456789012"
    await FallbackSTT([Boom(), FakeSTT()], 1).transcribe(  # type: ignore[list-item]
        secret_words.encode(), "en", "audio/wav"
    )
    await FallbackTTS([Boom(), FakeTTS()], 1).synthesize(secret_words, "en")  # type: ignore[list-item]
    assert "boom" in caplog.text  # the failure is logged...
    assert "123456789012" not in caplog.text and "consumer" not in caplog.text  # ...not content


def test_silent_wav_is_wav() -> None:
    assert silent_wav()[:4] == b"RIFF"
