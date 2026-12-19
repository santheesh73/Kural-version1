"""The health endpoints against the real stack (audit K-16): the public probe says only ready
or not, the detail needs an admin, and a flood of probes costs one skill verification."""

from __future__ import annotations

from typing import Any

import pytest

from kural.api import readiness
from kural.skills.repository import all_published

pytestmark = pytest.mark.integration


def _admin(client: Any, name: str, *, admin: bool) -> dict[str, str]:
    r = client.post("/auth/dev-login", json={"display_name": name, "admin": admin})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_the_public_probe_says_only_whether_the_service_is_ready(client: Any) -> None:
    r = client.get("/readyz")
    assert r.status_code == 200 and r.json() == {"ready": True}
    assert client.get("/healthz").json() == {"status": "ok"}


def test_a_failing_check_is_a_503_that_does_not_say_which(
    client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(readiness, "_proxy_ok", lambda url: False)
    r = client.get("/readyz")
    assert r.status_code == 503 and r.json() == {"ready": False}
    for word in ("proxy", "redis", "db", "checks", "providers", "features", "profile"):
        assert word not in r.text


def test_the_detail_is_for_admins_only(client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    assert client.get("/admin/health").status_code == 401
    user = _admin(client, "health-user", admin=False)
    assert client.get("/admin/health", headers=user).status_code == 403
    adm = _admin(client, "health-admin", admin=True)
    body = client.get("/admin/health", headers=adm).json()
    assert body["ready"] is True
    assert set(body["checks"]) == {"db", "redis", "proxy", "keys_loaded", "skills_verified"}
    # Optional features are on/off flags only: no configuration values leak.
    assert set(body["features"]) == {"whatsapp", "phone", "ocr"}
    assert all(isinstance(v, bool) for v in body["features"].values())
    assert body["profile"] in ("cloud", "local") and body["providers"]
    # ...and it names the failing check when there is one.
    monkeypatch.setattr(readiness, "_proxy_ok", lambda url: False)
    down = client.get("/admin/health", headers=adm).json()
    assert down["ready"] is False and down["checks"]["proxy"] is False


def test_a_burst_of_probes_verifies_the_skills_once(
    client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = all_published
    calls: list[int] = []

    async def counting(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        return await real(*args, **kwargs)

    monkeypatch.setattr(readiness, "all_published", counting)
    client.app.state.skills_ready = None  # start from an empty cache
    for _ in range(10):
        assert client.get("/readyz").status_code == 200
    assert len(calls) == 1
    # an old answer is not trusted forever
    when, ok = client.app.state.skills_ready
    client.app.state.skills_ready = (when - readiness.SKILLS_CACHE_S - 1, ok)
    assert client.get("/readyz").status_code == 200
    assert len(calls) == 2
