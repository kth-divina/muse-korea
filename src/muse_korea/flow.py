"""QR 로그인, 로그인 상태 확인, 세션 유지, 쿠키 저장·복원."""
from __future__ import annotations

import re
import time
from pathlib import Path

from . import qr
from .browser import keep_one_tab
from .core import home, now, read_json, subdir, write_json, write_private
from .services import Service

EXPIRED = ("유효시간이 지났", "유효 시간이 지났", "만료되었", "만료됐", "시간이 초과", "시간 초과")
POLL = 1.5

# 서비스가 이 컴퓨터를 막은 경우. muse-kr 은 우회하지 않고, 무슨 일인지만 알린다.
REFUSED_STATUS = (403, 429)
HINTS = {
    "blocked": "서비스가 이 컴퓨터의 접속을 거부했습니다. VM·데이터센터 IP나 헤드리스 브라우저를 막는 서비스에서 생깁니다. "
               "muse-kr 은 차단을 우회하지 않습니다. 다른 네트워크의 컴퓨터에서 쓰거나, 이 환경에서는 이 서비스를 쓸 수 없다고 사용자에게 알리세요.",
    "network_changed": "서비스가 접속 네트워크가 바뀐 것을 감지했습니다. 나가는 IP가 요청마다 달라지는 프록시 환경(VM)에서 생깁니다. "
                       "muse-kr 로는 해결할 수 없습니다. 화면 캡처를 사용자에게 보여 주고 어떻게 할지 물으세요.",
    "not_ready": "페이지가 다 그려지지 않아 판단하지 못했습니다. 잠시 뒤 다시 확인하세요.",
    "error": "페이지를 열지 못했습니다. 네트워크 연결을 확인하세요.",
}


def refused(status: int, text: str = "") -> bool:
    """서버가 접속을 거부했는가. 쿠팡은 막은 IP에 403과 'Access Denied' 화면을 준다."""
    return status in REFUSED_STATUS or text.strip()[:200].lower().startswith("access denied")


def notice(text: str) -> str:
    """화면 글자에서 우리가 풀 수 없는 차단 안내를 알아본다. 없으면 빈 문자열."""
    if refused(0, text):
        return "blocked"
    if re.search(r"네트워크[^.\n]{0,15}(변경|바뀌|바뀐)", text):
        return "network_changed"
    return ""


# ---------------------------------------------------------------- 쿠키 저장·복원

def state_path() -> Path:
    return home() / "state.json"


def meta_path() -> Path:
    return home() / "meta.json"


def owned(cookies: list[dict], services) -> list[dict]:
    """등록된 서비스 도메인의 쿠키만 남긴다. 그 밖의 쿠키는 저장하지 않는다."""
    return [c for c in cookies if any(s.owns(c.get("domain", "")) for s in services)]


def save_state(context, services) -> int:
    cookies = owned(context.cookies(), services)
    seen = read_json(state_path(), {}).get("browser")
    write_json(state_path(), {"saved_at": now(), "cookies": cookies, **({"browser": seen} if seen else {})})
    return len(cookies)


def needs_restore(started: bool, instance: str, seen: str | None) -> bool:
    """브라우저가 새로 켜졌으면 저장해 둔 쿠키를 되살려야 한다.

    우리가 방금 띄웠거나(started), 지난번에 본 브라우저와 식별자가 다르면 새로 켜진 것이다.
    MUSE_KR_CDP_URL 로 붙는 외부 브라우저는 우리가 띄우지 않으므로 식별자로만 알 수 있다.
    """
    return bool(started) or bool(instance and instance != seen)


def seen_browser() -> str | None:
    return read_json(state_path(), {}).get("browser")


def remember_browser(instance: str) -> None:
    state = read_json(state_path(), {})
    if instance and state.get("browser") != instance:
        write_json(state_path(), {**state, "browser": instance})


