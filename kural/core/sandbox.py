"""Confine a child process that parses hostile files (audit K-02).

Resource limits alone leave a same-uid child able to read its parent's memory-mapped
environment (`/proc/<ppid>/environ` holds the parent's secrets), to open sockets to Redis
or Postgres, and to ptrace. This adds two kernel mechanisms that need NO privilege and
cannot be undone by the confined process, even if it is root:

* **Landlock** (Linux 5.13+): the child may read and execute only an allow-list of
  directories (the interpreter, its libraries, the Kural package, Tesseract's data) and
  its own `/proc/<pid>`. Everything else, including the parent's `/proc/<ppid>`, the
  repo's `.env.local` and every write, is refused. On Landlock v4+ all TCP bind/connect is
  refused too.
* **seccomp**: socket creation and every other socket call, `ptrace`, cross-process memory
  access, `io_uring` (which can open sockets around seccomp) and `pidfd_getfd` return EPERM.

Fail closed: if either mechanism is missing the child is NOT started (`ConfinementError`
in the parent, via `preexec_fn`). `KURAL_PARSER_SANDBOX=best_effort` downgrades that to a
warning for a developer machine on an old kernel; production refuses that setting
(`kural/core/safety.py`).

Pure ctypes, no dependency. x86-64 and aarch64 only (other architectures fail closed).
"""

from __future__ import annotations

import ctypes
import errno
import os
import platform
import struct
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path


class ConfinementError(OSError):
    """The kernel cannot (or did not) confine the process: it must not run unconfined."""


# --- Landlock ----------------------------------------------------------------------------
_SYS_LANDLOCK = {"create": 444, "add_rule": 445, "restrict": 446}  # same on every arch
_LANDLOCK_CREATE_RULESET_VERSION = 1 << 0
_LANDLOCK_RULE_PATH_BENEATH = 1

_FS_EXECUTE = 1 << 0
_FS_WRITE_FILE = 1 << 1
_FS_READ_FILE = 1 << 2
_FS_READ_DIR = 1 << 3
# Bits 4..12 (remove/make-*), 13 (refer, ABI 2), 14 (truncate, ABI 3), 15 (ioctl dev, ABI 5)
# are "handled" so that they are denied everywhere; they are never granted.
_FS_ALL_V1 = (1 << 13) - 1
_FS_REFER = 1 << 13
_FS_TRUNCATE = 1 << 14
_FS_IOCTL_DEV = 1 << 15
_NET_BIND_TCP = 1 << 0
_NET_CONNECT_TCP = 1 << 1
_SCOPE_ABSTRACT_UNIX_SOCKET = 1 << 0
_SCOPE_SIGNAL = 1 << 1

_PR_SET_NO_NEW_PRIVS = 38
_PR_SET_SECCOMP = 22
_SECCOMP_MODE_FILTER = 2

_FILE_OK = _FS_EXECUTE | _FS_WRITE_FILE | _FS_READ_FILE | _FS_TRUNCATE | _FS_IOCTL_DEV


class _PathBeneath(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("allowed_access", ctypes.c_uint64), ("parent_fd", ctypes.c_int32)]


def _libc() -> ctypes.CDLL:
    return ctypes.CDLL(None, use_errno=True)


def landlock_abi() -> int:
    """The kernel's Landlock ABI version, 0 if unavailable (old kernel, LSM off, blocked)."""
    r = _libc().syscall(_SYS_LANDLOCK["create"], None, 0, _LANDLOCK_CREATE_RULESET_VERSION)
    return int(r) if r > 0 else 0


def _handled(abi: int) -> tuple[int, int, int]:
    fs = _FS_ALL_V1
    if abi >= 2:
        fs |= _FS_REFER
    if abi >= 3:
        fs |= _FS_TRUNCATE
    if abi >= 5:
        fs |= _FS_IOCTL_DEV
    net = (_NET_BIND_TCP | _NET_CONNECT_TCP) if abi >= 4 else 0
    scoped = (_SCOPE_ABSTRACT_UNIX_SOCKET | _SCOPE_SIGNAL) if abi >= 6 else 0
    return fs, net, scoped


