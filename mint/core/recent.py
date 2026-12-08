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

MAX_AGE = 900.0            # seconds a note stays "recent"
NAMES = 25                 # file names kept from a listing
_lock = threading.Lock()
_state: dict = {"listing": None, "opened": None, "result": None, "groups": None}


def reset() -> None:
    with _lock:
        _state.update(listing=None, opened=None, result=None, groups=None)


def _fresh(entry, max_age: float = MAX_AGE):
    return entry if entry and time.monotonic() - entry["at"] <= max_age else None


def note_listing(where: str, names: list[str], title: str = "", total: int | None = None, kind: str = "") -> None:
    """A folder was listed (or files found): `where` is the folder as the user sees it (~/Downloads/Movies)."""
    with _lock:
        _state["listing"] = {"where": where, "names": list(names)[:NAMES], "title": title,
                             "total": total if total is not None else len(names), "kind": kind,
                             "at": time.monotonic()}


def note_opened(path: str) -> None:
    with _lock:
        _state["opened"] = {"path": path, "at": time.monotonic()}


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

_REFERENCE = re.compile(r"\b(it|them|those|these|that one|this one|the first|the second|the third|the last|"
                        r"the other|first one|second one|third one|last one|the folder|the list|the ones?|"
                        r"from (?:my|the) (?:local |downloaded )?(?:list|folder|files?)|in order|ranked?|shortest|longest|biggest|"
                        r"smallest|newest|oldest)\b")
_ONLINE = re.compile(r"\b(web|online|internet|google|search the|look up|latest|news|trending|imdb|rotten|"
                     r"reviews?|agents?|delegate|sub-agent|codex|claude|astra|luna|sage|cody)\b")
FOLLOWUP_WORDS = 14


# What a folder of one kind is called: "movies", "films" and "videos" are the same folder.
TOPICS = {"video": {"movie", "film", "video", "show", "series", "episode", "watch", "cinema", "clip"},
          "audio": {"song", "music", "track", "album", "playlist", "listen", "audio", "podcast"},
          "image": {"photo", "picture", "image", "pic", "screenshot", "wallpaper"},
          "doc": {"document", "doc", "pdf", "file", "paper", "report", "note"}}
TOPIC_WORDS = 25           # a topic match with the open folder counts in a request this long


def _stem(word: str) -> str:
    for end in ("ies", "es", "s"):
        if len(word) > len(end) + 2 and word.endswith(end):
            return word[:-len(end)] + ("y" if end == "ies" else "")
    return word


def _mentions_listing(text: str) -> bool:
    """The request is about what was listed: it names a word of the folder or a file title (movie ~ Movies), or
    the kind of thing the folder holds (a folder of video files = movies, films, videos, "watch")."""
    lst = listing()
    if not lst:
        return False
    named = {_stem(w) for w in re.findall(r"[a-z]{3,}", f"{lst['title']} {' '.join(lst['names'])}".lower())}
    asked = {_stem(w) for w in re.findall(r"[a-z]{3,}", text)}
    if asked & {w for w in named if len(w) >= 4}:
        return True
    return bool(asked & TOPICS.get(lst.get("kind") or "", set()))


def is_followup(request: str) -> bool:
    """The request leans on the step before it: short, and it refers to the last result ("open it", "from those",
    "the first one") - or, up to TOPIC_WORDS words, it is about what the folder holds ("recommend a fun comedy I can
    watch" right after a folder of movies). "Set a timer for five minutes" is neither, whatever was listed."""
    text = " ".join(str(request or "").lower().split())
    if not text or not (listing() or groups()):
        return False
    count = len(text.split())
    if count <= FOLLOWUP_WORDS and _REFERENCE.search(text):
        return True
    return count <= TOPIC_WORDS and _mentions_listing(text)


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
