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
import re
import threading
import time

_lock = threading.Lock()
_text = ""
_at = 0.0
_claimed_at = -1.0     # when the current request's context pack was delivered
_typed = False         # the current request was typed, not spoken
_turn = 0              # which utterance it is: more of the same transcript keeps the number
_turn_at = 0.0         # when that one began (time.monotonic())
_since = 0             # the turn its first words were: speech added to it keeps this one
_said = ("", 0.0)       # Mint's last words, and when
_before = ""           # ... when they came just before the current request
_answered = False      # Mint has answered the current request
_own_from = 0           # where the user's own words in _text start: what stands before came from a program (`mint --say`)
_prior = ""            # the user's own request before this one, when Mint asked back about it ("Which one?")
_newest = (0, "")      # where the newest utterance in it starts, and the offer of Mint's it says yes to
# A background job (background.py) has its own request: its tools see the job, not the conversation.
_job: contextvars.ContextVar = contextvars.ContextVar("mint_live_job", default=None)


@contextlib.contextmanager
def background(text: str, state: dict | None = None, asked: dict | None = None):
    """Code run for a background job sees `text` as the request, and claims its context pack once
    (`state` is kept by the job across its calls). `asked`: permission() of when the job was asked for. The text of a job is
    written by the model, so it says what to do but allows nothing risky: authority() is the user's own words."""
    if state is None:
        state = {}
    state.setdefault("text", " ".join(str(text).split()))
    if asked is not None:
        state["asked"] = asked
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


_ASKED_BACK = re.compile(r"(?:^|[.!?,]\s+|\b(?:sure|ok|okay) )(?:which|who|whom|whose|what (?:time|day|name|file|folder|address|number|size)|(?:do|did) you mean)"
                         r"\b(?!.*\b(?:else|next|now|first|do|like|want)\b(?! you mean))[^.!?]*\?\W*$", re.I)
# "Send it now, or keep it as a draft?": the answer may be the other thing to do. "Sent it. Which ...?": that request is over.
_OR_DO = re.compile(r"\bor\s+(?:(?:should|shall|do|would|i|you|we|me|to|just|only|rather|simply|want|like|prefer)\s+)*(?:keep|save|draft|archive|hold|leave|delete|"
                    r"remove|send|reply|forward|wait|move|edit|print|cancel|post|publish|make|write|share|copy|schedule|not|skip|hide|rename|store|put|let|"
                    r"trash|undo|stop|check|review|read|open|show)\b", re.I)
_OVER = re.compile(r"\b(?:sent|done|finished|deleted|removed|ordered|bought|paid|booked|posted|published|submitted|replied|emailed|forwarded)\b", re.I)
_SMALL = set("a an the to for of in on at and or is are it its i me my you your do does did want like would should can could please with from by that this one ones".split())
# An answer that picks one of the things asked about, and says nothing else: "the Q3 one", "to Sam", "both", "2". Whatever else it
# may be ("drop the report") doesn't go with the request: Mint asks once more.
_PICKS = re.compile(r"\W*(?:the|this|that|these|those|both|all|my|his|her|their|for|to|from|at|on|in|first|second|third|last|\d+)\b", re.I)
_ONE = re.compile(r"\b(?:ones?|both|all|first|second|third|last|latest|newest|oldest|\d+)\b", re.I)
_NO_PICK = re.compile(r"\b(?:no|not|don['’]?t|none|neither|never|nothing|leave|skip|cancel|stop|forget|wait|later|keep|archive|hold|stays?|just|thoughts?|instead|"
                      r"actually|already|got|thanks?|thank|fine|good|set|okay|mistake|bad|s|is|are|was|were|has|have|can|could|will|would|should|needs?)\b|^\W*(?:what|how|why|when|where)\b", re.I)
_OTHER = re.compile(r"\b(?:weather|news|music|lights?|volume|time)\b", re.I)


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))


def _picks(answer: str) -> bool:
    says, asked = _words(answer), _words(_before)
    if not says or len(says) > 6 or _NO_PICK.search(answer):
        return False
    if says <= asked:
        return True
    known = (asked | _words(_prior)) - _SMALL
    return bool(_PICKS.match(answer)) and (bool(says & known) or bool(_ONE.search(answer)) or (len(says) <= 3 and not _OTHER.search(answer)))


