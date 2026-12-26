# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Meetings in Mint Lite: detect a call, offer (or auto-record), record, show the small recorder pill, hand the notes to a
one-shot worker. The same rules the full Mint's session used (meetings.py: NEVER_MEETING, CHAT_APPS, browser tabs, the
auto-stop grace) - this only moves where they run.

Nothing here imports the transcription, speaker or Gemini stacks: meetings.py is light at import, and the notes are written
by a worker process (`python -m ... meetings process <folder>`) that Lite only starts.

Detection is one cheap CoreAudio look (audio_devices.mic_users: a few property reads, no subprocess) every 3 s while someone
is at the Mac and every 15 s while the display sleeps or the screen is locked; when the user comes back it looks at once
(powerstate.nap). Browser tabs are read (osascript, cached 4 s) only when a browser holds the mic.
"""

from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger("mint.lite.meetings")

POLL = 3.0
POLL_AWAY = 15.0
GONE_AFTER = 15.0              # a call off the mic this long is over (a flickering mic is one call): the offer
                               # goes and a recording of the call stops
OFFER_EVERY = 1800.0           # the spoken/typed offer is not repeated within this
DONE_SHOW = 12.0
RESUME_EVERY = 6 * 3600.0       # unfinished meetings are looked at this often (and at start and on wake)
IDLE_CHECK = 60.0              # with a mic listener: the slow safety net while nobody has the microphone
PROBLEM_SHOW = 4.0             # how long a minor problem (the notes worker's) stays in the pill
PROBLEM_STICKY_MAX = 600.0     # a recording that did not start stays (Try again / Dismiss) until clicked, the call ends, or this long


_UNSET = object()


class Detector:
    """One poll of the meeting check -> offers. All inputs are parameters so a test can drive it with a fake clock."""

    def __init__(self, on_offer=None, users=None, caller=None, outputs=None, prefs_get=None, clock=time.monotonic,
                 away=None, meetings=None, start=None, needs=None, on_needs=None) -> None:
        if meetings is None:
            from mint.tools import meetings as meetings_module
            meetings = meetings_module
        self.m = meetings
        self.on_offer = on_offer or (lambda app: None)
        self.needs = needs or needs_now
        self.needs_for_sure = needs or (lambda: needs_now(ask=True))      # (asks the user's plan: at most 3 s, on this thread)
        self.on_needs = on_needs or (lambda: None)      # a call Mint can't record: nothing to write it down with
        self.users_seen = False
        self.users = users or self._users
        self.caller = caller or self._caller
        self.outputs = outputs
        self.prefs_get = prefs_get or self._prefs
        self.clock = clock
        self.away = away or self._away
        self.start = start or self._start_recording
        self.state = {"key": "", "since": 0.0, "offered": False, "gone": 0.0, "family": "", "hidden": False}
        self.blocked = ""                     # the call (its key) that came while Mint had nothing to write it down with
        self.holding = False                  # the tracked call's app still holds the microphone
        self.last_offer = -1e9
        self.offers: list[str] = []

    # --- the real inputs ----------------------------------------------------------------------------------------------

    @staticmethod
    def _users() -> list[dict]:
        from mint.voice import devices as audio_devices
        return audio_devices.mic_users()

    def _caller(self, users: list[dict]):
        try:
            from mint.voice import devices as audio_devices
            outputs = audio_devices.output_bundles()
        except Exception:
            outputs = set()
        return self.m.meeting_caller(users, outputs=outputs, keep=self.state["key"])

    @staticmethod
    def _prefs(key: str):
        from mint.core import prefs
        return prefs.get(key)

    @staticmethod
    def _away() -> bool:
        try:
            from mint.core import powerstate
            return bool(powerstate.away())
        except Exception:
            return False

    def _start_recording(self) -> None:
        def go():
            try:
                print(f"  {time.strftime('%H:%M:%S')} [meeting auto-record] {self.m.start()}", flush=True)
            except Exception:
                log.warning("auto-record failed", exc_info=True)
        threading.Thread(target=go, daemon=True, name="meeting-auto-record").start()

    # --- one poll -----------------------------------------------------------------------------------------------------------

    def step(self) -> float:
        """Look once. -> seconds until the next look."""
        now = self.clock()
        if not self.prefs_get("share_mic"):
            self.users_seen, self.holding = False, False          # (with call sharing off nothing new is offered, but a call being tracked
            self.watch(None, now, app_gone_known=False)     # still ends: its offer must not stay up)
            return POLL_AWAY
        try:
            users = self.users()
        except Exception:
            return POLL
        self.users_seen = bool(users)
        self.holding = self.holds_mic(users)
        meeting = None
        if users or ":" in self.state["key"]:       # (a muted browser call: the mic is let go, its tab and sound are not)
            try:
                meeting = self.caller(users)
            except Exception:
                log.info("meeting check failed", exc_info=True)
        app = self.watch(meeting, now)
        if self.blocked != self.state["key"]:
            self.blocked = ""                         # that call is over
        elif self.blocked and not app and meeting is not None and not self.needs():
            app = self.label(meeting)                 # set up during the call: offered (or recorded) now
        if app:
            self.offer(app, now)
        return POLL_AWAY if self.away() else POLL

    def family(self, user: dict) -> str:
        """The app a mic-holding process belongs to: a browser's helpers are the browser."""
        bundle = str(user.get("bundle") or "")
        try:
            return str(self.m.browser_bundle(bundle) or bundle).lower()
        except Exception:
            return bundle.lower()

    def block(self) -> None:
        """This call can't be recorded: said (once, on_needs), and looked at again while it is on."""
        self.blocked = self.state["key"]
        self.on_needs()

    def holds_mic(self, users) -> bool:
        family = self.state["family"]
        return bool(family) and any(self.family(u) == family for u in users or ())

    def busy(self) -> bool:
        """Somebody holds the microphone, or a call is being tracked: the 3 s look; else Lite may sleep on mic events."""
        return self.users_seen or bool(self.state["key"])

    def watch(self, meeting: dict | None, now: float, app_gone_known: bool = True) -> str:
        """-> the app to offer once a meeting has held the mic for MEETING_DEBOUNCE seconds (once per call), else ""."""
        state = self.state
        if meeting is None:
            if state["key"]:
                state["gone"] = state["gone"] or now
                if now - state["gone"] >= GONE_AFTER:
                    if self.holding:
                        # Still on the mic, just quiet (a Slack huddle nobody speaks in): the offer is put away, the
                        # call is not over - not ended, not forgotten, so it is not offered or auto-started again.
                        if not state["hidden"]:
                            state.update(hidden=True)
                            self.m.call_ended(app_gone=False)
                        return ""
                    state.update(key="", since=0.0, offered=False, gone=0.0, family="", hidden=False)
                    self.m.call_ended(app_gone=app_gone_known)   # (call sharing off: the app may still be on)
            return ""
        state["gone"] = 0.0
        if state["key"] != meeting["key"]:
            state.update(key=meeting["key"], since=now, offered=False, hidden=False)
        state["family"] = self.family(meeting.get("user") or {})
        if state["hidden"]:
            state["hidden"] = False                   # the same call went on: it is on again (no new offer, no auto-start)
            self.m.call_started(self.label(meeting))
        if state["offered"] or now - state["since"] < self.m.MEETING_DEBOUNCE:
            return ""
        state["offered"] = True
        return self.label(meeting)

    def forget(self) -> None:
        """No call is being followed any more: its offer goes."""
        if self.state["key"]:
            self.m.call_ended(app_gone=False)
        self.state.update(key="", since=0.0, offered=False, gone=0.0, family="", hidden=False)
        self.users_seen = self.holding = False
        self.blocked = ""

    def label(self, meeting: dict) -> str:
        user = meeting.get("user") or {}
        if self.m.is_native_call_app(str(user.get("bundle") or "")):
            return str(user.get("name") or user.get("bundle") or "Call")
        return str(meeting["name"])

    def rule_for(self, app: str, audit: bool = True) -> str:
        """"auto", "ask" or "never" for this call: the user's rule for the app or site and the calendar event's rules
        (meeting_rules.py), else the two old switches (meeting_auto_record, meeting_offer). Logged."""
        legacy = ("auto" if self.prefs_get("meeting_auto_record") else
                  "ask" if self.prefs_get("meeting_offer") is not False else "never")
        try:
            from mint.tools import meeting_rules
            if meeting_rules.is_ignored(app):
                return "never"                   # the user said this app is not a meeting
            key = meeting_rules.key_for(app, None)
            event = None
            if legacy == "auto" or (self.prefs_get("meeting_rules") or {}).get(key) or \
                    self.prefs_get("meeting_event_rules"):
                try:
                    from mint.tools import meeting_context
                    event = meeting_context.event_now()
                except Exception:
                    pass
            if not ((self.prefs_get("meeting_rules") or {}).get(key) or self.prefs_get("meeting_event_rules")):
                external = bool(event and event.get("external")) and self.prefs_get("meeting_external_ask") is not False
                return "ask" if legacy == "auto" and external else legacy
            mode = meeting_rules.decide(key, event)
            if audit:
                meeting_rules.audit({"auto": "auto_started", "never": "skipped"}.get(mode, "offered"), key, app, mode)
            return mode
        except Exception:
            log.info("meeting rule", exc_info=True)
            return "ask" if legacy == "auto" else legacy      # unsure: ask rather than record by itself

    def offer(self, app: str, now: float) -> None:
        """A meeting has held the mic for a while: the pill offers to record (Settings turns the offer off) - or, with
        meeting_auto_record, recording simply starts."""
        self.m.call_started(app)
        self.blocked = ""                       # (also when it is being recorded: once stopped by hand, it stays stopped)
        if self.m.is_recording() or self.m.phase():
            return
        try:
            from mint.app import lite_client
            if lite_client.mint_recording():
                return                          # the full Mint's own recorder is running: no second recording over it
        except Exception:
            pass
        if self.needs_for_sure():
            if self.rule_for(app, audit=False) != "never":      # (nothing for the recording log: it is not recorded)
                self.block()
            return
        mode = self.rule_for(app)
        if mode == "auto":
            self.offers.append(f"auto:{app}")
            self.start()
            return
        if mode == "never":
            return
        if now - self.last_offer < OFFER_EVERY:
            return
        self.last_offer = now
        self.offers.append(app)
        self.on_offer(app)


