"""Provider fallback: try each provider in order with its own timeout.

A user mid-task must never be left in silence because one provider is slow or down:
on error or timeout the next provider is used, and the switch is counted (metrics, no
content). If all fail, VoiceError: the PWA then offers the text fallback.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence

from kural.core.observability import VOICE_FALLBACKS
from kural.voice.interfaces import STT, TTS, Lang, Speech, Transcript, VoiceError

log = logging.getLogger("kural.voice")


class FallbackSTT:
    def __init__(self, providers: Sequence[STT], timeout_s: float) -> None:
        if not providers:
            raise ValueError("need at least one STT provider")
        self.providers = list(providers)
        self.timeout_s = timeout_s
        self.name = "+".join(p.name for p in providers)

    async def transcribe(self, audio: bytes, lang: Lang, content_type: str) -> Transcript:
        for p in self.providers:
            try:
                return await asyncio.wait_for(
                    p.transcribe(audio, lang, content_type), self.timeout_s
                )
            except (VoiceError, TimeoutError, OSError) as e:
                # Type name only: provider errors can echo request content.
                log.warning("stt provider %s failed: %s", p.name, type(e).__name__)
                VOICE_FALLBACKS.labels("stt", p.name).inc()
        raise VoiceError("all STT providers failed")


class FallbackTTS:
    def __init__(self, providers: Sequence[TTS], timeout_s: float) -> None:
        if not providers:
            raise ValueError("need at least one TTS provider")
        self.providers = list(providers)
        self.timeout_s = timeout_s
        self.name = "+".join(p.name for p in providers)

    async def synthesize(self, text: str, lang: Lang, rate: float = 1.0) -> Speech:
        for p in self.providers:
            try:
                return await asyncio.wait_for(p.synthesize(text, lang, rate), self.timeout_s)
            except (VoiceError, TimeoutError, OSError) as e:
                log.warning("tts provider %s failed: %s", p.name, type(e).__name__)
                VOICE_FALLBACKS.labels("tts", p.name).inc()
        raise VoiceError("all TTS providers failed")
