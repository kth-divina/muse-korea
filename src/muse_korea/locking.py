"""Cross-process ownership of private, profile-scoped operations."""
from __future__ import annotations

import errno
import os
import re
import stat
import time
from contextlib import contextmanager

from .core import home


class LockUnavailable(RuntimeError):
    """The requested profile lock was busy or could not be safely opened."""


def _try_lock(fd: int) -> bool:
    try:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        elif os.name == "posix":
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            raise LockUnavailable("프로필 잠금을 지원하지 않습니다.")
    except OSError as exc:
        if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
            return False
        raise LockUnavailable("프로필 잠금을 얻지 못했습니다.") from None
    return True


@contextmanager
def profile_lock(name: str, *, timeout: float = 5.0):
    """Hold an exclusive OS lock until the block exits, even after process failure."""
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", name):
        raise ValueError("Invalid profile lock name")
    fd = None
    try:
        root = home().resolve()
        directory = root.stat()
        if os.name == "posix" and (directory.st_uid != os.geteuid() or directory.st_mode & 0o077):
            raise LockUnavailable("프로필 디렉터리가 비공개가 아닙니다.")
        path = root / f".{name}.lock"
        if path.is_symlink():
            raise LockUnavailable("프로필 잠금 파일을 안전하게 열지 못했습니다.")
        fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or (
            os.name == "posix" and (info.st_uid != os.geteuid() or info.st_mode & 0o077)
        ):
            raise LockUnavailable("프로필 잠금 파일이 비공개가 아닙니다.")
    except (OSError, LockUnavailable) as exc:
        if fd is not None:
            os.close(fd)
        raise LockUnavailable("프로필 잠금 파일을 안전하게 열지 못했습니다.") from exc
    try:
        deadline = time.monotonic() + max(0, timeout)
        while not _try_lock(fd):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise LockUnavailable("다른 작업에서 이 프로필을 사용 중입니다.")
            time.sleep(min(0.05, remaining))
        yield
    finally:
        os.close(fd)
