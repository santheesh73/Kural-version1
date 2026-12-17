"""Skill schema (v1) — the source of truth for compiled website workflows.

Every rule here is a security control (see docs/security-controls.md and
docs/skill-format.md). Unknown fields are rejected everywhere.
"""

from __future__ import annotations

import re
import string
from datetime import date
from enum import StrEnum
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, model_validator

from kural.contracts.common import Bilingual, Multilingual, Strict


class Risk(StrEnum):
    READ = "read"
    WRITE = "write"
    IRREVERSIBLE = "irreversible"


class Action(StrEnum):
    GOTO = "goto"
    FILL = "fill"
    CLICK = "click"
    SELECT = "select"
    CHECK = "check"
    WAIT_FOR = "wait_for"
    EXTRACT = "extract"
    DOWNLOAD = "download"
    # A human-verification challenge the SKILL expects (e.g. an image CAPTCHA on a bill
    # status form). Kural never solves it: it pauses, shows the user the challenge (or
    # plays the site's own audio version), and types back only what a human answers
    # through the one-time secret channel. See docs/live-skills.md.
    CAPTCHA = "captcha"
    # v2 form copilot: attach a file the user chose for a ``file`` slot. The file reaches
    # the worker only for this run (encrypted, minutes), and its sha256 is the slot value,
    # so the confirmation token binds to the exact file.
    UPLOAD = "upload"


FILE_KINDS = ("pdf", "png", "jpeg")
# A file slot's value: the sha256 of the bytes and their kind, never a name or a path.
FILE_VALUE = re.compile(r"^sha256:[0-9a-f]{64}:(pdf|png|jpeg)$")


class SlotSpec(Strict):
    type: Literal["digits", "text", "date", "choice", "enum", "file"]
    length: int | None = Field(default=None, ge=1, le=64)
    pattern: str | None = None
    choices: list[str] | None = None
    pii: bool = False
    speak_as: Literal["full", "last4", "digits"] = "full"
    # If set, a saved (encrypted) profile value may fill this slot; Kural offers it
    # by its last 4 digits ("use your saved number ending 4417?").
    profile_field: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{0,63}$")
    ask: Bilingual
    # v2: what the field is called in read-backs ("Date of birth"); default: its name.
    label: Bilingual | None = None
    # v2 forms: the user may skip it ("skip"); it is then typed as "".
    optional: bool = False
    # v2 text slots: longest accepted answer (a form field is typed into a page).
    max_len: int = Field(default=100, ge=1, le=500)

    @model_validator(mode="after")
    def _shape(self) -> SlotSpec:
        if self.type in ("choice", "enum") and not self.choices:
            raise ValueError("choice/enum slots need choices")
        if self.type not in ("choice", "enum") and self.choices:
            raise ValueError("only choice/enum slots may have choices")
        if self.pattern is not None:
            re.compile(self.pattern)  # must be a valid regex
        if self.type == "file" and (self.pattern or self.length or self.profile_field):
            raise ValueError("file slots take no pattern, length or profile field")
        if self.pii and self.speak_as == "full":
            # PII is only ever spoken/shown as last 4 (or digit by digit for non-PII ids).
            raise ValueError("pii slots must not be spoken in full")
        return self

    def accepts(self, value: str) -> bool:
        """Validate a resolved value before it is ever typed into a page."""
        if self.type == "file":
            return FILE_VALUE.fullmatch(value) is not None
        if value == "" and self.optional:
            return True
        if len(value) > self.max_len:
            return False
        if self.length is not None and len(value) != self.length and self.type == "digits":
            return False
        if self.type == "digits" and not value.isdigit():
            return False
        if self.choices is not None and value not in self.choices:
            return False
        return self.pattern is None or re.fullmatch(self.pattern, value) is not None


# Anything that looks like a CSS/XPath/engine selector is rejected: semantic locators
# survive cosmetic site changes and can't be steered by injected DOM attributes.
_SELECTOR_SMELL = re.compile(r"^(css=|xpath=|//|\.\w|#\w|\[|text=|id=|data-)|>>|::|\[@|:nth-|\s>\s")


