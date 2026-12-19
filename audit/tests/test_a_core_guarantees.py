"""AUDIT Phase 1 - core guarantees, adversarial. No DB, no network.

Run:  .venv/bin/pytest audit/tests/test_a_core_guarantees.py -p no:cacheprovider
A test that FAILS here documents a real finding (its docstring names the finding id).
"""
from __future__ import annotations

import ast
import json
import pathlib
import re

import pytest
import yaml

from kural.contracts.skill import Risk, Skill
from kural.core.errors import TokenError
from kural.executor.engine import EngineConfig, StepEngine
from kural.guard.confirm import classify
from kural.guard.minting import TokenMinter
from kural.guard.tokens import Expected, MemoryNonceStore, b64u, b64u_dec, verify, verify_authorisation
from kural.guard.values import values_hash
from kural.audit.chain import MemoryAudit
from tests.fakes import FakeDriver, MemoryChannels

ROOT = pathlib.Path(__file__).resolve().parents[2]
VH = values_hash("practice_submit_request", "submit", {"request_type": "meter_check"})


def _exp(**o):
    base = dict(user_id="u1", run_id="r1", step_id="submit", skill_id="practice_submit_request",
                skill_version=1, values_hash=VH, kind="user")
    base.update(o)
    return Expected(**base)


def _mint(m, **o):
    a = dict(user_id="u1", run_id="r1", step_id="submit", skill_id="practice_submit_request",
             skill_version=1, values_hash=VH, kind="user")
    a.update(o)
    return m.mint(**a)


# ---------------------------------------------------------------- tokens (guarantee 1)

async def test_token_attack_matrix(guard_keys, clock):
    priv, pub = guard_keys
    m = TokenMinter(priv, clock, ttl_s=60)
    n = MemoryNonceStore()
    ok = await verify(_mint(m), _exp(), public_ring=pub, nonces=n, clock=clock)
    assert ok.kind == "user"
    attacks = {
        "other user": dict(user_id="u2"), "other run": dict(run_id="r2"),
        "other step": dict(step_id="other"), "other skill": dict(skill_id="practice_pay_bill"),
        "other version": dict(skill_version=2), "other values": dict(values_hash="0" * 64),
        "guardian for user": dict(kind="guardian"), "form scope for step": dict(scope="form"),
    }
    for name, over in attacks.items():
        tok = _mint(m, **{k: v for k, v in over.items() if k in ("user_id", "run_id", "step_id", "skill_id", "skill_version", "values_hash", "kind", "scope")}) \
            if name in ("guardian for user", "form scope for step") else _mint(m)
        exp = _exp(**over) if name not in ("guardian for user", "form scope for step") else _exp()
        with pytest.raises(TokenError):
            await verify(tok, exp, public_ring=pub, nonces=MemoryNonceStore(), clock=clock)


async def test_expired_and_future_and_replay(guard_keys, clock):
    priv, pub = guard_keys
    m = TokenMinter(priv, clock, ttl_s=60)
    t = _mint(m)
    n = MemoryNonceStore()
    await verify(t, _exp(), public_ring=pub, nonces=n, clock=clock)
    with pytest.raises(TokenError, match="replay"):
        await verify(t, _exp(), public_ring=pub, nonces=n, clock=clock)
    old = _mint(m)
    clock.advance(61)
    with pytest.raises(TokenError, match="expired"):
        await verify(old, _exp(), public_ring=pub, nonces=MemoryNonceStore(), clock=clock)


async def test_payload_tamper_with_valid_looking_signature_rejected(guard_keys, clock):
    priv, pub = guard_keys
    m = TokenMinter(priv, clock)
    body, sig = _mint(m).split(".")
    p = json.loads(b64u_dec(body))
    p["values_hash"] = "f" * 64
    forged = b64u(json.dumps(p, separators=(",", ":"), sort_keys=True).encode()) + "." + sig
    with pytest.raises(TokenError):
        await verify(forged, _exp(values_hash="f" * 64), public_ring=pub, nonces=MemoryNonceStore(), clock=clock)


