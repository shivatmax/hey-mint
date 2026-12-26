# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The stop switch.

When the user says "stop", the running tool is abandoned - but its thread may
still be mid-way through a click or a paste, and threads cannot be killed. So
every synthetic key, click and scroll checks this switch first: once stopped,
Mint posts no more input until the next request starts.
"""

from __future__ import annotations

import re
import threading

_stopped = threading.Event()
_generation = 0          # bumped by every stop; long background waits compare it
_stopped_at = 0.0        # time.monotonic() of the last stop
_floor = 0               # bumped when the user takes the floor (the session: stop, talking over Mint)
_floor_lock = threading.Lock()


def stop() -> None:
    global _generation, _stopped_at
    import time
    _generation += 1
    _stopped_at = time.monotonic()
    _stopped.set()


def take_floor() -> None:
    """Any thread: the user said stop or talked over Mint. What Mint was about to show for what it was saying
    (a drawn series still to come, a drawing queued but not yet started) is stale: it compares floor()."""
    global _floor
    with _floor_lock:
        _floor += 1


def floor() -> int:
    return _floor


def stopped_at() -> float:
    return _stopped_at


def generation() -> int:
    return _generation


def resume() -> None:
    _stopped.clear()


def stopped() -> bool:
    return _stopped.is_set()


DEFAULT_WORDS = ["stop", "stop it", "stop everything", "cancel", "cancel that", "abort",
                 "enough", "hold on", "never mind", "nevermind", "shut up",
                 "ruko", "ruk jao", "bas karo", "rehne do", "रुको", "रुक जाओ", "बस करो", "रहने दो"]
# Hindi: only as the whole utterance ("isko rehne do yahan" is a request). Not "band karo" - close or turn off.
_ALONE = {"ruko", "ruk jao", "bas karo", "rehne do", "रुको", "रुक जाओ", "बस करो", "रहने दो"}
_NEGATIONS = {"don't", "dont", "do", "not", "never", "no", "won't", "can't"}
# "stop recording", "stop the screen recording", "stop the music": a request about one thing, for the
# model - not the stop switch (which would leave that very recording running).
_OBJECTS = {"recording", "record", "recordings", "screen", "video", "meeting", "call", "music", "song", "playing",
            "playback", "sharing", "share", "timer", "alarm", "caffeinate", "keeping", "watching", "tutor", "lesson",
            "teaching", "dictation", "notes", "automation", "reminder", "focus"}
_DETERMINERS = {"the", "my", "this", "that", "our"}
# "cancel my 3pm meeting", "cancel the timer": something to do, not the stop switch (it left the meeting there). Only
# things that are never the work under way: "cancel the email" / "the order" may be meant for what Mint is doing now.
_CANCELLED = {f"{w}{s}" for w in ("meeting", "event", "appointment", "timer", "alarm", "reminder", "subscription", "membership",
                                  "trial", "lunch", "dinner", "standup") for s in ("", "s")}
_THE_WORK = {"job", "jobs", "task", "tasks", "request", "current", "everything", "it", "and", "then", "but"}
_A_STOP = {"bus", "train", "tram", "metro", "taxi", "first", "last", "next", "a", "the", "to"}      # "... at the bus stop"
_NEW_CLAUSE = {"i", "i'm", "i've", "we", "we're", "because", "since", "so", "there's"}      # "cancel that I have a meeting"
_NOT_IT = {"about", "for", "to", "with", "stop", "don't", "dont", "not", "no", "wait", "email", "mail", "message", "draft",
           "reply", "search", "order", "payment", "call"}
# What may follow the thing. Any other word may make it the work under way: "the lunch order", "the reminder you're making".
_AFTER_IT = {"with", "at", "on", "for", "from", "in", "to", "about", "called", "named", "of", "by", "before", "after", "if", "and",
             "then", "that", "this", "next", "today", "tomorrow", "tonight", "morning", "afternoon", "evening", "am", "pm",
             "instead", "too", "also", "again", "scheduled", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
             "sunday"}
_SKIPPED = {"mint", "hey", "please", "okay", "ok", "now"}


def _about_something(words: list[str], after: int) -> bool:
    """The words right after "stop" name a thing to stop ("stop recording", "stop the music")."""
    rest = words[after:after + 3]
    while rest and rest[0] in _DETERMINERS:
        rest = rest[1:]
    return bool(rest) and rest[0] in _OBJECTS


def _cancels_something(rest: list[str]) -> bool:
    """The words after "cancel", up to the end of its clause, name such a thing, or will ("cancel my", heard so far)."""
    named = rest
    while named and named[0] in _DETERMINERS | {"all"}:
        named = named[1:]
    if not named:
        return bool(rest) and rest[-1] in {"the", "my", "our"}
    for i, word in enumerate(named[:5]):
        if word in _CANCELLED:
            if named[i + 1:i + 2] and named[i + 1] in _CANCELLED:        # ("the lunch meeting")
                continue
            return not named[i + 1:] or named[i + 1] in _AFTER_IT
        if word in _THE_WORK | _NOT_IT or word.endswith("ing"):      # "cancel the email about lunch", "cancel sending the ..."
            return False
    return False


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z']+|[\u0900-\u0963]+", text.lower())      # (Devanagari without the full stop)


def _plain(text: str) -> str:
    return re.sub(r"\b([ap])\.\s?m\b\.?", r"\1m", text.lower().replace("\u2019", "'"))      # ("3 p.m." ends no clause)


def _clauses(text: str) -> tuple[list[str], list[int]]:
    """The words of an utterance (without "Mint, please"), and where its clauses end among them."""
    words, ends = [], []
    for piece in re.findall(r"[a-z']+|[\u0900-\u0963]+|[,.;:!?\u2013\u2014](?=\s|$)", _plain(text)):
        if not (piece[0].isalpha() or piece[0] == "'" or "\u0900" <= piece[0] <= "\u0963"):
            ends.append(len(words))
        elif piece not in _SKIPPED:
            if piece in _NEW_CLAUSE:
                ends.append(len(words))
            words.append(piece)
    return words, [*ends, len(words)]


def is_stop(text: str, phrases: list[str] | None = None) -> bool:
    """Is this utterance the user telling Mint to stop?

    Only when it is short and plainly a command: "stop", "Mint, stop",
    "stop, open Slack instead". Not "the bus stop" in a long sentence, and not
    "don't stop".
    """
    words, ends = _clauses(text)
    if not words:
        return False
    # "Cancel my 3 pm meeting" is a request; a stop word said after it still stops, however long the sentence is by then:
    # one that begins a clause, follows "no" or "wait", or ends it all. Not "... the reminder to stop smoking".
    asked = next((i for i, word in enumerate(words[:5]) if word == "cancel" and _cancels_something(
        words[i + 1:min(e for e in ends if e > i)])), len(words))
    for phrase in phrases or DEFAULT_WORDS:
        target = _words(phrase)
        n = len(target)
        if not n:
            continue
        if " ".join(target) in _ALONE:
            if words == target or (asked < len(words) - n and words[-n:] == target):
                return True
            continue
        for i in range(len(words) - n + 1):
            if words[i:i + n] != target:
                continue
            if i > 0 and words[i - 1] in _NEGATIONS and not (
                    words[i - 1] == "no" and (i > asked or set(words[:i]) <= {"no", "oh", "wait"})):       # ("No, no, stop!")
                continue
            if target[-1] == "stop" and _about_something(words, i + n):
                continue
            if target[0] == "cancel" and _cancels_something(words[i + n:min(e for e in ends if e >= i + n)]):
                continue
            # A command: the whole utterance is short, or it leads with the phrase.
            if len(words) <= 5 or i == 0 or i > asked and (
                    i in ends or words[i - 1] in {"no", "wait", "actually", "oh"} or
                    (i + n == len(words) and words[i - 1] not in _A_STOP)):
                return True
    return False
