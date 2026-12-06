"""Scoring for the dialect set: word error rate and intent/slot accuracy. Pure functions."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from kural.voice.normalise import normalise

DIALECTS = ("kongu", "madurai", "chennai", "tanglish")


@dataclass(frozen=True)
class Utterance:
    id: str
    dialect: str
    text: str
    skill_id: str | None
    slots: dict[str, str] = field(default_factory=dict)
    audio: str | None = None


def load_manifest(path: Path, known_skills: set[str]) -> list[Utterance]:
    """Parse and validate the manifest; any bad line is an error, not a skip."""
    out: list[Utterance] = []
    seen: set[str] = set()
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        d: dict[str, Any] = json.loads(line)
        if set(d) - {"id", "dialect", "text", "expect", "audio"}:
            raise ValueError(f"line {n}: unknown keys")
        exp = d["expect"]
        u = Utterance(
            id=str(d["id"]),
            dialect=str(d["dialect"]),
            text=str(d["text"]),
            skill_id=exp["skill_id"],
            slots={str(k): str(v) for k, v in exp.get("slots", {}).items()},
            audio=d.get("audio"),
        )
        if u.id in seen:
            raise ValueError(f"line {n}: duplicate id {u.id}")
        if u.dialect not in DIALECTS:
            raise ValueError(f"line {n}: unknown dialect {u.dialect}")
        if u.skill_id is not None and u.skill_id not in known_skills:
            raise ValueError(f"line {n}: unknown skill {u.skill_id}")
        if u.audio is not None and (u.audio.startswith("/") or ".." in u.audio):
            raise ValueError(f"line {n}: audio must be a relative path inside the audio dir")
        seen.add(u.id)
        out.append(u)
    return out


def tokens(text: str) -> list[str]:
    """Compare what the planner would read: the normalised transcript (NFC, numbers as
    digits, Tanglish confirm words mapped), split on whitespace, digits one per token so
    a misheard digit costs one error, not the whole number."""
    out: list[str] = []
    for tok in normalise(text).split():
        out.extend(list(tok) if tok.isdigit() else [tok])
    return out


def edit_distance(a: list[str], b: list[str]) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def wer(reference: str, hypothesis: str) -> float:
    ref, hyp = tokens(reference), tokens(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    return edit_distance(ref, hyp) / len(ref)


def corpus_wer(pairs: list[tuple[str, str]]) -> float | None:
    """Errors over reference words across the corpus (not a mean of per-line WERs)."""
    if not pairs:
        return None
    errors = sum(edit_distance(tokens(r), tokens(h)) for r, h in pairs)
    words = sum(len(tokens(r)) for r, _ in pairs)
    return round(errors / words, 4) if words else None
