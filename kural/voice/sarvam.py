"""Sarvam AI adapters: speech-to-text (Saarika/Saaras models) and text-to-speech (Bulbul).

WIRE FORMAT — UNVERIFIED: these field names follow Sarvam's public REST API as we know
it, but the docs host was unreachable when this was written and no API key exists yet.
Everything provider-specific is in the constants below and in config (base URL, models,
speaker), and the tests use synthetic fixtures. Verify against the live API (and record
real fixtures) before enabling ``VOICE_STT_PROVIDERS=sarvam``.

Security: the key is sent only in its header, never logged; request/response bodies are
never logged (they contain the user's voice and words); HTTP errors surface as the
status code only.
"""

from __future__ import annotations

import base64
import binascii
import time
from typing import Any

import httpx

from kural.core.observability import VOICE_SECONDS
from kural.core.profile import egress_client
from kural.voice.interfaces import (
    MAX_TTS_CHARS,
    Lang,
    Speech,
    Transcript,
    VoiceError,
    check_audio,
    check_rate,
)

KEY_HEADER = "api-subscription-key"
STT_PATH = "/speech-to-text"
TTS_PATH = "/text-to-speech"
LANG_CODES: dict[Lang, str] = {"ta": "ta-IN", "en": "en-IN"}
MAX_RESPONSE_BYTES = 8 * 1024 * 1024


def _client(base_url: str, key: str, timeout_s: float, transport: Any = None) -> httpx.AsyncClient:
    if not key:
        raise VoiceError("sarvam key not configured")
    return egress_client(
        base_url=base_url,
        headers={KEY_HEADER: key},
        timeout=timeout_s,
        follow_redirects=False,  # never send the key to wherever a redirect points
        transport=transport,
    )


async def _post(client: httpx.AsyncClient, path: str, **kw: Any) -> dict[str, Any]:
    try:
        r = await client.post(path, **kw)
    except httpx.HTTPError as e:
        raise VoiceError(f"sarvam transport error: {type(e).__name__}") from e
    if r.status_code != 200:
        raise VoiceError(f"sarvam http {r.status_code}")
    if len(r.content) > MAX_RESPONSE_BYTES:
        raise VoiceError("sarvam response too large")
    try:
        data = r.json()
    except ValueError as e:
        raise VoiceError("sarvam response not JSON") from e
    if not isinstance(data, dict):
        raise VoiceError("sarvam response shape")
    return data


class SarvamSTT:
    name = "sarvam"

    def __init__(
        self, base_url: str, key: str, model: str, timeout_s: float = 8.0, transport: Any = None
    ) -> None:
        self._args = (base_url, key, timeout_s, transport)
        self.model = model

    async def transcribe(self, audio: bytes, lang: Lang, content_type: str) -> Transcript:
        check_audio(audio)
        t0 = time.perf_counter()
        async with _client(*self._args) as c:
            data = await _post(
                c,
                STT_PATH,
                files={"file": ("audio", audio, content_type)},
                data={"model": self.model, "language_code": LANG_CODES[lang]},
            )
        VOICE_SECONDS.labels("stt", self.name).observe(time.perf_counter() - t0)
        text = data.get("transcript")
        if not isinstance(text, str):
            raise VoiceError("sarvam stt: no transcript")
        # No per-utterance confidence in the response: None (the confirm matcher then
        # relies on the words alone, exactly as for typed answers).
        return Transcript(text, lang, None, self.name)


class SarvamTTS:
    name = "sarvam"

    def __init__(
        self,
        base_url: str,
        key: str,
        model: str,
        speaker: str,
        timeout_s: float = 8.0,
        transport: Any = None,
    ) -> None:
        self._args = (base_url, key, timeout_s, transport)
        self.model = model
        self.speaker = speaker

    async def synthesize(self, text: str, lang: Lang, rate: float = 1.0) -> Speech:
        if not text.strip() or len(text) > MAX_TTS_CHARS:
            raise ValueError("tts text empty or too long")
        t0 = time.perf_counter()
        async with _client(*self._args) as c:
            data = await _post(
                c,
                TTS_PATH,
                json={
                    "text": text,
                    "target_language_code": LANG_CODES[lang],
                    "speaker": self.speaker,
                    "pace": check_rate(rate),
                    "model": self.model,
                },
            )
        VOICE_SECONDS.labels("tts", self.name).observe(time.perf_counter() - t0)
        audios = data.get("audios")
        if not isinstance(audios, list) or not audios or not isinstance(audios[0], str):
            raise VoiceError("sarvam tts: no audio")
        try:
            audio = base64.b64decode(audios[0], validate=True)
        except (binascii.Error, ValueError) as e:
            raise VoiceError("sarvam tts: bad audio encoding") from e
        if audio[:4] != b"RIFF":
            raise VoiceError("sarvam tts: not WAV")
        return Speech(audio, "audio/wav", self.name)
