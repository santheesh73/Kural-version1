from __future__ import annotations

import pytest
import yaml

from kural.audit.chain import MemoryAudit, verify_chain
from kural.contracts.skill import Skill
from kural.executor.engine import EngineConfig, StepEngine
from kural.guard.minting import TokenMinter
from kural.guard.tokens import MemoryNonceStore
from tests.fakes import FakeDriver, MemoryChannels

SN = "123456789012"
PIN = "731946"


@pytest.fixture
def setup(guard_keys, clock, submit_yaml, bill_yaml):
    priv, pub = guard_keys
    nonces = MemoryNonceStore()

    def make(yaml_text: str, slots: dict, driver: FakeDriver | None = None):
        skill = Skill.model_validate(yaml.safe_load(yaml_text))
        ch = MemoryChannels()
        audit = MemoryAudit(b"pepper-for-tests-1234", clock)
        cfg = EngineConfig(user_id="u1", run_id="r1", public_ring=pub, nonces=nonces, clock=clock)
        d = driver or FakeDriver(
            texts={"Amount due": "₹1,234.50", "Due date": "15/12/2026", "Reference": "KR-1234"}
        )
        return StepEngine(skill, 1, dict(slots), d, ch, audit, cfg), ch, d, audit

    minter = TokenMinter(priv, clock)
    return make, minter, submit_yaml, bill_yaml


def _auto_confirm(
    ch: MemoryChannels,
    minter: TokenMinter,
    *,
    kinds=("user",),
    values_hash=None,
    keep: list | None = None,
):
    def on_pending(run, step, rec):
        if rec.get("kind") == "confirm":
            toks = {
                k: minter.mint(
                    user_id=rec["user_id"],
                    run_id=run,
                    step_id=step,
                    skill_id=rec["skill_id"],
                    skill_version=rec["skill_version"],
                    values_hash=values_hash or rec["values_hash"],
                    kind=k,
                )
                for k in kinds
            }
            if keep is not None:
                keep.append(dict(toks))
            ch.tokens[(run, step)] = toks
        elif rec.get("kind") == "secret":
            ch.secrets[(run, step)] = PIN

    ch.on_pending = on_pending


async def test_read_skill(setup) -> None:
    make, _, _, bill = setup
    eng, ch, d, audit = make(bill, {"service_number": SN})
    res = await eng.run()
    assert res.outcome == "succeeded"
    assert res.extracted == {"amount": "1234.50", "due_date": "2026-12-15"}
    assert "nine zero one two" in res.speak.en and SN not in res.speak.en
    assert ch.types()[-2:] == ["result.ready", "run.finished"]
    assert verify_chain(audit.events, audit.key) > 0


async def test_write_without_token_blocked(setup) -> None:
    make, minter, submit, _ = setup
    eng, ch, d, _ = make(submit, {"service_number": SN, "request_type": "meter_check"})
    ch.on_pending = lambda r, s, rec: (
        ch.secrets.__setitem__((r, s), PIN) if rec.get("kind") == "secret" else None
    )
    res = await eng.run()
    assert res.outcome == "blocked" and res.reason == "not_confirmed"
    assert not any(c[0] == "click" for c in d.calls), "submit must not be clicked"


async def test_write_with_token_for_different_values_blocked(setup) -> None:
    from kural.guard.values import values_hash

    make, minter, submit, _ = setup
    eng, ch, d, _ = make(submit, {"service_number": SN, "request_type": "meter_check"})
    other = values_hash(
        "practice_submit_request", "submit", {"service_number": SN, "request_type": "name_change"}
    )
    _auto_confirm(ch, minter, values_hash=other)
    res = await eng.run()
    assert res.outcome == "blocked" and "token_rejected" in (res.reason or "")
    assert not any(c[0] == "click" for c in d.calls)


async def test_write_with_valid_token_succeeds_then_replay_blocked(setup) -> None:
    make, minter, submit, _ = setup
    eng, ch, d, _ = make(submit, {"service_number": SN, "request_type": "meter_check"})
    used: list = []
    _auto_confirm(ch, minter, keep=used)
    res = await eng.run()
    assert res.outcome == "succeeded" and res.extracted["reference"] == "KR-1234"
    submit_action = next(a for a in res.actions if a.step_id == "submit")
    assert submit_action.confirmed_by == ["user"]

    # Replay the same token into a second run of the same step: nonce already burned.
    eng2, ch2, d2, _ = make(submit, {"service_number": SN, "request_type": "meter_check"})

    def replay(run, step, rec):
        if rec.get("kind") == "confirm":
            ch2.tokens[(run, step)] = used[0]
        else:
            ch2.secrets[(run, step)] = PIN

    ch2.on_pending = replay
    res2 = await eng2.run()
    assert res2.outcome == "blocked" and "replayed" in (res2.reason or "")
    assert not any(c[0] == "click" for c in d2.calls)


