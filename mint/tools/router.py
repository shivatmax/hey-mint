# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Which tools and how-to a request needs, picked by a small model instead of the voice model's own search.

The voice session declares only a few tools and a short instruction (tool_diet.CORE, config.SYSTEM_INSTRUCTION:
~3k tokens re-read on every tool step, where it used to be ~26k). The rest is grouped in tool_diet.FAMILIES - a
group's tools plus its how-to chunk (guides.py, the modules' PROMPT). For each request this module picks the
groups, and the session hands them over in find_tools' answer and in the context of the request's first tool
result, so the voice model rarely has to search by itself.

Who decides (pref "router"; "auto" by default):
    jev      Jev (TypeSafe) ranks the groups in one call - ~0.2 s - when a TypeSafe key is set
    gemini   a cheap Gemini text model (llm.LITE: flash-lite first) answers with the group ids
    words    word overlap only (also the fallback when the model is unreachable or slow)
Whichever answers, the ids are checked against the real list - a model can't invent a group (jev-ultrafast's
validate_choice). Answers are cached per request text.
"""

from __future__ import annotations

import logging
import math
import re
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field

from mint.core import recent

log = logging.getLogger("mint.tools.router")

MAX_GROUPS = 3
TIMEOUT = 4.0              # seconds the model may take before the word match decides
JEV_FLOOR = 0.12           # a group Jev gives less than this is left out
_pool = ThreadPoolExecutor(2, thread_name_prefix="mint-router")
_ahead = ThreadPoolExecutor(1, thread_name_prefix="mint-router-ahead")     # prefetch: never waits on _pool's slots
_lock = threading.Lock()
_cache: OrderedDict[str, Route] = OrderedDict()
CACHE = 64


@dataclass
class Route:
    groups: list[str] = field(default_factory=list)      # tool_diet.FAMILIES keys, most needed first
    source: str = "words"                                  # jev | gemini | words
    took: float = 0.0


def mode() -> str:
    try:
        from mint.core import prefs
        wanted = str(prefs.get("router") or "auto").lower()
    except Exception:
        wanted = "auto"
    if wanted in ("jev", "gemini", "words"):
        return wanted
    from mint.core import jev
    return "jev" if jev.available() else "gemini"


def _families() -> dict:
    from mint.tools import diet as tool_diet
    return tool_diet.FAMILIES


def options() -> dict[str, str]:
    """g0, g1... -> a one-line description of the group: what it is for and its tools."""
    out = {}
    for i, (family, info) in enumerate(_families().items()):
        hint = f" - {info['hint']}" if info.get("hint") else ""
        out[f"g{i}"] = f"{family}{hint} (tools: {', '.join(info['tools'])})"
    return out


def _ids_to_groups(ids) -> list[str]:
    names = list(_families())
    groups = []
    for gid in ids or []:
        text = str(gid).strip().lower()
        if text.startswith("g") and text[1:].isdigit() and int(text[1:]) < len(names):
            family = names[int(text[1:])]
            if family not in groups:
                groups.append(family)
    return groups[:MAX_GROUPS]


# --- the deciders -----------------------------------------------------------------------------------------------

_INSTRUCTIONS = ("A voice assistant on a Mac has a few tools of its own (open apps and sites, click, type, scroll, "
                 "read the window, look at the screen) and these groups of further tools and how-tos. Which group "
                 "does `request` need? Pick the group whose tools would do the job; choose none for chat, a "
                 "question it can answer from knowledge, or a job its own tools already do.")


def _by_jev(request: str) -> list[str] | None:
    from mint.core import jev
    ranked, _ = jev.rank(request, options(), _INSTRUCTIONS, timeout=TIMEOUT)
    if ranked is None:
        return None
    return _ids_to_groups([gid for gid, p in ranked if p >= JEV_FLOOR])


def _by_gemini(request: str) -> list[str] | None:
    from mint.core import llm
    listing = "\n".join(f"{gid}: {text}" for gid, text in options().items())
    prompt = (f"{_INSTRUCTIONS}\n\nGroups:\n{listing}\n\nRequest: {request}\n\n"
              f"Answer JSON only: {{\"ids\": [up to {MAX_GROUPS} group ids, most needed first]}} - [] for none.")
    for model in llm.LITE[:2]:
        if time.monotonic() < llm._busy.get(model, 0):
            continue
        try:
            from google.genai import types
            # Minimal thinking: ~0.9 s on flash-lite (9 Oct); its default thinking took 2-18 s.
            reply = llm.client().models.generate_content(
                model=model, contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0, response_mime_type="application/json", max_output_tokens=60,
                    thinking_config=types.ThinkingConfig(thinking_level="minimal"),
                    automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True)))
            answer = llm.parse_json(str(reply.text or "{}"))
            return _ids_to_groups(answer.get("ids") if isinstance(answer, dict) else answer)
        except Exception as error:
            log.info("router %s: %s", model, str(error)[:120])
            if any(code in str(error) for code in ("429", "RESOURCE_EXHAUSTED", "404", "NOT_FOUND")):
                llm._busy[model] = time.monotonic() + 120
    return None


_CHAT = set("how what who why when where which are was were hey hi hello mint thank thanks okay ok yes no good "
            "great nice cool sorry please tell".split())     # words of chat, not of a job


LIVE_FAMILY = "meeting notes, minutes, action items and past meetings"
_LIVE_YES = re.compile(r"(?:(?:ok|okay|yes|yeah|yep|sure|alright|fine)[, ]*)?(?:please )?(?:do it|do that|go ahead|"
                       r"go for it|yes please|create it|make it|send it|add it)(?: now| please)?|"
                       r"(?:not that one|skip (?:it|that)|no,? (?:skip|don'?t)(?: it| that)?)")


def _live_suggestion() -> bool:
    """A suggestion from the call (meeting_live) is waiting for a yes."""
    try:
        from mint.tools import meeting_live
        return meeting_live.last_suggestion() is not None
    except Exception:
        return False


def by_words(request: str, limit: int = MAX_GROUPS) -> list[str]:
    """Groups whose words, label, tools and how-to share words with the request (idf-weighted)."""
    from mint.tools import diet as tool_diet
    if _LIVE_YES.fullmatch(" ".join(str(request or "").lower().split()).strip(" .!")) and _live_suggestion():
        return [LIVE_FAMILY]                       # "OK, do it" right after an in-call suggestion (meeting_live.py)
    wanted = set(tool_diet._words(request)) - _CHAT
    if not wanted:
        return []
    docs = {}
    for family, info in _families().items():
        docs[family] = (set(tool_diet._words(f"{family} {info.get('label', '')} {info['words']} "
                                            f"{' '.join(info['tools'])}")),
                        set(tool_diet._words(tool_diet.guide(family))))
    total = len(docs)
    scores = {}
    for family, (strong, weak) in docs.items():
        score = 0.0
        for word in wanted:
            have = sum(1 for s, w in docs.values() if word in s or word in w)
            if not have:
                continue
            idf = math.log(1 + total / have)
            score += idf * (1.0 if word in strong else 0.25 if word in weak else 0.0)
        if score > 0:
            scores[family] = score
    best = sorted(scores, key=lambda f: -scores[f])
    if not best:
        return []
    floor = max(scores[best[0]] * 0.5, 1.2)              # a lone common word ("open", "my") is no match
    return [f for f in best if scores[f] >= floor][:limit]


# --- route -----------------------------------------------------------------------------------------------------

def _key(request: str) -> str:
    return " ".join(str(request or "").lower().split())[:300]


_OFFLINE_DROP = ("sub-agents", "web, browser and websites", "chat apps", "coding agents", "ChatGPT and Claude apps")
MODEL_WAIT = 1.0           # seconds the model may take, and only when the words and the recent context decided nothing


def _family_of_label(label: str) -> str | None:
    return next((f for f, info in _families().items() if info.get("label") == label), None)


def decide_locally(request: str) -> Route | None:
    """The groups for `request` from its words and the recent context alone (no network, a few ms), or None when
    only a model can tell. Order of reasons:
      1. a follow-up that names nothing new ("open it", "give me three") keeps the previous groups;
      2. words that clearly match a group decide it;
      3. a short request without a job's words ("how are you") needs none.
    A request about the user's own files drops the web, chat and agent groups unless it asks for them."""
    started = time.monotonic()
    followup = recent.is_followup(request)
    groups = by_words(request)
    source = "words"
    if followup:
        kept = [g for g in recent.groups() if g not in groups]
        if not groups or recent.local_scope(request):
            groups, source = groups + kept, "context"
    if recent.listing() is not None and not recent.wants_online(request) and (
            recent.local_scope(request) or _family_of_label("files") in groups):
        files = _family_of_label("files")
        dropped = {_family_of_label(label) for label in _OFFLINE_DROP}
        groups = [g for g in groups if g not in dropped]
        if files and files not in groups and (followup or recent.local_scope(request)):
            groups.insert(0, files)
    elif _family_of_label("files") in groups and not recent.wants_online(request):
        dropped = {_family_of_label(label) for label in _OFFLINE_DROP}
        if any(w in str(request).lower().split() for w in ("my", "local", "locally", "downloaded", "folder", "stored")):
            groups = [g for g in groups if g not in dropped]
    groups = groups[:MAX_GROUPS]
    if groups:
        return Route(groups, source, time.monotonic() - started)
    if len([w for w in str(request).split() if w.lower() not in _CHAT]) <= 3:
        return Route([], "words", time.monotonic() - started)
    return None


