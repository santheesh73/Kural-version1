"""What the readiness probe checks, shared by the public ``/readyz`` and the admin view.

K-16: the public probe says only *ready or not* (an orchestrator needs nothing more); the
detail (which check failed, which providers and features are on) is for signed-in admins at
``/admin/health``. Two things keep a probe from being an amplifier:

* the expensive part, re-verifying every published skill's signature, is remembered for a
  short time instead of redone on every call;
* the proxy check opens a TCP connection, which would block the whole event loop for up to
  a second while the proxy is down, so it runs in a thread.
"""

from __future__ import annotations

import asyncio
import shutil
import socket
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from fastapi import FastAPI
from sqlalchemy import text

from kural.api.state import AppState
from kural.core.profile import active_providers
from kural.guard.allowlist import read_allowlist
from kural.skills.repository import all_published

# A signature that stops verifying (a skill edited on disk or in the database) is noticed
# within this long. Short enough to matter to an operator, long enough that a flood of probes
# costs one verification, not thousands.
SKILLS_CACHE_S = 30.0


@dataclass(frozen=True)
class Report:
    ready: bool
    checks: dict[str, bool]
    features: dict[str, bool]
    profile: str
    providers: list[str]


def _proxy_ok(url: str) -> bool:
    if not url:
        return True  # no proxy configured (dev without compose)
    u = urlparse(url)
    try:
        with socket.create_connection((u.hostname or "", u.port or 3128), timeout=1):
            return True
    except OSError:
        return False


async def _skills_verified(app: FastAPI, st: AppState) -> bool:
    cached: tuple[float, bool] | None = getattr(app.state, "skills_ready", None)
    now = time.monotonic()
    if cached is not None and now - cached[0] < SKILLS_CACHE_S:
        return cached[1]
    async with st.sm() as s:
        ok = bool(
            await all_published(s, st.skill_ring, read_allowlist(st.settings.proxy_allowlist_path))
        )
    app.state.skills_ready = (now, ok)
    return ok


async def report(app: FastAPI, st: AppState) -> Report:
    checks: dict[str, bool] = {}
    try:
        async with st.sm() as s:
            await s.execute(text("SELECT 1"))
        checks["skills_verified"] = await _skills_verified(app, st)
        checks["db"] = True
    except Exception:
        checks.setdefault("db", False)
        checks.setdefault("skills_verified", False)
    try:
        checks["redis"] = bool(await st.redis.ping())
    except Exception:
        checks["redis"] = False
    checks["proxy"] = await asyncio.to_thread(_proxy_ok, st.settings.proxy_url)
    checks["keys_loaded"] = st.minter is not None
    # Optional features: reported, never gating (a missing OCR engine only stops photos;
    # PDFs and every run still work). Names and on/off only, never configuration values.
    features = {
        "whatsapp": st.whatsapp is not None,
        "phone": st.phone is not None,
        "ocr": shutil.which("tesseract") is not None,
    }
    # Which providers are in use and whether each is a cloud service (names only).
    providers = [
        f"{p.kind}:{p.name}:{'cloud' if p.cloud else 'local'}"
        for p in active_providers(st.settings)
    ]
    return Report(all(checks.values()), checks, features, st.settings.kural_profile, providers)


def detail(r: Report) -> dict[str, Any]:
    return {
        "ready": r.ready,
        "checks": r.checks,
        "features": r.features,
        "profile": r.profile,
        "providers": r.providers,
    }