class Locator(Strict):
    role: str | None = None
    name: str | None = None
    label: str | None = None
    text: str | None = None
    placeholder: str | None = None

    @model_validator(mode="after")
    def _semantic_only(self) -> Locator:
        kinds = [
            self.role is not None,
            self.label is not None,
            self.text is not None,
            self.placeholder is not None,
        ]
        if sum(kinds) != 1:
            raise ValueError(
                "locator must be exactly one of {role,name}, {label}, {text}, {placeholder}"
            )
        if self.role is not None and not self.name:
            raise ValueError("role locator requires a name")
        if self.role is None and self.name is not None:
            raise ValueError("name only allowed with role")
        for v in (self.role, self.name, self.label, self.text, self.placeholder):
            if v is not None and _SELECTOR_SMELL.search(v):
                raise ValueError("CSS/XPath selectors are forbidden; use semantic locators")
        return self


class PostCondition(Strict):
    url_matches: str | None = None
    text_visible: str | None = None
    element_visible: Locator | None = None
    download_present: bool | None = None


class CaptchaSpec(Strict):
    """Where the challenge is. ``locator`` on the step is the answer field."""

    image: Locator | None = None  # the challenge picture (captured as that element only)
    audio: Locator | None = None  # control that plays the site's own audio challenge

    @model_validator(mode="after")
    def _some(self) -> CaptchaSpec:
        if self.image is None and self.audio is None:
            raise ValueError("captcha needs an image and/or an audio locator")
        return self


# --- What a control says it does (audit K-05) ----------------------------------------------
# A step's `risk` is what decides whether the Guard demands a confirmation token, and it used
# to be only the author's label: a "Submit request" click marked `risk: read` skipped the
# Guard entirely. The target's own accessible name is not the author's to choose (the
# locator must match what the page really calls the control), so the schema classifies it:
#   HARD words (pay, delete, confirm, cancel, ...): never a read, with no exception.
#   SOFT words (submit, send, save, go, next, ...): a read only if the step says
#   `lookup: true` (a search form that happens to say "Submit"), which the Forge shows the
#   reviewer as its own risk line.
# Words are matched as whole tokens, in English and Tamil.
_COMMIT_HARD = frozenset(
    {
        "pay", "payment", "paynow", "purchase", "buy", "order", "checkout", "book", "reserve",
        "delete", "remove", "cancel", "revoke", "terminate", "deactivate", "unsubscribe",
        "confirm", "approve", "authorise", "authorize", "sign", "withdraw", "deposit",
        "transfer", "donate", "register", "enrol", "enroll", "apply", "subscribe",
        "செலுத்து", "செலுத்தவும்", "பணம்", "உறுதி", "உறுதிசெய்", "ரத்து", "நீக்கு",
        "விண்ணப்பி", "விண்ணப்பிக்கவும்", "பதிவுசெய்", "முன்பதிவு", "அங்கீகரி",
    }
)  # fmt: skip
_COMMIT_SOFT = frozenset(
    {
        "submit", "send", "save", "update", "change", "proceed", "go", "continue", "next",
        "ok", "okay", "done", "finish", "complete", "yes", "accept", "agree", "post",
        "சமர்ப்பி", "சமர்ப்பிக்கவும்", "அனுப்பு", "அனுப்பவும்", "சேமி", "தொடர்", "சரி",
    }
)  # fmt: skip
_WORD = re.compile(r"[\w\u0B80-\u0BFF]+", re.UNICODE)


def _target_words(loc: Locator | None) -> set[str]:
    if loc is None:
        return set()
    text = " ".join(v for v in (loc.name, loc.label, loc.text, loc.placeholder) if v)
    words = [w.casefold() for w in _WORD.findall(text)]
    # "Sign in"/"Log in" opens a session; it is not signing a document. Only the
    # exact "sign in" pair is let through, so "Sign the form" is still a hard word.
    keep = [w for i, w in enumerate(words) if not (w == "sign" and words[i + 1 : i + 2] == ["in"])]
    return set(keep)


def commit_kind(action: Action, loc: Locator | None) -> Literal["hard", "soft", ""]:
    """How strongly this step's target says it commits something ("" = nothing it says).

    Judged from the action and the target's own words, never from the author's `risk`
    label: that label is exactly what a hostile or careless draft gets wrong (K-05).
    A submit-like word (soft) only matters on a click: ticking "I agree" fills a field,
    it does not send the form.
    """
    if action not in (Action.CLICK, Action.CHECK):
        return ""
    words = _target_words(loc)
    if words & _COMMIT_HARD:
        return "hard"
    if action == Action.CLICK and words & _COMMIT_SOFT:
        return "soft"
    return ""


