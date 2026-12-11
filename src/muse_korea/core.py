"""경로, 비공개 파일 쓰기, 이벤트 출력."""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path


def home() -> Path:
    """설정·프로필·세션이 저장되는 폴더 (기본 ~/.config/muse-korea, 권한 700)."""
    root = Path(os.environ.get("MUSE_KR_HOME") or Path.home() / ".config" / "muse-korea")
    root.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(root, 0o700)
    except OSError:
        pass
    return root


def subdir(name: str) -> Path:
    path = home() / name
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def write_private(path: Path, data: bytes | str) -> None:
    """권한 600으로 원자적 저장. 쿠키 등 민감한 파일에 쓴다."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, value) -> None:
    write_private(path, json.dumps(value, ensure_ascii=False, indent=2))


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


LOGIN_SUCCESS_EVENTS = frozenset({"logged_in", "already_logged_in"})
LOGIN_EVENTS = LOGIN_SUCCESS_EVENTS | {"qr", "screen", "timeout", "error", "pending", "info", "unverified"}
LOGIN_MESSAGES = {
    "blocked": "서비스가 이 컴퓨터의 접속을 거부했습니다. 우회하거나 다시 시도하지 마세요.",
    "network_changed": "서비스가 접속 네트워크가 바뀐 것을 감지했습니다.",
    "challenge": "추가 확인이나 보안 문자가 표시되어 자동 작업을 중단했습니다. 공식 로그인 화면에서 직접 확인하세요.",
    "unexpected_origin": "허용된 공식 로그인 주소가 아니어서 중단했습니다.",
    "unsafe_qr": "QR의 목적지를 확인하지 못했습니다. 이 QR을 스캔하지 말고 공식 로그인 화면에서 직접 진행하세요.",
    "manual_login": "자동 확인 규칙이 없는 사이트입니다. 서비스의 공식 로그인 화면에서 직접 진행하세요.",
    "browser_note": "브라우저 환경 안내가 있습니다. 필요한 경우 doctor에서 확인하세요.",
    "browser_unsandboxed": "브라우저 격리가 꺼져 있습니다. 민감한 계정에는 사용하지 마세요.",
    "vault_unavailable": "키링을 사용할 수 없어 세션 백업을 복원하지 않습니다.",
    "restore_incomplete": "백업 쿠키 일부 또는 전체를 복원하지 못했습니다. 완료로 기록하지 않았습니다.",
    "state_changed": "확인하는 동안 로그인 상태가 바뀌어 이전 결과를 저장하지 않았습니다.",
    "state_unavailable": "로그인 상태를 안전하게 확인하거나 기록할 수 없었습니다.",
    "headless": "QR 로그인에는 직접 볼 수 있는 브라우저 창이 필요합니다.",
    "invalid_service": "서비스 이름에는 영문, 숫자, 하이픈, 밑줄만 사용할 수 있습니다.",
    "run_not_found": "이 서비스의 로그인 작업을 찾지 못했습니다.",
    "run_started": "이미 시작한 로그인 작업입니다. 새로 시작하지 않고 wait로 상태를 확인하세요.",
    "run_error": "로그인 작업을 준비하거나 기록하지 못했습니다.",
    "login_busy": "이 프로필에서 다른 로그인 작업을 진행 중이거나 실행 잠금을 확인하지 못했습니다.",
    "window_closed": "로그인 창이 닫혔습니다.",
    "browser_error": "브라우저를 시작하거나 연결하지 못했습니다. doctor에서 확인하세요.",
    "login_error": "로그인 작업을 마치지 못했습니다. 브라우저에서 확인하세요.",
    "not_running": "로그인 작업이 실행 중이 아닙니다.",
    "unverified": "로그인 성공을 검증하지 못했습니다. 세션 백업을 만들지 않았습니다.",
}


def valid_event_service(value) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value) is not None


def valid_run_id(value) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{32}", value) is not None


def _login_status(event: str, fields: dict) -> dict:
    """Serialize only status: never admit arbitrary text, HTML, URLs or image data."""
    if event in LOGIN_SUCCESS_EVENTS and fields.get("verified") is not True:
        event, fields = "unverified", {**fields, "reason": "unverified"}
    record = {"event": event if event in LOGIN_EVENTS else "error"}
    service = fields.get("service")
    if valid_event_service(service):
        record["service"] = service
    if valid_run_id(fields.get("run_id")):
        record["run_id"] = fields["run_id"]
    if record["event"] in ("qr", "screen"):
        record["browser_only"] = True
    if record["event"] == "qr" and type(fields.get("n")) is int and fields["n"] > 0:
        record["n"] = fields["n"]
    if record["event"] in LOGIN_SUCCESS_EVENTS:
        record["verified"] = True
    reason = fields.get("reason")
    if isinstance(reason, str) and reason in LOGIN_MESSAGES:
        record.update(reason=reason, message=LOGIN_MESSAGES[reason])
    if record["event"] == "error" and "message" not in record:
        record.update(reason="login_error", message=LOGIN_MESSAGES["login_error"])
    http = fields.get("http_status")
    if record["event"] == "error" and type(http) is int and 100 <= http <= 599:
        record["http_status"] = http
    return record


class Emitter:
    """Print and optionally store login state, not data from the login page."""

    def __init__(self, as_json: bool, sink=None, log: Path | None = None, *, run_id: str | None = None):
        self.as_json = as_json
        self.sink = sink or sys.stdout
        self.log = log
        self.run_id = run_id
        self.events: list[dict] = []

    def __call__(self, event: str, **fields) -> dict:
        if self.run_id is not None:
            fields["run_id"] = self.run_id
        record = _login_status(event, fields)
        self.events.append(record)
        line = json.dumps(record, ensure_ascii=False)
        if self.log is not None:
            fd = os.open(self.log, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        if self.as_json:
            print(line, file=self.sink, flush=True)
        else:
            text = _human(record)
            if text:
                print(text, file=self.sink, flush=True)
        return record


def _human(r: dict) -> str:
    prefix = f"[{r['service']}] " if "service" in r else ""
    if "run_id" in r:
        prefix += f"[작업 {r['run_id']}] "
    kind = r["event"]
    if kind == "qr":
        return prefix + "QR 코드가 준비됐습니다. 열린 브라우저의 로그인 화면에서 직접 확인하세요."
    if kind == "screen":
        text = prefix + "로그인 화면이 바뀌었습니다. 브라우저에서 직접 확인하세요."
        return text + (" " + r["message"] if r.get("message") else "")
    if kind == "logged_in":
        return prefix + "로그인 완료"
    if kind == "already_logged_in":
        return prefix + "이미 로그인되어 있습니다."
    if kind == "timeout":
        return prefix + "시간 안에 로그인이 완료되지 않았습니다."
    if kind == "pending":
        return prefix + "아직 변화가 없습니다."
    if kind in ("error", "info", "unverified"):
        return prefix + r["message"] if r.get("message") else ""
    return ""
