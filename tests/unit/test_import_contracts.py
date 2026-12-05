from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_import_linter_contracts_pass() -> None:
    exe = shutil.which("lint-imports") or str(ROOT / ".venv/bin/lint-imports")
    r = subprocess.run([exe], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_executor_has_no_minting_code_path() -> None:
    src = "\n".join(p.read_text() for p in (ROOT / "kural/executor").rglob("*.py"))
    assert "TokenMinter" not in src and "guard_signing_keys" not in src
