"""Channel contracts, identity hashing and the per-channel rendering rules."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from kural.auth.otp import contact_hash
from kural.channels.fake import FakeChannel, phone_like, whatsapp_like
from kural.channels.identity import ref_hash
from kural.channels.pwa import CAPABILITIES as PWA
from kural.contracts.channel import ChannelMessage
from kural.conversation.session import ConvState, _render, _words

NOW = datetime(2026, 12, 9, tzinfo=UTC)
RB = {"ta": "மீட்டர் சோதனை, எண் ஒன்பது பூஜ்யம் ஒன்று இரண்டு", "en": "meter check, ending 9012"}


def _m(**kw: Any) -> ChannelMessage:
    return ChannelMessage(channel="phone", channel_user_ref="r", received_at=NOW, **kw)


def test_message_payload_must_match_kind() -> None:
    assert _m(kind="text", text="hi").text == "hi"
    assert _m(kind="dtmf", dtmf="1234#").dtmf == "1234#"
    for bad in (
        {"kind": "text"},
        {"kind": "dtmf"},
        {"kind": "button"},
        {"kind": "media"},
        {"kind": "dtmf", "dtmf": "12a"},
        {"kind": "button", "button": "maybe"},
        {"kind": "text", "text": "x" * 501},
    ):
        with pytest.raises(ValidationError):
            _m(**bad)


def test_ref_hash_is_keyed_per_channel_and_unlike_otp_hashes() -> None:
    a = ref_hash("pepper", "whatsapp", "919876543210")
    assert a == ref_hash("pepper", "whatsapp", " 919876543210 ")
    assert a != ref_hash("pepper", "phone", "919876543210")
    assert a != ref_hash("other", "whatsapp", "919876543210")
    assert a != contact_hash(b"pepper", "+919876543210")
    assert a != contact_hash(b"pepper", "919876543210")
    assert "9876543210" not in a and len(a) == 64


def test_buttons_and_dtmf_become_words_for_the_matcher() -> None:
    assert _words(_m(kind="button", button="yes"), "confirming") == "yes"
    assert _words(_m(kind="dtmf", dtmf="1"), "confirming") == "yes"
    assert _words(_m(kind="dtmf", dtmf="2"), "confirming") == "no"
    # Any other key is passed on as-is, so the matcher calls it unclear (never a yes).
    assert _words(_m(kind="dtmf", dtmf="5"), "confirming") == "5"
    # Outside a question, 1 means nothing; * repeats.
    assert _words(_m(kind="dtmf", dtmf="1"), "listening") == ""
    assert _words(_m(kind="dtmf", dtmf="*"), "running") == "repeat"


def _confirm_ev() -> dict[str, Any]:
    return {"type": "confirm.required", "step_id": "submit", "read_back": RB}


def test_confirm_needs_more_than_a_known_number() -> None:
    st = ConvState(run_id="r1", phase="running")
    out = _render(_confirm_ev(), st, whatsapp_like(), "channel")
    assert [r.kind for r in out] == ["say", "say"]
    assert out[0].say.en == RB["en"] and "Kural app" in out[1].say.en
    assert st.phase == "confirming" and st.step_id == "submit"
    st2 = ConvState(run_id="r1", phase="running")
    out = _render(_confirm_ev(), st2, phone_like(), "pin")
    assert [r.kind for r in out] == ["confirm"] and out[0].say.en == RB["en"]


@pytest.mark.parametrize(
    ("channel", "assurance", "kind"),
    [
        (whatsapp_like(), "channel", "say"),
        (whatsapp_like(), "session", "say"),  # no secure input at all
        (phone_like(), "channel", "say"),  # keypad, but the caller isn't known yet
        (phone_like(), "pin", "secret"),
    ],
)
def test_secrets_only_on_secure_input(channel: FakeChannel, assurance: Any, kind: str) -> None:
    st = ConvState(run_id="r1", phase="running")
    ev = {"type": "secret.required", "step_id": "enter_pin", "label": {"ta": "பின்", "en": "PIN"}}
    out = _render(ev, st, channel, assurance)
    assert [r.kind for r in out] == [kind] and st.phase == "secret"


def test_bearer_links_never_go_over_a_channel() -> None:
    st = ConvState(run_id="r1", phase="running")
    dl = {"type": "download.ready", "data": {"ref": "x", "url": "/files/x?sig=abc"}}
    cap = {"type": "captcha.required", "data": {"image": "/files/c?sig=def"}}
    for ev in (dl, cap):
        out = _render(ev, st, whatsapp_like(), "channel")
        assert len(out) == 1 and "sig=" not in out[0].say.en and "/files" not in out[0].say.ta


def test_run_end_resets_the_turn_state() -> None:
    st = ConvState(run_id="r1", phase="guardian", step_id="s", seen=7)
    ev = {"type": "run.finished"}
    assert _render(ev, st, whatsapp_like(), "channel") == []
    assert (st.run_id, st.phase, st.step_id, st.seen) == (None, "listening", None, 0)


async def test_fake_refuses_to_ask_for_a_secret_without_secure_input() -> None:
    with pytest.raises(AssertionError):
        await whatsapp_like().request_secret("r", "PIN", "en")
    ph = phone_like()
    await ph.request_secret("r", "PIN", "en")
    assert ph.outbox[0].kind == "secret"


def test_pwa_capabilities() -> None:
    assert PWA.secure_input and PWA.rich_buttons and not PWA.dtmf
