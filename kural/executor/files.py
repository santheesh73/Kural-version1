"""Download scanning: only small documents/images of a known type ever leave the worker.

Type is decided from magic bytes, never from the site's file name or Content-Type, so an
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


# ---- CAPTCHA challenge media ------------------------------------------------------------
# The picture is Chromium's own PNG of one element; the audio comes from the site. Both
# are tiny, short-lived (minutes) and shown only to the run's user and their helper.
MAX_CHALLENGE_BYTES = 1024 * 1024
ChallengeKind = Literal["png", "jpeg", "mp3", "wav", "ogg"]
CHALLENGE_TYPES: dict[ChallengeKind, str] = {
    "png": "image/png",
    "jpeg": "image/jpeg",
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "ogg": "audio/ogg",
}


def scan_challenge(data: bytes) -> ChallengeKind:
    """Decide the type from magic bytes only (never the site's Content-Type)."""
    if not data:
        raise FileRejectedError("empty")
    if len(data) > MAX_CHALLENGE_BYTES:
        raise FileRejectedError("too_large")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith(b"RIFF") and data[8:12] == b"WAVE":
        return "wav"
    if data.startswith(b"OggS"):
        return "ogg"
    if data.startswith(b"ID3") or (len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0):
        return "mp3"
    raise FileRejectedError("unsupported_type")
