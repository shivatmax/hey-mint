# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The one ask for a GitHub star (app/star.py, island.StarScene): after a few good jobs, at a quiet moment, once ever."""
import sys
import time

import pytest

from mint.app import background, outcomes, star, updater
from mint.core import powerstate, prefs
from mint.tools import meetings
from mint.voice import devices

DAY = 86400


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    saved: dict = {}
    real = prefs.get
    monkeypatch.setattr(prefs, "get", lambda key: saved.get(key, {}) if key == star.PREF else real(key))
    monkeypatch.setattr(prefs, "set", lambda key, value: saved.__setitem__(key, value))
    monkeypatch.setattr(powerstate, "away", lambda: False)
    monkeypatch.setattr(updater, "_idle_seconds", lambda: 0.5)
    monkeypatch.setattr(updater, "_others_busy", lambda: "")
    monkeypatch.setattr(updater, "_live_session", lambda: None)
    monkeypatch.setattr(meetings, "remote_busy", lambda: False)
    monkeypatch.setattr(meetings, "on_call", lambda: "")
    monkeypatch.setattr(devices, "mic_users", lambda exclude_pids=None: [])
    monkeypatch.setattr(outcomes, "running", lambda: False)
    star._card.clear()
    star._aside[0] = 0.0
    outcomes.clear()
    yield saved
    star._card.clear()
    star._aside[0] = 0.0
    outcomes.clear()


def offer():
    return star.offer(star.time.time() - star.SETTLE)


@pytest.fixture
def timers(monkeypatch):
    made = []

    class Timer:
        def __init__(self, delay, fn, args=()):
            self.delay, self.fn, self.args = delay, fn, args

        def start(self):
            made.append(self)
    monkeypatch.setattr(star.threading, "Timer", Timer)
    return made


def test_it_asks_only_after_enough_jobs_over_enough_days(timers, fresh, monkeypatch):
    start = 1_000_000.0
    for n in range(star.JOBS + 3):
        star.note_done(start + n)
    assert not timers                                    # plenty of jobs, but all on the first day
    assert fresh[star.PREF]["done"] == star.JOBS         # (and the settings file is not written for ever)
    star.note_done(start + star.DAYS * DAY)
    assert len(timers) == 1 and timers[0].delay == star.SETTLE
    monkeypatch.setattr(star, "LOOK", 0.0)
    monkeypatch.setattr(star, "_watch", lambda ended: False)
    monkeypatch.setattr(star.time, "time", lambda: start + star.DAYS * DAY + star.SETTLE)
    timers[0].fn(*timers[0].args)
    assert star.card()                                   # what the timer does: the ask


def test_too_few_jobs_never_ask(timers):
    star.note_done(1_000_000.0)
    star.note_done(1_000_000.0 + 30 * DAY)
    assert not timers


def test_only_jobs_that_went_well_count(timers, fresh):
    for state in ("failed", "stopped", "expired", "unanswered"):
        outcomes.add("screen", state, f"job {state}", "x")
    assert star.PREF not in fresh
    outcomes.add("screen", "done", "book a table", "Booked.")
    outcomes.add("screen", "done", "book a table", "Booked.")      # one ending told by two paths
    assert fresh[star.PREF]["done"] == 1


@pytest.mark.parametrize("where, name, value", [
    (powerstate, "away", lambda: True),
    (updater, "_idle_seconds", lambda: 600.0),
    (updater, "_others_busy", lambda: "recording the screen"),
    (outcomes, "running", lambda: True),
    (meetings, "remote_busy", lambda: True),
    (meetings, "on_call", lambda: "Google Meet"),             # muted: no microphone in use
    (devices, "mic_users", lambda exclude_pids=None: [{"pid": 1, "bundle": "us.zoom.xos", "name": "Zoom"}]),
    *[(devices, "mic_users", lambda exclude_pids=None, b=b: [{"pid": 1, "bundle": b, "name": "x"}])
      for b in ("com.google.Chrome", "org.mozilla.firefox", "com.obsproject.obs-studio", "com.loom.desktop")],
])
def test_a_bad_moment_shows_nothing_and_uses_nothing_up(monkeypatch, fresh, where, name, value):
    monkeypatch.setattr(where, name, value)
    assert not offer()
    assert star.card() is None and not fresh.get(star.PREF, {}).get("asked")


