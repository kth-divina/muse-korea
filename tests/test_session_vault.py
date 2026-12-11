"""Session storage security, using dummy cookies only."""
import json
import os
import subprocess
import sys
from dataclasses import replace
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
    assert flow.save_state(CookieContext([DUMMY]), services.load()["naver"]) == 0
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
    registry = services.load()
    not_registered = {**DUMMY, "domain": ".example.org"}
    assert flow.save_state(CookieContext([DUMMY, not_registered]), registry["naver"]) == 1
    assert len(collection.items) == 1
    for item in (tmp_path / "muse").rglob("*"):
        if item.is_file():
            assert DUMMY["value"].encode() not in item.read_bytes()
    restarted = CookieContext()
    assert flow.restore_state(restarted) == 1
    assert restarted.cookies() == [DUMMY]


def test_external_browser_never_reads_or_writes_local_vault(collection, monkeypatch):
    registry = services.load()
    assert flow.save_state(CookieContext([DUMMY]), registry["naver"]) == 1
    before = collection.items.copy()
    monkeypatch.setenv("MUSE_KR_CDP_URL", "http://127.0.0.1:23456")
    assert flow.save_state(CookieContext(), registry["naver"]) == 0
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
    assert flow.save_state(CookieContext([DUMMY]), services.load()["naver"]) == 0
    assert not (home() / "state.json").exists()
    assert vault.status() == "unavailable"


def test_logout_during_vault_unavailability_cannot_restore_old_backup(collection, monkeypatch):
    from muse_korea import vault

    registry = services.load()
    ctx = CookieContext([DUMMY])
    assert flow.save_state(ctx, registry["naver"]) == 1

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

    assert flow.save_state(CookieContext([DUMMY]), services.load()["naver"]) == 1
    now = vault.time.time()
    monkeypatch.setattr(vault.time, "time", lambda: now + vault.MAX_AGE + 1)
    assert flow.restore_state(CookieContext()) == 0


def test_missing_generation_marker_does_not_revive_snapshot(collection):
    registry = services.load()
    assert flow.save_state(CookieContext([DUMMY]), registry["naver"]) == 1
    marker = home() / "vault-revocations-v2.json"
    marker.unlink(missing_ok=True)
    assert flow.restore_state(CookieContext()) == 0


def test_opt_in_does_not_migrate_legacy_plaintext(collection):
    legacy = home() / "state.json"
    legacy.write_text(json.dumps({"cookies": [DUMMY]}))
    assert flow.restore_state(CookieContext()) == 0
    assert not collection.items


def test_service_verification_does_not_refresh_another_services_backup(collection, monkeypatch):
    from muse_korea import vault

    registry = services.load()
    kakao_cookie = {**DUMMY, "name": "kakao-fixture", "domain": ".kakao.com"}
    context = CookieContext([DUMMY, kakao_cookie])
    tick = [100_000]
    monkeypatch.setattr(vault.time, "time", lambda: tick[0])
    monkeypatch.setattr(flow, "probe", lambda *_: (True, ""))
    assert flow.observe(context, registry["kakao"], save_verified=True).saved == 1
    original = next(iter(collection.items.values())).secret
    tick[0] += vault.MAX_AGE + 1
    assert flow.observe(context, registry["naver"], save_verified=True).saved == 1
    assert len(collection.items) == 2
    assert original in [item.secret for item in collection.items.values()]
    restored = CookieContext()
    assert flow.restore_state(restored) == 1
    assert restored.cookies() == [DUMMY]


def test_single_locked_keyring_item_can_retry_without_replacing_other_cookies(collection, monkeypatch):
    registry = services.load()
    kakao = {**DUMMY, "name": "kakao-fixture", "domain": ".kakao.com"}
    context = CookieContext([DUMMY, kakao])
    assert flow.save_state(context, registry["naver"]) == 1
    assert flow.save_state(context, registry["kakao"]) == 1
    locked = next(item for attributes, item in collection.items.items() if ("service", "kakao") in attributes)
    monkeypatch.setattr(locked, "is_locked", lambda: True)
    restarted = CookieContext()
    assert flow.restore_browser(restarted, started=True, instance="locked-case") == "restore_incomplete"
    assert restarted.cookies() == [DUMMY]
    assert flow.seen_browser() is None
    monkeypatch.setattr(locked, "is_locked", lambda: False)
    assert flow.restore_browser(restarted, started=False, instance="locked-case") == "ok"
    assert restarted.cookies() == [DUMMY, kakao]


def test_logout_invalidates_alias_but_leaves_unrelated_backup(collection):
    registry = services.load()
    catch_cookie = {**DUMMY, "name": "catch-fixture", "domain": ".catchtable.co.kr"}
    context = CookieContext([DUMMY, catch_cookie])
    assert flow.save_state(context, registry["naver"]) == 1
    assert flow.save_state(context, registry["catchtable-naver"]) == 1
    flow.logout(context, registry["catchtable"], [registry["naver"], registry["catchtable"]])
    assert context.cookies() == [DUMMY]
    restarted = CookieContext()
    assert flow.restore_state(restarted) == 1
    assert restarted.cookies() == [DUMMY]


def test_modified_service_cookie_scope_cannot_restore_old_snapshot(collection, monkeypatch):
    registry = services.load()
    assert flow.save_state(CookieContext([DUMMY]), registry["naver"]) == 1
    registry["naver"] = replace(registry["naver"], domains=["naver.com", "example.invalid"])
    monkeypatch.setattr(services, "load", lambda: registry)
    assert flow.restore_state(CookieContext()) == 0


def test_vault_holds_same_lock_for_restore_and_logout(collection):
    from muse_korea.locking import LockUnavailable, profile_lock

    registry = services.load()

    class LockAwareContext(CookieContext):
        def add_cookies(self, cookies):
            with pytest.raises(LockUnavailable):
                with profile_lock("session-vault", timeout=0):
                    pytest.fail("restore did not hold the lock during cookie import")
            super().add_cookies(cookies)

        def clear_cookies(self, *, domain):
            with pytest.raises(LockUnavailable):
                with profile_lock("session-vault", timeout=0):
                    pytest.fail("logout did not hold the lock during cookie removal")
            super().clear_cookies(domain=domain)

    assert flow.save_state(CookieContext([DUMMY]), registry["naver"]) == 1
    restarted = LockAwareContext()
    assert flow.restore_state(restarted) == 1
    flow.logout(restarted, registry["naver"], registry.values())
    assert not restarted.cookies()


def test_profile_lock_is_exclusive_across_processes():
    from muse_korea.locking import LockUnavailable, profile_lock

    handler = """
import sys
from muse_korea.locking import profile_lock
with profile_lock('session-vault', timeout=0):
    print('ready', flush=True)
    sys.stdin.read(1)
"""
    with subprocess.Popen([sys.executable, "-c", handler], env=os.environ.copy(),
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
        try:
            assert child.stdout.readline() == "ready\n"
            with pytest.raises(LockUnavailable):
                with profile_lock("session-vault", timeout=0):
                    pytest.fail("separate process acquired the already-held lock")
            with profile_lock("other-operation", timeout=0):
                pass
        finally:
            child.communicate(input="x", timeout=5)
        assert child.returncode == 0
    with profile_lock("session-vault", timeout=0):
        pass


def test_partitioned_cookies_are_not_backed_up_as_regular_cookies(collection):
    registry = services.load()
    partitioned = {**DUMMY, "partitionKey": "https://example.invalid"}
    assert flow.save_state(CookieContext([partitioned]), registry["naver"]) == 0
    assert not collection.items
