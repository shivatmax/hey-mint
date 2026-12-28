# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Which site the user means, by what they have visited: the browser's own history page, searched and read.

27 Dec 2026: asked for "the Hi Anime website", Mint wrote an address from memory, which never answered, and stayed on the
blank page. The site they use has another ending, and was in their history 78 times. So a site known only by its name
is looked up there first, and an address the model made up opens only when nothing the user visited fits better and
the site answers (page_check asks here).

The history page opens in a tab of its own that is closed again, is read through accessibility like any page, and is only ever searched
for the words of the request: nothing is copied out of the browser's files, and only the entries that match are
passed on.
"""
from __future__ import annotations

import itertools
import logging
import random
import re
import socket
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from collections import OrderedDict

log = logging.getLogger("mint.screen.browser_history")

MAX = 12                      # entries passed on
LOOK = 3.0                    # s for the history page to show its results
NONE = 1.2                    # ...and once it is there, for the first of them
ANSWERS = 2.5                 # s for a site to take a connection
_SKIP = {"the", "website", "site", "web", "page", "www", "com", "app", "online", "official", "http", "https"}


_LOCAL = (".local", ".localhost", ".test", ".internal")


def squash(text: str) -> str:
    return "".join(_words(str(text or "").lower()))


def wordings(text: str) -> list[str]:
    """What to search the history for: as said, written together ("hi anime" is "hianime"), then its longest word."""
    every = _words(str(text or "").lower())
    words = [w for w in every if w not in _SKIP]
    if not words:
        return []
    said = " ".join(words)
    long = [q for q in dict.fromkeys((said, "".join(words) if len(words) <= 4 else "", max(words, key=len)))
            if len(q) >= (3 if q.isascii() else 2)]
    return long or [said]                              # ("HN", "X": all they said)


def _words(text: str) -> list[str]:
    """Its words, in any script (the vowel signs of Hindi are no letters to \\w: it cut words apart at them)."""
    return "".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in text).split()


_NO_PAGE = {"company.thebrowser.Browser"}      # Arc: made of Chromium, without its history page


def search(text: str, words: str = "", working: str = "") -> list[tuple[str, str]]:
    """[(title, address)] the user visited that match `text`, newest first. Raises browser_page.Unavailable when this
    browser has no history page to read."""
    from mint.screen import browser_page as page
    from mint.tools import harness
    bundle = page._choose("https://history.invalid/", words, working)
    if harness._BROWSERS.get(bundle, ("", ""))[1] != "chrome" or bundle in _NO_PAGE or page.running(bundle) is None:
        raise page.Unavailable("this browser's history can't be read - use search instead")
    found: list = []
    with _one_look, page.Glance(bundle) as tab:
        for query in wordings(text):
            tab.show(f"chrome://history/?q={urllib.parse.quote(query)}")
            found = _entries(tab.pid, query)
            if found:
                break
    return found[:MAX]


_one_look = threading.Lock()


def _entries(pid: int, query: str) -> list[tuple[str, str]]:
    from mint.screen import axkit
    from mint.screen import browser_page as page
    until, found, last, there = time.monotonic() + LOOK, {}, -1, 0.0
    while time.monotonic() < until:
        time.sleep(0.25)
        area = page._web_area(pid)
        if area is None:
            page.readable(pid)
        if area is None or not _is_search(str(axkit.attr(area, "AXURL") or ""), query):
            continue
        there = there or time.monotonic()
        found = {}
        for node in axkit.walk(area, limit=1500):
            if axkit.attr(node, "AXRole") != "AXLink":
                continue
            url = str(axkit.attr(node, "AXURL") or "")
            title = " ".join(str(axkit.attr(node, "AXTitle") or axkit.attr(node, "AXDescription") or "").split())
            if url.startswith(("http://", "https://")) and _fits(query, title, url):
                found.setdefault(url, title[:120])
            if len(found) >= MAX * 2:
                break
        if found and len(found) == last:               # the list has stopped growing
            break
        if not found and time.monotonic() - there > NONE:
            break
        last = len(found)
    if not there:                                      # ("nothing matches" would send the user to a sign-in page)
        raise page.Unavailable("the browser's history page could not be read")
    return [(title, url) for url, title in found.items()]


def _is_search(url: str, query: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    return parts.netloc == "history" and urllib.parse.parse_qs(parts.query).get("q", [""])[0] == query


def _fits(query: str, title: str, url: str) -> bool:
    """The entry really is one for the search (while the page changes over, the last search's still show)."""
    if len(query) < 3 and query.isascii():             # "x" is in every address: only as a word or the site's name
        return query in _words(title.lower()) or query == _label(host_of(url))
    has = squash(title) + squash(urllib.parse.unquote(url))
    return all(squash(w) in has for w in query.split())


_SECRET = re.compile(r"token|key|secret|sig|auth|session|sid$|pass|pwd|otp|jwt|ticket|credential|^code$|^state$|^nonce$",
                     re.I)


_CODE_COMES = re.compile(r"reset|verif|confirm|invit|magic|token|activat|unsubscrib|log-?in|sign-?in|recover|passw|forgot"
                         r"|mail(?!box|ing)|link(?!ed)|account|(?:^|[-_])set(?:$|[-_])", re.I)
_WORDS = re.compile(r"[a-z]+|[A-Z][a-z]+|[A-Z]+|\d{1,4}|v\d{1,3}")
_PLACE = re.compile(r"!?/?([A-Za-z]{1,20}(?:[-_][A-Za-z0-9]{1,12}){0,4})(?:[/?].*)?|gid=\d+", re.S)      # #inbox/..., #section-2


_NO_SECRET = re.compile(r"(?:country|zip|postal|post|area|lang\w*|currency|product|item|error|status|colou?r|region|state|dial|qr|bar|airport"
                        r"|course|room)[_-]?code$", re.I)


def _secret(name: str, value: str) -> bool:
    """A sign-in or reset code by the name it has in an address: token=, oobCode=, verification_code= (not country_code=)."""
    return bool(_SECRET.search(name)) or bool(re.search(r"code$", name, re.I) and not _NO_SECRET.search(name) and len(value) >= 4)


def _a_code(piece: str) -> bool:
    """One part of an address that is a code and not words: 4f9a01c2..., ab12-cd34-ef56, a UUID, 482913 (not 2024-2025)."""
    if re.fullmatch(r"(?:19|20)\d\d-(?:19|20)\d\d", piece):
        return False
    if re.fullmatch(r"\d{6,}", piece):
        return True
    if re.fullmatch(r"[a-z]{16,}|\d{3,}(?:-\d{3,})+", piece):
        return True
    return len(piece) >= 12 and not all(_WORDS.fullmatch(part) for part in re.split(r"[-_.~+]", piece) if part)


def _without_codes(path: str) -> str:
    """/reset/<code> and /accounts/reset/<who>/<code> without the code; /magic/foundations-2024 stays as it is."""
    pieces = path.split("/")
    for at, piece in enumerate(pieces[:-1]):
        if not _CODE_COMES.search(piece):
            continue
        if _a_code(pieces[at + 1]):
            pieces[at + 1] = "..."
        elif at + 2 < len(pieces) and len(pieces[at + 1]) <= 12 and not (
                re.fullmatch(r"accounts?", piece) and re.fullmatch(r"[a-z]{3,}s", pieces[at + 1])) and _a_code(pieces[at + 2]):
            pieces[at + 2] = "..."
    return "/".join(pieces)


# What a document, a shared link or a mail is opened by can look just like a sign-in code: such a piece doesn't leave the
# Mac either. A stand-in goes in its place ("hidden-qzv3"), and the address is the real one again when it comes back whole.
_CHUNK = re.compile(r"[A-Z]?[a-z]+|[A-Z]+|\d+")
_stand_ins: "OrderedDict[str, str]" = OrderedDict()      # address as passed on -> the real one
_pieces: "OrderedDict[str, str]" = OrderedDict()         # piece -> its stand-in
_count = itertools.count(1)
STAND_INS = 500
_RUN = "".join(random.choices("bcdfghjkmnpqrstvwxz", k=3))      # (one from before a restart must not open another page)
_HIDDEN = re.compile(r"\bhidden-[a-z]{3}\d+\b")


def _random(piece: str, least: int = 16) -> bool:
    """Letters and digits nobody would write: 1aB2cD3eF4gH5iJ6, 4f9a01c2deadbeef, a UUID (not iphone-15-pro-max-case)."""
    bare = re.sub(r"[^A-Za-z0-9]", "", piece)
    if len(bare) < least or re.search(r"[^\x21-\x7e]", piece):
        return False
    if re.fullmatch(r"[0-9a-fA-F-]+", piece) and re.search(r"\d", bare) and re.search(r"[a-fA-F]", bare):
        return True
    for part in re.split(r"[^A-Za-z0-9]+", piece):
        if len(part) >= 16 and part.isalpha() and len(_CHUNK.findall(part)) / len(part) >= 0.4:      # kQzLmNpRtVwXyBcDfGhJ
            return True
        if len(part) >= least and (part.isdigit() or len({"d" if c.isdigit() else "u" if c.isupper() else "l" for c in part}) == 3
                                   or len(part) >= 24 and part.isalpha() and (part.islower() or part.isupper())):
            return True
    return len(_CHUNK.findall(bare)) / len(bare) >= 0.3 and any(c.isdigit() for c in bare) and any(c.isalpha() for c in bare)


def _stand_in(piece: str) -> str:
    with _lock:
        if piece not in _pieces:
            _pieces[piece] = f"hidden-{_RUN}{next(_count)}"
            while len(_pieces) > STAND_INS:
                _pieces.popitem(last=False)
        return _pieces[piece]


def _hide(text: str, least: int = 16) -> str:
    """A path or a value with a stand-in for each piece that looks random."""
    return "/".join(_stand_in(piece) if _random(urllib.parse.unquote(piece), least) else piece for piece in text.split("/"))


def shown(url: str) -> str:
    """An address as it is passed on: nothing that looks like a sign-in or reset code, and a stand-in for any other piece
    that looks random. `real` turns it back."""
    clean = _clean(url)
    parts = urllib.parse.urlsplit(clean)
    least = 8 if any(_CODE_COMES.search(piece) for piece in parts.path.split("/")) else 16
    query = urllib.parse.urlencode([(k, _hide(v, least)) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)])
    passed = urllib.parse.urlunsplit((parts.scheme, parts.netloc, _hide(parts.path), query, _hide(parts.fragment)))
    if passed != clean:
        with _lock:
            _stand_ins.pop(passed.rstrip("/"), None)
            _stand_ins[passed.rstrip("/")] = clean
            while len(_stand_ins) > STAND_INS:
                _stand_ins.popitem(last=False)
    return passed


