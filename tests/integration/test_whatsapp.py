"""The WhatsApp channel end to end: signed webhooks in, a fake Graph API out, the real
worker, Chromium and practice site in between (docs/channels.md).

* webhook verification, signatures and replays;
* linking by a 6-digit code from the PWA; unlinking by voice and from the PWA;
* a read skill by text and by voice note (the audio is transcoded, then dropped);
* a write: the read-back is said, "yes" in chat never mints a token, the "open the app"
  link works once and only for its owner;
* a secret step: a link, never a request in chat; the chat canary goes nowhere,
  including the payloads sent to the provider.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import random
import subprocess
import time
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest

from tests.integration.conftest import ENV, LOGS, submissions, wait_for
from tests.integration.test_channels import CANARY_CHAT, _db_dump, _latest_run, _tokens_minted
from tests.integration.test_slice import _redis_dump

pytestmark = pytest.mark.integration

SECRET = ENV["WHATSAPP_APP_SECRET"]


class Graph:
    """The Cloud API as Kural sees it: records every message, serves one voice note."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.raw: list[bytes] = []
        self.voice = b""

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.raw.append(req.content)
        path = req.url.path
        if path.endswith("/messages"):
            self.sent.append(json.loads(req.content))
            return httpx.Response(200, json={"messages": [{"id": f"wamid.{uuid.uuid4().hex}"}]})
        if path.endswith("/media"):
            return httpx.Response(200, json={"id": "up-1"})
        if path.endswith("/voice-1"):
            return httpx.Response(
                200, json={"url": "https://cdn.invalid/v1", "file_size": len(self.voice)}
            )
        if req.url.host == "cdn.invalid":
            return httpx.Response(200, content=self.voice)
        return httpx.Response(404)

    def texts(self, to: str) -> list[str]:
        out = []
        for m in self.sent:
            if m.get("to") != to:
                continue
            if m["type"] == "text":
                out.append(m["text"]["body"])
            elif m["type"] == "interactive":
                out.append(m["interactive"]["body"]["text"])
        return out


class HeardSTT:
    """Stands in for Sarvam: checks it got transcoded WAV, returns a fixed transcript."""

    name = "heard"

    def __init__(self) -> None:
        self.text = ""
        self.got: list[tuple[str, bytes]] = []

    async def transcribe(self, audio: bytes, lang: str, content_type: str) -> Any:
        from kural.voice.interfaces import Transcript

        self.got.append((content_type, audio[:4]))
        return Transcript(self.text, "en", 0.95, self.name)


@pytest.fixture(scope="module")
def graph(client: Any) -> Graph:
    g = Graph()
    st = client.app.state.kural
    assert st.whatsapp is not None
    st.whatsapp.client = httpx.AsyncClient(transport=httpx.MockTransport(g))
    return g


@pytest.fixture(scope="module")
def heard(client: Any) -> Iterator[HeardSTT]:
    st = client.app.state.kural
    h, before = HeardSTT(), st.stt
    st.stt = h
    yield h
    st.stt = before


@pytest.fixture(scope="module")
def auth(client: Any) -> dict[str, str]:
    from scripts.seed import PRACTICE_PROFILE

    tok = client.post("/auth/dev-login", json={"display_name": "whatsapp"}).json()
    h = {"Authorization": f"Bearer {tok['access_token']}"}
    assert client.post("/me/consent", headers=h, json={"version": "v1"}).status_code == 200
    for field, value in PRACTICE_PROFILE.items():
        r = client.put(f"/me/profile/{field}", headers=h, json={"value": value})
        assert r.status_code in (200, 204), r.text
    # A WhatsApp conversation starts in the account's language.
    assert client.put("/me/lang", headers=h, json={"lang": "en"}).status_code == 204
    return h


def _wa() -> str:
    return "9199" + "".join(random.choice("0123456789") for _ in range(8))


def _post(client: Any, body: bytes, secret: str = SECRET) -> Any:
    sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return client.post(
        "/channels/whatsapp/webhook",
        content=body,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig},
    )


