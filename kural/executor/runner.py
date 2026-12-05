"""Browser lifecycle: fresh ephemeral context per run, egress-filtered, always closed."""

from __future__ import annotations

import logging
import shutil
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from playwright.async_api import Route, async_playwright

from kural.contracts.skill import Skill, host_of

log = logging.getLogger("kural.executor.browser")


@asynccontextmanager
async def browser_page(
    skill: Skill,
    *,
    proxy_url: str,
    chromium_path: str,
    host_rules: str,
    blocked: list[str],
) -> AsyncIterator[Any]:
    allowed = {h.lower() for h in skill.domain_allowlist}
    downloads = tempfile.mkdtemp(prefix="kural-run-")
    args = ["--disable-extensions", "--disable-background-networking", "--no-first-run"]
    if host_rules:
        args.append(f"--host-resolver-rules={host_rules}")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True,
            executable_path=chromium_path or None,
            proxy={"server": proxy_url} if proxy_url else None,
            downloads_path=downloads,
            args=args,
        )
        context = await browser.new_context(
            # Needed for `download` steps. Files can only come from allow-listed hosts
            # (route filter + proxy), land in the per-run temp dir and are scanned
            # (magic bytes, size, active PDF content) before anything keeps them.
            accept_downloads=True,
            service_workers="block",
            java_script_enabled=True,
            locale="en-IN",
        )

        async def _filter(route: Route) -> None:
            # Defence in depth alongside the Squid egress ACL: only the skill's hosts.
            host = host_of(route.request.url)
            if route.request.url.startswith(("data:", "blob:")) or host in allowed:
                await route.continue_()
            else:
                blocked.append(host)
                await route.abort("blockedbyclient")

        await context.route("**/*", _filter)
        try:
            yield await context.new_page()
        finally:
            await context.close()
            await browser.close()
            shutil.rmtree(downloads, ignore_errors=True)
