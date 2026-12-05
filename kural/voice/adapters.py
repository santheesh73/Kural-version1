"""STT/TTS interfaces with offline fakes. Real providers are TODO stubs."""

from __future__ import annotations

from typing import Literal, Protocol

Lang = Literal["ta", "en"]


class STT(Protocol):
    def transcribe(self, audio: bytes, lang: Lang) -> str: ...


class TTS(Protocol):
    def synthesize(self, text: str, lang: Lang, rate: float = 1.0) -> bytes: ...


class FakeSTT:
    """Treats the 'audio' bytes as UTF-8 text — lets the whole slice run without audio."""

    def transcribe(self, audio: bytes, lang: Lang) -> str:
        return audio.decode("utf-8")


class FakeTTS:
    def synthesize(self, text: str, lang: Lang, rate: float = 1.0) -> bytes:
        return f"[{lang}@{rate}] {text}".encode()


class ProviderSTT:
    def transcribe(self, audio: bytes, lang: Lang) -> str:
        raise NotImplementedError("TODO: real Tamil/English STT provider")


class ProviderTTS:
    def synthesize(self, text: str, lang: Lang, rate: float = 1.0) -> bytes:
        raise NotImplementedError("TODO: real TTS provider")
