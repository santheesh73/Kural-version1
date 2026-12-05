"""Structured JSON logging; every handler goes through RedactionFilter."""

from __future__ import annotations

import contextvars
import json
import logging
import sys
from datetime import UTC, datetime

from kural.core.redaction import RedactionFilter, redact_text

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "request_id", default=None
)
run_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("run_id", default=None)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": request_id_var.get(),
            "run_id": run_id_var.get(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        # Final pass: redaction also covers exception text.
        return redact_text(json.dumps(payload, ensure_ascii=False))


def configure_logging(level: int = logging.INFO) -> None:
    root = logging.getLogger()
    root.setLevel(level)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(RedactionFilter())
    root.handlers = [handler]
    # Third-party loggers with their own handlers (uvicorn access log, celery) get the
    # same redaction filter, so nothing reaches a sink unfiltered.
    for name in ("uvicorn", "uvicorn.access", "uvicorn.error", "celery", "celery.task"):
        for h in logging.getLogger(name).handlers:
            h.addFilter(RedactionFilter())
