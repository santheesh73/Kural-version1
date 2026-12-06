"""Phase 9 units: drift evidence masking, repair proposals (heuristic + closed-enum LLM),
the Forge compiler's refusals, the recorder's value-free capture, YAML locator swaps and
the probe's read-only rule."""

from __future__ import annotations

import pytest
import yaml

from kural.audit.chain import MemoryAudit
from kural.contracts.skill import Action, Locator, Skill
from kural.executor.engine import EngineConfig, StepEngine
from kural.executor.evidence import MAX_SNAPSHOT, mask_snapshot, url_path
from kural.executor.probe import read_only, with_locator
from kural.forge.compiler import ForgeError, Recording, compile_draft, validate_recording
from kural.forge.interfaces import CapturedStep
from kural.guard.tokens import MemoryNonceStore
from kural.planner.llm import FakeLLM
from kural.repair.queue import HeuristicProposer, LlmProposer, candidates
from kural.skills.edit import replace_locator
from kural.skills.loader import parse_skill
from scripts.forge_record import slot_name, to_step
from tests.fakes import FakeDriver, MemoryChannels
from tests.unit.test_engine import SN

SNAP = """- heading "Pay your bill" [level=1]
- text: Service number
- textbox "Service number": "123456789012"
- button "Check my bill"
- button "Cancel"
- link "Help"
- status "Amount due": "1234.50"
- paragraph: Ravi 9876543210
"""
OLD = Locator(role="button", name="Check bill")

# ------------------------------------------------------------------ evidence


def test_snapshot_masking_drops_values_typed_text_and_numbers() -> None:
    out = mask_snapshot(SNAP + '- link "Account 4821-5566"\n', ["4821-5566"])
    assert "123456789012" not in out and "1234.50" not in out and "9876543210" not in out
    assert "4821-5566" not in out
    assert 'textbox "Service number": [value]' in out
    assert 'button "Check my bill"' in out  # names (what repair needs) survive
    assert url_path("https://x.example/bill?sn=123456789012#t=abc") == "/bill"


def test_snapshot_is_capped() -> None:
    out = mask_snapshot('- button "x"\n' * 5000, [])
    assert len(out) <= MAX_SNAPSHOT + 20 and out.endswith("[truncated]")


async def test_drift_hands_masked_evidence_to_the_repair_queue(
    bill_yaml, guard_keys, clock
) -> None:
    _, pub = guard_keys
    d = FakeDriver(texts={}, post_ok=False, url="http://practice.kural.local:8081/bill?x=1")
    d.aria = SNAP.replace("123456789012", SN) + f'- paragraph "{SN}"\n'
    got: list[tuple[str, str, dict[str, object]]] = []

    async def repair(step_id: str, reason: str, evidence: dict[str, object]) -> None:
        got.append((step_id, reason, evidence))

    cfg = EngineConfig(
        user_id="u1", run_id="r1", public_ring=pub, nonces=MemoryNonceStore(), clock=clock
    )
    eng = StepEngine(
        Skill.model_validate(yaml.safe_load(bill_yaml)),
        1,
        {"service_number": SN},
        d,
        MemoryChannels(),
        MemoryAudit(b"pepper-for-tests-1234", clock),
        cfg,
        repair=repair,
    )
    await eng.run()
    assert got, "drift was not reported"
    _, reason, ev = got[0]
    assert reason == "postcondition_failed"
    assert SN not in str(ev) and ev["url_path"] == "/bill"


# ------------------------------------------------------------------ proposals


async def test_heuristic_picks_the_renamed_control_of_the_same_role() -> None:
    assert await HeuristicProposer().propose(OLD, "click", SNAP) == Locator(
        role="button", name="Check my bill"
    )
    # Field locators stay field locators.
    field = await HeuristicProposer().propose(Locator(label="Service no"), "fill", SNAP)
    assert field == Locator(label="Service number")
    # A placeholder-only field is found again by its placeholder (drift fuzzer finding:
    # a {label} locator never matches placeholder text).
    snap = '- textbox "Service Connection No."\n- button "Submit"\n'
    ph = await HeuristicProposer().propose(Locator(placeholder="S/C Number"), "fill", snap)
    assert ph is None  # too different: refused rather than guessed
    snap = '- textbox "S/C Number (12 digits)"\n- button "Submit"\n'
    ph = await HeuristicProposer().propose(Locator(placeholder="S/C Number"), "fill", snap)
    assert ph == Locator(placeholder="S/C Number (12 digits)")


async def test_heuristic_refuses_weak_or_tied_matches() -> None:
    assert await HeuristicProposer().propose(OLD, "click", '- button "Logout"\n') is None
    tie = '- button "Check bill A"\n- button "Check bill B"\n'
    assert await HeuristicProposer().propose(OLD, "click", tie) is None


async def test_injected_selector_names_never_become_locators() -> None:
    snap = '- button "css=#pay >> nth=0"\n- button "//button[@id=pay]"\n'
    assert await HeuristicProposer().propose(OLD, "click", snap) is None
    llm = FakeLLM({"index": 0})
    assert await LlmProposer(llm).propose(OLD, "click", snap) is None


