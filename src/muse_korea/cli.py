"""muse-kr: Muse 한국팩 명령줄 도구."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time

from . import __version__, browser, cron, flow, runs, services, skill, vault
from .core import Emitter, LOGIN_SUCCESS_EVENTS, home, read_json, valid_event_service, write_json
from .locking import LockUnavailable, profile_lock

TERMINAL = LOGIN_SUCCESS_EVENTS | {"timeout", "error", "unverified"}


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


def _prepare(context, info, emit=None) -> str | None:
    if emit and info.get("warning"):
        emit("info", reason="browser_note")
    if info.get("external") or vault.policy() != "enabled":
        return None
    result = flow.restore_browser(context, started=bool(info.get("started")), instance=info.get("instance") or "")
    if result == "ok":
        return None
    if emit:
        emit("info", reason=result)
    return result


# ---------------------------------------------------------------- login / wait

def _follow(run: runs.Run, timeout: float, as_json: bool) -> int:
    """백그라운드 로그인의 새 이벤트를 출력한다. 새 이벤트가 오거나 끝나면 바로 돌아온다."""
    position = read_json(run.cursor, {})
    cursor = position.get("n", 0) if isinstance(position, dict) else 0
    if type(cursor) is not int or cursor < 0:
        cursor = 0
    out = Emitter(as_json, run_id=run.id)
    deadline = time.monotonic() + timeout
    while True:
        events = runs.read_events(run)
        fresh = events[cursor:]
        if fresh:
            time.sleep(0.4)  # 연달아 오는 이벤트를 한 번에 묶는다
            events = runs.read_events(run)
            fresh = events[cursor:]
            for record in fresh:
                out(record.pop("event"), **record)
            write_json(run.cursor, {"n": len(events)})
            last = next((e for e in reversed(out.events) if e["event"] in TERMINAL), None)
            if last is None:
                return 0
            if last["event"] in LOGIN_SUCCESS_EVENTS:
                return 0 if last.get("verified") is True else 3
            return {"timeout": 2, "error": 1, "unverified": 3}[last["event"]]
        if not runs.worker_alive(run):
            if len(runs.read_events(run)) > cursor:
                continue  # The worker can write its final event just before it exits.
            out("error", service=run.service, reason="not_running")
            return 1
        if time.monotonic() >= deadline:
            out("pending", service=run.service)
            return 0
        time.sleep(0.5)


def cmd_login(args) -> int:
    registry = services.load()
    service = _service(args, registry)
    as_json = _json_mode(args)
    if not valid_event_service(service.name):
        Emitter(as_json)("error", reason="invalid_service")
        return 1
    if not flow.qr_entry_allowed(service):
        Emitter(as_json)("error", service=service.name, reason="manual_login")
        return 1
    if args.headless and not args.worker:
        Emitter(as_json)("error", service=service.name, reason="headless")
        return 1

    run = None
    if args.detach:
        try:
            run = runs.create(service.name)
            command = [sys.executable, "-m", "muse_korea", "login", service.name, "--worker", "--run-id", run.id,
                       "--timeout", str(args.timeout)]
            if args.force:
                command.append("--force")
            proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, start_new_session=True)
            try:
                runs.publish(run, proc.pid)
            except (OSError, runs.RunError):
                proc.terminate()  # This process started the worker; never signal a saved PID.
                raise
            return _follow(run, 60, as_json)
        except (OSError, runs.RunError):
            Emitter(as_json, run_id=run.id if run else None)("error", service=service.name, reason="run_error")
            return 1

    if args.worker:
        run = runs.load(service.name, args.run_id) if args.run_id else None
        if run is None:
            Emitter(as_json)("error", service=service.name, reason="run_not_found")
            return 1
        try:
            if not runs.claim(run):
                Emitter(as_json, run_id=run.id)("error", service=service.name, reason="run_started")
                return 1
        except OSError:
            Emitter(as_json, run_id=run.id)("error", service=service.name, reason="run_error")
            return 1
    emit = Emitter(as_json, log=run.events if run else None, run_id=run.id if run else None)
    try:
        with profile_lock("login-worker", timeout=0), _session(args) as (context, info):
            if info.get("headless") or args.headless:
                emit("error", service=service.name, reason="headless")
                return 1
            _prepare(context, info, emit)
            return flow.login(context, service, emit, timeout=args.timeout, force=args.force,
                              instance=info.get("instance") or "")
    except LockUnavailable:
        emit("error", service=service.name, reason="login_busy")
        return 1
    except browser.BrowserError:
        emit("error", service=service.name, reason="browser_error")
        return 1


def cmd_wait(args) -> int:
    if not valid_event_service(args.service):
        Emitter(_json_mode(args))("error", reason="invalid_service")
        return 1
    run = runs.load(args.service, args.run_id)
    if run is None:
        Emitter(_json_mode(args))("error", service=args.service, reason="run_not_found")
        return 1
    try:
        return _follow(run, args.timeout, _json_mode(args))
    except OSError:
        Emitter(_json_mode(args), run_id=run.id)("error", service=args.service, reason="run_error")
        return 1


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
    if args.save_verified and (args.offline or len(args.services) != 1):
        raise SystemExit("--save-verified는 온라인으로 이름을 지정한 서비스 한 곳에만 쓸 수 있습니다.")
    names = args.services or [n for n in registry if meta.get(n)] or list(registry)
    unknown = [n for n in names if n not in registry]
    if unknown:
        raise SystemExit(f"모르는 서비스: {', '.join(unknown)}")
    rows = []
    if args.offline:
        for n in names:
            row = {"service": n, "label": registry[n].label, "status": "never"}
            last = meta.get(n)
            if isinstance(last, dict) and last:
                dates = {key: last[key] for key in ("last_check", "last_ok", "logged_in_at") if key in last}
                row.update(dates, status="unknown", last_recorded_status=last.get("status"), **flow.why("offline_record"))
            rows.append(row)
    else:
        with _session(args) as (context, info):
            restore_status = _prepare(context, info)
            for n in names:
                checked = flow.observe(context, registry[n], instance=info.get("instance") or "",
                                       save_verified=args.save_verified)
                status = {True: "ok", False: "logged_out", None: "unknown"}[checked.state]
                row = {"service": n, "label": registry[n].label, "status": status,
                       "logged_in_at": checked.logged_in_at, **flow.why(checked.reason)}
                if args.save_verified:
                    row["vault_saved"] = checked.saved > 0
                if restore_status:
                    row["restore_status"] = restore_status
                rows.append(row)
    if _json_mode(args):
        _print(rows)
    else:
        words = {"ok": "로그인됨", "logged_out": "로그아웃됨", "expired": "만료됨", "unknown": "확인 불가", "never": "기록 없음"}
        for row in rows:
            hint = f" - {row['hint']}" if row.get("hint") else ""
            if row.get("restore_status"):
                hint += f" - {flow.HINTS[row['restore_status']]}"
            saved = (" - 키링 백업 저장" if row["vault_saved"] else " - 키링 백업 없음") if "vault_saved" in row else ""
            print(f"{row['label']:6} {words.get(row.get('status'), row.get('status'))}{hint}{saved}")
    return 0


def _keepalive_once(args) -> int:
    registry = list(services.load().values())
    with _session(args) as (context, info):
        restore_status = _prepare(context, info)
        rows = flow.keepalive(context, registry, instance=info.get("instance") or "")
    summary = {"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "results": rows}
    if restore_status:
        summary["restore_status"] = restore_status
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return 4 if any(r["status"] == "expired" for r in rows) else 0  # 4: 다시 로그인할 서비스가 있다


def cmd_keepalive(args) -> int:
    if args.uninstall:
        changed = cron.apply(None)
        print("세션 유지 예약을 해제했습니다." if changed else "해제할 세션 유지 예약이 없습니다.")
        return 0
    if args.install:
        entry = cron.line(args.interval)
        changed = cron.apply(entry)
        print(f"세션 유지를 예약했습니다:\n  {entry}" if changed else "같은 세션 유지 예약이 이미 등록되어 있습니다.")
        return 0
    if not args.loop:
        return _keepalive_once(args)
    while True:
        try:
            _keepalive_once(args)
        except Exception as exc:  # 한 번 실패해도 계속 돈다
            print(json.dumps({"error": str(exc)}, ensure_ascii=False), flush=True)
        time.sleep(max(1, args.interval) * 60)


# ---------------------------------------------------------------- vault / logout / browser

def cmd_vault_status(args) -> int:
    _print({
        "session_vault": vault.status(),
        "legacy_plaintext_present": (home() / "state.json").is_file(),
    })
    return 0


def cmd_logout(args) -> int:
    registry = services.load()
    service = _service(args, registry)
    if service.name == "custom":
        print("오류: 등록된 서비스만 로그아웃할 수 있습니다. 그 밖의 사이트는 공식 화면에서 직접 로그아웃하세요.", file=sys.stderr)
        return 1
    with _session(args) as (context, _info):
        try:
            flow.logout(context, service, list(registry.values()), instance=_info.get("instance") or "")
        except (LockUnavailable, vault.VaultUnavailable, flow.PlaywrightError, OSError):
            raise browser.BrowserError("세션을 안전하게 해제하지 못했습니다. 브라우저에서 로그아웃 상태를 직접 확인하세요.") from None
    print(f"{service.label}: 이 브라우저의 로그인 정보를 지웠습니다.")
    return 0


def cmd_browser(args) -> int:
    if args.action == "start":
        info = browser.start(headless=True if args.headless else None)
        with browser.session() as (context, seen):
            restore_status = _prepare(context, {**seen, "started": info.get("started")})
        if restore_status:
            info["restore_status"] = restore_status
        _print(info)
    elif args.action == "stop":
        if browser.stop():
            print("브라우저를 종료했습니다.")
        elif browser.status()["running"]:
            raise browser.BrowserError("전용 브라우저가 닫혔는지 확인하지 못했습니다.")
        else:
            print("이 도구에서 관리하는 실행 중 브라우저가 없습니다.")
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
    running = browser.status()
    problems = []
    try:
        keepalive_cron = cron.installed() or None
    except cron.CronError as exc:
        keepalive_cron = None
        problems.append(str(exc))
    report = {
        "version": __version__,
        "home": str(home()),
        "browser": binary,
        "browser_running": running["running"],
        "cdp_url": running.get("endpoint"),
        "skill": str(skill.target()) if skill.target().exists() else None,
        "keepalive_cron": keepalive_cron,
        "session_vault": vault.status(),
        "legacy_plaintext_present": (home() / "state.json").is_file(),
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

    p = add("login", cmd_login, "QR 로그인: 브라우저를 열고 로그인될 때까지 기다린다")
    p.add_argument("service", nargs="?", default="custom")
    p.add_argument("--url", help="등록되지 않은 사이트는 자동으로 열지 않고 수동 로그인 안내")
    p.add_argument("--timeout", type=float, default=180, help="기다리는 시간(초), 기본 180")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--detach", action="store_true", help="백그라운드로 진행하고 상태 변화만 출력한다")
    p.add_argument("--force", action="store_true", help="이미 로그인돼 있어도 다시 로그인")
    mode.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--run-id", help=argparse.SUPPRESS)

    p = add("wait", cmd_wait, "--detach 로 시작한 로그인의 다음 변화를 기다린다")
    p.add_argument("--run-id", help="특정 로그인 작업 ID. 생략하면 이 서비스의 최신 작업")
    p.add_argument("service")
    p.add_argument("--timeout", type=float, default=120)

    p = add("status", cmd_status, "로그인 상태 확인")
    p.add_argument("services", nargs="*")
    p.add_argument("--offline", action="store_true", help="브라우저를 열지 않고 마지막 기록만 본다")
    p.add_argument("--save-verified", action="store_true", help="로그인 증거를 확인한 서비스 한 곳만 키링에 백업")

    p = add("keepalive", cmd_keepalive, "로그인해 둔 서비스를 방문해 세션을 연장한다")
    p.add_argument("--loop", action="store_true", help="계속 실행하며 주기적으로 반복")
    p.add_argument("--interval", type=int, default=20, help="주기(분), 기본 20")
    cron_action = p.add_mutually_exclusive_group()
    cron_action.add_argument("--install", action="store_true", help="crontab에 등록")
    cron_action.add_argument("--uninstall", action="store_true", help="crontab에서 해제")

    add("vault-status", cmd_vault_status, "브라우저 없이 세션 보관함 상태 확인")

    p = add("logout", cmd_logout, "이 브라우저에서 서비스 로그인 정보를 지운다")
    p.add_argument("service", nargs="?", default="custom")
    p.add_argument("--url", help=argparse.SUPPRESS)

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
    except (browser.BrowserError, cron.CronError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
