# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What the screen operator knows about a browser beyond the picture: the page's address, its text, opening an
address in a tab of its own, and whether an address would carry data somewhere the task never named.

It uses Mint's own browser code (harness: AppleScript tabs and page JavaScript; documents: the accessibility
read). Nothing here raises the browser, and nothing is ever loaded into a tab the user had open. When the
browser can't do it, Unavailable says so and the operator goes on as before (the address bar).
"""

from __future__ import annotations

import ipaddress
import logging
import re
import time
import urllib.parse

from mint.screen.axkit import attr
from mint.screen.hands import app_of

log = logging.getLogger("mint.screen.browser_page")

TEXT_CHARS = 6000


class Unavailable(Exception):
    """Not possible here: the message says what to do instead."""


def running(bundle: str):
    from mint.tools import browser_choice
    return browser_choice._running(bundle)


def browser_of(pid: int | None):
    """The running browser with this pid, or None when it isn't one."""
    from mint.tools import harness
    app = app_of(pid)
    return app if app is not None and str(app.bundleIdentifier()) in harness._BROWSERS else None


def _web_area(pid: int):
    from mint.screen import axkit
    from mint.tools.documents import _find_web_area
    window = axkit.focused_window(pid)
    return _find_web_area(window, limit=800) if window is not None else None


def readable(pid: int) -> None:
    """A Chromium browser describes its pages to other programs only once it is asked to."""
    import ApplicationServices as AX
    app = AX.AXUIElementCreateApplication(pid)
    for switch in ("AXManualAccessibility", "AXEnhancedUserInterface"):
        AX.AXUIElementSetAttributeValue(app, switch, True)


def page_url(pid: int | None) -> str:
    """The address of the page in the browser's window ('' when it isn't a browser or can't be read)."""
    try:
        app = browser_of(pid)
        if app is None:
            return ""
        web = _web_area(pid)
        url = attr(web, "AXURL") if web is not None else None
        if url is None:
            from mint.tools import harness
            return harness._tab_info(app)[0]
        return str(url.absoluteString()) if hasattr(url, "absoluteString") else str(url)
    except Exception:
        log.debug("page address", exc_info=True)
        return ""


def page_box(pid: int | None) -> tuple[float, float, float, float] | None:
    """Where the page itself is in the browser's window (screen points): without the tabs and the address bar."""
    from mint.screen import axkit
    try:
        node = _web_area(pid) if browser_of(pid) is not None else None
        box = axkit.frame(node) if node is not None else None
        for _ in range(12):                  # a page longer than the window: only what the views around it let through
            node = attr(node, "AXParent") if box else None
            around = axkit.frame(node) if node is not None else None
            if node is None or str(attr(node, "AXRole") or "") == "AXApplication":
                break
            if around and around[2] > 1 and around[3] > 1:
                left, top = max(box[0], around[0]), max(box[1], around[1])
                box = (left, top, min(box[0] + box[2], around[0] + around[2]) - left, min(box[1] + box[3], around[1] + around[3]) - top)
        return box if box and box[2] > 0 and box[3] > 0 else None
    except Exception:
        log.debug("page box", exc_info=True)
        return None


def loading(pid: int | None) -> bool:
    """Is the browser's page still loading (its web area says so)? False when it isn't a browser or can't tell."""
    try:
        if browser_of(pid) is None:
            return False
        web = _web_area(pid)
        return web is not None and (attr(web, "AXLoaded") is False or attr(web, "AXElementBusy") is True)
    except Exception:
        log.debug("loading state", exc_info=True)
        return False


# --- what has the cursor ---------------------------------------------------------------------------------------

_FIELD_ROLES = {"AXTextField", "AXComboBox", "AXSearchField"}
_MAIL_HOSTS = {"mail.google.com", "outlook.live.com", "outlook.office.com", "outlook.office365.com",
               "mail.proton.me", "app.fastmail.com", "mail.yahoo.com", "mail.zoho.com", "www.icloud.com"}


