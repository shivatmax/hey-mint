# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""One call for "look it up": a fast text Gemini model with Google Search grounding answers the question in a few
spoken-ready sentences, with its sources.

The Live voice models are poor at multi-step web research (7 Dec benchmark: 3.1 opens a tab or says "looking it
up", 3.8 is slow and loops, 4 invented figures). So the voice model asks once, here, and reads the answer out;
web_search + read_url stay the fallback when this one fails or times out (TIMEOUT seconds, then the result says so).
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import time
from urllib.parse import urlparse

log = logging.getLogger("mint.tools.web_answer")

TIMEOUT = 8.0          # seconds for the whole call, over every model tried
MODELS = 2             # the fastest this many text models (llm.LITE), in order

ASK = """Today is {today}. Answer the question below using Google Search, for someone who will hear it read aloud: \
at most three short sentences, plain words, numbers with their units, no markdown, no lists, no links. Give the \
actual figure or fact, and the date or time it is for when that matters. If the search does not find it, say so \
in one sentence instead of guessing.

Question: {question}"""


def country() -> str:
    """The country set in the Mac's region settings ("India"), or "". Nothing finer than that is sent."""
    try:
        from Foundation import NSLocale
        code = NSLocale.currentLocale().countryCode()
        return str(NSLocale.localeWithLocaleIdentifier_("en_US").localizedStringForCountryCode_(code) or "") \
            if code else ""
    except Exception:
        return ""


def _today() -> str:
    """Today's date for a lookup, and the user's country when the Mac says (prices, hours, "today's match")."""
    where = country()
    return dt.date.today().strftime("%A %-d %B %Y") + (f". The user is in {where}" if where else "")


def _clean(text: str) -> str:
    text = re.sub(r"[*_`#>]+", "", str(text or ""))
    return " ".join(text.split())


def _sources(reply) -> list[str]:
    """The sites the answer came from (the grounding metadata), at most three, by name."""
    names: list[str] = []
    try:
        for chunk in reply.candidates[0].grounding_metadata.grounding_chunks or []:
            web = getattr(chunk, "web", None)
            title = (getattr(web, "title", "") or urlparse(getattr(web, "uri", "") or "").netloc or "").strip()
            if title and title not in names:
                names.append(title)
    except (AttributeError, IndexError, TypeError):
        pass
    return names[:3]


MIN_DEADLINE = 10.0         # Gemini rejects a per-call deadline under ~10 s ("Manually set deadline 2s is too short")


def _generate(deadline: float, **request):
    """generate_content bounded by OUR deadline: the request itself gets a deadline Gemini accepts, and we stop
    waiting at ours (the late reply is dropped on a daemon thread)."""
    import threading

    from google.genai import types

    from mint.core import llm
    left = deadline - time.monotonic()
    if left <= 0.5:
        raise TimeoutError("no time left")
    request["config"] = request["config"].model_copy(update={"http_options": types.HttpOptions(
        timeout=int(max(left, MIN_DEADLINE) * 1000))})
    box: dict = {}

    def run():
        try:
            box["reply"] = llm.client().models.generate_content(**request)
        except Exception as error:
            box["error"] = error
    worker = threading.Thread(target=run, name="web-answer-call", daemon=True)
    worker.start()
    worker.join(left)
    if "error" in box:
        raise box["error"]
    if "reply" not in box:
        raise TimeoutError(f"no answer in {left:.1f} s")
    return box["reply"]


def _ask(question: str, deadline: float) -> tuple[str, list[str]]:
    from google.genai import types

    from mint.core import llm
    last: Exception | None = None
    for model in llm.LITE[:MODELS]:
        left = deadline - time.monotonic()
        if left <= 1.0:
            break
        try:
            reply = _generate(
                deadline, model=model,
                contents=ASK.format(today=_today(), question=question),
                config=types.GenerateContentConfig(
                    temperature=0, tools=[types.Tool(google_search=types.GoogleSearch())]))
            text = _clean(reply.text)
            if text:
                return text, _sources(reply)
        except Exception as error:
            last = error
            log.info("web_answer on %s: %s", model, str(error)[:120])
            if any(w in str(error) for w in ("429", "RESOURCE_EXHAUSTED")):
                raise                                  # grounding's quota is the same on every model: stop here
    raise RuntimeError(str(last) if last else "no answer in time")


_ground_off_until = 0.0      # monotonic: grounding answered 429 (no quota / entitlement): don't pay for failing calls
GROUND_OFF = 600.0           # seconds to skip grounding after a 429 with no retry-after
GROUND_TIMEOUT = 3.5         # a grounded answer normally takes 1-3 s; the rest of TIMEOUT is for the fallback
FALLBACK_BUDGET = 6.0        # seconds for search + page reads + summary
HERE_BUDGET = 14.0           # ... when a model on this Mac makes the answer
PAGES = 3


def _grounding_failed(error: Exception) -> None:
    """Remember a grounding 429 (the keys all answered RESOURCE_EXHAUSTED) and skip grounding until its retry-after
    (or GROUND_OFF s; an hour for a daily quota)."""
    global _ground_off_until
    text = str(error)
    if not any(w in text for w in ("429", "RESOURCE_EXHAUSTED", "quota")):
        return
    found = re.search(r"retry(?:Delay\W{0,5}|\s+in\s+|\s+after\s+)(\d+(?:\.\d+)?)\s*s", text, re.I)
    seconds = float(found.group(1)) if found else (3600.0 if "PerDay" in text else GROUND_OFF)
    _ground_off_until = time.monotonic() + min(max(seconds, 30.0), 3600.0)


def _summarise(question: str, material: str, deadline: float) -> str:
    from mint.core import llm
    left = deadline - time.monotonic()
    if left <= 1.0:
        raise TimeoutError("no time left to summarise")
    if llm.runs_here():
        from mint.core import local_brain
        return _clean(local_brain.ask("", SUMMARISE.format(today=_today(), question=question, material=material[:6500]),
                                      most=160, timeout=max(left, 8.0)))
    from google.genai import types
    reply = _generate(
        deadline, model=llm.LITE[0],
        contents=SUMMARISE.format(today=_today(), question=question,
                                  material=material[:9000]),
        config=types.GenerateContentConfig(temperature=0))
    return _clean(reply.text)


class SearchDown(Exception):
    """The search engine itself failed (blocked, a bot check, too slow) - as opposed to a search that found nothing."""


CLAUDE_TIMEOUT = 20.0


def _ask_claude(question: str) -> str:
    """Last source, only when the search engine is down: Mint's own Claude plan with just WebSearch (slow: 10-15 s).
    Only when it is the chosen brain and known to be signed in (cached; no CLI call to find out)."""
    try:
        from mint.agents import claude_plan
        if not claude_plan._ready_cached():
            return ""
        text = _clean(claude_plan.ask_search(question, CLAUDE_TIMEOUT))
    except Exception as error:
        log.info("web_answer claude: %s", str(error)[:120])
        return ""
    return text


def _search_and_read(question: str, budget: float = FALLBACK_BUDGET) -> str:
    """No grounding: DuckDuckGo (as web_search), the top pages read in parallel, a fast text model summarises. Over
    FALLBACK_BUDGET s the best partial answer comes back (the snippets) - never an empty FAILED for a question the
    web could answer."""
    from concurrent.futures import ThreadPoolExecutor, wait

    from mint.agents import tools as agent_tools
    deadline = time.monotonic() + budget
    pool = ThreadPoolExecutor(PAGES + 1)
    try:
        found = pool.submit(agent_tools.web_search, question, 5)
        done, _ = wait([found], timeout=budget * 0.5)
        if not done:
            raise SearchDown("the search took too long")
        try:
            results = found.result() or ""
        except Exception as error:          # the engine itself failed (blocked, 403 / 202): not "no results"
            raise SearchDown(str(error)) from error
        urls = list(dict.fromkeys(re.findall(r"https?://[^\s)\]>\"']+", results)))[:PAGES]
        if not urls:                     # ("No results (DuckDuckGo)." is not an answer to read out)
            return ""
        pages = [pool.submit(agent_tools.fetch_url, url, 3000) for url in urls]
        wait(pages, timeout=max(0.5, min(3.0, deadline - time.monotonic() - 1.5)))
        material = results[:2500] + "".join(
            "\n\n" + p.result()[:3000] for p in pages if p.done() and not p.exception())
        sites = [urlparse(u).netloc.removeprefix("www.") for u in urls]
        try:
            text = _summarise(question, material, deadline)
        except Exception as error:
            log.info("web_answer summary: %s", str(error)[:120])
            text = ""
        if not text:
            # Raw snippets are not an answer: say so, so they are never read out as one.
            text = ("UNVERIFIED: the search results could not be summarised. Say you couldn't confirm an answer and "
                    "name the sources. Snippets, not an answer: "
                    + _clean(re.sub(r"https?://\S+", "", results))[:400])
        return text + (f" (Sources: {', '.join(dict.fromkeys(sites))}.)" if sites else "")
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def web_answer(question: str) -> str:
    question = " ".join(str(question or "").split())[:500]
    if not question:
        return "FAILED: no question."
    from mint.core import llm
    here = llm.runs_here()                      # (a model on this Mac reads the pages: slower, and no Google grounding)
    deadline = time.monotonic() + (HERE_BUDGET if here else TIMEOUT)     # ONE budget for the whole call
    if not here and time.monotonic() >= _ground_off_until:
        try:
            text, sources = _ask(question, time.monotonic() + min(GROUND_TIMEOUT, TIMEOUT))
            return text + (f" (Sources: {', '.join(sources)}.)" if sources else "")
        except Exception as error:
            log.info("web_answer grounded: %s", str(error)[:120])
            _grounding_failed(error)
    left = min(HERE_BUDGET if here else FALLBACK_BUDGET, deadline - time.monotonic())
    text, down = "", False
    try:
        text = _search_and_read(question, left) if left >= 1.5 else ""
    except SearchDown as error:
        log.info("web_answer: search engine down: %s", str(error)[:120])
        down = True
    except Exception as error:
        log.info("web_answer fallback: %s", str(error)[:120])
    if not text and down:
        text = _ask_claude(question)             # ONLY when the search engine itself failed
    return text or ("FAILED: no answer found for that. Say so in one sentence; web_search and read_url may "
                    "still find it.")


SUMMARISE = """Today is {today}. Using only the web material below, answer the question for someone who will hear it \
read aloud: at most three short sentences, plain words, numbers with units, no markdown, no links. If the material \
does not contain the answer, say so in one sentence.

Question: {question}

Material:
{material}"""

PROMPT = """Questions that need a lookup (news, scores, prices, opening hours, who / what / when, comparisons, \
anything current): say "One moment, checking." (it can take several seconds), then call web_answer with the question \
- ONE call returns the answer in plain sentences; say it. Not a browser tab, not web_search then read_url, unless \
web_answer says it failed."""


def declarations():
    from google.genai import types
    return [types.FunctionDeclaration(
        name="web_answer",
        description=("Look something up and get the answer in one call, ready to say: a few plain sentences and the "
                     "sources. Use it for any question that needs the web - news, scores, prices, opening hours, "
                     "who / what / when, comparisons, anything current. Do NOT open a browser tab or chain "
                     "web_search and read_url for these; only if this says it failed. It can take several seconds: say One moment, checking. first. "
                     "(Weather: use weather.)"),
        parameters=types.Schema(type=types.Type.OBJECT, properties={
            "question": types.Schema(type=types.Type.STRING,
                                     description="The question in full, with the place or name and the day.")},
            required=["question"]))]


HANDLERS = {"web_answer": lambda a: web_answer(str(a.get("question") or a.get("query") or ""))}
