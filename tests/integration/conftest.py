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


def _dev_credentials() -> dict[str, str]:
    """The generated Postgres/Redis passwords of this checkout (`make keys`), if any.

    The schema owner's password lives in `.env.postgres` (K-07), never in `.env.local`; an
    older checkout may still have it in `.env.local`, which is read as a fallback.
    """
    from scripts.gen_keys import read_env

    out: dict[str, str] = {}
    for name in (".env.local", ".env.postgres"):
        path = ROOT / name
        if path.exists():
            out.update(read_env(path))
    return out


def _test_urls() -> tuple[str, str]:
    """Schema-owner database URL and Redis URL for the suite, with real credentials (K-09).

    From TEST_DATABASE_URL / TEST_REDIS_URL (CI sets them), else built from the passwords in
    this checkout's .env.local. There is deliberately no default password to fall back on.
    """
    dev = _dev_credentials()
    db = os.environ.get("TEST_DATABASE_URL")
    if db is None and dev.get("POSTGRES_PASSWORD"):
        db = f"postgresql+asyncpg://kural:{dev['POSTGRES_PASSWORD']}@localhost:5432/kural_test"
    redis = os.environ.get("TEST_REDIS_URL")
    if redis is None and dev.get("REDIS_PASSWORD"):
        redis = f"redis://:{dev['REDIS_PASSWORD']}@localhost:6379/1"
    if not db or not redis:
        pytest.exit(
            "integration tests need TEST_DATABASE_URL and TEST_REDIS_URL (with passwords), "
            "or `make keys` to generate them into .env.local",
            returncode=2,
        )
    return db, redis


def _setup_env() -> dict[str, str]:
    sys.path.insert(0, str(ROOT))
    from scripts.gen_keys import generate

    if WORK.exists():
        shutil.rmtree(WORK)
    (WORK / "skills").mkdir(parents=True)
    LOGS.mkdir()
    from scripts.gen_keys import OWNER_ONLY

    # The owner's password never enters the API's environment (K-07): the API refuses to start
    # with it. Migrations and role set-up get it through OWNER_DATABASE_URL, per subprocess.
    env = {k: v for k, v in generate().items() if k not in OWNER_ONLY}
    owner_url, redis_url = _test_urls()
    OWNER["url"] = owner_url
    from urllib.parse import urlsplit, urlunsplit

    from kural.core.urls import password_of

    u = urlsplit(owner_url)
    api_netloc = f"kural_api:{env['API_DB_PASSWORD']}@{u.hostname}" + (
        f":{u.port}" if u.port else ""
    )
    db_url = urlunsplit((u.scheme, api_netloc, u.path, u.query, u.fragment))
    env.update(
        {
            "KURAL_ENV": "test",
            "DATABASE_URL": db_url,
            "PGPASSWORD": env["API_DB_PASSWORD"],
            "REDIS_URL": redis_url,
            "REDIS_PASSWORD": password_of(redis_url),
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
            # Documents are parsed by the isolated parser service started below (audit K-02).
            "DOCUMENT_PARSER_URL": "http://127.0.0.1:8090",
        }
    )
    os.environ.update(env)
    return env


OWNER: dict[str, str] = {}  # {"url": the schema owner's URL}; deliberately not in ENV/os.environ
ENV = _setup_env()


def owner_dsn() -> str:
    """psycopg DSN of the schema OWNER, for the few tests that must act as it: migrations and
    the audit log's own trigger. Everything else uses the API's role (ENV["DATABASE_URL"])."""
    return OWNER["url"].replace("+asyncpg", "")


def _role_url(role: str) -> str:
    """The database URL of a least-privilege role (kural/db/roles.py) on the test database."""
    from urllib.parse import urlsplit

    u = urlsplit(ENV["DATABASE_URL"])
    pw = ENV[f"{role.upper()}_DB_PASSWORD"]
    return f"{u.scheme}://kural_{role}:{pw}@{u.hostname}:{u.port or 5432}{u.path}"


def _run(cmd: list[str], env: dict[str, str] | None = None) -> None:
    subprocess.run(cmd, cwd=ROOT, check=True, env=env or os.environ.copy())


def _owner_env() -> dict[str, str]:
    """os.environ plus the owner's URL, for the migration step only (K-07)."""
    return {**os.environ, "OWNER_DATABASE_URL": OWNER["url"]}