def restorable(saved: list[dict], present: list[dict], at: float | None = None) -> list[dict]:
    """저장본 중 아직 유효하고 브라우저에 없는 쿠키. 브라우저를 껐다 켜면 사라지는 세션 쿠키를 되살린다."""
    at = time.time() if at is None else at
    have = {(c["name"], c.get("domain"), c.get("path")) for c in present}
    out = []
    for c in saved:
        if (c.get("name"), c.get("domain"), c.get("path")) in have:
            continue
        expires = c.get("expires", -1)
        if expires not in (-1, None) and expires <= at:
            continue
        item = {k: c[k] for k in ("name", "value", "domain", "path", "httpOnly", "secure", "sameSite") if k in c}
        if expires not in (-1, None):
            item["expires"] = expires
        out.append(item)
    return out


def restore_state(context) -> int:
    saved = read_json(state_path(), {}).get("cookies", [])
    todo = restorable(saved, context.cookies())
    done = 0
    for cookie in todo:  # 하나가 거부돼도 나머지는 넣는다
        try:
            context.add_cookies([cookie])
            done += 1
        except Exception:
            pass
    return done


def mark(service: Service, **fields) -> None:
    meta = read_json(meta_path(), {})
    meta.setdefault(service.name, {}).update(fields)
    write_json(meta_path(), meta)


# ---------------------------------------------------------------- 상태 확인

def probe(context, service: Service, click: bool = False) -> tuple[bool | None, str]:
    """(상태, 이유). 상태는 로그인이면 True, 아니면 False, 판단할 수 없으면 None 이고 그때 이유가 붙는다."""
    page = context.new_page()
    try:
        response = page.goto(service.check_url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2500)  # 스크립트로 튕기는 사이트를 기다린다
        status = response.status if response is not None else 0
        if status >= 400:
            return None, "blocked" if refused(status) else f"http_{status}"
        if service.on_login_page(page.url):
            return False, ""
        if refused(0, page.inner_text("body")):
            return None, "blocked"
        if service.ready_text:  # 늦게 그려지는 화면은 기준 글자가 보일 때까지 기다린다
            deadline = time.time() + 8
            while service.ready_text not in page.inner_text("body"):
                if time.time() >= deadline:
                    return None, "not_ready"
                page.wait_for_timeout(400)
        if service.out_selector and page.locator(service.out_selector).count():
            return False, ""
        if click:
            for text in service.keepalive_click:
                _click(page, text, wait=0)
        if service.in_text:
            return service.in_text in page.inner_text("body"), ""
        return True, ""
    except Exception:
        return None, "error"
    finally:
        keep_one_tab(context, page)
        page.close()


def check(context, service: Service, click: bool = False):
    """로그인 상태면 True, 아니면 False, 판단할 수 없으면(차단·오류) None."""
    return probe(context, service, click)[0]


def why(reason: str) -> dict:
    """판단하지 못한 이유를 결과에 붙일 필드로 만든다."""
    if not reason:
        return {}
    hint = HINTS.get(reason) or (f"서버가 오류를 돌려줬습니다 (HTTP {reason[5:]})." if reason.startswith("http_") else "")
    return {"reason": reason, **({"hint": hint} if hint else {})}


def keepalive(context, services: list[Service]) -> list[dict]:
    """로그인해 둔 서비스를 한 번씩 방문해 세션을 연장하고 결과를 기록한다."""
    meta = read_json(meta_path(), {})
    out = []
    for service in services:
        if not meta.get(service.name, {}).get("logged_in_at"):
            continue
        state, reason = probe(context, service, click=True)
        status = {True: "ok", False: "expired", None: "unknown"}[state]
        fields = {"last_check": now(), "status": status}
        if state:
            fields["last_ok"] = now()
        mark(service, **fields)
        out.append({"service": service.name, "label": service.label, "status": status, **why(reason)})
    return out


# ---------------------------------------------------------------- QR 로그인

