"""Form sessions: drafts, answers, attachments (the API and the channels call this).

What is kept: the answers, encrypted, in ``form_sessions`` until the draft expires
(``FORM_DRAFT_DAYS``) or is sent. An attached file is scanned (type by magic bytes, size,
no active PDF content), then waits in Redis, encrypted, for ``FORM_ATTACHMENT_HOURS``;
its slot value is ``sha256:<hex>:<kind>``, so the form token binds the exact file.

This module never starts a run, mints, plans or browses (import contract "Forms only
gather answers"): ``claimed`` hands the checked answers to the conversation engine,
which creates the run the normal way. Nothing here logs or audits a value.
"""

from __future__ import annotations

import base64
import hashlib
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.audit.store import DbAudit
from kural.contracts.common import Bilingual
from kural.contracts.form import (
    FormDraft,
    FormEvent,
    FormFieldView,
    FormSectionView,
    FormView,
)
from kural.contracts.skill import Skill
from kural.core.clock import Clock
from kural.core.config import Settings
from kural.core.filescan import FileRejectedError, scan
from kural.core.i18n import t
from kural.crypto.fields import FieldCipher
from kural.crypto.keyring import KeyRing
from kural.db.models import FormSessionRow, Run
from kural.forms import copilot
from kural.forms.copilot import CopilotState, Turn
from kural.guard.readback import label_of, masked_value
from kural.guard.values import form_fields
from kural.skills.repository import latest_published

_DRAFT = "form:draft"
_ATTACHMENT = "form:attachment"


