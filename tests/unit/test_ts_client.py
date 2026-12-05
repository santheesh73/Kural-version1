"""The generated TS client covers every API operation and is committed up to date."""

from __future__ import annotations

import os
from pathlib import Path

from kural.core.config import get_settings
from scripts.gen_ts_client import build_spec, generate

ROOT = Path(__file__).resolve().parents[2]


def test_generated_client_is_current_and_complete() -> None:
    saved = dict(os.environ)
    try:
        spec = build_spec()  # sets throwaway keys in the environment
    finally:
        os.environ.clear()
        os.environ.update(saved)
        get_settings.cache_clear()
    code = generate(spec)
    ops = [(m.upper(), p) for p, ms in spec["paths"].items() for m in ms]
    ids = [op["operationId"] for ms in spec["paths"].values() for op in ms.values()]
    assert len(ids) == len(set(ids)), "operation ids (route function names) must be unique"
    assert "/runs/{run_id}/cancel" in spec["paths"] and "/auth/refresh" in spec["paths"]
    for app in ("pwa", "admin"):
        committed = (ROOT / "apps" / app / "src" / "generated" / "api.ts").read_text()
        for method, path in ops:
            marker = f"/** {method} {path} */"
            assert marker in code
            assert marker in committed, f"{app}: run `make gen-types` ({method} {path} missing)"
