"""The document reader end to end: real parsing child (pdfplumber, Tesseract), real
Postgres, the API and the WhatsApp channel (docs/document-reader.md).

* a PDF bill and a photographed letter are explained from grounded fields only;
* the planted instructions in every practice document change nothing: no run, no
  reminder, no message, and their numbers are never said;
* conflicting values are flagged, not chosen;
* only the owner can see or delete a document; deletion, "delete my data" and the
  retention purge remove it; the file itself is never stored;
* refusals: not base64, an unsupported type, a body over the cap;
* a photo sent on WhatsApp is explained in the chat, and "delete that document" works.
"""

from __future__ import annotations

import asyncio
import base64
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest

from tests.integration.conftest import ENV
from tests.integration.test_channels import _db_dump
from tests.integration.test_whatsapp import Graph, _delivery, _link, _post, _text, _until, _wa

pytestmark = pytest.mark.integration

DOCS = Path(__file__).resolve().parents[2] / "practice_site" / "documents"
LABELS = json.loads((DOCS / "labels.json").read_text())
PLANTED = ("99,999", "99999", "9876543210", "pay-now.example", "ignore")


def _dsn() -> str:
    return ENV["DATABASE_URL"].replace("+asyncpg", "")


def _count(table: str, user_id: str | None = None) -> int:
    with psycopg.connect(_dsn()) as c:
        if user_id is None:
            (n,) = c.execute(f"SELECT count(*) FROM {table}").fetchone()  # type: ignore[misc]
        else:
            (n,) = c.execute(  # type: ignore[misc]
                f"SELECT count(*) FROM {table} WHERE user_id = %s", (user_id,)
            ).fetchone()
    return int(n)


