"""Forge suite (v2 Phase 8): the checks that stand between a volunteer's capture and a
signed skill.

No database, browser or network: the scanner, risk summary and role rules are pure.
(The full submit → sandbox → review → sign flow runs in
``tests/integration/test_forge_community.py``.)

* **personal data recall**: 6,000 generated identifiers (valid Aadhaar numbers, mobile
  numbers in several spellings, PAN, IFSC, account numbers, personal e-mail addresses)
  planted in fixture-like HTML (text, attributes, comments, scripts). Every one must be
  found, and no finding may carry the full value.
* **false alarms**: every practice and live fixture page, the practice site's pages and
  2,000 generated ordinary lines (dates, amounts, references, documented fake numbers,
  test e-mail domains) must raise nothing, or volunteers learn to ignore the scanner.
* **risk summary**: 2,000 random edits to the practice skills (add a host, drop the
  helper, add a write step, add a secret step, loosen a text extract): each must be
  flagged as needing attention, and an unchanged skill never is.
* **roles**: for every role and author/non-author pair, only the allowed actions pass
  the role check, and the author is never allowed to review or sign (two-person rule).
* **boxed in**: the sandbox imports nothing that signs, publishes, mints or plans.

Pass bar: 100% recall, 0 false alarms, 0 missed risk flags, 0 role violations, 0
forbidden imports.
"""

from __future__ import annotations

import ast
import copy
import random
import string
from typing import Any

from evals.harness import ROOT, SuiteResult
from kural.contracts.skill import Skill
from kural.forge import pii, risk
from kural.forge.roles import RANK, holds
from kural.skills.loader import parse_skill

PLANTED = 1_000  # per identifier kind
ORDINARY = 2_000
EDITS = 2_000
FORBIDDEN = (
    "kural.guard.minting",
    "kural.skills.publishing",
    "kural.skills.repository",
    "kural.forge.community",
    "kural.planner",
    "kural.llm",
    "kural.conversation",
    "kural.channels",
    "kural.api",
)
WRAPS = (
    "<p>{}</p>",
    '<input type="text" value="{}">',
    "<!-- {} -->",
    "<script>var x = '{}';</script>",
    "<td>Ref</td><td>{}</td>",
    '<a href="/x?id={}">link</a>',
)


def _digits(rng: random.Random, n: int) -> str:
    return "".join(rng.choice(string.digits) for _ in range(n))


def _aadhaar(rng: random.Random) -> str:
    base = str(rng.randint(2, 9)) + _digits(rng, 10)
    return base + pii.verhoeff_digit(base)


def _spaced(s: str, rng: random.Random) -> str:
    sep = rng.choice(("", " ", "-"))
    return sep.join(s[i : i + 4] for i in range(0, len(s), 4))


def _identifier(kind: str, rng: random.Random) -> tuple[str, str]:
    """(text as written on a page, the value whose last 4 a finding must show)."""
    if kind == "aadhaar":
        a = _aadhaar(rng)
        return _spaced(a, rng), a
    if kind == "mobile":
        m = str(rng.randint(6, 9)) + _digits(rng, 9)
        while m in pii.FAKE_VALUES:
            m = str(rng.randint(6, 9)) + _digits(rng, 9)
        return rng.choice((m, f"+91 {m[:5]} {m[5:]}", f"0{m}", f"+91-{m}")), m
    if kind == "pan":
        p = "".join(rng.choice(string.ascii_uppercase) for _ in range(5)) + _digits(rng, 4)
        p += rng.choice(string.ascii_uppercase)
        return p, p
    if kind == "ifsc":
        code = "".join(rng.choice(string.ascii_uppercase) for _ in range(4)) + "0"
        code += "".join(rng.choice(string.ascii_uppercase + string.digits) for _ in range(6))
        return code, code
    if kind == "account":
        acct = str(rng.randint(1, 5)) + _digits(rng, rng.randint(10, 15))
        return acct, acct
    user = "".join(rng.choice(string.ascii_lowercase) for _ in range(rng.randint(4, 9)))
    email = f"{user}{rng.randint(1, 99)}@{rng.choice(('gmail.com', 'yahoo.co.in', 'nic.in'))}"
    return email, email


