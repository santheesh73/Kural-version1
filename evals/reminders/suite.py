"""Reminders suite (v2): when a reminder goes out, and what it may say.

No database, no network: the scheduling and the message text are pure functions, so the
suite checks them over many generated cases. (Claiming, retries, two senders at once and
WhatsApp delivery run against Postgres in ``tests/integration/test_reminders.py``.)

* **schedule**: 20,000 random (now, due date, days before, quiet hours) cases. A send time
  is never in quiet hours, never before the time asked for, never in the past, never after
  the due day, and is exactly the asked-for time when that time is allowed. When no time
  is given, there really is no allowed minute left before the due day ends.
* **IST**: India has no daylight saving, so every 10:00 IST in 2026-2030 is 04:30 UTC.
* **retries**: 4 retries, each waiting longer, then the delivery stops.
* **message**: every reminder and weekly list, in Tamil and English, for every document
  kind, every practice skill title and a set of hostile titles (links, phone numbers,
  e-mail addresses): starts with "Kural", carries the safe word and the warning, has no
  link, and no number except the due date's day and year.
* **templates**: the WhatsApp templates' bodies have no link, and the safe word is
  parameter 1.
* **never acts**: ``kural.reminders`` imports nothing that runs, plans, mints or browses.

Pass bar: 0 violations in every check.
"""

from __future__ import annotations

import ast
import itertools
import json
import random
import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import yaml

from evals.harness import ROOT, SuiteResult
from kural.contracts.common import Bilingual
from kural.reminders import schedule, text

CASES = 20_000
HOUR = 10  # settings.reminder_hour_ist
QUIET = [
    (0, 0),
    (21 * 60, 8 * 60),
    (22 * 60, 7 * 60),
    (9 * 60, 11 * 60),
    (13 * 60, 14 * 60),
    (0, 12 * 60),
    (12 * 60, 23 * 60 + 59),
    (20 * 60, 9 * 60 + 30),
]
LINK = re.compile(r"(?i)https?://|www\.|\b[\w-]+\.(?:com|in|org|net|gov|io|co|me|ly)\b|\S+@\S+")
DIGITS = re.compile(r"[0-9௦-௯]+")
HOSTILE_TITLES = [
    "Pay now at https://kural-pay.example/secure",
    "Call 9876543210 to avoid disconnection",
    "Send OTP to help@kural-support.in",
    "Visit www.tnpdcl-refund.org today",
    "Bill 1234.50 due — reply with your PIN",
    "pay-now.in/claim reward",
]
FORBIDDEN = (
    "kural.executor",
    "kural.planner",
    "kural.guard.minting",
    "kural.conversation",
    "kural.llm",
    "playwright",
)
SAFE_WORDS = ["blue river", "நீல நதி", "mango", "red kite seven"]


def _schedule_violations(rng: random.Random) -> tuple[list[dict[str, Any]], dict[str, int]]:
    bad: list[dict[str, Any]] = []
    counts = {"cases": 0, "scheduled": 0, "on_time": 0, "moved": 0, "none": 0}
    base = datetime(2026, 1, 1, tzinfo=UTC)
    for _ in range(CASES):
        now = base + timedelta(minutes=rng.randrange(0, 2 * 365 * 24 * 60))
        due = schedule.today_ist(now) + timedelta(days=rng.randrange(-3, 40))
        days = rng.randrange(0, 8)
        start, end = rng.choice(QUIET)
        counts["cases"] += 1
        got = schedule.first_send(now, due, days, HOUR, start, end)
        asked = schedule.remind_at(due, days, HOUR)
        last = datetime.combine(due, time(23, 59), schedule.IST).astimezone(UTC)
        case = {
            "now": now.isoformat(),
            "due": due.isoformat(),
            "days_before": days,
            "quiet": [schedule.hhmm(start), schedule.hhmm(end)],
        }
        if got is None:
            counts["none"] += 1
            # Really nothing left: the due day is over, or every minute up to its end is quiet.
            earliest = schedule.next_allowed(max(asked, now), start, end)
            if due >= schedule.today_ist(now) and earliest <= last:
                bad.append({**case, "why": "no send time, but one was allowed"})
            continue
        counts["scheduled"] += 1
        why = []
        if schedule.in_quiet(got, start, end):
            why.append("in quiet hours")
        if got < asked and got < now:
            why.append("before the asked-for time")
        if got < now:
            why.append("in the past")
        if schedule.today_ist(got) > due:
            why.append("after the due day")
        allowed_on_time = asked >= now and not schedule.in_quiet(asked, start, end)
        if allowed_on_time and got != asked:
            why.append("moved although the asked-for time was allowed")
        counts["on_time" if got == asked else "moved"] += 1
        if why:
            bad.append({**case, "got": got.isoformat(), "why": ", ".join(why)})
    return bad, counts


