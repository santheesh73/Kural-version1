"""v2 reminder routes (docs/reminders.md).

* ``GET /reminders/offer``: the due date Kural found in a run result or a document, as a
  question. Read on the server from the stored source; nothing is created.
* ``POST /reminders``: the user tapped "Remind me" for that one offer (consent). The
  date is read again from the source: the client never sends one.
* ``GET /reminders``, ``DELETE /reminders/{id}``, ``POST /reminders/stop-all``.
* ``GET/PUT /reminders/settings`` (channel, quiet hours, weekly digest),
  ``PUT /reminders/safe-word`` (after re-auth), ``PUT/DELETE /reminders/push``.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.deps import (
    CurrentUser,
    current_user,
    get_session,
    get_state,
    recently_authenticated,
)
from kural.api.state import AppState
from kural.contracts.reminder import (
    CreateReminder,
    PushSubscriptionIn,
    ReminderOffer,
    ReminderSettings,
    ReminderSettingsView,
    ReminderView,
    SafeWordIn,
)
from kural.db.models import User
from kural.reminders import service
from kural.reminders.service import ReminderError

router = APIRouter(prefix="/reminders", tags=["reminders"])

# Reason code -> HTTP status. The body is the code only.
_STATUS = {
    "no_safe_word": 409,
    "no_address": 409,
    "too_late": 422,
    "too_many": 429,
    "not_found": 404,
    "bad_safe_word": 422,
    "bad_subscription": 422,
}


def _http(e: ReminderError) -> HTTPException:
    return HTTPException(_STATUS.get(str(e), 400), str(e))


@router.get("/offer", response_model=ReminderOffer)
async def reminder_offer(
    source_kind: Literal["run", "document"],
    source_id: str,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> ReminderOffer:
    o = (
        await service.offer_for_document(st, s, user.id, source_id)
        if source_kind == "document"
        else await service.offer_for_run(st, s, user.id, source_id)
    )
    if o is None:
        raise HTTPException(404)
    return o


@router.post("", response_model=ReminderView)
async def create_reminder(
    body: CreateReminder,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> ReminderView:
    lang = await s.scalar(select(User.lang).where(User.id == user.id)) or "ta"
    try:
        row, _ = await service.create(
            st,
            s,
            user.id,
            body.source_kind,
            body.source_id,
            body.field,
            body.days_before,
            "pwa",
            lang,
        )
    except ReminderError as e:
        raise _http(e) from e
    await s.commit()
    return next(v for v in await service.views(st, s, user.id) if v.id == str(row.id))


@router.get("", response_model=list[ReminderView])
async def list_reminders(
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> list[ReminderView]:
    return await service.views(st, s, user.id)


@router.post("/stop-all")
async def stop_all_reminders(
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> dict[str, int]:
    n = await service.cancel_all(st, s, user.id)
    await s.commit()
    return {"cancelled": n}


@router.get("/settings", response_model=ReminderSettingsView)
async def reminder_settings(
    user: CurrentUser = Depends(current_user),
    s: AsyncSession = Depends(get_session),
) -> ReminderSettingsView:
    view = await service.settings_view(s, user.id)
    await s.commit()
    return view


@router.put("/settings", status_code=204)
async def save_reminder_settings(
    body: ReminderSettings,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> None:
    await service.save_settings(st, s, user.id, body)
    await s.commit()


@router.put("/safe-word", status_code=204)
async def set_safe_word(
    body: SafeWordIn,
    user: CurrentUser = Depends(recently_authenticated),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> None:
    # Re-auth: someone with a borrowed, unlocked phone must not be able to change the
    # word that tells the user a message is really from Kural.
    try:
        await service.set_safe_word(st, s, user.id, body.word)
    except ReminderError as e:
        raise _http(e) from e
    await s.commit()


@router.put("/push", status_code=204)
async def set_reminder_push(
    body: PushSubscriptionIn,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> None:
    try:
        await service.set_push(st, s, user.id, body.subscription)
    except ReminderError as e:
        raise _http(e) from e
    await s.commit()


@router.delete("/push", status_code=204)
async def clear_reminder_push(
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> None:
    await service.set_push(st, s, user.id, None)
    await s.commit()


@router.delete("/{reminder_id}", status_code=204)
async def cancel_reminder(
    reminder_id: str,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> None:
    try:
        await service.cancel(st, s, user.id, reminder_id)
    except ReminderError as e:
        raise _http(e) from e
    await s.commit()
