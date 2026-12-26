# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""browser_tabs: the tabs of ONE running copy of a browser, asked by its process number.

A script that says `tell application "Google Chrome"` reaches whichever copy macOS picks. With a second copy running - a
coding agent testing a page in a Chrome of its own, often with no window to see - that can be the wrong one, and the
user's call goes unnoticed. The same question sent as an Apple event to a process number always reaches that process.

Each look has its own autorelease pool: the threads that ask live as long as Mint Lite does, and would keep every answer.

Chrome, Brave and Edge only: they share Chromium's scripting words. It never makes macOS ask for permission, never
starts a browser and changes nothing in it.
"""

from __future__ import annotations

import logging
import struct

from mint.core import pools

log = logging.getLogger("mint.tools.browser_tabs")

CHROMIUM = {"com.google.Chrome", "com.brave.Browser", "com.microsoft.edgemac"}
TIMEOUT = 1.5                   # seconds for one answer (a list of addresses or of titles)
MOST = 6                        # copies asked at most
_OPTIONS = 0x3 | 0x10 | 0x20000     # wait for the reply | never interact | don't prompt for permission


def _code(text: str) -> int:
    return int.from_bytes(text.encode("mac_roman"), "big")


def instances(bundle: str) -> list[int]:
    """Process numbers of the running copies of a Chromium browser, the one open longest (the user's) first. By launch
    time: process numbers start again from the bottom, so a low one can be the newest."""
    if bundle not in CHROMIUM:
        return []
    try:
        import AppKit
        found = []
        with pools.pool():
            for app in AppKit.NSRunningApplication.runningApplicationsWithBundleIdentifier_(bundle) or []:
                pid, launched = int(app.processIdentifier()), app.launchDate()
                if pid > 0:
                    found.append((float(launched.timeIntervalSince1970()) if launched is not None else float("inf"), pid))
        return [pid for _at, pid in sorted(found)][:MOST]
    except Exception:
        log.debug("browser copies", exc_info=True)
        return []


def _specifier(want: str, form: str, chosen, inside):
    from Foundation import NSAppleEventDescriptor as Descriptor
    record = Descriptor.recordDescriptor()
    record.setDescriptor_forKeyword_(Descriptor.descriptorWithTypeCode_(_code(want)), _code("want"))
    record.setDescriptor_forKeyword_(Descriptor.descriptorWithEnumCode_(_code(form)), _code("form"))
    record.setDescriptor_forKeyword_(chosen, _code("seld"))
    record.setDescriptor_forKeyword_(inside, _code("from"))
    return record.coerceToDescriptorType_(_code("obj "))


def _every(want: str, inside):
    from Foundation import NSAppleEventDescriptor as Descriptor
    from Foundation import NSData
    data = struct.pack("=I", _code("all "))
    every = Descriptor.descriptorWithDescriptorType_data_(_code("abso"), NSData.dataWithBytes_length_(data, len(data)))
    return _specifier(want, "indx", every, inside)


def _values(answer):
    if answer.descriptorType() == _code("list"):
        return [_values(answer.descriptorAtIndex_(i + 1)) for i in range(answer.numberOfItems())]
    return str(answer.stringValue() or "")


def _ask(pid: int, what: str):
    with pools.pool():
        return _ask_in_pool(pid, what)


def _ask_in_pool(pid: int, what: str):
    """`what` ("URL " or "pnam", the title) of every tab of every window: a list per window. None when it won't say."""
    from Foundation import NSAppleEventDescriptor as Descriptor
    tabs = _every("CrTb", _every("cwin", Descriptor.nullDescriptor()))
    event = Descriptor.appleEventWithEventClass_eventID_targetDescriptor_returnID_transactionID_(
        _code("core"), _code("getd"), Descriptor.descriptorWithProcessIdentifier_(pid), -1, 0)
    event.setParamDescriptor_forKeyword_(
        _specifier("prop", "prop", Descriptor.descriptorWithTypeCode_(_code(what)), tabs), _code("----"))
    reply, _error = event.sendEventWithOptions_timeout_error_(_OPTIONS, TIMEOUT, None)
    if reply is None:
        return None
    failed = reply.descriptorForKeyword_(_code("errn"))
    if failed is not None and failed.int32Value():
        return None
    answer = reply.descriptorForKeyword_(_code("----"))
    return None if answer is None else _values(answer)


def read(pid: int) -> list[tuple[str, str]] | None:
    """[(address, title)] of every tab of that one process; None when it could not be read (not allowed, busy, gone)."""
    try:
        for _again in range(2):                     # a tab opened or closed between the two questions: ask once more
            urls = _ask(pid, "URL ")
            titles = _ask(pid, "pnam") if urls is not None else None
            if not isinstance(urls, list) or not isinstance(titles, list):
                return None
            if [len(w) for w in urls] == [len(w) for w in titles]:
                return [(u, " ".join(t.split())) for us, ts in zip(urls, titles, strict=True)
                        for u, t in zip(us, ts, strict=True)]
    except Exception:
        log.debug("tabs of %s", pid, exc_info=True)
    return None
