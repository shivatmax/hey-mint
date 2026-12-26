# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Notch mode, asleep: Mint stays loaded all day so a hover is instant, and costs almost nothing meanwhile.

Measured on an 8 GB M1 (installed 1.0.1, asleep, mic off, hidden): 1.5% of a core and ~46 wake-ups a second. The
tickers (notch, orb, island, sharing keeper, agents bar: 1 s each) and the views' 5 s timers fired for nothing, and
the session and its helpers looked every 1-3 s. Now a calm ticker RESTS (gfx.STANDBY) while its hover zone is armed;
every event that can change what the notch shows kicks it at once, and a kick brings every ticker back to full pace.

- gfx.rest_pace: the interval a calm ticker takes.
- A real notch (built in a scratch process, off screen, its own HOME): after the hover's grace period no repeating
  timer under STANDBY is left on the main run loop except the sharing keeper's 5 s, a kick (the pointer arriving on
  the hover zone) brings the notch back to 30 a second at once, and it rests again.
- The things that used to be found by looking now kick: a setting, the agents' news, a battery event, a menu, a drag.
"""
import json
import os
import subprocess
import sys
import textwrap
import time
import types
from pathlib import Path

import AppKit

from mint.ui import gfx

ROOT = Path(__file__).resolve().parents[1]


def test_a_calm_ticker_rests_once_nothing_has_kicked_for_a_while(monkeypatch):
    monkeypatch.setitem(gfx._kick, "at", -1e9)
    assert gfx.rest_pace() == gfx.STANDBY
    assert gfx.rest_pace(types.SimpleNamespace(armed=True, rect=(0, 0, 10, 10))) == gfx.STANDBY
    monkeypatch.setitem(gfx._kick, "at", time.monotonic())
    assert gfx.rest_pace() == gfx.CALM                      # just after a kick (the hover's grace period)


def test_a_ticker_stays_calm_while_the_pointer_rests_on_a_disarmed_hover_zone(monkeypatch):
    """The zone is armed again by the owner's tick, once the pointer has left: no event says when."""
    monkeypatch.setitem(gfx._kick, "at", -1e9)
    resting = types.SimpleNamespace(armed=False, rect=(0, 0, 10, 10))
    assert gfx.rest_pace(resting) == gfx.CALM
    away = types.SimpleNamespace(armed=False, rect=(0, 0, 0, 0))     # a zone taken away: nothing to re-arm
    assert gfx.rest_pace(away) == gfx.STANDBY


def test_a_setting_a_screen_change_and_a_drag_near_the_top_kick_the_tickers(monkeypatch):
    monkeypatch.setattr(gfx, "_follow", [])
    seen = {}
    monkeypatch.setattr(gfx.prefs, "on_change", lambda fn: seen.setdefault("pref", fn))
    where = {"x": 10.0, "y": 0.0}
    fake_event = types.SimpleNamespace(
        addGlobalMonitorForEventsMatchingMask_handler_=lambda mask, fn: seen.setdefault("monitor", (mask, fn)) or object(),
        mouseLocation=lambda: types.SimpleNamespace(**where))
    fake = types.SimpleNamespace(NSEvent=fake_event, NSScreen=AppKit.NSScreen, NSNotificationCenter=AppKit.NSNotificationCenter,
                                 NSApplicationDidChangeScreenParametersNotification=
                                 AppKit.NSApplicationDidChangeScreenParametersNotification,
                                 NSEventMaskLeftMouseDown=AppKit.NSEventMaskLeftMouseDown,
                                 NSEventMaskLeftMouseDragged=AppKit.NSEventMaskLeftMouseDragged)
    monkeypatch.setattr(gfx, "AppKit", fake)
    gfx.follow_changes()
    gfx.follow_changes()                                    # once
    kicks = []
    monkeypatch.setattr(gfx, "kick_soon", lambda: kicks.append(1))
    seen["pref"]("mic", False)
    assert kicks == [1]
    mask, handler = seen["monitor"]
    assert mask & AppKit.NSEventMaskLeftMouseDown and mask & AppKit.NSEventMaskLeftMouseDragged
    top = max(s.frame().origin.y + s.frame().size.height for s in AppKit.NSScreen.screens())
    where["y"] = top - 5
    handler(None)
    assert len(kicks) == 2                                   # a button pressed at the very top: the notch looks
    where["y"] = top - 900
    handler(None)
    assert len(kicks) == 2                                   # lower down: not for the notch


def test_the_notch_follows_the_agents_a_battery_event_and_menus_with_a_kick(monkeypatch):
    from mint.ui import notch
    kicks = []
    monkeypatch.setattr(gfx, "kick_soon", lambda: kicks.append("soon"))
    monkeypatch.setattr(gfx, "kick", lambda: kicks.append("now"))
    n = notch.Notch()
    n.peek_battery({"event": "Plugged in"})
    assert kicks == ["soon"]
    from mint.tools import agent_watch
    hooked = []
    monkeypatch.setattr(agent_watch.watcher, "on_change", lambda fn: hooked.append(fn))
    monkeypatch.setattr(n, "_agents_mod", lambda: types.SimpleNamespace(on_event=lambda fn: None))
    n._hook_agents()
    assert hooked and hooked[0] is gfx.kick_soon or hooked[0]() is None   # the wing follows the agents' news


