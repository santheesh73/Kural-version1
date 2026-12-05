"""Guardian (trusted helper) pairing + approval skeleton.

TODO(next session): WhatsApp / web-push delivery; guardian-side app.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass, field
from typing import Protocol

from kural.contracts.common import Bilingual


def new_pairing_code() -> str:
    return f"{secrets.randbelow(10**6):06d}"


def hash_code(pepper: bytes, code: str) -> str:
    return hmac.new(pepper, code.encode(), hashlib.sha256).hexdigest()


def check_code(pepper: bytes, code: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_code(pepper, code), stored_hash)


class GuardianNotifier(Protocol):
    def request_approval(
        self, guardian_id: str, run_id: str, step_id: str, read_back: Bilingual
    ) -> None: ...


@dataclass
class FakeNotifier:
    sent: list[tuple[str, str, str]] = field(default_factory=list)

    def request_approval(
        self, guardian_id: str, run_id: str, step_id: str, read_back: Bilingual
    ) -> None:
        self.sent.append((guardian_id, run_id, step_id))
