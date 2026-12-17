from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.state import AppState
from kural.auth.jwt import decode
from kural.auth.sessions import is_revoked
from kural.db.models import User

bearer = HTTPBearer(auto_error=False)


def get_state(request: Request) -> AppState:
    st: AppState = request.app.state.kural
    return st


async def get_session(st: AppState = Depends(get_state)) -> AsyncIterator[AsyncSession]:
    async with st.sm() as s:
        yield s


@dataclass(frozen=True)
class CurrentUser:
    # Identity only. Roles are NOT in the token: a stolen or stale token must never carry
    # a privilege (audit K-04); admin/maintainer are read from the database per request.
    id: uuid.UUID
    sid: str | None = None  # refresh-token family; None only for dev-login tokens
    auth_at: datetime | None = None  # last passkey/OTP check


def _claims_user(st: AppState, token: str) -> CurrentUser:
    try:
        claims = decode(st.settings.jwt_secret, token, st.settings.jwt_previous_secrets)
        aat = claims.get("aat")
        return CurrentUser(
            uuid.UUID(str(claims["sub"])),
            str(claims["sid"]) if claims.get("sid") else None,
            datetime.fromtimestamp(aat, UTC) if isinstance(aat, int) else None,
        )
    except (PyJWTError, KeyError, ValueError) as e:
        raise HTTPException(401, "invalid session") from e


async def user_from_token(st: AppState, token: str) -> CurrentUser:
    u = _claims_user(st, token)
    # Revoked families (logout, device revoke, refresh-token reuse, account deletion)
    # stop working at once, not when the 15-minute access token runs out.
    if u.sid is not None and await is_revoked(st.redis, u.sid):
        raise HTTPException(401, "invalid session")
    if u.sid is None and not st.settings.is_dev:
        raise HTTPException(401, "invalid session")
    return u


async def current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    st: AppState = Depends(get_state),
) -> CurrentUser:
    if creds is None:
        raise HTTPException(401, "not authenticated")
    return await user_from_token(st, creds.credentials)


def recently_authenticated(
    u: CurrentUser = Depends(current_user), st: AppState = Depends(get_state)
) -> CurrentUser:
    """Sensitive changes need a passkey/OTP check within the re-auth window, so a
    borrowed unlocked phone (or a stolen access token) can't delete or re-key the
    account. The client answers 401 reauth_required with /auth/reauth/*."""
    now = st.clock.now()
    if u.auth_at is None or (now - u.auth_at).total_seconds() > st.settings.reauth_window_s:
        raise HTTPException(401, "reauth_required")
    return u


def stepup_key(sid: str) -> str:
    return f"kural:stepup:{sid}"


async def passkey_stepup(
    u: CurrentUser = Depends(current_user), st: AppState = Depends(get_state)
) -> CurrentUser:
    """Signing a skill needs a passkey check in the last few minutes (``/auth/reauth/*``
    with a passkey, not an OTP), on this session. Dev-login tokens (dev/test only, no
    session) count as fresh while their sign-in is inside the window."""
    if u.sid is not None:
        if not await st.redis.exists(stepup_key(u.sid)):
            raise HTTPException(401, "stepup_required")
        return u
    now = st.clock.now()
    if (
        not st.settings.is_dev
        or u.auth_at is None
        or (now - u.auth_at).total_seconds() > st.settings.stepup_window_s
    ):
        raise HTTPException(401, "stepup_required")
    return u


async def is_admin_now(s: AsyncSession, user_id: uuid.UUID) -> bool:
    """The admin flag as it is in the database right now (a demoted or erased admin loses
    access on the next request, whatever token they hold)."""
    return bool(
        await s.scalar(select(User.is_admin).where(User.id == user_id, User.deleted_at.is_(None)))
    )


async def admin_user(
    u: CurrentUser = Depends(current_user), s: AsyncSession = Depends(get_session)
) -> CurrentUser:
    if not await is_admin_now(s, u.id):
        raise HTTPException(403, "admin only")
    return u


async def admin_recent(
    u: CurrentUser = Depends(recently_authenticated), s: AsyncSession = Depends(get_session)
) -> CurrentUser:
    """Admin changes (publish/retire, roles, repairs) need admin + a recent re-auth."""
    if not await is_admin_now(s, u.id):
        raise HTTPException(403, "admin only")
    return u
