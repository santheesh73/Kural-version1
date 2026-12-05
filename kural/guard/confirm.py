"""Deterministic spoken-confirmation matcher. NOT an LLM.

Fail closed: anything that isn't clearly and only an affirmative is "not confirmed".
"""

from __future__ import annotations

import re
import unicodedata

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


def classify(utterance: str) -> str:
    """'yes' | 'no' | 'unclear'. 'no' only when a negation is clearly present."""
    if is_confirmed(utterance):
        return "yes"
    tokens = normalise(utterance)
    if any(t in NEGATIONS or "இல்லை" in t or "வேண்டாம்" in t for t in tokens):
        return "no"
    return "unclear"
