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
            "great nice cool sorry please tell mac".split())  # words of chat, not of a job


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


# Groups that share everyday words with other jobs need one word of their own kind before the words pick them
# (22 Dec: "summarise this page" and "why is my Mac slow" chose the video instructions, "convert 50 dollars" PDFs,
# "what does this error mean" screen recording).
_NEEDS = {
    "videos": r"video|clip|movie|youtube|mp4|mov\b|gif|reels?\b|caption|subtitle|vimeo|instagram|tiktok|m3u8|trim|"
              r"footage|recording|watch|film",
    "documents and PDFs": r"pdf|doc|file|image|photo|picture|ocr|scan|txt|png|jpe?g|epub|markdown|html|zip|sheet|excel|"
                          r"csv|background|resize|mp3|mp4|wav|audio|table|translat|location|metadata",
    "screen recording": r"record|screen|capture|video",
    "odds and ends": r"window|slack|workspace|channel|account|chat|conversation|session|quit|update|version|mouse|"
                     r"pointer|wait|localhost|preview|front",
}
# The web: a page, a site or a web app, whatever else the words suggest. Gmail in the browser is not the Mail app.
_WEB_ASK = re.compile(r"\b(gmail|web ?site|web ?page|(?:this|the) (?:web )?site|online form|(?:this|the) (?:\w+ )?form|"
                      r"flights?|return policy|shopping cart)\b|\bon [\w-]+\.(?:com|in|org|io|net)\b", re.I)
_DAY_WORDS = re.compile(r"\b(remind\w*|calendar|event|meeting|notes?|timer|alarm)\b", re.I)


def web_ask(request: str) -> bool:
    return bool(_WEB_ASK.search(str(request or "")))


def _web_first(groups: list[str], request: str) -> list[str]:
    """For a web request the browser tools lead, and Gmail is not offered the Mail app's tools."""
    if not web_ask(request):
        return groups
    web = _family_of_label("web, browser and websites")
    out = [web] + [g for g in groups if g != web]
    text = str(request).lower()
    if "gmail" in text and "mail app" not in text:
        out = [g for g in out if _families()[g].get("label") != "email triage"
               and (_DAY_WORDS.search(text) or "compose_email" not in _families()[g]["tools"])]
    return out[:MAX_GROUPS]


def _rank(request: str) -> list[tuple[str, float, float]]:
    """(group, score, share of the score that comes from the group's own words), best first. Idf-weighted: a word
    only one group has counts more than one every group has."""
    from mint.tools import diet as tool_diet
    wanted = set(tool_diet._words(request)) - _CHAT
    if not wanted:
        return []
    docs = {}
    for family, info in _families().items():
        docs[family] = (set(tool_diet._words(f"{family} {info.get('label', '')} {info['words']} "
                                            f"{' '.join(info['tools'])}")),
                        set(tool_diet._words(tool_diet.guide(family))))
    total = len(docs)
    ranked = []
    text = str(request).lower()
    for family, (strong, weak) in docs.items():
        need = _NEEDS.get(_families()[family].get("label"))
        if need and not re.search(rf"\b(?:{need})", text):
            continue
        score = own = 0.0
        for word in wanted:
            have = sum(1 for s, w in docs.values() if word in s or word in w)
            if not have:
                continue
            idf = math.log(1 + total / have)
            score += idf * (1.0 if word in strong else 0.25 if word in weak else 0.0)
            own += idf if word in strong else 0.0
        if score > 0:
            ranked.append((family, score, own))
    return sorted(ranked, key=lambda r: -r[1])


def by_words(request: str, limit: int = MAX_GROUPS) -> list[str]:
    """Groups whose words, label, tools and how-to share words with the request (idf-weighted)."""
    from mint.tools import diet as tool_diet
    if _LIVE_YES.fullmatch(" ".join(str(request or "").lower().split()).strip(" .!")) and _live_suggestion():
        return [LIVE_FAMILY]                       # "OK, do it" right after an in-call suggestion (meeting_live.py)
    ranked = _rank(request)
    if not ranked:
        return _web_first([], request)
    floor = max(ranked[0][1] * 0.5, 1.2)              # a lone common word ("open", "my") is no match
    return _web_first([f for f, score, _ in ranked if score >= floor], request)[:limit]


CLEAR_OWN = 2.0            # the best group's own words must weigh this much...
CLEAR_LEAD = 1.8           # ...and the best must score this many times the runner-up, for the words to decide alone


def clear_winner(request: str) -> bool:
    """The words alone place the request: one group clearly ahead, on words that are its own."""
    ranked = _rank(request)
    if not ranked or ranked[0][2] < CLEAR_OWN:
        return False
    return len(ranked) == 1 or ranked[0][1] >= CLEAR_LEAD * ranked[1][1]


