# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Microphone and speaker through one AVAudioEngine, with macOS voice processing.

Voice processing is the echo canceller FaceTime uses. Because the microphone
and the speaker belong to the same engine, the system knows exactly what is
being played and subtracts it from what the microphone hears. That is what
lets the microphone stay open while Mint talks - and so lets the user cut in.

Living alongside other apps (calls, music, meetings) shaped the rest:

* Voice processing ducks every other app's audio. The adjustable part is set
  to its minimum; the flat -15 dB applied when the unit is created is lifted
  for Mint's process (audio_devices.unduck).
* Without voice processing the microphone is opened by itself (plain_mic), never through an AVAudioEngine: that
  one takes hold of the default microphone, and with earbuds connected their sound turned to call quality.
* With headphones or AirPods there is no echo to cancel, so in "auto" mode
  voice processing is simply off - no ducking at all, no hidden aggregate
  device.
* Only during a conversation (7 Oct): asleep - listening for "Hey Mint" while the
  user watches a video - voice processing is off too, so other apps play at full
  volume and the microphone hears as it is. With the mic off, or while another app
  plays sound, never outside a conversation - not even for the voice lock (Dec 2026). It comes on once the user has said
  their request (converse(True): ~1 s to build, while the model thinks) so Mint
  can be talked over, and goes off when Mint falls asleep again.
* The engine stops itself whenever the audio setup changes (a device plugged
  in, another app starting voice processing). Before, Mint then went deaf
  without a word; now it rebuilds, and a watchdog restarts a silent mic.
* suspend()/resume() release the microphone entirely - used while a call or
  meeting app has it (see session._mic_share_watch).
* The microphone and speaker can be chosen (settings "input_device" /
  "output_device", CoreAudio UIDs); empty means the system default.

