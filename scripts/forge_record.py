"""Skill Forge recorder: an admin walks through a website in a real (headed) browser;
each action becomes a semantic step. Output: a recording JSON to upload in the admin app
(Forge → Upload recording), which compiles it to a draft for two-person review.

Usage (local, through the egress proxy):
  python scripts/forge_record.py http://practice.kural.local:8081/bill -o rec.json
  Fill and click as a user would; Alt+click a value to mark it for reading out;
  close the window when done.

Privacy by construction:
- The page script never reads an input's value: for a fill it reports only *which*
  field changed. The value becomes a {placeholder} named after the field's label, here,
  at capture time; a password field becomes a secret step with no value at all.
- Targets become semantic locators only ({label} / {role,name} / {placeholder}), and a
  target is kept only if exactly one element on the page has that locator. Anything
  else is skipped with a warning, never turned into CSS or XPath.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from playwright.async_api import Page, async_playwright
from pydantic import ValidationError

from kural.contracts.skill import Action, Locator
from kural.forge.interfaces import CapturedStep

# Runs in the page. Describes the element (role, accessible-ish name, label, placeholder)
# and how many elements share that description; NEVER reads .value of a text field.
CAPTURE_JS = (Path(__file__).parent / "forge_capture.js").read_text()


def slot_name(label: str, used: dict[str, int]) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", label.casefold()).strip("_")[:40] or "value"
    if not base[0].isalpha():
        base = f"v_{base}"[:40]
    used[base] = used.get(base, 0) + 1
    return base if used[base] == 1 else f"{base}_{used[base]}"


def to_step(kind: str, d: dict[str, Any], used: dict[str, int]) -> CapturedStep | None:
    """Turn a page description into a step, or None if it has no unique semantic locator."""
    if not d.get("unique"):
        return None
    try:
        if kind in ("fill", "select") and d.get("label"):
            loc = Locator(label=d["label"])
        elif kind in ("fill", "select") and d.get("placeholder"):
            loc = Locator(placeholder=d["placeholder"])
        elif d.get("role") and d.get("name"):
            loc = Locator(role=d["role"], name=d["name"])
        else:
            return None
    except ValidationError:
        return None  # selector-shaped names are refused, never "fixed"
    if kind == "fill":
        if d.get("password"):
            return CapturedStep(action=Action.FILL, locator=loc, secret=True)
        name = slot_name(d.get("label") or d.get("placeholder") or "value", used)
        return CapturedStep(action=Action.FILL, locator=loc, value_template="{" + name + "}")
    if kind == "select":
        name = slot_name(d.get("label") or "choice", used)
        return CapturedStep(action=Action.SELECT, locator=loc, value_template="{" + name + "}")
    return CapturedStep(action=Action(kind), locator=loc)


async def record(
    start_url: str,
    *,
    headless: bool = False,
    proxy_url: str | None = None,
    chromium_path: str | None = None,
    host_rules: str | None = None,
    script: Callable[[Page], Awaitable[None]] | None = None,
) -> dict[str, Any]:
    steps: list[CapturedStep] = []
    skipped: list[str] = []
    used: dict[str, int] = {}

    def capture(_source: Any, kind: str, desc: dict[str, Any]) -> None:
        if kind not in ("fill", "select", "check", "click", "extract"):
            return
        st = to_step(kind, desc, used)
        if st is None:
            skipped.append(kind)
            print(f"! skipped a {kind}: no unique label/role+name", file=sys.stderr)
            return
        # Typing in one field fires one change; collapse repeats on the same field.
        if steps and st.action == Action.FILL and steps[-1].locator == st.locator:
            return
        steps.append(st)

    args = [f"--host-resolver-rules={host_rules}"] if host_rules else []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=headless,
            executable_path=chromium_path or None,
            proxy={"server": proxy_url} if proxy_url else None,
            args=args,
        )
        ctx = await browser.new_context(service_workers="block", accept_downloads=False)
        await ctx.expose_binding("__kuralCapture", capture)
        await ctx.add_init_script(CAPTURE_JS)
        page = await ctx.new_page()
        await page.goto(start_url)
        if script is not None:
            await script(page)
            await page.wait_for_timeout(200)  # let the last binding calls land
        else:
            await page.wait_for_event("close", timeout=0)
        await browser.close()
    return {
        "start_url": start_url,
        "steps": [s.model_dump(mode="json", exclude_none=True) for s in steps],
        "skipped": len(skipped),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("start_url")
    ap.add_argument("-o", "--out", default="recording.json")
    a = ap.parse_args()
    rec = asyncio.run(
        record(
            a.start_url,
            proxy_url=os.environ.get("PROXY_URL") or None,
            chromium_path=os.environ.get("CHROMIUM_PATH") or None,
            host_rules=os.environ.get("BROWSER_HOST_RULES") or None,
        )
    )
    Path(a.out).write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {len(rec['steps'])} steps to {a.out} ({rec['skipped']} skipped)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
