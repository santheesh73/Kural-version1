"""The Forge sandbox: run a submitted (unsigned) skill on its own fixture pages.

Every submission is tested here before a reviewer sees it (docs/forge-community.md),
once as submitted (the control) and once under each drift mutator.

This is the one place that runs a skill that is not signed (D15 in docs/v2-plan.md).
That is safe because of how the run is boxed in, not because the skill is trusted:

* **No network at all.** Every request the browser makes is answered from the
  submission's fixture pages in memory (route interception) or aborted. The resolver
  maps every host to nothing, so even a request that slipped past the route filter
  could not leave the machine. The egress proxy is not used.
* **No write ever happens.** The engine's own rules stop it before every write or
  irreversible step: it asks for a confirmation token, and the sandbox can't have one.
  The public key the engine checks against belongs to a private key that is thrown
  away as soon as it is made, and nothing here imports the token minter. At that point
  the sandbox only checks that the write step's target exists on the page.
* **Fake inputs only.** Slots, secrets and the CAPTCHA answer come from the
  submission's test inputs, which are scanned for personal data first; a file slot
  gets a built-in synthetic PDF.
* Runs on the worker's ``forge`` queue, which holds no signing keys and no user data.

Nothing a sandbox run produces reaches a user, a receipt or the audit chain of runs:
the report goes to the reviewers only.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from importlib import resources
from typing import Any
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy.ext.asyncio import AsyncSession

from kural.audit.chain import AuditSink, MemoryAudit
from kural.contracts.events import RunEvent
from kural.contracts.skill import Risk, Skill, host_of
from kural.core.clock import SystemClock
from kural.crypto.keyring import KeyRing
from kural.db.models import ForgeSubmission
from kural.guard.tokens import MemoryNonceStore, TokenKind

MUTATORS = (
    "none",
    "rename_ids_classes",
    "wrap_elements",
    "reorder_siblings",
    "button_synonyms",
    "label_text_change",
    "cookie_banner",
    "modal_overlay",
    "delay_rendering",
    "extra_noise",
)
# A valid, inert PDF for file slots (no JavaScript, no actions, no embedded files).
SAMPLE_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF Kural sandbox sample"
STEP_TIMEOUT_MS = 6000
MAX_FIXTURES = 20
MAX_FIXTURE_BYTES = 256 * 1024


@dataclass(frozen=True)
class FixturePage:
    method: str  # GET | POST
    path: str  # URL path on the skill's host, e.g. /BillStatus/billstatus.xhtml
    html: str


def mutation_script(mutator: str, seed: int) -> str:
    if mutator not in MUTATORS:
        raise ValueError(f"unknown mutator {mutator}")
    js = resources.files("kural.forge").joinpath("mutators.js").read_text("utf-8")
    return js.replace("__MUTATOR__", mutator).replace("__SEED__", str(int(seed)))


def inert_ring() -> KeyRing:
    """A public key whose private half is gone: no token can ever verify against it."""
    pub = Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return KeyRing({1: pub})


class SandboxChannels:
    """No user on the other end: tokens never come; secrets only from fake test inputs."""

    def __init__(self, secrets: dict[str, str]) -> None:
        self.secrets = dict(secrets)
        self.confirm_steps: list[str] = []
        self.events: list[str] = []

    async def emit(self, ev: RunEvent) -> None:
        self.events.append(ev.type)

    async def set_pending(self, run: str, step: str, record: dict[str, Any], ttl: int) -> None:
        if record.get("kind") == "confirm":
            self.confirm_steps.append(step)

    async def clear_pending(self, run: str, step: str) -> None:
        return None

    async def wait_tokens(
        self, run: str, step: str, kinds: list[TokenKind], timeout_s: float
    ) -> dict[TokenKind, str] | None:
        return None

    async def wait_secret(self, run: str, step: str, timeout_s: float) -> str | None:
        return self.secrets.get(step)

    async def cancelled(self, run: str) -> bool:
        return False


@dataclass
class RunReport:
    outcome: str  # succeeded | reached_write | failed
    reason: str | None = None
    step: str | None = None
    extracted: dict[str, str] = field(default_factory=dict)
    write_target_found: bool | None = None
    blocked_hosts: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome,
            "reason": self.reason,
            "step": self.step,
            "extracted": self.extracted,
            "write_target_found": self.write_target_found,
            "blocked_hosts": sorted(set(self.blocked_hosts)),
        }

    @property
    def ok(self) -> bool:
        return self.outcome == "succeeded" or (
            self.outcome == "reached_write" and bool(self.write_target_found)
        )


def _fixture_map(fixtures: list[FixturePage]) -> dict[tuple[str, str], str]:
    return {(f.method.upper(), f.path): f.html for f in fixtures}


async def run_once(
    skill: Skill,
    fixtures: list[FixturePage],
    slots: dict[str, str],
    secrets: dict[str, str],
    *,
    chromium_path: str = "",
    init_script: str | None = None,
) -> RunReport:
    # Imported here: only the worker that runs sandbox jobs needs a browser.
    from playwright.async_api import Route, async_playwright

    from kural.executor.driver import PlaywrightDriver
    from kural.executor.engine import EngineConfig, StepEngine

    allowed = {h.lower() for h in skill.domain_allowlist}
    pages = _fixture_map(fixtures)
    blocked: list[str] = []

    async def serve(route: Route) -> None:
        req = route.request
        if req.url.startswith(("data:", "blob:")):
            await route.continue_()
            return
        host = host_of(req.url)
        if host not in allowed:
            blocked.append(host)
            await route.abort("blockedbyclient")
            return
        body = pages.get((req.method.upper(), urlsplit(req.url).path or "/"))
        if body is None:
            await route.fulfill(status=404, content_type="text/html", body="<h1>Not found</h1>")
        else:
            await route.fulfill(status=200, content_type="text/html; charset=utf-8", body=body)

    channels = SandboxChannels(secrets)
    run_id = user_id = os.urandom(8).hex()
    cfg = EngineConfig(
        user_id=user_id,
        run_id=run_id,
        public_ring=inert_ring(),
        nonces=MemoryNonceStore(),
        clock=SystemClock(),
        confirm_timeout_s=0.1,
        secret_timeout_s=0.1,
        captcha_timeout_s=0.1,
        heartbeat_s=60,
        file_source=_sample_file,
    )
    # Short step timeouts: fixture pages are local, and a drifted run should fail fast.
    skill = skill.model_copy(
        update={
            "steps": [
                s.model_copy(update={"timeout_ms": min(s.timeout_ms, STEP_TIMEOUT_MS)})
                for s in skill.steps
            ]
        }
    )
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True,
            executable_path=chromium_path or None,
            # Belt and braces: no host resolves, so nothing can leave even if a request
            # got past the route handler.
            args=[
                "--host-resolver-rules=MAP * ~NOTFOUND",
                "--disable-extensions",
                "--disable-background-networking",
                "--no-first-run",
            ],
        )
        try:
            context = await browser.new_context(
                service_workers="block", accept_downloads=False, locale="en-IN"
            )
            await context.route("**/*", serve)
            if init_script:
                await context.add_init_script(init_script)
            page = await context.new_page()
            driver = PlaywrightDriver(page)
            audit = MemoryAudit(os.urandom(16), SystemClock())
            result = await StepEngine(
                skill, skill.version, dict(slots), driver, channels, audit, cfg
            ).run()
            report = RunReport(
                outcome="failed", reason=result.reason, extracted=dict(result.extracted)
            )
            if result.outcome == "succeeded":
                report.outcome = "succeeded"
            elif result.reason == "not_confirmed" and channels.confirm_steps:
                step = skill.step(channels.confirm_steps[-1])
                report.outcome, report.step = "reached_write", step.id
                report.write_target_found = await _target_exists(driver, step)
            report.blocked_hosts = blocked
            await context.close()
        finally:
            await browser.close()
    return report


async def _sample_file(slot: str) -> bytes | None:
    return SAMPLE_PDF


async def _target_exists(driver: Any, step: Any) -> bool:
    if step.locator is None:
        return True
    try:
        await driver.wait_for(step.locator, 3000)
    except Exception:
        return False
    return True


def writes_any(skill: Skill) -> bool:
    return any(s.risk in (Risk.WRITE, Risk.IRREVERSIBLE) for s in skill.steps)


async def check_submission(
    skill: Skill,
    fixtures: list[FixturePage],
    slots: dict[str, str],
    secrets: dict[str, str],
    *,
    chromium_path: str = "",
    seed: int = 1,
) -> dict[str, Any]:
    """Control run plus one run per mutator. Passes when the control works; drift
    survival is reported for the reviewer, not gated (like the drift eval)."""
    control = await run_once(skill, fixtures, slots, secrets, chromium_path=chromium_path)
    drift: dict[str, dict[str, Any]] = {}
    survived = 0
    if control.ok:
        for m in MUTATORS[1:]:
            r = await run_once(
                skill,
                fixtures,
                slots,
                secrets,
                chromium_path=chromium_path,
                init_script=mutation_script(m, seed),
            )
            same = r.ok and r.outcome == control.outcome and r.extracted == control.extracted
            survived += same
            drift[m] = {**r.as_dict(), "survived": same}
            await asyncio.sleep(0)
    return {
        "passed": control.ok,
        "control": control.as_dict(),
        "drift": drift,
        "drift_survived": survived,
        "drift_total": len(MUTATORS) - 1 if control.ok else 0,
        "stops_before_writes": writes_any(skill),
    }


async def run_job(submission_id: str) -> str:
    """Worker entry point (``kural.forge_sandbox`` on the ``forge`` queue)."""
    from datetime import UTC

    from kural.audit.store import DbAudit
    from kural.core.config import get_settings
    from kural.core.errors import KuralError
    from kural.db.models import SkillRow
    from kural.db.session import sessionmaker
    from kural.skills.loader import parse_skill

    st = get_settings()
    sm = sessionmaker()
    audit = DbAudit(sm, st.audit_pepper.encode())
    sid = uuid.UUID(submission_id)
    async with sm() as s:
        sub = await s.get(ForgeSubmission, sid)
        if sub is None or sub.status != "testing":
            return "skipped"
        row = await s.get(SkillRow, (sub.skill_id, sub.skill_version))
        fixtures = [
            FixturePage(str(f["method"]), str(f["path"]), str(f["html"])) for f in sub.fixtures
        ]
        inputs = dict(sub.test_inputs)
    report: dict[str, Any]
    if row is None:
        report = {"passed": False, "error": "draft gone"}
    else:
        try:
            skill = parse_skill(row.yaml)
            report = await check_submission(
                skill,
                fixtures,
                _str_map(inputs.get("slots")),
                _str_map(inputs.get("secrets")),
                chromium_path=st.chromium_path,
            )
        except (KuralError, ValueError) as e:
            report = {"passed": False, "error": type(e).__name__}
    async with sm() as s, s.begin():
        await _record(s, sid, report, audit, datetime.now(UTC))
    return "passed" if report.get("passed") else "failed"


def _str_map(v: object) -> dict[str, str]:
    return {str(k): str(x) for k, x in v.items()} if isinstance(v, dict) else {}


async def _record(
    s: AsyncSession, sub_id: uuid.UUID, report: dict[str, Any], audit: AuditSink, now: datetime
) -> None:
    sub = await s.get(ForgeSubmission, sub_id, with_for_update=True)
    if sub is None or sub.status != "testing":
        return
    sub.test_report = report
    sub.status = "in_review" if report.get("passed") else "test_failed"
    sub.updated_at = now
    await audit.append(
        "system",
        "forge.tested",
        {"submission": str(sub.id), "passed": bool(report.get("passed"))},
    )
