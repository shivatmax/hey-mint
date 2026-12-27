# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Short-term working context: what the user and Mint were just looking at.

"Find my movies", "open it", "recommend from my local movies", "give me three, in order": every follow-up leans on
the folder, files or answer of the step before. Tools that list, find or open something note it here
(`note_listing`, `note_opened`, `note_result`); `snapshot()` is the few lines handed to the voice model with the
request's first tool result and find_tools' answer, and `is_followup()` / `groups()` let the router keep the tool
groups of the previous request for a follow-up without asking a model. Pure Python, no macOS imports; kept in
memory only and forgotten after `MAX_AGE` seconds.
"""

from __future__ import annotations

import re
import threading
import time
from collections import OrderedDict
from urllib.parse import parse_qsl, urlencode, urlsplit

MAX_AGE = 900.0            # seconds a note stays "recent"
NAMES = 25                 # file names kept from a listing
_lock = threading.Lock()
_state: dict = {"listing": None, "opened": None, "result": None, "groups": None, "followup_at": None}


def reset() -> None:
    with _lock:
        _state.update(listing=None, opened=None, result=None, groups=None, followup_at=None)
        _shown.clear()
        _searched_at[0] = -1e9


def _fresh(entry, max_age: float = MAX_AGE):
    return entry if entry and time.monotonic() - entry["at"] <= max_age else None


def note_listing(where: str, names: list[str], title: str = "", total: int | None = None, kind: str = "") -> None:
    """A folder was listed (or files found): `where` is the folder as the user sees it (~/Downloads/Movies)."""
    names = [n for n in names if not str(n).startswith(".")]
    with _lock:
        _state["listing"] = {"where": where, "names": list(names)[:NAMES], "title": title,
                             "total": total if total is not None else len(names), "kind": kind,
                             "at": time.monotonic()}


def note_opened(path: str) -> None:
    with _lock:
        _state["opened"] = {"path": path, "at": time.monotonic()}


_URL = re.compile(r"https?://(?:[^\s\"'<>()\]}|]|\([^\s\"'<>()]*\))+", re.I)      # with whole (brackets) in it
_ERROR = re.compile(r"^(?:HTTP [45]\d\d\b|The page answered HTTP [45]|FAILED|Could ?n[o']t"
                    r"|STILL RUNNING|ALREADY RUNNING|NOT RUN)", re.M)        # ...or no answer yet
_TRACKING = re.compile(r"^(?:utm_\w+|authuser|fbclid|gclid|si|feature|ref|ref_src)$", re.I)
_READS = {"read_url", "fetch_url"}
_SEARCHES = _READS | {"web_search", "web_answer"}
_shown: OrderedDict[str, None] = OrderedDict()     # address_key of the addresses seen in tool answers, newest last
_searched_at = [-1e9]
MAX_SHOWN = 500


def address_key(url: str) -> str:
    """The page an address names: host, path, the query without tracking, an app's #/ route. '' when it is no address."""
    text = str(url or "").strip().rstrip(".,;:!?*`")
    try:
        parts = urlsplit(text if "://" in text else "https://" + text)
        host = (parts.hostname or "").removeprefix("www.")
        query = sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not _TRACKING.match(k))
    except ValueError:
        return ""
    if not host:
        return ""
    route = "#" + parts.fragment if parts.fragment.startswith(("/", "!")) else ""
    return host + parts.path.rstrip("/").lower() + ("?" + urlencode(query) if query else "") + route


