"""Opt-in session backup in Linux Secret Service. No file-backed fallback."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from urllib.parse import urlsplit
from uuid import uuid4

from .core import home, valid_event_service, write_json
from .services import Service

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


def _domains(service: Service) -> tuple[str, ...]:
    if not isinstance(service.domains, list):
        return ()
    domains = tuple(sorted({
        domain.lstrip(".").lower()
        for domain in service.domains
        if isinstance(domain, str) and re.fullmatch(r"\.?[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", domain)
    }))
    return domains if len(domains) == len(service.domains) else ()


def _scope(service: Service) -> tuple[str, ...]:
    return _domains(service) if valid_event_service(service.name) and service.name != "custom" else ()


def _overlap(left: str, right: str) -> bool:
    return left == right or left.endswith("." + right) or right.endswith("." + left)


def scope_overlaps(left: Service, right: Service) -> bool:
    return any(_overlap(a, b) for a in _domains(left) for b in _domains(right))


def _attributes(service: Service) -> dict[str, str]:
    key = hashlib.sha256(os.fsencode(home().resolve())).hexdigest()
    # An altered registration must not extend access to an old snapshot.
    registration = json.dumps([
        _scope(service), urlsplit(service.login_url).netloc, urlsplit(service.check_url).netloc,
    ], separators=(",", ":"))
    return {"application": "muse-korea", "purpose": "session-backup-v2", "profile": key,
            "service": service.name, "scope": hashlib.sha256(registration.encode()).hexdigest()}


def _marker_path():
    return home() / "vault-revocations-v2.json"


def _marker(*, create: bool) -> dict | None:
    path = _marker_path()
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        value = json.loads(raw) if len(raw) <= MAX_BYTES else None
        if isinstance(value, dict) and isinstance(value.get("epoch"), str) and value["epoch"]:
            revocations = value.get("domains")
            if isinstance(revocations, dict) and all(isinstance(token, str) for token in revocations.values()):
                return value
    except FileNotFoundError:
        if not create:
            return None
        value = {"epoch": uuid4().hex, "domains": {}}
        write_json(path, value)
        return value
    except (ValueError, OSError):
        pass
    raise VaultUnavailable("unavailable")


def _stamp(marker: dict, scope: tuple[str, ...]) -> str:
    applicable = {
        domain: token for domain, token in marker["domains"].items()
        if any(_overlap(domain, owned) for owned in scope)
    }
    raw = json.dumps([marker["epoch"], applicable], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def revocation_token(service: Service) -> tuple[tuple[str, str], ...]:
    """Read this cookie scope's logout revision without creating a marker."""
    marker = _marker(create=False)
    if marker is None:
        return ()
    scope = _domains(service)
    return tuple(sorted((domain, token) for domain, token in marker["domains"].items()
                        if any(_overlap(domain, owned) for owned in scope)))


def invalidate(service: Service) -> None:
    """Revoke overlapping cookie scopes, even when the keyring is locked.

    The caller must hold the profile's session transaction lock.
    """
    scope = _domains(service)
    if not scope or policy() == "external":
        raise VaultUnavailable("unavailable")
    marker = _marker(create=True)
    assert marker is not None
    token = uuid4().hex
    for domain in scope:
        marker["domains"][domain] = token
    write_json(_marker_path(), marker)


def _service_cookies(cookies, scope: tuple[str, ...]) -> list[dict]:
    if not isinstance(cookies, list):
        return []
    out = []
    for cookie in cookies:
        if not isinstance(cookie, dict) or cookie.get("partitionKey") is not None:
            continue  # Never turn a partition-bound cookie into a global one.
        if not all(isinstance(cookie.get(key), str) for key in ("name", "value", "domain", "path")):
            continue
        domain = cookie["domain"].lstrip(".").lower()
        if not any(domain == owned or domain.endswith("." + owned) for owned in scope):
            continue
        if cookie.get("expires") is None or type(cookie["expires"]) in (int, float):
            out.append(cookie)
    return out


@dataclass(frozen=True)
class VaultRead:
    cookies: list[dict]
    unread_snapshots: int = 0


def read_cookies(services) -> VaultRead:
    """Read each registered service's independent, current snapshot under the profile lock."""
    if policy() != "enabled":
        return VaultRead([])
    marker = _marker(create=False)
    if marker is None:
        return VaultRead([])
    collected = {}
    unread = 0
    try:
        with _collection() as collection:
            for service in services:
                scope = _scope(service)
                if not scope:
                    continue
                try:
                    items = list(collection.search_items(_attributes(service)))
                    if not items:
                        continue
                    if len(items) != 1 or items[0].is_locked():
                        unread += 1
                        continue
                    raw = items[0].get_secret()
                    if len(raw) > MAX_BYTES:
                        unread += 1
                        continue
                    snapshot = json.loads(raw)
                    saved_at = snapshot["saved_at"]
                    if type(saved_at) not in (int, float):
                        unread += 1
                        continue
                    if not 0 <= time.time() - saved_at <= MAX_AGE:
                        continue
                    if snapshot["stamp"] != _stamp(marker, scope):
                        continue
                    cookies = snapshot["cookies"]
                    safe = _service_cookies(cookies, scope)
                    if not isinstance(cookies, list) or len(safe) != len(cookies):
                        unread += 1
                    for cookie in safe:
                        key = (cookie["name"], cookie["domain"], cookie["path"])
                        if key not in collected or collected[key][0] < saved_at:
                            collected[key] = (saved_at, cookie)
                except Exception:
                    # An unreadable service cannot make other valid snapshots disappear.
                    unread += 1
    except VaultUnavailable:
        raise
    except Exception:
        raise VaultUnavailable("unavailable") from None
    return VaultRead([cookie for _, cookie in collected.values()], unread)


def write_cookies(service: Service, cookies: list[dict]) -> int:
    """Replace only this verified service's snapshot, under the profile lock."""
    if policy() != "enabled":
        return 0
    scope = _scope(service)
    cookies = _service_cookies(cookies, scope)
    if not cookies:
        return 0
    try:
        marker = _marker(create=True)
        assert marker is not None
        raw = json.dumps({
            "stamp": _stamp(marker, scope), "saved_at": time.time(), "cookies": cookies,
        }, ensure_ascii=False).encode()
        if len(raw) > MAX_BYTES:
            return 0
        with _collection() as collection:
            collection.create_item(
                "Muse Korea service session backup", _attributes(service), raw, replace=True,
            )
        return len(cookies)
    except Exception:
        return 0