def test_not_for_who_keeps_mint_hidden(monkeypatch):
    real = prefs.get
    monkeypatch.setattr(prefs, "get", lambda key: True if key == "stay_hidden" else real(key))
    assert not offer()


def test_not_while_mint_is_talking(monkeypatch):
    monkeypatch.setattr(updater, "_live_session", lambda: object())
    monkeypatch.setattr(background, "quiet", lambda session: False)
    assert not offer()
    monkeypatch.setattr(background, "quiet", lambda session: True)
    assert offer()


@pytest.mark.parametrize("flag", ["_in_call", "_mic_lent_to"])
def test_not_when_the_session_stepped_aside_for_a_call(monkeypatch, flag):
    session = type("Session", (), {flag: "Firefox"})()
    monkeypatch.setattr(updater, "_live_session", lambda: session)
    monkeypatch.setattr(background, "quiet", lambda s: True)
    assert not offer()


def test_a_helper_that_holds_the_microphone_all_day_does_not_block_it(monkeypatch):
    monkeypatch.setattr(devices, "mic_users", lambda exclude_pids=None: [{"pid": 1, "bundle": "com.example.helper"}])
    assert offer()


def test_not_during_mints_own_meet_call(monkeypatch):
    session = type("Session", (), {"meet": object()})()
    monkeypatch.setattr(updater, "_live_session", lambda: session)
    monkeypatch.setattr(background, "quiet", lambda s: True)
    assert not offer()
    session.meet = None
    assert offer()


def test_mints_own_clicks_are_not_somebody_at_the_mac(monkeypatch):
    monkeypatch.setattr(updater, "_idle_seconds", lambda: star.SETTLE + 0.2)     # the last event: Mint's click in the job
    assert not offer()
    monkeypatch.setattr(updater, "_idle_seconds", lambda: star.SETTLE - 3)       # the user's, after it
    assert offer()


@pytest.mark.parametrize("drawn", [False, True])
def test_a_call_that_begins_takes_it_away(monkeypatch, fresh, drawn):
    ended = time.time() - star.SETTLE
    assert star.offer(ended) and star._watch(ended)
    if drawn:
        star.seen()
    monkeypatch.setattr(meetings, "on_call", lambda: {"app": "Zoom"})
    assert not star._watch(ended) and star.card() is None
    assert bool(fresh.get(star.PREF, {}).get("asked")) is drawn      # unseen: a later job may ask


def test_reading_it_without_moving_does_not_take_it_away(monkeypatch):
    ended = time.time() - star.SETTLE
    star.offer(ended)
    star.seen()
    monkeypatch.setattr(updater, "_idle_seconds", lambda: 600.0)
    assert star._watch(ended)


def test_it_steps_aside_for_what_the_notch_must_show(monkeypatch, fresh):
    clock = [500.0]
    monkeypatch.setattr(star.time, "monotonic", lambda: clock[0])
    assert offer() and star.showable()
    star.step_aside()                                    # Claude Code asks for permission
    assert not star.showable()
    assert star.card() and not fresh.get(star.PREF, {}).get("asked")     # not used up: it waits
    clock[0] += star.ASIDE
    assert star.showable()


def test_it_steps_aside_when_they_go_on_talking(monkeypatch):
    ended = time.time() - star.SETTLE
    assert star.offer(ended)
    star.seen()
    monkeypatch.setattr(updater, "_live_session", lambda: object())
    monkeypatch.setattr(background, "quiet", lambda session: False)
    assert star._watch(ended) and not star.showable()    # (with the orb too, where there is no notch to say so)
    assert star.ASIDE > star.LOOK                        # no flicker between two looks


