# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The fn key opens the Emoji & Symbols picker (macOS "Press globe key to"): the one-click fix and the paste guard.
Fakes only: no real windows, keys, defaults or apps."""
import time

try:
    from mint.voice import dictation, fn_key
except ImportError:
    from mint import dictation, fn_key


def _win(owner, name="", layer=0):
    return {"kCGWindowOwnerName": owner, "kCGWindowName": name, "kCGWindowLayer": layer}


def test_needs_fix_only_for_fn_and_not_do_nothing():
    assert fn_key.needs_fix("fn", usage=None)          # unset: the OS default, often Emoji
    assert fn_key.needs_fix("fn", usage=2)
    assert fn_key.needs_fix("fn", usage=1)
    assert not fn_key.needs_fix("fn", usage=0)
    assert not fn_key.needs_fix("right_option", usage=2)
    assert not fn_key.needs_fix("", usage=2)


def test_fix_runs_both_commands_in_order_off_the_main_thread(monkeypatch):
    import threading
    ran, threads, done = [], [], []
    monkeypatch.setattr(fn_key, "_run", lambda argv: ran.append(argv) or threads.append(threading.current_thread()) or True)
    t = fn_key.fix(lambda ok: done.append(ok))
    t.join(2)
    assert ran[0] == ["/usr/bin/defaults", "write", "com.apple.HIToolbox", "AppleFnUsageType", "-int", "0"]
    assert ran[1] == ["/System/Library/PrivateFrameworks/SystemAdministration.framework/Resources/activateSettings", "-u"]
    assert done == ["fixed"] and threads[0] is not threading.main_thread()


def test_fix_reports_failure_and_skips_activate(monkeypatch):
    ran = []
    monkeypatch.setattr(fn_key, "_run", lambda argv: ran.append(argv) or False)
    done = []
    fn_key.fix(lambda ok: done.append(ok)).join(2)
    assert done == ["failed"] and len(ran) == 1


def _front(pid, name="", bundle=""):
    return lambda: (pid, name, bundle)


def test_picker_is_found_by_several_names_without_titles():
    assert fn_key.picker_open([_win("CharacterPalette", "Emoji & Symbols", 20)])
    assert fn_key.picker_open([_win("Character Palette")])           # (no title: Screen Recording not granted)
    assert fn_key.picker_open([_win("Mint", "Emoji & Symbols")])
    assert not fn_key.picker_open([_win("Safari", "Apple"), _win("Mint", "")])
    assert not fn_key.picker_open([])
    assert fn_key.picker_in_front((5, "TextInputUIAgent", ""))
    assert fn_key.picker_in_front((5, "", "com.apple.CharacterPaletteIM"))
    assert not fn_key.picker_in_front((5, "Google Chrome", "com.google.Chrome"))


def test_esc_only_when_the_picker_is_in_front(monkeypatch):
    """An ordinary Character Viewer left open must never get an Esc sent into Chrome / vim."""
    calls = []
    out = fn_key.dismiss_picker(7, front=_front(7, "Google Chrome", "com.google.Chrome"),
                                escape=lambda: calls.append("esc"), activate=lambda pid: calls.append("act"),
                                sleep=lambda s: None)
    assert out is None and calls == []


def test_one_esc_one_look_then_the_app_comes_back(monkeypatch):
    seen = [(900, "CharacterPalette", ""), (900, "Dock", ""), (1, "Finder", ""), (42, "Notes", "")]
    calls = []
    out = fn_key.dismiss_picker(42, front=lambda: seen.pop(0) if len(seen) > 1 else seen[0],
                                escape=lambda: calls.append("esc"), activate=lambda pid: calls.append(("act", pid)),
                                sleep=lambda s: None)
    assert out == fn_key.READY and calls == ["esc", ("act", 42)]


def test_a_picker_that_stays_gets_one_esc_only(monkeypatch):
    calls = []
    out = fn_key.dismiss_picker(42, front=_front(900, "CharacterPalette"), escape=lambda: calls.append("esc"),
                                activate=lambda pid: calls.append("act"), sleep=lambda s: None)
    assert out == fn_key.STUCK and calls == ["esc"]               # no loop, no re-activation


def test_never_reactivates_the_pickers_own_pid(monkeypatch):
    seen = [(900, "CharacterPalette", ""), (900, "Dock", "")]
    calls = []
    out = fn_key.dismiss_picker(900, front=lambda: seen.pop(0) if len(seen) > 1 else seen[0],
                                escape=lambda: calls.append("esc"), activate=lambda pid: calls.append("act"),
                                sleep=lambda s: None)
    assert out == fn_key.READY and "act" not in calls


def test_stuck_when_the_app_never_comes_back(monkeypatch):
    seen = [(900, "CharacterPalette", "")]
    state = {"n": 0}

    def look():
        state["n"] += 1
        return (900, "CharacterPalette", "") if state["n"] == 1 else (1, "Finder", "")
    calls = []
    out = fn_key.dismiss_picker(42, front=look, escape=lambda: calls.append("esc"),
                                activate=lambda pid: calls.append("act"), sleep=lambda s: None)
    assert out == fn_key.STUCK and calls == ["esc", "act"]        # waited for the app (bounded), then gave up


def test_fix_says_relogin_when_activate_fails(monkeypatch):
    results = iter([True, False])
    monkeypatch.setattr(fn_key, "_run", lambda argv: next(results))
    done = []
    fn_key.fix(lambda state: done.append(state)).join(2)
    assert done == ["relogin"]


def test_paste_keeps_the_text_on_the_clipboard_when_the_app_is_not_back(monkeypatch):
    order = []
    monkeypatch.setattr(fn_key, "dismiss_picker", lambda pid, **k: fn_key.STUCK)
    try:
        from mint.tools import fastinput
        from mint.tools import everyday as skills
    except ImportError:
        from mint import fastinput, everyday as skills
    monkeypatch.setattr(fastinput, "has_accessibility", lambda: True)
    monkeypatch.setattr(fastinput, "press_key", lambda *a, **k: order.append("press"))
    board = []

    class Board:
        def clearContents(self): pass
        def setString_forType_(self, text, t): board.append(text)
    monkeypatch.setattr(dictation, "_general_board", lambda: Board())
    dictation._state.clear()
    dictation._state.update(mode="writing", app_pid=99)
    assert dictation._paste("hello") == dictation.COPIED
    assert order == [] and board == ["hello"] and "note" not in dictation._state
    dictation._state.clear()


def test_an_exception_in_the_guard_is_stuck_not_a_blind_paste(monkeypatch):
    order, board = [], []

    def boom(pid, **k):
        raise RuntimeError("window list failed")
    monkeypatch.setattr(fn_key, "dismiss_picker", boom)
    try:
        from mint.tools import fastinput
    except ImportError:
        from mint import fastinput
    monkeypatch.setattr(fastinput, "has_accessibility", lambda: True)
    monkeypatch.setattr(fastinput, "press_key", lambda *a, **k: order.append("press"))

    class Board:
        def clearContents(self): pass
        def setString_forType_(self, text, t): board.append(text)
    monkeypatch.setattr(dictation, "_general_board", lambda: Board())
    dictation._state.clear()
    assert dictation._paste("hello") == dictation.COPIED and order == [] and board == ["hello"]


def test_paste_without_accessibility_is_failed(monkeypatch):
    try:
        from mint.tools import fastinput
    except ImportError:
        from mint import fastinput
    monkeypatch.setattr(fastinput, "has_accessibility", lambda: False)
    assert dictation._paste("x") == dictation.FAILED


def test_re_paste_tool_uses_the_current_front_app_and_tells_the_results_apart(monkeypatch):
    monkeypatch.setattr(dictation, "last", lambda n=1: [{"text": "old words", "at": time.time()}])
    monkeypatch.setattr(dictation, "_front_pid", lambda: 777)
    seen = []
    for result, words in ((dictation.PASTED, "Pasted"), (dictation.COPIED, "paste with ⌘V"), (dictation.FAILED, "Accessibility")):
        monkeypatch.setattr(dictation, "_paste", lambda text, app_pid=None, before=None, r=result: seen.append((app_pid, before)) or r)
        assert words in dictation.tool({"paste": True})
    assert seen == [(777, None)] * 3                  # the front app now, no picker baseline (no fn tap of ours)


def _picker(wid, owner="CharacterPalette", size=300):
    return {"kCGWindowNumber": wid, "kCGWindowOwnerName": owner, "kCGWindowLayer": 101,
            "kCGWindowBounds": {"Width": size, "Height": size}}


def test_a_picker_that_appeared_during_the_dictation_gets_one_esc_even_if_not_frontmost():
    shown = [[_picker(5)], []]                       # appears, then gone after the Esc
    before = fn_key.snapshot_pickers([])
    calls = []
    out = fn_key.dismiss_picker(42, before=before, front=_front(42, "Notes"),
                                windows=lambda: shown.pop(0) if len(shown) > 1 else shown[0],
                                escape=lambda: calls.append("esc"), activate=lambda pid: calls.append("act"),
                                sleep=lambda s: None)
    assert out == fn_key.READY and calls == ["esc"]   # the user's app was already in front: nothing to bring back


def test_a_picker_already_open_before_is_left_alone():
    windows = [_picker(5)]
    before = fn_key.snapshot_pickers(windows)
    calls = []
    out = fn_key.dismiss_picker(42, before=before, front=_front(42, "Notes"), windows=lambda: windows,
                                escape=lambda: calls.append("esc"), activate=lambda pid: None, sleep=lambda s: None)
    assert out is None and calls == []


def test_tiny_helper_windows_are_not_the_picker():
    assert fn_key.snapshot_pickers([_picker(1, "TextInputUIAgent", size=20)]) == frozenset()
    assert fn_key.snapshot_pickers([_picker(2, "TextInputUIAgent", size=300)]) == frozenset({2})
    assert fn_key.snapshot_pickers([{"kCGWindowOwnerName": "Safari", "kCGWindowNumber": 3}]) == frozenset()


def test_an_appeared_picker_that_stays_is_stuck_after_one_esc():
    calls = []
    out = fn_key.dismiss_picker(42, before=frozenset(), front=_front(42, "Notes"), windows=lambda: [_picker(5)],
                                escape=lambda: calls.append("esc"), activate=lambda pid: None, sleep=lambda s: None)
    assert out == fn_key.STUCK and calls == ["esc"]


def test_dictation_takes_the_picker_baseline_when_the_key_goes_down(monkeypatch):
    monkeypatch.setattr(fn_key, "snapshot_pickers", lambda windows=None: frozenset({9}))
    monkeypatch.setattr(dictation._rec, "begin", lambda: False)
    monkeypatch.setattr(dictation, "_front_app", lambda: "")
    monkeypatch.setattr(dictation, "_front_pid", lambda: 1)
    monkeypatch.setattr(dictation, "_live_start", lambda: None)
    dictation._state.clear()
    dictation.prime()
    dictation.start()
    assert dictation._state["picker_before"] == frozenset({9})
    dictation._state.clear()


def test_paste_closes_the_picker_before_the_paste(monkeypatch):
    order = []
    monkeypatch.setattr(fn_key, "dismiss_picker", lambda pid, **k: order.append(("dismiss", pid)) or fn_key.READY)
    try:
        from mint.tools import fastinput
        from mint.tools import everyday as skills
    except ImportError:
        from mint import fastinput, everyday as skills
    monkeypatch.setattr(fastinput, "has_accessibility", lambda: True)
    monkeypatch.setattr(fastinput, "press_key", lambda *a, **k: order.append(("press",) + a))

    class Board:
        def clearContents(self): pass
        def setString_forType_(self, *a): order.append("set")

    class Clip:
        board = Board()
        def __enter__(self): return self
        def __exit__(self, *a): pass
    monkeypatch.setattr(skills, "_Clipboard", Clip)
    monkeypatch.setattr(time, "sleep", lambda s: None)
    dictation._state.clear()
    dictation._state.update(mode="writing", app="Notes", app_pid=99)
    assert dictation._paste("hello") == dictation.PASTED
    assert order[0] == ("dismiss", 99)
    assert order.index("set") > 0 and ("press", "v", ["command"]) in order


def test_start_remembers_the_front_app_pid(monkeypatch):
    monkeypatch.setattr(dictation, "_front_app", lambda: "Notes")
    monkeypatch.setattr(dictation, "_front_pid", lambda: 321)
    monkeypatch.setattr(dictation, "_live_start", lambda: None)
    monkeypatch.setattr(dictation._rec, "begin", lambda: True)
    dictation._state.clear()
    dictation.start()
    assert dictation._state["app_pid"] == 321 and dictation._state["app"] == "Notes"
    dictation._state.clear()


def test_settings_row_only_when_fn_needs_it_and_fix_updates_it(monkeypatch):
    try:
        from mint.ui import settings_speech
        from mint.core import prefs
    except ImportError:
        from mint import settings_speech, prefs
    monkeypatch.setitem(settings_speech._fn, "state", "")
    monkeypatch.setattr(prefs, "get", lambda k, *a: {"dictate": "fn"} if k == "shortcuts" else None)
    monkeypatch.setattr(fn_key, "current_usage", lambda: 2)
    monkeypatch.setattr(fn_key, "dictation_shortcut", lambda hotkeys="read": None)     # (never read this Mac's settings)
    recorded = []
    monkeypatch.setattr(fn_key, "record", lambda answer, now=None, relogin=False: recorded.append(answer))   # (nor write them)
    assert settings_speech._fn_wanted()
    monkeypatch.setattr(fn_key, "current_usage", lambda: 0)
    assert not settings_speech._fn_wanted()
    monkeypatch.setattr(prefs, "get", lambda k, *a: {"dictate": "right_option"} if k == "shortcuts" else None)
    monkeypatch.setattr(fn_key, "current_usage", lambda: 2)
    assert not settings_speech._fn_wanted()
    # the click: off the main thread, then the row says fixed
    monkeypatch.setattr(prefs, "get", lambda k, *a: {"dictate": "fn"} if k == "shortcuts" else None)
    ran = []
    monkeypatch.setattr(fn_key, "_run", lambda argv: ran.append(argv) or True)
    monkeypatch.setattr(settings_speech.AppHelper, "callAfter", lambda fn, *a: fn())
    refreshed = []
    win = type("W", (), {"refresh": lambda self, keep_scroll=False: refreshed.append(1)})()
    settings_speech._fix_fn(win)
    for _ in range(100):
        if settings_speech._fn["state"] == "fixed":
            break
        time.sleep(0.02)
    assert settings_speech._fn["state"] == "fixed" and len(ran) == 2 and len(refreshed) >= 2
    assert recorded == ["done"]
    settings_speech._fn["state"] = ""


# --- the one-click offer: ask once, in plain words ----------------------------------------------------------------

def _hotkeys(enabled, params):
    return {"164": {"enabled": enabled, "value": {"parameters": params, "type": "standard"}}}


FN_TWICE = [65535, 65535, 8388608]


def test_dictation_shortcut_conflict_only_when_enabled_and_on_fn():
    assert fn_key.shortcut_conflict("fn", hotkeys=_hotkeys(1, FN_TWICE))
    assert not fn_key.shortcut_conflict("fn", hotkeys=_hotkeys(0, FN_TWICE))                  # switched off
    assert not fn_key.shortcut_conflict("fn", hotkeys=_hotkeys(1, [65535, 65535, 0]))         # another key
    assert not fn_key.shortcut_conflict("fn", hotkeys={})
    assert not fn_key.shortcut_conflict("right_option", hotkeys=_hotkeys(1, FN_TWICE))


def _state(monkeypatch, value):
    monkeypatch.setattr(fn_key, "_offer", lambda now=None: value)


def test_offer_is_made_once_then_a_not_now_is_respected(monkeypatch):
    kw = dict(usage=2, hotkeys={})
    _state(monkeypatch, {})
    assert fn_key.should_offer("fn", "auto", **kw)                       # never asked
    _state(monkeypatch, {"answer": "declined", "at": 1000.0})
    assert not fn_key.should_offer("fn", "auto", now=1000.0 + 5 * 86400, **kw)       # no nagging at start / onboarding
    assert not fn_key.should_offer("fn", "happened", now=1000.0 + 3600, **kw)        # not twice in one day
    assert fn_key.should_offer("fn", "happened", now=1000.0 + 86400 + 1, **kw)       # the problem really happened again
    _state(monkeypatch, {"answer": "done", "at": 1000.0})
    assert not fn_key.should_offer("fn", "auto", **kw)
    assert fn_key.should_offer("fn", "happened", **kw)                   # fixed once, undone since (an OS update)


def test_no_offer_without_a_problem(monkeypatch):
    _state(monkeypatch, {})
    assert not fn_key.should_offer("fn", "auto", usage=0, hotkeys={})
    assert not fn_key.should_offer("right_option", "happened", usage=2, hotkeys={})
    assert fn_key.should_offer("fn", "auto", usage=0, hotkeys=_hotkeys(1, FN_TWICE))  # only the shortcut is in the way


def test_fix_also_turns_the_dictation_shortcut_off_with_one_activate(monkeypatch):
    ran = []
    monkeypatch.setattr(fn_key, "_run", lambda argv: ran.append(argv) or True)
    monkeypatch.setattr(fn_key, "dictation_shortcut", lambda hotkeys="read": {"enabled": True, "parameters": FN_TWICE})
    done = []
    fn_key.fix(done.append, globe=True, shortcut=True).join(2)
    assert done == ["fixed"] and len(ran) == 3
    assert ran[1][:5] == ["/usr/bin/defaults", "write", "com.apple.symbolichotkeys", "AppleSymbolicHotKeys", "-dict-add"]
    assert ran[1][5] == "164" and "enabled = 0" in ran[1][6] and "8388608" in ran[1][6]
    assert ran[2][-1] == "-u"


def test_pasting_after_an_fn_tap_opened_the_picker_triggers_the_offer(monkeypatch):
    asked = []
    monkeypatch.setattr(fn_key, "OFFER_HOOK", asked.append)
    monkeypatch.setattr(fn_key, "dismiss_picker", lambda pid, **k: fn_key.READY)
    try:
        from mint.tools import fastinput
        from mint.tools import everyday as skills
    except ImportError:
        from mint import fastinput, everyday as skills
    monkeypatch.setattr(fastinput, "has_accessibility", lambda: True)
    monkeypatch.setattr(fastinput, "press_key", lambda *a, **k: None)

    class Clip:
        board = type("B", (), {"clearContents": lambda s: None, "setString_forType_": lambda s, *a: None})()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(skills, "_Clipboard", Clip)
    dictation._state.clear()
    dictation._state.update(mode="writing", app_pid=9)
    assert dictation._paste("hi") == dictation.PASTED
    assert asked == ["happened"]
    monkeypatch.setattr(fn_key, "dismiss_picker", lambda pid, **k: None)       # no picker: no question
    asked.clear()
    dictation._paste("hi")
    dictation._state.clear()
    assert asked == []


def test_offer_asks_in_plain_words_and_remembers_the_answer(monkeypatch):
    from mint.ui import fn_offer
    records, fixes, texts = [], [], []
    monkeypatch.setattr(fn_key, "should_offer", lambda key, reason: True)
    monkeypatch.setattr(fn_key, "problems", lambda key, *a: (True, False))
    monkeypatch.setattr(fn_key, "record", lambda answer, now=None, relogin=False: records.append(answer))
    assert fn_offer.offer("auto", key="fn", ask=lambda t, x: texts.append(t) or False,
                          fix=lambda *a, **k: fixes.append(k))
    assert texts == ["Let Mint set the 🌐 key for dictation?"] and records == ["pending", "declined"] and fixes == []
    records.clear()
    assert fn_offer.offer("auto", key="fn", ask=lambda t, x: True,
                          fix=lambda done, **k: (fixes.append(k), done("fixed")))
    assert fixes == [{"globe": True, "shortcut": False}] and records == ["pending", "done"]


def test_a_done_answer_is_throttled_too_and_a_relogin_fix_waits_for_the_next_boot(monkeypatch):
    kw = dict(usage=2, hotkeys={})
    _state(monkeypatch, {"answer": "done", "at": 1000.0})
    assert not fn_key.should_offer("fn", "happened", now=1000.0 + 600, **kw)         # fix not in effect yet: no modal per dictation
    assert fn_key.should_offer("fn", "happened", now=1000.0 + 86400 + 1, **kw)
    monkeypatch.setattr(fn_key, "boot_time", lambda: "111")
    _state(monkeypatch, {"answer": "done", "at": 1000.0, "boot": "111"})
    assert not fn_key.should_offer("fn", "happened", now=1000.0 + 9 * 86400, **kw)   # needs a log out and in: not before that
    monkeypatch.setattr(fn_key, "boot_time", lambda: "222")
    assert fn_key.should_offer("fn", "happened", now=1000.0 + 9 * 86400, **kw)


def test_existing_installs_without_the_onboarded_flag_still_get_the_start_offer(monkeypatch, tmp_path):
    from mint.core import prefs
    from mint.ui import fn_offer
    asked = []
    monkeypatch.setattr(fn_offer, "offer", lambda reason, **k: asked.append(reason))
    monkeypatch.setattr(prefs, "get", lambda k, *a: False if k == "onboarded" else None)
    monkeypatch.setattr(prefs, "PATH", tmp_path / "missing.json")
    fn_offer.at_start()
    assert asked == []                                   # a first run: the welcome window asks
    (tmp_path / "settings.json").write_text("{}")
    monkeypatch.setattr(prefs, "PATH", tmp_path / "settings.json")
    fn_offer.at_start()
    assert asked == ["auto"]                             # settings from before the flag existed: an existing user


def test_shortcut_off_keeps_every_parameter_and_the_type(monkeypatch):
    monkeypatch.setattr(fn_key, "dictation_shortcut", lambda hotkeys="read": {
        "enabled": True, "parameters": [65535, 65535, 8388608, 7], "type": "standard"})
    argv = fn_key._shortcut_off_argv()
    assert "(65535, 65535, 8388608, 7)" in argv[6] and "type = standard" in argv[6] and "enabled = 0" in argv[6]


def test_a_second_trigger_while_the_fix_runs_does_not_ask_again(monkeypatch):
    from mint.ui import fn_offer
    store, asked, pending_fix = {}, [], []
    monkeypatch.setattr(fn_key, "_offer", lambda now=None: store)
    monkeypatch.setattr(fn_key, "problems", lambda key, *a: (True, False))
    monkeypatch.setattr(fn_key, "needs_fix", lambda key, usage="read": True)
    monkeypatch.setattr(fn_key, "shortcut_conflict", lambda key="fn", hotkeys="read": False)

    def record(answer, now=None, relogin=False):
        store.clear()
        store.update(answer=answer, at=time.time())
    monkeypatch.setattr(fn_key, "record", record)

    def ask(t, x):
        asked.append(t)
        return True
    assert fn_offer.offer("auto", key="fn", ask=ask, fix=lambda done, **k: pending_fix.append(done))
    assert store["answer"] == "pending"                              # the fix thread has not answered yet
    assert not fn_offer.offer("auto", key="fn", ask=ask, fix=lambda *a, **k: None)
    assert not fn_offer.offer("happened", key="fn", ask=ask, fix=lambda *a, **k: None)
    assert len(asked) == 1
    pending_fix[0]("fixed")
    assert store["answer"] == "done"


def test_lite_checks_cheaply_and_only_when_it_owns_the_dictation_key(monkeypatch):
    from mint.app import lite
    from mint.core import prefs
    monkeypatch.setattr(prefs, "get", lambda k, *a: {"dictate": "fn"} if k == "shortcuts" else None)
    monkeypatch.setattr(fn_key, "should_offer", lambda key, reason="auto", **k: True)
    helper = lite.Lite.__new__(lite.Lite)
    helper.hold = None                                               # the full Mint holds the key
    assert not helper._offer_due("auto")
    helper.hold = object()
    assert helper._offer_due("auto")
    monkeypatch.setattr(fn_key, "should_offer", lambda key, reason="auto", **k: False)
    assert not helper._offer_due("auto")                             # answered: fn_offer / AppKit are never imported


def _raw(monkeypatch, value):
    monkeypatch.setattr(fn_key, "_raw_offer", lambda now=None: value)


def test_a_stale_pending_answer_does_not_suppress_the_offer(monkeypatch):
    import os
    kw = dict(usage=2, hotkeys={})
    prev = {"answer": "declined", "at": 1000.0}
    now = 200000.0
    fresh = {"answer": "pending", "at": now - 30, "pid": os.getpid(), "prev": prev}
    _raw(monkeypatch, fresh)
    assert not fn_key.should_offer("fn", "auto", now=now, **kw)                # a dialog / fix is really in progress
    assert not fn_key.should_offer("fn", "happened", now=now, **kw)
    _raw(monkeypatch, {**fresh, "at": now - 7200})                            # too old: the process died mid-way
    assert fn_key._offer(now) == prev
    assert fn_key.should_offer("fn", "happened", now=now, **kw)                # declined > a day ago: may ask again
    assert not fn_key.should_offer("fn", "auto", now=now, **kw)                # (back to "declined": respected)
    _raw(monkeypatch, {"answer": "pending", "at": now - 30, "pid": 2 ** 22 + 12345, "prev": {}})
    monkeypatch.setattr(fn_key, "_alive", lambda pid: False)                   # its process is gone
    assert fn_key._offer(now) == {}
    assert fn_key.should_offer("fn", "auto", now=now, **kw)                    # nothing answered: ask


def test_pending_keeps_the_earlier_record_and_an_exception_puts_it_back(monkeypatch):
    from mint.core import prefs
    from mint.ui import fn_offer
    store = {"fn_offer": {"answer": "done", "at": 1000.0, "boot": "111"}}
    monkeypatch.setattr(prefs, "get", lambda k, *a: store.get(k) if k != "shortcuts" else {"dictate": "fn"})
    monkeypatch.setattr(prefs, "set", lambda k, v: store.__setitem__(k, v))
    monkeypatch.setattr(fn_key, "boot_time", lambda: "222")
    monkeypatch.setattr(fn_key, "problems", lambda key, *a: (True, False))
    monkeypatch.setattr(fn_key, "should_offer", lambda key, reason="auto", **k: True)

    def boom(title, text):
        assert store["fn_offer"]["answer"] == "pending" and store["fn_offer"]["prev"]["boot"] == "111"
        raise RuntimeError("no window server")
    try:
        fn_offer.offer("happened", key="fn", ask=boom)
    except RuntimeError:
        pass
    assert store["fn_offer"] == {"answer": "done", "at": 1000.0, "boot": "111"}
    assert fn_offer._showing == [False]


def test_a_live_pending_survives_a_long_open_dialog_but_not_an_hour(monkeypatch):
    import os
    now = 500000.0
    base = {"answer": "pending", "pid": os.getpid(), "prev": {}}
    _raw(monkeypatch, {**base, "at": now - 1200})                      # 20 minutes, dialog still open, process alive
    assert fn_key._offer(now)["answer"] == "pending"
    assert not fn_key.should_offer("fn", "auto", now=now, usage=2, hotkeys={})
    _raw(monkeypatch, {**base, "at": now - 7200})
    assert fn_key._offer(now) == {}


def test_alive_rejects_non_positive_and_junk_pids():
    assert not fn_key._alive(0) and not fn_key._alive(-1) and not fn_key._alive("x") and not fn_key._alive(None)


def test_a_malformed_timestamp_is_stale_not_a_crash(monkeypatch):
    import os
    _raw(monkeypatch, {"answer": "pending", "at": "soon", "pid": os.getpid(), "prev": {"answer": "declined", "at": "n/a"}})
    assert fn_key._offer(1000.0)["answer"] == "declined"
    assert not fn_key.should_offer("fn", "auto", now=1000.0, usage=2, hotkeys={})
    _raw(monkeypatch, {"answer": "declined", "at": "never"})
    assert fn_key.should_offer("fn", "happened", now=200000.0, usage=2, hotkeys={})   # at = 0: long ago


def test_a_fix_that_raises_clears_the_pending_record(monkeypatch):
    from mint.core import prefs
    from mint.ui import fn_offer
    store = {"fn_offer": {"answer": "declined", "at": 1000.0}}
    monkeypatch.setattr(prefs, "get", lambda k, *a: store.get(k))
    monkeypatch.setattr(prefs, "set", lambda k, v: store.__setitem__(k, v))
    monkeypatch.setattr(fn_key, "problems", lambda key, *a: (True, False))
    monkeypatch.setattr(fn_key, "should_offer", lambda key, reason="auto", **k: True)

    def boom(done, **k):
        raise OSError("cannot start the thread")
    try:
        fn_offer.offer("happened", key="fn", ask=lambda t, x: True, fix=boom)
    except OSError:
        pass
    assert store["fn_offer"] == {"answer": "declined", "at": 1000.0}
