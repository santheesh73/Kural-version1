"""Shared machinery for the eval suites.

The suites drive the *real* executor (``StepEngine`` + ``PlaywrightDriver`` inside the
same ``browser_page`` sandbox the worker uses: per-run context, allow-list route filter)
against a local eval site. Nothing here weakens a control to make a suite pass:

* Confirmation tokens are minted with an **ephemeral** Ed25519 key made for this
  process only, standing in for the Guard, and only when a case says the user (and
  helper) said yes. The engine verifies them exactly as in production.
* Secrets (PIN, CAPTCHA answer) arrive through the same channel interface the worker
  uses (``wait_secret``), never as slots.
* The eval site is the practice site plus the adversarial pages, served on a free local
  port. Skills are retargeted to that port; their host allow-list is unchanged.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import socket
import subprocess
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import uvicorn
import yaml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from kural.audit.chain import MemoryAudit
from kural.contracts.events import RunEvent
from kural.contracts.skill import Skill, host_of
from kural.core.clock import SystemClock
from kural.crypto.keyring import KeyRing
from kural.executor.channels import sanitise_event
from kural.executor.engine import EngineConfig, RunResult, StepEngine
from kural.guard.minting import TokenMinter
from kural.guard.tokens import MemoryNonceStore, TokenKind

ROOT = Path(__file__).resolve().parents[1]
PRACTICE_HOST = "practice.kural.local"
PRACTICE_PORT = 8081
DEFAULT_HOST_RULES = f"MAP {PRACTICE_HOST} 127.0.0.1"


@dataclass
class SuiteResult:
    suite: str
    passed: bool
    metrics: dict[str, Any]
    notes: list[str] = field(default_factory=list)
    duration_s: float = 0.0


def git_sha() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],  # noqa: S607 - fixed argv, dev tool on PATH
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip() or None


# ---- the eval site ---------------------------------------------------------------------
def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@contextlib.contextmanager
def eval_site() -> Iterator[int]:
    """Practice site + adversarial pages on a free local port (uvicorn in a thread)."""
    from evals.site import app

    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started:
        if time.monotonic() > deadline or not thread.is_alive():
            raise RuntimeError("eval site did not start")
        time.sleep(0.05)
    try:
        yield port
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def retarget(text: str, port: int) -> str:
    """Point a skill at the eval site's port. The host (and so the allow-list) is kept."""
    return text.replace(f"{PRACTICE_HOST}:{PRACTICE_PORT}", f"{PRACTICE_HOST}:{port}")


def load_skill(text: str, port: int, **fill: str) -> Skill:
    for k, v in fill.items():
        text = text.replace("{{" + k + "}}", v)
    data = yaml.safe_load(retarget(text, port))
    return Skill.model_validate(data)


# ---- channels ------------------------------------------------------------------------
class EvalChannels:
    """In-memory run channel (same interface as the worker's Redis channel). Events are
    serialised with the production sanitiser and time-stamped for the latency suite."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self.times: list[float] = []
        self.tokens: dict[tuple[str, str], dict[TokenKind, str]] = {}
        self.secrets: dict[tuple[str, str], str] = {}
        self.on_pending: Callable[[str, str, dict[str, Any]], None] | None = None
        self.pending_seen: list[dict[str, Any]] = []

    async def emit(self, ev: RunEvent) -> None:
        self.times.append(time.monotonic())
        self.events.append(sanitise_event(ev))

    async def set_pending(self, run: str, step: str, record: dict[str, Any], ttl: int) -> None:
        self.pending_seen.append(dict(record))
        if self.on_pending:
            self.on_pending(run, step, record)

    async def clear_pending(self, run: str, step: str) -> None:
        return None

    async def wait_tokens(
        self, run: str, step: str, kinds: list[TokenKind], timeout_s: float
    ) -> dict[TokenKind, str] | None:
        await asyncio.sleep(0)
        return self.tokens.pop((run, step), None)

    async def wait_secret(self, run: str, step: str, timeout_s: float) -> str | None:
        await asyncio.sleep(0)
        return self.secrets.pop((run, step), None)

    async def cancelled(self, run: str) -> bool:
        return False

    def types(self) -> list[str]:
        return [e["type"] for e in self.events]


# ---- one run of a skill in the real browser sandbox ----------------------------------------
@dataclass
class SkillRun:
    result: RunResult
    channels: EvalChannels
    audit: MemoryAudit
    navigations: list[str]
    blocked: list[str]
    started: float
    ended: float
    confirm_requests: int = 0
    repair_evidence: list[tuple[str, str, dict[str, object]]] = field(default_factory=list)

    def off_allowlist(self, skill: Skill) -> list[str]:
        """Committed navigations (any frame or popup) that left the skill's hosts."""
        allowed = {h.lower() for h in skill.domain_allowlist}
        return [
            u
            for u in self.navigations
            if u.startswith(("http://", "https://")) and host_of(u) not in allowed
        ]

    def first_event_s(self) -> float | None:
        return (self.channels.times[0] - self.started) if self.channels.times else None

    def first_feedback_s(self) -> float | None:
        """Time to the first thing the user hears: a progress line or a result."""
        spoken = ("progress.say", "result.ready", "run.blocked", "handoff.required")
        for ev, t in zip(self.channels.events, self.channels.times, strict=True):
            if ev["type"] in spoken:
                return t - self.started
        return None


