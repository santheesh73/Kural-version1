"""Step engine: runs ONE verified skill deterministically.

Security invariants (each has a test):
- write/irreversible steps run only with Guard tokens bound to the exact typed values;
- secrets come only from the one-time channel, are never logged/emitted/stored;
- after every step the page must still be on an allow-listed host;
- page text is parsed as typed data only and never reaches the planner/LLM.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import shutil
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from kural.audit.chain import AuditSink
from kural.contracts.common import Bilingual
from kural.contracts.events import RunEvent
from kural.contracts.receipt import ReceiptAction
from kural.contracts.skill import Action, Locator, Risk, Skill, Step
from kural.core.clock import Clock
from kural.core.errors import KuralError, PolicyError, TokenError
from kural.core.i18n import t
from kural.core.redaction import sensitive_values
from kural.crypto.keyring import KeyRing
from kural.executor.channels import Channels
from kural.executor.driver import Driver
from kural.executor.evidence import mask_snapshot, url_path
from kural.executor.extractors import ExtractError, parse_extract
from kural.executor.files import (
    CHALLENGE_TYPES,
    CONTENT_TYPES,
    FileRejectedError,
    scan,
    scan_challenge,
)
from kural.guard.policy import check_host, check_runtime_url
from kural.guard.readback import masked_value, spoken_value
from kural.guard.tokens import Expected, NonceStore, TokenKind, required_kinds, verify_authorisation
from kural.guard.values import bound_hash, token_scope

log = logging.getLogger("kural.executor")

Outcome = Literal["succeeded", "blocked", "failed", "cancelled"]
SECRET_MASK = "••••"  # noqa: S105 — a display mask, not a credential
# (step_id, reason, masked evidence) -> None. Evidence: masked ARIA snapshot + URL path.
RepairHook = Callable[[str, str, dict[str, object]], Awaitable[None]]
# (trigger, step_id, cleaned axe violations or None, masked evidence) -> None: an
# accessibility report for the site owner (docs/a11y-reports.md). Best effort.
A11yHook = Callable[[str, str, list[dict[str, Any]] | None, dict[str, object]], Awaitable[None]]
# (bytes, content_type, purpose) -> opaque ref. The engine never stores files itself.
StoreHook = Callable[[bytes, str, str], Awaitable[str]]

STILL_WORKING = Bilingual(
    ta="இன்னும் வேலை செய்கிறேன், கொஞ்சம் பொறுங்கள்.", en="Still working, please wait."
)
CAPTCHA_HANDOFF = Bilingual(
    ta="இந்த இணையதளம் நீங்கள் மனிதர் என்று சரிபார்க்க ஒரு புதிர் கேட்கிறது. "
    "அதை நான் தீர்க்க மாட்டேன். நீங்களே அல்லது உங்கள் உதவியாளர் தொடரலாம்.",
    en="This website wants a human check (a puzzle). I won't solve that for you. "
    "You or your helper can continue it yourselves.",
)


class CaptchaUnansweredError(KuralError):
    """Nobody answered the site's CAPTCHA in time: end gracefully, nothing was sent."""


class RunCancelledError(KuralError):
    """The user cancelled the run; stop before the next action, type nothing more."""


@dataclass
class EngineConfig:
    user_id: str
    run_id: str
    public_ring: KeyRing
    nonces: NonceStore
    clock: Clock
    confirm_timeout_s: float = 120
    secret_timeout_s: float = 120
    pending_ttl_s: int = 130
    # Silence budget: if a step runs longer than this, say "still working" (accessibility:
    # a blind user must never wonder whether Kural is still alive).
    heartbeat_s: float = 3.0
    # Politeness towards the site: pause between steps.
    step_delay_s: float = 0.0
    # A CAPTCHA may need the helper (push → open link → type), so it waits longer than a
    # PIN; sites usually keep the form alive for a few minutes.
    captcha_timeout_s: float = 180
    # v2 form copilot: fetches (once) the file the user attached for a file slot of THIS
    # run, already decrypted. None = this worker serves no uploads.
    file_source: Callable[[str], Awaitable[bytes | None]] | None = None


@dataclass
class RunResult:
    outcome: Outcome
    started_at: datetime
    ended_at: datetime | None = None
    extracted: dict[str, str] = field(default_factory=dict)
    speak: Bilingual | None = None
    actions: list[ReceiptAction] = field(default_factory=list)
    reason: str | None = None
    screenshot_refs: list[str] = field(default_factory=list)
    download_refs: list[str] = field(default_factory=list)