def needs_now(ask: bool = False) -> str:
    """What has to be set up before a call can be recorded (meeting_needs.py); "" when nothing."""
    from mint.tools import meeting_needs
    return meeting_needs.missing(fresh=ask, ask=ask)


def problem_shown(m, now: float, problem) -> bool:
    """A problem is (text, at) - shown PROBLEM_SHOW seconds - or (text, at, call_since, True): a recording that did not
    start. That one stays, with Try again and Dismiss, until it is clicked away, the call it was for has ended, or
    PROBLEM_STICKY_MAX seconds went by (a failed auto-record used to flash by in 4 s, in the middle of a call)."""
    text, at = problem[0], problem[1]
    if len(problem) > 3 and problem[3]:
        if now - at > PROBLEM_STICKY_MAX:
            return False
        since = problem[2]
        if since is not None:
            try:
                call = m.on_call() or {}
            except Exception:
                call = {}
            return call.get("since") == since
        return True
    return now - at < PROBLEM_SHOW


def pill_state(m, now: float, dismissed_call=None, done_dismissed: str = "", offer_on: bool = True,
               problem=None, copilot=None, writing_hidden=frozenset(), needs: str = "") -> dict | None:
    """What the pill shows, from the meeting state (meetings.py): the same order of importance as the island's capsule.
    None: nothing (also a recording the user hid - it goes on)."""
    phase = m.phase()
    if phase:
        view = m.recorder_view()
        if phase == "recording" and view == "hidden":
            return None
        return {"mode": phase, "view": view if phase == "recording" else "full", "title": m.current_title(),
                "elapsed": m.elapsed(), **_copilot_keys(copilot)}
    if problem and problem_shown(m, now, problem):
        return {"mode": "problem", "text": problem[0], "sticky": len(problem) > 3 and bool(problem[3])}
    if needs and m.on_call():
        return {"mode": "needs", "kind": needs}
    working = m.processing()
    if working and not set(working) <= set(writing_hidden):     # × on "Writing notes…" hides it; the notes go on
        return {"mode": "writing", "what": next(iter(working.values()), "")}
    ready = m.last_ready()
    if ready and ready.get("folder") and ready.get("folder") != done_dismissed and now - float(ready.get("at") or 0) < DONE_SHOW:
        return {"mode": "done", "title": ready.get("title") or "", "folder": ready["folder"], "at": ready.get("at")}
    if needs:                                  # Record was pressed with no call on: after an earlier meeting's notes
        return {"mode": "needs", "kind": needs}
    call = m.on_call()
    if call and call.get("since") != dismissed_call and offer_on:
        return {"mode": "offer", "app": call.get("app") or "", "since": call.get("since"), **_copilot_keys(copilot)}
    return None


