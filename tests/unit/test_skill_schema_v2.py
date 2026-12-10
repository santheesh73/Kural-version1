"""Skill schema v2: v1 skills load unchanged; v2 fields are validated."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from kural.contracts.skill import Skill
from kural.skills.schema import upgrade_to_v2

ROOT = Path(__file__).resolve().parents[2]
SKILLS = sorted((ROOT / "skills").rglob("*.yaml"))


def _doc(name: str = "practice/practice_bill_status.yaml") -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load((ROOT / "skills" / name).read_text())
    return data


@pytest.mark.parametrize("path", SKILLS, ids=lambda p: p.name)
def test_every_v1_skill_loads_as_v1_and_upgrades_equivalently(path: Path) -> None:
    data = yaml.safe_load(path.read_text())
    if not isinstance(data, dict) or "steps" not in data:
        pytest.skip("not a skill document")
    if data.get("schema_version") == 2:
        # Already v2 (the practice bill status has reminder_hints): upgrading is a no-op.
        v2 = Skill.model_validate(data)
        assert Skill.model_validate(upgrade_to_v2(data)) == v2
        return
    v1 = Skill.model_validate(data)
    assert v1.schema_version == 1 and v1.languages == ["ta", "en"]
    assert v1.form is None and v1.reminder_hints == [] and v1.speak.ml is None
    v2 = Skill.model_validate(upgrade_to_v2(data))
    assert v2.schema_version == 2
    assert v2.model_dump(exclude={"schema_version"}) == v1.model_dump(exclude={"schema_version"})


def test_v2_fields_need_schema_version_2() -> None:
    d = _doc()
    d.pop("schema_version", None)
    d["reminder_hints"] = ["due_date"]
    with pytest.raises(ValidationError, match="schema_version: 2"):
        Skill.model_validate(d)
    d["schema_version"] = 2
    assert Skill.model_validate(d).reminder_hints == ["due_date"]


def test_reminder_hints_must_be_date_extracts() -> None:
    d = {**_doc(), "schema_version": 2, "reminder_hints": ["amount"]}
    with pytest.raises(ValidationError, match="date extract"):
        Skill.model_validate(d)


def test_listed_language_needs_its_text_and_vice_versa() -> None:
    d = {**_doc(), "schema_version": 2, "languages": ["ta", "en", "ml"]}
    with pytest.raises(ValidationError, match=r"speak\.ml is required"):
        Skill.model_validate(d)
    d = {**_doc(), "schema_version": 2}
    d["speak"] = {**d["speak"], "te": "draft"}
    with pytest.raises(ValidationError, match="te is not in languages"):
        Skill.model_validate(d)
    with pytest.raises(ValidationError, match="ta and en"):
        Skill.model_validate({**_doc(), "schema_version": 2, "languages": ["en"]})


def test_handles_fixtures_and_form_are_checked() -> None:
    base = {**_doc(), "schema_version": 2}
    for bad in (
        {"contributors": ["Priya Raman"]},
        {"reviewers": ["someone@example.org"]},
        {"test_fixtures": ["../../etc/passwd"]},
        {"test_fixtures": ["/abs/page.html"]},
        {"form": {"sections": [{"id": "a", "title": {"ta": "அ", "en": "A"}, "fields": ["nope"]}]}},
        {"explore_origin": "not-a-uuid"},
    ):
        with pytest.raises(ValidationError):
            Skill.model_validate({**base, **bad})
    slot = next(iter(base["slots"]))
    ok = {
        **base,
        "contributors": ["nss-unit-12"],
        "reviewers": ["rev_a"],
        "test_fixtures": ["practice/bill_status.html"],
        "form": {"sections": [{"id": "who", "title": {"ta": "யார்", "en": "Who"}, "fields": [slot]}]},
    }
    s = Skill.model_validate(ok)
    assert s.form is not None and s.form.guardian_required
    twice = {**ok, "form": {"sections": [
        {"id": "a", "title": {"ta": "அ", "en": "A"}, "fields": [slot]},
        {"id": "b", "title": {"ta": "ஆ", "en": "B"}, "fields": [slot]},
    ]}}  # fmt: skip
    with pytest.raises(ValidationError, match="more than one place"):
        Skill.model_validate(twice)


def test_extra_language_speak_templates_are_checked_too() -> None:
    d = {**_doc(), "schema_version": 2, "languages": ["ta", "en", "kn"]}
    d["speak"] = {**d["speak"], "kn": "ಮೊತ್ತ {no_such_field}"}
    d["on_failure"] = {**d["on_failure"], "kn": "ಕ್ಷಮಿಸಿ"}
    with pytest.raises(ValidationError, match="unknown name"):
        Skill.model_validate(d)
