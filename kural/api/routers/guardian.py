"""Guardian skeleton: pairing codes + dev-only approval. Real delivery is TODO."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.deps import CurrentUser, current_user, get_session, get_state
from kural.api.routers.runs import _own_run, _pending, guard_check
from kural.api.state import AppState
from kural.contracts.events import RunEvent
from kural.core.observability import TOKENS_MINTED
from kural.db.models import Guardian
from kural.executor.channels import RedisChannels, k_token
from kural.guardian.pairing import hash_code, new_pairing_code

router = APIRouter()


class PairRequest(BaseModel):
    helper_contact: str = Field(min_length=3, max_length=100)


@router.post("/guardians/pair")
async def pair(
    body: PairRequest,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    pepper = st.settings.audit_pepper.encode()
    code = new_pairing_code()
    g = Guardian(
        user_id=user.id,
        helper_contact_hash=hash_code(pepper, body.helper_contact),
        pairing_code_hash=hash_code(pepper, code),
        scopes=["approve_irreversible"],
    )
    s.add(g)
    await s.commit()
    await st.audit.append("user", "guardian.pairing_started", {"guardian_id": str(g.id)})
    # Code is shown once to the user to read out to their helper; only its hash is stored.
    return {"guardian_id": str(g.id), "pairing_code": code}


@router.post("/dev/guardian/{run_id}/{step_id}/approve")
async def dev_guardian_approve(
    run_id: str,
    step_id: str,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    """DEV ONLY stand-in for the guardian's own app approving. Mints a guardian token."""
    if not st.settings.is_dev or st.minter is None:
        raise HTTPException(404)
    run = await _own_run(s, run_id, user)
    rec = await _pending(st, run_id, step_id, "confirm")
    if "guardian" not in rec.get("requires", []):
        raise HTTPException(409, "guardian approval not required")
    guard_hash, _ = await guard_check(st, s, run, step_id, rec)
    TOKENS_MINTED.labels("guardian").inc()
    tok = st.minter.mint(
        user_id=rec["user_id"],
        run_id=run_id,
        step_id=step_id,
        skill_id=rec["skill_id"],
        skill_version=rec["skill_version"],
        values_hash=guard_hash,
        kind="guardian",
    )
    await st.redis.set(k_token(run_id, step_id, "guardian"), tok, ex=st.settings.token_ttl_s)
    await st.audit.append(
        "guard", "token.minted", {"step_id": step_id, "kind": "guardian"}, run_id=run_id
    )
    # Tell the user's screen (it shows "waiting for your helper"); no values in the event.
    await RedisChannels(st.redis).emit(
        RunEvent(type="guardian.result", run_id=run_id, step_id=step_id, decision="approved")
    )
    return {"status": "approved"}