class FormError(Exception):
    """A refusal: ``code`` is a reason code (never a value), ``status`` the HTTP status."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


class Deps(Protocol):
    """What the copilot needs from the app (``AppState`` provides it)."""

    settings: Settings
    redis: Redis
    cipher: FieldCipher
    audit: DbAudit
    clock: Clock
    skill_ring: KeyRing


def k_attachment(form_id: str, field: str) -> str:
    return f"form:att:{form_id}:{field}"


@dataclass(frozen=True)
class Claimed:
    """A complete form, checked against the signed skill, ready to become a run."""

    row: FormSessionRow
    skill: Skill
    slots: dict[str, str]
    # file slot -> the encrypted attachment (re-encrypted for the run by the engine).
    files: dict[str, bytes]


async def _skill(st: Deps, s: AsyncSession, skill_id: str) -> Skill:
    try:
        ls = await latest_published(s, skill_id, st.skill_ring, None)
    except Exception as e:  # missing, retired or not verifiable: same answer
        raise FormError(404, "no_such_form") from e
    if ls.skill.form is None:
        raise FormError(404, "no_such_form")
    return ls.skill


def _state(st: Deps, row: FormSessionRow) -> CopilotState:
    return CopilotState.model_validate_json(st.cipher.decrypt(_DRAFT, row.draft_ciphertext))


def _store(st: Deps, row: FormSessionRow, skill: Skill, state: CopilotState) -> None:
    row.draft_ciphertext = st.cipher.encrypt(_DRAFT, state.model_dump_json())
    row.answered = copilot.answered(skill, state)
    row.updated_at = st.clock.now()


def view(
    skill: Skill,
    row: FormSessionRow,
    state: CopilotState,
    turn: Turn | None = None,
) -> FormView:
    assert skill.form is not None
    section_of = {f: sec.id for sec in skill.form.sections for f in sec.fields}
    fields = []
    for name in form_fields(skill):
        spec = skill.slots[name]
        value = state.values.get(name)
        fields.append(
            FormFieldView(
                name=name,
                section=section_of[name],
                label=Bilingual(ta=label_of(skill, name, "ta"), en=label_of(skill, name, "en")),
                ask=Bilingual(ta=spec.ask.ta, en=spec.ask.en),
                type=spec.type,
                optional=spec.optional,
                choices=spec.choices,
                answered=value is not None,
                value_masked=None if value is None else masked_value(spec, value),
            )
        )
    event: FormEvent | None = turn.event if turn is not None else None
    return FormView(
        id=str(row.id),
        skill_id=row.skill_id,
        title=Bilingual(ta=skill.title.ta, en=skill.title.en),
        status=row.status,
        mode=state.mode,
        current=copilot.current_field(skill, state),
        answered=copilot.answered(skill, state),
        total=len(form_fields(skill)),
        sections=[
            FormSectionView(
                id=sec.id, title=Bilingual(ta=sec.title.ta, en=sec.title.en), fields=sec.fields
            )
            for sec in skill.form.sections
        ],
        fields=fields,
        expires_at=row.expires_at,
        run_id=str(row.run_id) if row.run_id else None,
        say=turn.say if turn is not None else None,
        event=event,
    )


async def _own(st: Deps, s: AsyncSession, user_id: uuid.UUID, form_id: str) -> FormSessionRow:
    try:
        row = await s.get(FormSessionRow, uuid.UUID(form_id), with_for_update=True)
    except ValueError as e:
        raise FormError(404, "no_such_form") from e
    # The same 404 for "missing" and "not yours": no cross-user existence oracle.
    if row is None or row.user_id != user_id:
        raise FormError(404, "no_such_form")
    if row.status == "open" and row.expires_at <= st.clock.now():
        row.status = "expired"
    return row


async def _open(st: Deps, s: AsyncSession, user_id: uuid.UUID, form_id: str) -> FormSessionRow:
    row = await _own(st, s, user_id, form_id)
    if row.status != "open":
        raise FormError(409, f"form_{row.status}")
    return row


async def open_draft(
    st: Deps, s: AsyncSession, user_id: uuid.UUID, skill_id: str
) -> FormSessionRow | None:
    now = st.clock.now()
    return (
        await s.execute(
            select(FormSessionRow)
            .where(
                FormSessionRow.user_id == user_id,
                FormSessionRow.skill_id == skill_id,
                FormSessionRow.status == "open",
                FormSessionRow.expires_at > now,
            )
            .order_by(FormSessionRow.updated_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def _reopen(
    st: Deps, s: AsyncSession, user_id: uuid.UUID, skill: Skill
) -> FormSessionRow | None:
    """The last sent draft of this form whose run did not succeed comes back for review
    (its files must be attached again). One that succeeded is emptied now."""
    now = st.clock.now()
    row = (
        await s.execute(
            select(FormSessionRow)
            .where(
                FormSessionRow.user_id == user_id,
                FormSessionRow.skill_id == skill.id,
                FormSessionRow.status == "submitted",
                FormSessionRow.expires_at > now,
            )
            .order_by(FormSessionRow.updated_at.desc())
            .limit(1)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None or row.run_id is None:
        return None
    run = await s.get(Run, row.run_id)
    if run is None or run.status not in ("failed", "blocked", "cancelled"):
        if run is not None and run.status == "succeeded":
            row.draft_ciphertext = st.cipher.encrypt(_DRAFT, CopilotState().model_dump_json())
            row.status = "done"
        return None
    state = _state(st, row)
    for name in form_fields(skill):
        if skill.slots[name].type == "file":
            state.values.pop(name, None)
    state.mode, state.cursor, state.returning = "asking", 0, False
    row.status, row.run_id = "open", None
    _store(st, row, skill, state)
    return row


async def start(
    st: Deps, s: AsyncSession, user_id: uuid.UUID, skill_id: str, lang: str
) -> FormView:
    """Begin a form, or carry on the user's open draft of it (on any channel)."""
    skill = await _skill(st, s, skill_id)
    row = await open_draft(st, s, user_id, skill_id) or await _reopen(st, s, user_id, skill)
    if row is not None:
        state = _state(st, row)
        turn = copilot.begin(skill, state)
        _store(st, row, skill, state)
        n, total = str(row.answered), str(row.total)
        resumed = t("form.resumed")
        lead = Bilingual(
            ta=resumed.ta.format(n=n, total=total), en=resumed.en.format(n=n, total=total)
        )
        turn = Turn(
            turn.event, Bilingual(ta=f"{lead.ta} {turn.say.ta}", en=f"{lead.en} {turn.say.en}")
        )
        await s.commit()
        return view(skill, row, state, turn)
    now = st.clock.now()
    state = CopilotState()
    turn = copilot.begin(skill, state)
    row = FormSessionRow(
        id=uuid.uuid4(),
        user_id=user_id,
        skill_id=skill.id,
        skill_version=skill.version,
        lang=lang if lang in ("ta", "en") else "ta",
        status="open",
        total=len(form_fields(skill)),
        updated_at=now,
        expires_at=now + timedelta(days=st.settings.form_draft_days),
        draft_ciphertext="",
    )
    _store(st, row, skill, state)
    s.add(row)
    await s.commit()
    # Metadata only: which form, never an answer.
    await st.audit.append("user", "form.started", {"skill_id": skill.id})
    return view(skill, row, state, turn)