def focused_field(pid: int | None) -> tuple[str, str]:
    """The control that has the cursor in app `pid`, from Accessibility -> (kind, its text). "search": a search box
    (never a multi-line one). "address": the browser's own address bar (outside every web page, so a page can't
    pose as it). "text": any other place to type. "other": something that takes no text. "": it can't be read."""
    try:
        from mint.screen import axkit
        control = axkit.focused_element(pid) if pid else None
        role = str(attr(control, "AXRole") or "") if control is not None else ""
        if not role:
            return "", ""
        if role not in _FIELD_ROLES:
            return ("text" if role == "AXTextArea" else "other"), ""
        value = str(attr(control, "AXValue") or "")
        search = str(attr(control, "AXSubrole") or "") == "AXSearchField"
        node, web = control, False
        for _ in range(40):
            node = attr(node, "AXParent")
            if node is None:
                break
            search = search or str(attr(node, "AXSubrole") or "") == "AXLandmarkSearch"
            web = web or str(attr(node, "AXRole") or "") == "AXWebArea"
        if search:
            return "search", value
        named = str(attr(control, "AXDescription") or "").lower()
        if not web and ("address" in named or "smart search" in named or
                        str(attr(control, "AXIdentifier") or "") == "WEB_BROWSER_ADDRESS_AND_SEARCH_FIELD"):
            return "address", value
        return "text", value
    except Exception:
        log.debug("focused field", exc_info=True)
        return "", ""


def focused_text(pid: int | None) -> str:
    """All the text of the control that has the cursor (a terminal's whole screen), never a password. '' = can't be read."""
    try:
        from mint.screen import axkit
        control = axkit.focused_element(pid) if pid else None
        if control is None or "AXSecureTextField" in (attr(control, "AXRole"), attr(control, "AXSubrole")):
            return ""
        return str(attr(control, "AXValue") or "")
    except Exception:
        log.debug("focused text", exc_info=True)
        return ""


def mail_page(url: str) -> bool:
    """A webmail page, where "Reply" opens a draft (Gmail's chat rooms are not one)."""
    parts = urllib.parse.urlsplit(url or "")
    return parts.scheme == "https" and parts.netloc.lower() in _MAIL_HOSTS and not parts.path.startswith("/chat")


def typed_address(text: str) -> str:
    """The web address Return on this address-bar text opens ('' for words to search for)."""
    text = str(text or "").strip()
    if not text or re.search(r"\s", text) or not re.search(r"\w\.\w|^https?://", text, re.I):
        return ""
    return text if re.match(r"https?://", text, re.I) else "" if re.match(r"[a-z][a-z0-9+.-]*:(?!\d)", text, re.I) \
        else "https://" + text


def typed_risk(text: str, asked: str) -> set[str]:
    """What Return on this address-bar text needs the user's OK for. Words to search for are not an address."""
    text = text.strip()
    if re.match(r"(javascript|data|file|vbscript):", text, re.I):
        return {"run code or open a file from the address bar"}
    if not text or re.search(r"\s", text) or not re.search(r"[./:]", text):
        return set()
    return url_risk(text if re.match(r"[a-z][a-z0-9+.-]*:(?!\d)", text, re.I) else "https://" + text, asked)


# --- opening an address ----------------------------------------------------------------------------------------

def _choose(url: str, words: str, working: str) -> str:
    """The browser (bundle id) for `url`: the one the user's words name, their rule for it, the one the job is already
    working in, else the usual one."""
    from mint.tools import browser_choice
    return str(browser_choice.choose(url, working, **({"request": words} if words else {}))[0])


def search_url(text: str) -> str:
    """The address of a web search for `text`. Google in every browser: Brave's own search answered Mint's tab with a
    robot check (27 Dec)."""
    text = " ".join(str(text or "").split())
    if not text:
        raise ValueError("search needs the words to search for in \"text\"")
    return f"https://www.google.com/search?q={urllib.parse.quote_plus(text)}"


def _has_window(app) -> bool:
    from mint.screen import operator
    return bool(operator.app_windows(int(app.processIdentifier()))[0])


def _within_reach(app) -> bool:
    from mint.screen import operator
    return operator.on_current_space(int(app.processIdentifier()))


