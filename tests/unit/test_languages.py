"""Malayalam/Telugu/Kannada: drafts are blocked until reviewed; review unlocks them."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator

import pytest

from kural.contracts.skill import SlotSpec
from kural.conversation.session import ConvState, _language_turn
from kural.core import languages
from kural.core.i18n import MESSAGES
from kural.core.languages import (
    EXTRA,
    Entry,
    TranslationUnavailableError,
    catalogue,
    detect_script,
    is_available,
    language_request,
)
from kural.guard import readback
from kural.guard.confirm import BASE_ACCEPT, BASE_NEGATIONS, NEGATIONS, classify
from kural.voice.normalise import normalise


@pytest.fixture
def reviewed_ml(monkeypatch: pytest.MonkeyPatch) -> Iterator[languages.Catalogue]:
    """Malayalam as if a native reviewer had approved everything critical."""
    draft = catalogue("ml")
    messages = {k: Entry(f"ML:{k}", "reviewed") for k in MESSAGES if languages.is_critical(k)}
    rev = dataclasses.replace(
        draft,
        messages=messages,
        readback={"ending_in": Entry(draft.readback["ending_in"].text, "reviewed")},
        digits_status="reviewed",
        currency_status="reviewed",
        words_status="reviewed",
    )

    real = languages.catalogue

    def patched(lang: languages.ExtraLang) -> languages.Catalogue:
        return rev if lang == "ml" else real(lang)

    monkeypatch.setattr(languages, "catalogue", patched)
    monkeypatch.setattr(readback, "catalogue", patched)
    yield rev


# ------------------------------------------------------------------ as shipped


def test_drafts_are_all_pending_and_no_extra_language_is_available() -> None:
    for lang in EXTRA:
        cat = catalogue(lang)
        assert all(e.status == "pending_review" for e in cat.messages.values())
        assert cat.digits_status == cat.words_status == cat.currency_status == "pending_review"
        assert len(cat.digits) == 10 and cat.yes and cat.no
        assert not is_available(lang)
        missing = languages.missing_reviews(lang)
        assert "confirm_words" in missing and "digits" in missing
        assert any(m.startswith("message:confirm.") for m in missing)
    assert languages.available() == ("ta", "en")


def test_unreviewed_text_is_never_returned() -> None:
    assert languages.text("confirm.ask_yes_no", "ta") == MESSAGES["confirm.ask_yes_no"].ta
    assert languages.text("confirm.ask_yes_no", "en") == MESSAGES["confirm.ask_yes_no"].en
    for lang in EXTRA:
        with pytest.raises(TranslationUnavailableError):
            languages.text("confirm.ask_yes_no", lang)
        with pytest.raises(TranslationUnavailableError):
            languages.digit_words(lang)
        with pytest.raises(TranslationUnavailableError):
            readback.digits_spoken("9012", lang)


def test_read_back_refuses_an_unreviewed_language() -> None:
    spec = SlotSpec(type="digits", pii=True, speak_as="last4", ask={"ta": "எண்", "en": "number"})
    assert "nine zero one two" in readback.spoken_value(spec, "123456789012", "en")
    for lang in EXTRA:
        with pytest.raises(TranslationUnavailableError):
            readback.spoken_value(spec, "123456789012", lang)


def test_draft_yes_words_never_confirm_and_draft_no_words_decline() -> None:
    for lang in EXTRA:
        cat = catalogue(lang)
        for w in cat.yes:
            assert classify(w) != "yes", (lang, w)
        for w in cat.no:
            assert classify(w) == "no", (lang, w)
    assert classify("ஆம்") == "yes" and classify("yes") == "yes"


def test_no_word_means_yes_in_one_language_and_no_in_another() -> None:
    all_yes = set(BASE_ACCEPT).union(*(catalogue(lang).yes for lang in EXTRA))
    assert not all_yes & set(NEGATIONS)
    assert not all_yes & set(BASE_NEGATIONS)


def test_scripts_and_numerals() -> None:
    assert detect_script("എന്റെ കറന്റ് ബിൽ") == "ml"
    assert detect_script("నా కరెంట్ బిల్లు") == "te"
    assert detect_script("ನನ್ನ ಕರೆಂಟ್ ಬಿಲ್") == "kn"
    assert detect_script("என் கரண்ட் பில்") == "ta"
    assert detect_script("en current bill evvalavu") is None  # Latin: never decides
    assert normalise("൯൮൭൬") == "9876"
    assert normalise("౧౨౩") == "123"
    assert normalise("೪೫೬") == "456"
    # Draft digit *words* are not used to read numbers yet.
    assert normalise("ഒന്ന് രണ്ട്") == "ഒന്ന് രണ്ട്"


def test_language_requests_are_whole_utterances() -> None:
    assert language_request("speak in Malayalam") == "ml"
    assert language_request("తెలుగు") == "te"
    assert language_request("English please") == "en"
    assert language_request("தமிழ்ல பேசு") is None  # unknown filler: not a clean request
    assert language_request("தமிழ் பேசு") == "ta"
    assert language_request("play Malayalam songs") is None
    assert language_request("Tamil or English") is None


def test_channel_turn_refuses_unreviewed_languages_before_the_planner() -> None:
    st = ConvState()
    out = _language_turn("എന്റെ കറന്റ് ബിൽ എത്രയാണ്?", st)
    assert out is not None and "Malayalam" in out[0].say.en and "மலையாளம்" in out[0].say.ta
    assert st.lang == "ta"
    out = _language_turn("speak in Kannada", st)
    assert out is not None and "Kannada" in out[0].say.en
    out = _language_turn("English please", st)
    assert out is not None and st.lang == "en" and st.lang_locked
    # A locked choice isn't overridden by detection; Tamil text otherwise switches to Tamil.
    assert _language_turn("என் கரண்ட் பில் எவ்வளவு", st) is None and st.lang == "en"
    st2 = ConvState(lang="en")
    assert _language_turn("என் கரண்ட் பில் எவ்வளவு", st2) is None and st2.lang == "ta"
    assert _language_turn("what is my bill", st2) is None and st2.lang == "ta"


# ------------------------------------------------------------------ once reviewed


def test_review_unlocks_a_language(reviewed_ml: languages.Catalogue) -> None:
    assert is_available("ml") and languages.missing_reviews("ml") == []
    assert languages.text("confirm.ask_yes_no", "ml") == "ML:confirm.ask_yes_no"
    # Non-critical keys without a reviewed translation fall back to English, never a draft.
    assert languages.text("dialog.busy", "ml") == MESSAGES["dialog.busy"].en
    assert readback.digits_spoken("90", "ml") == "ഒമ്പത് പൂജ്യം"
    spec = SlotSpec(type="digits", pii=True, speak_as="last4", ask={"ta": "எண்", "en": "number"})
    assert readback.spoken_value(spec, "123456789012", "ml").startswith("അവസാന നാല്")
    # Still blocked: Telugu and Kannada.
    assert not is_available("te") and not is_available("kn")


def test_one_unreviewed_critical_message_keeps_a_language_closed(
    reviewed_ml: languages.Catalogue, monkeypatch: pytest.MonkeyPatch
) -> None:
    msgs = dict(reviewed_ml.messages)
    msgs["confirm.gave_up"] = Entry("draft", "pending_review")
    partly = dataclasses.replace(reviewed_ml, messages=msgs)
    monkeypatch.setattr(languages, "catalogue", lambda lang: partly)
    assert not is_available("ml")
    assert languages.missing_reviews("ml") == ["message:confirm.gave_up"]
