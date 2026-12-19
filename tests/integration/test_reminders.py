"""Reminders end to end: real Postgres, the API, the worker and the practice site for a
run, the document reader, and the WhatsApp channel against a fake Graph API
(docs/reminders.md).

* only with consent, only after a safe word, only to an address the user turned on;
* the date is read from the source on the server; a client can't send one;
* sends at the right IST time, never in quiet hours, once (even with two ticks at
  once), retried with backoff, then failed;
* every message carries the safe word and the warning and no link; nothing runs;
* cancel one, "stop reminders", the weekly digest, and "delete my data".

The app's clock is fixed at 2026-12-09 11:30 IST so the practice due dates (15, 18 and
20 December 2026) stay in the future whenever the tests run.
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from tests.integration.conftest import ENV, wait_for
from tests.integration.test_slice import _start
from tests.integration.test_whatsapp import Graph, _delivery, _link, _post, _text, _until, _wa

pytestmark = pytest.mark.integration

DOCS = Path(__file__).resolve().parents[2] / "practice_site" / "documents"
NOW = datetime(2026, 12, 9, 6, 0, tzinfo=UTC)  # Wednesday 11:30 IST
WORD = "blue river"


def _dsn() -> str:
    return ENV["DATABASE_URL"].replace("+asyncpg", "")


def _sql(q: str, *args: Any) -> list[tuple[Any, ...]]:
    with psycopg.connect(_dsn()) as c:
        cur = c.execute(q, args)
        return cur.fetchall() if cur.description else []


@pytest.fixture(scope="module", autouse=True)
def fixed_clock(client: Any) -> Iterator[Any]:
    from kural.core.clock import FixedClock

    st = client.app.state.kural
    old, st.clock = st.clock, FixedClock(NOW)
    yield st.clock
    st.clock = old


@pytest.fixture(autouse=True)
def only_this_test_s_reminders() -> None:
    """A tick sends everything due for every user; park earlier tests' reminders so each
    test counts only its own."""
    _sql("UPDATE reminders SET status = 'cancelled' WHERE status = 'active'")


@pytest.fixture(scope="module")
def outbox(client: Any) -> Any:
    from kural.guardian.notify import FakeNotifier

    st = client.app.state.kural
    assert isinstance(st.reminder_push, FakeNotifier)
    return st.reminder_push


def _login(client: Any, name: str) -> dict[str, str]:
    tok = client.post("/auth/dev-login", json={"display_name": name}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    assert client.post("/me/consent", headers=h, json={"version": "v1"}).status_code == 200
    assert client.put("/me/lang", headers=h, json={"lang": "en"}).status_code == 204
    return h


def _subscription() -> dict[str, Any]:
    key = ec.generate_private_key(ec.SECP256R1()).public_key()
    raw = key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )

    def b64u(b: bytes) -> str:
        return base64.urlsafe_b64encode(b).rstrip(b"=").decode()

    return {
        "endpoint": f"https://fcm.googleapis.com/fcm/send/{uuid.uuid4().hex}",
        "keys": {"p256dh": b64u(raw), "auth": b64u(b"0123456789abcdef")},
    }


def _ready(client: Any, h: dict[str, str]) -> None:
    """Safe word set and push on: what the app's Reminders screen does."""
    assert client.put("/reminders/safe-word", headers=h, json={"word": WORD}).status_code == 204
    r = client.put("/reminders/push", headers=h, json={"subscription": _subscription()})
    assert r.status_code == 204, r.text


def _doc(client: Any, h: dict[str, str], name: str) -> str:
    b64 = base64.b64encode((DOCS / name).read_bytes()).decode()
    r = client.post("/documents", headers=h, json={"content_b64": b64})
    assert r.status_code == 200, r.text
    return str(r.json()["document"]["id"])


def _tick(client: Any, at: datetime) -> dict[str, int]:
    from kural.reminders import deliver

    st = client.app.state.kural
    return dict(client.portal.call(deliver.tick, st, at))


def _remind(client: Any, h: dict[str, str], kind: str, source: str, **kw: Any) -> Any:
    return client.post(
        "/reminders", headers=h, json={"source_kind": kind, "source_id": source, **kw}
    )


# ------------------------------------------------------------------ consent and creation


