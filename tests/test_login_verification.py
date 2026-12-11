"""Account verification must fail closed without an authenticated page signal."""

import json
from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from muse_korea import cli, flow, runs, services


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("MUSE_KR_HOME", str(tmp_path))
    monkeypatch.setenv("MUSE_KR_SESSION_VAULT", "0")
    monkeypatch.setattr(flow, "keep_one_tab", lambda *_: None)


class Locator:
    def __init__(self, visible=()):
        self.visible = visible

    def count(self):
        return len(self.visible)

    def nth(self, index):
        return Locator((self.visible[index],))

    def is_visible(self):
        return bool(self.visible and self.visible[0])


class Page:
    def __init__(self, url, body="", controls=None, selectors=None, status=200):
        self.url = url
        self.body = body
        self.controls = controls or {}
        self.selectors = selectors or {}
        self.response_status = status

    def goto(self, *_args, **_kwargs):
        return None if self.response_status is None else SimpleNamespace(status=self.response_status)

    def inner_text(self, *_args, **_kwargs):
        return self.body

    def wait_for_timeout(self, *_):
        pass

    def on(self, *_):
        pass

    def get_by_role(self, role, *, name, exact):
        assert exact
        return Locator(self.controls.get((role, name), ()))

    def get_by_text(self, text):
        matched = text in self.body if isinstance(text, str) else text.search(self.body)
        return Locator((True,)) if matched else Locator()

    def locator(self, selector):
        return Locator(self.selectors.get(selector, ()))

    def is_closed(self):
        return False

    def close(self):
        pass


class Context:
    def __init__(self, page):
        self.pages = []
        self.page = page

    def new_page(self):
        self.pages.append(self.page)
        return self.page


@pytest.fixture
def naver():
    return services.load()["naver"]


@pytest.mark.parametrize("contents", ["neutral account response", "로그아웃은 계정 메뉴를 참고하세요"])
def test_unmarked_account_page_stays_unknown(naver, contents):
    assert flow.probe(Context(Page(naver.check_url, contents)), naver) == (None, "unverified")


def test_visible_exact_logout_control_is_required(naver):
    hit = {("link", "로그아웃"): (True,)}
    hidden = {("link", "로그아웃"): (False,)}
    page = Page(naver.check_url, controls=hit)
    assert flow.probe(Context(page), naver) == (True, "")
    assert flow.probe(Context(Page(naver.check_url, controls=hidden)), naver) == (None, "unverified")


def _timeout(*_args, **_kwargs):
    raise PlaywrightTimeoutError("fixture timeout")


@pytest.mark.parametrize("visible, expected", [(True, (True, "")), (False, (None, "unverified"))])
def test_whole_body_read_is_not_required_for_status(naver, monkeypatch, visible, expected):
    page = Page(naver.check_url, controls={("link", "로그아웃"): (visible,)})
    monkeypatch.setattr(page, "inner_text", _timeout)
    assert flow.probe(Context(page), naver) == expected


@pytest.mark.parametrize("method, reason", [("goto", "navigation_timeout"), ("get_by_role", "verification_timeout")])
def test_probe_distinguishes_navigation_and_verification_timeouts(naver, monkeypatch, method, reason):
    page = Page(naver.check_url)
    monkeypatch.setattr(page, method, _timeout)
    assert flow.probe(Context(page), naver) == (None, reason)


@pytest.mark.parametrize("body, reason", [
    ("Access Denied", "blocked"),
    ("네트워크 정보가 변경되어 로그인을 진행할 수 없습니다.", "network_changed"),
])
def test_visible_access_notice_takes_precedence_over_logout(naver, monkeypatch, body, reason):
    page = Page(naver.check_url, body=body, controls={("link", "로그아웃"): (True,)})
    monkeypatch.setattr(page, "inner_text", _timeout)
    assert flow.probe(Context(page), naver) == (None, reason)


def test_configured_ready_text_still_gates_verification(naver, monkeypatch):
    service = replace(naver, ready_text="계정 정보")
    page = Page(service.check_url, controls={("link", "로그아웃"): (True,)})
    monkeypatch.setattr(page, "inner_text", _timeout)
    clock = iter([0, 9, 10])
    monkeypatch.setattr(flow.time, "monotonic", lambda: next(clock))
    assert flow.probe(Context(page), service) == (None, "not_ready")
    page.body = "계정 정보"
    assert flow.probe(Context(page), service) == (True, "")


def test_wrong_origin_cannot_confirm_an_account(naver):
    page = Page("https://example.invalid/account", controls={("link", "로그아웃"): (True,)})
    assert flow.probe(Context(page), naver) == (None, "unexpected_origin")


def test_login_redirect_path_is_not_matched_in_query(naver):
    page = Page(naver.check_url + "&ref=https://nid.naver.com/nidlogin.login")
    assert flow.probe(Context(page), naver) == (None, "unverified")
    assert flow.probe(Context(Page(naver.login_url)), naver) == (False, "")


