"""Admin views of explore runs and accessibility reports (docs/explore-mode.md,
docs/a11y-reports.md).

Explore runs are listed without their user: only the site, the registry topic words,
the pages read and the facts with ids masked. Reports carry no personal data by
construction (``kural.a11y``) and are exported for an admin to share by hand; Kural
never sends them anywhere itself.
"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.a11y.report import Report, markdown, to_html, to_pdf
from kural.api.deps import CurrentUser, admin_user, get_session, get_state
from kural.api.state import AppState
from kural.conversation.explore import sites
from kural.db.models import A11yReport, ExploreRun
from kural.explore.draft import draft_yaml

router = APIRouter(prefix="/admin")


def _uuid(v: str) -> uuid.UUID:
    try:
        return uuid.UUID(v)
    except ValueError:
        raise HTTPException(404, "not found") from None


@router.get("/explore/runs")
async def explore_runs(
    _: CurrentUser = Depends(admin_user),
    s: AsyncSession = Depends(get_session),
    limit: int = Query(50, ge=1, le=200),
) -> list[dict[str, Any]]:
    q = select(ExploreRun).order_by(ExploreRun.created_at.desc()).limit(limit)
    return [
        {
            "id": str(r.id),
            "origin": r.origin,
            "topics": r.topics,
            "status": r.status,
            "steps": r.steps,
            "facts": r.facts,
            "refused": len(r.refused),
            "report_id": str(r.report_id) if r.report_id else None,
            "created_at": r.created_at.isoformat(),
        }
        for r in (await s.execute(q)).scalars()
    ]


@router.get("/explore/runs/{explore_id}/draft")
async def explore_draft(
    explore_id: str,
    _: CurrentUser = Depends(admin_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    """A skill draft to finish and submit through the Forge. Only runs that found
    something can be drafted, and only for a site still in the signed registry."""
    row = await s.get(ExploreRun, _uuid(explore_id))
    if row is None:
        raise HTTPException(404, "not found")
    if row.status != "found":
        raise HTTPException(409, "only a run that found something can become a draft")
    site = next((x for x in sites(st) if x.origin == row.origin), None)
    if site is None:
        raise HTTPException(409, "site is no longer in the registry")
    names = [f["name"] for f in row.facts if isinstance(f.get("name"), str)]
    return {"yaml": draft_yaml(site, str(row.id), row.steps, names)}


def _report(r: A11yReport) -> Report:
    return Report(
        host=r.host,
        url_path=r.url_path,
        trigger=r.trigger,
        created_at=r.created_at,
        violations=list(r.violations),
        snapshot=r.snapshot,
        axe_ran=r.axe_ran,
    )


@router.get("/a11y-reports")
async def a11y_reports(
    _: CurrentUser = Depends(admin_user),
    s: AsyncSession = Depends(get_session),
    host: str | None = None,
    limit: int = Query(50, ge=1, le=200),
) -> list[dict[str, Any]]:
    q = select(A11yReport).order_by(A11yReport.created_at.desc()).limit(limit)
    if host:
        q = q.where(A11yReport.host == host)
    return [
        {
            "id": str(r.id),
            "host": r.host,
            "url_path": r.url_path,
            "trigger": r.trigger,
            "skill_id": r.skill_id,
            "axe_ran": r.axe_ran,
            "issues": len(r.violations),
            "created_at": r.created_at.isoformat(),
        }
        for r in (await s.execute(q)).scalars()
    ]


@router.get("/a11y-reports/{report_id}")
async def a11y_report(
    report_id: str,
    _: CurrentUser = Depends(admin_user),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    r = await s.get(A11yReport, _uuid(report_id))
    if r is None:
        raise HTTPException(404, "not found")
    return {
        "id": str(r.id),
        "host": r.host,
        "url_path": r.url_path,
        "trigger": r.trigger,
        "skill_id": r.skill_id,
        "axe_ran": r.axe_ran,
        "violations": r.violations,
        "created_at": r.created_at.isoformat(),
        "markdown": markdown(_report(r)),
    }


_TYPES = {
    "md": "text/markdown; charset=utf-8",
    "html": "text/html; charset=utf-8",
    "pdf": "application/pdf",
}


@router.get("/a11y-reports/{report_id}/export")
async def a11y_export(
    report_id: str,
    format: Literal["md", "html", "pdf"] = "md",
    _: CurrentUser = Depends(admin_user),
    s: AsyncSession = Depends(get_session),
) -> Response:
    r = await s.get(A11yReport, _uuid(report_id))
    if r is None:
        raise HTTPException(404, "not found")
    rep = _report(r)
    body: bytes = (
        to_pdf(rep)
        if format == "pdf"
        else (to_html(rep) if format == "html" else markdown(rep)).encode()
    )
    name = f"kural-a11y-{r.host}-{str(r.id)[:8]}.{format}"
    return Response(
        body,
        media_type=_TYPES[format],
        # A download, never rendered in the admin origin (the HTML is escaped anyway).
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