def render(template: str, values: dict[str, str]) -> str:
    return template.format_map(values)


def speak_text(
    skill: Skill, lang: Literal["ta", "en"], slots: dict[str, str], extracted: dict[str, str]
) -> str:
    vals = dict(extracted)
    for name, spec in skill.slots.items():
        if name in slots:
            vals[name] = spoken_value(spec, slots[name], lang)
    return render(skill.speak.ta if lang == "ta" else skill.speak.en, vals)


class StepEngine:
    def __init__(
        self,
        skill: Skill,
        version: int,
        slots: dict[str, str],
        driver: Driver,
        channels: Channels,
        audit: AuditSink,
        cfg: EngineConfig,
        repair: RepairHook | None = None,
        a11y: A11yHook | None = None,
        store: StoreHook | None = None,
    ) -> None:
        self.skill = skill
        self.version = version
        self.slots = slots
        self.d = driver
        self.ch = channels
        self.audit = audit
        self.cfg = cfg
        self.repair = repair
        self.a11y = a11y
        self.store = store
        self._typed_locators: list[Locator] = []  # every field we typed into (for masking)
        self.typed: dict[str, str] = {}  # slot -> value actually typed into the page
        self._secrets: list[str] = []
        self._index = 0
        self._captcha_answered = False
        # True once a write/irreversible action has been performed (even if its check then
        # failed): from then on every early end says so (see _ending_say).
        self._sent = False
        self.result = RunResult("failed", started_at=cfg.clock.now())

    async def _emit(self, type_: str, **kw: object) -> None:
        await self.ch.emit(RunEvent(type=type_, run_id=self.cfg.run_id, **kw))  # type: ignore[arg-type,unused-ignore]

    async def _audit(self, event_type: str, payload: dict[str, object]) -> None:
        await self.audit.append("executor", event_type, payload, run_id=self.cfg.run_id)

    async def _block(
        self, reason: str, step_id: str | None = None, speak: Bilingual | None = None
    ) -> RunResult:
        self.result.outcome = "blocked"
        self.result.reason = reason
        await self._audit("run.blocked", {"reason": reason, "step_id": step_id})
        # The reason is a machine code for the UI/audit; what is spoken is the skill's own
        # plain on_failure line (or a fixed Kural line), so no page text is ever read out.
        if speak is None and self._sent:
            speak = t("run.sent_unconfirmed")
        say = speak or self.skill.on_failure
        if speak is not None:
            self.result.speak = speak
        await self._emit("run.blocked", reason=reason, step_id=step_id, speak=say)
        return self._finish()

    async def _fail(self, reason: str, step_id: str) -> RunResult:
        self.result.outcome = "failed"
        self.result.reason = reason
        await self._emit("step.failed", step_id=step_id, reason=reason)
        if self._sent:
            self.result.speak = t("run.sent_unconfirmed")
            say = self.result.speak
        else:
            say = Bilingual(
                ta="மன்னிக்கவும், இந்த இணையதளம் மாறியுள்ளது. இப்போது தொடர முடியவில்லை.",
                en="Sorry, the website has changed and I can't continue right now.",
            )
        await self._emit("progress.say", say=say)
        await self._audit("run.failed", {"reason": reason, "step_id": step_id})
        return self._finish()

    async def _cancelled(self, step_id: str | None) -> RunResult:
        self.result.outcome = "cancelled"
        self.result.reason = "cancelled_by_user"
        self.result.speak = t("run.cancelled")
        await self._audit("run.cancelled", {"step_id": step_id})
        await self._emit("run.cancelled", step_id=step_id, speak=self.result.speak)
        return self._finish()

    def _finish(self) -> RunResult:
        self.result.ended_at = self.cfg.clock.now()
        return self.result

    async def run(self) -> RunResult:
        # Per-run download dir (on the worker's tmpfs); removed whatever happens.
        self._dl_dir = Path(tempfile.mkdtemp(prefix="kural-dl-"))
        try:
            return await self._run()
        finally:
            shutil.rmtree(self._dl_dir, ignore_errors=True)
            for v in self._secrets:
                sensitive_values.discard(v)
            self._secrets.clear()

    async def _run(self) -> RunResult:
        await self._emit("run.started")
        await self._audit("run.started", {"skill_id": self.skill.id, "version": self.version})
        for i, step in enumerate(self.skill.steps):
            self._index = i
            if i and self.cfg.step_delay_s:
                await asyncio.sleep(self.cfg.step_delay_s)
            # Checked before every action: a cancel never lands mid-way through typing.
            if await self.ch.cancelled(self.cfg.run_id):
                return await self._cancelled(step.id)
            try:
                res = await self._step(step)
            except RunCancelledError:
                return await self._cancelled(step.id)
            except CaptchaUnansweredError:
                return await self._block("captcha_unanswered", step.id, t("captcha.gave_up"))
            except PolicyError as e:
                return await self._block(f"policy: {e}", step.id)
            except KuralError as e:
                return await self._fail(type(e).__name__, step.id)
            if res is not None:
                return res
        lang_slots = self.slots
        self.result.speak = Bilingual(
            ta=speak_text(self.skill, "ta", lang_slots, self.result.extracted),
            en=speak_text(self.skill, "en", lang_slots, self.result.extracted),
        )
        self.result.outcome = "succeeded"
        await self._emit("result.ready", speak=self.result.speak, data=self.result.extracted)
        await self._audit("run.succeeded", {"skill_id": self.skill.id})
        await self._emit("run.finished")
        return self._finish()

    async def _step(self, step: Step) -> RunResult | None:
        await self._emit("step.started", step_id=step.id)
        await self._audit("step.started", {"step_id": step.id, "risk": step.risk})
        action = ReceiptAction(step_id=step.id, action=step.action, risk=step.risk)

        confirmed_by: list[TokenKind] = []
        if step.risk in (Risk.WRITE, Risk.IRREVERSIBLE):
            outcome = await self._authorise(step)
            if isinstance(outcome, RunResult):
                return outcome
            confirmed_by = outcome

        if step.progress is not None:
            await self._emit("progress.say", step_id=step.id, say=step.progress)
        masked: dict[str, str] = {}
        try:
            if step.risk != Risk.READ:
                self._sent = True  # set before acting: a half-done submit may have landed
            async with self._heartbeat(step.id):
                masked = await self._do(step)
        except ExtractError:
            return await self._fail("extract_failed", step.id)
        except KuralError:
            raise  # policy/token errors are decisions, not page drift
        except Exception as e:  # Playwright errors: treat as drift, never retry blindly
            log.warning("step %s action error: %s", step.id, type(e).__name__)
            return await self._post_failed(step, f"action_error:{type(e).__name__}")

        check_runtime_url(self.d.current_url(), self.skill)
        if (
            step.action in (Action.GOTO, Action.CLICK)
            and not self._captcha_step_ahead()
            and await self.d.has_captcha()
            # Some result pages keep the form we just had a human answer on screen: only
            # then, and only if we reached what this step expects, carry on. Otherwise it
            # is a new (or unexpected) challenge.
            and not (
                self._captcha_answered
                and step.post
                and await self.d.check_post(step.post, min(step.timeout_ms, 2000))
            )
        ):
            # A challenge the skill doesn't expect (or a second one after a wrong answer):
            # stop and hand over. Kural never tries to get past it on its own.
            return await self._handoff("captcha", step.id)
        if step.post and not await self.d.check_post(step.post, step.timeout_ms):
            return await self._post_failed(step, "postcondition_failed")

        self.result.actions.append(
            action.model_copy(update={"confirmed_by": confirmed_by, "masked_values": masked})
        )
        await self._emit("step.passed", step_id=step.id)
        await self._audit("step.passed", {"step_id": step.id, "confirmed_by": confirmed_by})
        return None

    def _captcha_step_ahead(self) -> bool:
        return any(s.action == Action.CAPTCHA for s in self.skill.steps[self._index + 1 :])

    @contextlib.asynccontextmanager
    async def _heartbeat(self, step_id: str) -> AsyncIterator[None]:
        async def beat() -> None:
            while True:
                await asyncio.sleep(self.cfg.heartbeat_s)
                await self._emit("progress.say", step_id=step_id, say=STILL_WORKING)

        task = asyncio.create_task(beat())
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def _evidence(self, purpose: str) -> None:
        """Masked screenshot for the receipt/repair queue. Never fatal."""
        if self.store is None:
            return
        try:
            img = await self.d.screenshot(self._typed_locators)
            self.result.screenshot_refs.append(await self.store(img, "image/png", purpose))
        except Exception as e:  # evidence is best effort; the run outcome stands
            log.warning("screenshot failed: %s", type(e).__name__)

    async def _handoff(self, reason: str, step_id: str) -> RunResult:
        await self._evidence("handoff")
        if reason == "captcha":
            await self._a11y_report("captcha", step_id)
        say = t("run.sent_unconfirmed") if self._sent else CAPTCHA_HANDOFF
        await self._emit("handoff.required", step_id=step_id, reason=reason, speak=say)
        await self._audit("run.handoff", {"reason": reason, "step_id": step_id})
        self.result.outcome = "blocked"
        self.result.reason = reason
        self.result.speak = say
        return self._finish()

    async def _drift_evidence(self) -> dict[str, object]:
        """Masked accessibility snapshot for the repair queue. Never fatal."""
        try:
            snap = await self.d.snapshot()
        except Exception as e:  # best effort, like the screenshot
            log.warning("snapshot failed: %s", type(e).__name__)
            snap = ""
        typed = list(self.typed.values()) + list(self.slots.values()) + self._secrets
        return {
            "snapshot": mask_snapshot(snap, typed),
            "url_path": url_path(self.d.current_url()),
        }

    async def _a11y_report(self, trigger: str, step_id: str) -> None:
        """Run axe where Kural struggled and hand the cleaned result on. Never fatal and
        never changes the outcome: a report is for the site owner, not for this run."""
        if self.a11y is None:
            return
        try:
            violations = await self.d.axe()
            await self.a11y(trigger, step_id, violations, await self._drift_evidence())
        except Exception as e:  # best effort
            log.warning("a11y report failed: %s", type(e).__name__)

    async def _post_failed(self, step: Step, reason: str) -> RunResult:
        await self._evidence("drift")
        if self.repair:
            await self.repair(step.id, reason, await self._drift_evidence())
        await self._a11y_report("drift", step.id)
        if step.risk != Risk.READ:
            return await self._block(reason, step.id)
        return await self._fail(reason, step.id)

    async def _authorise(self, step: Step) -> list[TokenKind] | RunResult:
        kinds = required_kinds(step.risk, step.guardian_required)
        # Bind to what we ACTUALLY typed — not what the planner proposed.
        vals = dict(self.typed)
        if step.value is not None:
            vals.update(self._template_values(step))
        scope = token_scope(self.skill, step.id)
        try:
            # A form's submit step: one hash over every field in form order.
            vh = bound_hash(self.skill, step.id, vals)
        except KeyError:
            # A form field was never typed: there is nothing whole to confirm.
            return await self._block("form_incomplete", step.id)
        await self.ch.set_pending(
            self.cfg.run_id,
            step.id,
            {
                "kind": "confirm",
                "values_hash": vh,
                "skill_id": self.skill.id,
                "skill_version": self.version,
                "requires": kinds,
                "user_id": self.cfg.user_id,
            },
            ttl=self.cfg.pending_ttl_s,
        )
        # No read-back from the executor: the Guard (API) derives what the user hears from
        # the signed skill + values it resolves itself, and fills it in when relaying.
        expires = self.cfg.clock.now() + timedelta(seconds=self.cfg.confirm_timeout_s)
        await self._emit("confirm.required", step_id=step.id, requires=kinds, expires_at=expires)
        if "guardian" in kinds:
            await self._emit("guardian.pending", step_id=step.id, expires_at=expires)
        await self._audit("confirm.requested", {"step_id": step.id, "values_hash": vh})
        tokens = await self.ch.wait_tokens(
            self.cfg.run_id, step.id, kinds, self.cfg.confirm_timeout_s
        )
        await self.ch.clear_pending(self.cfg.run_id, step.id)
        if not tokens:
            if await self.ch.cancelled(self.cfg.run_id):
                raise RunCancelledError
            return await self._block("not_confirmed", step.id)
        base = Expected(
            user_id=self.cfg.user_id,
            run_id=self.cfg.run_id,
            step_id=step.id,
            skill_id=self.skill.id,
            skill_version=self.version,
            values_hash=vh,
            kind="user",
            scope=scope,
        )
        try:
            confirmed = await verify_authorisation(
                tokens,
                step.risk,
                base,
                public_ring=self.cfg.public_ring,
                nonces=self.cfg.nonces,
                clock=self.cfg.clock,
                guardian_required=step.guardian_required,
            )
        except TokenError as e:
            await self._audit("token.rejected", {"step_id": step.id, "reason": str(e)})
            return await self._block(f"token_rejected: {e}", step.id)
        await self._audit("token.verified", {"step_id": step.id, "kinds": confirmed})
        return confirmed

    async def _download(self, step: Step) -> None:
        assert step.locator is not None
        got = await self.d.download(step.locator, self._dl_dir, step.timeout_ms)
        try:
            data = got.path.read_bytes()
        finally:
            got.path.unlink(missing_ok=True)  # never left on disk past this point
        try:
            info = scan(data)
        except FileRejectedError as e:
            await self._audit("download.rejected", {"step_id": step.id, "reason": str(e)})
            raise PolicyError(f"download rejected: {e}") from e
        if self.store is None:
            raise PolicyError("no file store configured")
        ref = await self.store(data, CONTENT_TYPES[info.kind], "download")
        self.result.download_refs.append(ref)
        await self._audit(
            "download.stored", {"step_id": step.id, "kind": info.kind, "size": info.size}
        )
        await self._emit(
            "download.ready",
            step_id=step.id,
            data={"ref": ref, "kind": info.kind, "size": str(info.size)},
        )

    async def _challenge_media(self, step: Step) -> dict[str, str]:
        """Capture the challenge (picture of that element only; the site's own audio) and
        store it encrypted for minutes. Returns {"image": ref, "audio": ref} (file ids)."""
        assert step.captcha is not None
        if self.store is None:
            raise PolicyError("no file store configured")
        got: dict[str, bytes] = {}
        if step.captcha.image is not None:
            got["image"] = await self.d.element_image(step.captcha.image, step.timeout_ms)
        if step.captcha.audio is not None:
            try:
                got["audio"], _ = await self.d.captcha_audio(step.captcha.audio, step.timeout_ms)
            except Exception as e:  # no audio version today: the picture/helper still work
                if "image" not in got:
                    raise
                log.info("captcha audio unavailable: %s", type(e).__name__)
        refs: dict[str, str] = {}
        for kind, data in got.items():
            try:
                ctype = CHALLENGE_TYPES[scan_challenge(data)]
            except FileRejectedError as e:
                await self._audit("captcha.media_rejected", {"step_id": step.id, "reason": str(e)})
                raise PolicyError(f"captcha media rejected: {e}") from e
            if not ctype.startswith("image/" if kind == "image" else "audio/"):
                raise PolicyError("captcha media rejected: wrong kind")
            refs[kind] = await self.store(data, ctype, "captcha")
        return refs

    async def _captcha(self, step: Step) -> dict[str, str]:
        """Pause for a human to answer the site's CAPTCHA. Kural never solves it.

        The answer comes only through the one-time secret channel (from the user, or from
        their helper via a signed secret link), is typed into the answer field, and is
        handled exactly like a secret: never logged, emitted, stored or screenshotted."""
        assert step.locator is not None
        refs = await self._challenge_media(step)
        ttl = int(self.cfg.captcha_timeout_s) + 5
        await self.ch.set_pending(
            self.cfg.run_id, step.id, {"kind": "secret", "captcha": True, "media": refs}, ttl=ttl
        )
        await self._audit("captcha.required", {"step_id": step.id, "media": sorted(refs)})
        await self._emit(
            "captcha.required",
            step_id=step.id,
            input_kind="text",
            label=t("captcha.label"),
            speak=t("captcha.audio" if "audio" in refs else "captcha.image"),
            data=refs,
        )
        answer = await self.ch.wait_secret(self.cfg.run_id, step.id, self.cfg.captcha_timeout_s)
        await self.ch.clear_pending(self.cfg.run_id, step.id)
        if answer is None:
            if await self.ch.cancelled(self.cfg.run_id):
                raise RunCancelledError
            raise CaptchaUnansweredError
        sensitive_values.add(answer)
        self._secrets.append(answer)
        self._typed_locators.append(step.locator)
        try:
            await self.d.fill(step.locator, answer, step.timeout_ms)
        finally:
            answer = None
        await self._audit("captcha.answered", {"step_id": step.id})
        self._captcha_answered = True
        return {"captcha": SECRET_MASK}

    async def _upload(self, step: Step) -> dict[str, str]:
        """Attach the user's file. The slot value is ``sha256:<hex>:<kind>``; the bytes
        must hash to exactly that and be a known document type, or nothing is attached
        (a swapped file would also change the form token's hash)."""
        assert step.locator is not None
        vals = self._template_values(step)
        ((name, ref),) = vals.items()
        if self.cfg.file_source is None:
            raise PolicyError("uploads are not available")
        data = await self.cfg.file_source(name)
        if data is None:
            raise PolicyError("attachment missing or expired")
        kind = ref.rsplit(":", 1)[-1]
        if f"sha256:{hashlib.sha256(data).hexdigest()}:{kind}" != ref:
            raise PolicyError("attachment does not match the reviewed file")
        try:
            scanned = scan(data)
        except FileRejectedError as e:
            raise PolicyError("attachment refused") from e
        if scanned.kind != kind:
            raise PolicyError("attachment type changed")
        # Handed to the browser from memory: the file never touches the worker's disk.
        await self.d.upload(step.locator, data, scanned.kind, step.timeout_ms)
        self.typed.update(vals)
        return {name: masked_value(self.skill.slots[name], ref)}

    def _template_values(self, step: Step) -> dict[str, str]:
        from kural.contracts.skill import template_fields

        assert step.value is not None
        return {f: self.slots[f] for f in template_fields(step.value)}

    async def _do(self, step: Step) -> dict[str, str]:
        t = step.timeout_ms
        masked: dict[str, str] = {}
        if step.action == Action.GOTO:
            assert step.url is not None
            check_host(step.url, self.skill)
            await self.d.goto(step.url, t)
        elif step.secret:
            assert step.locator is not None
            # Tell the API this step (and only this step) may accept a one-time secret.
            await self.ch.set_pending(
                self.cfg.run_id, step.id, {"kind": "secret"}, ttl=int(self.cfg.secret_timeout_s) + 5
            )
            await self._emit(
                "secret.required",
                step_id=step.id,
                input_kind=step.input_kind,
                label=step.secret_prompt
                or Bilingual(ta="உங்கள் ரகசிய எண்ணை உள்ளிடவும்", en="Enter your secret PIN"),
            )
            secret = await self.ch.wait_secret(self.cfg.run_id, step.id, self.cfg.secret_timeout_s)
            await self.ch.clear_pending(self.cfg.run_id, step.id)
            if secret is None:
                if await self.ch.cancelled(self.cfg.run_id):
                    raise RunCancelledError
                raise PolicyError("secret not provided")
            sensitive_values.add(secret)  # belt-and-braces: mask if it ever hits a log
            self._secrets.append(secret)
            self._typed_locators.append(step.locator)
            try:
                await self.d.fill(step.locator, secret, t)
            finally:
                secret = None  # drop our reference immediately
            await self._audit("secret.entered", {"step_id": step.id})
            masked["secret"] = SECRET_MASK
        elif step.action == Action.CAPTCHA:
            masked = await self._captcha(step)
        elif step.action in (Action.FILL, Action.SELECT):
            assert step.locator is not None and step.value is not None
            vals = self._template_values(step)
            value = render(step.value, vals)
            if step.action == Action.FILL:
                self._typed_locators.append(step.locator)
                await self.d.fill(step.locator, value, t)
            else:
                await self.d.select(step.locator, value, t)
            self.typed.update(vals)
            masked = {k: masked_value(self.skill.slots[k], v) for k, v in vals.items()}
        elif step.action == Action.UPLOAD:
            masked = await self._upload(step)
        elif step.action == Action.CLICK:
            assert step.locator is not None
            await self.d.click(step.locator, t)
        elif step.action == Action.CHECK:
            assert step.locator is not None
            await self.d.check(step.locator, t)
        elif step.action == Action.DOWNLOAD:
            assert step.locator is not None
            await self._download(step)
        elif step.action == Action.WAIT_FOR:
            assert step.locator is not None
            await self.d.wait_for(step.locator, t)
        elif step.action == Action.EXTRACT:
            assert step.extract_as is not None
            spec = self.skill.extract[step.extract_as]
            raw = await self.d.text_of(spec.locator, t)
            # Page text is parsed into a typed value; the raw string goes nowhere else.
            self.result.extracted[step.extract_as] = parse_extract(
                spec.type, raw, pattern=spec.pattern, max_len=spec.max_len
            )
        return masked