def _wait(app, url: str) -> None:
    """Until the page has loaded, up to 8 s - but not for a site that doesn't answer at all."""
    from mint.screen import browser_history
    from mint.tools import harness
    if not url.startswith(("http://", "https://")):
        return                                         # the browser's own page: there at once
    if not harness._wait_loaded(app, 2.5) and browser_history.answers(url):
        harness._wait_loaded(app, 5.5)


def _started(bundle: str, name: str, url: str, mine: dict) -> int:
    """The browser isn't open (or has no window): it is opened behind the user's apps, on this page. -> its pid."""
    import subprocess

    from mint.tools import harness
    done = subprocess.run(["open", "-g", "-b", bundle, url], capture_output=True, text=True, check=False)
    for _ in range(40 if done.returncode == 0 else 0):
        time.sleep(0.25)
        app = running(bundle)
        if app is not None and _has_window(app):
            _wait(app, url)
            mine.update(bundle=bundle, url=harness._tab_info(app)[0])
            return int(app.processIdentifier())
    raise Unavailable(f"goto isn't available ({name} didn't open) - open it and use the address bar")


def goto(url: str, mine: dict, words: str = "", working: str = "") -> int:
    """Open `url` in a tab of Mint's own (`mine`: the one this run opened, used again only while it still shows what
    Mint left there), in the browser the user's words, their rules or the job so far pick (`working`: the browser it
    works in now). The browser isn't raised. -> its pid."""
    return _open(url, mine, _choose(url, words, working))


def ruled_out(name: str) -> bool:
    """Has the user set this browser to "never" or "ask first"?"""
    from mint.core import prefs
    rules = {str(k).lower(): str(v).lower() for k, v in (prefs.get("operator_apps") or {}).items()}
    return rules.get(name.lower()) in ("never", "ask")


class Glance:
    """A tab for one look, opened beside the others and closed again, with the tab that was in front back in front: never
    the tab Mint works in (a half-filled form), never one of the user's. Chromium browsers."""

    def __init__(self, bundle: str) -> None:
        from mint.tools import harness
        self.name, self.app = harness._BROWSERS[bundle][0], running(bundle)
        if self.app is None or ruled_out(self.name):
            raise Unavailable(f"{self.name} can't be looked in")
        self.pid, self.at = int(self.app.processIdentifier()), None

    def show(self, url: str) -> None:
        from mint.tools import harness
        address = harness._as_string(url)
        if self.at is not None:
            window, tab, _was = self.at
            ok, _said = harness._osascript(
                f'tell application "{self.name}" to set URL of (first tab of (first window whose id is {window}) '
                f'whose id is {tab}) to {address}', 8)
            if not ok:
                raise Unavailable(f"the tab in {self.name} is gone")
            return
        beside = (f'tell application "{self.name}"\nset w to front window\nif mode of w is not "normal" then error "private"\n'
                  'set was to active tab index of w\n'
                  f'set t to make new tab at end of tabs of w with properties {{URL:{address}}}\n'
                  'return "" & (id of w) & " " & (id of t) & " " & was\nend tell')
        # Its window is on another desktop, or a private one (which has no history): a window of its own, here.
        apart = (f'tell application "{self.name}"\nset w to make new window\nset URL of active tab of w to {address}\n'
                 'return "" & (id of w) & " " & (id of active tab of w) & " 0"\nend tell')
        for script in ([beside] if _has_window(self.app) and _within_reach(self.app) else []) + [apart]:
            ok, said = harness._osascript(script, 8)
            ids = said.split()
            if ok and len(ids) == 3 and all(i.isdigit() for i in ids):
                self.at = tuple(map(int, ids))
                return
            if "private" not in said:                  # (it may have opened all the same: not a second one)
                break
        raise Unavailable(f"no tab could be opened in {self.name}")

    def close(self) -> None:
        from mint.tools import harness
        if self.at is None:
            return
        (window, tab, was), self.at = self.at, None
        # A browser that carries on where the user left off puts their last tabs into the first new window, beside Mint's:
        # closing that window asked "Close all tabs?" and hid every page from then on (27 Dec). A window with only
        # Mint's tab in it goes as a window (Brave 159 crashed when its last tab was closed).
        # (Back to the user's tab only from Mint's own: a page that was opened meanwhile stays in front.)
        seen = f"set mine to ((id of active tab of w) as text) is \"{tab}\"\n" if was else ""
        back = f"\nif mine then set active tab index of w to {was}" if was else ""
        script = (f"set w to first window whose id is {window}\n"
                  f"if (count of tabs of w) is 1 and ((id of first tab of w) as text) is \"{tab}\" then\nclose w\nelse\n"
                  f"{seen}close (first tab of w whose id is {tab}){back}\nend if")
        harness._osascript(f'tell application "{self.name}"\n{script}\nend tell', 6)

    def __enter__(self) -> "Glance":
        return self

    def __exit__(self, *_error) -> None:
        self.close()