async def get(st: Deps, s: AsyncSession, user_id: uuid.UUID, form_id: str) -> FormView:
    row = await _own(st, s, user_id, form_id)
    skill = await _skill(st, s, row.skill_id)
    state = _state(st, row)
    turn = copilot.begin(skill, state) if row.status == "open" else None
    await s.commit()
    return view(skill, row, state, turn)


async def _turn(
    st: Deps, s: AsyncSession, user_id: uuid.UUID, form_id: str, act: str, arg: str = ""
) -> FormView:
    row = await _open(st, s, user_id, form_id)
    skill = await _skill(st, s, row.skill_id)
    state = _state(st, row)
    if act == "answer":
        turn = copilot.answer(skill, state, arg)
    elif act == "value":
        turn = copilot.give(skill, state, arg)
    elif act == "back":
        turn = copilot.answer(skill, state, "back")
    elif act == "skip":
        turn = copilot.answer(skill, state, "skip")
    elif act == "change":
        turn = copilot.change(skill, state, arg)
    else:
        raise FormError(400, "bad_action")
    _store(st, row, skill, state)
    await s.commit()
    return view(skill, row, state, turn)


async def say(st: Deps, s: AsyncSession, user_id: uuid.UUID, form_id: str, text: str) -> FormView:
    """A spoken or chat answer: commands ("back", "skip", "change mobile") apply."""
    return await _turn(st, s, user_id, form_id, "answer", text)


async def give(st: Deps, s: AsyncSession, user_id: uuid.UUID, form_id: str, value: str) -> FormView:
    """A typed answer from the app's field box: taken as the value, never a command."""
    return await _turn(st, s, user_id, form_id, "value", value)


async def back(st: Deps, s: AsyncSession, user_id: uuid.UUID, form_id: str) -> FormView:
    return await _turn(st, s, user_id, form_id, "back")


async def skip(st: Deps, s: AsyncSession, user_id: uuid.UUID, form_id: str) -> FormView:
    return await _turn(st, s, user_id, form_id, "skip")


async def change(
    st: Deps, s: AsyncSession, user_id: uuid.UUID, form_id: str, field: str
) -> FormView:
    return await _turn(st, s, user_id, form_id, "change", field)


async def attach(
    st: Deps, s: AsyncSession, user_id: uuid.UUID, form_id: str, data: bytes
) -> FormView:
    """Attach a file to the current file field (or the form's file field)."""
    row = await _open(st, s, user_id, form_id)
    skill = await _skill(st, s, row.skill_id)
    try:
        scanned = scan(data)
    except FileRejectedError as e:
        raise FormError(422, str(e)) from e
    ref = f"sha256:{hashlib.sha256(data).hexdigest()}:{scanned.kind}"
    state = _state(st, row)
    turn = copilot.attach(skill, state, ref)
    field = next((f for f in form_fields(skill) if state.values.get(f) == ref), None)
    if field is None:
        raise FormError(422, "no_file_field")
    # Encrypted under a per-form key name; dropped when the run takes it, or in a day.
    ct = st.cipher.encrypt(_ATTACHMENT, base64.b64encode(data).decode())
    await st.redis.set(
        k_attachment(str(row.id), field), ct, ex=st.settings.form_attachment_hours * 3600
    )
    _store(st, row, skill, state)
    await s.commit()
    await st.audit.append("user", "form.attached", {"skill_id": skill.id, "kind": scanned.kind})
    return view(skill, row, state, turn)


