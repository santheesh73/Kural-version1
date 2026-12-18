"""K-10: one account cannot spend the daily budget.

The audit's arithmetic: 40 STT calls a minute is 57,600 a day for one user, more than the
50,000 global cap, and sign-up is open. A per-user daily cap, checked before the global one
and shared by every paid provider of a kind, closes that.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from kural.core.config import Settings
from kural.core.spend import SpendCap, spending_as
from kural.voice.capped import CappedSTT
from kural.voice.fallback import FallbackSTT
from kural.voice.interfaces import Lang, Transcript
from tests.unit.test_spend import CountingSTT, MemRedis

ROOT = Path(__file__).resolve().parents[2]
GLOBAL_KEYS = ("spend:stt",)


def cap(user: int = 3, total: int = 100) -> tuple[SpendCap, MemRedis]:
    r = MemRedis()
    return SpendCap(r, {"stt": total}, {"stt": user}), r


def global_count(r: MemRedis) -> int:
    return sum(v for k, v in r.n.items() if k.startswith("spend:stt:") and ":u:" not in k)


# --- the audit's arithmetic ----------------------------------------------------------------


def test_the_default_per_user_caps_are_well_below_the_global_caps() -> None:
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    for kind in ("stt", "tts", "llm"):
        user = getattr(s, f"spend_daily_{kind}_per_user")
        total = getattr(s, f"spend_daily_{kind}_calls")
        assert user > 0 and user * 10 <= total, kind
    # The audit's number: one user at the per-minute limit all day used to exceed the budget.
    assert s.voice_stt_per_min * 60 * 24 > s.spend_daily_stt_calls
    assert s.spend_daily_stt_per_user < s.spend_daily_stt_calls / 50


def test_a_per_user_cap_near_the_global_cap_is_refused_at_load() -> None:
    with pytest.raises(ValueError, match="a tenth"):
        Settings(_env_file=None, spend_daily_stt_per_user=40_000)  # type: ignore[call-arg]


# --- behaviour -------------------------------------------------------------------------------


async def test_a_user_over_the_cap_is_refused_and_others_are_untouched() -> None:
    c, r = cap(user=3)
    with spending_as("alice"):
        assert [await c.take("stt") for _ in range(5)] == [True, True, True, False, False]
    # Alice's refused calls never reached the global counter: she spent 3, not 5.
    assert global_count(r) == 3
    with spending_as("bob"):
        assert await c.take("stt")  # Bob's own allowance is whole
    assert global_count(r) == 4


async def test_the_refusal_costs_everyone_else_nothing() -> None:
    c, r = cap(user=2, total=6)
    for _ in range(50):  # a bot hammering with one account
        with spending_as("bot"):
            await c.take("stt")
    assert global_count(r) == 2
    for who in ("carol", "dave"):
        with spending_as(who):
            assert [await c.take("stt") for _ in range(2)] == [True, True]  # their own allowance
    assert global_count(r) == 6  # the bot's 50 attempts cost 2, so carol and dave got theirs


async def test_the_global_cap_still_applies_to_everyone_together() -> None:
    c, _ = cap(user=10, total=2)
    results = []
    for who in ("a", "b", "c"):
        with spending_as(who):
            results.append(await c.take("stt"))
    assert results == [True, True, False]


async def test_one_user_has_one_budget_across_every_channel() -> None:
    # The PWA, WhatsApp and phone all attribute to str(user_id), so they share the counter.
    c, _ = cap(user=3)
    uid = "0190b0c0-aaaa-7000-8000-000000000001"
    seen = []
    for _channel in ("pwa", "whatsapp", "phone", "pwa"):
        with spending_as(uid):
            seen.append(await c.take("stt"))
    assert seen == [True, True, True, False]


async def test_a_call_with_nobody_to_charge_counts_globally_and_is_visible() -> None:
    from kural.core.observability import SPEND_UNATTRIBUTED

    c, r = cap(user=1)
    before = SPEND_UNATTRIBUTED.labels("stt")._value.get()
    assert [await c.take("stt") for _ in range(3)] == [True, True, True]
    assert global_count(r) == 3
    assert SPEND_UNATTRIBUTED.labels("stt")._value.get() == before + 3


async def test_the_cap_spans_every_paid_provider_and_falls_back_to_local_only() -> None:
    # Two paid providers share the one per-user counter, so falling back from one to the
    # other cannot be used to spend twice; only the unmetered local provider answers after.
    c, _ = cap(user=2)
    first, second = CountingSTT(), CountingSTT()

    class Local:
        name = "local"

        async def transcribe(self, audio: bytes, lang: Lang, content_type: str) -> Transcript:
            return Transcript(text="local", lang=lang, confidence=0.9, provider="local")

    chain = FallbackSTT([CappedSTT(first, c), CappedSTT(second, c), Local()], timeout_s=5)
    with spending_as("dave"):
        heard = [(await chain.transcribe(b"x", "en", "audio/wav")).text for _ in range(4)]
    assert heard == ["paid", "paid", "local", "local"]
    assert first.calls + second.calls == 2  # never more paid calls than the user's cap


async def test_a_user_off_switch_is_zero() -> None:
    c = SpendCap(MemRedis(), {"stt": 100}, {"stt": 0})
    with spending_as("anyone"):
        assert all([await c.take("stt") for _ in range(20)])


# --- every paid call site says who it is for -------------------------------------------------

PAID = {"transcribe", "synthesize"}
# Providers, wrappers and adapters that implement the call rather than make it for a user.
IMPLEMENTERS = (
    "kural/voice/",
    "kural/llm/",
    "kural/core/spend.py",
)


def _calls_outside_spending_as(path: Path) -> list[int]:
    tree = ast.parse(path.read_text())
    covered: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.With | ast.AsyncWith) and any(
            isinstance(i.context_expr, ast.Call)
            and getattr(i.context_expr.func, "id", "") == "spending_as"
            for i in node.items
        ):
            covered.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
    return [
        n.lineno
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr in PAID
        and n.lineno not in covered
    ]


def test_every_stt_and_tts_call_is_made_inside_spending_as() -> None:
    bad = {}
    for path in sorted((ROOT / "kural").rglob("*.py")):
        rel = str(path.relative_to(ROOT))
        if rel.startswith(IMPLEMENTERS):
            continue
        lines = _calls_outside_spending_as(path)
        if lines:
            bad[rel] = lines
    assert not bad, f"paid calls with nobody to charge: {bad}"
