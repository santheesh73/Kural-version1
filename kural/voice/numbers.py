"""Speaking numbers/currency for elderly users: digit-by-digit option, Tamil words."""

from __future__ import annotations

from kural.guard.readback import digits_spoken

__all__ = ["digits_spoken", "speak_amount"]


def speak_amount(amount: str, lang: str) -> str:
    rupees, _, paise = amount.partition(".")
    if lang == "ta":
        out = f"{rupees} ரூபாய்"
        return out + (f" {paise} பைசா" if paise and paise != "00" else "")
    out = f"{rupees} rupees"
    return out + (f" and {paise} paise" if paise and paise != "00" else "")
