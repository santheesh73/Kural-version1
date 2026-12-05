"""Load a skill only if it is signed, untampered, schema-valid and egress-allowed."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import ValidationError

from kural.contracts.skill import Skill
from kural.core.errors import SkillSignatureError, SkillValidationError
from kural.crypto.keyring import KeyRing
from kural.crypto.signing import verify_skill
from kural.guard.allowlist import missing_from_acl


@dataclass(frozen=True)
class LoadedSkill:
    skill: Skill
    yaml_text: str
    signature: str


def parse_skill(yaml_text: str) -> Skill:
    try:
        return Skill.model_validate(yaml.safe_load(yaml_text))
    except (ValidationError, yaml.YAMLError) as e:
        raise SkillValidationError(str(e)) from e


def load_verified(
    yaml_text: str, signature: str | None, public_ring: KeyRing, acl: set[str] | None
) -> LoadedSkill:
    # Order matters: verify the signature BEFORE trusting any content.
    if not signature:
        raise SkillSignatureError("skill is unsigned")
    verify_skill(yaml_text, signature, public_ring)
    skill = parse_skill(yaml_text)
    if acl is not None:
        missing = missing_from_acl(skill, acl)
        if missing:
            raise SkillValidationError(f"hosts not in egress ACL: {missing}")
    return LoadedSkill(skill, yaml_text, signature)


def load_file(path: Path, public_ring: KeyRing, acl: set[str] | None) -> LoadedSkill:
    sig_path = path.with_suffix(".sig")
    sig = sig_path.read_text() if sig_path.exists() else None
    return load_verified(path.read_text(), sig, public_ring, acl)


def load_dir(root: Path, public_ring: KeyRing, acl: set[str] | None) -> dict[str, LoadedSkill]:
    out: dict[str, LoadedSkill] = {}
    for p in sorted(root.rglob("*.yaml")):
        ls = load_file(p, public_ring, acl)
        out[ls.skill.id] = ls
    return out