def real(url: str) -> str:
    """The address to open for one that was passed on with a stand-in in it: only the very same address, so that what is
    behind the stand-in goes to its own site and nowhere else. Any other address stays as it is."""
    if not _HIDDEN.search(str(url)):
        return url
    asked = str(url).strip().rstrip("/.,")                # (a full stop or a slash of the model's own)
    with _lock:
        found = _stand_ins.get(asked) or _stand_ins.get("https://" + asked)
    if found:
        from mint.core import recent
        recent.note_urls(found)                         # (shown to the model, if not word for word)
    return found or url


def real_in(value):
    """Words that are written or sent for the user (a mail, a note, a field): each address in them as it really is."""
    if isinstance(value, dict):
        return {k: real_in(v) for k, v in value.items()}
    if isinstance(value, list):
        return [real_in(v) for v in value]
    if not isinstance(value, str) or not _HIDDEN.search(value):
        return value

    with _lock:
        pairs = sorted(_stand_ins.items(), key=lambda pair: -len(pair[0]))
    for passed, clean in pairs:
        if (bare := passed.partition("://")[2]) in value:
            # Only this very address: not one that goes on, and not one inside another site's (?u=https://...).
            there = re.compile(rf"(?<![A-Za-z0-9=/?&%#@.+~$-])(https?://)?{re.escape(bare)}{_ENDS}")
            value = there.sub(lambda m, clean=clean.rstrip("/"): clean if m[1] else clean.partition("://")[2], value)
    return value


