"""QR 로그인, 로그인 상태 확인, 세션 유지, 쿠키 저장·복원."""
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from . import browser, qr, services as service_registry, vault
from .browser import keep_one_tab
from .core import home, now, read_json, write_json
from .locking import LockUnavailable, profile_lock
from .services import Service

EXPIRED = ("유효시간이 지났", "유효 시간이 지났", "만료되었", "만료됐", "시간이 초과", "시간 초과")
POLL = 1.5

# 서비스가 이 컴퓨터를 막은 경우. muse-kr 은 우회하지 않고, 무슨 일인지만 알린다.
REFUSED_STATUS = (403, 429)
ACCESS_DENIED_TEXT = re.compile(r"^access denied", re.IGNORECASE)
NETWORK_CHANGED_TEXT = re.compile(r"네트워크[^.\n]{0,15}(변경|바뀌|바뀐)")
CHALLENGE_TEXT = re.compile(r"보안\s*문자|자동\s*입력\s*방지|로봇이\s*아닙니다|verify (?:that )?you are human|\bcaptcha\b", re.I)
CHALLENGE_FRAME = 'iframe[src*="/recaptcha/api2/bframe"], iframe[src*="hcaptcha.com"][title*="challenge" i]'
LOGIN_STOPS = ("blocked", "network_changed", "challenge", "unexpected_origin", "state_changed", "state_unavailable")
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
    "state_changed": "확인하는 동안 로그인 기록이나 브라우저가 바뀌어 결과를 저장하지 않았습니다.",
    "state_unavailable": "로그인 상태를 안전하게 확인하거나 기록할 수 없었습니다.",
    "restore_incomplete": "백업 쿠키 일부 또는 전체를 복원하지 못했습니다. 완료로 기록하지 않았습니다.",
    "vault_unavailable": "키링이나 전용 브라우저에 접근하지 못해 백업을 복원하지 않았습니다.",
    "challenge": "추가 확인이나 보안 문자가 필요합니다. 자동으로 진행하지 않습니다.",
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
    return home() / "browser-instance-v2.json"  # Old builds could mark a failed restore as complete.


def meta_path() -> Path:
    return home() / "meta.json"


def owned(cookies: list[dict], services) -> list[dict]:
    """등록된 서비스 도메인의 쿠키만 남긴다. 그 밖의 쿠키는 저장하지 않는다."""
    return [c for c in cookies if any(s.owns(c.get("domain", "")) for s in services)]


def save_state(context, service: Service) -> int:
    if vault.policy() != "enabled":
        return 0
    try:
        with profile_lock("session-vault"):
            return vault.write_cookies(service, owned(context.cookies(), [service]))
    except LockUnavailable:
        return 0


def needs_restore(started: bool, instance: str, seen: str | None) -> bool:
    """복원 대상인 전용 브라우저가 처음 시작됐거나 바뀌었는지 확인한다."""
    return bool(started) or bool(instance and instance != seen)


def seen_browser() -> str | None:
    return read_json(browser_marker(), {}).get("browser")


def remember_browser(instance: str) -> None:
    if instance and seen_browser() != instance:
        write_json(browser_marker(), {"browser": instance})


def _cookie_key(cookie: dict) -> tuple:
    return cookie["name"], cookie.get("domain"), cookie.get("path")


def restorable(saved: list[dict], present: list[dict], at: float | None = None) -> list[dict]:
    """저장본 중 아직 유효하고 브라우저에 없는 쿠키. 브라우저를 껐다 켜면 사라지는 세션 쿠키를 되살린다."""
    at = time.time() if at is None else at
    have = {_cookie_key(c) for c in present if c.get("partitionKey") is None}
    out = []
    for c in saved:
        if c.get("partitionKey") is not None or _cookie_key(c) in have:
            continue
        expires = c.get("expires", -1)
        if expires not in (-1, None) and expires <= at:
            continue
        item = {k: c[k] for k in ("name", "value", "domain", "path", "httpOnly", "secure", "sameSite") if k in c}
        if expires not in (-1, None):
            item["expires"] = expires
        out.append(item)
    return out


