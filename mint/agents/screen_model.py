# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A model of the user's own for screen work (Settings ▸ AI models & agents ▸ Who looks at your screen).

The screen operator asks it for each step through providers.py, like any agent model - but that one model only:
never the agents' backup chain, which would send pictures of the screen to services the user didn't pick. Only when
the user says so ("screen_model_fallback") do the usual screen models take over from it.

It must see pictures. The element list alone is a partial view (a canvas, a web page, a picture have little in it),
and the operator checks its own work by looking, so a blind model is told no instead of being left to guess.

Nothing runs on its own: what a model can do is asked when the Settings page is read and before a step.
"""

from __future__ import annotations

import logging
import random
import re
import time
from urllib.parse import urlsplit

from mint.agents import catalog
from mint.core import prefs

log = logging.getLogger("mint.agents")

PREF, ALLOW = "screen_model", "screen_model_fallback"
LOCAL_TIMEOUT = 150        # s: a model on this Mac may have to be loaded first
ONLINE_TIMEOUT = 90
LOOPBACK = ("localhost", "127.0.0.1", "::1", "0.0.0.0")
BUSY = re.compile(r"\b(502|503|529)\b|overloaded", re.I)
_REFUSAL = re.compile(r"\b(i can ?not|i can'?t|i won'?t|i'?m not able|i am not able|i'?m unable|i am unable|"
                      r"i'?m sorry)\b", re.I)


class ScreenModelError(RuntimeError):
    """What stopped the user's screen model, in words for them."""


# --- the choice -------------------------------------------------------------------------------------------------

def chosen() -> str:
    """"provider/model", or "" (the same as thinking)."""
    return str(prefs.get(PREF) or "").strip()


def may_fall_back() -> bool:
    """May the usual screen models take over when the chosen one fails? The yes is given for one model."""
    return bool(chosen()) and prefs.get(ALLOW) == chosen()


def allow_fallback(on: bool) -> None:
    prefs.set(ALLOW, chosen() if on else "")


def choose(ref: str) -> None:
    prefs.set(ALLOW, "")                       # first: never a moment where the new model has the old one's yes
    prefs.set(PREF, str(ref or ""))


def split(ref: str) -> tuple[str, str]:
    """-> (provider, model); ("", ref) when the provider isn't there (any more). Not catalog.split: that guesses, and
    a removed endpoint on this Mac must not turn into an online service."""
    provider, _, model = str(ref or "").partition("/")
    return (provider, model) if model and provider in catalog.all_providers() else ("", str(ref or ""))


# --- what a model is and can do ----------------------------------------------------------------------------------

# (server, model) -> (does it see: True / False / None unknown, is it really run elsewhere)
_seen: dict[tuple[str, str], tuple[bool | None, bool]] = {}


def _cloud(model: str) -> bool:
    """Ollama's cloud models ("…:cloud", "…-cloud") are listed by the local server but run on ollama.com."""
    return model.endswith("-cloud") or model.endswith(":cloud")


def is_local(ref: str) -> bool:
    """Does it run on this Mac?"""
    provider, model = split(ref)
    if not provider:
        return False
    base = catalog.base_url(provider)
    host = urlsplit(base).hostname or ""
    if not (host in LOOPBACK or host.endswith(".localhost")):
        return False
    return not (provider == "ollama" and (_cloud(model) or _seen.get((base, model), (None, False))[1]))


def _ask_ollama(model: str) -> None:
    from mint.agents import providers
    base = catalog.base_url("ollama")
    try:
        response = providers._client().post(f"{base.removesuffix('/v1')}/api/show", json={"model": model}, timeout=4)
        if response.status_code >= 400:
            return
        data = response.json()
        can = data.get("capabilities")
        _seen[(base, model)] = (("vision" in can) if isinstance(can, list) else None,
                                bool(data.get("remote_host") or data.get("remote_model")))
    except Exception:
        log.debug("ollama show %s", model, exc_info=True)