_ENDS = r"(?![?_~/.:&=#%+@$!*-]*[A-Za-z0-9])"          # (a "?" or a "_" after it ends it, "?to=x" goes on)
def names_an_address(text: str) -> bool:
    """Is an address with a stand-in in these words?"""
    return bool(re.search(rf"[/.]\S*\bhidden-{_RUN}\d", text))


def hidden_again(text: str) -> str:
    """What is said about an address `real` turned back: as it was passed on, also when it was cut short or goes on."""
    with _lock:
        pairs, pieces = list(_stand_ins.items()), list(_pieces.items())
    for passed, clean in sorted(pairs, key=lambda pair: -len(pair[1])):
        text = text.replace(clean.rstrip("/"), passed)
    for piece, stand_in in sorted(pieces, key=lambda pair: -len(pair[0])):
        text = text.replace(piece, stand_in)
    for piece, stand_in in pieces:                         # (only then: two of them can begin alike)
        at = text.find(piece[:CUT]) if len(piece) > CUT else -1
        while at >= 0:
            end = at + CUT
            while end < len(text) and end - at < len(piece) and text[end] == piece[end - at]:
                end += 1
            if _CUT_HERE.match(text, end):                  # (what goes on is another number or name, and the user's own)
                text = text[:at] + stand_in + text[end:]
                end = at + len(stand_in)
            at = text.find(piece[:CUT], end)
    return text


