"""AUDIT Phase 1/2 - parsing child isolation and audit-chain strength. No DB, no network."""
from __future__ import annotations

import asyncio
import os
import sys
import textwrap
from datetime import UTC, datetime

import pytest

from kural.audit.chain import GENESIS, MemoryAudit, build_event, verify_chain
from kural.core.errors import AuditChainError
from kural.core.clock import FixedClock


def test_A07b_document_child_cannot_read_parents_environment():
    """FINDING A-07b: kural/documents/extract.py scrubs the child's own env, but the child runs as the SAME uid as the
    API process, so it can read /proc/<ppid>/environ, which holds GUARD_SIGNING_KEYS/JWT_SECRET. The 'no keys' claim in
    _child.py only holds against a child that does not read its parent. Reproduced with the repo's own _limits().
    (Also reproduced manually as uid 65534 with a non-root parent: environ_readable=True, socket=ok.)"""
    from kural.documents.extract import _limits

    parent_code = textwrap.dedent(
        r"""
        import asyncio, subprocess, sys
        from kural.documents.extract import _limits
        child = "import os\ntry:\n d=open('/proc/%d/environ'%os.getppid(),'rb').read();print(b'CANARY_GUARD_KEY' in d)\nexcept PermissionError:\n print('denied')"
        p = subprocess.run([sys.executable, "-I", "-c", child], preexec_fn=_limits,
                           env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True)
        print(p.stdout.strip() or p.stderr.strip())
        """
    )
    import subprocess

    env = {**os.environ, "GUARD_SIGNING_KEYS": "1:CANARY_GUARD_KEY"}
    out = subprocess.run([sys.executable, "-c", parent_code], env=env, capture_output=True, text=True, cwd=os.getcwd())
    # K-02: the kernel now REFUSES the read ("denied", Landlock); "False" (readable but no secret in it)
    # would also be fine. "True" (the canary was readable) is the finding.
    assert out.stdout.strip() in ("False", "denied"), f"child could read parent's environ: {out.stdout.strip()} {out.stderr[-200:]}"


def test_A07c_document_child_can_open_network_sockets():
    """FINDING A-07c: the limits are RLIMIT_CPU/AS/FSIZE/NOFILE only; there is no network namespace/seccomp, so a
    compromised parser can connect to Redis/Postgres on the backend network (neither requires a password)."""
    import subprocess

    code = textwrap.dedent(
        """
        import socket, sys
        from kural.documents.extract import _limits
        import subprocess
        child = "import socket;s=socket.socket();s.settimeout(2);s.bind(('127.0.0.1',0));s.listen(1);c=socket.create_connection(s.getsockname(),2);print('CONNECTED')"
        p = subprocess.run([sys.executable,'-I','-c',child], preexec_fn=_limits, env={'PATH':'/usr/bin:/bin'}, capture_output=True, text=True)
        print(p.stdout.strip() or p.stderr.strip()[-120:])
        """
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=os.getcwd())
    assert out.stdout.strip() != "CONNECTED", "document child can create sockets (no network isolation)"


# ---------------------------------------------------------------- audit chain


async def _mk(n=5):
    a = MemoryAudit(b"pepper-pepper-pepper-1", FixedClock(datetime(2026, 1, 1, tzinfo=UTC)))
    for i in range(n):
        await a.append("user", f"evt.{i}", {"i": i}, run_id="r1")
    return a


async def test_chain_detects_naive_tampering():
    a = await _mk()
    assert verify_chain(a.events, a.key) == 5  # K-07: the chain is keyed, so verify takes the key
    ev = a.events[2]
    forged = ev.model_copy(update={"event_type": "token.minted"})
    with pytest.raises(Exception):
        verify_chain([*a.events[:2], forged, *a.events[3:]], a.key)
    with pytest.raises(Exception):
        verify_chain([*a.events[:2], *a.events[3:]], a.key)  # deletion in the middle
    with pytest.raises(Exception):
        verify_chain([a.events[1], a.events[0], *a.events[2:]], a.key)  # reorder


async def test_A14_tail_truncation_and_full_rehash_are_undetectable():
    """FINDING A-14 (Medium): the chain is unkeyed SHA-256 with no external anchor. (1) Dropping the newest N events
    verifies clean. (2) Anyone with DB write access (the worker and API both hold the `kural` owner role) can rewrite
    history and recompute every hash, and verify_chain() accepts it. The docs call this 'tamper-evident'; it is only
    evident against partial edits by someone who cannot recompute SHA-256. Fix: HMAC/sign each head with a key the DB
    role never sees, and publish periodic head hashes off-box."""
    a = await _mk(6)
    # K-07: a bare chain still cannot show that the newest rows were cut off (what remains is a
    # valid prefix); that is what the published head is for, and with it the cut is caught.
    from kural.audit.chain import Anchor

    assert verify_chain(a.events[:3], a.key) == 3
    with pytest.raises(AuditChainError):
        verify_chain(a.events[:3], a.key, anchors=[Anchor(seq=6, hash=a.events[5].hash)])
    # rewrite history: change event 3's type and recompute the rest of the chain, WITHOUT the key
    # (what someone with only database access can do: `build_event` with no key is plain SHA-256).
    rebuilt, prev = [], GENESIS
    for i, ev in enumerate(a.events, start=1):
        et = "token.minted" if i == 3 else ev.event_type
        new = build_event(seq=i, ts=datetime.fromisoformat(ev.ts) if isinstance(ev.ts, str) else ev.ts, actor=ev.actor, event_type=et, run_id=ev.run_id,
                          p_hash=ev.payload_hash, prev_hash=prev)
        rebuilt.append(new)
        prev = new.hash
    # Stricter than before: it must be the chain's own error, not just any exception (a changed
    # signature would otherwise pass this test for the wrong reason).
    with pytest.raises(AuditChainError):
        verify_chain(rebuilt, a.key)


def test_audit_detail_column_is_inside_the_hash():
    """FINDING A-15 (Low), fixed with K-07: DbAudit stores a redacted `detail` JSON next to payload_hash. It used to
    sit outside the hash, so editing what 'what did you do?' shows was undetectable. Now the digest of the stored
    detail is part of every keyed event, recomputed from the row when the log is verified (the behavioural test is
    tests/integration/test_audit_tamper.py)."""
    import inspect

    from kural.audit import chain, store

    assert "detail_digest" in inspect.getsource(chain.build_event)
    assert "detail_digest(r.detail)" in inspect.getsource(store.DbAudit.all_events)
