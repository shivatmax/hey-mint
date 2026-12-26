# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""meeting_echo: which of the microphone's lines are the call leaking out of the speakers, decided from the audio.

Runs once, after the call, in the notes worker (never while recording, never while idle). Without headphones the
microphone hears the call a little late and quieter. The words alone cannot always tell (a different engine writes the
two copies differently, a muffled copy comes out as other words); the sound can.

How, in four steps, all on loudness curves (one number per 10 ms) so a two-hour call is a few MB:
1. `envelope`: each track's WAV is read in 30 s chunks and reduced to its loudness curve.
2. `find_leak`: the curves are compared in 2 s windows while both tracks have sound. If the microphone follows the call's
   curve at one steady delay (0 to 2 s, the room's lag) in a good share of those windows, the call is leaking; the
   usual level of the leak (gain) is read from the same windows. Two people talking over each other follow each other
   now and then at random delays, so one steady delay is the evidence; without it nothing is ever dropped (with
   headphones a short reply that repeats the call's words is the person's own).
3. `Leak.is_echo`: for a line (a..b seconds) the leak is predicted (the call's curve, delayed, times the gain). The line
   is echo when the microphone is no louder than that prediction while the call has sound, and follows its shape.
   Anything the prediction cannot explain is the person's own voice: a line with more than a sixth of its sound
   above the prediction is kept (double talk), and so is a line where the call is quiet.
4. `drop_leaked`: the lines judged echo go. The word check (`meeting_speakers.drop_echo`) still runs afterwards as a
   safety net on what is left.

Every doubt keeps the line: too little sound, no evidence, an unreadable file, a failure anywhere.

Why not subtract the echo from the audio (AEC3 as in Yogurt)? It needs a native WebRTC build or a long adaptive filter
in Python run over hours of audio, and the speech model would then hear a processed track; the curves answer the
only question the notes need (is this line the user's?) at a tiny cost. Apple's voice processing on the recorder's
microphone is not used either: it changes the mic's own sound (Yogurt found it silenced Zoom's mic).

Pure functions first (tested on synthetic signals), then the glue that reads the WAVs.
"""

from __future__ import annotations

import logging
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

log = logging.getLogger("mint.tools.meeting_echo")

RATE = 16000
BLOCK = 0.01                    # seconds per loudness value
BLOCK_SAMPLES = int(RATE * BLOCK)
CHUNK_SECONDS = 30              # the WAV is read this much at a time (about 1 MB)
WINDOW = 200                    # blocks (2 s) of a comparison window
MAX_LAG = 200                   # blocks: the call may reach the microphone up to 2 s late
MIN_LAG = -20                   # ... or a little early (clock skew between the tracks)
THEM_LOUD = 0.004               # the call has sound in a window from this mean level (of full scale)
ME_SOME = 0.0006                # the microphone has sound from this level
CORRELATED = 0.6                # a window follows the call when its curve correlates at least this much
MIN_ACTIVE = 10                 # windows with sound on both tracks needed before anything is believed
MIN_RATE = 0.4                  # share of those windows that must follow the call ...
MIN_STEADY = 0.6                # ... of which this share at the same delay (within LAG_SLACK) - or
STRONG_RATE = 0.7               # ... most of the active windows following, with a room that has two paths
LAG_SLACK = 3                   # blocks
OWN_RATIO = 1.8                 # the microphone above this many times the predicted leak is the person's own voice
OWN_SHARE = 1 / 6               # a line with more of its sound than this above the prediction is kept
MIN_SOUND = 30                  # blocks (0.3 s) of microphone sound needed to judge a line
MIN_COVER = 0.6                 # share of the line's sound that must fall where the call has sound
LINE_CORR = 0.5                 # the line's curve must follow the prediction this much
CALL_SOME = 0.002               # the (delayed) call has sound from this level
FLOOR_PERCENTILE = 10           # the microphone's own noise floor: this percentile of its curve ...
FLOOR_MAX = 0.003               # ... but never taken above this (a loud hum must not hide speech)
FLOOR_TIMES = 1.6               # sound = this many times the floor
LOCAL_SECONDS = 300             # a line's gain comes from windows this close in time (volume changes during a call)


def envelope(wav: Path) -> np.ndarray:
    """Loudness curve of a 16 kHz mono WAV: the RMS of every 10 ms, as a share of full scale (float32). Streams the
    file in chunks (bounded memory); a bad or empty file gives an empty curve."""
    out: list[np.ndarray] = []
    carry = np.zeros(0, np.float32)
    try:
        with wave.open(str(wav)) as w:
            if w.getsampwidth() != 2 or w.getframerate() != RATE:      # blocks would not match the lines' times
                return np.zeros(0, np.float32)
            channels = w.getnchannels()
            step = CHUNK_SECONDS * w.getframerate()
            while True:
                raw = w.readframes(step)
                if not raw:
                    break
                x = np.frombuffer(raw[:len(raw) - len(raw) % (2 * channels)], np.int16).astype(np.float32) / 32768.0
                if channels > 1:
                    x = x.reshape(-1, channels).mean(axis=1)
                x = np.concatenate([carry, x])
                n = len(x) // BLOCK_SAMPLES
                if n:
                    out.append(np.sqrt((x[:n * BLOCK_SAMPLES].reshape(n, BLOCK_SAMPLES) ** 2).mean(axis=1)))
                carry = x[n * BLOCK_SAMPLES:]
    except (OSError, EOFError, wave.Error):
        log.debug("envelope of %s", wav, exc_info=True)
    return np.concatenate(out).astype(np.float32) if out else np.zeros(0, np.float32)


def _delayed(env: np.ndarray, lag: int, a: int, b: int) -> np.ndarray:
    """Blocks a..b of `env` delayed by `lag` blocks (value t is the level `lag` blocks before t; zero outside)."""
    out = np.zeros(b - a, np.float32)
    lo, hi = max(a - lag, 0), min(b - lag, len(env))
    if hi > lo:
        out[lo + lag - a:hi + lag - a] = env[lo:hi]
    return out


def _best_lag(mic: np.ndarray, call: np.ndarray, t: int) -> tuple[int, float, float]:
    """For the window at block `t`: the (lag, correlation, gain) where the microphone's curve best follows the call's."""
    lo, hi = MIN_LAG, MAX_LAG
    c = call[t:t + WINDOW]
    pad = np.zeros(WINDOW + hi - lo, np.float32)
    start = t + lo
    seg = mic[max(start, 0):max(start, 0) + len(pad)]
    pad[max(-start, 0):max(-start, 0) + len(seg)] = seg[:len(pad) - max(-start, 0)]
    wins = np.lib.stride_tricks.sliding_window_view(pad, WINDOW)            # (hi - lo + 1, WINDOW)
    wc = wins - wins.mean(axis=1, keepdims=True)
    cc = c - c.mean()
    den = np.sqrt((wc * wc).sum(axis=1) * float((cc * cc).sum())) + 1e-12
    corr = (wc @ cc) / den
    k = int(np.argmax(corr))
    level = float(c.mean())
    return lo + k, float(corr[k]), float(wins[k].mean() / level) if level > 0 else 0.0


@dataclass
class Leak:
    """What the call's leak into the microphone looks like in this meeting."""
    lag: int                              # blocks the microphone is behind the call
    gain: float                           # the microphone's level next to the call's, in the windows that follow it
    gains: list[tuple[float, float]]      # (seconds, gain) per window that follows
    floor: float                          # the microphone's noise floor
    active: int                           # windows with sound on both tracks
    following: int                        # of those, windows that followed the call at the room's lag
    mic: np.ndarray
    call: np.ndarray

    def gain_at(self, seconds: float) -> float:
        near = [g for t, g in self.gains if abs(t - seconds) <= LOCAL_SECONDS]
        return float(np.median(near)) if near else self.gain

    def predicted(self, a: int, b: int, gain: float) -> np.ndarray:
        """The leak's loudness over blocks a..b: the call's curve at the room's lag (the loudest within LAG_SLACK of it),
        times the gain."""
        best = np.zeros(b - a, np.float32)
        for d in range(-LAG_SLACK, LAG_SLACK + 1):
            best = np.maximum(best, _delayed(self.call, self.lag + d, a, b))
        return best * gain

    def is_echo(self, s: float, e: float) -> bool:
        """Is the microphone over s..e seconds only the call's leak? (see the module doc; every doubt says no)"""
        a, b = max(int(s / BLOCK), 0), min(int(e / BLOCK), len(self.mic))
        if b - a < MIN_SOUND:
            return False
        mic = self.mic[a:b]
        bar = max(ME_SOME, FLOOR_TIMES * self.floor)
        sound = mic > bar
        if int(sound.sum()) < MIN_SOUND:
            return False
        pred = self.predicted(a, b, self.gain_at((s + e) / 2))
        called = pred > CALL_SOME * min(self.gain, 1.0)
        if float((sound & called).sum()) < MIN_COVER * float(sound.sum()):
            return False                                    # the person is talking where the call is quiet
        own = sound & (mic > OWN_RATIO * pred + bar)
        if float(own.sum()) > OWN_SHARE * float(sound.sum()):
            return False                                    # more than the leak: the person's own voice (double talk)
        p = pred - pred.mean()
        m = mic - mic.mean()
        den = float(np.sqrt((p * p).sum() * (m * m).sum()))
        return den > 0 and float((p * m).sum()) / den >= LINE_CORR


def find_leak(mic: np.ndarray, call: np.ndarray) -> Leak | None:
    """Compare the two loudness curves in 2 s windows; a Leak when the microphone follows the call at one steady
    delay in a good share of the windows where both have sound, otherwise None (headphones, or no evidence)."""
    n = min(len(mic), len(call))
    mic, call = mic[:n], call[:n]
    found: list[tuple[int, int, float, float]] = []                       # (window start, lag, corr, gain)
    active = 0
    for t in range(0, n - WINDOW - MAX_LAG, WINDOW):
        if call[t:t + WINDOW].mean() < THEM_LOUD:
            continue
        if mic[t:t + WINDOW + MAX_LAG].mean() < ME_SOME:
            continue
        active += 1
        lag, corr, gain = _best_lag(mic, call, t)
        if corr >= CORRELATED:
            found.append((t, lag, corr, gain))
    if active < MIN_ACTIVE or not found:
        return None
    lags = np.array([f[1] for f in found])
    values, counts = np.unique(lags, return_counts=True)
    mode = int(values[int(np.argmax(counts))])
    steady = [f for f in found if abs(f[1] - mode) <= LAG_SLACK]
    rate = len(found) / active
    if not ((rate >= MIN_RATE and len(steady) / len(found) >= MIN_STEADY) or rate >= STRONG_RATE):
        return None
    gains = [(t * BLOCK, g) for t, lag, _c, g in steady]
    return Leak(lag=mode, gain=float(np.median([g for _t, g in gains])), gains=gains,
                floor=float(min(np.percentile(mic, FLOOR_PERCENTILE), FLOOR_MAX)) if n else 0.0, active=active,
                following=len(found), mic=mic, call=call)


def drop_leaked(you: list[dict], you_wav: Path, others_wav: Path) -> tuple[list[dict], dict]:
    """The microphone's rows without those the audio shows to be the call's leak, and a small report. Rows keep their
    order; failed pieces ("[... could not be transcribed]") are never echo; any trouble returns the rows unchanged."""
    report = {"echo_found": False, "echo_dropped": 0}
    if not you:
        return you, report
    try:
        from mint.tools.meeting_speakers import fill_ends
        leak = find_leak(envelope(you_wav), envelope(others_wav))
        if leak is None:
            return you, report
        fill_ends(you)
        report.update(echo_found=True, echo_lag=round(leak.lag * BLOCK, 2), echo_gain=round(leak.gain, 3))
        kept = [r for r in you if str(r.get("text", "")).startswith("[") or not leak.is_echo(float(r["s"]), float(r["e"]))]
        report["echo_dropped"] = len(you) - len(kept)
        return kept, report
    except Exception:
        log.info("echo check on the audio", exc_info=True)
        return you, report
