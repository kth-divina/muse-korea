"""Browser operations must stay inside a Muse-owned sandboxed profile."""

import io
import json

import pytest

from muse_korea import browser
from muse_korea.core import write_json

INSTANCE = "8e4402aa-369d-450f-ab12-42ce8001a815"
PORT = 54321


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("MUSE_KR_HOME", str(tmp_path / "muse"))
    monkeypatch.delenv("MUSE_KR_CDP_URL", raising=False)
    monkeypatch.delenv("MUSE_KR_NO_SANDBOX", raising=False)


@pytest.mark.parametrize("name, value", [
    ("MUSE_KR_NO_SANDBOX", "1"),
    ("MUSE_KR_CDP_URL", "http://127.0.0.1:9222"),
    ("MUSE_KR_CDP_URL", "https://example.invalid/private-value"),
])
def test_unsafe_configuration_fails_before_browser_launch(name, value, monkeypatch):
    monkeypatch.setenv(name, value)
    monkeypatch.setattr(browser, "find_browser", lambda: None)
    with pytest.raises(browser.BrowserError, match=name) as error:
        browser.start(headless=True)
    if name == "MUSE_KR_CDP_URL":
        assert value not in str(error.value)


def test_symlink_profile_is_rejected(tmp_path, monkeypatch):
    other = tmp_path / "other-profile"
    other.mkdir(mode=0o755)
    profile = browser.home() / "profile"
    profile.symlink_to(other, target_is_directory=True)
    monkeypatch.setattr(browser, "find_browser", lambda: None)
    with pytest.raises(browser.BrowserError, match="전용 프로필"):
        browser.start(headless=True)
    assert profile.is_symlink()
    assert not list(other.iterdir())


def test_old_process_metadata_cannot_signal_or_connect(monkeypatch):
    calls = []
    monkeypatch.setattr(browser.os, "kill", lambda *args: calls.append(args))
    write_json(browser.info_path(), {"port": PORT, "pid": 1234, "xvfb_pid": 4321, "sandbox": False})
    assert browser.stop() is False
    assert calls == []
    assert browser.status() == {"running": False}


@pytest.mark.parametrize("ws_host, reported_instance, running", [
    ("127.0.0.1", INSTANCE, True),
    ("127.0.0.1", "00000000-0000-4000-a000-000000000000", False),
    ("example.invalid", INSTANCE, False),
])
def test_only_the_expected_local_browser_is_reported_as_running(monkeypatch, ws_host, reported_instance, running):
    profile = browser.home() / "profile"
    profile.mkdir(mode=0o700)
    (profile / "DevToolsActivePort").write_text(f"{PORT}\n/devtools/browser/{INSTANCE}")
    write_json(browser.info_path(), {"managed": 1, "port": PORT, "instance": INSTANCE,
                                     "profile": str(profile), "sandbox": True})

    def version(url, *, timeout):
        assert url == f"http://127.0.0.1:{PORT}/json/version"
        return io.BytesIO(json.dumps({"webSocketDebuggerUrl": f"ws://{ws_host}:{PORT}/devtools/browser/{reported_instance}"}).encode())

    monkeypatch.setattr(browser._DIRECT, "open", version)
    assert browser.status()["running"] is running


def test_profile_marker_and_launch_record_must_agree(monkeypatch):
    profile = browser.home() / "profile"
    profile.mkdir(mode=0o700)
    (profile / "DevToolsActivePort").write_text(f"{PORT + 1}\n/devtools/browser/{INSTANCE}")
    write_json(browser.info_path(), {"managed": 1, "port": PORT, "instance": INSTANCE,
                                     "profile": str(profile), "sandbox": True})
    seen = []
    monkeypatch.setattr(browser._DIRECT, "open", lambda *args, **kwargs: seen.append(args))
    assert browser.status()["running"] is False
    assert seen == []