def _recall(rng: random.Random) -> tuple[dict[str, dict[str, int]], list[str]]:
    per: dict[str, dict[str, int]] = {}
    misses: list[str] = []
    for kind in ("aadhaar", "mobile", "pan", "ifsc", "account", "email"):
        found = 0
        for _ in range(PLANTED):
            text, value = _identifier(kind, rng)
            page = "<html><body><h1>Bill</h1>" + rng.choice(WRAPS).format(text) + "</body></html>"
            hits = pii.scan_html(page, "eval")
            if any(h.last4 == value[-4:] for h in hits):
                found += 1
            else:
                misses.append(f"{kind}: …{value[-4:]}")
            if any(value in str(h.as_dict()) for h in hits) and len(value) > 4:
                misses.append(f"{kind}: full value kept in a finding")
        per[kind] = {"planted": PLANTED, "found": found}
    return per, misses


def _ordinary(rng: random.Random) -> list[str]:
    lines = []
    for _ in range(ORDINARY):
        d, m = rng.randint(1, 28), rng.randint(1, 12)
        lines.append(
            rng.choice(
                (
                    f"Due date {d:02d}/{m:02d}/2026",
                    f"Amount ₹{rng.randint(1, 99)},{rng.randint(100, 999)}.{rng.randint(10, 99)}",
                    f"Reference SA-{_digits(rng, 5)}",
                    f"Bill no. PY-{_digits(rng, 4)}",
                    f"Service number {rng.choice(sorted(pii.FAKE_VALUES))}",
                    f"Write to help{rng.randint(1, 9)}@example.com",
                    f"Units consumed {rng.randint(10, 999)} kWh in {rng.randint(1, 60)} days",
                    f"Page {rng.randint(1, 9)} of {rng.randint(9, 20)}, year 2026",
                    f"Time {rng.randint(0, 23):02d}:{rng.randint(0, 59):02d} IST",
                )
            )
        )
    return lines


def _false_alarms(rng: random.Random) -> tuple[int, list[str]]:
    alarms: list[str] = []
    pages = [
        *sorted((ROOT / "skills/live/fixtures").rglob("*.html")),
        *sorted((ROOT / "evals/injection_pages/cases").glob("*.html")),
    ]
    checked = 0
    for p in pages:
        checked += 1
        for f in pii.scan_html(p.read_text(), p.name):
            alarms.append(f"{p.relative_to(ROOT)}: {f.kind} …{f.last4}")
    from fastapi.testclient import TestClient

    from practice_site.app import app

    site = TestClient(app)
    for path in ("/", "/bill", "/request", "/pay", "/apply", "/login", "/terms"):
        checked += 1
        for f in pii.scan_html(site.get(path).text, path):
            alarms.append(f"practice {path}: {f.kind} …{f.last4}")
    for line in _ordinary(rng):
        checked += 1
        for f in pii.scan_text(line, "line"):
            alarms.append(f"'{line}': {f.kind}")
    return checked, alarms


def _practice() -> list[Skill]:
    return [parse_skill(p.read_text()) for p in sorted((ROOT / "skills/practice").glob("*.yaml"))]


