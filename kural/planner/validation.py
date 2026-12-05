"""Strict validation of the model's tool arguments. Invalid output is rejected,
never fixed up: unknown skill or slot, a choice outside the list, a PII slot holding
anything but an issued placeholder, an invented placeholder, extra fields -> error."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, ValidationError

from kural.contracts.common import Strict
from kural.contracts.planner import PlannerProposal
from kural.core.errors import PlannerValidationError
from kural.planner.catalog import CatalogEntry
from kural.planner.pii import PLACEHOLDER, Masked
from kural.planner.prompt import NONE

MAX_SLOT_CHARS = 200


class RawIntent(Strict):
    skill_id: str
    slots: dict[str, str] = Field(default_factory=dict)
    confidence: float = Field(ge=0.0, le=1.0)
    alternative: str = NONE
    language: Literal["ta", "en"] = "ta"


def validate_intent(
    raw: Any, catalog: dict[str, CatalogEntry], masked: Masked
) -> PlannerProposal | None:
    """Returns None when the model says nothing in the catalogue fits."""
    try:
        if not isinstance(raw, dict):
            raise TypeError("tool arguments must be an object")
        it = RawIntent.model_validate(raw)
    except (TypeError, ValidationError) as e:
        raise PlannerValidationError("planner output is not a valid proposal") from e
    if it.skill_id == NONE:
        if it.slots:
            raise PlannerValidationError("slots without a skill")
        return None
    entry = catalog.get(it.skill_id)
    if entry is None:
        raise PlannerValidationError("unknown skill_id")
    if it.alternative != NONE and it.alternative not in catalog:
        raise PlannerValidationError("unknown alternative")
    if set(it.slots) - set(entry.slots):
        raise PlannerValidationError("unknown slot names")
    slots: dict[str, str] = {}
    for name, value in it.slots.items():
        spec = entry.slots[name]
        if len(value) > MAX_SLOT_CHARS or masked.unknown(value):
            raise PlannerValidationError("slot value not from the utterance")
        if spec.choices is not None and value not in spec.choices:
            raise PlannerValidationError("slot value not an allowed choice")
        if (spec.pii or spec.type in ("digits", "date")) and not PLACEHOLDER.fullmatch(value):
            # Digits/PII may only be routed by placeholder: the model never writes a
            # number itself, so it can't invent or alter one.
            raise PlannerValidationError("pii/digit slot must be a placeholder")
        slots[name] = masked.restore(value, digits_only=spec.type == "digits")
    alt = it.alternative if it.alternative not in (NONE, it.skill_id) else None
    return PlannerProposal(
        skill_id=it.skill_id,
        slots=slots,
        missing_slots=[n for n in entry.slots if n not in slots],
        confidence=it.confidence,
        alternative=alt,
        language=it.language,
    )


def validate_choice(raw: Any, choices: tuple[str, ...]) -> str | None:
    if not isinstance(raw, dict) or set(raw) != {"choice"} or not isinstance(raw["choice"], str):
        raise PlannerValidationError("choice output is not valid")
    c = raw["choice"]
    if c == NONE:
        return None
    if c not in choices:
        raise PlannerValidationError("choice not in list")
    return c
