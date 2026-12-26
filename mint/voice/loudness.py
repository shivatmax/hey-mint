# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""How loud Mint speaks: Settings ▸ Voice ▸ Speaking ▸ How loud, and Mint's own row in Mint Sound.

Changed where Mint plays it, never by Mint Sound: a voice that another program plays again is one macOS's echo cancelling
doesn't know, and Mint would hear itself.
"""

from __future__ import annotations

import math

from mint.core import prefs

# (numpy only where samples are: Mint Lite uses shown() and tidy(), and stays without it)

MOST = 1.5                      # as in Mint Sound: past 1 it is louder than it can be by itself
KNEE = 0.7                      # above this a boosted voice is bent, not cut off


def tidy(value) -> float:
    """What somebody asked for -> 0 to MOST; anything strange is as usual."""
    try:
        level = float(value)
    except (TypeError, ValueError, OverflowError):
        return 1.0
    return round(min(max(level, 0.0), MOST), 3) if math.isfinite(level) else 1.0


def gain() -> float:
    """What the samples are multiplied by. Half the way on the slider sounds about half as loud."""
    return tidy(prefs.get("voice_loudness")) ** 2


def boosted(samples, by: float):
    """Float samples in -1 to 1, louder: the loudest parts are bent below 1, so that nothing crackles."""
    import numpy as np
    loud = samples * by
    size = np.abs(loud)
    bent = KNEE + (1 - KNEE) * np.tanh((size - KNEE) / (1 - KNEE))
    return np.where(size > KNEE, np.sign(loud) * bent, loud).astype(np.float32)


def adjusted(chunk: bytes, by: float) -> bytes:
    """16-bit mono at that gain."""
    if by == 1:
        return chunk
    import numpy as np
    samples = np.frombuffer(chunk[:len(chunk) // 2 * 2], dtype=np.int16).astype(np.float32) / 32768
    loud = boosted(samples, by) if by > 1 else samples * by
    return (loud * 32767).astype(np.int16).tobytes()


def shown() -> dict | None:
    """What an app that shows Mint's voice is told (Mint Sound's row). Silent is "Spoken replies" switched off. None: the voice as a
    whole is switched off, so there is nothing to set."""
    if not (prefs.voice() and prefs.assistant()):
        return None
    return {"level": tidy(prefs.get("voice_loudness")), "silent": not prefs.get("voice")}


def wanted(said) -> dict:
    """What such an app asked for, tidied up; without a word about silence it stays as it is."""
    said = said if isinstance(said, dict) else {}
    silent = said.get("silent")
    return {"level": tidy(said.get("level", prefs.get("voice_loudness"))),
            "silent": silent if isinstance(silent, bool) else not prefs.get("voice")}
