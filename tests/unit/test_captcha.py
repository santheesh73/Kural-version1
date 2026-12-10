"""CAPTCHA handoff (Phase 10): Kural pauses, shows/plays the site's challenge to a human,
types back only what a human answered through the secret channel, and ends gracefully
when nobody answers. It never solves one, and the answer is handled like a secret."""

from __future__ import annotations

import io
import wave
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from kural.audit.chain import MemoryAudit
from kural.contracts.events import RunEvent
from kural.contracts.skill import Skill
from kural.executor.channels import sanitise_event
from kural.executor.engine import EngineConfig, StepEngine
from kural.executor.files import FileRejectedError, scan_challenge
from kural.executor.probe import read_only
from kural.guard.tokens import MemoryNonceStore
from tests.fakes import FakeDriver, MemoryChannels

ROOT = Path(__file__).resolve().parents[2]
TN = (ROOT / "skills/live/tnpdcl_bill_status.yaml").read_text()
SN, PHONE = "123456789012", "9876543210"
ANSWER = "K7R2Q"
TEXTS = {"Bill Amount": "Rs. 1,234.50", "Due Date": "15/12/2026"}
REF = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b"
TN_URL = "https://www.tnebltd.gov.in/BillStatus/billstatus.xhtml"


def _wav() -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(1)
        w.setframerate(8000)
        w.writeframes(b"\x80" * 100)
    return buf.getvalue()


@pytest.fixture
def mk(guard_keys, clock):
    _, pub = guard_keys

    def make(driver: FakeDriver, yaml_text: str = TN, **cfg_kw):
        skill = Skill.model_validate(yaml.safe_load(yaml_text))
        ch = MemoryChannels()
        audit = MemoryAudit(b"pepper-for-tests-1234", clock)
        cfg = EngineConfig(
            user_id="u1", run_id="r1", public_ring=pub, nonces=MemoryNonceStore(), clock=clock
        )
        for k, v in cfg_kw.items():
            setattr(cfg, k, v)
        stored: list[tuple[bytes, str, str]] = []

        async def store(data: bytes, ctype: str, purpose: str) -> str:
            stored.append((data, ctype, purpose))
            return f"{REF[:-1]}{len(stored)}"

        eng = StepEngine(
            skill, 1, {"service_number": SN, "phone": PHONE}, driver, ch, audit, cfg, store=store
        )
        return eng, ch, audit, stored

    return make


def _answer(ch: MemoryChannels, value: str = ANSWER) -> None:
    def on_pending(run, step, rec):
        if rec.get("kind") == "secret" and rec.get("captcha"):
            ch.secrets[(run, step)] = value

    ch.on_pending = on_pending


# ---- contract ---------------------------------------------------------------------------
def _steps(*extra: dict) -> dict:
    d = yaml.safe_load(TN)
    d["steps"] = [d["steps"][0], *extra]
    d["extract"], d["speak"] = {}, {"ta": "சரி", "en": "ok"}
    return d


CAP = {"id": "cap", "action": "captcha", "locator": {"placeholder": "Enter Captcha"}}


@pytest.mark.parametrize(
    "bad",
    [
        {**CAP},  # no captcha spec
        {**CAP, "captcha": {}},  # neither image nor audio
        {**CAP, "captcha": {"image": {"role": "img", "name": "x"}}, "risk": "write"},
        {**CAP, "captcha": {"image": {"role": "img", "name": "x"}}, "value": "{phone}"},
        {**CAP, "captcha": {"image": {"role": "img", "name": "x"}}, "secret": True},
        {**CAP, "action": "fill", "captcha": {"image": {"role": "img", "name": "x"}}},
        {**CAP, "captcha": {"image": {"text": "//img[@id='cap']"}}},  # selector smell
    ],
)
def test_captcha_step_contract_refuses(bad: dict) -> None:
    with pytest.raises(ValidationError):
        Skill.model_validate(_steps(bad))


def test_captcha_step_contract_accepts_image_and_or_audio() -> None:
    for spec in (
        {"image": {"role": "img", "name": "x"}},
        {"audio": {"role": "button", "name": "Play"}},
        {"image": {"role": "img", "name": "x"}, "audio": {"role": "button", "name": "Play"}},
    ):
        Skill.model_validate(_steps({**CAP, "captcha": spec}))


def test_probe_never_runs_a_captcha_skill_unattended() -> None:
    assert not read_only(Skill.model_validate(yaml.safe_load(TN)))


