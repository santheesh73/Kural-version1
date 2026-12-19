"""API side of the isolated parser (audit K-02): send the bytes, get the words back.

The file goes over the internal backend network to the parser container and is never stored
on the way. A parser that is down, slow or answers with anything unexpected is simply an
unreadable document: no fallback to parsing in this process, because the whole point is
that the API never touches hostile bytes.
"""

from __future__ import annotations

import httpx

from kural.documents.extract import Extracted, Word
from kural.documents.sniff import DocumentRejectedError, Kind

_REASONS = {
    "too_large",
    "too_many_pages",
    "too_many_pixels",
    "ocr_unavailable",
    "too_slow",
    "unsupported_type",
    "unreadable",
}


async def extract_remote(
    url: str, data: bytes, kind: Kind, *, max_pages: int, timeout_s: float
) -> Extracted:
    try:
        async with httpx.AsyncClient(timeout=timeout_s + 10) as c:
            r = await c.post(
                f"{url.rstrip('/')}/parse",
                params={"max_pages": max_pages, "timeout_s": timeout_s},
                content=data,
                headers={"content-type": "application/octet-stream"},
            )
    except httpx.HTTPError as e:
        raise DocumentRejectedError("unreadable") from e
    try:
        body = r.json()
    except ValueError as e:
        raise DocumentRejectedError("unreadable") from e
    if r.status_code != 200 or not isinstance(body, dict):
        reason = str(body.get("error", "")) if isinstance(body, dict) else ""
        raise DocumentRejectedError(reason if reason in _REASONS else "unreadable")
    try:
        words = [
            Word(
                int(w[0]),
                str(w[1]),
                float(w[2]),
                float(w[3]),
                float(w[4]),
                float(w[5]),
                float(w[6]),
                int(w[7]),
            )
            for w in body["words"]
        ]
        return Extracted(pages=int(body["pages"]), words=words, ocr=bool(body["ocr"]))
    except (KeyError, TypeError, ValueError, IndexError) as e:
        raise DocumentRejectedError("unreadable") from e