@dataclass(frozen=True)
class RestoreAttempt:
    applied: int = 0
    failed: int = 0


def _restore_locked(context) -> RestoreAttempt:
    saved = vault.read_cookies(service_registry.load().values())
    if not saved.cookies:
        return RestoreAttempt(failed=saved.unread_snapshots)
    todo = restorable(saved.cookies, context.cookies())
    added = []
    for cookie in todo:  # 하나가 거부돼도 나머지는 넣는다
        try:
            context.add_cookies([cookie])
            added.append(cookie)
        except Exception:
            pass
    # Verify the browser kept the cookies, not just that its API returned.
    received = {_cookie_key(c): c.get("value") for c in context.cookies() if c.get("partitionKey") is None} if added else {}
    done = sum(received.get(_cookie_key(c)) == c["value"] for c in added)
    return RestoreAttempt(done, len(todo) - done + saved.unread_snapshots)


def restore_state(context) -> int:
    if vault.policy() != "enabled":
        return 0
    try:
        with profile_lock("session-vault"):
            return _restore_locked(context).applied
    except (LockUnavailable, vault.VaultUnavailable, OSError, PlaywrightError):
        return 0


def restore_browser(context, *, started: bool, instance: str) -> str:
    """Mark this browser only after all outstanding imports succeeded."""
    if vault.policy() != "enabled":
        return "ok"
    if not instance:
        return "vault_unavailable"
    try:
        with profile_lock("session-vault"):
            seen = seen_browser()
            if seen == instance:
                return "ok"
            if needs_restore(started, instance, seen):
                if vault.status() != "ready":
                    return "vault_unavailable"
                attempt = _restore_locked(context)
                if attempt.failed:
                    return "restore_incomplete"
                remember_browser(instance)
            return "ok"
    except (LockUnavailable, vault.VaultUnavailable, OSError, PlaywrightError):
        return "vault_unavailable"


def _read_metadata() -> dict:
    meta = read_json(meta_path(), {})
    if not isinstance(meta, dict) or any(not isinstance(record, dict) for record in meta.values()):
        raise OSError("invalid session metadata")
    return meta


def _mark_locked(meta: dict, service: Service, **fields) -> None:
    previous = meta.get(service.name, {})
    meta[service.name] = {**previous, **fields, "_revision": uuid4().hex}
    write_json(meta_path(), meta)


def mark(service: Service, **fields) -> None:
    with profile_lock("session-vault"):
        _mark_locked(_read_metadata(), service, **fields)


@dataclass(frozen=True)
class SessionObservation:
    state: bool | None
    reason: str = ""
    saved: int = 0
    logged_in_at: str | None = None


def _current_browser(instance: str) -> bool:
    return not instance or browser.is_current(instance)


def _state_token(meta: dict, service: Service) -> tuple:
    row = meta.get(service.name, {})
    return row.get("_revision"), vault.revocation_token(service)


def observe(context, service: Service, *, instance: str = "", save_verified: bool = False) -> SessionObservation:
    """Verify outside the write lock, then commit only an observation that is still current."""
    try:
        with profile_lock("session-vault"):
            if not _current_browser(instance):
                return SessionObservation(None, "state_changed")
            token = _state_token(_read_metadata(), service)
        state, reason = probe(context, service)
        with profile_lock("session-vault"):
            meta = _read_metadata()
            if token != _state_token(meta, service) or not _current_browser(instance):
                return SessionObservation(None, "state_changed")
            previous_login = meta.get(service.name, {}).get("logged_in_at")
            if not save_verified or state is not True:
                return SessionObservation(state, reason, logged_in_at=previous_login)
            saved = 0
            if vault.policy() == "enabled":
                cookies = owned(context.cookies(), [service])
                if not _current_browser(instance):
                    return SessionObservation(None, "state_changed")
                saved = vault.write_cookies(service, cookies)
            recorded_at = now()
            login_at = previous_login or recorded_at
            _mark_locked(meta, service, logged_in_at=login_at,
                         last_ok=recorded_at, status="ok", verified_by="account-control")
            return SessionObservation(True, saved=saved, logged_in_at=login_at)
    except (LockUnavailable, vault.VaultUnavailable, OSError, PlaywrightError):
        return SessionObservation(None, "state_unavailable")


