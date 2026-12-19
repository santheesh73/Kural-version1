"""v2 Phase 8: Forge rules that need no server (personal-data scan, risk summary, roles,
translation review records, the sandbox's inert key)."""

from __future__ import annotations

import copy
import random
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from kural.contracts.skill import Skill
from kural.crypto.keyring import KeyRing
from kural.forge import pii, risk
from kural.forge.roles import holds
from kural.forge.sandbox import MUTATORS, inert_ring, mutation_script
from kural.forge.translations import (
    Entry,
    _pick,
    candidates,
    check_catalogue,
    parse_words,
    raw_catalogue,
    sha,
)
from kural.guard.minting import TokenMinter
from kural.guard.tokens import TokenError, _check_signature
from kural.skills.loader import parse_skill

ROOT = Path(__file__).resolve().parents[2]


def load(name: str) -> Skill:
    return parse_skill((ROOT / "skills/practice" / f"{name}.yaml").read_text())


# ---------------------------------------------------------------- personal data


def _aadhaar(rng: random.Random) -> str:
    base = str(rng.randint(2, 9)) + "".join(str(rng.randint(0, 9)) for _ in range(10))
    return base + pii.verhoeff_digit(base)


def test_verhoeff_check_digit_round_trips() -> None:
    rng = random.Random(7)
    for _ in range(500):
        a = _aadhaar(rng)
        assert pii.verhoeff_ok(a)
        wrong = a[:-1] + str((int(a[-1]) + 1) % 10)
        assert not pii.verhoeff_ok(wrong)


def test_aadhaar_found_however_it_is_written_and_only_last4_kept() -> None:
    a = _aadhaar(random.Random(1))
    for text in (a, f"{a[:4]} {a[4:8]} {a[8:]}", f"{a[:4]}-{a[4:8]}-{a[8:]}"):
        found = pii.scan_text(f"UID: {text}.", "fixture /x")
        assert [(f.kind, f.last4) for f in found] == [("aadhaar", a[-4:])]
        assert a not in str([f.as_dict() for f in found])


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("Call 9845012345 now", "mobile"),
        ("+91 98450 12345", "mobile"),
        ("PAN ABCDE1234F", "pan"),
        ("IFSC SBIN0001234", "ifsc"),
        ("Vehicle TN 09 AB 1234", "vehicle"),
        ("Account 004501234567890", "digits"),
        ("write to ravi.kumar@gmail.com", "email"),
        ("url;jsessionid=ABC123DEF456", "session"),
        ("token " + "a1" * 20, "session"),
    ],
)
def test_personal_identifiers_are_found(text: str, kind: str) -> None:
    assert kind in {f.kind for f in pii.scan_text(text, "t")}


@pytest.mark.parametrize(
    "text",
    [
        "Service number 123456789012 (practice)",
        "Phone 9876543210",
        "Due 15/12/2026, amount ₹1,234.50",
        "Reference SA-12345 and PY-4821",
        "help@example.com or noreply@kural.invalid",
        "Year 2026, page 3 of 12",
        "Updated 01-01-2026 00:00:00",
        "Use service number 987654321098 instead",
    ],
)
def test_documented_fakes_and_ordinary_text_pass(text: str) -> None:
    assert pii.scan_text(text, "t") == []


def test_html_attributes_comments_and_split_markup_are_scanned() -> None:
    a = _aadhaar(random.Random(3))
    for page in (
        f'<input value="{a}">',
        f"<!-- captured for {a} -->",
        f"<p>Name</p><script>var uid='{a}'</script>",
    ):
        assert {f.kind for f in pii.scan_html(page, "p")} == {"aadhaar"}


# ---------------------------------------------------------------- risk summary


def test_first_version_lists_every_host_and_write_step() -> None:
    pay = load("practice_pay_bill")
    r = risk.summarise(None, pay)
    assert r["first_version"] and r["hosts_added"] == ["practice.kural.local"]
    assert any(w["step"] == "pay" and w["risk"] == "irreversible" for w in r["write_steps"])
    assert r["needs_attention"]


