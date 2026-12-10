from __future__ import annotations

import shutil
import socket
from urllib.parse import urlparse

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text

from kural.api.deps import get_state
from kural.api.state import AppState
from kural.core.profile import active_providers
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
    return JSONResponse(
        {
            "ready": ok,
            "checks": checks,
            "features": features,
            "profile": st.settings.kural_profile,
            "providers": providers,
        },
        status_code=200 if ok else 503,
    )
