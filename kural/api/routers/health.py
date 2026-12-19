from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from kural.api import readiness
from kural.api.deps import get_state
from kural.api.state import AppState

router = APIRouter()


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz")
async def readyz(request: Request, st: AppState = Depends(get_state)) -> JSONResponse:
    # K-16: public, so only the verdict. Which check failed, and which providers and
    # features are on, is at GET /admin/health for a signed-in admin.
    r = await readiness.report(request.app, st)
    return JSONResponse({"ready": r.ready}, status_code=200 if r.ready else 503)
