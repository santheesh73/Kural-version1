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
        .values(status="revoked")
    )
    row = ChannelIdentityRow(
        user_id=user_id,
        channel=channel,
        channel_ref_hash=ref_h,
        verification_method=method,
        verified_at=now,
        status="active",
    )
    s.add(row)
    await s.flush()
    return row
