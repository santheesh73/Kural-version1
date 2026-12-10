"""Planner-facing catalogue entry: what a skill is for and which slots it takes.

Built from signed, published skills only (authored text, never page text). Slot specs
are carried so the planner can describe slot shapes to the model and the dialog can
validate answers; the planner never sees profile *values*, only that a slot may be
filled from the saved profile.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from kural.contracts.common import Bilingual
from kural.contracts.skill import SlotSpec


@dataclass(frozen=True)
class CatalogEntry:
    skill_id: str
    title: Bilingual
    description: Bilingual | None = None
    examples: tuple[str, ...] = ()
    slots: dict[str, SlotSpec] = field(default_factory=dict)
    # A v2 form skill: the copilot asks every field itself (the planner's slot guesses
    # are dropped, so nothing personal is taken from the first utterance).
    form: bool = False

    @property
    def title_en(self) -> str:
        return self.title.en

    @property
    def slot_names(self) -> tuple[str, ...]:
        return tuple(self.slots)

    def choices(self, slot: str) -> tuple[str, ...]:
        return tuple(self.slots[slot].choices or ())