def _delivery(wa: str, msg_id: str | None = None, ts: float | None = None, **m: Any) -> bytes:
    msg = {
        "id": msg_id or f"wamid.{uuid.uuid4().hex}",
        "from": wa,
        "timestamp": str(int(ts if ts is not None else time.time())),
        **m,
    }
    value = {"messaging_product": "whatsapp", "messages": [msg]}
    return json.dumps(
        {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": value}]}]}
    ).encode()


def _text(client: Any, wa: str, text: str, **kw: Any) -> None:
    r = _post(client, _delivery(wa, type="text", text={"body": text}, **kw))
    assert r.status_code == 200, r.text


def _until(graph: Graph, wa: str, want: str | Callable[[str], bool], timeout: float = 40) -> str:
    deadline = time.time() + timeout
    while time.time() < deadline:
        for t in graph.texts(wa):
            if (want in t) if isinstance(want, str) else want(t):
                return t
        time.sleep(0.2)
    raise TimeoutError(f"never said {want!r}: {graph.texts(wa)}")


def _link(client: Any, auth: dict[str, str], graph: Graph, wa: str) -> None:
    r = client.post("/me/channels/link-code", headers=auth, json={"channel": "whatsapp"})
    assert r.status_code == 200, r.text
    _text(client, wa, r.json()["code"])
    _until(graph, wa, "now linked")


def _begin(client: Any, graph: Graph, wa: str, utterance: str) -> None:
    """Ask; accept the saved-profile offer ("ending 9012?") when it comes."""
    n = len(graph.texts(wa))
    _text(client, wa, utterance)
    deadline = time.time() + 30
    while time.time() < deadline:
        new = graph.texts(wa)[n:]
        if any("ending" in t for t in new):
            n = len(graph.texts(wa))
            _text(client, wa, "yes")
            continue
        if new and not any("ending" in t for t in new):
            return
        time.sleep(0.2)


# ------------------------------------------------------------------ webhook security


def test_verification_handshake(client: Any) -> None:
    q = {"hub.mode": "subscribe", "hub.challenge": "1158201444"}
    r = client.get("/channels/whatsapp/webhook", params={**q, "hub.verify_token": "wa-verify-test"})
    assert r.status_code == 200 and r.text == "1158201444"
    r = client.get("/channels/whatsapp/webhook", params={**q, "hub.verify_token": "guess"})
    assert r.status_code == 403


def test_unsigned_or_forged_deliveries_are_rejected(client: Any, graph: Graph) -> None:
    wa = _wa()
    body = _delivery(wa, type="text", text={"body": "hello"})
    r = client.post(
        "/channels/whatsapp/webhook", content=body, headers={"Content-Type": "application/json"}
    )
    assert r.status_code == 401
    assert _post(client, body, secret="not-the-app-secret").status_code == 401
    time.sleep(1)
    assert graph.texts(wa) == []


def test_unlinked_number_gets_only_how_to_link(client: Any, graph: Graph) -> None:
    wa = _wa()
    _text(client, wa, "what is my current bill")
    said = _until(graph, wa, "isn't linked")
    assert "இணைக்கப்படவில்லை" in said  # Tamil first, then English
    _text(client, wa, "123456")
    _until(graph, wa, "wrong or has expired")


def test_link_code_is_single_use_and_rate_limited(
    client: Any, auth: dict[str, str], graph: Graph
) -> None:
    r = client.post("/me/channels/link-code", headers=auth, json={"channel": "whatsapp"})
    code = r.json()["code"]
    wa, other = _wa(), _wa()
    _text(client, wa, code)
    _until(graph, wa, "now linked")
    _text(client, other, code)  # spent
    _until(graph, other, "wrong or has expired")
    links = client.get("/me/channels", headers=auth).json()
    assert any(link["last4"] == wa[-4:] for link in links)
    assert all(wa not in json.dumps(link) for link in links)  # never the full number

    # Guessing: five wrong codes an hour per number, then even a right one is refused.
    guesser = _wa()
    for i in range(5):
        _text(client, guesser, f"{100000 + i}")
    time.sleep(1)
    good = client.post("/me/channels/link-code", headers=auth, json={"channel": "whatsapp"})
    _text(client, guesser, good.json()["code"])
    time.sleep(2)
    assert not any("now linked" in t for t in graph.texts(guesser))


def test_replays_and_late_messages_do_nothing(
    client: Any, auth: dict[str, str], graph: Graph
) -> None:
    import psycopg

    wa = _wa()
    _link(client, auth, graph, wa)
    with psycopg.connect(ENV["DATABASE_URL"].replace("+asyncpg", "")) as c:
        (before,) = c.execute("SELECT count(*) FROM runs").fetchone()
    # A message delivered 20 minutes late (a provider retry): not acted on.
    _text(client, wa, "what is my current bill", ts=time.time() - 1200)
    _until(graph, wa, "reached me late")
    # The same message id twice: handled once.
    body = _delivery(wa, msg_id="wamid.replay-1", type="text", text={"body": "unlink"})
    assert _post(client, body).status_code == 200
    _until(graph, wa, "Unlink this number")
    n = len(graph.texts(wa))
    assert _post(client, body).status_code == 200
    time.sleep(1.5)
    assert len(graph.texts(wa)) == n
    with psycopg.connect(ENV["DATABASE_URL"].replace("+asyncpg", "")) as c:
        (after,) = c.execute("SELECT count(*) FROM runs").fetchone()
    assert after == before


# ------------------------------------------------------------------ reads


def test_read_skill_by_text_and_voice_note(
    client: Any, auth: dict[str, str], graph: Graph, heard: HeardSTT
) -> None:
    wa = _wa()
    _link(client, auth, graph, wa)
    _begin(client, graph, wa, "what is my current bill")
    _until(graph, wa, "nine zero one two")
    assert "123456789012" not in json.dumps(graph.sent)  # masked on the channel
    assert wait_for(client, auth, _latest_run())["status"] == "succeeded"
    # Every reply also went out as a voice note.
    assert any(m["type"] == "audio" and m["to"] == wa for m in graph.sent)

    # The same by voice note: downloaded, transcoded to WAV, transcribed, dropped.
    graph.voice = subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=440:d=1",
         "-c:a", "libopus", "-f", "ogg", "pipe:1"],
        capture_output=True,
        check=True,
    ).stdout  # fmt: skip
    heard.text = "what is my current bill"
    body = _delivery(wa, type="audio", audio={"id": "voice-1", "mime_type": "audio/ogg"})
    assert _post(client, body).status_code == 200
    _until(graph, wa, lambda t: sum("ending 9 0 1 2" in x for x in graph.texts(wa)) >= 2)
    assert heard.got and heard.got[-1] == ("audio/wav", b"RIFF")
    _text(client, wa, "yes")
    _until(graph, wa, lambda t: sum("nine zero one two" in x for x in graph.texts(wa)) >= 2)


