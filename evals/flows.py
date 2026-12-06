"""The practice and fixture flows the latency and leak suites run end to end."""

from __future__ import annotations

from dataclasses import dataclass, field

import yaml

from evals.harness import ROOT, retarget
from kural.contracts.skill import Skill
from kural.guard.tokens import TokenKind
from practice_site.fixtures import CAPTCHA_ANSWER

SN = "123456789012"
PHONE = "9876543210"
PIN_CANARY = "Zq9canaryPIN"  # unique: any sighting outside the secure path is a leak
PASSWORD = "correct horse battery"  # noqa: S105 - the college fixture's fake password


@dataclass
class Flow:
    name: str
    skill: Skill
    slots: dict[str, str]
    confirm: tuple[TokenKind, ...] = ()
    secrets: dict[str, str] = field(default_factory=dict)


def _practice(name: str, port: int) -> Skill:
    text = retarget((ROOT / "skills/practice" / f"{name}.yaml").read_text(), port)
    return Skill.model_validate(yaml.safe_load(text))


def practice_flows(port: int) -> list[Flow]:
    return [
        Flow(
            "practice_bill_status", _practice("practice_bill_status", port), {"service_number": SN}
        ),
        Flow(
            "practice_bill_download",
            _practice("practice_bill_download", port),
            {"service_number": SN},
        ),
        Flow(
            "practice_login_status",
            _practice("practice_login_status", port),
            {"phone": PHONE},
            secrets={"enter_otp": "246810"},
        ),
        Flow(
            "practice_submit_request",
            _practice("practice_submit_request", port),
            {"service_number": SN, "request_type": "meter_check"},
            confirm=("user",),
            secrets={"enter_pin": PIN_CANARY},
        ),
        Flow(
            "practice_pay_bill",
            _practice("practice_pay_bill", port),
            {"service_number": SN},
            confirm=("user", "guardian"),
        ),
    ]


def fixture_flows(port: int) -> list[Flow]:
    """Live skills on their offline fixtures (CAPTCHA answer and password via the
    secret channel, exactly as a person would type them)."""
    from evals.drift_fuzzer.suite import targets

    out = []
    for t in targets(port):
        if t.name.startswith("practice_"):
            continue
        out.append(Flow(t.name, t.skill, t.slots, secrets=t.secrets))
    return out


__all__ = ["CAPTCHA_ANSWER", "PASSWORD", "PHONE", "PIN_CANARY", "SN", "Flow"]
