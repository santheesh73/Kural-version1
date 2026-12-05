"""Planner: utterance -> PlannerProposal. Pure function of (utterance, catalog)."""

from __future__ import annotations

import json
import unicodedata

from kural.contracts.common import Bilingual
from kural.contracts.planner import PlannerProposal
from kural.planner.catalog import CatalogEntry
from kural.planner.llm import LLM
from kural.planner.validation import validate_proposal

_RULES: list[tuple[tuple[str, ...], str]] = [
    # Order matters: more specific intents first.
    (("download", "pdf", "copy", "டவுன்லோட்", "பதிவிறக்"), "practice_bill_download"),
    (("account", "login", "last pay", "கணக்கு", "கட்டினேன்"), "practice_login_status"),
    (("submit", "request", "complaint", "புகார்", "கோரிக்கை", "விண்ணப்ப"), "practice_submit_request"),
    (("bill", "பில்", "கட்டணம்", "கரண்ட்", "மின்"), "practice_bill_status"),
]
_CHOICE_WORDS = {
    "meter_check": ("meter", "மீட்டர்"),
    "name_change": ("name", "பெயர்"),
    "new_connection": ("connection", "இணைப்பு"),
}


class FakePlanner:
    """Keyword planner for offline dev/CI. Same output contract as the LLM planner."""

    def propose(self, utterance: str, catalog: dict[str, CatalogEntry]) -> PlannerProposal:
        text = unicodedata.normalize("NFC", utterance).casefold()
        for words, skill_id in _RULES:
            if skill_id in catalog and any(w in text for w in words):
                entry = catalog[skill_id]
                slots: dict[str, str] = {}
                for slot in entry.user_slots:
                    for choice in entry.choices.get(slot, ()):
                        if any(w in text for w in _CHOICE_WORDS.get(choice, (choice,))):
                            slots[slot] = choice
                missing = [s for s in entry.user_slots if s not in slots]
                q = (
                    Bilingual(ta="எந்த வகை கோரிக்கை?", en="Which type of request?")
                    if missing
                    else None
                )
                return validate_proposal(
                    {
                        "skill_id": skill_id,
                        "slots": slots,
                        "missing_slots": missing,
                        "clarifying_question": q.model_dump() if q else None,
                        "confidence": 0.9,
                    },
                    catalog,
                )
        raise LookupError("no matching skill")


SYSTEM_PROMPT = (
    "You map a Tamil/English request to ONE skill from the catalog. Output ONLY JSON "
    '{"skill_id","slots","missing_slots","clarifying_question","confidence"}. '
    "You cannot perform actions."
)


class LLMPlanner:
    def __init__(self, llm: LLM) -> None:
        self._llm = llm

    def propose(self, utterance: str, catalog: dict[str, CatalogEntry]) -> PlannerProposal:
        cat = {k: {"title": v.title_en, "slots": list(v.user_slots)} for k, v in catalog.items()}
        raw = self._llm.complete(
            SYSTEM_PROMPT, json.dumps({"catalog": cat, "utterance": utterance})
        )
        return validate_proposal(raw, catalog)