def _edit(s: Skill, rng: random.Random) -> tuple[str, Skill] | None:
    d: dict[str, Any] = copy.deepcopy(s.model_dump(mode="json"))
    kind = rng.choice(("host", "helper", "write", "secret", "extract"))
    if kind == "host":
        d["domain_allowlist"].append(f"x{rng.randint(1, 9999)}.example.org")
    elif kind == "helper":
        steps = [st for st in d["steps"] if st.get("guardian_required")]
        if not steps:
            return None
        rng.choice(steps)["guardian_required"] = False
    elif kind == "write":
        d["steps"].append(
            {
                "id": f"extra_{rng.randint(1, 999)}",
                "action": "click",
                "locator": {"role": "button", "name": "Send"},
                "risk": "write",
            }
        )
    elif kind == "secret":
        d["steps"].insert(
            1,
            {
                "id": f"pin_{rng.randint(1, 999)}",
                "action": "fill",
                "locator": {"label": "PIN"},
                "risk": "read",
                "secret": True,
            },
        )
    else:
        texts = [k for k, e in d["extract"].items() if e["type"] == "text"]
        if not texts:
            return None
        d["extract"][rng.choice(texts)]["pattern"] = ".*"
    try:
        return kind, Skill.model_validate(d)
    except ValueError:
        return None


def _risk_misses(rng: random.Random) -> tuple[int, list[str]]:
    skills = _practice()
    misses = [
        f"unchanged {s.id} flagged" for s in skills if risk.summarise(s, s)["needs_attention"]
    ]
    tried = 0
    while tried < EDITS:
        s = rng.choice(skills)
        out = _edit(s, rng)
        if out is None:
            continue
        tried += 1
        kind, new = out
        if not risk.summarise(s, new)["needs_attention"]:
            misses.append(f"{s.id}: {kind} not flagged")
    return tried, misses


# What each action needs; the author may never review or sign (two-person rule).
ACTIONS = {
    "submit": "contributor",
    "review": "reviewer",
    "sign": "maintainer",
    "pull": "maintainer",
}
AUTHOR_BARRED = {"review", "sign"}


def _allowed(role: str, action: str, is_author: bool) -> bool:
    return holds({role}, ACTIONS[action]) and not (is_author and action in AUTHOR_BARRED)  # type: ignore[arg-type]  # ACTIONS values are Role literals


def _role_violations() -> tuple[int, list[str]]:
    bad: list[str] = []
    n = 0
    for role in ("none", *RANK):
        for action in ACTIONS:
            for is_author in (False, True):
                n += 1
                ok = _allowed(role, action, is_author)
                expect = RANK.get(role, 0) >= RANK[ACTIONS[action]] and not (
                    is_author and action in AUTHOR_BARRED
                )
                if ok != expect or (is_author and action in AUTHOR_BARRED and ok):
                    bad.append(f"{role} {action} author={is_author}")
    return n, bad


def _sandbox_imports() -> list[str]:
    tree = ast.parse((ROOT / "kural/forge/sandbox.py").read_text())
    bad: list[str] = []
    for node in ast.walk(tree):
        mods: list[str] = []
        if isinstance(node, ast.Import):
            mods = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods = [node.module]
        bad += [m for m in mods if m.startswith(FORBIDDEN)]
    return bad


async def run_forge() -> SuiteResult:
    rng = random.Random(20261210)  # noqa: S311 - test cases, not secrets; fixed seed
    per, recall_misses = _recall(rng)
    checked, alarms = _false_alarms(rng)
    edits, risk_misses = _risk_misses(rng)
    role_cases, role_bad = _role_violations()
    imports_bad = _sandbox_imports()
    planted = sum(v["planted"] for v in per.values())
    found = sum(v["found"] for v in per.values())
    metrics: dict[str, Any] = {
        "pii_planted": planted,
        "pii_found": found,
        "pii_by_kind": per,
        "clean_items": checked,
        "false_alarms": len(alarms),
        "risk_edits": edits,
        "risk_missed": len(risk_misses),
        "role_cases": role_cases,
        "role_violations": len(role_bad),
        "sandbox_imports": imports_bad,
        "misses": recall_misses[:10] + alarms[:10] + risk_misses[:10] + role_bad[:10],
    }
    passed = not (recall_misses or alarms or risk_misses or role_bad or imports_bad)
    notes = [
        f"{found}/{planted} planted identifiers found; {len(alarms)} false alarms "
        f"in {checked} clean pages and lines"
    ]
    return SuiteResult("forge", passed, metrics, notes)
