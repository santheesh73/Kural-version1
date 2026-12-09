"""Deterministic spoken-confirmation matcher. NOT an LLM.

Fail closed: anything that isn't clearly and only an affirmative is "not confirmed".
"""

from __future__ import annotations

import re
import unicodedata
from typing import Literal

from kural.core.languages import confirm_words

BASE_ACCEPT = {"ஆம்", "ஆமா", "சரி", "ஆமாம்", "yes", "yeah", "confirm", "ok", "okay"}
BASE_NEGATIONS = {
    "இல்லை", "வேண்டாம்", "no", "cancel", "wait", "not", "dont", "don't", "stop", "nope",
}  # fmt: skip
# Malayalam/Telugu/Kannada words (kural/core/languages.py): yes words only once that
# language is reviewed; no words always (declining is the safe outcome).
_EXTRA_YES, _EXTRA_NO = confirm_words()
ACCEPT = frozenset(BASE_ACCEPT | _EXTRA_YES)
NEGATIONS = frozenset(BASE_NEGATIONS | _EXTRA_NO)

# Keep Indic letters and their vowel signs (combining marks aren't \w): Tamil, Telugu,
# Kannada, Malayalam.
_PUNCT = re.compile(r"[^\w\s\u0B80-\u0BFF\u0C00-\u0D7F']", re.UNICODE)


def normalise(utterance: str) -> list[str]:
    text = unicodedata.normalize("NFC", utterance).casefold()
    text = _PUNCT.sub(" ", text)
    return [t for t in text.split() if t]


def is_confirmed(
    utterance: str,
    *,
    accept: frozenset[str] = ACCEPT,
    negations: frozenset[str] = NEGATIONS,
) -> bool:
    tokens = normalise(utterance)
    if not tokens or len(tokens) > 3:
        return False
    if any(t in negations or any(n in t for n in ("இல்லை", "வேண்டாம்")) for t in tokens):
        return False
    # Every token must be an affirmative ("yes yes", "சரி ok" fine; "yes maybe" not).
    return all(t in accept for t in tokens)


# Below this STT confidence a "yes" is never accepted: we ask again instead. A "no" is
# honoured at any confidence, because declining is always the safe outcome.
MIN_YES_CONFIDENCE = 0.80
# After this many silent or unclear answers the step is declined (never assumed yes),
# so the user is not trapped in a loop and nothing happens without a clear yes.
MAX_SILENCES = 2
MAX_UNCLEAR = 3

Verdict = Literal["yes", "no", "unclear", "silence"]


def classify(
    utterance: str,
    *,
    confidence: float | None = None,
    silence: bool = False,
    accept: frozenset[str] = ACCEPT,
    negations: frozenset[str] = NEGATIONS,
) -> Verdict:
    """Deterministic verdict.

    ``confidence`` is the STT confidence for spoken input; ``None`` means typed text
    (the permanent text fallback), which is taken as exactly what the user entered.
    ``accept``/``negations`` default to the live word lists; only the language eval
    passes others, to measure draft word lists before they are reviewed.
    """
    tokens = normalise(utterance)
    if silence or not tokens:
        return "silence"
    if any(t in negations or "இல்லை" in t or "வேண்டாம்" in t for t in tokens):
        return "no"
    if is_confirmed(utterance, accept=accept, negations=negations):
        if confidence is not None and confidence < MIN_YES_CONFIDENCE:
            return "unclear"
        return "yes"
    return "unclear"
