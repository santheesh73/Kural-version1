"""User-study analysis: SUS scores, completion rates and Kural vs usual-method timings.

  python evals/user_study/analysis.py timing.csv sus.csv

Standard library only, so it runs anywhere the study data is kept (outside this repo).
With 5–10 testers, report counts and medians; p-values are indicative only.
"""

from __future__ import annotations

import csv
import itertools
import json
import statistics
import sys
from pathlib import Path
from typing import Any


def sus_score(answers: list[int]) -> float:
    """Standard SUS: odd items (answer - 1), even items (5 - answer), sum x 2.5."""
    if len(answers) != 10 or any(a not in (1, 2, 3, 4, 5) for a in answers):
        raise ValueError("SUS needs ten answers from 1 to 5")
    total = sum((a - 1) if i % 2 == 0 else (5 - a) for i, a in enumerate(answers))
    return total * 2.5


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if not r.get("participant", "").startswith("P00")]


def completion(rows: list[dict[str, str]]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for (task, cond), grp in itertools.groupby(
        sorted(rows, key=lambda r: (r["task"], r["condition"])),
        key=lambda r: (r["task"], r["condition"]),
    ):
        g = list(grp)
        out.setdefault(task, {})[cond] = round(
            sum(r["completed"].strip().lower() == "yes" for r in g) / len(g), 2
        )
    return out


def paired_seconds(rows: list[dict[str, str]], task: str) -> list[tuple[float, float]]:
    """(kural, usual) seconds for testers who completed the task both ways."""
    done = {
        (r["participant"], r["condition"]): float(r["seconds"])
        for r in rows
        if r["task"] == task and r["completed"].strip().lower() == "yes" and r["seconds"]
    }
    people = {p for p, _ in done}
    return [
        (done[(p, "kural")], done[(p, "screen_reader")])
        for p in sorted(people)
        if (p, "kural") in done and (p, "screen_reader") in done
    ]


def wilcoxon_exact(diffs: list[float]) -> tuple[float, float]:
    """Exact two-sided Wilcoxon signed-rank test (zeros dropped, average ranks for ties).
    Enumerates all sign patterns: fine for the small samples this kit is for."""
    d = [x for x in diffs if x != 0]
    n = len(d)
    if n == 0:
        return 0.0, 1.0
    if n > 20:
        raise ValueError("exact test is for small samples")
    order = sorted(range(n), key=lambda i: abs(d[i]))
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and abs(d[order[j + 1]]) == abs(d[order[i]]):
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    w_plus = sum(r for r, x in zip(ranks, d, strict=True) if x > 0)
    total = sum(ranks)
    observed = min(w_plus, total - w_plus)
    extreme = 0
    for signs in itertools.product((0, 1), repeat=n):
        w = sum(r for r, s in zip(ranks, signs, strict=True) if s)
        if min(w, total - w) <= observed + 1e-9:
            extreme += 1
    return w_plus, min(1.0, extreme / 2**n)


def summary(timing_csv: Path, sus_csv: Path | None = None) -> dict[str, Any]:
    rows = read_rows(timing_csv)
    tasks = sorted({r["task"] for r in rows})
    out: dict[str, Any] = {
        "participants": len({r["participant"] for r in rows}),
        "completion": completion(rows),
        "timing": {},
    }
    for t in tasks:
        pairs = paired_seconds(rows, t)
        if not pairs:
            continue
        diffs = [k - u for k, u in pairs]
        res: dict[str, Any] = {
            "pairs": len(pairs),
            "median_kural_s": statistics.median(k for k, _ in pairs),
            "median_usual_s": statistics.median(u for _, u in pairs),
            "median_difference_s": statistics.median(diffs),
        }
        if len(pairs) >= 6:
            w, p = wilcoxon_exact(diffs)
            res.update({"wilcoxon_w_plus": w, "p_two_sided": round(p, 4)})
        out["timing"][t] = res
    if sus_csv is not None:
        scores = [sus_score([int(r[f"q{i}"]) for i in range(1, 11)]) for r in read_rows(sus_csv)]
        if scores:
            out["sus"] = {
                "n": len(scores),
                "mean": round(statistics.mean(scores), 1),
                "min": min(scores),
                "max": max(scores),
            }
    return out


if __name__ == "__main__":
    args = [Path(a) for a in sys.argv[1:]]
    if not args:
        raise SystemExit(__doc__)
    print(json.dumps(summary(args[0], args[1] if len(args) > 1 else None), indent=2))
