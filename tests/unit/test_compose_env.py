"""Each Python container must reach Postgres and Redis by their service names.

Found by actually running the stack (audit K-02 follow-up): a YAML merge (`<<: *py-env`) is
shallow, so a service that also writes its own `environment:` block silently loses the
anchor's `DATABASE_URL`/`REDIS_URL`, falls back to the `localhost` in `.env`, and cannot
reach either. `yaml.safe_load` merges the same way compose does, so this reads what the
container would really get.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SERVICES: dict[str, dict[str, Any]] = yaml.safe_load((ROOT / "docker-compose.yml").read_text())[
    "services"
]
NEEDS_DB = ["api", "worker", "forge-sandbox", "maintenance"]
NEEDS_REDIS = ["api", "worker", "forge-sandbox", "maintenance", "beat"]


@pytest.mark.parametrize("name", NEEDS_DB)
def test_database_url_points_at_the_postgres_service(name: str) -> None:
    url = SERVICES[name]["environment"]["DATABASE_URL"]
    assert urlsplit(url).hostname == "postgres", f"{name}: {url}"


@pytest.mark.parametrize("name", NEEDS_REDIS)
def test_redis_url_points_at_the_redis_service(name: str) -> None:
    url = SERVICES[name]["environment"]["REDIS_URL"]
    assert urlsplit(url).hostname == "redis", f"{name}: {url}"


# --- who holds the database owner's login (audit K-07) --------------------------------------


def test_the_api_connects_as_the_non_owner_role() -> None:
    assert urlsplit(SERVICES["api"]["environment"]["DATABASE_URL"]).username == "kural_api"


def test_only_postgres_and_the_migrate_step_read_the_owner_password() -> None:
    holders = [
        name for name, svc in SERVICES.items() if ".env.postgres" in (svc.get("env_file") or [])
    ]
    assert sorted(holders) == ["migrate", "postgres"]


def test_the_migrate_step_runs_only_on_demand() -> None:
    # `docker compose up` must never start the one container that holds the owner login.
    assert SERVICES["migrate"]["profiles"] == ["tools"]


def test_audit_heads_are_written_by_maintenance_and_only_read_by_the_api() -> None:
    maint = SERVICES["maintenance"]["volumes"]
    api = SERVICES["api"]["volumes"]
    assert "audit-anchors:/var/lib/kural/anchors" in maint
    assert "audit-anchors:/var/lib/kural/anchors:ro" in api
    for name in ("api", "maintenance"):
        path = SERVICES[name]["environment"]["AUDIT_ANCHOR_PATH"]
        assert path == "/var/lib/kural/anchors/heads.jsonl"
