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


def heard(chunk: str, new_turn: bool = False) -> None:
    global _text, _at, _typed, _turn, _newest
    with _lock:
        if new_turn or time.monotonic() - _at > 20:
            _text, _newest = "", (0, "")
            _typed = False
            _turn += 1
        _text = (_text + chunk) if _text else chunk.lstrip()
        _at = time.monotonic()


def typed(text: str) -> None:
    global _text, _at, _typed, _turn, _newest
    with _lock:
        _text, _at, _typed, _newest = text, time.monotonic(), True, (0, "")
        _turn += 1


def new_utterance(words: str = "", offer: str = "") -> None:
    """New speech inside a turn already under way (the transcript carries on, and ends in `words`); `offer`: what
    Mint had offered, when it is only a yes to that."""
    global _turn, _newest
    with _lock:
        _turn += 1
        _newest = (max(0, _text.rfind(words.strip())) if words.strip() else 0, " ".join(offer.split()))


def newest(max_age: float = 180.0) -> str:
    """The newest utterance of request() alone, with what a yes was to ("yes (Should I email Sam too?)")."""
    if _job.get() is None:
        with _lock:
            start, offer = _newest
            if _text and (start or offer) and time.monotonic() - _at <= max_age:
                return " ".join(_text[start:].split()) + (f" ({offer})" if offer else "")
    return request(max_age)


def turn() -> int:
    """The utterance in progress; a background job's request never changes (0)."""
    if _job.get() is not None:
        return 0
    with _lock:
        return _turn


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
