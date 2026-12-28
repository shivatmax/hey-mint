# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Dictation, Wispr-Flow style: hold a key, talk, let go - what you said is typed where your
cursor is, cleaned up the way you meant to write it.

* Hold the dictation key (Right ⌥ by default, Settings ▸ Shortcuts) and talk; let go to paste.
  Or tap it twice to dictate hands-free, and tap it once to finish (written down and pasted). Esc or ✕ throws it away.
* The words come from Mint's own microphone stream (already open, echo-cancelled), so it
  starts instantly; while you dictate Mint itself does not listen or answer.
* Gemini writes it down as you meant it: punctuation and capitals, no "um"s, your
  corrections applied ("Friday - no, Thursday" -> "Thursday"), lists as lists, and the
  language you spoke (Hindi, English or both, in the script you'd write them in). It knows
  the app you're typing into (a chat gets a chat message, Mail gets an email) and the words in
  your dictionary (Settings, "dictation_words").
* The text is pasted at the cursor and your clipboard is put back. The last dictations are
  kept on this Mac ("paste my last dictation" if it landed nowhere).

The island shows it: a waveform while you talk, "Writing…", then "✓ Pasted".
"""

from __future__ import annotations

import io
import itertools
import json
import logging
import os
import threading
import time
import wave
from pathlib import Path

from mint.core import nudge

log = logging.getLogger("mint.voice.dictation")

RATE = 16000
HEAR = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash"]      # fast first: ~2 s
TIDY = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash"]
HISTORY = Path.home() / "Library" / "Application Support" / "Mint" / "dictations.jsonl"
MAX_SECONDS = 6 * 60

_lock = threading.RLock()
_state: dict = {"mode": "idle"}        # idle | recording | writing | done | failed
_levels: list[float] = []
RING_SECONDS = 0.5                     # what the mic heard just before the key went down
ENGINE_QUIET = 0.8                     # no frame from Mint's engine this long: it has stopped (every 0.1 s running)
ENGINE_SILENT = 5.0                    # nothing but zeros this long after real sound: it is not hearing (a pause
                                       # can be exact zeros with voice processing)


class _Plain(bytes):
    """A piece from the plain microphone: much quieter than Mint's processed stream, so levelled on its own."""


def _levelled(chunks: list[bytes]) -> bytes:
    """The pieces joined, the plain mic's brought up to a speaking level (Mint's own are left as they are)."""
    mixed = any(not isinstance(c, _Plain) for c in chunks)
    parts = []
    for plain, run in itertools.groupby(chunks, key=lambda c: isinstance(c, _Plain)):
        pcm = b"".join(run)
        if plain:
            # Next to Mint's stream the gain stays modest (raw is ~6x quieter): a stretch of bare room is not speech.
            pcm = level_up(pcm, MIXED_GAIN) if mixed else level_up(pcm)
        parts.append(pcm)
    return b"".join(parts)


class Capture:
    """The microphone from the instant a key goes down, for dictation and hold-to-talk.

    Seen 10 Oct: the first words were lost (recording began only once the hold was sure, 0.28 s in) and, with
    Mint paused, its audio engine was off and restarting it gave silence for a moment ("didn't hear anything").
    Now: begin() at key-down, with the last half second Mint's engine heard; Mint's own echo-cancelled stream
    when it is running and real; otherwise a plain microphone stream opened at once (~0.1 s)."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.on = False
        self.chunks: list[bytes] = []
        self.real_at = 0.0                 # last real (not all-zero) frame from Mint's engine
        self.frame_at = 0.0                # last frame of any kind from it
        self.stream = None
        self.began = 0.0
        self.lock = threading.RLock()
        self.on_level = None               # called with each plain-mic frame's loudness (0..1): the notch's bars
        self.device = ""                   # the plain microphone's name, for the log
        self.on_full = None                # called (own thread) when the capture stopped itself at MAX_SECONDS
        self.on_change = None              # called with True / False when the capture turns on / off (Mint Lite's marker)
        self._bytes = 0

    def _changed(self, on: bool) -> None:
        hook = self.on_change
        if hook is not None:
            try:
                hook(on)
            except Exception:
                log.debug("capture hook", exc_info=True)

    def begin(self) -> bool:
        """Start (again: nothing). False if it was already on."""
        with self.lock:
            if self.on:
                return False
            self.on, self.stream, self.real_at, self.frame_at = True, None, 0.0, 0.0
            self._waiting, self._plain_at = [], 0.0    # engine frames heard while the plain mic still had the hold
            self.used_plain, self.mic_error = False, ""
            self.gen = getattr(self, "gen", 0) + 1     # a plain-mic thread from an earlier hold stops feeding
            self.began, self.began_wall = time.monotonic(), time.time()
            # (an engine that stopped leaves its last half second behind, from before the mic was turned off)
            self.chunks = list(_ring) if self.began - _ring_at[0] < ENGINE_QUIET else []
            self._bytes = sum(map(len, self.chunks))
        self._changed(True)
        threading.Thread(target=self._plain_mic_if_needed, args=(self.gen,), daemon=True,
                         name=f"{self.name}-mic").start()
        return True

    def feed(self, pcm: bytes, plain: bool = False) -> None:
        with self.lock:
            if not self.on:
                return
            if not plain:
                self.frame_at = time.monotonic()
                if not any(pcm):
                    return                 # the engine is still starting (zeros)
                self.real_at = time.monotonic()
                if self.stream is not None:
                    self._waiting.append((self.real_at, pcm))    # added when the plain mic's thread hands over
                    return
            else:
                self._plain_at = time.monotonic()
                pcm = _Plain(pcm)
            if not self._add(pcm):
                return
            hook = self.on_full
        self._changed(False)
        log.info("%s: stopped at %.0f s (the most a capture keeps)", self.name, MAX_SECONDS)
        if hook is not None:
            threading.Thread(target=hook, daemon=True, name=f"{self.name}-full").start()

    def _add(self, pcm: bytes) -> bool:
        """(Under the lock.) Keep a piece. -> the capture is now full, and off."""
        # At most MAX_SECONDS: a key stuck down (or a lost key-up) filled memory without end and kept Mint deaf
        # (audit, Dec 2026). Full, the capture stops itself - what it holds stays for end() - so Mint's stream
        # goes back to Mint and a plain microphone opened for it closes.
        limit = int(MAX_SECONDS * RATE) * 2
        room = limit - self._bytes
        if room > 0:
            piece = pcm if len(pcm) <= room else type(pcm)(pcm[:room - room % 2])
            self.chunks.append(piece)
            self._bytes += len(piece)
        if self._bytes < limit:
            return False
        self.on = False
        return True

    def _take_over(self) -> None:
        """(Under the lock.) The plain mic is done: the frames Mint's engine sent meanwhile follow it, and the stretch
        both heard is cut from the plain mic's end."""
        waiting, self._waiting = getattr(self, "_waiting", []), []
        self.stream = None
        if not waiting:
            return
        at, first = waiting[0]
        twice = int(max(0.0, self._plain_at - (at - len(first) / 2 / RATE)) * RATE) * 2
        while twice > 0 and self.chunks and isinstance(self.chunks[-1], _Plain):
            last = self.chunks.pop()
            self._bytes -= len(last)
            if len(last) > twice:
                self.chunks.append(_Plain(last[:-twice]))
                self._bytes += len(last) - twice
            twice -= len(last)
        for _, pcm in waiting:
            self._add(pcm)

    def slept(self) -> bool:
        """The Mac slept since this began: the wall clock ran on, the running clock did not."""
        began = getattr(self, "began_wall", 0.0)
        return bool(began) and (time.time() - began) - (time.monotonic() - self.began) > 2.0

    def end(self) -> bytes:
        with self.lock:
            if getattr(self, "_waiting", None):
                self._take_over()          # let go during the handover
            was_on, self.on = self.on, False
            chunks, self.chunks, self._bytes = self.chunks, [], 0
        if was_on:
            self._changed(False)
        return _levelled(chunks)

    def peek(self, seconds: float) -> bytes:
        """A copy of the last `seconds` heard so far (the capture goes on) - for live previews only."""
        with self.lock:
            chunks = list(self.chunks)
        keep, size = [], int(seconds * RATE) * 2
        while chunks and size > 0:
            piece = chunks.pop()
            if len(piece) > size:
                piece = type(piece)(piece[-size:])
            keep.append(piece)
            size -= len(piece)
        return _levelled(keep[::-1])

    def describe(self, pcm: bytes) -> str:
        """For the log: where the sound came from and how loud it was (a silent capture is otherwise a mystery)."""
        from mint.voice import loud
        source = (f"plain mic {self.device}".rstrip() if getattr(self, "used_plain", False)
                  else ("Mint's engine" if self.real_at else "none"))
        return (f"source {source}, peak {loud.peak(pcm):.3f}, "
                f"rms {loud.level(pcm):.4f}{getattr(self, 'mic_error', '')}")

    def seconds(self) -> float:
        with self.lock:
            return sum(map(len, self.chunks)) / 2 / RATE

    def _plain_mic_if_needed(self, gen: int | None = None) -> None:
        # Mint's own stream feeds the ring every 0.1 s while it runs: wait to see its frames only then. With it off
        # (the mic setting off) that wait was 0.1 s of the first word lost for nothing (Dec 2026, dictation speed).
        if time.monotonic() - _ring_at[0] < 0.5:
            time.sleep(0.1)
        if gen is None:
            gen = getattr(self, "gen", 0)
        mine = lambda: self.on and getattr(self, "gen", 0) == gen    # noqa: E731 - this hold, still going
        def engine_heard(since: float = 0.0) -> bool:      # real sound after `since`, and still coming
            now = time.monotonic()
            return (self.real_at > since and now - getattr(self, "frame_at", 0.0) < ENGINE_QUIET
                    and now - self.real_at < ENGINE_SILENT)
        try:
            import pyaudio
        except Exception as error:
            self.mic_error = f", the plain mic failed: {error}"
            return
        reopened = 0
        while True:
            # Watched for the whole hold: with the mic off the engine rests a few seconds after a reply, and a
            # rebuild or a pulled microphone stops it too - the rest of what was said was lost ("nothing heard").
            while mine() and engine_heard():
                time.sleep(0.1)
            if not mine():
                return
            audio = stream = None
            try:
                audio = pyaudio.PyAudio()            # a fresh PortAudio each time: it lists the devices of now
                stream, read, self.device = _open_plain(audio, pyaudio)
            except Exception as error:
                log.info("%s microphone: %s", self.name, error)
                self.mic_error = f", the plain mic failed: {error}"
                if audio is not None:
                    audio.terminate()
                return
            with self.lock:
                if not mine() or engine_heard():
                    stream.close()
                    audio.terminate()
                    continue
                self.stream = stream
                opened = time.monotonic()
                self.used_plain = True
                self.chunks = [c for c in self.chunks if any(c)]
                self._bytes = sum(map(len, self.chunks))
            log.info("%s: plain microphone %s (Mint's audio engine is off or starting)", self.name, self.device)
            failed = None
            try:
                while mine() and not engine_heard(opened):
                    pcm = read()
                    if not mine():
                        break                      # let go (and maybe held again) during the read
                    self.feed(pcm, plain=True)
                    if self is _rec:
                        _level(pcm)
                    if self.on_level is not None:
                        self._tell_level(pcm)
            except Exception as error:
                failed = error                  # the device went away mid-hold (unplugged, AirPods out, switched)
            finally:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
                audio.terminate()
            with self.lock:
                if getattr(self, "gen", 0) == gen:
                    self._take_over()              # Mint's engine records again (or the plain mic failed)
            if failed is None and mine():
                continue
            if failed is None or not mine() or reopened >= 2:
                if failed is not None and mine():
                    self.mic_error = f", the microphone stopped: {failed}"
                return
            reopened += 1
            log.info("%s microphone stopped (%s): opening the default one again", self.name, failed)
            time.sleep(0.15)

    def _tell_level(self, pcm: bytes) -> None:
        from mint.voice import loud
        if pcm:
            try:
                # The raw mic is ~6x quieter than Mint's processed stream (level_up): the bars move as they do there.
                self.on_level(min(1.0, loud.level(pcm) * 6))
            except Exception:
                pass


def _plain_input(audio) -> dict:
    """PortAudio's info for the microphone to record with, by the rule Mint's own engine follows
    (audio_vp._devices): the mic chosen in Settings when it is connected; otherwise the system default - except a
    Bluetooth headset's, which turns everything it plays mono and muddy while open and drops the first second while
    it switches (Settings: bluetooth_mic to use it anyway, for a closed lid). Raises when there is no input at all."""
    default = audio.get_default_input_device_info()
    want = ""
    try:
        from mint.core import prefs
        from mint.voice import devices as audio_devices
        uid = str(prefs.get("input_device") or "")
        chosen = audio_devices.device_by_uid(uid) if uid else None
        if chosen is None:
            current = audio_devices.describe(audio_devices.default_device(output=False))
            if current and current.get("transport") == "Bluetooth" and not prefs.get("bluetooth_mic") \
                    and not audio_devices.lid_closed():          # lid shut: the Mac's own mic hears nothing
                chosen = audio_devices.builtin_mic()
        want = str(chosen["name"]) if chosen else ""
    except Exception:
        log.debug("choosing the microphone failed", exc_info=True)
    if want and want != default.get("name"):
        try:
            for index in range(audio.get_device_count()):
                info = audio.get_device_info_by_index(index)
                if info.get("name") == want and int(info.get("maxInputChannels") or 0) > 0:
                    return info
        except Exception:
            log.debug("listing the microphones failed", exc_info=True)
    return default


def _open_plain(audio, pyaudio):
    """The microphone (_plain_input) as it is: all its channels at its own rate, mixed to 16 kHz mono here. A
    MacBook's built-in mic is three raw capsules at 48 kHz; opened as 1 channel at 16 kHz it gave one capsule, so
    quiet that real speech counted as "nothing heard" (4 Dec: four tries in a row).
    -> (stream, read() -> 0.05 s of PCM, the device's name)."""
    from mint.voice import loud
    info = _plain_input(audio)
    name = str(info.get("name") or "")
    try:
        channels = max(1, min(int(info.get("maxInputChannels") or 1), 8))
        rate = int(info.get("defaultSampleRate") or 48000)
        stream = audio.open(format=pyaudio.paFloat32, channels=channels, rate=rate, input=True,
                            frames_per_buffer=rate // 20, input_device_index=int(info["index"]))
    except Exception:
        stream = audio.open(format=pyaudio.paInt16, channels=1, rate=RATE, input=True, frames_per_buffer=800,
                            input_device_index=int(info["index"]))
        return stream, lambda: stream.read(800, exception_on_overflow=False), name

    def read() -> bytes:
        return loud.mono(stream.read(rate // 20, exception_on_overflow=False), channels, rate, RATE)
    return stream, read, name


TARGET_LEVEL = 0.08                       # the loudness speech is brought to (rms of its loud tenths of a second)
MAX_GAIN = 30.0


MIXED_GAIN = 6.0


def level_up(pcm: bytes, most: float = 0.0) -> bytes:
    """A clip from the raw microphone at a normal speaking level: its speech (the loudest tenths of a second) is
    brought to TARGET_LEVEL, never more than MAX_GAIN, and never clipped. Silence stays silence (the relative
    check in _spoken still tells the room from words)."""
    from mint.voice import loud
    return loud.brought_up(pcm, TARGET_LEVEL, most or MAX_GAIN)


def tighten(pcm: bytes, longest: float = 0.6) -> bytes:
    """A held clip made ready to send at once: a pause between words longer than `longest` seconds is shortened to
    it. The server's voice detection reads the audio, not the clock: holding the keys through a 2.5 s pause, it
    ended the turn there - "Tell me the capital" was answered and "of Japan" lost (4 Dec, live). The quiet before
    the first word and after the last stays as it was: cut, the server heard no speech start and never answered."""
    import numpy as np
    samples = np.frombuffer(pcm, dtype=np.int16)
    frame = 320                                        # 20 ms
    count = samples.size // frame
    if count < 10:
        return pcm
    frames = samples[: count * frame].reshape(count, frame)
    as_float = frames.astype(np.float32) / 32768
    loud = np.sqrt(np.mean(as_float * as_float, axis=1))
    floor = float(np.percentile(loud, 10))
    speech = float(np.percentile(loud, 90))
    if speech <= max(0.01, floor * 3):
        return pcm                                     # no words over the room: left for the "nothing heard" check
    # Only real quiet counts as a pause: near the room's own level and far under the speech. Softer words in the
    # middle (an aside, a trailing-off) are never cut (audit, 4 Dec: a 3x-floor rule dropped 0.9 s of them).
    voiced = (loud > floor * 1.5 + 0.002) | (loud > speech * 0.25)
    first, last = int(np.argmax(voiced)), int(count - 1 - np.argmax(voiced[::-1]))
    gap = int(longest * 50)
    keep, quiet = np.ones(count, dtype=bool), 0
    for index in range(first, last + 1):
        quiet = 0 if voiced[index] else quiet + 1
        if quiet > gap:
            keep[index] = False
    if keep.all():
        return pcm
    return frames[keep].tobytes() + samples[count * frame:].tobytes()


_ring: list[bytes] = []
_ring_at = [0.0]                          # when Mint's own stream last sent a frame


def ring(pcm: bytes) -> None:
    """Every frame of Mint's own microphone stream (session): the last RING_SECONDS, for a capture's start."""
    _ring_at[0] = time.monotonic()
    _ring.append(pcm)
    while len(_ring) > 1 and sum(map(len, _ring)) > RATE * 2 * RING_SECONDS:
        _ring.pop(0)


_rec = Capture("dictation")
talk = Capture("hold-to-talk")            # session.hold_to_talk (full: it stops; the keys' release sends what it has)


LEVEL_HOOK = None                       # Mint Lite: called with each frame's level (keeps its dictating marker fresh)


def _level(pcm: bytes) -> None:
    from mint.voice import loud
    if LEVEL_HOOK is not None:
        try:
            LEVEL_HOOK()
        except Exception:
            pass
    now = loud.level(pcm)
    with _lock:
        _levels.append(now)
        del _levels[:-120]


# --- state for the island ----------------------------------------------------------------------

def snapshot() -> dict:
    """{"mode", "seconds", "levels", "hands_free", "text", "error"} for the island ({} when idle)."""
    with _lock:
        mode = _state.get("mode", "idle")
        if mode == "idle":
            return {}
        if mode in ("done", "failed") and time.time() - _state.get("ended", 0) > 1.8:
            _state.update(mode="idle")
            return {}
        return {"mode": mode, "seconds": time.time() - _state.get("started", time.time()),
                "levels": list(_levels[-24:]), "hands_free": _state.get("hands_free", False),
                "text": _state.get("text", ""), "error": _state.get("error", "")}


def capturing() -> bool:
    """The dictation key is down (or hands-free is on): Mint's stream is for the dictation, not for Mint."""
    return _rec.on


# --- recording --------------------------------------------------------------------------------

def feed(pcm: bytes) -> None:
    """16 kHz 16-bit mono from the session's microphone while the key is down."""
    if not _rec.on:
        return
    _rec.feed(pcm)
    if _rec.stream is None:
        _level(pcm)
    if _state.get("mode") == "recording" and time.time() - _state.get("started", time.time()) > MAX_SECONDS:
        threading.Thread(target=finish, daemon=True).start()


_baseline: list = [None, 0.0]          # [picker windows on screen at the last key-down, when]


def _picker_baseline() -> None:
    try:
        from mint.voice import fn_key
        _baseline[0], _baseline[1] = fn_key.snapshot_pickers(), time.time()
    except Exception:
        _baseline[0] = None


def prime() -> None:
    """The dictation key went down: record from now, quietly - it may still turn out to be a tap or a shortcut."""
    with _lock:
        if _state.get("mode") == "recording":
            return
    _picker_baseline()
    if _rec.begin():
        with _lock:
            _levels.clear()
        try:
            from mint.voice import local_speech
            if engine() == "local" and local_speech._engine.model_id != local_speech.selected():
                local_speech.warm()            # loaded while the user talks (~0.5 s the first time)
        except Exception:
            log.debug("warming the speech model", exc_info=True)


def unprime() -> None:
    """It was a tap or a shortcut, not a hold: throw the quiet recording away."""
    with _lock:
        if _state.get("mode") == "recording":
            return
    _rec.end()


def start(hands_free: bool = False) -> None:
    from mint.core import parts
    if not parts.on("speech"):                         # (switched off while the key was going down)
        unprime()
        return
    with _lock:
        if _state.get("mode") == "recording":          # (the one before may still be being written: that goes on)
            return
        if not _rec.on:
            _levels.clear()
        _state.clear()
        _jobs[0] += 1
        _state.update(job=_jobs[0], mode="recording", started=time.time(), hands_free=hands_free, app=_front_app(),
                      app_pid=_front_pid(), picker_before=_baseline[0] if time.time() - _baseline[1] < 3.0 else "fresh")
        nudge.poke()
    if _state.get("picker_before") == "fresh":        # (no key-down just before: look now)
        _picker_baseline()
        _state["picker_before"] = _baseline[0]
    _rec.begin()                       # (already on since the key went down: keeps what it has)
    print(f"  {time.strftime('%H:%M:%S')} [dictation: listening{' (hands-free)' if hands_free else ''}]", flush=True)
    _live_start()


def cancel() -> None:
    with _lock:
        recording = _state.get("mode") == "recording"
        if recording:
            _state.update(mode="idle")
            nudge.poke()
    _rec.end()
    if recording:
        _live_stop()
        _live_view("cancel")
        print(f"  {time.strftime('%H:%M:%S')} [dictation: cancelled]", flush=True)


_handing = [0]                         # finish() on its way from "that was all" to having the words


def finish() -> None:
    """Stop recording, write it down, paste it. Runs the slow part on its own thread."""
    with _lock:
        if _state.get("mode") != "recording":
            return
        _state.update(mode="writing", stopped=time.time())
        _handing[0] += 1
        nudge.poke()
    try:
        _live_stop()                   # previews end the instant the key is let go
        _live_view("working")
        slept = getattr(_rec, "slept", bool)()  # held while the Mac slept: nobody waits for a paste any more
        pcm = _rec.end()
    finally:
        with _lock:
            _handing[0] -= 1
    _state["slept"] = slept
    job = dict(_state)                          # its own app, times and pill: a newer dictation may start meanwhile
    before = _writer[0]

    def run():
        _tls.job, _tls.view_gen = job, job.get("view_gen")
        try:
            if before is not None:
                before.join()                   # typed in the order they were said
            _write(pcm)
        finally:
            _tls.job = _tls.view_gen = None
    _writer[0] = threading.Thread(target=run, daemon=True, name="dictation")
    _writer[0].start()


def _job() -> dict:
    """The dictation this thread writes down."""
    return getattr(_tls, "job", None) or _state


_jobs = [0]
_writer: list = [None]                          # the thread writing the newest dictation down


_rec.on_full = finish          # full at MAX_SECONDS: written down and pasted as if the key had been let go


def cancel_held() -> None:
    """⌃ joined a held dictation key (fn+⌃ = talk to Mint): the held dictation is dropped - but a hands-free one,
    already running before the key went down, is kept (holding fn and reaching for ⌃ must not lose it)."""
    with _lock:
        if _state.get("mode") == "recording" and _state.get("hands_free"):
            return
    cancel()


def tap() -> bool:
    """One tap of the dictation key: while a hands-free dictation listens, it ends it (written down and pasted).
    -> whether the tap was used (otherwise it may be the first of a double tap)."""
    with _lock:
        hands_free = _state.get("mode") == "recording" and bool(_state.get("hands_free"))
    if hands_free:
        finish()
    return hands_free


def switched_off() -> None:
    """Mint Dictation was switched off: what is being said is still typed, and a key that just went down records nothing."""
    finish()
    until = time.monotonic() + 1.0
    while _handing[0] and time.monotonic() < until:        # (the key was let go at this very moment: those words first)
        time.sleep(0.005)
    unprime()


def toggle() -> None:
    """Hands-free: the first call starts, the next one finishes."""
    if _state.get("mode") == "recording":
        finish()
    else:
        start(hands_free=True)


def register(keys: dict, hot=None, guard=None):
    """Hold the dictation key (settings "dictate") to dictate, tap it twice for hands-free; "dictate_toggle" is a plain
    shortcut for the same. -> the hotkeys.ModifierHold (already started) or None. `hot` is the hotkeys.HotKeys that
    holds the other shortcuts; `guard()` -> False makes the key do nothing for now (the full Mint's fallback while Mint
    Lite owns the key). One place for Mint Lite and the full Mint, so the key behaves the same in both."""
    from mint.core import hotkeys

    def gated(fn):
        if guard is None or fn is None:
            return fn
        return lambda *a: fn(*a) if guard() else None

    hold = None
    key = str(keys.get("dictate") or "")
    if key in hotkeys.MODIFIER_KEYS:
        hold = hotkeys.ModifierHold(key, gated(start), finish, gated(toggle), on_cancel=cancel_held,
                                    on_down=gated(prime), on_drop=unprime,
                                    on_tap=(lambda: bool(guard is None or guard()) and tap()))
        talk_key = str(keys.get("talk_hold") or "")
        if hotkeys.is_chord(talk_key) and hotkeys.MODIFIER_KEYS[key][1] & hotkeys.chord_mask(talk_key):
            # fn is also the start of hold-to-talk (fn+⌃): a hand reaching for ⌃ a moment after fn showed the
            # dictation bar, then took it away - Mint looked like it switched on and off (4 Dec). The bar waits a
            # moment longer for ⌃ (ModifierHold.wait); the recording runs from the key-down, a short hold still
            # dictates.
            hold.wait = hotkeys.ModifierHold.SHARED_WAIT
        if key == "fn":
            # fn is never typed with: a shorter hold makes dictation show at once (0.55 s -> 0.3 s, Dec 2026).
            hold.HOLD = hotkeys.ModifierHold.FN_HOLD
        hold.start()
        print(f"  [shortcut: hold {hotkeys.display(key)} to dictate; tap it twice for hands-free, once to finish]",
              flush=True)
    elif key and hot is not None and hot.register(key, gated(start), on_release=finish):
        print(f"  [shortcut: hold {hotkeys.display(key)} to dictate]", flush=True)
    if keys.get("dictate_toggle") and hot is not None:
        hot.register(keys["dictate_toggle"], gated(toggle))
    return hold


def _tell(title: str, text: str) -> None:
    from mint.tools import everyday
    threading.Thread(target=everyday.notify, args=(title, text), daemon=True, name="dictation-note").start()


def _elsewhere() -> bool:
    """Must ⌘V wait? The user is already dictating again in another app, or the Mac slept in between: the words would
    land where they were not said."""
    job = _job()
    if job.get("slept"):
        return True
    if job.get("job") == _state.get("job") or not job.get("app_pid"):
        return False
    front = _front_pid()
    return bool(front) and front != job["app_pid"]


def _end(mode: str, **extra) -> None:
    if mode == "failed":
        # One short reason line for EVERY failed dictation (some paths logged nothing: "Didn't catch that" left no
        # trace). Never the words themselves - only the reason and, where known, how the clip looked.
        why = extra.pop("why", "")
        print(f"  {time.strftime('%H:%M:%S')} [dictation: failed - {extra.get('error') or 'unknown'}"
              f"{' (' + why + ')' if why else ''}]", flush=True)
    note = extra.pop("note", "")              # (carried to the pill, not kept in the state)
    with _lock:
        newer = _job().get("job") != _state.get("job")
        if not newer:
            _state.update(mode=mode, ended=time.time(), **extra)
            nudge.poke()
    if newer:                                   # a newer dictation is on: its state and pill are not touched
        if mode == "failed":
            _tell("The dictation before this one wasn't written", str(extra.get("error") or ""))
        elif mode == "done" and not extra.get("pasted", True):
            if note == "copied":
                _tell("The dictation before this one is on the clipboard", "Press ⌘V where you want it.")
            else:
                _tell("The dictation before this one wasn't pasted",
                      "It is in Settings ▸ Mint apps ▸ Dictation ▸ Recent dictations." if _keep() else "Please say it again.")
        return
    if mode == "done":
        _live_view("done", extra.get("text", ""), bool(extra.get("pasted", True)), *((note,) if note else ()))
    elif mode == "failed":
        _live_view("failed", str(extra.get("error") or ""))      # the pill says why
    else:
        _live_view("cancel")


# --- live words while the key is held (display only) ---------------------------------------------------

PREVIEW_EVERY = 0.6                     # seconds between previews (local model: ~0.15 s each on this Mac)
PREVIEW_EVERY_GEMINI = 1.5              # ... through Gemini (one at a time: well under the per-minute request quota)
PREVIEW_CAP_GEMINI_DEFAULT = 20         # ... and at most this many Gemini previews in one dictation
PREVIEW_CAP_GEMINI = PREVIEW_CAP_GEMINI_DEFAULT
PREVIEW_ALT_MODELS = ("gemini-2.5-flash-lite",)      # tried for previews if outside the final run's chain
PREVIEW_SLOW_GEMINI = 2.0               # ... one call every 2 s when previews have to share the final run's model
PREVIEW_MAX = 3.0                       # ... doubling up to this while the previews say the same thing
PREVIEW_WINDOW = 8.0                    # seconds of the most recent speech a preview reads (bounds its cost)
PREVIEW_WINDOW_GEMINI = 6.0             # ... sent to Gemini: the newest seconds only (small upload, fast answer)
_live_gen = [0]
NO_SDK = False                          # Mint Lite sets it: Gemini over plain HTTPS (gemini_rest), google.genai never loads
PILL_ALWAYS = False                     # Mint Lite sets it: show the pill even without live words (no island there)


def _live_mode() -> str:
    """Where live words come from: "local" (the model on this Mac: nothing leaves it), "gemini" (the engine is Gemini,
    so the voice goes there anyway: one lite-model call per preview) or "" (pref off / nothing to preview with)."""
    try:
        if prefs_get("dictation_live_text") is False:
            return ""
        if engine() == "local":
            return "local" if local_speech_ready() else ""
        return "gemini"
    except Exception:
        return ""


def _live_enabled() -> bool:
    return bool(_live_mode())


_tls = threading.local()               # .view_gen: the pill's generation of the dictation this thread works for


def _live_view(call: str, *args) -> None:
    """Calls into the view (dictation_live), which hops to the main thread itself; never raises. Every call but show
    belongs to THIS dictation's pill (its generation), so a late call can't land on a newer dictation."""
    try:
        from mint.voice import dictation_live
        gen = getattr(_tls, "view_gen", None)
        if gen is None:
            gen = _state.get("view_gen")
        if call == "show" or gen is None:
            getattr(dictation_live, call)(*args)
        else:
            with dictation_live.bound(gen):
                getattr(dictation_live, call)(*args)
    except Exception:
        log.debug("live dictation view", exc_info=True)


def _show_args() -> tuple:
    """("show",) - or ("show", True) for a hands-free dictation (the pill says how to finish it)."""
    return ("show", True) if _state.get("hands_free") else ("show",)


def _live_show() -> int | None:
    _live_view(*_show_args())
    try:
        from mint.voice import dictation_live
        _state["view_gen"] = dictation_live.generation()
        return _state["view_gen"]
    except Exception:
        return None


def _live_start() -> None:
    _live_gen[0] += 1
    if not _live_enabled():
        if PILL_ALWAYS:
            _live_show()                       # Mint Lite has no island: the pill ("Listening…", then "Typed ✓") is the feedback
        else:
            _live_view("skip")
        return
    gen = _live_gen[0]
    mode = _live_mode()
    view_gen = _live_show()
    threading.Thread(target=_live_loop, args=(gen, mode, view_gen), daemon=True, name="dictation-preview").start()


def _live_stop() -> None:
    _live_gen[0] += 1


def _preview_text(pcm: bytes) -> str | None:
    """Words in `pcm` for display: the local model + Handy's tidy-up only (no AI tidy, no Gemini)."""
    from mint.core import prefs
    from mint.voice import local_speech, speech_text
    words = speech_text.words_from(prefs.get("dictation_words"))
    language = str(prefs.get("speech_language") or "auto")
    audio = pcm if len(pcm) >= PAD_TO * 2 else pcm + bytes(PAD_TO * 2 - len(pcm))
    raw = local_speech.transcribe_preview(audio, language=language, vocabulary=words)
    if raw is None:
        return None
    return speech_text.clean(raw, words, "" if language == "auto" else language,
                             fillers=prefs.get("speech_fillers") is not False)


def _preview_model() -> str:
    """A model the final transcription never uses (HEAR and TIDY are its chain), so previews can't eat its per-minute
    quota. If every candidate is in the chain: HEAR[1] (not its first choice), and _gemini_every() slows down."""
    chain = set(HEAR) | set(TIDY)
    for model in PREVIEW_ALT_MODELS:
        if model not in chain:
            return model
    others = [m for m in HEAR if m != HEAR[0]]
    return others[0] if others else HEAR[0]


def _gemini_every() -> float:
    return PREVIEW_EVERY_GEMINI if _preview_model() not in (set(HEAR) | set(TIDY)) else max(PREVIEW_EVERY_GEMINI,
                                                                                         PREVIEW_SLOW_GEMINI)


def _preview_gemini(pcm: bytes) -> str | None:
    """Words in the newest seconds of `pcm`, display only: ONE call to the lightest Gemini model (no tidy-up, no
    fallbacks, so one round trip), over plain HTTPS."""
    from mint.core import gemini_rest
    pcm = pcm[-int(PREVIEW_WINDOW_GEMINI * RATE) * 2:]
    ask = ("Transcribe this speech word for word, in the language and script spoken. If nothing is said, return an "
           "empty string. Return only the transcript.")
    text = gemini_rest.peek([("audio/wav", _wav(pcm)), ask], _preview_model()).strip()
    text = text.strip().strip('"').strip()
    return None if text.lower() in ("(empty)", "empty") else text


def _new_speech(pcm: bytes, seconds: float) -> bool:
    """Is there speech in the last `seconds` of `pcm` (what came since the previous preview)? Loudness against the
    room heard in the whole window, so a quiet hold - or silence after the words - is not worth a model run."""
    from mint.voice import loud
    levels = loud.levels(pcm, 1600)
    if not levels:
        return False
    need = max(0.015, min(loud.percentile(levels, 10) * 3, 0.04))
    return sum(one > need for one in levels[-max(1, int(seconds * 10)):]) >= 2


def _live_loop(gen: int, mode: str = "local", view_gen=None) -> None:
    """Level every 0.1 s (cheap); one preview at a time, only when new speech came in, every PREVIEW_EVERY s (slower
    while it keeps saying the same), until released/cancelled."""
    every = _gemini_every() if mode == "gemini" else PREVIEW_EVERY
    previews_off = False                # the Gemini calls stopped (cap / 429 / errors); the level updates go on
    _tls.view_gen = view_gen
    heard, last, gap, before, errors, sent = 0.0, time.monotonic(), every, None, 0, 0
    while _live_gen[0] == gen and _rec.on:
        time.sleep(0.1)
        if _live_gen[0] != gen or not _rec.on:
            break
        with _lock:
            level = _levels[-1] if _levels else 0.0
        _live_view("update", None, min(1.0, level * 6))
        if time.monotonic() - last < gap:
            continue
        last = time.monotonic()
        if previews_off:
            continue
        pcm = _rec.peek(PREVIEW_WINDOW)
        size = _rec.seconds()
        if len(pcm) < RATE * 0.4 * 2 or size - heard < 0.3 or not _new_speech(pcm, size - heard):
            continue                    # nothing new was said: no model run
        heard = size
        if mode == "gemini":
            if sent >= PREVIEW_CAP_GEMINI:
                previews_off = True                     # (enough for one dictation)
                continue
            sent += 1
        try:
            text = _preview_gemini(pcm) if mode == "gemini" else _preview_text(pcm)
        except Exception as error:
            log.debug("dictation preview", exc_info=True)       # (dropped silently: the final run reports real errors)
            errors += 1
            if mode == "gemini" and (errors >= 2 or getattr(error, "kind", "") == "busy"):
                previews_off = True                     # two in a row / a 429: no more Gemini previews in this dictation
                continue
            gap = min(PREVIEW_MAX, gap * 2)
            continue
        errors = 0
        if text is None or _live_gen[0] != gen or not _rec.on:
            continue                    # busy / not loaded, or let go meanwhile: dropped
        gap = min(PREVIEW_MAX, gap * 2) if text == before else every
        before = text
        _live_view("update", text, min(1.0, level * 6))


# --- writing it down --------------------------------------------------------------------------

def _front_app() -> str:
    try:
        import AppKit
        app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        return str(app.localizedName() or "") if app else ""
    except Exception:
        return ""


def _front_pid() -> int:
    """The process id of that app: the paste goes back to it if something (the emoji picker) took the front."""
    try:
        import AppKit
        app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        return int(app.processIdentifier()) if app else 0
    except Exception:
        return 0


def _wav(pcm: bytes) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(pcm)
    return buffer.getvalue()


def _spoken(pcm: bytes) -> bool:
    """Was anything said? (A near-silent tap must not become made-up text.)"""
    from mint.voice import loud
    if len(pcm) // 2 < RATE * 0.35:
        return False
    levels = loud.levels(pcm, 1600)
    need = max(0.015, loud.percentile(levels, 10) * 3)     # over the room, between words
    return sum(one > need for one in levels) >= 3


_TIDY = """Rewrite this dictated text the way the speaker meant to write it, as {style}.
Rules: fix punctuation and capitals; remove filler words (um, uh, erm, like, you know, so at the start) and false \
starts; when the speaker corrects themselves ("Friday, no wait, Thursday", "scratch that", "I mean"), keep ONLY the \
correction; spoken list items become a list; "new line" / "new paragraph" become line breaks; keep the language(s) \
and script as given (Hinglish in Latin letters, Hindi in Devanagari). Never answer it, never add or drop meaning.{extra}
Examples:
"um so lets meet friday no wait make that thursday at three" -> "Let's meet Thursday at three."
"uh can you send the deck, I mean the final deck, by tonight" -> "Can you send the final deck by tonight?"
Return ONLY the rewritten text.

Dictated: {text}"""


def _style(app: str) -> str:
    name = app.lower()
    if any(k in name for k in ("slack", "whatsapp", "messages", "telegram", "discord", "teams")):
        return "a chat message (natural, short)"
    if name in ("mail", "outlook", "spark", "superhuman"):
        return "an email (proper sentences and paragraphs)"
    if any(k in name for k in ("code", "cursor", "terminal", "iterm", "xcode", "claude", "chatgpt")):
        return "a prompt or code comment (keep technical words exactly)"
    return "clean written text"


def gemini_reason(error) -> str:
    """What to tell the user when a Gemini dictation failed (gemini_rest's typed errors, or the SDK's text)."""
    kind = getattr(error, "kind", "")
    text = str(error)
    if kind in ("", "other"):
        kind = ""
        from mint.core import gemini_keys
        if isinstance(error, gemini_keys.Off):
            return "Mint runs on this Mac: pick a speech model in Settings, Dictation"
        if isinstance(error, KeyError) and "GEMINI_API_KEY" in text:
            kind = "no_key"
        else:
            try:
                from mint.core import gemini_keys
                found = gemini_keys.classify(error)
            except Exception:
                found = ""
            kind = {"quota": "busy", "key": "refused"}.get(found, "")
    return {"no_key": "Add your Gemini key in Settings", "blocked": "Gemini wouldn't transcribe that", "busy": "Gemini is busy - try again in a minute",
            "refused": "Your Gemini key was refused"}.get(kind, "Couldn't reach Gemini")


def _generate_text(prompt: str, models: list[str]) -> tuple[str, str]:
    """Text in, text out, through Gemini: the SDK in the full Mint, plain HTTPS in Mint Lite (NO_SDK)."""
    if NO_SDK:
        from mint.core import gemini_rest
        return gemini_rest.generate([prompt], models)
    from mint.core import llm
    return llm.generate(prompt, models, kind="dictation tidy")


def transcribe(pcm: bytes, app: str = "") -> str:
    """Two quick steps: hear it word for word (audio -> text), then tidy it as written text. The
    fast models skip the tidy rules when asked to do both from audio at once."""
    from mint.core import prefs
    words = [w.strip() for w in str(prefs.get("dictation_words") or "").split(",") if w.strip()]
    hint = f" Words they use, spelled exactly: {', '.join(words[:60])}." if words else ""
    ask = ("Transcribe this speech word for word, in the language and script spoken (Hindi in "
           "Devanagari, English in Latin, Hinglish in Latin)." + hint + " If nothing is said, "
           "return an empty string. Return only the transcript.")
    if NO_SDK:
        from mint.core import gemini_rest
        heard, _ = gemini_rest.generate([("audio/wav", _wav(pcm)), ask], HEAR)
    else:
        from google.genai import types

        from mint.core import llm
        heard, _ = llm.generate([types.Part.from_bytes(data=_wav(pcm), mime_type="audio/wav"), ask], HEAR)
    heard = heard.strip().strip('"').strip()
    if not heard or heard.lower() in ("(empty)", "empty", '""'):
        return ""
    name = prefs.get("user_name") or ""
    extra = (f" The speaker is {name}." if name else "") + hint + (f" They are typing into {app}." if app else "")
    try:
        text, _ = _generate_text(_TIDY.format(style=_style(app), extra=extra, text=heard), TIDY)
        text = text.strip().strip('"').strip()
        return text or heard
    except Exception as error:
        log.info("dictation tidy: %s", error)
        return heard


PASTED, COPIED, FAILED = "pasted", "copied", "failed"      # what _paste did


def _outcome(result) -> str:
    """_paste's result as one of the three (a plain True / False from older callers and fakes still works)."""
    return result if result in (PASTED, COPIED, FAILED) else (PASTED if result else FAILED)


def _paste(text: str, app_pid=None, before="state") -> str:
    """-> PASTED; COPIED (the picker would not close / the app did not come back / _elsewhere: the text is on the clipboard, ⌘V was
    NOT pressed); FAILED (no Accessibility). `app_pid`: where to paste (default: the app the dictation began in);
    `before`: the picker snapshot from the start (default: the dictation's; None for a re-paste - no fn tap of ours)."""
    import AppKit

    from mint.tools import everyday as skills
    from mint.tools import fastinput
    if not fastinput.has_accessibility():
        return FAILED
    try:
        # A tap of fn can open the Emoji & Symbols picker, and the paste would land in its search field.
        from mint.voice import fn_key
        pid = _job().get("app_pid") if app_pid is None else app_pid
        snapshot = _job().get("picker_before") if before == "state" else before
        closed = fn_key.dismiss_picker(pid or None, before=snapshot)
        stuck = closed == fn_key.STUCK
        if closed is not None:
            fn_key.picker_seen()                       # our fn tap opened it: offer the one-click fix (asked at most daily)
    except Exception:
        log.debug("emoji picker guard", exc_info=True)
        stuck = True                                    # (unsure what is in front: never paste blind)
    if stuck or (app_pid is None and _elsewhere()):
        # The picker won't close or the app didn't come back: ⌘V would land in the wrong place. Keep the text on the
        # clipboard (nothing is restored) and say so.
        try:
            board = _general_board()
            board.clearContents()
            board.setString_forType_(text, AppKit.NSPasteboardTypeString)
        except Exception:
            log.debug("copying the text", exc_info=True)
            return FAILED
        return COPIED
    with skills._Clipboard() as clip:
        clip.board.clearContents()
        clip.board.setString_forType_(text, AppKit.NSPasteboardTypeString)
        fastinput.press_key("v", ["command"])
        time.sleep(0.12)
    return PASTED


def _general_board():
    import AppKit
    return AppKit.NSPasteboard.generalPasteboard()


def local_speech_ready() -> bool:
    from mint.voice import local_speech
    return local_speech.ready()


def prefs_get(key: str):
    from mint.core import prefs
    return prefs.get(key)


def engine() -> str:
    """Who writes dictation down: "local" (a speech model on this Mac, local_speech.py - Handy's engine) or
    "gemini". Setting dictation_engine: "auto" (default) = local once a model is downloaded, "local", "gemini"."""
    from mint.core import prefs
    from mint.voice import local_speech
    choice = str(prefs.get("dictation_engine") or "auto")
    if choice == "gemini":
        return "gemini"
    if choice == "local":
        return "local"                  # chosen: never Gemini, even with no model yet (it says so instead)
    from mint.core import gemini_keys
    if gemini_keys.off():
        return "local"                  # Mint runs without Gemini: so does dictation
    # Automatic: on this Mac when a model is there that speaks the language set (an English-only model
    # wrote Hindi as nonsense - audit, Dec 2026).
    return "local" if local_speech.ready() and local_speech.speaks(prefs.get("speech_language")) else "gemini"


PAD_TO = 20000                          # samples: Handy pads clips under ~1 s with silence - short words land better


def transcribe_local(pcm: bytes, app: str = "", model_id: str | None = None) -> tuple[str, dict]:
    """On this Mac: the speech model, then Handy's tidy-up (your words, fillers, stutters) and, if asked for in
    Settings, the same AI clean-up as Gemini dictation. -> (text, {"engine", "model", "raw", "ms", "language"})."""
    from mint.core import prefs
    from mint.voice import local_speech, speech_text
    words = speech_text.words_from(prefs.get("dictation_words"))
    audio = pcm if len(pcm) >= PAD_TO * 2 else pcm + bytes(PAD_TO * 2 - len(pcm))
    language = str(prefs.get("speech_language") or "auto")
    result = local_speech.transcribe(audio, language=language, vocabulary=words, model_id=model_id)
    raw = result["text"]
    model = local_speech.entry(result["model"]) or {}
    spoken = result.get("language") or (language if language != "auto" else "") or \
        (model.get("languages", [""])[0] if len(model.get("languages", [])) == 1 else "")
    text = speech_text.clean(raw, words, spoken, fillers=prefs.get("speech_fillers") is not False)
    info = {"engine": "local", "model": result["model"], "raw": raw, "ms": int(result["seconds"] * 1000),
            "language": spoken}
    if text and prefs.get("dictation_ai_tidy"):
        try:
            name = prefs.get("user_name") or ""
            hint = f" Words they use, spelled exactly: {', '.join(words[:60])}." if words else ""
            extra = (f" The speaker is {name}." if name else "") + hint + (f" They are typing into {app}." if app else "")
            tidy, _ = _generate_text(_TIDY.format(style=_style(app), extra=extra, text=text), TIDY)
            text = tidy.strip().strip('"').strip() or text
            info["tidied"] = True
        except Exception as error:
            log.info("dictation tidy (local): %s", error)
    return text, info


def _write(pcm: bytes) -> None:
    seconds = len(pcm) / 2 / RATE
    if pcm and not any(pcm):
        # Pure digital zeros, not a quiet room: the microphone itself sent nothing. Seen 10 Oct 19:20: dictation
        # began 1 s after Mint's audio engine restarted (resumed, voice on), and echo-cancelled input is silent
        # for a moment then - it read as "didn't hear anything", and nothing was ever sent to Gemini.
        _end("failed", error="The mic was still starting - try again", why="only digital silence")
        print(f"  {time.strftime('%H:%M:%S')} [dictation: the microphone sent only silence for {seconds:.1f}s "
              "(audio engine starting?) - nothing sent to Gemini]", flush=True)
        return
    if not pcm and _job().get("stopped", 0) - _job().get("started", 0) >= 2.0:    # held, and not one frame came
        _end("failed", error="The microphone didn't start - try again", why="no audio at all")
        return
    if not _spoken(pcm):
        _end("failed", error="Didn't hear anything", why=f"{'too short' if seconds < 0.35 else 'too quiet'}, {seconds:.1f}s")
        print(f"  {time.strftime('%H:%M:%S')} [dictation: nothing heard in {seconds:.1f}s (too quiet) - nothing "
              "sent to Gemini]", flush=True)
        return
    started = time.monotonic()
    info: dict = {"engine": "gemini"}
    text = None
    if engine() == "local":
        try:
            if not local_speech_ready():
                raise FileNotFoundError("no speech model is downloaded (Settings ▸ Mint apps ▸ Dictation)")
            text, info = transcribe_local(pcm, _job().get("app", ""))
        except Exception as error:
            log.exception("local dictation")
            if str(prefs_get("dictation_engine") or "auto") == "local":
                # Chosen "On this Mac": the voice never goes to Gemini, even when the model fails.
                print(f"  [dictation: the model on this Mac failed ({str(error)[:100]})]", flush=True)
                _end("failed", error="The model on this Mac failed", why=type(error).__name__)
                _remember("", seconds, pcm, {"engine": "local", "error": str(error)[:120]})
                return
            print(f"  [dictation: the model on this Mac failed ({str(error)[:100]}) - asking Gemini]", flush=True)
            text, info = None, {"engine": "gemini", "fallback": str(error)[:120]}
    if text is None:
        try:
            text = transcribe(pcm, _job().get("app", ""))
        except Exception as error:
            log.exception("dictation")
            _end("failed", error=gemini_reason(error), why=type(error).__name__)
            print(f"  [dictation failed: {str(error)[:120]}]", flush=True)
            _remember("", seconds, pcm, dict(info, error=str(error)[:120]))
            return
    if not text:
        _end("failed", error="Didn't catch that",
             why=f"no words came back from {info.get('model') or info.get('engine', '?')} for {seconds:.1f}s of audio")
        _remember("", seconds, pcm, info)
        return
    result = _outcome(_paste(text))
    pasted = result == PASTED
    _remember(text, seconds, pcm, info)
    _end("done", text=text, pasted=pasted, **({"note": "copied"} if result == COPIED else {}))
    how = (f"{info.get('model')} {info.get('ms')} ms" if info.get("engine") == "local" else "Gemini")
    print(f"  {time.strftime('%H:%M:%S')} [dictation: {seconds:.1f}s -> {len(text)} chars in "
          f"{time.monotonic() - started:.1f}s ({how}){'' if pasted else ', copied only: paste with Cmd-V' if result == COPIED else ', NOT pasted (no Accessibility)'}]",
          flush=True)


RECORDINGS = HISTORY.parent / "dictations"


def _keep() -> int:
    from mint.core import prefs
    try:
        return max(0, min(1000, int(prefs.get("dictation_history_keep") if prefs.get("dictation_history_keep")
                                    is not None else 50)))
    except (TypeError, ValueError):
        return 50


def _rows() -> list[dict]:
    """Every readable entry; a damaged line is skipped, not the whole history (audit, Dec 2026: one cut-off line
    made the next save keep only the new entry and delete every recording)."""
    try:
        lines = HISTORY.read_text().split("\n")     # not splitlines(): U+2028 and friends inside a text are text
    except OSError:
        return []
    rows = []
    for line in lines:
        try:
            row = json.loads(line) if line.strip() else None
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _private_write(path: Path, data: bytes) -> None:
    """Written with owner-only permissions from the first byte (no moment readable by others)."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)                          # (an older file keeps its mode through O_TRUNC)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)


AUDIO_DAYS = 30        # recordings older than this are deleted - starred entries' too (their text stays)


def _when(row: dict) -> float:
    """A row's time as a number (0 when missing or not a number: old or hand-edited rows)."""
    try:
        return float(row.get("at") or 0)
    except (TypeError, ValueError):
        return 0.0


def _save_rows(rows: list[dict], known: set | None = None) -> None:
    """Keep the newest `dictation_history_keep` (starred ones too, beyond it), and only their recordings - each for
    AUDIO_DAYS at most (audit, Dec 2026: recordings were kept by default, starred ones forever)."""
    keep = _keep()
    expired = time.time() - AUDIO_DAYS * 86400
    for row in rows:
        if row.get("audio") and 0 < _when(row) < expired:         # no date known: keep it (never expire by accident)
            row.pop("audio")
    starred = [r for r in rows if r.get("starred")]
    plain = [r for r in rows if not r.get("starred")]
    kept_plain = plain[-keep:] if keep else []
    rows = sorted(starred + kept_plain, key=_when)
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    tmp = HISTORY.with_suffix(".tmp")
    _private_write(tmp, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode())
    os.replace(tmp, HISTORY)
    wanted = {r.get("audio") for r in rows if r.get("audio")}
    # Only recordings of entries that were read and let go are deleted: one belonging to a line that couldn't be
    # read stays on disk (audit, Dec 2026). forget(None) clears the folder itself.
    for name in (known or set()) - wanted:
        try:
            (RECORDINGS / name).unlink()
        except OSError:
            pass


def _remember(text: str, seconds: float, pcm: bytes = b"", info: dict | None = None) -> None:
    """History (Settings ▸ Mint apps ▸ Dictation): the text, how it was heard and - unless switched off - the recording, so it
    can be transcribed again with another model. Kept: the newest `dictation_history_keep` (50)."""
    from mint.core import parts, prefs
    if not parts.has("speech"):                      # removed while this one was written: it may have been told to delete them all
        return
    with _lock:
        try:
            row = {"at": time.time(), "seconds": round(seconds, 1), "text": text}
            row.update({k: v for k, v in (info or {}).items() if k in ("engine", "model", "raw", "ms", "language",
                                                                        "error", "tidied", "fallback")})
            if pcm and prefs.get("dictation_keep_audio") is not False and _keep():
                RECORDINGS.mkdir(parents=True, exist_ok=True)
                name = f"dictation-{int(row['at'] * 1000)}.wav"
                _private_write(RECORDINGS / name, _wav(pcm))
                row["audio"] = name
            current = _rows()
            _save_rows(current + [row], _audio_of(current + [row]))
        except OSError:
            log.debug("dictation history", exc_info=True)


def expire_audio() -> None:
    """Delete dictation recordings older than AUDIO_DAYS (at start, and with every new dictation via _save_rows),
    also a stray one no readable entry points to. The entries' text stays."""
    with _lock:
        try:
            if HISTORY.exists():
                rows = _rows()
                _save_rows(rows, _audio_of(rows))
            expired = time.time() - AUDIO_DAYS * 86400
            for file in RECORDINGS.glob("*.wav") if RECORDINGS.exists() else []:
                if file.stat().st_mtime < expired:
                    file.unlink(missing_ok=True)
        except OSError:
            log.debug("expiring dictation audio", exc_info=True)


def history(count: int = 100) -> list[dict]:
    """Newest first."""
    return list(reversed(_rows()))[:count]


def _audio_of(rows: list[dict]) -> set:
    return {r["audio"] for r in rows if r.get("audio")}


def forget(at: float | None = None) -> None:
    """One entry (by its time), or all of them with their recordings."""
    with _lock:
        rows = _rows()
        known = _audio_of(rows)
        rows = [r for r in rows if at is not None and abs(r.get("at", 0) - at) > 1e-6]
        _save_rows(rows, known)
        if at is None:
            try:
                for file in RECORDINGS.glob("*.wav"):
                    file.unlink()
            except OSError:
                pass


def star(at: float, on: bool = True) -> None:
    with _lock:
        rows = _rows()
        for row in rows:
            if abs(row.get("at", 0) - at) < 1e-6:
                row["starred"] = bool(on)
        _save_rows(rows, _audio_of(rows))


def again(at: float, model_id: str | None = None) -> str:
    """Transcribe a kept recording again with the model on this Mac (another one if given): its text is replaced.
    -> the new text, or what went wrong."""
    rows = _rows()
    row = next((r for r in rows if abs(r.get("at", 0) - at) < 1e-6), None)
    if row is None or not row.get("audio") or not (RECORDINGS / row["audio"]).exists():
        return "That recording isn't kept any more."
    import wave as wavelib
    try:
        with wavelib.open(str(RECORDINGS / row["audio"])) as w:
            pcm = w.readframes(w.getnframes())
        text, info = transcribe_local(pcm, model_id=model_id)
    except Exception as error:
        log.info("transcribing again: %s", error)
        return f"Couldn't transcribe it again: {str(error)[:120]}"
    if not text:
        return "Nothing recognised this time - the text is kept as it was."
    with _lock:
        rows = _rows()
        for r in rows:
            if abs(r.get("at", 0) - at) < 1e-6:
                for stale in ("error", "tidied", "fallback"):
                    r.pop(stale, None)
                r.update({k: v for k, v in info.items() if k in ("engine", "model", "raw", "ms", "language",
                                                                  "tidied")}, text=text)
        _save_rows(rows, _audio_of(rows))
    return text or "(nothing recognised)"


def last(n: int = 1) -> list[dict]:
    rows = [r for r in _rows() if r.get("text")]
    return rows[-n:]


# --- the tool (for "paste my last dictation") ------------------------------------------------------

PROMPT = """Dictation: the user dictates with a key (hold Right ⌥, or their own in Settings ▸ Shortcuts) - you \
do not hear it. "paste my last dictation" / "what did I just dictate?" -> dictation action=last (paste=true to \
paste it again). "how do I dictate?" -> explain: hold the key, talk, let go; tap twice for hands-free."""


def declarations():
    from google.genai import types
    return [types.FunctionDeclaration(
        name="dictation",
        description=("The user's recent dictations (Wispr-style: hold a key, talk, the text is typed at the "
                     "cursor). last: the most recent ones; paste=true pastes the latest again at the cursor."),
        parameters=types.Schema(type=types.Type.OBJECT, properties={
            "action": types.Schema(type=types.Type.STRING, enum=["last"]),
            "count": types.Schema(type=types.Type.INTEGER, description="how many recent ones (default 1)"),
            "paste": types.Schema(type=types.Type.BOOLEAN, description="paste the latest again")},
            required=["action"]))]


def tool(args: dict) -> str:
    rows = last(max(1, min(int(args.get("count") or 1), 10)))
    if not rows:
        return "No dictations yet."
    if args.get("paste"):
        result = _outcome(_paste(rows[-1]["text"], app_pid=_front_pid(), before=None))     # (the app in front NOW)
        return {PASTED: "Pasted it again.", COPIED: "Copied it - paste with ⌘V."}.get(
            result, "Could not paste (no Accessibility).")
    return "Recent dictations:\n" + "\n".join(
        f"- {time.strftime('%H:%M', time.localtime(r['at']))}: {r['text']}" for r in rows)


HANDLERS = {"dictation": tool}