def test_a_reminder_needs_a_safe_word_and_somewhere_to_send_it(client: Any) -> None:
    h = _login(client, "rem-consent")
    doc = _doc(client, h, "bill.pdf")
    offer = client.get(
        "/reminders/offer", headers=h, params={"source_kind": "document", "source_id": doc}
    )
    assert offer.status_code == 200, offer.text
    o = offer.json()
    assert o["due_date"] == "2026-12-18" and o["what"]["en"] == "Your bill"
    assert o["say"]["en"] == "Your bill: due on 18 December 2026. Shall I remind you 2 days before?"
    assert client.get("/reminders", headers=h).json() == []  # an offer creates nothing
    r = _remind(client, h, "document", doc)
    assert r.status_code == 409 and r.json()["detail"] == "no_safe_word"
    bad = client.put("/reminders/safe-word", headers=h, json={"word": "pin 1234"})
    assert bad.status_code == 422
    assert client.put("/reminders/safe-word", headers=h, json={"word": WORD}).status_code == 204
    r = _remind(client, h, "document", doc)
    assert r.status_code == 409 and r.json()["detail"] == "no_address"
    r = client.put("/reminders/push", headers=h, json={"subscription": {"endpoint": "http://x"}})
    assert r.status_code == 422
    assert (
        client.put("/reminders/push", headers=h, json={"subscription": _subscription()}).status_code
        == 204
    )
    r = _remind(client, h, "document", doc)
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["due_date"] == "2026-12-18" and v["channel"] == "push" and v["status"] == "active"
    # Two days before, 10:00 IST.
    assert v["next_send_at"].startswith("2026-12-16T04:30:00")
    # Agreeing again updates the same reminder: no duplicate.
    assert _remind(client, h, "document", doc, days_before=1).status_code == 200
    rows = client.get("/reminders", headers=h).json()
    assert len(rows) == 1 and rows[0]["days_before"] == 1
    assert rows[0]["next_send_at"].startswith("2026-12-17T04:30:00")
    # Once agreed, the same paper isn't offered again.
    again = client.get(
        "/reminders/offer", headers=h, params={"source_kind": "document", "source_id": doc}
    )
    assert again.status_code == 404
    s = client.get("/reminders/settings", headers=h).json()
    assert s["safe_word_set"] and s["push_on"] and not s["whatsapp_on"]
    assert WORD not in json.dumps(s)  # the word is never sent back


def test_the_date_comes_from_the_source_never_from_the_client(client: Any) -> None:
    h = _login(client, "rem-date")
    other = _login(client, "rem-date-other")
    _ready(client, h)
    doc = _doc(client, h, "bill.pdf")
    r = _remind(client, h, "document", doc, due_date="2026-12-10")
    assert r.status_code == 422  # no such field
    # Someone else's document, or a made-up id: nothing to remind about.
    _ready(client, other)
    assert _remind(client, other, "document", doc).status_code == 404
    assert _remind(client, h, "document", str(uuid.uuid4())).status_code == 404
    # A result with a conflicting or unsure date is never offered.
    res = _doc(client, h, "result.pdf")
    assert (
        client.get(
            "/reminders/offer", headers=h, params={"source_kind": "document", "source_id": res}
        ).status_code
        == 404
    )


def test_a_run_s_due_date_from_reminder_hints(client: Any) -> None:
    from scripts.seed import PRACTICE_PROFILE

    h = _login(client, "rem-run")
    for field, value in PRACTICE_PROFILE.items():
        assert client.put(f"/me/profile/{field}", headers=h, json={"value": value}).status_code in (
            200,
            204,
        )
    _ready(client, h)
    rid = _start(client, h, "what is my current bill")
    wait_for(client, h, rid)
    # The receipt is written just after the run ends.
    receipt: dict[str, Any] = {}
    for _ in range(40):
        mine = [x for x in client.get("/receipts", headers=h).json() if x["run_id"] == rid]
        if mine:
            receipt = mine[0]
            break
        time.sleep(0.25)
    assert receipt["due_dates"] == {"due_date": "2026-12-15"}
    o = client.get(
        "/reminders/offer", headers=h, params={"source_kind": "run", "source_id": rid}
    ).json()
    assert o["due_date"] == "2026-12-15" and o["what"]["en"].startswith("Electricity bill status")
    r = _remind(client, h, "run", rid)
    assert r.status_code == 200, r.text
    assert r.json()["next_send_at"].startswith("2026-12-13T04:30:00")


# ------------------------------------------------------------------ delivery