def as_said(text: str, given: str) -> str:
    """What a model wrote to be typed for the request `given`: with what the stand-ins in that request stand for. A part of an
    address only goes into an address of its own site. What can't be turned back stays (`names_a_part`)."""
    text = real_in(text)
    with _lock:
        parts = {stand_in: piece for piece, stand_in in _pieces.items() if re.search(re.escape(stand_in) + r"(?!\d)", given)}
        passed = list(_stand_ins)

    def back(m) -> str:
        stand_in = m[0]
        if stand_in not in parts:
            return stand_in
        before = re.split(r"[\s<>\"'“”()\[\]{}`*]", text[:m.start()])[-1]
        if not re.search(r"[/@]|[^\s.]\.[^\s.]+[:?#]", before):                   # by itself: not the beginning of an address either
            return stand_in if re.match(r"[.@/:%]\w", text[m.end():]) else parts[stand_in]
        site = host_of(before if "://" in before else "https://" + before)
        if not any(host_of(url) == site and re.search(re.escape(stand_in) + r"(?!\d)", url) for url in passed):
            return stand_in
        return urllib.parse.quote(parts[stand_in], safe="-_.~") if "?" in before else parts[stand_in]
    return _HIDDEN.sub(back, text)


def names_a_part(value) -> bool:
    """Is there still a stand-in in it, which means nothing to anybody else?"""
    if isinstance(value, (dict, list)):
        return any(names_a_part(v) for v in (value.values() if isinstance(value, dict) else value))
    return isinstance(value, str) and f"hidden-{_RUN}" in value


ONLY_A_PART = "nothing was written: \"hidden-...\" is only a part of a link and means nothing to anyone else. Give that link whole, " \
    "exactly as it was given to you, or leave that part out."


CUT = 10                      # this much of a piece is still recognised as it
_CUT_HERE = re.compile(r"$|…|\.\.\.|[\"'”’»]")