_NEEDS_LOCATOR = (
    Action.CAPTCHA,
    Action.FILL,
    Action.CLICK,
    Action.SELECT,
    Action.CHECK,
    Action.EXTRACT,
    Action.DOWNLOAD,
    Action.UPLOAD,
)


class Step(Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    action: Action
    url: str | None = None
    locator: Locator | None = None
    value: str | None = None
    risk: Risk = Risk.READ
    secret: bool = False
    guardian_required: bool = False
    post: PostCondition | None = None
    timeout_ms: int = Field(default=10_000, ge=100, le=120_000)
    # Spoken while the step runs, so the user never sits in more than ~3 s of silence.
    progress: Bilingual | None = None
    extract_as: str | None = None
    # Secret steps only: what Kural asks for, and which keypad the PWA shows.
    secret_prompt: Bilingual | None = None
    input_kind: Literal["numeric", "text"] = "numeric"
    captcha: CaptchaSpec | None = None
    # A click that only runs a read-only lookup but is labelled like a commit ("Submit" on a
    # search form). Valid only on a read click; the Forge review lists every such step.
    lookup: bool = False

    @model_validator(mode="after")
    def _shape(self) -> Step:
        if self.action == Action.GOTO and not self.url:
            raise ValueError(f"step {self.id}: goto requires url")
        if self.action != Action.GOTO and self.url:
            raise ValueError(f"step {self.id}: only goto may have url")
        if self.action in _NEEDS_LOCATOR and self.locator is None:
            raise ValueError(f"step {self.id}: {self.action} requires locator")
        if self.secret and self.action != Action.FILL:
            raise ValueError(f"step {self.id}: secret steps must be fill")
        if self.secret_prompt is not None and not self.secret:
            raise ValueError(f"step {self.id}: secret_prompt only on secret steps")
        if self.secret and self.value is not None:
            # The value of a secret step only ever comes from the one-time secret channel.
            raise ValueError(f"step {self.id}: secret steps must not template a value")
        if (self.action == Action.CAPTCHA) != (self.captcha is not None):
            raise ValueError(f"step {self.id}: captcha steps (only) need a captcha spec")
        if self.action == Action.CAPTCHA and (
            self.risk != Risk.READ or self.value is not None or self.secret
        ):
            # The answer only ever comes from a human via the secret channel, and getting
            # past a challenge is never itself a write.
            raise ValueError(f"step {self.id}: captcha steps are read, with no value")
        kind = commit_kind(self.action, self.locator)
        if self.lookup and (self.action != Action.CLICK or self.risk != Risk.READ):
            raise ValueError(f"step {self.id}: lookup is only for a read click")
        if self.risk == Risk.READ and kind == "hard":
            raise ValueError(
                f"step {self.id}: its target ({_target_words(self.locator)}) pays, deletes, "
                "confirms or applies, so it cannot be risk: read; mark it write or irreversible"
            )
        if self.risk == Risk.READ and kind == "soft" and not self.lookup:
            raise ValueError(
                f"step {self.id}: a click named like a submit button cannot be risk: read; "
                "mark it write, or if it only runs a read-only lookup set `lookup: true` "
                "(the Forge review will show it)"
            )
        if self.risk == Risk.IRREVERSIBLE and not self.guardian_required:
            # Irreversible actions always need a second human (Guarantee 2).
            raise ValueError(f"step {self.id}: irreversible steps must set guardian_required")
        if self.guardian_required and self.risk == Risk.READ:
            raise ValueError(f"step {self.id}: guardian approval only applies to write steps")
        return self


# Free text read off a page is spoken to the user, so it is the one place where a
# hostile page could put words in Kural's mouth ("call this number and tell them your
# OTP"). A text extract is therefore short by default and may be pinned to a pattern
# authored in the (signed, reviewed) skill; see kural/executor/extractors.py.
MAX_PATTERN_LEN = 100


class ExtractSpec(Strict):
    locator: Locator
    type: Literal["currency", "date", "text", "number"]
    # Only for type text: the whole value must match (re.fullmatch). Recommended for
    # every text extract (references, statuses), so anything else fails the run.
    pattern: str | None = Field(default=None, min_length=1, max_length=MAX_PATTERN_LEN)
    # Only for type text: longer values fail (never silently truncated).
    max_len: int = Field(default=60, ge=1, le=200)

    @model_validator(mode="after")
    def _text_rules(self) -> ExtractSpec:
        if self.type != "text" and (self.pattern is not None or self.max_len != 60):
            raise ValueError("pattern/max_len apply only to text extracts")
        if self.pattern is not None:
            try:
                re.compile(self.pattern)
            except re.error as e:
                raise ValueError(f"invalid extract pattern: {e}") from e
        return self


class TosReview(Strict):
    url: str
    reviewed_on: date
    notes: str = Field(min_length=1)


_FIELD_RE = re.compile(r"^[a-z][a-z0-9_]*$")


def template_fields(template: str) -> list[str]:
    names: list[str] = []
    for _, field, spec, conv in string.Formatter().parse(template):
        if field is None:
            continue
        if spec or conv or not _FIELD_RE.match(field):
            raise ValueError(f"template field '{field}' must be a bare name")
        names.append(field)
    return names


def host_of(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


class ExampleUtterances(Strict):
    ta: list[str] = Field(default_factory=list)
    en: list[str] = Field(default_factory=list)


SkillLang = Literal["ta", "en", "ml", "te", "kn"]
_HANDLE = r"^[a-z0-9][a-z0-9_-]{0,39}$"
_BASE_LANGS: list[SkillLang] = ["ta", "en"]


class FormSection(Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    title: Multilingual
    # Slot names, asked in this order (v2 form copilot).
    fields: list[str] = Field(min_length=1)


class FormSpec(Strict):
    sections: list[FormSection] = Field(min_length=1)
    # The one step that submits the whole form. Its confirmation token has scope "form":
    # one values_hash over every field in form order, so any change voids it.
    submit_step: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    # The helper must also approve the whole submission (default on for long or
    # sensitive forms; see docs/form-copilot.md).
    guardian_required: bool = True


class Skill(Strict):
    # 1 = v1 skill (every v2 field takes its default); 2 = may use v2 fields.
    schema_version: Literal[1, 2] = 1
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    version: int = Field(ge=1)
    title: Bilingual
    description: Bilingual
    example_utterances: ExampleUtterances = Field(default_factory=ExampleUtterances)
    domain_allowlist: list[str] = Field(min_length=1)
    official_domains: list[str] = Field(min_length=1)
    tos_reviewed: TosReview
    requires_login: bool = False
    slots: dict[str, SlotSpec] = Field(default_factory=dict)
    steps: list[Step] = Field(min_length=1)
    extract: dict[str, ExtractSpec] = Field(default_factory=dict)
    speak: Multilingual
    on_failure: Multilingual
    # ---- v2 (schema_version 2) ----
    # Languages this skill's text is reviewed for. Tamil and English always.
    languages: list[SkillLang] = Field(default_factory=lambda: _BASE_LANGS.copy())
    # Extracts that are due dates, offered as reminders (v2 Phase 6).
    reminder_hints: list[str] = Field(default_factory=list)
    # Forge handles (never names, emails or phone numbers).
    contributors: list[str] = Field(default_factory=list)
    reviewers: list[str] = Field(default_factory=list)
    # Fixture pages under skills/fixtures/, run by the Forge sandbox before review.
    test_fixtures: list[str] = Field(default_factory=list)
    form: FormSpec | None = None
    # The explore run this skill was drafted from (v2 Phase 9), if any.
    explore_origin: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
    )

    @model_validator(mode="after")
    def _v2_rules(self) -> Skill:
        v2_used = (
            self.languages != ["ta", "en"]
            or self.reminder_hints
            or self.contributors
            or self.reviewers
            or self.test_fixtures
            or self.form is not None
            or self.explore_origin is not None
            or any(
                sp.type == "file" or sp.label is not None or sp.optional or sp.max_len != 100
                for sp in self.slots.values()
            )
            or any(st.action == Action.UPLOAD for st in self.steps)
            or any(getattr(m, x) for m in (self.speak, self.on_failure) for x in ("ml", "te", "kn"))
        )
        if self.schema_version == 1 and v2_used:
            raise ValueError("v2 fields need schema_version: 2")
        if not {"ta", "en"} <= set(self.languages) or len(set(self.languages)) != len(
            self.languages
        ):
            raise ValueError("languages must list ta and en, once each")
        for lang in ("ml", "te", "kn"):
            listed = lang in self.languages
            for name, m in (("speak", self.speak), ("on_failure", self.on_failure)):
                if listed and not getattr(m, lang):
                    raise ValueError(f"{name}.{lang} is required when {lang} is listed")
                if getattr(m, lang) and not listed:
                    raise ValueError(f"{name}.{lang} given but {lang} is not in languages")
        for h in self.reminder_hints:
            if h not in self.extract or self.extract[h].type != "date":
                raise ValueError(f"reminder_hints: '{h}' must name a date extract")
        for handle in (*self.contributors, *self.reviewers):
            if not re.fullmatch(_HANDLE, handle):
                raise ValueError(f"'{handle}' is not a Forge handle")
        for fx in self.test_fixtures:
            if fx.startswith("/") or ".." in fx.split("/") or not fx.endswith(".html"):
                raise ValueError(f"test fixture '{fx}' must be a relative .html path")
        if self.form is not None:
            seen: list[str] = [f for sec in self.form.sections for f in sec.fields]
            if len(seen) != len(set(seen)):
                raise ValueError("form: a field appears in more than one place")
            unknown = [f for f in seen if f not in self.slots]
            if unknown:
                raise ValueError(f"form: unknown slots {unknown}")
            self._form_rules(seen)
        return self

    def _form_rules(self, fields: list[str]) -> None:
        """The form token must cover exactly what the user reviewed: every field is
        typed before the submit step, nothing else is, and the submit step is the only
        write (so no other step can send part of the form unreviewed)."""
        assert self.form is not None
        ids = [st.id for st in self.steps]
        if self.form.submit_step not in ids:
            raise ValueError("form: submit_step must name a step")
        submit = self.step(self.form.submit_step)
        if submit.risk == Risk.READ:
            raise ValueError("form: submit_step must be a write or irreversible step")
        if self.form.guardian_required and not submit.guardian_required:
            raise ValueError("form: guardian_required must also be set on the submit step")
        writes = [st.id for st in self.steps if st.risk != Risk.READ]
        if writes != [submit.id]:
            raise ValueError("form: the submit step must be the only write step")
        typed: list[str] = []
        for st in self.steps[: ids.index(submit.id)]:
            if st.value is not None and not st.secret:
                typed += template_fields(st.value)
        if sorted(set(typed)) != sorted(fields):
            raise ValueError("form: the fields typed before submit must be exactly the form")
        for name, spec in self.slots.items():
            uploads = [
                st for st in self.steps if st.action == Action.UPLOAD and st.value == f"{{{name}}}"
            ]
            if (spec.type == "file") != bool(uploads):
                raise ValueError(f"form: file slot '{name}' needs exactly an upload step")

    @model_validator(mode="after")
    def _rules(self) -> Skill:
        allow = {h.lower() for h in self.domain_allowlist}
        ids: set[str] = set()
        for step in self.steps:
            if step.id in ids:
                raise ValueError(f"duplicate step id {step.id}")
            ids.add(step.id)
            if step.action == Action.GOTO:
                assert step.url is not None
                parsed = urlparse(step.url)
                if parsed.scheme not in ("https", "http") or host_of(step.url) not in allow:
                    raise ValueError(f"step {step.id}: goto host not in domain_allowlist")
            if step.value is not None:
                for f in template_fields(step.value):
                    if f not in self.slots:
                        raise ValueError(f"step {step.id}: unknown slot '{f}'")
            if step.action == Action.UPLOAD:
                names = template_fields(step.value or "")
                if (
                    len(names) != 1
                    or step.value != f"{{{names[0]}}}"
                    or self.slots[names[0]].type != "file"
                ):
                    raise ValueError(f"step {step.id}: upload value must be one file slot")
            elif step.value is not None and any(
                self.slots[f].type == "file" for f in template_fields(step.value)
            ):
                raise ValueError(f"step {step.id}: only upload steps may use a file slot")
            if step.action == Action.EXTRACT and step.extract_as not in self.extract:
                raise ValueError(f"step {step.id}: extract_as must name an extract")
        allowed_names = set(self.extract) | set(self.slots)
        speak_texts = [self.speak.ta, self.speak.en, self.speak.ml, self.speak.te, self.speak.kn]
        for tmpl in (x for x in speak_texts if x):
            for f in template_fields(tmpl):
                if f not in allowed_names:
                    raise ValueError(f"speak template references unknown name '{f}'")
        fail_texts = [
            self.on_failure.ta,
            self.on_failure.en,
            self.on_failure.ml,
            self.on_failure.te,
            self.on_failure.kn,
        ]
        for tmpl in (x for x in fail_texts if x):
            if template_fields(tmpl):
                raise ValueError("on_failure must be plain text")
        return self

    def step(self, step_id: str) -> Step:
        for s in self.steps:
            if s.id == step_id:
                return s
        raise KeyError(step_id)
