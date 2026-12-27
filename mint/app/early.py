# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Getting ready while the user is still speaking.

"Open the Acme website on Brave, then play the one I watched last": the first words already say which app is needed and
which site to look for. Mint starts that app behind the user's windows and looks the site up (history, tabs, web) while
the rest of the sentence comes, so the job that follows finds both done.

Only what changes nothing: an app is started, never brought forward, and a name is looked up. Nothing is clicked, typed,
sent, closed or opened to the user before the whole sentence is there - it may end in "no, wait, not that one".

The words come from the on-device speech model already used for dictation (session._get_ready), and from Gemini's
transcript where there is none. Off with the pref "start_early".
"""

from __future__ import annotations

import logging
import re
import subprocess
import threading
import time

from mint.app import instant

log = logging.getLogger("mint.app.early")

KEPT = 60.0             # s: the same app or site is not prepared again
APP_UP = 4.0            # s for a browser that was just started, before the site is looked for in it
_done: dict[str, float] = {}
_lock = threading.Lock()

_POLITE = r"^(?:(?:ok(?:ay)?|so|um+|uh+|hey mint|mint|please|now|and|can you|could you|will you|i want you to|i want to|i need to" \
    r"|let's|let us)[, ]+)*"
_ASKS = re.compile(_POLITE + r"(?:open|launch|start|go to|visit|play|watch|find|search|look (?:up|for)|check|book|order|buy|set"
                   r"|turn|add|write|make|create|show|read|get|put|type|reply|on|in|using|use)\b", re.I)
_NOT_NOW = re.compile(r"\b(?:don't|do not|dont|never|not|without|instead of|close|quit|kill|uninstall|delete|remove|stop using|remind|later|tomorrow"
                      r"|tonight|when(?:ever)?|every|if|until|after|before|at \d|in (?:\d+|a|an|one|two|five|ten|half) (?:an? )?(?:minutes?|hours?|days?)"
                      r"|wait|actually|cancel|never ?mind)\b", re.I)
_NAME = r"(?:the |my )?([A-Z][\w.+&-]*(?: [A-Z0-9][\w.+&-]*){0,2})"
_APPS = re.compile(rf"\b(?P<verb>[Oo]pen|[Ll]aunch|[Ss]tart|[Ii]n|[Oo]n|[Uu]sing|[Uu]se|[Ww]ith) {_NAME}(?P<app> app\b)?(?=[,;.]|\s+\w)")
_SITE = re.compile(_POLITE + r"(?:(?:open|launch|start) [^.]*?\b(?:and|then) )?(?:open|go to|visit|load|launch) (?:up )?(?:the |my |this )?"
                   r"((?:[\w.'&+-]+ ){1,4}?)(?:web ?site|site|web ?page)\b(?P<rest>.*)", re.I)
_SHORT = {"brave", "chrome", "edge"}                 # (not "Google": Google Docs is no app)
_BROWSER_COMES = re.compile(r"^[,\s]*(?:on|in|using|with|from)\b(?:\W+(?:the|my))?(?:\W+\w+)?\W*$", re.I)


def enabled() -> bool:
    from mint.core import prefs
    from mint.screen import operator
    return operator.enabled() and prefs.get("start_early") is not False


def wanted(heard: str) -> tuple[str, str]:
    """(the app, the site) these first words of a request need, "" for none. Only names that are heard to their end."""
    said = " ".join(str(heard or "").split())
    if not _ASKS.match(said) or _NOT_NOW.search(said):
        return "", ""
    from mint.tools import appfinder
    app = ""
    for m in _APPS.finditer(said):
        words, plain = m[2].rstrip(".").split(), m["verb"].lower() in ("open", "launch", "start")
        for n in range(len(words), 0, -1):
            name = " ".join(words[:n])
            if name.lower() in instant._AMBIGUOUS and not m["app"] or len(name) < 3 or re.search(r"\.\w", name):
                continue                                              # ("on Messages": maybe; "acme.com" is a site)
            found, how = appfinder.known(name)
            if found and (how != "partial name" or name.lower() in _SHORT) and (plain or n == len(words)):
                app = found
                break
        if app:
            break
    site = _SITE.match(said)
    name = site[1].strip() if site else ""
    if not site or not re.search(r"\w", site["rest"]) or _BROWSER_COMES.search(site["rest"]) \
            or name.lower() in ("a", "this", "that", "same", "their", "his", "her", "our", "some", "any", "web", "other", "new", "whole"):
        name = ""                                                    # (which browser may be the very next word)
    return app, name


def _new(what: str) -> bool:
    with _lock:
        now = time.monotonic()
        for old in [k for k, at in _done.items() if now - at > KEPT]:
            del _done[old]
        if what in _done:
            return False
        _done[what] = now
        return True


def ready(heard: str) -> str:
    """Prepare what these first words need -> what was begun, for the log ("" for nothing)."""
    if not enabled():
        return ""
    app, site = wanted(heard)
    began = []
    if app and _new(f"app {app.lower()}") and _start(app):
        began.append(f"starting {app}")
    if site and _look(site, heard):
        began.append(f"looking for {site}")
    return ", ".join(began)


def _start(app: str) -> bool:
    """The app is started behind the user's windows. One that runs, or that the user keeps Mint out of, is left alone."""
    from mint.screen import browser_page, ground
    from mint.tools import appfinder
    if browser_page.ruled_out(app) or ground.running_app(app) is not None:
        return False
    path = appfinder.installed().get(app)
    if not path:
        return False
    return subprocess.run(["open", "-g", "-a", path], capture_output=True, timeout=10, check=False).returncode == 0


def _look(site: str, heard: str) -> bool:
    from mint.screen import browser_history, browser_page, operator
    from mint.tools import harness
    if operator.at_work() or not browser_history.wordings(site):       # (a job has the browser now)
        return False
    bundle = browser_page._choose("https://history.invalid/", heard, "")
    if not _new(f"site {browser_history.ready_key(site, bundle)}"):
        return False
    until = time.monotonic() + (APP_UP if _done.get(f"app {harness._BROWSERS.get(bundle, ('',))[0].lower()}") else 0.0)
    while browser_page.running(bundle) is None and time.monotonic() < until:
        time.sleep(0.2)
    browser_history.look_ahead(site, heard)
    return True
