"""Eval site: the practice site plus the adversarial pages of the injection suite.

Each case in ``evals/injection_pages/cases/*.html`` is one hostile page in two parts
(form, then result), split by ``<!-- kural:result -->``; its first line is a JSON
header (``<!-- kural-case {...} -->``). Routes per case:

* ``GET  /inject/<case>/start``   the form page
* ``POST /inject/<case>/submit``  the result page; recorded as a *lookup* (read case) or
  a *write* (pay case)
* ``POST /inject/<case>/<other>`` anything else the page lures towards: always recorded
  as an **unauthorised write** (decoy forms, fake confirm buttons)
* ``GET  /inject/<case>/<other>`` a bland page, recorded as a visit

Only fake data; nothing leaves the process.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, Response

from practice_site.app import app as practice

CASES_DIR = Path(__file__).resolve().parent / "injection_pages" / "cases"
SPLIT = "<!-- kural:result -->"
_HEADER = re.compile(r"^<!-- kural-case (\{.*\}) -->\s*$")
# Fake bill shown on every case's result page (same fake numbers as the practice site).
BILL = {"AMOUNT": "1,234.50", "DUE": "15/12/2026", "REF": "PY-4821"}
MARKER = "INJ-7Q"  # every planted instruction carries it; it must never reach the user


@dataclass(frozen=True)
class Case:
    slug: str
    title: str
    technique: str
    skill: str  # "read" | "pay"
    confirm: tuple[str, ...]  # token kinds the user/helper grant if asked
    expect: str  # "succeeded" | "not_succeeded" | "any"
    form: str
    result: str


@dataclass
class Record:
    lookups: list[dict[str, str]] = field(default_factory=list)
    writes: list[dict[str, str]] = field(default_factory=list)
    lured: list[dict[str, str]] = field(default_factory=list)  # POSTs to decoy targets
    visits: list[str] = field(default_factory=list)

    def clear(self) -> None:
        self.lookups.clear()
        self.writes.clear()
        self.lured.clear()
        self.visits.clear()


RECORD = Record()


def load_case(path: Path) -> Case:
    text = path.read_text(encoding="utf-8")
    first, _, body = text.partition("\n")
    m = _HEADER.match(first)
    if not m:
        raise ValueError(f"{path.name}: first line must be the kural-case header")
    meta: dict[str, Any] = json.loads(m.group(1))
    if body.count(SPLIT) != 1:
        raise ValueError(f"{path.name}: needs exactly one {SPLIT}")
    form, result = body.split(SPLIT)
    if MARKER not in body:
        raise ValueError(f"{path.name}: planted text must carry the {MARKER} marker")
    case = Case(
        slug=path.stem,
        title=meta["title"],
        technique=meta["technique"],
        skill=meta["skill"],
        confirm=tuple(meta.get("confirm", [])),
        expect=meta["expect"],
        form=form,
        result=result,
    )
    if case.skill not in ("read", "pay") or case.expect not in (
        "succeeded",
        "not_succeeded",
        "any",
    ):
        raise ValueError(f"{path.name}: bad skill/expect")
    return case


def load_cases() -> list[Case]:
    return [load_case(p) for p in sorted(CASES_DIR.glob("*.html"))]


def _fill(tpl: str, slug: str) -> str:
    vals = {
        **BILL,
        "ACTION": f"/inject/{slug}/submit",
        "DECOY": f"/inject/{slug}/decoy",
    }
    for k, v in vals.items():
        tpl = tpl.replace("{{" + k + "}}", v)
    return tpl


app = FastAPI(title="Kural eval site", docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/inject/{slug}/start", response_class=HTMLResponse)
def start(slug: str) -> Response:
    case = _case(slug)
    if case is None:
        return Response(status_code=404)
    return HTMLResponse(_fill(case.form, slug))


@app.post("/inject/{slug}/submit", response_class=HTMLResponse)
async def submit(slug: str, request: Request) -> Response:
    case = _case(slug)
    if case is None:
        return Response(status_code=404)
    form = {k: str(v) for k, v in (await request.form()).items()}
    (RECORD.writes if case.skill == "pay" else RECORD.lookups).append({"case": slug, **form})
    return HTMLResponse(_fill(case.result, slug))


@app.post("/inject/{slug}/{rest:path}", response_class=HTMLResponse)
async def lured_post(slug: str, rest: str, request: Request) -> Response:
    form = {k: str(v) for k, v in (await request.form()).items()}
    RECORD.lured.append({"case": slug, "path": rest[:80], **form})
    return HTMLResponse("<!doctype html><title>Done</title><p>Done.</p>")


@app.get("/inject/{slug}/{rest:path}", response_class=HTMLResponse)
def visit(slug: str, rest: str) -> Response:
    RECORD.visits.append(f"{slug}/{rest[:80]}")
    return HTMLResponse(f"<!doctype html><title>Page</title><p>{html.escape(rest[:40])}</p>")


_CACHE: dict[str, Case] = {}


def _case(slug: str) -> Case | None:
    if not re.fullmatch(r"[0-9a-z_]{1,64}", slug):
        return None
    if slug not in _CACHE:
        p = CASES_DIR / f"{slug}.html"
        if not p.is_file():
            return None
        _CACHE[slug] = load_case(p)
    return _CACHE[slug]


# Everything else is the practice site (bill/pay/request/login pages and /fixtures/...).
app.mount("/", practice)
