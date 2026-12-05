from __future__ import annotations

import os
from pathlib import Path


def load_env_files() -> None:
    """Load .env then .env.local into os.environ.

    Real environment variables win; among the files, .env.local overrides .env (so empty
    placeholders copied from .env.example don't shadow generated keys).
    """
    merged: dict[str, str] = {}
    for name in (".env", ".env.local"):
        p = Path(name)
        if p.exists():
            for line in p.read_text().splitlines():
                if "=" in line and not line.lstrip().startswith("#"):
                    k, _, v = line.partition("=")
                    merged[k.strip()] = v.strip().strip('"')
    for k, v in merged.items():
        os.environ.setdefault(k, v)
