"""values_hash: binds a confirmation token to the exact values about to be submitted."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

from kural.contracts.skill import Skill
from kural.core.canonical import canonical_json, sha256_hex

TokenScope = Literal["step", "form"]


def values_hash(skill_id: str, step_id: str, values: Mapping[str, str]) -> str:
    return sha256_hex(
        canonical_json({"skill_id": skill_id, "step_id": step_id, "values": dict(values)})
    )


def token_scope(skill: Skill, step_id: str) -> TokenScope:
    """Decided from the signed skill alone, never from what the executor reports."""
    return "form" if skill.form is not None and skill.form.submit_step == step_id else "step"


def form_fields(skill: Skill) -> list[str]:
    assert skill.form is not None
    return [f for sec in skill.form.sections for f in sec.fields]


def form_values_hash(skill: Skill, values: Mapping[str, str]) -> str:
    """One hash over every field of the form, in form order (a list, so the order is
    part of what is signed). A missing field is a KeyError: nothing partial is hashed."""
    assert skill.form is not None
    return sha256_hex(
        canonical_json(
            {
                "skill_id": skill.id,
                "scope": "form",
                "step_id": skill.form.submit_step,
                "fields": [[name, values[name]] for name in form_fields(skill)],
            }
        )
    )


def bound_hash(skill: Skill, step_id: str, values: Mapping[str, str]) -> str:
    """The hash a token for ``step_id`` must carry: the form hash for a form's submit
    step, the per-step hash otherwise."""
    if token_scope(skill, step_id) == "form":
        return form_values_hash(skill, values)
    return values_hash(skill.id, step_id, values)