def _strings(value) -> list[str]:
    """Every text in a call's arguments, however deep."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, (list, tuple)):
        return [text for item in value for text in _strings(item)]
    return [value] if isinstance(value, str) else []


def note_urls(text: str, tool: str = "", args: dict | None = None) -> None:
    """Addresses a tool really showed (a search, a page, the open tabs, a skill): page_check trusts these. An address
    in the call itself proves nothing when it comes back ("Now on ...", "HTTP 404 for ...", "Started: open ..."): it
    counts only when its page was read."""
    text = str(text)
    found = [key for key in map(address_key, _URL.findall(text)) if key]
    asked = {address_key(v) for v in (args or {}).values() if isinstance(v, str) and "." in v and " " not in v.strip()}
    written = asked | {address_key(url) for value in _strings(args or {}) for url in _URL.findall(value)}
    failed = bool(_ERROR.search(text[:600]))
    keys = [key for key in found if key not in written]
    if tool in _READS and not failed:
        keys += sorted(asked - {""})
    with _lock:
        if tool in _SEARCHES and not failed:
            _searched_at[0] = time.monotonic()
        for key in keys:
            _shown.pop(key, None)
            _shown[key] = None
        while len(_shown) > MAX_SHOWN:
            _shown.popitem(last=False)


def was_shown(url: str) -> bool:
    with _lock:
        return address_key(url) in _shown


def site_shown(host: str) -> bool:
    """Did a tool show any page of this site?"""
    with _lock:
        return any(re.split(r"[/?#]", key, maxsplit=1)[0] == host for key in _shown)


def searched(within: float) -> bool:
    """Did a tool look something up on the web in the last `within` seconds?"""
    with _lock:
        return time.monotonic() - _searched_at[0] < within


def note_result(tool: str, text: str) -> None:
    """The last tool answer, a few words of it: what "that" and "it" can mean."""
    if tool in ("find_tools", "use_tool") or str(text).startswith("FAILED"):
        return
    with _lock:
        _state["result"] = {"tool": tool, "text": " ".join(str(text).split())[:240], "at": time.monotonic()}


def note_groups(groups: list[str]) -> None:
    """The tool groups the last request that needed any used."""
    if groups:
        with _lock:
            _state["groups"] = {"groups": list(groups), "at": time.monotonic()}


def groups(max_age: float = 300.0) -> list[str]:
    with _lock:
        entry = _fresh(_state["groups"], max_age)
        return list(entry["groups"]) if entry else []


def listing() -> dict | None:
    with _lock:
        entry = _fresh(_state["listing"])
        return dict(entry) if entry else None


# --- follow-ups -------------------------------------------------------------------------------------------------

_REFERENCE = re.compile(r"\b(those|these|that one|this one|the first|the second|the third|the last|"
                        r"the other|first one|second one|third one|last one|the folder|the list|the ones?|"
                        r"from (?:my|the) (?:local |downloaded )?(?:list|folder|files?))\b")
# "it" and "them" refer back only as the object of an action ("open it", "tell me about them"), not in "what time is it".
_OBJECT = re.compile(r"\b(?:open|play|read|show|send|share|attach|move|copy|delete|rename|reveal|summari[sz]e|watch|"
                     r"find|list|check|start|run|put|take|pick|choose|rank|rate|sort|compare|about|from|of|with) (?:me )?(?:it|them)\b")
_ONLINE = re.compile(r"\b(web|online|internet|google|search the|look up|latest|news|trending|imdb|rotten|"
                     r"reviews?|agents?|delegate|sub-agent|codex|claude|astra|luna|sage|cody)\b")
FOLLOWUP_WORDS = 14


# What a folder of one kind is called: "movies", "films" and "videos" are the same folder. Only nouns that name the
# kind of thing: "show", "watch", "note", "report", "file" are everyday words and prove nothing.
TOPICS = {"video": {"movie", "film", "video", "episode", "cinema"},
          "audio": {"song", "music", "track", "album", "playlist", "audio", "podcast"},
          "image": {"photo", "picture", "image", "pic", "wallpaper"},
          "doc": {"document", "doc", "pdf"}}
TOPIC_WORDS = 25           # a topic match with the open folder counts in a request this long
# The request must also ASK something of the listing: choose, recommend, play, open, find, rank, or what to watch.
_ASKS = re.compile(r"\b(recommend\w*|suggest\w*|pick|choose|which|play|open|find|list|rank\w*|best|top|shortest|"
                   r"watch|delete|rename|reveal|read|start|how (?:long|big|old) is|tell me about|"
                   r"longest|newest|oldest|biggest|smallest|(?:can|could|should|want to|to) (?:i )?(?:watch|see|hear|"
                   r"listen)|(?:something|anything) to (?:watch|listen))\b")
_GENERIC_TITLE = {"files", "file", "downloads", "documents", "desktop", "folder", "stuff", "media", "show", "watch",
                  "note", "notes", "report", "paper", "series", "list", "recent", "items", "untitled"}
_CHOOSE = re.compile(r"\b(?:(?:which|best|pick|choose|favou?rite|top) (?:the )?ones?|pick one|one for me|"
                     r"(?:should|can|could|shall) (?:i|we) (?:watch|play|listen|read|see)|"
                     r"what (?:should|can) (?:i|we) (?:watch|play|listen|read|see)|"
                     r"(?:something|anything|stuff|what|which)\b.*\bto (?:watch|play|listen|read))\b")
CHOOSE_WORDS = 10
_UNITS = r"(?! (?:minutes?|mins?|seconds?|hours?|days?|weeks?|months?|more|times?|percent|dollars?|bucks))"
_RANKING = re.compile(r"\b(?:give me (?:the )?(?:top )?(?:two|three|four|five|\d+)\b" + _UNITS + r"|"
                      r"(?:two|three|four|five|\d+) (?:recommendations?|suggestions?|picks?|options?|choices)|"
                      r"top (?:two|three|four|five|\d+)\b" + _UNITS + r"|in (?:the )?order(?! to\b)|"
                      r"rank(?:ed|ing)?\b|order also|shortest|longest|biggest|smallest|newest|oldest)")
_OTHER_TARGET = re.compile(r"\bfor (?:an? |my |our |his |her |their )\w+|"
                           r"\bfor (?:dinner|lunch|breakfast|brunch|christmas|birthday|work|school|tonight|today|tomorrow)\b")
_via = threading.local()      # .continuity is True when only the continuity window made the last answer True
CONTINUITY = 180.0         # seconds after a follow-up in which a bare ranking ask continues it
RANKING_WORDS = 25
_WEAK = ("the list", "the folder", "the ones", "the one")      # references that prove little on their own


def _stem(word: str) -> str:
    for end in ("ies", "es", "s"):
        if len(word) > len(end) + 2 and word.endswith(end):
            return word[:-len(end)] + ("y" if end == "ies" else "")
    return word


_JUNK = re.compile(r"[\[({]|\b(?:19|20)\d\d\b|\b(?:2160p|1080p|720p|480p|4k|x26[45]|h26[45]|hevc|web[ -]?dl|webrip|"
                   r"blu-?ray|brrip|bdrip|hdrip|dvdrip|hdtv|dual|audio|esubs?|hindi|english|unrated|proper|remux|"
                   r"aac|ddp?\d)\b")
_PHRASAL = re.compile(r"\b(?:set|pick|look|give|speak|open|show|wake|make|cheer|hurry|turn|stand|back|clean|shut|line|"
                      r"sign|keep|catch|end|pull|bring|add|sum|dress|fill|heat|warm|power|boot|start|clear|round|"
                      r"hold|pop|come|get|go|grow|mix|screw|take) (?:up|on|in|out|off)\b")
_PRONOUN_TITLES = {"us", "me", "it", "we", "he", "she", "i", "you", "they", "him", "her", "them", "my", "so", "do"}
_TITLE_VERB = r"(?:play|open|watch|delete|rename|reveal|start|read|show|how long is|how big is|about)"


_BRACKETS = re.compile(r"^\s*((?:\[[^\]]*\]\s*)+)")
_TLDS = ("com", "net", "org", "cc", "mx", "to", "io", "me", "tv", "in", "co", "xyz", "info", "biz", "ws", "se",
         "org.uk", "co.uk", "nl", "ru", "pw", "lol", "app", "club", "pro", "cx", "vip", "wf", "fm", "ag", "is", "la")
_SITE = re.compile(r"^\s*((?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:" + "|".join(t.replace(".", r"\.") for t in _TLDS)
                   + r")|www\.[a-z0-9.-]+)\s*[-\u2013\u2014]\s+", re.I)


def _cut(text: str) -> int:
    """Where a release name's title ends (the first year, bracket or quality tag), or len(text). A year at the very
    start is part of the title ('1917 (2019)', '2012 (2009)', '300 1080p'): the cut comes after it."""
    found = _JUNK.search(text)
    if found and found.start() == 0 and re.match(r"(?:19|20)\d\d\b", text):
        found = _JUNK.search(text, found.end())
    return found.start() if found else len(text)


def _head(text: str) -> str:
    """The title part of a release name: lower case, up to the first year, bracket or quality tag."""
    low = text.lower().lstrip()
    return low[:_cut(low)]


def _has_title(text: str) -> bool:
    """Real title words are left in `text` (not just a year, a number or release tags)."""
    return bool(re.search(r"[a-z]{2}|\d", _head(text)))


_GROUPS = {"yts", "yify", "rarbg", "eztv", "ettv", "bollyflix", "vegamovies", "psa", "ion10", "galaxytv", "tgx"}


def _looks_like_group(text: str) -> bool:
    """A release group or site tag ('YTS.MX', 'RARBG', 'x-site'), not a title in brackets ('REC', 'Se7en')."""
    low = text.lower().strip()
    return "." in low or "-" in low or low.split(" ")[0] in _GROUPS


def strip_release_prefix(name: str) -> str:
    """'[YTS.MX] Heat (1995).mkv' and 'www.Site.cc - Heat (1995).mkv' -> 'Heat (1995).mkv'. A leading [group] is
    dropped only when title words follow it: '[REC] (2007).mkv' and '[REC] 2 (2009).mkv' are the titles 'REC' and
    'REC 2'. A 'site.tld -' prefix goes only when it ends in a real top-level domain and a title follows
    ('Mad.Max - Fury.Road' and 'Dr.No - 1962' are not sites)."""
    text = str(name)
    found = _BRACKETS.match(text)
    if found:
        rest = text[found.end():]
        groups = re.findall(r"\[([^\]]*)\]", found.group(1))
        words = bool(re.search(r"[a-z]{2}", _head(rest)))
        numbers = _has_title(rest) and not words
        # '[YTS.MX] 21 (2008)': a number after a release group is the title; '[REC] 2 (2009)': after a title, a sequel.
        if words or (numbers and groups and _looks_like_group(groups[-1])):
            text = rest
        else:
            text = f"{groups[-1]} {rest}".strip() if groups else rest
    site = _SITE.match(text)
    if site and _has_title(text[site.end():]):
        text = text[site.end():]
    return text if text.strip() else str(name)


def _title(name: str) -> str:
    """'The Dark Knight.mkv' -> 'the dark knight'; 'Hot Fuzz Dual Audio 720p [x].mkv' and 'Hot Fuzz, 2007, 720p' ->
    'hot fuzz': the words before the extension, the year, the quality and release tags."""
    if str(name).startswith("."):
        return ""
    text = strip_release_prefix(str(name)).lower().split(",")[0].strip().rstrip("/")
    text = re.sub(r"\.[a-z0-9]{2,4}$", "", text)
    text = re.sub(r"[._]+", " ", text)
    return " ".join(_head(text).split()).strip(" -")


def _flat(text: str) -> str:
    """Lower case, punctuation as spaces ('Kick-Ass' == 'kick ass'), apostrophes dropped."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", re.sub(r"['\u2019]", "", str(text).lower())).split())


