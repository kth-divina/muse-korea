"""세션 유지를 crontab에 등록·해제한다."""
from __future__ import annotations

import io
import os
import re
import shlex
import shutil
import subprocess
import sys

from .core import home

TAG = "# muse-korea-keepalive"
_SCHEDULE = re.compile(r"^\*/[0-9]+\s+\*\s+\*\s+\*\s+\*\s+(.+)$")


class CronError(RuntimeError):
    pass


def binary() -> tuple[str, ...]:
    command = shutil.which("muse-kr")
    return (os.path.abspath(command),) if command else (sys.executable, "-m", "muse_korea")


def line(minutes: int, command: str | None = None) -> str:
    minutes = max(5, min(59, int(minutes)))
    args = (command,) if command else binary()
    profile = home().resolve()
    log = str(profile / "keepalive.log")
    # Cron interprets percent signs even inside shell quotes; refuse ambiguous paths.
    if any(c in value for value in (*args, log) for c in "%\r\n\0"):
        raise CronError("자동 실행 경로에 예약 형식과 충돌하는 문자가 있습니다. 기존 예약은 변경하지 않았습니다.")
    env = f"MUSE_KR_HOME={shlex.quote(str(profile))} " if os.environ.get("MUSE_KR_HOME") else ""
    return f"*/{minutes} * * * * {env}{shlex.join(args)} keepalive >> {shlex.quote(log)} 2>&1 {TAG}"


def _managed(line: str, profile: str) -> bool:
    """Only a generated Muse command for this profile, not arbitrary notes using TAG."""
    command = line.strip(" \t\r\n")
    if not command.endswith(" " + TAG):
        return False
    match = _SCHEDULE.fullmatch(command.removesuffix(" " + TAG))
    if not match:
        return False
    try:
        words = shlex.split(match[1])
    except ValueError:
        return False
    if words and words[0].startswith("MUSE_KR_HOME="):
        if words.pop(0).partition("=")[2] != profile:
            return False
    if len(words) not in (5, 7):
        return False
    if words[-4:] != ["keepalive", ">>", os.path.join(profile, "keepalive.log"), "2>&1"]:
        return False
    executable = os.path.basename(words[0])
    return (len(words) == 5 and executable == "muse-kr") or (
        len(words) == 7 and executable.startswith("python") and words[1:3] == ["-m", "muse_korea"]
    )


def merge(existing: str, entry: str | None) -> str:
    """기존 crontab에서 우리 줄만 바꾼다. 다른 줄은 그대로 둔다."""
    profile = str(home().resolve())
    lines = []
    for ln in io.StringIO(existing):
        if not _managed(ln, profile):
            lines.append(ln)
        elif entry is not None:
            lines.append(entry + ("\r\n" if ln.endswith("\r\n") else "\n"))
            entry = None
    kept = "".join(lines)
    if entry is None:
        return kept
    separator = "\n" if kept and not kept.endswith("\n") else ""
    return kept + separator + entry + "\n"


def _no_crontab(stderr: bytes) -> bool:
    try:
        import pwd

        user = os.fsencode(pwd.getpwuid(os.getuid()).pw_name)
    except (ImportError, AttributeError, OSError, KeyError):
        return False
    absent = b"no crontab for " + user
    return stderr.strip() in (absent, b"crontab: " + absent)


def _read(executable: str) -> bytes | None:
    """None means known absence, not an unsuccessful attempt to read the schedule."""
    try:
        result = subprocess.run([executable, "-l"], capture_output=True, timeout=10,
                                env={**os.environ, "LC_ALL": "C"})
        if result.returncode == 0 and not result.stderr.strip():
            return result.stdout
        if result.returncode == 1 and not result.stdout and _no_crontab(result.stderr):
            return None
    except (OSError, subprocess.TimeoutExpired):
        pass
    raise CronError("기존 예약 목록을 확인하지 못했습니다. 예약은 변경하지 않았습니다.")


def apply(entry: str | None) -> bool:
    executable = shutil.which("crontab")
    if not executable:
        raise CronError("crontab을 찾지 못했습니다. 예약은 변경하지 않았습니다.")
    before = _read(executable)
    existing = before or b""
    updated = merge(existing.decode("utf-8", "surrogateescape"), entry).encode("utf-8", "surrogateescape")
    if updated == existing:
        return False
    if _read(executable) != before:
        raise CronError("확인하는 동안 기존 예약 목록이 바뀌었습니다. 예약은 변경하지 않았습니다.")
    try:
        subprocess.run([executable, "-"], input=updated, capture_output=True, timeout=10, check=True)
    except (OSError, subprocess.SubprocessError):
        raise CronError("예약 목록 변경을 확인하지 못했습니다. 다시 시도하기 전에 기존 예약을 확인하세요.") from None
    return True


def installed() -> str:
    executable = shutil.which("crontab")
    if not executable:
        return ""
    profile = str(home().resolve())
    existing = (_read(executable) or b"").decode("utf-8", "surrogateescape")
    return next((ln.rstrip("\r\n") for ln in io.StringIO(existing) if _managed(ln, profile)), "")
