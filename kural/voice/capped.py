"""STT/TTS wrappers that take a unit from the global daily cap (``kural.core.spend``)
before each provider call. Past the cap they raise ``VoiceError``, which the fallback
chain treats like a provider outage."""

from __future__ import annotations

from kural.core.spend import SpendCap
from kural.voice.interfaces import STT, TTS, Lang, Speech, Transcript, VoiceError


class CappedSTT:
    def __init__(self, inner: STT, cap: SpendCap) -> None:
        self.inner, self.cap, self.name = inner, cap, inner.name

    async def transcribe(self, audio: bytes, lang: Lang, content_type: str) -> Transcript:
        if not await self.cap.take("stt"):
            raise VoiceError("daily STT cap reached")
        return await self.inner.transcribe(audio, lang, content_type)


class CappedTTS:
    def __init__(self, inner: TTS, cap: SpendCap) -> None:
        self.inner, self.cap, self.name = inner, cap, inner.name

    async def synthesize(self, text: str, lang: Lang, rate: float = 1.0) -> Speech:
        if not await self.cap.take("tts"):
            raise VoiceError("daily TTS cap reached")
        return await self.inner.synthesize(text, lang, rate)
