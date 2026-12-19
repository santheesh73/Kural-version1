"""docs/security-controls.md must point at things that exist (audit K-19).

Every row names the code that implements a control and the tests that prove it. A row that
cites a test which was renamed, or a file which was moved, is a claim nobody can check, so
this fails the build when any citation stops resolving. It cannot tell whether a row
*describes* the code correctly; that still takes a reader. It only keeps the pointers honest.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "security-controls.md"
CODE_DIRS = ("kural", "tests", "evals", "scripts", "apps", "e2e", "infra", "audit")
FILE = re.compile(r"^[\w./\-]+\.(?:py|ts|tsx|yml|yaml|md|conf|toml|json|sh|ps1|sql)$")
TEST = re.compile(r"^test_\w+$")


def _rows() -> list[tuple[str, list[str]]]:
    out = []
    for line in DOC.read_text().splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 4 and cells[0].isdigit():
            out.append((cells[0], re.findall(r"`([^`]+)`", " ".join(cells[2:4]))))
    return out


def _defined_tests() -> set[str]:
    names: set[str] = set()
    for d in CODE_DIRS:
        for p in (ROOT / d).rglob("*.py"):
            if "node_modules" in p.parts or ".venv" in p.parts:
                continue
            names.update(re.findall(r"^\s*(?:async\s+)?def (test_\w+)", p.read_text(), re.M))
        for p in (ROOT / d).rglob("*.ts*"):
            if "node_modules" in p.parts:
                continue
            names.update(re.findall(r"""(?:it|test)\(\s*["'`]([^"'`]+)["'`]""", p.read_text()))
    return names


def _by_name(name: str) -> Path | None:
    """A bare file name in a row (``test_audit.py``) is shorthand for the one place it lives."""
    if (ROOT / name).is_file():
        return ROOT / name
    for d in CODE_DIRS:
        for p in (ROOT / d).rglob(name):
            if "node_modules" not in p.parts and ".venv" not in p.parts:
                return p
    return None


def test_the_table_is_parsed() -> None:
    rows = _rows()
    assert len(rows) > 150  # 170-odd controls; a parse that finds none would pass vacuously
    assert len({n for n, _ in rows}) == len(rows), "duplicate control number"


def test_every_cited_test_exists() -> None:
    have = _defined_tests()
    missing = sorted(
        {f"row {n}: {c}" for n, cites in _rows() for c in cites if TEST.match(c) and c not in have}
    )
    assert not missing, missing


def test_every_cited_file_exists() -> None:
    missing = []
    for n, cites in _rows():
        for c in cites:
            path, _, member = c.partition("::")
            if not FILE.match(path) or "*" in path:
                continue
            f = ROOT / path if "/" in path else _by_name(path)
            if f is None or not f.is_file():
                missing.append(f"row {n}: {path}")
            elif member and not re.search(rf"\b{re.escape(member)}\b", f.read_text()):
                missing.append(f"row {n}: {path}::{member}")
    assert not missing, sorted(set(missing))


def test_claims_that_other_fixes_made_stale_are_not_back() -> None:
    """Things the audit fixed and the docs once got wrong: say them only in their new form."""
    text = DOC.read_text()
    assert "health exempt" not in text  # K-16: probes have their own limit
    docs = "\n".join(p.read_text() for p in (ROOT / "docs").glob("*.md"))
    assert "4–6 digits" not in docs and "4 to 6 digits" not in docs  # K-14: exactly 6
