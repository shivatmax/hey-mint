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


def mail_page(url: str) -> bool:
    """A webmail page, where "Reply" opens a draft (Gmail's chat rooms are not one)."""
    parts = urllib.parse.urlsplit(url or "")
    return parts.scheme == "https" and parts.netloc.lower() in _MAIL_HOSTS and not parts.path.startswith("/chat")


def typed_risk(text: str, asked: str) -> set[str]:
    """What Return on this address-bar text needs the user's OK for. Words to search for are not an address."""
    text = text.strip()
    if re.match(r"(javascript|data|file|vbscript):", text, re.I):
        return {"run code or open a file from the address bar"}
    if not text or re.search(r"\s", text) or not re.search(r"[./:]", text):
        return set()
    return url_risk(text if re.match(r"[a-z][a-z0-9+.-]*:(?!\d)", text, re.I) else "https://" + text, asked)


# --- opening an address ----------------------------------------------------------------------------------------

def goto(url: str, mine: dict) -> int:
    """Open `url` in the browser the user's rules pick, in a tab of Mint's own (`mine`: the one this run opened,
    used again only while it still shows what Mint left there). The browser isn't raised. -> its pid."""
    from mint.core import prefs
    from mint.tools import browser_choice, harness
    bundle, _why = browser_choice.choose(url, "")
    app = running(bundle) if bundle in harness._BROWSERS else None
    if app is None:
        raise Unavailable("goto isn't available (that browser isn't open) - open it and use the address bar")
    name, family = harness._BROWSERS[bundle]
    rules = {str(k).lower(): str(v).lower() for k, v in (prefs.get("operator_apps") or {}).items()}
    if rules.get(name.lower()) in ("never", "ask"):
        raise Unavailable(f"goto can't use {name} by the user's setting for it - use open_app, which asks them")
    literal = harness._as_string(url)
    active = "active tab" if family == "chrome" else "current tab"
    again = mine.get("bundle") == bundle and mine.get("url") and harness._tab_info(app)[0] == mine["url"]
    if again:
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
    harness._wait_loaded(app, 8)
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
