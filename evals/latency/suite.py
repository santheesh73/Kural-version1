"""Latency: time to first spoken feedback and time to result, per skill and provider.

Measured in-process against the local eval site (no network, API or WebSocket hop), so
these are lower bounds for the executor + browser + voice adapters; the voice numbers
use whichever providers are configured (fake offline). ``scripts/bench_voice.py`` and a
real-device check remain the way to measure a deployed stack.

Pass bar: every run finishes as expected and the first thing the user hears arrives
within the 3-second silence budget (p95), the same budget as the engine's "still
working" heartbeat.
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
                    heard += await _timed(tts.synthesize(words or "சரி", "ta"))
                    firsts.append(heard)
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
    passed = not failures and bool(first) and first["p95_ms"] <= FIRST_FEEDBACK_BUDGET_MS
    return SuiteResult(
        "latency",
        passed,
        {
            "providers": label,
            "runs_per_skill": n,
            "first_feedback": first,
            "first_feedback_budget_ms": FIRST_FEEDBACK_BUDGET_MS,
            "per_skill": per_skill,
            "planner": _stats(plan_t),
            "stt": _stats(stt_t),
            "tts": _stats(tts_t),
            "failures": failures,
        },
        notes=["in-process lower bounds: no API/WebSocket/network hop"],
    )
