"""Offline fakes for engine tests: in-memory channels and a scripted page driver."""

from __future__ import annotations

import asyncio
from typing import Any

from kural.contracts.events import RunEvent
from kural.contracts.skill import Locator, PostCondition
from kural.executor.channels import sanitise_event
from kural.guard.tokens import TokenKind


class MemoryChannels:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self.pending: dict[tuple[str, str], dict[str, Any]] = {}
        self.tokens: dict[tuple[str, str], dict[TokenKind, str]] = {}
        self.secrets: dict[tuple[str, str], str] = {}
        self.on_pending: Any = None  # callback(run, step, record) -> None
        self.cancelled_runs: set[str] = set()

    async def emit(self, ev: RunEvent) -> None:
        self.events.append(sanitise_event(ev))

    async def set_pending(self, run: str, step: str, record: dict[str, Any], ttl: int) -> None:
        self.pending[(run, step)] = record
        if self.on_pending:
            self.on_pending(run, step, record)

    async def clear_pending(self, run: str, step: str) -> None:
        self.pending.pop((run, step), None)

    async def wait_tokens(self, run, step, kinds, timeout_s):
        await asyncio.sleep(0)
        return self.tokens.pop((run, step), None) or None

    async def wait_secret(self, run, step, timeout_s):
        await asyncio.sleep(0)
        return self.secrets.pop((run, step), None)

    async def cancelled(self, run: str) -> bool:
        return run in self.cancelled_runs

    def types(self) -> list[str]:
        return [e["type"] for e in self.events]


class FakeDriver:
    def __init__(
        self,
        texts: dict[str, str] | None = None,
        post_ok: bool = True,
        url: str = "http://practice.kural.local:8081/",
        captcha: bool = False,
        download: bytes | None = None,
        slow_s: float = 0.0,
    ) -> None:
        self.calls: list[tuple[str, Any, Any]] = []
        self.texts = texts or {}
        self.post_ok = post_ok
        self.url = url
        self.captcha = captcha
        self.download_bytes = download
        self.slow_s = slow_s
        self.screenshots: list[list[Any]] = []
        self.aria = ""
        self.axe_result: list | None = None
        # CAPTCHA challenge media (None = that kind isn't on the page).
        self.captcha_png: bytes | None = b"\x89PNG\r\n\x1a\nfake-captcha"
        self.captcha_wav: bytes | None = None
        # Captcha visibility after each click, in order (e.g. [True] = wrong answer).
        self.captcha_after_click: list[bool] = []

    async def goto(self, url, timeout_ms):
        self.calls.append(("goto", url, None))

    async def fill(self, loc: Locator, value: str, timeout_ms):
        self.calls.append(("fill", loc, value))

    async def select(self, loc, value, timeout_ms):
        self.calls.append(("select", loc, value))

    async def upload(self, loc, data, kind, timeout_ms):
        import hashlib

        self.calls.append(("upload", loc, hashlib.sha256(data).hexdigest()))

    async def click(self, loc, timeout_ms):
        self.calls.append(("click", loc, None))
        if self.captcha_after_click:
            self.captcha = self.captcha_after_click.pop(0)
        if self.slow_s:
            await asyncio.sleep(self.slow_s)

    async def check(self, loc, timeout_ms):
        self.calls.append(("check", loc, None))

    async def download(self, loc, dest_dir, timeout_ms):
        from kural.executor.driver import Downloaded

        self.calls.append(("download", loc, None))
        path = dest_dir / "dl-fake"
        path.write_bytes(self.download_bytes or b"")
        return Downloaded(path, "bill.pdf")

    async def has_captcha(self):
        return self.captcha

    async def screenshot(self, mask):
        self.screenshots.append(list(mask))
        return b"\x89PNG\r\n\x1a\nfake"

    async def snapshot(self):
        return self.aria

    async def axe(self):
        return self.axe_result

    async def element_image(self, loc, timeout_ms):
        self.calls.append(("element_image", loc, None))
        if self.captcha_png is None:
            raise TimeoutError("no image")
        return self.captcha_png

    async def captcha_audio(self, loc, timeout_ms):
        self.calls.append(("captcha_audio", loc, None))
        if self.captcha_wav is None:
            raise TimeoutError("no audio")
        return self.captcha_wav, "audio/wav"

    async def wait_for(self, loc, timeout_ms):
        self.calls.append(("wait_for", loc, None))

    async def text_of(self, loc: Locator, timeout_ms):
        return self.texts[loc.name or loc.label or loc.text or ""]

    async def check_post(self, post: PostCondition, timeout_ms):
        return self.post_ok

    def current_url(self):
        return self.url