# --- route -----------------------------------------------------------------------------------------------------

def _key(request: str) -> str:
    return " ".join(str(request or "").lower().split())[:300]


MODEL_WAIT = 1.0           # seconds the model may take, and only when the words did not clearly decide
# Gemini needs 0.9-1.0 s, so nearly every wait for it ran out and the words decided anyway, a second later (23 of 27
# requests, 22 Dec 2026). With groups found by the words it isn't waited for; its answer is cached when it comes.
SLOW_WAIT = 0.05


def _family_of_label(label: str) -> str | None:
    return next((f for f, info in _families().items() if info.get("label") == label), None)


def _with_context(groups: list[str], request: str) -> tuple[list[str], str]:
    """The recent context only ever ADDS: a follow-up also gets the files group (and, with nothing else to go
    on, the previous request's groups). A group the words or the model chose is never taken away."""
    if not recent.is_followup(request):
        return groups, ""
    source = ""
    files = _family_of_label("files")
    if not groups:
        groups, source = recent.groups()[:MAX_GROUPS], "context"
    if recent.listing() is not None and files and files not in groups:
        groups = groups + [files]              # one more than MAX_GROUPS rather than push a chosen group out
        source = source or "context"
    return groups, source


def decide_locally(request: str) -> Route | None:
    """The groups for `request` without a model (a few ms), or None when only a model can tell:
      1. words that clearly place it (one group far ahead on its own words) decide it;
      2. a follow-up that names nothing new ("open it", "give me three in order") keeps the previous groups;
      3. a short request without a job's words ("how are you") needs none.
    The recent context is added on top (files, for a follow-up); nothing the words chose is removed."""
    started = time.monotonic()
    words = by_words(request)
    if words and (clear_winner(request) or web_ask(request)):
        groups, source = _with_context(words, request)
        return Route(groups, source or "words", time.monotonic() - started)
    if not words:
        groups, source = _with_context([], request)
        if groups:
            return Route(groups, source or "words", time.monotonic() - started)
        if len([w for w in str(request).split() if w.lower() not in _CHAT]) <= 3:
            return Route([], "words", time.monotonic() - started)
    return None


def route(request: str, timeout: float = TIMEOUT) -> Route:
    """The groups `request` needs. Words that clearly place it decide at once (decide_locally, milliseconds, no
    network); otherwise a model gets min(timeout, MODEL_WAIT) seconds and the word match (plus the recent context)
    is the fallback. Model answers are cached per request; anything the recent context shaped is not."""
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
            near = by_words(request)
            wait = min(timeout, SLOW_WAIT if how == "gemini" and near else MODEL_WAIT)
            job = _pool.submit(_by_jev if how == "jev" else _by_gemini, request)
            try:
                groups = job.result(timeout=wait)
                source = how if groups is not None else "words"
            except FutureTimeout:
                log.info("router: %s took over %.2f s", how, wait)
                late = job                  # its answer is cached when it comes, for the next look-up
            except Exception:
                log.exception("router %s failed", how)
        if groups is None:
            groups = by_words(request)
        groups, added = _with_context(_web_first(groups, request), request)
        found = Route(groups, added if added and source == "words" else source, time.monotonic() - started)
    else:
        found.took = time.monotonic() - started
    recent.note_groups(found.groups)
    print(f"  [router: {found.source}, {found.took * 1000:.0f} ms -> "
          f"{[_families()[g].get('label', g) for g in found.groups]}]", flush=True)
    if late is not None:
        if not contextual:                      # (a follow-up's groups lean on what was just open: never cached)
            late.add_done_callback(lambda job: _remember(key, job, how, started, request))
    elif not contextual and found.source in ("jev", "gemini"):
        _store(key, found)
    return found


def _store(key: str, found: Route) -> None:
    with _lock:
        _cache[key] = found
        while len(_cache) > CACHE:
            _cache.popitem(last=False)


def _remember(key: str, job, how: str, started: float, request: str) -> None:
    try:
        groups = job.result()
    except Exception:
        return
    groups = _web_first(groups, request) if groups is not None else None
    if groups or (groups is not None and not by_words(request)):       # "none" doesn't undo what the words found
        _store(key, Route(groups, how, time.monotonic() - started))


def prefetch(request: str) -> None:
    """Start deciding in the background (the answer is cached for route)."""
    if _key(request) and _key(request) not in _cache:
        _ahead.submit(route, request)


def reset() -> None:
    with _lock:
        _cache.clear()
