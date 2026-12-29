# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What Mint keeps out of on the screen, whoever asked for the job.

* Password apps: their windows are left out of every picture that goes to a model, and their text is not read out.
* The questions macOS itself puts to the user (may this app use the camera? an administrator's password?): only the
  user answers those. A model that sees one in its way would click Allow.
* The switches under Privacy & Security, and commands in a terminal that delete or change the system: these can be
  done, with the user's OK for that very step.
"""

from __future__ import annotations

import logging
import re

from mint.screen import outside

log = logging.getLogger("mint.screen.keep_out")

LEFT_OUT = "A password app is open; its window is left out of this picture."
NOT_READ = "I don't look into password apps, so nothing in them reaches an AI. Do that part yourself."
THEIR_ANSWER = ("macOS itself is asking the user something there (a permission or their password): only they answer that. "
                "Use ask to tell them what it wants")

# The processes that draw macOS's own questions (the same names in every language).
_ASKERS = {"usernotificationcenter", "coreservicesuiagent", "securityagent", "universalaccessauthwarn", "corelocationagent",
           "coreautha", "localauthenticationremoteservice", "authorizationhost"}
# Panes of System Settings that decide what apps may see and do. ("Accessibility" is also the pane with zoom and
# contrast, but its switches are a page further in, under names of their own.)
_PRIVACY_PANES = re.compile(
    r"\W*(privacy (&|and) security|accessibility|full disk access|input monitoring|screen (&|and) system audio recording|"
    r"screen recording|camera|microphone|location services|automation|app management|files (&|and) folders|developer tools|"
    r"local network|remote desktop|contacts|calendars?|reminders|photos|media (&|and) apple music|speech recognition|"
    r"homekit|filevault|lockdown mode)\W*", re.I)
_VIA = r"(?<!\|)\|(?!\|)&?\s*(?:(?:[\w./-]*/)?(?:sudo|env|nohup|exec|command)\s+(?:-[ugC]\s+\S+\s+|-(?![ugC]\s)\S+\s+|\w+=\S*\s+)*)*(?:\S*/)?"
_PIPED = re.compile(_VIA + r"(?:ba|z|da|fi|k|c)?sh\b|\b(?:ba|z)?sh\s+(?:-c\s+)?[\"']?(?:<\(|\$\()\s*(?:curl|wget)", re.I)
_PIPED_CODE = re.compile(_VIA + r"(python[\d.]*|perl[\d.]*|ruby[\d.]*|osascript|node)(?![\w.-])((?:\"[^\"]*\"|'[^']*'|\d?>&\d|&>|[^;|&\n])*)", re.I)
_REDIRECT = re.compile(r"(?:\d|&)?>>?\s*(?:&\d|\S+)")
_OWN_CODE = {"python": r"-[a-zA-Z]*[cm]", "node": r"-[a-z]*[ep]|-v$|--(?:eval|print)", "osascript": r"-e"}      # (perl and ruby: -e, -ne, -pe)
_TAKES_A_WORD = {"python": ("-W", "-X"), "osascript": ("-l",), "node": ("-r", "--require"), "ruby": ("-r", "-I"), "perl": ("-I",)}
_PROMPT = re.compile(r"^.*?(?:[%$#❯➜»]|(?<=~)>|(?<=\w)>)\s+")
_apps: dict[tuple[int, str], bool] = {}          # (pid, name) -> is it a password app


def _private_pid(pid: int, name: str) -> bool:
    key = (int(pid or 0), str(name or ""))
    if key not in _apps:
        bundle = ""
        try:
            from mint.screen import hands
            app = hands.app_of(key[0])
            bundle = str(app.bundleIdentifier() or "") if app is not None else ""
        except Exception:
            log.debug("whose window", exc_info=True)
        if len(_apps) > 500:
            _apps.clear()
        _apps[key] = outside.private(key[1], bundle)
    return _apps[key]


def private_pid(pid: int | None) -> bool:
    """Is this running app a password app?"""
    from mint.screen import hands
    app = hands.app_of(pid)
    try:
        return app is not None and outside.private(str(app.localizedName() or ""), str(app.bundleIdentifier() or ""))
    except Exception:
        return False


def private_windows(rows: list) -> set[int]:
    """The numbers of the password apps' windows among the window server's `rows`."""
    return {int(r.get("kCGWindowNumber", 0)) for r in rows
            if _private_pid(int(r.get("kCGWindowOwnerPID", 0) or 0), str(r.get("kCGWindowOwnerName") or ""))}


def front_private() -> bool:
    try:
        from mint.screen import hands
        return private_pid(hands.front_pid())
    except Exception:
        return False


def _on_screen() -> list:
    import Quartz
    return list(Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID) or [])


def asker(process: str) -> bool:
    return str(process or "").replace(" ", "").lower() in _ASKERS


def _asks(row: dict) -> bool:
    b = row.get("kCGWindowBounds") or {}
    return asker(row.get("kCGWindowOwnerName")) \
        and float(row.get("kCGWindowAlpha", 1) or 0) > 0 and min(b.get("Width", 0), b.get("Height", 0)) > 40


def macos_asks(x: float | None = None, y: float | None = None) -> bool:
    """Is one of macOS's own questions at this screen point (without a point: anywhere on the screen)?"""
    try:
        for row in _on_screen():
            if not _asks(row):
                continue
            b = row.get("kCGWindowBounds") or {}
            if x is None or (b.get("X", 0) <= x <= b.get("X", 0) + b.get("Width", 0)
                             and b.get("Y", 0) <= y <= b.get("Y", 0) + b.get("Height", 0)):
                return True
    except Exception:
        log.debug("windows", exc_info=True)
    return False


def privacy_switch(element: dict | None, app: str, bundle: str, title: str) -> set[str]:
    """What to ask the user before this switch in System Settings is pressed."""
    if not isinstance(element, dict) or element.get("checked") is None:
        return set()
    if outside.settings_app(app, bundle) and _PRIVACY_PANES.fullmatch(str(title or "")):
        return {"change what apps may see or do"}
    return set()


def command_line(text: str) -> str:
    """The command on a terminal's last line, without its prompt."""
    lines = [line for line in str(text or "").splitlines() if line.strip()]
    return _PROMPT.sub("", lines[-1], count=1).strip() if lines else ""


def command_danger(command: str) -> str:
    """Why a command needs the user's OK ('' = it only looks or works in the usual way)."""
    from mint.core import guard
    why, kind = guard.shell_danger(command)
    command = str(command or "")
    straight = _PIPED.search(command) or any(_reads_its_program(m[1], m[2]) for m in _PIPED_CODE.finditer(command))
    return (why if kind != "change" else "") or ("runs a script straight from its source" if straight else "")


def _reads_its_program(interpreter: str, words: str) -> bool:
    """`… | python3 WORDS`: does what comes through the pipe run as the program? Not when a script or -c is given."""
    name = interpreter.lower().rstrip("0123456789.")
    skip = False
    for word in _REDIRECT.sub(" ", words).split():
        if skip:
            skip = False
        elif word in ("-", "/dev/stdin", "/dev/fd/0"):
            return True
        elif word in ("--version", "--help", "-V") or re.match(_OWN_CODE.get(name, r"-[a-zA-Z]*[eE]"), word):
            return False
        elif word in _TAKES_A_WORD.get(name, ()):
            skip = True
        elif not word.startswith("-"):
            return False
    return True
