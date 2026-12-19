"""Words out of a file, parsed in a limited child process (``_child.py``)."""

from __future__ import annotations

import asyncio
import json
import resource
import sys
from dataclasses import dataclass

from kural.core.sandbox import ConfinementError, best_effort, confine_child
from kural.documents.sniff import DocumentRejectedError, Kind

_CPU_S = 60
_AS_BYTES = 2 * 1024**3  # pdfium and Tesseract map large shared libraries
_MAX_OUT = 8 * 1024**2


@dataclass(frozen=True)
class Word:
    page: int
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    conf: float
    line: int = -1  # OCR: Tesseract's line id on this page; -1: group by position


@dataclass(frozen=True)
class Extracted:
    pages: int
    words: list[Word]
    ocr: bool


def _limits() -> None:
    # Why: hostile PDFs/images (decompression bombs, parser bugs) get a bounded box.
    # The child writes no files (FSIZE 0) and can open only a few.
    resource.setrlimit(resource.RLIMIT_CPU, (_CPU_S, _CPU_S))
    resource.setrlimit(resource.RLIMIT_AS, (_AS_BYTES, _AS_BYTES))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
    # Limits do not stop a same-uid child reading its parent's /proc/<ppid>/environ (the
    # API's secrets) or opening a socket to Redis/Postgres: Landlock + seccomp do (audit
    # K-02, kural/core/sandbox.py). Fail closed: no confinement, no child.
    try:
        confine_child()
    except ConfinementError:
        if not best_effort():  # developer escape hatch only; production refuses it
            raise


async def extract(data: bytes, kind: Kind, *, max_pages: int, timeout_s: float) -> Extracted:
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",  # isolated: no user site, no cwd on the path
        "-m",
        "kural.documents._child",
        kind,
        str(max_pages),
        str(timeout_s),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        preexec_fn=_limits,
        env={"PATH": "/usr/bin:/bin", "OMP_THREAD_LIMIT": "1", "PYTHONPATH": _root()},
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(data), timeout=timeout_s + 5)
    except TimeoutError as e:
        proc.kill()
        await proc.wait()
        raise DocumentRejectedError("too_slow") from e
    if proc.returncode != 0 or not out or len(out) > _MAX_OUT:
        raise DocumentRejectedError("unreadable")
    res = json.loads(out)
    if "error" in res:
        raise DocumentRejectedError(str(res["error"]))
    words = [
        Word(
            int(w[0]),
            str(w[1]),
            float(w[2]),
            float(w[3]),
            float(w[4]),
            float(w[5]),
            float(w[6]),
            int(w[7]) if len(w) > 7 else -1,
        )
        for w in res["words"]
    ]
    return Extracted(pages=int(res["pages"]), words=words, ocr=bool(res["ocr"]))


def _root() -> str:
    # -I drops the cwd from sys.path; point it at the installed package explicitly.
    import kural

    return str(__import__("pathlib").Path(kural.__file__).resolve().parents[1])
