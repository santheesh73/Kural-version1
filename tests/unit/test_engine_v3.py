"""Phase 3 engine behaviour: check/download, progress + heartbeat, CAPTCHA handoff,
masked evidence screenshots, guardian_required on write steps, file scanning."""

from __future__ import annotations

import pytest
import yaml

from kural.audit.chain import MemoryAudit
from kural.contracts.skill import Skill
from kural.executor.engine import EngineConfig, StepEngine
from kural.executor.files import FileRejectedError, scan
from kural.guard.minting import TokenMinter
from kural.guard.tokens import MemoryNonceStore
from tests.fakes import FakeDriver, MemoryChannels
from tests.unit.test_engine import PIN, SN, _auto_confirm

TEXTS = {"Amount due": "₹1,234.50", "Due date": "15/12/2026", "Reference": "KR-1234"}
PDF = b"%PDF-1.7\n1 0 obj<<>>endobj\n%%EOF"


def _skill(base_yaml: str, mutate) -> str:
    d = yaml.safe_load(base_yaml)
    mutate(d)
    return yaml.safe_dump(d, allow_unicode=True)


@pytest.fixture
def mk(guard_keys, clock):
    priv, pub = guard_keys

    def make(yaml_text: str, slots: dict, driver: FakeDriver, **cfg_kw):
        skill = Skill.model_validate(yaml.safe_load(yaml_text))
        ch = MemoryChannels()
        audit = MemoryAudit(b"pepper-for-tests-1234", clock)
        cfg = EngineConfig(
            user_id="u1",
            run_id="r1",
            public_ring=pub,
            nonces=MemoryNonceStore(),
            clock=clock,
            **cfg_kw,
        )
        stored: list[tuple[bytes, str, str]] = []

        async def store(data: bytes, ctype: str, purpose: str) -> str:
            stored.append((data, ctype, purpose))
            return f"ref-{len(stored)}"

        eng = StepEngine(skill, 1, dict(slots), driver, ch, audit, cfg, store=store)
        return eng, ch, audit, stored

    return make, TokenMinter(priv, clock)


def _with_download(d: dict) -> None:
    d["steps"].append(
        {
            "id": "get_pdf",
            "action": "download",
            "locator": {"role": "link", "name": "Download bill"},
            "post": {"download_present": True},
        }
    )


async def test_progress_line_spoken_at_step_start(mk, bill_yaml) -> None:
    make, _ = mk
    eng, ch, _, _ = make(bill_yaml, {"service_number": SN}, FakeDriver(texts=TEXTS))
    await eng.run()
    says = [e for e in ch.events if e["type"] == "progress.say"]
    assert says and says[0]["step_id"] == "open_bill"
    assert says[0]["say"]["en"] == "Opening the bill site"


async def test_heartbeat_breaks_long_silence(mk, bill_yaml) -> None:
    make, _ = mk
    eng, ch, _, _ = make(
        bill_yaml, {"service_number": SN}, FakeDriver(texts=TEXTS, slow_s=0.25), heartbeat_s=0.1
    )
    await eng.run()
    beats = [e for e in ch.events if e["type"] == "progress.say" and "Still" in e["say"]["en"]]
    assert beats, "a slow step must produce 'still working'"


async def test_no_heartbeat_when_fast(mk, bill_yaml) -> None:
    make, _ = mk
    eng, ch, _, _ = make(bill_yaml, {"service_number": SN}, FakeDriver(texts=TEXTS))
    await eng.run()
    assert not [e for e in ch.events if "Still" in str(e.get("say", ""))]


async def test_captcha_hands_off_and_never_continues(mk, submit_yaml) -> None:
    make, minter = mk
    d = FakeDriver(texts=TEXTS, captcha=True)
    eng, ch, audit, stored = make(
        submit_yaml, {"service_number": SN, "request_type": "meter_check"}, d
    )
    _auto_confirm(ch, minter)
    res = await eng.run()
    assert res.outcome == "blocked" and res.reason == "captcha"
    assert "handoff.required" in ch.types()
    # Stopped at the first page: nothing typed, nothing clicked, nothing submitted.
    assert [c[0] for c in d.calls] == ["goto"]
    assert stored and stored[0][2] == "handoff"
    assert any(e.event_type == "run.handoff" for e in audit.events)


async def test_evidence_screenshot_masks_every_typed_field(mk, submit_yaml) -> None:
    make, minter = mk
    d = FakeDriver(texts=TEXTS, post_ok=False)
    eng, ch, _, stored = make(submit_yaml, {"service_number": SN, "request_type": "meter_check"}, d)
    _auto_confirm(ch, minter)
    res = await eng.run()
    assert res.outcome in ("failed", "blocked") and res.screenshot_refs
    assert stored[0][1] == "image/png" and stored[0][2] == "drift"
    masked = d.screenshots[0]
    assert all(m is not None for m in masked)


