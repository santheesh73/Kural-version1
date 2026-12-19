"""Hardening middleware: security headers, body-size cap, JSON-only, request ids."""

from __future__ import annotations

import ipaddress
import time
from collections.abc import Sequence

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from kural.core.ids import new_id
from kural.core.logging import request_id_var
from kural.core.observability import HTTP_LATENCY, HTTP_REQUESTS
from kural.guard.ip_limit import WINDOW_S, allow, client_ip

SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Strict-Transport-Security": "max-age=63072000; includeSubDomains",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "microphone=(self), camera=(), geolocation=(), payment=()",
    "X-Frame-Options": "DENY",
    "Cache-Control": "no-store",
}


class PeerDenyMiddleware:
    """Refuse every connection whose direct peer is in a denied network (audit K-23).

    Compose networks cannot be one-way: the document parser must share one with the API so
    the API can call it, and so it can also open a connection *to* the API. It holds no token
    and every protected route refuses it, but it has no business here at all, so a request
    from its network is answered 403 (a WebSocket is closed) before it reaches any route.
    The peer is the TCP peer, never a header: nobody gets to pick it.
    """

    def __init__(self, app: ASGIApp, networks: Sequence[str]) -> None:
        self.app = app
        self._nets = [ipaddress.ip_network(n, strict=False) for n in networks]

    def _denied(self, client: tuple[str, int] | None) -> bool:
        if not client:
            return False
        try:
            ip = ipaddress.ip_address(client[0])
        except ValueError:
            return False
        return any(ip in n for n in self._nets)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket") and self._denied(scope.get("client")):
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
                return
            await JSONResponse({"detail": "forbidden"}, status_code=403)(scope, receive, send)
            return
        await self.app(scope, receive, send)


class _BodyTooLargeError(Exception):
    """Raised from the wrapped ``receive`` the moment a body passes its cap."""


class HardeningMiddleware:
    """Security headers, a body-size cap that is enforced while the body streams in, and
    JSON-only bodies.

    Pure ASGI (audit K-17): the old version was a ``BaseHTTPMiddleware`` that called
    ``int(Content-Length)`` (a malformed header was a 500) and then read the whole body into
    memory before comparing its size, so a client could make the server buffer an unbounded
    chunked upload. Now a malformed or conflicting ``Content-Length`` is a 400, a declared
    length over the cap is a 413 before a byte is read, and an undeclared (chunked) body is
    counted as it arrives and cut off the moment it passes the cap.
    """

    # Routes that take a document upload (base64 JSON) and so need a larger body.
    UPLOAD_PATHS = frozenset({"/documents"})
    BODY_METHODS = frozenset({"POST", "PUT", "PATCH"})

    def __init__(self, app: ASGIApp, max_bytes: int, upload_max_bytes: int | None = None) -> None:
        self.app = app
        self.max_bytes = max_bytes
        self.upload_max_bytes = upload_max_bytes or max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id_var.set(str(new_id()))
        started = False

        async def _send(msg: Message) -> None:
            nonlocal started
            if msg["type"] == "http.response.start":
                started = True
                present = {k.lower() for k, _ in msg.get("headers", [])}
                extra = [
                    (k.lower().encode("latin-1"), v.encode("latin-1"))
                    for k, v in SECURITY_HEADERS.items()
                    if k.lower().encode("latin-1") not in present
                ]
                msg = {**msg, "headers": [*msg.get("headers", []), *extra]}
            await send(msg)

        if scope["method"] not in self.BODY_METHODS:
            await self.app(scope, receive, _send)
            return

        cap = self.upload_max_bytes if scope["path"] in self.UPLOAD_PATHS else self.max_bytes
        headers: list[tuple[bytes, bytes]] = list(scope.get("headers") or [])
        lengths = {v.strip() for k, v in headers if k == b"content-length"}
        if len(lengths) > 1 or any(not (v.isascii() and v.isdigit()) for v in lengths):
            # Conflicting lengths are how request smuggling starts; a non-number is just wrong.
            await self._reply(scope, receive, _send, 400, "bad Content-Length")
            return
        declared = int(next(iter(lengths))) if lengths else None
        if declared is not None and declared > cap:
            await self._reply(scope, receive, _send, 413, "request too large")
            return
        # Is there a body at all? Declared non-empty, or chunked (length unknown).
        chunked = any(k == b"transfer-encoding" for k, _ in headers)
        if declared or chunked:
            ctype = next((v for k, v in headers if k == b"content-type"), b"").decode("latin-1")
            # Telephony providers post forms; those routes verify a signature first.
            form_ok = scope["path"].startswith("/channels/phone/") and ctype.startswith(
                "application/x-www-form-urlencoded"
            )
            if not ctype.startswith("application/json") and not form_ok:
                await self._reply(scope, receive, _send, 415, "JSON only")
                return

        seen = 0

        async def _receive() -> Message:
            nonlocal seen
            msg = await receive()
            if msg["type"] == "http.request":
                seen += len(msg.get("body", b""))
                if seen > cap:
                    raise _BodyTooLargeError
            return msg

        try:
            await self.app(scope, _receive, _send)
        except _BodyTooLargeError:
            if started:  # a response is already on the wire: all that is left is to stop
                return
            await self._reply(scope, receive, _send, 413, "request too large")

    @staticmethod
    async def _reply(scope: Scope, receive: Receive, send: Send, code: int, detail: str) -> None:
        await JSONResponse({"detail": detail}, status_code=code)(scope, receive, send)


class MetricsMiddleware:
    """Counts requests by route *template* so ids in paths never become labels."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        status = {"code": 500}

        async def _send(msg: Message) -> None:
            if msg["type"] == "http.response.start":
                status["code"] = int(msg["status"])
            await send(msg)

        start = time.perf_counter()
        try:
            await self.app(scope, receive, _send)
        finally:
            route = scope.get("route")
            # Unmatched paths collapse to one label (stops cardinality blow-up / probing).
            tmpl = getattr(route, "path", "unmatched")
            method = scope.get("method", "")
            HTTP_REQUESTS.labels(method, tmpl, str(status["code"])).inc()
            HTTP_LATENCY.labels(method, tmpl).observe(time.perf_counter() - start)


class IpRateLimitMiddleware:
    """429s a client IP that exceeds its bucket (see kural.guard.ip_limit)."""

    def __init__(self, app: ASGIApp, pepper: bytes, trusted_proxies: list[str]) -> None:
        self.app = app
        self.pepper = pepper
        self.trusted = trusted_proxies

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        state = getattr(scope["app"].state, "kural", None)
        if state is None:  # app still starting
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        xff = headers.get(b"x-forwarded-for", b"").decode("latin-1") or None
        peer = (scope.get("client") or (None,))[0]
        ip = client_ip(peer, xff, self.trusted)
        over = await allow(state.limiter, self.pepper, ip, scope["path"])
        if over is None:
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1013})
            return
        resp = JSONResponse(
            {
                "error": "rate_limited",
                "say": {
                    "ta": "மிக அதிகமான கோரிக்கைகள். சிறிது நேரம் கழித்து முயற்சிக்கவும்.",
                    "en": "Too many requests. Please try again in a minute.",
                },
            },
            status_code=429,
            headers={"Retry-After": str(WINDOW_S)},
        )
        await resp(scope, receive, send)
