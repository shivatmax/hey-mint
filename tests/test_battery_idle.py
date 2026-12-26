# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint at rest does (nearly) nothing (Dec 2026: "it eats battery even idle, doing clipboard stuff; it starts Spotify
when I told it not to; the animations don't need to follow my pointer").

- Calm tickers look once a second (gfx.CALM) instead of 10 times; the pointer arriving on Mint (a hover zone), a
  click, words or any change of state bring them back to full speed at once (gfx.kick).
- The eyes follow the pointer only while it is on the orb.
- The notch's battery/calendar/shelf/search tickers slow right down while the notch is closed.
- Paused and quiet, the Gemini connection rests (no keep-alive, no reconnect every ~10 minutes) and comes back the
  moment something needs it.
- A bare "play" never opens a closed Spotify or Music; mac_control's music never opens Apple Music.
- The timeline doesn't send Apple Events to the browser for a page it already saw, and never to a browser that quit.
- The clipboard watcher doesn't start a `defaults` process or list the screenshot folder when nothing changed.
"""
import asyncio
import queue
import time
import types

import AppKit
import pytest

try:
    from mint.app import session as session_mod
    from mint.knowledge import timeline
    from mint.tools import clipboard as clip_tools
    from mint.tools import fastinput, music
    from mint.app import email_remote
    from mint.tools import agent_watch
    from mint.tools import harness as harness_tools
    from mint.tools import mac as macctl
    from mint.ui import gfx, hud, music_player, notch, notch_battery, sharing, teach_fx
    from mint.ui.orb import Orb
except ImportError:
    from mint import clip_tools, fastinput, gfx, harness_tools, hud, macctl, music, notch, notch_battery, sharing
    from mint import agent_watch, email_remote, music_player, teach_fx, timeline
    from mint.orb import Orb
    from mint import session as session_mod


class MintTestIdleTicker(AppKit.NSObject):
    def tick_(self, timer):
        pass


class _Owner:
    pass


def _ticker():
    return MintTestIdleTicker.alloc().init()


# --- the tickers -----------------------------------------------------------------------------------------------

def test_a_kick_brings_a_calm_ticker_back_at_once_and_leaves_stopped_ones_stopped():
    owner, stopped, target = _Owner(), _Owner(), _ticker()
    try:
        gfx.pace(owner, "_timer", target, "tick:", gfx.FAST)
        gfx.pace(owner, "_timer", target, "tick:", gfx.CALM)     # calm: once a second
        assert abs(owner._timer.timeInterval() - gfx.CALM) < 1e-6
        gfx.pace(stopped, "_timer", target, "tick:", gfx.FAST)
        gfx.pace(stopped, "_timer", target, "tick:", gfx.CALM)
        stopped._timer.invalidate()                             # closed on purpose
        gfx.kick()
        assert abs(owner._timer.timeInterval() - gfx.FAST) < 1e-6
        assert owner._timer.fireDate().timeIntervalSinceNow() <= 0.05    # runs on the next pass, not in a second
        assert not stopped._timer.isValid()
        assert gfx.lively()
    finally:
        for o in (owner, stopped):
            if getattr(o, "_timer", None) is not None:
                o._timer.invalidate()


def test_a_kick_restores_each_tickers_own_full_pace():
    owner, target = _Owner(), _ticker()
    try:
        gfx.pace(owner, "_timer", target, "tick:", 1.0)          # a ticker whose full pace is 1 s
        gfx.pace(owner, "_timer", target, "tick:", 5.0)
        gfx.kick()
        assert abs(owner._timer.timeInterval() - 1.0) < 1e-6    # not 30 a second
    finally:
        owner._timer.invalidate()


def test_the_eyes_follow_the_pointer_only_while_it_is_on_the_orb():
    center, far = (100.0, 100.0), (900.0, 600.0)
    assert hud.gaze("sleeping", None, False, center, far) is None
    assert hud.gaze("awake", None, False, center, far) is None             # used to follow it all over the screen
    assert hud.gaze("awake", None, True, center, (110.0, 90.0)) == (10.0, -10.0)
    assert hud.gaze("working", (300.0, 100.0), False, center, far) == (200.0, 0.0)   # at the work


def test_the_orb_swirl_turns_only_with_life_to_show():
    """Every orb's two colour swirls turned forever from the moment it was made - asleep, paused, in windows nobody
    saw - so the screen was redrawn 60 times a second all day."""
    import Quartz
    orb = Orb(Quartz.CALayer.layer(), (22, 22), 44)

    def turning():
        return "spin" in list(orb.swirl_a.animationKeys() or []) and orb._swirling
    orb.apply_state("paused")
    assert not turning()
    orb.apply_state("awake")
    assert turning()
    orb.apply_state("sleeping")
    assert not turning()
    for _ in range(10):
        orb.tick(time.monotonic(), 0.0, None, True, False)     # the pointer on it: it stirs
    assert turning()
    for _ in range(40):
        orb.tick(time.monotonic(), 0.0, None, False, False)    # gone again: still
    assert not turning()
    orb.apply_state("working")
    orb.park(True)                                             # its window isn't showing
    assert not turning()
    orb.park(False)
    assert turning()


def test_a_calm_notch_skips_its_full_look_until_something_changes(monkeypatch):
    n = notch.Notch.__new__(notch.Notch)
    n.cx, n.nw, n.top, n.nh, n.size, n.ear = 700.0, 200.0, 900.0, 32.0, (264, 32), 6.0
    n.progress = 0
    n.battery_peek_until = n.search_until = n.drag_until = n.music_peek_until = 0.0
    monkeypatch.setattr(notch.Notch, "_island", lambda self: None)
    monkeypatch.setitem(gfx._kick, "at", -1e9)
    hud_ = types.SimpleNamespace(_state="paused", _activity=None, hidden=False, chat=None)
    far = types.SimpleNamespace(x=100.0, y=100.0)
    now = 1000.0
    assert not n._unchanged(hud_, far, now)                   # the first look is a full one
    assert n._unchanged(hud_, far, now + 1)                   # nothing changed: ~0.1 ms instead of ~5
    hud_._state = "awake"
    assert not n._unchanged(hud_, far, now + 2)
    assert n._unchanged(hud_, far, now + 3)
    assert not n._unchanged(hud_, far, now + 3 + n.FULL_EVERY + 0.1)    # a full look now and then anyway
    gfx.kick()
    assert not n._unchanged(hud_, far, now + 9)               # right after a kick: always full


def test_the_sharing_keeper_looks_again_only_when_something_changed(monkeypatch):
    shown = []
    monkeypatch.setattr(sharing, "_indicator", lambda on: shown.append(on))
    monkeypatch.setitem(sharing._applied, "key", None)
    sharing.apply()
    sharing.apply()
    sharing.apply()
    assert len(shown) == 1                                    # the same windows, the same wish: nothing to do
    sharing.apply(force=True)                                 # the orb changed (emotes): the dot follows
    assert len(shown) == 2


def test_the_hover_zone_is_a_tracking_area_not_a_poll():
    view = gfx._HotView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 40, 40))
    view.updateTrackingAreas()
    areas = list(view.trackingAreas())
    assert len(areas) == 1
    options = areas[0].options()
    assert options & AppKit.NSTrackingMouseEnteredAndExited and options & AppKit.NSTrackingActiveAlways
    before = gfx._kick["at"]
    view.mouseEntered_(None)
    assert gfx._kick["at"] > before


def test_the_hover_zone_never_keeps_a_click():
    """The zone is a window: armed, it would take clicks meant for the app under the orb's corners or a menu bar
    item under the notch's wings. The pointer arriving disarms it (clicks go through), leaving arms it again."""
    zone = gfx.HotZone(AppKit.NSStatusWindowLevel)
    try:
        zone.place(-9000, -9000, 40, 40)                       # far from the pointer
        assert zone.armed and not zone.panel.ignoresMouseEvents()
        zone.panel.contentView().mouseEntered_(None)           # the pointer arrives
        assert not zone.armed and zone.panel.ignoresMouseEvents()
        zone.place(-9000, -9000, 40, 40)                       # its owner's next tick: the pointer is elsewhere
        assert zone.armed and not zone.panel.ignoresMouseEvents()
    finally:
        zone.hide()


