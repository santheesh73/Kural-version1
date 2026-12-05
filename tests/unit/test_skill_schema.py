from __future__ import annotations

import copy

import pytest
import yaml
from pydantic import ValidationError

from kural.contracts.skill import Locator, Skill


def _base(submit_yaml: str) -> dict:
    return yaml.safe_load(submit_yaml)


def test_practice_skills_valid(bill_yaml: str, submit_yaml: str) -> None:
    assert Skill.model_validate(yaml.safe_load(bill_yaml)).id == "practice_bill_status"
    assert Skill.model_validate(_base(submit_yaml)).steps[-2].risk == "write"


def test_goto_host_must_be_allowlisted(submit_yaml: str) -> None:
    d = _base(submit_yaml)
    d["steps"][0]["url"] = "https://evil.example/request"
    with pytest.raises(ValidationError, match="domain_allowlist"):
        Skill.model_validate(d)


def test_goto_rejects_non_http_scheme(submit_yaml: str) -> None:
    d = _base(submit_yaml)
    d["steps"][0]["url"] = "javascript:alert(1)"
    with pytest.raises(ValidationError):
        Skill.model_validate(d)


@pytest.mark.parametrize(
    "bad",
    [
        {"text": "css=#submit"},
        {"text": "//button[@id='x']"},
        {"label": "#pin"},
        {"text": "xpath=//a"},
        {"role": "button", "name": "form > button"},
        {"text": ".btn-primary"},
        {"label": "[name=pin]"},
    ],
)
def test_css_xpath_locators_rejected(bad: dict) -> None:
    with pytest.raises(ValidationError):
        Locator.model_validate(bad)


def test_locator_extra_keys_forbidden() -> None:
    with pytest.raises(ValidationError):
        Locator.model_validate({"css": "#x"})
    with pytest.raises(ValidationError):
        Locator.model_validate({"role": "button", "name": "Go", "selector": "#go"})


def test_locator_exactly_one_kind() -> None:
    with pytest.raises(ValidationError):
        Locator.model_validate({"label": "PIN", "text": "PIN"})
    with pytest.raises(ValidationError):
        Locator.model_validate({"role": "button"})


def test_secret_must_be_fill(submit_yaml: str) -> None:
    d = _base(submit_yaml)
    d["steps"][4]["secret"] = True  # the submit click
    with pytest.raises(ValidationError, match="secret steps must be fill"):
        Skill.model_validate(d)


def test_secret_cannot_template_profile_slot(submit_yaml: str) -> None:
    d = _base(submit_yaml)
    d["steps"][3]["value"] = "{service_number}"
    with pytest.raises(ValidationError, match="secret steps must not template"):
        Skill.model_validate(d)


def test_value_template_unknown_slot(submit_yaml: str) -> None:
    d = _base(submit_yaml)
    d["steps"][1]["value"] = "{aadhaar}"
    with pytest.raises(ValidationError, match="unknown slot"):
        Skill.model_validate(d)


def test_template_format_spec_rejected(submit_yaml: str) -> None:
    d = _base(submit_yaml)
    d["steps"][1]["value"] = "{service_number.__class__}"
    with pytest.raises(ValidationError):
        Skill.model_validate(d)


def test_speak_references_only_extracts_and_slots(bill_yaml: str) -> None:
    d = yaml.safe_load(bill_yaml)
    d2 = copy.deepcopy(d)
    d2["speak"]["en"] = "PIN is {pin}"
    with pytest.raises(ValidationError, match="speak template"):
        Skill.model_validate(d2)


def test_pii_profile_slot_cannot_speak_full(bill_yaml: str) -> None:
    d = yaml.safe_load(bill_yaml)
    d["slots"]["service_number"]["speak_as"] = "full"
    with pytest.raises(ValidationError, match="spoken in full"):
        Skill.model_validate(d)


def test_unknown_top_level_field_rejected(bill_yaml: str) -> None:
    d = yaml.safe_load(bill_yaml)
    d["run_js"] = "alert(1)"
    with pytest.raises(ValidationError):
        Skill.model_validate(d)
