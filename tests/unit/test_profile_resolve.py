"""Slot resolution: run slots win, profile fills profile_field slots, fail closed."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
import yaml

from kural.contracts.skill import Skill
from kural.core.errors import PolicyError
from kural.profile import service


class _Cipher:
    def decrypt(self, field: str, ct: str) -> str:
        return ct


@pytest.fixture
def skill(submit_yaml: str) -> Skill:
    return Skill.model_validate(yaml.safe_load(submit_yaml))


def _patch(monkeypatch: pytest.MonkeyPatch, profile: dict[str, str]) -> None:
    async def fake(s: Any, cipher: Any, user_id: Any, field: str) -> str | None:
        return profile.get(field)

    monkeypatch.setattr(service, "profile_value", fake)


async def _resolve(skill: Skill, run_slots: dict[str, str]) -> dict[str, str]:
    return await service.resolve_slots(
        None,  # type: ignore[arg-type]
        _Cipher(),  # type: ignore[arg-type]
        skill,
        uuid.uuid4(),
        run_slots,
    )


async def test_profile_fills_missing(monkeypatch: pytest.MonkeyPatch, skill: Skill) -> None:
    _patch(monkeypatch, {"service_number": "123456789012"})
    out = await _resolve(skill, {"request_type": "meter_check"})
    assert out["service_number"] == "123456789012"


async def test_run_slot_wins_over_profile(monkeypatch: pytest.MonkeyPatch, skill: Skill) -> None:
    _patch(monkeypatch, {"service_number": "123456789012"})
    out = await _resolve(skill, {"service_number": "999999999999", "request_type": "name_change"})
    assert out["service_number"] == "999999999999"


async def test_missing_fails_closed(monkeypatch: pytest.MonkeyPatch, skill: Skill) -> None:
    _patch(monkeypatch, {})
    with pytest.raises(PolicyError, match="slot missing"):
        await _resolve(skill, {"request_type": "meter_check"})


async def test_invalid_value_never_typed(monkeypatch: pytest.MonkeyPatch, skill: Skill) -> None:
    _patch(monkeypatch, {"service_number": "12"})
    with pytest.raises(PolicyError, match="slot invalid"):
        await _resolve(skill, {"request_type": "meter_check"})
