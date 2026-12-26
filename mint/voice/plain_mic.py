# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The plain microphone (no echo cancellation), opened as one device and nothing else.

AVAudioEngine binds its input to the *default* microphone the moment `inputNode()` is asked for, before another one can
be chosen, and keeps hold of it - also stopped, and also when the default changes later. With earbuds connected the
default is the earbuds' own microphone, so macOS put them in call mode (16 kHz mono) and every video and song sounded
thin and muffled for as long as Mint was open, although Mint listened with the Mac's microphone (22 Dec 2026, measured:
44100 -> 16000 Hz at `inputNode()`, back only when Mint quit). An AudioQueue touches only the device it is given.

`PlainMic` answers the few AVAudioEngine and AVAudioInputNode calls engine.VoiceAudio makes, so it stands in for both.
"""

from __future__ import annotations

import ctypes as C
import logging
import threading

from mint.voice import devices as audio_devices

log = logging.getLogger("mint.voice.audio")

_at = C.CDLL("/System/Library/Frameworks/AudioToolbox.framework/AudioToolbox")
_cf = C.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")


class _Description(C.Structure):               # AudioStreamBasicDescription
    _fields_ = [("rate", C.c_double)] + [(n, C.c_uint32) for n in (
        "format", "flags", "packet_bytes", "packet_frames", "frame_bytes", "channels", "bits", "reserved")]


class _Buffer(C.Structure):                    # AudioQueueBuffer
    _fields_ = [("capacity", C.c_uint32), ("data", C.c_void_p), ("size", C.c_uint32), ("user", C.c_void_p),
                ("packet_capacity", C.c_uint32), ("packets", C.c_void_p), ("packet_count", C.c_uint32)]


_BufferRef = C.POINTER(_Buffer)
_Callback = C.CFUNCTYPE(None, C.c_void_p, C.c_void_p, _BufferRef, C.c_void_p, C.c_uint32, C.c_void_p)
for _name, _args in {
        "AudioQueueNewInput": [C.POINTER(_Description), _Callback, C.c_void_p, C.c_void_p, C.c_void_p, C.c_uint32,
                               C.POINTER(C.c_void_p)],
        "AudioQueueSetProperty": [C.c_void_p, C.c_uint32, C.c_void_p, C.c_uint32],
        "AudioQueueGetProperty": [C.c_void_p, C.c_uint32, C.c_void_p, C.POINTER(C.c_uint32)],
        "AudioQueueAllocateBuffer": [C.c_void_p, C.c_uint32, C.POINTER(_BufferRef)],
        "AudioQueueEnqueueBuffer": [C.c_void_p, _BufferRef, C.c_uint32, C.c_void_p],
        "AudioQueueStart": [C.c_void_p, C.c_void_p],
        "AudioQueueStop": [C.c_void_p, C.c_ubyte],
        "AudioQueueDispose": [C.c_void_p, C.c_ubyte]}.items():
    getattr(_at, _name).argtypes, getattr(_at, _name).restype = _args, C.c_int32
_cf.CFStringCreateWithCString.argtypes, _cf.CFStringCreateWithCString.restype = [C.c_void_p, C.c_char_p, C.c_uint32], C.c_void_p
_cf.CFRelease.argtypes, _cf.CFRelease.restype = [C.c_void_p], None

_LPCM, _DEVICE, _RUNNING = (int.from_bytes(code, "big") for code in (b"lpcm", b"aqcd", b"aqrn"))
_FLOAT_PACKED = 1 | 8
_UTF8 = 0x08000100
BUFFERS = 4
USUAL_RATE = 48000.0


class _Format:
    def __init__(self, rate: float) -> None:
        self._rate = rate

    def sampleRate(self) -> float:
        return self._rate


class _Samples:
    """One buffer, read as the engine's tap reads an AVAudioPCMBuffer (valid only during the tap)."""

    def __init__(self, address: int, frames: int) -> None:
        self._address, self._frames = address, frames

    def frameLength(self) -> int:
        return self._frames

    def floatChannelData(self):
        return (self,)

    def as_buffer(self, frames: int):
        return (C.c_float * min(frames, self._frames)).from_address(self._address)


