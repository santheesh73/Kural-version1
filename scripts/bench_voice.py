"""Voice latency benchmark: STT and TTS round-trip times through the configured
provider chain (the same objects the API uses, fallback included).

  uv run python scripts/bench_voice.py                       # fake providers, offline
  VOICE_STT_PROVIDERS=sarvam SARVAM_API_KEY=... \\
    uv run python scripts/bench_voice.py --audio sample.wav -n 20

Prints JSON with p50/p95/max per kind. Targets (docs/architecture.md): STT p95 < 1.5 s,
TTS first audio p95 < 1.0 s. Nothing heard or spoken is printed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kural.voice.interfaces import STT, TTS, Lang

PHRASES: dict[Lang, list[str]] = {
    "ta": ["உங்கள் மின் கட்டணம் ₹1,234.50", "சரி, நிறுத்திவிட்டேன்."],
    "en": ["Your electricity bill is ₹1,234.50", "Okay, I have stopped."],
}


def summary(samples: list[float]) -> dict[str, float]:
    s = sorted(samples)
    p95 = s[min(len(s) - 1, round(0.95 * (len(s) - 1)))]
    return {
        "n": len(s),
        "p50_ms": round(statistics.median(s) * 1000, 1),
        "p95_ms": round(p95 * 1000, 1),
        "max_ms": round(s[-1] * 1000, 1),
    }


async def bench(
    stt: STT, tts: TTS, audio: bytes, ctype: str, lang: Lang, n: int
) -> dict[str, object]:
    stt_t: list[float] = []
    tts_t: list[float] = []
    for i in range(n):
        t0 = time.perf_counter()
        await stt.transcribe(audio, lang, ctype)
        stt_t.append(time.perf_counter() - t0)
        t0 = time.perf_counter()
        await tts.synthesize(PHRASES[lang][i % len(PHRASES[lang])], lang)
        tts_t.append(time.perf_counter() - t0)
    return {
        "stt": {"provider": stt.name, **summary(stt_t)},
        "tts": {"provider": tts.name, **summary(tts_t)},
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("-n", type=int, default=10)
    ap.add_argument("--lang", choices=["ta", "en"], default="ta")
    ap.add_argument("--audio", type=Path, help="WAV/WebM utterance (fake STT reads it as text)")
    args = ap.parse_args(argv)
    from kural.core.config import get_settings
    from kural.voice.factory import build_stt, build_tts

    st = get_settings()
    audio = args.audio.read_bytes() if args.audio else "என் கட்டணம் என்ன".encode()
    ctype = "audio/wav" if args.audio and args.audio.suffix == ".wav" else "audio/webm"
    out = asyncio.run(bench(build_stt(st), build_tts(st), audio, ctype, args.lang, args.n))
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
