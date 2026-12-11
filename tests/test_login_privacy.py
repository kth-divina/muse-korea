"""Login status must not write or replay browser-page data."""

import io
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from muse_korea import browser, cli, flow, runs, services
from muse_korea.core import Emitter

DUMMY_URL = "https://example.invalid/confirm?dummy=synthetic-only"
DUMMY_PAGE = "synthetic-only login page"
DUMMY_IMAGE = b"synthetic-only image"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("MUSE_KR_HOME", str(tmp_path))
    monkeypatch.delenv("MUSE_KR_CDP_URL", raising=False)
    monkeypatch.delenv("MUSE_KR_NO_SANDBOX", raising=False)


def test_event_output_and_log_drop_screenshot_paths_qr_and_page_text(tmp_path):
    sink = io.StringIO()
    path = tmp_path / "events.jsonl"
    emit = Emitter(True, sink=sink, log=path)
    emit("qr", service="naver", n=1, qr_link=DUMMY_URL, qr_png=DUMMY_PAGE,
         screen_png=DUMMY_PAGE, numbers=["123"], ascii=DUMMY_PAGE, app=DUMMY_PAGE)
    emit("screen", service="naver", reason="blocked", message=DUMMY_PAGE, text=DUMMY_PAGE)
    emit("error", service="naver", message=DUMMY_URL)
    for output in (sink.getvalue(), path.read_text()):
        assert "synthetic-only" not in output
        assert not ({"qr_link", "qr_png", "screen_png", "numbers", "ascii", "text", "app"}
                    & set().union(*(json.loads(line) for line in output.splitlines())))
    assert json.loads(path.read_text().splitlines()[0])["event"] == "qr"


def test_qr_browser_capture_never_saved_as_a_file(tmp_path, monkeypatch):
    service = replace(services.BUILTIN[0], qr_origins=["https://example.invalid"])
    context = type("Context", (), {})()
    page = type("Page", (), {})()
    page.url = service.login_url
    page.is_closed = lambda: False
    page.close = lambda: None
    page.on = lambda *_: None
    page.get_by_text = page.locator = lambda *_: SimpleNamespace(count=lambda: 0)
    page.screenshot = lambda **_: DUMMY_IMAGE
    page.inner_text = lambda *_args, **_kw: DUMMY_PAGE
    context.pages = []
    context.new_page = lambda: page
    monkeypatch.setattr(flow, "_open", lambda *_: page)
    monkeypatch.setattr(flow.qr, "find_qr", lambda _: (DUMMY_URL, (0, 0, 100, 100)))
    monkeypatch.setattr(flow.qr, "crop_qr", lambda *_: DUMMY_IMAGE)
    monkeypatch.setattr(flow, "keep_one_tab", lambda *_: None)
    times = iter([0, 0, 0, 0, 0, 2])
    monkeypatch.setattr(flow.time, "time", lambda: next(times, 2))
    monkeypatch.setattr(flow.time, "sleep", lambda *_: None)
    sink = io.StringIO()
    path = tmp_path / "events.jsonl"
    emit = Emitter(True, sink=sink, log=path)

    assert flow.login(context, service, emit, timeout=1, force=True) == 2
    assert any(json.loads(line)["event"] == "qr" for line in sink.getvalue().splitlines())
    assert not list(tmp_path.rglob("*.png"))
    assert "synthetic-only" not in path.read_text()


def test_wait_does_not_repeat_legacy_sensitive_fields(tmp_path, capsys, monkeypatch):
    run = runs.create("naver")
    run.events.write_text(json.dumps({
        "event": "qr", "service": "naver", "n": 1, "run_id": run.id, "qr_link": DUMMY_URL, "text": DUMMY_PAGE,
    }) + "\n")
    monkeypatch.setattr(cli.time, "sleep", lambda *_: None)
    assert cli.main(["wait", "naver", "--run-id", run.id, "--json"]) == 0
    assert "synthetic-only" not in capsys.readouterr().out


def test_chrome_process_does_not_stream_diagnostics_to_a_file(tmp_path, monkeypatch):
    monkeypatch.setattr(browser, "find_browser", lambda: "/synthetic/chrome")
    monkeypatch.setattr(browser, "_verified_socket", lambda *_: "fixture")

    def fake_spawn(_args, **options):
        assert options["stdout"] == browser.subprocess.DEVNULL
        assert options["stderr"] == browser.subprocess.DEVNULL
        (tmp_path / "profile" / "DevToolsActivePort").write_text("12345\n/devtools/browser/8e4402aa-369d-450f-ab12-42ce8001a815")
        return type("Process", (), {"pid": 12345, "poll": lambda _: None})()

    monkeypatch.setattr(browser.subprocess, "Popen", fake_spawn)
    assert browser.start(headless=True)["started"]
    assert not (tmp_path / "browser.log").exists()


def test_qr_login_rejects_headless_before_opening_browser(monkeypatch, capsys):
    def unexpected(_):
        pytest.fail("No browser should start for headless QR login")
    monkeypatch.setattr(cli, "_session", unexpected)
    assert cli.main(["login", "naver", "--headless", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["reason"] == "headless"


def test_wait_does_not_open_the_old_event_file(tmp_path, capsys, monkeypatch):
    legacy = tmp_path / "run" / "naver.jsonl"
    legacy.parent.mkdir()
    payload = json.dumps({"event": "qr", "qr_link": DUMMY_URL}) + "\n"
    legacy.write_text(payload)
    assert cli.main(["wait", "naver", "--json"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["reason"] == "run_not_found"
    assert legacy.read_text() == payload  # No automatic deletion as part of an upgrade.


def test_failed_browser_start_is_not_retried_without_sandbox(monkeypatch):
    monkeypatch.setattr(browser.sys, "platform", "linux")
    monkeypatch.setattr(browser, "find_browser", lambda: "/synthetic/chrome")
    launches = []

    def fake_spawn(command, **_):
        launches.append(command)
        return type("Process", (), {"pid": 12345, "poll": lambda _: 1})()

    monkeypatch.setattr(browser.subprocess, "Popen", fake_spawn)
    with pytest.raises(browser.BrowserError):
        browser.start(headless=True)
    assert len(launches) == 1
    assert "--no-sandbox" not in launches[0]
