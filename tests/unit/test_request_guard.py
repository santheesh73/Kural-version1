"""The request-size guard (audit K-17): a malformed Content-Length is a client error, and a
body is cut off while it streams in rather than after it has been buffered."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from kural.api.middleware import SECURITY_HEADERS, HardeningMiddleware

CAP = 1000
UPLOAD_CAP = 5000
JSON = {"Content-Type": "application/json"}


def _client(seen: dict[str, int]) -> TestClient:
    async def echo(request: Request) -> JSONResponse:
        n = 0
        async for chunk in request.stream():  # what a real endpoint does: read as it arrives
            n += len(chunk)
            seen["bytes"] = n
        seen["calls"] = seen.get("calls", 0) + 1
        return JSONResponse({"n": n})

    app = Starlette(
        routes=[
            Route("/x", echo, methods=["POST", "GET"]),
            Route("/documents", echo, methods=["POST"]),
            Route("/channels/phone/fake/answer", echo, methods=["POST"]),
        ]
    )
    app.add_middleware(HardeningMiddleware, max_bytes=CAP, upload_max_bytes=UPLOAD_CAP)
    return TestClient(app)


@pytest.fixture
def seen() -> dict[str, int]:
    return {}


def _chunks(total: int, size: int = 100) -> Iterator[bytes]:
    for _ in range(total // size):
        yield b"x" * size


@pytest.mark.parametrize("bad", ["abc", "-5", "1e3", "12 34", "", "0x10"])
def test_a_malformed_content_length_is_a_400_not_a_crash(bad: str, seen: dict[str, int]) -> None:
    r = _client(seen).post("/x", content=b"{}", headers={**JSON, "Content-Length": bad})
    assert r.status_code == 400, r.text
    assert "calls" not in seen  # the application never ran


def test_conflicting_content_lengths_are_refused(seen: dict[str, int]) -> None:
    # Two different lengths is how request smuggling starts. Sent as raw ASGI headers, since
    # an HTTP client will not build it for us.
    import asyncio

    app = _client(seen).app
    out: list[dict[str, Any]] = []

    async def run() -> None:
        scope = {
            "type": "http",
            "method": "POST",
            "path": "/x",
            "headers": [
                (b"content-length", b"2"),
                (b"content-length", b"500"),
                (b"content-type", b"application/json"),
            ],
        }

        async def receive() -> dict[str, Any]:
            return {"type": "http.request", "body": b"{}", "more_body": False}

        async def send(msg: dict[str, Any]) -> None:
            out.append(msg)

        await app(scope, receive, send)  # type: ignore[arg-type]

    asyncio.run(run())
    assert out[0]["status"] == 400


def test_a_declared_length_over_the_cap_is_refused_before_any_byte_is_read(
    seen: dict[str, int],
) -> None:
    r = _client(seen).post("/x", content=b"x" * (CAP + 1), headers=JSON)
    assert r.status_code == 413
    assert "calls" not in seen


def test_a_chunked_body_without_a_length_is_cut_off_while_streaming(seen: dict[str, int]) -> None:
    # No Content-Length: only counting as it arrives can stop this. 100 KB would be buffered
    # whole by the old code before it was measured.
    r = _client(seen).post("/x", content=_chunks(100_000), headers=JSON)
    assert r.status_code == 413, r.text
    assert "calls" not in seen
    assert seen.get("bytes", 0) <= CAP + 100  # the handler never saw more than cap + one chunk


def test_a_chunked_body_under_the_cap_goes_through(seen: dict[str, int]) -> None:
    r = _client(seen).post("/x", content=_chunks(500), headers=JSON)
    assert r.status_code == 200 and r.json() == {"n": 500}


def test_a_body_at_exactly_the_cap_goes_through(seen: dict[str, int]) -> None:
    r = _client(seen).post("/x", content=b"x" * CAP, headers=JSON)
    assert r.status_code == 200 and r.json() == {"n": CAP}


def test_the_upload_route_has_its_own_larger_cap(seen: dict[str, int]) -> None:
    c = _client(seen)
    assert c.post("/documents", content=b"x" * 3000, headers=JSON).status_code == 200
    assert c.post("/documents", content=b"x" * (UPLOAD_CAP + 1), headers=JSON).status_code == 413
    assert c.post("/documents", content=_chunks(50_000), headers=JSON).status_code == 413


def test_only_json_bodies_are_accepted(seen: dict[str, int]) -> None:
    c = _client(seen)
    assert c.post("/x", content=b"hello", headers={"Content-Type": "text/plain"}).status_code == 415
    assert c.post("/x", headers={"Content-Type": "text/plain"}).status_code == 200  # no body
    form = {"Content-Type": "application/x-www-form-urlencoded"}
    assert c.post("/x", content=b"a=1", headers=form).status_code == 415
    # the telephony webhooks (signature-checked later) post forms
    assert c.post("/channels/phone/fake/answer", content=b"a=1", headers=form).status_code == 200


def test_security_headers_are_on_every_response_including_refusals(seen: dict[str, int]) -> None:
    c = _client(seen)
    for r in (
        c.get("/x"),
        c.post("/x", content=b"x" * (CAP + 1), headers=JSON),
        c.post("/x", content=b"{}", headers={**JSON, "Content-Length": "abc"}),
        c.post("/x", content=b"hi", headers={"Content-Type": "text/plain"}),
    ):
        for name, value in SECURITY_HEADERS.items():
            assert r.headers.get(name) == value, (r.status_code, name)


def test_the_server_stops_reading_at_the_cap_it_does_not_buffer_the_rest(
    seen: dict[str, int],
) -> None:
    """An endless chunked upload: the guard must stop pulling from the client after the cap
    (the old code buffered the whole body first, so this would never have returned)."""
    import asyncio

    app = _client(seen).app
    pulled = 0
    out: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        nonlocal pulled
        pulled += 1
        assert pulled < 10_000, "the guard kept reading an endless body"
        return {"type": "http.request", "body": b"x" * 100, "more_body": True}

    async def send(msg: dict[str, Any]) -> None:
        out.append(msg)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/x",
        "headers": [(b"transfer-encoding", b"chunked"), (b"content-type", b"application/json")],
    }
    asyncio.run(app(scope, receive, send))  # type: ignore[arg-type]
    assert out[0]["status"] == 413
    assert pulled <= CAP // 100 + 2


# --- K-23: a peer in a denied network is refused before any route ----------------------------


def _deny_client(peer: str, networks: list[str]) -> TestClient:
    from kural.api.middleware import PeerDenyMiddleware

    async def ok(request: Request) -> JSONResponse:
        return JSONResponse({"ok": True})

    app = Starlette(routes=[Route("/anything", ok, methods=["GET", "POST"])])
    app.add_middleware(PeerDenyMiddleware, networks=networks)
    return TestClient(app, client=(peer, 50000))


def test_a_peer_in_a_denied_network_gets_403_on_every_route() -> None:
    c = _deny_client("172.31.251.7", ["172.31.251.0/24"])
    assert c.get("/anything").status_code == 403
    assert c.post("/anything", json={}).status_code == 403
    assert c.get("/no-such-route").status_code == 403  # refused before routing, not after


def test_other_peers_are_untouched() -> None:
    nets = ["172.31.251.0/24"]
    assert _deny_client("172.31.250.10", nets).get("/anything").status_code == 200
    assert _deny_client("172.31.252.1", nets).get("/anything").status_code == 200
    assert _deny_client("10.0.0.5", []).get("/anything").status_code == 200  # nothing denied


def test_a_header_cannot_move_a_peer_out_of_a_denied_network() -> None:
    c = _deny_client("172.31.251.7", ["172.31.251.0/24"])
    r = c.get("/anything", headers={"X-Forwarded-For": "203.0.113.9", "X-Real-IP": "203.0.113.9"})
    assert r.status_code == 403  # the TCP peer decides, never a header


def test_a_websocket_from_a_denied_network_is_closed() -> None:
    import pytest
    from starlette.websockets import WebSocketDisconnect

    c = _deny_client("172.31.251.7", ["172.31.251.0/24"])
    with pytest.raises(WebSocketDisconnect) as e, c.websocket_connect("/anything"):
        pass
    assert e.value.code == 1008


def test_the_setting_rejects_a_typo_at_start_up() -> None:
    import pytest

    from kural.core.config import Settings

    with pytest.raises(ValueError, match="does not appear to be an IPv4 or IPv6 network"):
        Settings(_env_file=None, deny_peer_cidrs="172.31.251.0/99")  # type: ignore[call-arg,arg-type]
