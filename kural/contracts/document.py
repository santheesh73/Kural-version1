"""v2 document reader contracts (docs/document-reader.md)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from kural.contracts.common import Bilingual, Strict

DocSource = Literal["download", "upload", "photo", "whatsapp_media"]
DocType = Literal["bill", "result", "notice", "letter", "other"]
FieldType = Literal["amount", "date", "id", "score", "result"]


class Document(Strict):
    id: str
    user_id: str
    source: DocSource
    mime: str
    pages: int
    language: Literal["ta", "en"] | None = None
    doc_type: DocType
    created_at: datetime
    retention_until: datetime


class DocumentField(Strict):
    """One grounded field. ``value`` is masked for ids (last 4); the full value never
    leaves the server. ``bbox`` is (x0, y0, x1, y1), 0..1 from the page's top left."""

    name: str
    label: Bilingual
    type: FieldType
    value: str
    spoken: Bilingual
    page: int
    bbox: tuple[float, float, float, float]
    where: Bilingual  # "page 1, top left"
    confidence: float = Field(ge=0.0, le=1.0)
    unsure: bool
    conflict: bool


class DocumentFacts(Strict):
    doc_type: DocType
    fields: list[DocumentField]


class DocumentView(Strict):
    document: Document
    explanation: Bilingual
    facts: DocumentFacts
    unsure: bool


class DocumentSummary(Strict):
    id: str
    source: DocSource
    doc_type: DocType
    pages: int
    created_at: datetime
    retention_until: datetime


class UploadDocument(Strict):
    # Base64 of the file; the server sniffs the type from the bytes and caps the size.
    content_b64: str = Field(min_length=8, max_length=7_000_000)
    source: Literal["upload", "photo"] = "upload"


class DocumentFromRunFile(Strict):
    file_id: str = Field(min_length=8, max_length=64)
