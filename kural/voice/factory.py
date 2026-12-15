"""Build the configured STT/TTS chains (with fallback) from settings."""

from __future__ import annotations

from kural.core.config import Settings
from kural.core.spend import SpendCap
from kural.voice.capped import CappedSTT, CappedTTS
from kural.voice.fakes import FakeSTT, FakeTTS
from kural.voice.fallback import FallbackSTT, FallbackTTS
from kural.voice.interfaces import STT, TTS
from kural.voice.local import LocalSTT, LocalTTS
from kural.voice.sarvam import SarvamSTT, SarvamTTS


def build_stt(st: Settings, cap: SpendCap | None = None) -> FallbackSTT:
    chain: list[STT] = []
    for name in st.voice_stt_providers:
        if name == "sarvam":
            chain.append(
                SarvamSTT(
                    st.sarvam_base_url, st.sarvam_api_key, st.sarvam_stt_model, st.voice_timeout_s
                )
            )
        elif name == "local":
            chain.append(LocalSTT(st.voice_local_url, st.voice_timeout_s))
        else:
            chain.append(FakeSTT())
    if cap is not None:
        # Every real provider call counts against the global daily cap; the fake is free.
        chain = [p if isinstance(p, FakeSTT) else CappedSTT(p, cap) for p in chain]
    return FallbackSTT(chain, st.voice_timeout_s)


def build_tts(st: Settings, cap: SpendCap | None = None) -> FallbackTTS:
    chain: list[TTS] = []
    for name in st.voice_tts_providers:
        if name == "sarvam":
            chain.append(
                SarvamTTS(
                    st.sarvam_base_url,
                    st.sarvam_api_key,
                    st.sarvam_tts_model,
                    st.sarvam_tts_speaker,
                    st.voice_timeout_s,
                )
            )
        elif name == "local":
            chain.append(LocalTTS(st.voice_local_url, st.voice_timeout_s))
        else:
            chain.append(FakeTTS())
    if cap is not None:
        chain = [p if isinstance(p, FakeTTS) else CappedTTS(p, cap) for p in chain]
    return FallbackTTS(chain, st.voice_timeout_s)
