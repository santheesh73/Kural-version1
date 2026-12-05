from __future__ import annotations

import pytest
import yaml

from kural.contracts.skill import Skill
from kural.core.errors import PolicyError
from kural.guard.policy import MemoryRateLimiter, check_host, check_rate, check_skill_runnable


async def test_rate_limit_per_user() -> None:
    lim = MemoryRateLimiter()
    for _ in range(30):
        await check_rate(lim, "u1", "practice.kural.local")
    with pytest.raises(PolicyError, match="user"):
        await check_rate(lim, "u1", "practice.kural.local")
    await check_rate(lim, "u2", "practice.kural.local")  # other users unaffected


def test_skill_must_be_published_and_signed() -> None:
    with pytest.raises(PolicyError):
        check_skill_runnable("draft", True)
    with pytest.raises(PolicyError):
        check_skill_runnable("published", False)
    check_skill_runnable("published", True)


def test_check_host(bill_yaml) -> None:
    skill = Skill.model_validate(yaml.safe_load(bill_yaml))
    check_host("http://practice.kural.local:8081/x", skill)
    with pytest.raises(PolicyError):
        check_host("http://practice.kural.local.evil.example/x", skill)
