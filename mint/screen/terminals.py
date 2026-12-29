# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Is this app a terminal, and is it asking for a password right now? Mint never types one.

macOS "Secure Input" is on while a password is typed - and all the time for a user who left the terminal's Secure
Keyboard Entry switched on, so then what is on the screen decides.
"""

from __future__ import annotations

import logging
import re

log = logging.getLogger("mint.terminals")

ASKING = ("the terminal is asking for a password, so nothing was typed: ask the user to type it themselves (if it "
          "isn't asking, they can turn off Secure Keyboard Entry in the terminal's menu)")

# outside.py's "apps that run commands", without the script editors: those have no terminal.
_NOT_TERMINALS = re.compile(r"scripteditor|script editor|automator|shortcuts", re.I)
# The setting that keeps Secure Input on all the time, where Mint knows it.
_ALWAYS = {"com.apple.terminal": ("com.apple.Terminal", "SecureKeyboardEntry"),
           "com.googlecode.iterm2": ("com.googlecode.iterm2", "Secure Input")}
# The last line of a screen waiting for a secret: "[sudo] password for alex:", "Enter passphrase for key 'x':".
_PROMPT = re.compile(r"(password|passphrase|passcode|\bpin\b|verification code|\botp\b|token|密码|密碼|パスワード|암호|"
                     r"contraseña|mot de passe|passwort|kennwort|senha|пароль)[^\n]{0,80}[:：]\s*$", re.I)


def _identity(pid: int | None) -> tuple[str, str]:
    from mint.screen import hands
    app = hands.app_of(pid)
    if app is None:
        return "", ""
    name, bundle = getattr(app, "localizedName", None), getattr(app, "bundleIdentifier", None)
    return (str(name() or "") if callable(name) else "", str(bundle() or "") if callable(bundle) else "")


def is_terminal(pid: int | None) -> bool:
    from mint.screen import outside
    try:
        name, bundle = _identity(pid)
    except Exception:
        return False
    if _NOT_TERMINALS.search(bundle) or _NOT_TERMINALS.search(name):
        return False
    return outside._is(name, bundle, outside._COMMANDS, outside._COMMAND_IDS)


def secure_input_on() -> bool:
    from mint.knowledge.teach import _secure_input_on
    return _secure_input_on()


def secure_input_pid() -> int | None:
    """The process that switched Secure Input on, when macOS says."""
    try:
        import Quartz
        session = Quartz.CGSessionCopyCurrentDictionary() or {}
        return int(session.get("kCGSSessionSecureInputPID") or 0) or None
    except Exception:
        return None


def _pref(domain: str, key: str):
    import CoreFoundation as CF
    CF.CFPreferencesAppSynchronize(domain)
    return CF.CFPreferencesCopyAppValue(key, domain)


def _always_on(bundle: str) -> bool | None:
    """Is Secure Keyboard Entry left on? None: can't tell."""
    known = _ALWAYS.get(bundle.lower())
    if known is None:
        return None
    try:
        value = _pref(*known)
    except Exception:
        return None
    if value is None:                  # Terminal writes it only once it has been switched on
        return False if bundle.lower() == "com.apple.terminal" else None
    return bool(value)


def _shows_prompt(pid: int) -> bool | None:
    """Does the terminal's last line ask for a secret? None: its text can't be read."""
    try:
        from mint.screen import axkit
        focused = axkit.focused_element(pid)
        value = axkit.attr(focused, "AXValue") if focused is not None else None
    except Exception:
        return None
    if not isinstance(value, str) or not value.strip():
        return None
    return bool(_PROMPT.search(value[-2000:].rstrip().rsplit("\n", 1)[-1]))


def asking_password(pid: int | None) -> bool:
    """Is app `pid` a terminal that is waiting for a password now? Ask with it in front: a terminal switches
    Secure Input off while it is behind."""
    try:
        if not pid or not is_terminal(pid) or not secure_input_on():
            return False
        ours = secure_input_pid() in (None, pid)          # not another app's password field or stuck Secure Input
        always = _always_on(_identity(pid)[1])
        if ours and always is False:
            return True
        prompt = _shows_prompt(pid)
        if prompt is not None:
            return prompt
        return ours and always is None
    except Exception:
        log.debug("password prompt", exc_info=True)
        return False
