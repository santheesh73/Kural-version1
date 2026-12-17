"""K-05: a step's risk is judged from its action and target, not from the author's label.

The audit's mislabel attack was a signed-looking draft that marks a "Submit" click as
`risk: read`, so the executor would run it with no token. The schema now refuses it.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from kural.contracts.skill import Action, Locator, Skill, commit_kind

ROOT = Path(__file__).resolve().parents[2]


def _doc() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(
        (ROOT / "skills/practice/practice_submit_request.yaml").read_text()
    )
    return copy.deepcopy(data)


def _with_step(step: dict[str, Any]) -> dict[str, Any]:
    doc = _doc()
    doc["steps"] = [
        s for s in doc["steps"] if s.get("risk", "read") == "read" and s["action"] != "click"
    ] + [step]
    return doc


def _click(name: str, **extra: Any) -> dict[str, Any]:
    return {
        "id": "go",
        "action": "click",
        "locator": {"role": "button", "name": name},
        "risk": "read",
        **extra,
    }


@pytest.mark.parametrize(
    "name", ["Pay now", "Delete", "Confirm booking", "Cancel order", "செலுத்து", "ரத்து செய்"]
)
def test_a_hard_word_can_never_be_read_not_even_with_lookup(name: str) -> None:
    for extra in ({}, {"lookup": True}):
        with pytest.raises(ValidationError, match="cannot be risk: read"):
            Skill.model_validate(_with_step(_click(name, **extra)))


@pytest.mark.parametrize("name", ["Submit", "Send OTP", "Save", "Continue", "சமர்ப்பி"])
def test_a_submit_word_needs_an_explicit_lookup_flag(name: str) -> None:
    with pytest.raises(ValidationError, match="lookup: true"):
        Skill.model_validate(_with_step(_click(name)))
    Skill.model_validate(_with_step(_click(name, lookup=True)))


def test_whole_words_only_so_ordinary_labels_are_not_caught() -> None:
    for name in ("Check bill", "Show details", "Application number", "Paymentless"):
        assert commit_kind(Action.CLICK, Locator(role="button", name=name)) == ""


def test_sign_in_is_a_login_but_sign_the_form_is_hard() -> None:
    assert commit_kind(Action.CLICK, Locator(role="button", name="Sign in")) == ""
    assert commit_kind(Action.CLICK, Locator(role="button", name="Sign the form")) == "hard"


def test_a_tick_box_is_only_judged_by_hard_words() -> None:
    assert commit_kind(Action.CHECK, Locator(label="I agree to the terms")) == ""
    assert commit_kind(Action.CHECK, Locator(label="Confirm and pay")) == "hard"


def test_lookup_flag_is_refused_on_anything_but_a_read_click() -> None:
    fill = {
        "id": "f",
        "action": "fill",
        "locator": {"label": "Name"},
        "risk": "read",
        "lookup": True,
    }
    with pytest.raises(ValidationError, match="lookup"):
        Skill.model_validate(_with_step(fill))
    write = _click("Submit request", lookup=True)
    write["risk"] = "write"
    with pytest.raises(ValidationError, match="lookup"):
        Skill.model_validate(_with_step(write))


def test_the_label_cannot_hide_a_write_the_audit_mislabel_attack() -> None:
    doc = _doc()
    for step in doc["steps"]:
        if step["action"] == "click" and step.get("risk") in ("write", "irreversible"):
            step["risk"] = "read"
            step.pop("guardian_required", None)
    with pytest.raises(ValidationError):
        Skill.model_validate(doc)


def test_the_real_write_steps_still_validate() -> None:
    Skill.model_validate(_doc())
