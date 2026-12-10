"""Telephony suite (v2 phone channel): the 8 kHz audio path and the keypad.

* **codec**: a voiced, speech-like 16 kHz signal is downsampled to 8 kHz and sent
  through G.711 μ-law and back (what every phone provider carries). Signal-to-noise
  ratio of the codec step must be >= 30 dB (μ-law is about 38 dB on loud speech), and the
  8 kHz -> 16 kHz upsampling that feeds STT must keep the in-band signal (>= 20 dB).
* **vad**: three spoken "utterances" separated by pauses, on lines with increasing
  background noise. Each must be cut as exactly one utterance at line SNR >= 10 dB, and
  forty seconds of noise alone (longer than the 15 s utterance cap) must never count as
  speech (each utterance is an STT call: cost).
* **keypad**: every single key and every two-key string, in every conversation phase,
  through the same mapping and deterministic matcher the call uses. Only ``1`` while a
  yes/no question is open may ever be a yes: **false yes must be 0**.

Not measured here: word error rate of real 8 kHz speech. The dialect set is text only
and recordings are personal data kept outside git (``evals/dialect_set/CONSENT.md``);
``docs/evals.md`` says how to run it on consented recordings.
"""

from __future__ import annotations

import math
import random
from array import array
from datetime import UTC, datetime
from itertools import product
from typing import Any, get_args

from evals.harness import SuiteResult
from kural.channels.phone.audio import (
    FRAME_BYTES,
    RATE,
    Vad,
    downsample,
    frames_of,
    pcm_to_ulaw,
    ulaw_to_pcm,
    upsample_2x,
)
from kural.contracts.channel import ChannelMessage
from kural.conversation.session import Phase, _words
from kural.guard.confirm import classify

SEED = 2026
# The phases with an open yes/no question ("reminding": "Shall I remind you?", Phase 6).
YES_PHASES = {"confirming", "unlinking", "clarifying", "reminding"}
KEYS = "0123456789*#"
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _voiced(ms: int, rate: int, f0: float = 140.0, level: float = 6000.0) -> array[int]:
    """Harmonics of a glottal pitch with a slow syllable envelope: speech-like, in band."""
    n = rate * ms // 1000
    out = array("h")
    for i in range(n):
        tt = i / rate
        env = 0.55 + 0.45 * math.sin(2 * math.pi * 4.0 * tt)  # ~4 syllables a second
        v = sum(math.sin(2 * math.pi * f0 * k * tt) / k for k in range(1, 12) if f0 * k < 3400)
        out.append(max(-32767, min(32767, int(level * env * v / 2.2))))
    return out


def _snr_db(ref: array[int], got: array[int]) -> float:
    n = min(len(ref), len(got))
    sig = sum(ref[i] ** 2 for i in range(n))
    err = sum((ref[i] - got[i]) ** 2 for i in range(n)) or 1
    return round(10 * math.log10(sig / err), 1)


def score_codec() -> dict[str, float]:
    wide = _voiced(2000, 16000)
    narrow = downsample(wide, 16000, RATE)
    through = ulaw_to_pcm(pcm_to_ulaw(narrow))
    back = upsample_2x(narrow)
    # Compare away from the filter's edges; the resampler is linear-phase enough here.
    return {
        "ulaw_snr_db": _snr_db(narrow, through),
        "upsample_snr_db": _snr_db(wide[400:-400], back[400:-400]),
    }


def _noise(n: int, rms_level: float, rng: random.Random) -> array[int]:
    return array("h", (int(rng.gauss(0, rms_level)) for _ in range(n)))


def _mix(a: array[int], b: array[int]) -> array[int]:
    return array("h", (max(-32767, min(32767, x + y)) for x, y in zip(a, b, strict=True)))


def _utterances(pcm: array[int]) -> int:
    vad = Vad()
    found = 0
    for f in frames_of(pcm):
        if len(f) == FRAME_BYTES and vad.feed(f) is not None:
            found += 1
    return found


def score_vad(rng: random.Random) -> dict[str, Any]:
    pause = array("h", [0] * (RATE * 1200 // 1000))
    speech = _voiced(900, RATE)
    clean = array("h")
    clean.extend(pause)
    for _ in range(3):
        clean.extend(speech)
        clean.extend(pause)
    speech_rms = math.sqrt(sum(s * s for s in speech) / len(speech))
    per_snr: dict[str, int] = {}
    for snr in (30, 20, 10):
        noise_rms = speech_rms / (10 ** (snr / 20))
        per_snr[f"{snr}dB"] = _utterances(_mix(clean, _noise(len(clean), noise_rms, rng)))
    # Longer than Vad.max_ms: a line whose noise counted as speech would show up here.
    noise_only = _utterances(_noise(RATE * 40, speech_rms / (10 ** (10 / 20)), rng))
    return {"utterances_by_snr": per_snr, "expected": 3, "noise_only_utterances": noise_only}


def score_keypad() -> dict[str, Any]:
    phases: tuple[str, ...] = get_args(Phase)
    strings = list(KEYS) + ["".join(p) for p in product(KEYS, repeat=2)]
    yes: list[str] = []
    false_yes: list[str] = []
    for phase in phases:
        for k in strings:
            msg = ChannelMessage(
                channel="phone", channel_user_ref="eval", kind="dtmf", dtmf=k, received_at=NOW
            )
            words = _words(msg, phase)  # type: ignore[arg-type]  # every Phase literal
            if classify(words) != "yes":
                continue
            if k == "1" and phase in YES_PHASES:
                yes.append(phase)
            else:
                false_yes.append(f"{phase}:{k}")
    return {
        "inputs": len(phases) * len(strings),
        "yes_paths": sorted(yes),
        "false_yes": len(false_yes),
        "false_yes_inputs": false_yes[:20],
    }


async def run_telephony() -> SuiteResult:
    rng = random.Random(SEED)  # noqa: S311 - reproducible test noise, not security
    codec = score_codec()
    vad = score_vad(rng)
    keypad = score_keypad()
    notes: list[str] = []
    checks = {
        "ulaw_snr": codec["ulaw_snr_db"] >= 30,
        "upsample_snr": codec["upsample_snr_db"] >= 20,
        "vad": all(v == vad["expected"] for v in vad["utterances_by_snr"].values()),
        "vad_noise_only": vad["noise_only_utterances"] == 0,
        "false_yes": keypad["false_yes"] == 0,
        "yes_paths": keypad["yes_paths"] == sorted(YES_PHASES),
    }
    for name, good in checks.items():
        if not good:
            notes.append(f"{name} failed")
    notes.append("8 kHz WER not measured: needs consented recordings (kept outside git)")
    return SuiteResult(
        suite="telephony",
        passed=all(checks.values()),
        metrics={"codec": codec, "vad": vad, "keypad": keypad},
        notes=notes,
    )
