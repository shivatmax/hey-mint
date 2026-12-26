# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""See my screen while I talk (the setting `see_while_talking`, off until switched on).

Asked "what does this error mean?", the model calls its `look` tool, waits for the picture and only then answers. With
the setting on, a picture of the window in front goes to it as the user begins to speak: it has it when the question
ends, and answers about 0.7 s sooner (bench/seeing_probe.py). A picture sent once the question is over comes too late -
the model still calls look - and with one in hand, answers about anything else start 0.1 to 1 s later: hence a setting.

One picture for each thing said, and none while the window looks exactly as it did. Never while the cursor is in a
password box, nor a password manager, a private window, an app on screen memory's skip list or Mint itself. (A password
box elsewhere in the window may be in the picture; what is typed there shows as dots.) The model takes the newest picture for
the screen as it is now, so when the window in front may not be shown after another one was, it is told so: by a
picture with nothing but those words on it."""

from __future__ import annotations

import io
import logging
import time

log = logging.getLogger("mint.app.seeing")

PREF = "see_while_talking"
SIDE = 1280                  # pixels of the longer side
QUALITY = 0.6
NEW_AFTER = 1.5              # seconds without the user's voice: what comes next is a new utterance
LATEST = 2.5                 # a window that took longer than this is not sent: the question is probably over
NOTE = ("While the user speaks you may be sent a picture of the window in front of them: the newest one is what they see "
        "now. Answer about the screen from it without calling look; call look when you got none, when it says the screen "
        "is not shown, or for the whole screen. Never mention the pictures when the request is not about the screen.")
_sent_at = float("-inf")


def enabled() -> bool:
    from mint.core import prefs
    return bool(prefs.get(PREF))


def seen_lately(within: float = 30.0) -> bool:
    """Was the model shown the window in front a moment ago (for what it then says about the screen)?"""
    return time.monotonic() - _sent_at < within


def window_now() -> tuple[bytes, str]:
    """(JPEG of the window in front, "") or (b"", why it is not shown)."""
    from mint.knowledge import screen_memory
    from mint.screen import memory_sources as sources
    app = sources.front()
    if not app:
        return b"", "no app"
    why = screen_memory.skip_app(app)
    if why:
        return b"", why
    seen = sources.read(int(app["pid"]), nodes=40, seconds=0.05)          # (its title and focus, not its text)
    why = screen_memory.may_not_see(app, seen, sources.browsers(), sources.private_window)
    if why:
        return b"", why
    image = sources.window_image(seen.get("window_id"))
    picture = sources.jpeg(image, SIDE, QUALITY) if image is not None else b""
    return (picture, "") if picture else (b"", "no picture")


def nothing_to_see() -> bytes:
    from PIL import Image, ImageDraw, ImageFont
    image = Image.new("RGB", (640, 200), (255, 255, 255))
    ImageDraw.Draw(image).text((40, 60), "THE SCREEN IS NOT SHOWN NOW.\nEarlier pictures are out of date.",
                               fill=(0, 0, 0), font=ImageFont.load_default(size=30))
    out = io.BytesIO()
    image.save(out, format="jpeg", quality=70)
    return out.getvalue()


class Ahead:
    """When a picture goes to the model, and which. `next` says what to send; `sent` is called once it went."""

    def __init__(self) -> None:
        self._voice_at = float("-inf")
        self._last = b""                 # the newest picture the model has
        self._shown = False              # ... and it takes that one for the screen as it is now

    def reset(self) -> None:
        """A new connection: which pictures the model still has is not known."""
        self._last = b""

    def begins(self, now: float) -> bool:
        """The user's voice is heard: is this the beginning of something they say?"""
        new = now - self._voice_at > NEW_AFTER
        self._voice_at = now
        return new

    def next(self) -> tuple[bytes, bool]:
        """(what to send now, is it the window), b"" for nothing. Off the event loop: ~0.1-0.2 s."""
        try:
            picture, why = window_now()
        except Exception:
            log.debug("no picture of the window in front", exc_info=True)
            picture, why = b"", "it failed"
        if not picture:
            log.debug("the window in front is not shown: %s", why)
            return (nothing_to_see() if self._shown else b""), False     # (told already, or never shown one)
        return (b"" if picture == self._last else picture), True

    def sent(self, picture: bytes, real: bool) -> None:
        global _sent_at
        self._last, self._shown = picture if real else b"", real
        if real:
            _sent_at = time.monotonic()
