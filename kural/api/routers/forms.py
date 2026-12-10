"""v2 form copilot routes (docs/form-copilot.md).

* ``POST /forms``: start a form skill, or carry on the open draft of it.
* ``GET /forms`` (open drafts), ``GET /forms/{id}``, ``DELETE /forms/{id}`` (discard).
* ``POST /forms/{id}/answer`` (a typed value), ``/say`` (spoken text: commands apply),
  ``/back``, ``/skip``, ``/change``, ``/attach`` (a base64 file).
* ``POST /forms/{id}/submit``: the checked answers become a run. Nothing is sent to the
  site until the Guard has read the whole form back and the user (and helper) said yes.
"""

from __future__ import annotations

import base64
import binascii
from collections.abc import Awaitable, Callable

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.deps import CurrentUser, current_user, get_session, get_state
from kural.api.state import AppState
from kural.contracts.form import (
    FormAnswer,
    FormAttach,
    FormChange,
    FormDraft,
    FormSubmitted,
    FormView,
    StartForm,
)
from kural.conversation import engine
from kural.forms import service

router = APIRouter(prefix="/forms", tags=["forms"])


async def _call(fn: Callable[[], Awaitable[FormView]]) -> FormView:
    try:
        return await fn()
    except service.FormError as e:
        # A reason code only (no_such_form, form_submitted, unsupported_type, ...).
        raise HTTPException(e.status, e.code) from e


@router.post("", response_model=FormView)
async def start_form(
    body: StartForm,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> FormView:
    try:
        return await engine.open_form(st, s, user.id, body.skill_id, body.lang)
    except engine.ConversationError as e:
        raise HTTPException(e.status, e.detail) from e


@router.get("", response_model=list[FormDraft])
async def list_drafts(
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> list[FormDraft]:
    return await service.drafts(st, s, user.id)


@router.get("/{form_id}", response_model=FormView)
async def get_form(
    form_id: str,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> FormView:
    return await _call(lambda: service.get(st, s, user.id, form_id))


@router.post("/{form_id}/answer", response_model=FormView)
async def answer(
    form_id: str,
    body: FormAnswer,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> FormView:
    return await _call(lambda: service.give(st, s, user.id, form_id, body.value))


@router.post("/{form_id}/say", response_model=FormView)
async def say(
    form_id: str,
    body: FormAnswer,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> FormView:
    return await _call(lambda: service.say(st, s, user.id, form_id, body.value))


@router.post("/{form_id}/back", response_model=FormView)
async def back(
    form_id: str,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> FormView:
    return await _call(lambda: service.back(st, s, user.id, form_id))


@router.post("/{form_id}/skip", response_model=FormView)
async def skip(
    form_id: str,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> FormView:
    return await _call(lambda: service.skip(st, s, user.id, form_id))


@router.post("/{form_id}/change", response_model=FormView)
async def change(
    form_id: str,
    body: FormChange,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> FormView:
    return await _call(lambda: service.change(st, s, user.id, form_id, body.field))


@router.post("/{form_id}/attach", response_model=FormView)
async def attach(
    form_id: str,
    body: FormAttach,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> FormView:
    try:
        data = base64.b64decode(body.content_b64, validate=True)
    except (binascii.Error, ValueError) as e:
        raise HTTPException(422, "not base64") from e
    return await _call(lambda: service.attach(st, s, user.id, form_id, data))


@router.post("/{form_id}/submit", response_model=FormSubmitted)
async def submit(
    form_id: str,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> FormSubmitted:
    try:
        run_id = await engine.submit_form(st, s, user.id, form_id)
    except engine.ConversationError as e:
        raise HTTPException(e.status, e.detail) from e
    form = await _call(lambda: service.get(st, s, user.id, form_id))
    return FormSubmitted(run_id=run_id, form=form)


@router.delete("/{form_id}", status_code=204)
async def discard(
    form_id: str,
    user: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
    s: AsyncSession = Depends(get_session),
) -> None:
    try:
        await service.cancel(st, s, user.id, form_id)
    except service.FormError as e:
        raise HTTPException(e.status, e.code) from e
