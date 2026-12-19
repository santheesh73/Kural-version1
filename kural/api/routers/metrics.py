"""Prometheus scrape endpoint. Contains aggregate counters only (no PII).

K-16: route names and traffic volume are reconnaissance, and nginx forwards ``/api/metrics``
to here, so this is not left open. With ``METRICS_TOKEN`` set the scraper must send it as a
bearer token; with none set the endpoint exists only in development and is a 404 anywhere
else, so forgetting to configure it never publishes it.
"""

from __future__ import annotations

import hmac

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from kural.api.deps import get_state
from kural.api.state import AppState

router = APIRouter()


def _allowed(request: Request, st: AppState) -> bool:
    token = st.settings.metrics_token
    if not token:
        return st.settings.is_dev
    scheme, _, supplied = request.headers.get("authorization", "").partition(" ")
    # Constant-time, so the token can't be learned a character at a time from timing.
    return scheme.lower() == "bearer" and hmac.compare_digest(supplied.encode(), token.encode())


@router.get("/metrics", include_in_schema=False)
def metrics(request: Request, st: AppState = Depends(get_state)) -> Response:
    if not _allowed(request, st):
        # 404 when it is simply off, 401 when it is on and the caller lacks the token.
        if st.settings.metrics_token:
            raise HTTPException(
                401, "metrics token required", headers={"WWW-Authenticate": "Bearer"}
            )
        raise HTTPException(404, "not found")
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
