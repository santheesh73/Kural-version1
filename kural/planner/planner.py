"""Planner: utterance -> PlannerProposal. Pure function of (utterance, catalogue) plus
an injected LLM; it performs no I/O itself and never acts.

* ``LLMPlanner``: masks numbers/ids, sends catalogue + masked utterance, forces one tool
  call, validates it strictly (``validation.py``) and restores placeholders.
* ``KeywordPlanner``: deterministic offline planner (dev/CI, and the fallback when the
  LLM provider is unreachable). Same output contract.
* ``FallbackPlanner``: LLM first; on a *transport* failure only, the keyword planner.
  Invalid model output is not retried elsewhere: it is a no-match.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from typing import Protocol

from kural.contracts.planner import PlannerProposal
from kural.planner.catalog import CatalogEntry
from kural.planner.llm import LLM, LLMError
from kural.planner.pii import mask
from kural.planner.prompt import (
    CHOICE_PROMPT,
    SYSTEM_PROMPT,
    choice_message,
    choose_tool,
    propose_tool,
    user_message,
)
from kural.planner.validation import validate_choice, validate_intent

log = logging.getLogger(__name__)


class Planner(Protocol):
    async def propose(
        self, utterance: str, catalog: dict[str, CatalogEntry]
    ) -> PlannerProposal | None: ...

    async def choose(self, answer: str, entry: CatalogEntry, slot: str) -> str | None: ...


class LLMPlanner:
    def __init__(self, llm: LLM) -> None:
        self._llm = llm

    async def propose(
        self, utterance: str, catalog: dict[str, CatalogEntry]
    ) -> PlannerProposal | None:
        if not catalog:
            return None
        m = mask(utterance)
        raw = await self._llm.call_tool(
            SYSTEM_PROMPT, user_message(catalog, m.text), propose_tool(catalog)
        )
        return validate_intent(raw, catalog, m)

    async def choose(self, answer: str, entry: CatalogEntry, slot: str) -> str | None:
        choices = entry.choices(slot)
        hit = keyword_choice(answer, choices)
        if hit is not None:
            return hit  # exact/keyword match needs no model call
        m = mask(answer)
        raw = await self._llm.call_tool(
            CHOICE_PROMPT,
            choice_message(entry.slots[slot].ask.en, choices, m.text),
            choose_tool(choices),
        )
        return validate_choice(raw, choices)


# --- keyword planner -------------------------------------------------------------

_RULES: list[tuple[tuple[str, ...], str]] = [
    # Order matters: more specific intents first.
    (
        ("scholarship", "ஸ்காலர்ஷிப்", "உதவித்தொகை", "udhavithogai"),
        "practice_scholarship_apply",
    ),
    (("download", "pdf", "copy", "டவுன்லோட்", "பதிவிறக்"), "practice_bill_download"),
    (("account", "login", "last pay", "கணக்கு", "கட்டினேன்"), "practice_login_status"),
    (("pay my", "pay the", "pay bill", "கட்டு", "செலுத்து"), "practice_pay_bill"),
    (("submit", "request", "complaint", "புகார்", "கோரிக்கை", "விண்ணப்ப"), "practice_submit_request"),
    (("bill", "பில்", "கட்டணம்", "கரண்ட்", "மின்"), "practice_bill_status"),
]
# Spoken words for choice ids that don't read naturally ("meter_check").
CHOICE_WORDS: dict[str, tuple[str, ...]] = {
    "meter_check": ("meter", "மீட்டர்"),
    "name_change": ("name", "பெயர்"),
    "new_connection": ("connection", "new", "இணைப்பு", "புதிய"),
}
_TA = re.compile(r"[஀-௿]")
_WORD = re.compile(r"[\w஀-௿]+", re.UNICODE)


def _fold(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def keyword_choice(answer: str, choices: tuple[str, ...]) -> str | None:
    text = _fold(answer)
    hits = [
        c
        for c in choices
        if c in text
        or c.replace("_", " ") in text
        or any(w in text for w in CHOICE_WORDS.get(c, ()))
    ]
    return hits[0] if len(hits) == 1 else None


def _overlap(text: str, entry: CatalogEntry) -> float:
    words = set(_WORD.findall(text))
    ref = set(_WORD.findall(_fold(" ".join((entry.title.en, entry.title.ta, *entry.examples)))))
    return len(words & ref) / max(len(words), 1)


class KeywordPlanner:
    """Deterministic offline planner. Same contract as the LLM planner."""

    async def propose(
        self, utterance: str, catalog: dict[str, CatalogEntry]
    ) -> PlannerProposal | None:
        m = mask(utterance)
        text = _fold(m.text)
        skill_id = next(
            (s for words, s in _RULES if s in catalog and any(w in text for w in words)), None
        )
        confidence = 0.9
        if skill_id is None:
            scored = sorted(((_overlap(text, e), k) for k, e in catalog.items()), reverse=True)
            if not scored or scored[0][0] < 0.34:
                return None
            confidence, skill_id = min(scored[0][0], 0.7), scored[0][1]
        entry = catalog[skill_id]
        slots: dict[str, str] = {}
        nums = [ph for ph in m.values if ph.startswith("⟦NUM")]
        for name, spec in entry.slots.items():
            if spec.choices:
                hit = keyword_choice(text, tuple(spec.choices))
                if hit:
                    slots[name] = hit
            elif spec.type == "digits" and nums:
                value = m.restore(nums[0], digits_only=True)
                if spec.length is None or len(value) == spec.length:
                    slots[name] = value
                    nums.pop(0)
        return PlannerProposal(
            skill_id=skill_id,
            slots=slots,
            missing_slots=[n for n in entry.slots if n not in slots],
            confidence=confidence,
            language="ta" if _TA.search(utterance) else "en",
        )

    async def choose(self, answer: str, entry: CatalogEntry, slot: str) -> str | None:
        return keyword_choice(answer, entry.choices(slot))


# Kept for callers/tests written against the earlier name.
FakePlanner = KeywordPlanner


class FallbackPlanner:
    def __init__(self, primary: Planner, fallback: Planner) -> None:
        self._primary, self._fallback = primary, fallback

    async def propose(
        self, utterance: str, catalog: dict[str, CatalogEntry]
    ) -> PlannerProposal | None:
        try:
            return await self._primary.propose(utterance, catalog)
        except LLMError as e:
            log.warning("planner.fallback", extra={"reason": type(e).__name__})
            return await self._fallback.propose(utterance, catalog)

    async def choose(self, answer: str, entry: CatalogEntry, slot: str) -> str | None:
        try:
            return await self._primary.choose(answer, entry, slot)
        except LLMError as e:
            log.warning("planner.fallback", extra={"reason": type(e).__name__})
            return await self._fallback.choose(answer, entry, slot)
