# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Idle wake-ups, cut to the minimum without losing a feature (Dec 2026, battery).

- Swift Ear: no 2 s stat loop on settings.json (a kernel file watch), the automations timer sleeps until the next due
  time, the remaining timers carry a tolerance; the heartbeat Mint beats is slower and the Watchdog's thresholds
  still tolerate a missed beat.
- Python: notch battery by IOKit events (a slow net under them), the timeline asleep while off (no 15 s look), the
  clipboard slower when the user is idle, the automations loop asleep until the next run.
- The voice connection is not renewed while nobody is at the Mac; _fresh_handle drops an expired handle.
- The meeting answer is dropped when the mic user changes.
"""
import re
import threading
import time
import types
from pathlib import Path

import pytest

try:
    from mint.app import session
    from mint.core import powerstate
    from mint.knowledge import timeline
    from mint.tools import automations
    from mint.tools import clipboard as clip_tools
    from mint.tools import meetings
    from mint.ui import notch_battery
    from mint.app import ear
except ImportError:
    from mint import automations, clip_tools, ear, meetings, notch_battery, powerstate, session, timeline


def _ear_dir():
    here = Path(__file__).resolve()
    for root in (here.parents[1], here.parents[3]):
        for sub in ("launcher/ear", "jarvis/launcher/ear"):
            if (root / sub / "Watchdog.swift").exists():
                return root / sub
    pytest.skip("the Swift sources are not in this tree")


# --- the Swift Ear (read as text: it ships only with the app builds) -------------------------------------------------

def test_the_ear_watches_settings_by_kernel_events_not_a_stat_loop():
    main = (_ear_dir() / "main.swift").read_text()
    assert "prefsTimer" not in main
    assert "FileWatcher(path:" in main
    watcher = (_ear_dir() / "Listener.swift").read_text()
    assert "makeFileSystemObjectSource" in watcher and ".rename" in watcher      # an atomic save replaces the file


def test_the_ear_sleeps_until_the_next_automation_is_due():
    main = (_ear_dir() / "main.swift").read_text()
    assert not re.search(r"automationTimer = Timer\.scheduledTimer\(withTimeInterval: 30, repeats: true", main)
    assert "func scheduleAutomations" in main and "repeats: false" in main


def test_the_ears_remaining_timers_have_a_tolerance():
    ear_dir = _ear_dir()
    for name, needle in (("Listener.swift", "watch.tolerance = 1"), ("EarAudio.swift", "dog.tolerance = 0.5"),
                         ("main.swift", "timer.tolerance = 5"), ("Watchdog.swift", "timer.tolerance = 1")):
        assert needle in (ear_dir / name).read_text(), (name, needle)


def test_the_heartbeat_is_slow_and_the_watchdog_still_tolerates_a_missed_beat():
    text = (_ear_dir() / "Watchdog.swift").read_text()
    notice = float(re.search(r"noticeAfter: TimeInterval = (\d+)", text).group(1))
    hung = float(re.search(r"return quiet >= (\d+)", text).group(1))
    check = float(re.search(r"Timer\(timeInterval: (\d+), repeats: true", text).group(1))
    # a beat can be a beat late AND the check a check late before the count is seen to change
    assert ear.BEAT_EVERY >= 5
    assert hung >= ear.BEAT_EVERY + check + 2
    assert notice > hung and ear.STUCK_LOG >= notice
    assert check >= 5                                  # the Watchdog's own look is as slow as the beat


# --- notch battery ------------------------------------------------------------------------------------------------

def _nap_log(monkeypatch):
    naps = []
    me = threading.get_ident()
    real = powerstate.nap
    monkeypatch.setattr(powerstate, "nap", lambda s, *a: naps.append(s) if threading.get_ident() == me else real(s, *a))
    monkeypatch.setattr(powerstate, "away", lambda: False)
    monkeypatch.setattr(powerstate, "low_power", lambda: False)
    return naps


def test_battery_polling_without_events_is_slow_and_with_events_only_a_net(monkeypatch):
    naps = _nap_log(monkeypatch)
    monkeypatch.setattr(notch_battery, "_events", [])
    notch_battery._pause()
    assert naps[-1] >= 10
    monkeypatch.setattr(notch_battery, "_events", [object()])
    notch_battery._pause()
    assert naps[-1] == notch_battery.SAFETY >= 120


def test_a_power_event_reads_at_once_and_tells_the_listeners(monkeypatch):
    plugged = {"plugged": False, "charging": False, "charged": False, "low_power": False, "percent": 50}
    readings = [dict(plugged), dict(plugged, plugged=True, charging=True)]
    monkeypatch.setattr(notch_battery, "read", lambda: readings.pop(0))
    told = []
    monkeypatch.setattr(notch_battery.AppHelper, "callAfter", lambda fn, info: told.append(info))
    monkeypatch.setattr(notch_battery, "_listeners", [lambda info: None])
    monkeypatch.setattr(notch_battery, "_last", [])
    notch_battery._kick()
    assert told == []
    notch_battery._kick()                                           # what the IOKit callback does
    assert [t["event"] for t in told] == ["Charging battery"]


# --- timeline -------------------------------------------------------------------------------------------------------

def test_the_timeline_sleeps_while_off_until_the_setting_changes(monkeypatch):
    monkeypatch.setattr(timeline, "enabled", lambda: False)
    done = threading.Event()
    me = threading.Thread(target=lambda: (timeline._pause(), done.set()), daemon=True)
    me.start()
    assert not done.wait(0.3)                                       # asleep: no 15 s look
    timeline._on_pref("face", True)                                 # another setting: still asleep
    assert not done.wait(0.2)
    timeline._on_pref("timeline", True)
    assert done.wait(2)                                             # the pref listener wakes it at once
    assert timeline.OFF_MAX >= 600


# --- clipboard ------------------------------------------------------------------------------------------------------

@pytest.fixture
def monitor(monkeypatch):
    """A fake input monitor: _monitor_request(True/False) installs / removes it, as the main thread would."""
    state = {"handles": None, "failed": False, "asked": None}
    asks = []
    monkeypatch.setattr(clip_tools, "_monitor", state)
    monkeypatch.setattr(clip_tools, "_input_seen", threading.Event())

    def request(on):
        if state["asked"] is on:
            return
        state["asked"] = on
        asks.append(on)
        state["handles"] = ("global", "local") if on else None
    monkeypatch.setattr(clip_tools, "_monitor_request", request)
    return types.SimpleNamespace(state=state, asks=asks)


def test_the_clipboard_is_slow_only_with_an_input_monitor_and_at_once_on_input(monkeypatch, monitor):
    naps = _nap_log(monkeypatch)
    idle = [1.0]
    monkeypatch.setattr(clip_tools, "_input_idle", lambda: idle[0])
    clip_tools._watch_pause()                                       # someone is working: 1 s, no monitor
    assert naps[-1] == clip_tools.WATCH_EVERY and monitor.asks == []
    idle[0] = clip_tools.WATCH_IDLE_AFTER + 1
    clip_tools._watch_pause()                                       # idle: the monitor goes in, this wait is still 1 s
    assert naps[-1] == clip_tools.WATCH_EVERY and monitor.asks == [True]
    waits = []
    seen = clip_tools._input_seen
    monkeypatch.setattr(clip_tools, "_input_seen", types.SimpleNamespace(
        wait=lambda t: waits.append(t) or False, clear=seen.clear))
    clip_tools._watch_pause()                                       # monitored: the slow wait, no nap
    assert waits == [clip_tools.WATCH_IDLE_EVERY] and len(naps) == 2
    monkeypatch.setattr(clip_tools, "_input_seen", seen)
    done = threading.Event()
    threading.Thread(target=lambda: (clip_tools._watch_pause(), done.set()), daemon=True).start()
    assert not done.wait(0.3)                                       # asleep in the slow wait ...
    clip_tools._on_input()                                          # ... the first key / click ends it at once
    assert done.wait(2) and len(naps) == 2                          # (the loop then looks, before anything else)
    idle[0] = 0.2                                                   # the user is back
    clip_tools._watch_pause()
    assert monitor.asks == [True, False] and naps[-1] == clip_tools.WATCH_EVERY


def test_the_clipboard_stays_at_one_second_when_no_monitor_can_be_installed(monkeypatch, monitor):
    naps = _nap_log(monkeypatch)
    monkeypatch.setattr(clip_tools, "_input_idle", lambda: 9999.0)
    monitor.state["failed"] = True                                  # the permission is missing
    clip_tools._watch_pause()
    assert naps[-1] == clip_tools.WATCH_EVERY and monitor.asks == []


def test_a_denied_global_monitor_marks_the_clipboard_watch_as_fast_for_good(monkeypatch):
    state = {"handles": None, "failed": False, "asked": True}
    monkeypatch.setattr(clip_tools, "_monitor", state)
    removed = []
    monkeypatch.setattr(clip_tools, "_nsevent", lambda: types.SimpleNamespace(
        addGlobalMonitorForEventsMatchingMask_handler_=lambda m, h: None,
        addLocalMonitorForEventsMatchingMask_handler_=lambda m, h: "local",
        removeMonitor_=removed.append))
    clip_tools._monitor_apply(True)
    assert state["failed"] and state["handles"] is None and removed == ["local"]


# --- automations ----------------------------------------------------------------------------------------------------

def _row(kind, next_run=None, enabled=True):
    return {"enabled": enabled, "trigger": {"type": kind}, "next_run": next_run}


def test_the_automations_loop_sleeps_until_the_next_run():
    now = 1_000_000.0
    assert automations.wait_time([], now) == automations.IDLE_MAX
    assert automations.wait_time([_row("daily", now + 20)], now) == pytest.approx(20.5)
    assert automations.wait_time([_row("daily", now + 99999)], now) == automations.IDLE_MAX
    assert automations.wait_time([_row("daily", now - 5)], now) == 1.0            # overdue: now
    assert automations.wait_time([_row("daily", now + 5), _row("at", now + 3)], now) == pytest.approx(3.5)
    assert automations.wait_time([_row("daily", now + 9999, enabled=False)], now) == automations.IDLE_MAX
    assert automations.wait_time([_row("daily", now + 400), _row("folder")], now) == automations.TICK   # a watcher


def test_saving_automations_wakes_the_loop(monkeypatch, tmp_path):
    monkeypatch.setattr(automations, "NEXT_FILE", tmp_path / "next")
    monkeypatch.setattr(automations, "_halted", False)
    automations._wake.clear()
    automations._write_next([_row("daily", 123.0)])
    assert automations._wake.is_set()


# --- the voice connection -------------------------------------------------------------------------------------------

class _Loop:
    def __init__(self):
        self.made = []

    def create_task(self, coro):
        self.made.append(coro)
        coro.close()


def _stale_session():
    mint = object.__new__(session.Mint)
    mint.loop, mint.session, mint._busy = _Loop(), object(), False
    mint._server_at = mint._tools_at = time.monotonic() - 5000
    mint._connected_at = time.monotonic() - session.Mint.STALE_AFTER - 5
    return mint


def test_no_renewal_while_nobody_is_at_the_mac_and_one_when_they_are_back(monkeypatch):
    mint = _stale_session()
    monkeypatch.setattr(powerstate, "away", lambda: True)
    mint._renew_if_stale()
    assert not mint.loop.made and not getattr(mint, "_restarting", False)
    monkeypatch.setattr(powerstate, "away", lambda: False)         # the display woke
    mint._renew_if_stale()
    assert len(mint.loop.made) == 1 and mint._restarting


def test_an_expired_resumption_handle_is_not_used_a_recent_one_is(monkeypatch):
    mint = object.__new__(session.Mint)
    # A Mac up for hours; a CI runner is minutes old, its monotonic clock under HANDLE_TTL, and "older than the
    # TTL" became a negative time the code reads as "unknown"
    now = 50_000.0
    monkeypatch.setattr(session.time, "monotonic", lambda: now)
    mint._resume_handle, mint._handle_at, mint._server_at = "h-old", now - session.Mint.HANDLE_TTL - 30, 0.0
    assert mint._fresh_handle() is None
    assert mint._resume_handle is None                              # dropped for good
    mint._resume_handle, mint._handle_at, mint._server_at = "h-new", now - 20, 0.0
    assert mint._fresh_handle() == "h-new"
    mint._resume_handle, mint._handle_at, mint._server_at = "h-live", now - 9999, now - 5   # the server spoke lately
    assert mint._fresh_handle() == "h-live"
    mint._resume_handle = None
    assert mint._fresh_handle() is None


# --- the meeting answer ---------------------------------------------------------------------------------------------

def _user(bundle, pid):
    return {"pid": pid, "bundle": bundle, "name": bundle}


def test_the_meeting_answer_follows_the_mic_user_and_an_in_flight_lookup_is_dropped(monkeypatch):
    zoom, chrome = [_user("us.zoom.xos", 1)], [_user("com.google.Chrome.helper", 2)]
    found = {"key": "us.zoom", "name": "Zoom", "user": zoom[0]}
    gate, asked = threading.Event(), []

    def caller(users):
        asked.append(users)
        gate.wait(5)
        return found if users is zoom else None
    monkeypatch.setattr(session, "_meeting_caller", caller)
    mint = object.__new__(session.Mint)
    assert mint._meeting_poll(zoom, 0.0) is None                    # the lookup starts; no answer yet
    gate.set()
    mint._meet_job["done"].wait(2)
    assert mint._meeting_poll(zoom, 1.0) is found                   # result and its mic set stored together
    assert mint._meeting_poll(chrome, 1.5) is None                  # Chrome took the mic: Zoom's answer is stale NOW
    assert mint._meet_job["set"] == meetings.mic_set(chrome)        # ... and Chrome is looked up at once (no 3 s wait)
    assert mint._meet_job["done"].wait(2)                           # (the lookup runs on its own thread: wait for it
    assert asked[-1] is chrome                                      # before reading what it was asked - 11 Dec, 3.13)
    assert mint._meeting_poll(zoom + chrome, 2.0) is None           # another set again
    in_flight = mint._meet_job
    assert meetings.mic_set(zoom + chrome) == in_flight["set"]      # the in-flight job is for the new set
    assert mint._meeting_poll([], 3.0) is None
    assert mint._meet_job is None and mint._meet_found is None
    # Its thread ends inside the test: once the fake caller is undone it would ask the real one (CoreAudio, browsers)
    assert in_flight["done"].wait(2) and asked[-1] == zoom + chrome


# --- the idle watch -------------------------------------------------------------------------------------------------

class _FakeAudio:
    muted = False


def _watcher(asleep=False, paused=False, hands_free=True, ptt=False, muted=False):
    mint = object.__new__(session.Mint)
    mint.asleep, mint.paused, mint.hands_free, mint._ptt_turn = asleep, paused, hands_free, ptt
    mint.audio = _FakeAudio()
    mint.audio.muted = muted
    return mint


def test_the_idle_watch_is_fast_only_while_there_is_a_window_to_close():
    fast, slow = session.Mint.IDLE_FAST, session.Mint.IDLE_SLOW
    assert slow >= 2 and fast <= 0.5
    assert _watcher()._idle_interval() == fast                       # awake and listening
    assert _watcher(asleep=True)._idle_interval() == slow           # waiting for the wake word
    assert _watcher(paused=True)._idle_interval() == slow           # the mic off
    assert _watcher(paused=True, ptt=True)._idle_interval() == fast  # a hold-to-talk turn
    assert _watcher(hands_free=False)._idle_interval() == slow
    assert _watcher(asleep=True, muted=True)._idle_interval() == fast   # the mic closed for Mint's speech


def test_a_poke_ends_the_slow_idle_wait_at_once():
    import asyncio

    async def run():
        mint = _watcher(asleep=True)
        mint.loop = asyncio.get_running_loop()
        mint._idle_poke = asyncio.Event()
        slept = asyncio.create_task(mint._idle_nap())
        await asyncio.sleep(0.05)
        assert not slept.done()                                      # waiting (3 s), not looping
        started = time.monotonic()
        mint._poke_idle()                                            # wake word / mic on / key / display wake
        await asyncio.wait_for(slept, 1)
        return time.monotonic() - started

    assert asyncio.run(run()) < 0.5


def test_the_ears_call_watch_reads_settings_only_when_they_change():
    """The Ear's step-aside look (every few seconds while it listens) must not read settings.json each time: the two
    values it needs come from a kernel file watch."""
    import re
    src = _ear_dir() / "Listener.swift"
    text = src.read_text()
    body = text[text.index("private func watchCalls()"):text.index("final class FileWatcher")]
    timer = body[body.index("Timer.scheduledTimer"):]
    assert "Settings.read()" not in timer, "settings.json read on every look"
    assert "FileWatcher(path:" in body
    interval = float(re.search(r"withTimeInterval: ([0-9.]+)", timer).group(1))
    assert interval >= 3