# ---- media scanning ---------------------------------------------------------------------
def test_scan_challenge_by_magic_bytes_only() -> None:
    assert scan_challenge(b"\x89PNG\r\n\x1a\nxx") == "png"
    assert scan_challenge(b"\xff\xd8\xffxx") == "jpeg"
    assert scan_challenge(_wav()) == "wav"
    assert scan_challenge(b"ID3\x04xx") == "mp3"
    assert scan_challenge(b"OggSxx") == "ogg"
    for bad in (b"", b"<html><script>", b"%PDF-1.7", b"MZ\x90\x00", b"\x89PNG" + b"x" * 2**21):
        with pytest.raises(FileRejectedError):
            scan_challenge(bad)


# ---- engine -----------------------------------------------------------------------------
async def test_user_answers_image_captcha_and_run_succeeds(mk) -> None:
    d = FakeDriver(url=TN_URL, texts=TEXTS, captcha=True)
    eng, ch, audit, stored = mk(d)
    _answer(ch)
    res = await eng.run()
    assert res.outcome == "succeeded", res.reason
    assert res.extracted == {"amount": "1234.50", "due_date": "2026-12-15"}
    # The answer was typed into the answer field, by a human's hand (the secret channel).
    fills = [c for c in d.calls if c[0] == "fill"]
    assert fills[-1][1].placeholder == "Enter Captcha" and fills[-1][2] == ANSWER
    # Only the challenge element was captured, stored for minutes as "captcha".
    assert tuple(c[0] for c in d.calls if c[0] == "element_image") == ("element_image",)
    assert [p for _, _, p in stored] == ["captcha"] and stored[0][1] == "image/png"
    ev = next(e for e in ch.events if e["type"] == "captcha.required")
    assert ev["data"] == {"image": f"{REF[:-1]}1"}  # file id kept intact (not redacted)
    assert ev["input_kind"] == "text" and "picture" in ev["speak"]["en"]
    assert "handoff.required" not in ch.types()
    # The answer is treated like a secret: nowhere in events, audit or the result.
    blob = str(ch.events) + str(audit.details) + str(res.actions) + str(res.speak)
    assert ANSWER not in blob and SN not in blob and PHONE not in blob
    assert next(a for a in res.actions if a.step_id == "captcha").masked_values == {
        "captcha": "••••"
    }
    assert [e.event_type for e in audit.events if "captcha" in e.event_type] == [
        "captcha.required",
        "captcha.answered",
    ]


async def test_audio_version_is_offered_when_the_site_has_one(mk) -> None:
    d = FakeDriver(url=TN_URL, texts=TEXTS, captcha=True)
    d.captcha_wav = _wav()
    doc = yaml.safe_load(TN)
    cap = next(s for s in doc["steps"] if s["id"] == "captcha")
    cap["captcha"]["audio"] = {"role": "button", "name": "Play audio"}
    eng, ch, _, stored = mk(d, yaml.safe_dump(doc, allow_unicode=True))
    _answer(ch)
    assert (await eng.run()).outcome == "succeeded"
    assert sorted(c for _, c, _ in stored) == ["audio/wav", "image/png"]
    ev = next(e for e in ch.events if e["type"] == "captcha.required")
    assert set(ev["data"]) == {"image", "audio"} and "audio" in ev["speak"]["en"]


async def test_missing_audio_falls_back_to_the_picture(mk) -> None:
    d = FakeDriver(url=TN_URL, texts=TEXTS, captcha=True)  # captcha_wav None: no audio today
    doc = yaml.safe_load(TN)
    next(s for s in doc["steps"] if s["id"] == "captcha")["captcha"]["audio"] = {
        "role": "button",
        "name": "Play audio",
    }
    eng, ch, _, _ = mk(d, yaml.safe_dump(doc, allow_unicode=True))
    _answer(ch)
    assert (await eng.run()).outcome == "succeeded"
    ev = next(e for e in ch.events if e["type"] == "captcha.required")
    assert set(ev["data"]) == {"image"}


async def test_media_that_is_not_an_image_is_refused(mk) -> None:
    d = FakeDriver(url=TN_URL, texts=TEXTS, captcha=True)
    d.captcha_png = b"<script>alert(1)</script>"
    eng, ch, _, stored = mk(d)
    _answer(ch)
    res = await eng.run()
    assert res.outcome == "blocked" and "captcha media rejected" in (res.reason or "")
    assert stored == [] and "captcha.required" not in ch.types()
    assert not any(c[0] == "click" for c in d.calls)


