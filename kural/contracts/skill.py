"""Skill schema — the source of truth for compiled website workflows.

Every rule here is a security control (see docs/security-controls.md).
"""

from __future__ import annotations

import re
import string
from enum import StrEnum
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, model_validator

from kural.contracts.common import Bilingual, Strict


class Risk(StrEnum):
    READ = "read"
    WRITE = "write"
    IRREVERSIBLE = "irreversible"


class Action(StrEnum):
    GOTO = "goto"
    FILL = "fill"
    CLICK = "click"
    SELECT = "select"
    WAIT_FOR = "wait_for"
    EXTRACT = "extract"


class SlotSpec(Strict):
    type: Literal["digits", "text", "date", "choice"]
    length: int | None = None
    pii: bool = False
    speak_as: Literal["full", "last4", "digits"] = "full"
    # "profile" slots are filled from the user's encrypted profile, never spoken in full.
    source: Literal["user", "profile"] = "user"
    choices: list[str] | None = None


# Anything that looks like a CSS/XPath/engine selector is rejected: semantic locators
# survive cosmetic site changes and can't be steered by injected DOM attributes.
_SELECTOR_SMELL = re.compile(r"^(css=|xpath=|//|\.\w|#\w|\[|text=|id=|data-)|>>|::|\[@|:nth-|\s>\s")


class Locator(Strict):
    role: str | None = None
    name: str | None = None
    label: str | None = None
    text: str | None = None

    @model_validator(mode="after")
    def _semantic_only(self) -> Locator:
        kinds = [
            self.role is not None,
            self.label is not None,
            self.text is not None,
        ]
        if sum(kinds) != 1:
            raise ValueError("locator must be exactly one of {role,name}, {label}, {text}")
        if self.role is not None and not self.name:
            raise ValueError("role locator requires a name")
        if self.role is None and self.name is not None:
            raise ValueError("name only allowed with role")
        for v in (self.role, self.name, self.label, self.text):
            if v is not None and _SELECTOR_SMELL.search(v):
                raise ValueError("CSS/XPath selectors are forbidden; use semantic locators")
        return self


class PostCondition(Strict):
    url_matches: str | None = None
    text_visible: str | None = None
    element_visible: Locator | None = None


class Step(Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    action: Action
    url: str | None = None
    locator: Locator | None = None
    value: str | None = None
    risk: Risk = Risk.READ
    secret: bool = False
    post: PostCondition | None = None
    timeout_ms: int = Field(default=10_000, ge=100, le=120_000)
    # For extract steps: which extract name this step fills.
    extract_as: str | None = None

    @model_validator(mode="after")
    def _shape(self) -> Step:
        if self.action == Action.GOTO and not self.url:
            raise ValueError(f"step {self.id}: goto requires url")
        if self.action != Action.GOTO and self.url:
            raise ValueError(f"step {self.id}: only goto may have url")
        if self.action in (Action.FILL, Action.CLICK, Action.SELECT, Action.EXTRACT) and (
            self.locator is None
        ):
            raise ValueError(f"step {self.id}: {self.action} requires locator")
        if self.secret and self.action != Action.FILL:
            raise ValueError(f"step {self.id}: secret steps must be fill")
        if self.secret and self.value is not None:
            # The value of a secret step only ever comes from the one-time secret channel.
            raise ValueError(f"step {self.id}: secret steps must not template a value")
        return self


class ExtractSpec(Strict):
    locator: Locator
    type: Literal["currency", "date", "text", "number"]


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


class Skill(Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    version: int = Field(ge=1)
    title: Bilingual
    domain_allowlist: list[str] = Field(min_length=1)
    slots: dict[str, SlotSpec] = Field(default_factory=dict)
    steps: list[Step] = Field(min_length=1)
    extract: dict[str, ExtractSpec] = Field(default_factory=dict)
    speak: Bilingual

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
            if step.action == Action.EXTRACT and step.extract_as not in self.extract:
                raise ValueError(f"step {step.id}: extract_as must name an extract")
        for slot in self.slots.values():
            if slot.source == "profile" and slot.speak_as == "full" and slot.pii:
                raise ValueError("pii profile slots must not be spoken in full")
        allowed_names = set(self.extract) | set(self.slots)
        for tmpl in (self.speak.ta, self.speak.en):
            for f in template_fields(tmpl):
                if f not in allowed_names:
                    raise ValueError(f"speak template references unknown name '{f}'")
        return self

    def step(self, step_id: str) -> Step:
        for s in self.steps:
            if s.id == step_id:
                return s
        raise KeyError(step_id)
