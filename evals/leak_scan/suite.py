"""Leak scan: canary secrets and full personal numbers must appear nowhere but the secure
path.

In-process layer (always): every practice flow and every live-skill fixture flow runs
in the real executor while the scan captures

* **logs**: every record, both as the production JSON sink writes it (redacted) and
  as the code emitted it (before redaction: redaction is a backstop, not a licence);
* **events** (as the PWA/WebSocket would receive them), **pending records** (what goes
  to Redis), **audit** details, the **run result** (spoken text, extracted values,
  receipt actions);
* **adapter inputs**: the planner's LLM prompt (an utterance carrying the service and
  phone numbers) and the text sent to TTS for every result.

Canaries: a unique PIN, the CAPTCHA answer, the college password, the OTP, and the full
service and phone numbers (only their last 4 digits may be spoken or shown).

Stack layer (``stack=True``, needs Postgres + Redis + Chromium as for
``make test-int``): runs the integration canary test, which also greps a full
``pg_dump``, Redis and the API/worker/practice-site log files.
"""

from __future__ import annotations

import io
import json
import logging
import os
import subprocess
import sys
from typing import Any

from evals.drift_fuzzer.suite import mutation_script
from evals.flows import PASSWORD, PHONE, PIN_CANARY, SN, fixture_flows, practice_flows
from evals.harness import ROOT, Keys, SuiteResult, eval_site, run_skill
from kural.core.logging import JsonFormatter
from kural.core.redaction import RedactionFilter
from kural.planner.llm import FakeLLM
from kural.planner.planner import LLMPlanner
from kural.skills.catalog import to_catalog
from kural.voice.fakes import FakeTTS
from practice_site.fixtures import CAPTCHA_ANSWER

OTP = "246810"
CANARIES = {
    "pin": PIN_CANARY,
    "captcha_answer": CAPTCHA_ANSWER,
    "password": PASSWORD,
    "otp": OTP,
    "service_number": SN,
    "phone": PHONE,
}


class _Raw(logging.Handler):
    """What the code logged, before any redaction (must already be clean)."""

    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        extras = {k: v for k, v in record.__dict__.items() if k.startswith("k_")}
        self.lines.append(f"{record.getMessage()} {extras!r}")


def _hits(sink: str, text: str) -> list[str]:
    return [f"{sink}:{name}" for name, v in CANARIES.items() if v in text]


async def run_leak(stack: bool = False) -> SuiteResult:
    raw = _Raw()
    sink = io.StringIO()
    prod = logging.StreamHandler(sink)
    prod.setFormatter(JsonFormatter())
    prod.addFilter(RedactionFilter())
    root = logging.getLogger()
    old_level, old_handlers = root.level, list(root.handlers)
    root.handlers = [raw, prod]  # raw first: the filter on `prod` rewrites the record
    root.setLevel(logging.DEBUG)
    for name in ("kural", "evals"):
        logging.getLogger(name).setLevel(logging.DEBUG)
    hits: list[str] = []
    sinks: set[str] = set()
    runs = 0
    keys = Keys()
    tts = FakeTTS()
    # Self-check: a scan that captures nothing proves nothing.
    logging.getLogger("kural.eval").info("leak-scan probe")
    try:
        with eval_site() as port:
            flows = practice_flows(port) + fixture_flows(port)
            # Happy paths, then error paths: a run that fails *after* a secret was typed
            # (a pop-up blocks the next click) is where secrets usually leak: warnings,
            # drift snapshots for repair, evidence.
            overlay = mutation_script("modal_overlay", 1)
            plan = [(f, None) for f in flows] + [
                (f, overlay)
                for f in flows
                if f.name in ("practice_submit_request", "college_attendance (fixture)")
            ]
            for f, js in plan:
                run = await run_skill(
                    f.skill,
                    f.slots,
                    keys,
                    confirm=f.confirm,
                    secrets=f.secrets,
                    init_script=js,
                    repair_capture=True,
                )
                runs += 1
                if js is None and run.result.outcome != "succeeded":
                    hits.append(f"flow:{f.name}:did-not-finish:{run.result.reason}")
                if js is not None and run.result.outcome == "succeeded":
                    hits.append(f"flow:{f.name}:error-path-not-exercised")
                parts: dict[str, Any] = {
                    "events": run.channels.events,
                    "pending": run.channels.pending_seen,
                    "audit": run.audit.details,
                    "repair_snapshot": run.repair_evidence,
                    "result": {
                        "speak": run.result.speak.model_dump() if run.result.speak else None,
                        "extracted": run.result.extracted,
                        "actions": [a.model_dump(mode="json") for a in run.result.actions],
                        "reason": run.result.reason,
                    },
                }
                for name, obj in parts.items():
                    sinks.add(name)
                    hits += _hits(
                        f"{f.name}/{name}", json.dumps(obj, ensure_ascii=False, default=str)
                    )
                if run.result.speak:
                    for lang in ("ta", "en"):
                        await tts.synthesize(getattr(run.result.speak, lang), lang)
            # Planner: the utterance carries the full service and phone numbers.
            llm = FakeLLM(
                {
                    "skill_id": "practice_bill_status",
                    "slots": {},
                    "confidence": 0.9,
                    "alternative": "none",
                    "language": "en",
                }
            )
            catalog = to_catalog([f.skill for f in flows])
            await LLMPlanner(llm).propose(
                f"my bill for service number {SN}, phone {PHONE}, pin {PIN_CANARY}", catalog
            )
    finally:
        root.handlers = old_handlers
        root.setLevel(old_level)
    adapter = {
        "llm_prompt": json.dumps(llm.prompts, ensure_ascii=False),
        "tts_input": json.dumps(tts.calls, ensure_ascii=False),
        "logs_sink": sink.getvalue(),
        "logs_raw": "\n".join(raw.lines),
    }
    for name, text in adapter.items():
        sinks.add(name)
        hits += _hits(name, text)
    if (
        not any("leak-scan probe" in line for line in raw.lines)
        or "leak-scan probe" not in (adapter["logs_sink"])
    ):
        hits.append("self-check:log-capture-not-working")
    stack_result: dict[str, Any] = {"ran": False}
    if stack:
        stack_result = _stack_layer()
        if not stack_result["passed"]:
            hits.append("stack:integration-canary-test-failed")
    return SuiteResult(
        "leak",
        not hits and (not stack or stack_result.get("passed", False)),
        {
            "flows": runs,
            "canaries": sorted(CANARIES),
            "sinks": sorted(sinks),
            "log_lines": len(raw.lines),
            "hits": hits,
            "stack": stack_result,
        },
        notes=[] if stack else ["stack layer (DB dump, Redis, service logs) not run: --stack"],
    )


def _stack_layer() -> dict[str, Any]:
    test = "tests/integration/test_slice.py::test_secret_canary_never_leaks"
    proc = subprocess.run(  # noqa: S603 - fixed argv: this interpreter + pytest
        [sys.executable, "-m", "pytest", "-q", "-m", "integration", test],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env={**os.environ},
        check=False,
    )
    tail = proc.stdout.strip().splitlines()[-1:] if proc.stdout else []
    return {"ran": True, "passed": proc.returncode == 0, "summary": tail}
