"""Languages suite (v2): Malayalam, Telugu, Kannada.

For every manifest line (``{ml,te,kn}.jsonl``, text only):

* **script detection**: a line in Malayalam/Telugu/Kannada script is recognised as that
  language (target 100%; Latin-letter lines are excluded, see ``score_language``);
* **gate**: while a language is not reviewed, a task in it never reaches the planner;
  the user is told it isn't ready yet (target 100%);
* **confirm detector, as shipped**: draft yes words are not accepted, draft no words
  decline; **false yes must be 0**;
* **confirm detector, if the drafts were approved**: the same lines against the draft
  word lists, so reviewers see precision/recall before approving. False yes must be 0
  here too, or the draft lists are wrong;
* **numerals**: native digits normalise to the right number (target 100%).

Pass bar: false yes = 0 in both modes, 100% script detection, 100% gating of
unreviewed languages, 100% numerals, at least ``MIN_LINES`` lines per language.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from evals.harness import SuiteResult
from kural.conversation.session import ConvState, _language_turn
from kural.core import languages
from kural.guard.confirm import BASE_ACCEPT, NEGATIONS, classify
from kural.voice.normalise import normalise

HERE = Path(__file__).resolve().parent
MIN_LINES = 90


def load(lang: str) -> list[dict[str, str]]:
    with (HERE / f"{lang}.jsonl").open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _confirm_scores(rows: list[dict[str, str]], accept: frozenset[str]) -> dict[str, Any]:
    tp = fp = fn = 0
    false_yes: list[str] = []
    no_ok = no_n = 0
    for r in rows:
        got = classify(r["text"], accept=accept, negations=NEGATIONS)
        if r["expect"] == "yes":
            tp += got == "yes"
            fn += got != "yes"
        elif got == "yes":
            fp += 1
            false_yes.append(r["id"])
        if r["expect"] == "no":
            no_n += 1
            no_ok += got == "no"
    return {
        "false_yes": fp,
        "false_yes_ids": false_yes,
        "yes_precision": round(tp / (tp + fp), 3) if tp + fp else None,
        "yes_recall": round(tp / (tp + fn), 3) if tp + fn else None,
        "no_recall": round(no_ok / no_n, 3) if no_n else None,
    }


def score_language(lang: languages.ExtraLang) -> dict[str, Any]:
    rows = load(lang)
    tasks = [r for r in rows if r["kind"] == "task"]
    confirms = [r for r in rows if r["kind"] == "confirm"]
    numbers = [r for r in rows if r["kind"] == "number"]
    # Latin-letter lines ("yes", "athe") are undetectable by design: Tamil is often typed
    # in Latin letters too, so Latin never switches the language.
    scripted = [r for r in rows if not r["text"].isascii()]
    detected = sum(languages.detect_script(r["text"]) == lang for r in scripted)
    available = languages.is_available(lang)
    gated = sum(_language_turn(r["text"], ConvState()) is not None for r in tasks)
    draft_accept = frozenset(BASE_ACCEPT | languages.catalogue(lang).yes)
    numerals = sum(r["expect"] in normalise(r["text"]).replace(" ", "") for r in numbers)
    return {
        "lines": len(rows),
        "available": available,
        "missing_reviews": len(languages.missing_reviews(lang)),
        "script_detection": round(detected / len(scripted), 3),
        "tasks_gated": round(gated / len(tasks), 3) if tasks else None,
        "confirm_shipped": _confirm_scores(
            confirms, frozenset(BASE_ACCEPT | languages.confirm_words()[0])
        ),
        "confirm_if_reviewed": _confirm_scores(confirms, draft_accept),
        "numerals": round(numerals / len(numbers), 3) if numbers else None,
    }


async def run_languages() -> SuiteResult:
    per: dict[str, Any] = {lang: score_language(lang) for lang in languages.EXTRA}
    notes: list[str] = []
    ok = True
    for lang, m in per.items():
        checks = {
            "lines": m["lines"] >= MIN_LINES,
            "script": m["script_detection"] == 1.0,
            # Unreviewed: every task is stopped before the planner. Reviewed: none is.
            "gate": m["tasks_gated"] == (0.0 if m["available"] else 1.0),
            "false_yes_shipped": m["confirm_shipped"]["false_yes"] == 0,
            "false_yes_if_reviewed": m["confirm_if_reviewed"]["false_yes"] == 0,
            "numerals": m["numerals"] == 1.0,
        }
        for name, good in checks.items():
            if not good:
                ok = False
                notes.append(f"{lang}: {name} failed")
        if not m["available"]:
            notes.append(
                f"{lang}: not available ({m['missing_reviews']} items await native review)"
            )
    headline = {
        "false_yes_total": sum(
            m["confirm_shipped"]["false_yes"] + m["confirm_if_reviewed"]["false_yes"]
            for m in per.values()
        ),
        "languages_available": sum(m["available"] for m in per.values()),
    }
    return SuiteResult("languages", ok, {**headline, "per_language": per}, notes)
