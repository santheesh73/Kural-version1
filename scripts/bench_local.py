"""Local-mode benchmark: how fast is Kural on this machine with the providers it is
configured for? Measures the four model stages a turn can touch, one by one:

* planner: utterance -> {skill_id, slots} over the practice catalog
* stt / tts: through the configured provider chain (the same objects the API uses)
* ocr: the practice scanned letter (Tesseract) and the practice bill PDF (text layer)

  make bench-local                                  # whatever .env configures
  KURAL_PROFILE=local PLANNER_PROVIDER=ollama LLM_BASE_URL=http://localhost:11434 \\
    LLM_MODEL=<model> VOICE_STT_PROVIDERS=local VOICE_TTS_PROVIDERS=local \\
    VOICE_LOCAL_URL=http://localhost:8090 uv run python scripts/bench_local.py -n 10

It runs the same start-up self-check as the API (kural.core.profile.self_check), so in
the local profile a cloud provider stops it before anything is measured, and every HTTP
call goes through the egress guard. Prints JSON with p50/p95/max per stage plus the
CPU count and model, for the hardware table in docs/local-mode.md. Nothing heard,
planned or read is printed: only timings and provider names.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import statistics
import sys
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

UTTERANCES = [
    "என் மின் கட்டணம் எவ்வளவு",
    "what is my electricity bill",
    "download my bill",
    "is my login working",
]
DOCS = ROOT / "practice_site" / "documents"

if TYPE_CHECKING:
    from kural.documents.sniff import Kind


def summary(samples: list[float]) -> dict[str, float]:
    s = sorted(samples)
    p95 = s[min(len(s) - 1, round(0.95 * (len(s) - 1)))]
    return {
        "n": len(s),
        "p50_ms": round(statistics.median(s) * 1000, 1),
        "p95_ms": round(p95 * 1000, 1),
        "max_ms": round(s[-1] * 1000, 1),
    }


async def timed(n: int, step: Callable[[int], Awaitable[object]]) -> dict[str, float]:
    out: list[float] = []
    for i in range(n):
        t0 = time.perf_counter()
        await step(i)
        out.append(time.perf_counter() - t0)
    return summary(out)


def cpu_model() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or platform.machine()


def _reader(data: bytes, kind: Kind) -> Callable[[int], Awaitable[object]]:
    from kural.documents.extract import extract

    def step(_: int) -> Awaitable[object]:
        return extract(data, kind, max_pages=10, timeout_s=120)

    return step


async def bench(n: int, stages: set[str], audio: bytes | None = None) -> dict[str, object]:
    from kural.core.config import get_settings
    from kural.core.profile import self_check
    from kural.documents.sniff import sniff
    from kural.llm.factory import build_planner
    from kural.skills.catalog import to_catalog
    from kural.skills.loader import parse_skill
    from kural.voice.factory import build_stt, build_tts

    st = get_settings()
    providers = self_check(st)  # refuses a cloud provider in the local profile
    out: dict[str, object] = {
        "profile": st.kural_profile,
        "providers": providers,
        "cpus": os.cpu_count(),
        "cpu": cpu_model(),
    }
    if "planner" in stages:
        paths = sorted((ROOT / "skills" / "practice").glob("*.yaml"))
        catalog = to_catalog(parse_skill(p.read_text()) for p in paths)
        planner = build_planner(st)
        out["planner"] = await timed(
            n, lambda i: planner.propose(UTTERANCES[i % len(UTTERANCES)], catalog)
        )
    if "voice" in stages:
        stt, tts = build_stt(st), build_tts(st)
        # Fake STT reads the bytes as text; pass --audio (a WAV) for a real model.
        clip = audio or UTTERANCES[0].encode()
        out["stt"] = {
            "provider": stt.name,
            **await timed(n, lambda i: stt.transcribe(clip, "ta", "audio/wav")),
        }
        out["tts"] = {
            "provider": tts.name,
            **await timed(n, lambda i: tts.synthesize("உங்கள் கட்டணம் ₹1,234.50", "ta")),
        }
    if "ocr" in stages:
        for name in ("letter.png", "bill.pdf"):
            data = (DOCS / name).read_bytes()
            kind = sniff(data)
            out[f"ocr_{name}"] = await timed(max(1, n // 2), _reader(data, kind))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("-n", type=int, default=10)
    ap.add_argument(
        "--stages", default="planner,voice,ocr", help="comma list of planner, voice, ocr"
    )
    ap.add_argument("--audio", type=Path, help="a WAV utterance for a real STT model")
    args = ap.parse_args(argv)
    audio = args.audio.read_bytes() if args.audio else None
    out = asyncio.run(bench(args.n, set(args.stages.split(",")), audio))
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