async def test_download_scanned_stored_and_announced(mk, bill_yaml) -> None:
    make, _ = mk
    y = _skill(bill_yaml, _with_download)
    eng, ch, audit, stored = make(y, {"service_number": SN}, FakeDriver(texts=TEXTS, download=PDF))
    res = await eng.run()
    assert res.outcome == "succeeded" and res.download_refs == ["ref-1"]
    assert stored[0][1] == "application/pdf" and stored[0][2] == "download"
    ev = next(e for e in ch.events if e["type"] == "download.ready")
    assert ev["data"]["kind"] == "pdf"


@pytest.mark.parametrize(
    "payload",
    [b"MZ\x90\x00 fake exe", b"<html>bill</html>", b"", b"%PDF-1.4 /JavaScript (app.alert(1))"],
)
async def test_bad_download_blocks_and_is_not_stored(mk, bill_yaml, payload: bytes) -> None:
    make, _ = mk
    y = _skill(bill_yaml, _with_download)
    eng, _, audit, stored = make(
        y, {"service_number": SN}, FakeDriver(texts=TEXTS, download=payload)
    )
    res = await eng.run()
    assert res.outcome == "blocked" and not res.download_refs
    assert all(p != "download" for _, _, p in stored)
    assert any(e.event_type == "download.rejected" for e in audit.events)


def test_scan_limits() -> None:
    assert scan(PDF).kind == "pdf"
    assert scan(b"\x89PNG\r\n\x1a\n...").kind == "png"
    with pytest.raises(FileRejectedError, match="too_large"):
        scan(b"%PDF-" + b"0" * (10 * 1024 * 1024))


async def test_check_action(mk, submit_yaml) -> None:
    make, minter = mk

    def add_check(d: dict) -> None:
        d["steps"].insert(
            3, {"id": "agree", "action": "check", "locator": {"label": "I agree to the terms"}}
        )

    y = _skill(submit_yaml, add_check)
    d = FakeDriver(texts=TEXTS)
    eng, ch, _, _ = make(y, {"service_number": SN, "request_type": "meter_check"}, d)
    _auto_confirm(ch, minter)
    assert (await eng.run()).outcome == "succeeded"
    assert ("check", d.calls[3][1], None) in d.calls


# ---- guardian_required on a write step (token tests per CLAUDE.md) ---------------------
def _guardian_write(d: dict) -> None:
    d["steps"][4]["guardian_required"] = True


async def test_guardian_required_write_blocks_with_user_token_only(mk, submit_yaml) -> None:
    make, minter = mk
    y = _skill(submit_yaml, _guardian_write)
    eng, ch, _, _ = make(
        y, {"service_number": SN, "request_type": "meter_check"}, FakeDriver(texts=TEXTS)
    )
    _auto_confirm(ch, minter, kinds=("user",))
    res = await eng.run()
    assert res.outcome == "blocked" and "guardian" in (res.reason or "")
    assert "guardian.pending" in ch.types()


async def test_guardian_required_write_succeeds_with_both(mk, submit_yaml) -> None:
    make, minter = mk
    y = _skill(submit_yaml, _guardian_write)
    eng, ch, _, _ = make(
        y, {"service_number": SN, "request_type": "meter_check"}, FakeDriver(texts=TEXTS)
    )
    _auto_confirm(ch, minter, kinds=("user", "guardian"))
    res = await eng.run()
    assert res.outcome == "succeeded"
    assert res.actions[4].confirmed_by == ["user", "guardian"]


async def test_guardian_required_write_rejects_wrong_values(mk, submit_yaml) -> None:
    make, minter = mk
    y = _skill(submit_yaml, _guardian_write)
    eng, ch, _, _ = make(
        y, {"service_number": SN, "request_type": "meter_check"}, FakeDriver(texts=TEXTS)
    )
    _auto_confirm(ch, minter, kinds=("user", "guardian"), values_hash="0" * 64)
    assert (await eng.run()).outcome == "blocked"


async def test_guardian_required_write_replay_rejected(mk, submit_yaml) -> None:
    make, minter = mk
    y = _skill(submit_yaml, _guardian_write)
    kept: list = []
    eng, ch, _, _ = make(
        y, {"service_number": SN, "request_type": "meter_check"}, FakeDriver(texts=TEXTS)
    )
    _auto_confirm(ch, minter, kinds=("user", "guardian"), keep=kept)
    assert (await eng.run()).outcome == "succeeded"
    eng2, ch2, _, _ = make(
        y, {"service_number": SN, "request_type": "meter_check"}, FakeDriver(texts=TEXTS)
    )
    eng2.cfg = eng.cfg  # same nonce store
    ch2.on_pending = lambda run, step, rec: (
        ch2.tokens.__setitem__((run, step), kept[0])
        if rec.get("kind") == "confirm"
        else ch2.secrets.__setitem__((run, step), PIN)
    )
    assert (await eng2.run()).outcome == "blocked"
