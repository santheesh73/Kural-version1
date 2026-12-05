from __future__ import annotations

import json

import pytest
import yaml

from kural.contracts.skill import Skill
from kural.core.errors import PlannerValidationError
from kural.planner.llm import FakeLLM
from kural.planner.planner import FakePlanner, LLMPlanner
from kural.planner.validation import validate_proposal
from kural.skills.catalog import to_catalog


@pytest.fixture
def catalog(bill_yaml, submit_yaml):
    return to_catalog(Skill.model_validate(yaml.safe_load(y)) for y in (bill_yaml, submit_yaml))


@pytest.mark.parametrize(
    "utt,skill",
    [
        ("என் கரண்ட் பில் எவ்வளவு?", "practice_bill_status"),
        ("How much is my electricity bill?", "practice_bill_status"),
        ("மின் கட்டணம் சொல்லுங்கள்", "practice_bill_status"),
        ("submit a meter check request", "practice_submit_request"),
        ("மீட்டர் புகார் கொடு", "practice_submit_request"),
    ],
)
def test_fake_planner_maps(catalog, utt, skill) -> None:
    assert FakePlanner().propose(utt, catalog).skill_id == skill


def test_missing_slot_asks(catalog) -> None:
    p = FakePlanner().propose("I want to submit a request", catalog)
    assert p.missing_slots == ["request_type"] and p.clarifying_question is not None


def test_profile_slots_never_exposed_to_planner(catalog) -> None:
    assert "service_number" not in catalog["practice_bill_status"].user_slots


def test_unknown_skill_rejected(catalog) -> None:
    with pytest.raises(PlannerValidationError, match="unknown skill"):
        validate_proposal({"skill_id": "pay_now", "confidence": 1}, catalog)


def test_unknown_slot_rejected_not_fixed(catalog) -> None:
    with pytest.raises(PlannerValidationError, match="unknown slot"):
        validate_proposal(
            {"skill_id": "practice_bill_status", "slots": {"service_number": "1"}, "confidence": 1},
            catalog,
        )


def test_bad_choice_rejected(catalog) -> None:
    with pytest.raises(PlannerValidationError):
        validate_proposal(
            {
                "skill_id": "practice_submit_request",
                "slots": {"request_type": "delete_account"},
                "confidence": 1,
            },
            catalog,
        )


def test_extra_fields_rejected(catalog) -> None:
    with pytest.raises(PlannerValidationError):
        validate_proposal(
            {"skill_id": "practice_bill_status", "confidence": 1, "action": "click submit"}, catalog
        )


def test_llm_planner_validates_and_sees_only_catalog(catalog) -> None:
    llm = FakeLLM(
        json.dumps(
            {
                "skill_id": "practice_bill_status",
                "slots": {},
                "missing_slots": [],
                "clarifying_question": None,
                "confidence": 0.8,
            }
        )
    )
    p = LLMPlanner(llm).propose("my bill", catalog)
    assert p.skill_id == "practice_bill_status"
    assert "123456789012" not in str(llm.prompts)


def test_llm_garbage_rejected(catalog) -> None:
    with pytest.raises(PlannerValidationError):
        LLMPlanner(FakeLLM("sure! I'll submit the form")).propose("x", catalog)
