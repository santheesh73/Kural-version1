from __future__ import annotations

import pytest
import yaml

from kural.contracts.skill import Skill
from kural.guard.binding import binding, bound_slots
from kural.guard.values import values_hash

SN = "123456789012"


@pytest.fixture
def skill(submit_yaml) -> Skill:
    return Skill.model_validate(yaml.safe_load(submit_yaml))


def test_bound_slots_from_skill_only(skill) -> None:
    assert bound_slots(skill, "submit") == ["request_type", "service_number"]
    assert bound_slots(skill, "enter_service") == ["service_number"]
    with pytest.raises(KeyError):
        bound_slots(skill, "nope")


def test_guard_binding_matches_executor_hash_for_same_values(skill) -> None:
    vals = {"service_number": SN, "request_type": "meter_check"}
    vh, rb = binding(skill, "submit", vals)
    assert vh == values_hash(skill.id, "submit", vals)  # what an honest executor computes
    assert SN not in rb.en + rb.ta and "meter_check" in rb.en


def test_guard_binding_ignores_extra_or_differs_on_changed_values(skill) -> None:
    honest = binding(skill, "submit", {"service_number": SN, "request_type": "meter_check"})[0]
    swapped = binding(skill, "submit", {"service_number": SN, "request_type": "name_change"})[0]
    assert honest != swapped


def test_guard_requires_every_bound_value(skill) -> None:
    with pytest.raises(KeyError):
        binding(skill, "submit", {"request_type": "meter_check"})


async def test_executor_emits_no_readback(guard_keys, clock, submit_yaml) -> None:
    from kural.audit.chain import MemoryAudit
    from kural.executor.engine import EngineConfig, StepEngine
    from kural.guard.tokens import MemoryNonceStore
    from tests.fakes import FakeDriver, MemoryChannels

    sk = Skill.model_validate(yaml.safe_load(submit_yaml))
    ch = MemoryChannels()
    ch.on_pending = lambda r, s, rec: ch.secrets.__setitem__((r, s), "4821")
    cfg = EngineConfig(
        user_id="u1", run_id="r1", public_ring=guard_keys[1], nonces=MemoryNonceStore(), clock=clock
    )
    await StepEngine(
        sk,
        1,
        {"service_number": SN, "request_type": "meter_check"},
        FakeDriver(),
        ch,
        MemoryAudit(b"pepper-for-tests-1234", clock),
        cfg,
    ).run()
    ev = next(e for e in ch.events if e["type"] == "confirm.required")
    assert "read_back" not in ev