def _asked_back() -> str:
    """The request in hand when what Mint just said (_before) is a question about it (_lock held)."""
    own = " ".join(_text[_own_from:].split())
    if not own or time.monotonic() - _at > 180 or not _ASKED_BACK.search(_before) or _OR_DO.search(_before) or _OVER.search(_before):
        return ""
    return f"{_prior}. {own}" if _prior else own


def heard(chunk: str, new_turn: bool = False) -> None:
    global _text, _at, _typed, _turn, _turn_at, _since, _newest, _before, _answered, _own_from, _prior
    with _lock:
        if new_turn or time.monotonic() - _at > 20:
            _before = _just_said()
            _prior = _asked_back()
            _text, _newest, _own_from = "", (0, ""), 0
            _typed = _answered = False
            _turn, _turn_at = _turn + 1, time.monotonic()
            _since = _turn
        _text = (_text + chunk) if _text else chunk.lstrip()
        _at = time.monotonic()


def typed(text: str, by_program: bool = False) -> None:
    """A typed request. `by_program`: another program sent it (`mint --say`), or it is a note of Mint's own. It is what to do,
    and allows nothing risky by itself: request() has it, and authority(), yes_to() and current_request() don't."""
    global _text, _at, _typed, _turn, _turn_at, _since, _newest, _before, _answered, _own_from, _prior
    with _lock:
        _before = _just_said()
        _prior = "" if by_program else _asked_back()
        _own_from = len(text) if by_program else 0
        _text, _at, _typed, _newest = text, time.monotonic(), True, (0, "")
        _answered = False
        _turn, _turn_at = _turn + 1, time.monotonic()
        _since = _turn


def new_utterance(words: str = "", offer: str = "") -> None:
    """New speech inside a turn already under way (the transcript carries on, and ends in `words`); `offer`: what
    Mint had offered, when it is only a yes to that."""
    global _turn, _turn_at, _newest, _answered
    with _lock:
        _turn, _turn_at = _turn + 1, time.monotonic()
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
    Once Mint has answered, that yes agrees to nothing more. A job keeps the yes it was started with."""
    job = _job.get()
    if job is not None:
        return tuple((job.get("asked") or {}).get("yes") or ("", ""))
    with _lock:
        start, offer = _newest
        if _own_from and not _text[_own_from:].strip():
            return "", ""
        if _job.get() is None and time.monotonic() - _at <= max_age and (offer or not start):
            return "" if _answered else _text[start:], offer or _before
    return "", ""


def utterances() -> int:
    """How many there have been, asked from a background job too: a newer number means the user said something since."""
    with _lock:
        return _turn


def began() -> float:
    """When the newest utterance began (time.monotonic()), asked from a background job too: a stop after it was meant for it."""
    with _lock:
        return _turn_at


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


def permission() -> dict:
    """What the user themselves said that a job started now may act on: kept with the job, for background(). A short answer to
    "Which one?" goes with the request it is about."""
    text = authority()
    if _job.get() is None and _prior and text and _picks(text):
        text = f"{_prior}. {text}"
    return {"text": text, "yes": yes_to()}


def asked_for() -> str:
    """authority(), and in an automation's run the words it was made with too: for quitting an app or replacing a file, which the
    user can ask for ahead of time. Never for sending, deleting or buying."""
    job = _job.get()
    return " ".join(filter(None, (authority(), str(((job or {}).get("asked") or {}).get("mild") or ""))))


def authority() -> str:
    """The words that may allow something risky (sending, deleting, buying): the user's own. In a background job that is what
    they had said when it was started, never the job's text."""
    job = _job.get()
    if job is not None and job.get("asked") is not None:
        return str(job["asked"].get("text") or "")
    if job is None and _own_from:                           # (however old: nothing the user said before it is asked for by it)
        return current_request()
    return request() or ""


def program_words(max_age: float = 180.0) -> str:
    """The whole request in progress when a program sent it, or its first words ('' when it is the user's own)."""
    if _job.get() is not None:
        return ""
    with _lock:
        return " ".join(_text.split()) if _own_from and time.monotonic() - _at <= max_age else ""


def current_request(max_age: float = 180.0) -> str:
    """What the user said for the request being worked on, only while it is current: '' when it is older than `max_age` (unlike
    request(), no fall back to the learner's last request, which may be hours old), or when a program sent it (program_words)."""
    job = _job.get()
    if job is not None:
        return job["text"]
    with _lock:
        if _text and time.monotonic() - _at <= max_age:
            return " ".join(_text[_own_from:].split())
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
