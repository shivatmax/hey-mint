# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Where connector sign-ins are kept: one encrypted file, its key in the macOS Keychain.

Tokens are too long for a Keychain password typed through `security` (it keeps 128 characters), so the Keychain
holds a random key (Fernet, 44 characters; `security` makes the item, so reading it back asks nobody, as in
email_remote) and ~/Library/Application Support/Mint/connections/vault.bin (mode 600) holds every connector's
tokens encrypted with it. Without the key the file is unreadable; without the file there is nothing to read.

    slot("linear").get() / .put(dict) / .drop()
    secrets(id) / set_secret(id, field, value)    what the user pasted (a client secret, an API key)

Nothing from here is ever logged or put in the trace, the prompt or memory.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
import time
from pathlib import Path

log = logging.getLogger("mint.core.vault")

SUPPORT = Path.home() / "Library" / "Application Support" / "Mint"
DIR = SUPPORT / "connections"
FILE = DIR / "vault.bin"
KEYCHAIN = "Hey Mint connectors"
ACCOUNT = "vault-key"

_lock = threading.RLock()
_cache: dict | None = None
_cache_at = 0
_key_cache: bytes | None = None


class VaultError(RuntimeError):
    """The vault can't be read or written right now (the Keychain is locked or didn't answer)."""


def _fernet():
    global _key_cache
    try:
        from cryptography.fernet import Fernet
    except ImportError as error:              # the bundle always has it (google-auth needs it)
        raise VaultError("the encryption library is missing") from error
    if _key_cache is None:
        key = _keychain_get()                    # raises VaultError when the Keychain didn't answer
        if not key:
            if FILE.exists():
                # The key is really gone (deleted in Keychain Access): the file can never be opened again. Keep it
                # aside rather than overwrite it, and start a new vault.
                lost = FILE.with_name(f"vault.lost-{time.strftime('%Y%m%d-%H%M%S')}.bin")
                try:
                    os.replace(FILE, lost)
                except OSError as error:
                    raise VaultError(f"couldn't set the old vault aside ({error.strerror})") from None
                log.warning("the connector vault's Keychain key is gone; kept the old file as %s", lost.name)
            key = Fernet.generate_key().decode()
            if not _keychain_set(key):
                raise VaultError("couldn't save the key in the Keychain")
        _key_cache = key.encode()
    try:
        return Fernet(_key_cache)
    except ValueError:                           # a damaged Keychain item: say so; never touch the file over it
        _key_cache = None
        raise VaultError("the Keychain's key for connectors is damaged") from None


NOT_FOUND = 44                                   # `security`: "The specified item could not be found"


def _keychain_get() -> str:
    """The key; '' only when the Keychain says there is none. A locked Keychain, a refused prompt or a timeout
    raises VaultError - never treated as "no key", which would replace the real one and lose every sign-in."""
    try:
        done = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN, "-a", ACCOUNT, "-w"],
                              capture_output=True, text=True, timeout=10)
    except Exception as error:
        raise VaultError(f"the Keychain didn't answer ({error.__class__.__name__})") from None
    if done.returncode == 0:
        value = done.stdout.strip()
        if not value:                            # an item with nothing in it is a hiccup, not "no key"
            raise VaultError("the Keychain answered without the key")
        return value
    if done.returncode == NOT_FOUND:
        return ""
    raise VaultError("the Keychain didn't answer (is it locked?)")


def _keychain_set(value: str) -> bool:
    try:
        done = subprocess.run(["security", "add-generic-password", "-U", "-s", KEYCHAIN, "-a", ACCOUNT, "-w"],
                              input=f"{value}\n{value}\n", capture_output=True, text=True, timeout=10)
    except Exception:
        return False
    return done.returncode == 0


def _mtime() -> float:
    try:
        return FILE.stat().st_mtime_ns
    except OSError:
        return 0


def _load() -> dict:
    global _cache, _cache_at
    if _cache is not None and _mtime() == _cache_at:
        return _cache                            # another Mint process (the CLI) wrote it: read it again
    _cache = None                                # until this read succeeds, nothing cached counts as current
    stamp = _mtime()
    data = _read()
    _cache, _cache_at = data, stamp
    return _cache


