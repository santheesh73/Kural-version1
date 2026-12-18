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