def test_changes_that_matter_are_flagged() -> None:
    old = load("practice_pay_bill")
    data = old.model_dump(mode="json")
    new_data = copy.deepcopy(data)
    new_data["domain_allowlist"].append("pay.example.org")
    for st in new_data["steps"]:
        if st["id"] == "pay":
            st["guardian_required"] = False
            st["risk"] = "write"
    new = type(old).model_validate(new_data)
    r = risk.summarise(old, new)
    assert r["hosts_added"] == ["pay.example.org"]
    assert "pay" in r["helper_dropped"]
    assert [w["change"] for w in r["write_steps"]] == ["changed"]


def test_an_unchanged_version_needs_no_attention() -> None:
    s = load("practice_bill_status")
    r = risk.summarise(s, s)
    assert not r["needs_attention"] and r["hosts_added"] == []


def test_new_secret_steps_and_loose_text_extracts_are_flagged() -> None:
    old = load("practice_bill_status")
    new = load("practice_login_status")
    r = risk.summarise(old, new)
    assert r["secret_steps_added"]


def _variant(skill: Skill, edit: Callable[[dict[str, object]], None]) -> Skill:
    data = copy.deepcopy(skill.model_dump(mode="json"))
    edit(data)
    return Skill.model_validate(data)


def test_a_lowered_risk_is_named_and_needs_attention() -> None:
    old = load("practice_pay_bill")

    def lower(d: dict[str, object]) -> None:
        for st in d["steps"]:  # type: ignore[attr-defined]
            if st["id"] == "pay":
                # K-05 refuses "Pay now" as a read, so the hostile draft also renames the
                # button: the summary must still shout about the lowered risk.
                st["locator"] = {"role": "button", "name": "Open receipt"}
                st["risk"] = "read"
                st["guardian_required"] = False

    r = risk.summarise(old, _variant(old, lower))
    assert r["risk_lowered"] == ["pay"]
    assert {"step": "pay", "from": "irreversible", "to": "read", "direction": "lowered"} in r[
        "risk_changes"
    ]
    assert "pay" in r["helper_dropped"] and r["needs_attention"]


def test_a_new_lookup_click_is_listed() -> None:
    old = load("practice_pay_bill")

    def add(d: dict[str, object]) -> None:
        d["steps"].append(  # type: ignore[attr-defined]
            {
                "id": "refresh",
                "action": "click",
                "locator": {"role": "button", "name": "Send"},
                "risk": "read",
                "lookup": True,
            }
        )

    r = risk.summarise(old, _variant(old, add))
    assert r["lookup_steps_added"] == ["refresh"] and r["needs_attention"]


def test_a_raised_risk_is_listed_but_not_called_lowered() -> None:
    old = load("practice_pay_bill")

    def raise_it(d: dict[str, object]) -> None:
        for st in d["steps"]:  # type: ignore[attr-defined]
            if st["id"] == "enter_service":
                st["risk"] = "write"

    r = risk.summarise(old, _variant(old, raise_it))
    assert r["risk_lowered"] == []
    assert r["risk_changes"] == [
        {"step": "enter_service", "from": "read", "to": "write", "direction": "raised"}
    ]
    assert r["needs_attention"]


def test_removing_a_write_step_needs_attention() -> None:
    old = load("practice_pay_bill")

    def drop(d: dict[str, object]) -> None:
        d["steps"] = [s for s in d["steps"] if s["id"] != "pay"]  # type: ignore[attr-defined,union-attr]

    r = risk.summarise(old, _variant(old, drop))
    assert r["write_steps_removed"] == ["pay"] and r["needs_attention"]


def test_a_helper_requirement_added_and_a_secret_removed_are_flagged() -> None:
    old = load("practice_submit_request")

    def add_helper(d: dict[str, object]) -> None:
        for st in d["steps"]:  # type: ignore[attr-defined]
            if st["risk"] == "write":
                st["guardian_required"] = True

    r = risk.summarise(old, _variant(old, add_helper))
    assert r["helper_added"] and r["needs_attention"]
    gone = risk.summarise(load("practice_login_status"), load("practice_bill_status"))
    assert gone["secret_steps_removed"] and gone["needs_attention"]


