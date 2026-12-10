"""The form copilot: one question at a time, then a review (docs/form-copilot.md).

A pure state machine over a signed skill's ``form``. It never plans, mints, browses or
calls a model: answers are checked by the skill's own slot rules (``SlotSpec.accepts``)
and commands ("back", "skip", "change mobile number", "ready") come from fixed word
lists, never inferred. The values it gathers only become a run when the user says
"ready"; the Guard then reads the whole form back and mints ONE form-scoped token over
every field (``kural.guard.values.form_values_hash``), so nothing here can send anything.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from kural.contracts.common import Bilingual
from kural.contracts.skill import Skill, SlotSpec
from kural.core.i18n import t
from kural.guard.confirm import normalise as words_of
from kural.guard.readback import label_of, spoken_value
from kural.guard.values import form_fields
from kural.voice.normalise import normalise as numbers_of

Mode = Literal["asking", "review"]
Event = Literal["asked", "retry", "review", "ready", "need_file"]
MAX_RETRIES = 3

# Whole-utterance commands (after casefold + punctuation strip). Fixed lists, so a
# value can never be mistaken for a command by a model.
_BACK = {("back",), ("go", "back"), ("previous",), ("பின்னால்",), ("முந்தைய", "கேள்வி")}
_SKIP = {("skip",), ("skip", "it"), ("தவிர்",), ("தவிர்க்கவும்",), ("வேண்டாம்",)}
_READY = {("ready",), ("i'm", "ready"), ("fill", "the", "form"), ("தயார்",), ("நிரப்பு",)}
_REVIEW = {("review",), ("read", "all"), ("read", "it", "all"), ("சரிபார்",), ("எல்லாம்", "படி")}
_CHANGE = ("change", "மாற்று")
_DATE_DIGITS = re.compile(r"\d+")


class CopilotState(BaseModel):
    """Kept between turns (encrypted at rest: it holds the answers)."""

    model_config = ConfigDict(extra="forbid")

    values: dict[str, str] = Field(default_factory=dict)
    cursor: int = 0
    mode: Mode = "asking"
    # Set by "change X" from the review: after the answer, go back to the review.
    returning: bool = False
    retries: int = 0


@dataclass(frozen=True)
class Turn:
    event: Event
    say: Bilingual


def _fmt(msg: Bilingual, **kw: tuple[str, str]) -> Bilingual:
    return Bilingual(
        ta=msg.ta.format(**{k: v[0] for k, v in kw.items()}),
        en=msg.en.format(**{k: v[1] for k, v in kw.items()}),
    )


def _join(*msgs: Bilingual) -> Bilingual:
    return Bilingual(
        ta=" ".join(m.ta for m in msgs if m.ta), en=" ".join(m.en for m in msgs if m.en)
    )


def current_field(skill: Skill, st: CopilotState) -> str | None:
    names = form_fields(skill)
    return names[st.cursor] if st.mode == "asking" and st.cursor < len(names) else None


def answered(skill: Skill, st: CopilotState) -> int:
    return sum(1 for f in form_fields(skill) if f in st.values)


def complete(skill: Skill, st: CopilotState) -> bool:
    return all(f in st.values for f in form_fields(skill))


def question(skill: Skill, st: CopilotState) -> Bilingual:
    """The pending question (also what "repeat" says)."""
    name = current_field(skill, st)
    if name is None:
        return t("form.done")
    n, total = str(st.cursor + 1), str(len(form_fields(skill)))
    return _join(_fmt(t("form.question"), n=(n, n), total=(total, total)), skill.slots[name].ask)


def heard(skill: Skill, name: str, value: str) -> Bilingual:
    """What Kural repeats after each answer: masked exactly as the Guard read-back."""
    spec = skill.slots[name]
    return _fmt(
        t("form.heard"),
        label=(label_of(skill, name, "ta"), label_of(skill, name, "en")),
        value=(spoken_value(spec, value, "ta"), spoken_value(spec, value, "en")),
    )


def summary(skill: Skill, st: CopilotState) -> Bilingual:
    """Every answer, section by section (unanswered fields are left out)."""
    assert skill.form is not None
    out: dict[str, list[str]] = {"ta": [], "en": []}
    for sec in skill.form.sections:
        for lang in ("ta", "en"):
            parts = [
                f"{label_of(skill, f, lang)}: {spoken_value(skill.slots[f], st.values[f], lang)}"
                for f in sec.fields
                if f in st.values
            ]
            if parts:
                title = sec.title.ta if lang == "ta" else sec.title.en
                out[lang].append(f"{title}: " + "; ".join(parts))
    return Bilingual(ta=". ".join(out["ta"]) + ".", en=". ".join(out["en"]) + ".")


def parse(spec: SlotSpec, text: str) -> str | None:
    """The value to check against the slot's rules, or None. Never "corrects" an answer:
    only spacing, spoken numbers and date separators are normalised."""
    if spec.type == "file":
        return None  # a file only arrives as an attachment, never as words
    said = unicodedata.normalize("NFC", text).strip()
    if spec.type == "digits":
        digits = "".join(c for c in numbers_of(said) if c.isdigit())
        return digits or None
    if spec.type == "date":
        parts = _DATE_DIGITS.findall(numbers_of(said))
        if len(parts) == 1 and len(parts[0]) == 8:
            parts = [parts[0][:2], parts[0][2:4], parts[0][4:]]
        if len(parts) != 3:
            return None
        d, m, y = parts
        return f"{d.zfill(2)}/{m.zfill(2)}/{y}"
    if spec.choices is not None:
        key = " ".join(words_of(numbers_of(said)))
        for c in spec.choices:
            if key == c.casefold() or key.replace(" ", "_") == c.casefold():
                return c
        return None
    return " ".join(said.split()) or None


def _field_named(skill: Skill, words: list[str]) -> str | None:
    """'change mobile number' -> mobile. Matched against labels and names only."""
    said = " ".join(words)
    if not said:
        return None
    for name in form_fields(skill):
        names = {
            name.replace("_", " "),
            label_of(skill, name, "ta").casefold(),
            label_of(skill, name, "en").casefold(),
        }
        if said in names:
            return name
    return None


def _advance(skill: Skill, st: CopilotState) -> Turn | None:
    """Move to the next unanswered field, or to the review."""
    st.retries = 0
    names = form_fields(skill)
    if st.returning:
        st.returning = False
    else:
        for i in range(st.cursor + 1, len(names)):
            if names[i] not in st.values:
                st.cursor = i
                return None
    nxt = next((i for i, f in enumerate(names) if f not in st.values), None)
    if nxt is not None:
        st.cursor = nxt
        return None
    st.mode = "review"
    return Turn("review", _join(summary(skill, st), t("form.done")))


def _next_question(skill: Skill, st: CopilotState, before: Bilingual) -> Turn:
    done = _advance(skill, st)
    if done is not None:
        return Turn("review", _join(before, done.say))
    return _ask(skill, st, before)


def _ask(skill: Skill, st: CopilotState, before: Bilingual | None = None) -> Turn:
    name = current_field(skill, st)
    assert name is not None
    q = question(skill, st)
    say = _join(before, q) if before is not None else q
    if skill.slots[name].type == "file":
        return Turn("need_file", say)
    return Turn("asked", say)


def begin(skill: Skill, st: CopilotState) -> Turn:
    """Start, or resume a saved draft where it stopped."""
    if st.mode == "review":
        return Turn("review", _join(summary(skill, st), t("form.done")))
    if current_field(skill, st) in st.values:
        done = _advance(skill, st)
        if done is not None:
            return done
    return _ask(skill, st)


def answer(skill: Skill, st: CopilotState, text: str) -> Turn:
    words = words_of(text)
    key = tuple(words)
    if st.mode == "review":
        return _on_review(skill, st, key, words)
    name = current_field(skill, st)
    assert name is not None
    spec = skill.slots[name]
    if key in _BACK:
        if st.cursor == 0:
            return _ask(skill, st, t("form.first"))
        st.cursor, st.retries = st.cursor - 1, 0
        return _ask(skill, st)
    if key in _SKIP:
        if not spec.optional:
            return _ask(skill, st, t("form.required"))
        st.values[name] = ""
        return _next_question(skill, st, t("form.skipped"))
    if words and words[0] in _CHANGE:
        target = _field_named(skill, words[1:])
        if target is not None:
            st.cursor, st.retries = form_fields(skill).index(target), 0
            st.returning = complete(skill, st)
            return _ask(skill, st)
    return give(skill, st, text)


def give(skill: Skill, st: CopilotState, text: str) -> Turn:
    """An answer to the current question, taken as a value (never as a command)."""
    if st.mode == "review":
        return Turn("review", t("form.which_field"))
    name = current_field(skill, st)
    assert name is not None
    spec = skill.slots[name]
    if spec.type == "file":
        return Turn("need_file", _join(t("form.attach"), question(skill, st)))
    value = parse(spec, text)
    if value is None or value == "" or not spec.accepts(value):
        st.retries += 1
        if st.retries >= MAX_RETRIES:
            # Don't trap the user: the draft is kept and they can carry on later.
            st.retries = 0
            return _ask(skill, st, _join(t("form.retry"), t("form.which_field")))
        return _ask(skill, st, t("form.retry"))
    st.values[name] = value
    return _next_question(skill, st, heard(skill, name, value))


def attach(skill: Skill, st: CopilotState, ref: str) -> Turn:
    """A scanned attachment for the current (file) field. ``ref`` is
    ``sha256:<hex>:<kind>``: the token later binds to exactly this file."""
    name = current_field(skill, st)
    if name is None or skill.slots[name].type != "file":
        target = next((f for f in form_fields(skill) if skill.slots[f].type == "file"), None)
        if target is None:
            return Turn("retry", t("form.retry"))
        name = target
    if not skill.slots[name].accepts(ref):
        return Turn("retry", t("form.file_refused"))
    st.values[name] = ref
    if st.mode == "asking" and current_field(skill, st) == name:
        return _next_question(skill, st, heard(skill, name, ref))
    return Turn("review" if st.mode == "review" else "asked", heard(skill, name, ref))


def _on_review(skill: Skill, st: CopilotState, key: tuple[str, ...], words: list[str]) -> Turn:
    if key in _READY:
        return Turn("ready", t("form.sent_to_site"))
    if key in _REVIEW:
        return Turn("review", _join(summary(skill, st), t("form.done")))
    if words and words[0] in _CHANGE:
        target = _field_named(skill, words[1:])
        if target is not None:
            st.mode, st.cursor, st.returning, st.retries = (
                "asking",
                form_fields(skill).index(target),
                True,
                0,
            )
            return _ask(skill, st)
    if key in _BACK:
        st.mode, st.cursor, st.returning = "asking", len(form_fields(skill)) - 1, True
        return _ask(skill, st)
    return Turn("review", t("form.which_field"))


def change(skill: Skill, st: CopilotState, name: str) -> Turn:
    """Jump to one field (the PWA's "Change" button)."""
    names = form_fields(skill)
    if name not in names:
        return Turn("retry", t("form.which_field"))
    st.returning = complete(skill, st)
    st.mode, st.cursor, st.retries = "asking", names.index(name), 0
    return _ask(skill, st)


def ready(skill: Skill, st: CopilotState) -> bool:
    """Every field answered and valid by the signed skill's rules."""
    return all(f in st.values and skill.slots[f].accepts(st.values[f]) for f in form_fields(skill))