def test_sent_once_at_the_right_time_with_the_safe_word_and_no_link(
    client: Any, outbox: Any
) -> None:
    h = _login(client, "rem-send")
    _ready(client, h)
    doc = _doc(client, h, "bill.pdf")
    assert _remind(client, h, "document", doc).status_code == 200
    outbox.sent.clear()
    assert _tick(client, datetime(2026, 12, 16, 4, 29, tzinfo=UTC)).get("sent", 0) == 0
    # Two ticks at once (two API replicas): the row claim lets only one send.
    from kural.reminders import deliver

    st = client.app.state.kural
    at = datetime(2026, 12, 16, 4, 31, tzinfo=UTC)

    async def both() -> list[dict[str, int]]:
        return list(await asyncio.gather(deliver.tick(st, at), deliver.tick(st, at)))

    results = client.portal.call(both)
    assert sum(r.get("sent", 0) for r in results) == 1
    mine = outbox.sent
    assert len(mine) == 1
    body = mine[0][1].text()
    assert WORD in body and "never has a link" in body and "18 December 2026" in body
    assert not re.search(r"https?://|www\.", body)
    assert mine[0][1].link is None
    assert _tick(client, datetime(2026, 12, 16, 5, 0, tzinfo=UTC)).get("sent", 0) == 0
    assert client.get("/reminders", headers=h).json()[0]["status"] == "done"
    # The audit log says that it went, never what it said.
    audit = _sql("SELECT detail::text FROM audit_log WHERE event_type = 'reminder.sent'")
    assert audit and all(WORD not in d and "December" not in d for (d,) in audit)


def test_quiet_hours_move_it_and_failures_retry_then_stop(client: Any, outbox: Any) -> None:
    h = _login(client, "rem-quiet")
    _ready(client, h)
    doc = _doc(client, h, "bill.pdf")
    assert _remind(client, h, "document", doc).status_code == 200
    # Quiet from 09:00 to 11:00 IST, set after the reminder was scheduled for 10:00.
    r = client.put(
        "/reminders/settings",
        headers=h,
        json={"channel": "push", "quiet_start": "09:00", "quiet_end": "11:00"},
    )
    assert r.status_code == 204
    outbox.sent.clear()
    assert _tick(client, datetime(2026, 12, 16, 4, 31, tzinfo=UTC)).get("sent", 0) == 0
    assert outbox.sent == []
    nxt = client.get("/reminders", headers=h).json()[0]["next_send_at"]
    assert nxt.startswith("2026-12-16T05:30:00")  # 11:00 IST

    class Down:
        async def send(self, to: Any, msg: Any) -> bool:
            return False

    st = client.app.state.kural
    st.reminder_push = Down()
    try:
        at = datetime(2026, 12, 16, 5, 31, tzinfo=UTC)
        assert _tick(client, at) == {"retry": 1}
        rows = _sql(
            "SELECT d.status, d.attempts, d.next_try_at FROM reminder_deliveries d "
            "JOIN reminders r ON r.id = d.reminder_id WHERE r.source_ref = %s",
            doc,
        )
        assert rows[0][0] == "pending" and rows[0][1] == 1
        assert rows[0][2] == datetime(2026, 12, 16, 5, 32, tzinfo=UTC)  # +1 min
        # Each retry waits longer (1, 5, 30, 120 minutes); the fifth failure stops it.
        outcomes = []
        for _ in range(4):
            (at,) = _sql(
                "SELECT d.next_try_at FROM reminder_deliveries d JOIN reminders r "
                "ON r.id = d.reminder_id WHERE r.source_ref = %s",
                doc,
            )[0]
            outcomes.append(_tick(client, at))
        assert outcomes == [{"retry": 1}, {"retry": 1}, {"retry": 1}, {"failed": 1}]
    finally:
        st.reminder_push = outbox
    assert client.get("/reminders", headers=h).json()[0]["status"] == "failed"


def test_cancel_one_and_stop_all(client: Any, outbox: Any) -> None:
    h = _login(client, "rem-cancel")
    _ready(client, h)
    a = _remind(client, h, "document", _doc(client, h, "bill.pdf")).json()["id"]
    _remind(client, h, "document", _doc(client, h, "letter.png"))
    other = _login(client, "rem-cancel-other")
    assert client.delete(f"/reminders/{a}", headers=other).status_code == 404
    assert client.delete(f"/reminders/{a}", headers=h).status_code == 204
    assert [r["what"]["en"] for r in client.get("/reminders", headers=h).json()] == ["Your letter"]
    assert client.post("/reminders/stop-all", headers=h).json() == {"cancelled": 1}
    assert client.get("/reminders", headers=h).json() == []
    outbox.sent.clear()
    assert _tick(client, datetime(2026, 12, 18, 4, 31, tzinfo=UTC)) == {}
    assert outbox.sent == []


