# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What Mint never touches, in one light module (no AppKit, no Gemini): private folders and credential files, the
password-field check, and the pattern for a password or key in text. harness_tools, skillbook, clip_tools and Mint Lite
(whose clipboard window saves and pastes without loading the tools) all use these."""

from __future__ import annotations

import re
from pathlib import Path

HOME = Path.home()
_ROOTS = (HOME, Path("/tmp"), Path("/private/tmp"), Path("/Volumes"))


def _short(path: Path) -> str:
    text = str(path)
    return "~" + text[len(str(HOME)):] if text.startswith(str(HOME)) else text


_SECRET_DIRS = (".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", ".password-store", ".config/gh",
                ".config/gcloud", "Library/Keychains", "Library/Cookies", "Library/Messages", "Library/Mail",
                "Library/Safari", "Library/Application Support/Google/Chrome", "Library/Application Support/Firefox",
                "Library/Application Support/BraveSoftware", "Library/Application Support/Arc",
                "Library/Application Support/Microsoft Edge", "Library/Application Support/com.apple.TCC",
                "Library/Group Containers", "Library/Containers/com.apple.mail",
                "Library/Application Support/AddressBook", "Library/Accounts")
_SECRET_NAMES = re.compile(
    r"^(\.env(\..+)?|.*\.pem|.*\.key|.*\.p12|.*\.pfx|.*\.keychain(-db)?|.*\.kdbx|id_(rsa|dsa|ecdsa|ed25519)(\.pub)?|"
    r"\.netrc|\.npmrc|\.pypirc|\.git-credentials|credentials(\.json)?|secrets?\.(json|ya?ml|toml|txt)|"
    r"service[-_]account.*\.json|bank\.json|voiceprint\.json)$", re.I)

SECRET_RE = re.compile(
    r"(pass(word|code)?\s*[:=]|api[_ -]?key\s*[:=]|secret\s*[:=]|token\s*[:=]|\bsk-[A-Za-z0-9]{12,}"
    r"|\bAIza[0-9A-Za-z_\-]{20,}|\bapikey_[0-9a-f]{16,}|\bAQ\.[A-Za-z0-9_\-]{20,}|\b(?:\d[ -]?){13,19}\b)",
    re.IGNORECASE)


def has_secret(text: str) -> bool:
    """Skills and memories are plain files: never let a password or key in."""
    return bool(SECRET_RE.search(text or ""))


def _password_field() -> bool:
    try:
        from mint.screen.axkit import attr, focused_element
        element = focused_element()          # the front app's; never Mint's own (read in process)
        return element is not None and attr(element, "AXSubrole") == "AXSecureTextField"
    except Exception:
        return False



def _blocked(path: Path, write: bool = False) -> str:
    """Why `path` is off limits, or ''."""
    try:
        real = path.resolve()
    except Exception:
        real = path
    if not any(real == root or root in real.parents for root in _ROOTS):
        return f"{_short(real)} is outside the home folder; Mint only works with files in the home folder."
    relative = str(real)[len(str(HOME)) + 1:] if HOME in real.parents else ""
    for secret in _SECRET_DIRS:
        if relative == secret or relative.startswith(secret + "/"):
            return f"{_short(real)} holds private keys, passwords or app data; Mint does not open it."
    if _SECRET_NAMES.match(real.name):
        return f"{real.name} looks like a key, password or credentials file; Mint does not open it."
    if write and relative:
        parts = relative.split("/")
        icloud = relative.startswith("Library/Mobile Documents/")
        if (parts[0] == "Library" and not icloud) or any(p.startswith(".") for p in parts[:-1]) \
                or (len(parts) == 1 and parts[0].startswith(".")):
            return (f"{_short(real)} is a system or hidden location; Mint only writes to normal folders "
                    "(Desktop, Documents, Downloads, projects...).")
    return ""
