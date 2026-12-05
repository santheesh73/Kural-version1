"""Dialog: one question at a time, saved-profile offer (last 4 only), low-confidence
yes/no with the top-2 guesses, rephrase, retries, stop, and invalid values re-asked."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from kural.contracts.planner import PlannerProposal
from kural.contracts.skill import Skill
from kural.core.errors import PlannerValidationError
from kural.dialog.engine import MAX_RETRIES, Context, Dialog, DialogState
from kural.planner.llm import FakeLLM
from kural.planner.planner import KeywordPlanner, LLMPlanner
from kural.skills.catalog import to_catalog

ROOT = Path(__file__).resolve().parents[2]
BILL, SUBMIT = "practice_bill_status", "practice_submit_request"


@pytest.fixture
def catalog() -> Any:
    return to_catalog(
        Skill.model_validate(yaml.safe_load(p.read_text()))
        for p in sorted((ROOT / "skills/practice").glob("*.yaml"))
    )


class Scripted:
    """Planner returning queued proposals (or raising), to drive the dialog."""

    def __init__(self, *proposals: PlannerProposal | Exception | None) -> None:
        self.queue = list(proposals)
        self.seen: list[str] = []

    async def propose(self, utterance: str, catalog: Any) -> PlannerProposal | None:
        self.seen.append(utterance)
        p = self.queue.pop(0)
        if isinstance(p, Exception):
            raise p
        return p

    async def choose(self, answer: str, entry: Any, slot: str) -> str | None:
        return await KeywordPlanner().choose(answer, entry, slot)


def _p(skill: str, conf: float = 0.9, alt: str | None = None, **slots: str) -> PlannerProposal:
    return PlannerProposal(skill_id=skill, slots=slots, confidence=conf, alternative=alt)


def _dialog(catalog: Any, planner: Any, saved: dict[str, str] | None = None) -> Dialog:
    return Dialog(Context(catalog, planner, saved or {}))


async def _turns(d: Dialog, first: str, *answers: str) -> Any:
    out = await d.begin(first, "en")
    for a in answers:
        assert out.state is not None, out
        out = await d.reply(DialogState.model_validate_json(out.state.model_dump_json()), a)
    return out


async def test_confident_with_saved_value_offers_last4_then_starts(catalog: Any) -> None:
    d = _dialog(catalog, Scripted(_p(BILL)), {"service_number": "9012"})
    out = await d.begin("my bill", "en")
    assert out.status == "needs_input" and out.state is not None
    assert out.state.expect == "profile_offer"
    assert out.say is not None and "ending 9 0 1 2" in out.say.en and "9 0 1 2" in out.say.ta
    out = await d.reply(out.state, "yes")
    # Accepted saved value: the run gets no slot; the executor reads the profile.
    assert out.status == "started" and out.run_slots == {} and out.skill_id == BILL


async def test_declined_saved_value_asks_and_validates(catalog: Any) -> None:
    d = _dialog(catalog, Scripted(_p(BILL)), {"service_number": "9012"})
    out = await _turns(d, "my bill", "no")
    assert out.state.expect == "slot" and out.say.en == "What is your 12-digit service number?"
    bad = await d.reply(out.state, "12345")
    assert bad.status == "needs_input" and bad.say.en.startswith("That didn't sound right.")
    ok = await d.reply(bad.state, "1234 5678 9012")
    assert ok.status == "started" and ok.run_slots == {"service_number": "123456789012"}


async def test_number_instead_of_yes_is_taken_as_the_answer(catalog: Any) -> None:
    d = _dialog(catalog, Scripted(_p(BILL)), {"service_number": "9012"})
    out = await _turns(d, "my bill", "it is 1111 2222 3333")
    assert out.status == "started" and out.run_slots == {"service_number": "111122223333"}


async def test_no_saved_value_asks_directly(catalog: Any) -> None:
    out = await _turns(_dialog(catalog, Scripted(_p(BILL))), "my bill")
    assert out.state.expect == "slot"


async def test_one_question_at_a_time_in_skill_order(catalog: Any) -> None:
    d = _dialog(catalog, Scripted(_p(SUBMIT)), {"service_number": "9012"})
    out = await d.begin("submit a request", "en")
    assert out.state.slot == "service_number" and out.state.expect == "profile_offer"
    out = await d.reply(out.state, "ஆம்")
    assert out.state.slot == "request_type" and out.state.expect == "slot"
    assert out.say.ta.startswith("எந்த வகை கோரிக்கை")
    out = await d.reply(out.state, "the meter one")
    assert out.status == "started" and out.run_slots == {"request_type": "meter_check"}


async def test_slots_given_up_front_are_not_asked(catalog: Any) -> None:
    p = _p(SUBMIT, request_type="name_change", service_number="123456789012")
    out = await _dialog(catalog, Scripted(p), {"service_number": "9012"}).begin("x", "en")
    assert out.status == "started"
    assert out.run_slots == {"request_type": "name_change", "service_number": "123456789012"}


async def test_invalid_upfront_value_is_dropped_and_asked(catalog: Any) -> None:
    out = await _dialog(catalog, Scripted(_p(BILL, service_number="12"))).begin("x", "en")
    assert out.state.expect == "slot" and out.state.slots == {}


async def test_middling_confidence_offers_top_two(catalog: Any) -> None:
    d = _dialog(catalog, Scripted(_p(SUBMIT, 0.6, alt=BILL, request_type="meter_check")))
    out = await d.begin("meter thing", "en")
    assert out.state.expect == "confirm_skill"
    assert "Submit service request (practice)" in out.say.en
    assert "சேவை கோரிக்கை" in out.say.ta
    out = await d.reply(out.state, "no")
    assert out.state.candidates == [BILL] and out.state.candidate_slots == {}
    assert "Electricity bill status (practice)" in out.say.en
    out = await d.reply(out.state, "yes")
    assert out.state.skill_id == BILL and out.state.expect == "slot"


async def test_yes_to_first_guess_keeps_its_slots(catalog: Any) -> None:
    d = _dialog(catalog, Scripted(_p(SUBMIT, 0.6, request_type="meter_check")))
    out = await _turns(d, "meter thing", "yes")
    assert out.state.slots == {"request_type": "meter_check"}


async def test_low_yes_confidence_is_not_a_yes(catalog: Any) -> None:
    d = _dialog(catalog, Scripted(_p(SUBMIT, 0.6), None))
    out = await d.begin("meter thing", "en")
    out = await d.reply(out.state, "yes", confidence=0.3)
    # Unclear -> treated as a restatement; the planner can't place it -> rephrase.
    assert out.state.expect == "rephrase"


async def test_low_confidence_asks_to_rephrase_once_then_gives_up(catalog: Any) -> None:
    sp = Scripted(_p(BILL, 0.2), None)
    out = await _dialog(catalog, sp).begin("hmm", "en")
    assert out.state.expect == "rephrase" and "another way" in out.say.en
    out = await _dialog(catalog, sp).reply(out.state, "still hmm")
    assert out.status == "no_match" and out.state is None


async def test_rephrase_then_success(catalog: Any) -> None:
    sp = Scripted(None, _p(BILL))
    d = _dialog(catalog, sp, {"service_number": "9012"})
    out = await _turns(d, "hmm", "my electricity bill", "yes")
    assert out.status == "started"


async def test_invalid_model_output_is_a_rephrase_not_a_fix(catalog: Any) -> None:
    d = _dialog(catalog, LLMPlanner(FakeLLM({"skill_id": "pay_now"})))
    out = await d.begin("pay it", "en")
    assert out.state.expect == "rephrase"


async def test_stop_ends_the_conversation(catalog: Any) -> None:
    d = _dialog(catalog, Scripted(_p(BILL)))
    assert (await d.begin("stop", "en")).status == "cancelled"
    out = await d.begin("my bill", "en")
    out = await d.reply(out.state, "நிறுத்து")
    assert out.status == "cancelled" and out.state is None


async def test_silence_and_bad_answers_are_bounded(catalog: Any) -> None:
    d = _dialog(catalog, Scripted(_p(BILL)), {"service_number": "9012"})
    out = await d.begin("my bill", "en")
    for _ in range(MAX_RETRIES - 1):
        out = await d.reply(out.state, "", silence=True)
        assert out.status == "needs_input" and out.say.en.startswith("I didn't hear")
    out = await d.reply(out.state, "", silence=True)
    assert out.status == "no_match"


async def test_unclear_profile_offer_asks_yes_no(catalog: Any) -> None:
    d = _dialog(catalog, Scripted(_p(BILL)), {"service_number": "9012"})
    out = await _turns(d, "my bill", "maybe")
    assert out.state.expect == "profile_offer" and "yes or no" in out.say.en


async def test_conversation_length_is_capped(catalog: Any) -> None:
    d = _dialog(catalog, Scripted(_p(BILL)))
    out = await d.begin("my bill", "en")
    state = out.state
    state.turns = 12
    assert (await d.reply(state, "1")).status == "no_match"


async def test_utterance_is_normalised_before_planning(catalog: Any) -> None:
    sp = Scripted(_p(BILL))
    await _dialog(catalog, sp).begin("my bill one two three four", "en")
    assert sp.seen == ["my bill 1234"]


async def test_choice_answer_validation_error_reasks(catalog: Any) -> None:
    class BadChoose(Scripted):
        async def choose(self, answer: str, entry: Any, slot: str) -> str | None:
            raise PlannerValidationError("x")

    d = _dialog(catalog, BadChoose(_p(SUBMIT, service_number="123456789012")))
    out = await _turns(d, "request", "whatever")
    assert out.status == "needs_input" and out.state.slot == "request_type"
