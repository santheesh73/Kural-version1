"""Consent versioning and deletion requests (the erasure itself: ``kural.consent.deletion``).

Consent is per-version: when the notice changes, CURRENT_VERSION is bumped and every
user must grant again before any run starts. Withdrawal is immediate.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from kural.contracts.common import Bilingual
from kural.db.models import Consent, DeletionJob

CURRENT_VERSION = "v1"

# The notice the user is shown (and hears) before granting. Served by GET /me/consent
# so the PWA always shows exactly the version being agreed to. Bump CURRENT_VERSION
# whenever this text changes.
NOTICES: dict[str, Bilingual] = {
    "v1": Bilingual(
        ta=(
            "குரல் உங்கள் சார்பில் அரசு மற்றும் சேவை இணையதளங்களைத் திறந்து, நீங்கள் "
            "கேட்டதைச் செய்யும். உங்கள் குரல் அந்த நேரத்தில் மட்டுமே எழுத்தாக மாற்றப்படும்; "
            "சேமிக்கப்படாது. சேவை எண் போன்ற விவரங்களை நீங்கள் சேமித்தால், அவை "
            "மறைகுறியாக்கப்பட்டு வைக்கப்படும்; கடைசி 4 இலக்கங்கள் மட்டுமே காட்டப்படும். "
            "எதையாவது சமர்ப்பிக்கும் முன் எப்போதும் உங்கள் 'ஆம்' கேட்கப்படும். என்ன "
            "செய்தோம் என்ற ரசீது 90 நாட்கள் வைக்கப்படும். எப்போது வேண்டுமானாலும் "
            "அனுமதியைத் திரும்பப் பெறலாம், உங்கள் தகவல்களை நீக்கலாம்."
        ),
        en=(
            "Kural opens government and utility websites for you and does what you ask. "
            "Your voice is turned into text only while you speak; it is not stored. If "
            "you save details such as a service number, they are kept encrypted and only "
            "the last 4 digits are ever shown. Kural always asks for your yes before "
            "submitting anything. A receipt of what was done is kept for 90 days. You "
            "can withdraw this permission and delete your data at any time."
        ),
    ),
}


async def grant(
    s: AsyncSession, user_id: UUID, channel: str, version: str = CURRENT_VERSION
) -> None:
    if version != CURRENT_VERSION:
        # Never record consent to a notice the user was not shown.
        raise ValueError("unknown consent version")
    s.add(Consent(user_id=user_id, version=version, channel=channel))


async def withdraw(s: AsyncSession, user_id: UUID) -> int:
    res = await s.execute(
        update(Consent)
        .where(Consent.user_id == user_id, Consent.withdrawn_at.is_(None))
        .values(withdrawn_at=datetime.now(UTC))
    )
    return int(res.rowcount or 0)  # type: ignore[attr-defined]  # CursorResult at runtime


async def has_current(s: AsyncSession, user_id: UUID) -> bool:
    row = (
        await s.execute(
            select(Consent.id).where(
                Consent.user_id == user_id,
                Consent.version == CURRENT_VERSION,
                Consent.withdrawn_at.is_(None),
            )
        )
    ).first()
    return row is not None


async def request_deletion(s: AsyncSession, user_id: UUID) -> DeletionJob:
    """Queue erasure; the worker (phase 4) deletes PII and writes tombstones.

    Consent is withdrawn at once so nothing new runs while the job is pending.
    """
    await withdraw(s, user_id)
    job = DeletionJob(user_id=user_id)
    s.add(job)
    await s.flush()
    return job
