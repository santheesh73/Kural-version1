"""Languages beyond Tamil and English (Malayalam, Telugu, Kannada) and their review state.

Tamil and English are the base languages: every user-facing string exists in both
(``kural/core/i18n.py``). Malayalam, Telugu and Kannada come from catalogues in
``kural/core/translations/{ml,te,kn}.json``. Every entry carries a review status, and the
rule is enforced here, in code:

* **Unreviewed text is never used.** ``text()`` refuses a ``pending_review`` entry.
* **A language is available only when everything a user relies on to stay safe is
  reviewed**: every confirmation, read-back, helper and run-outcome message
  (``CRITICAL``), the digit words, the currency words and the yes/no word lists. Until
  then the language can't be chosen for a conversation at all (``is_available``), so a
  user never hears a machine-drafted confirmation or read-back.
* Unreviewed **no** words still count as "no" in the confirm matcher (declining is
  always safe); unreviewed **yes** words never count as "yes"
  (``kural/guard/confirm.py``).

Reviews happen in the Forge (v2 Phase 8) by a native speaker who did not draft the text.
This module only reads the catalogues; it never changes a status.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import cache
from importlib import resources
from typing import Literal

from kural.contracts.common import Bilingual

LangCode = Literal["ta", "en", "ml", "te", "kn"]
ExtraLang = Literal["ml", "te", "kn"]
BASE: tuple[LangCode, ...] = ("ta", "en")
EXTRA: tuple[ExtraLang, ...] = ("ml", "te", "kn")
ALL: tuple[LangCode, ...] = BASE + EXTRA
Status = Literal["pending_review", "reviewed"]

# Message keys whose wording decides what a user agrees to, or tells them what happened.
# A language with any of these unreviewed can't be used (module docstring).
CRITICAL_PREFIXES = ("confirm.", "guardian.", "captcha.", "run.")
CRITICAL_KEYS = frozenset(
    {
        "dialog.did_you_mean",
        "dialog.use_saved",
        "channel.confirm_elsewhere",
        "channel.secret_elsewhere",
        "channel.picture_elsewhere",
        "consent.required",
        "consent.withdrawn",
        "account.deletion_queued",
        "auth.reauth_required",
    }
)

# Unicode blocks, for per-turn language detection from what was typed or transcribed.
SCRIPTS: dict[LangCode, tuple[int, int]] = {
    "ta": (0x0B80, 0x0BFF),
    "ml": (0x0D00, 0x0D7F),
    "te": (0x0C00, 0x0C7F),
    "kn": (0x0C80, 0x0CFF),
}


class TranslationUnavailableError(LookupError):
    """Asked for text in a language, or an entry, that has not been reviewed."""


@dataclass(frozen=True)
class Entry:
    text: str
    status: Status


@dataclass(frozen=True)
class Catalogue:
    lang: ExtraLang
    name: dict[str, str]
    messages: dict[str, Entry]
    readback: dict[str, Entry]
    digits: tuple[str, ...]
    digits_status: Status
    rupees: str
    paise: str
    currency_status: Status
    yes: frozenset[str]
    no: frozenset[str]
    words_status: Status


def is_critical(key: str) -> bool:
    return key.startswith(CRITICAL_PREFIXES) or key in CRITICAL_KEYS


def _entry(d: dict[str, str]) -> Entry:
    status = d["status"]
    if status not in ("pending_review", "reviewed"):
        raise ValueError(f"unknown review status {status!r}")
    return Entry(d["text"], status)  # type: ignore[arg-type]  # checked just above


@cache
def catalogue(lang: ExtraLang) -> Catalogue:
    raw = json.loads(
        resources.files("kural.core.translations").joinpath(f"{lang}.json").read_text("utf-8")
    )
    if raw["lang"] != lang or len(raw["digits"]["words"]) != 10:
        raise ValueError(f"malformed catalogue for {lang}")
    words = raw["confirm_words"]
    return Catalogue(
        lang=lang,
        name=raw["name"],
        messages={k: _entry(v) for k, v in raw["messages"].items()},
        readback={k: _entry(v) for k, v in raw["readback"].items()},
        digits=tuple(raw["digits"]["words"]),
        digits_status=raw["digits"]["status"],
        rupees=raw["currency"]["rupees"],
        paise=raw["currency"]["paise"],
        currency_status=raw["currency"]["status"],
        yes=frozenset(w.casefold() for w in words["yes"]),
        no=frozenset(w.casefold() for w in words["no"]),
        words_status=words["status"],
    )


def missing_reviews(lang: ExtraLang) -> list[str]:
    """What still blocks a language: critical keys absent or unreviewed, and word lists."""
    from kural.core.i18n import MESSAGES  # i18n is the list of keys that exist

    cat = catalogue(lang)
    out = [
        f"message:{k}"
        for k in sorted(MESSAGES)
        if is_critical(k) and (k not in cat.messages or cat.messages[k].status != "reviewed")
    ]
    out += [f"readback:{k}" for k, e in cat.readback.items() if e.status != "reviewed"]
    if "ending_in" not in cat.readback:
        out.append("readback:ending_in")
    if cat.digits_status != "reviewed":
        out.append("digits")
    if cat.currency_status != "reviewed":
        out.append("currency")
    if cat.words_status != "reviewed":
        out.append("confirm_words")
    return out


def is_available(lang: str) -> bool:
    if lang in BASE:
        return True
    if lang not in EXTRA:
        return False
    return not missing_reviews(lang)


def available() -> tuple[LangCode, ...]:
    return tuple(code for code in ALL if is_available(code))


def text(key: str, lang: LangCode) -> str:
    """A message in ``lang``. Tamil and English always; others only when reviewed.

    In an available language a non-critical key that is missing or unreviewed falls back
    to English (never to a draft). Critical keys can't fall back: availability already
    requires every one of them to be reviewed.
    """
    from kural.core.i18n import MESSAGES

    base = MESSAGES[key]
    if lang == "ta":
        return base.ta
    if lang == "en":
        return base.en
    if not is_available(lang):
        raise TranslationUnavailableError(f"{lang} is not reviewed")
    entry = catalogue(lang).messages.get(key)
    if entry is None or entry.status != "reviewed":
        if is_critical(key):  # unreachable while is_available holds; fail closed anyway
            raise TranslationUnavailableError(f"{lang}:{key}")
        return base.en
    return entry.text


def name_of(lang: ExtraLang) -> Bilingual:
    n = catalogue(lang).name
    return Bilingual(ta=n["ta"], en=n["en"])


def unavailable_message(lang: ExtraLang) -> Bilingual:
    """ "Malayalam isn't ready yet", in Tamil and English (never in the draft language)."""
    from kural.core.i18n import t

    name, msg = name_of(lang), t("lang.unavailable")
    return Bilingual(ta=msg.ta.format(name=name.ta), en=msg.en.format(name=name.en))


def digit_words(lang: LangCode) -> tuple[str, ...]:
    """Spoken digits for a reviewed language (used by read-backs)."""
    if lang in BASE:
        raise ValueError("base-language digits live in kural.guard.readback")
    if not is_available(lang):
        raise TranslationUnavailableError(f"{lang} digits are not reviewed")
    return catalogue(lang).digits


def confirm_words() -> tuple[frozenset[str], frozenset[str]]:
    """(extra yes words, extra no words) for the confirm matcher.

    Yes words only from available (fully reviewed) languages. No words from every
    catalogue, reviewed or not: an extra way to decline can only make Kural do less.
    """
    yes: set[str] = set()
    no: set[str] = set()
    for lang in EXTRA:
        cat = catalogue(lang)
        no |= cat.no
        if is_available(lang):
            yes |= cat.yes
    return frozenset(yes), frozenset(no)


_LETTER = re.compile(r"\w", re.UNICODE)


def detect_script(text_: str) -> LangCode | None:
    """The Indic script most of the letters are in, or None.

    Latin text returns None rather than "en": Tamil is often typed in Latin letters
    ("en current bill evvalavu"), so Latin alone doesn't say which language it is.
    """
    counts: dict[LangCode, int] = {}
    for ch in text_:
        cp = ord(ch)
        for code, (lo, hi) in SCRIPTS.items():
            if lo <= cp <= hi:
                counts[code] = counts.get(code, 0) + 1
                break
    if not counts:
        return None
    return max(counts, key=lambda c: counts[c])


# "Speak in Malayalam", "മലയാളം", "Telugu lo matladu"…: a short request naming a language.
_LANG_NAMES: dict[str, LangCode] = {
    "tamil": "ta", "தமிழ்": "ta", "thamizh": "ta", "tamizh": "ta",
    "english": "en", "ஆங்கிலம்": "en", "ingilish": "en",
    "malayalam": "ml", "മലയാളം": "ml", "மலையாளம்": "ml",
    "telugu": "te", "తెలుగు": "te", "தெலுங்கு": "te",
    "kannada": "kn", "ಕನ್ನಡ": "kn", "கன்னடம்": "kn",
}  # fmt: skip
_FILLER = {
    "in", "speak", "talk", "please", "language", "change", "to", "switch", "use", "lo",
    "il", "la", "le", "pesu", "pesunga", "பேசு", "பேசுங்கள்", "பேசுங்க", "மொழி", "matladu",
    "mathadi", "samsarikku", "സംസാരിക്കൂ", "మాట్లాడండి", "ಮಾತನಾಡಿ",
}  # fmt: skip


def language_request(utterance: str) -> LangCode | None:
    """A whole-utterance request to switch language, or None. Deterministic, like the
    voice commands: a language name inside a longer request is not a switch."""
    words = re.findall(r"[\w஀-௿ఀ-ൿ]+", utterance.casefold())
    named = [_LANG_NAMES[w] for w in words if w in _LANG_NAMES]
    rest = [w for w in words if w not in _LANG_NAMES and w not in _FILLER]
    if len(named) == 1 and not rest and len(words) <= 4:
        return named[0]
    return None
