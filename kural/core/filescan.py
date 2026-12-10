"""File scanning shared by the executor (downloads, form uploads) and the API (form
attachments): only small documents/images of a known type pass.

Type is decided from magic bytes, never from a file name or Content-Type, so an
executable renamed "bill.pdf" is rejected.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

MAX_BYTES = 10 * 1024 * 1024
FileKind = Literal["pdf", "png", "jpeg"]

_MAGIC: list[tuple[bytes, FileKind]] = [
    (b"%PDF-", "pdf"),
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpeg"),
]
CONTENT_TYPES: dict[FileKind, str] = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpeg": "image/jpeg",
}


class FileRejectedError(Exception):
    pass


@dataclass(frozen=True)
class ScannedFile:
    kind: FileKind
    size: int


def scan(data: bytes) -> ScannedFile:
    if not data:
        raise FileRejectedError("empty")
    if len(data) > MAX_BYTES:
        raise FileRejectedError("too_large")
    for magic, kind in _MAGIC:
        if data.startswith(magic):
            if kind == "pdf" and (b"/JavaScript" in data or b"/Launch" in data):
                # Active PDF content is a common malware vector; refuse it outright.
                raise FileRejectedError("pdf_active_content")
            return ScannedFile(kind, len(data))
    raise FileRejectedError("unsupported_type")
