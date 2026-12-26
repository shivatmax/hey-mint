# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Nobody at the Mac, Mint's tickers rest (Dec 2026, battery: with the display asleep the clipboard was looked at every
second, the notch ticked, the agent watcher ran pgrep every 10 s and the timeline every 15 s, all night).

- powerstate answers "is anyone there?" (the display asleep, the screen locked) and "Low Power Mode?" cheaply, from
  any thread, and wakes waiting loops the moment someone is back.
- Every paced UI ticker (gfx.pace) waits AWAY_TICK while nobody looks, calm ones look half as often in Low Power
  Mode, and the display waking brings them all back at once.
- The clipboard watcher stops while nobody is there and looks at once on wake (the change count catches a copy).
- The trackers' loop sleeps for good with nothing watched, the timeline stops after writing "idle", the battery
  reading slows down, the agent watcher looks 5x less often, the resting Gemini connection looks every 10 s.
- A paused Mint with a coding agent at work: the notch's agents bar is calm (it ticked 30 times a second).
- The tickers' own attributes are class defaults (an instance-only attribute on a PyObjC object costs a walk of the
  ObjC classes on every read).
"""
import asyncio
import inspect
import queue
import threading
import time
import types

import AppKit
import pytest

try:
    from mint.app import session as session_mod
    from mint.core import powerstate
    from mint.knowledge import timeline
    from mint.tools import agent_watch, trackers
    from mint.tools import clipboard as clip_tools
    from mint.ui import gfx, hud, island, notch, notch_agents, notch_battery
except ImportError:
    from mint import agent_watch, clip_tools, gfx, hud, island, notch, notch_agents, notch_battery, powerstate
    from mint import session as session_mod
    from mint import timeline, trackers


@pytest.fixture(autouse=True)
def _no_real_display_look(monkeypatch):
    """powerstate._probe asks the window server whether the display sleeps: here never (the Mac running the tests
    may be doing either), so only what a test says (_notice, _away) decides."""
    monkeypatch.setattr(powerstate, "_probe", lambda: (False, False))


def _in_thread(fn):
    """Run fn() in a thread. -> (started, done, result): `started` is set just before fn is called, `done` when it
    returned. Waits are on events, never on a guessed number of seconds."""
    started, done, result = threading.Event(), threading.Event(), []

    def body():
        started.set()
        result.append(fn())
        done.set()
    threading.Thread(target=body, daemon=True).start()
    assert started.wait(5)
    return done, result


def _away(monkeypatch, asleep=True):
    monkeypatch.setattr(powerstate, "_probe", lambda: (asleep, False))
    powerstate._state["until"] = -1e9


def _low_power(on=True):
    powerstate._state.update(lpm=on, lpm_until=float("inf"))


def _only_here(real, fake):
    """`fake` for calls from this test's own thread; Mint's background threads (started by other tests) keep the
    real function - a patched nap or sleep must not break or spin them."""
    me = threading.get_ident()
    return lambda *a: fake(*a) if threading.get_ident() == me else real(*a)


class MintTestTickerTarget(AppKit.NSObject):
    def tick_(self, timer):
        pass


class _Owner:
    pass


# --- powerstate ---------------------------------------------------------------------------------------------------

def test_the_display_state_is_cached_and_a_notification_wins_at_once(monkeypatch):
    looks = []
    monkeypatch.setattr(powerstate, "_probe", lambda: looks.append(1) or (False, False))
    assert not powerstate.away()
    for _ in range(100):
        powerstate.away()                                     # tickers ask 30 times a second: one real look
    assert len(looks) == 1
    powerstate._notice(asleep=True)                           # NSWorkspaceScreensDidSleepNotification
    assert powerstate.away() and powerstate.display_asleep() and len(looks) == 1
    powerstate._notice(asleep=False, locked=True)             # woke to the lock screen: still nobody there
    assert powerstate.away() and not powerstate.display_asleep()
    powerstate._notice(locked=False)
    assert not powerstate.away()


def test_waking_tells_the_listeners_once_and_only_on_the_way_back():
    told = []
    powerstate.on_wake(lambda: told.append("wake"))
    powerstate._notice(asleep=True)
    powerstate._notice(asleep=True)
    assert told == []
    powerstate._notice(asleep=False)
    powerstate._notice(asleep=False)
    assert told == ["wake"]


def test_a_nap_ends_the_moment_the_display_wakes():
    powerstate._notice(asleep=True)
    gen = powerstate.generation()                             # (what a loop reads before its own look)
    done, _ = _in_thread(lambda: powerstate.nap(30.0, gen))
    powerstate._notice(asleep=False)                          # wakes it, or it ends at once if it began after
    assert done.wait(5), "the nap did not end when the display woke"
    started = time.monotonic()
    powerstate.nap(0.05)                                      # nothing changes: the whole nap
    assert time.monotonic() - started >= 0.04


def test_waiting_for_someone_returns_at_once_when_present_and_on_wake_when_not():
    assert powerstate.wait_present(5.0)                       # present: no wait at all (the test would hang if not)
    powerstate._notice(asleep=True)
    done, result = _in_thread(lambda: powerstate.wait_present(30.0))
    powerstate._notice(asleep=False)
    assert done.wait(5) and result == [True]
    powerstate._notice(asleep=True)
    assert not powerstate.wait_present(0.05)                  # still away after the timeout


def test_a_look_that_began_before_a_notification_cannot_undo_it(monkeypatch):
    """_fresh asks the window server (slow); a wake noticed while it was asking is newer than its answer."""
    def slow_probe():
        powerstate._notice(asleep=False)                      # the wake notification lands during the look
        return True, False                                    # ... and the look, taken before it, says "asleep"
    monkeypatch.setattr(powerstate, "_probe", slow_probe)
    powerstate._notice(asleep=True)
    powerstate._state["until"] = -1e9                         # the cached answer ran out: a look is due
    powerstate._fresh()
    assert not powerstate.display_asleep() and not powerstate.away()


def test_stretch_rests_every_ticker_while_away_and_only_calm_ones_in_low_power(monkeypatch):
    assert powerstate.stretch(gfx.FAST) == gfx.FAST and powerstate.stretch(gfx.CALM) == gfx.CALM
    _low_power()
    assert powerstate.stretch(gfx.FAST) == gfx.FAST           # an animation keeps its pace
    assert powerstate.stretch(gfx.CALM) == gfx.CALM * powerstate.LPM_FACTOR
    _low_power(False)
    _away(monkeypatch)
    assert powerstate.stretch(gfx.FAST) == powerstate.AWAY_TICK
    assert powerstate.stretch(120.0) == 120.0


# --- the UI tickers -------------------------------------------------------------------------------------------------

def test_paced_tickers_rest_while_away_and_a_wake_brings_them_back(monkeypatch):
    owner, target = _Owner(), MintTestTickerTarget.alloc().init()
    monkeypatch.setattr(gfx, "_power_watched", [])
    try:
        gfx.pace(owner, "_timer", target, "tick:", gfx.FAST)
        assert gfx.kick_soon in powerstate._wake_fns          # the display waking kicks every ticker
        assert abs(owner._timer.timeInterval() - gfx.FAST) < 1e-6
        powerstate._notice(asleep=True)
        gfx.pace(owner, "_timer", target, "tick:", gfx.FAST)  # its next tick: it rests
        assert abs(owner._timer.timeInterval() - powerstate.AWAY_TICK) < 1e-6
        powerstate._notice(asleep=False)
        gfx.kick()                                            # (what kick_soon runs on the main thread)
        assert abs(owner._timer.timeInterval() - gfx.FAST) < 1e-6
        assert owner._timer.fireDate().timeIntervalSinceNow() <= 0.05
        _low_power()
        gfx.pace(owner, "_timer", target, "tick:", gfx.CALM)
        assert abs(owner._timer.timeInterval() - 2 * gfx.CALM) < 1e-6
        gfx.pace(owner, "_timer", target, "tick:", gfx.FAST)
        assert abs(owner._timer.timeInterval() - gfx.FAST) < 1e-6
    finally:
        owner._timer.invalidate()


def test_a_paused_notch_with_an_agent_at_work_is_calm():
    """4 Dec: Mint paused, Claude Code working - the notch showed the agents' bar and ticked 30 times a second
    (~5% of a core). The bar updates itself and Core Animation moves it: "bar" is a calm mode."""
    source = inspect.getsource(notch.Notch.tick)
    assert 'self._calm = (mode in ("compact", "plain", "bar")' in source


def test_a_calm_notch_takes_a_full_look_when_the_agents_change(monkeypatch):
    n = notch.Notch.__new__(notch.Notch)
    n.cx, n.nw, n.top, n.nh, n.size, n.ear = 700.0, 200.0, 900.0, 32.0, (264, 32), 6.0
    n.progress = 0
    n.battery_peek_until = n.search_until = n.drag_until = n.music_peek_until = 0.0
    n._agents_hooked = True
    lead = {"key": "claude:a"}
    monkeypatch.setattr(notch.Notch, "_island", lambda self: None)
    monkeypatch.setattr(notch.Notch, "_agents_mod", lambda self: types.SimpleNamespace(_lead=lead))
    monkeypatch.setitem(gfx._kick, "at", -1e9)
    hud_ = types.SimpleNamespace(_state="paused", _activity=None, hidden=False, chat=None)
    far = types.SimpleNamespace(x=100.0, y=100.0)
    watcher = agent_watch.Watcher()
    monkeypatch.setattr(agent_watch, "watcher", watcher)
    assert not n._unchanged(hud_, far, 1000.0)
    assert n._unchanged(hud_, far, 1001.0)                    # nothing new: no full look
    watcher._dirty = True                                     # an agent wrote a line
    assert not n._unchanged(hud_, far, 1002.0)
    assert n._unchanged(hud_, far, 1003.0)
    lead["key"] = "codex:b"                                   # the bar's lead moved on
    assert not n._unchanged(hud_, far, 1004.0)


def test_tickers_read_their_own_attributes_from_the_class():
    """PyObjC looks an attribute set only on the instance up through every ObjC class first (~1-3 us a read; a
    missing one with a default, ~0.1-0.5 ms): what a ticker reads every tick is a class default."""
    assert "owner" in vars(notch.MintNotchTicker) and "owner" in vars(hud._Ticker)
    assert "owner" in vars(island._IslandTicker) and "fn" in vars(notch_agents.MintAgentTicker)
    for name in ("_mint_hot", "_mint_want", "_mint_base", "_mint_rest"):
        assert name in vars(gfx.CloseButton)
    button = gfx.close_button(None, "close:", rest=0.3, base=0.2)
    assert button._mint_rest == 0.3 and button._mint_base == 0.2 and button._mint_hot is False


# --- the background loops -------------------------------------------------------------------------------------------

def test_no_loop_sleeps_a_fixed_beat_again():
    """The loops ask powerstate how long to wait; a plain time.sleep(1.0) creeping back would tick all night."""
    for fn in (clip_tools.start_watching, timeline._loop, notch_battery._watch, trackers._loop):
        assert "time.sleep(" not in inspect.getsource(fn), fn.__qualname__


def test_the_clipboard_watcher_stops_while_nobody_is_there_and_looks_at_once_on_wake(monkeypatch):
    # The wake notice below runs every wake listener: ones that earlier tests left behind belong to event loops that
    # are closed by now ("Event loop is closed", seen in full runs). This test's wake is for the watcher alone.
    monkeypatch.setattr(powerstate, "_wake_fns", [])
    # The real keyboard/mouse idle time: a long full run with nobody at the Mac takes the "idle" branch instead.
    monkeypatch.setattr(clip_tools, "_input_idle", lambda: 0.0)
    powerstate._notice(asleep=False, locked=False)            # (an earlier test may have left "asleep" behind)
    naps = []
    monkeypatch.setattr(powerstate, "nap", _only_here(powerstate.nap, naps.append))
    clip_tools._watch_pause()
    assert naps == [clip_tools.WATCH_EVERY]
    _low_power()
    clip_tools._watch_pause()
    assert naps[-1] == clip_tools.WATCH_LOW_POWER
    _low_power(False)
    powerstate._notice(asleep=True)
    naps.clear()
    mine = []
    real_nap = powerstate.nap
    monkeypatch.setattr(powerstate, "nap",                      # (Mint's own loops from other tests keep the real one)
                        lambda s, *a: naps.append(s) if threading.get_ident() in mine else real_nap(s, *a))
    waiting = threading.Event()
    real_wait = powerstate.wait_present

    def wait_present(*a, **k):
        waiting.set()                                         # (the watcher is blocked in the wait: wake it now -
        return real_wait(*a, **k)                             # waking before it got there raced in loaded full runs)
    monkeypatch.setattr(powerstate, "wait_present", wait_present)
    done, _ = _in_thread(lambda: (mine.append(threading.get_ident()), clip_tools._watch_pause())[1])
    assert waiting.wait(5)
    time.sleep(0.05)
    powerstate._notice(asleep=False)                          # blocks while away ... then returns at once
    assert done.wait(5)                                       # ... and the next look (the change count) is at once
    assert naps == []                                         # (no timed looks in between)


def test_the_trackers_loop_sleeps_for_good_with_nothing_watched(monkeypatch):
    monkeypatch.setattr(trackers, "_trackers", {})
    assert trackers._next_wait(time.time()) is None           # Event.wait(None): no wake-ups at all
    now = time.time()
    trackers._trackers["a"] = {"id": "a", "kind": "download", "status": "watching", "checked": now}
    assert abs(trackers._next_wait(now) - 2.0) < 1e-6        # when it is due (a download: every 2 s)
    trackers._trackers["a"]["checked"] = 0
    assert trackers._next_wait(now) == 1.0                    # overdue: in a second, as before
    trackers._trackers["a"]["status"] = "done"
    assert trackers._next_wait(now) is None
    trackers._wake.clear()
    monkeypatch.setattr(trackers, "_thread", types.SimpleNamespace(is_alive=lambda: True))
    trackers._ensure_thread()                                 # add(): the loop works out its wait again
    assert trackers._wake.is_set()
    trackers._wake.clear()


def test_the_timeline_stops_after_idle_while_nobody_is_there(monkeypatch):
    calls = []
    monkeypatch.setattr(timeline, "enabled", lambda: True)
    monkeypatch.setattr(powerstate, "nap", _only_here(powerstate.nap, lambda s: calls.append(("nap", s))))
    monkeypatch.setattr(powerstate, "wait_present",
                        _only_here(powerstate.wait_present, lambda t: calls.append(("wait", t)) or True))
    monkeypatch.setitem(timeline._last, "key", "Safari|News")
    timeline._pause()
    assert calls[-1] == ("nap", timeline.EVERY)
    _away(monkeypatch)
    timeline._pause()
    assert calls[-1] == ("nap", timeline.EVERY)               # display off, idle not written yet: as before
    monkeypatch.setitem(timeline._last, "key", "idle")
    timeline._pause()
    assert calls[-1] == ("wait", timeline.AWAY_MAX)           # idle written: nothing until someone is back
    _away(monkeypatch, asleep=False)
    _low_power()
    timeline._pause()
    assert calls[-1] == ("nap", timeline.EVERY_LOW_POWER)
    monkeypatch.setattr(timeline, "enabled", lambda: False)
    waits = []
    monkeypatch.setattr(timeline, "_wake", types.SimpleNamespace(clear=lambda: None, wait=waits.append))
    timeline._pause()
    assert waits == [timeline.OFF_MAX]                        # off: asleep until the setting changes (no 15 s look)


def test_the_battery_reading_slows_down_while_nobody_sees_it(monkeypatch):
    naps = []
    monkeypatch.setattr(powerstate, "nap", _only_here(powerstate.nap, naps.append))
    notch_battery._pause()
    _low_power()
    notch_battery._pause()
    _away(monkeypatch)
    notch_battery._pause()
    assert naps == [notch_battery.POLL, notch_battery.POLL_LOW_POWER, notch_battery.POLL_AWAY]


def test_the_agent_watcher_looks_less_often_while_away_and_at_once_on_wake(monkeypatch):
    w = agent_watch.Watcher()
    w._alive = True
    assert w._poll_wait() == agent_watch.SCAN
    _low_power()
    assert w._poll_wait() == agent_watch.SCAN * agent_watch.LOW_POWER_SLOWER
    _low_power(False)
    _away(monkeypatch)
    assert w._poll_wait() == agent_watch.SCAN * agent_watch.AWAY_SLOWER
    looked = []
    monkeypatch.setattr(agent_watch, "_agent_processes", lambda: looked.append(1) or True)
    w._alive_at = time.monotonic() - agent_watch.ALIVE_EVERY - 1
    w._agents_alive()
    assert looked == []                                       # pgrep 5x less often while nobody is there
    monkeypatch.setattr(w, "_run", lambda: None)
    w.start()
    assert w.poke in powerstate._wake_fns
    w._wake.clear()
    powerstate._notice(asleep=True)
    powerstate._notice(asleep=False)
    assert w._wake.is_set()                                   # back at the Mac: a look now


# --- the resting Gemini connection ----------------------------------------------------------------------------------

def _mint():
    m = session_mod.Mint.__new__(session_mod.Mint)
    m.paused, m.hands_free, m.meet, m._busy, m._ptt = True, True, None, False, False
    m._pending_text, m._tool_task, m.session = [], None, None
    m.audio, m.audio_in = types.SimpleNamespace(playing=False), queue.Queue()
    m._last_active = m._server_at = 0.0
    m.printed = []
    m._print = m.printed.append
    m._resting_link = True
    return m


@pytest.mark.parametrize("state, expected", [("away", 15.0), ("low", 10.0), ("present", 5.0)])
def test_a_resting_connection_looks_at_the_interval_of_the_moment(monkeypatch, state, expected):
    """How long it waits between two looks is computed, not slept: the wait is captured, not waited."""
    m = _mint()
    # The moment is given straight to what the session asks: a display notice could be undone by a thread another
    # test left running (seen once in a full run), and this test is about the interval chosen, not powerstate.
    monkeypatch.setattr(powerstate, "away", lambda: state == "away")
    monkeypatch.setattr(powerstate, "low_power", lambda: state == "low")
    waits = []

    async def go():
        m.loop = asyncio.get_running_loop()
        me = asyncio.current_task()
        real_wait_for = asyncio.wait_for

        async def capture(awaitable, timeout=None):
            if asyncio.current_task() is not me:
                return await real_wait_for(awaitable, timeout)
            waits.append(timeout)
            awaitable.close()                                 # (the unawaited event.wait())
            m._pending_text.append("hi")                      # something needs the connection: the loop ends
        monkeypatch.setattr(session_mod.asyncio, "wait_for", capture)
        await m._until_needed()
    asyncio.run(go())
    assert waits == [expected] and not m._resting_link


def test_a_display_wake_stirs_a_resting_connection_at_once():
    m = _mint()
    powerstate._notice(asleep=True)

    async def go():
        m.loop = asyncio.get_running_loop()
        waiting = asyncio.create_task(m._until_needed())
        for _ in range(2000):                                 # until it rests on its stir event (event-driven)
            if getattr(m, "_stir_event", None) is not None and m.stir in powerstate._wake_fns:
                await asyncio.sleep(0)
                break
            await asyncio.sleep(0.001)
        assert not waiting.done()
        m._pending_text.append("hi")                          # (no stir: e.g. an agent's report)
        powerstate._notice(asleep=False)                      # the display wakes: stirred at once, not after 3 s
        await asyncio.wait_for(waiting, 2)
    asyncio.run(go())
    assert not m._resting_link
    assert m.stir not in powerstate._wake_fns                 # not left behind


def test_receive_waits_for_a_connection_without_spinning(monkeypatch):
    m = _mint()
    waits = []
    real_sleep = asyncio.sleep

    async def fake_sleep(seconds, *a, **k):
        waits.append(seconds)
        if len(waits) >= 8:
            raise asyncio.CancelledError
        await real_sleep(0)
    monkeypatch.setattr(session_mod.asyncio, "sleep", fake_sleep)

    async def go():
        with pytest.raises(asyncio.CancelledError):
            await m._receive()
    asyncio.run(go())
    assert waits[0] == 0.1 and waits[-1] == 2.0 and waits == sorted(waits)


def test_a_poke_or_a_question_about_agents_looks_past_the_away_slowdown(monkeypatch):
    """Audit, 4 Dec: away, a refresh() ("what are my agents doing?" from the phone) still waited out the 5x slower
    process check - an agent started meanwhile was missed for up to 50 s."""
    w = agent_watch.Watcher.__new__(agent_watch.Watcher)
    w._wake = threading.Event()
    w._alive_at, w._last_scan = time.monotonic(), time.monotonic()
    w.poke()
    assert w._alive_at < 0 and w._last_scan == 0.0 and w._wake.is_set()


def test_an_agent_report_and_a_call_stir_a_resting_connection_at_once(monkeypatch):
    """The resting connection looks every 5 s as a fallback; what needs it says so (stir)."""
    from mint.agents.runtime import Hub
    from mint.app import background
    stirred = []
    mint = types.SimpleNamespace(stir=lambda: stirred.append(1), asleep=False, session=None)
    hub = Hub.__new__(Hub)
    hub.mint, hub._outbox = mint, []

    async def quiet(*a, **k):
        return None
    monkeypatch.setattr(background, "until_quiet", quiet)
    from mint.app import telegram
    monkeypatch.setattr(telegram, "on_event", lambda *a, **k: None)
    asyncio.run(hub.tell_mint("done"))
    assert stirred == [1] and hub._outbox == ["done"]
    body = inspect.getsource(session_mod.Mint._meet_begin)
    assert "self.stir()" in body.split("self.meet = call")[1].split("\n")[1]       # a call connects the link at once