# ------------------------------------------------------------------ writes and secrets


def test_write_needs_the_app_and_the_secret_never_enters_chat(
    client: Any, auth: dict[str, str], graph: Graph
) -> None:
    before = submissions()
    wa = _wa()
    _link(client, auth, graph, wa)
    _begin(client, graph, wa, "submit a meter check request")
    said = _until(graph, wa, "type it safely")
    link = said.split("/continue#l=")[1].strip()
    run_id = _latest_run()

    # The PIN typed into the chat anyway: dropped unread, never echoed.
    _text(client, wa, CANARY_CHAT)
    _until(graph, wa, "secret numbers")

    # The link opens the run in the PWA, once, for its owner.
    other = client.post("/auth/dev-login", json={"display_name": "wa-other"}).json()
    oh = {"Authorization": f"Bearer {other['access_token']}"}
    r = client.post("/me/channels/continue", headers=auth, json={"link": link})
    assert r.status_code == 200 and r.json()["run_id"] == run_id
    assert (
        client.post("/me/channels/continue", headers=auth, json={"link": link}).status_code == 404
    )
    assert client.post("/me/channels/continue", headers=oh, json={"link": link}).status_code == 404

    r = client.post(f"/runs/{run_id}/steps/enter_pin/secret", headers=auth, json={"value": "4821"})
    assert r.status_code == 204, r.text
    said = _until(graph, wa, "confirm in the Kural app")
    assert "/continue#l=" in said
    assert any("nine zero one two" in t for t in graph.texts(wa))  # the Guard's read-back

    # "yes" in chat, typed or by button: never a token on a linked number alone.
    _text(client, wa, "yes")
    button = {"button_reply": {"id": "kural_yes", "title": "Yes"}}
    assert _post(client, _delivery(wa, type="interactive", interactive=button)).status_code == 200
    time.sleep(2)
    assert _tokens_minted(run_id) == 0 and submissions() == before

    r = client.post(f"/runs/{run_id}/steps/submit/confirm", headers=auth, json={"utterance": "yes"})
    assert r.json()["status"] == "token_issued"
    assert wait_for(client, auth, run_id)["status"] == "succeeded"
    assert submissions() == before + 1

    # The canary went nowhere: provider payloads, logs, database, Redis.
    assert all(CANARY_CHAT.encode() not in raw for raw in graph.raw)
    for f in LOGS.glob("*.log"):
        assert CANARY_CHAT not in f.read_text(errors="ignore"), f
    assert CANARY_CHAT not in _db_dump()
    assert CANARY_CHAT not in asyncio.run(_redis_dump())
    assert wa not in _db_dump()  # the number itself is stored only as an HMAC


# ------------------------------------------------------------------ unlinking


def test_unlink_by_voice_and_from_the_app(client: Any, auth: dict[str, str], graph: Graph) -> None:
    wa = _wa()
    _link(client, auth, graph, wa)
    _text(client, wa, "unlink this number")
    _until(graph, wa, "Unlink this number")
    _text(client, wa, "no")
    _until(graph, wa, "link stays")
    _text(client, wa, "இந்த எண்ணை நீக்கு")
    deadline = time.time() + 20
    while sum("Unlink this number" in t for t in graph.texts(wa)) < 2:
        assert time.time() < deadline, graph.texts(wa)
        time.sleep(0.2)
    _text(client, wa, "ஆம்")
    _until(graph, wa, "is unlinked")
    _text(client, wa, "what is my current bill")
    _until(graph, wa, "isn't linked")
    assert all(link["last4"] != wa[-4:] for link in client.get("/me/channels", headers=auth).json())

    wa2 = _wa()
    _link(client, auth, graph, wa2)
    [mine] = [x for x in client.get("/me/channels", headers=auth).json() if x["last4"] == wa2[-4:]]
    assert client.post(f"/me/channels/{mine['id']}/unlink", headers=auth).status_code == 204
    assert client.post(f"/me/channels/{mine['id']}/unlink", headers=auth).status_code == 404
    _text(client, wa2, "hello")
    _until(graph, wa2, "isn't linked")
