"""v2 form copilot contracts (docs/form-copilot.md)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from kural.contracts.common import Bilingual, Strict

FormStatus = Literal["open", "submitted", "done", "cancelled", "expired"]
FormMode = Literal["asking", "review"]
FormEvent = Literal["asked", "retry", "review", "ready", "need_file"]
FieldType = Literal["digits", "text", "date", "choice", "enum", "file"]


class FormFieldView(Strict):
    name: str
    section: str
    label: Bilingual
    ask: Bilingual
    type: FieldType
    optional: bool
    choices: list[str] | None = None
    answered: bool
    # Masked exactly as the Guard's read-back (ids as last 4, files as [PDF]).
    value_masked: str | None = None


class FormSectionView(Strict):
    id: str
    title: Bilingual
    fields: list[str]


class FormView(Strict):
    """One form session, as the user sees it. Never the raw answers of PII fields."""

    id: str
    skill_id: str
    title: Bilingual
    status: FormStatus
    mode: FormMode
    current: str | None
    answered: int
    total: int
    sections: list[FormSectionView]
    fields: list[FormFieldView]
    expires_at: datetime
    run_id: str | None = None
    # What Kural says after this turn (the question, a retry, the review).
    say: Bilingual | None = None
    event: FormEvent | None = None


class FormDraft(Strict):
    id: str
    skill_id: str
    title: Bilingual
    answered: int
    total: int
    expires_at: datetime


class StartForm(Strict):
    skill_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    lang: Literal["ta", "en"] = "ta"


class FormAnswer(Strict):
    # A typed or spoken answer to the current question. Checked by the skill's own rules.
    value: str = Field(max_length=500)


class FormChange(Strict):
    field: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")


class FormSubmitted(Strict):
    run_id: str
    form: FormView


class FormAttach(Strict):
    # Base64 of the file (at most 10 MB decoded); the type is sniffed from the bytes.
    content_b64: str = Field(min_length=8, max_length=14_000_000)