async def cancel(st: Deps, s: AsyncSession, user_id: uuid.UUID, form_id: str) -> None:
    row = await _own(st, s, user_id, form_id)
    if row.status == "open":
        row.status = "cancelled"
    # The answers go now, not at expiry: a cancelled draft keeps nothing personal.
    row.draft_ciphertext = st.cipher.encrypt(_DRAFT, CopilotState().model_dump_json())
    for name in await _file_fields(st, s, row.skill_id):
        await st.redis.delete(k_attachment(str(row.id), name))
    await s.commit()
    await st.audit.append("user", "form.cancelled", {"skill_id": row.skill_id})


async def _file_fields(st: Deps, s: AsyncSession, skill_id: str) -> list[str]:
    try:
        skill = await _skill(st, s, skill_id)
    except FormError:
        return []
    return [f for f in form_fields(skill) if skill.slots[f].type == "file"]


async def drafts(st: Deps, s: AsyncSession, user_id: uuid.UUID) -> list[FormDraft]:
    now = st.clock.now()
    rows = (
        (
            await s.execute(
                select(FormSessionRow)
                .where(
                    FormSessionRow.user_id == user_id,
                    FormSessionRow.status == "open",
                    FormSessionRow.expires_at > now,
                )
                .order_by(FormSessionRow.updated_at.desc())
            )
        )
        .scalars()
        .all()
    )
    out = []
    for row in rows:
        try:
            skill = await _skill(st, s, row.skill_id)
        except FormError:
            continue
        out.append(
            FormDraft(
                id=str(row.id),
                skill_id=row.skill_id,
                title=Bilingual(ta=skill.title.ta, en=skill.title.en),
                answered=row.answered,
                total=row.total,
                expires_at=row.expires_at,
            )
        )
    return out


async def claim(st: Deps, s: AsyncSession, user_id: uuid.UUID, form_id: str) -> Claimed:
    """Check a complete form against the CURRENT signed skill and take its files.

    Every answer is re-checked by the skill's rules (a skill update since the draft was
    started can make one invalid: that field is asked again, never "fixed"). Files are
    read here and deleted from Redis only by ``consumed`` once the run holds them.
    """
    row = await _open(st, s, user_id, form_id)
    skill = await _skill(st, s, row.skill_id)
    state = _state(st, row)
    bad = next(
        (
            f
            for f in form_fields(skill)
            if f not in state.values or not skill.slots[f].accepts(state.values[f])
        ),
        None,
    )
    if bad is not None:
        state.values.pop(bad, None)
        copilot.change(skill, state, bad)
        _store(st, row, skill, state)
        await s.commit()
        raise FormError(409, "form_incomplete")
    files: dict[str, bytes] = {}
    for name in form_fields(skill):
        if skill.slots[name].type != "file":
            continue
        data = await _attachment(st, str(row.id), name)
        if not data or _ref_hash(data) != state.values[name].rsplit(":", 1)[0]:
            # Expired or replaced: ask for it again rather than send a different file.
            state.values.pop(name, None)
            copilot.change(skill, state, name)
            _store(st, row, skill, state)
            await s.commit()
            raise FormError(409, "file_missing")
        files[name] = data
    return Claimed(row=row, skill=skill, slots=dict(state.values), files=files)


def _ref_hash(data: bytes) -> str:
    return f"sha256:{hashlib.sha256(data).hexdigest()}"


async def _attachment(st: Deps, form_id: str, name: str) -> bytes:
    ct = await st.redis.get(k_attachment(form_id, name))
    if not ct:
        return b""
    text = ct.decode() if isinstance(ct, bytes) else str(ct)
    return base64.b64decode(st.cipher.decrypt(_ATTACHMENT, text))


async def consumed(st: Deps, s: AsyncSession, claimed: Claimed, run_id: uuid.UUID) -> None:
    """The run now holds the answers and files: the draft is closed. Its answers stay
    (encrypted) until the run succeeds, so a failed or declined run can be reviewed and
    sent again (``_reopen``); files are not kept and are asked for again."""
    row = claimed.row
    row.status, row.run_id = "submitted", run_id
    row.updated_at = st.clock.now()
    for name in claimed.files:
        await st.redis.delete(k_attachment(str(row.id), name))
    await st.audit.append("user", "form.submitted", {"skill_id": row.skill_id}, run_id=str(run_id))