def test_time_aside_is_not_its_time_on_screen_but_it_never_waits_for_ever(monkeypatch):
    clock = [1_000_000.0]
    monkeypatch.setattr(star.time, "time", lambda: clock[0])
    assert offer()
    star.seen()
    for _ in range(60):
        clock[0] += 1
        star.step_aside()                                # a question held for a minute
    assert star.card()
    clock[0] += star.SHOWS / 2
    assert star.card() is None
    star._save({})
    assert offer()
    star.seen()
    for _ in range(int(star.WAITS + star.SHOWS)):
        clock[0] += 1
        star.step_aside()
    assert star.card() is None


def test_the_island_never_looks_at_the_moment_itself(monkeypatch):
    offer()
    monkeypatch.setattr(star, "_bad_moment", lambda ended: 1 / 0)
    monkeypatch.setattr(star, "_in_call", lambda: 1 / 0)
    assert star.card()                                   # (that takes tens of ms: only on the timer's thread)


def test_drawn_on_a_locked_screen_is_not_the_one_time(monkeypatch, fresh):
    assert offer()
    monkeypatch.setattr(powerstate, "away", lambda: True)
    star.seen()
    star.seen(keep=4.0)
    assert not fresh.get(star.PREF, {}).get("asked") and not star._card["seen"]
    monkeypatch.setattr(powerstate, "away", lambda: False)
    star.seen(keep=4.0)                                  # back, with the pointer on it: now it counts
    assert fresh[star.PREF]["asked"]


def test_once_drawn_it_never_comes_back(timers, fresh):
    fresh[star.PREF] = {"done": star.JOBS, "since": 1.0}
    assert offer() and star.card()
    star.seen()
    assert fresh[star.PREF]["asked"] and fresh[star.PREF]["done"] == star.JOBS
    star.close()
    assert star.card() is None
    assert not offer()
    star.note_done(time.time())
    assert not timers


def test_it_leaves_by_itself_and_unseen_it_may_try_again(monkeypatch, fresh):
    clock = [1_000_000.0]
    monkeypatch.setattr(star.time, "time", lambda: clock[0])
    assert offer()
    clock[0] += star.WAITS                               # other cards were in front all the time
    assert star.card() is None and not fresh.get(star.PREF, {}).get("asked")
    assert offer()
    star.seen()
    clock[0] += star.SHOWS - 1
    assert star.card()
    star.seen(keep=4.0)                                  # the pointer rests on it
    clock[0] += 3
    assert star.card()
    clock[0] += 2
    assert star.card() is None


def test_trouble_counting_never_reaches_the_job(monkeypatch):
    monkeypatch.setattr(prefs, "get", lambda key: 1 / 0)
    star.note_done()


@pytest.mark.skipif(sys.platform != "darwin", reason="AppKit")
def test_the_card_and_its_buttons(monkeypatch, fresh):
    AppKit = pytest.importorskip("AppKit")
    from mint.ui import island as isl
    monkeypatch.setattr(isl, "_later", lambda fn: fn())
    monkeypatch.setattr(isl, "_mints_own_click", lambda: False)
    monkeypatch.setattr(isl, "_announce", lambda words: None)
    opened = []
    monkeypatch.setattr(star.subprocess, "run", lambda args, **k: opened.append(args))

    def build():
        scene = isl.StarScene()
        assert scene.provide(0) is scene
        width, height = scene.size()
        view = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, width, height))
        view.setWantsLayer_(True)
        scene._acts = []
        scene.build(view, width, height)
        buttons = {str(b.title()): b for b in view.subviews() if isinstance(b, AppKit.NSButton)}
        return scene, view, buttons
    assert isl.StarScene().provide(0) is None
    offer()
    scene, view, buttons = build()
    assert fresh[star.PREF]["asked"]                     # drawn: that was the one time
    kept, real = [], star.seen
    monkeypatch.setattr(star, "seen", lambda keep=0.0: kept.append(keep))
    monkeypatch.setattr(isl.island, "rect", object(), raising=False)
    monkeypatch.setattr(isl.island, "_inside", lambda point: True, raising=False)
    scene.tick(0)
    monkeypatch.setattr(isl.island, "rect", None, raising=False)
    scene.tick(0)
    assert kept == [4.0, 0.0]                            # read: it stays; and drawn while locked it is marked later
    monkeypatch.setattr(star, "seen", real)
    assert set(buttons) == {"Star on GitHub", "No thanks"}
    frames = [b.frame() for b in buttons.values()]
    assert all(f.origin.x >= 0 and f.origin.x + f.size.width <= view.frame().size.width for f in frames)
    buttons["No thanks"].performClick_(None)
    assert not opened and scene.provide(0) is None
    fresh.clear()
    offer()
    scene, view, buttons = build()
    buttons["Star on GitHub"].performClick_(None)
    assert opened == [["open", star.URL]] and scene.provide(0) is None


