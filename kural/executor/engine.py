"""Step engine: runs ONE verified skill deterministically.

Security invariants (each has a test):
- write/irreversible steps run only with Guard tokens bound to the exact typed values;
- secrets come only from the one-time channel, are never logged/emitted/stored;
- after every step the page must still be on an allow-listed host;
- page text is parsed as typed data only and never reaches the planner/LLM.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

from kural.audit.chain import AuditSink
from kural.contracts.common import Bilingual
from kural.contracts.events import RunEvent
from kural.contracts.receipt import ReceiptAction
from kural.contracts.skill import Action, Risk, Skill, Step
from kural.core.clock import Clock
from kural.core.errors import KuralError, PolicyError, TokenError
from kural.core.redaction import sensitive_values
from kural.crypto.keyring import KeyRing
from kural.executor.channels import Channels
from kural.executor.driver import Driver
from kural.executor.extractors import PARSERS, ExtractError
from kural.guard.policy import check_host, check_runtime_url
from kural.guard.readback import masked_value, spoken_value
from kural.guard.tokens import Expected, NonceStore, TokenKind, required_kinds, verify_authorisation
from kural.guard.values import values_hash

log = logging.getLogger("kural.executor")

Outcome = Literal["succeeded", "blocked", "failed"]
SECRET_MASK = "••••"  # noqa: S105 — a display mask, not a credential
RepairHook = Callable[[str, str], Awaitable[None]]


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


@dataclass
class RunResult:
    outcome: Outcome
    started_at: datetime
    ended_at: datetime | None = None
    extracted: dict[str, str] = field(default_factory=dict)
    speak: Bilingual | None = None
    actions: list[ReceiptAction] = field(default_factory=list)
    reason: str | None = None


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
    ) -> None:
        self.skill = skill
        self.version = version
        self.slots = slots
        self.d = driver
        self.ch = channels
        self.audit = audit
        self.cfg = cfg
        self.repair = repair
        self.typed: dict[str, str] = {}  # slot -> value actually typed into the page
        self._secrets: list[str] = []
        self.result = RunResult("failed", started_at=cfg.clock.now())

    async def _emit(self, type_: str, **kw: object) -> None:
        await self.ch.emit(RunEvent(type=type_, run_id=self.cfg.run_id, **kw))  # type: ignore[arg-type,unused-ignore]

    async def _audit(self, event_type: str, payload: dict[str, object]) -> None:
        await self.audit.append("executor", event_type, payload, run_id=self.cfg.run_id)

    async def _block(self, reason: str, step_id: str | None = None) -> RunResult:
        self.result.outcome = "blocked"
        self.result.reason = reason
        await self._audit("run.blocked", {"reason": reason, "step_id": step_id})
        # The reason is a machine code for the UI/audit; what is spoken is the skill's own
        # plain on_failure line, so no page text or internals are ever read out.
        await self._emit("run.blocked", reason=reason, step_id=step_id, speak=self.skill.on_failure)
        return self._finish()

    async def _fail(self, reason: str, step_id: str) -> RunResult:
        self.result.outcome = "failed"
        self.result.reason = reason
        await self._emit("step.failed", step_id=step_id, reason=reason)
        await self._emit(
            "progress.say",
            say=Bilingual(
                ta="மன்னிக்கவும், இந்த இணையதளம் மாறியுள்ளது. இப்போது தொடர முடியவில்லை.",
                en="Sorry, the website has changed and I can't continue right now.",
            ),
        )
        await self._audit("run.failed", {"reason": reason, "step_id": step_id})
        return self._finish()

    def _finish(self) -> RunResult:
        self.result.ended_at = self.cfg.clock.now()
        return self.result

    async def run(self) -> RunResult:
        try:
            return await self._run()
        finally:
            for v in self._secrets:
                sensitive_values.discard(v)
            self._secrets.clear()

    async def _run(self) -> RunResult:
        await self._emit("run.started")
        await self._audit("run.started", {"skill_id": self.skill.id, "version": self.version})
        for step in self.skill.steps:
            try:
                res = await self._step(step)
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

        masked: dict[str, str] = {}
        try:
            masked = await self._do(step)
        except ExtractError:
            return await self._fail("extract_failed", step.id)
        except KuralError:
            raise  # policy/token errors are decisions, not page drift
        except Exception as e:  # Playwright errors: treat as drift, never retry blindly
            log.warning("step %s action error: %s", step.id, type(e).__name__)
            return await self._post_failed(step, f"action_error:{type(e).__name__}")

        check_runtime_url(self.d.current_url(), self.skill)
        if step.post and not await self.d.check_post(step.post, step.timeout_ms):
            return await self._post_failed(step, "postcondition_failed")

        self.result.actions.append(
            action.model_copy(update={"confirmed_by": confirmed_by, "masked_values": masked})
        )
        await self._emit("step.passed", step_id=step.id)
        await self._audit("step.passed", {"step_id": step.id, "confirmed_by": confirmed_by})
        return None

    async def _post_failed(self, step: Step, reason: str) -> RunResult:
        if self.repair:
            await self.repair(step.id, reason)
        if step.risk != Risk.READ:
            return await self._block(reason, step.id)
        return await self._fail(reason, step.id)

    async def _authorise(self, step: Step) -> list[TokenKind] | RunResult:
        kinds = required_kinds(step.risk)
        # Bind to what we ACTUALLY typed — not what the planner proposed.
        vals = dict(self.typed)
        if step.value is not None:
            vals.update(self._template_values(step))
        vh = values_hash(self.skill.id, step.id, vals)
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
            return await self._block("not_confirmed", step.id)
        base = Expected(
            user_id=self.cfg.user_id,
            run_id=self.cfg.run_id,
            step_id=step.id,
            skill_id=self.skill.id,
            skill_version=self.version,
            values_hash=vh,
            kind="user",
        )
        try:
            confirmed = await verify_authorisation(
                tokens,
                step.risk,
                base,
                public_ring=self.cfg.public_ring,
                nonces=self.cfg.nonces,
                clock=self.cfg.clock,
            )
        except TokenError as e:
            await self._audit("token.rejected", {"step_id": step.id, "reason": str(e)})
            return await self._block(f"token_rejected: {e}", step.id)
        await self._audit("token.verified", {"step_id": step.id, "kinds": confirmed})
        return confirmed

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
                input_kind="numeric",
                label=Bilingual(ta="உங்கள் ரகசிய எண்ணை உள்ளிடவும்", en="Enter your secret PIN"),
            )
            secret = await self.ch.wait_secret(self.cfg.run_id, step.id, self.cfg.secret_timeout_s)
            await self.ch.clear_pending(self.cfg.run_id, step.id)
            if secret is None:
                raise PolicyError("secret not provided")
            sensitive_values.add(secret)  # belt-and-braces: mask if it ever hits a log
            self._secrets.append(secret)
            try:
                await self.d.fill(step.locator, secret, t)
            finally:
                secret = None  # drop our reference immediately
            await self._audit("secret.entered", {"step_id": step.id})
            masked["secret"] = SECRET_MASK
        elif step.action in (Action.FILL, Action.SELECT):
            assert step.locator is not None and step.value is not None
            vals = self._template_values(step)
            value = render(step.value, vals)
            if step.action == Action.FILL:
                await self.d.fill(step.locator, value, t)
            else:
                await self.d.select(step.locator, value, t)
            self.typed.update(vals)
            masked = {k: masked_value(self.skill.slots[k], v) for k, v in vals.items()}
        elif step.action == Action.CLICK:
            assert step.locator is not None
            await self.d.click(step.locator, t)
        elif step.action == Action.WAIT_FOR:
            assert step.locator is not None
            await self.d.wait_for(step.locator, t)
        elif step.action == Action.EXTRACT:
            assert step.extract_as is not None
            spec = self.skill.extract[step.extract_as]
            raw = await self.d.text_of(spec.locator, t)
            # Page text is parsed into a typed value; the raw string goes nowhere else.
            self.result.extracted[step.extract_as] = PARSERS[spec.type](raw)
        return masked
