"""Voice-note media: download limits, type sniffing and sandboxed transcoding.

Media from WhatsApp is untrusted input. It is:

* size-limited before and while downloading (the declared size is not trusted);
* typed by its magic bytes, not by the declared MIME type;
* decoded by ffmpeg in a child process with CPU, memory, file-size and wall-clock
  limits and a duration cap, so a malformed or "bomb" file can't take the API down;
* held in memory only. Voice notes are transcribed and dropped; they are never stored
  (stricter than "encrypted with a TTL": there is nothing to encrypt).
"""

from __future__ import annotations

import asyncio
import re
import resource
from dataclasses import dataclass

import httpx

MAX_SECONDS = 120
_AS_BYTES = 2 * 1024 * 1024 * 1024
_MEDIA_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


class MediaError(Exception):
    """The media was refused (too big, wrong type, undecodable). Never echoes content."""


@dataclass(frozen=True)
class Audio:
    data: bytes
    content_type: str


def sniff_audio(data: bytes) -> str | None:
    """The container type from magic bytes, or None if it isn't audio we accept."""
    if data.startswith(b"OggS"):
        return "audio/ogg"
    if data.startswith(b"#!AMR"):
        return "audio/amr"
    if data.startswith(b"ID3") or data[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mpeg"
    if data[:2] in (b"\xff\xf1", b"\xff\xf9"):
        return "audio/aac"
    if len(data) >= 12 and data[4:8] == b"ftyp":
        return "audio/mp4"
    return None


async def download(
    client: httpx.AsyncClient, base_url: str, token: str, media_id: str, max_bytes: int
) -> bytes:
    """Fetch a media object: look up its URL, then stream it with a hard size cap."""
    # Ids go into a URL path: only plain id characters (no "/", "..", "?").
    if not _MEDIA_ID.fullmatch(media_id):
        raise MediaError("bad media id")
    auth = {"Authorization": f"Bearer {token}"}
    meta = await client.get(f"{base_url}/{media_id}", headers=auth)
    if meta.status_code >= 300:
        raise MediaError(f"media lookup HTTP {meta.status_code}")
    info = meta.json()
    url = info.get("url")
    if not isinstance(url, str) or not url.startswith("https://"):
        raise MediaError("media url missing")
    declared = info.get("file_size")
    if isinstance(declared, int) and declared > max_bytes:
        raise MediaError("media too large")
    buf = bytearray()
    async with client.stream("GET", url, headers=auth) as r:
        if r.status_code >= 300:
            raise MediaError(f"media download HTTP {r.status_code}")
        async for chunk in r.aiter_bytes():
            buf += chunk
            # Checked while streaming: the declared size can lie.
            if len(buf) > max_bytes:
                raise MediaError("media too large")
    return bytes(buf)


def _limits(max_out: int) -> None:  # pragma: no cover - runs in the child process
    resource.setrlimit(resource.RLIMIT_CPU, (20, 20))
    # Address space, not resident memory: ffmpeg maps many shared libraries, so the cap
    # is generous; CPU time, output size and the wall-clock timeout bound the work.
    resource.setrlimit(resource.RLIMIT_AS, (_AS_BYTES, _AS_BYTES))
    resource.setrlimit(resource.RLIMIT_FSIZE, (max_out, max_out))
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))


async def _ffmpeg(args: list[str], data: bytes, max_out: int, timeout_s: float) -> bytes:
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-threads",
        "1",
        *args,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        preexec_fn=lambda: _limits(max_out),
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(data), timeout=timeout_s)
    except TimeoutError as e:
        proc.kill()
        await proc.wait()
        raise MediaError("transcode timed out") from e
    if proc.returncode != 0 or not out or len(out) > max_out:
        # ffmpeg's own last line (format errors; it never echoes the audio) helps ops.
        tail = err.decode(errors="replace").strip().splitlines()[-1:] if err else []
        raise MediaError(f"transcode failed ({proc.returncode}): {' '.join(tail)[:160]}")
    return out


async def to_wav(data: bytes, timeout_s: float = 15.0) -> Audio:
    """A voice note → 16 kHz mono WAV for STT (capped at MAX_SECONDS)."""
    if sniff_audio(data) is None:
        raise MediaError("not an accepted audio type")
    # 16 kHz * 2 bytes * MAX_SECONDS + header: the most a capped decode can produce.
    max_out = 16000 * 2 * MAX_SECONDS + 4096
    args = ["-i", "pipe:0", "-t", str(MAX_SECONDS), "-ac", "1", "-ar", "16000", "-f", "wav"]
    out = await _ffmpeg([*args, "pipe:1"], data, max_out, timeout_s)
    return Audio(out, "audio/wav")


async def to_voice_note(data: bytes, timeout_s: float = 15.0) -> Audio:
    """Kural's TTS audio (WAV) → OGG/Opus, the format WhatsApp plays as a voice note."""
    args = ["-i", "pipe:0", "-t", str(MAX_SECONDS), "-ac", "1", "-c:a", "libopus"]
    out = await _ffmpeg([*args, "-b:a", "24k", "-f", "ogg", "pipe:1"], data, 2_000_000, timeout_s)
    return Audio(out, "audio/ogg")