def _ask_openrouter() -> None:
    from mint.agents import providers
    base = catalog.base_url("openrouter")
    try:
        data = providers._client().get(f"{base}/models", timeout=8).json()
        for item in data.get("data", []):
            inputs = (item.get("architecture") or {}).get("input_modalities")
            if item.get("id") and isinstance(inputs, list):
                _seen[(base, str(item["id"]))] = ("image" in inputs, False)
    except Exception:
        log.debug("openrouter models", exc_info=True)


def sees(ref: str, ask: bool = False) -> bool | None:
    """Can it see pictures? None: there is no telling. ask=True may ask Ollama (on this Mac; not on the main
    thread)."""
    provider, model = split(ref)
    if not provider:
        return None
    low = model.lower()
    if provider in ("ollama", "openrouter"):
        key = (catalog.base_url(provider), model)
        if key not in _seen and ask and provider == "ollama":
            _ask_ollama(model)
        return _seen.get(key, (None, False))[0]
    if provider == "openai":
        if re.match(r"(o1-mini|o3-mini|gpt-3\.5|gpt-oss)", low):
            return False
        return True if re.match(r"(gpt-4o|gpt-4\.1|gpt-5|gpt-6|o3|o4)", low) else None
    if provider == "anthropic":
        return True if low.startswith("claude") else None
    if provider == "gemini":
        return True if low.startswith("gemini") else None
    if provider == "xai":
        return True if low.startswith("grok-4") else None
    if provider == "groq":
        if "llama-4" in low:
            return True
        return False if re.search(r"gpt-oss|llama-3\.[13]", low) else None
    return None                                              # an endpoint of the user's own: it doesn't say


def refresh(online: bool = True) -> None:
    """Learn which models see, for options(). Off the main thread."""
    if catalog.configured("ollama"):
        for model in catalog.models("ollama", refresh=not catalog.cached_models("ollama")):
            if (catalog.base_url("ollama"), model) not in _seen:
                _ask_ollama(model)
    if online and catalog.configured("openrouter"):
        _ask_openrouter()


def name(ref: str) -> str:
    provider, model = split(ref)
    if not provider:
        return ref
    where = "on this Mac" if is_local(ref) else catalog.all_providers()[provider]["label"]
    if provider == "ollama" and not is_local(ref):
        where = "Ollama, not on this Mac"
    return f"{model} ({where})"


def options() -> list[tuple[str, str]]:
    """(ref, title) of the models that can do screen work, those on this Mac first. Cached lists only (main thread).
    Where a server can't say whether a model sees (the user's own endpoints, an old Ollama), it is listed as not
    checked: choosing it tests it (check)."""
    out: list[tuple[str, str]] = []
    for provider, spec in catalog.all_providers().items():
        if not catalog.configured(provider):
            continue
        unsure_ok = provider == "ollama" or bool(spec.get("custom"))
        found = []
        for model in catalog.cached_models(provider, 500):
            ref = catalog.join(provider, model)
            can = sees(ref)
            if can or (can is None and unsure_ok):
                found.append((ref, name(ref) + ("" if can else " - not checked")))
        out += found[:15]
    out.sort(key=lambda option: not is_local(option[0]))
    return out


# --- asking it ----------------------------------------------------------------------------------------------------

def error(ref: str, words: str) -> ScreenModelError:
    if is_local(ref) and not may_fall_back():
        words += " Your screen pictures were not sent anywhere else."
    return ScreenModelError(words)


def _blind_words(ref: str) -> str:
    return (f"{name(ref)} can't see pictures, and screen work needs a model that can. Pick another in Settings, "
            "AI models & agents, Who looks at your screen.")


