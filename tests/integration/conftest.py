"""Integration harness: real Postgres + Redis + Celery worker subprocess + Chromium +
practice site. The worker is started WITHOUT GUARD_SIGNING_KEYS (it cannot mint).

Requires: postgres at $TEST_DATABASE_URL (db kural_test), redis, chromium.
Run: make test-int   (or: pytest -m integration tests/integration)
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
WORK = Path(os.environ.get("KURAL_IT_WORKDIR", "/tmp/kural-it"))
LOGS = WORK / "logs"


def _setup_env() -> dict[str, str]:
    sys.path.insert(0, str(ROOT))
    from scripts.gen_keys import generate

    if WORK.exists():
        shutil.rmtree(WORK)
    (WORK / "skills").mkdir(parents=True)
    LOGS.mkdir()
    env = generate()
    env.update(
        {
            "KURAL_ENV": "test",
            "DATABASE_URL": os.environ.get(
                "TEST_DATABASE_URL", "postgresql+asyncpg://kural:kural@localhost:5432/kural_test"
            ),
            "REDIS_URL": os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/1"),
            "SKILLS_DIR": str(WORK / "skills"),
            "PROXY_ALLOWLIST_PATH": str(WORK / "allowlist.txt"),
            "BROWSER_HOST_RULES": "MAP practice.kural.local 127.0.0.1",
            "CHROMIUM_PATH": os.environ.get("CHROMIUM_PATH", ""),
            "CONFIRM_TIMEOUT_S": "20",
            "SECRET_TIMEOUT_S": "20",
            "CORS_ORIGINS": "http://localhost:5173",
            "PROXY_URL": "",
            # TestClient calls /auth/* directly (no /api prefix as behind the PWA proxy).
            "AUTH_COOKIE_PATH": "/auth",
            # The suite reuses one user for many runs; the limit itself is tested with
            # its own app in test_planner_api.py.
            "PLANNER_PER_MIN": "10000",
            # v2 WhatsApp channel against a fake Graph API (tests/integration/
            # test_whatsapp.py swaps in a mock transport; nothing leaves the machine).
            "WHATSAPP_PHONE_NUMBER_ID": "pn-test",
            "WHATSAPP_TOKEN": "graph-token-test",
            "WHATSAPP_APP_SECRET": "wa-app-secret-test",
            "WHATSAPP_VERIFY_TOKEN": "wa-verify-test",
            "WHATSAPP_API_BASE": "https://graph.invalid/v21.0",
            # Reminder sends are driven by the tests (deliver.tick with a fixed clock).
            "REMINDERS_LOOP": "false",
            # v2 phone channel through the dev/test fake provider (Twilio's stream format).
            "TELEPHONY_PROVIDER": "fake",
            "PHONE_SILENCE_PROMPT_S": "30",
            # v2 explore mode: the repo's registry, signed with this run's keys.
            "EXPLORE_REGISTRY_PATH": str(WORK / "official_domains.yaml"),
        }
    )
    os.environ.update(env)
    return env


ENV = _setup_env()


def _run(cmd: list[str], env: dict[str, str] | None = None) -> None:
    subprocess.run(cmd, cwd=ROOT, check=True, env=env or os.environ.copy())


@pytest.fixture(scope="session")
def stack() -> Iterator[dict[str, Any]]:
    py = sys.executable
    # Fresh schema.
    import psycopg

    dsn = ENV["DATABASE_URL"].replace("+asyncpg", "")
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    _run([py, "-m", "alembic", "upgrade", "head"])
    for p in (ROOT / "skills/practice").glob("*.yaml"):
        shutil.copy(p, WORK / "skills" / p.name)
    _run([py, "scripts/sign_skill.py", *map(str, (WORK / "skills").glob("*.yaml"))])
    shutil.copy(ROOT / "kural/explore/official_domains.yaml", ENV["EXPLORE_REGISTRY_PATH"])
    _run([py, "scripts/sign_skill.py", "--registry", ENV["EXPLORE_REGISTRY_PATH"]])
    _run(
        [
            py,
            "scripts/gen_proxy_acl.py",
            "--skills",
            str(WORK / "skills"),
            "--out",
            ENV["PROXY_ALLOWLIST_PATH"],
        ]
    )
    _run([py, "scripts/seed.py"])

    import redis as sync_redis

    sync_redis.Redis.from_url(ENV["REDIS_URL"]).flushdb()

    procs: list[subprocess.Popen[bytes]] = []
    site_log = open(LOGS / "practice.log", "wb")  # noqa: SIM115
    procs.append(
        subprocess.Popen(
            [py, "-m", "uvicorn", "practice_site.app:app", "--port", "8081"],
            cwd=ROOT,
            stdout=site_log,
            stderr=subprocess.STDOUT,
        )
    )
    worker_env = os.environ.copy()
    worker_env.pop("GUARD_SIGNING_KEYS")  # executor never holds the Guard private key
    worker_env.pop("SKILL_SIGNING_KEY")
    worker_env["PYTHONUNBUFFERED"] = "1"  # child logs reach worker.log even on crash
    worker_log = open(LOGS / "worker.log", "wb")  # noqa: SIM115
    procs.append(
        subprocess.Popen(
            [
                py,
                "-m",
                "celery",
                "-A",
                "kural.executor.tasks",
                "worker",
                "-Q",
                "celery,forge",  # the Forge sandbox queue too (its own container in compose)
                "--loglevel=INFO",
                "--concurrency=2",
                "--pool=prefork",
            ],
            cwd=ROOT,
            env=worker_env,
            stdout=worker_log,
            stderr=subprocess.STDOUT,
        )
    )
    deadline = time.time() + 30
    while time.time() < deadline:
        try:
            if (
                httpx.get("http://127.0.0.1:8081/healthz").status_code == 200
                and b"ready" in (LOGS / "worker.log").read_bytes()
            ):
                break
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    else:
        raise RuntimeError("stack did not start")
    yield {"env": ENV, "logs": LOGS}
    for p in procs:
        p.terminate()
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:  # a task still running (e.g. a sandbox run)
            p.kill()
            p.wait(10)


@pytest.fixture(scope="session")
def client(stack: dict[str, Any]) -> Iterator[Any]:
    import logging

    from fastapi.testclient import TestClient

    from kural.api.app import create_app
    from kural.core.config import get_settings
    from kural.db.session import engine

    get_settings.cache_clear()
    engine.cache_clear()
    app = create_app(get_settings())
    with TestClient(app) as c:
        # Capture API logs (post-redaction) to a file for canary scanning.
        h = logging.FileHandler(LOGS / "api.log")
        from kural.core.logging import JsonFormatter
        from kural.core.redaction import RedactionFilter

        h.setFormatter(JsonFormatter())
        h.addFilter(RedactionFilter())
        logging.getLogger().addHandler(h)
        logging.getLogger().setLevel(logging.DEBUG)
        yield c


@pytest.fixture(scope="session")
def auth(client: Any) -> dict[str, str]:
    tok = client.post("/auth/dev-login", json={"display_name": "dev"}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    # Runs need consent to the current notice.
    assert client.post("/me/consent", headers=h, json={"version": "v1"}).status_code == 200
    return h


@pytest.fixture(autouse=True)
def _reset_ip_limits(stack: dict[str, Any]) -> None:
    """Start every test with empty per-IP rate-limit buckets.

    All tests share one client address and one Redis, and the auth bucket is 20 requests
    a minute, so how many tests logged in within the same minute (CI speed) decided
    whether a later ``dev-login`` got a 429. Clearing the counters is test hygiene only:
    the limiter itself is unchanged, and tests that check it do so within one test.
    """
    import redis as sync_redis

    r = sync_redis.Redis.from_url(ENV["REDIS_URL"])
    for key in r.scan_iter("ip:*"):
        r.delete(key)


_ip = iter(range(1, 250))


@pytest.fixture
def fresh(stack: dict[str, Any]) -> Iterator[Any]:
    """A separate app + cookie jar, from its own client IP (auth routes are rate limited
    per IP, and these tests log in a lot)."""
    from fastapi.testclient import TestClient

    from kural.api.app import create_app
    from kural.core.config import get_settings

    with TestClient(create_app(get_settings()), client=(f"203.0.113.{next(_ip)}", 50000)) as c:
        yield c


def wait_for(
    client: Any,
    auth: dict[str, str],
    run_id: str,
    *,
    event: str | None = None,
    status: tuple[str, ...] = ("succeeded", "blocked", "failed"),
    timeout: float = 40,
) -> dict[str, Any]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        d: dict[str, Any] = client.get(f"/runs/{run_id}", headers=auth).json()
        if event and any(e["type"] == event for e in d["events"]):
            return d
        if not event and d["status"] in status:
            return d
        time.sleep(0.3)
    raise TimeoutError(f"run {run_id} did not reach {event or status}: {d}")


def payments() -> int:
    n: int = httpx.get("http://127.0.0.1:8081/_test/payments").json()["count"]
    return n


def submissions() -> int:
    n: int = httpx.get("http://127.0.0.1:8081/_test/submissions").json()["count"]
    return n
