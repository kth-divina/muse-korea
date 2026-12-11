"""muse-kr: Muse 한국팩 명령줄 도구."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import __version__, browser, cron, flow, services, skill
from .core import Emitter, home, read_json, subdir, write_private

TERMINAL = {"logged_in", "already_logged_in", "timeout", "error"}


def _json_mode(args) -> bool:
    return bool(getattr(args, "json", False)) or not sys.stdout.isatty()


def _print(value) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _service(args, registry):
    if getattr(args, "url", None):
        return services.adhoc(args.url)
    if args.service not in registry:
        raise SystemExit(f"모르는 서비스: {args.service}. 사용 가능: {', '.join(registry)} (또는 --url)")
    return registry[args.service]


def _session(args):
    return browser.session(headless=True if getattr(args, "headless", False) else None)


def _prepare(context, info, emit=None) -> None:
    if info.get("warning") and emit:
        emit("info", message=info["warning"])
    # 브라우저가 새로 켜졌으면(우리가 띄웠든 밖에서 다시 켜졌든) 저장해 둔 세션 쿠키를 되살린다.
    if flow.needs_restore(info.get("started"), info.get("instance", ""), flow.seen_browser()):
        flow.restore_state(context)
    flow.remember_browser(info.get("instance", ""))


# ---------------------------------------------------------------- login / wait

def _events_file(name: str) -> Path:
    return subdir("run") / f"{name}.jsonl"


def _read_events(name: str) -> list[dict]:
    try:
        lines = _events_file(name).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def _worker_alive(name: str) -> bool:
    pid = read_json(subdir("run") / f"{name}.pid", {}).get("pid")
    if not pid:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _follow(name: str, timeout: float, as_json: bool) -> int:
    """백그라운드 로그인의 새 이벤트를 출력한다. 새 이벤트가 오거나 끝나면 바로 돌아온다."""
    cursor_file = subdir("run") / f"{name}.cursor"
    cursor = read_json(cursor_file, {}).get("n", 0)
    out = Emitter(as_json)
    deadline = time.time() + timeout
    while True:
        events = _read_events(name)
        fresh = events[cursor:]
        if fresh:
            time.sleep(0.4)  # 연달아 오는 이벤트를 한 번에 묶는다
            events = _read_events(name)
            fresh = events[cursor:]
            for record in fresh:
                out(record.pop("event"), **record)
            cursor_file.write_text(json.dumps({"n": len(events)}))
            last = next((e for e in reversed(out.events) if e["event"] in TERMINAL), None)
            if last is None:
                return 0
            if last["event"] == "logged_in":
                return 0 if last.get("verified", True) else 3
            return {"already_logged_in": 0, "timeout": 2, "error": 1}[last["event"]]
        if not _worker_alive(name):
            out("error", service=name, message="로그인 작업이 실행 중이 아닙니다. `muse-kr login` 을 다시 실행하세요.")
            return 1
        if time.time() >= deadline:
            out("pending", service=name, message="아직 변화가 없습니다. `muse-kr wait` 를 다시 실행하세요.")
            return 0
        time.sleep(0.5)


def cmd_login(args) -> int:
    registry = services.load()
    service = _service(args, registry)
    as_json = _json_mode(args)
    out_dir = Path(args.out).expanduser() if args.out else None

    if args.detach:
        log = _events_file(service.name)
        write_private(log, "")  # QR 링크가 기록되므로 본인만 읽게 한다
        (subdir("run") / f"{service.name}.cursor").write_text(json.dumps({"n": 0}))
        command = [sys.executable, "-m", "muse_korea", "login", service.name, "--worker", "--timeout", str(args.timeout)]
        for flag, value in (("--url", args.url), ("--out", args.out)):
            if value:
                command += [flag, value]
        command += [f for f, on in (("--force", args.force), ("--headless", args.headless)) if on]
        proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=open(home() / "login.log", "ab"), start_new_session=True)
        (subdir("run") / f"{service.name}.pid").write_text(json.dumps({"pid": proc.pid}))
        return _follow(service.name, 60, as_json)

    emit = Emitter(as_json and not args.worker, log=_events_file(service.name) if args.worker else None)
    if args.worker:
        emit.as_json, emit.sink = True, open(os.devnull, "w")
    try:
        with _session(args) as (context, info):
            _prepare(context, info, emit)
            return flow.login(context, service, emit, timeout=args.timeout, out=out_dir, force=args.force,
                              all_services=list(registry.values()))
    except browser.BrowserError as exc:
        emit("error", service=service.name, label=service.label, message=str(exc))
        return 1


def cmd_wait(args) -> int:
    return _follow(args.service, args.timeout, _json_mode(args))


# ---------------------------------------------------------------- status / keepalive

def cmd_services(args) -> int:
    registry = services.load()
    if _json_mode(args):
        _print([{k: v for k, v in s.__dict__.items() if k in ("name", "label", "login_url", "app", "note")} for s in registry.values()])
        return 0
    for s in registry.values():
        print(f"{s.name:8} {s.label}\n         스캔: {s.app}\n         참고: {s.note}")
    return 0


def cmd_status(args) -> int:
    registry = services.load()
    meta = read_json(flow.meta_path(), {})
    names = args.services or [n for n in registry if meta.get(n)] or list(registry)
    unknown = [n for n in names if n not in registry]
    if unknown:
        raise SystemExit(f"모르는 서비스: {', '.join(unknown)}")
    rows = []
    if args.offline:
        rows = [{"service": n, "label": registry[n].label, **meta.get(n, {"status": "never"})} for n in names]
    else:
        with _session(args) as (context, info):
            _prepare(context, info)
            for n in names:
                state, reason = flow.probe(context, registry[n])
                status = {True: "ok", False: "logged_out", None: "unknown"}[state]
                rows.append({"service": n, "label": registry[n].label, "status": status,
                             "logged_in_at": meta.get(n, {}).get("logged_in_at"), **flow.why(reason)})
            flow.save_state(context, list(registry.values()))  # 강제 종료에 대비해 볼 때마다 저장해 둔다
    if _json_mode(args):
        _print(rows)
    else:
        words = {"ok": "로그인됨", "logged_out": "로그아웃됨", "expired": "만료됨", "unknown": "확인 불가", "never": "기록 없음"}
        for row in rows:
            hint = f" - {row['hint']}" if row.get("hint") else ""
            print(f"{row['label']:6} {words.get(row.get('status'), row.get('status'))}{hint}")
    return 0


def _keepalive_once(args) -> int:
    registry = list(services.load().values())
    with _session(args) as (context, info):
        _prepare(context, info)
        rows = flow.keepalive(context, registry)
        flow.save_state(context, registry)
    print(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "results": rows}, ensure_ascii=False), flush=True)
    return 4 if any(r["status"] == "expired" for r in rows) else 0  # 4: 다시 로그인할 서비스가 있다


def cmd_keepalive(args) -> int:
    if args.uninstall:
        cron.apply(None)
        print("세션 유지 예약을 해제했습니다.")
        return 0
    if args.install:
        entry = cron.line(args.interval)
        cron.apply(entry)
        print(f"세션 유지를 예약했습니다:\n  {entry}")
        return 0
    if not args.loop:
        return _keepalive_once(args)
    while True:
        try:
            _keepalive_once(args)
        except Exception as exc:  # 한 번 실패해도 계속 돈다
            print(json.dumps({"error": str(exc)}, ensure_ascii=False), flush=True)
        time.sleep(max(1, args.interval) * 60)


# ---------------------------------------------------------------- cookies / logout / browser

def cmd_cookies(args) -> int:
    registry = services.load()
    service = _service(args, registry)
    with _session(args) as (context, info):
        _prepare(context, info)
        text = flow.export_cookies(context, service, args.format)
    if args.output:
        from .core import write_private

        path = Path(args.output).expanduser()
        write_private(path, text)
        print(f"저장: {path} (권한 600)")
    else:
        print(text)
    return 0


def cmd_cookies_import(args) -> int:
    data = json.loads(Path(args.file).expanduser().read_text(encoding="utf-8"))
    registry = list(services.load().values())
    with _session(args) as (context, info):
        _prepare(context, info)
        count = flow.import_cookies(context, data, registry)
        flow.save_state(context, registry)
    print(f"쿠키 {count}개를 가져왔습니다. `muse-kr status` 로 확인하세요.")
    return 0


def cmd_logout(args) -> int:
    registry = services.load()
    service = _service(args, registry)
    with _session(args) as (context, info):
        _prepare(context, info)  # 되살리지 않고 저장하면 다른 서비스의 세션 쿠키가 저장본에서 빠진다
        flow.logout(context, service, list(registry.values()))
    print(f"{service.label}: 이 브라우저의 로그인 정보를 지웠습니다.")
    return 0


def cmd_browser(args) -> int:
    if args.action == "start":
        info = browser.start(headless=True if args.headless else None)
        with browser.session() as (context, seen):
            _prepare(context, {**seen, "started": info.get("started")})
        _print(info)
    elif args.action == "stop":
        if not browser.external_endpoint() and browser.status().get("running"):
            with browser.session() as (context, seen):
                _prepare(context, seen)
                flow.save_state(context, list(services.load().values()))
        print("브라우저를 종료했습니다." if browser.stop() else "실행 중인 브라우저가 없습니다.")
    else:
        _print(browser.status())
    return 0


# ---------------------------------------------------------------- setup / doctor

def _korean_font() -> bool | None:
    if not sys.platform.startswith("linux"):
        return None
    if not shutil.which("fc-list"):
        return False
    return bool(subprocess.run(["fc-list", ":lang=ko"], capture_output=True, text=True).stdout.strip())


def doctor() -> dict:
    binary = browser.find_browser()
    report = {
        "version": __version__,
        "home": str(home()),
        "browser": binary,
        "browser_running": bool(browser.status().get("running")) or bool(browser.external_endpoint()),
        "cdp_url": browser.external_endpoint() or browser.status().get("endpoint"),
        "skill": str(skill.target()) if skill.target().exists() else None,
        "keepalive_cron": cron.installed() or None,
        "claude": shutil.which("claude"),
        "codex": shutil.which("codex"),
    }
    if any(os.environ.get(k) for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")):
        # 고칠 수 있는 문제가 아니라서 problems 가 아니라 참고로만 알린다. 프록시 주소는 적지 않는다.
        report["proxy"] = True
        report["network_note"] = (
            "이 환경은 프록시를 거쳐 나갑니다. 나가는 IP가 바뀌거나 데이터센터 IP이면 서비스가 로그인을 풀거나 "
            "접속을 거부할 수 있습니다 (예: 네이버 로그인 풀림, 카카오 '네트워크 변경' 안내, 쿠팡 Access Denied). "
            "muse-kr 로는 해결할 수 없습니다.")
    problems = []
    # 찾기만 하고 끝내면 "검사는 통과했는데 실제로는 안 뜨는" 일이 생긴다. 드라이버와 브라우저를 직접 띄워 본다.
    failure = browser.driver_error()
    if failure:
        hint = " (`apt-get install -y libatomic1`)" if "libatomic" in failure else ""
        report["browser_launch"] = "failed"
        problems.append(f"Playwright 드라이버가 실행되지 않음: {failure}{hint}")
    elif not binary:
        problems.append("브라우저 없음: `muse-kr setup`")
    else:
        failure, note = browser.check()
        report["browser_launch"] = "failed" if failure else "ok"
        if note:
            report["browser_note"] = note
        if failure:
            problems.append(f"브라우저가 뜨지 않음: {failure}")
    if sys.platform.startswith("linux"):
        report["display"] = os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
        report["xvfb"] = shutil.which("Xvfb")
        report["korean_font"] = _korean_font()
        if not report["display"] and not report["xvfb"]:
            problems.append("화면도 Xvfb도 없음 (네이버·쿠팡은 헤드리스를 차단): `apt-get install -y xvfb`")
        if not report["korean_font"]:
            problems.append("한글 글꼴 없음 (캡처에서 글자가 깨짐): `apt-get install -y fonts-noto-cjk`")
    report["problems"] = problems
    return report


def cmd_doctor(args) -> int:
    _print(doctor())
    return 0


def cmd_setup(args) -> int:
    if not browser.find_browser():
        command = [sys.executable, "-m", "playwright", "install", "chromium"]
        if sys.platform.startswith("linux") and hasattr(os, "geteuid") and os.geteuid() == 0:
            command.append("--with-deps")
        print("브라우저(Chromium)를 내려받습니다...", flush=True)
        subprocess.run(command, check=False)
    state, path = skill.install()
    print(f"skill: {path} ({state})")
    _print(doctor())
    return 0


def cmd_skill(args) -> int:
    state, path = skill.install()
    print(f"skill: {path} ({state})")
    return 0 if state != "no-source" else 1


# ---------------------------------------------------------------- parser

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="muse-kr", description="Muse 한국팩: 한국 서비스 QR 로그인과 로그인 세션 유지")
    parser.add_argument("--version", action="version", version=f"muse-kr {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name, func, help_text):
        p = sub.add_parser(name, help=help_text)
        p.set_defaults(func=func)
        p.add_argument("--json", action="store_true", help="JSON으로 출력 (터미널이 아니면 자동)")
        p.add_argument("--headless", action="store_true", help="화면 없이 실행 (네이버·쿠팡은 차단됨)")
        return p

    add("services", cmd_services, "지원 서비스 목록")

    p = add("login", cmd_login, "QR 로그인: QR 이미지를 만들고 로그인될 때까지 기다린다")
    p.add_argument("service", nargs="?", default="custom")
    p.add_argument("--url", help="목록에 없는 사이트의 로그인 주소")
    p.add_argument("--timeout", type=float, default=180, help="기다리는 시간(초), 기본 180")
    p.add_argument("--out", help="QR 이미지를 저장할 폴더 (기본 ~/.config/muse-korea/qr)")
    p.add_argument("--detach", action="store_true", help="백그라운드로 진행하고 첫 QR이 나오면 바로 돌아온다 (에이전트용)")
    p.add_argument("--force", action="store_true", help="이미 로그인돼 있어도 다시 로그인")
    p.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)

    p = add("wait", cmd_wait, "--detach 로 시작한 로그인의 다음 변화를 기다린다")
    p.add_argument("service")
    p.add_argument("--timeout", type=float, default=120)

    p = add("status", cmd_status, "로그인 상태 확인")
    p.add_argument("services", nargs="*")
    p.add_argument("--offline", action="store_true", help="브라우저를 열지 않고 마지막 기록만 본다")

    p = add("keepalive", cmd_keepalive, "로그인해 둔 서비스를 방문해 세션을 연장한다")
    p.add_argument("--loop", action="store_true", help="계속 실행하며 주기적으로 반복")
    p.add_argument("--interval", type=int, default=20, help="주기(분), 기본 20")
    p.add_argument("--install", action="store_true", help="crontab에 등록")
    p.add_argument("--uninstall", action="store_true", help="crontab에서 해제")

    p = add("cookies", cmd_cookies, "서비스 쿠키 내보내기")
    p.add_argument("service", nargs="?", default="custom")
    p.add_argument("--url")
    p.add_argument("--format", choices=["json", "netscape", "header"], default="json")
    p.add_argument("-o", "--output", help="파일로 저장 (권한 600)")

    p = add("cookies-import", cmd_cookies_import, "`cookies --format json` 으로 내보낸 파일 가져오기")
    p.add_argument("file")

    p = add("logout", cmd_logout, "이 브라우저에서 서비스 로그인 정보를 지운다")
    p.add_argument("service", nargs="?", default="custom")
    p.add_argument("--url")

    p = add("browser", cmd_browser, "전용 브라우저 시작·종료·상태")
    p.add_argument("action", choices=["start", "stop", "status"])

    add("setup", cmd_setup, "브라우저와 에이전트 스킬 설치")
    add("doctor", cmd_doctor, "환경 점검")
    add("skill", cmd_skill, "에이전트 스킬만 설치·갱신")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args) or 0
    except browser.BrowserError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