def test_absent_response_and_access_denial_do_not_confirm_login(naver):
    positive = {("link", "로그아웃"): (True,)}
    assert flow.probe(Context(Page(naver.check_url, controls=positive, status=None)), naver) == (None, "no_response")
    assert flow.probe(Context(Page(naver.check_url, controls=positive, status=403)), naver) == (None, "blocked")


def test_unverified_redirect_is_not_success_and_does_not_back_up(naver, monkeypatch):
    service = replace(naver, login_url="https://example.invalid/login", check_url="https://example.invalid/account",
                      login_re=r"example\.invalid/login")
    context = Context(Page("https://example.invalid/account"))
    monkeypatch.setattr(flow, "_open", lambda *_: context.page)
    monkeypatch.setattr(flow, "_shot", lambda *_args, **_kwargs: b"stub")
    monkeypatch.setattr(flow.qr, "find_qr", lambda _: None)
    monkeypatch.setattr(flow.time, "sleep", lambda *_: None)
    events, saves = [], []
    monkeypatch.setenv("MUSE_KR_SESSION_VAULT", "1")
    monkeypatch.setattr(flow.vault, "write_cookies", lambda *_: saves.append("snapshot"))
    def emit(event, **_):
        events.append(event)

    assert flow.login(context, service, emit, timeout=1, force=True) == 3
    assert events[-1] == "unverified"
    assert "logged_in" not in events
    assert not saves
    history = flow.read_json(flow.meta_path(), {})
    assert not history.get("naver", {}).get("logged_in_at")
    assert not history.get("naver", {}).get("last_ok")


def test_status_check_does_not_overwrite_vault_for_an_unverified_session(naver, capsys, monkeypatch):
    @contextmanager
    def fake_session(_):
        yield Context(Page(naver.check_url)), {}

    monkeypatch.setattr(cli, "_session", fake_session)
    writes = []
    monkeypatch.setenv("MUSE_KR_SESSION_VAULT", "1")
    monkeypatch.setattr(flow.vault, "write_cookies", lambda *_: writes.append("snapshot"))
    assert cli.main(["status", "naver", "--save-verified", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["status"] == "unknown"
    assert not writes


@pytest.mark.parametrize("previous", ["ok", "logged_out"])
def test_offline_status_does_not_present_history_as_current(naver, capsys, monkeypatch, previous):
    flow.mark(naver, status=previous, last_ok="earlier", verified_by="account-control")

    def unexpected(_):
        pytest.fail("Offline lookup must not open a browser")

    monkeypatch.setattr(cli, "_session", unexpected)
    assert cli.main(["status", "naver", "--offline", "--json"]) == 0
    row = json.loads(capsys.readouterr().out)[0]
    assert row["status"] == "unknown"
    assert row["last_recorded_status"] == previous
    assert row["reason"] == "offline_record"


@pytest.mark.parametrize("event, verified, expected, status", [
    ("already_logged_in", None, "unverified", 3),
    ("already_logged_in", False, "unverified", 3),
    ("already_logged_in", True, "already_logged_in", 0),
    ("logged_in", None, "unverified", 3),
])
def test_wait_only_reports_verified_success_events(capsys, monkeypatch, event, verified, expected, status):
    run = runs.create("naver")
    record = {"event": event, "service": "naver", "run_id": run.id}
    if verified is not None:
        record["verified"] = verified
    run.events.write_text(json.dumps(record) + "\n", encoding="utf-8")
    monkeypatch.setattr(cli.time, "sleep", lambda *_: None)
    assert cli.main(["wait", "naver", "--run-id", run.id, "--json"]) == status
    assert json.loads(capsys.readouterr().out)["event"] == expected


def test_already_signed_in_requires_affirmative_browser_evidence(naver, capsys):
    page = Page(naver.check_url, controls={("link", "로그아웃"): (True,)})
    assert flow.login(Context(page), naver, cli.Emitter(True)) == 0
    message = json.loads(capsys.readouterr().out)
    assert message["event"] == "already_logged_in"
    assert message["verified"] is True


def test_manual_verified_status_only_backs_up_requested_service(naver, capsys, monkeypatch):
    positive = {("link", "로그아웃"): (True,)}
    page = Page(naver.check_url, controls=positive)
    # Even an earlier verified service is outside this request.
    flow.mark(services.load()["kakao"], status="ok", last_ok="earlier", logged_in_at="earlier", verified_by="account-control")

    @contextmanager
    def fake_session(_):
        yield Context(page), {}

    writes = []
    monkeypatch.setattr(cli, "_session", fake_session)
    monkeypatch.setenv("MUSE_KR_SESSION_VAULT", "1")
    monkeypatch.setattr(Context, "cookies", lambda _: [], raising=False)
    def save(service, _cookies):
        writes.append(service.name)
        return 1

    monkeypatch.setattr(flow.vault, "write_cookies", save)

    assert cli.main(["status", "naver", "--save-verified", "--json"]) == 0
    row = json.loads(capsys.readouterr().out)[0]
    assert writes == ["naver"]
    assert row["status"] == "ok"
    assert row["vault_saved"] is True
    assert flow.read_json(flow.meta_path(), {})["naver"]["verified_by"] == "account-control"