def _mentions_listing(text: str) -> bool:
    """The request names the listing: a kind noun for what the folder holds (a folder of video files = movie, film,
    video; "movie" ~ "Movies"), the folder's own title word, or a file's title as whole words ("play hot fuzz").
    A short or one-word title ("Up", "Heat") must be the object of a verb ("play heat"): "set up" is not "Up"."""
    lst = listing()
    if not lst:
        return False
    asked = {_stem(w) for w in re.findall(r"[a-z]{3,}", text)}
    title = {_stem(w) for w in re.findall(r"[a-z]{4,}", str(lst["title"]).lower())} - _GENERIC_TITLE
    if asked & (title | TOPICS.get(lst.get("kind") or "", set())):
        return True
    plain = _PHRASAL.sub(" ", text)           # "set up the printer" does not name a movie called Up
    flat = _flat(plain)
    for name in lst["names"]:
        found = _flat(_title(name))
        if len(found) < 2:
            continue
        spelled = re.escape(found)
        words = found.split()
        if len(words) >= 2 or len(found) >= 6:
            if re.search(rf"(?<![a-z0-9]){spelled}(?![a-z0-9])", flat):
                return True
            # "play scott pilgrim" for "Scott Pilgrim Vs The World": a leading part of a long title
            for k in range(len(words) - 1, 1, -1):
                lead = " ".join(words[:k])
                if len(words) >= 3 and len(lead.replace(" ", "")) >= 8 and \
                        re.search(rf"(?<![a-z0-9]){re.escape(lead)}(?![a-z0-9])", flat):
                    return True
        elif found in _PRONOUN_TITLES:             # "Us", "Me", "It": only with a kind noun ("the movie us")
            if re.search(rf"\b{_TITLE_VERB} (?:the |a |my )?(?:movie|film|file|song|video) {spelled}\b", flat):
                return True
        elif len(found) < 3:                       # "Up": it must end the request ("play up", "watch up the movie")
            if re.search(rf"\b{_TITLE_VERB} (?:(?:the|me|a|my) )?(?:(?:movie|film|file|song|video|one) )?{spelled}"
                         rf"(?: (?:the |a )?(?:movie|film|song|video|file|one))?(?: \(?\d{{4}}\)?)?\s*$", flat):
                return True
        elif re.search(rf"\b{_TITLE_VERB} (?:(?:the|me|a|my) )?(?:(?:movie|film|file|song|video|one) )?{spelled}\b", flat):
            return True
    return False