def _words(ref: str, problem: Exception) -> str:
    """A failed call, in words for the user."""
    from mint.agents import providers
    provider, model = split(ref)
    text = f"{type(problem).__name__} {problem}"
    low = text.lower()
    who = name(ref)
    label = catalog.all_providers()[provider]["label"].removesuffix(" (on this Mac)")
    if isinstance(problem, providers.KeyProblem):
        if "no credits" in low:
            return f"The {label} account has no credits left, so {model} couldn't look at the screen."
        return f"{label} refused the API key, so {model} couldn't look at the screen. Check it in Settings, Models & agents."
    if re.search(r"(not|n't) support\w* (image|vision|multimodal)|image input|mmproj|vision is not", low):
        return _blind_words(ref)
    if re.search(r"context (length|window|size)|maximum context|too many tokens", low):
        return (f"{who} has too little memory (context) for a screen step. Give it at least 8,000 tokens "
                "(Ollama: its context length setting), or pick another model.")
    if "connect" not in low.replace("disconnected", "") and re.search(r"timeout|timed out|deadline", low):
        return f"{who} didn't answer in time. A smaller model may be quicker."
    if re.search(r"unreachable|connect|nodename|network", low):
        if provider == "ollama":
            return "Ollama isn't running (or its address is wrong). Open the Ollama app, then try again."
        if is_local(ref):
            return f"{label} isn't running at {catalog.base_url(provider)}. Start it, then try again."
        return f"Couldn't reach {label}. Check the internet connection and try again."
    if re.search(r"\b404\b|model_not_found|does not exist|model.{0,80}not found", low):
        return f"{who} isn't there. Pick another model in Settings, or check the server's address."
    if re.search(r"\b429\b|resource_exhausted", low):
        return f"{who} is at its limit for now. Try again later."
    if isinstance(problem, (KeyError, IndexError, TypeError, ValueError, AttributeError)):
        return (f"{who} answered with something Mint couldn't read. If it's your own server, check its address "
                "ends in /v1.")
    return f"{who} couldn't look at the screen: {str(problem)[:120]}"


def ask(ref: str, system: str, text: str, picture: str) -> str:
    """One question about one picture (base64 JPEG) to that model and no other. -> its reply; ScreenModelError."""
    from mint.agents import providers
    provider, model = split(ref)
    if not provider:
        raise ScreenModelError(f"The model picked for screen work ({ref}) isn't set up any more. Pick another in "
                               "Settings, AI models & agents, Who looks at your screen.")
    if problem := providers._problem(provider):
        raise error(ref, problem)
    if sees(ref, ask=True) is False:
        raise error(ref, _blind_words(ref))
    messages = [{"role": "user", "content": text, "images": [{"mime": "image/jpeg", "data": picture}]}]
    for attempt in (1, 2):
        try:
            return providers._call(provider, model, system, messages, [], "low",
                                   timeout=LOCAL_TIMEOUT if is_local(ref) else ONLINE_TIMEOUT)["text"]
        except Exception as problem:
            providers._mark(provider, model, problem)          # the agents rest a failing model too
            if attempt == 1 and BUSY.search(str(problem)):
                time.sleep(2)
                continue
            log.info("screen model %s failed: %s", ref, str(problem)[:200])
            raise error(ref, _words(ref, problem)) from problem
    raise AssertionError("unreachable")


def answer_of(reply: str) -> str:
    """The reply without the model's thinking aloud: a step it only considered must not be done."""
    return re.sub(r"<(think|thinking)>.*?(</\1>|\Z)", " ", str(reply or ""), flags=re.S | re.I)


def no_step(ref: str, reply: str) -> ScreenModelError:
    if _REFUSAL.search(answer_of(reply)[:200]):
        return error(ref, f"{name(ref)} declined to do this step.")
    return error(ref, f"{name(ref)} didn't answer with a step Mint can use. Small models often can't; try a larger one.")


def _digits() -> str:
    return str(random.randint(1000, 9999))


def check(ref: str) -> str:
    """Try it on a made-up picture with a number in it (never the screen). -> "" or what is wrong, in plain words.
    Blocking."""
    import base64
    import io

    from PIL import Image, ImageDraw
    number = _digits()
    small = Image.new("RGB", (48, 20), "white")
    ImageDraw.Draw(small).text((10, 4), number, fill="black")
    buffer = io.BytesIO()
    small.resize((480, 200), Image.NEAREST).save(buffer, format="JPEG", quality=90)
    try:
        reply = ask(ref, "You read pictures.", "What number is in the picture? Reply with the number only.",
                    base64.b64encode(buffer.getvalue()).decode())
    except ScreenModelError as problem:
        return str(problem)
    if number in re.sub(r"(?<=\d)[ ,](?=\d)", "", answer_of(reply)):
        return ""
    return f"{name(ref)} couldn't read a test picture, so it probably can't see. Pick another for screen work."