def _copilot_keys(copilot) -> dict:
    """`copilot` is None (the feature is off in Settings: no button) or whether Copilot is running on this call."""
    return {} if copilot is None else {"copilot_button": True, "copilot": bool(copilot)}


def sweep_copilot() -> bool:
    """At Lite's start: if a Copilot worker left a scratch recording behind (it was killed), stop and delete it - in a
    one-shot process, so Lite imports nothing for it (and does nothing when there is nothing to find)."""
    try:
        import os
        import subprocess
        import sys
        folder = os.environ.get("TMPDIR") or "/tmp"
        if not any(name.startswith("mint-copilot-") for name in os.listdir(folder)):
            return False
        subprocess.Popen([sys.executable, "-m", "mint.tools.copilot_scratch"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                         env=dict(os.environ, PYTHONPATH=os.pathsep.join(p for p in sys.path if p)))
        return True
    except Exception:
        log.debug("copilot sweep", exc_info=True)
        return False


class Service:
    """Mint Lite's meetings: the detector thread, the pill, and the answers for lite.sock."""

    def __init__(self, meetings=None, prefs_get=None, detector=None, watcher=_UNSET) -> None:
        if meetings is None:
            from mint.tools import meetings as meetings_module
            meetings = meetings_module
        self.m = meetings
        self.prefs_get = prefs_get or Detector._prefs
        self.pill = None
        self.item = None
        self.dismissed_call = None
        self.done_dismissed = ""
        self.writing_hidden: set[str] = set()                  # meetings whose "Writing notes…" the user hid
        self.mic, self.video = True, False
        self.problem: tuple[str, float] | None = None
        self.needs_note: tuple | None = None                   # (the call's since, asked for by hand, at): "can't record yet" is up
        self._make = threading.Lock()
        self.detector = detector or Detector(on_offer=lambda app: self.refresh(), meetings=meetings,
                                             start=lambda: self.record(by_hand=False), on_needs=self.say_needs)
        self.stopped = threading.Event()
        self.thread: threading.Thread | None = None
        self.resting = False                                   # switched off (rest), not quitting
        self._hooked = False                                   # the pill hears of changes
        self._timer: threading.Timer | None = None             # the next look at unfinished meetings
        self._own_watcher = watcher is _UNSET
        self.watcher = None if watcher is _UNSET else watcher

    # --- life ---------------------------------------------------------------------------------------------------------------

    def start(self) -> None:
        if self.thread is not None:                            # (switched off and on again: a loop of its own)
            self.stopped = threading.Event()
        self.resting = False
        sweep_copilot()                                        # a killed Copilot worker may have left a recorder
        self.m.LITE = True
        if not self._hooked:
            self._hooked = True
            self.m.on_change(self.refresh)
        self.check_recorder()
        if self._own_watcher and self.watcher is None:
            try:
                from mint.voice import mic_events
                watcher = mic_events.Watcher()
                self.watcher = watcher if watcher.install() else None      # no listener: the 3 s look, as before
            except Exception:
                log.info("no microphone listener", exc_info=True)
                self.watcher = None
        self.thread = threading.Thread(target=self._loop, daemon=True, name="lite-meetings")
        self.thread.start()
        self.schedule_resume(20.0)                             # meetings a crash or a quit left unfinished

    def check_recorder(self) -> bool:
        """At start: is MintRecorder there? One line in lite.log now, so a missing recorder shows early and not in the
        middle of the first call (it was found only when a Google Meet auto-record failed)."""
        try:
            found = self.m.recorder_path()
        except Exception:
            found = None
        if found is None:
            message = ("the meeting recorder (MintRecorder) was not found in Hey Mint.app or next to this code; "
                       "meetings cannot be recorded until it is (reinstall or update Hey Mint)")
            log.warning(message)
            print(f"  [meetings] {message}", flush=True)
        return found is not None

    def _resume(self) -> None:
        if not self.stopped.is_set():
            try:
                self.m.resume_pending()
            except Exception:
                log.warning("resuming meetings", exc_info=True)

    def schedule_resume(self, delay: float) -> None:
        def tick() -> None:
            self._resume()
            if self._timer is timer and not self.stopped.is_set():
                self.schedule_resume(RESUME_EVERY)
        timer = self._timer = threading.Timer(delay, tick)
        timer.daemon = True
        timer.start()

    def on_wake(self) -> None:
        """The Mac woke: a meeting may have been left unfinished while it slept (Lite was killed, a worker died)."""
        timer = threading.Timer(30.0, self._resume)
        timer.daemon = True
        timer.start()

    def nap(self, seconds: float, generation: int) -> None:
        from mint.core import powerstate
        powerstate.nap(seconds, generation)                    # ends early when the user is back (or goes away)

    def _loop(self) -> None:
        from mint.core import powerstate
        stopped = self.stopped
        while not stopped.is_set():
            generation = powerstate.generation()               # read BEFORE the look: a wake during it ends the nap at once
            try:
                delay = self.detector.step()
            except Exception:
                log.warning("meeting detector", exc_info=True)
                delay = POLL_AWAY
            if stopped.is_set():
                if self.resting:
                    self.detector.forget()                     # (a look that took longer than rest() waited)
                return
            watcher = self.watcher
            if watcher is not None and getattr(watcher, "installed", False) and not self.detector.busy():
                watcher.wait(IDLE_CHECK)                       # nobody has the microphone: sleep until CoreAudio says so
            else:
                self.nap(delay, generation)
        self.refresh()

    def stop(self) -> None:
        """Lite is quitting. A recording in progress is stopped properly (its notes are written by the worker)."""
        self.stopped.set()
        try:
            if self.m.is_recording():
                self.m.stop()
        except Exception:
            log.warning("stopping the recording on exit", exc_info=True)

    def rest(self) -> None:
        """Mint Meetings was switched off (not on the main thread: a recording takes a moment to end). Its notes are still
        written, and the pill says so; then nothing of it runs until start()."""
        self.resting = True
        self.stopped.set()
        try:
            self.m.switched_off()
        except Exception:
            log.warning("stopping the recording", exc_info=True)
        if self._timer is not None:
            self._timer.cancel()
        event = getattr(self.watcher, "event", None)
        if event is not None:
            event.set()                                        # (the loop sleeps in it for up to a minute)
        if self.thread is not None:
            self.thread.join(5.0)
        self.detector.forget()
        self.needs_note = None
        self.refresh()

    # --- the pill -------------------------------------------------------------------------------------------------------------

    def state(self) -> dict | None:
        problem = self.problem
        try:
            late = self.m.last_problem()                       # the notes worker failed twice
        except AttributeError:
            late = {}
        if late and (problem is None or late.get("at", 0) > problem[1]):
            problem = (late["text"], late["at"])
        return pill_state(self.m, time.time(), self.dismissed_call, self.done_dismissed, self.offer_on(), problem,
                          self.copilot_state(), self.writing_hidden, self.needs_shown())

    # --- "can't record yet" ---------------------------------------------------------------------------------------------------

    def _call_since(self):
        try:
            return (self.m.on_call() or {}).get("since")
        except Exception:
            return None

    def say_needs(self, by_hand: bool = False) -> None:
        """A call came (or Record was pressed) and Mint has nothing to write it down with. The small pop-up shows once, not at
        every call; when the user asked for the recording, always."""
        from mint.tools import meeting_needs
        first = meeting_needs.tell_once("call")
        if first or by_hand:
            self.needs_note = (self._call_since(), by_hand, time.time())
            self.refresh()

    def needs_shown(self) -> str:
        """What the pop-up says is missing, while it is up: until it is clicked, the call ends, or it is set up."""
        note = self.needs_note
        if note is None:
            return ""
        kind = self.detector.needs()
        since, _by_hand, at = note
        if not kind or time.time() - at > PROBLEM_STICKY_MAX or (since is not None and since != self._call_since()):
            self.needs_note = None
            return ""
        return kind

    def close_needs(self) -> None:
        self.needs_note = None

    def set_up(self) -> None:
        """"Set up": Settings at Mint Meetings, where the key and the voice model are."""
        self.needs_note = None
        from mint.tools import file_ops
        file_ops.open_settings("meetings")

    def copilot_state(self):
        """None while Copilot is off in Settings (no button), else whether it is running. A file check, no imports of
        the models."""
        if not self.prefs_get("copilot"):
            return None
        try:
            from mint.tools import copilot
            return copilot.is_on()
        except Exception:
            return None

    def toggle_copilot(self) -> None:
        def go():
            try:
                from mint.tools import copilot
                print(f"  [copilot] {copilot.toggle()}", flush=True)
            except Exception:
                log.warning("copilot toggle", exc_info=True)
            self.refresh()                                     # (start() returns once the worker holds its lock)
        threading.Thread(target=go, daemon=True, name="copilot-toggle").start()

    def offer_on(self) -> bool:
        """The pill offers to record only when the call's rule is "ask" (meeting_rules.py) - worked out once per call:
        the pill redraws often. Never while a call can't be recorded."""
        if self.m.phase() or self.detector.needs():
            return False
        try:
            call = self.m.on_call() or {}
        except Exception:
            call = {}
        if not call.get("app"):
            return bool(self.prefs_get("meeting_offer"))
        key = (call.get("since"), call.get("app"))
        cached = getattr(self, "_mode_for", None)
        if cached is None or cached[0] != key:
            try:
                mode = self.detector.rule_for(str(call["app"]), audit=False)
            except Exception:
                mode = "ask" if self.prefs_get("meeting_offer") else "never"
            self._mode_for = cached = (key, mode)
        return cached[1] == "ask"

    def refresh(self) -> None:
        """Any thread: redraw the pill (on the main thread, coalesced). Nothing when the pill was never needed."""
        pill = self.pill
        if pill is None:
            with self._make:                                   # (two threads at once make one pill, not two)
                if self.pill is None:
                    try:
                        from mint.ui import meeting_pill
                    except Exception:
                        log.debug("meeting pill unavailable", exc_info=True)
                        return
                    self.item = meeting_pill.RecorderItem(self.item_state, self.item_actions())
                    self.pill = meeting_pill.Pill(self.state, self.actions())
                pill = self.pill
        pill.request_update()
        self.item.request_update()

    def item_state(self) -> dict:
        """The menu-bar indicator: on while a recording runs, whatever the pill shows (it may be hidden)."""
        return {"recording": bool(self.m.is_recording()), "elapsed": self.m.elapsed()}

    def item_actions(self) -> dict:
        return {"show": lambda: self.m.set_recorder_view("full"), "stop": self.stop_recording,
                "minimise": lambda: self.m.set_recorder_view("mini")}

    def actions(self) -> dict:
        return {"record": self.record, "stop": self.stop_recording, "minimise": lambda: self.m.set_recorder_view("mini"),
                "hide": lambda: self.m.set_recorder_view("hidden"), "expand": lambda: self.m.set_recorder_view("full"),
                "dismiss": self.dismiss, "copilot": self.toggle_copilot, "open": self.open_notes, "close": self.close_done, "retry": self.retry,
                "hide_writing": self.hide_writing, "set_up": self.set_up, "close_needs": self.close_needs}

    def record(self, by_hand: bool = True) -> None:
        threading.Thread(target=self.run_start, args=(by_hand,), daemon=True, name="meeting-start").start()

    def run_start(self, by_hand: bool = True) -> None:
        """Start recording (blocks up to ~10 s). Without a key and a voice model: the pop-up that says so. If nothing is recording after it, the reason (a refused microphone
        permission, no recorder...) stays in the pill (Try again / Dismiss) and goes to the log."""
        text = self.m.start(video=self.video, mic=self.mic)
        print(f"  [meeting start] {text}", flush=True)
        if self.m.is_recording() or self.m.phase():
            self.problem = None                                 # it works now: an old "did not start" notice must not come back
        elif self.detector.needs():
            if by_hand:
                self.say_needs(by_hand=True)
            else:                                               # (starting asked the plan, and it is signed out)
                self.detector.block()
        else:
            log.warning("the recording did not start: %s", text)
            try:
                since = (self.m.on_call() or {}).get("since")
            except Exception:
                since = None
            self.problem = (str(text)[:140], time.time(), since, True)       # stays until clicked or the call ends
            self.refresh()

    def stop_recording(self) -> None:
        self.dismissed_call = (self.m.on_call() or {}).get("since")     # stopped by hand: the same call is not offered again
        threading.Thread(target=lambda: print(f"  [meeting stop] {self.m.stop()}", flush=True), daemon=True,
                         name="meeting-stop").start()

    def dismiss(self) -> None:
        self.dismissed_call = (self.m.on_call() or {}).get("since")      # (None: the call has ended already)

    def retry(self) -> None:
        """"Try again" on a recording that did not start."""
        self.problem = None
        self.refresh()
        self.record()

    def hide_writing(self) -> None:
        """× on "Writing notes…": out of the way while the notes are written ("Notes ready" still comes)."""
        try:
            working = set(self.m.processing())
        except Exception:
            working = set()
        self.writing_hidden = (self.writing_hidden & working) | working     # (finished ones are forgotten)

    def close_done(self) -> None:
        self.problem = None
        self.done_dismissed = str(self.m.last_ready().get("folder") or "")

    def open_notes(self) -> None:
        from pathlib import Path
        ready = self.m.last_ready()
        folder = Path(ready["folder"]) if ready.get("folder") else None
        if folder is not None:
            target = folder / "notes.md" if (folder / "notes.md").exists() else folder
            try:
                import AppKit
                AppKit.NSWorkspace.sharedWorkspace().openURL_(AppKit.NSURL.fileURLWithPath_(str(target)))
            except Exception:
                log.info("opening the notes", exc_info=True)
        self.close_done()

    # --- lite.sock ----------------------------------------------------------------------------------------------------------

    def handlers(self) -> dict:
        return {"meeting_start": self.cmd_start, "meeting_stop": self.cmd_stop, "meeting_show": self.cmd_show,
                "meeting_status": self.cmd_status}

    def cmd_start(self, request: dict) -> dict:
        text = self.m.start(str(request.get("title") or ""), bool(request.get("video")), request.get("mic") is not False)
        return {"ok": True, "text": text}

    def cmd_stop(self, request: dict) -> dict:
        return {"ok": True, "text": self.m.stop()}

    def cmd_show(self, request: dict) -> dict:
        mode = str(request.get("mode") or "full")
        if mode == "full":
            text = self.m.show_recorder()
        else:
            self.m.set_recorder_view(mode)
            text = f"The recorder is {'minimised' if mode == 'mini' else 'hidden'}; the recording goes on."
        self.dismissed_call = None if mode == "full" else self.dismissed_call
        return {"ok": True, "text": text}

    def cmd_status(self, request: dict) -> dict:
        m = self.m
        with m._lock:
            folder = str(m._rec.get("folder") or "") if m.is_recording() else ""
            video = bool(m._rec.get("video"))
        return {"ok": True, "recording": m.is_recording(), "phase": m.phase(), "elapsed": round(m.elapsed(), 1),
                "title": m.current_title(), "levels": m.levels(), "view": m.recorder_view(), "call": m.on_call(),
                "processing": m.processing(), "ready": m.last_ready(), "video": video, "folder": folder,
                "text": m.status()}