def test_a_hover_zone_placed_under_a_resting_pointer_keeps_no_click():
    zone = gfx.HotZone(AppKit.NSStatusWindowLevel)
    mouse = AppKit.NSEvent.mouseLocation()
    try:
        zone.place(mouse.x - 20, mouse.y - 20, 40, 40)          # no entering will come for a pointer already there
        assert not zone.armed and zone.panel.ignoresMouseEvents()
        zone.hide()
        zone.place(mouse.x - 20, mouse.y - 20, 40, 40)          # back after a Space change
        assert not zone.armed
    finally:
        zone.hide()


def test_a_notch_that_is_not_on_takes_its_hover_zone_away():
    n = notch.Notch.__new__(notch.Notch)
    hidden = []
    n._hot = types.SimpleNamespace(hide=lambda: hidden.append(1))
    n.hud, n.phase = types.SimpleNamespace(_built=True), "off"
    n.tick()
    assert hidden == [1]                                       # no click-eating patch left over the menu bar


def test_a_closed_notch_looks_at_its_battery_every_few_seconds(monkeypatch):
    target = _ticker()
    timer = gfx.pace(notch_battery._pace, "timer", target, "tick:", 1.0, common=True)
    monkeypatch.setattr(notch_battery, "_timer", [target, timer])
    monkeypatch.setattr(notch_battery, "_views", [])
    try:
        monkeypatch.setitem(gfx._kick, "at", -1e9)            # no kick lately
        notch_battery._tick()
        assert abs(notch_battery._pace.timer.timeInterval() - notch_battery.IDLE_EVERY) < 1e-6
        gfx.kick()                                             # the notch opening
        notch_battery._tick()
        assert abs(notch_battery._pace.timer.timeInterval() - 1.0) < 1e-6
    finally:
        notch_battery._pace.timer.invalidate()


