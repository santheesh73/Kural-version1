"""Store, explain, list and delete documents (the API and the channels call this).

What is kept: the grounded fields (each value encrypted, ids also as last 4), the
document's type and page count, for ``DOCUMENT_RETENTION_DAYS`` (7). The file itself is
**not** kept: it is parsed in the limited child process and dropped, so a stored
document can't leak more than the few fields Kural read out.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Protocol

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.audit.store import DbAudit
from kural.contracts.common import Bilingual
from kural.contracts.document import (
    DocSource,
    Document,
    DocumentFacts,
    DocumentField,
    DocumentSummary,
    DocumentView,
)
from kural.core.clock import Clock
from kural.core.config import Settings
from kural.core.ids import new_id
from kural.crypto.fields import FieldCipher
from kural.db.models import DocumentFactRow, DocumentRow
from kural.documents.explain import LABELS, UNSURE_BELOW, explain, masked, spoken_value, unsure
from kural.documents.extract import extract
from kural.documents.fields import Fact, Facts, extract_facts
from kural.documents.remote import extract_remote
from kural.documents.sniff import MIME, DocumentRejectedError, sniff

_FIELD = "document:fact"


class Deps(Protocol):
    """What reading a document needs from the app (``AppState`` provides it). Narrow on
    purpose: no planner, no Redis channels, no executor."""

    settings: Settings
    cipher: FieldCipher
    audit: DbAudit
    clock: Clock


def where(page: int, bbox: tuple[float, float, float, float]) -> Bilingual:
    """'page 1, top left': enough to find a value on paper, no coordinates read out."""
    cx, cy = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
    v = 0 if cy < 1 / 3 else (1 if cy < 2 / 3 else 2)
    h = 0 if cx < 1 / 3 else (1 if cx < 2 / 3 else 2)
    ta_v, en_v = ("மேல்", "நடு", "கீழ்")[v], ("top", "middle", "bottom")[v]
    ta_h, en_h = ("இடது", "நடு", "வலது")[h], ("left", "centre", "right")[h]
    return Bilingual(
        ta=f"பக்கம் {page}, {ta_v} {ta_h}",
        en=f"page {page}, {en_v} {en_h}" if (v, h) != (1, 1) else f"page {page}, middle",
    )


async def process(
    st: Deps, s: AsyncSession, user_id: uuid.UUID, data: bytes, source: DocSource
) -> DocumentView:
    settings = st.settings
    if len(data) > settings.document_max_bytes:
        raise DocumentRejectedError("too_large")
    kind = sniff(data)
    # Production parses in the isolated parser container; a developer machine and the tests
    # use a confined child of this process (audit K-02).
    if settings.document_parser_url:
        got = await extract_remote(
            settings.document_parser_url,
            data,
            kind,
            max_pages=settings.document_max_pages,
            timeout_s=settings.document_timeout_s,
        )
    else:
        got = await extract(
            data, kind, max_pages=settings.document_max_pages, timeout_s=settings.document_timeout_s
        )
    del data  # the file is never stored
    facts = extract_facts(got.words)
    now = st.clock.now()
    row = DocumentRow(
        id=new_id(),
        user_id=user_id,
        source=source,
        mime=MIME[kind],
        pages=got.pages,
        doc_type=facts.doc_type,
        ocr=got.ocr,
        created_at=now,
        retention_until=now + timedelta(days=settings.document_retention_days),
    )
    s.add(row)
    # No ORM relationship between the two tables, so flush the document first: the unit
    # of work would otherwise be free to insert its facts before it (FK violation).
    await s.flush()
    conflicted = {id(f) for fs in facts.conflicts.values() for f in fs}
    every = list(facts.fields) + [
        f for fs in facts.conflicts.values() for f in fs if f not in facts.fields
    ]
    for f in every:
        s.add(
            DocumentFactRow(
                id=new_id(),
                document_id=row.id,
                name=f.name,
                type=f.type,
                page=f.page,
                bbox=list(f.bbox),
                confidence=f.confidence,
                conflict=id(f) in conflicted,
                shown=f in facts.fields,
                value_ciphertext=st.cipher.encrypt(_FIELD, f.value),
            )
        )
    await s.commit()
    # Metadata only: the type and counts, never a value.
    await st.audit.append(
        "user",
        "document.processed",
        {
            "source": source,
            "doc_type": facts.doc_type,
            "pages": got.pages,
            "fields": len(every),
            "ocr": got.ocr,
        },
    )
    return _view(row, facts)


async def _load(st: Deps, s: AsyncSession, row: DocumentRow) -> Facts:
    rows = (
        await s.scalars(select(DocumentFactRow).where(DocumentFactRow.document_id == row.id))
    ).all()
    facts = Facts(doc_type=row.doc_type)
    for r in rows:
        f = Fact(
            r.name,
            r.type,
            st.cipher.decrypt(_FIELD, r.value_ciphertext),
            r.page,
            (r.bbox[0], r.bbox[1], r.bbox[2], r.bbox[3]),
            r.confidence,
        )
        if r.shown:
            facts.fields.append(f)
        if r.conflict:
            facts.conflicts.setdefault(r.name, []).append(f)
    return facts


def _view(row: DocumentRow, facts: Facts) -> DocumentView:
    conflicted = set(facts.conflicts)
    fields = [
        DocumentField(
            name=f.name,
            label=LABELS[f.name],
            type=f.type,
            value=masked(f),
            spoken=Bilingual(ta=spoken_value(f, "ta"), en=spoken_value(f, "en")),
            page=f.page,
            bbox=f.bbox,
            where=where(f.page, f.bbox),
            confidence=round(f.confidence, 3),
            unsure=f.confidence < UNSURE_BELOW or f.name in conflicted,
            conflict=f.name in conflicted,
        )
        for f in facts.fields
    ]
    return DocumentView(
        document=_doc(row),
        explanation=explain(facts),
        facts=DocumentFacts(doc_type=row.doc_type, fields=fields),
        unsure=unsure(facts),
    )


def _doc(row: DocumentRow) -> Document:
    return Document(
        id=str(row.id),
        user_id=str(row.user_id),
        source=row.source,
        mime=row.mime,
        pages=row.pages,
        doc_type=row.doc_type,
        created_at=row.created_at,
        retention_until=row.retention_until,
    )


async def _own(st: Deps, s: AsyncSession, user_id: uuid.UUID, doc_id: str) -> DocumentRow:
    try:
        row = await s.get(DocumentRow, uuid.UUID(doc_id))
    except ValueError:
        row = None
    # Same answer for missing, expired and someone else's: no oracle.
    if row is None or row.user_id != user_id or row.retention_until <= st.clock.now():
        raise LookupError(doc_id)
    return row


async def view(st: Deps, s: AsyncSession, user_id: uuid.UUID, doc_id: str) -> DocumentView:
    row = await _own(st, s, user_id, doc_id)
    return _view(row, await _load(st, s, row))


async def summaries(st: Deps, s: AsyncSession, user_id: uuid.UUID) -> list[DocumentSummary]:
    rows = (
        await s.scalars(
            select(DocumentRow)
            .where(DocumentRow.user_id == user_id, DocumentRow.retention_until > st.clock.now())
            .order_by(DocumentRow.created_at.desc())
            .limit(50)
        )
    ).all()
    return [
        DocumentSummary(
            id=str(r.id),
            source=r.source,
            doc_type=r.doc_type,
            pages=r.pages,
            created_at=r.created_at,
            retention_until=r.retention_until,
        )
        for r in rows
    ]


async def remove(st: Deps, s: AsyncSession, user_id: uuid.UUID, doc_id: str) -> None:
    row = await _own(st, s, user_id, doc_id)
    # Facts go with it (FK ON DELETE CASCADE).
    await s.execute(delete(DocumentRow).where(DocumentRow.id == row.id))
    await s.commit()
    await st.audit.append("user", "document.deleted", {})
