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


def test_only_profile_package_reads_profile_rows() -> None:
    """Profile ciphertext is decrypted in exactly one place (kural.profile).

    import-linter works on modules, not names, so this is an AST check: no other kural
    module may import the Profile model.
    """
    import ast

    offenders = []
    for p in (ROOT / "kural").rglob("*.py"):
        rel = p.relative_to(ROOT).as_posix()
        if rel.startswith(("kural/profile/", "kural/db/")):
            continue
        for node in ast.walk(ast.parse(p.read_text())):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module == "kural.db.models"
                and any(a.name == "Profile" for a in node.names)
            ):
                offenders.append(rel)
    assert offenders == []
