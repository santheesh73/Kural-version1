"""v2 document reader routes (docs/document-reader.md).

* ``POST /documents``: an upload or a camera photo (base64 JSON); sniffed, size- and
  page-capped, parsed in the limited child process, explained from grounded fields.
* ``POST /documents/from-run-file``: explain a file a skill run downloaded (owner only).
* ``GET /documents``, ``GET /documents/{id}``, ``DELETE /documents/{id}``.

A document can't start a run, create a reminder or message anyone: these routes only
store fields and return the template explanation.
"""

from __future__ import annotations

import base64
import binascii
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.deps import CurrentUser, current_user, get_session, get_state
from kural.api.state import AppState
from kural.contracts.document import (
    DocumentFromRunFile,
    DocumentSummary,
    DocumentView,
    UploadDocument,
)
from kural.db.models import RunFile
from kural.documents import service
from kural.documents.sniff import DocumentRejectedError

router = APIRouter(prefix="/documents", tags=["documents"])


async def _process(
    st: AppState, s: AsyncSession, user: CurrentUser, data: bytes, source: str
) -> DocumentView:
    if not await st.limiter.hit(
        f"documents:{user.id}", limit=st.settings.documents_per_hour, window_s=3600
    ):
        raise HTTPException(429, "too many documents")
    try:
        return await service.process(st, s, user.id, data, source)  # type: ignore[arg-type]
    except DocumentRejectedError as e:
        # A reason code only (unsupported_type, too_large, too_many_pages, ...).
        raise HTTPException(422, str(e)) from e


@router.post("", response_model=DocumentView)
async def upload(
    body: UploadDocument,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> DocumentView:
    try:
        data = base64.b64decode(body.content_b64, validate=True)
    except (binascii.Error, ValueError) as e:
        raise HTTPException(422, "not base64") from e
    return await _process(st, s, user, data, body.source)


@router.post("/from-run-file", response_model=DocumentView)
async def from_run_file(
    body: DocumentFromRunFile,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> DocumentView:
    try:
        row = await s.get(RunFile, uuid.UUID(body.file_id))
    except ValueError:
        row = None
    if (
        row is None
        or row.user_id != user.id
        or row.purpose != "download"
        or row.expires_at < datetime.now(UTC)
    ):
        raise HTTPException(404)
    data = base64.b64decode(st.cipher.decrypt("run_file:download", row.ciphertext))
    return await _process(st, s, user, data, "download")


@router.get("", response_model=list[DocumentSummary])
async def list_documents(
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> list[DocumentSummary]:
    return await service.summaries(st, s, user.id)


@router.get("/{doc_id}", response_model=DocumentView)
async def get_document(
    doc_id: str,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> DocumentView:
    try:
        return await service.view(st, s, user.id, doc_id)
    except LookupError as e:
        raise HTTPException(404) from e


@router.delete("/{doc_id}", status_code=204)
async def delete_document(
    doc_id: str,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> None:
    try:
        await service.remove(st, s, user.id, doc_id)
    except LookupError as e:
        raise HTTPException(404) from e
