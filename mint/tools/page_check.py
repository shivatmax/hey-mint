# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""An address the voice model made up, stopped before it opens.

22 Dec 2026: "open the page of the newest model" opened an older model's page, then two that don't exist, and Mint said
each time that the right page was open. The model had written the addresses from memory. An address is trusted when the
user said it, when a tool showed it (recent.note_urls: a search, a page, the open tabs), or when it is a site's front
page or a search. Any other is looked at first:

  * asked for the latest or newest of something, an address that names one item (iphone-15, not /news or an inbox):
    memory is older than that, so it opens only after a look on the web;
  * a site nobody named (27 Dec: "the Hi Anime website" became an address that never answered): the site of that name
    the user visits is offered instead, or, when it takes no connection, nothing opens (browser_history.doubt);
  * the site answers "no such page" (404/410): not opened. A page behind a sign-in also answers 404 to someone signed
    out, so the same address asked for once more opens.
"""

from __future__ import annotations

import ipaddress
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import parse_qsl, quote, urlparse

from mint.core import recent

log = logging.getLogger("mint.tools.page_check")

TIMEOUT = 2.5                 # seconds for the site to say whether the page exists; slower than that, it opens
AGAIN = 180.0                 # seconds a doubt is remembered: the same address asked again in that time opens
SAME_BREATH = 1.0             # ...but not a second call sent along with the first, before the model saw the answer
_NEW = r"(?:latest|newest|most recent|(?:just|newly|recently) (?:released|launched|announced|came out))\b"
_FRESH = re.compile(rf"\b{_NEW}", re.I)
_OWN = re.compile(rf"\b(?:my|our)\s+(?:\w+\s+)?{_NEW}|"             # "my latest invoice": the web can't find it
                  rf"{_NEW}\s+(?:version|draft|copy)\s+of\s+(?:my|our)\s+(?!fav|prefer)", re.I)
_ITEM = re.compile(r"(?=.*[a-z])(?=.*\d)|(?:.+-){2}", re.I)         # iphone-15, model-3, introducing-the-new-one
_SEARCH = {"q", "query", "search", "search_query", "searchterm", "keyword", "keywords", "k", "s", "term", "text"}
GONE = ("FAILED: nothing was opened. The site says this page does not exist; you wrote the address from memory. Find the "
        "real one with web_search, then open that. (Only if it is a page behind a sign-in: call this again with the "
        "same address.)")                            # (no quote marks in it: harness.page_words would fence it)
_doubted: dict[str, float] = {}
_lock = threading.Lock()


def _made_up(url: str, request: str) -> bool:
    parts = urlparse(url)
    if parts.path.strip("/") == "" or _SEARCH & {name.lower() for name, _ in parse_qsl(parts.query)}:
        return False                                  # a front page, a search
    host = parts.hostname or ""
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        pass
    if "." not in host or host.endswith((".local", ".localhost", ".test", ".internal")):
        return False                                  # this Mac or the local network
    want = recent.address_key(url)
    said = (recent.address_key(word.strip("()[]<>\"'")) for word in request.split() if "." in word)
    return want not in said and not recent.was_shown(url)


def _missing(url: str) -> bool:
    """Does the site say there is no such page? Anything else (slow, refused, a sign-in) is no answer."""
    try:
        parts = urlparse(url)
        plain = parts._replace(netloc=parts.netloc.encode("idna").decode(), fragment="",
                               path=quote(parts.path, safe="/%:@!$&'()*+,;=~"),
                               query=quote(parts.query, safe="/%:@!$&'()*+,;=~?")).geturl()
        ask = urllib.request.Request(plain, headers={"User-Agent": "Mozilla/5.0 (Macintosh)"})
        urllib.request.urlopen(ask, timeout=TIMEOUT).close()
    except urllib.error.HTTPError as error:
        error.close()
        return error.code in (404, 410)
    except Exception:
        return False
    return False


def doubt(url: str) -> str:
    """'' to open it, else what to tell the model instead of opening it."""
    url = str(url or "").strip()
    if "://" not in url:
        url = "https://" + url
    if not url.lower().startswith(("http://", "https://")):
        return ""
    from mint.app import live
    from mint.tools import harness
    if harness.scripted.get():                         # the user's own routine: they wrote this address
        return ""
    request = live.request() or ""
    try:
        from mint.screen import browser_history
        elsewhere = browser_history.doubt(url, request, look=bool(live.turn()))          # (a job looks in no history)
        if elsewhere:
            return handed_over(browser_history.host_of(url), f"{browser_history.host_of(url)} was an address from memory and was not opened") \
                or f"FAILED: {elsewhere}"
        if not _made_up(url, request):
            return ""
    except ValueError:                                # not an address at all: opening it says so
        return ""
    key = recent.address_key(url)
    item = _ITEM.match(urlparse(url).path.rstrip("/").rsplit("/", 1)[-1])
    if item and _FRESH.search(request) and not _OWN.search(request) and not recent.searched(AGAIN):
        return ("FAILED: nothing was opened. You wrote this address from memory, and the user wants the newest one, which is "
                "newer than your memory. Find the real address with web_search, then open that.")
    with _lock:
        since = time.monotonic() - _doubted.get(key, -1e9)
    if SAME_BREATH < since < AGAIN:
        return ""
    if since >= AGAIN and not _missing(url):
        return ""
    log.info("not opened, made-up address")
    with _lock:
        now = time.monotonic()                       # when the answer goes back, not when the site was asked
        if since >= AGAIN:
            _doubted[key] = now
        for old in [k for k, at in _doubted.items() if now - at > AGAIN]:
            del _doubted[old]
    return GONE


def handed_over(host: str, why: str) -> str:
    """The site the voice model guessed is no good: the screen operator gets the user's request as they said it - it finds
    sites by their name. Left to the voice model, it guessed the next address and gave up (27 Dec). '' = it can't.

    By itself only when the request is all there: it names that site, and nothing was said or done before that belongs to
    it (a mail would be sent twice, and "yes" says nothing). Else the voice model is told to call operate itself."""
    from mint.app import live
    from mint.screen import operator
    from mint.tools import harness
    request = (live.program_words() or live.current_request()) if live.turn() and not harness.scripted.get() else ""
    if not request or not operator.enabled() or operator.busy() or operator.of_this_turn() is not None:
        return ""                                      # (one that failed or was stopped in this turn isn't started again)
    if harness.changed_something() or live.said_yes() or live.newest() != request or not _names(host, request):
        return (f"FAILED: {why}. Call operate now with what the user wants, in their own words and with the names they used: "
                "it finds the right site itself. Leave out what is done already.")
    from mint.screen import browser_history
    held = browser_history._let.pop(host, None)         # (the operator's first try at it is no "asked for once more")
    run, said = operator.hand_over(request)
    if run is None and held is not None:
        browser_history._let[host] = held
    return (f"{why}. The screen operator has the whole request now, every part of it, and finds the right site itself: do no "
            f"part of it yourself. {said}") if run else ""


def _names(host: str, request: str) -> bool:
    """Is this the site they named ("the Kettle World website" for kettleworldz.to)?"""
    from mint.screen import browser_history as history
    label = history.squash(history._label(host))
    words = [history.squash(w) for w in re.findall(r"\w+", request)]
    said = {"".join(words[at:at + n]) for at in range(len(words)) for n in range(1, 6)}

    def same(one: str) -> bool:
        short, long = sorted((one, label), key=len)
        return one == label or len(short) >= 5 and long.startswith(short) and len(long) - len(short) <= 3
    return bool(label) and any(same(one) for one in said)


def _wrote(host: str, request: str) -> bool:
    """Did the user say this very address (and not only the site's name)?"""
    def bare(text: str) -> str:
        return text.lower().removeprefix("www.")
    return bare(host) in {bare(word.strip(".-")) for word in re.findall(r"[\w-]+(?:\.[\w-]+)+", request)}


def _loaded(url: str, host: str, request: str) -> bool:
    """Does the browser show a page of this site? It can reach one Mint can't (its own secure DNS, a VPN of its own)."""
    from mint.screen import browser_history, browser_page
    from mint.tools import harness
    try:
        bundle = browser_page._choose(url, request, "")
        name = harness._BROWSERS.get(bundle, ("",))[0]
        app = browser_page.running(bundle) if name and not browser_page.ruled_out(name) else None
        for tab in harness._tabs(app) if app is not None else []:
            title = tab["title"].strip().lower()
            if tab["window"] == 1 and tab["active"] and browser_history.host_of(tab["url"]) == host and title and not _NO_TITLE.match(title) \
                    and not title.removeprefix("www.").startswith((host, "http://", "https://")):
                return True
    except Exception as error:
        log.info("no look at the browser's tab: %s", str(error)[:120])
    return False


_NO_TITLE = re.compile(r"(?:untitled|loading|new tab|start page|failed to open|can.t open|problem loading|about:)", re.I)


def opened(url: str, said: str) -> str:
    """What opening `url` came to: "Opened" is not true of a page that stays blank because its site doesn't answer."""
    from mint.screen import browser_history
    url = str(url).strip()
    if "://" not in url and not re.match(r"[a-z][a-z0-9+.-]*:(?!\d)", url, re.I):         # ("nas.lan:5000" is an address)
        url = "https://" + url
    if not url.lower().startswith(("http://", "https://")):
        return said                                    # an app's own link (slack://, facetime:): no site to answer
    if said.startswith(("FAILED", "Could not", "No ", "Only ")) or browser_history.answers(url):
        return said
    host = browser_history.host_of(url)
    from mint.app import live
    if _loaded(url, host, live.request() or ""):
        return said
    going = "" if _wrote(host, live.request() or "") else handed_over(host, f"{host} is not answering")
    if going:
        return going
    return (f"FAILED: {said} But {host} is not answering, so the page stays blank: the site is down or blocked on this "
            "connection. Don't read or wait for that page. Tell the user that.")