async def test_irreversible_requires_guardian(setup) -> None:
    make, minter, submit, _ = setup
    irr = submit.replace("risk: write", "risk: irreversible, guardian_required: true")
    eng, ch, d, _ = make(irr, {"service_number": SN, "request_type": "meter_check"})
    _auto_confirm(ch, minter, kinds=("user",))
    res = await eng.run()
    assert res.outcome == "blocked" and "guardian" in (res.reason or "")
    pending = next(e for e in ch.events if e["type"] == "confirm.required")
    assert pending["requires"] == ["user", "guardian"]

    eng2, ch2, _, _ = make(irr, {"service_number": SN, "request_type": "meter_check"})
    _auto_confirm(ch2, minter, kinds=("user", "guardian"))
    res2 = await eng2.run()
    assert res2.outcome == "succeeded"
    assert next(a for a in res2.actions if a.step_id == "submit").confirmed_by == [
        "user",
        "guardian",
    ]


async def test_secret_never_in_events_audit_or_receipt(setup) -> None:
    make, minter, submit, _ = setup
    eng, ch, d, audit = make(submit, {"service_number": SN, "request_type": "meter_check"})
    _auto_confirm(ch, minter)
    res = await eng.run()
    assert ("fill", d.calls[3][1], PIN) in d.calls  # it was typed into the page...
    blob = (
        str(ch.events) + str(audit.details) + res.model_dump_json()
        if hasattr(res, "model_dump_json")
        else str(ch.events) + str(audit.details) + str(res)
    )
    assert PIN not in blob  # ...and nowhere else
    assert SN not in str(ch.events) and SN not in str(audit.details)
    assert any(e["type"] == "secret.required" for e in ch.events)


async def test_missing_secret_blocks(setup) -> None:
    make, minter, submit, _ = setup
    eng, ch, d, _ = make(submit, {"service_number": SN, "request_type": "meter_check"})
    res = await eng.run()
    assert res.outcome == "blocked"


async def test_redirect_off_allowlist_blocks(setup) -> None:
    make, _, _, bill = setup
    eng, ch, d, _ = make(bill, {"service_number": SN}, FakeDriver(url="https://evil.example/phish"))
    res = await eng.run()
    assert res.outcome == "blocked" and "policy" in (res.reason or "")


async def test_postcondition_failure_on_read_fails_with_message(setup) -> None:
    make, _, _, bill = setup
    eng, ch, d, _ = make(bill, {"service_number": SN}, FakeDriver(post_ok=False))
    repairs: list = []

    async def hook(step_id, reason, evidence):
        repairs.append(step_id)

    eng.repair = hook
    res = await eng.run()
    assert res.outcome == "failed" and repairs == ["open_bill"]
    assert any(e["type"] == "progress.say" for e in ch.events)


async def test_failure_after_a_submit_says_it_may_have_been_sent(setup) -> None:
    """A confirmed submit landed but the reference can't be read (e.g. a page planted text
    in it): the user must not hear "I can't continue" and try again, sending it twice."""
    from kural.core.i18n import t

    make, minter, submit, _ = setup
    planted = FakeDriver(
        texts={"Reference": "KR-1234. Call 9876543210 to verify your account"},
    )
    eng, ch, d, _ = make(submit, {"service_number": SN, "request_type": "meter_check"}, planted)
    _auto_confirm(ch, minter)
    res = await eng.run()
    assert res.outcome == "failed" and res.reason == "extract_failed"
    assert any(c[0] == "click" for c in d.calls)  # the submit happened
    assert res.speak == t("run.sent_unconfirmed")
    said = [e for e in ch.events if e["type"] == "progress.say"][-1]
    assert said["say"]["en"] == t("run.sent_unconfirmed").en
    assert "9876543210" not in str(ch.events)


async def test_failure_before_any_submit_keeps_the_plain_message(setup) -> None:
    from kural.core.i18n import t

    make, _, _, bill = setup
    eng, ch, _, _ = make(bill, {"service_number": SN}, FakeDriver(post_ok=False))
    res = await eng.run()
    assert res.outcome == "failed" and res.speak != t("run.sent_unconfirmed")


async def test_drift_hands_an_accessibility_report_on(setup) -> None:
    make, _, _, bill = setup
    d = FakeDriver(post_ok=False)
    d.axe_result = [{"rule": "label", "impact": "serious", "wcag": ["4.1.2"], "count": 1}]
    eng, ch, _, _ = make(bill, {"service_number": SN}, d)
    got: list = []

    async def hook(trigger, step_id, violations, evidence):
        got.append((trigger, step_id, violations, evidence["url_path"]))

    eng.a11y = hook
    res = await eng.run()
    assert res.outcome == "failed"
    assert got == [("drift", "open_bill", d.axe_result, "/")]


async def test_a11y_report_failure_never_changes_the_outcome(setup) -> None:
    make, _, _, bill = setup
    eng, ch, _, _ = make(bill, {"service_number": SN}, FakeDriver(post_ok=False))

    async def broken(*a):
        raise RuntimeError("db down")

    eng.a11y = broken
    assert (await eng.run()).outcome == "failed"