async def test_llm_only_picks_an_index_from_a_closed_enum() -> None:
    llm = FakeLLM({"index": 0})
    assert await LlmProposer(llm).propose(OLD, "click", SNAP) == Locator(
        role="button", name="Check my bill"
    )
    tool = llm.tools[0]
    assert tool.parameters["properties"]["index"]["enum"] == [-1, 0, 1]  # buttons only
    assert tool.parameters["additionalProperties"] is False
    system, user = llm.prompts[0]
    assert "untrusted" in system
    # Only role+name candidates are shown: masked values and other roles are not.
    assert "Ravi" not in user and "Help" not in user and "1234.50" not in user


@pytest.mark.parametrize(
    "answer",
    [
        {"index": 7},
        {"index": -1},
        {"index": "0"},
        {"index": True},
        {"locator": {"text": "Pay now"}},
        "click the pay button",
        RuntimeError("provider down"),
    ],
)
async def test_llm_misbehaviour_yields_no_proposal(answer) -> None:
    assert await LlmProposer(FakeLLM(answer)).propose(OLD, "click", SNAP) is None


def test_candidates_skip_redacted_and_unnamed_nodes() -> None:
    c = candidates('- button "Pay [REDACTED]"\n- paragraph: x\n- link "Home"\n')
    assert [(x.role, x.name) for x in c] == [("link", "Home")]


# ------------------------------------------------------------------ YAML edits + probe rules


def test_replace_locator_swaps_step_and_matching_extract_and_revalidates(bill_yaml) -> None:
    out = replace_locator(
        bill_yaml, "read_amount", Locator(role="status", name="Total due"), version=2
    )
    s = parse_skill(out)
    assert s.version == 2 and s.step("read_amount").locator == Locator(
        role="status", name="Total due"
    )
    assert s.extract["amount"].locator == Locator(role="status", name="Total due")
    with pytest.raises(ValueError):
        replace_locator(bill_yaml, "read_amount", Locator.model_construct(text="#x"), version=2)


def test_probe_runs_only_read_only_skills(bill_yaml, submit_yaml) -> None:
    assert read_only(parse_skill(bill_yaml))
    assert not read_only(parse_skill(submit_yaml))
    s = with_locator(bill_yaml, "lookup", Locator(role="button", name="Look up"), 1)
    assert s.step("lookup").locator == Locator(role="button", name="Look up")


# ------------------------------------------------------------------ Forge


def _rec(steps: list[dict[str, object]]) -> Recording:
    return Recording.model_validate(
        {"start_url": "http://practice.kural.local:8081/bill", "steps": steps}
    )


GOOD = [
    {"action": "fill", "locator": {"label": "Service number"}, "value_template": "{sn}"},
    {"action": "fill", "locator": {"label": "PIN"}, "secret": True},
    {"action": "click", "locator": {"role": "button", "name": "Check bill"}},
    {"action": "extract", "locator": {"role": "status", "name": "Amount due"}},
]


def test_compiler_produces_a_valid_conservative_draft() -> None:
    text = compile_draft("practice_demo", 1, "Demo", _rec(GOOD))
    s = parse_skill(text)
    assert s.steps[0].action == Action.GOTO
    assert s.step("fill_sn").value == "{sn}" and "sn" in s.slots
    secret = [x for x in s.steps if x.secret]
    assert secret and secret[0].value is None and secret[0].risk == "write"
    assert s.step("click_3").risk == "write"  # clicks need a confirmation by default
    assert not any(x.risk == "irreversible" for x in s.steps)
    assert "TODO:" in text  # a human must finish it; publishing refuses TODOs
    assert "&id" not in text  # no YAML anchors for the reviewer to untangle


@pytest.mark.parametrize(
    ("steps", "why"),
    [
        ([{**GOOD[0], "value_template": "123456789012"}], "literal"),
        ([{**GOOD[0], "value_template": "{sn} {x}"}], "literal"),
        ([{"action": "fill", "locator": {"label": "x"}}], "placeholder"),
        ([{"action": "goto", "url": "https://evil.example/"}], "navigated"),
        ([{"action": "click"}], "semantic"),
        ([{**GOOD[1], "value_template": "{pin}"}], "secret"),
    ],
)
def test_compiler_refuses_unsafe_recordings(steps, why) -> None:
    with pytest.raises(ForgeError, match=why):
        validate_recording(_rec(steps))


def test_recorder_turns_page_descriptions_into_value_free_steps() -> None:
    used: dict[str, int] = {}
    d = {"role": "textbox", "name": "Service number", "label": "Service number", "unique": True}
    st = to_step("fill", d, used)
    assert st == CapturedStep(
        action=Action.FILL,
        locator=Locator(label="Service number"),
        value_template="{service_number}",
    )
    # Same label again → a distinct placeholder; passwords → secret with no value.
    assert to_step("fill", d, used).value_template == "{service_number_2}"  # type: ignore[union-attr]
    pw = to_step("fill", {**d, "label": "PIN", "password": True}, used)
    assert pw is not None and pw.secret and pw.value_template is None
    # Not unique, or only selector-shaped names: skipped, never turned into CSS.
    assert to_step("click", {"role": "button", "name": "OK", "unique": False}, used) is None
    assert to_step("click", {"role": "button", "name": "#ok", "unique": True}, used) is None
    assert slot_name("1st Name!", {}) == "v_1st_name"
