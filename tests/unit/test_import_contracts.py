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
    """K-19: this used to grep the executor's source for two words, which a rename or a
    string concatenation beats. It now asks the import graph (nothing in the executor can
    reach the module that mints, directly or through any chain) and walks the syntax tree
    (nothing in the executor names the signing keys or the minter, whatever it imports)."""
    import ast

    import grimp

    graph = grimp.build_graph("kural")
    assert not graph.chain_exists(
        importer="kural.executor", imported="kural.guard.minting", as_packages=True
    )
    names = {"TokenMinter", "guard_signing_keys"}
    offenders = []
    for p in (ROOT / "kural/executor").rglob("*.py"):
        for node in ast.walk(ast.parse(p.read_text())):
            used = (
                node.id
                if isinstance(node, ast.Name)
                else node.attr
                if isinstance(node, ast.Attribute)
                else node.name
                if isinstance(node, ast.alias)
                else None
            )
            if used and used.split(".")[-1] in names:
                offenders.append(f"{p.relative_to(ROOT)}:{node.lineno}: {used}")  # type: ignore[attr-defined]
    assert not offenders, offenders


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