def _another_group_is_clear(text: str) -> bool:
    """The words alone place the request in a group that is not files ("text mom the list")."""
    try:
        from mint.tools import router
        ranked = router._rank(text)
        return bool(ranked) and router.clear_winner(text) and \
            router._families()[ranked[0][0]].get("label") != "files"
    except Exception:
        return False


def _followup(request: str) -> bool:
    """The request leans on the step before it. Either it is short and refers to the last result ("open it", "from
    those", "the first one"), or - up to TOPIC_WORDS words - it names what the folder holds AND asks something of
    it ("recommend a fun comedy I can watch" after a folder of movies; not "set a timer for the movie"). Neither
    counts when the words clearly belong to another group ("text mom the list", "send it to Sam on WhatsApp"
    is the exception: a pronoun alone still refers back). The kind noun plus an ask is tight enough on its own."""
    text = " ".join(str(request or "").lower().split())
    if not text or not (listing() or groups()):
        return False
    count = len(text.split())
    found = (_REFERENCE.search(text) or _OBJECT.search(text)) if count <= FOLLOWUP_WORDS else None
    if found:
        if found.group(0) not in _WEAK or not _another_group_is_clear(text):
            return True
    if count <= TOPIC_WORDS and _ASKS.search(text) and _mentions_listing(text):
        return not wants_online(text)
    if listing() is not None and count <= RANKING_WORDS and _RANKING.search(text):
        # "rank the cities by population" is not about the listing: it must name it (these, the list, a title, a
        # kind noun) or continue a follow-up from the last few minutes ("recommend from my movies" -> "three, in order").
        named = bool(_REFERENCE.search(text) or _OBJECT.search(text) or _mentions_listing(text))
        if not named:
            if not _continuing() or _OTHER_TARGET.search(text):
                return False
            _via.continuity = True               # one hop: this answer does not extend the window
        return not wants_online(text) and not _another_group_is_clear(text)
    if listing() is not None and count <= CHOOSE_WORDS and _CHOOSE.search(text):
        return not wants_online(text) and not _another_group_is_clear(text)
    return False


