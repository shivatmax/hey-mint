# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Report a problem: a GitHub issue started for the user, in their browser.

The issue link carries only the app version, macOS version and the models in use - never what
was said or anything from the log. The recent errors go on the clipboard so the user can paste
them in if they want; they see it all before submitting. Of each it copies only what Mint itself
wrote: when, which module, the fixed words of the message in Mint's own source (whatever was
filled in - names, files, what was said, the other side's answer - is left out), the lines of
Mint's code a traceback went through and the kind of error. Everything else in the log stays there.
"""

from __future__ import annotations

import ast
import functools
import platform
import re
import urllib.parse
from pathlib import Path

REPO = "https://github.com/shivatmax/hey-mint"
LOG = Path.home() / "Library" / "Logs" / "Mint" / "mint.log"
_RECORD = re.compile(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3}) (WARNING|ERROR|CRITICAL) ([\w.]+): (.*)")
_FRAME = re.compile(r'  File "[^"]*/(mint/(?:[a-z0-9_]+/)*[a-z0-9_]+\.py)", line (\d+), in (\w+|<\w+>)$')
_RAISED = re.compile(r"(mint(?:\.[a-z0-9_]+)+\.\w+|(?:[A-Za-z_]\w*\.)*[A-Z]\w*(?:Error|Exception|Warning|Closed|Timeout|Interrupt|Answer|Exit))(?::|$)")
_NUMBER = re.compile(r"\[Errno \d+\]|HTTP Error \d{3}\b|\(-\d{2,5}\)")
_ROOT = Path(__file__).resolve().parents[2]                    # the folder that holds mint/
_LOGS = {"debug", "info", "warning", "error", "exception", "critical"}


def _version() -> str:
    from mint import __version__
    return __version__


@functools.lru_cache(maxsize=32)
def _own_words(logger: str) -> tuple:
    """What the module behind this logger can log: (a pattern for the whole line, the line with "…" for what is filled in)."""
    file = _ROOT.joinpath(*logger.split(".")).with_suffix(".py")
    if not re.fullmatch(r"mint(\.[a-z0-9_]+)+", logger) or not file.is_file():
        return ()
    found = []
    for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _LOGS and node.args):
            continue
        words = node.args[0]
        if isinstance(words, ast.Constant) and isinstance(words.value, str):
            pieces = re.split(r"%[-+ #0-9.]*[a-z]", words.value.split("\n")[0].replace("%%", "%"))
        elif isinstance(words, ast.JoinedStr):
            pieces = "".join(v.value if isinstance(v, ast.Constant) else "\0" for v in words.values).split("\n")[0].split("\0")
        else:
            continue
        if "".join(pieces).strip():
            found.append((re.compile(".*".join(map(re.escape, pieces))), "…".join(pieces)))
    return tuple(sorted(found, key=lambda pair: -len(pair[1])))          # the most telling one first


def _said(logger: str, message: str) -> str:
    try:
        words = next((shown for pattern, shown in _own_words(logger) if pattern.fullmatch(message)), "…")
    except (OSError, SyntaxError, ValueError):
        words = "…"
    return words + _numbers(message)


def _numbers(text: str) -> str:
    """The error's number, as " (HTTP Error 429)": it says much and tells nothing about anyone."""
    found = list(dict.fromkeys(_NUMBER.findall(text)))[:2]
    return f" ({', '.join(n.strip('()') for n in found)})" if found else ""


def excerpt(lines: int = 400, keep: int = 40) -> str:
    """The recent warnings and errors in the log: Mint's own words, places in its code, and kinds of error, nothing else."""
    try:
        text = LOG.read_text(errors="replace").splitlines()[-lines:]
    except OSError:
        return ""
    picked, inside = [], False                         # inside: in a traceback
    for line in text:
        if record := _RECORD.fullmatch(line):
            at, level, logger, message = record.groups()
            ours = re.fullmatch(r"mint(\.[a-z0-9_]+)+", logger)
            picked.append(f"{at} {level} {logger if ours else 'a library'}: {_said(logger, message)}")
            inside = False
        elif line.startswith("Traceback (most recent call last):"):
            picked.append(line[:34])
            inside = True
        elif inside and (frame := _FRAME.fullmatch(line)):
            if _ROOT.joinpath(frame[1]).is_file():
                picked.append(f"  File {frame[1]}, line {frame[2]}, in {frame[3]}")
        elif inside and (raised := _RAISED.match(line)):
            picked.append(raised[1] + _numbers(line))
            inside = False
    return "\n".join(picked[-keep:])


def issue_url(summary: str = "") -> str:
    from mint.core import config
    body = ("### What happened\n\n<!-- What did you ask or do, and what went wrong? -->\n\n"
            "### What you expected\n\n\n"
            "### Log excerpt (optional)\n\n<!-- The recent errors are on your clipboard (only Mint's own "
            "words: no names, files or paths, nothing you said). Paste them here if you're happy to share them. -->\n\n"
            "### Your Mac\n\n"
            f"- Hey Mint {_version()}\n- macOS {platform.mac_ver()[0]} ({platform.machine()})\n"
            f"- Live model: {str(config.MODEL).removeprefix('models/')}\n")
    query = urllib.parse.urlencode({"title": summary or "Problem: ", "body": body, "labels": "bug"})
    return f"{REPO}/issues/new?{query}"


def open_issue(summary: str = "") -> str:
    """Put the cleaned log excerpt on the clipboard and open a new issue in the browser."""
    import AppKit
    log = excerpt()
    if log:
        board = AppKit.NSPasteboard.generalPasteboard()
        board.clearContents()
        board.setString_forType_("```\n" + log + "\n```", AppKit.NSPasteboardTypeString)
    AppKit.NSWorkspace.sharedWorkspace().openURL_(AppKit.NSURL.URLWithString_(issue_url(summary)))
    return ("Opened a new GitHub issue in your browser" + (" and copied the recent errors (nothing personal) to "
            "the clipboard - paste them in if you like" if log else "") + ". Nothing is sent until you submit it.")