def test_the_lesson_overlay_ticks_only_during_a_lesson(monkeypatch):
    """It ticked 60 times a second all day to see whether a lesson had started."""
    fx = teach_fx.TeachFX()
    fx.ticker, fx.timer = teach_fx._FxTicker.alloc().initWithOwner_(fx), None
    monkeypatch.setattr(fx, "_state", lambda: (False, False, 0))
    fx._wake()                                                 # a lesson may have started: look
    assert fx.timer is not None and fx.timer.isValid()
    fx.tick()                                                  # none: stop
    assert fx.timer is None


def test_the_music_driver_slows_down_with_no_player_on_screen(monkeypatch):
    monkeypatch.setattr(music_player, "_views", [])
    monkeypatch.setattr(music_player, "_compact", {})
    monkeypatch.setitem(gfx._kick, "at", -1e9)
    driver = music_player._Driver()
    driver.start()
    try:
        assert abs(driver.timer.timeInterval() - 0.5) < 1e-6
        driver.tick()
        assert abs(driver.timer.timeInterval() - gfx.STANDBY) < 1e-6   # was twice a second, then every 5 s
        gfx.kick()                                             # a song started
        assert abs(driver.timer.timeInterval() - 0.5) < 1e-6
    finally:
        driver.timer.invalidate()


def test_with_no_claude_code_running_the_agent_watcher_reads_nothing(monkeypatch):
    w = agent_watch.Watcher()
    read = []
    monkeypatch.setattr(w, "_scan", lambda now: read.append("scan"))
    monkeypatch.setattr(w, "_read", lambda f: read.append("read"))
    monkeypatch.setattr(w, "_codex_titles", lambda: None)
    running = [True]
    monkeypatch.setattr(agent_watch, "_agent_processes", lambda: running[0])
    monkeypatch.setattr(agent_watch, "ALIVE_EVERY", 0.0)
    w._last_scan = 0.0
    w._pass()
    assert read == ["scan"]                                    # Claude Code running: watched as before
    running[0] = False
    w._last_scan = 0.0
    w._pass()                                                  # it just quit: one more pass for its last lines
    w._last_scan = 0.0
    read.clear()
    w._pass()
    w._pass()
    assert "scan" not in read                                  # none running: no folders scanned
    assert w._poll_wait() == agent_watch.ALIVE_EVERY


