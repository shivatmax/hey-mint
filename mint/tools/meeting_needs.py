# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Can a call recorded now become notes? If not, Mint does not record it, and says what is missing.

Two things are needed: something that writes the call down (a Gemini key, or the voice model on this Mac) and something
that writes the notes (a Gemini key, or the user's Claude / ChatGPT / Google AI plan). One Gemini key does both.

    missing()        "" (ready), "key", "model", "both", "either" (the voice model or a key) or "signin" (the plan is signed out)
    short(kind)      one line for the pill, the menu bar and Mint's voice;   words(kind)  the Settings row and pop-up
    tell_once(place) the pop-up is shown once per place ("call", "settings"), again only after it had worked meanwhile

`ask=True` (just before a recording, never on the main thread) asks the chosen plan whether it is signed in; elsewhere the last known answer
counts. Only what is certainly not set up counts as missing. A key that is over its limit, no internet, or a sign-in that
could not be checked just now never stops a recording: the audio is kept and the notes are tried again.

Mint Lite asks this on every call: only the standard library and small modules are imported, and the answer is kept a few seconds.
"""

from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger("mint.tools.meeting_needs")

ASK = 3.0                        # s: a call is on, so a plan that answers slower than this counts as signed in
KEEP = 5.0                       # s: the pill and the notch ask again and again while a call is on
_kept: list = [-1e9, ""]
TOLD = "meeting_needs_told"
WHERE = "Settings ▸ Mint Meetings"


def _file_keys() -> dict[str, str] | None:
    """The Gemini keys in Mint's .env now, or None when it can't be read."""
    from mint.core import config, gemini_keys
    try:
        values = config.read_dotenv()
    except OSError:
        return None
    return {env: values[env] for env in gemini_keys.ENVS if values.get(env)}


def has_key() -> bool:
    """A Gemini key is set. The file is read too: a key added (or removed) in Settings while Mint Lite runs is in the file only,
    Lite's own environment is from when it started. The notes worker it starts reads the file."""
    from mint.core import config, gemini_keys
    if gemini_keys.off():
        return False                     # "Mint runs on": This Mac. The key is there and is not used
    here = dict(gemini_keys.keys())
    there = _file_keys()
    if there:
        return True
    if there is None:
        return bool(here)
    return any(config.FROM_FILE.get(env) != value for env, value in here.items())     # (removed from the file since: gone)


def model_ready() -> bool:
    from mint.voice import local_speech
    return local_speech.ready()


def _model_can_help() -> bool:
    """Downloading the chosen voice model would get calls written down here: the engine is in this copy of Mint and the model
    knows the user's language."""
    from mint.core import prefs
    from mint.voice import local_speech
    return local_speech.engine_available() and local_speech.speaks(prefs.get("speech_language"))


def _plan(brain: str):
    if brain == "claude":
        from mint.agents import claude_plan as plan
        return plan, (None, "", "claude.ai")
    if brain == "chatgpt":
        from mint.agents import codex_plan as plan
        return plan, (None, "", "chatgpt")
    from mint.agents import agy_plan as plan
    return plan, None


def _yes(state: dict, ways) -> bool:
    return bool(state.get("signed_in")) if ways is None else \
        bool(state.get("loggedIn")) and state.get("authMethod") in ways


def _signed_in(brain: str, ask: bool = False) -> bool:
    """The chosen plan is set up: its app is there and it is not known to be signed out."""
    plan, ways = _plan(brain)
    if not plan.binary():
        return False
    if ask:                                          # an answer from before the user signed in must not cost them the call
        said: list = []

        def look() -> None:
            state = plan.status()
            if not _yes(state, ways):
                state = plan.status(fresh=True)      # (a "no" is kept for a while: signed in since, in Settings?)
            said.append(state)
        asking = threading.Thread(target=look, daemon=True, name="meeting-plan-check")
        asking.start()
        asking.join(ASK)
        state = said[0] if said else {}
    else:
        state = plan._cached_or_refresh(assume_ok=True)
    if not state or state.get("problem") not in (None, "", "missing"):
        return True                                  # could not be checked just now
    return _yes(state, ways)


def _brain() -> str:
    """The plan that writes the notes (the thinking brain, used for everything), "" when it is Gemini."""
    from mint.core import prefs
    brain = prefs.get("brain")
    return brain if brain in ("claude", "chatgpt", "google") and \
        str(prefs.get("claude_for") or "everything") == "everything" else ""


def has_brain(ask: bool = False) -> bool:
    brain = _brain()
    return bool(brain) and _signed_in(brain, ask)


def _sure() -> bool:
    """It is known, not only assumed, that something writes the notes."""
    if has_key():
        return True
    brain = _brain()
    if not brain:
        return False
    plan, ways = _plan(brain)
    return _yes(plan._cached_or_refresh(), ways)


def _look(ask: bool = False) -> str:
    from mint.core import prefs
    choice = str(prefs.get("meeting_transcriber") or "auto")
    key, model = has_key(), model_ready()
    if choice == "local":                            # chosen: the call never goes to Gemini
        heard = model
    elif choice == "gemini":
        heard = key
    else:
        heard = key or (model and _model_can_help())
    noted = key or has_brain(ask)
    if heard and noted:
        return ""
    if choice == "local" and not heard:
        return "model" if noted else "both"
    if not noted:                                    # a key does both
        return "signin" if heard and _brain() else "key"
    return "either" if choice == "auto" and not model and _model_can_help() else "key"


def missing(fresh: bool = False, ask: bool = False) -> str:
    """What has to be set up before a call can be recorded ("" = nothing). Unsure: nothing."""
    now = time.monotonic()
    if not fresh and now - _kept[0] < KEEP:
        return _kept[1]
    try:
        kind = _look(ask)
        if not kind and _sure():
            settled()
    except Exception:
        log.warning("what meetings need", exc_info=True)
        kind = ""
    _kept[:] = [now, kind]
    return kind


def _kept_off() -> bool:
    """There is a key, and the user chose to run Mint without it: saying "add a key" would be wrong."""
    from mint.core import gemini_keys
    return bool(gemini_keys.keys()) and gemini_keys.off()


OFF = "Mint runs on this Mac without Gemini, and the small model can't write notes of a whole call"


_NO_GEMINI = "calls are written down by Gemini, and Mint runs without it. Change Transcribe with"


def short(kind: str) -> str:
    if kind in ("key", "both", "signin", "either") and _kept_off():
        if has_brain():
            return "Can't record yet: " + ("get the voice model" if kind == "either" else _NO_GEMINI + f" in {WHERE}") + "."
        return f"Can't record yet: {OFF}. Connect your AI plan, or let Mint use Gemini."
    what = {"key": "add a free Gemini key", "model": "download the voice model",
            "both": "add a Gemini key and the voice model", "either": "get the voice model or a Gemini key",
            "signin": "sign in to your AI plan or add a Gemini key"}.get(kind)
    return f"Can't record yet: {what} in {WHERE}." if what else ""


def _size() -> str:
    from mint.voice import local_speech
    model = local_speech.entry(local_speech.selected()) or {}
    return f"about {round(model['size'] / 1e8) * 100} MB" if model.get("size") else "one download"


def offers_model(kind: str) -> bool:
    """The voice model is worth offering: it is missing, and either needed or a choice."""
    if kind in ("model", "both", "either"):
        return True
    from mint.core import prefs
    return kind == "key" and prefs.get("meeting_transcriber") != "gemini" and not model_ready() and _model_can_help()


def offers_key(kind: str) -> bool:
    return kind in ("key", "both", "either", "signin") and not _kept_off()


def words(kind: str) -> str:
    if kind in ("key", "both", "signin", "either") and _kept_off():
        if has_brain():                                  # (the notes are taken care of: it is about who listens)
            return (f"Mint runs on this Mac without Gemini. Download the voice model to write calls down here (free, {_size()})."
                    if kind == "either" else f"Mint runs on this Mac without Gemini, so Gemini can't write calls down. Set {WHERE} ▸ "
                    "Transcribe with to this Mac, or pick Gemini in Settings ▸ AI models & agents.")
        model = f" It also needs the voice model (free, {_size()})." if kind == "both" else ""
        return (f"{OFF}. Connect a Claude, ChatGPT or Google AI plan, or pick Gemini under Settings ▸ AI models & "
                f"agents ▸ What Mint runs on.{model}")
    free = "The key is free at aistudio.google.com/apikey."
    if kind == "key":
        extra = (f" Want calls written down on this Mac instead of by Gemini? Download the voice model too ({_size()})."
                 if offers_model(kind) else "")
        what = "to write calls down" if has_brain() else "to write the notes"
        return f"Mint needs a Gemini key {what}. {free}{extra}"
    if kind == "signin":
        name = {"claude": "Claude", "chatgpt": "ChatGPT", "google": "Google AI"}.get(_brain(), "AI")
        return f"Your {name} plan writes the notes, and Mint isn't signed in to it. Sign in, or add a Gemini key. {free}"
    if kind == "model":
        return f"You chose to have calls written down on this Mac. That needs the voice model: free, {_size()}."
    if kind == "both":
        return (f"Mint needs the voice model to write calls down on this Mac (free, {_size()}), and a Gemini key for the "
                f"notes. {free}")
    if kind == "either":
        return (f"Mint needs something that writes calls down: the voice model, which stays on this Mac (free, {_size()}), or a "
                f"Gemini key. {free}")
    return ""


def tell_once(place: str) -> bool:
    """True the first time in `place`; then not again, until it had worked and stopped working (settled)."""
    from mint.core import prefs
    if place in (prefs.get(TOLD) or []):
        return False
    prefs.update(TOLD, lambda told: sorted({*(told or []), place}))
    return True


def settled() -> None:
    """Everything is there: if it ever goes missing again, that is news."""
    from mint.core import prefs
    if prefs.get(TOLD):
        prefs.set(TOLD, [])
