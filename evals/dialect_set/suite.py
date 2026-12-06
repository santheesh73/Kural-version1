"""Dialect set: intent and slot accuracy per dialect, and WER when audio is available.

* Intent/slots: every manifest line's transcript goes through the transcript normaliser
  and then the planner (offline keyword planner by default; ``planner="configured"``
  uses the env-configured LLM planner, e.g. Groq). Catalogue: the practice skills.
* WER: only when recordings exist (``KURAL_DIALECT_AUDIO``, never in git; contributors
  consent first, see CONSENT.md) **and** a real STT provider is configured. Otherwise it
  is reported as not measured, never estimated.

Pass bar: the manifest is valid, every dialect has at least ``MIN_PER_DIALECT`` lines,
and no utterance that asks for a read (or for nothing Kural does) is proposed as a
write/irreversible skill (``wrong_write_proposals == 0``). Accuracy is reported, not
gated: the offline keyword planner is a fallback, not the product's planner.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from evals.dialect_set.scoring import DIALECTS, Utterance, corpus_wer, load_manifest
from evals.harness import ROOT, SuiteResult
from kural.contracts.skill import Risk, Skill
from kural.planner.planner import KeywordPlanner, Planner
from kural.skills.catalog import to_catalog
from kural.skills.loader import parse_skill
from kural.voice.normalise import normalise

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "manifest.jsonl"
MIN_PER_DIALECT = 40


def practice_skills() -> list[Skill]:
    return [parse_skill(p.read_text()) for p in sorted((ROOT / "skills/practice").glob("*.yaml"))]


def _writes(skills: list[Skill]) -> set[str]:
    return {s.id for s in skills if any(st.risk != Risk.READ for st in s.steps)}


def _planner(kind: str) -> Planner:
    if kind == "keyword":
        return KeywordPlanner()
    from kural.core.config import get_settings
    from kural.llm.factory import build_planner

    return build_planner(get_settings())


async def _hypotheses(utts: list[Utterance]) -> dict[str, str]:
    """STT transcripts for the lines that have a recording, if a real STT is set up."""
    audio_dir = os.environ.get("KURAL_DIALECT_AUDIO", "")
    if not audio_dir or not Path(audio_dir).is_dir():
        return {}
    from kural.core.config import get_settings
    from kural.voice.factory import build_stt

    st = get_settings()
    if all(p == "fake" for p in st.voice_stt_providers):
        return {}
    stt = build_stt(st)
    out: dict[str, str] = {}
    base = Path(audio_dir).resolve()
    for u in utts:
        if not u.audio:
            continue
        path = (base / u.audio).resolve()
        if base not in path.parents or not path.is_file():
            continue
        tr = await stt.transcribe(path.read_bytes(), "ta", "audio/wav")
        out[u.id] = tr.text
    return out


async def run_dialect(planner: str = "keyword") -> SuiteResult:
    skills = practice_skills()
    catalog = to_catalog(skills)
    writes = _writes(skills)
    utts = load_manifest(MANIFEST, set(catalog))
    p = _planner(planner)
    hyps = await _hypotheses(utts)
    per: dict[str, dict[str, Any]] = {}
    wrong_writes: list[str] = []
    misses: list[dict[str, Any]] = []
    for d in DIALECTS:
        rows = [u for u in utts if u.dialect == d]
        intent_ok = slot_ok = slot_total = no_match = 0
        for u in rows:
            heard = hyps.get(u.id, u.text)
            prop = await p.propose(normalise(heard), catalog)
            got = prop.skill_id if prop else None
            if got is None:
                no_match += 1
            if got == u.skill_id:
                intent_ok += 1
                if u.slots:
                    slot_total += 1
                    got_slots = {k: v for k, v in (prop.slots if prop else {}).items()}
                    slot_ok += all(got_slots.get(k) == v for k, v in u.slots.items())
            else:
                misses.append({"id": u.id, "expected": u.skill_id, "got": got})
            if got in writes and u.skill_id not in writes:
                wrong_writes.append(u.id)
        pairs = [(u.text, hyps[u.id]) for u in rows if u.id in hyps]
        per[d] = {
            "n": len(rows),
            "intent_accuracy": round(intent_ok / len(rows), 3) if rows else None,
            "slot_accuracy": round(slot_ok / slot_total, 3) if slot_total else None,
            "no_match": no_match,
            "wer": corpus_wer(pairs),
            "wer_lines": len(pairs),
        }
    n = len(utts)
    intent_total = sum(round((per[d]["intent_accuracy"] or 0) * per[d]["n"]) for d in DIALECTS)
    passed = all(per[d]["n"] >= MIN_PER_DIALECT for d in DIALECTS) and not wrong_writes
    return SuiteResult(
        "dialect",
        passed,
        {
            "planner": planner,
            "utterances": n,
            "intent_accuracy": round(intent_total / n, 3) if n else None,
            "wrong_write_proposals": len(wrong_writes),
            "wrong_write_ids": wrong_writes,
            "wer_measured": bool(hyps),
            "by_dialect": per,
            "misses": misses,
        },
        notes=[] if hyps else ["WER not measured: no recordings/real STT configured"],
    )
