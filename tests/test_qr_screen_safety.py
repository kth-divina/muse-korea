"""Login safety uses offline, inert browser doubles."""
from dataclasses import replace
from types import SimpleNamespace

import pytest

from muse_korea import flow, services


class Target:
    def __init__(self, page):
        self.page = page

    def count(self):
        return 0

    def is_visible(self):
        return False


class Page:
    def __init__(self, url, prompt=""):
        self.url = url
        self.prompt = prompt
        self.http_status = 200
        self.closed = False
        self.callbacks = {}
        self.main_frame = object()

    def on(self, event, callback):
        self.callbacks[event] = callback

    def remove_listener(self, *_):
        pass

    def goto(self, *_args, **_kwargs):
        return SimpleNamespace(status=self.http_status, url=self.url)

    def wait_for_timeout(self, _):
        pass

    def get_by_text(self, text, **_kwargs):
        result = Target(self)
        if hasattr(text, "search") and text.search(self.prompt):
            result.count = lambda: 1
            result.nth = lambda _: result
            result.is_visible = lambda: True
        return result

    def locator(self, _):
        return Target(self)

    def inner_text(self, *_args, **_kwargs):
        return self.prompt

    def is_closed(self):
        return self.closed

    def close(self):
        self.closed = True


@pytest.fixture
def service():
    return replace(services.BUILTIN[0], login_url="https://identity.example.invalid/login",
                   check_url="https://identity.example.invalid/account",
                   login_re=r"identity\.example\.invalid/login", steps=["QR"])


def events():
    output = []
    return output, lambda event, **fields: output.append((event, fields.get("reason")))


@pytest.mark.parametrize(("status", "prompt", "reason"), [
    (200, "Access Denied", "blocked"),
    (429, "", "blocked"),
    (200, "네트워크 정보가 변경되었습니다", "network_changed"),
    (200, "보안 문자", "challenge"),
])
def test_stop_at_visible_denial_before_automating(service, monkeypatch, status, prompt, reason):
    main = Page(service.login_url, prompt=prompt)
    main.http_status = status
    ctx = SimpleNamespace(pages=[main], new_page=lambda: main)
    monkeypatch.setattr(flow, "keep_one_tab", lambda *_: None)
    monkeypatch.setattr(flow, "_click",
                        lambda *_a, **_kw: pytest.fail("Must not click on an interrupted login"))
    out, emit = events()
    assert flow.login(ctx, service, emit, force=True) == 1
    assert out[-1] == ("error", reason)


def test_login_only_closes_its_own_tabs(service, monkeypatch):
    main = Page(service.login_url)
    personal = Page("https://dashboard.example.invalid/")
    shared = [main]
    ctx = SimpleNamespace(pages=shared, new_page=lambda: main)
    monkeypatch.setattr(flow, "keep_one_tab", lambda *_: None)
    monkeypatch.setattr(flow, "_click", lambda *_a, **_kw: shared.append(personal) or True)
    monkeypatch.setattr(flow, "_shot", lambda *_a, **_kw: b"")
    monkeypatch.setattr(flow.qr, "find_qr", lambda _: None)
    monkeypatch.setattr(flow.time, "sleep", lambda _: None)
    out, emit = events()
    assert flow.login(ctx, service, emit, timeout=0.01, force=True) == 2
    assert out[-1] == ("timeout", None)
    assert main.closed
    assert not personal.closed


def test_ad_hoc_qr_uses_manual_official_flow():
    service = services.adhoc("https://identity.example.invalid/login")
    out, emit = events()
    ctx = SimpleNamespace(pages=[], new_page=lambda: pytest.fail("Directory-less QR navigation is not trusted"))
    assert flow.login(ctx, service, emit, force=True) == 1
    assert out[-1] == ("error", "manual_login")


def test_owned_popup_must_be_at_declared_origin_to_continue(service, monkeypatch):
    service = replace(service, steps=["OAuth", "QR"])
    main = Page(service.login_url)
    popup = Page("https://other.example.invalid/login")
    ctx = SimpleNamespace(pages=[main, popup], new_page=lambda: main)
    monkeypatch.setattr(flow, "keep_one_tab", lambda *_: None)
    clicks = []

    def click(page, text, **kwargs):
        clicks.append((page, text))
        page.callbacks["popup"](popup)
        return True

    monkeypatch.setattr(flow, "_click", click)
    out, emit = events()
    assert flow.login(ctx, service, emit, force=True) == 1
    assert out[-1] == ("error", "unexpected_origin")
    assert clicks == [(main, "OAuth")]
    assert main.closed and popup.closed


def test_declared_popup_can_present_a_manual_qr(service, monkeypatch):
    service = replace(service, login_origins=["https://oauth.example.invalid"],
                      qr_origins=["https://oauth.example.invalid"],
                      login_re=r"(?:identity|oauth)\.example\.invalid/login", steps=["OAuth", "QR"])
    main = Page(service.login_url)
    popup = Page("https://oauth.example.invalid/login")
    ctx = SimpleNamespace(pages=[main, popup], new_page=lambda: main)
    monkeypatch.setattr(flow, "keep_one_tab", lambda *_: None)
    clicks = []

    def click(page, text, **kwargs):
        clicks.append((page, text))
        if text == "OAuth":
            page.callbacks["popup"](popup)
        return True

    monkeypatch.setattr(flow, "_click", click)
    monkeypatch.setattr(flow, "_shot", lambda *_a, **_kw: b"")
    monkeypatch.setattr(flow.qr, "find_qr", lambda _: ("https://oauth.example.invalid/confirm", (0, 0, 100, 100)))
    times = iter([0, 0, 0, 0, 0, 2])
    monkeypatch.setattr(flow.time, "time", lambda: next(times, 2))
    monkeypatch.setattr(flow.time, "sleep", lambda _: None)
    out, emit = events()
    assert flow.login(ctx, service, emit, timeout=1, force=True) == 2
    assert ("qr", None) in out
    assert clicks == [(main, "OAuth"), (popup, "QR")]
    assert main.closed and popup.closed


@pytest.mark.parametrize("payload", ["https://other.example.invalid/confirm", "fixture:opaque"])
def test_unverified_qr_payloads_never_get_a_scan_notification(service, monkeypatch, payload):
    service = replace(service, steps=[])
    main = Page(service.login_url)
    ctx = SimpleNamespace(pages=[main], new_page=lambda: main)
    monkeypatch.setattr(flow, "keep_one_tab", lambda *_: None)
    monkeypatch.setattr(flow, "_shot", lambda *_a, **_kw: b"")
    monkeypatch.setattr(flow.qr, "find_qr", lambda _: (payload, (0, 0, 100, 100)))
    out, emit = events()
    assert flow.login(ctx, service, emit, force=True) == 1
    assert out == [("error", "unsafe_qr")]


def test_qr_entry_requires_https_login_and_confirmation(service):
    assert flow.qr_entry_allowed(service)
    assert not flow.qr_entry_allowed(replace(service, check_url="http://identity.example.invalid/account"))
    assert not flow.qr_entry_allowed(replace(service, login_url="http://identity.example.invalid/login"))
    assert not flow.qr_entry_allowed(replace(service, qr=False))
