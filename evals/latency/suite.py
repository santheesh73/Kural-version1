"""Latency: time to first spoken feedback and time to result, per skill and provider.

Measured in-process against the local eval site (no network, API or WebSocket hop), so
these are lower bounds for the executor + browser + voice adapters; the voice numbers
use whichever providers are configured (fake offline). ``scripts/bench_voice.py`` and a
real-device check remain the way to measure a deployed stack.

Pass bar: every run finishes as expected and the first thing the user hears arrives
within the 3-second silence budget (p95), the same budget as the engine's "still
working" heartbeat.

Per channel (v2): the time from the end of the user's turn to the first audio they get
back, built from the measured run plus each channel's own real work around it:

* **PWA**: STT + planner + run to first feedback + TTS. Target p95 < 1.5 s.
* **WhatsApp**: voice note → WAV (the real ffmpeg child) + STT + planner + run + TTS +
  WAV → OGG/Opus voice note (ffmpeg again). Target p95 < 6 s.
* **Phone**: the VAD's end-of-speech wait (``Vad.end_ms`` of silence, a fixed cost) +
  8 → 16 kHz WAV + STT + planner + run + TTS + μ-law frames. Target p95 < 2 s.

Network hops (provider webhooks, the media download, the phone media socket, WhatsApp's
own delivery) are not included: these are lower bounds.
"""

from __future__ import annotations

import statistics
import time
from typing import Any

from evals.dialect_set.scoring import load_manifest
from evals.dialect_set.suite import MANIFEST, practice_skills
from evals.flows import Flow, fixture_flows, practice_flows
from evals.harness import Keys, SuiteResult, eval_site, run_skill
from kural.planner.planner import KeywordPlanner, Planner
from kural.skills.catalog import to_catalog
from kural.voice.fakes import FakeSTT, FakeTTS
from kural.voice.interfaces import STT, TTS
from kural.voice.normalise import normalise

FIRST_FEEDBACK_BUDGET_MS = 3000
CHANNEL_BUDGET_MS = {"pwa": 1500, "whatsapp": 6000, "phone": 2000}
UTTERANCE = "என் கரண்ட் பில் எவ்வளவு"


def _stats(samples: list[float]) -> dict[str, float]:
    s = sorted(samples)
    if not s:
        return {}
    p95 = s[min(len(s) - 1, round(0.95 * (len(s) - 1)))]
    return {
        "n": len(s),
        "p50_ms": round(statistics.median(s) * 1000, 1),
        "p95_ms": round(p95 * 1000, 1),
        "max_ms": round(s[-1] * 1000, 1),
    }


def _providers(kind: str) -> tuple[STT, TTS, Planner, str]:
    if kind == "fake":
        return FakeSTT(), FakeTTS(), KeywordPlanner(), "fake/keyword"
    from kural.core.config import get_settings
    from kural.llm.factory import build_planner
    from kural.voice.factory import build_stt, build_tts

    st = get_settings()
    voice = f"{'+'.join(st.voice_stt_providers)}/{'+'.join(st.voice_tts_providers)}"
    label = f"{voice}/{st.planner_provider}"
    return build_stt(st), build_tts(st), build_planner(st), label


async def _timed(coro: Any) -> float:
    t0 = time.perf_counter()
    await coro
    return time.perf_counter() - t0