# ---------------------------------------------------------------- 상태 확인

def _https_origin(url: str):
    if not isinstance(url, str) or not url or any(c.isspace() or ord(c) < 32 or c == "\\" for c in url):
        return None
    try:
        parts = urlsplit(url)
        if parts.scheme == "https" and parts.hostname and parts.username is None and parts.password is None:
            port = parts.port
            if port != 0:
                return parts.hostname, 443 if port is None else port
    except ValueError:
        pass
    return None


def _visible(locator) -> bool:
    return any(locator.nth(i).is_visible() for i in range(locator.count()))


def _origins(*urls) -> set:
    return {origin for url in urls if (origin := _https_origin(url)) is not None}


def _configured_origins(values) -> set:
    return _origins(*values) if isinstance(values, list) else set()


def _login_origins(service: Service) -> set:
    return _origins(service.login_url, service.check_url) | _configured_origins(service.login_origins)


def qr_entry_allowed(service: Service) -> bool:
    """Validate the registered QR entry point before a browser or worker starts."""
    return (service.name != "custom" and service.qr is True
            and _https_origin(service.login_url) is not None
            and _https_origin(service.check_url) is not None)


def _screen_notice(page) -> str:
    for pattern, reason in ((ACCESS_DENIED_TEXT, "blocked"), (NETWORK_CHANGED_TEXT, "network_changed"),
                            (CHALLENGE_TEXT, "challenge")):
        if _visible(page.get_by_text(pattern)):
            return reason
    return "challenge" if _visible(page.locator(CHALLENGE_FRAME)) else ""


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
            if observed_origin not in _login_origins(service):
                return None, "unexpected_origin"
            # Look only for relevant visible notices and controls; never wait for
            # or retrieve the whole body of an account page to verify a session.
            if (reason := _screen_notice(page)):
                return None, reason
            if observed_origin != _https_origin(page.url):
                return None, "unexpected_origin"
            if service.on_login_page(page.url):
                return False, ""
            if observed_origin != origin:
                return None, "unexpected_origin"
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


def keepalive(context, services: list[Service], *, instance: str = "") -> list[dict]:
    """로그인해 둔 서비스를 한 번씩 방문해 세션을 연장하고 결과를 기록한다."""
    meta = _read_metadata()
    out = []
    for service in services:
        if not meta.get(service.name, {}).get("logged_in_at"):
            continue
        reason, status = "state_unavailable", "unknown"
        try:
            # Unlike a plain probe, a renewal may click a signed-in control.
            # Do not let logout interleave with this action or its bookkeeping.
            with profile_lock("session-vault"):
                current = _read_metadata()
                if not current.get(service.name, {}).get("logged_in_at"):
                    continue
                if not _current_browser(instance):
                    reason = "state_changed"
                else:
                    state, reason = probe(context, service, click=True)
                    if not _current_browser(instance):
                        reason = "state_changed"
                    else:
                        status = {True: "ok", False: "expired", None: "unknown"}[state]
                        fields = {"last_check": now(), "status": status}
                        if state is True:
                            fields["last_ok"] = now()
                        _mark_locked(current, service, **fields)
        except (LockUnavailable, OSError, PlaywrightError):
            reason, status = "state_unavailable", "unknown"
        out.append({"service": service.name, "label": service.label, "status": status, **why(reason)})
    return out


# ---------------------------------------------------------------- QR 로그인

class _LoginHalt(Exception):
    def __init__(self, reason: str, http_status: int | None = None):
        super().__init__(reason)
        self.reason = reason
        self.http_status = http_status


