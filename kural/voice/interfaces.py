"""Speech interfaces. Audio and transcripts are personal data: adapters never log them,
never store them, and only the API process (never the executor) talks to providers.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

Lang = Literal["ta", "en"]

# Hard caps: a stuck microphone or hostile client can't run up provider cost or memory.
MAX_AUDIO_BYTES = 2 * 1024 * 1024  # ~60 s of 16 kHz 16-bit mono
MAX_TTS_CHARS = 500


class VoiceError(Exception):
    """A provider failed (network, timeout, bad response). Message is never user text."""


@dataclass(frozen=True)
class Transcript:
    text: str
    lang: Lang
    # None when the provider gives no confidence; the confirm matcher then treats a
    # spoken "yes" as unconfirmed-confidence (see kural/guard/confirm.py).
    confidence: float | None
    provider: str


@dataclass(frozen=True)
class Speech:
    audio: bytes
    content_type: str  # e.g. audio/wav
    provider: str


class STT(Protocol):
    name: str

    async def transcribe(self, audio: bytes, lang: Lang, content_type: str) -> Transcript: ...


class TTS(Protocol):
    name: str

    async def synthesize(self, text: str, lang: Lang, rate: float = 1.0) -> Speech: ...


def check_audio(audio: bytes) -> None:
    if not audio:
        raise ValueError("empty audio")
    if len(audio) > MAX_AUDIO_BYTES:
        raise ValueError("audio too long")


def check_rate(rate: float) -> float:
    # 0.5x..1.5x: slower is the common ask for elderly users; never absurd speeds.
    return min(1.5, max(0.5, rate))
