"""v1 guarantees, proven again on the v2 channels (through the fake WhatsApp and phone
channels, against the real worker, Chromium and practice site).

* no token without a clear yes, and a "yes" from a channel that only knows the number
  never mints one (the PWA or the helper confirms);
* buttons and DTMF are inputs to the same deterministic matcher and Guard token flow;
* the Guard's read-back is what the channel says, and a value swap stops the run;
* secrets: never taken from chat; a phone secret only by DTMF, through the one secret
  path; the canary never reaches logs, the database, Redis or what the channel sent;
* an unlinked address gets nothing.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time
import uuid
from typing import Any

import pytest

from tests.integration.conftest import ENV, LOGS, owner_dsn, submissions, wait_for
from tests.integration.test_slice import _audit_rows, _redis_dump, _redis_get, _redis_set

pytestmark = pytest.mark.integration

# What a user might type in chat while a PIN is asked for, and a keypad PIN. Long enough
# that they can't turn up by chance inside hashes or UUIDs in a database dump.
CANARY_CHAT = "Wq8chatPIN31"
CANARY_DTMF = "731958204617"


@pytest.fixture(scope="module")
def auth(client: Any) -> dict[str, str]:
    """Its own user: runs are rate limited per user, and the v1 tests share theirs."""
    from scripts.seed import PRACTICE_PROFILE

    tok = client.post("/auth/dev-login", json={"display_name": "channels"}).json()
    h = {"Authorization": f"Bearer {tok['access_token']}"}
    assert client.post("/me/consent", headers=h, json={"version": "v1"}).status_code == 200
    for field, value in PRACTICE_PROFILE.items():
        r = client.put(f"/me/profile/{field}", headers=h, json={"value": value})
        assert r.status_code in (200, 204), r.text
    return h


def _ref() -> str:
    return f"fake-{uuid.uuid4().hex[:12]}"


def _link(client: Any, auth: dict[str, str], channel: str, ref: str) -> None:
    r = client.post(f"/dev/channels/{channel}/link", headers=auth, json={"ref": ref})
    assert r.status_code == 204, r.text


def _send(client: Any, channel: str, ref: str, **kw: Any) -> list[dict[str, str]]:
    r = client.post(f"/dev/channels/{channel}/message", json={"ref": ref, **kw})
    assert r.status_code == 200, r.text
    sent: list[dict[str, str]] = r.json()["sent"]
    return sent


def _sync_until(
    client: Any, channel: str, ref: str, want: str, *, assurance: str, timeout: float = 40
) -> list[dict[str, str]]:
    """Collect what the channel says until a message contains ``want`` (or has its kind)."""
    got: list[dict[str, str]] = []
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.post(f"/dev/channels/{channel}/sync", json={"ref": ref, "assurance": assurance})
        assert r.status_code == 200, r.text
        got += r.json()["sent"]
        if any(want == m["kind"] or want in m["text"] for m in got):
            return got
        time.sleep(0.3)
    raise TimeoutError(f"{channel} never said {want!r}: {got}")


def _begin(client: Any, channel: str, ref: str, utterance: str, assurance: str) -> None:
    """Ask for something; accept the saved-profile offer ("ending 9012?") if made."""
    sent = _send(client, channel, ref, text=utterance, language="en", assurance=assurance)
    for _ in range(3):
        if not any("ending" in m["text"] for m in sent):
            return
        sent = _send(client, channel, ref, kind="button", button="yes", assurance=assurance)


def _latest_run(auth_user: str | None = None) -> str:
    import psycopg

    with psycopg.connect(ENV["DATABASE_URL"].replace("+asyncpg", "")) as c:
        (rid,) = c.execute("SELECT id FROM runs ORDER BY created_at DESC LIMIT 1").fetchone()
    return str(rid)


def _db_dump() -> str:
    dsn = owner_dsn().replace("postgresql://", "postgres://")  # an operator-level dump
    return subprocess.run(
        ["pg_dump", "--data-only", dsn],
        capture_output=True,
        text=True,
        env={**os.environ},
        check=True,
    ).stdout


def _tokens_minted(run_id: str) -> int:
    return sum(1 for a in _audit_rows(run_id) if a["event_type"] == "token.minted")


# ------------------------------------------------------------------ identity


def test_unlinked_address_gets_nothing(client: Any) -> None:
    import psycopg

    with psycopg.connect(ENV["DATABASE_URL"].replace("+asyncpg", "")) as c:
        (before,) = c.execute("SELECT count(*) FROM runs").fetchone()
    sent = _send(client, "whatsapp", _ref(), text="what is my current bill", language="en")
    assert [m["kind"] for m in sent] == ["text"]
    assert "isn't linked" in sent[0]["text"]
    with psycopg.connect(ENV["DATABASE_URL"].replace("+asyncpg", "")) as c:
        (after,) = c.execute("SELECT count(*) FROM runs").fetchone()
    assert after == before


# ------------------------------------------------------------------ reads


def test_read_skill_over_whatsapp(client: Any, auth: dict[str, str]) -> None:
    ref = _ref()
    _link(client, auth, "whatsapp", ref)
    _begin(client, "whatsapp", ref, "what is my current bill", "channel")
    got = _sync_until(client, "whatsapp", ref, "nine zero one two", assurance="channel")
    text = json.dumps(got)
    # Masked in what was said; the full consumer number never reaches the channel.
    assert "123456789012" not in text
    run_id = _latest_run()
    assert wait_for(client, auth, run_id)["status"] == "succeeded"


# ------------------------------------------------------------------ writes on WhatsApp


def test_whatsapp_never_takes_a_secret_or_confirms_a_write(
    client: Any, auth: dict[str, str]
) -> None:
    before = submissions()
    ref = _ref()
    _link(client, auth, "whatsapp", ref)
    _begin(client, "whatsapp", ref, "submit a meter check request", "channel")
    got = _sync_until(client, "whatsapp", ref, "type it safely", assurance="channel")
    # A link to the PWA, never a request for the secret in chat.
    assert any("/continue#l=" in m["text"] for m in got)
    assert all(m["kind"] != "secret" for m in got)  # never asked for in chat
    run_id = _latest_run()

    # The user types the PIN into the chat anyway: dropped unread, told where to go.
    sent = _send(client, "whatsapp", ref, text=CANARY_CHAT, assurance="channel")
    assert [m["kind"] for m in sent] == ["text"] and "secret numbers" in sent[0]["text"]
    assert CANARY_CHAT not in json.dumps(sent)

    # The PIN goes in through the PWA's secret form (the one secret path).
    r = client.post(f"/runs/{run_id}/steps/enter_pin/secret", headers=auth, json={"value": "4821"})
    assert r.status_code == 204, r.text
    got = _sync_until(client, "whatsapp", ref, "confirm in the Kural app", assurance="channel")
    # The Guard's read-back is said (masked), then "confirm in the app or with your helper".
    assert any("nine zero one two" in m["text"] for m in got)
    assert all(m["kind"] != "confirm" for m in got)

    # Yes by button and by text: neither mints a token at "channel" assurance.
    for kw in ({"kind": "button", "button": "yes"}, {"text": "yes"}):
        sent = _send(client, "whatsapp", ref, assurance="channel", **kw)
        assert "confirm in the Kural app" in sent[0]["text"]
    assert _tokens_minted(run_id) == 0
    assert asyncio.run(_redis_get_opt(f"kural:run:{run_id}:tok:submit:user")) is None
    assert submissions() == before

    # Confirmed in the PWA instead: the run goes through, once.
    r = client.post(f"/runs/{run_id}/steps/submit/confirm", headers=auth, json={"utterance": "yes"})
    assert r.json()["status"] == "token_issued"
    assert wait_for(client, auth, run_id)["status"] == "succeeded"
    assert submissions() == before + 1

    # The chat canary went nowhere: logs, database, Redis.
    for f in LOGS.glob("*.log"):
        assert CANARY_CHAT not in f.read_text(errors="ignore"), f
    dump = _db_dump()
    assert "channel_messages" in dump and CANARY_CHAT not in dump
    assert CANARY_CHAT not in asyncio.run(_redis_dump())


# ------------------------------------------------------------------ writes on the phone


def _phone_until_confirm(client: Any, auth: dict[str, str], ref: str, pin: str) -> str:
    _link(client, auth, "phone", ref)
    _begin(client, "phone", ref, "submit a meter check request", "pin")
    got = _sync_until(client, "phone", ref, "secret", assurance="pin")
    assert any(m["kind"] == "secret" for m in got)  # asked for on the keypad
    sent = _send(client, "phone", ref, kind="dtmf", dtmf=pin + "#", assurance="pin")
    assert pin not in json.dumps(sent)
    got = _sync_until(client, "phone", ref, "confirm", assurance="pin")
    confirm = next(m for m in got if m["kind"] == "confirm")
    # What the caller hears is the Guard's read-back, masked.
    assert "nine zero one two" in confirm["text"] and "123456789012" not in confirm["text"]
    return _latest_run()


def test_phone_dtmf_secret_and_dtmf_yes_through_the_token_flow(
    client: Any, auth: dict[str, str]
) -> None:
    before = submissions()
    ref = _ref()
    run_id = _phone_until_confirm(client, auth, ref, CANARY_DTMF)
    # An unclear key is not a yes.
    sent = _send(client, "phone", ref, kind="dtmf", dtmf="5", assurance="pin")
    assert _tokens_minted(run_id) == 0 and sent
    _send(client, "phone", ref, kind="dtmf", dtmf="1", assurance="pin")
    assert _tokens_minted(run_id) == 1
    assert wait_for(client, auth, run_id)["status"] == "succeeded"
    assert submissions() == before + 1
    # Pressing 1 again later mints nothing and submits nothing.
    _sync_until(client, "phone", ref, "text", assurance="pin")
    _send(client, "phone", ref, kind="dtmf", dtmf="1", assurance="pin")
    assert _tokens_minted(run_id) == 1 and submissions() == before + 1

    # The keypad PIN followed the secret path only: no trace anywhere.
    for f in LOGS.glob("*.log"):
        assert CANARY_DTMF not in f.read_text(errors="ignore"), f
    assert CANARY_DTMF not in _db_dump()
    assert CANARY_DTMF not in asyncio.run(_redis_dump())
    assert "secret.submitted" in {a["event_type"] for a in _audit_rows(run_id)}


def test_phone_no_declines_and_nothing_is_submitted(client: Any, auth: dict[str, str]) -> None:
    before = submissions()
    ref = _ref()
    run_id = _phone_until_confirm(client, auth, ref, "4821")
    _send(client, "phone", ref, kind="dtmf", dtmf="2", assurance="pin")
    d = wait_for(client, auth, run_id)
    assert d["status"] == "blocked" and submissions() == before
    assert _tokens_minted(run_id) == 0


def test_phone_value_swap_is_refused(client: Any, auth: dict[str, str]) -> None:
    before = submissions()
    ref = _ref()
    run_id = _phone_until_confirm(client, auth, ref, "4821")
    key = f"kural:run:{run_id}:pending:submit"
    rec = json.loads(asyncio.run(_redis_get(key)))
    rec["values_hash"] = "f" * 64  # the executor now means to type other values
    asyncio.run(_redis_set(key, json.dumps(rec)))
    _send(client, "phone", ref, kind="dtmf", dtmf="1", assurance="pin")
    d = wait_for(client, auth, run_id)
    assert d["status"] == "blocked" and submissions() == before
    assert _tokens_minted(run_id) == 0
    assert "guard.mismatch" in {a["event_type"] for a in _audit_rows(run_id)}


def test_phone_stop_while_a_secret_is_asked_cancels(client: Any, auth: dict[str, str]) -> None:
    before = submissions()
    ref = _ref()
    _link(client, auth, "phone", ref)
    _begin(client, "phone", ref, "submit a meter check request", "pin")
    _sync_until(client, "phone", ref, "secret", assurance="pin")
    run_id = _latest_run()
    _send(client, "phone", ref, text="stop", assurance="pin")
    d = wait_for(client, auth, run_id, status=("cancelled", "blocked", "failed"))
    assert d["status"] in ("cancelled", "blocked") and submissions() == before


async def _redis_get_opt(key: str) -> str | None:
    from redis.asyncio import Redis

    r = Redis.from_url(ENV["REDIS_URL"])
    try:
        v = await r.get(key)
        return v.decode() if v else None
    finally:
        await r.aclose()


# ------------------------------------------------------------------ languages (v2 Phase 2)


def test_unreviewed_language_on_a_channel_never_reaches_the_planner(
    client: Any, auth: dict[str, str]
) -> None:
    import psycopg

    ref = _ref()
    _link(client, auth, "whatsapp", ref)
    with psycopg.connect(ENV["DATABASE_URL"].replace("+asyncpg", "")) as c:
        (before,) = c.execute("SELECT count(*) FROM runs").fetchone()
    sent = _send(client, "whatsapp", ref, text="എന്റെ കറന്റ് ബിൽ എത്രയാണ്?")
    assert len(sent) == 1
    assert "Malayalam" in sent[0]["text"] or "மலையாளம்" in sent[0]["text"]
    sent = _send(client, "whatsapp", ref, text="speak in Telugu")
    assert "Telugu" in sent[0]["text"] or "தெலுங்கு" in sent[0]["text"]
    with psycopg.connect(ENV["DATABASE_URL"].replace("+asyncpg", "")) as c:
        (after,) = c.execute("SELECT count(*) FROM runs").fetchone()
    assert after == before


def test_language_list_and_preference(client: Any, auth: dict[str, str]) -> None:
    langs = client.get("/me/languages", headers=auth).json()
    assert [x["code"] for x in langs] == ["ta", "en", "ml", "te", "kn"]
    assert {x["code"]: x["available"] for x in langs} == {
        "ta": True,
        "en": True,
        "ml": False,
        "te": False,
        "kn": False,
    }
    assert langs[2]["native"] == "മലയാളം"
    # An unreviewed language can't be chosen.
    assert client.put("/me/lang", headers=auth, json={"lang": "ml"}).status_code == 409
    assert client.put("/me/lang", headers=auth, json={"lang": "en"}).status_code == 204
    assert client.get("/me", headers=auth).json()["lang"] == "en"
    assert client.put("/me/lang", headers=auth, json={"lang": "ta"}).status_code == 204
