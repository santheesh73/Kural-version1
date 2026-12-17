"""AUDIT Phase 1/2/6 - container, proxy and config posture, read from the repo's own files.
No docker daemon needed. FAILING tests document findings (id in docstring)."""
from __future__ import annotations

import pathlib
import re

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
SVC = COMPOSE["services"]


def _env_overrides(name: str) -> dict:
    env = SVC[name].get("environment", {})
    return env if isinstance(env, dict) else dict(e.split("=", 1) for e in env)


@pytest.mark.parametrize("svc", ["worker", "forge-sandbox", "beat"])
def test_exposed_workers_are_hardened(svc):
    s = SVC[svc]
    assert s.get("read_only") is True
    assert s.get("cap_drop") == ["ALL"]
    assert "no-new-privileges:true" in s.get("security_opt", [])
    if svc != "beat":  # beat only enqueues a purge task; missing limits there is Info (A-13)
        assert "limits" in s.get("deploy", {}).get("resources", {})


def test_worker_has_no_egress_except_proxy():
    nets = SVC["worker"]["networks"]
    assert set(nets) == {"backend", "egress"}
    for n in nets:
        assert COMPOSE["networks"][n].get("internal") is True
    assert SVC["forge-sandbox"]["networks"] == ["backend"]


def test_A07_api_container_is_hardened_like_the_worker():
    """FINDING A-07: the API holds GUARD_SIGNING_KEYS, parses hostile PDFs/images/audio (tesseract, pdfplumber,
    ffmpeg) and sits on a non-internal network, but has no read_only / cap_drop / no-new-privileges / limits."""
    s = SVC["api"]
    missing = [k for k in ("read_only", "cap_drop", "security_opt", "deploy") if k not in s]
    assert not missing, f"api service lacks {missing}"


def test_A01_worker_does_not_receive_jwt_secret():
    """FINDING A-01: the executor container must not be able to mint user sessions. With JWT_SECRET it can forge an
    access token for any user and call /runs/{id}/confirm, so the Guard mints the confirmation token for it."""
    ov = _env_overrides("worker")
    assert ov.get("JWT_SECRET", None) == "", "worker env_file (.env.local) passes JWT_SECRET through"


def test_A01b_worker_does_not_hold_db_owner_credentials():
    """FINDING A-01b: worker uses the same `kural` owner DB role as the API (can disable the audit trigger,
    read every table). A least-privilege role is only 'optional, created by ops' (migration 0001)."""
    url = _env_overrides("worker")["DATABASE_URL"]
    assert "kural:kural@" not in url, url


def test_A08_redis_and_postgres_require_authentication():
    """FINDING A-08: secrets (30 s), confirmation tokens, pending read-backs and nonces live in a Redis with no
    password; any container on the backend network (worker, forge-sandbox) can read/overwrite them."""
    assert "--requirepass" in " ".join(SVC["redis"].get("command", [])) or "requirepass" in str(SVC["redis"])


def test_A09_pwa_proxy_forwards_client_ip():
    """FINDING A-09: nginx does not set X-Forwarded-For, and TRUSTED_PROXIES is empty by default, so every user
    behind the PWA proxy shares one per-IP rate-limit bucket (auth: 20/min for everyone)."""
    conf = (ROOT / "infra/docker/nginx.conf").read_text()
    assert re.search(r"proxy_set_header\s+X-Forwarded-For", conf), "no X-Forwarded-For"


def test_A10_static_apps_send_a_content_security_policy_header():
    """FINDING A-10 (Low): PWA/admin rely on a <meta> CSP only; nginx sends no CSP/HSTS header
    (frame-ancestors and report-uri cannot be set from a meta tag)."""
    conf = (ROOT / "infra/docker/nginx.conf").read_text()
    assert "Content-Security-Policy" in conf


def test_proxy_acl_is_deny_by_default_and_ports_limited():
    conf = (ROOT / "infra/squid/squid.conf").read_text()
    assert "http_access deny all" in conf
    assert conf.index("http_access allow allowed_hosts") < conf.index("http_access deny all")
    assert "cache deny all" in conf and "strip_query_terms on" in conf


def test_A02_prod_requires_explicit_environment():
    """FINDING A-02: KURAL_ENV defaults to 'dev', which enables /auth/dev-login (mint a session, optionally admin, for any
    display_name). A deployment that forgets KURAL_ENV is wide open. Expect: default must be prod (or startup must refuse)."""
    from kural.core.config import Settings
    assert Settings.model_fields["kural_env"].default != "dev"


def test_api_published_port_is_not_exposed_on_all_interfaces_by_default():
    """FINDING A-11 (Low): `ports: ["8000:8000"]` publishes the API on 0.0.0.0 (with dev-login enabled by default)."""
    ports = SVC["api"]["ports"]
    assert all(str(p).startswith("127.0.0.1:") for p in ports), ports


def test_pinned_images_in_compose_and_dockerfiles():
    unpinned = []
    for name, s in SVC.items():
        img = s.get("image")
        if img and (":" not in img or img.endswith(":latest")):
            unpinned.append((name, img))
    for df in (ROOT / "infra/docker").glob("*.Dockerfile"):
        for line in df.read_text().splitlines():
            m = re.match(r"FROM\s+(\S+)", line)
            if m and ":" not in m.group(1) and m.group(1) not in ("base", "axe", "build"):
                unpinned.append((df.name, m.group(1)))
    assert not unpinned, unpinned


def test_A12_lockfile_pins_exist_and_frozen_installs_used():
    assert (ROOT / "uv.lock").exists() and (ROOT / "pnpm-lock.yaml").exists()
    df = (ROOT / "infra/docker/python.Dockerfile").read_text()
    assert "uv sync --frozen" in df
    web = (ROOT / "infra/docker/web.Dockerfile").read_text()
    assert "--frozen-lockfile" in web
