"""values_hash: binds a confirmation token to the exact values about to be submitted."""

from __future__ import annotations

from collections.abc import Mapping

from kural.core.canonical import canonical_json, sha256_hex


def values_hash(skill_id: str, step_id: str, values: Mapping[str, str]) -> str:
    return sha256_hex(
        canonical_json({"skill_id": skill_id, "step_id": step_id, "values": dict(values)})
    )