def hidden_in(value):
    """`hidden_again` for everything in a structure that goes to a model."""
    if isinstance(value, dict):
        return {k: hidden_in(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [hidden_in(v) for v in value]
    return hidden_again(value) if isinstance(value, str) else value


def _clean(url: str) -> str:
    """Without what looks like a sign-in or reset code. (#inbox/... is a place, and stays.)"""
    parts = urllib.parse.urlsplit(url)
    codes = any(_secret(k, v) for k, v in urllib.parse.parse_qsl(parts.fragment.replace("?", "&")))
    kept = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
            if not _secret(k, v) and len(v) <= 80]
    netloc = parts.netloc.rpartition("@")[2]
    place = _PLACE.fullmatch(parts.fragment) if not codes else None
    fragment = _without_codes(parts.fragment) if place and not _a_code(place[1] or "") else ""
    return urllib.parse.urlunsplit((parts.scheme, netloc, _without_codes(parts.path), urllib.parse.urlencode(kept), fragment))


def text(found: list[tuple[str, str]], asked: str = "") -> str:
    """The entries for the model, with whether each site answers now: framed, since titles are the sites' own words."""
    from mint.core import recent, untrusted
    if not found:
        return f"nothing matches \"{asked}\""
    alive = alive_now([url for _title, url in found])
    lines = "\n".join(f"- {_title(title) or '(no title)'} {_cut(shown(url))}{'' if alive[host_of(url)] else '  [NOT ANSWERING now]'}"
                      for title, url in found)
    recent.note_urls(lines)
    note = "\n(\"hidden-...\" stands for a part that stays on this Mac: to open, write or send that address, give it exactly as it " \
        "is written here.)" if _HIDDEN.search(lines) else ""
    return untrusted.wrap("found", lines) + note


def _title(title: str) -> str:
    """A page without a title goes by its address in the history: no code gets out that way."""
    words = [_cut(shown(w)) if re.match(r"https?://", w, re.I) else
             _hide(_without_codes(w.split("?")[0])) if "/" in w else _hide(w) for w in title.split()]
    return " ".join(words)


def _cut(passed: str) -> str:
    """At most 200 characters; one with a stand-in opens only whole."""
    return passed if _HIDDEN.search(passed) and len(passed) <= 600 else passed[:200]


def alive_now(urls: list[str]) -> dict[str, bool]:
    """site -> does it answer, all asked at the same time."""
    from concurrent.futures import ThreadPoolExecutor
    hosts = {host_of(url): url for url in urls}
    with ThreadPoolExecutor(max_workers=12) as pool:
        return dict(zip(hosts, pool.map(answers, hosts.values())))


# --- every way at once ------------------------------------------------------------------------------------------

WEB = 6                       # web results passed on
WAYS = 14.0                   # s for the slowest way; what is there by then is what counts


_ahead: "OrderedDict[str, tuple[float, dict]]" = OrderedDict()      # looked up while the user was still speaking (app/early.py)
HISTORY = "Visited by the user, newest first"
AHEAD = 60.0                  # s it is good for


def ready_key(asked: str, bundle: str) -> str:
    """"Hi Anime" and "hianime website" in one browser are one look."""
    return f"{squash((wordings(asked) or [asked])[0])} {bundle}"


def _ways(asked: str, words: str, working: str, look: bool = True) -> dict:
    web = {"On the web": lambda: _web(asked)}
    return {"Open in the user's tabs now": lambda: _open_tabs(asked, words, working),
            HISTORY: lambda: search(asked, words, working), **web} if look else web


def look_ahead(asked: str, words: str = "") -> None:
    """Begin what `find` will be asked for in a moment: the ways that show nothing. (The history is a page in a tab: only
    once the user has finished speaking.) Nothing waits for it."""
    from concurrent.futures import ThreadPoolExecutor

    from mint.screen import browser_page as page
    key = ready_key(asked, page._choose("https://history.invalid/", words, ""))
    pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="find-ahead")
    begun = {title: pool.submit(way) for title, way in _ways(asked, words, "").items() if title != HISTORY}
    pool.shutdown(wait=False)
    with _lock:
        _ahead[key] = (time.monotonic(), begun)
        while len(_ahead) > 4:
            _ahead.popitem(last=False)


def _looked_ahead(asked: str, words: str, working: str) -> dict:
    """What `look_ahead` began for this very question in this browser: used once (asked again, Mint looks again)."""
    if not _ahead:
        return {}
    from mint.screen import browser_page as page
    with _lock:
        when, begun = _ahead.pop(ready_key(asked, page._choose("https://history.invalid/", words, working)), (0.0, {}))
    return begun if time.monotonic() - when < AHEAD else {}