def _open(url: str, mine: dict, bundle: str) -> int:
    """goto, in this browser."""
    from mint.tools import harness
    if bundle not in harness._BROWSERS:
        raise Unavailable("goto isn't available (it can't work that browser) - open it and use the address bar")
    name, family = harness._BROWSERS[bundle]
    if ruled_out(name):
        raise Unavailable(f"goto can't use {name} by the user's setting for it - use open_app, which asks them")
    if refused := harness.page_refusal(url):
        raise Unavailable(refused)
    app = running(bundle)
    if app is None or not _has_window(app):
        return _started(bundle, name, url, mine)
    literal = harness._as_string(url)
    active = "active tab" if family == "chrome" else "current tab"
    again = mine.get("bundle") == bundle and mine.get("url") and harness._tab_info(app)[0] == mine["url"]
    if not again and not _within_reach(app):
        # Its window is on another desktop, minimised or full screen: a click there would need the user's screen
        # switched. A window of Mint's own opens on the desktop they are on, behind their apps.
        script = (f'tell application "{name}" to set URL of active tab of (make new window) to {literal}'
                  if family == "chrome" else
                  f'tell application "{name}" to make new document with properties {{URL:{literal}}}')
    elif again:
        script = f'tell application "{name}" to set URL of {active} of front window to {literal}'
    elif family == "chrome":
        script = f'tell application "{name}" to tell front window to make new tab with properties {{URL:{literal}}}'
    else:
        script = (f'tell application "{name}" to tell front window to set current tab to '
                  f'(make new tab with properties {{URL:{literal}}})')
    ok, output = harness._osascript(script, 8)
    if not ok:
        log.info("goto in %s failed: %s", name, output[:200])
        raise Unavailable(f"goto isn't available (no {name} window Mint can use) - use the address bar")
    _wait(app, url)
    mine.update(bundle=bundle, url=harness._tab_info(app)[0])
    return int(app.processIdentifier())


# --- the page's text -------------------------------------------------------------------------------------------

def framed(text: str) -> str:
    from mint.core import untrusted
    return untrusted.wrap("page_text", text)


