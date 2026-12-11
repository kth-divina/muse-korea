"""Defensive state consistency with temporary files and no real accounts."""

from contextlib import nullcontext
import json

import pytest

from muse_korea import cli, flow, services


@pytest.fixture(autouse=True)
def isolate(monkeypatch, tmp_path):
    monkeypatch.setenv("MUSE_KR_HOME", str(tmp_path))
    monkeypatch.setenv("MUSE_KR_SESSION_VAULT", "0")
    monkeypatch.delenv("MUSE_KR_CDP_URL", raising=False)


class BrowserState:
    def __init__(self, fail=()):
        self.items = []
        self.fail = set(fail)
        self.attempted = []

    def cookies(self):
        return list(self.items)

    def add_cookies(self, batch):
        cookie, = batch
        self.attempted.append(cookie["name"])
        if cookie["name"] in self.fail:
            raise RuntimeError("ordinary synthetic import failure")
        self.items.append(cookie)

    def clear_cookies(self, *, domain):
        self.items = [item for item in self.items if item["domain"] != domain]


def test_partial_cookie_restore_is_reported_and_missing_cookies_can_retry(monkeypatch):
    monkeypatch.setenv("MUSE_KR_SESSION_VAULT", "1")
    monkeypatch.setattr(flow.vault, "status", lambda: "ready")
    sample = {"value": "synthetic", "domain": ".example.invalid", "path": "/"}
    monkeypatch.setattr(flow.vault, "read_cookies", lambda _: flow.vault.VaultRead(
        [{**sample, "name": name} for name in ("first", "second")],
    ))
    context = BrowserState(fail=("second",))

    assert flow.restore_browser(context, started=True, instance="fixture") == "restore_incomplete"
    assert flow.seen_browser() is None
    context.fail.clear()
    assert flow.restore_browser(context, started=False, instance="fixture") == "ok"
    assert context.attempted == ["first", "second", "second"]
    assert flow.seen_browser() == "fixture"
    assert flow.restore_browser(context, started=False, instance="fixture") == "ok"
    assert len(context.attempted) == 3


def test_cookie_addition_is_not_complete_until_the_browser_has_the_cookie(monkeypatch):
    class SilentBrowser(BrowserState):
        def add_cookies(self, _):
            pass

    monkeypatch.setenv("MUSE_KR_SESSION_VAULT", "1")
    monkeypatch.setattr(flow.vault, "status", lambda: "ready")
    cookie = {"name": "fixture", "value": "synthetic", "domain": ".example.invalid", "path": "/"}
    monkeypatch.setattr(flow.vault, "read_cookies", lambda _: flow.vault.VaultRead([cookie]))
    assert flow.restore_browser(SilentBrowser(), started=True, instance="silent") == "restore_incomplete"
    assert flow.seen_browser() is None


def test_save_verified_discards_result_after_successful_local_logout(monkeypatch, capsys):
    registry = services.load()
    context = BrowserState()
    monkeypatch.setattr(cli, "_session", lambda _: nullcontext((context, {})))

    def previously_observed(_ctx, service):
        flow.logout(context, service, registry.values())  # A normal second request completes during the first.
        return True, ""

    monkeypatch.setattr(flow, "probe", previously_observed)
    assert cli.main(["status", "naver", "--save-verified", "--json"]) == 0
    row, = json.loads(capsys.readouterr().out)
    assert (row["status"], row["reason"], row["vault_saved"]) == ("unknown", "state_changed", False)
    assert "naver" not in flow.read_json(flow.meta_path(), {})


def test_ordinary_verify_reports_incomplete_restore_in_json(monkeypatch, capsys):
    monkeypatch.setenv("MUSE_KR_SESSION_VAULT", "1")
    monkeypatch.setattr(cli, "_session", lambda _: nullcontext((BrowserState(), {})))
    monkeypatch.setattr(flow, "restore_browser", lambda *a, **k: "restore_incomplete")
    monkeypatch.setattr(flow, "probe", lambda *a, **k: (None, "unverified"))
    assert cli.main(["status", "naver", "--json"]) == 0
    row, = json.loads(capsys.readouterr().out)
    assert row["restore_status"] == "restore_incomplete"


def test_state_change_for_a_different_service_is_preserved(monkeypatch):
    registry = services.load()

    def verify(_ctx, _service):
        flow.mark(registry["kakao"], status="logged_out")
        return True, ""

    monkeypatch.setattr(flow, "probe", verify)
    assert flow.observe(BrowserState(), registry["naver"], save_verified=True).state is True
    saved = flow.read_json(flow.meta_path(), {})
    assert saved["naver"]["status"] == "ok"
    assert saved["kakao"]["status"] == "logged_out"


def test_result_is_not_saved_for_a_replaced_browser(monkeypatch):
    naver = services.load()["naver"]
    current = [True]

    def verify(*_):
        current[0] = False
        return True, ""

    monkeypatch.setattr(flow, "probe", verify)
    monkeypatch.setattr(flow.browser, "is_current", lambda _: current[0])
    result = flow.observe(BrowserState(), naver, instance="fixture-retired", save_verified=True)
    assert (result.state, result.reason, result.saved) == (None, "state_changed", 0)
    assert not flow.meta_path().exists()
