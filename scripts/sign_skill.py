"""Sign skill YAML files: writes <skill>.sig next to each.

Usage: python scripts/sign_skill.py skills/practice/*.yaml
Needs SKILL_SIGNING_KEY (dev: from .env.local). Validates schema before signing.
With no arguments it signs every skill under skills/ and the explore registry
(kural/explore/official_domains.yaml), which is validated the same way.
``--registry PATH`` signs only that registry file (the integration tests use their own).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kural.crypto.keyring import KeyRing
from kural.crypto.signing import sign_registry, sign_skill
from kural.explore.registry import parse_registry
from kural.skills.loader import is_review_only, parse_skill
from scripts._env import load_env_files


def main(argv: list[str]) -> int:
    load_env_files()
    ring = KeyRing.parse(os.environ["SKILL_SIGNING_KEY"], expected_len=32)
    if argv[:1] == ["--registry"] and len(argv) == 2:
        _sign_registry(Path(argv[1]), ring)
        return 0
    paths = [Path(a) for a in argv] or sorted(Path("skills").rglob("*.yaml"))
    for p in paths:
        if is_review_only(p, Path("skills")):
            # Live skills are signed only by the publishing service, after two-person
            # review (docs/live-skills.md); never by a developer key on disk.
            print(f"skipped {p} (live skill: review drafts are signed only on approval)")
            continue
        text = p.read_text()
        parse_skill(text)  # never sign an invalid skill
        p.with_suffix(".sig").write_text(sign_skill(text, ring) + "\n")
        print(f"signed {p}")
    if not argv:
        _sign_registry(Path("kural/explore/official_domains.yaml"), ring)
    return 0


def _sign_registry(reg: Path, ring: KeyRing) -> None:
    text = reg.read_text()
    parse_registry(text)  # never sign an invalid registry
    reg.with_name(reg.name + ".sig").write_text(sign_registry(text, ring) + "\n")
    print(f"signed {reg}")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
