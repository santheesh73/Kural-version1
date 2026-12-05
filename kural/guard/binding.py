"""Guard-side binding: what exactly the user is being asked to approve.

Why: the read-back the user hears and the values_hash the token is bound to must
NOT come from the executor (it drives the browser and is the most exposed part).
The Guard derives both from the signed skill + values it resolves itself.
"""

from __future__ import annotations

from collections.abc import Mapping

from kural.contracts.common import Bilingual
from kural.contracts.skill import Skill, template_fields
from kural.guard.readback import build_readback
from kural.guard.values import values_hash


def bound_slots(skill: Skill, step_id: str) -> list[str]:
    """Every slot typed by a non-secret step up to and including `step_id`.

    Computed from the skill alone, so a compromised executor can't hide a value
    from the read-back by under-reporting what it typed.
    """
    names: set[str] = set()
    for step in skill.steps:
        if step.value is not None and not step.secret:
            names.update(template_fields(step.value))
        if step.id == step_id:
            return sorted(names)
    raise KeyError(step_id)


def binding(skill: Skill, step_id: str, values: Mapping[str, str]) -> tuple[str, Bilingual]:
    vals = {k: values[k] for k in bound_slots(skill, step_id)}
    return values_hash(skill.id, step_id, vals), build_readback(skill, step_id, vals)