async def test_none_alg_style_and_garbage_tokens(guard_keys, clock):
    _, pub = guard_keys
    for junk in ("", ".", "a.b", "e30.e30", "x" * 5000, "..", "e30.", "." + "A" * 86):
        with pytest.raises(TokenError):
            await verify(junk, _exp(), public_ring=pub, nonces=MemoryNonceStore(), clock=clock)


async def test_irreversible_guardian_only_or_user_only_blocked(guard_keys, clock):
    priv, pub = guard_keys
    m = TokenMinter(priv, clock)
    for have in (["user"], ["guardian"], []):
        toks = {k: _mint(m, kind=k) for k in have}
        with pytest.raises(TokenError):
            await verify_authorisation(toks, Risk.IRREVERSIBLE, _exp(), public_ring=pub,
                                       nonces=MemoryNonceStore(), clock=clock, guardian_required=True)
    # a guardian token minted for run r1 cannot satisfy run r2
    toks = {k: _mint(m, kind=k) for k in ("user", "guardian")}
    with pytest.raises(TokenError):
        await verify_authorisation(toks, Risk.IRREVERSIBLE, _exp(run_id="r2"), public_ring=pub,
                                   nonces=MemoryNonceStore(), clock=clock, guardian_required=True)


async def test_same_token_cannot_be_used_for_user_and_guardian_slot(guard_keys, clock):
    priv, pub = guard_keys
    m = TokenMinter(priv, clock)
    t = _mint(m, kind="user")
    with pytest.raises(TokenError):
        await verify_authorisation({"user": t, "guardian": t}, Risk.IRREVERSIBLE, _exp(), public_ring=pub,
                                   nonces=MemoryNonceStore(), clock=clock, guardian_required=True)


# ---------------------------------------------------------------- executor can't write without token

def _engine(guard_keys, clock, yaml_text, slots):
    _, pub = guard_keys
    skill = Skill.model_validate(yaml.safe_load(yaml_text))
    ch = MemoryChannels()
    audit = MemoryAudit(b"p" * 20, clock)
    cfg = EngineConfig(user_id="u1", run_id="r1", public_ring=pub, nonces=MemoryNonceStore(),
                       clock=clock, confirm_timeout_s=0.2)
    d = FakeDriver()
    return StepEngine(skill, 1, dict(slots), d, ch, audit, cfg), ch, d


async def test_write_step_without_token_never_touches_the_page(guard_keys, clock, submit_yaml):
    eng, ch, d = _engine(guard_keys, clock, submit_yaml, {"request_type": "meter_check"})
    ch.on_pending = lambda run, step, rec: ch.secrets.__setitem__((run, step), "731946") if rec.get("kind") == "secret" else None
    res = await eng.run()
    assert res.outcome != "succeeded"
    # nothing clicked/filled on the write step
    written = [c for c in d.calls if c[0] in ("click",)]
    assert written == [] or all("submit" not in str(c).lower() for c in written)


# ---------------------------------------------------------------- F-risk: author-declared risk labels

def test_F_click_submit_marked_read_is_accepted_by_schema(submit_yaml):
    """FINDING A-04 (Medium): the schema lets a hand-authored `click` (e.g. a Submit button)
    carry risk: read, which skips the Guard entirely. The token rule trusts the author's label.
    Expectation: this should be REJECTED (or at least linted) for click/select/check/upload steps
    that follow a fill. Currently accepted -> test FAILS (documents the gap)."""
    d = yaml.safe_load(submit_yaml)
    for st in d["steps"]:
        if st.get("risk") in ("write", "irreversible"):
            st["risk"] = "read"
            st.pop("guardian_required", None)
    with pytest.raises(Exception):
        Skill.model_validate(d)


