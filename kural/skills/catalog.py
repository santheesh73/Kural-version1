"""Planner-facing catalogue built from signed, published skills. No side effects."""

from __future__ import annotations

from collections.abc import Iterable

from kural.contracts.skill import Skill
from kural.planner.catalog import CatalogEntry


def to_catalog(skills: Iterable[Skill]) -> dict[str, CatalogEntry]:
    return {
        s.id: CatalogEntry(
            skill_id=s.id,
            title=s.title,
            description=s.description,
            # Authored examples only (no PII by skill review); a few per language.
            examples=tuple(s.example_utterances.en[:3] + s.example_utterances.ta[:3]),
            # Slot *specs* only. Profile-backed slots are listed so the dialog can offer
            # the saved value ("ending 4417?"); the planner never sees profile values.
            slots=dict(s.slots),
            form=s.form is not None,
        )
        for s in skills
    }