class _LoginTabs:
    """Only the root tab and popups opened by an already-owned tab."""

    def __init__(self, main):
        self.main = main
        self.pages = []
        self.denied = {}
        self.add(main)

    def add(self, page):
        if page in self.pages:
            return
        self.pages.append(page)
        page.on("popup", self.add)
        page.on("response", lambda response: self._observe_navigation(page, response))

    def _observe_navigation(self, page, response):
        try:
            if (refused(response.status) and response.request.is_navigation_request()
                    and response.frame == page.main_frame):
                self.denied[page] = response.status
        except Exception:
            pass  # Canceled requests may not have a usable frame.

    def active(self):
        return next((page for page in reversed(self.pages) if not page.is_closed()), self.main)

    def close(self, context):
        for page in reversed(self.pages):
            try:
                if not page.is_closed():
                    keep_one_tab(context, page)
                    page.close()
            except Exception:
                pass


def _guard_login_page(page, service: Service, tabs: _LoginTabs) -> None:
    if page.is_closed():
        raise _LoginHalt("window_closed")
    allowed = _login_origins(service)
    if _https_origin(page.url) not in allowed:
        raise _LoginHalt("unexpected_origin")
    if page in tabs.denied:
        raise _LoginHalt("blocked", tabs.denied[page])
    if (reason := _screen_notice(page)):
        raise _LoginHalt(reason)
    if _https_origin(page.url) not in allowed:
        raise _LoginHalt("unexpected_origin")


def _click(page, text: str, wait: float = 6.0, *, guard=None) -> bool:
    """Click only visible buttons or links; never force a failed click."""
    deadline = time.monotonic() + wait
    while True:
        if guard is not None:
            guard()
        for role in ("button", "link"):
            locator = page.get_by_role(role, name=text, exact=True)
            try:
                for i in range(min(locator.count(), 5)):
                    item = locator.nth(i)
                    if not item.is_visible():
                        continue
                    if guard is None:
                        item.click(timeout=2500)
                    else:
                        # Bind the click to this document before rechecking the page.
                        # A locator alone could resolve a new target after navigation.
                        target = item.element_handle(timeout=1000)
                        try:
                            guard()
                            target.click(timeout=2500)
                        finally:
                            try:
                                target.dispose()
                            except Exception:
                                pass
                    return True
            except _LoginHalt:
                raise
            except Exception:
                continue
        if time.monotonic() >= deadline:
            return False
        page.wait_for_timeout(400)


def _login_click(page, service: Service, tabs: _LoginTabs, text: str, *, wait: float = 6.0) -> bool:
    def guard():
        _guard_login_page(page, service, tabs)
        if not service.on_login_page(page.url):
            raise _LoginHalt("unexpected_origin")

    return _click(page, text, wait=wait, guard=guard)


def _open(service: Service, tabs: _LoginTabs):
    main = tabs.main
    response = main.goto(service.login_url, wait_until="domcontentloaded", timeout=30000)
    if response is None:
        raise _LoginHalt("login_error")
    if refused(response.status):
        raise _LoginHalt("blocked", response.status)
    if not 200 <= response.status < 300:
        raise _LoginHalt("login_error", response.status)
    if _https_origin(response.url) not in _login_origins(service):
        raise _LoginHalt("unexpected_origin")
    main.wait_for_timeout(1500)
    _guard_login_page(main, service, tabs)
    active = tabs.active()
    _guard_login_page(active, service, tabs)
    for text in service.steps:
        if not service.on_login_page(active.url):
            break  # It may have landed on an already-authenticated page.
        if not _login_click(active, service, tabs, text):
            break  # Never substitute missing controls with arbitrary clicks.
        active.wait_for_timeout(1500)
        if not active.is_closed():
            _guard_login_page(active, service, tabs)
        active = tabs.active()
        _guard_login_page(active, service, tabs)
    return active


def _shot(page, full: bool = False) -> bytes:
    return page.screenshot(full_page=full, timeout=15000)