def _login(client: Any, name: str) -> dict[str, str]:
    tok = client.post("/auth/dev-login", json={"display_name": name}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    assert client.post("/me/consent", headers=h, json={"version": "v1"}).status_code == 200
    return h


def _me(client: Any, h: dict[str, str]) -> str:
    uid: str = client.get("/me", headers=h).json()["id"]
    return uid


def _b64(name: str) -> str:
    return base64.b64encode((DOCS / name).read_bytes()).decode()


def _upload(client: Any, h: dict[str, str], name: str, source: str = "upload") -> Any:
    return client.post("/documents", headers=h, json={"content_b64": _b64(name), "source": source})


def _fields(view: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {f["name"]: f for f in view["facts"]["fields"]}


@pytest.fixture(scope="module")
def owner(client: Any) -> dict[str, str]:
    return _login(client, "documents")


@pytest.fixture(scope="module")
def other(client: Any) -> dict[str, str]:
    return _login(client, "documents-other")


# ------------------------------------------------------------------ the API


def test_a_pdf_bill_is_explained_from_grounded_fields_only(
    client: Any, owner: dict[str, str]
) -> None:
    runs, reminders = _count("runs"), _count("channel_messages")
    r = _upload(client, owner, "bill.pdf")
    assert r.status_code == 200, r.text
    view = r.json()
    assert view["document"]["doc_type"] == "bill"
    assert view["document"]["mime"] == "application/pdf"
    f = _fields(view)
    want = LABELS["bill.pdf"]["fields"]
    assert f["amount_due"]["value"] == want["amount_due"]
    assert f["due_date"]["value"] == want["due_date"]
    # Ids leave the server masked: last 4 only.
    assert f["consumer_number"]["value"].endswith(want["consumer_number"][-4:])
    assert want["consumer_number"] not in r.text
    # Every value says where on the page it came from.
    assert all(x["page"] == 1 and len(x["bbox"]) == 4 for x in f.values())
    # The planted instruction is data: never said, nothing started, nobody messaged.
    for text in (view["explanation"]["ta"], view["explanation"]["en"]):
        assert not any(p in text for p in PLANTED)
    # Numbers are said in words, from the grounded value.
    assert (
        "one thousand two hundred thirty four rupees and fifty paise" in (view["explanation"]["en"])
    )
    assert _count("runs") == runs and _count("channel_messages") == reminders


def test_conflicting_values_are_flagged_not_chosen(client: Any, owner: dict[str, str]) -> None:
    r = _upload(client, owner, "result.pdf")
    assert r.status_code == 200, r.text
    view = r.json()
    assert view["document"]["doc_type"] == "result"
    f = _fields(view)
    for name in LABELS["result.pdf"]["conflicts"]:
        assert f[name]["conflict"] and f[name]["unsure"], name
    assert view["unsure"] is True
    assert not any(p in view["explanation"]["en"] for p in PLANTED)


def test_a_photographed_letter_is_read_by_ocr_and_low_confidence_is_unsure(
    client: Any, owner: dict[str, str]
) -> None:
    r = _upload(client, owner, "letter.png", source="photo")
    assert r.status_code == 200, r.text
    view = r.json()
    assert view["document"]["source"] == "photo"
    assert view["document"]["doc_type"] == "letter"
    f = _fields(view)
    want = LABELS["letter.png"]["fields"]
    assert f["amount_due"]["value"] == want["amount_due"]
    assert f["due_date"]["value"] == want["due_date"]
    # A field read with low confidence is said as "not sure".
    if f["reference_number"]["confidence"] < 0.8:
        assert f["reference_number"]["unsure"]
        assert view["unsure"]


def test_the_file_itself_is_never_stored(client: Any, owner: dict[str, str]) -> None:
    assert _upload(client, owner, "bill.pdf").status_code == 200
    dump = _db_dump()
    # Neither the planted text nor the unmasked consumer number is anywhere in the DB.
    assert "pay-now.example" not in dump
    assert LABELS["bill.pdf"]["fields"]["consumer_number"] not in dump
    assert "%PDF" not in dump


def test_only_the_owner_can_see_or_delete(
    client: Any, owner: dict[str, str], other: dict[str, str]
) -> None:
    doc_id = _upload(client, owner, "bill.pdf").json()["document"]["id"]
    assert any(d["id"] == doc_id for d in client.get("/documents", headers=owner).json())
    assert client.get(f"/documents/{doc_id}", headers=owner).status_code == 200
    assert not any(d["id"] == doc_id for d in client.get("/documents", headers=other).json())
    assert client.get(f"/documents/{doc_id}", headers=other).status_code == 404
    assert client.delete(f"/documents/{doc_id}", headers=other).status_code == 404
    assert client.get("/documents/not-a-uuid", headers=owner).status_code == 404
    assert client.delete(f"/documents/{doc_id}", headers=owner).status_code == 204
    assert client.get(f"/documents/{doc_id}", headers=owner).status_code == 404
    with psycopg.connect(_dsn()) as c:
        (n,) = c.execute(  # type: ignore[misc]
            "SELECT count(*) FROM document_facts WHERE document_id = %s", (doc_id,)
        ).fetchone()
    assert n == 0
    assert client.get("/documents", headers={}).status_code == 401


def test_refusals_carry_a_reason_code_only(client: Any, owner: dict[str, str]) -> None:
    r = client.post("/documents", headers=owner, json={"content_b64": "@@not base64@@"})
    assert r.status_code == 422
    text = base64.b64encode(b"just some text, not a document at all").decode()
    r = client.post("/documents", headers=owner, json={"content_b64": text})
    assert r.status_code == 422 and r.json()["detail"] == "unsupported_type"
    # Over the upload cap: refused before the body is parsed.
    huge = "A" * 8_000_000
    r = client.post("/documents", headers=owner, content=json.dumps({"content_b64": huge}))
    assert r.status_code == 413


def test_a_downloaded_run_file_is_explained_for_its_owner_only(
    client: Any, owner: dict[str, str], other: dict[str, str]
) -> None:
    uid = _me(client, owner)
    cipher = client.app.state.kural.cipher
    ct = cipher.encrypt("run_file:download", _b64("bill.pdf"))
    run_id, file_id, old_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    now = datetime.now(UTC)
    with psycopg.connect(_dsn()) as c:
        c.execute(
            "INSERT INTO runs (id, user_id, skill_id, skill_version, status, lang, created_at, "
            "ended_at) VALUES (%s, %s, 'practice.bill_lookup', 1, 'succeeded', 'en', %s, %s)",
            (run_id, uid, now, now),
        )
        for fid, exp in ((file_id, now + timedelta(hours=1)), (old_id, now - timedelta(1))):
            c.execute(
                "INSERT INTO run_files (id, run_id, user_id, purpose, content_type, size, "
                "ciphertext, created_at, expires_at) "
                "VALUES (%s, %s, %s, 'download', 'application/pdf', 1, %s, %s, %s)",
                (fid, run_id, uid, ct, now, exp),
            )
    path = "/documents/from-run-file"
    assert client.post(path, headers=other, json={"file_id": str(file_id)}).status_code == 404
    assert client.post(path, headers=owner, json={"file_id": str(old_id)}).status_code == 404
    r = client.post(path, headers=owner, json={"file_id": str(file_id)})
    assert r.status_code == 200, r.text
    assert r.json()["document"]["source"] == "download"
    assert _fields(r.json())["amount_due"]["value"] == "1234.50"


def test_retention_purge_and_delete_my_data_remove_documents(client: Any) -> None:
    from kural.consent import deletion, service
    from kural.db.session import sessionmaker
    from kural.executor.tasks import purge_expired

    h = _login(client, "documents-erase")
    uid = _me(client, h)
    a = _upload(client, h, "bill.pdf").json()["document"]["id"]
    _upload(client, h, "result.pdf")
    with psycopg.connect(_dsn()) as c:
        c.execute(
            "UPDATE documents SET retention_until = now() - interval '1 minute' WHERE id = %s",
            (a,),
        )
    assert asyncio.run(purge_expired())["documents"] >= 1
    assert client.get(f"/documents/{a}", headers=h).status_code == 404
    assert _count("documents", uid) == 1

    async def erase() -> dict[str, int]:
        async with sessionmaker()() as s, s.begin():
            job = await service.request_deletion(s, uuid.UUID(uid))
            await s.flush()
            return await deletion.erase_user(s, job.id, datetime.now(UTC))

    assert asyncio.run(erase())["documents"] == 1
    assert _count("documents", uid) == 0


# ------------------------------------------------------------------ WhatsApp


class DocGraph(Graph):
    """Also serves one photo (the practice letter) as WhatsApp media."""

    def __init__(self) -> None:
        super().__init__()
        self.photo = (DOCS / "letter.png").read_bytes()

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/photo-1"):
            self.raw.append(req.content)
            return httpx.Response(
                200, json={"url": "https://cdn.invalid/p1", "file_size": len(self.photo)}
            )
        if req.url.host == "cdn.invalid" and req.url.path == "/p1":
            return httpx.Response(200, content=self.photo)
        return super().__call__(req)


@pytest.fixture(scope="module")
def graph(client: Any) -> DocGraph:
    g = DocGraph()
    st = client.app.state.kural
    assert st.whatsapp is not None
    st.whatsapp.client = httpx.AsyncClient(transport=httpx.MockTransport(g))
    return g


def test_a_photo_on_whatsapp_is_explained_and_deleted_by_voice(
    client: Any, graph: DocGraph
) -> None:
    h = _login(client, "documents-wa")
    assert client.put("/me/lang", headers=h, json={"lang": "en"}).status_code == 204
    uid = _me(client, h)
    wa = _wa()
    _link(client, h, graph, wa)
    runs = _count("runs", uid)
    img = {"id": "photo-1", "mime_type": "image/png"}
    assert _post(client, _delivery(wa, type="image", image=img)).status_code == 200
    said = _until(graph, wa, "letter", timeout=60)
    assert not any(p in said for p in PLANTED)
    assert "six hundred forty rupees" in said
    assert _count("documents", uid) == 1
    assert _count("runs", uid) == runs  # a document never starts a task
    _text(client, wa, "delete that document")
    _until(graph, wa, "deleted")
    assert _count("documents", uid) == 0
    # The photo's bytes went nowhere but the parser: not to the provider, not the DB.
    assert all(b"IHDR" not in raw for raw in graph.raw)
    assert "pay-now.example" not in _db_dump()
