from __future__ import annotations

from kural.core.i18n import MESSAGES, pick, t
from kural.core.observability import setup_tracing


def test_every_message_is_bilingual_and_tamil_first() -> None:
    for key, msg in MESSAGES.items():
        assert msg.ta.strip() and msg.en.strip(), key
        # Tamil text must actually contain Tamil script.
        assert any("\u0b80" <= ch <= "\u0bff" for ch in msg.ta), key


def test_pick() -> None:
    assert pick(t("run.cancelled"), "en") == "Okay, I have stopped."


def test_tracing_off_by_default() -> None:
    assert setup_tracing("kural-test", "") is False