def page_text(pid: int | None, find: str = "") -> str:
    """The page's text and links (off-screen parts included), lines with the words of `find` first, framed."""
    from mint.tools import harness
    app = browser_of(pid)
    text = links = ""
    if app is not None:
        ok, output = harness._js(app, harness._READ_JS.replace("MAX", "20000"))
        if ok and output and not output.startswith("JS error"):
            text = output
            ok, output = harness._js(app, harness._LINKS_JS)
            links = output if ok and not output.startswith("JS error") else ""
    if not text:
        from mint.tools.documents import read_window
        text = read_window(max_chars=20000, with_links=True, pid=pid)
    words = re.findall(r"\w{3,}", find.lower())

    def ranked(block: str) -> list[str]:
        lines = [ln for ln in block.splitlines() if ln.strip()]
        return sorted(lines, key=lambda ln: -sum(w in ln.lower() for w in words)) if words else lines
    wanted = [ln for ln in ranked(text) if words and any(w in ln.lower() for w in words)][:20]
    links = "\n".join(ranked(links))[:TEXT_CHARS // 3]
    parts = (["Lines with those words:\n" + "\n".join(wanted)] if wanted else []) + \
        ([f"Links:\n{links}"] if links else [])
    extra = "\n\n".join(parts)
    body = text[:max(1000, TEXT_CHARS - len(extra))] + ("\n…(truncated)" if len(text) > TEXT_CHARS - len(extra) else "")
    return framed(f"{body}\n\n{extra}".strip())


# --- an address that carries data ------------------------------------------------------------------------------

# Search pages: a long query there is the search itself, and goes to the search engine only.
_SEARCH = {"google.com": ("/search", "/travel/flights", "/maps/search"), "bing.com": ("/search",),
           "duckduckgo.com": ("/",), "youtube.com": ("/results",)}
_KNOWN = {"google", "youtube", "amazon", "flipkart", "linkedin", "github", "notion", "slack", "linear", "wikipedia",
          "reddit", "twitter", "facebook", "instagram", "booking", "airbnb", "makemytrip", "swiggy", "zomato"}
_ENDINGS = {"com", "in", "org", "net", "app", "io", "dev", "co.in", "co.uk"}
_DOES = {"unsubscribe", "delete", "logout", "signout", "deactivate", "revoke"}


def _named(host: str, text: str) -> bool:
    """Did the user's words name this site: its address, or (a well-known or "on <name>" one) its name?"""
    text = text.lower()

    def whole(address: str) -> bool:         # not the end of an e-mail address or the start of a longer one
        letter = r"a-z0-9_\u00c0-\u052f"      # (Chinese or Japanese words are written right up against it)
        return bool(re.search(rf"(?<![{letter}.@-])(?:www\.)?{re.escape(address)}(?![{letter}@-]|\.[{letter}])", text))
    if whole(host):
        return True
    if host == "mail.google.com" and "gmail" in text:
        return True
    labels = host.split(".")
    cut = 3 if len(labels) > 2 and len(labels[-2]) <= 3 and len(labels[-1]) == 2 else 2
    if len(labels) < cut:
        return False
    name, ending, domain = labels[-cut], ".".join(labels[1 - cut:]), ".".join(labels[-cut:])
    if whole(domain):
        return True
    word = rf"\b{re.escape(name)}\b(?!\.\w)"                  # ("example.com" names that site, not example.net)
    if ending not in _ENDINGS or len(name) < 3 or not re.search(word, text):
        return False
    return name in _KNOWN or bool(re.search(rf"\b(on|in|from|at|open)\s+{word}", text))


def _odd(parts, host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    labels = host.split(".")
    try:
        port = parts.port
    except ValueError:
        return True
    return ("@" in parts.netloc or len(labels) >= 5 or any(len(x) > 30 or x.startswith("xn--") for x in labels)
            or port not in (None, 80, 443))


def url_risk(url: str, asked: str) -> set[str]:
    """Why opening `url` needs the user's OK (empty = it doesn't): a long query or an odd host the task didn't
    name - page text could ask for one to carry data out - or an address that does something on being opened."""
    try:
        parts = urllib.parse.urlsplit(url.strip())
        host = (parts.hostname or "").lower().rstrip(".")
    except ValueError:
        return {"open address"}
    if parts.scheme not in ("http", "https"):
        return {"open address"}
    if any(seg.lower().split(".")[0] in _DOES for seg in parts.path.split("/")):
        return {"open address"}
    bare = host.removeprefix("www.")
    if parts.path.rstrip("/") or parts.query or parts.fragment:
        if any(parts.path == p or (p != "/" and parts.path.startswith(p + "/")) for p in _SEARCH.get(bare, ())):
            return set()
    if _named(bare, asked):
        return set()
    query = f"{parts.query}{parts.fragment}"
    carries = (len(query) > 60 or "@" in urllib.parse.unquote(query) or len(parts.path) > 150
               or any(len(seg) > 80 for seg in parts.path.split("/")))
    return {"open address"} if carries or _odd(parts, host) else set()
