"""전용 프로필의 Chrome을 백그라운드로 띄워 두고 CDP로 붙는다.

격리를 유지하며 이 도구가 직접 시작한 전용 프로필에만 연결한다.
지문 위조·탐지 우회는 하지 않는다. 일반 Chrome을 그대로 쓴다.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from .core import home, read_json, write_json

LOOPBACK = "127.0.0.1"
DEVTOOLS_PATH = re.compile(r"/devtools/browser/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})")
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


def _require_safe_config() -> None:
    if os.environ.get("MUSE_KR_CDP_URL", "").strip():
        raise BrowserError("MUSE_KR_CDP_URL 외부 연결은 지원하지 않습니다. 이 설정을 지우고 전용 브라우저를 사용하세요.")
    if os.environ.get("MUSE_KR_NO_SANDBOX", "").strip() == "1":
        raise BrowserError("MUSE_KR_NO_SANDBOX 설정으로 격리를 끌 수 없습니다. 이 설정을 지우고 격리를 지원하는 환경을 사용하세요.")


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
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def bypass_proxy_for_local() -> None:
    """Playwright 드라이버와 브라우저도 127.0.0.1 은 프록시를 거치지 않게 한다."""
    for key in ("NO_PROXY", "no_proxy"):
        hosts = [h.strip() for h in os.environ.get(key, "").split(",") if h.strip()]
        os.environ[key] = ",".join(hosts + [h for h in ("127.0.0.1", "localhost") if h not in hosts])


def _profile_dir(*, create: bool = False) -> Path:
    profile = home().resolve() / "profile"
    if create:
        try:
            profile.mkdir(mode=0o700, exist_ok=True)
        except OSError:
            raise BrowserError("전용 프로필 디렉터리를 만들 수 없습니다.") from None
    try:
        meta = profile.lstat()
    except FileNotFoundError:
        return profile
    if not stat.S_ISDIR(meta.st_mode) or getattr(meta, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise BrowserError("전용 프로필은 바로가기나 링크가 아닌 실제 디렉터리여야 합니다.")
    if os.name == "posix" and (meta.st_uid != os.geteuid() or meta.st_mode & 0o077):
        raise BrowserError("전용 프로필 소유자와 접근 권한을 확인하세요. 이 사용자만 접근할 수 있어야 합니다.")
    return profile


def _active_port(profile: Path) -> tuple[int, str] | None:
    path = profile / "DevToolsActivePort"
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            return None
        with path.open("rb") as stream:
            lines = stream.read(256).decode("ascii").splitlines()
        if len(lines) == 2 and re.fullmatch(r"[0-9]{1,5}", lines[0]):
            port, path_match = int(lines[0]), DEVTOOLS_PATH.fullmatch(lines[1])
            if 0 < port <= 65535 and path_match:
                return port, path_match[1]
    except (OSError, UnicodeError):
        pass
    return None


def _local_http(port: int) -> str:
    return f"http://{LOOPBACK}:{port}"


def _verified_socket(profile: Path, port: int, instance: str) -> str | None:
    if _active_port(profile) != (port, instance):
        return None
    expected = f"ws://{LOOPBACK}:{port}/devtools/browser/{instance}"
    try:
        with _DIRECT.open(_local_http(port) + "/json/version", timeout=1.5) as resp:
            report = json.loads(resp.read(16_384))
        if isinstance(report, dict) and report.get("webSocketDebuggerUrl") == expected:
            return expected
    except (OSError, ValueError):
        pass
    return None


def _managed_browser(profile: Path) -> tuple[dict, str] | None:
    info = read_json(info_path(), {})
    if not isinstance(info, dict) or info.get("managed") != 1 or info.get("sandbox") is not True:
        return None
    port, instance = info.get("port"), info.get("instance")
    if info.get("profile") != str(profile) or type(port) is not int or not isinstance(instance, str):
        return None
    ws = _verified_socket(profile, port, instance)
    return (info, ws) if ws else None


def _public_info(info: dict) -> dict:
    result = {key: info[key] for key in ("port", "pid", "binary", "headless", "sandbox", "profile") if key in info}
    result["endpoint"] = _local_http(info["port"])
    return result


def _has_display() -> bool:
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _start_xvfb(env: dict) -> subprocess.Popen | None:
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
            return proc
    return None


def launch_args(binary: str, profile: Path, headless: bool) -> list[str]:
    args = [
        binary,
        f"--user-data-dir={profile}",
        f"--remote-debugging-address={LOOPBACK}",
        "--remote-debugging-port=0",  # Chrome allocates the port inside this profile.
        "--no-first-run",
        "--no-default-browser-check",
        "--lang=ko-KR",
        "--accept-lang=ko-KR,ko,en-US,en",  # 영어로 맞춰진 VM에서도 한국어 화면을 받는다
        "--window-size=1280,900",
        "--disable-session-crashed-bubble",
        "--hide-crash-restore-bubble",
    ]
    if headless:
        args.append("--headless=new")
    args.append("about:blank")
    return args


def start(headless: bool | None = None) -> dict:
    """브라우저가 없으면 띄우고, 접속 정보를 돌려준다."""
    _require_safe_config()
    bypass_proxy_for_local()
    profile = _profile_dir(create=True)
    managed = _managed_browser(profile)
    if managed:
        return {**_public_info(managed[0]), "started": False}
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
        # Do not pass optional browser flags from the environment to launchers.
        for key in ("CHROME_FLAGS", "CHROMIUM_FLAGS"):
            env.pop(key, None)
    xvfb = proc = None
    warning = ""
    previous = _active_port(profile)
    try:
        if sys.platform.startswith("linux") and not headless and not _has_display():
            xvfb = _start_xvfb(env)
            if xvfb is None:
                headless = True
                warning = "화면(DISPLAY)도 Xvfb도 없어 헤드리스로 실행합니다. QR 로그인에는 화면이 필요합니다."

        # Raw browser diagnostics may include page URLs; keep them out of files.
        proc = subprocess.Popen(
            launch_args(binary, profile, headless),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
            env=env, start_new_session=True,
        )
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and proc.poll() is None:
            active = _active_port(profile)
            if active and active != previous and _verified_socket(profile, *active) and proc.poll() is None:
                info = {
                    "managed": 1, "port": active[0], "instance": active[1], "pid": proc.pid,
                    "xvfb_pid": xvfb.pid if xvfb else None, "xvfb_identity": _process_identity(xvfb.pid) if xvfb else None,
                    "binary": binary, "headless": bool(headless), "sandbox": True, "profile": str(profile),
                }
                write_json(info_path(), info)
                return {**_public_info(info), "started": True, "warning": warning}
            time.sleep(0.25)
        if proc.poll() is not None:
            raise BrowserError("전용 브라우저가 바로 종료됐습니다. 기존 전용 창이 열려 있다면 직접 닫고, 화면과 격리 지원을 확인하세요.")
        raise BrowserError("이 명령이 시작한 전용 브라우저의 연결을 확인하지 못했습니다.")
    except BaseException:
        for child in (proc, xvfb):
            if child is not None and child.poll() is None:
                try:
                    child.terminate()  # Only children started by this call; never a saved PID.
                except OSError:
                    pass
        raise


def _process_identity(pid: int) -> str | None:
    if not sys.platform.startswith("linux") or type(pid) is not int or pid <= 0:
        return None
    directory = Path("/proc") / str(pid)
    try:
        if directory.stat().st_uid != os.geteuid():
            return None
        started = (directory / "stat").read_text().rsplit(")", 1)[1].split()[19]
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        return f"{boot}:{started}"
    except (OSError, IndexError):
        return None


def _stop_xvfb(info: dict) -> None:
    pid, expected = info.get("xvfb_pid"), info.get("xvfb_identity")
    if type(pid) is not int or pid <= 0 or not expected:
        return
    if not hasattr(os, "pidfd_open") or not hasattr(signal, "pidfd_send_signal"):
        return  # No safe cross-process signal primitive, so do not use the stored PID.
    try:
        fd = os.pidfd_open(pid)
        try:
            if _process_identity(pid) == expected:
                signal.pidfd_send_signal(fd, signal.SIGTERM)
        finally:
            os.close(fd)
    except OSError:
        pass


def check() -> tuple[str | None, str]:
    """실제로 띄워 본다. (실패 이유 또는 None, 알릴 말) 을 돌려준다. 원래 꺼져 있었으면 다시 끈다."""
    try:
        info = start()
        if info.get("started") and not stop():
            return "검사용 전용 브라우저가 닫혔는지 확인하지 못했습니다.", info.get("warning", "")
    except BrowserError as exc:
        return str(exc), ""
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
    """검증한 브라우저에만 종료를 요청한다. 저장된 Chrome PID에는 신호를 보내지 않는다."""
    profile = _profile_dir()
    managed = _managed_browser(profile)
    if not managed:
        return False
    info, ws = managed
    bypass_proxy_for_local()
    requested = False
    try:
        with _connect(ws) as browser:
            cdp = browser.new_browser_cdp_session()
            requested = True
            cdp.send("Browser.close")
    except Exception:
        # Chrome may close the socket before it replies to Browser.close.
        if not requested:
            return False
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if not _verified_socket(profile, info["port"], info["instance"]):
            _stop_xvfb(info)
            return True
        time.sleep(0.1)
    return False


def status() -> dict:
    try:
        managed = _managed_browser(_profile_dir())
    except BrowserError:
        managed = None
    return {"running": True, **_public_info(managed[0])} if managed else {"running": False}


def is_current(instance: str) -> bool:
    """Check that a previously connected managed Chrome has not been replaced."""
    try:
        managed = _managed_browser(_profile_dir())
        return bool(managed and managed[0]["instance"] == instance)
    except (BrowserError, OSError):
        return False


@contextmanager
def _connect(ws: str):
    from playwright.sync_api import sync_playwright

    pw = sync_playwright().start()
    try:
        try:
            browser = pw.chromium.connect_over_cdp(ws, timeout=5000)
        except Exception:
            raise BrowserError("브라우저 디버깅 연결을 열지 못했습니다.") from None
        yield browser
    finally:
        pw.stop()  # 연결만 끊는다


@contextmanager
def session(headless: bool | None = None):
    """(context, 시작 정보) 를 넘긴다. 끝나도 브라우저는 계속 켜 둔다."""
    info = start(headless)
    managed = _managed_browser(_profile_dir())
    if not managed:
        raise BrowserError("전용 브라우저의 연결 정보를 다시 확인하지 못했습니다.")
    recorded, ws = managed
    with _connect(ws) as browser:
        if not browser.contexts:
            raise BrowserError("브라우저에 기본 컨텍스트가 없습니다.")
        context = browser.contexts[0]
        if not context.pages:
            context.new_page()
        yield context, {**info, "instance": recorded["instance"]}


def keep_one_tab(context, closing) -> None:
    """리눅스 Chrome은 마지막 창이 닫히면 종료되므로 탭 하나는 남긴다."""
    others = [p for p in context.pages if p is not closing and not p.is_closed()]
    if not others:
        context.new_page().goto("about:blank")


def dump_info() -> str:
    return json.dumps(status(), ensure_ascii=False)
