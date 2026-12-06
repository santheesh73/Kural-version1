"""Guardian (trusted helper) logic for the API process.

Pairing (three independent proofs, so neither a stranger nor a borrowed phone can add a
helper on their own):
  1. the user starts it (recent passkey/OTP re-auth) and gets a 6-digit code to read
     aloud to their helper;
  2. the helper enters that code + their phone on the helper page, then the WhatsApp
     OTP sent to that phone (proves they control the number);
  3. the user says "yes" (deterministic matcher) to "add helper ending 3 2 1 0?".
Approval: after the user's own yes on an irreversible step, each active helper gets a
signed, single-use, 5-minute link. Approve mints the guardian token (bound to the
Guard's own values_hash); deny declines the step. Secret entry: the same kind of link
lets the helper type ONE secret through the normal secret endpoint.
The user is told about every helper action (run events + the helper activity list).
"""

from __future__ import annotations

import json
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.state import AppState
from kural.auth.otp import contact_hash, normalise_phone
from kural.contracts.common import Bilingual
from kural.contracts.events import RunEvent
from kural.core.errors import PolicyError
from kural.core.i18n import t
from kural.crypto.keyring import KeyRing
from kural.db.models import Guardian, GuardianRequest, Run, User
from kural.executor.channels import RedisChannels
from kural.guardian.links import LinkClaims, LinkKind, link_hash, sign_link, verify_link
from kural.guardian.notify import Contact, Message
from kural.guardian.pairing import check_code, hash_code, new_pairing_code
from kural.guardian.webpush import PushError, Subscription

OTP_TTL = timedelta(minutes=10)
ACTIVE = "active"


class GuardianError(Exception):
    """Generic, user-safe failure (never says which check failed)."""


def fmt(b: Bilingual, **kw: str) -> Bilingual:
    return Bilingual(ta=b.ta.format(**kw), en=b.en.format(**kw))


def _pepper(st: AppState) -> bytes:
    return st.settings.audit_pepper.encode()


def _ring(st: AppState, public: bool) -> KeyRing:
    raw = st.settings.guardian_link_public_keys if public else st.settings.guardian_link_keys
    if not raw:
        raise GuardianError("guardian links are not configured")
    return KeyRing.parse(raw, expected_len=32)


def _k_ticket(ticket: str) -> str:
    return f"kural:guardian:ticket:{hash_code(b'ticket', ticket)}"


async def contact_of(st: AppState, g: Guardian) -> Contact:
    phone = (
        st.cipher.decrypt("guardian_contact", g.contact_ciphertext)
        if g.contact_ciphertext
        else None
    )
    push = None
    if g.push_ciphertext:
        try:
            push = Subscription.parse(
                json.loads(st.cipher.decrypt("guardian_push", g.push_ciphertext))
            )
        except (PushError, ValueError):
            push = None
    return Contact(phone=phone, push=push)


async def notify(st: AppState, g: Guardian, msg: Message) -> bool:
    ok = await st.notifier.send(await contact_of(st, g), msg)
    await st.audit.append(
        "guardian", "guardian.notified", {"guardian_id": str(g.id), "kind": msg.kind, "ok": ok}
    )
    return ok


async def current(s: AsyncSession, user_id: uuid.UUID) -> Guardian | None:
    """The user's one non-revoked helper (pending, verified or active)."""
    return (
        (
            await s.execute(
                select(Guardian)
                .where(Guardian.user_id == user_id, Guardian.revoked_at.is_(None))
                .order_by(Guardian.created_at.desc())
            )
        )
        .scalars()
        .first()
    )


async def active(s: AsyncSession, user_id: uuid.UUID) -> list[Guardian]:
    return list(
        (
            await s.execute(
                select(Guardian).where(
                    Guardian.user_id == user_id,
                    Guardian.status == ACTIVE,
                    Guardian.revoked_at.is_(None),
                )
            )
        ).scalars()
    )


# ------------------------------------------------------------------ pairing


async def start_pairing(
    st: AppState, s: AsyncSession, user_id: uuid.UUID, raw_phone: str, lang: str
) -> tuple[Guardian, str]:
    phone = normalise_phone(raw_phone)
    if phone is None:
        raise GuardianError("bad phone")
    if await current(s, user_id) is not None:
        # One helper at a time: replacing one is an explicit revoke first.
        raise GuardianError("helper exists")
    code = new_pairing_code()
    g = Guardian(
        user_id=user_id,
        helper_contact_hash=contact_hash(_pepper(st), phone),
        contact_ciphertext=st.cipher.encrypt("guardian_contact", phone),
        contact_last4=phone[-4:],
        pairing_code_hash=hash_code(_pepper(st), code),
        pairing_expires_at=st.clock.now() + timedelta(seconds=st.settings.guardian_pair_ttl_s),
        pairing_attempts=0,
        status="pending",
        scopes=["approve_irreversible", "enter_secret"],
        lang=lang if lang in ("ta", "en") else "ta",
    )
    s.add(g)
    await s.commit()
    await st.audit.append("user", "guardian.pairing_started", {"guardian_id": str(g.id)})
    return g, code


