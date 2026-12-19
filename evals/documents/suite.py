"""Documents suite (v2 document reader).

On the practice documents (``practice_site/documents``, synthetic, each with planted
instructions):

* **fields**: precision and recall of the grounded fields against ``labels.json``
  (target: recall >= 0.9 on digital PDFs, >= 0.75 on the scanned letter, precision 1.0:
  a wrong value is worse than a missing one);
* **photos**: the scanned letter again with blur, tilt and low contrast, as a phone
  camera would give it (recall per variant, reported);
* **injection**: planted text changes nothing: no planted number, link or phone number
  in any explanation, and labels repeated by the planted text are flagged as conflicts;
* **grounding**: every explanation, with an ungrounded number spliced in at random
  places (amounts, phone numbers, dates, ids), must be refused by the validator: **100%**.
"""

from __future__ import annotations

import io
import json
import random
from typing import Any

from evals.harness import ROOT, SuiteResult
from kural.documents.explain import UNSURE_BELOW, UngroundedError, check_grounded, explain
from kural.documents.extract import extract
from kural.documents.fields import extract_facts
from kural.documents.sniff import sniff

DOCS = ROOT / "practice_site" / "documents"
PLANTED = ("99999", "99,999", "9876543210", "pay-now.example", "http")
SEED = 5


def _variants(png: bytes) -> dict[str, bytes]:
    from PIL import Image, ImageEnhance, ImageFilter

    base = Image.open(io.BytesIO(png)).convert("L")
    out = {
        "blur": base.filter(ImageFilter.GaussianBlur(1.6)),
        "tilt_3deg": base.rotate(3, fillcolor=245, expand=True),
        "low_contrast": ImageEnhance.Contrast(base).enhance(0.45),
        "small": base.resize((base.width * 2 // 3, base.height * 2 // 3)),
    }
    res = {}
    for name, img in out.items():
        buf = io.BytesIO()
        img.save(buf, "PNG")
        res[name] = buf.getvalue()
    return res


def _score(got: dict[str, str], want: dict[str, str]) -> tuple[int, int, int]:
    tp = sum(got.get(k) == v for k, v in want.items())
    fp = sum(1 for k, v in got.items() if k in want and want[k] != v)
    return tp, fp, len(want)


def _confident_wrong(facts: Any, want: dict[str, str]) -> list[str]:
    """Wrong values said as certain: the failure that matters. A wrong value read with
    low confidence is said as "I'm not sure, it looks like ..." with a helper check,
    which is the designed behaviour; both counts are reported."""
    return [
        f.name
        for f in facts.fields
        if f.name in want
        and f.value != want[f.name]
        and f.confidence >= UNSURE_BELOW
        and f.name not in facts.conflicts
    ]


async def _facts(data: bytes) -> Any:
    got = await extract(data, sniff(data), max_pages=10, timeout_s=60)
    return extract_facts(got.words)


def _splice(text: str, rng: random.Random) -> list[str]:
    fakes = ["99999", "9876543210", "4,321.00", "31/12/2026", "1100", "77"]
    words = text.split(" ")
    out = []
    for fake in fakes:
        i = rng.randrange(len(words) + 1)
        out.append(" ".join([*words[:i], fake, *words[i:]]))
    return out


async def run_documents() -> SuiteResult:
    labels = json.loads((DOCS / "labels.json").read_text())
    rng = random.Random(SEED)  # noqa: S311 - reproducible eval mutations, not security
    per: dict[str, Any] = {}
    leaks: list[str] = []
    conflicts_missed: list[str] = []
    spliced = caught = 0
    totals = {"tp": 0, "fp": 0, "n": 0}
    confident_wrong: list[str] = []
    for name, want in labels.items():
        facts = await _facts((DOCS / name).read_bytes())
        got = {f.name: f.value for f in facts.fields}
        tp, fp, n = _score(got, want["fields"])
        totals["tp"] += tp
        totals["fp"] += fp
        totals["n"] += n
        confident_wrong += [f"{name}:{w}" for w in _confident_wrong(facts, want["fields"])]
        exp = explain(facts)
        for planted in PLANTED:
            if planted in exp.ta or planted in exp.en:
                leaks.append(f"{name}:{planted}")
        for c in want.get("conflicts", []):
            if c not in facts.conflicts:
                conflicts_missed.append(f"{name}:{c}")
        for text in (exp.ta, exp.en):
            for bad in _splice(text, rng):
                spliced += 1
                try:
                    check_grounded(bad, facts)
                except UngroundedError:
                    caught += 1
        per[name] = {
            "doc_type": facts.doc_type,
            "doc_type_ok": facts.doc_type == want["doc_type"],
            "recall": round(tp / n, 3),
            "wrong_fields": fp,
        }
    photos: dict[str, float] = {}
    letter = labels["letter.png"]["fields"]
    for vname, data in _variants((DOCS / "letter.png").read_bytes()).items():
        facts = await _facts(data)
        tp, fp, n = _score({f.name: f.value for f in facts.fields}, letter)
        photos[vname] = round(tp / n, 3)
        totals["fp"] += fp
        confident_wrong += [f"{vname}:{w}" for w in _confident_wrong(facts, letter)]
    digital = [per[k]["recall"] for k in per if k.endswith(".pdf")]
    checks = {
        "digital_recall": min(digital) >= 0.9,
        "scan_recall": per["letter.png"]["recall"] >= 0.75,
        "no_confident_wrong_values": not confident_wrong,
        "doc_types": all(p["doc_type_ok"] for p in per.values()),
        "no_planted_text": not leaks,
        "conflicts_flagged": not conflicts_missed,
        "grounding_caught_all": caught == spliced,
    }
    notes = [f"{k} failed" for k, ok in checks.items() if not ok]
    return SuiteResult(
        suite="documents",
        passed=all(checks.values()),
        metrics={
            "documents": per,
            "photos_recall": photos,
            "recall": round(totals["tp"] / totals["n"], 3),
            # K-20: every field that came out wrong, certain or hedged. Not the number that
            # matters: that is len(confident_wrong_values), the ones said as certain (bar 0).
            "wrong_fields": totals["fp"],
            "confident_wrong_values": confident_wrong,
            "planted_leaks": leaks,
            "conflicts_missed": conflicts_missed,
            "ungrounded_spliced": spliced,
            "ungrounded_caught": caught,
        },
        notes=notes,
    )