def _read() -> dict:
    if not FILE.exists():
        return {}
    fernet = _fernet()                           # may move a key-less file aside
    if not FILE.exists():
        return {}
    try:
        blob = FILE.read_bytes()
    except OSError as error:                     # a hiccup reading it: never a reason to set the vault aside
        raise VaultError(f"couldn't read the connector vault ({error.__class__.__name__})") from None
    from cryptography.fernet import InvalidToken
    try:
        data = json.loads(fernet.decrypt(blob).decode())
        return data if isinstance(data, dict) else {}
    except (InvalidToken, ValueError):
        # A key that doesn't open the file (damaged, or from another Mac): keep it aside, never overwrite it.
        bad = FILE.with_name(f"vault.unreadable-{time.strftime('%Y%m%d-%H%M%S')}.bin")
        try:
            os.replace(FILE, bad)
        except OSError as error:
            raise VaultError(f"couldn't set the unreadable vault aside ({error.strerror})") from None
        log.warning("the connector vault couldn't be opened; kept it as %s and started a new one", bad.name)
        return {}


def _save(data: dict) -> None:
    global _cache_at
    blob = _fernet().encrypt(json.dumps(data, separators=(",", ":")).encode())
    tmp = FILE.with_suffix(f".{os.getpid()}.tmp")
    try:
        DIR.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(DIR, 0o700)
        except OSError:
            pass
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
        os.replace(tmp, FILE)
    except OSError as error:                     # a full disk, a permission: nothing half-written stays
        try:
            tmp.unlink()
        except OSError:
            pass
        raise VaultError(f"couldn't save the connector vault ({error.strerror or error})") from None
    _cache_at = _mtime()


class _FileLock:
    """Read-modify-write of the vault is one step across processes (the app and a CLI run)."""

    def __enter__(self):
        import fcntl
        try:
            DIR.mkdir(parents=True, exist_ok=True)
            self.fd = os.open(DIR / ".lock", os.O_RDWR | os.O_CREAT, 0o600)
        except OSError as error:
            raise VaultError(f"couldn't open the connector vault ({error.strerror})") from None
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX)
        except OSError as error:
            os.close(self.fd)
            raise VaultError(f"couldn't lock the connector vault ({error.strerror})") from None
        return self

    def __exit__(self, *exc):
        import fcntl
        fcntl.flock(self.fd, fcntl.LOCK_UN)
        os.close(self.fd)


class Slot:
    """One connector's sign-in (the `store` of mcp_client.OAuth)."""

    def __init__(self, cid: str, part: str = "auth"):
        self.cid, self.part = cid, part

    def get(self) -> dict:
        with _lock:
            return dict((_load().get(self.cid) or {}).get(self.part) or {})

    def put(self, value: dict) -> None:
        with _lock, _FileLock():
            self._put(value)

    def drop(self) -> None:
        with _lock, _FileLock():
            self._drop()

    def _put(self, value: dict) -> None:            # callers hold _lock and the file lock
        data = dict(_load())
        entry = dict(data.get(self.cid) or {})
        entry[self.part] = value
        data[self.cid] = entry
        _save(data)
        _set_cache(data)

    def _drop(self) -> None:
        data = dict(_load())
        entry = dict(data.get(self.cid) or {})
        entry.pop(self.part, None)
        if entry:
            data[self.cid] = entry
        else:
            data.pop(self.cid, None)
        _save(data)
        _set_cache(data)


def _set_cache(data: dict) -> None:
    global _cache, _cache_at
    _cache, _cache_at = data, _mtime()


def slot(cid: str) -> Slot:
    return Slot(cid, "auth")


def secrets(cid: str) -> dict:
    """What the user pasted for this connector: client_id, client_secret, token..."""
    return Slot(cid, "pasted").get()


def set_secret(cid: str, field: str, value: str) -> None:
    s = Slot(cid, "pasted")
    with _lock, _FileLock():                     # read-modify-write in one step: no pasted field is lost
        current = s.get()
        if value:
            current[field] = value
        else:
            current.pop(field, None)
        if current:
            s._put(current)
        else:
            s._drop()


def forget(cid: str) -> None:
    """Everything kept for this connector."""
    with _lock, _FileLock():
        data = dict(_load())
        if data.pop(cid, None) is not None:
            _save(data)
            _set_cache(data)


def known() -> list[str]:
    with _lock:
        try:
            return sorted(_load())
        except VaultError:
            return []


def available() -> bool:
    """The vault can be read now (for status lines that must not fail)."""
    try:
        with _lock:
            _load()
        return True
    except VaultError:
        return False


def reset_cache() -> None:
    """Tests (and after the file changed outside)."""
    global _cache, _key_cache, _cache_at
    with _lock:
        _cache, _key_cache, _cache_at = None, None, 0