def _click(page, text: str, wait: float = 6.0) -> bool:
    """보이는 버튼·링크·글자를 찾아 누른다. 없으면 False."""
    deadline = time.time() + wait
    while True:
        for locator in (
            page.get_by_role("button", name=text, exact=True),
            page.get_by_role("link", name=text, exact=True),
            page.get_by_text(text, exact=True),
        ):
            try:
                for i in range(min(locator.count(), 5)):
                    item = locator.nth(i)
                    if not item.is_visible():
                        continue
                    try:
                        item.click(timeout=2500)
                    except Exception:
                        item.click(timeout=2500, force=True)
                    return True
            except Exception:
                continue
        if time.time() >= deadline:
            return False
        page.wait_for_timeout(400)


def _newest(context, known: set, fallback):
    """방금 열린 팝업(코레일의 카카오 창 등)이 있으면 그쪽을 본다."""
    fresh = [p for p in context.pages if p not in known and not p.is_closed()]
    for page in fresh:
        known.add(page)
    return fresh[-1] if fresh else fallback


def _open(context, service: Service, main, known: set):
    """로그인 화면을 열고 QR 화면까지 눌러 들어간다. (지금 볼 창, 첫 응답의 HTTP 상태) 를 돌려준다."""
    response = main.goto(service.login_url, wait_until="domcontentloaded", timeout=30000)
    status = response.status if response is not None else 0
    main.wait_for_timeout(1500)
    active = main
    if refused(status):
        return active, status
    for text in service.steps:
        if _click(active, text):
            active.wait_for_timeout(1500)
            active = _newest(context, known, active)
    return active, status


def _shot(page, full: bool = False) -> bytes:
    return page.screenshot(full_page=full, timeout=15000)


def login(context, service: Service, emit, timeout: float = 180, out: Path | None = None,
          force: bool = False, all_services=None) -> int:
    """QR을 띄우고 로그인될 때까지 기다린다. 0 성공, 2 시간 초과, 3 검증 못 함, 1 오류."""
    base = {"service": service.name, "label": service.label}
    out = out or subdir("qr")
    out.mkdir(parents=True, exist_ok=True)
    qr_png, screen_png = out / f"{service.name}-qr.png", out / f"{service.name}-screen.png"

    if not force and service.name != "custom" and check(context, service):
        mark(service, logged_in_at=read_json(meta_path(), {}).get(service.name, {}).get("logged_in_at") or now(),
             last_ok=now(), status="ok")
        emit("already_logged_in", **base)
        return 0

    initial = set(context.pages)
    known = set(initial)
    main = context.new_page()
    known.add(main)
    try:
        active, status = _open(context, service, main, known)
        if refused(status):  # 막힌 화면을 붙잡고 기다리지 않는다. 바로 멈추고 알린다.
            try:
                write_private(screen_png, _shot(main))
                shown = {"screen_png": str(screen_png)}
            except Exception:
                shown = {}
            emit("error", reason="blocked", http_status=status, message=HINTS["blocked"], **shown, **base)
            return 1
        deadline = time.time() + timeout
        last_payload, last_sig, last_screen_at, last_notice = None, None, 0.0, ""
        count, away, qr_seen_at, started = 0, 0, 0.0, time.time()

        while time.time() < deadline:
            if active.is_closed():
                active = main
            if main.is_closed():
                emit("error", message="로그인 창이 닫혔습니다.", **base)
                return 1
            active = _newest(context, known, active)

            url = active.url
            away = away + 1 if (url.startswith("http") and not service.on_login_page(url)) else 0
            if away >= 2:
                verified = True if service.name == "custom" else check(context, service)
                if verified or away >= 8:
                    mark(service, logged_in_at=now(), last_ok=now(), status="ok" if verified else "unknown")
                    save_state(context, all_services or [service])
                    emit("logged_in", verified=bool(verified), **base)
                    return 0 if verified else 3

            try:
                png = _shot(active)
                found = qr.find_qr(png)
                if not found and count == 0:  # 화면 아래쪽에 있을 수 있다
                    whole = _shot(active, full=True)
                    if qr.find_qr(whole):
                        png, found = whole, qr.find_qr(whole)
                text = active.inner_text("body", timeout=5000)
            except Exception:
                time.sleep(POLL)
                continue
            lines = qr.focus(text)
            sig = qr.signature(" ".join(lines))
            hints = {"numbers": qr.numbers(lines), "remaining": qr.remaining(lines)}

            seen = notice(text)
            if seen and seen != last_notice:  # QR이 아직 보여도 차단 안내는 한 번 알린다
                write_private(screen_png, png)
                emit("screen", reason=seen, message=HINTS[seen], screen_png=str(screen_png),
                     text=" / ".join(lines)[:500], **base)
                last_sig, last_screen_at = sig, time.time()
            last_notice = seen

            if found and found[0] != last_payload:
                last_payload, count, qr_seen_at = found[0], count + 1, time.time()
                write_private(qr_png, qr.crop_qr(png, found[1]))
                write_private(screen_png, png)
                emit("qr", n=count, qr_png=str(qr_png), qr_link=qr.link(found[0]), screen_png=str(screen_png),
                     app=service.app, ascii=None if emit.as_json else qr.ascii_qr(found[0]), **hints, **base)
                last_sig, last_screen_at = sig, time.time()
            elif found:
                qr_seen_at = time.time()
            elif sig != last_sig and time.time() - last_screen_at > 4 and time.time() - started > 6:
                # QR이 사라지고 화면이 바뀜: 숫자 선택, 추가 확인, 오류 안내 등
                write_private(screen_png, png)
                emit("screen", screen_png=str(screen_png), text=" / ".join(lines)[:500], **hints, **base)
                last_sig, last_screen_at = sig, time.time()

            if not found and count and any(m in text for m in EXPIRED) and time.time() - qr_seen_at > 3:
                # 만료 안내가 보일 때만 새 QR을 만든다. 스캔 뒤 확인 중인 화면은 건드리지 않는다.
                # refresh 는 차례로 모두 누른다 (예: 안내 창 "확인" → "재시도").
                clicked = [_click(active, t, wait=0 if i == 0 else 1.5) for i, t in enumerate(service.refresh)]
                if not any(clicked):
                    active, _ = _open(context, service, main, known)
                qr_seen_at = time.time()
            time.sleep(POLL)

        emit("timeout", **base)
        return 2
    except Exception as exc:
        emit("error", message=str(exc).splitlines()[0][:300], **base)
        return 1
    finally:
        for page in known - initial:  # 우리가 연 로그인 탭과 팝업만 닫는다
            try:
                if not page.is_closed():
                    keep_one_tab(context, page)
                    page.close()
            except Exception:
                pass


