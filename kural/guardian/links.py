"""Signed, short-lived guardian approval links.

A link lets a helper approve or deny ONE pending step without logging in, so it is:
- signed with its own Ed25519 key (not the token key: a leaked link key can't mint);
- bound to request id + guardian id + decision scope, expiring in 5 minutes;
- single-use: the caller stores ``link_hash`` and marks it consumed atomically.
The link never contains slot values; the page it opens shows masked values only.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from cryptography.exceptions import InvalidSignature

from kural.core.canonical import canonical_json
from kural.core.errors import PolicyError
from kural.crypto.keyring import KeyRing, ed25519_private, ed25519_public
from kural.guard.tokens import b64u, b64u_dec

LINK_TTL = timedelta(minutes=5)


LinkKind = Literal["approve", "secret"]


@dataclass(frozen=True)
class LinkClaims:
    request_id: str
    guardian_id: str
    exp: int
    kid: int
    # What the link may do: approve/deny one step, or type one secret. Signed, so an
    # approval link can never be used to submit a secret or vice versa.
    kind: LinkKind


def sign_link(
    ring: KeyRing,
    request_id: str,
    guardian_id: str,
    now: datetime,
    kind: LinkKind = "approve",
    ttl: timedelta = LINK_TTL,
) -> str:
    kid = ring.current_version
    body = canonical_json(
        {
            "rid": request_id,
            "gid": guardian_id,
            "exp": int((now + min(ttl, LINK_TTL)).timestamp()),
            "kid": kid,
            "typ": "guardian-link",
            "act": kind,
        }
    )
    sig = ed25519_private(ring, kid).sign(body)
    return f"{b64u(body)}.{b64u(sig)}"


def verify_link(public: KeyRing, token: str, now: datetime) -> LinkClaims:
    try:
        body_s, sig_s = token.split(".")
        body = b64u_dec(body_s)
        d = json.loads(body)
        ed25519_public(public, int(d["kid"])).verify(b64u_dec(sig_s), body)
    except (ValueError, KeyError, TypeError, InvalidSignature) as e:
        raise PolicyError("invalid guardian link") from e
    if d.get("typ") != "guardian-link":
        raise PolicyError("invalid guardian link")
    if int(d["exp"]) < int(now.astimezone(UTC).timestamp()):
        raise PolicyError("guardian link expired")
    kind = d.get("act")
    if kind not in ("approve", "secret"):
        raise PolicyError("invalid guardian link")
    return LinkClaims(str(d["rid"]), str(d["gid"]), int(d["exp"]), int(d["kid"]), kind)


def link_hash(token: str) -> str:
    """What the DB stores (guardian_requests.link_hash); the raw link is never stored."""
    return hashlib.sha256(token.encode()).hexdigest()
