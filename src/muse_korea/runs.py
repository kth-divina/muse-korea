"""Separate the state and result journal of each detached login run."""

from __future__ import annotations

import json
import os
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from . import browser
from .core import LOGIN_EVENTS, home, read_json, valid_run_id, valid_event_service, write_json, write_private


class RunError(RuntimeError):
    pass


@dataclass(frozen=True)
class Run:
    service: str
    id: str
    path: Path

    @property
    def events(self) -> Path:
        return self.path / "events.jsonl"

    @property
    def cursor(self) -> Path:
        return self.path / "cursor.json"


def _private_dir(path: Path, *, create: bool = False) -> None:
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise RunError("로그인 작업 경로를 확인할 수 없습니다.")
    if os.name == "posix" and (info.st_uid != os.geteuid() or info.st_mode & 0o077):
        raise RunError("로그인 작업 폴더의 비공개 권한을 확인할 수 없습니다.")


def _service_dir(service: str, *, create: bool = False) -> Path:
    if not valid_event_service(service):
        raise RunError("로그인 작업의 서비스 이름이 잘못됐습니다.")
    root = home() / "run-v3"
    _private_dir(root, create=create)
    path = root / service
    _private_dir(path, create=create)
    return path


def create(service: str) -> Run:
    run_id = uuid4().hex
    path = _service_dir(service, create=True) / run_id
    path.mkdir(mode=0o700)  # Never truncate an existing run, even on a UUID collision.
    run = Run(service, run_id, path)
    write_private(run.events, "")
    return run


def load(service: str, run_id: str | None = None) -> Run | None:
    try:
        parent = _service_dir(service)
        if run_id is None:
            latest = read_json(parent / "latest.json", {})
            run_id = latest.get("id") if isinstance(latest, dict) else None
        if not valid_run_id(run_id):
            return None
        path = parent / run_id
        _private_dir(path)
        run = Run(service, run_id, path)
        return run if stat.S_ISREG(run.events.lstat().st_mode) else None
    except (OSError, RunError):
        return None


def publish(run: Run, pid: int) -> None:
    write_json(run.path / "worker.json", {"pid": pid, "identity": browser._process_identity(pid)})
    write_json(run.path.parent / "latest.json", {"id": run.id})


def claim(run: Run) -> bool:
    """Allow a worker to execute a run ID only once, even across processes."""
    try:
        fd = os.open(run.path / "started", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    os.close(fd)
    return True


def worker_alive(run: Run) -> bool:
    worker = read_json(run.path / "worker.json", {})
    pid = worker.get("pid") if isinstance(worker, dict) else None
    if type(pid) is not int or pid <= 0:
        return False
    if sys.platform.startswith("linux"):
        identity = worker.get("identity")
        return bool(identity and browser._process_identity(pid) == identity)
    if os.name != "posix":
        return True  # No signal-based process probing on Windows; wait remains bounded.
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def read_events(run: Run) -> list[dict]:
    try:
        lines = run.events.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return []
    out = []
    for line in lines:
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if (isinstance(data, dict) and data.get("run_id") == run.id and data.get("service") == run.service
                and isinstance(data.get("event"), str) and data["event"] in LOGIN_EVENTS):
            out.append(data)
    return out
