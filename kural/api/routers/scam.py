from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from kural.api.deps import CurrentUser, current_user
from kural.guard.scam_shield import check_url

router = APIRouter()


class ScamCheck(BaseModel):
    url: str = Field(min_length=3, max_length=2048)


@router.post("/scam-check")
async def scam_check(body: ScamCheck, _: CurrentUser = Depends(current_user)) -> dict[str, Any]:
    v = check_url(body.url)
    return {
        "verdict": v.verdict,
        "matched_official": v.matched_official,
        "reasons": v.reasons,
        "warning": v.warning.model_dump() if v.warning else None,
    }