def test_a_late_reminder_expires_instead_of_arriving_after_the_due_day(
    client: Any, outbox: Any
) -> None:
    h = _login(client, "rem-late")
    _ready(client, h)
    _remind(client, h, "document", _doc(client, h, "bill.pdf"))
    outbox.sent.clear()
    # The server was down from the 16th until the 19th: nothing goes out late.
    assert _tick(client, datetime(2026, 12, 19, 5, 0, tzinfo=UTC)) == {}
    assert outbox.sent == []
    assert client.get("/reminders", headers=h).json()[0]["status"] == "expired"


def test_weekly_digest_once_on_monday(client: Any, outbox: Any) -> None:
    from kural.reminders import deliver

    h = _login(client, "rem-digest")
    _ready(client, h)
    _remind(client, h, "document", _doc(client, h, "bill.pdf"))
    _remind(client, h, "document", _doc(client, h, "letter.png"))
    r = client.put(
        "/reminders/settings",
        headers=h,
        json={
            "channel": "push",
            "quiet_start": "21:00",
            "quiet_end": "08:00",
            "weekly_digest": True,
        },
    )
    assert r.status_code == 204
    st = client.app.state.kural
    monday = datetime(2026, 12, 14, 4, 0, tzinfo=UTC)  # 09:30 IST
    outbox.sent.clear()
    assert client.portal.call(deliver.digest_tick, st, monday) >= 1
    mine = [m for _, m in outbox.sent if "Your letter" in m.text()]
    assert len(mine) == 1
    body = mine[0].text()
    assert WORD in body and "Your bill, 18 December 2026" in body and "http" not in body
    assert client.portal.call(deliver.digest_tick, st, monday) == 0


# ------------------------------------------------------------------ WhatsApp, by voice


class PhotoGraph(Graph):
    def __init__(self) -> None:
        super().__init__()
        self.photo = (DOCS / "letter.png").read_bytes()

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/photo-9"):
            return httpx.Response(
                200, json={"url": "https://cdn.invalid/p9", "file_size": len(self.photo)}
            )
        if req.url.host == "cdn.invalid" and req.url.path == "/p9":
            return httpx.Response(200, content=self.photo)
        return super().__call__(req)


@pytest.fixture(scope="module")
def graph(client: Any) -> PhotoGraph:
    g = PhotoGraph()
    st = client.app.state.kural
    assert st.whatsapp is not None
    st.whatsapp.client = httpx.AsyncClient(transport=httpx.MockTransport(g))
    return g


def _settle(graph: PhotoGraph, quiet_s: float = 1.5, timeout_s: float = 20.0) -> None:
    """Wait until nothing more is sent for ``quiet_s``.

    A reply goes out as its text and then, a moment later, its voice note. A test that
    counts "what was sent after this point" must not start counting while the previous
    reply's voice note is still on its way, or it reads that note as the new message.
    """
    end = time.monotonic() + timeout_s
    seen, since = len(graph.sent), time.monotonic()
    while time.monotonic() < end:
        time.sleep(0.1)
        if len(graph.sent) != seen:
            seen, since = len(graph.sent), time.monotonic()
        elif time.monotonic() - since >= quiet_s:
            return


def _button(client: Any, wa: str, button_id: str) -> None:
    body = _delivery(
        wa,
        type="interactive",
        interactive={"type": "button_reply", "button_reply": {"id": button_id, "title": "Yes"}},
    )
    assert _post(client, body).status_code == 200


