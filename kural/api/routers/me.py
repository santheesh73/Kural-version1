"""The signed-in user's own account: profile (last4 only), devices, consent, erasure.

Sensitive changes depend on ``recently_authenticated`` (passkey/OTP within the re-auth
window). Withdrawing consent deliberately does NOT: stopping must always be easy.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.deps import (
    CurrentUser,
    current_user,
    get_session,
    get_state,
    recently_authenticated,
)
from kural.api.state import AppState
from kural.auth import sessions
from kural.auth.otp import contact_hash, normalise_phone
from kural.consent import service as consent
from kural.contracts.account import (
    Accepted,
    ConsentGrantRequest,
    ConsentState,
    DeleteAccountRequest,
    DeletionQueued,
    DeviceInfo,
    LanguageInfo,
    MeView,
    OtpSendRequest,
    ProfileFieldView,
    SetLanguageRequest,
    SetProfileValue,
)
from kural.core import languages
from kural.core.i18n import t
from kural.db.models import Consent, Device, Run, Session, User, WebAuthnCredential
from kural.executor.channels import k_cancel
from kural.profile import service as profile

router = APIRouter(prefix="/me")


async def _user(s: AsyncSession, u: CurrentUser) -> User:
    user = await s.get(User, u.id)
    if user is None or user.deleted_at is not None:
        raise HTTPException(401, "invalid session")
    return user


@router.get("")
async def me(
    u: CurrentUser = Depends(current_user), s: AsyncSession = Depends(get_session)
) -> MeView:
    user = await _user(s, u)
    return MeView(
        id=str(user.id),
        display_name=user.display_name,
        # A stored preference for a language that is no longer available reads as Tamil.
        lang=user.lang if languages.is_available(user.lang) else "ta",
        is_admin=user.is_admin,
        has_otp_phone=user.login_phone_hash is not None,
        consent_granted=await consent.has_current(s, user.id),
    )


@router.get("/languages")
async def list_languages(_: CurrentUser = Depends(current_user)) -> list[LanguageInfo]:
    """All five languages, with whether each can be chosen yet (docs/languages.md)."""
    out = [
        LanguageInfo(code="ta", name=t("lang.name.ta"), native="தமிழ்", available=True),
        LanguageInfo(code="en", name=t("lang.name.en"), native="English", available=True),
    ]
    for code in languages.EXTRA:
        cat = languages.catalogue(code)
        out.append(
            LanguageInfo(
                code=code,
                name=languages.name_of(code),
                native=cat.name["native"],
                available=languages.is_available(code),
            )
        )
    return out


@router.put("/lang", status_code=204)
async def set_language(
    body: SetLanguageRequest,
    u: CurrentUser = Depends(current_user),
    s: AsyncSession = Depends(get_session),
) -> None:
    # An unreviewed language can't be chosen: its confirmations would be drafts.
    if not languages.is_available(body.lang):
        raise HTTPException(409, "language not available yet")
    user = await _user(s, u)
    user.lang = body.lang
    await s.commit()


@router.put("/otp-phone", status_code=202)
async def set_otp_phone(
    body: OtpSendRequest,
    u: CurrentUser = Depends(recently_authenticated),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> Accepted:
    phone = normalise_phone(body.phone)
    if phone is None:
        raise HTTPException(422, "invalid phone number")
    user = await _user(s, u)
    # Only the HMAC is stored: enough to find the account at OTP login, useless if leaked.
    user.login_phone_hash = contact_hash(st.settings.audit_pepper.encode(), phone)
    try:
        await s.commit()
    except IntegrityError as e:
        raise HTTPException(409, "number cannot be used") from e
    await st.audit.append("user", "account.otp_phone_set", {})
    return Accepted()


# ---------------------------------------------------------------- devices


@router.get("/devices")
async def devices(
    u: CurrentUser = Depends(current_user), s: AsyncSession = Depends(get_session)
) -> list[DeviceInfo]:
    current_dev = None
    if u.sid is not None:
        current_dev = (
            await s.execute(
                select(Session.device_id).where(Session.family_id == uuid.UUID(u.sid)).limit(1)
            )
        ).scalar_one_or_none()
    counted = await s.execute(
        select(WebAuthnCredential.device_id, func.count())
        .where(WebAuthnCredential.user_id == u.id, WebAuthnCredential.revoked_at.is_(None))
        .group_by(WebAuthnCredential.device_id)
    )
    keys: dict[uuid.UUID | None, int] = {dev: int(n) for dev, n in counted.all()}
    rows = (
        await s.execute(
            select(Device)
            .where(Device.user_id == u.id, Device.revoked_at.is_(None))
            .order_by(Device.created_at)
        )
    ).scalars()
    return [
        DeviceInfo(
            id=str(d.id),
            label=d.label,
            created_at=d.created_at,
            last_seen_at=d.last_seen_at,
            current=d.id == current_dev,
            passkeys=int(keys.get(d.id, 0)),
        )
        for d in rows
    ]


@router.post("/devices/{device_id}/revoke", status_code=204)
async def revoke_device(
    device_id: str,
    u: CurrentUser = Depends(recently_authenticated),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> None:
    try:
        dev = await s.get(Device, uuid.UUID(device_id))
    except ValueError as e:
        raise HTTPException(404) from e
    if dev is None or dev.user_id != u.id or dev.revoked_at is not None:
        raise HTTPException(404)
    now = st.clock.now()
    dev.revoked_at = now
    # A lost phone: its passkeys and every session on it stop working now.
    await s.execute(
        update(WebAuthnCredential)
        .where(WebAuthnCredential.device_id == dev.id, WebAuthnCredential.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await sessions.revoke_where(
        s, st.redis, now, st.settings.jwt_ttl_seconds, Session.device_id == dev.id
    )
    await s.commit()
    await st.audit.append("user", "device.revoked", {"device": device_id})


# ---------------------------------------------------------------- profile


@router.get("/profile")
async def get_profile(
    u: CurrentUser = Depends(current_user), s: AsyncSession = Depends(get_session)
) -> list[ProfileFieldView]:
    return [
        ProfileFieldView(field=f, last4=l4, updated_at=at)
        for f, l4, at in await profile.list_masked(s, u.id)
    ]


@router.put("/profile/{field}")
async def put_profile(
    field: str,
    body: SetProfileValue,
    u: CurrentUser = Depends(recently_authenticated),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> ProfileFieldView:
    if not profile.FIELD_RE.match(field):
        raise HTTPException(422, "bad field name")
    await _user(s, u)
    l4 = await profile.set_value(s, st.cipher, u.id, field, body.value)
    await s.commit()
    await st.audit.append("user", "profile.updated", {"field": field})
    rows = {f: at for f, _, at in await profile.list_masked(s, u.id)}
    return ProfileFieldView(field=field, last4=l4, updated_at=rows[field])


@router.delete("/profile/{field}", status_code=204)
async def delete_profile(
    field: str,
    u: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> None:
    # Removing data is never gated behind re-auth.
    if not await profile.delete_value(s, u.id, field):
        raise HTTPException(404)
    await s.commit()
    await st.audit.append("user", "profile.deleted", {"field": field})


# ---------------------------------------------------------------- consent


async def _consent_state(s: AsyncSession, user_id: uuid.UUID) -> ConsentState:
    row = (
        await s.execute(
            select(Consent)
            .where(
                Consent.user_id == user_id,
                Consent.version == consent.CURRENT_VERSION,
                Consent.withdrawn_at.is_(None),
            )
            .order_by(Consent.granted_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return ConsentState(
        current_version=consent.CURRENT_VERSION,
        granted=row is not None,
        granted_at=row.granted_at if row else None,
        notice=consent.NOTICES[consent.CURRENT_VERSION],
    )


@router.get("/consent")
async def get_consent(
    u: CurrentUser = Depends(current_user), s: AsyncSession = Depends(get_session)
) -> ConsentState:
    return await _consent_state(s, u.id)


@router.post("/consent")
async def grant_consent(
    body: ConsentGrantRequest,
    u: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> ConsentState:
    await _user(s, u)
    if not await consent.has_current(s, u.id):
        try:
            await consent.grant(s, u.id, body.channel, body.version)
        except ValueError as e:
            # Only the notice the user was actually shown can be agreed to.
            raise HTTPException(409, "consent version is not current") from e
        await s.commit()
        await st.audit.append(
            "user", "consent.granted", {"version": body.version, "channel": body.channel}
        )
    return await _consent_state(s, u.id)


@router.post("/consent/withdraw")
async def withdraw_consent(
    u: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> Accepted:
    n = await consent.withdraw(s, u.id)
    await s.commit()
    await st.audit.append("user", "consent.withdrawn", {"rows": n})
    return Accepted(say=t("consent.withdrawn"))


# ---------------------------------------------------------------- erasure


@router.post("/delete", status_code=202)
async def delete_account(
    body: DeleteAccountRequest,
    u: CurrentUser = Depends(recently_authenticated),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> DeletionQueued:
    await _user(s, u)
    now = st.clock.now()
    job = await consent.request_deletion(s, u.id)  # also withdraws consent at once
    # Stop anything in flight and sign out everywhere before the worker erases data.
    active = (
        await s.execute(
            select(Run.id).where(Run.user_id == u.id, Run.status.in_(("queued", "running")))
        )
    ).all()
    await s.execute(
        update(Run)
        .where(Run.user_id == u.id, Run.status == "queued")
        .values(status="cancelled", block_reason="account_deleted", ended_at=now)
    )
    for (rid,) in active:
        await st.redis.set(k_cancel(str(rid)), "1", ex=86400)
    await sessions.revoke_where(
        s, st.redis, now, st.settings.jwt_ttl_seconds, Session.user_id == u.id
    )
    await s.commit()
    await st.audit.append("user", "account.deletion_requested", {"job": str(job.id)})
    st.dispatcher.dispatch_deletion(str(job.id))
    return DeletionQueued(job_id=str(job.id), status=job.status, say=t("account.deletion_queued"))
