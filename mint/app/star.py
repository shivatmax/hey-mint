# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""One small ask, once: "Like Mint? A star on GitHub helps." (the card is island.StarScene).

Only after Mint has been useful (JOBS finished jobs, the first at least DAYS days ago), a moment after another one
finished, with the user at the Mac and nothing going on that Mint can tell (a call, a recording with sound, dictation, a running job). Drawn once, it
never comes back, whatever they press. Mint can't see whether a star was given, and nothing is sent: the button opens
the page in the browser. The count lives in settings.json ("star_ask")."""

from __future__ import annotations

import logging
import subprocess
import threading
import time

log = logging.getLogger("mint.app.star")

URL = "https://github.com/shivatmax/hey-mint"
PREF = "star_ask"            # {"done": finished jobs, "since": the first one, "asked": when the card was drawn}
JOBS = 5
DAYS = 3
SETTLE = 8.0                 # s after a job ended: its own card and Mint's answer come first
PRESENT = 60.0               # s without a key or the pointer: they may have walked away
MARGIN = 1.0                 # s after the job's end from which a key or the pointer is surely the user's, not Mint's
WAITS = 300.0                # s the card may wait behind others; then a later job tries again
SHOWS = 20.0                 # s on screen
LOOK = 2.0                   # s between looks at the moment while there is a card: a call may begin meanwhile
ASIDE = 3.0                  # s the card stays aside after the notch last said it is needed (its ticks may be slow)
_lock = threading.Lock()
_aside = [0.0]               # until then (monotonic) the notch shows something that matters more
_card: dict = {}             # {"at": ready since, "seen": first drawn}; empty: nothing to show


def _state() -> dict:
    from mint.core import prefs
    value = prefs.get(PREF)
    return dict(value) if isinstance(value, dict) else {}


def _save(state: dict) -> None:
    from mint.core import prefs
    prefs.set(PREF, state)


def note_done(now: float | None = None) -> None:
    """A job of the user's finished well (outcomes.add). Never raises: the job's ending matters more."""
    try:
        now = time.time() if now is None else now
        with _lock:
            state = _state()
            if state.get("asked"):
                return
            done = int(state.get("done") or 0)
            since = float(state.get("since") or now)
            if done < JOBS:                          # (enough is enough: no settings write per job after that)
                done += 1
                _save({"done": done, "since": since})
        if done >= JOBS and now - since >= DAYS * 86400:
            timer = threading.Timer(SETTLE, _ask, args=(now,))
            timer.daemon = True
            timer.start()
    except Exception:
        log.debug("star count", exc_info=True)


def _in_call() -> str:
    """A call, a recording or dictation is on: never now, not even once it is drawn."""
    from mint.app import updater
    from mint.app.session import _is_call_app
    from mint.core import prefs
    from mint.tools import meetings
    from mint.voice import devices
    busy = updater._others_busy()
    if busy:
        return busy
    session = updater._live_session()
    if getattr(session, "meet", None) is not None:
        return "in Mint's own Meet call"
    if getattr(session, "_in_call", "") or getattr(session, "_mic_lent_to", ""):
        return "in a call"
    if meetings.remote_busy():
        return "a meeting is recorded"
    if meetings.on_call():                           # (a muted browser call holds no microphone)
        return "in a call"
    extra = list(prefs.get("share_mic_apps") or [])
    for user in devices.mic_users():                 # (not anyone with the mic: some helpers hold it all day)
        bundle = str(user.get("bundle") or "")
        if _is_call_app(bundle, extra) or meetings.is_native_call_app(bundle) or meetings.browser_bundle(bundle):
            return "in a call, or another app records"
    return ""


def _talking() -> bool:
    from mint.app import background, updater
    session = updater._live_session()
    return session is not None and not background.quiet(session)


def _bad_moment(ended: float) -> str:
    """Why not now ("" when it is fine). `ended`: when the job did; Mint's own clicks came before that, so only a key
    or the pointer since then shows that somebody is there."""
    from mint.app import outcomes, updater
    from mint.core import powerstate, prefs
    if prefs.get("stay_hidden"):
        return "Mint stays hidden until it is needed"
    if powerstate.away() or updater._idle_seconds() > min(PRESENT, time.time() - ended - MARGIN):
        return "nobody at the Mac"
    if outcomes.running():
        return "a job is running"
    if _talking():
        return "talking"
    return _in_call()


def _fine(look, *args) -> bool:
    try:
        why = look(*args)
    except Exception:
        log.debug("star moment", exc_info=True)
        return False
    if why:
        log.debug("star: not now (%s)", why)
    return not why


def _ask(ended: float) -> None:
    """The timer's thread: offer, then keep an eye on the moment for as long as there is a card."""
    from mint.core import pools
    with pools.pool():
        going = offer(ended)
    while going:
        time.sleep(LOOK)
        with pools.pool():                           # (minutes long: each look frees its own)
            going = _watch(ended)


def offer(ended: float) -> bool:
    """Let the card show, if this is a good moment. A bad one is no loss: the next finished job tries again."""
    if not _fine(_bad_moment, ended):
        return False
    with _lock:
        if _card or _state().get("asked"):
            return False
        _card.update(at=time.time(), seen=0.0)
    from mint.core import nudge
    nudge.poke()
    return True


def _watch(ended: float) -> bool:
    """One look (never on the main thread: asking Core Audio takes a while). -> is there still a card? Before it is drawn
    the whole moment must be good (it may have waited behind another card); after that only a call takes it away."""
    now = card()
    if now is None:
        return False
    if _fine(_in_call) if now["seen"] else _fine(_bad_moment, ended):
        if _talking():
            step_aside()                             # they went on talking to Mint: its words come first
        return True
    close()
    return False


def step_aside() -> None:
    """The notch, at each tick while it has an agent's question, an error, Mint's words or results to show: a card would
    cover them. A card that was being shown keeps half its time for afterwards."""
    _aside[0] = time.monotonic() + ASIDE
    if _card:
        with _lock:
            if _card and _card["seen"]:
                _card["seen"] = max(_card["seen"], time.time() - SHOWS / 2)


def showable() -> bool:
    return time.monotonic() >= _aside[0] and card() is not None


def card() -> dict | None:
    """The ask while it should show, else None (the island asks many times a second: nothing slow here)."""
    if not _card:
        return None
    with _lock:
        if not _card:
            return None
        now = time.time()
        first = _card["seen"]
        if now - (first or _card["at"]) >= (SHOWS if first else WAITS) or now - _card["at"] >= WAITS + SHOWS:
            _card.clear()
            return None
        return dict(_card)


def seen(keep: float = 0.0) -> None:
    """It is on screen: that was the one time (not on a locked screen: nobody saw it). `keep`: being read, so at least
    this many seconds are left."""
    from mint.core import powerstate
    if not _card or powerstate.away():
        return
    now = time.time()
    with _lock:
        if not _card:
            return
        if keep and _card["seen"]:
            _card["seen"] = max(_card["seen"], now - SHOWS + keep)
            return
        if _card["seen"]:
            return
        _card["seen"] = now
        _save({**_state(), "asked": int(now)})


def close() -> None:
    with _lock:
        _card.clear()
    from mint.core import nudge
    nudge.poke()


def open_page() -> None:
    close()
    subprocess.run(["open", URL], check=False)
