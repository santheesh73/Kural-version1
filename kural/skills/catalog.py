"""Planner-facing catalog: just ids, titles and user-sayable slot names. No side effects."""

from __future__ import annotations

from collections.abc import Iterable

from kural.contracts.skill import Skill
from kural.planner.catalog import CatalogEntry


def to_catalog(skills: Iterable[Skill]) -> dict[str, CatalogEntry]:
    return {
        s.id: CatalogEntry(
            skill_id=s.id,
            title_en=s.title.en,
            title_ta=s.title.ta,
            # Profile-backed slots are filled from the encrypted profile at run time;
            # the planner never sees or asks for them (keeps PII out of LLM prompts).
            user_slots=tuple(n for n, sp in s.slots.items() if sp.profile_field is None),
            choices={n: tuple(sp.choices or ()) for n, sp in s.slots.items() if sp.choices},
        )
        for s in skills
    }