def test_no_agent_approval_thread_wakes_while_none_is_held():
    """It slept 3 s at a time all day: now it waits for the first approval."""
    from mint.tools import agent_hooks
    src = Path(agent_hooks.__file__).read_text()
    body = src.split("def _watch_pending")[1].split("\ndef ")[0]
    assert "_pending_event.wait()" in body and "3.0" not in body


SCRIPT = textwrap.dedent("""
    import json, os, sys, time, pathlib
    os.environ["HOME"] = sys.argv[2]
    sys.path.insert(0, sys.argv[1])
    from mint.core import powerstate, prefs
    # Someone is at the Mac, whatever this one's display does: asleep or locked, every ticker waits 30 s (powerstate).
    powerstate._probe = lambda: (False, False)
    powerstate.low_power = lambda: False
    prefs.PATH = pathlib.Path(sys.argv[2]) / "settings.json"
    prefs.PATH.write_text(json.dumps({"notch_mode": True, "mic": False}))
    import AppKit
    from PyObjCTools import AppHelper
    from mint.ui import gfx, hud as hud_mod, island, notch
    real_geometry = notch.geometry
    def geometry():                                  # off screen: the user's own notch is not touched
        screen, cx, top, nw, nh, real = real_geometry()
        return screen, cx - 40000, top, nw, nh, real
    notch.geometry = geometry
    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)
    h = hud_mod.HUD()
    h._state = "sleeping"
    h.build()
    h.set_state("sleeping")

    def intervals():
        out = {}
        for ref, attr, *_ in list(gfx._paced.values()):
            owner = ref()
            timer = getattr(owner, attr, None) if owner is not None else None
            if timer is not None and timer.isValid():
                out[type(owner).__name__ + "." + attr + str(id(owner) % 1000)] = timer.timeInterval()
        return out

    result = {}

    def settled():
        # (the Mac's real pointer or a drag near the top of the screen may kick it meanwhile: look again later)
        if any(v < 5.0 - 1e-6 for v in intervals().values()) and result.get("tries", 0) < 3:
            result["tries"] = result.get("tries", 0) + 1
            AppHelper.callLater(11.0, settled)
            return
        result["asleep"] = intervals()
        result["notch_phase"] = notch.notch.phase
        from mint.tools import video_download
        result["island_before"] = bool(island.island.shown)
        # A tool's state changes with every ticker at rest: the island must show it within a second, unkicked.
        video_download._jobs["k"] = {"step": "Downloading", "percent": 10, "title": "x", "started": time.time()}
        AppHelper.callLater(1.0, island_checked)

    def island_checked():
        result["island_after"] = bool(island.island.shown)
        gfx.kick()                                    # the pointer arrives on the hover zone
        AppHelper.callLater(0.4, hovered)

    def hovered():
        result["hover"] = intervals()
        result["hover_notch"] = notch.notch._timer.timeInterval()
        print("RESULT " + json.dumps(result), flush=True)
        os._exit(0)
    AppHelper.callLater(float(sys.argv[3]), settled)
    AppHelper.runEventLoop(installInterrupt=False)
""")


def test_a_real_notch_asleep_has_no_fast_repeating_timer_and_wakes_at_once_on_a_kick(tmp_path):
    """Built for real, off screen, in a scratch process (its own HOME; nothing of the user's Mint is touched)."""
    home = tmp_path / "home"
    home.mkdir()
    env = dict(os.environ, HOME=str(home), MINT_TESTS_ALLOW_NET="")
    done = subprocess.run([sys.executable, "-c", SCRIPT, str(ROOT), str(home), str(gfx.LIVELY + 4)],
                          capture_output=True, text=True, timeout=120, env=env, cwd=str(tmp_path))
    line = [x for x in done.stdout.splitlines() if x.startswith("RESULT ")]
    assert line, (done.stdout[-1500:], done.stderr[-1500:])
    result = json.loads(line[0][7:])
    assert result["notch_phase"] == "on"
    asleep = result["asleep"]
    assert asleep, "no ticker was found"
    # Everything that looks for a change rests: no ticker, view timer or keeper is faster than the keeper's 5 s.
    fast = {k: v for k, v in asleep.items() if v < 5.0 - 1e-6}
    assert not fast, fast
    resting = [v for k, v in asleep.items() if k.startswith(("MintNotch", "Notch", "HUD", "Island"))]
    assert resting and all(v >= gfx.STANDBY - 1e-6 for v in resting), asleep
    wakeups = sum(1.0 / v for v in asleep.values())
    assert wakeups <= 1.0, (wakeups, asleep)         # timers on the main run loop: at most one wake-up a second
    assert result["island_before"] is False and result["island_after"] is True, result
    # A kick (the pointer arriving) runs the notch's tick at once and takes it off STANDBY (a pointer really on the
    # shape keeps it at 30 a second: _stirring); it rests again after the grace period.
    assert result["hover_notch"] <= gfx.CALM + 1e-6, result["hover_notch"]
    assert all(v <= gfx.CALM + 1e-6 for k, v in result["hover"].items() if k.startswith(("MintNotch", "HUD", "Island"))
               ), result["hover"]


