"""Canonical JSON: the single serialisation used for every hash and signature.

Why: values_hash, audit hashes and skill signatures must be byte-identical
across processes, so key order, whitespace and unicode handling are fixed here.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from typing import Any


def _normalise(obj: Any) -> Any:
    if isinstance(obj, str):
        return unicodedata.normalize("NFC", obj)
    if isinstance(obj, dict):
        return {_normalise(k): _normalise(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [_normalise(v) for v in obj]
    return obj


def canonical_json(obj: Any) -> bytes:
    return json.dumps(
        _normalise(obj), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
