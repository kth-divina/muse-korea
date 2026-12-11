"""전용 프로필의 Chrome을 백그라운드로 띄워 두고 CDP로 붙는다.

브라우저를 계속 켜 두기 때문에 세션 쿠키가 유지되고, 다른 도구도 같은 포트로 붙을 수 있다.
MUSE_KR_CDP_URL 을 주면 새로 띄우지 않고 이미 실행 중인 브라우저(예: VM의 브라우저)에 붙는다.
지문 위조·탐지 우회는 하지 않는다. 일반 Chrome을 그대로 쓴다.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from .core import home, read_json, subdir, write_json

DEFAULT_PORT = 9344
MAC = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
]
LINUX = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "brave-browser"]
WINDOWS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
]


class BrowserError(RuntimeError):
    pass


def info_path() -> Path:
    return home() / "browser.json"


def external_endpoint() -> str:
    return os.environ.get("MUSE_KR_CDP_URL", "").strip()


def find_browser() -> str | None:
    """시스템 Chrome 계열을 먼저 찾고, 없으면 Playwright가 내려받은 Chromium을 쓴다."""
    forced = os.environ.get("MUSE_KR_BROWSER")
    if forced:
        return forced if os.path.exists(forced) else shutil.which(forced)
    if sys.platform == "darwin":
        found = next((p for p in MAC if os.path.exists(p)), None)
    elif sys.platform.startswith("win"):
        found = next((p for p in WINDOWS if os.path.exists(p)), None)
    else:
        found = next((shutil.which(n) for n in LINUX if shutil.which(n)), None)
    return found or bundled_chromium()


def bundled_chromium() -> str | None:
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            path = pw.chromium.executable_path
        return path if path and os.path.exists(path) else None
    except Exception:
        return None


# VM에는 HTTP_PROXY 가 걸려 있는 일이 많다. 내 컴퓨터의 디버깅 포트까지 프록시로 보내면 연결이 안 된다.
_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def bypass_proxy_for_local() -> None:
    """Playwright 드라이버와 브라우저도 127.0.0.1 은 프록시를 거치지 않게 한다."""
    for key in ("NO_PROXY", "no_proxy"):
        hosts = [h.strip() for h in os.environ.get(key, "").split(",") if h.strip()]
        os.environ[key] = ",".join(hosts + [h for h in ("127.0.0.1", "localhost") if h not in hosts])


def instance_id(endpoint: str) -> str:
    """브라우저가 켜질 때마다 새로 생기는 식별자. 브라우저가 다시 켜졌는지 알아보는 데 쓴다."""
    if endpoint.startswith(("ws://", "wss://")):
        return endpoint.rstrip("/").rsplit("/", 1)[-1]
    try:
        with _DIRECT.open(endpoint.rstrip("/") + "/json/version", timeout=3) as resp:
            url = json.loads(resp.read().decode("utf-8")).get("webSocketDebuggerUrl", "")
        return url.rstrip("/").rsplit("/", 1)[-1]
    except Exception:
        return ""


def alive(port: int) -> bool:
    try:
        with _DIRECT.open(f"http://127.0.0.1:{port}/json/version", timeout=1.5) as resp:
            return resp.status == 200
    except Exception:
        return False


def _free_port(preferred: int) -> int:
    for port in (preferred, 0):
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return sock.getsockname()[1]
            except OSError:
                continue
    raise BrowserError("빈 포트를 찾지 못했습니다")


def _has_display() -> bool:
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _start_xvfb(env: dict) -> int | None:
    """화면이 없는 리눅스(VM)에서 가상 화면을 띄운다. 헤드리스 브라우저는 네이버·쿠팡이 막는다."""
    if not shutil.which("Xvfb"):
        return None
    for number in range(99, 110):
        if os.path.exists(f"/tmp/.X11-unix/X{number}"):
            continue
        proc = subprocess.Popen(
            ["Xvfb", f":{number}", "-screen", "0", "1280x900x24", "-nolisten", "tcp"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
        )
        time.sleep(0.6)
        if proc.poll() is None:
            env["DISPLAY"] = f":{number}"
            return proc.pid
    return None


def launch_args(binary: str, profile: Path, port: int, headless: bool, sandbox: bool = True) -> list[str]:
    args = [
        binary,
        f"--user-data-dir={profile}",
        f"--remote-debugging-port={port}",
        "--no-first-run",
        "--no-default-browser-check",
        "--lang=ko-KR",
        "--accept-lang=ko-KR,ko,en-US,en",  # 영어로 맞춰진 VM에서도 한국어 화면을 받는다
        "--window-size=1280,900",
        "--disable-session-crashed-bubble",
        "--hide-crash-restore-bubble",
    ]
    if sys.platform.startswith("linux") and not sandbox:
        args.append("--no-sandbox")  # 명시적인 설정에서만 사용한다
    if headless:
        args.append("--headless=new")
    args.append("about:blank")
    return args


def start(headless: bool | None = None) -> dict:
    """브라우저가 없으면 띄우고, 접속 정보를 돌려준다."""
    bypass_proxy_for_local()
    if external_endpoint():
        return {"endpoint": external_endpoint(), "external": True, "started": False}
    info = read_json(info_path(), {})
    if info.get("port") and alive(info["port"]):
        return {**info, "started": False}

    binary = find_browser()
    if not binary:
        raise BrowserError("Chrome/Chromium을 찾지 못했습니다. `muse-kr setup` 을 먼저 실행하세요.")
    if headless is None:
        headless = os.environ.get("MUSE_KR_HEADLESS") == "1"
    env = dict(os.environ)
    if sys.platform.startswith("linux"):
        # 리눅스 Chrome은 --lang 보다 환경변수를 따른다. VM은 대개 영어라 사이트가 영어 화면을 주고,
        # 그러면 "QR코드 로그인" 같은 한글 버튼을 찾지 못한다.
        env["LANGUAGE"] = "ko_KR:ko:en_US:en"
    xvfb_pid = None
    warning = ""
    if sys.platform.startswith("linux") and not headless and not _has_display():
        xvfb_pid = _start_xvfb(env)
        if xvfb_pid is None:
            headless = True
            warning = "화면(DISPLAY)도 Xvfb도 없어 헤드리스로 실행합니다. 네이버·쿠팡은 헤드리스를 차단합니다. `apt-get install -y xvfb` 후 `muse-kr browser stop` 하고 다시 시도하세요."

    port = _free_port(int(os.environ.get("MUSE_KR_PORT") or DEFAULT_PORT))
    profile = subdir("profile")
    # Raw browser diagnostics may include page URLs. Do not leave an output file
    # owned by the browser after this command returns.
    sandbox = not (sys.platform.startswith("linux") and os.environ.get("MUSE_KR_NO_SANDBOX") == "1")
    if not sandbox:
        warning = (warning + " " if warning else "") + "브라우저 격리가 명시적으로 꺼져 있습니다."
    proc = subprocess.Popen(
        launch_args(binary, profile, port, headless, sandbox),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
        env=env, start_new_session=True,
    )
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and not alive(port) and proc.poll() is None:
        time.sleep(0.25)
    if not alive(port):
        exited = proc.poll() is not None
        _kill(None if exited else proc.pid, xvfb_pid)
        if exited:
            raise BrowserError("브라우저가 바로 종료됐습니다. 설치 상태, 화면, 프로필 권한 및 브라우저 격리 지원을 확인하세요.")
        raise BrowserError("브라우저의 디버깅 연결을 준비하지 못했습니다. 브라우저 및 실행 환경을 확인하세요.")
    info = {
        "endpoint": f"http://127.0.0.1:{port}", "port": port, "pid": proc.pid, "xvfb_pid": xvfb_pid,
        "binary": binary, "headless": bool(headless), "sandbox": sandbox, "profile": str(profile),
    }
    write_json(info_path(), info)
    return {**info, "started": True, "warning": warning}


def _kill(*pids) -> bool:
    killed = False
    for pid in pids:
        if not pid:
            continue
        try:
            os.kill(pid, signal.SIGTERM)
            killed = True
        except (OSError, ProcessLookupError):
            pass
    return killed


def check() -> tuple[str | None, str]:
    """실제로 띄워 본다. (실패 이유 또는 None, 알릴 말) 을 돌려준다. 원래 꺼져 있었으면 다시 끈다."""
    if external_endpoint():
        try:
            with _DIRECT.open(external_endpoint().rstrip("/") + "/json/version", timeout=3):
                return None, ""
        except Exception as exc:
            return f"MUSE_KR_CDP_URL 에 연결하지 못했습니다: {str(exc)[:160]}", ""
    try:
        info = start()
    except BrowserError as exc:
        return str(exc), ""
    if info.get("started"):
        stop()
    return None, info.get("warning", "")


def driver_error() -> str | None:
    """Playwright 드라이버(node)가 도는지 본다. 리눅스 arm64 에서는 libatomic1 이 없으면 실행되지 않는다."""
    try:
        from playwright.sync_api import sync_playwright

        sync_playwright().start().stop()
        return None
    except Exception as exc:
        reason = (str(exc).strip().splitlines() or [type(exc).__name__])[0][:200]
        try:  # 드라이버가 죽은 진짜 이유는 node 의 오류 출력에 있다
            from playwright._impl._driver import compute_driver_executable

            node = str(compute_driver_executable()[0])
            done = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10)
            if done.returncode != 0 and done.stderr.strip():
                reason = done.stderr.strip().splitlines()[-1][:240]
        except Exception:
            pass
        return reason


def stop() -> bool:
    """우리가 띄운 브라우저만 끈다. 외부 브라우저(MUSE_KR_CDP_URL)는 건드리지 않는다."""
    info = read_json(info_path(), {})
    stopped = _kill(info.get("pid"), info.get("xvfb_pid"))
    try:
        info_path().unlink()
    except OSError:
        pass
    return stopped


def status() -> dict:
    if external_endpoint():
        return {"external": True, "endpoint": external_endpoint()}
    info = read_json(info_path(), {})
    return {**info, "running": bool(info.get("port") and alive(info["port"]))}


def ensure_tab(endpoint: str) -> None:
    """탭이 하나도 없으면(macOS에서 창을 모두 닫은 경우) CDP 연결이 실패하므로 빈 탭을 연다."""
    base = endpoint.rstrip("/")
    try:
        with _DIRECT.open(f"{base}/json/list", timeout=3) as resp:
            targets = json.loads(resp.read().decode("utf-8"))
        if any(t.get("type") == "page" for t in targets):
            return
        request = urllib.request.Request(f"{base}/json/new?about:blank", method="PUT")
        _DIRECT.open(request, timeout=3).close()
        time.sleep(0.3)
    except Exception:
        pass  # 연결 단계에서 구체적인 오류를 낸다


@contextmanager
def session(headless: bool | None = None):
    """(context, 시작 정보) 를 넘긴다. 끝나도 브라우저는 계속 켜 둔다."""
    from playwright.sync_api import sync_playwright

    info = start(headless)
    ensure_tab(info["endpoint"])
    info = {**info, "instance": instance_id(info["endpoint"])}
    pw = sync_playwright().start()
    try:
        try:
            browser = pw.chromium.connect_over_cdp(info["endpoint"])
        except Exception:
            raise BrowserError("브라우저 디버깅 연결을 열지 못했습니다.") from None
        if not browser.contexts:
            raise BrowserError("브라우저에 기본 컨텍스트가 없습니다.")
        yield browser.contexts[0], info
    finally:
        pw.stop()  # 연결만 끊는다


def keep_one_tab(context, closing) -> None:
    """리눅스 Chrome은 마지막 창이 닫히면 종료되므로 탭 하나는 남긴다."""
    others = [p for p in context.pages if p is not closing and not p.is_closed()]
    if not others:
        context.new_page().goto("about:blank")


def dump_info() -> str:
    return json.dumps(status(), ensure_ascii=False)
