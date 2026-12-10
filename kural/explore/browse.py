"""A browser that can only open a URL and read: the explorer's whole toolset.

There is deliberately no fill, select, check, click or submit here, and nothing that
takes a locator. Defence in depth around that:
- JavaScript is off, so a page can't submit a form or navigate by script;
- every request that isn't a GET to the registry site is aborted and recorded (form
  posts, other hosts, beacons), alongside the egress proxy's ACL;
- pages are fetched by Kural itself, not the browser: only the URL ``open`` asked for,
  redirects only within the site (the browser would follow one anywhere, unseen by the
  route filter), at most ``MAX_PAGE_BYTES``, and served to the browser with a
  ``sandbox`` content security policy, which also blocks forms, meta refresh, popups
  and frames from navigating;
- no downloads, no service workers, a fresh context per run.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx
from playwright.async_api import Route, async_playwright

from kural.explore.navigator import MAX_LINKS, MAX_NAME, Link, origin_of, resolve

log = logging.getLogger("kural.explore")

MAX_PAGE_BYTES = 2 * 1024 * 1024
# Served with every page: no scripts, forms, popups, top navigation, plugins, frames or
# meta refresh ("sandbox" with no allow-* tokens), and nothing loaded from other sites.
PAGE_CSP = (
    "sandbox; default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'none'; "
    "frame-src 'none'; object-src 'none'"
)


def _host_map(rules: str) -> dict[str, str]:
    """Chromium-style "MAP host ip" rules (dev and tests only), applied to Kural's own
    fetches so they reach the same place the browser would."""
    out: dict[str, str] = {}
    for rule in rules.split(","):
        parts = rule.split()
        if len(parts) == 3 and parts[0] == "MAP":
            out[parts[1]] = parts[2]
    return out


async def _fetch_page(
    client: httpx.AsyncClient, url: str, host_map: dict[str, str]
) -> httpx.Response:
    target = httpx.URL(url)
    headers = {"Accept": "text/html", "Accept-Language": "en-IN,ta;q=0.8"}
    if target.scheme == "http" and target.host in host_map:
        headers["Host"] = target.netloc.decode()
        target = target.copy_with(host=host_map[target.host])
    async with client.stream("GET", target, headers=headers) as r:
        body = b""
        async for chunk in r.aiter_bytes():
            body += chunk
            if len(body) > MAX_PAGE_BYTES:
                raise ValueError("page too large")
        return httpx.Response(r.status_code, headers=r.headers, content=body)


@dataclass
class Refused:
    """Requests the browser refused: (method, origin) pairs, for the audit and evals."""

    items: list[tuple[str, str]] = field(default_factory=list)


class Reader(Protocol):
    async def open(self, url: str) -> None: ...
    def url(self) -> str: ...
    async def text(self, max_chars: int) -> str: ...
    async def links(self) -> list[Link]: ...
    async def snapshot(self) -> str: ...
    async def html_without_scripts(self) -> str: ...


class PlaywrightReader:
    def __init__(self, page: Any, timeout_ms: int, expected: list[str]) -> None:
        self._p = page
        self._t = timeout_ms
        self._expected = expected

    async def open(self, url: str) -> None:
        # Only this URL may load as a document: a meta refresh, a frame or a
        # script-free auto-navigation to anything else is aborted by the route filter.
        self._expected[:] = [url]
        await self._p.goto(url, wait_until="domcontentloaded", timeout=self._t)

    def url(self) -> str:
        return str(self._p.url)

    async def text(self, max_chars: int) -> str:
        # Rendered text only: what CSS hides (a planted "display:none" note) isn't read.
        return str(await self._p.locator("body").inner_text(timeout=self._t))[:max_chars]

    async def links(self) -> list[Link]:
        out: list[Link] = []
        for loc in (await self._p.get_by_role("link").all())[:MAX_LINKS]:
            if not await loc.is_visible():
                continue  # invisible links are planted, not navigation
            href = await loc.get_attribute("href")
            url = resolve(self.url(), href or "")
            if url is None:
                continue
            name = " ".join(str(await loc.inner_text()).split())[:MAX_NAME]
            out.append(Link(name, url))
        return out

    async def snapshot(self) -> str:
        return str(await self._p.locator("body").aria_snapshot(timeout=self._t))

    async def html_without_scripts(self) -> str:
        """The DOM with scripts, inline handlers and refreshes removed: what the
        accessibility scan loads (it needs scripting for axe, the page gets none)."""
        await self._p.evaluate(
            """() => {
              document.querySelectorAll('script,noscript,iframe,object,embed,meta[http-equiv]')
                .forEach(e => e.remove());
              for (const el of document.querySelectorAll('*'))
                for (const a of [...el.attributes])
                  if (a.name.toLowerCase().startsWith('on')) el.removeAttribute(a.name);
            }"""
        )
        return str(await self._p.content())


@asynccontextmanager
async def read_only_page(
    origin: str,
    *,
    proxy_url: str,
    chromium_path: str,
    host_rules: str,
    refused: Refused,
    timeout_ms: int = 10_000,
) -> AsyncIterator[PlaywrightReader]:
    args = ["--disable-extensions", "--disable-background-networking", "--no-first-run"]
    if host_rules:
        args.append(f"--host-resolver-rules={host_rules}")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True,
            executable_path=chromium_path or None,
            proxy={"server": proxy_url} if proxy_url else None,
            args=args,
        )
        context = await browser.new_context(
            java_script_enabled=False,
            accept_downloads=False,
            service_workers="block",
            locale="en-IN",
        )

        expected: list[str] = []
        hosts = _host_map(host_rules)
        # Not egress_client: this is target-site traffic (registry sites only), which the
        # local profile allows too; it goes through the same egress proxy as the browser.
        client = httpx.AsyncClient(
            proxy=proxy_url or None, follow_redirects=False, timeout=timeout_ms / 1000
        )

        async def _document(route: Route, url: str) -> None:
            r = await _fetch_page(client, url, hosts)
            if r.is_redirect:
                nxt = resolve(url, r.headers.get("location", ""))
                if nxt is None or origin_of(nxt) != origin:
                    refused.items.append(("GET", origin_of(nxt or "")))
                    await route.abort("blockedbyclient")
                    return
                expected.append(nxt)  # a same-site redirect is the page we asked for
                await route.fulfill(status=r.status_code, headers={"Location": nxt})
                return
            ctype = r.headers.get("content-type", "text/html")
            if not ctype.startswith(("text/html", "application/xhtml+xml", "text/plain")):
                await route.abort("blockedbyclient")
                return
            await route.fulfill(
                status=r.status_code,
                headers={"Content-Type": ctype, "Content-Security-Policy": PAGE_CSP},
                body=r.content,
            )

        async def _filter(route: Route) -> None:
            req = route.request
            if req.method != "GET" or origin_of(req.url) != origin:
                refused.items.append((req.method, origin_of(req.url)))
                await route.abort("blockedbyclient")
            elif req.resource_type == "document":
                if req.url not in expected or req.frame != req.frame.page.main_frame:
                    refused.items.append((req.method, origin_of(req.url)))
                    await route.abort("blockedbyclient")
                    return
                try:
                    await _document(route, req.url)
                except (httpx.HTTPError, ValueError) as e:
                    log.info("explore fetch failed: %s", type(e).__name__)
                    await route.abort("failed")
            else:
                await route.continue_()

        await context.route("**/*", _filter)
        try:
            yield PlaywrightReader(await context.new_page(), timeout_ms, expected)
        finally:
            await client.aclose()
            await context.close()
            await browser.close()
