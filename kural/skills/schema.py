"""Skill schema versions.

v1 skills (no ``schema_version``) load as-is: every v2 field has a default, and the
signature covers the YAML as written, so existing signed skills stay valid without
re-signing. A skill is upgraded to v2 only when it is next edited in the Forge, and the
upgraded YAML is signed again through the normal two-person review.
"""

from __future__ import annotations

from typing import Any

from kural.contracts.skill import Skill

CURRENT = 2


def upgrade_to_v2(data: dict[str, Any]) -> dict[str, Any]:
    """A v1 skill document as an equivalent v2 document (validated).

    Only ``schema_version`` changes, plus the v2 defaults made explicit. Behaviour is
    identical: no new language, form, reminder or fixture is invented here.
    """
    if data.get("schema_version", 1) == CURRENT:
        Skill.model_validate(data)
        return dict(data)
    v1 = Skill.model_validate(data)
    out = dict(data)
    out["schema_version"] = CURRENT
    out.setdefault("languages", list(v1.languages))
    Skill.model_validate(out)
    return out
