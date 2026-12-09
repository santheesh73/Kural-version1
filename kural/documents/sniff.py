"""What a file is, by its bytes (never by its name or declared type)."""

from __future__ import annotations

from typing import Literal

Kind = Literal["pdf", "png", "jpeg", "webp"]
MIME: dict[Kind, str] = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
}


class DocumentRejectedError(ValueError):
    """The file is not one Kural reads, or is over a limit. The message is a reason code."""


def sniff(data: bytes) -> Kind:
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    raise DocumentRejectedError("unsupported_type")