def test_mail_quit_during_a_check_is_closed_again(monkeypatch):
    sent = []
    monkeypatch.setattr(email_remote, "osascript", lambda script, timeout=60: (sent.append(script) or True, "ok"))
    monkeypatch.setattr(email_remote, "_mail_age", lambda: 0.5)             # Mail started during the check
    email_remote.mail_osascript('tell application "Mail" to get name')
    assert "to quit" in sent[-1] and "is running" in sent[-1]               # closed again, never launched for it
    sent.clear()
    monkeypatch.setattr(email_remote, "_mail_age", lambda: 3600.0)          # open for an hour: the user's
    email_remote.mail_osascript('tell application "Mail" to get name')
    assert len(sent) == 1                                                    # just the check
    assert email_remote.MAIL_POLL >= 900                                     # Mail is checked every 15 minutes


# --- the Gemini connection -------------------------------------------------------------------------------------

class _Session:
    def __init__(self):
        self.closed = 0

    async def close(self):
        self.closed += 1


def _mint():
    m = session_mod.Mint.__new__(session_mod.Mint)
    m.paused, m.hands_free, m.meet, m._busy, m._ptt = True, True, None, False, False
    m._pending_text, m._tool_task, m.session = [], None, _Session()
    m.audio, m.audio_in = types.SimpleNamespace(playing=False), queue.Queue()
    m._last_active = m._server_at = 0.0
    m._restarting = False
    m.printed = []
    m._print = m.printed.append
    m._state = lambda *a, **k: pytest.fail("a resting connection is not an outage")
    return m


def test_why_the_connection_is_needed():
    m = _mint()
    assert m._link_needed() == ""
    m.paused = False
    assert m._link_needed() == "listening"                    # the wake word streams through it
    m.paused = True
    m._pending_text.append("what's on my calendar")
    assert m._link_needed() == "a request"


def test_paused_and_quiet_the_connection_rests(monkeypatch):
    m = _mint()
    m.REST_AFTER, m.REST_LOOK = 0.0, 0.01
    session = m.session

    async def go():
        m.loop = asyncio.get_running_loop()
        with pytest.raises(ConnectionResetError):
            await asyncio.wait_for(m._rest_watch(), 2)
    asyncio.run(go())
    assert m._resting_link and session.closed == 1 and m.session is None   # typed now: waits for the next one
    asyncio.run(m._backoff(ConnectionResetError("resting"), 1))   # no outage caption, no retry clock
    assert m.session is None


def test_the_quiet_clock_outlives_a_reconnect():
    m = _mint()
    m.REST_AFTER, m.REST_LOOK = 100.0, 0.01
    m._quiet_since = time.monotonic() - 150                  # quiet for 2.5 minutes, over two connections

    async def go():
        m.loop = asyncio.get_running_loop()
        with pytest.raises(ConnectionResetError):
            await asyncio.wait_for(m._rest_watch(), 2)       # a new connection's watcher: rests at once
    asyncio.run(go())
    assert m._resting_link


def test_busy_it_stays_connected():
    m = _mint()
    m.REST_AFTER, m.REST_LOOK = 0.0, 0.01
    m.audio.playing = True                                    # Mint is talking

    async def go():
        m.loop = asyncio.get_running_loop()
        await asyncio.wait_for(m._rest_watch(), 0.1)
    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(go())
    assert not m._resting_link and m.session.closed == 0


def test_a_typed_request_brings_the_connection_back_at_once():
    m = _mint()
    m._resting_link = True

    async def go():
        m.loop = asyncio.get_running_loop()
        waiting = asyncio.create_task(m._until_needed())
        await asyncio.sleep(0.05)
        assert not waiting.done()
        m._pending_text.append("hi")
        m.stir()
        started = time.monotonic()
        await asyncio.wait_for(waiting, 2)
        return time.monotonic() - started
    took = asyncio.run(go())
    assert took < 0.5 and not m._resting_link                 # stir: not the next once-a-second look
    assert any("connecting again: a request" in line for line in m.printed)


