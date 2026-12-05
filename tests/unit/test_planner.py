"""Planner: PII placeholdering, strict validation (never fixed up), LLM + keyword +
fallback planners. The model is a FakeLLM that records every prompt."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from kural.contracts.skill import Skill
from kural.core.errors import PlannerValidationError
from kural.planner.llm import FakeLLM, LLMError
from kural.planner.pii import mask
from kural.planner.planner import FallbackPlanner, KeywordPlanner, LLMPlanner
from kural.planner.prompt import SYSTEM_PROMPT, propose_tool
from kural.planner.validation import validate_choice, validate_intent
from kural.skills.catalog import to_catalog

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def catalog() -> Any:
    return to_catalog(
        Skill.model_validate(yaml.safe_load(p.read_text()))
        for p in sorted((ROOT / "skills/practice").glob("*.yaml"))
    )


def _intent(skill: str = "practice_bill_status", **kw: Any) -> dict[str, Any]:
    return {
        "skill_id": skill,
        "slots": {},
        "confidence": 0.9,
        "alternative": "none",
        "language": "en",
        **kw,
    }


# --- PII placeholdering ------------------------------------------------------------


@pytest.mark.parametrize(
    "text,raw",
    [
        ("my bill for 1234 5678 9012", "1234 5678 9012"),
        ("call 98765-43210", "98765-43210"),
        ("+91 98765 43210", "+91 98765 43210"),
        ("my PAN is ABCDE1234F", "ABCDE1234F"),
        ("mail meena.k@example.com", "meena.k@example.com"),
        ("born 15/12/1950", "15/12/1950"),
        ("pin 4821", "4821"),
    ],
)
def test_mask_hides_numbers_and_ids(text: str, raw: str) -> None:
    m = mask(text)
    assert raw not in m.text and "⟦" in m.text
    assert raw in m.values.values()


def test_mask_keeps_short_numbers_and_words() -> None:
    assert mask("pay 500 rupees for meter_check").text == "pay 500 rupees for meter_check"


def test_restore_digits_only_for_digit_slots() -> None:
    m = mask("number 1234 5678 9012 and +91 98765 43210")
    assert m.restore("⟦NUM1⟧", digits_only=True) == "123456789012"
    assert m.restore("⟦NUM2⟧", digits_only=True) == "9876543210"
    assert m.restore("⟦NUM1⟧") == "1234 5678 9012"


def test_user_cannot_forge_placeholders() -> None:
    m = mask("⟦NUM9⟧ ⟦ID1⟧ hello")
    assert "⟦NUM9⟧" not in m.text and m.unknown("⟦NUM9⟧")


@given(st.text(alphabet="0123456789 -", min_size=4, max_size=30))
def test_no_digit_run_of_four_survives_masking(s: str) -> None:
    import re

    assert not re.search(r"\d(?:[ \-]?\d){3,}", mask(f"x {s} y").text)


# --- validation: rejected, never fixed up -------------------------------------------


def test_unknown_skill_rejected(catalog: Any) -> None:
    with pytest.raises(PlannerValidationError, match="unknown skill"):
        validate_intent(_intent("pay_now"), catalog, mask(""))


def test_unknown_slot_rejected_not_fixed(catalog: Any) -> None:
    with pytest.raises(PlannerValidationError, match="unknown slot"):
        validate_intent(_intent(slots={"amount": "⟦NUM1⟧"}), catalog, mask("1234"))


def test_bad_choice_rejected(catalog: Any) -> None:
    with pytest.raises(PlannerValidationError, match="choice"):
        validate_intent(
            _intent("practice_submit_request", slots={"request_type": "delete_account"}),
            catalog,
            mask(""),
        )


def test_extra_fields_rejected(catalog: Any) -> None:
    with pytest.raises(PlannerValidationError):
        validate_intent(_intent(action="click submit"), catalog, mask(""))


def test_model_may_not_write_digits_itself(catalog: Any) -> None:
    # Even a "correct-looking" number is refused: digits only arrive by placeholder.
    with pytest.raises(PlannerValidationError, match="placeholder"):
        validate_intent(_intent(slots={"service_number": "123456789012"}), catalog, mask(""))


def test_invented_placeholder_rejected(catalog: Any) -> None:
    with pytest.raises(PlannerValidationError, match="not from the utterance"):
        validate_intent(_intent(slots={"service_number": "⟦NUM2⟧"}), catalog, mask("1234 5678"))


def test_unknown_alternative_rejected(catalog: Any) -> None:
    with pytest.raises(PlannerValidationError, match="alternative"):
        validate_intent(_intent(alternative="wire_money"), catalog, mask(""))


def test_none_means_no_match(catalog: Any) -> None:
    assert validate_intent(_intent("none"), catalog, mask("")) is None
    with pytest.raises(PlannerValidationError):
        validate_intent(_intent("none", slots={"x": "y"}), catalog, mask(""))


@pytest.mark.parametrize("raw", ["sure! I'll submit it", None, [], {"skill_id": 3}, 42])
def test_garbage_rejected(catalog: Any, raw: Any) -> None:
    with pytest.raises(PlannerValidationError):
        validate_intent(raw, catalog, mask(""))


def test_choice_validation() -> None:
    assert validate_choice({"choice": "a"}, ("a", "b")) == "a"
    assert validate_choice({"choice": "none"}, ("a", "b")) is None
    for bad in ({"choice": "c"}, {"choice": "a", "x": 1}, "a", {"choice": 1}):
        with pytest.raises(PlannerValidationError):
            validate_choice(bad, ("a", "b"))


# --- LLM planner -------------------------------------------------------------------


async def test_llm_planner_sees_only_catalogue_and_masked_utterance(catalog: Any) -> None:
    llm = FakeLLM(_intent(slots={"service_number": "⟦NUM1⟧"}))
    p = await LLMPlanner(llm).propose("my bill for 1234 5678 9012", catalog)
    assert p is not None and p.slots == {"service_number": "123456789012"}
    assert p.missing_slots == []
    system, user = llm.prompts[0]
    assert system == SYSTEM_PROMPT
    assert "1234" not in user and "9012" not in user and "⟦NUM1⟧" in user
    body = json.loads(user)
    assert set(body) == {"catalogue", "utterance"}
    assert {e["id"] for e in body["catalogue"]} == set(catalog)
    # The tool's skill enum is exactly the catalogue + "none".
    assert llm.tools[0].parameters["properties"]["skill_id"]["enum"] == [*catalog, "none"]


async def test_llm_planner_reports_missing_slots_in_skill_order(catalog: Any) -> None:
    llm = FakeLLM(_intent("practice_submit_request", slots={"request_type": "meter_check"}))
    p = await LLMPlanner(llm).propose("meter check please", catalog)
    assert p is not None and p.missing_slots == ["service_number"]


async def test_llm_garbage_is_a_validation_error(catalog: Any) -> None:
    with pytest.raises(PlannerValidationError):
        await LLMPlanner(FakeLLM("sure! I'll submit the form")).propose("x", catalog)


async def test_choose_uses_keywords_before_the_model(catalog: Any) -> None:
    llm = FakeLLM({"choice": "name_change"})
    planner = LLMPlanner(llm)
    entry = catalog["practice_submit_request"]
    assert await planner.choose("meter", entry, "request_type") == "meter_check"
    assert llm.prompts == []
    assert await planner.choose("பெயரை மாற்ற", entry, "request_type") == "name_change"


async def test_choose_model_output_is_validated(catalog: Any) -> None:
    entry = catalog["practice_submit_request"]
    with pytest.raises(PlannerValidationError):
        await LLMPlanner(FakeLLM({"choice": "close_account"})).choose(
            "something else", entry, "request_type"
        )


def test_propose_tool_schema_is_closed(catalog: Any) -> None:
    schema = propose_tool(catalog).parameters
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"])


# --- keyword planner + fallback ---------------------------------------------------


@pytest.mark.parametrize(
    "utt,skill",
    [
        ("என் கரண்ட் பில் எவ்வளவு?", "practice_bill_status"),
        ("How much is my electricity bill?", "practice_bill_status"),
        ("மின் கட்டணம் சொல்லுங்கள்", "practice_bill_status"),
        ("submit a meter check request", "practice_submit_request"),
        ("மீட்டர் புகார் கொடு", "practice_submit_request"),
        ("download my bill pdf", "practice_bill_download"),
    ],
)
async def test_keyword_planner_maps(catalog: Any, utt: str, skill: str) -> None:
    p = await KeywordPlanner().propose(utt, catalog)
    assert p is not None and p.skill_id == skill


async def test_keyword_planner_fills_choice_and_matching_digits(catalog: Any) -> None:
    p = await KeywordPlanner().propose("meter check request for 1234 5678 9012", catalog)
    assert p is not None
    assert p.slots == {"service_number": "123456789012", "request_type": "meter_check"}
    # A number of the wrong length is not used.
    p = await KeywordPlanner().propose("my bill 12345", catalog)
    assert p is not None and p.slots == {}


async def test_keyword_planner_no_match(catalog: Any) -> None:
    assert await KeywordPlanner().propose("sing me a song", catalog) is None


async def test_fallback_only_on_transport_errors(catalog: Any) -> None:
    down = FallbackPlanner(LLMPlanner(FakeLLM(LLMError("groq http 503"))), KeywordPlanner())
    p = await down.propose("my bill", catalog)
    assert p is not None and p.skill_id == "practice_bill_status"
    # Bad model output is NOT papered over by the keyword planner.
    bad = FallbackPlanner(LLMPlanner(FakeLLM({"skill_id": "pay_now"})), KeywordPlanner())
    with pytest.raises(PlannerValidationError):
        await bad.propose("my bill", catalog)


def test_catalogue_carries_specs_not_values(catalog: Any) -> None:
    from kural.planner.prompt import catalogue_json

    entry = next(e for e in catalogue_json(catalog) if e["id"] == "practice_bill_status")
    assert entry["slots"]["service_number"] == {
        "type": "digits",
        "question": "What is your 12-digit service number?",
        "length": 12,
        "may_come_from_saved_profile": True,
    }
