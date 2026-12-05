"""Transcript normaliser, number speech and local commands (pure functions)."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from kural.voice.commands import apply_rate, detect
from kural.voice.normalise import normalise
from kural.voice.numbers import amount_words, cardinal, prepare_for_speech


@pytest.mark.parametrize(
    ("heard", "want"),
    [
        ("nine eight seven six five four three double two one", "9876543221"),
        ("என் நம்பர் ஒன்பது எட்டு ஏழு டபுள் நாலு", "என் நம்பர் 98744"),
        ("rendu moonu naalu", "234"),
        ("triple zero seven", "0007"),
        ("nine oh one", "901"),
        ("one thousand two hundred thirty four", "1234"),
        ("two lakh fifty thousand", "250000"),
        ("௧௨௩ ரூபாய்", "123 ரூபாய்"),
        ("amount is ₹1,234.50, ok?", "amount is ₹1,234.50, ok?"),
        ("aama", "ஆமா"),
        ("Illa Vendaam", "இல்லை வேண்டாம்"),
        ("this one", "this one"),  # a lone "one" is a word
        ("double", "double"),  # dangling repeater left alone
        ("  café́  ", "café́".replace("é", "é")),  # NFC
        ("98765 43210", "98765 43210"),
    ],
)
def test_normalise(heard: str, want: str) -> None:
    assert normalise(heard) == want


def test_normalised_yes_no_reach_the_confirm_matcher() -> None:
    from kural.guard.confirm import classify

    assert classify(normalise("aama")) == "yes"
    assert classify(normalise("sari")) == "yes"
    assert classify(normalise("illa")) == "no"
    assert classify(normalise("vendaam")) == "no"


@given(st.text(max_size=80))
def test_normalise_total_and_idempotent_on_its_output(s: str) -> None:
    once = normalise(s)
    assert isinstance(once, str)
    assert normalise(once) == once


@pytest.mark.parametrize(
    ("n", "en", "ta"),
    [
        (0, "zero", "பூஜ்யம்"),
        (15, "fifteen", "பதினைந்து"),
        (21, "twenty one", "இருபத்து ஒன்று"),
        (100, "one hundred", "நூறு"),
        (1000, "one thousand", "ஆயிரம்"),
        (1234, "one thousand two hundred thirty four", "ஆயிரம் இருநூற்று முப்பத்து நான்கு"),
        (250021, "two lakh fifty thousand twenty one", "இரண்டு லட்சம் ஐம்பது ஆயிரம் இருபத்து ஒன்று"),
        (10_000_000, "one crore", "கோடி"),
    ],
)
def test_cardinal(n: int, en: str, ta: str) -> None:
    assert cardinal(n, "en") == en
    assert cardinal(n, "ta") == ta


def test_amounts_and_long_numbers_for_listening() -> None:
    assert amount_words("1234.50", "en").endswith("rupees and fifty paise")
    assert amount_words("1,200", "ta") == "ஆயிரம் இருநூறு ரூபாய்"
    out = prepare_for_speech("Bill ₹1,234.50 for consumer 123456789012", "en")
    assert "1" not in out and "nine, zero, one, two" in out
    # Short numbers stay as numbers unless the user asked to spell out.
    assert prepare_for_speech("due on 15", "en") == "due on 15"
    assert prepare_for_speech("ref 42", "ta", spell_out=True) == "ref நான்கு, இரண்டு"


@pytest.mark.parametrize(
    ("said", "cmd"),
    [
        ("repeat", "repeat"),
        ("say that again", "repeat"),
        ("again", "repeat"),
        ("திரும்ப சொல்லுங்க", "repeat"),
        ("மெதுவா சொல்லுங்க", "slower"),
        ("konjam methuva", "slower"),
        ("faster please", "faster"),
        ("spell it out", "spell_out"),
        ("ஒவ்வொன்றாக", "spell_out"),
        ("stop", "stop"),
        ("நிறுத்து", "stop"),
        ("please stop the request", None),  # whole-utterance only
        ("what is my bill", None),
        ("", None),
    ],
)
def test_commands(said: str, cmd: str | None) -> None:
    assert detect(said) == cmd


def test_rate_bounds() -> None:
    r = 1.0
    for _ in range(10):
        r = apply_rate("slower", r)
    assert r == 0.6
    for _ in range(10):
        r = apply_rate("faster", r)
    assert r == 1.4
    assert apply_rate("repeat", 1.1) == 1.1
