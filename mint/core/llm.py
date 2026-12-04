"""Plain Gemini requests for the background jobs (not the Live voice session).

`generate` tries a chain of models and copes with what the free tier does all the
time: 503 "high demand" (retried once after a pause, then skipped for a minute),
429 / daily quota (skipped for two minutes / an hour). It has a long timeout -
transcribing audio takes 20-40 s - unlike ground._generate, which is tuned for
pointing at the screen within seconds.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time

log = logging.getLogger("mint.core.llm")

LITE = [m for m in (os.environ.get("MINT_LITE_MODEL"), "gemini-3.5-flash-lite", "gemini-3.1-flash-lite",
                    "gemini-flash-lite-latest", "gemini-3.7-flash", "gemini-3.5-flash") if m]

CALL_TIMEOUT = 180    # one request at most (s): audio transcription takes 20-40 s, long notes a minute or two
BUDGET = 6 * 60       # one generate() at most (s), over every model and retry: 7 models x 2 passes x 180 s could
                      # hold a background job for 40 minutes (audit, Dec 2026)

_client_cache = None
_busy: dict[str, float] = {}      # model -> monotonic time it may be tried again


_client_lock = __import__("threading").Lock()


def client():
    """One shared client, made once: threads making it at the same moment closed each other's
    connection ("client has been closed")."""
    global _client_cache
    with _client_lock:
        return _make_client()


def _make_client():
    global _client_cache
    if _client_cache is None:
        from google import genai
        from google.genai import types
        from mint.core import config
        from mint.core import gemini_keys
        # Fails over between the two Gemini keys by itself (gemini_keys.py).
        _client_cache = gemini_keys.client(http_options=types.HttpOptions(timeout=CALL_TIMEOUT * 1000))
    return _client_cache


def generate(contents, models: list[str] | None = None, json_mode: bool = False,
             config_extra: dict | None = None, budget: float | None = None) -> tuple[str, str]:
    """First model in `models` that answers -> (text, model). Gives up (RuntimeError) once `budget` seconds
    (BUDGET) are spent; each request is capped at CALL_TIMEOUT and at what is left of the budget."""
    from google.genai import types
    models = models or LITE
    last = None
    deadline = time.monotonic() + (BUDGET if budget is None else budget)
    for attempt in range(2):
        for model in models:
            if time.monotonic() < _busy.get(model, 0):
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError(f"no Gemini model answered in {BUDGET if budget is None else budget:.0f} s: "
                                   f"{str(last)[:160]}")
            extra = dict(config_extra or {})
            if "http_options" not in extra:
                extra["http_options"] = types.HttpOptions(timeout=max(1000, int(min(CALL_TIMEOUT, remaining) * 1000)))
            try:
                reply = client().models.generate_content(
                    model=model, contents=contents,
                    config=types.GenerateContentConfig(
                        temperature=0, automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                        **({"response_mime_type": "application/json"} if json_mode else {}), **extra))
                return str(reply.text or ""), model
            except Exception as error:
                last, text = error, str(error)
                log.info("%s: %s", model, text[:120])
                if "PerDay" in text:
                    _busy[model] = time.monotonic() + 3600
                elif any(code in text for code in ("429", "RESOURCE_EXHAUSTED", "404", "NOT_FOUND")):
                    _busy[model] = time.monotonic() + 120
                elif attempt and any(code in text for code in ("503", "UNAVAILABLE", "504", "DEADLINE")):
                    _busy[model] = time.monotonic() + 60
        if attempt == 0:
            if deadline - time.monotonic() <= 3:
                break
            time.sleep(3)
    raise RuntimeError(f"no Gemini model answered: {str(last)[:160]}")


def parse_json(text: str):
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-z]*\s*|\s*```$", "", text)
    return json.loads(text)


def ask_json(prompt: str, models: list[str] | None = None):
    """One JSON answer, or None when no model answered or it was not JSON."""
    try:
        text, _ = generate(prompt, models, json_mode=True)
        return parse_json(text)
    except Exception as error:
        log.info("ask_json: %s", str(error)[:160])
        return None
