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
    assert verify_chain(log.events, log.key) == 5


async def test_mutation_detected(log) -> None:
    evs = list(log.events)
    evs[2] = evs[2].model_copy(update={"event_type": "token.verified"})
    with pytest.raises(AuditChainError, match="hash mismatch"):
        verify_chain(evs, log.key)


async def test_payload_hash_mutation_detected(log) -> None:
    evs = list(log.events)
    evs[1] = evs[1].model_copy(update={"payload_hash": "0" * 64})
    with pytest.raises(AuditChainError):
        verify_chain(evs, log.key)


async def test_deletion_detected(log) -> None:
    evs = list(log.events)
    del evs[2]
    with pytest.raises(AuditChainError):
        verify_chain(evs, log.key)


async def test_truncation_of_head_detected(log) -> None:
    with pytest.raises(AuditChainError):
        verify_chain(log.events[1:], log.key)


async def test_reorder_detected(log) -> None:
    evs = list(log.events)
    evs[1], evs[2] = evs[2], evs[1]
    with pytest.raises(AuditChainError):
        verify_chain(evs, log.key)


async def test_payload_is_peppered_and_detail_redacted(clock) -> None:
    a = MemoryAudit(b"pepper-for-tests-1234", clock)
    b = MemoryAudit(b"another-pepper-5678", clock)
    p = {"note": "sn 123456789012"}
    assert (await a.append("user", "x", p)).payload_hash != (
        await b.append("user", "x", p)
    ).payload_hash
    assert "123456789012" not in str(a.details)


# ---- K-07: the chain is keyed, covers the detail, and is checked against published heads ----


async def test_a_chain_rebuilt_without_the_key_is_rejected(log) -> None:
    """Someone with only the database can recompute every SHA-256 but not the HMAC."""
    from kural.audit.chain import GENESIS, build_event

    rebuilt, prev = [], GENESIS
    for ev in log.events:
        new = build_event(
            seq=ev.seq,
            ts=__import__("datetime").datetime.fromisoformat(ev.ts),
            actor=ev.actor,
            event_type="token.minted" if ev.seq == 3 else ev.event_type,
            run_id=ev.run_id,
            p_hash=ev.payload_hash,
            prev_hash=prev,
        )
        rebuilt.append(new)
        prev = new.hash
    with pytest.raises(AuditChainError, match="unkeyed"):
        verify_chain(rebuilt, log.key)


async def test_the_wrong_key_fails_every_row(log) -> None:
    with pytest.raises(AuditChainError, match="hash mismatch at seq 1"):
        verify_chain(log.events, b"not the chain key")


async def test_changing_the_detail_breaks_the_chain(log) -> None:
    """`detail` is what "what did you do?" shows; its digest is inside the hash."""
    evs = list(log.events)
    evs[2] = evs[2].model_copy(update={"detail_digest": "0" * 64})
    with pytest.raises(AuditChainError, match="hash mismatch at seq 3"):
        verify_chain(evs, log.key)


async def test_a_cut_off_tail_is_caught_by_a_published_head(log) -> None:
    from kural.audit.chain import Anchor

    head = Anchor(seq=5, hash=log.events[4].hash)
    assert verify_chain(log.events, log.key, anchors=[head]) == 5
    # Without the anchor the shortened log is a perfectly valid chain (the limit of a keyed chain).
    assert verify_chain(log.events[:3], log.key) == 3
    with pytest.raises(AuditChainError, match="log ends at seq 3, but seq 5 was published"):
        verify_chain(log.events[:3], log.key, anchors=[head])


async def test_a_history_rewritten_with_the_key_still_differs_from_what_was_published(
    clock,
) -> None:
    """Even someone who holds the key can't change a past event without changing its hash,
    and the published head no longer matches."""
    from kural.audit.chain import Anchor

    a = MemoryAudit(b"pepper-for-tests-1234", clock)
    for i in range(4):
        await a.append("executor", "step.passed", {"step_id": f"s{i}"})
    published = Anchor(seq=3, hash=a.events[2].hash)
    b = MemoryAudit(b"pepper-for-tests-1234", clock)
    for i in range(4):
        await b.append(
            "executor", "step.passed" if i != 1 else "token.minted", {"step_id": f"s{i}"}
        )
    assert verify_chain(b.events, b.key) == 4  # a valid chain in itself
    with pytest.raises(AuditChainError, match="differs from what was published"):
        verify_chain(b.events, b.key, anchors=[published])


async def test_legacy_rows_are_accepted_only_as_the_prefix_they_are() -> None:
    """Rows from before the keyed chain (scheme 1) pass only up to `legacy_through`."""
    import datetime as dt

    from kural.audit.chain import GENESIS, build_event, chain_key

    key = chain_key(b"pepper-for-tests-1234")
    t = dt.datetime(2026, 12, 1, tzinfo=dt.UTC)
    old = build_event(
        seq=1, ts=t, actor="system", event_type="a", run_id=None, p_hash="p" * 64, prev_hash=GENESIS
    )
    new = build_event(
        seq=2, ts=t, actor="system", event_type="b", run_id=None, p_hash="q" * 64,
        prev_hash=old.hash, key=key, d_digest="d" * 64,
    )  # fmt: skip
    assert verify_chain([old, new], key, legacy_through=1) == 2
    with pytest.raises(AuditChainError, match="unkeyed event at seq 1"):
        verify_chain([old, new], key)  # nothing is allowed to be legacy by default


async def test_published_heads_are_written_once_and_read_back(tmp_path) -> None:
    from kural.audit.anchor import read_anchors

    path = tmp_path / "heads.jsonl"
    assert read_anchors(path) == []
    path.write_text('{"seq": 3, "hash": "ab"}\n\n{"seq": 5, "hash": "cd"}\n')
    assert [(a.seq, a.hash) for a in read_anchors(path)] == [(3, "ab"), (5, "cd")]
    path.write_text("not json\n")
    with pytest.raises(ValueError, match="is not an audit head"):
        read_anchors(path)