# --- apps nobody asked for ---------------------------------------------------------------------------------------

def test_mac_control_music_never_opens_apple_music(monkeypatch):
    monkeypatch.setattr(macctl, "_osa", lambda *a, **k: pytest.fail("no AppleScript to a player"))
    monkeypatch.setattr(music, "_running_apps", lambda: set())
    monkeypatch.setattr(music, "resume", lambda app="": pytest.fail("nothing started"))
    assert "closed" in macctl.music("resume")
    assert macctl.music("pause").startswith("Nothing is playing")
    asked = []
    monkeypatch.setattr(fastinput, "_player", lambda action: asked.append(action) or f"{action}d")
    assert macctl.music("next") == "nextd" and asked == ["next"]


def _timeline_browser(monkeypatch, private=False, url="https://x.dev"):
    asked = []
    monkeypatch.setattr(timeline, "_browser_entry",
                        lambda app, bundle, title, entry: asked.append(title) or ({**entry, "url": url} if url else entry))
    monkeypatch.setattr(timeline, "_incognito", lambda name, bundle="": private)
    monkeypatch.setattr(timeline, "_tab_seen", {"bundle": "", "title": "", "entry": None})
    return asked


def test_the_timeline_asks_the_browser_once_per_page(monkeypatch):
    asked = _timeline_browser(monkeypatch)
    entry = {"app": "Google Chrome", "title": "Docs"}
    for _ in range(5):                                        # 75 s on the same page
        got = timeline._browser_cached(None, "com.google.Chrome", "Docs", dict(entry))
    assert asked == ["Docs"] and got["url"] == "https://x.dev"
    timeline._browser_cached(None, "com.google.Chrome", "Mail", dict(entry, title="Mail"))
    assert asked == ["Docs", "Mail"]


def test_a_private_window_with_a_seen_title_is_still_private(monkeypatch):
    _timeline_browser(monkeypatch)
    entry = {"app": "Google Chrome", "title": "Dashboard"}
    timeline._browser_cached(None, "com.google.Chrome", "Dashboard", dict(entry))
    monkeypatch.setattr(timeline, "_incognito", lambda name, bundle="": True)   # an Incognito window, same title
    assert timeline._browser_cached(None, "com.google.Chrome", "Dashboard", dict(entry))["title"] == \
        "(a private window)"


def test_a_page_seen_before_another_app_is_looked_up_again(monkeypatch):
    asked = _timeline_browser(monkeypatch)
    entry = {"app": "Google Chrome", "title": "Untitled document"}
    timeline._browser_cached(None, "com.google.Chrome", "Untitled document", dict(entry))
    monkeypatch.setitem(timeline._tab_seen, "at", time.time() - timeline.HEARTBEAT - 1)   # long ago
    timeline._browser_cached(None, "com.google.Chrome", "Untitled document", dict(entry))
    assert len(asked) == 2                                    # a generic title may be another document by now


def test_a_failed_page_lookup_is_tried_again(monkeypatch):
    asked = _timeline_browser(monkeypatch, url="")
    entry = {"app": "Google Chrome", "title": "Docs"}
    timeline._browser_cached(None, "com.google.Chrome", "Docs", dict(entry))
    timeline._browser_cached(None, "com.google.Chrome", "Docs", dict(entry))
    assert asked == ["Docs", "Docs"]


def test_browser_scripts_run_only_while_the_browser_runs():
    script = harness_tools._if_running("com.google.Chrome", 'tell application "Google Chrome" to return 1')
    assert script.startswith('if application id "com.google.Chrome" is running then\nreturn run script "')
    assert '\\"Google Chrome\\"' in script                     # text until it runs: compiling it can't launch


class _Folder:
    def __init__(self):
        self.listed, self.mtime = 0, 1

    def stat(self):
        return types.SimpleNamespace(st_mtime_ns=self.mtime)

    def iterdir(self):
        self.listed += 1
        return iter([])

    def __str__(self):
        return "/tmp/shots"