# ---------------------------------------------------------------- 쿠키 내보내기·가져오기·로그아웃

def export_cookies(context, service: Service, fmt: str) -> str:
    import json

    cookies = owned(context.cookies(), [service])
    if fmt == "header":
        return "; ".join(f"{c['name']}={c['value']}" for c in cookies)
    if fmt == "netscape":
        rows = ["# Netscape HTTP Cookie File"]
        for c in cookies:
            domain = c["domain"]
            expires = int(c["expires"]) if c.get("expires", -1) not in (-1, None) else 0
            rows.append("\t".join([
                domain, "TRUE" if domain.startswith(".") else "FALSE", c.get("path", "/"),
                "TRUE" if c.get("secure") else "FALSE", str(expires), c["name"], c["value"],
            ]))
        return "\n".join(rows) + "\n"
    return json.dumps({"cookies": cookies}, ensure_ascii=False, indent=2)


def import_cookies(context, data: dict, services) -> int:
    cookies = owned(data.get("cookies", []), services)
    todo = restorable(cookies, [])
    done = 0
    for cookie in todo:
        try:
            context.add_cookies([cookie])
            done += 1
        except Exception:
            pass
    return done


def logout(context, service: Service, all_services) -> None:
    """이 브라우저에서 해당 서비스 쿠키를 지운다. (서비스 쪽 다른 기기 로그인은 그대로다)"""
    for domain in {c["domain"] for c in owned(context.cookies(), [service])}:
        context.clear_cookies(domain=domain)
    meta = read_json(meta_path(), {})
    meta.pop(service.name, None)
    write_json(meta_path(), meta)
    save_state(context, all_services)
