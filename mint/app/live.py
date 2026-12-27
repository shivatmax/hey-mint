# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What the user is asking for right now, for code that runs mid-turn.

Gemini Live finishes a user turn in the transcript only when the whole
exchange ends - after the tools have run - so tool hooks cannot learn the
request from memory. The session calls heard() as transcription streams in and
typed() for typed requests; context_request() then gives the request in
progress (falling back to the last finished one).
"""

from __future__ import annotations

import contextlib
import contextvars
import threading
import time

_lock = threading.Lock()
_text = ""
_at = 0.0
_claimed_at = -1.0     # when the current request's context pack was delivered
_typed = False         # the current request was typed, not spoken
_turn = 0              # which utterance it is: more of the same transcript keeps the number
_since = 0             # the turn its first words were: speech added to it keeps this one
_said = ("", 0.0)       # Mint's last words, and when
_before = ""           # ... when they came just before the current request
_answered = False      # Mint has answered the current request
_newest = (0, "")      # where the newest utterance in it starts, and the offer of Mint's it says yes to
# A background job (background.py) has its own request: its tools see the job, not the conversation.
_job: contextvars.ContextVar = contextvars.ContextVar("mint_live_job", default=None)


@contextlib.contextmanager
def background(text: str, state: dict | None = None):
    """Code run for a background job sees `text` as the request, and claims its context pack once
    (`state` is kept by the job across its calls)."""
    if state is None:
        state = {}
    state.setdefault("text", " ".join(str(text).split()))
    state.setdefault("claimed", False)
    token = _job.set(state)
    try:
        yield
    finally:
        _job.reset(token)


def said(text: str, going_on: bool = False) -> None:
    """What Mint said last: the next request may be a yes to it. The yes before it is used up, unless its work is
    `going_on` ("On it.")."""
    global _said, _answered
    with _lock:
        _answered = _answered or bool(text.strip()) and not going_on
        _said = (" ".join(str(text).split()), time.monotonic())


def _just_said() -> str:
    """... for one request only: after a "stop" or a "no" that Mint did not answer, a later yes is to something else."""
    global _said
    last, _said = _said, ("", 0.0)
    return last[0] if time.monotonic() - last[1] <= 120 else ""


def heard(chunk: str, new_turn: bool = False) -> None:
    global _text, _at, _typed, _turn, _since, _newest, _before, _answered
    with _lock:
        if new_turn or time.monotonic() - _at > 20:
            _before = _just_said()
            _text, _newest = "", (0, "")
            _typed = _answered = False
            _turn += 1
            _since = _turn
        _text = (_text + chunk) if _text else chunk.lstrip()
        _at = time.monotonic()


def typed(text: str) -> None:
    global _text, _at, _typed, _turn, _since, _newest, _before, _answered
    with _lock:
        _text, _at, _typed, _newest, _before = text, time.monotonic(), True, (0, ""), _just_said()
        _answered = False
        _turn += 1
        _since = _turn


def new_utterance(words: str = "", offer: str = "") -> None:
    """New speech inside a turn already under way (the transcript carries on, and ends in `words`); `offer`: what
    Mint had offered, when it is only a yes to that."""
    global _turn, _newest, _answered
    with _lock:
        _turn += 1
        _answered = False
        _newest = (max(0, _text.rfind(words.strip())) if words.strip() else 0, " ".join(offer.split()))


def newest(max_age: float = 180.0) -> str:
    """The newest utterance of request() alone, with what a yes was to ("yes (Should I email Sam too?)")."""
    if _job.get() is None:
        with _lock:
            start, offer = _newest
            if _text and (start or offer) and time.monotonic() - _at <= max_age:
                return " ".join(_text[start:].split()) + (f" ({offer})" if offer else "")
    return request(max_age)


def yes_to(max_age: float = 180.0) -> tuple[str, str]:
    """The newest utterance and what Mint had just said, which it may be a yes to ("yes", "Shall I place the order?").
    Once Mint has answered, that yes agrees to nothing more."""
    with _lock:
        start, offer = _newest
        if _job.get() is None and time.monotonic() - _at <= max_age and (offer or not start):
            return "" if _answered else _text[start:], offer or _before
    return "", ""


def turn() -> int:
    """The utterance in progress; a background job's request never changes (0)."""
    if _job.get() is not None:
        return 0
    with _lock:
        return _turn


def since() -> int:
    """The turn that request() began in: the same while words are added to it (0 in a background job)."""
    if _job.get() is not None:
        return 0
    with _lock:
        return _since


def was_typed() -> bool:
    """The request in progress was typed (so nothing in it was misheard)."""
    if _job.get() is not None:
        return True
    with _lock:
        return _typed


def said_yes() -> bool:
    """Is the newest utterance a yes to something Mint offered to do?"""
    with _lock:
        return bool(_newest[1])


def request(max_age: float = 180.0) -> str:
    job = _job.get()
    if job is not None:
        return job["text"]
    with _lock:
        if _text and time.monotonic() - _at <= max_age:
            return " ".join(_text.split())
    from mint.knowledge.learner import learner
    return learner.last_request()


def current_request(max_age: float = 180.0) -> str:
    """The request being worked on, only while it is current: '' when it is older than `max_age` (unlike request(),
    no fall back to the learner's last request, which may be hours old)."""
    job = _job.get()
    if job is not None:
        return job["text"]
    with _lock:
        if _text and time.monotonic() - _at <= max_age:
            return " ".join(_text.split())
    return ""


def claim_context(max_age: float = 180.0) -> str:
    """The current request, once: '' if its context was already delivered."""
    global _claimed_at
    job = _job.get()
    if job is not None:
        if job["claimed"]:
            return ""
        job["claimed"] = True
        return job["text"]
    text = request(max_age)
    with _lock:
        if not text or _claimed_at == _at:
            return ""
        _claimed_at = _at
    return text
