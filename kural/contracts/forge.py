"""v2 Forge community contracts (docs/forge-community.md)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from kural.contracts.common import Strict

ForgeRoleName = Literal["contributor", "reviewer", "maintainer"]
SubmissionStatus = Literal[
    "testing", "in_review", "test_failed", "pii_found", "published", "rejected", "withdrawn"
]
Verdict = Literal["approve", "changes", "reject"]
ReportReason = Literal["wrong_answer", "unsafe", "broken", "other"]
ReportResolution = Literal["dismissed", "fixed", "pulled"]
PullReason = Literal["unsafe", "wrong_answers", "site_changed", "terms_changed", "other"]
TranslationVerdict = Literal["approve", "reject", "suggest"]
ReviewLang = Literal["ta", "en", "ml", "te", "kn"]

HANDLE = r"^[a-z][a-z0-9_]{2,31}$"


class FixtureIn(Strict):
    method: Literal["GET", "POST"] = "GET"
    path: str = Field(pattern=r"^/[A-Za-z0-9_\-./~%]{0,199}$")
    html: str = Field(max_length=256 * 1024)


class SandboxInputs(Strict):
    """Fake values for the sandbox run (scanned for personal data like the fixtures)."""

    slots: dict[str, str] = Field(default_factory=dict, max_length=40)
    # Secret / CAPTCHA steps by step id: the fake PIN, OTP or answer the fixture expects.
    secrets: dict[str, str] = Field(default_factory=dict, max_length=10)


class SubmissionIn(Strict):
    yaml: str = Field(max_length=64 * 1024)
    fixtures: list[FixtureIn] = Field(default_factory=list, max_length=20)
    test_inputs: SandboxInputs = Field(default_factory=SandboxInputs)
    note: str = Field(default="", max_length=500)
    minutes: int = Field(default=0, ge=0, le=1200)


class Checklist(Strict):
    """What a reviewer confirms before approving (every item must be true)."""

    tos_read: bool = False  # the site's terms allow this kind of automation
    official_domain: bool = False  # every host is the official site
    no_personal_data: bool = False  # fixtures and inputs are synthetic
    read_back_clear: bool = False  # confirmation text says exactly what will be sent
    tamil_checked: bool = False  # Tamil text is natural and correct
    sandbox_checked: bool = False  # the sandbox report and drift results were read


class ReviewIn(Strict):
    verdict: Verdict
    checklist: Checklist = Field(default_factory=Checklist)
    minutes_confirmed: int | None = Field(default=None, ge=0, le=1200)
    note: str = Field(default="", max_length=500)


class SignIn(Strict):
    # Hosts this version adds; must match exactly (the maintainer approves each by name).
    approve_hosts: list[str] = Field(default_factory=list, max_length=10)


class PullIn(Strict):
    reason: PullReason


class ReportIn(Strict):
    # A fixed reason only: free text could carry personal data.
    reason: ReportReason
    skill_version: int | None = Field(default=None, ge=1)


class ResolveIn(Strict):
    resolution: ReportResolution


class MemberIn(Strict):
    handle: str = Field(pattern=HANDLE)
    roles: list[ForgeRoleName] = Field(default_factory=list, max_length=3)
    languages: list[ReviewLang] = Field(default_factory=list, max_length=5)


class TranslationReviewIn(Strict):
    entry: str = Field(max_length=96)
    text_sha: str = Field(pattern=r"^[0-9a-f]{64}$")
    verdict: TranslationVerdict
    # Only with "suggest": the corrected text (then needs approvals from others).
    text: str | None = Field(default=None, min_length=1, max_length=500)


class SubmissionView(Strict):
    id: str
    skill_id: str
    skill_version: int
    author: str | None
    status: SubmissionStatus
    note: str
    minutes_claimed: int
    pii_findings: list[dict[str, str]]
    risk: dict[str, Any]
    test_report: dict[str, Any] | None
    reviews: list[dict[str, Any]]
    you_are_author: bool
    created_at: datetime
