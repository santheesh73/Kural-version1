"""POST /runs/{id}/cancel at the engine level: the flag is honoured before every
action and while waiting for a confirmation or secret; nothing is typed afterwards."""

from __future__ import annotations

from tests.unit.test_engine import PIN, SN, setup  # noqa: F401  (fixture)


async def test_cancel_before_start_does_nothing(setup) -> None:  # noqa: F811
    make, _, _, bill = setup
    eng, ch, d, audit = make(bill, {"service_number": SN})
    ch.cancelled_runs.add("r1")
    res = await eng.run()
    assert res.outcome == "cancelled" and d.calls == []
    assert ch.types()[-1] == "run.cancelled"
    assert ch.events[-1]["speak"]["en"] == "Okay, I have stopped."
    assert "run.cancelled" in [e.event_type for e in audit.events]


async def test_cancel_while_waiting_for_confirmation_submits_nothing(setup) -> None:  # noqa: F811
    make, _, submit, _ = setup
    eng, ch, d, _ = make(submit, {"service_number": SN, "request_type": "meter_check"})

    def on_pending(run, step, rec):
        # The user says "stop" instead of yes: no token ever arrives.
        if rec.get("kind") == "secret":
            ch.secrets[(run, step)] = PIN
        else:
            ch.cancelled_runs.add(run)

    ch.on_pending = on_pending
    res = await eng.run()
    assert res.outcome == "cancelled"
    assert not [c for c in d.calls if c[0] == "click" and "Submit" in str(c[1])]
    assert "run.blocked" not in ch.types() and ch.types()[-1] == "run.cancelled"


async def test_cancel_while_waiting_for_secret(setup) -> None:  # noqa: F811
    make, _, submit, _ = setup
    eng, ch, d, _ = make(submit, {"service_number": SN, "request_type": "meter_check"})

    def on_pending(run, step, rec):
        if rec.get("kind") == "secret":
            ch.cancelled_runs.add(run)

    ch.on_pending = on_pending
    res = await eng.run()
    assert res.outcome == "cancelled"
    assert PIN not in str(d.calls)
