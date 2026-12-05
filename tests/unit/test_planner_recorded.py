"""Recorded-response suite: every case in tests/fixtures/planner/cases.yaml is replayed
through the real LLMPlanner (validation, placeholders, prompt) with the recorded tool
arguments. Also checks no prompt ever contains a 4+ digit run from the utterance."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from kural.contracts.skill import Skill
from kural.core.errors import PlannerValidationError
from kural.planner.llm import FakeLLM
from kural.planner.planner import LLMPlanner
from kural.skills.catalog import to_catalog

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "tests/fixtures/planner"
CASES = yaml.safe_load((FIX / "cases.yaml").read_text())["cases"]
# Responses re-recorded from a live provider (scripts/record_planner.py), if any:
# replayed against the same expectations as the synthetic ones.
RECORDED = [
    (f"{p.stem}:{c['id']}", {**c, "response": r["responses"][c["id"]]})
    for p in sorted((FIX / "recorded").glob("*.yaml"))
    for r in [yaml.safe_load(p.read_text())]
    for c in CASES
    if c["id"] in r["responses"]
]
ALL = [(c["id"], c) for c in CASES] + RECORDED


@pytest.fixture(scope="module")
def catalog() -> Any:
    return to_catalog(
        Skill.model_validate(yaml.safe_load(p.read_text()))
        for p in sorted((ROOT / "skills/practice").glob("*.yaml"))
    )


def test_case_ids_unique() -> None:
    ids = [c["id"] for c in CASES]
    assert len(ids) == len(set(ids)) and len(ids) >= 20


@pytest.mark.parametrize("case", [c for _, c in ALL], ids=[i for i, _ in ALL])
async def test_recorded_case(catalog: Any, case: dict[str, Any]) -> None:
    llm = FakeLLM(case["response"])
    planner = LLMPlanner(llm)
    exp = case["expect"]
    if exp.get("error"):
        with pytest.raises(PlannerValidationError):
            await planner.propose(case["utterance"], catalog)
    else:
        p = await planner.propose(case["utterance"], catalog)
        if exp["skill_id"] is None:
            assert p is None
        else:
            assert p is not None and p.skill_id == exp["skill_id"]
            if "slots" in exp:
                assert p.slots == exp["slots"]
            if "missing" in exp:
                assert p.missing_slots == exp["missing"]
            if "alternative" in exp:
                assert p.alternative == exp["alternative"]
            if "language" in exp:
                assert p.language == exp["language"]
            if "confidence_below" in exp:
                assert p.confidence < exp["confidence_below"]
    # PII never reaches the model.
    for run in re.findall(r"\d(?:[ \-]?\d){3,}", case["utterance"]):
        assert all(run not in user for _, user in llm.prompts)
