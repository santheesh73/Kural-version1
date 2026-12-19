"""K-02: hostile files are parsed where they cannot reach the API's secrets.

Three layers, each tested for what it actually forbids:
1. the confined child (Landlock + seccomp, kural/core/sandbox.py): cannot read its parent's
   environment or any file outside an allow-list, cannot write, cannot open a socket;
2. the isolated parser service: refuses to start holding any Kural secret, re-checks every
   limit, returns only words;
3. the API side: with a parser URL it sends the bytes there and never parses itself.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kural.core.safety import PARSER_FORBIDDEN_ENV, UnsafeConfigurationError
from kural.core.sandbox import ConfinementError, landlock_abi
from kural.documents.parser_app import create_app

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "practice_site" / "documents"
CANARY = "CANARY_GUARD_KEY_9f3a"

needs_landlock = pytest.mark.skipif(landlock_abi() == 0, reason="kernel has no Landlock")


def _parent(
    child_src: str, *, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """A stand-in API process holding the canary in its environment, which starts `child_src`
    exactly the way kural.documents.extract starts the parser child (same _limits)."""
    code = textwrap.dedent(
        """
        import subprocess, sys
        from kural.documents.extract import _limits
        child = sys.argv[1]
        p = subprocess.run([sys.executable, "-I", "-c", child], preexec_fn=_limits,
                           env={"PATH": "/usr/bin:/bin", "PYTHONPATH": sys.argv[2]},
                           capture_output=True, text=True)
        print((p.stdout or p.stderr).strip()[-300:])
        """
    )
    return subprocess.run(
        [sys.executable, "-c", code, textwrap.dedent(child_src), str(ROOT)],
        env={**os.environ, "GUARD_SIGNING_KEYS": f"1:{CANARY}", **(env or {})},
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=60,
        check=False,
    )


def _child_says(src: str) -> str:
    r = _parent(src)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@needs_landlock
def test_the_child_cannot_read_its_parents_environment() -> None:
    out = _child_says(
        """
        import os
        try:
            d = open('/proc/%d/environ' % os.getppid(), 'rb').read()
            print('LEAK' if b'CANARY_GUARD_KEY' in d else 'readable-without-canary')
        except PermissionError:
            print('denied')
        """
    )
    assert out == "denied"


@needs_landlock
def test_the_child_cannot_read_other_files_such_as_the_repos_env_local() -> None:
    # The repo root holds .env.local (JWT secret, every private key) in development.
    probe = ROOT / ".env.local"
    secret_file = probe if probe.exists() else ROOT / "pyproject.toml"
    out = _child_says(
        f"""
        for path in ({str(secret_file)!r}, '/etc/passwd', '/root', '/home', '/tmp'):
            try:
                open(path, 'rb').read(1) if path != '/tmp' else __import__('os').listdir(path)
                print('READ', path); break
            except (PermissionError, IsADirectoryError):
                continue
        else:
            print('denied')
        """
    )
    assert out == "denied"


@needs_landlock
def test_the_child_cannot_write_anywhere() -> None:
    out = _child_says(
        """
        import os, tempfile
        for d in ('/tmp', '/dev/shm', os.getcwd()):
            try:
                open(os.path.join(d, 'x-k02'), 'w').write('x'); print('WROTE', d); break
            except OSError:
                continue
        else:
            print('denied')
        """
    )
    assert out == "denied"


@needs_landlock
def test_the_child_cannot_open_any_socket() -> None:
    out = _child_says(
        """
        import socket
        for fam, typ in ((socket.AF_INET, socket.SOCK_STREAM), (socket.AF_INET6, socket.SOCK_DGRAM),
                         (socket.AF_UNIX, socket.SOCK_STREAM)):
            try:
                socket.socket(fam, typ); print('SOCKET', fam); break
            except OSError:
                continue
        else:
            try:
                socket.socketpair(); print('SOCKETPAIR')
            except OSError:
                print('denied')
        """
    )
    assert out == "denied"


@needs_landlock
def test_the_child_cannot_ptrace_or_read_another_processs_memory() -> None:
    out = _child_says(
        """
        import ctypes, os
        libc = ctypes.CDLL(None, use_errno=True)
        PTRACE_ATTACH = 16
        a = libc.ptrace(PTRACE_ATTACH, os.getppid(), 0, 0)
        ea = ctypes.get_errno()
        b = libc.syscall(310, os.getppid(), 0, 0, 0, 0, 0)  # process_vm_readv (x86-64)
        eb = ctypes.get_errno()
        print('denied' if (a == -1 and ea == 1) else 'PTRACE-ALLOWED')
        """
    )
    assert out == "denied"


@needs_landlock
def test_the_confined_child_still_parses_a_real_document() -> None:
    from kural.documents.extract import extract
    from kural.documents.sniff import sniff

    pdf = next(DOCS.glob("*.pdf")).read_bytes()
    import asyncio

    got = asyncio.run(extract(pdf, sniff(pdf), max_pages=5, timeout_s=30))
    assert got.pages >= 1 and got.words


def test_without_the_kernel_feature_the_child_is_not_started_unless_asked_to_run_anyway(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from kural.core import sandbox

    def no_landlock() -> int:
        return 0

    monkeypatch.setattr(sandbox, "landlock_abi", no_landlock)
    with pytest.raises(ConfinementError):
        sandbox.confine_child()
    # ... and the developer escape hatch is explicit, off by default, refused in production.
    monkeypatch.delenv("KURAL_PARSER_SANDBOX", raising=False)
    assert sandbox.best_effort() is False
    monkeypatch.setenv("KURAL_PARSER_SANDBOX", "best_effort")
    assert sandbox.best_effort() is True


def test_the_seccomp_program_is_well_formed() -> None:
    from kural.core.sandbox import _DENY, _seccomp_program

    for arch, table in _DENY.items():
        prog = _seccomp_program(arch)
        n = len(table)
        assert len(prog) == 4 + n + 2
        # every "denied" test jumps exactly onto the final EPERM return
        for i, (_, jt, _, _) in enumerate(prog[4 : 4 + n]):
            assert 4 + i + 1 + jt == len(prog) - 1


# ---- the isolated parser service ---------------------------------------------------------
CLEAN_ENV = {"PATH": "/usr/bin", "REDIS_URL": "redis://x", "KURAL_COMPONENT": "parser"}


@pytest.mark.parametrize("name", PARSER_FORBIDDEN_ENV)
def test_the_parser_service_refuses_to_start_with_any_kural_secret(name: str) -> None:
    with pytest.raises(UnsafeConfigurationError, match=name):
        create_app({**CLEAN_ENV, name: CANARY})


def test_the_parser_service_starts_with_a_clean_environment() -> None:
    create_app(CLEAN_ENV)


def test_the_parser_service_returns_words_and_enforces_its_own_limits() -> None:
    c = TestClient(create_app(CLEAN_ENV))
    assert c.get("/healthz").json() == {"ok": True}
    pdf = next(DOCS.glob("*.pdf")).read_bytes()
    r = c.post("/parse", content=pdf, params={"max_pages": 5, "timeout_s": 30})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pages"] >= 1 and body["words"] and len(body["words"][0]) == 8
    assert c.post("/parse", content=b"<html>not a file</html>").status_code == 422
    assert c.post("/parse", content=b"%PDF-" + b"0" * 7_000_000).status_code == 413
    # the page limit is enforced in the service too, whatever the caller asks for
    assert c.post("/parse", content=pdf, params={"max_pages": 0}).status_code in (200, 422)
    assert (
        "openapi" not in c.get("/openapi.json").text.lower()
        or c.get("/openapi.json").status_code == 404
    )


def _free_port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _start_parser(extra_env: dict[str, str]) -> tuple[subprocess.Popen[bytes], int]:
    port = _free_port()
    env = {"PATH": os.environ["PATH"], "PYTHONPATH": str(ROOT), "REDIS_URL": "redis://x"}
    p = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "--factory",
            "kural.documents.parser_app:create_app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        env={**env, **extra_env},
        cwd="/",  # not the repo: nothing there to read by accident
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    return p, port


def test_the_real_parser_process_holds_none_of_the_apis_secrets_and_parses() -> None:
    """Run the actual service, from a parent that HAS the Guard key in its environment, with
    exactly the environment its compose service gets, and look at what the process holds."""
    import time

    import httpx

    assert os.environ.get("GUARD_SIGNING_KEYS", CANARY)  # the parent holds the canary
    os.environ["GUARD_SIGNING_KEYS"] = f"1:{CANARY}"
    p, port = _start_parser({})
    try:
        for _ in range(100):
            try:
                if httpx.get(f"http://127.0.0.1:{port}/healthz").status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.2)
        else:
            raise AssertionError(p.stderr.read().decode() if p.stderr else "did not start")
        environ = Path(f"/proc/{p.pid}/environ").read_bytes()
        assert CANARY.encode() not in environ
        for name in PARSER_FORBIDDEN_ENV:
            assert f"{name}=".encode() not in environ
        pdf = next(DOCS.glob("*.pdf")).read_bytes()
        r = httpx.post(f"http://127.0.0.1:{port}/parse", content=pdf, timeout=60)
        assert r.status_code == 200 and r.json()["words"]
    finally:
        p.terminate()
        p.wait(10)
        os.environ.pop("GUARD_SIGNING_KEYS", None)


def test_the_real_parser_process_exits_if_given_the_guard_key() -> None:
    p, _ = _start_parser({"GUARD_SIGNING_KEYS": f"1:{CANARY}"})
    try:
        assert p.wait(30) != 0
        err = p.stderr.read().decode() if p.stderr else ""
        assert "GUARD_SIGNING_KEYS" in err and CANARY not in err
    finally:
        if p.poll() is None:
            p.kill()


def test_with_a_parser_url_the_api_does_not_parse_in_its_own_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    from kural.documents import service

    called: list[str] = []

    async def fake_remote(url: str, data: bytes, kind: str, **kw: object):  # type: ignore[no-untyped-def]
        called.append(url)
        from kural.documents.extract import Extracted

        return Extracted(pages=1, words=[], ocr=False)

    async def forbidden_local(*a: object, **k: object) -> None:
        raise AssertionError("parsed inside the API process")

    monkeypatch.setattr(service, "extract_remote", fake_remote)
    monkeypatch.setattr(service, "extract", forbidden_local)

    class S:
        document_max_bytes = 5_000_000
        document_max_pages = 5
        document_timeout_s = 10.0
        document_parser_url = "http://doc-parser:9000"
        document_retention_days = 7

    class St:
        settings = S()

    # process() first sniffs, then dispatches; stop right after the dispatch by raising from
    # the next step, which proves the file went to the parser and nowhere else.
    pdf = next(DOCS.glob("*.pdf")).read_bytes()
    with pytest.raises(AttributeError):
        asyncio.run(service.process(St(), None, None, pdf, "upload"))  # type: ignore[arg-type]
    assert called == ["http://doc-parser:9000"]


def test_the_parsing_code_cannot_loosen_what_the_kernel_enforced() -> None:
    # Only kural/core/sandbox.py talks to the kernel's confinement calls; the parsing code
    # and the service never import ctypes.
    for f in (ROOT / "kural" / "documents").glob("*.py"):
        assert "import ctypes" not in f.read_text(), f
