"""Save a report, at most one per page and trigger a day (a site that breaks every run
would otherwise fill the table with copies)."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.db.models import A11yReport

_ID_SEGMENT = re.compile(r"\d{4,}|[0-9a-fA-F-]{16,}|[^/]{41,}")


def public_path(path: str) -> str:
    """The path with anything that looks like an identifier replaced, so a report can be
    shared: "/bill/123456789/view" -> "/bill/:id/view"."""
    segs = [":id" if _ID_SEGMENT.search(seg) else seg for seg in path.split("/")]
    return "/".join(segs)[:200]


async def record(
    s: AsyncSession,
    *,
    host: str,
    url_path: str,
    trigger: str,
    skill_id: str | None,
    violations: list[dict[str, Any]] | None,
    snapshot: str,
    now: datetime,
) -> A11yReport:
    url_path = public_path(url_path)
    same = (
        await s.execute(
            select(A11yReport)
            .where(
                A11yReport.host == host,
                A11yReport.url_path == url_path,
                A11yReport.trigger == trigger,
                A11yReport.created_at >= now - timedelta(days=1),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if same is not None:
        return same
    row = A11yReport(
        host=host[:253],
        url_path=url_path[:200],
        trigger=trigger,
        skill_id=skill_id,
        violations=violations or [],
        snapshot=snapshot,
        axe_ran=violations is not None,
    )
    s.add(row)
    await s.flush()
    return row
