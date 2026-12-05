"""Strict validation of planner output. Invalid proposals are rejected, never fixed up."""

from __future__ import annotations

import json

from pydantic import ValidationError

from kural.contracts.planner import PlannerProposal
from kural.core.errors import PlannerValidationError
from kural.planner.catalog import CatalogEntry


def validate_proposal(
    raw: str | dict[str, object], catalog: dict[str, CatalogEntry]
) -> PlannerProposal:
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
        p = PlannerProposal.model_validate(data)
    except (ValueError, ValidationError) as e:
        raise PlannerValidationError("planner output is not a valid proposal") from e
    entry = catalog.get(p.skill_id)
    if entry is None:
        raise PlannerValidationError("unknown skill_id")
    unknown = (set(p.slots) | set(p.missing_slots)) - set(entry.user_slots)
    if unknown:
        raise PlannerValidationError("unknown slot names")
    for name, val in p.slots.items():
        allowed = entry.choices.get(name)
        if allowed and val not in allowed:
            raise PlannerValidationError("slot value not an allowed choice")
    return p
