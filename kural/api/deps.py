from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWTError
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.state import AppState
from kural.auth.jwt import decode

bearer = HTTPBearer(auto_error=False)


def get_state(request: Request) -> AppState:
    st: AppState = request.app.state.kural
    return st


async def get_session(st: AppState = Depends(get_state)) -> AsyncIterator[AsyncSession]:
    async with st.sm() as s:
        yield s


@dataclass(frozen=True)
class CurrentUser:
    id: uuid.UUID
    admin: bool


def user_from_token(st: AppState, token: str) -> CurrentUser:
    try:
        claims = decode(st.settings.jwt_secret, token, st.settings.jwt_previous_secrets)
        return CurrentUser(uuid.UUID(str(claims["sub"])), bool(claims.get("adm")))
    except (PyJWTError, KeyError, ValueError) as e:
        raise HTTPException(401, "invalid session") from e


def current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    st: AppState = Depends(get_state),
) -> CurrentUser:
    if creds is None:
        raise HTTPException(401, "not authenticated")
    return user_from_token(st, creds.credentials)


def admin_user(u: CurrentUser = Depends(current_user)) -> CurrentUser:
    if not u.admin:
        raise HTTPException(403, "admin only")
    return u
