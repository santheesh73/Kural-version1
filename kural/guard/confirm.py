"""Deterministic spoken-confirmation matcher. NOT an LLM.

Fail closed: anything that isn't clearly and only an affirmative is "not confirmed".
"""

from __future__ import annotations

import re
import unicodedata
from typing import Literal

ACCEPT = {"ஆம்", "ஆமா", "சரி", "ஆமாம்", "yes", "yeah", "confirm", "ok", "okay"}
NEGATIONS = {"இல்லை", "வேண்டாம்", "no", "cancel", "wait", "not", "dont", "don't", "stop", "nope"}

_PUNCT = re.compile(r"[^\w\s஀-௿']", re.UNICODE)


def normalise(utterance: str) -> list[str]:
    text = unicodedata.normalize("NFC", utterance).casefold()
    text = _PUNCT.sub(" ", text)
    return [t for t in text.split() if t]


def is_confirmed(utterance: str) -> bool:
    tokens = normalise(utterance)
    if not tokens or len(tokens) > 3:
        return False
    if any(t in NEGATIONS or any(n in t for n in ("இல்லை", "வேண்டாம்")) for t in tokens):
        return False
    # Every token must be an affirmative ("yes yes", "சரி ok" fine; "yes maybe" not).
    return all(t in ACCEPT for t in tokens)


# Below this STT confidence a "yes" is never accepted: we ask again instead. A "no" is
# honoured at any confidence, because declining is always the safe outcome.
MIN_YES_CONFIDENCE = 0.80
# After this many silent or unclear answers the step is declined (never assumed yes),
# so the user is not trapped in a loop and nothing happens without a clear yes.
MAX_SILENCES = 2
MAX_UNCLEAR = 3

Verdict = Literal["yes", "no", "unclear", "silence"]


def classify(utterance: str, *, confidence: float | None = None, silence: bool = False) -> Verdict:
    """Deterministic verdict.

    ``confidence`` is the STT confidence for spoken input; ``None`` means typed text
    (the permanent text fallback), which is taken as exactly what the user entered.
    """
    tokens = normalise(utterance)
    if silence or not tokens:
        return "silence"
    if any(t in NEGATIONS or "இல்லை" in t or "வேண்டாம்" in t for t in tokens):
        return "no"
    if is_confirmed(utterance):
        if confidence is not None and confidence < MIN_YES_CONFIDENCE:
            return "unclear"
        return "yes"
    return "unclear"
