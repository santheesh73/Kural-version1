"""GET /files/{id}: serve a scanned download through a signed, short-lived link."""

from __future__ import annotations

import base64
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api import files
from kural.api.deps import get_session, get_state
from kural.api.state import AppState
from kural.db.models import RunFile

router = APIRouter(prefix="/files", tags=["files"])
_EXT = {"application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg"}
# CAPTCHA challenge media is shown/played in the page (inline), never saved as a file.
_INLINE = {"image/png", "image/jpeg", "audio/mpeg", "audio/wav", "audio/ogg"}
SERVED_PURPOSES = ("download", "captcha")  # evidence screenshots are never served here


@router.get("/{file_id}")
async def get_file(
    file_id: str,
    u: str,
    exp: int,
    sig: str,
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> Response:
    # Same 404 for bad signature, expiry, wrong user or missing file: no oracle.
    if not files.verify(st.settings.jwt_secret, file_id, u, exp, sig):
        raise HTTPException(404)
    try:
        row = await s.get(RunFile, uuid.UUID(file_id))
    except ValueError as e:
        raise HTTPException(404) from e
    if (
        row is None
        or row.purpose not in SERVED_PURPOSES
        or str(row.user_id) != u
        or row.expires_at < datetime.now(UTC)
    ):
        raise HTTPException(404)
    data = base64.b64decode(st.cipher.decrypt(f"run_file:{row.purpose}", row.ciphertext))
    if row.purpose == "captcha":
        if row.content_type not in _INLINE:
            raise HTTPException(404)
        return Response(
            content=data,
            media_type=row.content_type,
            headers={
                "Content-Disposition": "inline",
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                # Media only: nothing in it can run as a document.
                "Content-Security-Policy": "default-src 'none'; sandbox",
            },
        )
    return Response(
        content=data,
        media_type=row.content_type,
        headers={
            # Fixed name: the site's suggested filename never reaches the user's device.
            "Content-Disposition": (
                f'attachment; filename="kural-document.{_EXT[row.content_type]}"'
            ),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def challenge_urls(secret: str, refs: object, user_id: str) -> dict[str, str]:
    """Signed 5-minute links for a CAPTCHA's stored picture/audio (file ids from the
    executor's pending record or event; anything else is dropped)."""
    out: dict[str, str] = {}
    if isinstance(refs, dict):
        for kind in ("image", "audio"):
            ref = refs.get(kind)
            if isinstance(ref, str):
                try:
                    uuid.UUID(ref)
                except ValueError:
                    continue
                out[kind] = signed_path(secret, ref, user_id)
    return out


def signed_path(secret: str, file_id: str, user_id: str) -> str:
    exp, sig = files.sign(secret, file_id, user_id)
    return f"/files/{file_id}?u={user_id}&exp={exp}&sig={sig}"
