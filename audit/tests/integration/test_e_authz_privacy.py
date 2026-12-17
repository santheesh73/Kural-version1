"""Audit tests (written by the auditor; do not change product code).

Tests that FAIL here are real findings and are meant to become regression tests once
the product is fixed. Finding ids refer to audit/REPORT.md.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest

from tests.integration.conftest import ENV, ROOT

DOCS = ROOT / "practice_site" / "documents"
ROUTES = json.loads((ROOT / "audit/logs/route_map.json").read_text())


def _dsn() -> str:
    return ENV["DATABASE_URL"].replace("+asyncpg", "")


def _login(c: Any, name: str, admin: bool = False) -> tuple[dict[str, str], str]:
    r = c.post("/auth/dev-login", json={"display_name": name, "admin": admin})
    assert r.status_code == 200, r.text
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert c.post("/me/consent", headers=h, json={"version": "v1"}).status_code == 200
    return h, r.json()["user_id"]


# --------------------------------------------------------------------- E2 unauthenticated

# Routes that are public BY DESIGN (verified by reading each handler).
PUBLIC_OK = {
    "/auth/dev-login", "/auth/otp/request", "/auth/otp/verify", "/auth/passkey/register/options",
    "/auth/passkey/register/verify", "/auth/passkey/login/options", "/auth/passkey/login/verify",
    "/auth/refresh", "/auth/logout", "/healthz", "/readyz", "/metrics", "/helper/vapid",
}


def _fill(path: str) -> str:
    import re
    return re.sub(r"\{[^}]+\}", "00000000-0000-0000-0000-000000000000", path)


def test_E2_every_route_that_declares_a_user_dependency_rejects_anonymous(client: Any) -> None:
    """Anonymous caller on every route whose map entry says it needs a user/admin."""
    leaks = []
    for method, path, deps in ROUTES:
        if deps == "NONE" or path.startswith("/channels") or path.startswith("/dev"):
            continue
        if "{" in path and path.startswith("/helper"):
            continue
        r = client.request(method, _fill(path), json={} if method != "GET" else None)
        if r.status_code < 400 or r.status_code >= 500 and r.status_code != 501:
            leaks.append((method, path, deps, r.status_code))
    assert not leaks, leaks


def test_E2b_routes_with_no_dependency_are_the_expected_public_ones(client: Any) -> None:
    unexpected = []
    for method, path, deps in ROUTES:
        if deps != "NONE":
            continue
        if path in PUBLIC_OK or path.startswith(("/channels", "/dev", "/helper", "/files", "/ws")):
            continue
        if path.endswith(("/events", "/stream", "/secret")):  # auth inside the handler
            continue
        unexpected.append((method, path))
    assert not unexpected, unexpected


# --------------------------------------------------------------------- E1 cross-user (IDOR)

def _b64(name: str) -> str:
    return base64.b64encode((DOCS / name).read_bytes()).decode()


def test_E1_cross_user_access_is_refused_everywhere(client: Any) -> None:
    a, _ = _login(client, "audit-alice")
    b, bid = _login(client, "audit-bob")

    doc = client.post("/documents", headers=a, json={"content_b64": _b64("bill.pdf"), "source": "upload"})
    assert doc.status_code == 200, doc.text
    doc_id = doc.json()["document"]["id"]
    form = client.post("/forms", headers=a, json={"skill_id": "practice_scholarship_apply", "lang": "en"})
    assert form.status_code == 200, form.text
    form_id = form.json()["id"]
    run = client.post("/runs", headers=a, json={"utterance": "my bill 123456789012", "lang": "en"})
    assert run.status_code == 200, run.text
    run_id = run.json()["run_id"]

    probes = [
        ("GET", f"/documents/{doc_id}", None),
        ("DELETE", f"/documents/{doc_id}", None),
        ("GET", f"/forms/{form_id}", None),
        ("POST", f"/forms/{form_id}/answer", {"value": "x"}),
        ("POST", f"/forms/{form_id}/back", {}),
        ("POST", f"/forms/{form_id}/submit", {}),
        ("DELETE", f"/forms/{form_id}", None),
        ("GET", f"/runs/{run_id}", None),
        ("POST", f"/runs/{run_id}/cancel", {}),
        ("POST", f"/runs/{run_id}/steps/s1/confirm", {"text": "yes"}),
        ("POST", f"/runs/{run_id}/steps/s1/secret", {"value": "123456"}),
        ("GET", f"/receipts/{run_id}/replay", None),
    ]
    bad = []
    for method, path, body in probes:
        r = client.request(method, path, headers=b, json=body)
        if r.status_code < 400:
            bad.append((method, path, r.status_code))
    assert not bad, bad
    # And Bob's list views never show Alice's objects.
    assert doc_id not in json.dumps(client.get("/documents", headers=b).json())
    assert form_id not in json.dumps(client.get("/forms", headers=b).json())
    assert run_id not in json.dumps(client.get("/receipts", headers=b).json())
    # Alice's objects survived the probes (nothing was deleted by Bob).
    assert client.get(f"/documents/{doc_id}", headers=a).status_code == 200
    assert client.get(f"/forms/{form_id}", headers=a).status_code == 200


# --------------------------------------------------------------------- E3 / A-02 dev-login

def test_E3_default_environment_is_dev_and_enables_dev_login() -> None:
    """CLAUDE/docs say prod must fail fast. With no env at all the app boots as `dev`."""
    env = {k: v for k, v in os.environ.items() if k not in ("KURAL_ENV",)}
    code = (
        "from kural.core.config import Settings;"
        "s=Settings(_env_file=None);print(s.kural_env, s.is_dev)"
    )
    out = subprocess.run([sys.executable, "-c", code], env=env, cwd=ROOT, capture_output=True, text=True)
    last = out.stdout.strip().splitlines()[-1] if out.stdout.strip() else out.stderr[-300:]
    # A secure default would be non-dev (or refuse to start). We expect this to FAIL.
    assert "True" not in last, f"default KURAL_ENV makes dev-login live: {last}"


def test_E3b_dev_login_takes_over_any_existing_account_and_mints_admins(client: Any) -> None:
    h, uid = _login(client, "audit-victim")
    again = client.post("/auth/dev-login", json={"display_name": "audit-victim"})
    assert again.json()["user_id"] == uid  # no credential at all
    boss = client.post("/auth/dev-login", json={"display_name": "audit-newadmin", "admin": True})
    tok = {"Authorization": f"Bearer {boss.json()['access_token']}"}
    assert client.get("/admin/audit/verify", headers=tok).status_code == 200
    # Whether this is acceptable depends on is_dev being false in every real deployment.
    # It is only a finding together with the default in E3; recorded here as evidence.


# --------------------------------------------------------------------- E4 / A-03 stale admin

def test_E4_demoted_admin_loses_access_immediately(client: Any) -> None:
    admin, uid = _login(client, "audit-admin2", admin=True)
    assert client.get("/admin/audit/verify", headers=admin).status_code == 200
    with psycopg.connect(_dsn(), autocommit=True) as c:
        c.execute("UPDATE users SET is_admin = false WHERE id = %s", (uid,))
    r = client.get("/admin/audit/verify", headers=admin)
    # CLAUDE.md: "Roles come from the database per request, never from the client or a token."
    assert r.status_code == 403, f"demoted admin still allowed ({r.status_code}) with old token"


# --------------------------------------------------------------------- E6 delete my data

def test_E6_delete_my_data_leaves_no_row_keyed_to_the_user(client: Any) -> None:
    h, uid = _login(client, "audit-leaver")
    client.post("/documents", headers=h, json={"content_b64": _b64("bill.pdf"), "source": "upload"})
    client.post("/forms", headers=h, json={"skill_id": "practice_scholarship_apply", "lang": "en"})
    client.post("/runs", headers=h, json={"utterance": "my bill 123456789012", "lang": "en"})
    r = client.post("/me/delete", headers=h, json={"confirm": True})
    assert r.status_code in (200, 202), r.text
    from kural.executor import tasks
    import asyncio
    from kural.core.config import get_settings
    get_settings.cache_clear()
    asyncio.run(tasks.process_deletion())
    left = {}
    with psycopg.connect(_dsn(), autocommit=True) as c:
        cols = c.execute(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema='public' AND column_name IN "
            "('user_id','author_id','reviewer_id','owner_id','guardian_user_id','subject_id')"
        ).fetchall()
        for table, col in cols:
            if table in ("deletion_jobs", "users", "runs"):
                continue  # ledger / tombstone / scrubbed rows are checked separately below
            n = c.execute(f'SELECT count(*) FROM "{table}" WHERE "{col}" = %s', (uid,)).fetchone()[0]
            if n:
                left[f"{table}.{col}"] = n
        dn, ph = c.execute("SELECT display_name, login_phone_hash FROM users WHERE id=%s", (uid,)).fetchone()
        run_blobs = c.execute(
            "SELECT count(*) FROM runs WHERE user_id=%s AND slots_ciphertext IS NOT NULL", (uid,)
        ).fetchone()[0]
    assert dn == "deleted" and ph is None, "users row was not anonymised"
    assert run_blobs == 0, "run slot ciphertext survived erasure"
    assert not left, f"rows still keyed to the erased user: {left}"


# --------------------------------------------------------------------- E7 audit trigger

def test_E7_app_role_can_disable_the_audit_triggers() -> None:
    """The append-only guarantee rests on a trigger the table OWNER (the role the API and the
    worker both use) can switch off. Done in a rolled-back transaction, so nothing changes."""
    with psycopg.connect(_dsn()) as c:
        try:
            c.execute("ALTER TABLE audit_log DISABLE TRIGGER USER")
            disabled = True
        except psycopg.Error:
            disabled = False
        c.rollback()
    assert not disabled, "the connecting role may disable the append-only triggers"


# --------------------------------------------------------------------- E8 retention

def test_E8_retention_purges_every_table_that_has_an_expiry(client: Any) -> None:
    """Every table with an expiry column should be swept by the 5-minute purge job.
    Expired OTP attempts (keyed by the HMAC of a phone number) are not."""
    import asyncio
    import uuid

    from kural.core.config import get_settings
    from kural.executor import tasks

    get_settings.cache_clear()
    oid = str(uuid.uuid4())
    with psycopg.connect(_dsn(), autocommit=True) as c:
        c.execute(
            "INSERT INTO otp_attempts (id, contact_hash, code_hash, attempts, created_at, expires_at)"
            " VALUES (%s, 'audit-contact', 'x', 0, now() - interval '400 days', now() - interval '399 days')",
            (oid,),
        )
    asyncio.run(tasks.purge_expired())
    with psycopg.connect(_dsn()) as c:
        left = c.execute("SELECT count(*) FROM otp_attempts WHERE id=%s", (oid,)).fetchone()[0]
        c.execute("DELETE FROM otp_attempts WHERE id=%s", (oid,))
        c.commit()
    assert left == 0, "a 399-day-expired OTP attempt row survives the retention sweep"


# --------------------------------------------------------------------- E9 request-size guard

def test_E9_malformed_content_length_is_a_client_error_not_a_crash(client: Any) -> None:
    r = client.post("/auth/otp/request", content=b"{}", headers={"Content-Length": "abc", "Content-Type": "application/json"})
    assert 400 <= r.status_code < 500, f"malformed Content-Length gave {r.status_code}"