@pytest.fixture(scope="session")
def stack() -> Iterator[dict[str, Any]]:
    py = sys.executable
    # Fresh schema.
    import psycopg

    with psycopg.connect(owner_dsn(), autocommit=True) as c:
        c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    _run([py, "-m", "alembic", "upgrade", "head"], _owner_env())
    # The API and the executor processes below connect as their own least-privilege roles
    # (K-01, K-07).
    _run([py, "scripts/db_roles.py"], _owner_env())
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
    py_ = py
    proc_envs: dict[str, dict[str, str]] = {}

    def proc(name: str, queue: str, component: str, role: str, keep: tuple[str, ...]) -> None:
        """One Celery process with EXACTLY the environment its compose service gets: the
        non-secret base plus its own secrets, and its own database role (audit K-01)."""
        from kural.core.safety import EXECUTOR_FORBIDDEN
        from scripts.gen_keys import generate

        # Nothing the API alone may hold (JWT secret, Guard/skill private keys, provider
        # tokens...) and none of the generated secrets: only `keep` is added back.
        withheld = set(generate()) | {n.upper() for n in EXECUTOR_FORBIDDEN}
        env = {k: v for k, v in os.environ.items() if k not in withheld}
        env.update({k: ENV[k] for k in keep})
        env["KURAL_COMPONENT"] = component
        env["DATABASE_URL"] = _role_url(role)
        env["PYTHONUNBUFFERED"] = "1"  # child logs reach the log file even on crash
        # Settings also read `.env`/`.env.local` from the working directory: a developer's
        # .env.local holds the JWT secret and every private key, which this process must not
        # see. Run from an empty directory, as a container does.
        env["PYTHONPATH"] = str(ROOT)
        proc_envs[name] = env  # the audit tests read what each process really holds
        log = open(LOGS / f"{name}.log", "wb")  # noqa: SIM115
        procs.append(
            subprocess.Popen(
                [
                    py_,
                    "-m",
                    "celery",
                    "-A",
                    "kural.executor.tasks",
                    "worker",
                    "-Q",
                    queue,
                    "--loglevel=INFO",
                    "--concurrency=2",
                    "--pool=prefork",
                    "-n",
                    f"{name}@%h",
                ],
                cwd=WORK,
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        )

    # The isolated document parser: its compose service has NO env file, so its whole
    # environment is PATH and the module path; it must not see any of this run's secrets.
    parser_log = open(LOGS / "parser.log", "wb")  # noqa: SIM115
    procs.append(
        subprocess.Popen(
            [
                py,
                "-m",
                "uvicorn",
                "--factory",
                "kural.documents.parser_app:create_app",
                "--host",
                "127.0.0.1",
                "--port",
                "8090",
            ],
            cwd=WORK,
            env={"PATH": os.environ["PATH"], "PYTHONPATH": str(ROOT), "KURAL_COMPONENT": "parser"},
            stdout=parser_log,
            stderr=subprocess.STDOUT,
        )
    )
    proc_envs["parser"] = {"PATH": os.environ["PATH"], "KURAL_COMPONENT": "parser"}

    # Each gets exactly what its compose service gets (scripts/gen_keys.py PROCESS_ENV).
    from scripts.gen_keys import PROCESS_ENV

    for name, queue, component, file in (
        ("worker", "celery", "worker", ".env.worker"),
        # The Forge sandbox queue and the maintenance queue have their own processes too
        # (their own containers in compose), each with its own database role.
        ("sandbox", "forge", "sandbox", ".env.sandbox"),
        ("maintenance", "maintenance", "maintenance", ".env.maint"),
    ):
        role, keep = PROCESS_ENV[file]
        proc(name, queue, component, role, keep)
    deadline = time.time() + 30
    while time.time() < deadline:
        try:
            if httpx.get("http://127.0.0.1:8081/healthz").status_code == 200 and all(
                b"ready" in (LOGS / f"{n}.log").read_bytes()
                for n in ("worker", "sandbox", "maintenance")
            ):
                break
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    else:
        raise RuntimeError("stack did not start")
    yield {"env": ENV, "logs": LOGS, "proc_envs": proc_envs}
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


def _clear_ip_buckets() -> None:
    import redis as sync_redis

    r = sync_redis.Redis.from_url(ENV["REDIS_URL"])
    # The limiter stores its counters under "kural:rl:" (RedisRateLimiter.hit); a bare
    # "ip:*" pattern matches nothing, which is why this reset once did nothing at all.
    for key in r.scan_iter("kural:rl:ip:*"):
        r.delete(key)


@pytest.fixture(autouse=True, scope="module")
def _reset_ip_limits_per_module(stack: dict[str, Any]) -> None:
    """Module-scoped fixtures (a module's own login) run before any per-test fixture, so
    they need their own clean start; otherwise a fast run hits the 20/min auth bucket."""
    _clear_ip_buckets()


@pytest.fixture(autouse=True)
def _reset_ip_limits(stack: dict[str, Any]) -> None:
    """Start every test with empty per-IP rate-limit buckets.

    All tests share one client address and one Redis, and the auth bucket is 20 requests
    a minute, so how many tests logged in within the same minute (CI speed) decided
    whether a later ``dev-login`` got a 429. Clearing the counters is test hygiene only:
    the limiter itself is unchanged, and tests that check it do so within one test.
    """
    _clear_ip_buckets()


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