Same interface as audio.Audio: listen(handler), play(queue, on_idle, on_chunk),
flush(), close(), and the `muted` / `playing` flags.
"""

from __future__ import annotations

import asyncio
import collections
import ctypes
import logging
import threading
import time
import warnings
import weakref

import AVFoundation as A
import numpy as np

from mint.core import config, prefs
from mint.voice import devices as audio_devices
from mint.voice import loudness, plain_mic

log = logging.getLogger("mint.voice.audio")

_au = ctypes.CDLL("/System/Library/Frameworks/AudioToolbox.framework/AudioToolbox")
_au.AudioUnitSetProperty.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
                                     ctypes.c_void_p, ctypes.c_uint32]
_au.AudioUnitSetProperty.restype = ctypes.c_int32
_CURRENT_DEVICE = 2000        # kAudioOutputUnitProperty_CurrentDevice
_SCOPE_GLOBAL = 0
_DUCK_MIN = 10                # AVAudioVoiceProcessingOtherAudioDuckingLevelMin
MIN_GAP = 2.0                 # seconds between two rebuilds of the engine
OUT_IDLE = 4.0                # the speaker side (plain-mic mode) pauses after this long with nothing to say

# Use-after-free in AVFAudio (8 Dec 2026, SIGSEGV in AVAudioIOUnit::IOUnitPropertyListener on its dispatch queue):
# waking from rest rebuilt the engine; the old engine was freed the moment `self.engine` was replaced, and the new
# engine's plain IO unit was destroyed by setVoiceProcessingEnabled while the binding changes from connecting the
# player were still queued - a property-listener block then ran against a freed unit. So a replaced engine (and its
# nodes) is kept for RETIRE_FOR and released later, never during a build; and a voice-processing build lets the new
# graph's queued notifications run (VP_SETTLE) before its plain unit is swapped for the voice-processing one.
RETIRE_FOR = 10.0             # seconds a replaced engine is kept alive after a rebuild
VP_SETTLE = 0.2               # seconds between connecting the player and enabling voice processing

# Fewer rebuilds (9 Dec 2026): in one evening of hold-to-talk mint.log had 212 "audio: restarting" lines - the mic
# "went off" (rest) and was rebuilt from scratch when Mint spoke (50x), the engine's own "configuration changed"
# notices were taken for real changes (12x) or dropped while it had really stopped, and the watchdog rebuilt a
# "silent" mic even while Mint was talking. Each rebuild cuts the mic and Mint's voice for ~1-2 s. Now: rest only
# stops the engine (the graph stays), a notice rebuilds only when the devices or the format really changed, a
# stopped engine is first started again in place, and no automatic rebuild runs while Mint speaks.
SILENT_STRIKES = 2            # watchdog: the first silence starts the engine again in place, the next rebuilds it
DEFER_MAX = 60.0              # a mode switch waits at most this long for Mint to finish speaking
REST_KEEP = 60.0              # a rest longer than this drops the stopped graph (the mic surely free, nothing ducked)
SPEAK_GRACE = 3.0             # playing/pending with no audio due for this long past the last chunk: not speaking

# Mint's voice into a stopped engine (11 Dec 2026, "I can't hear the agent"): waking from a rest rebuilt the engine
# (the stopped graph no longer fitted), the fresh voice-processing engine stopped itself again a moment later (its own
# "configuration changed"), and the whole reply was scheduled into the stopped player. Nothing started it again: the
# notice was dropped mid-rebuild or put off "while Mint speaks", the watchdog left it alone "while Mint speaks" - but
# nothing was playing. 3 s past the last chunk the reply was thrown away; only the text was on screen. Now a stopped
# engine is never "speaking", what was scheduled and not yet played is kept across a start-in-place or rebuild and
# scheduled again, and playback that makes no progress is noticed (a one-shot check, only while audio is queued).
STALL_FOR = 2.0               # queued audio with no buffer finished for this long (plus the chunk's own length): stuck
STALL_TRIES = 2               # starts/rebuilds for one stuck reply before it is given up, said in the log and console
RESUME_GAP = 1.0              # play() starts a stopped engine again only this long after the last start or rebuild
FIRST_BUFFER_FOR = 4.0        # the first buffer after a start may take this long (a Bluetooth speaker waking up)
REPLY_RESTARTS = 3            # starts/rebuilds for Mint's voice (every path) within REPLY_WINDOW; then it is given up
REPLY_WINDOW = 30.0

# Quiet bypass (Dec 2026, battery). With the voice lock on (and no plain-mic voiceprint) voice processing has to run
# while Mint waits for "Hey Mint": the voiceprint was recorded through it. Running, its DSP cost ~25% of a core
# (measured: plain mic 0.8%, voice processing 25%, voice processing bypassed 4.3%), mostly for silence. Bypassing it
# is a property on the running unit (4-30 ms, no rebuild) and processed audio is back from the next 100 ms buffer,
# so while Mint only waits for the wake word the DSP is bypassed once the room has been quiet for QUIET_FOR, and back
# at the first buffer with any sound - long before a "Hey Mint" is over, so the voice check hears processed audio.
QUIET_FOR = 3.0               # seconds of quiet (processed) before the DSP is bypassed
BYPASS_SETTLE = 0.25          # after a switch the first buffers are in between: not judged
SOUND_MIN = 3e-4              # bypassed (raw capsule) level always counted as sound (quiet room ~0.7e-4, speech ~1e-2)
SOUND_TIMES = 3.0             # ... or this many times the bypassed floor
QUIET_MIN = 9e-4              # processed level always counted as quiet (quiet room ~2.4e-4; wake.QUIET_MIN) ...
QUIET_TIMES = 2.0             # ... or under this many times the processed floor ...
QUIET_MAX = 3e-3              # ... but never above this (a noisy room keeps the DSP)


def _resample(samples: np.ndarray, source: float, target: float) -> np.ndarray:
    """Resample mono float audio. For 48k -> 16k, average then decimate (a
    cheap low-pass, enough for speech); otherwise interpolate."""
    if source == target or samples.size == 0:
        return samples
    ratio = source / target
    if abs(ratio - round(ratio)) < 1e-6 and ratio >= 2:
        step = int(round(ratio))
        usable = samples[: samples.size - samples.size % step]
        return usable.reshape(-1, step).mean(axis=1)
    positions = np.arange(0, samples.size, ratio)
    return np.interp(positions, np.arange(samples.size), samples)



def _audio_unit(node):
    """node.audioUnit(): an AudioComponentInstance pointer PyObjC has no metadata for, so every call printed an
    ObjCPointerWarning (68+ lines a week in mint.log). Silenced for this call only; the value is used as-is."""
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message=".*PyObjCPointer.*")
        try:
            import objc
            warnings.filterwarnings("ignore", category=objc.ObjCPointerWarning)
        except (ImportError, AttributeError):
            pass
        return node.audioUnit()


def _notification_center():
    from Foundation import NSNotificationCenter
    return NSNotificationCenter.defaultCenter()


LOUDNESS_LOOK = 0.2                    # s between two looks at how loud Mint should speak, while it does


class VoiceAudio:
    _ducked, _volume, _loudness_at, _loudness_looks = False, 1.0, 0.0, False
    _volume_lock = threading.Lock()
    # Quiet bypass state (QUIET_FOR); class defaults too, for engines made without __init__ (tests).
    idle_ok = False
    bypassed = False
    unbypassed_at = 0.0
    bypass_count = 0
    _bypass_changed = 0.0
    _quiet_since = None
    _floor_raw = None
    _floor_proc = None

    # Restarts that keep failing (a device that will not start, 7 Dec: "audio restart attempt 1 failed" x3, over
    # and over from the 2-second watchdog): each failed round waits twice as long as the one before, and after
    # MAX_FAILED_ROUNDS the engine stops trying by itself ("degraded"), tells the user once, and leaves the wake
    # word to whatever still works. A change the user makes (settings, wake, resume) tries again.
    MAX_FAILED_ROUNDS = 3
    BACKOFF_BASE = 10.0
    BACKOFF_MAX = 120.0
    _failed_rounds = 0
    _retry_after = 0.0
    degraded = False
    on_degraded = None                         # callback(audio), once per run of failures
    _restart_after_play = ""                   # class defaults too, for engines made without __init__ (tests)
    _built_for = None
    _silent_strikes = 0
    _pending = 0
    _switch_deferred = False                   # a mode switch waits for Mint to stop speaking (play() ignores it)
    _notice_armed = False                      # a "setup changed" check is scheduled
    _speech_gen = 0                            # bumped when playback is dropped: late completions are ignored
    _speech_until = 0.0                        # when the audio scheduled so far should have been played
    _graph_dropped = False                     # the stopped graph was released (a long rest): wake rebuilds
    _rest_token = None
    _built_rates: tuple | None = None
    playing = False
    _changed_meanwhile = ""                    # a device change noticed during a rebuild (its reason)
    _unwatch = None                            # stops _watch_inputs
    _retired: list | None = None              # [(token, (engine, out_engine, player, mic))] (RETIRE_FOR)
    _unplayed = None                           # deque of the chunks scheduled and not yet played (STALL_FOR)
    _carry: tuple | list = ()                  # those chunks, kept across a start/rebuild to be scheduled again
    _progress_at = 0.0                         # the last sign Mint's voice is playing: a buffer finished, or the first
    _stall_armed = False                       # the stuck-voice check is scheduled (only while audio is queued)
    _stall_tries = 0
    _flushes = 0                               # bumped by flush(): a chunk taken before a barge-in is not played
    _played_since_start = False                # a buffer finished since the engine last started (FIRST_BUFFER_FOR)
    _speech_restarts: tuple | list = ()        # when the engine was started again for Mint's voice (REPLY_RESTARTS)
    _gave_up_at = -1e9

    def __init__(self, echo: str = "auto", input_uid: str = "", output_uid: str = "", defer: bool = False,
                 quiet_asleep: bool = True, mic_off: bool = False, media: bool = False) -> None:
        self.muted = False
        self.playing = False
        self.echo_mode = echo                  # auto | on | off
        self.input_uid, self.output_uid = input_uid, output_uid
        self.echo_cancelled = False
        self.private_output = False            # headphones: nothing said reaches the mic
        self.suspended = False
        self.silent = False                    # a Google Meet call has Mint's voice: the speaker plays silence
        self.resting = False                   # the mic is off (Mint paused): no engine running for nothing
        self.conversation = False              # in a conversation: echo cancellation may run (converse())
        self.quiet_asleep = quiet_asleep       # asleep: the plain mic (False: echo cancellation all the time)
        self.in_call = False                   # a call app has the mic: the plain mic only, never voice processing
        self.mic_off = mic_off                 # the user turned the mic off: nothing to cancel echo on, never ducks
        self.media = media                     # another app is playing sound (a video, music): asleep, the plain mic
        self._relax_after_play = False         # go back to the plain mic once Mint has finished speaking
        self._switching = False                # a mode switch is scheduled: a reply waits for it
        self._restarting = False               # a rebuild is under way (it takes ~2 s with voice processing)
        self._restarted_at = 0.0
        self.on_reconfigure = None             # callback(audio) after every rebuild
        self.status = ""
        self._pending = 0
        self._lock = threading.Lock()
        self._build_lock = threading.RLock()
        self._sched_lock = threading.Lock()    # scheduling vs. a start/rebuild swapping the player (_schedule_lock)
        self._unplayed = collections.deque()
        self._carry = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self._mic_queue: asyncio.Queue | None = None
        self._on_idle = None
        self._idle_timer: threading.Timer | None = None
        self._observers: list = []
        self._started = False
        self._last_tap = 0.0
        self._restart_pending = False
        self._restart_after_play = ""          # a rebuild that waits for Mint to finish speaking (its reason)
        self._built_for: tuple | None = None   # (input id, output id) the running graph was built for
        self._silent_strikes = 0
        self._settle_until = 0.0               # our own rebuild's notifications, ignored
        self._closed = False
        # Quiet bypass (QUIET_FOR): the session sets idle_ok while it only waits for the wake word (session._on_audio).
        self.idle_ok = False
        self.bypassed = False
        self.unbypassed_at = 0.0               # when the DSP last came back (the wake check notes "from quiet")
        self.bypass_count = 0
        self._bypass_changed = 0.0
        self._quiet_since = None
        self._floor_raw = None
        self._floor_proc = None
        self.play_format = A.AVAudioFormat.alloc().initStandardFormatWithSampleRate_channels_(
            config.RECEIVE_SAMPLE_RATE, 1)
        # `defer`: Mint Ear is handing over the user's words from its own
        # microphone, and building voice processing makes every other reader
        # of the microphone get digital silence (tested: 0.7 s of the sentence,
        # then zeros). So the engine is built at the first start, once the user
        # has paused.
        self._deferred = defer
        self._watch_inputs()
        if defer:
            self.status = "starting after the hand-over"
        else:
            self._build()

    def _watch_inputs(self) -> None:
        """For as long as this object lives, also while the microphone won't start: another one plugged in, or made the
        default, is looked at (_after_notice rebuilds only when it matters). Holds no reference to it."""
        me = weakref.ref(self)

        def changed() -> None:
            audio = me()
            if audio is not None:
                audio._schedule_restart("the microphones changed", device_change=True)
        self._unwatch = audio_devices.watch_inputs(changed)
        weakref.finalize(self, self._unwatch)

    # --- building the engine ------------------------------------------------------

    @property
    def full_duplex(self) -> bool:
        """The mic can stay open while Mint talks without hearing itself."""
        return self.echo_cancelled or self.private_output

    def _devices(self) -> tuple[int | None, int | None]:
        wanted_in = audio_devices.device_by_uid(self.input_uid) if self.input_uid else None
        wanted_out = audio_devices.device_by_uid(self.output_uid) if self.output_uid else None
        if self.input_uid and not wanted_in:
            log.warning("chosen microphone %s is not connected; using the system default", self.input_uid)
        if self.output_uid and not wanted_out:
            log.warning("chosen speaker %s is not connected; using the system default", self.output_uid)
        in_id = wanted_in["id"] if wanted_in else audio_devices.default_device(output=False)
        out_id = wanted_out["id"] if wanted_out else audio_devices.default_device(output=True)
        self.input_override = None
        if not wanted_in and not self.bluetooth_mic:
            # A Bluetooth headset's mic held open puts it in headset (call) mode: everything it plays - a video,
            # music - turns mono and muddy, even while nobody talks to Mint (14 Oct, AirPods). Listening for
            # "Hey Mint" uses the Mac's own microphone instead, so the earbuds keep their full sound. (Settings:
            # bluetooth_mic, for a closed lid where the Mac's mic hears nothing; a chosen mic is always used.)
            chosen = audio_devices.describe(in_id)
            if chosen and chosen.get("transport") == "Bluetooth" and not audio_devices.lid_closed():
                own = audio_devices.builtin_mic()
                if own:
                    in_id = self.input_override = own["id"]
                    log.info("default mic is %s (Bluetooth): listening with %s", chosen["name"], own["name"])
        return in_id, out_id

    @property
    def bluetooth_mic(self) -> bool:
        """Settings: listen with a Bluetooth headset's own mic (off: the Mac's microphone, see _devices)."""
        try:
            from mint.core import prefs
            return bool(prefs.get("bluetooth_mic"))
        except Exception:
            return False

    def _build(self) -> None:
        # Building (voice processing, device choice) posts the engine's own
        # "configuration changed" - sometimes before start() - so the quiet
        # period begins here.
        self._settle_until = time.monotonic() + 2.5
        in_id, out_id = self._devices()
        self._built_for = (in_id, out_id)
        out = audio_devices.describe(out_id)
        self.private_output = audio_devices.is_private_listening(out)
        want_vp = self._wants_echo_cancel()

        # With voice processing, one engine: the canceller must see what is
        # played to subtract it. Without, two - one records, one plays - since
        # a single engine without voice processing cannot use different
        # devices for input and output (in testing the mic went silent, or
        # Mint's voice went to the chosen mic's device).
        # The one that records is no AVAudioEngine: that would grab the default microphone first, whichever is
        # chosen after it, and put earbuds in call mode (plain_mic).
        self._retire()                         # the old engine outlives this build (RETIRE_FOR)
        if want_vp:
            self.engine = A.AVAudioEngine.alloc().init()
            self.mic = self.engine.inputNode()
        else:
            self.engine = self.mic = plain_mic.PlainMic(in_id)
        self.out_engine = self.engine if want_vp else A.AVAudioEngine.alloc().init()
        self.player = A.AVAudioPlayerNode.alloc().init()
        self._ducked = False
        self._volume = 1.0                     # what the player was last set to: a new one is at 1
        self.out_engine.attachNode_(self.player)
        self.out_engine.connect_to_format_(self.player, self.out_engine.mainMixerNode(), self.play_format)
        if want_vp:
            time.sleep(VP_SETTLE)              # queued binding changes run before the plain unit is replaced

        self.echo_cancelled = False
        self.bypassed = False                  # a new unit processes; the room is learnt again (another mic?)
        self._quiet_since = self._floor_raw = self._floor_proc = None
        if want_vp:
            # Only after the output is connected: enabled first, the engine
            # could not initialise its output (-10875) in testing.
            ok, error = self.mic.setVoiceProcessingEnabled_error_(True, None)
            if ok:
                self.echo_cancelled = True
                try:
                    # Duck other apps as little as the API allows.
                    self.mic.setVoiceProcessingOtherAudioDuckingConfiguration_((False, _DUCK_MIN))
                except Exception as err:
                    log.debug("ducking configuration not set: %s", err)
            else:
                log.warning("voice processing unavailable (%s); echo cancellation off", error)
        self._select_devices(in_id, out_id)

        self.in_format = self.mic.outputFormatForBus_(0)
        self.in_rate = float(self.in_format.sampleRate())
        self._graph_dropped = False
        self._built_rates = self._rates_now()
        # The engine stops itself when the audio setup changes; rebuild then.
        center = _notification_center()
        self._observers = [center.addObserverForName_object_queue_usingBlock_(
            A.AVAudioEngineConfigurationChangeNotification, engine, None,
            lambda note: self._schedule_restart("the audio setup changed", device_change=True))
            for engine in (self.out_engine,)]  # (microphones that come and go: _watch_inputs)
        self.status = self._describe(in_id, out_id)
        log.info("audio: %s", self.status)

    def _retire(self) -> None:
        """Keep the engine being replaced (already stopped by _teardown) alive for RETIRE_FOR: AVFAudio can still
        have property-listener blocks queued for its IO unit, and freeing it while the next engine binds to the
        same devices crashed Mint (8 Dec). Released by _release_retired, under the build lock - never mid-build."""
        old = tuple(o for o in (getattr(self, name, None) for name in ("engine", "out_engine", "player", "mic"))
                    if o is not None)
        if not old:
            return
        if self._retired is None:
            self._retired = []
        token = object()                       # the timer holds this, not the engine (freed under the lock)
        self._retired.append((token, old))
        timer = threading.Timer(RETIRE_FOR, self._release_retired, args=(token,))
        timer.daemon = True
        timer.start()

    def _release_retired(self, token) -> None:
        """Timer, RETIRE_FOR after _retire: drop that one entry. Dropping the last references frees the old engine
        here, while no build can run."""
        with self._build_lock:
            if self._retired:
                self._retired[:] = [entry for entry in self._retired if entry[0] is not token]

    def _wants_echo_cancel(self) -> bool:
        """Voice processing for this build: speakers (or forced on), and only in a conversation - asleep it would
        duck every other app's sound and change what the microphone hears, for nothing (nobody to cancel).
        Never during a call: a second echo canceller beside the call's own is what made calls misbehave."""
        if getattr(self, "in_call", False):
            return False
        if not self.conversation and (getattr(self, "mic_off", False) or getattr(self, "media", False)):
            # Voice processing turns every other app's sound down (macOS, beyond what the API can lift): with the
            # mic off there is nothing to cancel, and while a video or music plays the wait for "Hey Mint" must not
            # make it quieter (Dec 2026: "watching anime, the sound drops while Mint is loaded, even with the mic off").
            return False
        return (self.conversation or not self.quiet_asleep) and \
            (self.echo_mode == "on" or (self.echo_mode == "auto" and not self.private_output))

    def set_mode(self, quiet_asleep: bool | None = None, in_call: bool | None = None, reason: str = "",
                 mic_off: bool | None = None, media: bool | None = None) -> None:
        """Any thread, never blocks: change what decides voice processing, and rebuild if that changes it.
        quiet_asleep False: echo cancellation even while waiting for the wake word (the voice lock needs the
        microphone it was trained on). in_call: a call app has the mic - the plain mic only. mic_off: the user
        turned the mic off. media: another app is playing sound. Neither of the last two ducks other apps."""
        with self._build_lock:
            if quiet_asleep is not None:
                self.quiet_asleep = quiet_asleep
            if in_call is not None:
                self.in_call = in_call
            if mic_off is not None:
                self.mic_off = mic_off
            if media is not None:
                self.media = media
            if self._closed or self.suspended or self.resting or self._deferred:
                return                         # the next build reads the new mode
            if self._wants_echo_cancel() == self.echo_cancelled:
                return
        self._switch_later(reason or "the microphone mode changed")

    @property
    def plain_on_speakers(self) -> bool:
        """The plain mic where the voiceprint was recorded with echo cancellation (voicelock.capture_shift)."""
        return not self.echo_cancelled and not self.private_output and self.echo_mode != "off"

    def converse(self, on: bool) -> None:
        """Any thread, never blocks. on: the user has spoken to Mint - bring echo cancellation up (if this setup
        uses it) so they can talk over Mint's reply. off: Mint is asleep again - back to the plain microphone, once
        it has finished speaking."""
        with self._build_lock:
            if on == self.conversation:
                return
            self.conversation = on
            if self._closed or self.suspended or self.resting or self._deferred:
                return                         # the next build reads self.conversation
            if self._wants_echo_cancel() == self.echo_cancelled:
                return                         # headphones, or echo off: nothing to change
            if not on and self.playing:
                self._relax_after_play = True  # after Mint's last words (_maybe_idle)
                return
        self._switch_later("a conversation started" if on else "Mint is asleep: plain microphone")

    def _switch_later(self, reason: str) -> None:
        """Rebuild for the new mode, at least MIN_GAP after the last rebuild (two rebuilds in quick succession
        crashed the audio unit once: SIGSEGV in AVAudioIOUnit, 6 Oct)."""
        wait = max(0.0, MIN_GAP - (time.monotonic() - self._restarted_at))
        self._switching = True                 # (a reply waits for a switch that is about to run, not a deferred one)
        self._switch_deferred = False

        def switch(waited: float = 0.0) -> None:
            again = False
            try:
                with self._build_lock:
                    if self._closed or self.suspended or self.resting or \
                            self._wants_echo_cancel() == self.echo_cancelled:
                        return                 # changed again meanwhile, or not needed any more
                if self._speaking() and waited < DEFER_MAX:
                    again = True               # never cut Mint's reply for a mode change: after the last word
                    self._switch_deferred = True
                    self._switching = False    # play() must not wait for a switch that waits for play()
                    retry = threading.Timer(0.5, switch, args=(waited + 0.5,))
                    retry.daemon = True
                    retry.start()
                    return
                self.restart(reason)
            finally:
                if not again:
                    self._switching = self._switch_deferred = False
        timer = threading.Timer(wait, switch)
        timer.daemon = True
        timer.start()

    def _select_devices(self, in_id: int | None, out_id: int | None) -> None:
        """Point the engine at the chosen devices. With voice processing both
        sides are set together on the one voice unit (input element 1, output
        element 0), before it starts - Apple's rules for that unit."""
        override = getattr(self, "input_override", None)
        if not self.input_uid and not self.output_uid and not override:
            return                       # system defaults: leave the engine alone
        try:
            if self.echo_cancelled:
                unit = _audio_unit(self.mic)
                pointer = ctypes.c_void_p(unit.pointerAsInteger)
                for element, device in ((1, in_id), (0, out_id)):
                    if device:
                        value = ctypes.c_uint32(device)
                        status = _au.AudioUnitSetProperty(pointer, _CURRENT_DEVICE, _SCOPE_GLOBAL, element,
                                                          ctypes.byref(value), 4)
                        if status != 0:
                            log.warning("could not select device %s on element %s (%s)", device, element, status)
            else:
                if self.output_uid and out_id:
                    self.out_engine.outputNode().AUAudioUnit().setDeviceID_error_(out_id, None)
                if (self.input_uid or override) and in_id and not isinstance(self.mic, plain_mic.PlainMic):
                    self.mic.AUAudioUnit().setDeviceID_error_(in_id, None)
                    if self.mic.AUAudioUnit().deviceID() != in_id:
                        log.warning("microphone choice did not take; using the system default")
        except Exception as error:
            log.warning("device selection failed (%s); using system defaults", error)

    def _describe(self, in_id, out_id) -> str:
        name = lambda d: (audio_devices.describe(d) or {}).get("name", "?")
        mode = "echo cancellation on" if self.echo_cancelled else (
            "echo cancellation off (headphones)" if self.private_output else "echo cancellation off")
        return f"mic {name(in_id)}, speaker {name(out_id)}, {mode}"

    def _teardown(self, keep_observers: bool = False) -> None:
        # What was scheduled is dropped first: completions the stop itself may fire are stale (a start or rebuild
        # that should keep it called _keep_unplayed before).
        with self._lock:
            self._pending = 0
        self.playing = False
        self._speech_until = 0.0
        self._drop_speech()
        try:
            # The player keeps its queue across the engine stopping: started again in place, the old copies would
            # play as well as the kept ones scheduled again (_replay_kept). Its completions are stale by now.
            self.player.stop()
        except Exception:
            pass
        try:
            self.mic.removeTapOnBus_(0)        # always: a start that failed half-way leaves its tap behind
        except Exception:
            pass
        try:
            self.engine.stop()
            if self.out_engine is not self.engine:
                self.out_engine.stop()
        except Exception:
            pass
        if self._observers and not keep_observers:
            center = _notification_center()
            for observer in self._observers:
                center.removeObserver_(observer)
            self._observers = []
        self._started = False

    def _drop_speech(self) -> None:
        """What was scheduled is gone (teardown, barge-in, or it never completed): its completion handlers and a
        pending idle timer must not report "idle" a second time."""
        lock = getattr(self, "_lock", None)
        if lock is None:
            self._speech_gen += 1
        else:
            with lock:
                self._speech_gen += 1
                if self._unplayed:
                    self._unplayed.clear()
        timer = getattr(self, "_idle_timer", None)
        if timer is not None:
            timer.cancel()

    def _schedule_lock(self) -> threading.Lock:
        lock = getattr(self, "_sched_lock", None)
        if lock is None:                       # (engines made without __init__: tests)
            lock = self._sched_lock = threading.Lock()
        return lock

    def _keep_unplayed(self) -> None:
        """Before a start-in-place or rebuild: Mint's words scheduled and not yet played are kept (in order, after
        any kept before) and scheduled again on the started engine (_replay_kept) - never silently dropped."""
        if not self._unplayed:
            return
        with self._lock:
            kept = list(self._unplayed)
            self._unplayed.clear()
        self._carry = list(self._carry) + kept
        self._kept_at_flush = self._flushes    # a barge-in after this drops them (_replay_kept)

    def _forget_kept(self) -> None:
        self._carry = []

    def _may_restart_for_speech(self) -> bool:
        """REPLY_RESTARTS: an engine that keeps stopping is not started again once a second for a whole reply. Only
        starts that did not lead to playback count (_finished_one takes back one that did): a slow but healthy
        speaker that needs a start for every reply never reaches the cap."""
        now = time.monotonic()
        with self._lock:
            recent = [t for t in self._speech_restarts if now - t < REPLY_WINDOW]
            self._speech_restarts = recent
            return len(recent) < REPLY_RESTARTS

    def _note_speech_restart(self) -> None:
        with self._lock:
            self._speech_restarts = list(self._speech_restarts) + [time.monotonic()]

    def _give_up_reply(self, why: str) -> None:
        """Mint's voice will not play: dropped - in the log and the console (at most every 30 s), never silently -
        and the session hears "idle" (the mic reopens, the reply stays on screen)."""
        now = time.monotonic()
        if now - self._gave_up_at >= 30.0:
            self._gave_up_at = now
            log.error("audio: Mint's voice would not play (%s): the reply is on screen only", why)
            print("  [audio: Mint's voice would not play - the reply is on screen only. If this keeps happening, "
                  "check the speaker in Settings]", flush=True)
        self._carry = []
        with self._lock:
            self._pending = 0
        self._drop_speech()
        try:
            # What is still queued on the player must not play later - a slow device waking up would say the
            # given-up words over the next reply. (Its completions are stale.)
            self.player.stop()
            if self._output_running():
                self.player.play()
        except Exception:
            pass
        self._maybe_idle()

    def _replay_kept(self, why: str) -> bool:
        """After a successful start: schedule what _keep_unplayed kept. True: the reply is taken care of - played
        again, or given up (which reported "idle" itself); False: the caller reports "idle" if Mint was speaking."""
        kept, self._carry = list(self._carry), []
        if not kept or self.suspended or self._closed or getattr(self, "_kept_at_flush", 0) != self._flushes:
            return False
        if not self._may_restart_for_speech():
            self._give_up_reply("the audio engine keeps stopping")
            return True
        self._note_speech_restart()
        seconds = sum(len(c) for c in kept) / 2 / config.RECEIVE_SAMPLE_RATE
        log.warning("audio: %.1f s of Mint's reply had not been played (%s): playing it now", seconds, why)
        print(f"  [audio: Mint's voice had stopped ({why}) - playing the rest of the reply now]", flush=True)
        try:
            for chunk in kept:
                self._schedule(chunk)
        except Exception as error:             # (a player that refuses: said, and the stuck check takes over)
            log.error("audio: Mint's reply could not be scheduled again: %s", error)
        return bool(self._pending)             # (nothing went in: the caller reports "idle")

    def _start(self) -> None:
        with self._build_lock:
            if self._started or self.suspended or self.resting:
                return
            if self._deferred:
                self._deferred = False
                self._build()
                if self.on_reconfigure is not None:
                    self.on_reconfigure(self)
            # A tap left by a start that failed half-way makes this throw "nullptr == Tap()" - and then every
            # reconnect after it fails the same way (12 Oct: ~1,000 drops an hour for six hours, battery drained).
            try:
                self.mic.removeTapOnBus_(0)
            except Exception:
                pass
            self.mic.installTapOnBus_bufferSize_format_block_(0, 4800, self.in_format, self._tap)
            ok, error = self.engine.startAndReturnError_(None)
            if ok and self.out_engine is not self.engine:
                ok, error = self.out_engine.startAndReturnError_(None)
            if not ok:
                self.mic.removeTapOnBus_(0)
                self.engine.stop()
                raise RuntimeError(f"audio engine failed to start: {error}")
            self.player.play()
            self._started = True
            self._played_since_start = False
            self._last_tap = time.monotonic()
            self._rest_output_later()
            # Starting (and choosing devices) makes the engine post its own
            # "configuration changed"; reacting to that looped rebuilds forever
            # in testing. Real changes after this are still caught, and the
            # silent-mic watchdog covers anything missed.
            self._settle_until = time.monotonic() + 2.0
        if self.echo_cancelled:
            # macOS ducks the other apps' output by a flat -15 dB when a voice
            # unit comes up, beyond the configurable part; lift it for this
            # process, now and once more after the unit settles.
            audio_devices.unduck()
            undo = threading.Timer(1.0, audio_devices.unduck)
            undo.daemon = True                 # (never keeps Mint from quitting)
            undo.start()
        log.info("audio started: %s", self.status)

    def _may_retry(self) -> bool:
        """The automatic callers (watchdog, device notifications) ask before rebuilding."""
        return not self.degraded and time.monotonic() >= self._retry_after

    def _round_failed(self, error) -> None:
        self._failed_rounds += 1
        wait = min(self.BACKOFF_MAX, self.BACKOFF_BASE * 2 ** (self._failed_rounds - 1))
        self._retry_after = time.monotonic() + wait
        if self._failed_rounds >= self.MAX_FAILED_ROUNDS and not self.degraded:
            self.degraded = True
            log.error("audio: giving up after %d failed restarts (%s); not trying again until something changes",
                      self._failed_rounds, error)
            if self.on_degraded is not None:
                try:
                    self.on_degraded(self)
                except Exception:
                    log.exception("on_degraded failed")

    def restart(self, reason: str) -> None:
        """Rebuild the engine from scratch (new devices, new mode, or it stopped)."""
        with self._build_lock, self._schedule_lock():
            if self._closed or self._deferred:
                return                         # deferred: the first start builds with the new settings
            was_speaking = bool(self.playing or self._pending)
            self._restart_pending = False
            self._restart_after_play = ""      # this rebuild is the one that was waiting
            self._changed_meanwhile = ""
            self._restarting = True
            log.warning("audio: restarting (%s)", reason)
            print(f"  [audio: restarting - {reason}]", flush=True)
            self._keep_unplayed()              # the reply goes on after the rebuild (STALL_FOR), not cut
            self._teardown()
            replayed = False
            try:
                # Right after voice processing is torn down the output device can briefly report no valid format
                # (8 Oct: "-10875 IsFormatSampleRateAndChannelCountValid(outputHWFormat)" on going back to sleep,
                # and Mint was deaf until the watchdog noticed). Give it a moment and try again.
                for attempt in range(4):
                    try:
                        self._build()
                        self._start()
                        self._failed_rounds, self._retry_after, self.degraded = 0, 0.0, False
                        replayed = self._replay_kept(reason)
                        break
                    except Exception as error:
                        if attempt == 3:
                            raise
                        log.warning("audio restart attempt %d failed (%s); retrying", attempt + 1, error)
                        self._teardown()
                        time.sleep(0.4 * (attempt + 1))
            except Exception as error:
                log.error("audio restart failed: %s", error)
                print(f"  [audio: could not restart the microphone: {error}]", flush=True)
                if self._carry:
                    log.error("audio: Mint's reply could not be played (the audio engine would not start)")
                    print("  [audio: Mint's voice could not be played - the reply is on screen only]", flush=True)
                    was_speaking = True
                self._forget_kept()
                self._round_failed(error)
            finally:
                self._restarting = False
                self._restarted_at = time.monotonic()
            changed, self._changed_meanwhile = self._changed_meanwhile, ""
            if changed and self._started and self._setup_changed():
                self._schedule_restart(changed)
            if was_speaking and not replayed:
                self._maybe_idle()             # the reply was cut by this rebuild: the session must hear "idle"
            if self.on_reconfigure is not None:
                try:
                    self.on_reconfigure(self)
                except Exception:
                    log.exception("on_reconfigure failed")

    def _schedule_restart(self, reason: str, device_change: bool = False) -> None:
        """From any thread; several notifications in a burst make one check. A real device change (a mic plugged
        in) is "something changed": it ends the back-off and the given-up state and tries again. The check
        (_after_notice) comes after the engine's own settling time, so a notice posted while the engine was
        starting is looked at then instead of being dropped (it may have stopped it). A merely scheduled check
        blocks nothing (no _restart_pending): the reply and the watchdog go on until a rebuild really runs."""
        if device_change and not (self._closed or self.suspended or self.resting):
            self._failed_rounds, self._retry_after, self.degraded = 0, 0.0, False
        if device_change and self._restarting:
            self._changed_meanwhile = reason   # perhaps after this rebuild chose its devices: looked at when it ends
        if self._closed or self._notice_armed or self.suspended or self.resting or self._restarting:
            return
        if not self._may_retry():
            self._restart_after_play = reason  # backing off: kept, tried again after the next reply
            return
        self._notice_armed = True
        wait = max(0.5, self._settle_until - time.monotonic())
        timer = threading.Timer(wait, lambda: self._after_notice(reason))
        timer.daemon = True
        timer.start()

    def _speaking(self) -> bool:
        """Mint is talking and the speaker it talks through is still there: nothing automatic may cut it. Not
        for ever: if the completion handlers never came (the engine stopped mid-speech) the counters would stay
        set and the mic would never be looked after - SPEAK_GRACE past the end of the last chunk it is over."""
        if not (self.playing or self._pending):
            return False
        if self._output_gone():
            return False
        if not self._output_running():
            # The engine stopped under the reply (its own "configuration changed"): nothing is being played, so
            # nothing is cut by starting it again - the reply is kept and played then (_keep_unplayed).
            return False
        if self._speech_until and time.monotonic() > self._speech_until + SPEAK_GRACE:
            log.warning("audio: no playback for %.0f s past the last chunk: treating Mint as done speaking",
                        SPEAK_GRACE)
            with self._lock:
                self._pending = 0
            self._drop_speech()                # late completions must not report idle a second time
            self._maybe_idle()
            return False
        return True

    def _output_gone(self) -> bool:
        """The speaker the graph was built for has vanished (unplugged): the only reason to rebuild mid-speech."""
        built = self._built_for
        if not built or built[1] is None:
            return False
        try:
            return audio_devices.describe(built[1]) is None
        except Exception:
            return False

    def _setup_changed(self) -> bool:
        """Did the devices or the microphone's format really change since the graph was built?"""
        try:
            if self._built_for is not None and self._devices() != self._built_for:
                return True
            return self._rates_now() != self._built_rates
        except Exception:
            return True

    def _rates_now(self) -> tuple:
        """(microphone rate, speaker rate) as the engine reports them now; None where it can't say."""
        def rate(read):
            try:
                return float(read().sampleRate())
            except Exception:
                return None
        return (rate(lambda: self.mic.outputFormatForBus_(0)),
                rate(lambda: self.out_engine.outputNode().outputFormatForBus_(0)))

    def _engine_running(self) -> bool:
        try:
            return bool(self.engine.isRunning())
        except Exception:
            return False

    def _output_running(self) -> bool:
        """The engine that plays Mint's voice is running (with the plain mic it is a second engine)."""
        try:
            return bool(self.out_engine.isRunning())
        except Exception:
            return True                        # can't tell: as before (the grace period still ends it)

    def _resume_engine(self, why: str, decided_at: float | None = None) -> bool:
        """Start the stopped engine again with the graph it has (no new engine, no new devices, ~tens of ms). False:
        it would not start - the caller rebuilds."""
        with self._build_lock:
            if self._closed or self.suspended or self.resting or self._deferred:
                return True
            if decided_at is not None:
                # Decided before waiting for the build lock: a rebuild (or another start) that ran meanwhile has
                # already fixed it - stopping that fresh engine would churn and ignore MIN_GAP (6 Oct crash).
                if self._restarted_at > decided_at or self._restarting:
                    return True
                if self._started and self._engine_running() and time.monotonic() - self._last_tap < 1.0:
                    return True
            with self._schedule_lock():
                was_speaking = bool(self.playing or self._pending)
                self._keep_unplayed()          # (kept for the rebuild too, if this start fails)
                try:
                    self._teardown(keep_observers=True)
                    self._start()
                except Exception as error:
                    log.warning("audio: could not start the engine again (%s): %s", why, error)
                    return False
                self._restarted_at = time.monotonic()
                replayed = self._replay_kept(why)
        if was_speaking and not replayed:
            self._maybe_idle()                 # (the teardown dropped the idle timer of a reply just finished)
        log.info("audio: engine started again in place (%s)", why)
        return True

    def _after_notice(self, reason: str) -> None:
        """Timer: the engine posted "the audio setup changed". Rebuild only when it did, and not while Mint speaks."""
        decided = time.monotonic()
        self._notice_armed = False
        try:
            if self._closed or self.suspended or self.resting or self._restarting:
                return
            if self._setup_changed():
                if self._speaking():
                    self._restart_after_play = reason       # after the last word (_maybe_idle)
                    return
                self.restart(reason)
            elif not self._engine_running():
                if self._speaking():
                    self._restart_after_play = reason
                    return
                if not self._resume_engine(reason, decided):
                    self.restart(reason)
            else:
                log.info("audio: setup notice ignored, devices and format are as built (%s)", reason)
        finally:
            self._notice_armed = False

    def configure(self, echo: str | None = None, input_uid: str | None = None,
                  output_uid: str | None = None) -> None:
        """New settings from the user: apply them with a rebuild."""
        if echo is not None:
            self.echo_mode = echo
        if input_uid is not None:
            self.input_uid = input_uid
        if output_uid is not None:
            self.output_uid = output_uid
        self.restart("settings changed")

    def suspend(self, reason: str = "") -> None:
        """Let go of the microphone and speaker entirely (a call needs them)."""
        with self._build_lock, self._schedule_lock():     # (never between play()'s check and its scheduling)
            if self.suspended:
                return
            was_speaking = bool(self.playing or self._pending or self._carry)
            self.suspended = True
            self._forget_kept()                # a call has the speaker: the reply is not played after it
            self._drop_graph()                 # (a rest that ends later must rebuild)
        if was_speaking:
            self._maybe_idle()                 # (a call took the speaker mid-reply)
        log.info("audio suspended: %s", reason)

    def resume(self) -> None:
        with self._build_lock:
            if not self.suspended:
                return
            self.suspended = False
            if self.resting:
                return                         # the mic is off anyway: it starts when needed (wake)
        self.restart("microphone free again")

    def rest(self) -> None:
        """The mic is off (Mint paused) and nothing is playing: stop the engine. Running, voice processing cost
        ~15% of a core while listening to nothing (6 Oct). wake() brings it back - for the mic, or to speak.
        Only stopped: the graph, devices and notices stay, so waking is a start, not a rebuild (9 Dec: the
        rebuild on every reply to a hold-to-talk request cut the start of Mint's voice)."""
        with self._build_lock:
            if self.resting or self.suspended or self._closed or self._deferred or self.playing:
                return
            self.resting = True
            self._teardown(keep_observers=True)
            token = self._rest_token = object()
        timer = threading.Timer(REST_KEEP, self._release_rest, args=(token,))
        timer.daemon = True
        timer.start()
        log.info("audio resting: the microphone is off")

    def _drop_graph(self) -> None:
        """Under the build lock: let go of the stopped graph (the next start builds a new one). A stopped engine that
        is only kept still holds the microphone: earbuds connected later went into call mode for it (plain_mic)."""
        self._teardown()
        self._graph_dropped = True
        self._retire()
        self.engine = self.out_engine = self.player = self.mic = None
        self.bypassed = False

    def _release_rest(self, token) -> None:
        """Timer, REST_KEEP into a rest: a long rest is not the hold-to-talk cadence. Whether a stopped voice-
        processing engine still holds the microphone (or ducks others) can't be known without hardware, so the
        graph is let go as before and wake() builds a new one."""
        with self._build_lock:
            if self._closed or not self.resting or token is not self._rest_token or self._graph_dropped:
                return
            self._drop_graph()
        log.info("audio resting for a while: the stopped engine is let go")

    def _reusable(self) -> bool:
        """The stopped graph still fits: same devices, same mode."""
        try:
            return (getattr(self, "engine", None) is not None and not self._deferred
                    and not self._graph_dropped and self._observers
                    and self._built_for == self._devices()
                    and self._rates_now() == self._built_rates
                    and self._wants_echo_cancel() == self.echo_cancelled)
        except Exception:
            return False

    def wake(self) -> None:
        with self._build_lock:
            if not self.resting:
                return
            self.resting = False
            if self.suspended:
                return
            decided = time.monotonic()
            reuse = self._reusable()
        if reuse and self._resume_engine("the microphone is on again, or Mint speaks", decided):
            if self.on_reconfigure is not None:
                try:
                    self.on_reconfigure(self)
                except Exception:
                    log.exception("on_reconfigure failed")
            return
        self.restart("the microphone is on again, or Mint speaks")

    # --- capture ---------------------------------------------------------------

    def _tap(self, buffer, when) -> None:
        """Audio thread: convert to 16 kHz 16-bit mono and hand to the loop."""
        self._last_tap = time.monotonic()
        self._silent_strikes = 0
        if self.muted or self._loop is None or self._mic_queue is None:
            return
        frames = buffer.frameLength()
        if frames == 0:
            return
        samples = np.frombuffer(buffer.floatChannelData()[0].as_buffer(frames), dtype=np.float32)
        if self.echo_cancelled:
            self._quiet_bypass(float(np.sqrt(np.dot(samples, samples) / frames)), self._last_tap)
        mono16k = _resample(samples, self.in_rate, config.SEND_SAMPLE_RATE)
        pcm = (np.clip(mono16k, -1, 1) * 32767).astype(np.int16).tobytes()
        self._loop.call_soon_threadsafe(self._offer, pcm)

    # --- quiet bypass (QUIET_FOR) ----------------------------------------------------

    def _may_bypass(self) -> bool:
        """Only while Mint just waits for the wake word, with voice processing up and nothing to cancel."""
        return (self.idle_ok and self.echo_cancelled and self._started and not self.playing and not self._pending
                and not self._restarting and not self._switching and not self.conversation and not self._closed)

    def _quiet_bypass(self, level: float, now: float) -> None:
        """Audio thread, per buffer: bypass the voice-processing DSP after QUIET_FOR of quiet while idle; bring it
        back at the first buffer with sound, or as soon as Mint is no longer idle."""
        if not self._may_bypass():
            if self.bypassed:
                self._set_bypass(False, now, "busy")
            self._quiet_since = None
            return
        if now - self._bypass_changed < BYPASS_SETTLE:
            return                             # in between the two modes: neither floor learns from it
        if self.bypassed:
            # The raw capsule is quieter than the processed mic (no gain): its floor starts at the processed one
            # and drops to the room's at once - never at a first buffer that is already speech.
            start = (self._floor_proc or QUIET_MIN) if self._floor_raw is None else self._floor_raw
            floor = self._floor_raw = min(level, start * 1.005 + 1e-7)
            if level > max(SOUND_MIN, SOUND_TIMES * floor):
                self._set_bypass(False, now, "sound")
            return
        # The processed floor starts low and rises slowly to a steady noise (a fan: ~25 s), so a room that is loud
        # from the start (a video) is never taken for quiet.
        start = QUIET_MIN / QUIET_TIMES if self._floor_proc is None else self._floor_proc
        floor = self._floor_proc = min(level, start * 1.005 + 1e-7)
        if level < min(QUIET_MAX, max(QUIET_MIN, QUIET_TIMES * floor)):
            if self._quiet_since is None:
                self._quiet_since = now
            elif now - self._quiet_since >= QUIET_FOR:
                self._set_bypass(True, now, "quiet")
        else:
            self._quiet_since = None

    def process_now(self, why: str = "") -> None:
        """Any thread: Mint is more than waiting for the wake word - the DSP back now, not at the next buffer."""
        self.idle_ok = False
        if self.bypassed:
            self._set_bypass(False, why=why)

    def _set_bypass(self, on: bool, now: float | None = None, why: str = "") -> bool:
        """Any thread, never waits: a rebuild under way (it holds the build lock) makes a fresh, processing unit."""
        if not self._build_lock.acquire(blocking=False):
            return False
        try:
            if on == self.bypassed or (on and not self._may_bypass()):
                return False
            self.mic.setVoiceProcessingBypassed_(on)
            self.bypassed = on
            self._bypass_changed = time.monotonic() if now is None else now
            self._quiet_since = None
            if on:
                self.bypass_count += 1
                self._floor_raw = None         # learnt again from this quiet spell (from the processed floor)
            else:
                self.unbypassed_at = self._bypass_changed
            log.debug("voice processing %s (%s)", "bypassed" if on else "back", why)
            return True
        except Exception as error:
            log.debug("voice processing bypass %s failed: %s", on, error)
            if on:
                self._bypass_changed = time.monotonic() + 60.0   # a unit that refuses: ask again in a minute
                self._quiet_since = None
            else:
                # Stuck bypassed would leave Mint unprocessed (and its echo uncancelled): a fresh unit processes.
                threading.Thread(target=self._schedule_restart, args=("voice processing stuck bypassed",),
                                 daemon=True).start()
            return False
        finally:
            self._build_lock.release()

    def _offer(self, pcm: bytes) -> None:
        try:
            self._mic_queue.put_nowait(pcm)
        except asyncio.QueueFull:
            pass

    async def listen(self, handler) -> None:
        self._loop = asyncio.get_running_loop()
        self._mic_queue = asyncio.Queue(maxsize=200)
        self._start()
        while True:
            try:
                pcm = await asyncio.wait_for(self._mic_queue.get(), timeout=2.0)
            except asyncio.TimeoutError:
                # Watchdog: a running engine delivers audio every 0.1 s. Silence
                # for seconds means it stopped under us; bring it back.
                if self.resting or self._restarting or time.monotonic() - self._restarted_at < 6.0:
                    # (a rebuild right after another one tore down an audio unit macOS still had a callback
                    # queued for: SIGSEGV in AVAudioIOUnit::_GetHWFormat, 6 Oct)
                    continue
                if not self._may_retry():
                    continue                   # backing off, or given up (degraded): the watchdog stays quiet
                if (self._started and not self.suspended and time.monotonic() - self._last_tap > 3.0):
                    if self._speaking():
                        continue               # never cut Mint's voice for a quiet mic: looked at after the last word
                    self._silent_strikes += 1
                    if self._silent_strikes < SILENT_STRIKES and await asyncio.to_thread(
                            self._resume_engine, "the microphone went silent", time.monotonic()):
                        self._last_tap = time.monotonic()
                        continue               # started again in place: a rebuild only if that did not help
                    self._silent_strikes = 0
                    await asyncio.to_thread(self.restart, "the microphone went silent")
                elif not self._started and not self.suspended:
                    await asyncio.to_thread(self.restart, "the microphone was not running")
                continue
            await handler(pcm)

    # --- playback ----------------------------------------------------------------

    def _finished_one(self, gen: int | None = None) -> None:
        """Completion of one scheduled buffer (audio thread)."""
        with self._lock:
            if gen is not None and gen != self._speech_gen:
                return                         # from audio that was dropped (flush, teardown, timeout)
            self._pending = max(0, self._pending - 1)
            idle = self._pending == 0
            if self._unplayed:
                self._unplayed.popleft()       # (a player finishes its buffers in order)
            self._progress_at = time.monotonic()
            self._stall_tries = 0              # it plays
            if not self._played_since_start and self._speech_restarts:
                self._speech_restarts = list(self._speech_restarts)[:-1]   # that start helped: not counted
            self._played_since_start = True
        self._follow_loudness()
        if idle:
            # A short grace period, so gaps between streamed chunks are not idle.
            if self._idle_timer:
                self._idle_timer.cancel()
            self._idle_timer = threading.Timer(0.35, self._maybe_idle)
            self._idle_timer.start()

    def _maybe_idle(self) -> None:
        with self._lock:
            if self._pending:
                return
        self.playing = False
        self._speech_until = 0.0
        self._rest_output_later()
        if self._restart_after_play:
            reason, self._restart_after_play = self._restart_after_play, ""
            self._schedule_restart(reason)      # (looked at again: it may not be needed any more)
        if self._relax_after_play:
            self._relax_after_play = False
            if not self.conversation:
                self._switch_later("Mint is asleep: plain microphone")
        if self._on_idle is not None and self._loop is not None:
            self._loop.call_soon_threadsafe(self._on_idle)

    # The speaker side, with the plain microphone (two engines): running, it plays silence to the speaker all the
    # time - the Mac is kept from idle sleep and coreaudiod works for nothing (12 Oct, battery). So it pauses
    # after OUT_IDLE with nothing to say, and starts again (a few ms) before the next sound. With echo
    # cancellation it is one engine with the microphone and keeps running.

    def _output_lock(self):
        lock = getattr(self, "_out_lock", None)
        if lock is None:
            lock = self._out_lock = threading.Lock()
        return lock

    def _ensure_output(self) -> bool:
        if self.out_engine is self.engine:
            return self.out_engine is not None
        with self._output_lock():
            out, player = self.out_engine, self.player      # (a call may let go of them meanwhile, _drop_graph)
            if out is None or player is None:
                return False
            if out.isRunning():
                return True
            ok, error = out.startAndReturnError_(None)
            if not ok:
                log.warning("the speaker did not start: %s", error)
                return False
            if self.out_engine is not out:
                out.stop()
                return False
            player.play()
            self._played_since_start = False
            return True

    def _rest_output_later(self) -> None:
        if getattr(self, "out_engine", None) is None or self.out_engine is self.engine:
            return
        timer = threading.Timer(OUT_IDLE, self._rest_output)
        timer.daemon = True
        timer.start()

    def _rest_output(self) -> None:
        if self._closed or not self._started or self.out_engine is self.engine or self.playing:
            return
        if time.monotonic() - getattr(self, "_out_wanted", 0.0) < OUT_IDLE:
            return                             # something was just played: the next idle schedules it again
        with self._lock:
            if self._pending:
                return
        with self._output_lock():
            out = self.out_engine
            if out is not None and out.isRunning() and not self.playing:
                out.pause()

    async def play(self, in_queue: asyncio.Queue, on_idle=None, on_chunk=None) -> None:
        self._loop = asyncio.get_running_loop()
        self._on_idle = on_idle
        self._start()
        while True:
            chunk = await in_queue.get()
            flushes = self._flushes
            if self.resting:
                await asyncio.to_thread(self.wake)     # the mic is off but Mint has something to say
            waited = 0.0
            while (self._restarting or self._switching) and not self.suspended \
                    and waited < 4.0:
                await asyncio.sleep(0.05)      # a rebuild (e.g. echo cancellation coming up): the reply waits
                waited += 0.05
            if (self._started and not self.suspended and not self.resting and not self._restarting
                    and time.monotonic() - self._restarted_at >= RESUME_GAP and self._shared_engine_stopped()
                    and self._may_restart_for_speech()):
                # The engine stopped (its own "configuration changed", often just after a rebuild): started again
                # before this chunk, with what was already scheduled kept and played first. (Not in the first
                # moment after a start: the stuck check, STALL_FOR, looks after that one.)
                log.warning("audio: the audio engine had stopped as Mint speaks: starting it again")
                noted, started = len(self._speech_restarts), self._restarted_at
                if not await asyncio.to_thread(self._resume_engine, "it had stopped as Mint speaks",
                                               time.monotonic()):
                    await asyncio.to_thread(self.restart, "it had stopped as Mint speaks")
                if self._restarted_at != started and len(self._speech_restarts) == noted:
                    self._note_speech_restart()    # (started, nothing replayed: counted here; did nothing: not)
            if self.suspended or not self._started:
                if not self.suspended:
                    self._dropped_chunk()
                continue                       # a call has the speaker; say nothing
            if self._flushes != flushes:
                continue                       # the user cut in while this chunk waited
            self._out_wanted = time.monotonic()     # (a pending _rest_output now leaves it alone)
            if self.bypassed:
                self._set_bypass(False, why="Mint speaks")   # the echo canceller hears Mint from the first word
            if not self._ensure_output():
                self._dropped_chunk()
                continue
            # A start or rebuild on another thread swaps the player and replays what was kept: never schedule in
            # the middle of it (the chunk would go to a torn-down player, or play before the kept ones).
            lock = self._schedule_lock()
            while not lock.acquire(blocking=False):
                await asyncio.sleep(0.02)
            try:
                if self._flushes != flushes or self.suspended or not self._started:
                    continue
                if not self._schedule(chunk):
                    continue
            finally:
                lock.release()
            if on_chunk is not None:
                on_chunk(chunk)

    def _shared_engine_stopped(self) -> bool:
        """Echo cancellation (one engine for the mic and Mint's voice) and that engine is not running."""
        try:
            return self.out_engine is self.engine and not self.engine.isRunning()
        except Exception:
            return False

    def _dropped_chunk(self) -> None:
        """Mint's voice arrived but there is nothing to play it on (the engine is not running): said, not silent
        (at most every 30 s)."""
        now = time.monotonic()
        if now - getattr(self, "_drop_told_at", -1e9) < 30.0:
            return
        self._drop_told_at = now
        log.warning("audio: Mint's voice could not be played: the audio engine is not running")
        print("  [audio: Mint's voice could not be played - the reply is on screen only]", flush=True)

    def _schedule(self, chunk: bytes) -> bool:
        """Schedule one chunk of Mint's voice (24 kHz 16-bit mono) on the player; the caller holds the schedule
        lock. Kept in _unplayed until it has played, for _keep_unplayed. False: nothing to play it on (a call has
        the speaker, closed, or not started) - nothing is kept for later either."""
        player = self.player
        if self.suspended or self._closed or not self._started or player is None:
            return False
        samples = np.frombuffer(chunk, dtype=np.int16).astype(np.float32) / 32768
        if samples.size == 0:
            return False
        gain = loudness.gain()
        self._set_volume(gain)
        if self.silent:
            samples[:] = 0                     # still played, so the timing (playing, idle) stays the same
        elif gain > 1:
            samples = loudness.boosted(samples, gain)          # (a player goes up to 1)
        buffer = A.AVAudioPCMBuffer.alloc().initWithPCMFormat_frameCapacity_(self.play_format, samples.size)
        buffer.setFrameLength_(samples.size)
        np.frombuffer(buffer.floatChannelData()[0].as_buffer(samples.size), dtype=np.float32)[:] = samples
        now = time.monotonic()
        with self._lock:
            if not self._pending:
                self._progress_at = now        # (the stuck check counts from the first chunk of a stretch)
            self._pending += 1
            gen = self._speech_gen             # (with the count: a flush between the two would orphan it)
            if self._unplayed is None:
                self._unplayed = collections.deque()
            self._unplayed.append(chunk)
        self.playing = True
        self._speech_until = max(self._speech_until, now) + samples.size / config.RECEIVE_SAMPLE_RATE
        player.scheduleBuffer_completionHandler_(buffer, lambda: self._finished_one(gen))
        self._arm_stall_check()
        return True

    # --- stuck playback (STALL_FOR) ---------------------------------------------------------------------------

    def _arm_stall_check(self) -> None:
        """One timer at a time, and only while Mint's voice is queued (none at idle)."""
        if self._stall_armed or self._closed:
            return
        self._stall_armed = True
        timer = threading.Timer(STALL_FOR, self._stall_check)
        timer.daemon = True
        timer.start()

    def _stall_check(self) -> None:
        """Timer: is Mint's voice playing? Queued audio and no buffer finished for STALL_FOR (plus the length of the
        chunk at the head of the queue) means it is not - the engine stopped, or the player is not rendering."""
        self._stall_armed = False
        if self._closed or self.suspended or self.resting:
            return
        with self._lock:
            if not self._pending:
                return                         # done: no timer until the next reply
            head = len(self._unplayed[0]) / 2 / config.RECEIVE_SAMPLE_RATE if self._unplayed else 0.0
            stuck_for = time.monotonic() - self._progress_at
        limit = STALL_FOR + head
        if not self._played_since_start:
            limit = max(limit, FIRST_BUFFER_FOR)   # the first buffer after a start: the device may be waking
        if self._restarting or self._switching or stuck_for < limit:
            self._arm_stall_check()
            return
        self._recover_speech(stuck_for)

    def _recover_speech(self, stuck_for: float) -> None:
        """Mint's voice is stuck: start the engine again (rebuild if that fails), playing what was not played. After
        STALL_TRIES the reply is given up - in the log and the console, and the session hears "idle"."""
        with self._build_lock:
            if self._closed or self.suspended or self.resting or self._deferred:
                return
            with self._lock:
                if not self._pending:
                    return
                self._progress_at = time.monotonic()
            running = self._output_running()
            self._stall_tries += 1
            if self._stall_tries > STALL_TRIES or not self._may_restart_for_speech():
                self._stall_tries = 0
                self._give_up_reply(f"stuck for {stuck_for:.0f} s, started again {STALL_TRIES} times")
                return
            log.warning("audio: Mint's voice is stuck (nothing played for %.1f s, the engine %s): starting it again",
                        stuck_for, "running" if running else "stopped")
        why = "Mint's voice was stuck"
        if not self._resume_engine(why):
            self.restart(why)

    def set_silent(self, on: bool) -> None:
        self.silent = on

    def duck(self, on: bool) -> None:
        """Turn Mint's voice down while it is not yet sure the voice cutting
        in is the user's (the voice lock needs ~1 s); back up if it is not."""
        player = self.player if not self._deferred else None
        if player is None:                     # (or let go of: a call, a long rest)
            return
        self._ducked = on
        self._set_volume(loudness.gain())

    def _set_volume(self, gain: float) -> None:
        """Heard at once, also in what is queued already (what is louder than 1 is in the samples: _schedule)."""
        with self._volume_lock:                # (three threads come here: the session's, the loop's and voice-loudness)
            volume = min(gain, 1.0) * (0.25 if self._ducked else 1.0)
            player = getattr(self, "player", None)
            if player is not None and volume != self._volume:
                self._volume = volume
                player.setVolume_(volume)

    def _follow_loudness(self) -> None:
        """While Mint speaks, somebody may move its slider in Mint Sound or Settings (another process): one look at the file's
        date every LOUDNESS_LOOK s. On a thread of its own: this is the player's completion, which a rebuild waits for with the
        build lock held, and a changed setting runs its listeners (the microphone's needs that lock)."""
        now = time.monotonic()
        if self._loudness_looks or now - self._loudness_at < LOUDNESS_LOOK:
            return
        self._loudness_at, self._loudness_looks = now, True
        threading.Thread(target=self._look_at_loudness, daemon=True, name="voice-loudness").start()

    def _look_at_loudness(self) -> None:
        try:
            prefs.check_file()
            self._set_volume(loudness.gain())
        except Exception:
            log.debug("audio: the loudness couldn't be followed", exc_info=True)
        finally:
            self._loudness_looks = False

    def flush(self) -> None:
        """Stop speaking now: drop everything scheduled (the user cut in)."""
        was_speaking = bool(self.playing or self._pending or self._carry)
        self._flushes += 1
        self._forget_kept()
        with self._lock:
            self._pending = 0
        out, player = getattr(self, "out_engine", None), getattr(self, "player", None)
        if self._started and player is not None:
            player.stop()
            if out is not None and out.isRunning():    # (paused while idle: it starts again with the next sound)
                player.play()
        self.playing = False
        self._speech_until = 0.0
        self._drop_speech()
        # The stopped buffers' completions are stale now, so nothing else would say "idle": do it once, here (the
        # session reopens the mic, resets the wake model and the state - also the rebuild that waited for the last
        # word runs now, see _maybe_idle). Only if something was speaking: a flush with nothing playing (a stop,
        # a new session) must not unmute a half-duplex mic or open a follow-up window.
        if was_speaking:
            self._maybe_idle()
        elif self._restart_after_play:
            reason, self._restart_after_play = self._restart_after_play, ""
            self._schedule_restart(reason)

    def close(self) -> None:
        with self._build_lock, self._schedule_lock():
            self._closed = True
            if self._unwatch is not None:
                self._unwatch()
            self._forget_kept()
            self._teardown()