NO_SEARCH = ("the search service doesn't answer this Mac right now, which says nothing about the site. Search in the browser "
             "yourself (goto a search site with the name in it), read what it lists and open the right one; no need to ask the user")


def find(asked: str, words: str = "", working: str = "", look: bool = True) -> str:
    """A site or a page by its name, every way at the same time: what the user visited, their open tabs and the web,
    each with whether it answers now -> the text for the model. look: False = the web only (another app's request)."""
    from concurrent.futures import ThreadPoolExecutor
    pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="find-site")
    until, said, begun = time.monotonic() + WAYS, [], _looked_ahead(asked, words, working) if look else {}

    def one(title: str, way) -> list:
        if title in begun:
            try:
                if found := begun[title].result(WAYS / 2):
                    return found
            except Exception:
                log.debug("looked ahead in vain: %s", title, exc_info=True)
        return way()
    ways = {title: pool.submit(one, title, way) for title, way in _ways(asked, words, working, look).items()}
    for title, way in ways.items():
        try:
            found = way.result(max(0.1, until - time.monotonic()))
        except Exception as error:
            log.info("find: %s: %s", title, str(error)[:120])
            said.append(f"{title}: " + (NO_SEARCH if title == "On the web" else "couldn't look"))
            continue
        said.append(f"{title}: {text(found, asked)}")
    pool.shutdown(wait=False)
    return "\n".join(said)


def _open_tabs(asked: str, words: str, working: str) -> list[tuple[str, str]]:
    from mint.screen import browser_page as page
    from mint.tools import harness
    bundle = page._choose("https://history.invalid/", words, working)
    app = page.running(bundle) if not page.ruled_out(harness._BROWSERS.get(bundle, ("", ""))[0]) else None
    tabs = harness._tabs(app, private=False) if app is not None else []
    wanted = wordings(asked)[:2]
    return [(t["title"][:120], t["url"]) for t in tabs if t["url"].startswith(("http://", "https://"))
            and any(_fits(q, t["title"], t["url"]) for q in wanted)][:5]


def _web(asked: str) -> list[tuple[str, str]]:
    from mint.agents import tools
    found = re.findall(r"^\d+\. (.*)\n\s+(https?://\S+)", tools.web_search(asked, WEB + 2), re.M)
    return [(" ".join(title.split())[:120], url) for title, url in found][:WEB]


# --- an address from memory ------------------------------------------------------------------------------------

def host_of(url: str) -> str:
    try:
        return (urllib.parse.urlsplit(url).hostname or "").lower().rstrip(".").removeprefix("www.")
    except ValueError:
        return ""


def _label(host: str) -> str:
    """The site's own name in its address: hianime in hianime.to, bbc in news.bbc.co.uk."""
    labels = host.split(".")
    cut = 3 if len(labels) > 2 and len(labels[-2]) <= 3 and len(labels[-1]) == 2 else 2
    return labels[-cut] if len(labels) >= cut else host