class PlainMic:
    def __init__(self, device: int | None) -> None:
        """`device`: the CoreAudio id to record from."""
        found = audio_devices.describe(device) or {}
        self.uid, self.name = found.get("uid") or "", found.get("name") or "?"
        self._rate = audio_devices.sample_rate(device) or USUAL_RATE
        self._tap = None
        self._queue = None
        self._callback = None                  # the C callback: alive for as long as the queue is
        self._lock = threading.Lock()

    # --- as AVAudioInputNode ---------------------------------------------------------

    def outputFormatForBus_(self, bus) -> _Format:
        return _Format(self._rate)             # (the queue converts if the device's own rate changes later)

    def installTapOnBus_bufferSize_format_block_(self, bus, size, form, tap) -> None:
        self._tap = tap

    def removeTapOnBus_(self, bus) -> None:
        self._tap = None

    # --- as AVAudioEngine ------------------------------------------------------------

    def isRunning(self) -> bool:
        with self._lock:
            if self._queue is None:
                return False
            value, size = C.c_uint32(0), C.c_uint32(4)
            return _at.AudioQueueGetProperty(self._queue, _RUNNING, C.byref(value), C.byref(size)) == 0 and bool(value.value)

    def startAndReturnError_(self, _error) -> tuple[bool, str | None]:
        with self._lock:
            if self._queue is not None:
                return True, None
            if not self.uid:
                return False, "no microphone"
            queue = C.c_void_p()
            self._callback = _Callback(self._heard)
            form = _Description(self._rate, _LPCM, _FLOAT_PACKED, 4, 1, 4, 1, 32, 0)
            status = _at.AudioQueueNewInput(C.byref(form), self._callback, None, None, None, 0, C.byref(queue))
            if status:
                return False, f"the microphone could not be opened ({status})"
            # The device before anything else: a queue without one would open the default microphone.
            step, status = "chosen", self._choose(queue)
            if not status:
                step, status = "prepared", self._prepare(queue)
            if not status:
                step, status = "started", _at.AudioQueueStart(queue, None)
            if status:
                _at.AudioQueueDispose(queue, 1)
                return False, f"{self.name} could not be {step} ({status})"
            self._queue = queue
        return True, None

    def _choose(self, queue) -> int:
        uid = C.c_void_p(_cf.CFStringCreateWithCString(None, self.uid.encode(), _UTF8))
        try:
            return _at.AudioQueueSetProperty(queue, _DEVICE, C.byref(uid), C.sizeof(uid))
        finally:
            _cf.CFRelease(uid)

    def _prepare(self, queue) -> int:
        for _ in range(BUFFERS):
            buffer = _BufferRef()
            status = _at.AudioQueueAllocateBuffer(queue, int(self._rate / 10) * 4, C.byref(buffer)) or \
                _at.AudioQueueEnqueueBuffer(queue, buffer, 0, None)
            if status:
                return status
        return 0

    def stop(self) -> None:
        with self._lock:
            queue, self._queue = self._queue, None
        if queue is not None:                  # (outside the lock: it waits for a buffer being heard right now)
            _at.AudioQueueStop(queue, 1)
            _at.AudioQueueDispose(queue, 1)
            self._callback = None

    def _heard(self, _user, queue, buffer, _when, _count, _packets) -> None:
        """The queue's own thread, ten times a second."""
        try:
            tap, frames = self._tap, buffer.contents.size // 4
            if tap is not None and frames:
                tap(_Samples(buffer.contents.data, frames), None)
        except Exception:
            log.debug("a microphone buffer was dropped", exc_info=True)
        finally:
            _at.AudioQueueEnqueueBuffer(queue, buffer, 0, None)      # (refused while stopping: nothing to do)
