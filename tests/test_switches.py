# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The Mac's quick switches (mint/tools/switches.py), the notch's Switches tab and Settings ▸ Mac switches. Nothing here
touches the real Mac: every way in is a fake."""
import os
import subprocess
import threading
import types

import pytest

from mint.app import instant
from mint.core import prefs
from mint.tools import mac, switches, undo

AppKit = pytest.importorskip("AppKit")


class FakeMac:
    """Preferences and Finder, as switches.py sees them."""

    def __init__(self, monkeypatch):
        self.prefs, self.ran, self.finder, self.quits = {}, [], 100, True
        self.asked = 0
        self.windows, self.recorded = ["/Volumes/Work/Documents/"], []
        monkeypatch.setattr(switches, "_pref", lambda d, k, default: self.prefs.get((d, k), default))
        monkeypatch.setattr(switches, "_write", self.write)
        monkeypatch.setattr(switches, "_finder_pid", lambda: self.finder)
        monkeypatch.setattr(switches, "_finder_windows", lambda: list(self.windows))
        monkeypatch.setattr(switches, "_quit_finder", self.quit)
        monkeypatch.setattr(switches, "_start_finder", self.start)
        monkeypatch.setattr(switches, "_osa", self.osa)
        self.keeper = None
        monkeypatch.setattr(switches, "_finder_keeper", self.keep)
        monkeypatch.setattr(switches.subprocess, "run", self.run)
        monkeypatch.setattr(switches, "QUIT", 0.1)
        monkeypatch.setattr(switches, "SETTLE", 0.1)
        monkeypatch.setattr(undo, "record", lambda *a, **k: self.recorded.append(a))
        self.scripts = []

    def write(self, domain, key, on):
        self.ran.append(("write", key, on, self.finder))
        self.prefs[(domain, key)] = on

    def quit(self, pid, again=False):
        assert pid == self.finder
        self.asked += 1
        if self.quits is True or self.quits == self.asked:
            self.finder = 0

    def keep(self):
        self.keeper = types.SimpleNamespace(on=True)
        self.keeper.terminate = lambda: setattr(self.keeper, "on", False)
        return self.keeper

    def start(self):
        self.ran.append(("start",))
        self.finder = 200

    def osa(self, script, timeout=15):
        self.scripts.append(script)
        if "autohide menu bar" in script:
            self.prefs[(switches.GLOBAL, "_HIHideMenuBar")] = script.endswith("true")
        return ""

    def run(self, argv, **_):
        self.ran.append(tuple(argv))
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")


@pytest.fixture
def fake(monkeypatch):
    return FakeMac(monkeypatch)


# --- the list -------------------------------------------------------------------------------------------------------

def test_every_switch_is_complete_and_in_one_settings_group():
    grouped = [key for _title, keys in switches.GROUPS for key in keys]
    assert sorted(grouped) == sorted(switches.KEYS) and len(set(grouped)) == len(grouped)
    for s in switches.SWITCHES:
        for name in (s.symbol, s.symbol_off):
            assert AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None) is not None, name
        assert s.title and s.hint


def test_what_shows_follows_the_defaults_until_chosen(monkeypatch):
    monkeypatch.setattr(switches, "available", lambda key: key != "true_tone")
    assert "dark_mode" in [s.key for s in switches.shown()] and not switches.shows("wifi")
    switches.show("wifi", True)
    switches.show("dark_mode", False)
    keys = [s.key for s in switches.shown()]
    assert "wifi" in keys and "dark_mode" not in keys
    assert prefs.get("switches") == {"wifi": True, "dark_mode": False}       # only what was changed
    switches.show_all(True)
    assert [s.key for s in switches.shown()] == [k for k in switches.KEYS if k != "true_tone"]
    switches.show_all(False)
    assert switches.shown() == []
    prefs.set("switches", "nonsense")                                         # a broken settings file: the defaults
    assert switches.shows("dark_mode")


# --- Finder ---------------------------------------------------------------------------------------------------------

def test_hidden_files_quits_finder_writes_while_it_is_closed_and_brings_its_windows_back(fake):
    assert switches.turn("hidden_files", True) == "Hidden files on."
    assert ("write", "AppleShowAllFiles", True, 0) in fake.ran                 # with Finder closed
    assert fake.finder == 200                                                  # and running again
    assert ("open", "-g", "/Volumes/Work/Documents/") in fake.ran
    assert fake.recorded[0][2] == {"kind": "switch", "key": "hidden_files", "on": False}


def test_a_finder_that_is_copying_is_left_alone_and_watched(fake):
    fake.quits = False
    said = switches.turn("hidden_files", True)
    assert said.startswith("FAILED") and "Finder is busy" in said
    assert not [r for r in fake.ran if r[0] == "write"] and not fake.recorded
    assert fake.keeper.on                                                       # it may quit later: started again then


def test_the_keeper_is_there_before_finder_quits_and_goes_when_it_is_back(fake, monkeypatch):
    real = fake.quit
    monkeypatch.setattr(switches, "_quit_finder", lambda pid, again=False: (fake.keeper.on or 1 / 0) and real(pid, again))
    switches.turn("hidden_files", True)
    assert not fake.keeper.on


def test_an_error_while_finder_quits_leaves_the_keeper_to_start_it(fake, monkeypatch):
    def lost(*_a, **_k):
        fake.finder = 0
        raise RuntimeError("lost")
    monkeypatch.setattr(switches, "_quit_finder", lost)
    assert switches.turn("hidden_files", True).startswith("FAILED") and fake.keeper.on


def test_folders_that_do_not_open_again_are_not_a_failed_switch(fake, monkeypatch):
    def slow(argv, **_):
        raise subprocess.TimeoutExpired(argv, 10)
    monkeypatch.setattr(switches.subprocess, "run", slow)
    said = switches.turn("hidden_files", True)
    assert said.startswith("Hidden files on.") and "weren't opened again" in said and fake.recorded


def test_folders_it_could_not_ask_for_are_said_not_promised(fake, monkeypatch):
    from mint.ui import notch_switches
    monkeypatch.setattr(switches, "_finder_windows", lambda: None)
    said = switches.turn("hidden_files", True)
    assert said.startswith("Hidden files on.") and "weren't opened again" in notch_switches.plain(said)
    fake.windows = []
    monkeypatch.setattr(switches, "_finder_windows", lambda: [])                # nothing was open: nothing to say
    assert switches.turn("hidden_files", False) == "Hidden files off."


def test_the_keepers_script_starts_a_finder_that_is_gone(tmp_path):
    ran = tmp_path / "ran"                                                      # the script itself, every command a fake
    script = switches._KEEPER
    for real, fake_name, body in (("sleep", "f_sleep", "exit 0"), ("pgrep", "f_look", f'[ -e "{ran}" ]'),
                                  ("open", "f_start", f'echo "$@" >> "{ran}"')):
        assert f"{real} " in script
        script = script.replace(f"{real} ", f"{fake_name} ")
        (tmp_path / fake_name).write_text(f"#!/bin/sh\n{body}\n")
        (tmp_path / fake_name).chmod(0o755)
    subprocess.run(["/bin/sh", "-c", script], env={"PATH": f"{tmp_path}:/bin:/usr/bin"}, check=True, timeout=20)
    assert ran.read_text().splitlines() == ["-g -b com.apple.finder"]           # once: then it is running


@pytest.mark.parametrize("key,said", [("wifi", "Wi-Fi off."), ("mute", "Unmuted.")])
def test_what_the_mac_did_not_do_is_not_called_done(fake, monkeypatch, key, said):
    monkeypatch.setattr(switches, "_set", lambda *a: said)
    monkeypatch.setattr(switches, "state", lambda k: True)
    assert switches.turn(key, False).startswith("FAILED")
    seen = iter([True, None])                                                   # macOS doesn't tell afterwards: believed
    monkeypatch.setattr(switches, "state", lambda k: next(seen))
    assert switches.turn(key, False) == said


def test_a_remembered_do_not_disturb_never_blocks_turning_it_on(fake, monkeypatch):
    ran = []
    monkeypatch.setattr(switches, "state", lambda k: True)
    monkeypatch.setattr(mac, "focus", lambda state: ran.append(state) or "Do Not Disturb is on.")
    assert switches.turn("do_not_disturb", True) == "Do Not Disturb is on." and ran == ["on"]


def test_a_finder_that_missed_the_first_quit_is_asked_once_more(fake):
    fake.quits = 2
    assert switches.turn("hidden_files", True) == "Hidden files on." and fake.asked == 2 and fake.finder == 200


def test_finder_comes_back_even_when_the_write_fails(fake, monkeypatch):
    def broken(*_):
        raise RuntimeError("no")
    monkeypatch.setattr(switches, "_write", broken)
    assert switches.turn("hidden_files", True).startswith("FAILED")
    assert fake.finder == 200


# --- honest answers ----------------------------------------------------------------------------------------------------

def test_a_change_that_did_not_take_says_so_and_records_no_undo(fake, monkeypatch):
    monkeypatch.setattr(switches, "_write", lambda *a: None)
    assert switches.turn("stage_manager", True) == "FAILED: macOS didn't switch Stage Manager."
    assert not fake.recorded


def test_already_so_changes_nothing(fake):
    assert switches.turn("desktop_icons", True) == "Desktop icons: already on."
    assert not fake.ran


def test_off_words_hide_what_is_shown(fake):
    switches.turn("desktop_icons", False)
    switches.turn("widgets", False)
    assert fake.prefs[(switches.WINDOWS, "StandardHideDesktopIcons")] is True
    assert fake.prefs[(switches.WINDOWS, "StandardHideWidgets")] is True
    switches.turn("menu_bar", True)
    assert "autohide menu bar to true" in fake.scripts[-1]


def test_undo_puts_it_back(fake):
    switches.turn("stage_manager", True)
    ok, said, _redo = undo._run(fake.recorded[-1][2])
    assert ok and said == "Stage Manager off." and switches.state("stage_manager") is False


@pytest.mark.parametrize("raw,on", [("TRUE", True), ("1", True), ("YES", True), ("false", False), (1, True), (0, False),
                                    (None, False)])
def test_finder_keeps_its_switch_in_several_spellings(monkeypatch, raw, on):
    import CoreFoundation as CF
    monkeypatch.setattr(CF, "CFPreferencesAppSynchronize", lambda *_: True)
    monkeypatch.setattr(CF, "CFPreferencesCopyAppValue", lambda *_: raw)
    assert switches._pref(switches.FINDER, "AppleShowAllFiles", False) is on


# --- keep awake ------------------------------------------------------------------------------------------------------------

def test_keep_awake_ends_with_mint_and_can_be_timed(monkeypatch):
    started = []

    class Proc:
        def __init__(self, argv, **_):
            started.append(argv)
            self.over = None

        def poll(self):
            return self.over

        def terminate(self):
            self.over = 0
    monkeypatch.setattr(mac.subprocess, "Popen", Proc)
    monkeypatch.setitem(mac._caffeinate, "proc", None)
    monkeypatch.setattr(mac, "_this_start", lambda: "start-1")
    monkeypatch.setattr(undo, "record", lambda *a, **k: None)
    switches.turn("keep_awake", True, 30)
    argv = started[-1]
    assert argv[argv.index("-w") + 1] == str(os.getpid()) and argv[argv.index("-t") + 1] == "1800"
    assert mac.awake_left() == 30
    switches.turn("keep_awake", True)                       # again, without a limit: not "already on"
    assert len(started) == 2 and mac.awake_left() == 0
    switches.turn("keep_awake", False)
    assert mac.awake_left() is None


@pytest.fixture
def awake(monkeypatch, tmp_path):
    """Keep-awake with a pretend caffeinate, and a new Mint on demand."""
    from mint.core import prefs
    started = []

    class Proc:
        def __init__(self, argv, **_):
            started.append(argv)
            self.over = None

        def poll(self):
            return self.over

        def terminate(self):
            self.over = 0
    monkeypatch.setattr(prefs, "PATH", tmp_path / "settings.json")
    monkeypatch.setattr(mac.subprocess, "Popen", Proc)
    monkeypatch.setitem(mac._caffeinate, "proc", None)
    monkeypatch.setitem(mac._caffeinate, "until", 0.0)
    monkeypatch.setattr(mac, "_this_start", lambda: "start-1")
    monkeypatch.setattr(undo, "record", lambda *a, **k: None)

    def next_mint():
        mac._caffeinate.update(proc=None, until=0.0)
        started.clear()
        return mac.awake_again()
    return types.SimpleNamespace(started=started, next_mint=next_mint)


def test_keep_awake_is_still_on_after_mint_restarted(awake):
    mac.keep_awake("on")
    assert awake.next_mint() and mac.awake_left() == 0 and "-t" not in awake.started[0]
    assert awake.next_mint() and mac.awake_left() == 0                # and after the restart after that


def test_a_timed_keep_awake_goes_on_for_what_is_left(awake, monkeypatch):
    mac.keep_awake("on", 30)
    now = mac.time.time()
    monkeypatch.setattr(mac.time, "time", lambda: now + 20 * 60)
    assert "10 min" in awake.next_mint()
    assert 595 <= int(awake.started[0][awake.started[0].index("-t") + 1]) <= 600
    monkeypatch.setattr(mac.time, "time", lambda: now + 31 * 60)
    assert awake.next_mint() == "" and awake.next_mint() == "" and mac.awake_left() is None


def test_switched_off_quit_or_after_the_mac_restarted_it_stays_off(awake, monkeypatch):
    mac.keep_awake("on")
    mac.keep_awake("off")
    assert awake.next_mint() == ""
    mac.keep_awake("on")
    monkeypatch.setattr(mac, "_this_start", lambda: "start-2")
    assert awake.next_mint() == ""
    from mint.app import power, updater
    monkeypatch.setattr(power, "_shutdown", lambda reason: None)
    for updating, back in ((True, True), (False, False)):               # an update quits Mint too: that is a restart
        monkeypatch.setattr(power, "_quitting", threading.Event())
        monkeypatch.setattr(updater, "putting_in", lambda is_=updating: is_)
        mac.keep_awake("on")
        power.quit_fully(reason="test")
        assert bool(awake.next_mint()) is back


def test_ended_from_outside_it_goes_on_only_if_mint_is_soon_back(awake, monkeypatch):
    """An install ends Mint with the same signal as Quit in the menu bar: how long it is gone tells them apart."""
    now = mac.time.time()
    for gone, back in ((20, True), (600, False)):
        monkeypatch.setattr(mac.time, "time", lambda: now)
        mac.keep_awake("on")
        mac.awake_ends()
        monkeypatch.setattr(mac.time, "time", lambda after=gone: now + after)
        assert bool(awake.next_mint()) is back and mac._kept().exists() is back
    mac.awake_ends()                                                      # nothing kept: nothing written
    assert not mac._kept().exists()


def test_a_broken_note_about_keep_awake_is_dropped(awake):
    for text in ("", "[]", "{}", '{"until": "x", "start": "start-1"}'):
        mac._kept().write_text(text)
        assert mac.awake_again() == "" and not mac._kept().exists()


@pytest.mark.parametrize("words,value", [
    ("Keep the Mac awake until I say otherwise", "on"), ("turn on keep awake", "on"), ("Keep my screen on.", "on"),
    ("turn keep awake off", "off"), ("Turn off keep-awake please", "off")])
def test_keep_awake_said_plainly_needs_no_model(words, value):
    name, args, _note = instant.match(words)
    assert name == "mac" and args == {"control": "keep_awake", "value": value}


@pytest.mark.parametrize("words", ["keep the mac awake for two hours", "keep the mac awake until six", "keep awake the baby"])
def test_keep_awake_with_a_time_goes_to_the_model(words):
    assert instant.match(words) is None


def test_the_models_own_names_for_keep_awake(monkeypatch):
    asked = []
    monkeypatch.setattr(mac, "keep_awake", lambda *a, **k: asked.append(a) or "Keeping the Mac awake.")
    for name in ("caffeine", "caffeinate", "keep_awake"):
        assert not mac.tool({"control": name, "value": "on"}).startswith("FAILED"), name
    assert len(asked) == 3


def test_mint_stays_loaded_while_it_keeps_the_mac_awake(monkeypatch):
    from mint.agents.runtime import hub
    from mint.app.session import Mint
    monkeypatch.setattr(hub, "runs", {})
    fake = types.SimpleNamespace(asleep=True, _busy=False, _timers=[], _ringing=set(), enroller=None, _pending_text=[],
                                 _pending_wake=None,
                                 _ear_feeding=False)
    asked = []
    monkeypatch.setattr(mac, "awake_left", lambda: asked.append(1) or 12.0)
    assert Mint._can_unload(fake) is False and asked


def _resting(monkeypatch, windows, idle, typed=None):
    import AppKit

    from mint.agents.runtime import hub
    from mint.app import updater
    from mint.app.session import Mint
    from mint.knowledge import teach
    from mint.screen import operator
    from mint.tools import automations, meetings, screenrec, trackers, work
    from mint.ui import tutor
    from mint.ui.motion import motion
    monkeypatch.setattr(hub, "runs", {})
    for module, name in ((operator, "busy"), (work, "busy"), (automations, "keep_loaded"), (tutor, "keep_loaded"),
                         (teach, "recording"), (meetings, "busy"), (screenrec, "busy"), (trackers, "busy")):
        monkeypatch.setattr(module, name, lambda: False)
    monkeypatch.setattr(motion, "_legs", [])
    monkeypatch.setattr(motion, "_away", False)
    monkeypatch.setattr(updater, "_idle_seconds", lambda: idle)
    shown = [types.SimpleNamespace(isVisible=lambda: True, canBecomeKeyWindow=lambda: True, title=lambda t=t: t,
                                   firstResponder=lambda: typed) for t in windows]
    monkeypatch.setattr(AppKit, "NSApp", types.SimpleNamespace(windows=lambda: shown), raising=False)
    mint = Mint.__new__(Mint)
    mint.__dict__.update(asleep=True, _busy=False, _timers=[], _ringing=set(), enroller=None, _pending_text=[],
                         _pending_wake=None, _ear_feeding=False, ui=None)
    return mint


def test_an_update_goes_in_while_the_mac_is_kept_awake(monkeypatch):
    mint = _resting(monkeypatch, [], 700.0)
    monkeypatch.setattr(mac, "awake_left", lambda: 0.0)                   # until told otherwise: the new Mint takes it up again
    assert mint._can_unload() is False and mint._can_update() is True
    mint._timers = [1]
    assert mint._can_update() is False


@pytest.mark.parametrize("windows,idle,goes", [
    (["Mint Settings"], 2400.0, True), (["Mint Settings"], 700.0, False), (["Mint Settings", "Notes"], 2400.0, False),
    (["Chat"], 2400.0, False)])
def test_settings_left_open_does_not_hold_an_update_for_days(monkeypatch, windows, idle, goes):
    mint = _resting(monkeypatch, windows, idle)
    monkeypatch.setattr(mac, "awake_left", lambda: None)
    assert mint._can_update() is goes and mint._can_unload() is False


@pytest.mark.parametrize("name,typed,goes", [("Mint", "", True), ("Jarvis", "", True), ("Mint", "half a key", False)])
def test_settings_left_open_under_another_name_or_half_typed(monkeypatch, name, typed, goes):
    import AppKit

    from mint.core import prefs
    field = AppKit.NSTextView.alloc().initWithFrame_(((0, 0), (100, 20)))
    field.setString_(typed)
    mint = _resting(monkeypatch, [f"{name} Settings"], 2400.0, field)
    monkeypatch.setattr(prefs, "name", lambda: name)
    monkeypatch.setattr(mac, "awake_left", lambda: None)
    assert mint._can_update() is goes
    from mint.app import updater
    monkeypatch.setattr(updater, "_idle_seconds", lambda: 4 * 3600.0)             # the cursor stood in a saved field, most likely
    assert mint._can_update() is True


# --- by voice ----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("words,control,value", [
    ("show hidden files", "hidden_files", "on"), ("hide the hidden files", "hidden_files", "off"),
    ("hide the desktop icons", "desktop_icons", "off"), ("show my desktop icons", "desktop_icons", "on"),
    ("hide the dock", "dock", "on"), ("auto hide the dock", "dock", "on"), ("show the dock", "dock", "off"),
    ("don't hide the dock", "dock", "off"), ("hide the menu bar", "menu_bar", "on"), ("show the desktop", "show", "desktop")])
def test_said_plainly_it_needs_no_model(words, control, value):
    name, args, _note = instant.match(words)
    assert name == "mac" and args == {"control": control, "value": value}


@pytest.mark.parametrize("key,value,on", [
    ("dock", "hide", True), ("dock", "show", False), ("menu_bar", "auto-hide", True), ("dock", "on", True),
    ("hidden_files", "show", True), ("hidden_files", "hide", False), ("widgets", "hide", False), ("widgets", "off", False)])
def test_hide_and_show_mean_the_thing_not_the_switch(monkeypatch, key, value, on):
    asked = []
    monkeypatch.setattr(switches, "turn", lambda k, want, minutes=0: asked.append((k, want)) or "ok")
    switches.control(key, value)
    assert asked == [(key, on)]


def test_the_models_own_word_for_what_was_just_done_is_not_done_again():
    assert instant._same("mac", {"control": "dock", "value": "on"}, {"control": "dock", "value": "hide"})
    assert not instant._same("mac", {"control": "dock", "value": "on"}, {"control": "dock", "value": "show"})
    assert not instant._same("mac", {"control": "dock", "value": "on"}, {"control": "menu_bar", "value": "hide"})


def test_an_instant_switch_that_failed_is_told_to_the_model(monkeypatch):
    """Said plainly it runs at once; the model then asks for the same: it hears what really happened, once it has."""
    import asyncio

    from mint.app import session
    monkeypatch.setattr(instant, "QUIET", 0.0)
    monkeypatch.setattr(instant, "_done", [])
    monkeypatch.setattr(instant, "_model_calls", [])
    answers = {}

    async def dispatch(name, args):
        await asyncio.sleep(0.1)
        return answers["now"], None
    monkeypatch.setattr(session.tools, "dispatch", dispatch)

    async def ask(result):
        answers["now"] = result
        me = types.SimpleNamespace(loop=asyncio.get_running_loop(), _heard="show hidden files", _turn_open=True,
                                   _suppress_turn=False, _print=lambda *_: None, _ears_had=lambda *a: False)
        me._do_instant = lambda *a: session.Mint._do_instant(me, *a)
        session.Mint._instant_poke(me)
        await asyncio.sleep(0.05)                                               # the model asks while Finder restarts
        args = {"control": "hidden_files", "value": "show"}
        await instant.settled("mac", args)
        return instant.claim("mac", args)
    for result in ("FAILED: Hidden files: Finder is busy.", "Hidden files on. Note: the folders weren't opened again.",
                   "Could not record the screen: no permission", "Hidden files on."):
        heard = asyncio.run(ask(result))
        assert f"Its result: {result}" in heard and "Do not do it again" in heard and "what went wrong" in heard
    assert not instant._running and not instant._results


def test_one_that_is_still_running_is_never_started_twice(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(instant, "time", types.SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(instant, "_done", [])
    args = {"control": "hidden_files", "value": "on"}
    entry = instant.ran("mac", args, "show hidden files")
    instant.started(entry)
    now[0] += 60
    assert "already running" in instant.claim("mac", args)
    instant.ended(entry, "Hidden files on.")
    assert "Its result: Hidden files on." in instant.claim("mac", args) and instant.claim("mac", args) is None


def test_a_slow_instant_failure_is_still_known_when_it_ends(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(instant, "time", types.SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(instant, "_done", [])
    args = {"control": "hidden_files", "value": "on"}
    entry = instant.ran("mac", args, "show hidden files")
    instant.started(entry)
    now[0] += instant.CLAIM_FOR + 4                                             # Finder was asked twice
    instant.ended(entry, "FAILED: Hidden files: Finder is busy.")
    assert "Finder is busy" in instant.claim("mac", args)
    instant.ended(instant.ran("mac", args, "show hidden files"), "Hidden files on.")
    now[0] += instant.CLAIM_FOR + 1                                             # a real repeat later still runs
    assert instant.claim("mac", args) is None


def test_a_failed_or_unfinished_instant_switch_does_not_back_a_claim_that_it_is_done(monkeypatch):
    """The answer the model gets for it is also read by the check on "done" (autopilot.note, pending_work)."""
    from mint.app import autopilot, live, pending_work
    monkeypatch.setattr(instant, "_done", [])
    monkeypatch.setattr(autopilot, "_acts", [])
    words = "show hidden files"
    monkeypatch.setattr(live, "request", lambda: words)
    args = {"control": "hidden_files", "value": "on"}

    def told() -> str:
        answer = instant.claim("mac", args)
        autopilot.note("mac", args, answer)
        return pending_work.unbacked("I've turned on hidden files.", words)
    entry = instant.ran("mac", args, words)
    instant.started(entry)
    assert told()                                                               # still running
    instant.ended(entry, "FAILED: Hidden files: Finder is busy.")
    assert told()
    entry = instant.ran("mac", args, words)
    instant.started(entry)
    instant.ended(entry, "Hidden files on.")
    assert not told()


def test_restarting_finder_waits_for_the_screen(monkeypatch):
    """Hidden files closes Finder's windows for a moment: never in the middle of a job's step, asked or instant."""
    import asyncio

    from mint.app import background, session
    for value in ("on", "off", "toggle", ""):
        assert background.needs_screen("mac", {"control": "hidden_files", "value": value})
    assert not background.needs_screen("mac", {"control": "hidden_files", "value": "status"})
    assert not any(background.needs_screen("mac", {"control": key, "value": "on"}) for key in mac.QUICK
                   if key != "hidden_files")
    monkeypatch.setattr(instant, "QUIET", 0.0)
    monkeypatch.setattr(instant, "_done", [])
    monkeypatch.setattr(instant, "_model_calls", [])
    monkeypatch.setattr(background, "screen", background.Screen())
    ran = []

    async def dispatch(name, args):
        ran.append(name)
        return "Hidden files on.", None
    monkeypatch.setattr(session.tools, "dispatch", dispatch)

    async def go():
        background.screen.operator_steps = 1                                    # the operator is clicking in Finder
        me = types.SimpleNamespace(loop=asyncio.get_running_loop(), _heard="show hidden files", _turn_open=True,
                                   _suppress_turn=False, _print=lambda *_: None, _ears_had=lambda *a: False)
        me._do_instant = lambda *a: session.Mint._do_instant(me, *a)
        session.Mint._instant_poke(me)
        await asyncio.sleep(0.1)
        assert not ran
        background.screen.operator_steps = 0
        for _ in range(40):
            if ran:
                break
            await asyncio.sleep(0.05)
        assert ran == ["mac"]
        await asyncio.sleep(0.05)
    asyncio.run(go())
    assert not instant._running


def test_turning_the_screen_saver_off_does_not_start_it(monkeypatch):
    ran = []
    monkeypatch.setattr(switches, "run", lambda key: ran.append(key) or "ok")
    for value in ("off", "status", "stop"):
        assert "Nothing done" in switches.control("screen_saver", value)
    assert not ran
    switches.control("screen_saver", "")
    assert ran == ["screen_saver"]


def test_the_mac_tool_knows_every_quick_switch(monkeypatch):
    seen = []
    monkeypatch.setattr(switches, "turn", lambda key, on, minutes=0: seen.append((key, on)) or "ok")
    monkeypatch.setattr(switches, "run", lambda key: seen.append((key, "run")) or "ok")
    listed = mac.declarations()[0].parameters.properties["control"].enum
    for key in mac.QUICK:
        assert key in listed and key in switches.BY_KEY
        mac.tool({"control": key, "value": "on"})
    assert len(seen) == len(mac.QUICK)
    assert mac.tool({"control": "dock", "value": "sideways"}).startswith("FAILED")


# --- the notch's tab ------------------------------------------------------------------------------------------------------------

@pytest.fixture
def pane(monkeypatch):
    from mint.ui import notch_switches
    monkeypatch.setattr(switches, "available", lambda key: True)
    monkeypatch.setattr(switches, "states", lambda keys: {})
    monkeypatch.setattr(notch_switches.AppHelper, "callAfter", lambda fn, *a: fn(*a))
    monkeypatch.setattr(notch_switches.AppHelper, "callLater", lambda *a: None)
    # (only for the tab: with every Thread run on the spot, the settings' own worker would never return)
    monkeypatch.setattr(notch_switches, "threading", types.SimpleNamespace(
        Thread=lambda target, **k: types.SimpleNamespace(start=target)))
    monkeypatch.setattr(notch_switches, "on_settings", None)
    monkeypatch.setattr(notch_switches, "on_fold", None)
    monkeypatch.setattr(notch_switches, "_pane", None)
    notch_switches.view(616)
    yield notch_switches._pane


def _sub(pane, key):
    return str(pane.tiles[key]["sub"].stringValue())


def test_a_press_switches_and_shows_what_the_mac_says(pane, monkeypatch):
    now = {"dark_mode": False}

    def turn(key, on, minutes=0):
        now[key] = on
        return "Dark mode on."
    monkeypatch.setattr(switches, "turn", turn)
    monkeypatch.setattr(switches, "state", now.get)
    pane.press("dark_mode")
    assert now["dark_mode"] is True and _sub(pane, "dark_mode") == "On" and not pane.busy and not pane.note_text
    pane.press("dark_mode")
    assert now["dark_mode"] is False and _sub(pane, "dark_mode") == "Off"


def test_a_failure_is_said_and_the_tile_stays_as_the_mac_is(pane, monkeypatch):
    from mint.ui import notch_switches
    monkeypatch.setattr(switches, "turn", lambda *a: "FAILED: Hidden files: Finder is busy (copying something?).")
    monkeypatch.setattr(switches, "state", lambda key: False)
    before = notch_switches.height()
    pane.press("hidden_files")
    assert "Finder is busy" in pane.note_text and _sub(pane, "hidden_files") == "Off"
    assert notch_switches.height() == before + notch_switches.NOTE_H == pane.view.frame().size.height


def test_a_reading_from_before_a_press_does_not_undo_it(pane):
    pane.changed_at["dark_mode"], pane.on["dark_mode"] = 50.0, True
    pane._read_done({"dark_mode": False, "mute": True}, None, started=49.0)
    assert pane.on["dark_mode"] is True and pane.on["mute"] is True
    pane._read_done({"dark_mode": False}, None, started=51.0)
    assert pane.on["dark_mode"] is False


def test_choosing_in_settings_changes_the_tab_and_its_height(pane):
    from mint.ui import notch_switches
    switches.show_all(True)
    pane.update()
    assert set(pane.tiles) == {*switches.KEYS, notch_switches.CHOOSE}
    assert notch_switches.height() > notch_switches.MIN_H
    for tile in pane.tiles.values():
        frame = tile["view"].frame()
        assert frame.origin.y >= 0 and frame.origin.y + frame.size.height <= notch_switches.height()
    switches.show_all(False)
    pane.update()
    assert set(pane.tiles) == {notch_switches.CHOOSE} and notch_switches.height() == notch_switches.MIN_H


def test_right_click_offers_times_for_keep_awake_and_takes_a_tile_off(pane, monkeypatch):
    from mint.ui import notch_switches
    asked = []
    monkeypatch.setattr(switches, "turn", lambda key, on, minutes=0: asked.append((key, on, minutes)) or "ok")
    monkeypatch.setattr(switches, "state", lambda key: True)
    monkeypatch.setattr(notch_switches, "_left", lambda: 60.0)
    menu = pane.menu("keep_awake")
    item = next(i for i in menu.itemArray() if str(i.title()) == "For 1 hour")
    pane.target.pick_(item)
    assert asked == [("keep_awake", True, 60)] and _sub(pane, "keep_awake") == "60 min left"
    menu = pane.menu("mute")
    pane.target.pick_(next(i for i in menu.itemArray() if str(i.title()) == "Take off this tab"))
    assert "mute" not in pane.tiles and not switches.shows("mute")


def test_lock_and_screen_off_fold_the_notch_first(pane, monkeypatch):
    from mint.ui import notch_switches
    done = []
    monkeypatch.setattr(notch_switches, "on_fold", lambda: done.append("fold"))
    monkeypatch.setattr(switches, "run", lambda key: done.append(key) or "Locked the screen.")
    pane.press("lock")
    assert done == ["fold", "lock"]


@pytest.mark.parametrize("notch_w", [150.0, 189.0, 210.0])
def test_the_header_tabs_stop_short_of_the_little_mint(notch_w):
    from mint.ui import notch
    left = notch.WIN_W / 2 - notch.HOME_W / 2 + 16
    face_left = notch.WIN_W / 2 - notch_w / 2 - notch.WING / 2 + 3 - notch.FACE / 2
    for count in range(1, 8):
        step = notch.tab_step(count, face_left - 4 - left)
        assert left + step * (count - 1) + min(32.0, step - 2) <= face_left - 4 + 0.01 and step >= 24
    assert notch.tab_step(3, face_left - 4 - left) == 36                        # a few keep their usual places


def test_a_tile_tells_voiceover_whether_it_is_on(pane):
    pane.on, pane.left = {"keep_awake": True, "mute": False}, 42
    pane.paint()
    tile = pane.tiles["keep_awake"]["view"]
    assert int(tile.accessibilityValue()) == 1 and str(tile.accessibilityLabel()) == "Keep awake, 42 min left"
    assert int(pane.tiles["mute"]["view"].accessibilityValue()) == 0


def test_the_first_do_not_disturb_says_what_to_click():
    from mint.ui import notch_switches
    assert "Add Shortcut" in notch_switches.plain("NOT DONE YET: macOS has no command for Do Not Disturb ...")
    assert notch_switches.plain("Mute sound on.") == "" and notch_switches.plain("Muted.") == ""


# --- Settings ----------------------------------------------------------------------------------------------------------------------

def test_settings_has_a_row_for_each_switch_that_shows_or_hides_it(monkeypatch):
    import objc

    from mint.ui import settings
    monkeypatch.setattr(settings.parts, "has", lambda key: True)
    monkeypatch.setattr(switches, "available", lambda key: True)
    monkeypatch.setattr(settings.AppHelper, "callAfter", lambda fn, *a: None)
    monkeypatch.setattr(settings.AppHelper, "callLater", lambda *a: None)
    monkeypatch.setattr(settings, "LOAD_WAIT", 20)   # a busy machine: wait for the page's facts, not for the skeleton
    win = settings.SettingsWindow({"audio_status": lambda: "ok"})
    win.target = settings._SettingsTarget.alloc().initWithOwner_(win)
    win.page_key = "switches"
    page = win._build_page(settings._SettingsFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 560, 10)), 540)
    found = {}

    def walk(view):
        if isinstance(view, AppKit.NSSwitch):
            found[str(view.accessibilityLabel() or "")] = view
        for sub in view.subviews():
            walk(sub)
    walk(page.doc)
    for s in switches.SWITCHES:
        control = found[f"Show {s.title} on the tab"]
        assert bool(control.state()) is s.shown
    control = found["Show Wi-Fi on the tab"]
    control.setState_(1)
    win._handlers[objc.pyobjc_id(control)](control)
    assert switches.shows("wifi")
    assert settings.page_for("mac switches") == "switches" and settings.search("hidden files")[0][0] == "switches"


def test_settings_search_finds_every_switch_by_its_name():
    from mint.ui import settings
    missing = [s.title for s in switches.SWITCHES if "switches" not in [page for page, _, _ in settings.search(s.title)]]
    assert missing == []