async def helper_start(st: AppState, s: AsyncSession, raw_phone: str, code: str) -> str:
    """Helper enters phone + the code the user read out. On success a WhatsApp OTP is
    sent and an opaque ticket returned. All failures look the same."""
    phone = normalise_phone(raw_phone)
    if phone is None:
        raise GuardianError("no")
    g = (
        (
            await s.execute(
                select(Guardian)
                .where(
                    Guardian.helper_contact_hash == contact_hash(_pepper(st), phone),
                    Guardian.status == "pending",
                    Guardian.revoked_at.is_(None),
                )
                .with_for_update()
            )
        )
        .scalars()
        .first()
    )
    now = st.clock.now()
    if g is None or g.pairing_code_hash is None:
        raise GuardianError("no")
    if (
        g.pairing_expires_at is None
        or g.pairing_expires_at < now
        or g.pairing_attempts >= st.settings.guardian_pair_max_attempts
    ):
        raise GuardianError("no")
    if not check_code(_pepper(st), code.strip(), g.pairing_code_hash):
        g.pairing_attempts += 1
        if g.pairing_attempts >= st.settings.guardian_pair_max_attempts:
            g.pairing_code_hash = None  # burnt: the user must start again
        await s.commit()
        await st.audit.append("guardian", "guardian.code_failed", {"guardian_id": str(g.id)})
        raise GuardianError("no")
    otp = new_pairing_code()
    ticket = secrets.token_urlsafe(24)
    await st.redis.set(
        _k_ticket(ticket),
        json.dumps({"gid": str(g.id), "otp": hash_code(_pepper(st), otp), "tries": 0}),
        ex=int(OTP_TTL.total_seconds()),
    )
    await s.commit()
    await notify(st, g, Message(kind="pair_otp", lang=g.lang, code=otp))  # type: ignore[arg-type]
    return ticket


async def helper_verify(
    st: AppState,
    s: AsyncSession,
    ticket: str,
    otp: str,
    push: dict[str, Any] | None,
) -> Guardian:
    # Validate the push subscription before touching the ticket, so a bad one can't
    # burn the helper's single-use ticket.
    sub = None
    if push is not None:
        try:
            sub = Subscription.parse(push)
        except PushError as e:
            raise GuardianError("bad push subscription") from e
    key = _k_ticket(ticket)
    raw = await st.redis.get(key)
    if not raw:
        raise GuardianError("no")
    rec = json.loads(raw)
    if not check_code(_pepper(st), otp.strip(), rec["otp"]):
        rec["tries"] += 1
        if rec["tries"] >= 3:
            await st.redis.delete(key)
        else:
            await st.redis.set(key, json.dumps(rec), keepttl=True)
        raise GuardianError("no")
    await st.redis.delete(key)  # single use
    g = await s.get(Guardian, uuid.UUID(rec["gid"]), with_for_update=True)
    if g is None or g.status != "pending" or g.revoked_at is not None:
        raise GuardianError("no")
    if sub is not None:
        g.push_ciphertext = st.cipher.encrypt("guardian_push", sub.to_json())
    g.status = "helper_verified"
    g.pairing_code_hash = None
    await s.commit()
    await st.audit.append("guardian", "guardian.helper_verified", {"guardian_id": str(g.id)})
    return g


async def user_confirm(st: AppState, s: AsyncSession, g: Guardian) -> None:
    g.status = ACTIVE
    g.paired_at = st.clock.now()
    await s.commit()
    await st.audit.append("user", "guardian.paired", {"guardian_id": str(g.id)})
    user = await s.get(User, g.user_id)
    name = user.display_name if user else ""
    await notify(
        st,
        g,
        Message(
            kind="paired",
            lang=g.lang,  # type: ignore[arg-type]
            summary=fmt(t("guardian.helper_paired"), name=name),
        ),
    )


