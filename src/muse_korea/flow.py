"""QR 로그인, 로그인 상태 확인, 세션 유지, 쿠키 저장·복원."""
from __future__ import annotations

import hashlib
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from . import qr, services as service_registry, vault
from .browser import keep_one_tab
from .core import home, now, read_json, write_json
from .services import Service

EXPIRED = ("유효시간이 지났", "유효 시간이 지났", "만료되었", "만료됐", "시간이 초과", "시간 초과")
POLL = 1.5

# 서비스가 이 컴퓨터를 막은 경우. muse-kr 은 우회하지 않고, 무슨 일인지만 알린다.
REFUSED_STATUS = (403, 429)
ACCESS_DENIED_TEXT = re.compile(r"^access denied", re.IGNORECASE)
NETWORK_CHANGED_TEXT = re.compile(r"네트워크[^.\n]{0,15}(변경|바뀌|바뀐)")
HINTS = {
    "blocked": "서비스가 이 컴퓨터의 접속을 거부했습니다. VM·데이터센터 IP나 헤드리스 브라우저를 막는 서비스에서 생깁니다. "
               "muse-kr 은 차단을 우회하지 않습니다. 다른 네트워크의 컴퓨터에서 쓰거나, 이 환경에서는 이 서비스를 쓸 수 없다고 사용자에게 알리세요.",
    "network_changed": "서비스가 접속 네트워크가 바뀐 것을 감지했습니다. 나가는 IP가 요청마다 달라지는 프록시 환경(VM)에서 생깁니다. "
                       "muse-kr 로는 해결할 수 없습니다. 사용자가 열린 브라우저에서 직접 화면을 확인하도록 안내하세요.",
    "not_ready": "페이지가 다 그려지지 않아 판단하지 못했습니다.",
    "unverified": "공식 확인 화면에서 로그인 증거를 찾지 못했습니다.",
    "offline_record": "이전 기록만 조회했습니다. 현재 로그인 여부를 확인하지 않았습니다.",
    "unexpected_origin": "설정한 서비스의 확인 주소로 열리지 않았습니다.",
    "no_response": "정상적인 페이지 응답을 확인하지 못했습니다.",
    "navigation_timeout": "확인 페이지를 여는 데 시간이 너무 오래 걸렸습니다.",
    "verification_timeout": "페이지는 열렸지만 제한 시간 안에 로그인 상태를 확인하지 못했습니다.",
    "verification_error": "페이지는 열렸지만 로그인 상태를 확인하는 중 오류가 발생했습니다.",
    "error": "페이지를 열지 못했습니다. 네트워크 연결을 확인하세요.",
}


def refused(status: int, text: str = "") -> bool:
    """서버가 접속을 거부했는가. 쿠팡은 막은 IP에 403과 'Access Denied' 화면을 준다."""
    return status in REFUSED_STATUS or bool(ACCESS_DENIED_TEXT.match(text.lstrip()))


def notice(text: str) -> str:
    """화면 글자에서 우리가 풀 수 없는 차단 안내를 알아본다. 없으면 빈 문자열."""
    if refused(0, text):
        return "blocked"
    if NETWORK_CHANGED_TEXT.search(text):
        return "network_changed"
    return ""


# ---------------------------------------------------------------- 쿠키 저장·복원

def browser_marker() -> Path:
    return home() / "browser-instance.json"


def meta_path() -> Path:
    return home() / "meta.json"


def owned(cookies: list[dict], services) -> list[dict]:
    """등록된 서비스 도메인의 쿠키만 남긴다. 그 밖의 쿠키는 저장하지 않는다."""
    return [c for c in cookies if any(s.owns(c.get("domain", "")) for s in services)]


def save_state(context, services, *, required_service: Service | None = None) -> int:
    if vault.policy() != "enabled":
        return 0
    generation = vault.ensure_generation()
    cookies = owned(context.cookies(), services)
    if required_service is not None and not owned(cookies, [required_service]):
        return 0
    return len(cookies) if vault.write_cookies(cookies, generation) else 0


