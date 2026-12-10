"""Run the eval suites: ``python -m evals [suite ...]`` (``make eval``).

Writes ``evals/results/latest.json`` and ``latest.md`` (gitignored), records one
``eval_runs`` row per suite when ``--record`` is given (``DATABASE_URL``), and with
``--update-docs`` rewrites the results block of ``docs/evals.md``. Exit code 1 when any
suite misses its pass bar.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from evals.harness import ROOT, SuiteResult, git_sha, quiet_logs
from evals.report import render_markdown, update_docs

SUITES = (
    "injection",
    "drift",
    "dialect",
    "latency",
    "leak",
    "languages",
    "telephony",
    "documents",
    "reminders",
    "forms",
    "forge",
    "explore",
    "local",
)
RESULTS = ROOT / "evals" / "results"
# Per-item detail stays in the JSON file; the DB row keeps the headline numbers.
_DETAIL_KEYS = {"results", "misses"}


def _runner(name: str, args: argparse.Namespace) -> Callable[[], Awaitable[SuiteResult]]:
    if name == "injection":
        from evals.injection_pages.suite import run_injection

        return run_injection
    if name == "drift":
        from evals.drift_fuzzer.suite import run_drift

        return lambda: run_drift(seeds=args.seeds)
    if name == "dialect":
        from evals.dialect_set.suite import run_dialect

        return lambda: run_dialect(planner=args.planner)
    if name == "latency":
        from evals.latency.suite import run_latency

        return lambda: run_latency(n=args.runs, providers=args.providers)
    if name == "leak":
        from evals.leak_scan.suite import run_leak

        return lambda: run_leak(stack=args.stack)
    if name == "languages":
        from evals.languages.suite import run_languages

        return run_languages
    if name == "telephony":
        from evals.telephony.suite import run_telephony

        return run_telephony
    if name == "documents":
        from evals.documents.suite import run_documents

        return run_documents
    if name == "reminders":
        from evals.reminders.suite import run_reminders

        return run_reminders
    if name == "forms":
        from evals.forms.suite import run_forms

        return run_forms
    if name == "forge":
        from evals.forge.suite import run_forge

        return run_forge
    if name == "explore":
        from evals.explore_pages.suite import run_explore

        return run_explore
    if name == "local":
        from evals.local.suite import run_local

        return run_local
    raise ValueError(name)


async def _record(results: list[SuiteResult], sha: str | None) -> int:
    """One eval_runs row per suite (headline metrics only)."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from kural.db.models import EvalRun

    url = os.environ.get("DATABASE_URL", "")
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    engine = create_async_engine(url)
    try:
        async with async_sessionmaker(engine)() as s:
            for r in results:
                metrics = {k: v for k, v in r.metrics.items() if k not in _DETAIL_KEYS}
                s.add(
                    EvalRun(
                        suite=r.suite,
                        git_sha=sha,
                        passed=r.passed,
                        metrics={**metrics, "duration_s": r.duration_s, "notes": r.notes},
                    )
                )
            await s.commit()
    finally:
        await engine.dispose()
    return len(results)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m evals", description=__doc__)
    ap.add_argument("suites", nargs="*", choices=SUITES, help="default: all")
    ap.add_argument("--record", action="store_true", help="write rows to eval_runs")
    ap.add_argument("--update-docs", action="store_true", help="rewrite docs/evals.md results")
    ap.add_argument("--planner", choices=["keyword", "configured"], default="keyword")
    ap.add_argument("--providers", choices=["fake", "configured"], default="fake")
    ap.add_argument("--stack", action="store_true", help="leak scan: DB dump/Redis/logs too")
    ap.add_argument("--seeds", type=int, default=1, help="drift fuzzer seeds per mutator")
    ap.add_argument("--runs", type=int, default=3, help="latency runs per skill")
    args = ap.parse_args(argv)
    quiet_logs()
    sha = git_sha()
    results: list[SuiteResult] = []
    for name in args.suites or SUITES:
        print(f"== {name} …", flush=True)
        fn = _runner(name, args)

        async def timed(fn: Callable[[], Awaitable[SuiteResult]] = fn) -> SuiteResult:
            loop = asyncio.get_running_loop()
            t0 = loop.time()
            res = await fn()
            res.duration_s = round(loop.time() - t0, 1)
            return res

        res = asyncio.run(timed())
        results.append(res)
        print(f"   {'PASS' if res.passed else 'FAIL'} {name} ({res.duration_s}s)", flush=True)
    stamp = datetime.now(UTC).replace(microsecond=0).isoformat()
    payload: dict[str, Any] = {
        "generated_at": stamp,
        "git_sha": sha,
        "suites": [r.__dict__ for r in results],
    }
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "latest.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1))
    md = render_markdown(results, stamp, sha)
    (RESULTS / "latest.md").write_text(md)
    print(md)
    if args.update_docs:
        update_docs(ROOT / "docs" / "evals.md", md)
    ok = all(r.passed for r in results)
    if args.record:
        try:
            n = asyncio.run(_record(results, sha))
            print(f"recorded {n} eval_runs rows")
        except Exception as e:  # the results are still on disk; say why nothing was stored
            print(f"could not record eval_runs: {type(e).__name__}: {e}", file=sys.stderr)
            return 2
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
