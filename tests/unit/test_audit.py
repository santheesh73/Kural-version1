from __future__ import annotations

import pytest

from kural.audit.chain import MemoryAudit, verify_chain
from kural.core.errors import AuditChainError


@pytest.fixture
async def log(clock):
    a = MemoryAudit(b"pepper-for-tests-1234", clock)
    for i in range(5):
        await a.append("executor", "step.passed", {"step_id": f"s{i}"}, run_id="r1")
    return a


async def test_verify_passes(log) -> None:
    assert verify_chain(log.events) == 5


async def test_mutation_detected(log) -> None:
    evs = list(log.events)
    evs[2] = evs[2].model_copy(update={"event_type": "token.verified"})
    with pytest.raises(AuditChainError, match="hash mismatch"):
        verify_chain(evs)


async def test_payload_hash_mutation_detected(log) -> None:
    evs = list(log.events)
    evs[1] = evs[1].model_copy(update={"payload_hash": "0" * 64})
    with pytest.raises(AuditChainError):
        verify_chain(evs)


async def test_deletion_detected(log) -> None:
    evs = list(log.events)
    del evs[2]
    with pytest.raises(AuditChainError):
        verify_chain(evs)


async def test_truncation_of_head_detected(log) -> None:
    with pytest.raises(AuditChainError):
        verify_chain(log.events[1:])


async def test_reorder_detected(log) -> None:
    evs = list(log.events)
    evs[1], evs[2] = evs[2], evs[1]
    with pytest.raises(AuditChainError):
        verify_chain(evs)


async def test_payload_is_peppered_and_detail_redacted(clock) -> None:
    a = MemoryAudit(b"pepper-for-tests-1234", clock)
    b = MemoryAudit(b"another-pepper-5678", clock)
    p = {"note": "sn 123456789012"}
    assert (await a.append("user", "x", p)).payload_hash != (
        await b.append("user", "x", p)
    ).payload_hash
    assert "123456789012" not in str(a.details)
