"""Proxy allow-list consistency: a skill may only run if its hosts are in the egress ACL."""

from __future__ import annotations

from pathlib import Path

from kural.contracts.skill import Skill


def read_allowlist(path: str | Path) -> set[str]:
    p = Path(path)
    if not p.exists():
        return set()
    return {
        line.strip().lstrip(".").lower()
        for line in p.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    }


def missing_from_acl(skill: Skill, acl: set[str]) -> list[str]:
    return [h for h in skill.domain_allowlist if h.lower() not in acl]
