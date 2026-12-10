"""Page driver: semantic locators only (get_by_role / get_by_label / get_by_text /
get_by_placeholder). There is no code path that accepts CSS or XPath from a skill."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from playwright.async_api import FilePayload, Page
from playwright.async_api import Locator as PwLocator
from playwright.async_api import TimeoutError as PwTimeout

from kural.a11y.axe import clean, run_axe
from kural.contracts.skill import Locator, PostCondition
from kural.core.filescan import CONTENT_TYPES, FileKind

# Markers of a human-verification challenge. Detection is by well-known iframe hosts and
# accessible names only; Kural never tries to solve one (it hands off to the user).
CAPTCHA_FRAME_HOSTS = (
    "google.com/recaptcha",
    "recaptcha.net",
    "hcaptcha.com",
    "challenges.cloudflare.com",
    "captcha",
)
CAPTCHA_NAME = re.compile(r"captcha|i'?m not a robot|verify you are human", re.IGNORECASE)


@dataclass(frozen=True)
class Downloaded:
    path: Path
    suggested_name: str


class Driver(Protocol):
    async def goto(self, url: str, timeout_ms: int) -> None: ...
    async def fill(self, loc: Locator, value: str, timeout_ms: int) -> None: ...
    async def select(self, loc: Locator, value: str, timeout_ms: int) -> None: ...
    async def click(self, loc: Locator, timeout_ms: int) -> None: ...
    async def wait_for(self, loc: Locator, timeout_ms: int) -> None: ...
    async def text_of(self, loc: Locator, timeout_ms: int) -> str: ...
    async def check(self, loc: Locator, timeout_ms: int) -> None: ...
    async def upload(self, loc: Locator, data: bytes, kind: FileKind, timeout_ms: int) -> None: ...
    async def download(self, loc: Locator, dest_dir: Path, timeout_ms: int) -> Downloaded: ...
    async def check_post(self, post: PostCondition, timeout_ms: int) -> bool: ...
    async def has_captcha(self) -> bool: ...
    async def screenshot(self, mask: list[Locator]) -> bytes: ...
    async def snapshot(self) -> str: ...
    async def axe(self) -> list[dict[str, Any]] | None: ...
    async def element_image(self, loc: Locator, timeout_ms: int) -> bytes: ...
    async def captcha_audio(self, loc: Locator, timeout_ms: int) -> tuple[bytes, str]: ...
    def current_url(self) -> str: ...


class PlaywrightDriver:
    def __init__(self, page: Page) -> None:
        self.page = page
        self.last_download: Downloaded | None = None

    def _resolve(self, loc: Locator) -> PwLocator:
        # Semantic-only by construction: there is no code path for CSS/XPath.
        if loc.role is not None:
            return self.page.get_by_role(loc.role, name=loc.name, exact=True)  # type: ignore[arg-type]
        if loc.label is not None:
            return self.page.get_by_label(loc.label, exact=True)
        if loc.placeholder is not None:
            return self.page.get_by_placeholder(loc.placeholder, exact=True)
        assert loc.text is not None
        return self.page.get_by_text(loc.text, exact=True)

    async def goto(self, url: str, timeout_ms: int) -> None:
        await self.page.goto(url, timeout=timeout_ms)

    async def fill(self, loc: Locator, value: str, timeout_ms: int) -> None:
        await self._resolve(loc).fill(value, timeout=timeout_ms)

    async def select(self, loc: Locator, value: str, timeout_ms: int) -> None:
        await self._resolve(loc).select_option(value, timeout=timeout_ms)

    async def click(self, loc: Locator, timeout_ms: int) -> None:
        await self._resolve(loc).click(timeout=timeout_ms)

    async def wait_for(self, loc: Locator, timeout_ms: int) -> None:
        await self._resolve(loc).wait_for(state="visible", timeout=timeout_ms)

    async def text_of(self, loc: Locator, timeout_ms: int) -> str:
        return await self._resolve(loc).inner_text(timeout=timeout_ms)

    async def check(self, loc: Locator, timeout_ms: int) -> None:
        await self._resolve(loc).check(timeout=timeout_ms)

    async def upload(self, loc: Locator, data: bytes, kind: FileKind, timeout_ms: int) -> None:
        # Bytes, not a path: a local path is read by Chromium only when the form is sent
        # (and would sit on disk till then). The site sees a neutral file name only.
        mime = CONTENT_TYPES[kind]
        payload: FilePayload = {"name": f"document.{kind}", "mimeType": mime, "buffer": data}
        await self._resolve(loc).set_input_files(payload, timeout=timeout_ms)

    async def download(self, loc: Locator, dest_dir: Path, timeout_ms: int) -> Downloaded:
        async with self.page.expect_download(timeout=timeout_ms) as info:
            await self._resolve(loc).click(timeout=timeout_ms)
        dl = await info.value
        # Never trust the site's file name for the path: random name inside the run dir.
        target = dest_dir / f"dl-{abs(hash((dl.url, id(dl)))):x}"
        await dl.save_as(target)
        self.last_download = Downloaded(target, dl.suggested_filename[:120])
        return self.last_download

    async def has_captcha(self) -> bool:
        for frame in self.page.frames:
            if any(h in frame.url for h in CAPTCHA_FRAME_HOSTS):
                return True
        for role in ("checkbox", "img", "heading", "region", "group"):
            if await self.page.get_by_role(role, name=CAPTCHA_NAME).count():
                return True
        if await self.page.get_by_label(CAPTCHA_NAME).count():
            return True
        return bool(await self.page.get_by_placeholder(CAPTCHA_NAME).count())

    async def element_image(self, loc: Locator, timeout_ms: int) -> bytes:
        # Only the challenge element is captured, never the page around it, so nothing the
        # user typed (or any other page content) is in the picture shown to a helper.
        return await self._resolve(loc).screenshot(timeout=timeout_ms, animations="disabled")

    async def captcha_audio(self, loc: Locator, timeout_ms: int) -> tuple[bytes, str]:
        """Press the site's own "play audio" control and keep the audio it fetches.

        Only a response with an audio/* content type from an allow-listed host (the
        browser's proxy only reaches those) is accepted; it is scanned before storage."""

        def is_audio(r: object) -> bool:
            ctype = getattr(r, "headers", {}).get("content-type", "")
            return str(ctype).lower().startswith("audio/")

        async with self.page.expect_response(is_audio, timeout=timeout_ms) as info:
            await self._resolve(loc).click(timeout=timeout_ms)
        resp = await info.value
        ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
        return await resp.body(), ctype

    async def screenshot(self, mask: list[Locator]) -> bytes:
        # Every field Kural typed into (secret or not) is painted over BEFORE capture, so
        # the image bytes never contain what was entered. Semantic locators only.
        masks = [self._resolve(m) for m in mask]
        return await self.page.screenshot(mask=masks, mask_color="#000000", full_page=False)

    async def snapshot(self) -> str:
        # Roles + accessible names only (no DOM, no CSS); masked by the engine.
        return await self.page.locator("body").aria_snapshot(timeout=5_000)

    async def axe(self) -> list[dict[str, Any]] | None:
        # Rule-level results only: selectors can carry page data, so they are dropped.
        raw = await run_axe(self.page, timeout_ms=8_000)
        return None if raw is None else clean(raw, keep_targets=False)

    async def check_post(self, post: PostCondition, timeout_ms: int) -> bool:
        if post.download_present and self.last_download is None:
            return False
        try:
            if post.url_matches:
                await self.page.wait_for_url(re.compile(post.url_matches), timeout=timeout_ms)
            if post.text_visible:
                await self.page.get_by_text(post.text_visible).first.wait_for(
                    state="visible", timeout=timeout_ms
                )
            if post.element_visible:
                await self._resolve(post.element_visible).wait_for(
                    state="visible", timeout=timeout_ms
                )
        except PwTimeout:
            return False
        return True

    def current_url(self) -> str:
        return self.page.url
