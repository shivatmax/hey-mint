# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""An address the voice model made up, stopped before it opens.

22 Dec 2026: "open the page of the newest model" opened an older model's page, then two that don't exist, and Mint said
each time that the right page was open. The model had written the addresses from memory. An address is trusted when the
user said it, when a tool showed it (recent.note_urls: a search, a page, the open tabs), or when it is a site's front
page or a search. Any other is looked at first:

  * asked for the latest or newest of something, an address that names one item (iphone-15, not /news or an inbox):
    memory is older than that, so it opens only after a look on the web;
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
    request = live.request() or ""
    try:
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
