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


# ---- v1 schema rules -----------------------------------------------------------------


def test_irreversible_requires_guardian_flag(submit_yaml: str) -> None:
    d = _base(submit_yaml)
    d["steps"][4]["risk"] = "irreversible"
    with pytest.raises(ValidationError, match="guardian_required"):
        Skill.model_validate(d)
    d["steps"][4]["guardian_required"] = True
    assert Skill.model_validate(d).steps[4].guardian_required


def test_guardian_flag_not_on_read_steps(submit_yaml: str) -> None:
    d = _base(submit_yaml)
    d["steps"][1]["guardian_required"] = True
    with pytest.raises(ValidationError, match="guardian approval"):
        Skill.model_validate(d)


def test_placeholder_locator_ok_but_not_selector() -> None:
    assert Locator(placeholder="Enter service number").placeholder
    with pytest.raises(ValidationError):
        Locator(placeholder="#service")


@pytest.mark.parametrize("action", ["check", "download"])
def test_check_and_download_need_locator(submit_yaml: str, action: str) -> None:
    d = _base(submit_yaml)
    d["steps"].insert(1, {"id": "x", "action": action})
    with pytest.raises(ValidationError, match="requires locator"):
        Skill.model_validate(d)


def test_tos_review_required(bill_yaml: str) -> None:
    d = yaml.safe_load(bill_yaml)
    del d["tos_reviewed"]
    with pytest.raises(ValidationError):
        Skill.model_validate(d)


def test_on_failure_must_be_plain_text(bill_yaml: str) -> None:
    d = yaml.safe_load(bill_yaml)
    d["on_failure"]["en"] = "Failed for {service_number}"
    with pytest.raises(ValidationError, match="plain text"):
        Skill.model_validate(d)


def test_slot_needs_ask_prompt(bill_yaml: str) -> None:
    d = yaml.safe_load(bill_yaml)
    del d["slots"]["service_number"]["ask"]
    with pytest.raises(ValidationError):
        Skill.model_validate(d)


def test_slot_accepts_validates_shape(bill_yaml: str, submit_yaml: str) -> None:
    sn = Skill.model_validate(yaml.safe_load(bill_yaml)).slots["service_number"]
    assert sn.accepts("123456789012")
    assert not sn.accepts("12345")
    assert not sn.accepts("12345678901x")
    rt = Skill.model_validate(_base(submit_yaml)).slots["request_type"]
    assert rt.accepts("meter_check") and not rt.accepts("pay_now")


def test_slot_pattern_enforced(bill_yaml: str) -> None:
    d = yaml.safe_load(bill_yaml)
    d["slots"]["service_number"]["pattern"] = r"0\d{11}"
    sn = Skill.model_validate(d).slots["service_number"]
    assert sn.accepts("012345678901") and not sn.accepts("123456789012")