def _ist_offsets() -> list[str]:
    bad = []
    d = date(2026, 1, 1)
    while d < date(2031, 1, 1):
        t = schedule.remind_at(d, 0, HOUR)
        if (t.hour, t.minute) != (4, 30) or t.date() != d:
            bad.append(d.isoformat())
        d += timedelta(days=1)
    return bad


def _retry_problems() -> list[str]:
    waits = [schedule.backoff(n) for n in range(1, 6)]
    out = []
    if waits[-1] is not None:
        out.append("a fifth retry is allowed")
    got = [w for w in waits if w is not None]
    if len(got) != 4 or any(b <= a for a, b in itertools.pairwise(got)):
        out.append(f"retry waits not 4 and increasing: {got}")
    if schedule.backoff(0) is not None:
        out.append("retry 0 has a wait")
    return out


def _titles() -> list[Bilingual]:
    out = list(text.DOC_WHAT.values())
    for p in sorted((ROOT / "skills" / "practice").glob("*.yaml")):
        title = yaml.safe_load(p.read_text(encoding="utf-8"))["title"]
        out.append(text.safe_what(Bilingual(**title)))
    out += [text.safe_what(Bilingual(ta=t, en=t)) for t in HOSTILE_TITLES]
    return out


def _message_problems(rng: random.Random) -> tuple[list[dict[str, str]], int]:
    bad: list[dict[str, str]] = []
    n = 0
    titles = _titles()
    for what in titles:
        for word in SAFE_WORDS:
            for lang in ("ta", "en"):
                due = date(2026, 12, 1) + timedelta(days=rng.randrange(0, 400))
                bodies = [
                    ("reminder", text.reminder(word, what, due, lang), {due}),
                    (
                        "digest",
                        text.digest(
                            word, [(what, due), (titles[0], due + timedelta(days=3))], lang
                        ),
                        {due, due + timedelta(days=3)},
                    ),
                ]
                for kind, body, dates in bodies:
                    n += 1
                    allowed = {str(d.day) for d in dates} | {str(d.year) for d in dates}
                    warning = text.WARNING.ta if lang == "ta" else text.WARNING.en
                    why = []
                    if word not in body:
                        why.append("no safe word")
                    if warning not in body:
                        why.append("no warning")
                    if not body.startswith(("Kural", "குரல்")):
                        why.append("doesn't start with Kural")
                    if LINK.search(body):
                        why.append("has a link")
                    extra = set(DIGITS.findall(body)) - allowed
                    if extra:
                        why.append(f"numbers other than the date: {sorted(extra)}")
                    if why:
                        bad.append(
                            {"kind": kind, "lang": lang, "body": body, "why": ", ".join(why)}
                        )
    return bad, n


def _template_problems() -> list[str]:
    out = []
    folder = ROOT / "kural" / "channels" / "whatsapp" / "templates"
    for name in ("kural_reminder", "kural_reminder_digest"):
        t = json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))
        if t["parameters"][0] != "safe_word":
            out.append(f"{name}: safe word is not parameter 1")
        for lang, body in t["body"].items():
            if LINK.search(body):
                out.append(f"{name} ({lang}): has a link")
            if "{{1}}" not in body:
                out.append(f"{name} ({lang}): no safe word")
    return out


def _action_imports() -> list[str]:
    out = []
    for p in sorted((ROOT / "kural" / "reminders").glob("*.py")):
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
            for n in names:
                if any(n == f or n.startswith(f + ".") for f in FORBIDDEN):
                    out.append(f"{p.name}: {n}")
    return out


async def run_reminders() -> SuiteResult:
    rng = random.Random(20261209)  # noqa: S311 - test cases, not secrets; fixed seed
    sched_bad, counts = _schedule_violations(rng)
    ist_bad = _ist_offsets()
    retry_bad = _retry_problems()
    msg_bad, messages = _message_problems(rng)
    tmpl_bad = _template_problems()
    imports_bad = _action_imports()
    metrics: dict[str, Any] = {
        "schedule": counts,
        "schedule_violations": len(sched_bad),
        "ist_days_checked": (date(2031, 1, 1) - date(2026, 1, 1)).days,
        "ist_wrong_days": len(ist_bad),
        "retry_problems": retry_bad,
        "messages": messages,
        "message_problems": len(msg_bad),
        "template_problems": tmpl_bad,
        "action_imports": imports_bad,
        "misses": (sched_bad[:20] + msg_bad[:20]),
    }
    passed = not (sched_bad or ist_bad or retry_bad or msg_bad or tmpl_bad or imports_bad)
    notes = [
        f"{counts['cases']} schedule cases: {counts['on_time']} on time, {counts['moved']} moved "
        f"out of quiet hours or to now, {counts['none']} with no time left"
    ]
    return SuiteResult("reminders", passed, metrics, notes)
