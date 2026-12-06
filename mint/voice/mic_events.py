# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Is some app capturing audio? - as CoreAudio events instead of a look every 3 seconds.

A property listener on every input device (kAudioDevicePropertyDeviceIsRunningSomewhere, 'gone'), on the default input device
('dIn ') and on the device list ('dev#') sets an event; Mint Lite's meeting detector sleeps on it while nobody has the microphone,
and looks (audio_devices.mic_users) at 3 s only while somebody does. Mint's session once found that such listeners did not fire for
its process on current macOS: they are not trusted alone - the detector also looks every IDLE_CHECK seconds (a slow safety net),
and falls back to the 3 s look when no listener can be installed. Callbacks run on a CoreAudio thread and only set the event."""

from __future__ import annotations

import ctypes
import logging
import threading

log = logging.getLogger("mint.voice.mic_events")

SYSTEM = 1


class CoreAudioBackend:
    """The CoreAudio calls (audio_devices' ctypes layer)."""

    def __init__(self) -> None:
        from mint.voice import devices as audio_devices
        self.ad = audio_devices
        self.proc_type = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p)
        ca = audio_devices._ca
        ca.AudioObjectAddPropertyListener.argtypes = [ctypes.c_uint32, ctypes.POINTER(audio_devices._Address), self.proc_type,
                                                      ctypes.c_void_p]
        ca.AudioObjectRemovePropertyListener.argtypes = ca.AudioObjectAddPropertyListener.argtypes
        ca.AudioObjectAddPropertyListener.restype = ca.AudioObjectRemovePropertyListener.restype = ctypes.c_int32
        self.live: dict = {}                       # (object, selector) -> (address, proc): kept alive while listening

    def input_devices(self) -> list[int]:
        ad = self.ad
        count = ad._size(SYSTEM, "dev#") // 4
        devices = ad._get(SYSTEM, "dev#", ctypes.c_uint32, count=count) or []
        return [d for d in devices if ad._size(d, "stm#", ad.INPUT) > 0]

    def listen(self, obj: int, selector: str, callback) -> bool:
        ad = self.ad
        address = ad._Address(ad._fourcc(selector), ad.GLOBAL, 0)
        proc = self.proc_type(lambda o, n, a, d: (callback(), 0)[1])
        status = ad._ca.AudioObjectAddPropertyListener(obj, ctypes.byref(address), proc, None)
        if status == 0:
            self.live[(obj, selector)] = (address, proc)
        return status == 0

    def unlisten(self, obj: int, selector: str) -> None:
        held = self.live.pop((obj, selector), None)
        if held is not None:
            self.ad._ca.AudioObjectRemovePropertyListener(obj, ctypes.byref(held[0]), held[1], None)


class Watcher:
    def __init__(self, backend=None) -> None:
        self.backend = backend
        self.event = threading.Event()
        self.installed = False
        self.devices: set[int] = set()
        self.resync = False

    def install(self) -> bool:
        """Listen. False (nothing left installed that matters) when it can't: the caller keeps polling."""
        try:
            if self.backend is None:
                self.backend = CoreAudioBackend()
            ok = self.backend.listen(SYSTEM, "dIn ", self._changed) and self.backend.listen(SYSTEM, "dev#", self._devices_changed)
            ok = ok and self._sync()
        except Exception:
            log.info("microphone listener", exc_info=True)
            ok = False
        self.installed = bool(ok)
        return self.installed

    def _sync(self) -> bool:
        """Listen to each input device that is there now (and let go of the ones that are gone)."""
        now = set(self.backend.input_devices())
        for gone in self.devices - now:
            self.backend.unlisten(gone, "gone")
        added = [d for d in now - self.devices if self.backend.listen(d, "gone", self._changed)]
        self.devices = (self.devices & now) | set(added)
        return bool(now) and len(self.devices) == len(now) or not now

    def _changed(self) -> None:
        self.event.set()

    def _devices_changed(self) -> None:
        self.resync = True                          # (not from the CoreAudio thread: wait() does it)
        self.event.set()

    def wait(self, timeout: float) -> bool:
        """Sleep until something changed (True) or `timeout` seconds went by (False)."""
        fired = self.event.wait(timeout)
        self.event.clear()
        if self.resync:
            self.resync = False
            try:
                self._sync()
            except Exception:
                log.info("microphone listener resync", exc_info=True)
        return fired