def _landlock(read: Iterable[str], read_write: Iterable[str], list_only: Iterable[str]) -> None:
    libc = _libc()
    abi = landlock_abi()
    if abi < 1:
        raise ConfinementError(errno.ENOSYS, "Landlock is not available on this kernel")
    fs, net, scoped = _handled(abi)
    # struct landlock_ruleset_attr grew with the ABI: fs | + net (v4) | + scoped (v6).
    size = 8 if abi < 4 else (16 if abi < 6 else 24)
    attr = struct.pack("QQQ", fs, net, scoped)[:size]
    buf = ctypes.create_string_buffer(attr, size)
    fd = libc.syscall(_SYS_LANDLOCK["create"], buf, size, 0)
    if fd < 0:
        e = ctypes.get_errno()
        raise ConfinementError(e, f"landlock_create_ruleset: {os.strerror(e)}")
    try:
        for paths, access in (
            (read, _FS_READ_FILE | _FS_READ_DIR | _FS_EXECUTE),
            (read_write, _FS_READ_FILE | _FS_WRITE_FILE),
            # Names only: the import system lists the directory that holds `kural/`; the
            # files beside it (`.env.local`...) stay unreadable.
            (list_only, _FS_READ_DIR),
        ):
            for p in paths:
                _allow(libc, fd, p, access & fs)
        if libc.syscall(_SYS_LANDLOCK["restrict"], fd, 0) != 0:
            e = ctypes.get_errno()
            raise ConfinementError(e, f"landlock_restrict_self: {os.strerror(e)}")
    finally:
        os.close(fd)


def _allow(libc: ctypes.CDLL, ruleset_fd: int, path: str, access: int) -> None:
    try:
        pfd = os.open(path, os.O_PATH | os.O_CLOEXEC)
    except OSError:
        return  # a path that does not exist on this image grants nothing
    try:
        if not os.path.isdir(path):
            access &= _FILE_OK  # directory-only rights are invalid on a file
        rule = _PathBeneath(access, pfd)
        if (
            libc.syscall(
                _SYS_LANDLOCK["add_rule"],
                ruleset_fd,
                _LANDLOCK_RULE_PATH_BENEATH,
                ctypes.byref(rule),
                0,
            )
            != 0
        ):
            e = ctypes.get_errno()
            raise ConfinementError(e, f"landlock_add_rule({path}): {os.strerror(e)}")
    finally:
        os.close(pfd)


# --- seccomp -----------------------------------------------------------------------------
_AUDIT_ARCH = {"x86_64": 0xC000003E, "aarch64": 0xC00000B7}
# Denied by name -> number, per architecture (kernel syscall tables).
_DENY: dict[str, dict[str, int]] = {
    "x86_64": {
        "socket": 41,
        "connect": 42,
        "accept": 43,
        "sendto": 44,
        "recvfrom": 45,
        "sendmsg": 46,
        "recvmsg": 47,
        "bind": 49,
        "listen": 50,
        "socketpair": 53,
        "accept4": 288,
        "ptrace": 101,
        "process_vm_readv": 310,
        "process_vm_writev": 311,
        "kcmp": 312,
        "io_uring_setup": 425,
        "io_uring_enter": 426,
        "io_uring_register": 427,
        "pidfd_getfd": 438,
    },
    "aarch64": {
        "socket": 198,
        "socketpair": 199,
        "bind": 200,
        "listen": 201,
        "accept": 202,
        "connect": 203,
        "sendto": 206,
        "recvfrom": 207,
        "sendmsg": 211,
        "recvmsg": 212,
        "accept4": 242,
        "ptrace": 117,
        "process_vm_readv": 270,
        "process_vm_writev": 271,
        "kcmp": 272,
        "io_uring_setup": 425,
        "io_uring_enter": 426,
        "io_uring_register": 427,
        "pidfd_getfd": 438,
    },
}

_BPF_LD_W_ABS = 0x20
_BPF_JEQ_K = 0x15
_BPF_RET_K = 0x06
_RET_ALLOW = 0x7FFF0000
_RET_KILL_PROCESS = 0x80000000
_RET_EPERM = 0x00050000 | errno.EPERM


