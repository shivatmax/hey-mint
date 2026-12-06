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


def _ask(question: str, deadline: float) -> tuple[str, list[str]]:
    from google.genai import types
    from mint.core import llm
    last: Exception | None = None
    for model in llm.LITE[:MODELS]:
        left = deadline - time.monotonic()
        if left <= 0.5:
            break
        try:
            reply = llm.client().models.generate_content(
                model=model,
                contents=ASK.format(today=dt.date.today().strftime("%A %-d %B %Y"), question=question),
                config=types.GenerateContentConfig(
                    temperature=0, tools=[types.Tool(google_search=types.GoogleSearch())],
                    http_options=types.HttpOptions(timeout=max(1000, int(left * 1000)))))
            text = _clean(reply.text)
            if text:
                return text, _sources(reply)
        except Exception as error:
            last = error
            log.info("web_answer on %s: %s", model, str(error)[:120])
    raise RuntimeError(str(last) if last else "no answer in time")


def web_answer(question: str) -> str:
    question = " ".join(str(question or "").split())[:500]
    if not question:
        return "FAILED: no question."
    try:
        text, sources = _ask(question, time.monotonic() + TIMEOUT)
    except Exception as error:
        log.info("web_answer: %s", str(error)[:120])
        return ("FAILED: the quick lookup did not answer. Use web_search, then read_url on the best result, "
                "and say what you found.")
    return text + (f" (Sources: {', '.join(sources)}.)" if sources else "")


PROMPT = """Questions that need a lookup (news, scores, prices, opening hours, who / what / when, comparisons, \
anything current): call web_answer with the question - ONE call returns the answer in plain sentences; say it. Not a \
browser tab, not web_search then read_url, unless web_answer says it failed."""


def declarations():
    from google.genai import types
    return [types.FunctionDeclaration(
        name="web_answer",
        description=("Look something up and get the answer in one call, ready to say: a few plain sentences and the "
                     "sources. Use it for any question that needs the web - news, scores, prices, opening hours, "
                     "who / what / when, comparisons, anything current. Do NOT open a browser tab or chain "
                     "web_search and read_url for these; only if this says it failed. (Weather: use weather.)"),
        parameters=types.Schema(type=types.Type.OBJECT, properties={
            "question": types.Schema(type=types.Type.STRING,
                                     description="The question in full, with the place or name and the day.")},
            required=["question"]))]


HANDLERS = {"web_answer": lambda a: web_answer(str(a.get("question") or a.get("query") or ""))}
