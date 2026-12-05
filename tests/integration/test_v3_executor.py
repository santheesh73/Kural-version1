"""Phase 3: OTP login skill, bill download + signed link, read cache, and the real
Playwright driver against the practice site (CAPTCHA handoff, off-allow-list link,
placeholder locator, hostile download filename)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from tests.integration.conftest import wait_for
from tests.integration.test_slice import _audit_rows, _start

pytestmark = pytest.mark.integration
OTP = "246810"


def test_login_status_with_otp_secret(client: Any, auth: dict[str, str]) -> None:
    run_id = _start(client, auth, "what is my account status")
    d = wait_for(client, auth, run_id, event="secret.required")
    ev = next(e for e in d["events"] if e["type"] == "secret.required")
    assert ev["step_id"] == "enter_otp" and "one-time password" in ev["label"]["en"]
    r = client.post(f"/runs/{run_id}/steps/enter_otp/secret", headers=auth, json={"value": OTP})
    assert r.status_code == 204
    d = wait_for(client, auth, run_id, timeout=60)
    assert d["status"] == "succeeded", d
    res = next(e for e in d["events"] if e["type"] == "result.ready")
    assert res["data"] == {"status": "Active", "last_payment": "980.00"}
    blob = json.dumps(d)
    assert OTP not in blob and "9876543210" not in blob
    assert "progress.say" in [e["type"] for e in d["events"]]


def test_bill_download_signed_link(client: Any, auth: dict[str, str]) -> None:
    run_id = _start(client, auth, "download my bill pdf")
    d = wait_for(client, auth, run_id, timeout=60)
    assert d["status"] == "succeeded", d
    ev = next(e for e in d["events"] if e["type"] == "download.ready")
    assert ev["data"]["kind"] == "pdf" and ev["data"]["url"].startswith("/files/")
    r = client.get(ev["data"]["url"])  # no Authorization: the signed link is the grant
    assert r.status_code == 200 and r.content.startswith(b"%PDF-")
    assert r.headers["content-disposition"] == 'attachment; filename="kural-document.pdf"'
    assert r.headers["cache-control"] == "no-store"
    bad = ev["data"]["url"][:-4] + ("0000" if not ev["data"]["url"].endswith("0000") else "1111")
    assert client.get(bad).status_code == 404
    other_user = ev["data"]["url"].replace("u=", "u=0")
    assert client.get(other_user).status_code == 404


def test_identical_read_served_from_cache(client: Any, auth: dict[str, str]) -> None:
    first = _start(client, auth, "how much is my bill")
    assert wait_for(client, auth, first, timeout=60)["status"] == "succeeded"
    second = _start(client, auth, "how much is my bill")
    d = wait_for(client, auth, second, timeout=30)
    assert d["status"] == "succeeded"
    assert "step.started" not in [e["type"] for e in d["events"]]
    assert "run.cache_hit" in {r["event_type"] for r in _audit_rows(second)}


# ---- real driver + engine, no API ------------------------------------------------------
def _engine_run(skill_yaml: dict[str, Any], slots: dict[str, str]) -> tuple[Any, Any, list[Any]]:
    import os

    import yaml

    from kural.audit.chain import MemoryAudit
    from kural.contracts.skill import Skill
    from kural.core.clock import SystemClock
    from kural.crypto.keyring import KeyRing
    from kural.executor.driver import PlaywrightDriver
    from kural.executor.engine import EngineConfig, StepEngine
    from kural.executor.runner import browser_page
    from kural.guard.tokens import MemoryNonceStore
    from tests.fakes import MemoryChannels

    skill = Skill.model_validate(yaml.safe_load(yaml.safe_dump(skill_yaml)))
    stored: list[Any] = []

    async def store(data: bytes, ctype: str, purpose: str) -> str:
        stored.append((data, ctype, purpose))
        return f"ref-{len(stored)}"

    async def go() -> tuple[Any, Any]:
        ch = MemoryChannels()
        cfg = EngineConfig(
            user_id="u",
            run_id="r",
            nonces=MemoryNonceStore(),
            clock=SystemClock(),
            public_ring=KeyRing.parse(os.environ["GUARD_PUBLIC_KEYS"], expected_len=32),
        )
        async with browser_page(
            skill,
            proxy_url="",
            chromium_path=os.environ.get("CHROMIUM_PATH", ""),
            host_rules=os.environ.get("BROWSER_HOST_RULES", ""),
            blocked=[],
        ) as page:
            res = await StepEngine(
                skill,
                1,
                slots,
                PlaywrightDriver(page),
                ch,
                MemoryAudit(b"pepper-pepper-pepper", SystemClock()),
                cfg,
                store=store,
            ).run()
        return res, ch

    res, ch = asyncio.run(go())
    return res, ch, stored


BASE: dict[str, Any] = {
    "version": 1,
    "title": {"ta": "சோதனை", "en": "Test"},
    "description": {"ta": "சோதனை", "en": "Test"},
    "domain_allowlist": ["practice.kural.local"],
    "official_domains": ["practice.kural.local"],
    "tos_reviewed": {
        "url": "http://practice.kural.local:8081/terms",
        "reviewed_on": "2026-12-05",
        "notes": "test",
    },
    "speak": {"ta": "முடிந்தது", "en": "Done"},
    "on_failure": {"ta": "தோல்வி", "en": "Failed"},
}
SITE = "http://practice.kural.local:8081"


def test_real_driver_captcha_hands_off() -> None:
    res, ch, stored = _engine_run(
        {
            **BASE,
            "id": "t_captcha",
            "steps": [
                {"id": "open", "action": "goto", "url": f"{SITE}/captcha"},
                {
                    "id": "fill",
                    "action": "fill",
                    "locator": {"label": "Service number"},
                    "value": "{sn}",
                },
            ],
            "slots": {"sn": {"type": "digits", "ask": {"ta": "எண்", "en": "Number"}}},
        },
        {"sn": "123456789012"},
    )
    assert res.outcome == "blocked" and res.reason == "captcha"
    assert "handoff.required" in ch.types() and stored[0][2] == "handoff"
    assert stored[0][0].startswith(b"\x89PNG")


def test_real_driver_off_allowlist_link_is_blocked() -> None:
    res, ch, _ = _engine_run(
        {
            **BASE,
            "id": "t_offsite",
            "slots": {},
            "steps": [
                {"id": "open", "action": "goto", "url": f"{SITE}/"},
                {
                    "id": "offers",
                    "action": "click",
                    "locator": {"role": "link", "name": "Partner offers"},
                    "post": {"text_visible": "Offers"},
                },
            ],
        },
        {},
    )
    assert res.outcome in ("blocked", "failed")
    assert "result.ready" not in ch.types()


def test_real_driver_placeholder_and_hostile_download_name() -> None:
    res, ch, stored = _engine_run(
        {
            **BASE,
            "id": "t_dl",
            "slots": {
                "sn": {"type": "digits", "ask": {"ta": "எண்", "en": "Number"}},
                "ph": {"type": "digits", "ask": {"ta": "எண்", "en": "Number"}},
            },
            "steps": [
                {"id": "login", "action": "goto", "url": f"{SITE}/login"},
                {
                    "id": "phone",
                    "action": "fill",
                    "locator": {"placeholder": "10-digit mobile number"},
                    "value": "{ph}",
                },
                {"id": "open", "action": "goto", "url": f"{SITE}/bill"},
                {
                    "id": "fill",
                    "action": "fill",
                    "locator": {"label": "Service number"},
                    "value": "{sn}",
                },
                {
                    "id": "look",
                    "action": "click",
                    "locator": {"role": "button", "name": "Check bill"},
                    "post": {"text_visible": "Bill details"},
                },
                {
                    "id": "pdf",
                    "action": "download",
                    "locator": {"role": "link", "name": "Download bill PDF"},
                    "post": {"download_present": True},
                },
            ],
        },
        {"sn": "123456789012", "ph": "9876543210"},
    )
    assert res.outcome == "succeeded", ch.events
    data, ctype, purpose = stored[0]
    assert purpose == "download" and ctype == "application/pdf" and data.startswith(b"%PDF-")
