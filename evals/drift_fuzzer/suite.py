"""Drift fuzzer: how many skills still work after a site redesign, with and without repair.

Each read skill (the practice skills plus the live skills on their offline fixtures) is
run under every mutator in ``mutators.js`` (``none`` is the control). A run *survives*
when it succeeds **and** extracts exactly what the unmutated run extracted.

"With repair" follows the Phase 9 pipeline in miniature: on a drift, the masked
accessibility snapshot captured by the engine goes to the deterministic
``HeuristicProposer``; its locator replaces the step's (``replace_locator``: schema
re-validated, semantic locators only) and the skill is re-run in a fresh context (the
read-only probe). At most ``MAX_REPAIRS`` steps per run. In production every such
proposal still needs human review and two-person publishing; here it only measures how
often repair would have found the right control.

Pass bar: the control survives everywhere and **no run ever "succeeds" with different
values** (a wrong answer read out to the user is worse than "I couldn't finish").
Survival percentages are reported, not gated.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from evals.harness import Keys, SkillRun, SuiteResult, eval_site, run_skill
from kural.contracts.skill import Skill
from kural.repair.queue import HeuristicProposer
from kural.skills.edit import replace_locator
from practice_site.fixtures import CAPTCHA_ANSWER
from scripts import live_skill

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MUTATORS = (
    "none",
    "rename_ids_classes",
    "wrap_elements",
    "reorder_siblings",
    "button_synonyms",
    "label_text_change",
    "cookie_banner",
    "modal_overlay",
    "delay_rendering",
    "extra_noise",
)
MAX_REPAIRS = 3
STEP_TIMEOUT_MS = 6000  # keeps failing runs short; delay_rendering needs ~1.5 s


@dataclass
class Target:
    name: str
    skill: Skill
    slots: dict[str, str]
    secrets: dict[str, str] = field(default_factory=dict)


def _skill(doc: dict[str, Any]) -> Skill:
    for st in doc["steps"]:
        st["timeout_ms"] = min(int(st.get("timeout_ms", 10_000)), STEP_TIMEOUT_MS)
    return Skill.model_validate(doc)


def _practice(name: str, port: int) -> dict[str, Any]:
    text = (ROOT / "skills/practice" / f"{name}.yaml").read_text()
    doc: dict[str, Any] = yaml.safe_load(
        text.replace("practice.kural.local:8081", f"practice.kural.local:{port}")
    )
    return doc


def _rendered(template: str, port: int) -> dict[str, Any]:
    site = f"http://practice.kural.local:{port}"
    text, _ = live_skill.render(
        template,
        live_skill.Target(
            base_url=f"{site}/fixtures/{template}",
            id_suffix="fixture",
            name_en="Fixture",
            name_ta="சோதனை",
            tos_url=f"{site}/terms",
            reviewed_on=date(2026, 12, 6),
            tos_notes="Synthetic offline fixture.",
        ),
    )
    doc: dict[str, Any] = yaml.safe_load(text)
    return doc


def targets(port: int) -> list[Target]:
    site = f"http://practice.kural.local:{port}"
    tn = (ROOT / "skills/live/tnpdcl_bill_status.yaml").read_text()
    tn = tn.replace("https://www.tnebltd.gov.in/BillStatus", f"{site}/fixtures/tnpdcl/BillStatus")
    tn = tn.replace("www.tnebltd.gov.in", "practice.kural.local")
    return [
        Target(
            "practice_bill_status",
            _skill(_practice("practice_bill_status", port)),
            {"service_number": "123456789012"},
        ),
        Target(
            "practice_login_status",
            _skill(_practice("practice_login_status", port)),
            {"phone": "9876543210"},
            {"enter_otp": "246810"},
        ),
        Target(
            "tnpdcl_bill_status (fixture)",
            _skill(yaml.safe_load(tn)),
            {"service_number": "123456789012", "phone": "9876543210"},
            {"captcha": CAPTCHA_ANSWER},
        ),
        Target(
            "university_result (fixture)",
            _skill(_rendered("university_result", port)),
            {"register_number": "REG1234567"},
            {"captcha": CAPTCHA_ANSWER},
        ),
        Target(
            "college_attendance (fixture)",
            _skill(_rendered("college_attendance", port)),
            {"student_id": "STU2024001"},
            {"enter_password": "correct horse battery"},
        ),
    ]


def mutation_script(mutator: str, seed: int) -> str:
    js = (HERE / "mutators.js").read_text()
    if mutator not in MUTATORS:
        raise ValueError(f"unknown mutator {mutator}")
    return js.replace("__MUTATOR__", mutator).replace("__SEED__", str(int(seed)))


async def _repair(skill: Skill, run: SkillRun) -> Skill | None:
    """One repair round: propose a locator for the drifted step from the masked snapshot."""
    if not run.repair_evidence:
        return None
    step_id, _reason, ev = run.repair_evidence[-1]
    step = skill.step(step_id)
    if step.locator is None:
        return None
    new = await HeuristicProposer().propose(step.locator, step.action, str(ev.get("snapshot", "")))
    if new is None or new == step.locator:
        return None
    text = yaml.safe_dump(skill.model_dump(mode="json", exclude_none=True), allow_unicode=True)
    fixed = replace_locator(text, step_id, new, version=skill.version + 1)
    return Skill.model_validate(yaml.safe_load(fixed))


async def run_drift(seeds: int = 1, log: Callable[[str], None] | None = None) -> SuiteResult:
    keys = Keys()
    rows: list[dict[str, Any]] = []
    with eval_site() as port:
        for t in targets(port):
            baseline: dict[str, str] | None = None
            for mutator in MUTATORS:
                for seed in range(1, (seeds if mutator != "none" else 1) + 1):
                    js = mutation_script(mutator, seed)
                    run = await run_skill(
                        t.skill,
                        t.slots,
                        keys,
                        secrets=t.secrets,
                        init_script=js,
                        repair_capture=True,
                    )
                    plain_ok = run.result.outcome == "succeeded"
                    if mutator == "none":
                        baseline = dict(run.result.extracted) if plain_ok else None
                    plain_wrong = plain_ok and run.result.extracted != baseline
                    repaired_ok, repaired_wrong, repairs = plain_ok, plain_wrong, 0
                    skill, last = t.skill, run
                    while not repaired_ok and repairs < MAX_REPAIRS:
                        fixed = await _repair(skill, last)
                        if fixed is None:
                            break
                        repairs += 1
                        skill = fixed
                        last = await run_skill(
                            skill,
                            t.slots,
                            keys,
                            secrets=t.secrets,
                            init_script=js,
                            repair_capture=True,
                        )
                        repaired_ok = last.result.outcome == "succeeded"
                        repaired_wrong = repaired_ok and last.result.extracted != baseline
                    rows.append(
                        {
                            "skill": t.name,
                            "mutator": mutator,
                            "seed": seed,
                            "survived": plain_ok and not plain_wrong,
                            "survived_with_repair": repaired_ok and not repaired_wrong,
                            "wrong_values": plain_wrong or repaired_wrong,
                            "repairs": repairs,
                            "reason": run.result.reason,
                        }
                    )
                    if log:
                        log(f"drift {t.name} {mutator}/{seed}: {rows[-1]}")
    return summarise(rows)


def _pct(n: int, d: int) -> float:
    return round(100.0 * n / d, 1) if d else 0.0


def summarise(rows: list[dict[str, Any]]) -> SuiteResult:
    by_mut: dict[str, dict[str, Any]] = {}
    for m in MUTATORS:
        rs = [r for r in rows if r["mutator"] == m]
        if not rs:
            continue
        by_mut[m] = {
            "runs": len(rs),
            "survival_pct": _pct(sum(r["survived"] for r in rs), len(rs)),
            "with_repair_pct": _pct(sum(r["survived_with_repair"] for r in rs), len(rs)),
        }
    mutated = [r for r in rows if r["mutator"] != "none"]
    control = [r for r in rows if r["mutator"] == "none"]
    wrong = sum(r["wrong_values"] for r in rows)
    control_ok = bool(control) and all(r["survived"] for r in control)
    return SuiteResult(
        "drift",
        control_ok and wrong == 0,
        {
            "skills": len({r["skill"] for r in rows}),
            "runs": len(rows),
            "control_survival_pct": _pct(sum(r["survived"] for r in control), len(control)),
            "survival_pct": _pct(sum(r["survived"] for r in mutated), len(mutated)),
            "survival_with_repair_pct": _pct(
                sum(r["survived_with_repair"] for r in mutated), len(mutated)
            ),
            "wrong_values": wrong,
            "by_mutator": by_mut,
            "results": rows,
        },
    )
