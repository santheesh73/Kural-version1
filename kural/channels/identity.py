"""Channel identities: which Kural account a WhatsApp number or caller belongs to.

The raw channel address (wa_id, caller number) is personal data, so it is stored only as
an HMAC with the server pepper; the prefix keeps these hashes distinct from OTP contact
hashes of the same number, so one table can't be joined to the other.
"""

from __future__ import annotations

import hashlib
import hmac
import uuid
from datetime import datetime
from typing import Literal

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from kural.contracts.channel import ChannelName
from kural.db.models import ChannelIdentityRow


def ref_hash(pepper: str, channel: ChannelName, ref: str) -> str:
    msg = b"channel-ref:" + channel.encode() + b":" + ref.strip().encode()
    return hmac.new(pepper.encode(), msg, hashlib.sha256).hexdigest()


async def resolve(s: AsyncSession, channel: ChannelName, ref_h: str) -> uuid.UUID | None:
    """The account an active link points to, or None (unlinked numbers get nothing)."""
    row = await s.scalar(
        select(ChannelIdentityRow.user_id).where(
            ChannelIdentityRow.channel == channel,
            ChannelIdentityRow.channel_ref_hash == ref_h,
            ChannelIdentityRow.status == "active",
        )
    )
    return row


async def link(
    s: AsyncSession,
    user_id: uuid.UUID,
    channel: ChannelName,
    ref_h: str,
    method: Literal["link_code", "guardian_assisted"],
    now: datetime,
    last4: str | None = None,
) -> ChannelIdentityRow:
    """Record a verified link. Callers prove the link first (link code from a passkey
    session, or guardian-assisted onboarding: Phase 3); this only stores it. An address
    linked to another account is revoked there first, so one number = one account."""
    await s.execute(
        update(ChannelIdentityRow)
        .where(
            ChannelIdentityRow.channel == channel,
            ChannelIdentityRow.channel_ref_hash == ref_h,
            ChannelIdentityRow.status == "active",
        )
        .values(status="revoked", revoked_at=now)
    )
    row = ChannelIdentityRow(
        user_id=user_id,
        channel=channel,
        channel_ref_hash=ref_h,
        verification_method=method,
        verified_at=now,
        status="active",
        ref_last4=last4,
    )
    s.add(row)
    await s.flush()
    return row


def last4(ref: str) -> str | None:
    digits = "".join(c for c in ref if c.isdigit())
    return digits[-4:] if len(digits) >= 4 else None


async def unlink(
    s: AsyncSession,
    user_id: uuid.UUID,
    now: datetime,
    *,
    link_id: uuid.UUID | None = None,
    channel: ChannelName | None = None,
    ref_h: str | None = None,
) -> int:
    """Revoke the user's active link(s) by id, or by channel address. Returns how many."""
    q = update(ChannelIdentityRow).where(
        ChannelIdentityRow.user_id == user_id, ChannelIdentityRow.status == "active"
    )
    if link_id is not None:
        q = q.where(ChannelIdentityRow.id == link_id)
    if channel is not None and ref_h is not None:
        q = q.where(
            ChannelIdentityRow.channel == channel, ChannelIdentityRow.channel_ref_hash == ref_h
        )
    res = await s.execute(q.values(status="revoked", revoked_at=now))
    return int(getattr(res, "rowcount", 0) or 0)


async def active_links(s: AsyncSession, user_id: uuid.UUID) -> list[ChannelIdentityRow]:
    rows = await s.scalars(
        select(ChannelIdentityRow)
        .where(ChannelIdentityRow.user_id == user_id, ChannelIdentityRow.status == "active")
        .order_by(ChannelIdentityRow.verified_at)
    )
    return list(rows)
