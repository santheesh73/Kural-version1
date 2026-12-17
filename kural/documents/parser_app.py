"""The isolated document parser service (audit K-02): bytes in, words out.

Parsing hostile PDFs and photos (pdfium, Pillow, Tesseract) is the riskiest thing Kural does
with user files, so it does not happen in the API process, next to the Guard signing key.
This service runs in its OWN container that holds nothing of Kural's: no keys, no database
login, no token, no Redis, no outbound network (it only answers the API on the internal
backend network). It is a pure function, so it needs no authentication: anyone who can
reach it can only get words back from bytes they already have.

* It refuses to start if its environment carries any Kural secret (`PARSER_FORBIDDEN_ENV`),
  so a mistaken `env_file` fails loudly instead of quietly leaking into a parser.
* Each file is parsed by a further child that is confined by the kernel
  (`kural/core/sandbox.py`: no sockets, no `/proc/<ppid>`, read-only allow-list).
* A semaphore bounds concurrency; every limit (size, pages, seconds) is enforced again here
  because this process, not the API, faces the hostile bytes.
* The file is never written anywhere and never logged; only counts are.

Run: `uvicorn --factory kural.documents.parser_app:create_app --host 0.0.0.0 --port 9000`
"""

from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import asdict

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from kural.core.safety import UnsafeConfigurationError, parser_environment_problems
from kural.core.sandbox import best_effort, landlock_abi
from kural.documents.extract import extract
from kural.documents.sniff import DocumentRejectedError, sniff

log = logging.getLogger("kural.documents.parser")

# The API sends at most `document_max_bytes` (5 MB); this is the hard ceiling here.
MAX_BYTES = int(os.environ.get("PARSER_MAX_BYTES", "6000000"))
MAX_PAGES = int(os.environ.get("PARSER_MAX_PAGES", "20"))
MAX_TIMEOUT_S = float(os.environ.get("PARSER_MAX_TIMEOUT_S", "60"))
CONCURRENCY = int(os.environ.get("PARSER_CONCURRENCY", "2"))


def create_app(environ: dict[str, str] | None = None) -> FastAPI:
    env = dict(os.environ) if environ is None else environ
    held = parser_environment_problems(env)
    if held:
        raise UnsafeConfigurationError(
            "document parser: refusing to start holding Kural secrets it must never have: "
            + ", ".join(held)
        )
    # Fail at start-up, not at the first document, if the kernel (or Docker's seccomp
    # profile) will not let the child be confined.
    if not best_effort() and landlock_abi() < 1:
        raise UnsafeConfigurationError(
            "document parser: Landlock is not available here, so the parsing child cannot be "
            "confined; refusing to parse hostile files unconfined"
        )
    gate = asyncio.Semaphore(CONCURRENCY)
    app = FastAPI(title="kural-document-parser", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz")
    async def healthz() -> dict[str, bool]:
        return {"ok": True}

    @app.post("/parse")
    async def parse(request: Request, max_pages: int = 10, timeout_s: float = 40.0) -> JSONResponse:
        declared = request.headers.get("content-length", "")
        if not declared.isdigit() or int(declared) > MAX_BYTES:
            return JSONResponse({"error": "too_large"}, status_code=413)
        data = b""
        async for chunk in request.stream():
            data += chunk
            if len(data) > MAX_BYTES:  # a lying Content-Length
                return JSONResponse({"error": "too_large"}, status_code=413)
        try:
            kind = sniff(data)  # by bytes, never by what the caller claims
            async with gate:
                got = await extract(
                    data,
                    kind,
                    max_pages=max(1, min(max_pages, MAX_PAGES)),
                    timeout_s=max(1.0, min(timeout_s, MAX_TIMEOUT_S)),
                )
        except DocumentRejectedError as e:
            return JSONResponse({"error": str(e)}, status_code=422)
        finally:
            del data
        log.info(
            "parsed %s: %d page(s), %d word(s), ocr=%s", kind, got.pages, len(got.words), got.ocr
        )
        return JSONResponse(
            {
                "pages": got.pages,
                "ocr": got.ocr,
                "words": [list(asdict(w).values()) for w in got.words],
            }
        )

    return app