def _continuing() -> bool:
    with _lock:
        at = _state.get("followup_at")
    return at is not None and time.monotonic() - at <= CONTINUITY


def is_followup(request: str) -> bool:
    """See _followup. A True answer is remembered for CONTINUITY seconds (conversation continuity)."""
    _via.continuity = False
    found = _followup(request)
    if found and not getattr(_via, "continuity", False):
        with _lock:
            _state["followup_at"] = time.monotonic()
    return found


def wants_online(request: str) -> bool:
    return bool(_ONLINE.search(str(request or "").lower()))


# --- what the model is told -------------------------------------------------------------------------------------

def snapshot() -> str:
    """A few lines for the voice model, '' when nothing recent."""
    with _lock:
        lst, opened, result = _fresh(_state["listing"]), _fresh(_state["opened"]), _fresh(_state["result"])
    lines = []
    if lst:
        shown = "; ".join(lst["names"])
        more = f" (+{lst['total'] - len(lst['names'])} more)" if lst["total"] > len(lst["names"]) else ""
        lines.append(f"Last listed: {lst['where']} - {lst['total']} items: {shown}{more}.")
    if opened:
        lines.append(f"Last opened: {opened['path']}.")
    if result and not lst:
        lines.append(f"Last result ({result['tool']}): {result['text']}")
    if not lines:
        return ""
    if lst:
        lines.append('"My movies / these / those / the first one" mean that listing. For recommendations or '
                     "choices from it, answer straight from the names and your own knowledge: do not search the web "
                     "or start a sub-agent unless the user asks for it, and make at most one web_answer if a fact "
                     "is truly missing.")
    return "[Recent context]\n" + "\n".join(lines)