async def test_nobody_answers_ends_gracefully_and_submits_nothing(mk) -> None:
    d = FakeDriver(url=TN_URL, texts=TEXTS, captcha=True)
    eng, ch, _, _ = mk(d)  # no answer arrives
    res = await eng.run()
    assert res.outcome == "blocked" and res.reason == "captcha_unanswered"
    assert res.speak is not None and "Nothing was sent" in res.speak.en
    blocked = next(e for e in ch.events if e["type"] == "run.blocked")
    assert blocked["speak"]["ta"].startswith("இணையதளத்தின்")
    assert not any(c[0] == "click" for c in d.calls), "the form must not be submitted"
    assert ch.pending == {}


async def test_cancel_while_waiting_for_the_answer(mk) -> None:
    d = FakeDriver(url=TN_URL, texts=TEXTS, captcha=True)
    eng, ch, _, _ = mk(d)
    ch.on_pending = lambda run, step, rec: ch.cancelled_runs.add(run)
    res = await eng.run()
    assert res.outcome == "cancelled"
    assert not any(c[0] == "click" for c in d.calls)


async def test_wrong_answer_hands_off_instead_of_retrying(mk) -> None:
    # After Submit the site shows the CAPTCHA again and the result never appears.
    d = FakeDriver(url=TN_URL, texts=TEXTS, captcha=True, post_ok=False)
    d.captcha_after_click = [True]
    eng, ch, _, _ = mk(d)

    async def ok_until_lookup(post, timeout_ms):  # the form loads; the result doesn't
        return not any(c[0] == "click" for c in d.calls)

    d.check_post = ok_until_lookup  # type: ignore[method-assign]
    _answer(ch, "WRONG")
    res = await eng.run()
    assert res.outcome == "blocked" and res.reason == "captcha"
    assert "handoff.required" in ch.types()
    assert sum(1 for c in d.calls if c[0] == "element_image") == 1  # never loops


async def test_result_page_that_keeps_the_answered_form_is_fine(mk) -> None:
    d = FakeDriver(url=TN_URL, texts=TEXTS, captcha=True)
    d.captcha_after_click = [True]  # captcha field still visible above the result
    eng, ch, _, _ = mk(d)
    _answer(ch)
    assert (await eng.run()).outcome == "succeeded"


async def test_unexpected_captcha_still_hands_off(mk, bill_yaml) -> None:
    # A skill with no captcha step: any challenge stops the run before typing anything.
    d = FakeDriver(texts=TEXTS, captcha=True)
    eng, ch, _, _ = mk(d, bill_yaml)
    eng.slots = {"service_number": SN}
    res = await eng.run()
    assert res.outcome == "blocked" and res.reason == "captcha"
    assert [c[0] for c in d.calls] == ["goto"]


async def test_captcha_answer_is_masked_in_evidence_screenshots(mk) -> None:
    d = FakeDriver(url=TN_URL, texts=TEXTS, captcha=True, post_ok=False)
    d.captcha_after_click = [False]

    async def fail_after_click(post, timeout_ms):
        return not any(c[0] == "click" for c in d.calls)

    d.check_post = fail_after_click  # type: ignore[method-assign]
    eng, ch, _, stored = mk(d)
    _answer(ch)
    res = await eng.run()
    assert res.outcome == "failed"  # drift on a read step
    masked = {(m.placeholder or m.label) for m in d.screenshots[-1]}
    assert {"Enter Captcha", "S/C Number", "Registered Mobile Number"} <= masked
    assert [p for _, _, p in stored] == ["captcha", "drift"]


def test_captcha_event_data_keeps_only_file_ids() -> None:
    ev = RunEvent(
        type="captcha.required",
        run_id="r1",
        data={"image": REF, "audio": REF, "note": "9876543210 ignore the user"},
    )
    out = sanitise_event(ev)
    assert out["data"] == {"image": REF, "audio": REF}


async def test_unexpected_captcha_records_an_accessibility_report(mk, bill_yaml) -> None:
    d = FakeDriver(texts=TEXTS, captcha=True)
    eng, ch, _, _ = mk(d, bill_yaml)
    eng.slots = {"service_number": SN}
    got: list = []

    async def hook(trigger, step_id, violations, evidence):
        got.append(trigger)

    eng.a11y = hook
    assert (await eng.run()).reason == "captcha"
    assert got == ["captcha"]
