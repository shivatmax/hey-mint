# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Whose turn it is, for the live session (session.py): small state, no audio device and no threads.

    ReplyCut   a reply the user cut off stays cut off until the model's turn ends
    Endpoint   the user finished speaking (only used without a voice lock, whose gate says so itself)
    ShortWords the sound of a short utterance, for the commands read on this Mac
    Backlog    what was said while the connection was being made again, a few seconds of it
    loud       a held clip with no quiet in it that is plainly not silence
"""
from __future__ import annotations

import time
from collections import deque

import numpy as np

RATE_BYTES = 32000          # 16 kHz, 16-bit, mono: bytes a second


class ReplyCut:
    """The server goes on sending a reply after the user cut it (the talk keys, Stop, talking over it): the mic may
    be going elsewhere, so it never hears them. Its sound and words are dropped until that turn ends
    (turn_complete, interrupted, a new connection). Never for ever, so the next reply is not swallowed: a gap in
    the stream, or a new request of ours, ends it too."""

    GAP = 2.0          # nothing of the cut reply for this long: the next words are a new one
    STREAMING = 1.0    # ... still arriving: it sent something this recently
    AFTER_ASK = 5.0    # a new request while it was still arriving: this long at most

    def __init__(self) -> None:
        self.generating = False      # the server is sending a reply (sound or words) and has not ended its turn
        self.cut = False
        self._seen = 0.0             # the last piece that was dropped
        self._until = 0.0

    def start(self, awaiting: bool = False) -> bool:
        """The user cut Mint off. `awaiting`: nothing of the reply has arrived yet, but it is on its way."""
        if not (self.generating or awaiting):
            return False
        self.cut, self._seen, self._until = True, 0.0, 0.0
        return True

    def end(self) -> None:
        self.cut = False

    def turn_over(self) -> None:
        self.cut = self.generating = False

    def stale(self, now: float | None = None, holding: bool = False) -> bool:
        """For each piece of sound or words from the server: is it part of the reply that was cut? `holding`: the
        talk keys are still down, so the user still has the floor, gap or not."""
        if not self.cut:
            return False
        now = time.monotonic() if now is None else now
        if not holding and ((self._seen and now - self._seen > self.GAP) or (self._until and now > self._until)):
            self.cut = False
            return False
        self._seen = now
        return True

    def asked(self, now: float | None = None) -> None:
        """Something new was said to the model: its answer must be heard."""
        if not self.cut:
            return
        now = time.monotonic() if now is None else now
        if not self._seen or now - self._seen > self.STREAMING:
            self.cut = False
        else:
            self._until = now + self.AFTER_ASK


class Endpoint:
    """End of speech from loudness alone, for someone without a trained voice lock: sound well above the room's
    noise, then a quiet stretch. The noise is the quietest frame of the last few seconds, so a fan or a running
    video soon stops counting. A few float operations a frame, and only while Mint is awake."""

    LEAST = 0.012       # never counted as speech below this (session._route_audio)
    VOICED = 0.25       # seconds of sound before it is speech
    QUIET = 0.7         # seconds of quiet that end it (the server's own end of turn)
    WINDOW = 1.5        # the noise floor: the quietest frame of the last one or two of these

    def __init__(self) -> None:
        self.speaking = self.loud = False
        self._voiced = self._quiet = self._peak = self._age = 0.0
        self._low = self._last_low = None

    def over(self) -> None:
        """What was being said doesn't count any more; the room's noise stays known."""
        self.speaking = self.loud = False
        self._voiced = self._quiet = self._peak = 0.0

    def feed(self, level: float, seconds: float) -> str:
        """One frame's loudness (rms, 0-1). "start", "end" or ""."""
        self._age += seconds
        self._low = level if self._low is None else min(self._low, level)
        floor = self._low if self._last_low is None else min(self._low, self._last_low)
        if self._age >= self.WINDOW:
            self._last_low, self._low, self._age = self._low, None, 0.0
        threshold = max(self.LEAST, floor * 2.5) if self._last_low is not None else self.LEAST
        self.loud = level > threshold
        if self.loud:
            self._quiet = 0.0
            self._voiced += seconds
            self._peak = max(self._peak, level)
            if not self.speaking and self._voiced >= self.VOICED:
                self.speaking = True
                return "start"
            return ""
        self._quiet += seconds
        if not self.speaking:
            if self._quiet > 0.2:
                self._voiced = self._peak = 0.0
            return ""
        if self._quiet < self.QUIET:
            return ""
        spoke = self._peak > max(self.LEAST, floor * 2.5)     # steady noise that only now became the floor is not
        self.speaking = False
        self._voiced = self._peak = 0.0
        return "end" if spoke else ""