def test_F_forge_risk_summary_flags_downgrade_write_to_read(submit_yaml):
    """FINDING A-05 (Medium): kural/forge/risk.py only lists steps whose NEW risk is write/irreversible.
    Downgrading a write step to read (the dangerous direction) leaves needs_attention False."""
    from kural.forge.risk import summarise
    old = Skill.model_validate(yaml.safe_load(submit_yaml))
    d = yaml.safe_load(submit_yaml)
    for st in d["steps"]:
        if st.get("risk") == "write":
            st["risk"] = "read"
            # K-05 now refuses a submit-named click marked read, so the attacker also has
            # to claim `lookup: true`. That is the residual attack this test models.
            if st["action"] == "click":
                st["lookup"] = True
    new = Skill.model_validate(d)
    assert summarise(old, new)["needs_attention"] is True


# ---------------------------------------------------------------- confirm matcher (deterministic)

YES_OK = ["yes", "Yes.", "ஆம்", "சரி", "yes yes", "ok", "okay", "confirm", "ஆமாம்", "yeah"]
MUST_NOT_CONFIRM = [
    "yes no", "no yes", "yes but cancel", "not yes", "yes don't", "ஆம் வேண்டாம்", "ஆம் இல்லை",
    "yes maybe", "maybe", "hmm", "", "   ", "yes please do it now thanks", "okay wait", "stop",
    "இல்லை", "வேண்டாம்", "இல்ல", "sari illai", "ya", "yep", "yup", "sure", "go ahead", "do it",
    "y", "1", "yes\u200bno", "ye s", "YES NO", "yes!!! no",
]


@pytest.mark.parametrize("u", YES_OK)
def test_clear_yes_confirms(u):
    assert classify(u, confidence=0.95) == "yes"


@pytest.mark.parametrize("u", MUST_NOT_CONFIRM)
def test_everything_else_never_yes(u):
    assert classify(u, confidence=0.99) != "yes", u


def test_low_confidence_yes_and_silence_never_confirm():
    assert classify("yes", confidence=0.5) != "yes"
    assert classify("yes", silence=True) != "yes"
    assert classify("yes", confidence=0.79) != "yes"


def test_confirm_matcher_has_no_llm_or_network_import():
    src = (ROOT / "kural/guard/confirm.py").read_text()
    tree = ast.parse(src)
    mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    mods |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not [m for m in mods if re.search(r"llm|planner|httpx|openai|anthropic|requests", m)]


# ---------------------------------------------------------------- planner isolation (guarantee 4)

def test_planner_package_imports_are_pure():
    bad = []
    for p in (ROOT / "kural/planner").glob("*.py"):
        tree = ast.parse(p.read_text())
        for n in ast.walk(tree):
            names = [n.module] if isinstance(n, ast.ImportFrom) and n.module else \
                [a.name for a in n.names] if isinstance(n, ast.Import) else []
            for m in names:
                if re.match(r"(playwright|httpx|requests|sqlalchemy|redis|aiohttp|boto|kural\.(executor|db|guard|crypto|audit|api|profile|consent|documents|explore|conversation))", m or ""):
                    bad.append((p.name, m))
    assert not bad, bad


def test_no_css_or_xpath_locators_anywhere_in_product_code():
    pat = re.compile(r"""(?:\.locator\(|query_selector|\$\$?\(|xpath=|css=|querySelector)""")
    hits = []
    # Known-benign (audit Info A-I1): constant selectors used only to READ the whole page
    # (aria snapshot / inner_text of body) or JS strings that strip active content in explore.
    benign = ('locator("body")', "querySelectorAll('script,noscript", "querySelectorAll('*')", "_SELECTOR_SMELL")
    for p in (ROOT / "kural").rglob("*.py"):
        for i, line in enumerate(p.read_text().splitlines(), 1):
            if pat.search(line) and not any(b in line for b in benign) and not line.lstrip().startswith("#"):
                hits.append(f"{p.relative_to(ROOT)}:{i}: {line.strip()[:100]}")
    assert not hits, "\n".join(hits)
