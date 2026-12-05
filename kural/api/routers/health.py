from __future__ import annotations

import socket
from urllib.parse import urlparse

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text

from kural.api.deps import get_state
from kural.api.state import AppState
from kural.guard.allowlist import read_allowlist
from kural.skills.repository import all_published

router = APIRouter()


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


def _proxy_ok(url: str) -> bool:
    if not url:
        return True  # no proxy configured (dev without compose)
    u = urlparse(url)
    try:
        with socket.create_connection((u.hostname or "", u.port or 3128), timeout=1):
            return True
    except OSError:
        return False


@router.get("/readyz")
async def readyz(st: AppState = Depends(get_state)) -> JSONResponse:
    checks: dict[str, bool] = {}
    try:
        async with st.sm() as s:
            await s.execute(text("SELECT 1"))
            checks["skills_verified"] = bool(
                await all_published(
                    s, st.skill_ring, read_allowlist(st.settings.proxy_allowlist_path)
                )
            )
        checks["db"] = True
    except Exception:
        checks.setdefault("db", False)
        checks.setdefault("skills_verified", False)
    try:
        checks["redis"] = bool(await st.redis.ping())
    except Exception:
        checks["redis"] = False
    checks["proxy"] = _proxy_ok(st.settings.proxy_url)
    checks["keys_loaded"] = st.minter is not None
    ok = all(checks.values())
    return JSONResponse({"ready": ok, "checks": checks}, status_code=200 if ok else 503)