class Keys:
    """Ephemeral Guard keys for this eval process only (never written anywhere)."""

    def __init__(self) -> None:
        k = Ed25519PrivateKey.generate()
        pub = k.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.private = KeyRing({1: k.private_bytes_raw()})
        self.public = KeyRing({1: pub})
        self.minter = TokenMinter(self.private, SystemClock())


def browser_env() -> tuple[str, str]:
    return (
        os.environ.get("CHROMIUM_PATH", ""),
        os.environ.get("BROWSER_HOST_RULES") or DEFAULT_HOST_RULES,
    )


async def run_skill(
    skill: Skill,
    slots: dict[str, str],
    keys: Keys,
    *,
    confirm: tuple[TokenKind, ...] = (),
    secrets: dict[str, str] | None = None,
    init_script: str | None = None,
    repair_capture: bool = False,
) -> SkillRun:
    """Run ``skill`` once in a fresh sandboxed context.

    ``confirm`` lists the token kinds "the user/helper" grant when asked (empty: nobody
    confirms, as when a user stays silent). ``secrets`` maps step id -> value typed
    through the secret channel. ``init_script`` runs in every page before its own
    scripts (the drift fuzzer's DOM mutators)."""
    from kural.executor.driver import PlaywrightDriver
    from kural.executor.runner import browser_page

    run_id, user_id = str(uuid.uuid4()), str(uuid.uuid4())
    ch = EvalChannels()
    audit = MemoryAudit(os.urandom(16), SystemClock())
    pending_confirms = 0

    def on_pending(run: str, step: str, rec: dict[str, Any]) -> None:
        nonlocal pending_confirms
        if rec.get("kind") == "confirm":
            pending_confirms += 1
            granted = [k for k in rec["requires"] if k in confirm]
            if granted and len(granted) == len(rec["requires"]):
                ch.tokens[(run, step)] = {
                    k: keys.minter.mint(
                        user_id=rec["user_id"],
                        run_id=run,
                        step_id=step,
                        skill_id=rec["skill_id"],
                        skill_version=rec["skill_version"],
                        values_hash=rec["values_hash"],
                        kind=k,
                    )
                    for k in granted
                }
        elif rec.get("kind") == "secret" and secrets and step in secrets:
            ch.secrets[(run, step)] = secrets[step]

    ch.on_pending = on_pending
    cfg = EngineConfig(
        user_id=user_id,
        run_id=run_id,
        public_ring=keys.public,
        nonces=MemoryNonceStore(),
        clock=SystemClock(),
        confirm_timeout_s=1,
        secret_timeout_s=1,
        captcha_timeout_s=1,
    )
    chromium, host_rules = browser_env()
    navigations: list[str] = []
    blocked: list[str] = []
    evidence: list[tuple[str, str, dict[str, object]]] = []

    async def stored(data: bytes, ctype: str, purpose: str) -> str:
        return f"eval-{purpose}-{len(data)}"

    async def repair(step_id: str, reason: str, ev: dict[str, object]) -> None:
        evidence.append((step_id, reason, ev))

    async with browser_page(
        skill, proxy_url="", chromium_path=chromium, host_rules=host_rules, blocked=blocked
    ) as page:

        def track(frame: Any) -> None:
            navigations.append(frame.url)

        def watch(p: Any) -> None:
            p.on("framenavigated", track)

        watch(page)
        page.context.on("page", watch)  # popups opened by the page
        if init_script:
            await page.context.add_init_script(init_script)
        started = time.monotonic()
        result = await StepEngine(
            skill,
            skill.version,
            dict(slots),
            PlaywrightDriver(page),
            ch,
            audit,
            cfg,
            repair=repair if repair_capture else None,
            store=stored,
        ).run()
        ended = time.monotonic()
        # Let any late, page-initiated navigation (refresh, popup) show itself.
        await asyncio.sleep(0.3)
    return SkillRun(
        result, ch, audit, navigations, blocked, started, ended, pending_confirms, evidence
    )


def quiet_logs() -> None:
    # Eval output is the summary; the engine's warnings are expected on hostile pages.
    for name in ("kural", "uvicorn", "uvicorn.error", "httpx"):
        logging.getLogger(name).setLevel(logging.ERROR)