def better(url: str, found: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """The visited pages that are the site this made-up address was meant to be: the same name with another ending or
    a few letters more ("apple" isn't "pineapple"). Empty when they go to this very site, or a part of it."""
    label = squash(_label(host_of(url)))
    if goes_there(url, found) or len(label) < 4:
        return []

    def alike(other: str) -> bool:
        short, long = sorted((label, other), key=len)
        return len(short) >= 4 and long.startswith(short) and len(long) - len(short) <= 3
    return [(t, u) for t, u in found if alike(squash(_label(host_of(u))))]


def _site(host: str) -> str:
    """apple.com for developer.apple.com."""
    label = _label(host)
    return host[host.rfind(f"{label}."):] if label != host else host


def goes_there(url: str, found: list[tuple[str, str]]) -> bool:
    return _site(host_of(url)) in {_site(host_of(u)) for _t, u in found}


_let: dict[str, float] = {}      # site -> when it was held back: asked for once more, it opens
LET = 180.0
_answered: dict[str, tuple[float, bool]] = {}      # site -> (when it was asked, whether it answered)
KEEP = 60.0
_lock = threading.Lock()


def doubt(url: str, words: str, working: str = "", look: bool = True) -> str:
    """'' to open this address, else why not and what to open instead. Only for a site nobody named: not in the
    user's words, not on a page Mint read, not one everybody knows. look: False = not in the user's history (a job
    another app asked for)."""
    from mint.core import recent
    from mint.screen import browser_page as page
    host = host_of(url)
    if not host or "." not in host or re.fullmatch(r"[\d.]+", host) or host.endswith(_LOCAL) or \
            _label(host) in page._KNOWN or page._named(host, words) or recent.site_shown(host):
        return ""
    again = time.monotonic() - _let.get(host, -1e9) < LET
    alike: list = []
    if look and not again:
        try:
            found = search(_label(host), words, working)
            alike = better(url, found)
            if goes_there(url, found):
                return ""
        except Exception as error:
            log.info("no look in the history: %s", str(error)[:120])
    if alike:
        _let[host] = time.monotonic()
        log.info("an address from memory: the user visits another site of that name")
        return (f"nothing was opened: you wrote {host} from memory, and the user's browser knows another site of that "
                f"name. Open that one if it answers; if it doesn't, use find: {text(alike[:5], host)}")
    if again or answers(url):
        return ""
    _let[host] = time.monotonic()
    log.info("an address from memory that doesn't answer")
    return (f"nothing was opened: {host} doesn't answer. You wrote that address from memory; find the site by its name "
            "instead (find, or a web search), and open the one that fits what the user said")


def answers(url: str) -> bool:
    """Does the site take a connection? False only when it surely doesn't (no such name, or silence); behind a proxy
    the browser reaches more than Mint can see, so there it is not asked."""
    host = host_of(url)
    if not host or urllib.request.getproxies().get("https"):
        return True
    with _lock:
        when, was = _answered.get(host, (-1e9, True))
    if time.monotonic() - when < KEEP:
        return was
    took = _connects(url) or not _online()             # nothing answers at all: it is the line, not the site
    with _lock:
        _answered[host] = (time.monotonic(), took)
    return took


def _connects(url: str) -> bool:
    said: list = []
    try:
        port = urllib.parse.urlsplit(url).port
    except ValueError:
        return True                                    # no address at all: opening it says so
    port = port or (80 if url.lower().startswith("http:") else 443)

    def ask() -> None:
        try:
            socket.create_connection((urllib.parse.urlsplit(url).hostname, port), ANSWERS).close()
            said.append(True)
        except (socket.gaierror, TimeoutError):
            said.append(False)
        except Exception:
            said.append(True)                          # refused, no route: the browser's own page says it better
    thread = threading.Thread(target=ask, name="site-answers", daemon=True)
    thread.start()
    thread.join(ANSWERS + 1.0)
    return bool(said and said[0])


def silent(pid: int | None) -> str:
    """The site the browser's tab in front is waiting for, when it isn't answering at all ('' when it is, or when
    that can't be told)."""
    from mint.screen import browser_page as page
    from mint.tools import harness
    app = page.browser_of(pid)
    name, family = harness._BROWSERS.get(str(app.bundleIdentifier()), ("", "")) if app is not None else ("", "")
    if family == "chrome":                             # (the tab knows: its accessibility still shows the page before)
        ok, said = harness._osascript(f'tell application "{name}" to return loading of active tab of front window', 4)
        if not ok or said.strip() != "true":
            return ""
    elif app is None or not page.loading(pid):
        return ""
    url = harness._tab_info(app)[0]
    return host_of(url) if url.startswith(("http://", "https://")) and not answers(url) else ""


def _online() -> bool:
    for host in ("www.google.com", "www.apple.com"):
        try:
            socket.create_connection((host, 443), 1.5).close()
            return True
        except OSError:
            continue
    return False
