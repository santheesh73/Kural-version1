from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.deps import get_session, get_state
from kural.api.state import AppState
from kural.auth.jwt import issue
from kural.db.models import User

router = APIRouter(prefix="/auth")


class DevLogin(BaseModel):
    display_name: str = Field(default="dev", max_length=100)
    admin: bool = False


@router.post("/dev-login")
async def dev_login(
    body: DevLogin, st: AppState = Depends(get_state), s: AsyncSession = Depends(get_session)
) -> dict[str, str]:
    # Dev-only shortcut. Production login is WebAuthn passkeys (kural.auth.webauthn, TODO).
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
            st.settings.jwt_secret, str(user.id), st.settings.jwt_ttl_seconds, admin=user.is_admin
        ),
        "user_id": str(user.id),
    }


@router.post("/passkey/options")
async def passkey_options() -> None:
    raise HTTPException(501, "WebAuthn not implemented yet")