def login(context, service: Service, emit, timeout: float = 180,
          force: bool = False, *, instance: str = "") -> int:
    """QR을 띄우고 로그인될 때까지 기다린다. 0 성공, 2 시간 초과, 3 검증 못 함, 1 오류."""
    base = {"service": service.name}
    if not qr_entry_allowed(service):
        emit("error", reason="manual_login", **base)
        return 1

    tabs = None
    try:
        if not force:
            checked = observe(context, service, instance=instance, save_verified=True)
            if checked.reason in LOGIN_STOPS:
                raise _LoginHalt(checked.reason)
            if checked.state is True:
                emit("already_logged_in", verified=True, **base)
                return 0

        tabs = _LoginTabs(context.new_page())
        _open(service, tabs)
        deadline = time.time() + timeout
        last_digest, last_sig, last_screen_at = None, None, 0.0
        count, away, qr_seen_at, started = 0, 0, 0.0, time.time()
        check_origin = _https_origin(service.check_url)
        qr_origins = _origins(service.login_url) | _configured_origins(service.qr_origins)

        while time.time() < deadline:
            if tabs.main.is_closed():
                raise _LoginHalt("window_closed")
            active = tabs.active()
            _guard_login_page(active, service, tabs)
            login_page = service.on_login_page(active.url)
            away = away + 1 if _https_origin(active.url) == check_origin and not login_page else 0
            if away >= 2:
                checked = observe(context, service, instance=instance, save_verified=True)
                if checked.reason in LOGIN_STOPS:
                    raise _LoginHalt(checked.reason)
                if checked.state is True:
                    emit("logged_in", verified=True, **base)
                    return 0
                if away >= 8:
                    emit("unverified", reason="unverified", **base)
                    return 3
            if not login_page:
                time.sleep(POLL)
                continue  # Never scan QR codes on non-login routes.

            try:
                before = active.url
                _guard_login_page(active, service, tabs)
                if active.url != before or not service.on_login_page(before):
                    continue
                png = _shot(active)
                _guard_login_page(active, service, tabs)
                if active.url != before:
                    continue
                found = qr.find_qr(png)
                if not found and count == 0:
                    _guard_login_page(active, service, tabs)
                    if active.url != before:
                        continue
                    whole = _shot(active, full=True)
                    _guard_login_page(active, service, tabs)
                    if active.url != before:
                        continue
                    found = qr.find_qr(whole)
                _guard_login_page(active, service, tabs)
                if active.url != before:
                    continue
                text = active.inner_text("body", timeout=5000)
                _guard_login_page(active, service, tabs)
                if active.url != before:
                    continue
            except _LoginHalt:
                raise
            except Exception:
                time.sleep(POLL)
                continue
            if (seen := notice(text)):
                raise _LoginHalt(seen)
            if found and _https_origin(found[0]) not in qr_origins:
                raise _LoginHalt("unsafe_qr")
            sig = qr.signature(" ".join(qr.focus(text)))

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
                # Follow the currently owned popup and re-check after every refresh step.
                for i, step in enumerate(service.refresh):
                    if not _login_click(active, service, tabs, step, wait=0 if i == 0 else 1.5):
                        break
                    if not active.is_closed():
                        _guard_login_page(active, service, tabs)
                    active = tabs.active()
                    _guard_login_page(active, service, tabs)
                    if not service.on_login_page(active.url):
                        break
                qr_seen_at = time.time()
            time.sleep(POLL)

        emit("timeout", **base)
        return 2
    except _LoginHalt as exc:
        emit("error", reason=exc.reason, http_status=exc.http_status, **base)
        return 1
    except Exception:
        emit("error", reason="login_error", **base)
        return 1
    finally:
        if tabs is not None:
            tabs.close(context)


# ---------------------------------------------------------------- 로컬 로그아웃

def logout(context, service: Service, all_services, *, instance: str = "") -> None:
    """이 브라우저에서 해당 서비스 쿠키를 지운다. (서비스 쪽 다른 기기 로그인은 그대로다)"""
    # Invalidate before clearing even if the keyring is disabled or locked.
    # Restore holds this same lock through the browser's add_cookies call.
    with profile_lock("session-vault"):
        if not _current_browser(instance):
            raise LockUnavailable("브라우저가 바뀌었습니다.")
        vault.invalidate(service)
        for domain in {c["domain"] for c in owned(context.cookies(), [service])}:
            context.clear_cookies(domain=domain)
        meta = _read_metadata()
        for alias in all_services:
            if vault.scope_overlaps(service, alias):
                meta.pop(alias.name, None)
        meta.pop(service.name, None)
        write_json(meta_path(), meta)