class _Channels:
    """Each channel's own work around a turn, measured with the real code paths."""

    def __init__(self, stt: STT, tts: TTS, planner: Planner, catalog: Any) -> None:
        self.stt, self.tts, self.planner, self.catalog = stt, tts, planner, catalog
        self.samples: dict[str, list[float]] = {c: [] for c in CHANNEL_BUDGET_MS}
        self.voice_note = b""

    async def setup(self) -> None:
        from kural.channels.whatsapp.media import to_voice_note

        # A real OGG/Opus voice note (what WhatsApp sends), made from the TTS audio.
        wav = (await self.tts.synthesize(UTTERANCE, "ta")).audio
        self.voice_note = (await to_voice_note(wav)).data

    async def _understand(self, audio: bytes) -> None:
        heard = await self.stt.transcribe(audio, "ta", "audio/wav")
        await self.planner.propose(normalise(heard.text or UTTERANCE), self.catalog)

    async def add(self, run_s: float, words: str) -> None:
        from kural.channels.phone.audio import Vad, read_wav, tts_to_frames, upsample_2x, wav_bytes
        from kural.channels.whatsapp.media import to_voice_note, to_wav

        reply = words or "சரி"
        # PWA: the client sends the recording as is.
        t = await _timed(self._understand(UTTERANCE.encode()))
        t += await _timed(self.tts.synthesize(reply, "ta"))
        self.samples["pwa"].append(t + run_s)

        # WhatsApp: decode the voice note, answer with a voice note.
        t0 = time.perf_counter()
        wav = await to_wav(self.voice_note)
        await self._understand(wav.data)
        spoken = await self.tts.synthesize(reply, "ta")
        await to_voice_note(spoken.audio)
        self.samples["whatsapp"].append(time.perf_counter() - t0 + run_s)

        # Phone: the VAD waits end_ms of silence before the turn ends at all.
        t0 = time.perf_counter()
        pcm8k, _ = read_wav(wav.data)
        await self._understand(wav_bytes(upsample_2x(pcm8k[::2]), 16000))
        spoken = await self.tts.synthesize(reply, "ta")
        tts_to_frames(spoken.audio)[:1]
        vad_wait = Vad().end_ms / 1000
        self.samples["phone"].append(time.perf_counter() - t0 + run_s + vad_wait)

    def result(self) -> tuple[dict[str, Any], list[str]]:
        out: dict[str, Any] = {}
        over: list[str] = []
        for c, budget in CHANNEL_BUDGET_MS.items():
            st = _stats(self.samples[c])
            out[c] = {**st, "budget_ms": budget}
            if not st or st["p95_ms"] > budget:
                over.append(c)
        return out, over


async def run_latency(n: int = 3, providers: str = "fake") -> SuiteResult:
    stt, tts, planner, label = _providers(providers)
    keys = Keys()
    per_skill: dict[str, dict[str, Any]] = {}
    failures: list[str] = []
    first_all: list[float] = []
    with eval_site() as port:
        flows: list[Flow] = practice_flows(port) + fixture_flows(port)
        # The planner sees the whole practice catalog, as in the dialect eval.
        catalog = to_catalog(practice_skills())
        chans = _Channels(stt, tts, planner, catalog)
        await chans.setup()
        for f in flows:
            results: list[float] = []
            firsts: list[float] = []
            for _ in range(n):
                run = await run_skill(f.skill, f.slots, keys, confirm=f.confirm, secrets=f.secrets)
                if run.result.outcome != "succeeded":
                    failures.append(f"{f.name}:{run.result.reason}")
                    continue
                results.append(run.ended - run.started)
                heard = run.first_feedback_s()
                if heard is not None:
                    # Add the time to synthesise that first line (what the user hears).
                    ev = next(
                        e
                        for e in run.channels.events
                        if e["type"] in ("progress.say", "result.ready")
                    )
                    words = (ev.get("say") or ev.get("speak") or {}).get("ta", "")
                    run_first = heard
                    heard += await _timed(tts.synthesize(words or "சரி", "ta"))
                    firsts.append(heard)
                    await chans.add(run_first, words)
            first_all += firsts
            per_skill[f.name] = {
                "time_to_result": _stats(results),
                "first_feedback": _stats(firsts),
            }
        # Planner and voice adapters on their own.
        utts = load_manifest(MANIFEST, set(catalog))[:60]
        plan_t = [await _timed(planner.propose(normalise(u.text), catalog)) for u in utts]
        audio = "என் கரண்ட் பில் எவ்வளவு".encode()
        stt_t = [await _timed(stt.transcribe(audio, "ta", "audio/webm")) for _ in range(10)]
        tts_t = [await _timed(tts.synthesize("உங்கள் மின் கட்டணம் ₹1,234.50", "ta")) for _ in range(10)]
    first = _stats(first_all)
    channels, over = chans.result()
    passed = (
        not failures and bool(first) and first["p95_ms"] <= FIRST_FEEDBACK_BUDGET_MS and not over
    )
    return SuiteResult(
        "latency",
        passed,
        {
            "providers": label,
            "runs_per_skill": n,
            "first_feedback": first,
            "first_feedback_budget_ms": FIRST_FEEDBACK_BUDGET_MS,
            "channels": channels,
            "channels_over_budget": over,
            "per_skill": per_skill,
            "planner": _stats(plan_t),
            "stt": _stats(stt_t),
            "tts": _stats(tts_t),
            "failures": failures,
        },
        notes=[
            "in-process lower bounds: no API/WebSocket/network hop",
            "per-channel times include the real ffmpeg, VAD wait and μ-law work",
        ],
    )
