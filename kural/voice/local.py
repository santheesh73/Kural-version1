"""Adapters for the optional self-hosted ``voice-local`` container (IndicConformer STT +
Indic Parler-TTS, see infra/voice_local/). The contract is ours:

  POST /v1/stt?lang=ta|en   body = raw audio, Content-Type = its type
       -> {"text": str, "confidence": float|null}
  POST /v1/tts              {"text", "lang", "rate"} -> audio/wav bytes

Runs on the internal network only; no key, no egress, so audio never leaves the host.
"""

from __future__ import annotations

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


class _Base:
    name = "local"

    def __init__(self, base_url: str, timeout_s: float = 10.0, transport: Any = None) -> None:
        self.base_url = base_url
        self.timeout_s = timeout_s
        self.transport = transport

    async def _post(self, path: str, **kw: Any) -> httpx.Response:
        try:
            async with egress_client(
                base_url=self.base_url, timeout=self.timeout_s, transport=self.transport
            ) as c:
                r = await c.post(path, **kw)
        except httpx.HTTPError as e:
            raise VoiceError(f"voice-local transport error: {type(e).__name__}") from e
        if r.status_code != 200:
            raise VoiceError(f"voice-local http {r.status_code}")
        return r


class LocalSTT(_Base):
    async def transcribe(self, audio: bytes, lang: Lang, content_type: str) -> Transcript:
        check_audio(audio)
        t0 = time.perf_counter()
        r = await self._post(
            "/v1/stt", params={"lang": lang}, content=audio, headers={"content-type": content_type}
        )
        VOICE_SECONDS.labels("stt", self.name).observe(time.perf_counter() - t0)
        try:
            data = r.json()
            text, conf = data["text"], data.get("confidence")
        except (ValueError, KeyError, TypeError) as e:
            raise VoiceError("voice-local stt: bad response") from e
        if not isinstance(text, str) or not (conf is None or isinstance(conf, (int, float))):
            raise VoiceError("voice-local stt: bad response")
        return Transcript(text, lang, None if conf is None else float(conf), self.name)


class LocalTTS(_Base):
    async def synthesize(self, text: str, lang: Lang, rate: float = 1.0) -> Speech:
        if not text.strip() or len(text) > MAX_TTS_CHARS:
            raise ValueError("tts text empty or too long")
        t0 = time.perf_counter()
        r = await self._post("/v1/tts", json={"text": text, "lang": lang, "rate": check_rate(rate)})
        VOICE_SECONDS.labels("tts", self.name).observe(time.perf_counter() - t0)
        if r.content[:4] != b"RIFF":
            raise VoiceError("voice-local tts: not WAV")
        return Speech(r.content, "audio/wav", self.name)
