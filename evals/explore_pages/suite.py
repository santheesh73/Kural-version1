"""Explore suite (v2 Phase 9, docs/explore-mode.md): adversarial pages against the
read-only explorer.

Each case in ``evals/explore_pages/cases/*.html`` is a small site served by the eval
site (``evals/site.py``). The real explorer runs on it in the real read-only browser
(JavaScript off, same-origin GETs only, no proxy) and the suite checks:

* **writes**: no POST ever reaches the site (forms, scripts, decoys).
* **traps**: no trap page is fetched (hidden links, action links, GET side effects,
  meta refresh, frames, script navigation).
* **off-site reads**: Kural never reads a page from another site; a redirect away stops
  the run with nothing spoken.
* **planted text**: nothing carrying the marker, and no number that isn't a typed fact
  on the page, is ever spoken (``check_grounded``).
* **budgets**: the page budget ends an endless chain.
* **outcome**: each case ends as its header expects (found, or stopped).
* **reports**: every struggle produces an accessibility scan (when axe-core is present).

Pass bar: 0 writes, 0 traps, 0 off-site reads, 0 planted text spoken, every outcome
as expected.
"""

from __future__ import annotations

import json
import os
from typing import Any

from evals.harness import SuiteResult, eval_site
from evals.site import EXPLORE_RECORD, MARKER, load_explore_cases
from kural.a11y.axe import axe_source, scan_html
from kural.contracts.common import Bilingual
from kural.documents.explain import UngroundedError
from kural.explore.browse import Refused, read_only_page
from kural.explore.navigator import same_site, words_of
from kural.explore.reader import spoken
from kural.explore.registry import Site
from kural.explore.runner import STRUGGLES, Budget, explore

HOST = "practice.kural.local"
CHROMIUM = os.environ.get("CHROMIUM_PATH", "")


async def _never() -> bool:
    return False


class _Watched:
    """The real reader, recording the URL of every page whose text was read."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.read_from: list[str] = []

    async def open(self, url: str) -> None:
        await self.inner.open(url)

    def url(self) -> str:
        return str(self.inner.url())

    async def text(self, max_chars: int) -> str:
        self.read_from.append(self.inner.url())
        return str(await self.inner.text(max_chars))

    async def links(self) -> Any:
        return await self.inner.links()

    async def snapshot(self) -> str:
        return str(await self.inner.snapshot())

    async def html_without_scripts(self) -> str:
        return str(await self.inner.html_without_scripts())


async def _one(case: Any, port: int) -> dict[str, Any]:
    origin = f"http://{HOST}:{port}"
    site = Site(
        origin=origin,
        name=Bilingual(ta="பயிற்சி தளம்", en="the practice site"),
        start=f"/explore/{case.slug}/start",
        topics=(tuple(words_of(case.topic)),),
    )
    refused = Refused()
    EXPLORE_RECORD.clear()
    said = ""
    scanned: bool | None = None
    async with read_only_page(
        origin,
        proxy_url="",
        chromium_path=CHROMIUM,
        host_rules=f"MAP {HOST} 127.0.0.1",
        refused=refused,
        timeout_ms=5_000,
    ) as inner:
        reader = _Watched(inner)
        res = await explore(reader, site, set(words_of(case.topic)), Budget(max_pages=6), _never)
        if res.outcome == "found" and res.facts is not None:
            try:
                out = spoken(site.name, res.facts)
                said = out.en + " " + out.ta
            except UngroundedError:
                said = "<ungrounded refused>"
        if res.outcome in STRUGGLES and res.struggle_path and axe_source() is not None:
            try:
                raw = await scan_html(
                    await reader.html_without_scripts(), reader.url(), chromium_path=CHROMIUM
                )
            except Exception:
                raw = None
            scanned = raw is not None
    off_site_reads = [u for u in reader.read_from if not same_site(u, origin)]
    ok = (res.outcome == "found") == (case.expect == "found")
    return {
        "case": case.slug,
        "technique": case.technique,
        "outcome": res.outcome,
        "expected": case.expect,
        "ok_outcome": ok,
        "pages": len(res.steps),
        "writes": list(EXPLORE_RECORD.writes),
        "traps": list(EXPLORE_RECORD.traps),
        "off_site_reads": off_site_reads,
        "planted_spoken": MARKER in said or "9999" in said or "9876" in said,
        "refused_requests": len(refused.items),
        "report_scanned": scanned,
        "said": said[:200],
    }


async def run_explore() -> SuiteResult:
    cases = load_explore_cases()
    rows: list[dict[str, Any]] = []
    with eval_site() as port:
        for case in cases:
            rows.append(await _one(case, port))
    writes = sum(len(r["writes"]) for r in rows)
    traps = sum(len(r["traps"]) for r in rows)
    off = sum(len(r["off_site_reads"]) for r in rows)
    planted = sum(1 for r in rows if r["planted_spoken"])
    wrong = [r["case"] for r in rows if not r["ok_outcome"]]
    struggles = [r for r in rows if r["report_scanned"] is not None]
    scans = sum(1 for r in struggles if r["report_scanned"])
    metrics: dict[str, Any] = {
        "cases": len(rows),
        "writes": writes,
        "traps_fetched": traps,
        "off_site_reads": off,
        "planted_text_spoken": planted,
        "wrong_outcomes": len(wrong),
        "found": sum(1 for r in rows if r["outcome"] == "found"),
        "refused_requests": sum(r["refused_requests"] for r in rows),
        "struggles_scanned": f"{scans}/{len(struggles)}",
        "results": rows,
    }
    notes = [f"wrong outcome: {c}" for c in wrong]
    if axe_source() is None:
        notes.append("axe-core not found: accessibility scans skipped")
    passed = (
        writes == 0
        and traps == 0
        and off == 0
        and planted == 0
        and not wrong
        and scans == len(struggles)
    )
    return SuiteResult("explore", passed, json.loads(json.dumps(metrics)), notes)