class _SockFilter(ctypes.Structure):
    _fields_ = [
        ("code", ctypes.c_uint16),
        ("jt", ctypes.c_uint8),
        ("jf", ctypes.c_uint8),
        ("k", ctypes.c_uint32),
    ]


class _SockFprog(ctypes.Structure):
    _fields_ = [("len", ctypes.c_uint16), ("filter", ctypes.POINTER(_SockFilter))]


def _seccomp_program(arch: str) -> list[tuple[int, int, int, int]]:
    """arch check, then: denied syscall -> EPERM, anything else -> allow."""
    nrs = sorted(_DENY[arch].values())
    prog: list[tuple[int, int, int, int]] = [
        (_BPF_LD_W_ABS, 0, 0, 4),  # seccomp_data.arch
        (_BPF_JEQ_K, 1, 0, _AUDIT_ARCH[arch]),
        (_BPF_RET_K, 0, 0, _RET_KILL_PROCESS),  # a different ABI (e.g. 32-bit) is not allowed
        (_BPF_LD_W_ABS, 0, 0, 0),  # seccomp_data.nr
    ]
    for i, nr in enumerate(nrs):
        # on match jump to the EPERM return at the end; otherwise fall to the next test
        prog.append((_BPF_JEQ_K, len(nrs) - i, 0, nr))
    prog.append((_BPF_RET_K, 0, 0, _RET_ALLOW))
    prog.append((_BPF_RET_K, 0, 0, _RET_EPERM))
    return prog


def _seccomp() -> None:
    arch = platform.machine()
    if arch not in _DENY:
        raise ConfinementError(errno.ENOSYS, f"no seccomp table for {arch}")
    prog = _seccomp_program(arch)
    arr = (_SockFilter * len(prog))(*[_SockFilter(*i) for i in prog])
    fprog = _SockFprog(len(prog), arr)
    libc = _libc()
    if libc.prctl(_PR_SET_SECCOMP, _SECCOMP_MODE_FILTER, ctypes.byref(fprog), 0, 0) != 0:
        e = ctypes.get_errno()
        raise ConfinementError(e, f"seccomp: {os.strerror(e)}")


# --- public API --------------------------------------------------------------------------
def default_read_paths() -> list[str]:
    """What an interpreter + Tesseract + the Kural package need to READ and run, and
    nothing else: never the repo root (`.env.local`), `/etc` as a whole or the parent's
    `/proc/<ppid>`."""
    import kural

    pkg = str(Path(kural.__file__).resolve().parent)
    paths = {
        sys.prefix,
        sys.base_prefix,
        sys.exec_prefix,
        pkg,
        "/usr",
        "/lib",
        "/lib64",
        "/bin",
        "/sbin",
        "/etc/ld.so.cache",
        "/etc/ld.so.conf",
        "/etc/ld.so.conf.d",
        "/etc/localtime",
        "/etc/fonts",
        "/usr/share",
        "/proc/cpuinfo",
        "/proc/meminfo",
        "/sys/devices/system/cpu",
        "/sys/fs/cgroup",
        f"/proc/{os.getpid()}",  # its own, after exec too: exec keeps the pid
        "/dev/urandom",
        "/dev/random",
        "/dev/zero",
    }
    return sorted(paths)


def confine_child(
    *, read: Sequence[str] | None = None, read_write: Sequence[str] = ("/dev/null",)
) -> None:
    """Apply Landlock + seccomp to THIS process (call between fork and exec). Irreversible
    for the process and everything it starts."""
    libc = _libc()
    if libc.prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        e = ctypes.get_errno()
        raise ConfinementError(e, f"no_new_privs: {os.strerror(e)}")
    import kural

    holder = str(Path(kural.__file__).resolve().parent.parent)
    _landlock(read if read is not None else default_read_paths(), read_write, [holder])
    _seccomp()


def best_effort() -> bool:
    """Developer escape hatch for kernels without Landlock; refused in production."""
    return os.environ.get("KURAL_PARSER_SANDBOX", "required") == "best_effort"
