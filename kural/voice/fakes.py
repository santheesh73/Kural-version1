"""Offline fakes: the whole stack runs and is tested without audio or provider keys."""

from __future__ import annotations

import io
import struct
import wave

from kural.voice.interfaces import Lang, Speech, Transcript, check_audio, check_rate


class FakeSTT:
    """Treats the 'audio' bytes as UTF-8 text (the dev/text path). Confidence 0.95."""

    name = "fake"

    def __init__(self, confidence: float | None = 0.95) -> None:
        self.confidence = confidence

    async def transcribe(self, audio: bytes, lang: Lang, content_type: str) -> Transcript:
        check_audio(audio)
        return Transcript(audio.decode("utf-8", "replace"), lang, self.confidence, self.name)


def silent_wav(seconds: float = 0.2, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack("<h", 0) * int(seconds * rate))
    return buf.getvalue()


class FakeTTS:
    """Returns a short silent WAV; the spoken text is never echoed back in the audio."""

    name = "fake"

    def __init__(self) -> None:
        self.calls: list[tuple[str, Lang, float]] = []

    async def synthesize(self, text: str, lang: Lang, rate: float = 1.0) -> Speech:
        self.calls.append((text, lang, check_rate(rate)))
        return Speech(silent_wav(), "audio/wav", self.name)
