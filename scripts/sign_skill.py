"""Sign skill YAML files: writes <skill>.sig next to each.

Usage: python scripts/sign_skill.py skills/practice/*.yaml
Needs SKILL_SIGNING_KEY (dev: from .env.local). Validates schema before signing.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kural.crypto.keyring import KeyRing
from kural.crypto.signing import sign_skill
from kural.skills.loader import parse_skill
from scripts._env import load_env_files


def main(argv: list[str]) -> int:
    load_env_files()
    ring = KeyRing.parse(os.environ["SKILL_SIGNING_KEY"], expected_len=32)
    paths = [Path(a) for a in argv] or sorted(Path("skills").rglob("*.yaml"))
    for p in paths:
        text = p.read_text()
        parse_skill(text)  # never sign an invalid skill
        p.with_suffix(".sig").write_text(sign_skill(text, ring) + "\n")
        print(f"signed {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
