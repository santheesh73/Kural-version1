"""Print the environment of one executor process for a LOCAL, non-Docker run (the E2E
stack), as `KEY=value` lines for `env -i`. It is what that process's compose service gets
and nothing else: its own database role and only the secrets in PROCESS_ENV (audit K-01).

    env -i PATH="$PATH" $(python scripts/executor_env.py worker) celery ...
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

from scripts.gen_keys import PROCESS_ENV, read_env

ROOT = Path(__file__).resolve().parents[1]
FILES = {"worker": ".env.worker", "sandbox": ".env.sandbox", "maintenance": ".env.maint"}


def process_env(component: str, root: Path = ROOT) -> dict[str, str]:
    base = read_env(root / ".env")
    keys = {**base, **read_env(root / ".env.local")}
    role, names = PROCESS_ENV[FILES[component]]
    u = urlsplit(base["DATABASE_URL"].replace("+asyncpg", ""))
    pw = keys[f"{role.upper()}_DB_PASSWORD"]
    host = f"{u.hostname}:{u.port or 5432}"
    env = {
        "DATABASE_URL": f"postgresql+asyncpg://kural_{role}:{pw}@{host}{u.path}",
        "KURAL_COMPONENT": component,
        "REDIS_URL": keys.get("REDIS_URL", "redis://localhost:6379/0"),
        "KURAL_ENV": keys.get("KURAL_ENV", "dev"),
        "PYTHONPATH": str(root),
    }
    # Non-secret settings the E2E stack passes through (proxy, skills dir, host rules...).
    # The process runs from an empty directory, so repo-relative paths become absolute.
    for k, default in (
        ("SKILLS_DIR", "skills"),
        ("PROXY_ALLOWLIST_PATH", "infra/squid/allowlist.txt"),
        ("EXPLORE_REGISTRY_PATH", "kural/explore/official_domains.yaml"),
    ):
        env[k] = str((root / keys.get(k, default)).resolve())
    # Non-secret knobs a developer sets in the shell for the local browser.
    for k in ("BROWSER_HOST_RULES", "CHROMIUM_PATH", "PROXY_URL", "PLAYWRIGHT_BROWSERS_PATH"):
        v = os.environ.get(k) or keys.get(k)
        if v:
            env[k] = v
    # The process gets an empty HOME, so tell Playwright where the installed browsers are.
    cache = Path.home() / ".cache" / "ms-playwright"
    if "PLAYWRIGHT_BROWSERS_PATH" not in env and cache.is_dir():
        env["PLAYWRIGHT_BROWSERS_PATH"] = str(cache)
    env.update({n: keys[n] for n in names})
    return env


def main() -> int:
    print("\n".join(f"{k}={v}" for k, v in process_env(sys.argv[1]).items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