def needs_restore(started: bool, instance: str, seen: str | None) -> bool:
    """복원 대상인 전용 브라우저가 처음 시작됐거나 바뀌었는지 확인한다."""
    return bool(started) or bool(instance and instance != seen)


def seen_browser() -> str | None:
    return read_json(browser_marker(), {}).get("browser")


def remember_browser(instance: str) -> None:
    if instance and seen_browser() != instance:
        write_json(browser_marker(), {"browser": instance})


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
    saved = owned(vault.read_cookies(), service_registry.load().values())
    if not saved:
        return 0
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


def _verified_services(registry):
    meta = read_json(meta_path(), {})
    return [service for service in registry
            if meta.get(service.name, {}).get("verified_by") == "account-control"
            and meta[service.name].get("status") == "ok"]


def record_verified(context, service: Service, registry) -> int:
    recorded_at = now()
    previous = read_json(meta_path(), {}).get(service.name, {})
    mark(service, logged_in_at=previous.get("logged_in_at") or recorded_at,
         last_ok=recorded_at, status="ok", verified_by="account-control")
    return save_state(context, _verified_services(registry), required_service=service)


# ---------------------------------------------------------------- 상태 확인

def _https_origin(url: str):
    try:
        parts = urlsplit(url)
        if parts.scheme == "https" and parts.hostname and parts.username is None and parts.password is None:
            return parts.hostname, parts.port or 443
    except ValueError:
        pass
    return None


def _visible(locator) -> bool:
    return any(locator.nth(i).is_visible() for i in range(locator.count()))


def _authentication_signal(page, service: Service) -> bool:
    if service.name == "custom":
        return False  # An arbitrary destination from --url has no verified account rule.
    if service.in_selector and _visible(page.locator(service.in_selector)):
        return True
    labels = (service.in_text,) if service.in_text else ("로그아웃", "로그 아웃", "Log out", "Logout", "Sign out")
    return any(_visible(page.get_by_role(role, name=label, exact=True))
               for label in labels for role in ("link", "button", "menuitem"))


def probe(context, service: Service, click: bool = False) -> tuple[bool | None, str]:
    """Confirm only with positive, visible evidence on the expected HTTPS origin."""
    origin = _https_origin(service.check_url)
    if origin is None:
        return None, "unexpected_origin"
    page = context.new_page()
    navigated = False
    try:
        response = page.goto(service.check_url, wait_until="domcontentloaded", timeout=30000)
        if response is None:
            return None, "no_response"
        status = response.status
        if not 200 <= status < 300:
            return None, "blocked" if refused(status) else f"http_{status}"

        navigated = True
        page.wait_for_timeout(2500)
        deadline = time.monotonic() + 8
        while True:
            observed_origin = _https_origin(page.url)
            if observed_origin in (origin, _https_origin(service.login_url)) and service.on_login_page(page.url):
                return False, ""
            if observed_origin != origin:
                return None, "unexpected_origin"
            # Look only for relevant visible notices and controls; never wait for
            # or retrieve the whole body of an account page to verify a session.
            if _visible(page.get_by_text(ACCESS_DENIED_TEXT)):
                return None, "blocked"
            if _visible(page.get_by_text(NETWORK_CHANGED_TEXT)):
                return None, "network_changed"
            if service.ready_text and not _visible(page.get_by_text(service.ready_text)):
                if time.monotonic() >= deadline:
                    return None, "not_ready"
                page.wait_for_timeout(400)
                continue
            if service.out_selector and _visible(page.locator(service.out_selector)):
                return False, ""
            if not _authentication_signal(page, service):
                return None, "unverified"
            if _https_origin(page.url) != origin or service.on_login_page(page.url):
                return None, "unexpected_origin"
            if click:
                for text in service.keepalive_click:
                    if _https_origin(page.url) != origin or service.on_login_page(page.url):
                        return None, "unexpected_origin"
                    _click(page, text, wait=0)
            return True, ""
    except PlaywrightTimeoutError:
        return None, "verification_timeout" if navigated else "navigation_timeout"
    except Exception:
        return None, "verification_error" if navigated else "error"
    finally:
        try:
            keep_one_tab(context, page)
            page.close()
        except Exception:
            pass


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


