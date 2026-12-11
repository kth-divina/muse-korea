"""Session storage security, using dummy cookies only."""
import json
from contextlib import contextmanager

import pytest

from muse_korea import cli, flow, services
from muse_korea.browser import launch_args
from muse_korea.core import home

DUMMY = {
    "name": "dummy-test-only",
    "value": "not-a-real-token",
    "domain": ".naver.com",
    "path": "/",
}


@pytest.fixture(autouse=True)
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("MUSE_KR_HOME", str(tmp_path / "muse"))
    monkeypatch.delenv("MUSE_KR_CDP_URL", raising=False)
    monkeypatch.delenv("MUSE_KR_SESSION_VAULT", raising=False)


class CookieContext:
    def __init__(self, cookies=()):
        self.records = list(cookies)

    def cookies(self):
        return self.records.copy()

    def add_cookies(self, cookies):
        self.records.extend(cookies)

    def clear_cookies(self, *, domain):
        self.records = [item for item in self.records if item["domain"] != domain]


def test_opt_in_missing_never_writes_session_backup(tmp_path):
    assert flow.save_state(CookieContext([DUMMY]), services.load().values()) == 0
    assert not any(item.is_file() for item in (tmp_path / "muse").rglob("*"))


def test_legacy_plaintext_is_not_restored():
    legacy = home() / "state.json"
    payload = json.dumps({"cookies": [DUMMY]})
    legacy.write_text(payload)
    context = CookieContext()
    assert flow.restore_state(context) == 0
    assert context.cookies() == []
    assert legacy.read_text() == payload  # no silent migration or deletion


def test_cookie_export_no_longer_available():
    parser = cli.build_parser()
    for command in ("cookies", "cookies-import"):
        with pytest.raises(SystemExit):
            parser.parse_args([command, "unused"])


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_browser_no_longer_forces_weakened_password_storage(tmp_path, monkeypatch, platform):
    monkeypatch.setattr("muse_korea.browser.sys.platform", platform)
    args = launch_args("chrome", tmp_path, headless=False)
    assert "--password-store=basic" not in args
    assert "--use-mock-keychain" not in args


class Item:
    def __init__(self, secret):
        self.secret = secret

    def is_locked(self):
        return False

    def get_secret(self):
        return self.secret


class Collection:
    def __init__(self):
        self.items = {}

    def search_items(self, attributes):
        key = tuple(sorted(attributes.items()))
        return [self.items[key]] if key in self.items else []

    def create_item(self, label, attributes, secret, *, replace):
        assert replace is True
        self.items[tuple(sorted(attributes.items()))] = Item(secret)


@pytest.fixture
def collection(monkeypatch):
    from muse_korea import vault

    fake = Collection()

    @contextmanager
    def opened():
        yield fake

    monkeypatch.setenv("MUSE_KR_SESSION_VAULT", "1")
    monkeypatch.setattr(vault, "_collection", opened)
    return fake


def test_enabled_round_trip_uses_only_the_keyring(collection, tmp_path):
    registry = list(services.load().values())
    not_registered = {**DUMMY, "domain": ".example.org"}
    assert flow.save_state(CookieContext([DUMMY, not_registered]), registry) == 1
    assert len(collection.items) == 1
    for item in (tmp_path / "muse").rglob("*"):
        if item.is_file():
            assert DUMMY["value"].encode() not in item.read_bytes()
    restarted = CookieContext()
    assert flow.restore_state(restarted) == 1
    assert restarted.cookies() == [DUMMY]


def test_external_browser_never_reads_or_writes_local_vault(collection, monkeypatch):
    registry = list(services.load().values())
    assert flow.save_state(CookieContext([DUMMY]), registry) == 1
    before = collection.items.copy()
    monkeypatch.setenv("MUSE_KR_CDP_URL", "http://127.0.0.1:23456")
    assert flow.save_state(CookieContext(), registry) == 0
    context = CookieContext()
    assert flow.restore_state(context) == 0
    assert context.cookies() == []
    assert collection.items == before


def test_missing_vault_does_not_create_plaintext_backup(monkeypatch, collection):
    from muse_korea import vault

    @contextmanager
    def unavailable():
        raise vault.VaultUnavailable("unavailable")
        yield

    monkeypatch.setattr(vault, "_collection", unavailable)
    assert flow.save_state(CookieContext([DUMMY]), services.load().values()) == 0
    assert not (home() / "state.json").exists()
    assert vault.status() == "unavailable"


def test_logout_during_vault_unavailability_cannot_restore_old_backup(collection, monkeypatch):
    from muse_korea import vault

    registry = services.load()
    ctx = CookieContext([DUMMY])
    assert flow.save_state(ctx, registry.values()) == 1

    @contextmanager
    def locked():
        raise vault.VaultUnavailable("locked")
        yield

    with monkeypatch.context() as locked_env:
        locked_env.setattr(vault, "_collection", locked)
        flow.logout(ctx, registry["naver"], registry.values())
        assert ctx.cookies() == []
    assert flow.restore_state(CookieContext()) == 0


def test_expired_vault_snapshot_is_not_restored(collection, monkeypatch):
    from muse_korea import vault

    assert flow.save_state(CookieContext([DUMMY]), services.load().values()) == 1
    now = vault.time.time()
    monkeypatch.setattr(vault.time, "time", lambda: now + vault.MAX_AGE + 1)
    assert flow.restore_state(CookieContext()) == 0


def test_missing_generation_marker_does_not_revive_snapshot(collection):
    registry = services.load()
    assert flow.save_state(CookieContext([DUMMY]), registry.values()) == 1
    marker = home() / "vault-generation.json"
    marker.unlink(missing_ok=True)
    assert flow.restore_state(CookieContext()) == 0


def test_opt_in_does_not_migrate_legacy_plaintext(collection):
    legacy = home() / "state.json"
    legacy.write_text(json.dumps({"cookies": [DUMMY]}))
    assert flow.restore_state(CookieContext()) == 0
    assert not collection.items
