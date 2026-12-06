"""Mechanical, re-validated edits to skill YAML (used by repair: one locator swap)."""

from __future__ import annotations

from typing import Any

import yaml

from kural.contracts.skill import Locator, Skill
from kural.skills.loader import parse_skill


def replace_locator(yaml_text: str, step_id: str, new: Locator, *, version: int) -> str:
    """Swap one step's locator (and any extract spec that used the same locator), set the
    new version, and return YAML that has passed the full skill schema again."""
    skill = parse_skill(yaml_text)
    old = skill.step(step_id).locator
    old_d = old.model_dump(exclude_none=True) if old else None
    new_d = new.model_dump(exclude_none=True)
    data: dict[str, Any] = yaml.safe_load(yaml_text)
    for st in data["steps"]:
        if st["id"] == step_id:
            st["locator"] = dict(new_d)
    for spec in (data.get("extract") or {}).values():
        if old_d is not None and spec.get("locator") == old_d:
            spec["locator"] = dict(new_d)
    data["version"] = version
    Skill.model_validate(data)  # never hand back something invalid
    header = f"# Repaired: step {step_id} locator updated (review the diff).\n"
    return header + yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)