def login(context, service: Service, emit, timeout: float = 180,
          force: bool = False, all_services=None) -> int:
    """QR을 띄우고 로그인될 때까지 기다린다. 0 성공, 2 시간 초과, 3 검증 못 함, 1 오류."""
    base = {"service": service.name}

    if not force and service.name != "custom" and check(context, service) is True:
        record_verified(context, service, all_services or [service])
        emit("already_logged_in", verified=True, **base)
        return 0

    initial = set(context.pages)
    known = set(initial)
    main = context.new_page()
    known.add(main)
    try:
        active, status = _open(context, service, main, known)
        if refused(status):  # 막힌 화면을 붙잡고 기다리지 않는다. 바로 멈추고 알린다.
            emit("error", reason="blocked", http_status=status, **base)
            return 1
        deadline = time.time() + timeout
        last_digest, last_sig, last_screen_at, last_notice = None, None, 0.0, ""
        count, away, qr_seen_at, started = 0, 0, 0.0, time.time()

        while time.time() < deadline:
            if active.is_closed():
                active = main
            if main.is_closed():
                emit("error", reason="window_closed", **base)
                return 1
            active = _newest(context, known, active)

            url = active.url
            check_origin = _https_origin(service.check_url)
            away = away + 1 if (check_origin is not None and _https_origin(url) == check_origin
                                and not service.on_login_page(url)) else 0
            if away >= 2:
                verified = check(context, service) if service.name != "custom" else None
                if verified is True or service.name == "custom" or away >= 8:
                    if verified is True:
                        record_verified(context, service, all_services or [service])
                        emit("logged_in", verified=True, **base)
                        return 0
                    mark(service, status="unknown")
                    emit("unverified", reason="unverified", **base)
                    return 3

            try:
                png = _shot(active)
                found = qr.find_qr(png)
                if not found and count == 0:  # 화면 아래쪽에 있을 수 있다
                    whole = _shot(active, full=True)
                    found = qr.find_qr(whole)
                text = active.inner_text("body", timeout=5000)
            except Exception:
                time.sleep(POLL)
                continue
            lines = qr.focus(text)
            sig = qr.signature(" ".join(lines))

            seen = notice(text)
            if seen and seen != last_notice:  # Only a fixed reason code may leave the browser flow.
                emit("screen", reason=seen, **base)
                last_sig, last_screen_at = sig, time.time()
            last_notice = seen

            digest = hashlib.sha256(found[0].encode()).digest() if found else None
            if found and digest != last_digest:
                last_digest, count, qr_seen_at = digest, count + 1, time.time()
                emit("qr", n=count, **base)
                last_sig, last_screen_at = sig, time.time()
            elif found:
                qr_seen_at = time.time()
            elif sig != last_sig and time.time() - last_screen_at > 4 and time.time() - started > 6:
                emit("screen", **base)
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
    except Exception:
        emit("error", reason="login_error", **base)
        return 1
    finally:
        for page in known - initial:  # 우리가 연 로그인 탭과 팝업만 닫는다
            try:
                if not page.is_closed():
                    keep_one_tab(context, page)
                    page.close()
            except Exception:
                pass


# ---------------------------------------------------------------- 로컬 로그아웃

def logout(context, service: Service, all_services) -> None:
    """이 브라우저에서 해당 서비스 쿠키를 지운다. (서비스 쪽 다른 기기 로그인은 그대로다)"""
    # If the keyring is locked, an older backup still must not undo this logout.
    vault.invalidate()
    for domain in {c["domain"] for c in owned(context.cookies(), [service])}:
        context.clear_cookies(domain=domain)
    meta = read_json(meta_path(), {})
    meta.pop(service.name, None)
    write_json(meta_path(), meta)
    save_state(context, _verified_services(all_services))
