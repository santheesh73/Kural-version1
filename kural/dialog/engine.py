"""Dialog: turns a planner proposal into a startable run, one question at a time.

Pure and deterministic apart from the injected planner. Every question Kural speaks is
authored text (the skill's ``ask`` or ``core.i18n``), never model output. Yes/no answers
go through the deterministic Guard matcher (``kural.guard.confirm``), never an LLM.

Order of questions:
1. If the planner is unsure (``low <= confidence < high``): "Do you want: <title>?"
   for the best guess, then the second-best. Below ``low`` (or no match): ask once to
   rephrase, then give up.
2. For each slot of the chosen skill, in the skill's order, that the user hasn't given:
   - a profile-backed slot with a saved value: "Use your saved number ending 4 4 1 7?"
     (only the last 4 characters are known here); yes -> the run reads the saved value
     at execution time; no -> ask for it;
   - otherwise the skill's own ``ask``.
3. All slots known -> start the run.

Slot answers are parsed without the model where possible (digits, text); only choice
slots may use the planner's constrained ``choose`` (an enum, validated).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from kural.contracts.common import Bilingual
from kural.contracts.planner import PlannerProposal
from kural.core.errors import PlannerValidationError
from kural.core.i18n import t
from kural.guard.confirm import classify
from kural.planner.catalog import CatalogEntry
from kural.planner.planner import Planner
from kural.voice.commands import detect
from kural.voice.normalise import normalise

Expect = Literal["slot", "profile_offer", "confirm_skill", "rephrase"]
Status = Literal["started", "needs_input", "no_match", "cancelled", "form"]

MAX_TURNS = 12  # a whole conversation; then start again rather than loop forever
MAX_RETRIES = 3  # per question (silent, unclear or invalid answers)
_DIGIT = re.compile(r"\d")


class DialogState(BaseModel):
    """Kept between turns (the API encrypts it at rest: it may hold slot values).
    Mutable (the engine advances it); unknown fields are still refused."""

    model_config = ConfigDict(extra="forbid")

    lang: Literal["ta", "en"] = "ta"
    skill_id: str | None = None
    slots: dict[str, str] = Field(default_factory=dict)
    use_profile: list[str] = Field(default_factory=list)
    declined_profile: list[str] = Field(default_factory=list)
    expect: Expect | None = None
    slot: str | None = None
    candidates: list[str] = Field(default_factory=list)
    candidate_slots: dict[str, str] = Field(default_factory=dict)
    turns: int = 0
    retries: int = 0
    rephrased: bool = False


@dataclass(frozen=True)
class Outcome:
    status: Status
    state: DialogState | None  # None once the conversation is over
    say: Bilingual | None = None
    skill_id: str | None = None
    # Only for status "started": the run's user-given slots. Profile-backed slots the
    # user accepted are absent: the executor reads them from the encrypted profile.
    run_slots: dict[str, str] | None = None


@dataclass(frozen=True)
class Context:
    catalog: dict[str, CatalogEntry]
    planner: Planner
    saved_last4: dict[str, str]  # profile field -> last 4 characters (never the value)
    high: float = 0.75
    low: float = 0.4


def _fmt(msg: Bilingual, **kw: tuple[str, str]) -> Bilingual:
    return Bilingual(
        ta=msg.ta.format(**{k: v[0] for k, v in kw.items()}),
        en=msg.en.format(**{k: v[1] for k, v in kw.items()}),
    )


def _join(*msgs: Bilingual) -> Bilingual:
    return Bilingual(ta=" ".join(m.ta for m in msgs), en=" ".join(m.en for m in msgs))


def _spaced(last4: str) -> str:
    # "4 4 1 7" is read digit by digit by TTS and is easy to follow on screen.
    return " ".join(last4)


def _end(status: Status, say: Bilingual | None) -> Outcome:
    return Outcome(status, None, say=say)


class Dialog:
    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx

    # --- entry points ------------------------------------------------------------

    async def begin(self, utterance: str, lang: Literal["ta", "en"]) -> Outcome:
        state = DialogState(lang=lang)
        text = normalise(utterance)
        if detect(text) == "stop":
            return _end("cancelled", t("run.cancelled"))
        return await self._route(state, await self._propose(text))

    async def reply(
        self,
        state: DialogState,
        utterance: str,
        *,
        confidence: float | None = None,
        silence: bool = False,
    ) -> Outcome:
        state.turns += 1
        if state.turns > MAX_TURNS:
            return _end("no_match", t("dialog.too_long"))
        text = normalise(utterance)
        if detect(text) == "stop":
            return _end("cancelled", t("run.cancelled"))
        if silence or not text:
            return self._retry(state, t("dialog.silence"))
        if state.expect == "rephrase":
            return await self._route(state, await self._propose(text))
        if state.expect == "confirm_skill":
            return await self._on_confirm_skill(state, text, confidence)
        if state.expect == "profile_offer":
            return await self._on_profile_offer(state, text, confidence)
        if state.expect == "slot":
            return await self._on_slot(state, text)
        return _end("no_match", t("dialog.no_match"))

    def question(self, state: DialogState) -> Bilingual:
        """The pending question, for "repeat" or a retry."""
        if state.expect == "confirm_skill" and state.candidates:
            e = self.ctx.catalog[state.candidates[0]]
            return _fmt(t("dialog.did_you_mean"), title=(e.title.ta, e.title.en))
        if state.expect == "profile_offer" and state.skill_id and state.slot:
            spec = self.ctx.catalog[state.skill_id].slots[state.slot]
            l4 = _spaced(self.ctx.saved_last4.get(spec.profile_field or "", ""))
            return _fmt(t("dialog.use_saved"), last4=(l4, l4))
        if state.expect == "slot" and state.skill_id and state.slot:
            return self.ctx.catalog[state.skill_id].slots[state.slot].ask
        return t("dialog.rephrase")

    # --- steps -------------------------------------------------------------------

    async def _propose(self, text: str) -> PlannerProposal | None:
        try:
            return await self.ctx.planner.propose(text, self.ctx.catalog)
        except PlannerValidationError:
            # Invalid model output is never repaired; to the user it's "didn't understand".
            return None

    async def _route(self, state: DialogState, p: PlannerProposal | None) -> Outcome:
        if p is None or p.confidence < self.ctx.low:
            if state.rephrased:
                return _end("no_match", t("dialog.no_match"))
            state.rephrased = True
            return self._ask(state, "rephrase")
        if p.confidence >= self.ctx.high:
            return self._accept(state, p.skill_id, p.slots)
        state.candidates = [p.skill_id] + ([p.alternative] if p.alternative else [])
        state.candidate_slots = p.slots
        return self._ask(state, "confirm_skill")

    def _accept(self, state: DialogState, skill_id: str, slots: dict[str, str]) -> Outcome:
        entry = self.ctx.catalog[skill_id]
        state.skill_id, state.candidates, state.candidate_slots = skill_id, [], {}
        if entry.form:
            # The form copilot takes over: one question at a time, with a review.
            return Outcome("form", None, skill_id=skill_id)
        # Values that fail the skill's own validation are dropped and asked for again,
        # never typed and never "corrected".
        state.slots = {k: v for k, v in slots.items() if entry.slots[k].accepts(v)}
        return self._next(state)

    def _next(self, state: DialogState) -> Outcome:
        assert state.skill_id is not None
        state.retries = 0
        for name, spec in self.ctx.catalog[state.skill_id].slots.items():
            if name in state.slots or name in state.use_profile:
                continue
            saved = spec.profile_field and self.ctx.saved_last4.get(spec.profile_field)
            if saved and name not in state.declined_profile:
                return self._ask(state, "profile_offer", name)
            return self._ask(state, "slot", name)
        return Outcome("started", None, skill_id=state.skill_id, run_slots=dict(state.slots))

    def _ask(self, state: DialogState, expect: Expect, slot: str | None = None) -> Outcome:
        state.expect, state.slot = expect, slot
        return Outcome("needs_input", state, say=self.question(state), skill_id=state.skill_id)

    def _retry(self, state: DialogState, why: Bilingual) -> Outcome:
        state.retries += 1
        if state.retries >= MAX_RETRIES:
            return _end("no_match", t("dialog.too_long"))
        return Outcome(
            "needs_input", state, say=_join(why, self.question(state)), skill_id=state.skill_id
        )

    async def _on_confirm_skill(
        self, state: DialogState, text: str, confidence: float | None
    ) -> Outcome:
        verdict = classify(text, confidence=confidence)
        if verdict == "yes":
            # candidate_slots belong to candidates[0] (cleared when a guess is refused).
            return self._accept(state, state.candidates[0], state.candidate_slots)
        if verdict == "no":
            state.candidates = state.candidates[1:]
            state.candidate_slots = {}  # they belonged to the rejected guess
            if state.candidates:
                return self._ask(state, "confirm_skill")
            if state.rephrased:
                return _end("no_match", t("dialog.no_match"))
            state.rephrased = True
            return self._ask(state, "rephrase")
        # Neither yes nor no: most people restate what they want. Plan it afresh.
        return await self._route(state, await self._propose(text))

    async def _on_profile_offer(
        self, state: DialogState, text: str, confidence: float | None
    ) -> Outcome:
        assert state.slot is not None
        verdict = classify(text, confidence=confidence)
        if verdict == "yes":
            state.use_profile.append(state.slot)
            return self._next(state)
        if verdict == "no":
            state.declined_profile.append(state.slot)
            return self._next(state)
        if _DIGIT.search(text):
            # They just said the number instead of yes/no: take it as the answer.
            state.declined_profile.append(state.slot)
            state.expect = "slot"
            return await self._on_slot(state, text)
        return self._retry(state, t("confirm.ask_yes_no"))

    async def _on_slot(self, state: DialogState, text: str) -> Outcome:
        assert state.skill_id is not None and state.slot is not None
        entry = self.ctx.catalog[state.skill_id]
        spec = entry.slots[state.slot]
        value: str | None
        if spec.choices:
            try:
                value = await self.ctx.planner.choose(text, entry, state.slot)
            except PlannerValidationError:
                value = None
        elif spec.type == "digits":
            value = "".join(_DIGIT.findall(text)) or None
        else:
            value = text.strip() or None
        if value is None or not spec.accepts(value):
            return self._retry(state, t("dialog.retry"))
        state.slots[state.slot] = value
        return self._next(state)