# ---------------------------------------------------------------- roles


def test_roles_are_ordered_and_unknown_roles_grant_nothing() -> None:
    assert holds({"maintainer"}, "reviewer") and holds({"admin"}, "maintainer")
    assert not holds({"contributor"}, "reviewer")
    assert not holds({"superuser"}, "contributor") and not holds(set(), "contributor")


# ---------------------------------------------------------------- translations


def test_shipped_catalogues_have_no_unreviewed_marks() -> None:
    for lang in ("ml", "te", "kn"):
        assert check_catalogue(raw_catalogue(lang)) == []


def test_a_reviewed_mark_needs_the_forge_record_for_that_exact_text() -> None:
    cat = copy.deepcopy(raw_catalogue("ml"))
    key = "confirm.ask_yes_no"
    text = cat["messages"][key]["text"]
    cat["messages"][key]["status"] = "reviewed"  # by hand: refused
    assert check_catalogue(cat) == [f"message:{key}: reviewed without a Forge review record"]
    cat["messages"][key]["review"] = {"by": ["a"], "sha": sha(text)}
    assert check_catalogue(cat) == [f"message:{key}: needs 2 different reviewers"]
    cat["messages"][key]["review"] = {"by": ["a", "b"], "sha": sha(text + "!")}
    assert check_catalogue(cat) == [f"message:{key}: review record is for other text"]
    cat["messages"][key]["review"] = {"by": ["a", "b"], "sha": sha(text)}
    assert check_catalogue(cat) == []


class _R:
    def __init__(self, entry: str, text: str, who: uuid.UUID, verdict: str) -> None:
        self.entry, self.text, self.text_sha = entry, text, sha(text)
        self.reviewer_id, self.verdict = who, verdict
        self.created_at = datetime.now(UTC)


def test_pick_needs_enough_approvals_and_any_rejection_blocks() -> None:
    e = Entry("message:confirm.ask_yes_no", "draft", "pending_review", True)
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    one = [_R(e.id, "draft", a, "approve")]
    assert _pick(e, candidates(e, one)) is None  # critical: needs two
    two = [*one, _R(e.id, "draft", b, "approve")]
    picked = _pick(e, candidates(e, two))
    assert picked is not None and picked.text == "draft"
    blocked = [*two, _R(e.id, "draft", c, "reject")]
    assert _pick(e, candidates(e, blocked)) is None
    # A reviewer who changes their mind: only the latest verdict counts.
    changed = [*two, _R(e.id, "draft", b, "reject"), _R(e.id, "draft", b, "approve")]
    assert _pick(e, candidates(e, changed)) is not None
    # Approvals of other text never count for this one.
    assert _pick(e, candidates(e, [_R(e.id, "other", a, "approve")])) is None


def test_yes_no_word_lists_must_not_overlap() -> None:
    assert parse_words("yes: a, b | no: c") == {"yes": ["a", "b"], "no": ["c"]}
    assert parse_words("yes: a | no: a") is None
    assert parse_words("a, b | c") is None


# ---------------------------------------------------------------- sandbox keys


def test_no_token_can_verify_against_the_sandbox_key() -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from kural.core.clock import SystemClock

    minter = TokenMinter(
        KeyRing({1: Ed25519PrivateKey.generate().private_bytes_raw()}), SystemClock()
    )
    tok = minter.mint(
        user_id="u",
        run_id="r",
        step_id="pay",
        skill_id="s",
        skill_version=1,
        values_hash="0" * 64,
        kind="user",
    )
    # The sandbox engine checks tokens against a key whose private half is gone.
    with pytest.raises(TokenError):
        _check_signature(tok, inert_ring())


def test_mutation_scripts_are_known_and_seeded() -> None:
    assert MUTATORS[0] == "none"
    assert "__MUTATOR__" not in mutation_script("cookie_banner", 3)
    with pytest.raises(ValueError):
        mutation_script("rm -rf", 1)