def test_the_screenshot_folder_is_listed_only_when_it_changed(monkeypatch):
    folder = _Folder()
    monkeypatch.setattr(clip_tools, "_save_folder", lambda: folder)
    monkeypatch.setattr(clip_tools, "_folder_seen", {"since": time.time(), "names": set(), "checked": 0.0})
    for _ in range(3):
        clip_tools._folder_seen["checked"] = 0.0
        clip_tools._screenshots_saved()
    assert folder.listed == 1
    folder.mtime = 2                                          # a new screenshot
    clip_tools._folder_seen["checked"] = 0.0
    clip_tools._screenshots_saved()
    assert folder.listed == 2


def test_the_screenshot_folder_is_read_without_a_process(monkeypatch):
    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("no `defaults` process"))
    assert clip_tools._save_folder().is_dir()


def test_a_shot_that_is_on_the_clipboard_too_is_kept_once_as_a_screenshot(monkeypatch, tmp_path):
    """Mint Shots saves a picture and copies it, the same bytes: one row, whichever is seen first, and "the last screenshot" finds it."""
    import ctypes

    from PIL import Image
    folder = tmp_path / "Desktop"
    folder.mkdir()

    def shot(name, colour, marked=True):
        path = folder / name
        Image.new("RGB", (4, 4), colour).save(folder / ".new", "PNG", dpi=(144, 144))
        if marked:
            assert ctypes.CDLL(None).setxattr(str(folder / ".new").encode(), b"app.heymint.copied", b"1", ctypes.c_size_t(1), ctypes.c_uint32(0), 0) == 0
        (folder / ".new").rename(path)
        return path.read_bytes()

    def look():
        clip_tools._folder_seen.update(checked=0.0, stamp=None)
        clip_tools._screenshots_saved()

    def copied(png):
        clip_tools._remember({"kind": "image", "png": png, "label": "image 4x4"})
    monkeypatch.setattr(clip_tools, "STORE", tmp_path / "clipboard")
    monkeypatch.setattr(clip_tools, "HISTORY", [])
    monkeypatch.setattr(clip_tools, "_loaded", True)
    monkeypatch.setattr(clip_tools, "_pending_label", {})
    monkeypatch.setattr(clip_tools, "_wanted", lambda entry: True)
    monkeypatch.setattr(clip_tools, "_save_folder", lambda: folder)
    monkeypatch.setattr(clip_tools, "_folder_seen", {"since": time.time() - 60, "names": set(), "checked": 0.0})
    rows = lambda: [(h["kind"], h["source"], h.get("file", "").rsplit("/", 1)[-1]) for h in clip_tools.HISTORY]  # noqa: E731

    shot("Screenshot one.png", "red", marked=False)                      # macOS's own
    look()
    copied(shot("Screenshot two.png", "blue"))                           # the clipboard is seen first, and a text is copied after it
    clip_tools._remember({"kind": "text", "text": "later", "label": "later"})
    look()
    expected = [("text", "you", ""), ("image", "screenshot", "Screenshot two.png"), ("image", "screenshot", "Screenshot one.png")]
    assert rows() == expected
    three = shot("Screenshot three.png", "green")                        # ... or the file
    look()
    copied(three)
    assert rows() == [("image", "screenshot", "Screenshot three.png"), *expected]
    copied(shot("Screenshot three.png", "black"))                        # drawn on, saved and copied again: the newest is the last screenshot
    look()
    look()
    assert [row[1] for row in rows()] == ["screenshot", "screenshot", "you", "screenshot", "screenshot"]
    for marked, colour, old in ((False, "red", "one"), (True, "blue", "two")):       # the same thing again, long after: a new screenshot
        next(h for h in clip_tools.HISTORY if h.get("file", "").endswith(f"{old}.png"))["at"] -= 3600
        shot(f"Screenshot {old} again.png", colour, marked)
        look()
        assert rows()[0][2] == f"Screenshot {old} again.png" and time.time() - clip_tools.HISTORY[0]["at"] < 60 and len(rows()) == 5
