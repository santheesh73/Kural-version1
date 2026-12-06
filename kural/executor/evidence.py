"""Masked accessibility snapshot captured when a step drifts (repair evidence).

The snapshot is Playwright's ARIA snapshot (roles + accessible names, one per line). It
is *page content*, i.e. untrusted: it is stored as data for the repair proposer and an
admin, never shown to the planner, and never executed or followed.

Masking happens here, at capture, before anything is stored:
- every form field's current value is dropped (``- textbox "Service number": 1234…`` →
  ``- textbox "Service number": [value]``), whatever it contains;
- every value Kural typed in this run (slots, secrets) is replaced wherever it appears;
- then the global redactor masks digit runs, phones, e-mails and tokens.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from kural.core.redaction import MASK, redact_text

MAX_SNAPSHOT = 8 * 1024
# A YAML-ish snapshot line ending in ": <value>" after a quoted name (inputs, options).
_VALUE = re.compile(r'^([ \t]*- [a-z]+(?: "[^"\n]*")?(?: \[[^\]\n]*\])*): \S.*$', re.MULTILINE)


def mask_snapshot(snapshot: str, typed: list[str]) -> str:
    text = _VALUE.sub(r"\1: [value]", snapshot)
    for v in sorted((t for t in typed if t), key=len, reverse=True):
        text = text.replace(v, MASK)
    text = redact_text(text)
    if len(text) > MAX_SNAPSHOT:
        text = text[:MAX_SNAPSHOT] + "\n# [truncated]"
    return text


def url_path(url: str) -> str:
    """Path only: queries and fragments can carry identifiers or tokens."""
    return urlsplit(url).path[:200]