def route(request: str, timeout: float = TIMEOUT) -> Route:
    """The groups `request` needs. Words and the recent context decide at once (decide_locally); only a request
    they cannot place waits for a model, for at most min(timeout, MODEL_WAIT) seconds. Plain-text answers are
    cached; anything the recent context shaped is not (the same words mean something else a minute later)."""
    key = _key(request)
    if not key:
        return Route()
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    started = time.monotonic()
    contextual = recent.is_followup(request) or recent.listing() is not None
    found = decide_locally(request)
    late, how = None, mode()
    if found is None:
        groups, source = None, "words"
        if how in ("jev", "gemini"):
            wait = min(timeout, MODEL_WAIT)
            job = _pool.submit(_by_jev if how == "jev" else _by_gemini, request)
            try:
                groups = job.result(timeout=wait)
                source = how if groups is not None else "words"
            except FutureTimeout:
                log.info("router: %s took over %.1f s", how, wait)
                late = job                  # its answer is cached when it comes, for the next look-up
            except Exception:
                log.exception("router %s failed", how)
        found = Route(groups or [], source, time.monotonic() - started)
    else:
        found.took = time.monotonic() - started
    recent.note_groups(found.groups)
    print(f"  [router: {found.source}, {found.took * 1000:.0f} ms -> "
          f"{[_families()[g].get('label', g) for g in found.groups]}]", flush=True)
    if late is not None:
        late.add_done_callback(lambda job: _remember(key, job, how, started))
    elif not contextual:
        _store(key, found)
    return found


def _store(key: str, found: Route) -> None:
    with _lock:
        _cache[key] = found
        while len(_cache) > CACHE:
            _cache.popitem(last=False)


def _remember(key: str, job, how: str, started: float) -> None:
    try:
        groups = job.result()
    except Exception:
        return
    if groups is not None:
        _store(key, Route(groups, how, time.monotonic() - started))


def prefetch(request: str) -> None:
    """Start deciding in the background (the answer is cached for route)."""
    if _key(request) and _key(request) not in _cache:
        _ahead.submit(route, request)


def reset() -> None:
    with _lock:
        _cache.clear()
