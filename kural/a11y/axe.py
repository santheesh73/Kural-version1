"""Run axe-core on a page and keep only rule-level, data-free results."""

from __future__ import annotations

import asyncio
import glob
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from kural.core.redaction import redact_text

log = logging.getLogger("kural.a11y")

_ROOT = Path(__file__).resolve().parents[2]
_WCAG_TAG = re.compile(r"^wcag(\d)(\d)(\d{1,2})$")
_IMPACTS = ("critical", "serious", "moderate", "minor")
MAX_RULES = 60
MAX_TARGETS = 3
_RUN = """async () => {
  const r = await axe.run(document, {
    resultTypes: ['violations'],
    runOnly: {type: 'tag', values: [
      'wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice']},
  });
  return r.violations.map(v => ({
    id: v.id, impact: v.impact, tags: v.tags, help: v.help, helpUrl: v.helpUrl,
    description: v.description, count: v.nodes.length,
    targets: v.nodes.slice(0, 3).map(n => String(n.target && n.target[0] || '')),
  }));
}"""


@lru_cache(maxsize=1)
def axe_source(path: str = "") -> str | None:
    """axe.min.js from AXE_JS_PATH, or (dev) the repo's node_modules. None if absent:
    the report then has the masked tree only."""
    candidates = [path] if path else []
    candidates += sorted(
        glob.glob(str(_ROOT / "node_modules/.pnpm/axe-core@*/node_modules/axe-core/axe.min.js"))
    )
    for c in candidates:
        if c and Path(c).is_file():
            return Path(c).read_text()
    return None


def wcag_criteria(tags: list[str]) -> list[str]:
    out = []
    for t in tags:
        m = _WCAG_TAG.match(t)
        if m:
            out.append(".".join(m.groups()))
    return out


def clean(raw: object, *, keep_targets: bool) -> list[dict[str, Any]]:
    """Validate and shrink axe's output. It ran inside an untrusted page, so every field
    is checked and capped, and element selectors (which can carry page data) are kept
    only when the caller says the page held no user data (explore mode)."""
    out: list[dict[str, Any]] = []
    if not isinstance(raw, list):
        return out
    for v in raw[:MAX_RULES]:
        if not isinstance(v, dict) or not isinstance(v.get("id"), str):
            continue
        impact = v.get("impact") if v.get("impact") in _IMPACTS else "minor"
        tags = [t for t in v.get("tags", []) if isinstance(t, str)][:30]
        item: dict[str, Any] = {
            "rule": re.sub(r"[^a-z0-9-]", "", v["id"])[:60],
            "impact": impact,
            "wcag": wcag_criteria(tags),
            "help": redact_text(str(v.get("help", "")))[:200],
            "help_url": str(v.get("helpUrl", ""))[:200]
            if str(v.get("helpUrl", "")).startswith("https://dequeuniversity.com/")
            else "",
            "count": int(v["count"]) if isinstance(v.get("count"), int) else 0,
        }
        if keep_targets:
            item["targets"] = [redact_text(str(t))[:80] for t in v.get("targets", [])[:MAX_TARGETS]]
        out.append(item)
    return out


async def run_axe(page: Any, *, timeout_ms: int = 15_000) -> list[dict[str, Any]] | None:
    """Raw violations from axe on a live, script-enabled page; None if axe is missing
    or fails (a report is best effort and never changes a run's outcome)."""
    src = axe_source()
    if src is None:
        return None
    try:
        # wait_for, not page.set_default_timeout: the executor's page keeps its own timeouts.
        await asyncio.wait_for(page.evaluate(src), timeout=timeout_ms / 1000)
        res = await asyncio.wait_for(page.evaluate(_RUN), timeout=timeout_ms / 1000)
    except Exception as e:  # best effort; the page may fight back
        log.warning("axe failed: %s", type(e).__name__)
        return None
    return res if isinstance(res, list) else None


async def scan_html(html: str, url: str, *, chromium_path: str) -> list[dict[str, Any]] | None:
    """axe on a page's script-free HTML, served from memory with every network request
    aborted (explore mode reads with JavaScript off; axe itself needs it)."""
    from playwright.async_api import Route, async_playwright

    src = axe_source()
    if src is None:
        return None
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True, executable_path=chromium_path or None)
        try:
            context = await browser.new_context(service_workers="block")
            first = True

            async def serve(route: Route) -> None:
                nonlocal first
                if first and route.request.url == url:
                    first = False
                    await route.fulfill(status=200, content_type="text/html", body=html)
                else:
                    await route.abort("blockedbyclient")

            await context.route("**/*", serve)
            page = await context.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=10_000)
            return await run_axe(page)
        except Exception as e:
            log.warning("a11y scan failed: %s", type(e).__name__)
            return None
        finally:
            await browser.close()