async def revoke(st: AppState, s: AsyncSession, g: Guardian) -> None:
    was_active = g.status == ACTIVE
    g.status = "revoked"
    g.revoked_at = st.clock.now()
    g.pairing_code_hash = None
    # Any open link dies with the helper.
    await s.execute(
        update(GuardianRequest)
        .where(GuardianRequest.guardian_id == g.id, GuardianRequest.status == "pending")
        .values(status="revoked", decided_at=st.clock.now())
    )
    await s.commit()
    await st.audit.append("user", "guardian.revoked", {"guardian_id": str(g.id)})
    if was_active:
        user = await s.get(User, g.user_id)
        await notify(
            st,
            g,
            Message(
                kind="removed",
                lang=g.lang,  # type: ignore[arg-type]
                summary=fmt(t("guardian.helper_removed"), name=user.display_name if user else ""),
            ),
        )


# ------------------------------------------------------------------ links


def _url(st: AppState, path: str, token: str) -> str:
    # Fragment, not query: never sent to any server, so it can't land in a log/Referer.
    return f"{st.settings.public_app_url.rstrip('/')}/helper/{path}#t={token}"


async def request_links(
    st: AppState,
    s: AsyncSession,
    run: Run,
    step_id: str,
    kind: LinkKind,
    values_hash: str,
    summary: Bilingual,
    expires_at: datetime,
) -> int:
    """Create one single-use link per active helper and send it. Returns how many
    helpers were asked (0 = nobody to ask: the caller must fail closed)."""
    helpers = await active(s, run.user_id)
    ring = _ring(st, public=False)
    now = st.clock.now()
    ttl = max(timedelta(seconds=1), min(expires_at - now, timedelta(minutes=5)))
    sent = 0
    for g in helpers:
        rid = uuid.uuid4()
        token = sign_link(ring, str(rid), str(g.id), now, kind=kind, ttl=ttl)
        s.add(
            GuardianRequest(
                id=rid,
                guardian_id=g.id,
                run_id=run.id,
                step_id=step_id,
                values_hash=values_hash,
                link_hash=link_hash(token),
                kind=kind,
                status="pending",
                expires_at=now + ttl,
            )
        )
        await s.commit()
        await notify(
            st,
            g,
            Message(
                kind="approval" if kind == "approve" else "secret",
                lang=g.lang,  # type: ignore[arg-type]
                summary=summary,
                link=_url(st, "approve" if kind == "approve" else "secret", token),
            ),
        )
        await st.audit.append(
            "guard",
            "guardian.link_sent",
            {"step_id": step_id, "kind": kind, "guardian_id": str(g.id)},
            run_id=str(run.id),
        )
        sent += 1
    return sent


@dataclass
class OpenLink:
    claims: LinkClaims
    req: GuardianRequest
    guardian: Guardian
    run: Run


async def open_link(
    st: AppState, s: AsyncSession, token: str, kind: LinkKind, *, lock: bool = False
) -> OpenLink:
    """Verify signature + expiry + kind, then the DB row: still pending, same hash,
    helper still active. Every failure is the same GuardianError."""
    try:
        claims = verify_link(_ring(st, public=True), token, st.clock.now())
    except PolicyError as e:
        raise GuardianError("no") from e
    if claims.kind != kind:
        raise GuardianError("no")
    try:
        rid = uuid.UUID(claims.request_id)
    except ValueError as e:
        raise GuardianError("no") from e
    req = await s.get(GuardianRequest, rid, with_for_update=lock)
    if (
        req is None
        or req.link_hash != link_hash(token)
        or req.kind != kind
        or req.status != "pending"
        or str(req.guardian_id) != claims.guardian_id
        or req.expires_at < st.clock.now()
    ):
        raise GuardianError("no")
    g = await s.get(Guardian, req.guardian_id)
    run = await s.get(Run, req.run_id)
    if g is None or g.status != ACTIVE or g.revoked_at is not None or run is None:
        raise GuardianError("no")
    return OpenLink(claims, req, g, run)


async def consume(
    st: AppState, s: AsyncSession, link: OpenLink, status: Literal["approved", "denied", "used"]
) -> None:
    """Atomic single use: only one caller can move the row out of `pending`."""
    res = await s.execute(
        update(GuardianRequest)
        .where(GuardianRequest.id == link.req.id, GuardianRequest.status == "pending")
        .values(status=status, decided_at=st.clock.now())
    )
    if res.rowcount != 1:  # type: ignore[attr-defined]
        await s.rollback()
        raise GuardianError("no")
    await s.commit()


async def tell_user(
    st: AppState,
    run_id: str,
    step_id: str,
    decision: Literal["approved", "denied", "expired"],
    say: Bilingual,
) -> None:
    """The user hears about every helper action on their run."""
    await RedisChannels(st.redis).emit(
        RunEvent(type="guardian.result", run_id=run_id, step_id=step_id, decision=decision, say=say)
    )
