"""Opt-in session backup in Linux Secret Service. No file-backed fallback."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from contextlib import contextmanager
from uuid import uuid4

from .core import home, read_json, write_json

MAX_AGE = 24 * 60 * 60
MAX_BYTES = 1024 * 1024


class VaultUnavailable(Exception):
    """No usable keyring. The message is a non-sensitive status label."""


def policy() -> str:
    if os.environ.get("MUSE_KR_CDP_URL", "").strip():
        return "external"
    return "enabled" if os.environ.get("MUSE_KR_SESSION_VAULT") == "1" else "disabled"


@contextmanager
def _collection():
    if not sys.platform.startswith("linux"):
        raise VaultUnavailable("unavailable")
    try:
        from secretstorage import dbus_init, get_collection_by_alias
    except ImportError:
        raise VaultUnavailable("unavailable") from None

    with dbus_init() as connection:
        # Do not create a collection or request an unlock from this program.
        collection = get_collection_by_alias(connection, "default")
        if collection.is_locked():
            raise VaultUnavailable("locked")
        yield collection


def status() -> str:
    mode = policy()
    if mode != "enabled":
        return mode
    try:
        with _collection():
            return "ready"
    except VaultUnavailable as exc:
        return str(exc)
    except Exception:
        # D-Bus and optional backend errors must not start a cleartext fallback.
        return "unavailable"


def _attributes() -> dict[str, str]:
    key = hashlib.sha256(os.fsencode(home().resolve())).hexdigest()
    return {"application": "muse-korea", "purpose": "session-backup-v1", "profile": key}


def generation() -> str:
    marker = read_json(home() / "vault-generation.json", {})
    value = marker.get("generation", "") if isinstance(marker, dict) else ""
    return value if isinstance(value, str) else ""


def ensure_generation() -> str:
    value = generation()
    if not value:
        value = uuid4().hex
        write_json(home() / "vault-generation.json", {"generation": value})
    return value


def invalidate() -> None:
    if policy() != "external":
        write_json(home() / "vault-generation.json", {"generation": uuid4().hex})


def read_cookies() -> list[dict]:
    if policy() != "enabled":
        return []
    try:
        expected = generation()
        if not expected:
            return []
        with _collection() as collection:
            items = list(collection.search_items(_attributes()))
            if len(items) != 1 or items[0].is_locked():
                return []
            raw = items[0].get_secret()
        if len(raw) > MAX_BYTES:
            return []
        snapshot = json.loads(raw)
        age = time.time() - snapshot["saved_at"]
        if not (snapshot["generation"] == expected == generation() and 0 <= age <= MAX_AGE):
            return []
        cookies = snapshot["cookies"]
        if not isinstance(cookies, list):
            return []
        return [c for c in cookies if isinstance(c, dict)
                and all(isinstance(c.get(key), str) for key in ("name", "value", "domain", "path"))
                and (c.get("expires") is None or type(c["expires"]) in (int, float))]
    except Exception:
        # Discard corrupt, inaccessible or ambiguous snapshots without printing any values.
        return []


def write_cookies(cookies: list[dict], expected: str) -> bool:
    if policy() != "enabled":
        return False
    try:
        raw = json.dumps({
            "generation": expected, "saved_at": time.time(), "cookies": cookies,
        }, ensure_ascii=False).encode()
        if not expected or len(raw) > MAX_BYTES or expected != generation():
            return False
        with _collection() as collection:
            if expected != generation():
                return False
            collection.create_item(
                "Muse Korea session backup", _attributes(), raw, replace=True,
            )
        return True
    except Exception:
        return False
