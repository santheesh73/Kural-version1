"""Login: passkeys first (user verification required), OTP as the fallback.

Every successful login creates a refresh-token family bound to the device key the
client sends in ``X-Kural-Device``; see kural/auth/sessions.py for the rotation and
reuse-detection rules.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.deps import (
    CurrentUser,
    current_user,
    get_session,
    get_state,
    recently_authenticated,
    stepup_key,
    user_from_token,
)
from kural.api.state import AppState
from kural.auth import otp as otp_svc
from kural.auth import sessions
from kural.auth.jwt import issue
from kural.auth.webauthn import PasskeyError, StoredCredential, credential_id_of
from kural.contracts.account import (
    Accepted,
    LoginResult,
    OtpSendRequest,
    OtpVerifyRequest,
    PasskeyOptions,
    PasskeyVerifyRequest,
    ReauthResult,
    RegisterOptionsRequest,
    RegisterVerifyRequest,
)
from kural.core.i18n import t
from kural.core.ids import new_id
from kural.db.models import User, WebAuthnCredential

router = APIRouter(prefix="/auth")


# ---------------------------------------------------------------- helpers


def _access(st: AppState, user: User, issued: sessions.Issued) -> str:
    return issue(
        st.settings.jwt_secret,
        str(user.id),
        st.settings.jwt_ttl_seconds,
        admin=user.is_admin,
        sid=str(issued.family_id),
        auth_at=issued.auth_at,
    )


def _set_cookies(st: AppState, resp: Response, issued: sessions.Issued) -> None:
    max_age = st.settings.refresh_ttl_days * 86400
    # httpOnly + SameSite=Strict + scoped to the auth routes: page script can't read the
    # refresh token and no cross-site or non-auth request ever carries it.
    resp.set_cookie(
        sessions.REFRESH_COOKIE,
        issued.refresh_token,
        max_age=max_age,
        path=st.settings.auth_cookie_path,
        httponly=True,
        secure=st.settings.cookie_secure,
        samesite="strict",
    )
    # Readable on purpose (double-submit CSRF): the client copies it into a header.
    resp.set_cookie(
        sessions.CSRF_COOKIE,
        issued.csrf_token,
        max_age=max_age,
        path="/",
        httponly=False,
        secure=st.settings.cookie_secure,
        samesite="strict",
    )


def _clear_cookies(st: AppState, resp: Response) -> None:
    resp.delete_cookie(sessions.REFRESH_COOKIE, path=st.settings.auth_cookie_path)
    resp.delete_cookie(sessions.CSRF_COOKIE, path="/")


async def _login(
    st: AppState,
    s: AsyncSession,
    resp: Response,
    user: User,
    device_key: str | None,
    label: str,
    method: str,
) -> LoginResult:
    if not sessions.valid_device_key(device_key):
        raise HTTPException(400, "device key required")
    assert device_key is not None
    now = st.clock.now()
    dev = await sessions.device_for(s, user.id, device_key, label, now)
    issued = await sessions.start(
        s, user.id, dev, now, timedelta(days=st.settings.refresh_ttl_days)
    )
    await s.commit()
    _set_cookies(st, resp, issued)
    await st.audit.append("user", "auth.login", {"method": method, "device": str(dev.id)})
    return LoginResult(
        access_token=_access(st, user, issued),
        user_id=str(user.id),
        expires_in=st.settings.jwt_ttl_seconds,
        csrf_token=issued.csrf_token,
    )


async def _active_user(s: AsyncSession, user_id: uuid.UUID) -> User:
    user = await s.get(User, user_id)
    if user is None or user.deleted_at is not None:
        raise HTTPException(401, "invalid session")
    return user


async def _user_credential(
    s: AsyncSession, credential: dict[str, Any]
) -> tuple[WebAuthnCredential, StoredCredential]:
    try:
        cred_id = credential_id_of(credential)
    except PasskeyError as e:
        raise HTTPException(401, "passkey not accepted") from e
    row = (
        await s.execute(
            select(WebAuthnCredential).where(
                WebAuthnCredential.credential_id == cred_id,
                WebAuthnCredential.revoked_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(401, "passkey not accepted")
    return row, StoredCredential(row.credential_id, row.public_key, row.sign_count)


async def _optional_bearer(st: AppState, request: Request) -> CurrentUser | None:
    authz = request.headers.get("authorization", "")
    if not authz.lower().startswith("bearer "):
        return None
    return recently_authenticated(await user_from_token(st, authz[7:]), st)


# ---------------------------------------------------------------- dev only


class DevLogin(BaseModel):
    display_name: str = Field(default="dev", max_length=100)
    admin: bool = False


@router.post("/dev-login")
async def dev_login(
    body: DevLogin, st: AppState = Depends(get_state), s: AsyncSession = Depends(get_session)
) -> dict[str, str]:
    # Dev/test only (404 in prod). Tokens carry no session id, so they can't be
    # refreshed and are rejected outright outside dev (see deps.user_from_token).
    if not st.settings.is_dev:
        raise HTTPException(404)
    user = (
        await s.execute(select(User).where(User.display_name == body.display_name))
    ).scalar_one_or_none()
    if user is None:
        user = User(display_name=body.display_name, is_admin=body.admin)
        s.add(user)
        await s.commit()
    return {
        "access_token": issue(
            st.settings.jwt_secret,
            str(user.id),
            st.settings.jwt_ttl_seconds,
            admin=user.is_admin,
            auth_at=st.clock.now(),
        ),
        "user_id": str(user.id),
    }


# ---------------------------------------------------------------- passkeys


@router.post("/passkey/register/options")
async def register_options(
    body: RegisterOptionsRequest,
    request: Request,
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> PasskeyOptions:
    """New account (no bearer) or a new passkey for the signed-in user (bearer +
    recent re-auth: adding a key is a sensitive change)."""
    exclude: list[str] = []
    u = await _optional_bearer(st, request)
    if u is not None:
        user_id = str(u.id)
        exclude = [
            c
            for (c,) in (
                await s.execute(
                    select(WebAuthnCredential.credential_id).where(
                        WebAuthnCredential.user_id == u.id,
                        WebAuthnCredential.revoked_at.is_(None),
                    )
                )
            ).all()
        ]
    else:
        user_id = str(new_id())  # the account is only created once the key verifies
    cid, opts = await st.passkeys.registration_options(user_id, body.display_name, exclude)
    return PasskeyOptions(challenge_id=cid, options=opts)


@router.post("/passkey/register/verify")
async def register_verify(
    body: RegisterVerifyRequest,
    request: Request,
    response: Response,
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
    device_key: str | None = Header(default=None, alias=sessions.DEVICE_HEADER),
) -> LoginResult | Accepted:
    try:
        user_id, cred = await st.passkeys.verify_registration(body.challenge_id, body.credential)
    except PasskeyError as e:
        raise HTTPException(400, "passkey not accepted") from e
    uid = uuid.UUID(user_id)
    user = await s.get(User, uid)
    new_account = user is None
    if user is None:
        if not body.display_name.strip():
            raise HTTPException(422, "display_name required")
        if not sessions.valid_device_key(device_key):
            raise HTTPException(400, "device key required")
        user = User(id=uid, display_name=body.display_name.strip(), lang=body.lang)
        s.add(user)
        await s.flush()
    else:
        # Adding a key to an existing account needs that account's own fresh session,
        # not just knowledge of the challenge id.
        u = await _optional_bearer(st, request)
        if u is None or u.id != uid or user.deleted_at is not None:
            raise HTTPException(401, "invalid session")
    dev = None
    if sessions.valid_device_key(device_key):
        assert device_key is not None
        dev = await sessions.device_for(s, uid, device_key, body.device_label, st.clock.now())
    s.add(
        WebAuthnCredential(
            user_id=uid,
            device_id=dev.id if dev else None,
            credential_id=cred.credential_id,
            public_key=cred.public_key,
            sign_count=cred.sign_count,
            transports=cred.transports,
        )
    )
    await s.flush()
    await st.audit.append("user", "auth.passkey_added", {"new_account": new_account})
    if new_account:
        return await _login(st, s, response, user, device_key, body.device_label, "passkey")
    await s.commit()
    return Accepted()


@router.post("/passkey/login/options")
async def login_options(st: AppState = Depends(get_state)) -> PasskeyOptions:
    # Discoverable credentials: the user just touches the sensor; no username to say.
    cid, opts = await st.passkeys.authentication_options("login", None, [])
    return PasskeyOptions(challenge_id=cid, options=opts)


@router.post("/passkey/login/verify")
async def login_verify(
    body: PasskeyVerifyRequest,
    response: Response,
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
    device_key: str | None = Header(default=None, alias=sessions.DEVICE_HEADER),
) -> LoginResult:
    row, stored = await _user_credential(s, body.credential)
    try:
        _, count = await st.passkeys.verify_authentication(
            body.challenge_id, "login", body.credential, stored
        )
    except PasskeyError as e:
        await st.audit.append("user", "auth.passkey_failed", {"purpose": "login"})
        raise HTTPException(401, "passkey not accepted") from e
    row.sign_count, row.last_used_at = count, st.clock.now()
    user = await _active_user(s, row.user_id)
    return await _login(st, s, response, user, device_key, body.device_label, "passkey")


# ---------------------------------------------------------------- OTP fallback


@router.post("/otp/request", status_code=202)
async def otp_request(
    body: OtpSendRequest, st: AppState = Depends(get_state), s: AsyncSession = Depends(get_session)
) -> Accepted:
    phone = otp_svc.normalise_phone(body.phone)
    if phone is None:
        raise HTTPException(422, "invalid phone number")
    pepper = st.settings.audit_pepper.encode()
    known = (
        await s.execute(
            select(User.id).where(
                User.login_phone_hash == otp_svc.contact_hash(pepper, phone),
                User.deleted_at.is_(None),
            )
        )
    ).first() is not None
    try:
        await otp_svc.request_code(
            s, st.otp_sender, pepper, phone, known=known, now=st.clock.now(), limits=st.otp_limits
        )
    except otp_svc.OtpLockedError as e:
        raise HTTPException(429, "too many codes; try again later") from e
    # Same answer whether or not the number has an account.
    return Accepted(say=t("auth.otp_sent"))


async def _check_otp(st: AppState, s: AsyncSession, raw_phone: str, code: str) -> str:
    phone = otp_svc.normalise_phone(raw_phone)
    if phone is None:
        raise HTTPException(401, "code not accepted")
    pepper = st.settings.audit_pepper.encode()
    try:
        ok = await otp_svc.verify_code(
            s, pepper, phone, code, now=st.clock.now(), limits=st.otp_limits
        )
    except otp_svc.OtpLockedError as e:
        await st.audit.append("user", "auth.otp_locked", {})
        raise HTTPException(429, "too many attempts; try again later") from e
    if not ok:
        raise HTTPException(401, "code not accepted")
    return otp_svc.contact_hash(pepper, phone)


@router.post("/otp/verify")
async def otp_verify(
    body: OtpVerifyRequest,
    response: Response,
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
    device_key: str | None = Header(default=None, alias=sessions.DEVICE_HEADER),
) -> LoginResult:
    chash = await _check_otp(st, s, body.phone, body.code)
    user = (
        await s.execute(
            select(User).where(User.login_phone_hash == chash, User.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(401, "code not accepted")
    return await _login(st, s, response, user, device_key, body.device_label, "otp")


# ---------------------------------------------------------------- refresh / logout


@router.post("/refresh", response_model=LoginResult)
async def refresh(
    request: Request,
    response: Response,
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> LoginResult | JSONResponse:
    try:
        issued = await sessions.rotate(
            s,
            st.redis,
            refresh_token=request.cookies.get(sessions.REFRESH_COOKIE),
            csrf_cookie=request.cookies.get(sessions.CSRF_COOKIE),
            csrf_header=request.headers.get(sessions.CSRF_HEADER),
            device_key=request.headers.get(sessions.DEVICE_HEADER),
            now=st.clock.now(),
            ttl=timedelta(days=st.settings.refresh_ttl_days),
            access_ttl_s=st.settings.jwt_ttl_seconds,
        )
    except sessions.RefreshError as e:
        if e.reason in ("reuse", "device"):
            await st.audit.append("guard", "auth.refresh_reuse", {"reason": e.reason})
        # Clear the cookies on the error response itself (an HTTPException would drop
        # them), so a dead token isn't retried forever.
        out = JSONResponse({"detail": "invalid session"}, status_code=401)
        _clear_cookies(st, out)
        return out
    user = await _active_user(s, issued.user_id)
    await s.commit()
    _set_cookies(st, response, issued)
    return LoginResult(
        access_token=_access(st, user, issued),
        user_id=str(user.id),
        expires_in=st.settings.jwt_ttl_seconds,
        csrf_token=issued.csrf_token,
    )


@router.post("/logout", status_code=204)
async def logout(
    request: Request,
    response: Response,
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
    u: CurrentUser = Depends(current_user),
) -> None:
    if u.sid is not None:
        await sessions.revoke_family(
            s, st.redis, uuid.UUID(u.sid), st.clock.now(), st.settings.jwt_ttl_seconds
        )
        await s.commit()
    _clear_cookies(st, response)


# ---------------------------------------------------------------- re-auth


def _reauthed(st: AppState, u: CurrentUser, user: User) -> ReauthResult:
    now = st.clock.now()
    return ReauthResult(
        access_token=issue(
            st.settings.jwt_secret,
            str(user.id),
            st.settings.jwt_ttl_seconds,
            admin=user.is_admin,
            sid=u.sid,
            auth_at=now,
        ),
        expires_in=st.settings.jwt_ttl_seconds,
    )


@router.post("/reauth/options")
async def reauth_options(
    u: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> PasskeyOptions:
    allow = [
        c
        for (c,) in (
            await s.execute(
                select(WebAuthnCredential.credential_id).where(
                    WebAuthnCredential.user_id == u.id, WebAuthnCredential.revoked_at.is_(None)
                )
            )
        ).all()
    ]
    if not allow:
        raise HTTPException(409, "no passkey; use OTP re-auth")
    cid, opts = await st.passkeys.authentication_options("reauth", str(u.id), allow)
    return PasskeyOptions(challenge_id=cid, options=opts)


@router.post("/reauth/verify")
async def reauth_verify(
    body: PasskeyVerifyRequest,
    u: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> ReauthResult:
    if u.sid is None:
        raise HTTPException(401, "invalid session")
    row, stored = await _user_credential(s, body.credential)
    if row.user_id != u.id:
        raise HTTPException(401, "passkey not accepted")
    try:
        chal_user, count = await st.passkeys.verify_authentication(
            body.challenge_id, "reauth", body.credential, stored
        )
    except PasskeyError as e:
        raise HTTPException(401, "passkey not accepted") from e
    if chal_user != str(u.id):
        raise HTTPException(401, "passkey not accepted")
    row.sign_count, row.last_used_at = count, st.clock.now()
    user = await _active_user(s, u.id)
    await sessions.mark_reauth(s, uuid.UUID(u.sid), st.clock.now())
    await s.commit()
    # Step-up for Forge signing: only a passkey check counts (an SMS code can be phished
    # or SIM-swapped), and only for a few minutes.
    await st.redis.set(stepup_key(u.sid), "1", ex=st.settings.stepup_window_s)
    await st.audit.append("user", "auth.reauth", {"method": "passkey"})
    return _reauthed(st, u, user)


class ReauthOtpRequest(BaseModel):
    phone: str = Field(min_length=10, max_length=20)
    code: str = Field(min_length=6, max_length=6)


@router.post("/reauth/otp")
async def reauth_otp(
    body: ReauthOtpRequest,
    u: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> ReauthResult:
    if u.sid is None:
        raise HTTPException(401, "invalid session")
    user = await _active_user(s, u.id)
    chash = await _check_otp(st, s, body.phone, body.code)
    if user.login_phone_hash != chash:
        raise HTTPException(401, "code not accepted")
    await sessions.mark_reauth(s, uuid.UUID(u.sid), st.clock.now())
    await s.commit()
    await st.audit.append("user", "auth.reauth", {"method": "otp"})
    return _reauthed(st, u, user)