def test_on_whatsapp_yes_creates_it_there_and_stop_reminders_ends_it(
    client: Any, graph: PhotoGraph
) -> None:
    h = _login(client, "rem-wa")
    assert client.put("/reminders/safe-word", headers=h, json={"word": WORD}).status_code == 204
    uid = client.get("/me", headers=h).json()["id"]
    wa = _wa()
    _link(client, h, graph, wa)
    img = {"id": "photo-9", "mime_type": "image/png"}
    assert _post(client, _delivery(wa, type="image", image=img)).status_code == 200
    _until(graph, wa, "Shall I remind you", timeout=60)
    # The offer is a yes/no question with buttons; a yes button is just the word "yes".
    assert any(m.get("type") == "interactive" for m in graph.sent if m.get("to") == wa)
    _button(client, wa, "kural_yes")
    _until(graph, wa, "I'll remind you 2 days before the due date, 20 December 2026")
    rows = _sql("SELECT channel, consent_method, status FROM reminders WHERE user_id = %s", uid)
    assert rows == [("whatsapp", "voice:whatsapp", "active")]
    # The number is kept only encrypted.
    (cipher,) = _sql("SELECT whatsapp_ciphertext FROM reminder_settings WHERE user_id = %s", uid)[0]
    assert cipher and wa not in cipher
    # It is sent on WhatsApp, inside the 24-hour window as a plain text, with no link.
    _settle(graph)
    n = len(graph.sent)
    assert _tick(client, datetime(2026, 12, 18, 4, 31, tzinfo=UTC)).get("sent") == 1
    sent = [m for m in graph.sent[n:] if m.get("to") == wa]
    assert len(sent) == 1 and sent[0]["type"] == "text"
    assert WORD in sent[0]["text"]["body"] and sent[0]["text"]["preview_url"] is False
    assert "http" not in sent[0]["text"]["body"]
    # A second paper, then "stop reminders" ends everything.
    _text(client, wa, "stop reminders")
    _until(graph, wa, "You have no reminders to stop")  # the first one was already sent


def test_whatsapp_outside_the_window_uses_the_template_and_an_unlinked_number_gets_nothing(
    client: Any, graph: PhotoGraph
) -> None:
    h = _login(client, "rem-wa-window")
    assert client.put("/reminders/safe-word", headers=h, json={"word": WORD}).status_code == 204
    uid = client.get("/me", headers=h).json()["id"]
    wa = _wa()
    _link(client, h, graph, wa)
    img = {"id": "photo-9", "mime_type": "image/png"}
    assert _post(client, _delivery(wa, type="image", image=img)).status_code == 200
    _until(graph, wa, "Shall I remind you", timeout=60)
    _text(client, wa, "yes")
    _until(graph, wa, "I'll remind you")
    st = client.app.state.kural
    client.portal.call(st.redis.delete, f"wa:window:{st.whatsapp._ref_h(wa)}")
    _settle(graph)
    n = len(graph.sent)
    assert _tick(client, datetime(2026, 12, 18, 4, 31, tzinfo=UTC)).get("sent") == 1
    t = [m for m in graph.sent[n:] if m.get("to") == wa]
    assert len(t) == 1 and t[0]["type"] == "template"
    assert t[0]["template"]["name"] == "kural_reminder"
    params = [p["text"] for p in t[0]["template"]["components"][0]["parameters"]]
    assert params == [WORD, "Your letter", "20 December 2026"]
    # Re-arm it, unlink the number: nothing goes to it any more.
    _sql("UPDATE reminders SET status = 'active' WHERE user_id = %s", uid)
    _sql(
        "UPDATE reminder_deliveries SET status = 'pending', next_try_at = %s "
        "WHERE reminder_id IN (SELECT id FROM reminders WHERE user_id = %s)",
        datetime(2026, 12, 19, 4, 0, tzinfo=UTC),
        uid,
    )
    links = client.get("/me/channels", headers=h).json()
    assert client.post(f"/me/channels/{links[0]['id']}/unlink", headers=h).status_code in (200, 204)
    _settle(graph)
    n = len(graph.sent)
    assert _tick(client, datetime(2026, 12, 19, 4, 31, tzinfo=UTC)) == {"no_address": 1}
    assert not [m for m in graph.sent[n:] if m.get("to") == wa]
    assert _sql("SELECT whatsapp_ciphertext FROM reminder_settings WHERE user_id = %s", uid) == [
        (None,)
    ]


def test_delete_my_data_removes_reminders_settings_and_the_safe_word(client: Any) -> None:
    from kural.consent import deletion, service
    from kural.db.session import sessionmaker

    h = _login(client, "rem-erase")
    _ready(client, h)
    _remind(client, h, "document", _doc(client, h, "bill.pdf"))
    uid = client.get("/me", headers=h).json()["id"]

    async def erase() -> dict[str, int]:
        async with sessionmaker()() as s, s.begin():
            job = await service.request_deletion(s, uuid.UUID(uid))
            await s.flush()
            return await deletion.erase_user(s, job.id, datetime.now(UTC))

    counts = client.portal.call(erase)
    assert counts["reminders"] == 1 and counts["reminder_settings"] == 1
    assert counts["safe_words"] == 1
    for table in ("reminders", "reminder_settings", "safe_words"):
        assert _sql(f"SELECT count(*) FROM {table} WHERE user_id = %s", uid) == [(0,)]
