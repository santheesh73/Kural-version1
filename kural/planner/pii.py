"""PII placeholdering: numbers, ids and contact details are swapped for opaque
placeholders BEFORE any text is put in a prompt, and swapped back only after the
model's output has been validated.

The model therefore never sees a service number, phone, Aadhaar, PAN, e-mail, PIN or
date. It can still *route* a value ("⟦NUM1⟧ is the service number") by copying the
placeholder into a slot. A placeholder the model invents is rejected, never guessed.

Residual risk (documented in docs/planner.md): personal *names* and street addresses
in free text are not detected and do reach the model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Order matters: the more specific shapes are taken first.
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.UNICODE)),
    # PAN (ABCDE1234F) and other letter+digit ids such as IFSC or vehicle numbers.
    (
        "ID",
        re.compile(r"(?<![\w⟦])(?=[A-Za-z0-9]*\d)(?=[A-Za-z0-9]*[A-Za-z])[A-Za-z0-9]{6,}(?![\w⟧])"),
    ),
    # Any run of 4+ digits, allowing single spaces/hyphens/slashes/dots between groups
    # ("1234 5678 9012", "98765-43210", "15/12/2026", "+91 98765 43210").
    ("NUM", re.compile(r"\+?(?<!\d)\d(?:[ \-/.]?\d){3,}(?!\d)")),
)
PLACEHOLDER = re.compile(r"⟦([A-Z]+)(\d+)⟧")


@dataclass
class Masked:
    text: str
    values: dict[str, str] = field(default_factory=dict)  # placeholder -> raw text

    def restore(self, value: str, *, digits_only: bool = False) -> str:
        """Put raw values back into a validated slot value. For digit slots a NUM
        placeholder becomes digits only (spoken separators are not part of it)."""

        def sub(m: re.Match[str]) -> str:
            raw = self.values[m.group(0)]
            if m.group(1) != "NUM" or not digits_only:
                return raw
            # "+91 98765 43210" is the 10-digit number with the country code spoken.
            return re.sub(r"\D", "", re.sub(r"^\+91[ \-]?", "", raw))

        return PLACEHOLDER.sub(sub, value)

    def unknown(self, value: str) -> bool:
        """True if ``value`` names a placeholder that was never issued."""
        return any(m.group(0) not in self.values for m in PLACEHOLDER.finditer(value))


def mask(text: str) -> Masked:
    # Brackets are removed first so the user can't smuggle in a fake placeholder.
    out = Masked(re.sub(r"[⟦⟧]", "", text))
    counters: dict[str, int] = {}
    for kind, pat in _PATTERNS:

        def repl(m: re.Match[str], kind: str = kind) -> str:
            counters[kind] = counters.get(kind, 0) + 1
            ph = f"⟦{kind}{counters[kind]}⟧"
            out.values[ph] = m.group(0)
            return ph

        out.text = pat.sub(repl, out.text)
    return out