@pytest.mark.skipif(sys.platform != "darwin", reason="AppKit")
def test_the_island_has_the_card_among_its_scenes():
    pytest.importorskip("AppKit")
    import inspect

    from mint.ui import island as isl
    assert "StarScene()," in inspect.getsource(isl.Island)


REAL = """
import json, os, sys, pathlib, time
os.environ["HOME"] = sys.argv[2]
sys.path.insert(0, sys.argv[1])
from mint.core import powerstate, prefs
powerstate._probe = lambda: (False, False)
powerstate.low_power = lambda: False
prefs.PATH = pathlib.Path(sys.argv[2]) / "settings.json"
prefs.PATH.write_text(json.dumps({"notch_mode": True, "mic": False}))
import AppKit
from PyObjCTools import AppHelper
from mint.app import star
from mint.ui import gfx, hud as hud_mod, island, notch
real_geometry = notch.geometry
def geometry():                                  # off screen: the user's own notch is not touched
    screen, cx, top, nw, nh, real = real_geometry()
    return screen, cx - 40000, top, nw, nh, real
notch.geometry = geometry
star._bad_moment = lambda ended: ""
star.SHOWS = 60.0
AppKit.NSApplication.sharedApplication().setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)
h = hud_mod.HUD()
h._state = "sleeping"
h.build()
h.set_state("sleeping")
out = {}

def starred():
    return bool(island.island.shown) and isinstance(getattr(island.island, "scene", None), island.StarScene)

def wait(name, want, then, tries=60):
    if want() or not tries:
        out[name] = want()
        then()
    else:
        AppHelper.callLater(0.1, wait, name, want, then, tries - 1)

def offered():
    star.offer(0.0)
    wait("shown", starred, failed)

def failed():
    out["asked"] = bool(prefs.get("star_ask").get("asked"))
    notch.notch.show_error("Mint couldn't finish that", "x")
    wait("aside", lambda: not island.island.shown and notch.notch.mode == "home", over)

def over():
    notch.notch._hide_scene("error")
    wait("back", starred, talked, 100)

def talked():
    notch.notch.progress = 0.4                   # a task Mint reports on
    wait("progress", lambda: not island.island.shown, done)

def done():
    print("RESULT " + json.dumps(out), flush=True)
    os._exit(0)
AppHelper.callLater(1.0, offered)
AppHelper.runEventLoop(installInterrupt=False)
"""


@pytest.mark.serial
@pytest.mark.skipif(sys.platform != "darwin", reason="AppKit")
def test_a_real_notch_shows_it_and_puts_an_error_first(tmp_path):
    """Built for real, off screen, in a scratch process with its own HOME."""
    pytest.importorskip("AppKit")
    import json
    import os
    import subprocess
    from pathlib import Path
    env = dict(os.environ, HOME=str(tmp_path), MINT_TESTS_ALLOW_NET="")
    done = subprocess.run([sys.executable, "-c", REAL, str(Path(__file__).resolve().parents[1]), str(tmp_path)],
                          capture_output=True, text=True, timeout=90, env=env, cwd=str(tmp_path))
    line = [x for x in done.stdout.splitlines() if x.startswith("RESULT ")]
    assert line, (done.stdout[-1500:], done.stderr[-1500:])
    assert json.loads(line[0][7:]) == {"shown": True, "asked": True, "aside": True, "back": True, "progress": True}
