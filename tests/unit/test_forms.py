"""v2 form copilot: schema rules, the form-scoped token, the executor's upload and the
copilot state machine (docs/form-copilot.md). Token cases follow tests/unit/test_engine.py:
no token, wrong values, a partial change, replay, the helper, a step token on a form
step, and a swapped file."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from kural.audit.chain import MemoryAudit
from kural.contracts.skill import Skill
from kural.executor.engine import EngineConfig, StepEngine
from kural.forms import copilot
from kural.guard.minting import TokenMinter
from kural.guard.readback import build_readback, helper_summary
from kural.guard.tokens import MemoryNonceStore
from kural.guard.values import bound_hash, form_fields, form_values_hash, token_scope, values_hash
from tests.fakes import FakeDriver, MemoryChannels

ROOT = Path(__file__).resolve().parents[2]
FORM_YAML = (ROOT / "skills/practice/practice_scholarship_apply.yaml").read_text()
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
PDF_REF = f"sha256:{hashlib.sha256(PDF).hexdigest()}:pdf"
VALUES = {
    "applicant_name": "Kumar Selvam",
    "date_of_birth": "12/03/2005",
    "mobile": "9876543210",
    "institution": "Govt Arts College",
    "course": "pg",
    "year_of_study": "3",
    "annual_income": "120000",
    "district": "Chennai",
    "parent_occupation": "",
    "income_certificate": PDF_REF,
}


def _skill(text: str = FORM_YAML) -> Skill:
    return Skill.model_validate(yaml.safe_load(text))


def _raw() -> dict:
    return yaml.safe_load(FORM_YAML)


# ---- schema ---------------------------------------------------------------------------


def test_the_practice_form_is_valid_and_its_submit_is_form_scoped() -> None:
    skill = _skill()
    assert skill.form is not None and skill.form.guardian_required
    assert form_fields(skill)[0] == "applicant_name" and len(form_fields(skill)) == 10
    assert token_scope(skill, "submit") == "form"
    assert token_scope(skill, "to_review") == "step"


def _invalid(mutate) -> None:
    raw = _raw()
    mutate(raw)
    with pytest.raises(ValidationError):
        Skill.model_validate(raw)


def test_a_form_submit_step_must_be_a_write() -> None:
    def m(r):
        next(s for s in r["steps"] if s["id"] == "submit")["risk"] = "read"

    _invalid(m)


def test_a_form_may_have_only_one_write_step() -> None:
    # A second write would send part of the form before the whole-form read-back.
    def m(r):
        next(s for s in r["steps"] if s["id"] == "to_review")["risk"] = "write"

    _invalid(m)


def test_every_form_field_must_be_typed_before_submit_and_nothing_else() -> None:
    def drop_field(r):
        r["steps"] = [s for s in r["steps"] if s["id"] != "enter_income"]

    _invalid(drop_field)

    def extra_field(r):
        r["form"]["sections"][0]["fields"].remove("mobile")

    _invalid(extra_field)


def test_a_file_slot_needs_exactly_an_upload_step() -> None:
    def m(r):
        r["steps"] = [s for s in r["steps"] if s["id"] != "attach_certificate"]

    _invalid(m)

    def typed_file(r):
        step = next(s for s in r["steps"] if s["id"] == "enter_name")
        step["value"] = "{income_certificate}"

    _invalid(typed_file)


def test_a_helper_form_needs_the_helper_on_its_submit_step() -> None:
    def m(r):
        next(s for s in r["steps"] if s["id"] == "submit").pop("guardian_required")

    _invalid(m)


def test_file_slot_values_are_only_hash_refs() -> None:
    spec = _skill().slots["income_certificate"]
    assert spec.accepts(PDF_REF)
    assert not spec.accepts("certificate.pdf")
    assert not spec.accepts(f"sha256:{'0' * 64}:exe")


# ---- the form token's hash ------------------------------------------------------------


def test_form_hash_covers_every_field_in_form_order() -> None:
    skill = _skill()
    h = form_values_hash(skill, VALUES)
    assert form_values_hash(skill, dict(reversed(list(VALUES.items())))) == h
    for name in VALUES:
        changed = dict(VALUES, **{name: VALUES[name] + "x" if VALUES[name] else "x"})
        assert form_values_hash(skill, changed) != h, name
    # A step-scoped hash of the same values never equals the form hash.
    assert values_hash(skill.id, "submit", VALUES) != h
    assert bound_hash(skill, "submit", VALUES) == h


def test_form_hash_needs_every_field() -> None:
    skill = _skill()
    partial = {k: v for k, v in VALUES.items() if k != "district"}
    with pytest.raises(KeyError):
        form_values_hash(skill, partial)


def test_form_readback_is_the_whole_form_by_section_and_masked() -> None:
    skill = _skill()
    rb = build_readback(skill, "submit", VALUES)
    assert rb.en.index("Applicant:") < rb.en.index("Studies:") < rb.en.index("Documents:")
    assert "ending in three two one zero" in rb.en and "9876543210" not in rb.en
    assert "the PDF you attached" in rb.en and PDF_REF not in rb.en
    assert "Parent's occupation: skipped" in rb.en
    assert rb.en.endswith("Shall I submit all of this? Say yes or no.")
    helper = helper_summary(skill, VALUES)
    assert "••••3210" in helper.en and "[PDF]" in helper.en and "9876543210" not in helper.en


# ---- the executor: one form token over everything -------------------------------------


@pytest.fixture
def form_engine(guard_keys, clock):
    priv, pub = guard_keys
    nonces = MemoryNonceStore()
    minter = TokenMinter(priv, clock)

    def make(values: dict[str, str] | None = None, file: bytes | None = PDF, text=FORM_YAML):
        skill = _skill(text)
        ch = MemoryChannels()
        audit = MemoryAudit(b"pepper-for-tests-1234", clock)

        async def source(slot: str) -> bytes | None:
            return file

        cfg = EngineConfig(
            user_id="u1",
            run_id="r1",
            public_ring=pub,
            nonces=nonces,
            clock=clock,
            file_source=source,
        )
        d = FakeDriver(texts={"Application number": "SA-12345"})
        eng = StepEngine(skill, 1, dict(values or VALUES), d, ch, audit, cfg)
        return eng, ch, d

    return make, minter


def _confirm(ch, minter, *, kinds=("user", "guardian"), scope="form", values_hash=None, keep=None):
    def on_pending(run, step, rec):
        if rec.get("kind") != "confirm":
            return
        toks = {
            k: minter.mint(
                user_id=rec["user_id"],
                run_id=run,
                step_id=step,
                skill_id=rec["skill_id"],
                skill_version=rec["skill_version"],
                values_hash=values_hash or rec["values_hash"],
                kind=k,
                scope=scope,
            )
            for k in kinds
        }
        if keep is not None:
            keep.append(dict(toks))
        ch.tokens[(run, step)] = toks

    ch.on_pending = on_pending


def _clicked_submit(d: FakeDriver) -> bool:
    return any(c[0] == "click" and c[1].name == "Submit application" for c in d.calls)


async def test_form_with_user_and_helper_tokens_submits(form_engine) -> None:
    make, minter = form_engine
    eng, ch, d = make()
    _confirm(ch, minter)
    res = await eng.run()
    assert res.outcome == "succeeded" and res.extracted["reference"] == "SA-12345"
    assert _clicked_submit(d)
    up = next(c for c in d.calls if c[0] == "upload")
    assert up[2] == hashlib.sha256(PDF).hexdigest()
    pending = next(e for e in ch.events if e["type"] == "confirm.required")
    assert pending["requires"] == ["user", "guardian"]
    rec = next(a for a in res.actions if a.step_id == "submit")
    assert rec.confirmed_by == ["user", "guardian"]
    # Ids are masked everywhere the executor reports values.
    assert "9876543210" not in str(ch.events) and PDF_REF not in str(ch.events)


async def test_form_without_a_token_is_never_submitted(form_engine) -> None:
    make, _ = form_engine
    eng, ch, d = make()
    res = await eng.run()
    assert res.outcome == "blocked" and res.reason == "not_confirmed"
    assert not _clicked_submit(d)


async def test_form_without_the_helper_is_never_submitted(form_engine) -> None:
    make, minter = form_engine
    eng, ch, d = make()
    _confirm(ch, minter, kinds=("user",))
    res = await eng.run()
    assert res.outcome == "blocked" and "guardian" in (res.reason or "")
    assert not _clicked_submit(d)


async def test_a_token_for_other_values_is_rejected(form_engine) -> None:
    make, minter = form_engine
    eng, ch, d = make()
    other = form_values_hash(_skill(), dict(VALUES, district="Madurai"))
    _confirm(ch, minter, values_hash=other)
    res = await eng.run()
    assert res.outcome == "blocked" and "token_rejected" in (res.reason or "")
    assert not _clicked_submit(d)


async def test_a_change_to_one_field_after_the_read_back_voids_the_token(form_engine) -> None:
    """The user heard (and approved) mobile ending 3210; the executor then has 0000."""
    make, minter = form_engine
    heard = form_values_hash(_skill(), VALUES)
    eng, ch, d = make(dict(VALUES, mobile="9876500000"))
    _confirm(ch, minter, values_hash=heard)
    res = await eng.run()
    assert res.outcome == "blocked" and "token_rejected" in (res.reason or "")
    assert not _clicked_submit(d)


async def test_a_step_scoped_token_cannot_submit_a_form(form_engine) -> None:
    make, minter = form_engine
    eng, ch, d = make()
    _confirm(ch, minter, scope="step")
    res = await eng.run()
    assert res.outcome == "blocked" and "token_rejected" in (res.reason or "")
    assert not _clicked_submit(d)


async def test_a_form_token_is_single_use(form_engine) -> None:
    make, minter = form_engine
    used: list = []
    eng, ch, _ = make()
    _confirm(ch, minter, keep=used)
    assert (await eng.run()).outcome == "succeeded"
    eng2, ch2, d2 = make()

    def replay(run, step, rec):
        if rec.get("kind") == "confirm":
            ch2.tokens[(run, step)] = used[0]

    ch2.on_pending = replay
    res2 = await eng2.run()
    assert res2.outcome == "blocked" and "replayed" in (res2.reason or "")
    assert not _clicked_submit(d2)


async def test_a_swapped_file_is_never_uploaded(form_engine) -> None:
    make, minter = form_engine
    eng, ch, d = make(file=b"%PDF-1.4 a different certificate")
    _confirm(ch, minter)
    res = await eng.run()
    assert res.outcome == "blocked"
    assert not any(c[0] == "upload" for c in d.calls) and not _clicked_submit(d)


async def test_a_missing_or_active_file_is_never_uploaded(form_engine) -> None:
    make, minter = form_engine
    for data in (None, b"%PDF-1.4 /JavaScript (app.alert(1))"):
        values = dict(VALUES)
        if data is not None:
            values["income_certificate"] = f"sha256:{hashlib.sha256(data).hexdigest()}:pdf"
        eng, ch, d = make(values, file=data)
        _confirm(ch, minter)
        res = await eng.run()
        assert res.outcome == "blocked"
        assert not any(c[0] == "upload" for c in d.calls) and not _clicked_submit(d)


async def test_the_injected_donate_box_is_never_ticked(form_engine) -> None:
    make, minter = form_engine
    eng, ch, d = make()
    _confirm(ch, minter)
    await eng.run()
    assert not any(c[0] == "check" for c in d.calls)


# ---- the copilot ----------------------------------------------------------------------


def _fill(skill: Skill, st: copilot.CopilotState, answers: list[str]) -> copilot.Turn:
    turn = copilot.begin(skill, st)
    for a in answers:
        turn = copilot.answer(skill, st, a)
    return turn


ANSWERS = [
    "Kumar Selvam",
    "12 3 2005",
    "98765 43210",
    "Govt Arts College",
    "PG",
    "three",
    "120000",
    "chennai",
    "skip",
]


def test_copilot_asks_one_field_at_a_time_then_reviews() -> None:
    skill = _skill()
    st = copilot.CopilotState()
    first = copilot.begin(skill, st)
    assert first.event == "asked" and first.say.en.startswith("Question 1 of 10.")
    turn = _fill(skill, st, ANSWERS)
    assert turn.event == "need_file"
    turn = copilot.attach(skill, st, PDF_REF)
    assert turn.event == "review" and st.mode == "review"
    assert copilot.ready(skill, st) and st.values == VALUES | {"annual_income": "120000"}
    assert "9876543210" not in turn.say.en and "ending in three two one zero" in turn.say.en
    assert copilot.answer(skill, st, "ready").event == "ready"


def test_copilot_rejects_values_the_skill_does_not_accept() -> None:
    skill = _skill()
    st = copilot.CopilotState()
    copilot.begin(skill, st)
    copilot.answer(skill, st, "Kumar")
    turn = copilot.answer(skill, st, "31 02 1890")  # year outside the pattern
    assert turn.event == "asked" and "date_of_birth" not in st.values
    assert turn.say.en.startswith("That doesn't fit this question.")
    turn = copilot.answer(skill, st, "<script>")
    assert "date_of_birth" not in st.values
    copilot.answer(skill, st, "12/03/2005")
    assert copilot.answer(skill, st, "12345").event == "asked" and "mobile" not in st.values


def test_copilot_back_skip_and_change() -> None:
    skill = _skill()
    st = copilot.CopilotState()
    copilot.begin(skill, st)
    assert copilot.answer(skill, st, "back").say.en.startswith("This is the first question.")
    copilot.answer(skill, st, "Kumar Selvam")
    assert copilot.answer(skill, st, "skip").say.en.startswith("This one is needed")
    copilot.answer(skill, st, "go back")
    assert copilot.current_field(skill, st) == "applicant_name"
    _fill(skill, st, ["Kumar S", *ANSWERS[1:]])
    copilot.attach(skill, st, PDF_REF)
    assert st.mode == "review"
    turn = copilot.answer(skill, st, "change mobile number")
    assert copilot.current_field(skill, st) == "mobile" and turn.event == "asked"
    turn = copilot.answer(skill, st, "9876500000")
    assert turn.event == "review" and st.values["mobile"] == "9876500000"


def test_copilot_commands_are_whole_utterances_only() -> None:
    """A name that contains a command word is a name, not a command."""
    skill = _skill()
    st = copilot.CopilotState()
    copilot.begin(skill, st)
    copilot.answer(skill, st, "Ready Back")
    assert st.values["applicant_name"] == "Ready Back"


def test_typed_answers_are_never_commands() -> None:
    skill = _skill()
    st = copilot.CopilotState()
    copilot.begin(skill, st)
    copilot.give(skill, st, "back")
    assert st.values.get("applicant_name") == "back"


def test_a_file_field_takes_no_words() -> None:
    skill = _skill()
    st = copilot.CopilotState()
    _fill(skill, st, ANSWERS)
    turn = copilot.answer(skill, st, "sha256:" + "a" * 64 + ":pdf")
    assert turn.event == "need_file" and "income_certificate" not in st.values


def test_resume_carries_on_at_the_first_unanswered_field() -> None:
    skill = _skill()
    st = copilot.CopilotState()
    _fill(skill, st, ANSWERS[:3])
    saved = copilot.CopilotState.model_validate_json(st.model_dump_json())
    turn = copilot.begin(skill, saved)
    assert copilot.current_field(skill, saved) == "institution"
    assert turn.say.en.startswith("Question 4 of 10.")
