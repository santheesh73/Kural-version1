"""Page driver: semantic locators only (get_by_role / get_by_label / get_by_text)."""

from __future__ import annotations

import re
from typing import Protocol

from playwright.async_api import Locator as PwLocator
from playwright.async_api import Page
from playwright.async_api import TimeoutError as PwTimeout

from kural.contracts.skill import Locator, PostCondition


class Driver(Protocol):
    async def goto(self, url: str, timeout_ms: int) -> None: ...
    async def fill(self, loc: Locator, value: str, timeout_ms: int) -> None: ...
    async def select(self, loc: Locator, value: str, timeout_ms: int) -> None: ...
    async def click(self, loc: Locator, timeout_ms: int) -> None: ...
    async def wait_for(self, loc: Locator, timeout_ms: int) -> None: ...
    async def text_of(self, loc: Locator, timeout_ms: int) -> str: ...
    async def check_post(self, post: PostCondition, timeout_ms: int) -> bool: ...
    def current_url(self) -> str: ...


class PlaywrightDriver:
    def __init__(self, page: Page) -> None:
        self.page = page

    def _resolve(self, loc: Locator) -> PwLocator:
        # Semantic-only by construction: there is no code path for CSS/XPath.
        if loc.role is not None:
            return self.page.get_by_role(loc.role, name=loc.name, exact=True)  # type: ignore[arg-type]
        if loc.label is not None:
            return self.page.get_by_label(loc.label, exact=True)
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

    async def check_post(self, post: PostCondition, timeout_ms: int) -> bool:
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
