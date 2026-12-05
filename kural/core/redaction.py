"""PII/secret redaction applied to every log record and every outbound event.

Why: defence in depth. Even if a developer logs a value by mistake, digit runs
>= 6, emails, phone numbers, registered profile values and registered secrets
are masked before they reach any sink.
"""

from __future__ import annotations

import logging
import re
import threading
from typing import Any

MASK = "[REDACTED]"
_DIGITS = re.compile(r"\d[\d\s-]{4,}\d")  # 6+ digit chars incl. separators
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Bearer/JWT-shaped tokens and token query params (e.g. in access logs).
_JWT = re.compile(r"eyJ[\w-]{5,}\.[\w-]{5,}\.[\w-]{5,}")
# Credential-bearing query params (signed file links carry sig=) are masked in logs.
_TOKEN_PARAM = re.compile(r"((?:access_)?token=|sig=)[^&\s\"']+", re.IGNORECASE)
_PHONE = re.compile(r"\+?\d[\d ()-]{7,}\d")


class _Registry:
    """Process-wide set of known sensitive literal values (profile + secrets)."""

    def __init__(self) -> None:
        self._values: set[str] = set()
        self._lock = threading.Lock()

    def add(self, value: str) -> None:
        if value and len(value) >= 3:
            with self._lock:
                self._values.add(value)

    def discard(self, value: str) -> None:
        with self._lock:
            self._values.discard(value)

    def snapshot(self) -> list[str]:
        with self._lock:
            return sorted(self._values, key=len, reverse=True)


sensitive_values = _Registry()


_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _count_digits(s: str) -> int:
    return sum(c.isdigit() for c in s)


def _mask_digits(m: re.Match[str]) -> str:
    g = m.group()
    # ISO dates (e.g. a bill due date) are not identifiers; everything else with 6+ digits is.
    if _ISO_DATE.fullmatch(g.strip()):
        return g
    return MASK if _count_digits(g) >= 6 else g


def redact_text(text: str) -> str:
    for v in sensitive_values.snapshot():
        text = text.replace(v, MASK)
    text = _JWT.sub(MASK, text)
    text = _TOKEN_PARAM.sub(lambda m: m.group(1) + MASK, text)
    text = _EMAIL.sub(MASK, text)
    text = _PHONE.sub(_mask_digits, text)
    text = _DIGITS.sub(_mask_digits, text)
    return text


def redact_obj(obj: Any) -> Any:
    if isinstance(obj, str):
        return redact_text(obj)
    if isinstance(obj, dict):
        return {k: redact_obj(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [redact_obj(v) for v in obj]
    return obj


def last4(value: str) -> str:
    digits = "".join(c for c in value if c.isalnum())
    return digits[-4:] if len(digits) >= 4 else ""


class RedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        # Redact the template and each argument in place (keeping args' shape), so
        # formatters that unpack record.args (e.g. uvicorn's access log) still work.
        if isinstance(record.args, dict):
            record.args = redact_obj(record.args)
        elif record.args:
            record.args = tuple(redact_obj(a) for a in record.args)
        record.msg = redact_text(record.msg) if isinstance(record.msg, str) else record.msg
        for key, val in list(record.__dict__.items()):
            if key.startswith("k_") and isinstance(val, str | dict | list):
                record.__dict__[key] = redact_obj(val)
        return True
