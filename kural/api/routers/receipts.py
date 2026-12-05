from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.deps import CurrentUser, current_user, get_session, get_state
from kural.api.state import AppState
from kural.contracts.receipt import Receipt
from kural.db.models import ReceiptRow
from kural.receipts.builder import replay

router = APIRouter(prefix="/receipts")


def _load(st: AppState, row: ReceiptRow) -> Receipt:
    return Receipt.model_validate_json(st.cipher.decrypt("receipt", row.body_ciphertext))


@router.get("")
async def list_receipts(
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    rows = (
        (
            await s.execute(
                select(ReceiptRow)
                .where(ReceiptRow.user_id == user.id)
                .order_by(ReceiptRow.created_at.desc())
                .limit(50)
            )
        )
        .scalars()
        .all()
    )
    return [_load(st, r).model_dump(mode="json") for r in rows]


@router.get("/{run_id}/replay")
async def what_did_you_do(
    run_id: str,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        rid = uuid.UUID(run_id)
    except ValueError as e:
        raise HTTPException(404) from e
    row = (
        await s.execute(
            select(ReceiptRow).where(ReceiptRow.run_id == rid, ReceiptRow.user_id == user.id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(404)
    return {"run_id": run_id, "say": replay(_load(st, row)).model_dump()}
