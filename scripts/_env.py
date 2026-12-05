from __future__ import annotations

import os
from pathlib import Path


def load_env_files() -> None:
    """Load .env then .env.local into os.environ (existing env wins)."""
    for name in (".env", ".env.local"):
        p = Path(name)
        if p.exists():
            for line in p.read_text().splitlines():
                if "=" in line and not line.lstrip().startswith("#"):
                    k, _, v = line.partition("=")
                    os.environ.setdefault(k.strip(), v.strip())
