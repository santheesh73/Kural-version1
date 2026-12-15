"""Global daily spend caps (kural/core/spend.py): past a cap no provider is called, voice
falls back to the next provider and the planner to keywords."""

from __future__ import annotations

from typing import Any

import pytest

from kural.core.config import Settings
from kural.core.spend import SpendCap
from kural.llm.capped import CappedLLM
from kural.llm.factory import build_planner
from kural.planner.llm import FakeLLM, LLMError, ToolSpec
from kural.planner.planner import FallbackPlanner, KeywordPlanner, LLMPlanner
from kural.voice.capped import CappedSTT, CappedTTS
from kural.voice.factory import build_stt, build_tts
from kural.voice.fakes import FakeSTT, FakeTTS
from kural.voice.fallback import FallbackSTT, FallbackTTS
from kural.voice.interfaces import Lang, Transcript, VoiceError


class MemRedis:
    def __init__(self) -> None:
        self.n: dict[str, int] = {}
        self.ttl: dict[str, int] = {}

    async def incr(self, name: str) -> int:
        self.n[name] = self.n.get(name, 0) + 1
        return self.n[name]

    async def expire(self, name: str, time: int) -> bool:
        self.ttl[name] = time
        return True


class CountingSTT:
    name = "paid"

    def __init__(self) -> None:
        self.calls = 0

    async def transcribe(self, audio: bytes, lang: Lang, content_type: str) -> Transcript:
        self.calls += 1
        return Transcript(text="paid", lang=lang, confidence=1.0, provider="paid")


async def test_cap_counts_per_kind_and_refuses_past_the_limit() -> None:
    r = MemRedis()
    cap = SpendCap(r, {"stt": 2, "llm": 0})
    assert [await cap.take("stt") for _ in range(3)] == [True, True, False]
    # 0 = off: never refused, never counted.
    assert all([await cap.take("llm") for _ in range(5)])
    assert not any("llm" in k for k in r.n)
    # The day's key expires on its own.
    assert list(r.ttl.values()) == [2 * 86400]


async def test_stt_past_the_cap_falls_back_without_calling_the_paid_provider() -> None:
    cap = SpendCap(MemRedis(), {"stt": 1})
    paid = CountingSTT()
    chain = FallbackSTT([CappedSTT(paid, cap), FakeSTT()], 5)
    await chain.transcribe(b"x", "ta", "audio/wav")
    heard = await chain.transcribe(b"hello", "ta", "audio/wav")
    assert paid.calls == 1  # the second call never reached the paid provider
    assert heard.text != "paid"
    with pytest.raises(VoiceError):
        await FallbackSTT([CappedSTT(paid, cap)], 5).transcribe(b"x", "ta", "audio/wav")


async def test_tts_past_the_cap_raises_voice_error() -> None:
    cap = SpendCap(MemRedis(), {"tts": 1})
    tts = FallbackTTS([CappedTTS(FakeTTS(), cap)], 5)
    await tts.synthesize("வணக்கம்", "ta")
    with pytest.raises(VoiceError):
        await tts.synthesize("வணக்கம்", "ta")


async def test_llm_past_the_cap_falls_back_to_keywords() -> None:
    cap = SpendCap(MemRedis(), {"llm": 0})
    llm = FakeLLM({"skill_id": None})
    capped = CappedLLM(llm, SpendCap(MemRedis(), {"llm": 1}))
    tool = ToolSpec("t", "d", {"type": "object"})
    await capped.call_tool("s", "u", tool)
    with pytest.raises(LLMError):
        await capped.call_tool("s", "u", tool)
    assert len(llm.prompts) == 1
    planner = FallbackPlanner(LLMPlanner(capped), KeywordPlanner())
    # Raises nothing: the keyword planner answers.
    await planner.propose("my electricity bill", {})
    assert len(llm.prompts) == 1
    assert await cap.take("llm")


def test_factories_wrap_only_real_providers() -> None:
    cap = SpendCap(MemRedis(), {})
    s = Settings(
        voice_stt_providers=["local", "fake"],
        voice_tts_providers=["fake"],
        planner_provider="ollama",
        llm_base_url="http://ollama:11434",
        llm_model="m",
    )
    stt = build_stt(s, cap)
    assert isinstance(stt.providers[0], CappedSTT) and isinstance(stt.providers[1], FakeSTT)
    assert isinstance(build_tts(s, cap).providers[0], FakeTTS)
    planner: Any = build_planner(s, cap)
    assert isinstance(planner._primary, LLMPlanner)
    assert isinstance(planner._primary._llm, CappedLLM)
    # Without a cap (scripts, evals) nothing is wrapped.
    assert not isinstance(build_stt(s).providers[0], CappedSTT)
