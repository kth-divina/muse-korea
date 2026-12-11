"""경로, 비공개 파일 쓰기, 이벤트 출력."""
from __future__ import annotations

import json
import os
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


class Emitter:
    """이벤트를 JSON 줄(에이전트용) 또는 한국어 안내문(사람용)으로 내보낸다."""

    def __init__(self, as_json: bool, sink=None, log: Path | None = None):
        self.as_json = as_json
        self.sink = sink or sys.stdout
        self.log = log
        self.events: list[dict] = []

    def __call__(self, event: str, **fields) -> dict:
        record = {"event": event, **{k: v for k, v in fields.items() if v not in (None, "", [])}}
        self.events.append(record)
        line = json.dumps(record, ensure_ascii=False)
        if self.log is not None:
            # 로그인 확인용 주소가 들어가므로 본인만 읽게 만든다.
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
    name = r.get("label") or r.get("service") or ""
    kind = r["event"]
    if kind == "qr":
        lines = [f"\n[{name}] QR 코드가 준비됐습니다 ({r.get('n', 1)}번째). {r.get('app', '')}".rstrip()]
        if r.get("ascii"):
            lines.append(r["ascii"])
        lines.append(f"  QR 이미지: {r.get('qr_png')}")
        if r.get("qr_link"):
            lines.append(f"  이 휴대폰에서 보고 있다면 QR을 찍는 대신 이 주소를 여세요: {r['qr_link']}")
        if r.get("numbers"):
            lines.append(f"  화면에 표시된 숫자: {', '.join(r['numbers'])} (앱에서 같은 숫자를 선택)")
        if r.get("remaining"):
            lines.append(f"  남은 시간: {r['remaining']}")
        return "\n".join(lines)
    if kind == "screen":
        extra = f" 숫자: {', '.join(r['numbers'])}" if r.get("numbers") else ""
        note = f"\n  {r['message']}" if r.get("message") else ""
        return f"[{name}] 화면이 바뀌었습니다.{extra}\n  화면 캡처: {r.get('screen_png')}\n  {r.get('text', '')[:200]}{note}"
    if kind == "logged_in":
        mark = "" if r.get("verified", True) else " (검증은 못 했습니다. `muse-kr status`로 확인하세요)"
        return f"[{name}] 로그인 완료{mark}"
    if kind == "already_logged_in":
        return f"[{name}] 이미 로그인되어 있습니다."
    if kind == "timeout":
        return f"[{name}] 시간 안에 로그인이 완료되지 않았습니다. 다시 실행해 주세요."
    if kind == "error":
        shot = f"\n  화면 캡처: {r['screen_png']}" if r.get("screen_png") else ""
        return f"[{name}] 오류: {r.get('message')}{shot}"
    if kind == "info":
        return f"[{name}] {r.get('message')}" if name else str(r.get("message"))
    return ""
