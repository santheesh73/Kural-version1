"""A network-blocking harness for local-mode checks: inside ``blocked_network()`` this
Python process can connect only to loopback (and Unix sockets) and resolve only local
names. Every other attempt is refused *and recorded*, so a suite can assert that none
happened, rather than relying on a timeout.

It covers this process (API code, adapters, the executor's Python side). The browser
is a separate process; its traffic goes only to the eval site through host rules.
"""

from __future__ import annotations

import contextlib
import ipaddress
import socket
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from kural.core.profile import is_local_host


@dataclass
class Attempts:
    connects: list[str] = field(default_factory=list)
    lookups: list[str] = field(default_factory=list)


def _loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return host == "localhost"


@contextlib.contextmanager
def blocked_network() -> Iterator[Attempts]:
    seen = Attempts()
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex
    real_getaddrinfo = socket.getaddrinfo

    def _allowed(sock: socket.socket, address: Any) -> bool:
        if sock.family == getattr(socket, "AF_UNIX", None):
            return True
        host = str(address[0]) if isinstance(address, tuple) else str(address)
        return _loopback(host)

    def connect(sock: socket.socket, address: Any) -> None:
        if not _allowed(sock, address):
            seen.connects.append(str(address[0] if isinstance(address, tuple) else address))
            raise ConnectionRefusedError("network blocked by the local-mode harness")
        real_connect(sock, address)

    def connect_ex(sock: socket.socket, address: Any) -> int:
        if not _allowed(sock, address):
            seen.connects.append(str(address[0] if isinstance(address, tuple) else address))
            return 111  # ECONNREFUSED
        return real_connect_ex(sock, address)

    def getaddrinfo(host: Any, *a: Any, **kw: Any) -> Any:
        name = host.decode() if isinstance(host, bytes) else str(host or "")
        if name and not is_local_host(name):
            seen.lookups.append(name)
            raise socket.gaierror(socket.EAI_NONAME, "name lookup blocked by the harness")
        return real_getaddrinfo(host, *a, **kw)

    socket.socket.connect = connect  # type: ignore[method-assign,assignment]
    socket.socket.connect_ex = connect_ex  # type: ignore[method-assign,assignment]
    socket.getaddrinfo = getaddrinfo
    try:
        yield seen
    finally:
        socket.socket.connect = real_connect  # type: ignore[method-assign]
        socket.socket.connect_ex = real_connect_ex  # type: ignore[method-assign]
        socket.getaddrinfo = real_getaddrinfo
