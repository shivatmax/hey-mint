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


def note_listing(where: str, names: list[str], title: str = "", total: int | None = None) -> None:
    """A folder was listed (or files found): `where` is the folder as the user sees it (~/Downloads/Movies)."""
    with _lock:
        _state["listing"] = {"where": where, "names": list(names)[:NAMES], "title": title,
                             "total": total if total is not None else len(names), "at": time.monotonic()}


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

_PRONOUN = re.compile(r"\b(it|them|those|these|that|this|that one|this one|the first|the second|the third|the last|"
                      r"the other|first one|second one|third one|last one|another|same|there|the folder|"
                      r"the list|the ones?)\b")
_CHOICE = re.compile(r"\b(recommend\w*|suggest\w*|pick|choose|rank\w*|in order|best|top|which|why|shortest|longest|"
                     r"biggest|smallest|newest|oldest|one|two|three|four|five|more|details?|how many|what about)\b")
_LOCAL = re.compile(r"\b(my|local|locally|downloaded|already (?:have|downloaded)|on my (?:mac|computer|disk)|"
                    r"from (?:my|the) (?:folder|list|files?))\b")
_ONLINE = re.compile(r"\b(web|online|internet|google|search the|look up|latest|news|trending|imdb|rotten|"
                     r"reviews?|agents?|delegate|sub-agent|codex|claude|astra|luna|sage|cody)\b")


def is_followup(request: str) -> bool:
    """The request leans on the step before it ("open it", "from my local movies", "give me three, in order")."""
    text = " ".join(str(request or "").lower().split())
    if not text or not (listing() or groups()):
        return False
    if len(text.split()) <= 14 and (_PRONOUN.search(text) or _CHOICE.search(text)):
        return True
    return bool(_LOCAL.search(text)) and listing() is not None


def wants_online(request: str) -> bool:
    return bool(_ONLINE.search(str(request or "").lower()))


def local_scope(request: str) -> bool:
    """A request about the user's own files that the web or an agent need not touch."""
    text = str(request or "").lower()
    return listing() is not None and bool(_LOCAL.search(text) or _PRONOUN.search(text) or _CHOICE.search(text)) \
        and not wants_online(text)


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
                     "choices from it, answer straight from the names and your own knowledge: no web search or "
                     "sub-agent unless the user asks for one, and at most one web_answer if a fact is truly missing.")
    return "[Recent context]\n" + "\n".join(lines)