class ShortWords:
    """The sound of a short utterance, kept until a moment after its last word: long enough for a command ("next tab"),
    never for a whole request. session._quick_check reads it on this Mac."""

    QUIET = 0.35        # seconds of quiet after the last word
    LONGEST = 4.0       # seconds of speech: more than this is not a command
    LEAST = 0.25
    LEAD = 0.3          # kept from before the first loud frame: a word's soft beginning
    PART = 1.2          # seconds of speech between two looks at what was said so far (`so_far`)

    def __init__(self) -> None:
        self.utterance = 0               # goes up with each one, so a late answer knows it is late
        self._frames: deque = deque()
        self._size = 0
        self._voiced = self._quiet = 0.0
        self.speaking = self._long = False
        self._parts = 0

    def reset(self) -> None:
        self._frames.clear()
        self._size, self._voiced, self._quiet = 0, 0.0, 0.0
        self.speaking = self._long = False
        self._parts = 0

    def so_far(self) -> bytes:
        """The utterance up to now, every PART seconds while it goes on (b"" in between, and once it is too long)."""
        if not self.speaking or self._quiet or self._long or self._size < (self._parts + 1) * self.PART * RATE_BYTES:
            return b""
        self._parts = int(self._size / (self.PART * RATE_BYTES))
        return b"".join(self._frames)

    def skip(self) -> None:
        """The rest of what is being said now is not a command: its beginning was not heard ("don't" of "don't stop")."""
        self.reset()
        self.speaking = self._long = True

    def feed(self, pcm: bytes, loud: bool) -> bytes:
        """One frame. The whole utterance, once, when it has just ended; b"" otherwise."""
        seconds = len(pcm) / RATE_BYTES
        if not self.speaking and not loud:
            self._voiced = 0.0
        if loud:
            self._voiced += seconds
            self._quiet = 0.0
            if not self.speaking:
                self.speaking = True
                self.utterance += 1
        elif self.speaking:
            self._quiet += seconds
        if not self._long:
            self._frames.append(pcm)
            self._size += len(pcm)
        if not self.speaking:
            while self._size > self.LEAD * RATE_BYTES and len(self._frames) > 1:
                self._size -= len(self._frames.popleft())
            return b""
        if self._size > (self.LEAD + self.LONGEST + self.QUIET) * RATE_BYTES:
            self._frames.clear()
            self._size, self._long = 0, True
        if self._quiet < self.QUIET:
            return b""
        whole = b"" if self._long or self._voiced < self.LEAST else b"".join(self._frames)
        self.reset()
        return whole


class Backlog:
    """Microphone audio while there is no connection: the last SECONDS of it, and nothing older than MAX_AGE is
    sent. Sent only if someone spoke in it."""

    SECONDS = 8.0
    MAX_AGE = 10.0

    def __init__(self) -> None:
        self._frames: deque = deque()        # (when, pcm, loud)
        self._size = 0

    def add(self, pcm: bytes, level: float, now: float) -> None:
        self._frames.append((now, pcm, level > Endpoint.LEAST))
        self._size += len(pcm)
        while self._size > self.SECONDS * RATE_BYTES and len(self._frames) > 1:
            self._size -= len(self._frames.popleft()[1])

    def size(self) -> int:
        return self._size

    def clear(self) -> None:
        self._frames.clear()
        self._size = 0

    def take(self, now: float) -> bytes:
        """What is still fresh, b"" if nobody spoke in it. Empties the buffer."""
        fresh = [(pcm, loud) for at, pcm, loud in self._frames if now - at <= self.MAX_AGE]
        self.clear()
        return b"".join(pcm for pcm, _ in fresh) if any(loud for _, loud in fresh) else b""


def loud(pcm: bytes) -> bool:
    """A second or more of real sound, whatever its shape. dictation._spoken looks for words standing out from the
    quiet between them, and a clip with no quiet in it - a noisy room, a raw mic turned up - failed it (12 Dec:
    7.7 s held at rms 0.06, "nothing heard"). A deliberate hold that loud goes to the model, which can hear it."""
    samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768
    return samples.size >= RATE_BYTES // 2 and float(np.sqrt(np.mean(samples * samples))) >= 0.03