def test_tool_state_changes_poke_the_ui_so_the_island_need_not_look(monkeypatch):
    """The island rests at 30 s; a scene appears when the state it provides changes - so every producer pokes."""
    from mint.core import nudge
    from mint.knowledge import teach
    from mint.tools import convert, meetings, screenrec, trackers, video, video_download, video_edit
    from mint.voice import dictation
    pokes = []
    monkeypatch.setattr(nudge, "_listeners", [lambda: pokes.append(1)])
    for module in (convert, video, video_download, video_edit, meetings):
        pokes.clear()
        table = module._processing if module is meetings else module._jobs
        assert isinstance(table, nudge.NudgeDict), module.__name__
        table["k"] = "queued" if module is meetings else {}
        table.pop("k", None)
        assert len(pokes) == 2, module.__name__
    pokes.clear()
    meetings.changed()                                       # a call, a phase, a recording (meetings' own signal)
    assert pokes == [1]
    pokes.clear()
    dictation._end("done", text="hi")                        # the pill: shown for 1.8 s, must not be missed
    assert pokes
    table = nudge.NudgeDict(a=1)
    pokes.clear()
    table.popitem()
    table |= {"b": 2}
    assert len(pokes) == 2 and table == {"b": 2}
    assert isinstance(teach._saving, nudge.NudgeDict)
    assert all("nudge.poke()" in Path(m.__file__).read_text() for m in (screenrec, trackers, teach))


def test_every_window_is_dressed_for_screen_sharing_the_moment_it_appears(monkeypatch):
    """The keeper looks every few seconds; a window built anywhere (no sharing type of its own) must not show in a
    screen share meanwhile: the window's own notifications dress it, whoever built it."""
    from mint.ui import sharing
    monkeypatch.setattr(sharing, "_installed", False)
    monkeypatch.setattr(sharing, "_observers", [])
    monkeypatch.setattr(sharing, "_dressed", {})
    monkeypatch.setattr(sharing, "_private", 0)
    monkeypatch.setattr(sharing.prefs, "get", lambda key, default=None: False if key == sharing.PREF else default)
    monkeypatch.setattr(sharing, "apply", lambda force=False: None)
    sharing.install()
    center = AppKit.NSNotificationCenter.defaultCenter()
    window = AppKit.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
        AppKit.NSMakeRect(-40000, 0, 40, 40), AppKit.NSWindowStyleMaskBorderless, AppKit.NSBackingStoreBuffered, False)
    try:
        window.setSharingType_(AppKit.NSWindowSharingReadOnly)           # what a new window starts as
        window.orderFrontRegardless()
        center.postNotificationName_object_(AppKit.NSWindowDidExposeNotification, window)
        assert window.sharingType() == AppKit.NSWindowSharingNone
        # Known windows return at once: no per-window work on the notifications that repeat (and none at all on
        # NSWindowDidUpdate, which fires for every window on every display pass).
        dressed = []
        real = sharing._dress
        monkeypatch.setattr(sharing, "_dress", lambda *a: dressed.append(1) or real(*a))
        for _ in range(30):
            center.postNotificationName_object_(AppKit.NSWindowDidUpdateNotification, window)
            center.postNotificationName_object_(AppKit.NSWindowDidChangeOcclusionStateNotification, window)
        assert dressed == []
        sharing._dressed.clear()                                 # (the wish changed: apply() starts over)
        center.postNotificationName_object_(AppKit.NSWindowDidChangeOcclusionStateNotification, window)
        assert len(dressed) == 1
    finally:
        for observer in sharing._observers:
            center.removeObserver_(observer)
        gfx_timer = sharing._pace.timer
        if gfx_timer is not None:
            gfx_timer.invalidate()
        window.close()


def test_a_fading_in_toast_is_dressed_before_it_is_ordered_front():
    """A panel that fades in from alpha 0 gets no occlusion note: file_toast dresses it before ordering it front."""
    import inspect
    from mint.ui import file_toast
    src = inspect.getsource(file_toast)
    i = src.index("self.window.setAlphaValue_(0.0)")
    assert src.index("sharing.dress(self.window)", i) < src.index("self.window.orderFrontRegardless()", i)


def test_dress_sets_the_wanted_sharing_type_and_remembers_the_window(monkeypatch):
    from mint.ui import sharing

    class Win:
        def __init__(self):
            self.kind = 1
        def className(self):
            return "NSPanel"
        def styleMask(self):
            return 0
        def canHide(self):
            return False
        def sharingType(self):
            return self.kind
        def setSharingType_(self, value):
            self.kind = value
        def windowNumber(self):
            return 4242

    monkeypatch.setattr(sharing, "_desired", lambda: 0)
    monkeypatch.setattr(sharing, "_chat_window", lambda: None)
    monkeypatch.setitem(sharing._dressed, 4242, None)
    w = Win()
    sharing.dress(w)
    assert w.kind == 0 and sharing._dressed[4242] == 0
