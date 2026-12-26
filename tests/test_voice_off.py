# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
""""Voice" off (settings "voice_on"): nothing listens and nothing is said, none of the voice's models are loaded and its keys and
buttons are gone, while the notch, the chat and the jobs stay. No window, no microphone, no network."""
import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("AppKit")
from test_menubar import Bar, pref, presence_with, row, scratch, titles  # noqa: F401
from test_settings_pages import _built, _fake_facts, _press, _texts, _titles, _views, _window, fresh_prefs  # noqa: F401

from mint.app import power, session
from mint.core import own_settings, prefs
from mint.ui import hud, island, menubar, notch, notch_composer
from mint.ui import settings as settings_window

ROOT = Path(__file__).resolve().parents[1]


# --- the setting --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("voice, mic, spoken, hears, speaks, muted", [
    (True, True, True, True, True, False), (True, False, True, False, True, True), (True, True, False, True, False, False),
    (False, True, True, False, False, False), (False, False, False, False, False, False)])
def test_what_the_three_switches_mean_together(fresh_prefs, voice, mic, spoken, hears, speaks, muted):
    for key, value in (("voice_on", voice), ("mic", mic), ("voice", spoken)):
        prefs.set(key, value)
    assert (prefs.hears(), prefs.speaks(), prefs.muted()) == (hears, speaks, muted)


def test_voice_is_on_until_somebody_switches_it_off_and_the_notch_is_another_switch(fresh_prefs):
    assert prefs.voice() and prefs.assistant()
    prefs.set("voice_on", False)
    assert prefs.assistant() and json.loads(prefs.PATH.read_text())["voice_on"] is False       # (the launcher reads it there)


def test_voice_on_again_is_heard_and_keeps_spoken_replies_as_they_were(fresh_prefs, monkeypatch):
    for key in ("voice_on", "mic", "voice"):
        prefs.set(key, False)
    seen = []
    real = prefs.set
    monkeypatch.setattr(prefs, "set", lambda key, value: (real(key, value), seen.append((key, prefs.hears()))))
    prefs.hear_again()
    assert prefs.hears() and not prefs.speaks()
    assert seen[-1] == ("voice_on", True), "the microphone is on by the time the voice is"


# --- the running Mint ---------------------------------------------------------------------------------------------------

def _mint(**more):
    m = session.Mint.__new__(session.Mint)
    m._wake, m._wake_word, m._wake_threshold, m.hands_free = None, "hey_mint", 0.5, True
    m.paused, m.asleep, m.text_mode = True, True, False
    m._turn_open, m._tool_task, m._last_active, m._last_voice = False, None, 0.0, 0.0
    for key, value in more.items():
        setattr(m, key, value)
    return m


@pytest.fixture
def wakes(monkeypatch):
    from mint.voice import wake
    made = []
    monkeypatch.setattr(wake, "MintWake", lambda: made.append("mint") or SimpleNamespace(load=lambda: None))
    return made


@pytest.mark.parametrize("voice, mic, loaded", [(True, True, 1), (True, False, 0), (False, True, 0), (False, False, 0)])
def test_the_wake_word_is_loaded_only_when_mint_may_listen(fresh_prefs, wakes, voice, mic, loaded):
    prefs.set("voice_on", voice)
    prefs.set("mic", mic)
    m = _mint()
    m._load_wake()
    assert len(wakes) == loaded and (m._wake is not None) == bool(loaded)


def test_the_microphone_on_again_loads_the_wake_word_once(fresh_prefs, wakes):
    prefs.set("mic", False)
    m = _mint(_state=lambda *a: None, ui=SimpleNamespace(set_paused=lambda on: None), audio=None, loop=None)
    m._load_wake()
    assert not wakes
    prefs.set("mic", True)
    m._load_wake()
    m._load_wake()
    assert wakes == ["mint"]
    source = Path(session.__file__).read_text().split("    def set_paused(self, paused: bool)")[1].split("\n    def ")[0]
    assert "self._load_wake()" in source


def test_nothing_is_called_off_while_only_the_voice_is(fresh_prefs):
    m = _mint()
    assert m._idle_state() == "paused"
    prefs.set("voice_on", False)
    assert m._idle_state() == "sleeping"
    assert hud.title("sleeping") == hud.title("awake") == hud.title("paused") == "Ready"
    assert hud.title("working") == hud.TITLES["working"]
    assert island._hearing() == "no"


def _watch(monkeypatch, m, turns=3, **answers):
    """Run the idle watch for some rounds. -> the reasons Mint restarted for."""
    from mint.app import ear
    restarts = []
    monkeypatch.setattr(ear, "managed", lambda: True)
    monkeypatch.setattr(power, "restart", lambda reason, **k: restarts.append(reason))
    facts = {"_can_unload": True, "_notch_in_use": False, "_nobody_here": True, "_window_open": False, **answers}
    for name, value in facts.items():
        setattr(m, name, lambda value=value: value)
    left = [turns]

    async def sleep(_):
        left[0] -= 1
        if left[0] < 0:
            raise asyncio.CancelledError
    monkeypatch.setattr(session.asyncio, "sleep", sleep)
    try:
        asyncio.run(m._unload_watch())
    except asyncio.CancelledError:
        pass
    return restarts


def test_the_voices_memory_is_given_back_in_a_quiet_moment(fresh_prefs, monkeypatch):
    prefs.set("voice_on", False)
    assert len(_watch(monkeypatch, _mint(_wake=object()))) == 1
    for busy in ({"_can_unload": False}, {"_notch_in_use": True}, {"_nobody_here": False}):
        assert not _watch(monkeypatch, _mint(_wake=object()), **busy), busy


def test_the_restart_waits_for_a_request_from_the_phone(fresh_prefs, monkeypatch):
    prefs.set("voice_on", False)
    now = session.time.monotonic()
    working = SimpleNamespace(done=lambda: False)
    for busy in ({"_last_active": now}, {"_turn_open": True, "_last_active": now - 300}, {"_tool_task": working}):
        assert not _watch(monkeypatch, _mint(**{"_wake": object(), "_last_active": now - 5000, "_last_voice": now - 5000, **busy})), busy
    left_open = _mint(_wake=object(), _turn_open=True, _last_active=now - 1000, _last_voice=now - 1000)
    assert _watch(monkeypatch, left_open), "a turn that never ended doesn't hold it up for good"


def test_it_never_restarts_without_a_reason(fresh_prefs, monkeypatch):
    monkeypatch.setitem(sys.modules, "mint.voice.voicelock", SimpleNamespace(lock=SimpleNamespace(_session=None)))
    assert not _watch(monkeypatch, _mint(_wake=object())), "the voice is on"
    prefs.set("voice_on", False)
    assert not _watch(monkeypatch, _mint()), "nothing of it was loaded: no restart after the restart"
    monkeypatch.setitem(sys.modules, "mint.voice.voicelock", SimpleNamespace(lock=SimpleNamespace(_session=object())))
    assert len(_watch(monkeypatch, _mint())) == 1, "the voice check's model counts too"


def test_the_voiceprint_is_left_alone_until_voice_is_on(fresh_prefs, monkeypatch):
    from mint.voice import voicelock

    def touched(*a, **k):
        raise AssertionError("the voice lock was used")
    monkeypatch.setattr(voicelock, "lock", type("Lock", (), {"__getattr__": touched})())
    prefs.set("voice_on", False)
    m = _mint(_gate=object())
    m.refresh_voice_lock()
    assert m._gate is None
    prefs.set("voice_on", True)
    with pytest.raises(AssertionError):
        m.refresh_voice_lock()


@pytest.mark.parametrize("voice, paused, asleep, typed, by_itself, permission", [
    (False, True, True, False, False, False), (False, True, True, True, True, True), (True, True, True, True, True, True), (True, True, False, False, False, False),
    (True, False, True, False, True, False), (True, False, False, False, True, True)])
def test_a_typed_job_carries_on_by_itself(fresh_prefs, voice, paused, asleep, typed, by_itself, permission):
    prefs.set("voice_on", voice)
    m = _mint(paused=paused, asleep=asleep, _typed_turn=typed)
    assert m._goes_on() is by_itself and m._goes_on(asleep=True) is permission


def test_the_autopilot_and_a_new_permission_ask_that(fresh_prefs, monkeypatch):
    prefs.set("voice_on", False)
    scheduled = []
    monkeypatch.setattr(session.asyncio, "run_coroutine_threadsafe", lambda work, loop: (work.close(), scheduled.append(loop)))
    m = _mint(loop="loop", session=object(), _stop_epoch=1, _typed_turn=True, _print=lambda *a: None)
    m._permission_on("accessibility")
    assert scheduled == ["loop"]
    source = Path(session.__file__).read_text().split("async def _autopilot_tick")[1].split("\n    def ")[0]
    assert "not self._goes_on()" in source and "self.paused" not in source


class _Engine:
    playing = False

    def __init__(self):
        self.modes = []

    def set_mode(self, **how):
        self.modes.append(how)


def _in_meet(monkeypatch, paused):
    m = _mint(paused=paused, audio=_Engine(), meet=None, _gate=None, session=None, _print=lambda *a: None, _woken=[],
              ui=SimpleNamespace(set_paused=lambda on: None), _meet_q=SimpleNamespace(empty=lambda: True),
              _window=SimpleNamespace(finished=lambda at: None))
    for name in ("stir", "_flush_playback", "_poke_idle", "_audio_rest_later", "_warm_voice_lock"):
        setattr(m, name, lambda *a: None)
    m._converse = lambda on: None
    m.loop = SimpleNamespace(create_task=lambda work: work.close())
    m._meet_begin(object())
    return m


def test_mints_own_meet_call_is_heard_without_the_macs_microphone(fresh_prefs, wakes, monkeypatch):
    prefs.set("voice_on", False)
    m = _in_meet(monkeypatch, True)
    assert not m.paused and not m.audio.modes and not wakes, "the call is heard, the Mac's microphone stays off"
    m.loop = None
    m._meet_end()
    assert m.paused


def test_voice_switched_off_during_that_call(fresh_prefs, wakes, monkeypatch):
    m = _in_meet(monkeypatch, False)
    prefs.set("voice_on", False)
    m.set_paused(True)
    assert not m.paused and m.audio.modes[-1]["mic_off"] is True
    m.loop = None
    m._meet_end()
    assert m.paused, "paused once the call is over"


def test_in_that_call_the_microphone_rests_whenever_mint_is_silent(fresh_prefs, wakes, monkeypatch):
    prefs.set("voice_on", False)
    m = _in_meet(monkeypatch, True)
    assert m._mic_idle()
    prefs.set("voice_on", True)
    assert not m._mic_idle()
    m.meet = None
    assert not m._mic_idle()
    m.paused = True
    assert m._mic_idle()


@pytest.mark.parametrize("voice", [True, False])
def test_words_held_while_voice_goes_off_are_not_sent(fresh_prefs, monkeypatch, voice):
    from mint.voice import dictation
    looked = []
    ended = []
    monkeypatch.setattr(dictation.talk, "end", lambda: ended.append(1) or b"\1\0" * 16000)
    monkeypatch.setattr(dictation.talk, "slept", lambda: False)
    monkeypatch.setattr(dictation, "_spoken", lambda pcm: looked.append(1))
    monkeypatch.setattr(session.turns, "loud", lambda pcm: False)
    prefs.set("voice_on", voice)
    m = _mint(_ptt=True, _print=lambda *a: None, _play_tapped=lambda: None, _state=lambda *a: None)

    async def nothing(*a, **k):
        return ""
    m._local_words = nothing
    asyncio.run(m.hold_to_talk(False))
    assert ended and bool(looked) is voice and not m._ptt


def test_nobody_is_told_to_say_something(fresh_prefs, monkeypatch):
    from mint.tools import meeting_live
    item = {"target": "linear", "text": "login bug"}
    assert meeting_live.prompt_text(item).endswith("Say 'OK, do it'")
    said = lambda: str(session._live_config().system_instruction.parts[0].text)                  # noqa: E731
    assert "Voice is off" not in said()
    prefs.set("voice_on", False)
    assert meeting_live.prompt_text(item).endswith("Type 'OK, do it' in the chat")
    assert "Voice is off: the user types" in said()


def test_another_apps_call_says_nothing_about_hey_mint(fresh_prefs):
    source = Path(session.__file__).read_text()
    before = source.split("In a call - say “Hey {prefs.name()}”")[0]
    assert "if prefs.hears():" in before[-400:]


def test_the_microphone_isnt_opened_at_the_start():
    source = Path(session.__file__).read_text()
    assert "if not _prefs.voice():\n                self.audio.rest()" in source


def test_what_the_phone_is_told(fresh_prefs, monkeypatch):
    from mint.app import telegram
    prefs.set("voice_on", False)
    host = telegram.SessionHost.__new__(telegram.SessionHost)
    monkeypatch.setattr(telegram.SessionHost, "mint", SimpleNamespace(paused=True, asleep=True))
    assert host.doing()["voice_off"] is True
    prefs.set("voice_on", True)
    assert host.doing()["voice_off"] is False
    source = Path(telegram.__file__).read_text() + (ROOT / "mint/app/email_remote.py").read_text()
    assert source.count('"ready (voice is off)" if facts.get("voice_off")') == 2


def test_the_microphone_is_needed_only_by_what_is_on(fresh_prefs):
    from mint.app import doctor
    from mint.core import permissions
    assert permissions.mic_needed()
    prefs.set("voice_on", False)
    assert permissions.mic_needed(), "dictation and meetings"
    for key in ("dictation_on", "meetings_on"):
        prefs.set(key, False)
    assert not permissions.mic_needed() and doctor.check_microphone()[0] == doctor.OK
    prefs.set("voice_on", True)
    assert permissions.mic_needed()


def test_the_setup_again_doesnt_promise_the_voice(fresh_prefs, monkeypatch):
    from mint.ui import onboarding
    one = onboarding.Onboarding.__new__(onboarding.Onboarding)
    monkeypatch.setattr(one, "_has_key", lambda: True, raising=False)
    monkeypatch.setattr(one, "_status", lambda kind: "denied" if kind == "microphone" else "allowed", raising=False)
    assert one._still_off()[1] is True
    prefs.set("voice_on", False)
    off, blocked = one._still_off()
    assert not blocked and len(off) == 1 and "wake word" not in off[0][1]
    for key in ("dictation_on", "meetings_on"):
        prefs.set(key, False)
    assert one._still_off() == ([], False)


def test_the_setup_turns_voice_on_only_with_its_own_button(fresh_prefs, monkeypatch):
    from mint.ui import onboarding
    one = onboarding.Onboarding.__new__(onboarding.Onboarding)
    went = []
    one.page = onboarding.PAGES.index("hear")
    monkeypatch.setattr(one, "_go", went.append, raising=False)
    prefs.set("voice_on", False)
    one._hear_listen()
    assert prefs.hears() and went == [one.page], "the page is drawn again, and nothing listens yet"


def test_keys_still_held_when_they_are_switched_off_are_let_go():
    from mint.core import hotkeys
    calls = []
    chord = hotkeys.ModifierChord("fn+ctrl", lambda: None, lambda: calls.append("release"), on_drop=lambda: calls.append("drop"))
    chord.monitors, chord.down_at, chord.holding = [], 1.0, True
    chord.stop()
    chord.down_at = 1.0
    chord.stop()
    chord.stop()
    assert calls == ["release", "drop"]


def test_asked_for_in_words(fresh_prefs, monkeypatch):
    def say(setting, value):
        return session.Mint._set_preference(None, setting, value)
    prefs.set("voice_on", False)
    prefs.set("mic", False)
    for setting in ("microphone", "spoken_replies"):
        assert say(setting, "on").startswith("NOT CHANGED: Voice is off")
    assert not prefs.get("mic")
    for words in ("voice", "wake word", "hey mint"):
        assert own_settings.find(words).key == "voice_on", words
    assert own_settings.find("spoken replies").key == "voice" and own_settings.find("microphone").key == "mic"
    found = own_settings.find("voice")
    monkeypatch.setattr(own_settings, "user_words", lambda: "turn on voice")
    assert "now on" in own_settings.change(found, "on") and prefs.hears(), "with its microphone"
    for words in ("be quiet", "turn your voice off", "stop talking", "turn off the wake word", "turn off hey mint", ""):
        monkeypatch.setattr(own_settings, "user_words", lambda words=words: words)
        said = say("voice", "off")
        assert said.startswith("NOT CHANGED") and "spoken_replies" in said and prefs.voice(), words
    for words in ("turn off voice", "Hey Mint, switch the voice off please", "disable voice"):
        prefs.set("voice_on", True)
        monkeypatch.setattr(own_settings, "user_words", lambda words=words: words)
        said = say("voice", "off")
        assert "now off" in said and "turn on voice" in said and not prefs.voice(), words
    prefs.set("mic", True)
    for setting in ("microphone", "spoken_replies"):
        assert "Voice is off" in say(setting, "status") and " ON" not in say(setting, "status")
    monkeypatch.setattr(own_settings, "user_words", lambda: "turn on the voice again")
    assert "now on" in say("voice", "on")


def test_voice_on_when_it_is_on_already(fresh_prefs, monkeypatch):
    """Somebody who never saw the switch: "voice" may mean the microphone, or the spoken replies."""
    def say(value, words=""):
        monkeypatch.setattr(own_settings, "user_words", lambda: words)
        return session.Mint._set_preference(None, "voice", value)
    prefs.set("voice", False)
    for said in (say("on", "talk to me again"), say("status")):
        assert "set spoken_replies on" in said and "microphone is ON" in said
    prefs.set("voice", True)
    prefs.set("mic", False)
    assert "microphone is OFF" in say("on", "talk to me") and not prefs.get("mic"), "not asked for in so many words"
    assert "now on" in say("on", "turn on voice") and prefs.hears()
    prefs.set("voice_on", False)
    assert say("off", "turn off voice") == "'Voice' is already off."


@pytest.mark.parametrize("last_word, ends, closes", [(None, None, 1.5), (0.5, 0.5, 3.5), (2.0, 2.0, 5.0), (0.0, 10.0, 13.0)])
def test_a_reconnect_waits_for_an_answer_in_text(monkeypatch, last_word, ends, closes):
    """...and until Mint has decided whether to carry on with the request (_autopilot_tick: 2 s after the turn's end, which can
    come long after its last word)."""
    from mint.tools import extra
    now, closed = [100.0], []

    async def close():
        closed.append(now[0] - 100)

    async def sleep(seconds):
        now[0] += seconds
        if ends is not None and now[0] - 100 >= ends and mint._turn_open:
            mint._turn_open, mint._model_active_at, mint._turn_ended_at = False, 100 + last_word, 100 + ends
    monkeypatch.setattr(extra.asyncio, "sleep", sleep)
    monkeypatch.setattr(extra.time, "monotonic", lambda: now[0])
    mint = SimpleNamespace(audio=SimpleNamespace(playing=False), _busy=False, _turn_open=ends is not None,
                           session=SimpleNamespace(close=close), audio_in=SimpleNamespace(empty=lambda: True))
    asyncio.run(extra._reconnect_quietly(mint))
    assert closed == [closes]
    assert "self._turn_open = False\n                self._turn_ended_at = time.monotonic()" in Path(session.__file__).read_text()


@pytest.mark.parametrize("value, words", [("status", ""), ("off", "stop talking"), ("on", "talk to me"), ("off", "turn off voice")])
def test_undo_leaves_a_microphone_the_user_muted(fresh_prefs, monkeypatch, value, words):
    from mint.tools import undo
    monkeypatch.setattr(undo, "_seen", {"voice_on": True, "mic": True})
    monkeypatch.setattr(undo, "_changes", {})
    kept = []
    monkeypatch.setattr(undo, "record", lambda kind, what, spec, *a: kept.append(spec["values"]))
    monkeypatch.setattr(own_settings, "user_words", lambda: words)
    prefs.set("mic", False)                                      # by hand, a moment ago
    undo._on_setting("mic", False)
    said = session.Mint._set_preference(None, "voice", value)
    undo._on_setting("voice_on", prefs.voice())
    undo.after_preference({"setting": "voice", "value": value}, said)
    assert kept == ([{"voice_on": True}] if words == "turn off voice" else [])


@pytest.mark.parametrize("by_hand", ["mic", "voice_on"])
def test_undo_leaves_what_the_user_turned_on_by_hand(fresh_prefs, monkeypatch, by_hand):
    """Turned on by hand an hour ago; "turn on voice" then turned on only the other one."""
    from mint.tools import undo
    other = {"mic": "voice_on", "voice_on": "mic"}[by_hand]
    monkeypatch.setattr(undo, "_seen", {"voice_on": False, "mic": False})
    monkeypatch.setattr(undo, "_changes", {})
    kept = []
    monkeypatch.setattr(undo, "record", lambda kind, what, spec, *a: kept.append(spec["values"]))
    monkeypatch.setattr(own_settings, "user_words", lambda: "turn on voice")
    prefs.set("voice_on", by_hand == "voice_on")
    prefs.set("mic", by_hand == "mic")
    undo._on_setting(by_hand, True)
    said = session.Mint._set_preference(None, "voice", "on")
    undo._on_setting(other, True)
    undo.after_preference({"setting": "voice", "value": "on"}, said)
    assert kept == [{other: False}]
    said = session.Mint._set_preference(None, "voice", "status")
    undo.after_preference({"setting": "voice", "value": "status"}, said)
    assert len(kept) == 1, "told once"


@pytest.mark.parametrize("voice, mic", [(True, False), (False, False), (False, True)])
def test_undo_puts_voice_and_its_microphone_back(fresh_prefs, monkeypatch, voice, mic):
    from mint.tools import undo
    prefs.set("voice_on", voice)
    prefs.set("mic", mic)
    monkeypatch.setattr(undo, "_seen", {"voice_on": voice, "mic": mic})
    monkeypatch.setattr(undo, "_changes", {})
    kept = []
    monkeypatch.setattr(undo, "record", lambda kind, what, spec, *a: kept.append(spec))
    monkeypatch.setattr(own_settings, "user_words", lambda: "turn on voice")
    said = session.Mint._set_preference(None, "voice", "on")
    assert "now on" in said and prefs.hears()
    for key in ("mic", "voice_on"):                              # (what the settings listener does)
        undo._on_setting(key, prefs.get(key))
    undo.after_preference({"setting": "voice", "value": "on"}, said)
    assert len(kept) == 1
    undo._prefs(kept[0])
    assert (prefs.voice(), bool(prefs.get("mic"))) == (voice, mic)


def test_training_with_voice_off_says_what_to_do_first(fresh_prefs, monkeypatch):
    from mint.tools import setup_guide
    prefs.set("voice_on", False)
    found = setup_guide._voice()
    assert found["state"] == setup_guide.MISSING and found["need"] == "turn on Voice" and found["page"] == "general"
    seen = []
    monkeypatch.setattr(setup_guide, "summary", lambda: [{**setup_guide._r(setup_guide.MISSING, "", need=need), "id": fid, "title": title, "enables": "it"}
                                                         for fid, title, need in (("voice_training", "Voice training", "turn on Voice"),
                                                                                  ("telegram", "Telegram", "connect Telegram"))])
    monkeypatch.setattr(setup_guide, "_line", lambda result: seen.append(result["id"]) or result["title"])
    said = setup_guide.setup_status({})
    assert "Telegram" in said and "Voice training" not in said, "not in the list of what is still to do: it is off on purpose"
    prefs.set("voice_on", True)
    assert "Voice training" in setup_guide.setup_status({})


def test_no_page_tells_to_say_something_with_voice_off(fresh_prefs):
    assert prefs.ask_word() == "say"
    prefs.set("mic", False)
    assert prefs.ask_word() == "say"                             # (only the button: a click brings it back)
    prefs.set("voice_on", False)
    assert prefs.ask_word() == "type"
    root = Path(session.__file__).parents[1] / "ui"
    fixed = {"settings.py": ("Say “stop remembering”", "Say \\\"do that again", "- say “run", "then say “run", "\"By voice they work"),
             "settings_apps.py": ("\" By voice it works",), "music_player.py": ("Say “play",), "island.py": ("- say 'show",),
             "composio_setup.py": ("or say “connect",), "library_window.py": (": say “connect",),
             "onboarding.py": ("Try saying one", " Saying “stop”"), "../tools/setup_guide.py": ("setup - say “",),
             "../tools/shortcut_maker.py": ("\"say “run",)}
    for name, gone in fixed.items():
        text = (root / name).read_text()
        for words in gone:
            assert words not in text, (name, words)


# --- keys and menus -----------------------------------------------------------------------------------------------------

def _registered(monkeypatch, scratch):
    p = presence_with(Bar(), monkeypatch, ["menubar", "clipboard_key", "files", "dictation"])
    keys, chords = [], []
    p._look_for_lite = p._register_dictation = lambda *a: None
    p._hotkeys = SimpleNamespace(clear=lambda: None, register=lambda key, *a, **k: bool(key) and (keys.append(key) or True))
    from mint.ui import presence
    monkeypatch.setattr(presence.hotkeys, "ModifierChord", lambda key, *a, **k: chords.append(key) or
                        SimpleNamespace(start=lambda: None, stop=lambda: None))
    p.register_shortcuts()
    return keys, chords


def test_the_talk_keys_are_free_and_the_chats_key_stays(fresh_prefs, scratch, monkeypatch):
    prefs.set("shortcuts", {**prefs.get("shortcuts"), "toggle": "cmd+j", "talk": "ctrl+alt+t", "talk_hold": "fn+ctrl"})
    keys, chords = _registered(monkeypatch, scratch)
    assert {"cmd+j", "ctrl+alt+t"} <= set(keys) and chords == ["fn+ctrl"]
    prefs.set("voice_on", False)
    keys, chords = _registered(monkeypatch, scratch)
    assert "cmd+j" in keys and "ctrl+alt+t" not in keys and not chords


def test_the_menu_bar_icons_menu(scratch, pref):
    voice, calls = [False], []
    bar = Bar()
    shown = menubar.MenuBarItem({n: (lambda n=n: calls.append(n)) for n in menubar.HOOKS}, bar=bar, mic=lambda: False,
                                voice=lambda: voice[0])
    shown.show()
    rows = titles(bar.items[0])
    assert rows[:2] == [menubar.VOICE_OFF, "Turn voice on"] and "Open chat" in rows
    for gone in ("Talk to Mint", "Turn microphone on", menubar.MIC_OFF):
        assert gone not in rows, gone
    more = [str(i.title()) for i in row(bar.items[0], "More").submenu().itemArray()]
    assert "Open chat" not in more and "Go to sleep" not in more
    shown.target.fire_(row(bar.items[0], "Turn voice on"))
    shown.target.fire_(row(bar.items[0], "Open chat"))
    assert calls == ["voice_on", "chat"]
    voice[0] = True
    shown.fill(bar.items[0].menu)
    assert {"Talk to Mint", "Turn microphone on"} <= set(titles(bar.items[0]))


@pytest.mark.parametrize("state, line", [("sleeping", menubar.VOICE_OFF), ("awake", menubar.VOICE_OFF),
                                         ("working", menubar.LABELS["working"])])
def test_the_status_line(state, line):
    assert menubar.status_lines(True, state, mic=False, voice=False) == [line]
    assert menubar.status_lines(False, voice=False) == [menubar.VOICE_OFF]


# --- the notch and the chat ---------------------------------------------------------------------------------------------

def test_the_notch_keeps_its_chat_button_and_loses_the_voices_three(fresh_prefs):
    n = notch.Notch()
    n.hud = SimpleNamespace(_state="sleeping", _activity=None)
    n.buttons = [(name, name) for name in ("bubble.left.fill", *notch.VOICE_BUTTONS, "gearshape.fill", "stop.fill")]
    assert [name for name, _ in n._row()] == ["bubble.left.fill", *notch.VOICE_BUTTONS, "gearshape.fill"]
    prefs.set("voice_on", False)
    assert [name for name, _ in n._row()] == ["bubble.left.fill", "gearshape.fill"]
    source = Path(notch.__file__).read_text()
    for name in notch.VOICE_BUTTONS:
        assert source.count(f'"{name}"') > 1, f"{name} is a button of the notch"


def test_the_notchs_text_box_has_no_microphone(fresh_prefs):
    _, with_mic = notch_composer.composer(420, 120, lambda text: None, lambda: None, on_mic=lambda: None)
    _, without = notch_composer.composer(420, 120, lambda text: None, lambda: None, on_mic=None)
    assert not with_mic.mic.isHidden() and without.mic.isHidden()


def test_the_chat_without_the_voices_buttons(fresh_prefs, monkeypatch):
    from mint.ui import chat
    from mint.screen import ground
    monkeypatch.setattr(ground, "OWN_CHAT", None)
    monkeypatch.setattr(chat.ChatPanel, "_load_history", lambda self: None)
    panel = chat.ChatPanel(lambda *a: None, lambda: None)
    panel.build()                                                # (built, never shown)
    voices = (panel._mic, panel._voice, panel._sleep)
    assert not any(b.isHidden() for b in voices) and "Say" in str(panel._empty.stringValue())
    before = panel._status.frame().size.width
    prefs.set("voice_on", False)
    panel.refresh()
    assert all(b.isHidden() for b in voices) and not panel._more.isHidden() and not panel._eye.isHidden()
    assert "Say" not in str(panel._empty.stringValue()) and panel._status.frame().size.width > before, "their room is used"
    shown = sorted(b.frame().origin.x for b in (panel._more, panel._eye))
    assert shown[1] - shown[0] == 30, "no gap where the others were"


# --- Settings -----------------------------------------------------------------------------------------------------------

def _switch(page, label):
    import AppKit
    return next(v for v in _views(page.doc) if isinstance(v, AppKit.NSSwitch) and v.accessibilityLabel() == label)


def test_the_switch_in_general_turns_only_the_voice_off(fresh_prefs):
    import AppKit
    win = _window()
    switch = _switch(_built(win, "general"), "Voice")
    switch.setState_(AppKit.NSControlStateValueOff)
    _press(win, switch)                                          # (nothing is asked: it is back with one click)
    assert not prefs.voice() and prefs.assistant()
    win = _window()
    switch = _switch(_built(win, "general"), "Voice")
    switch.setState_(AppKit.NSControlStateValueOn)
    _press(win, switch)
    assert prefs.hears()


@pytest.mark.parametrize("key", settings_window.VOICE_PAGES)
def test_a_page_of_the_voice_offers_to_turn_it_on(key, fresh_prefs):
    prefs.set("voice_on", False)
    win = _window()
    page = _built(win, key)
    assert "Voice is off" in _texts(page.doc) and "Turn on" in _titles(page.doc)
    assert ("Answer in" in _texts(page.doc)) is (key == "speaking"), "the language of what is typed"
    _press(win, next(b for b in _views(page.doc) if hasattr(b, "title") and str(b.title()) == "Turn on"))
    assert prefs.voice()


@pytest.mark.parametrize("trained", [True, False])
def test_a_voiceprint_can_be_deleted_with_voice_off(fresh_prefs, monkeypatch, trained):
    real = settings_window.SettingsWindow._facts_voice
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_voice", lambda self: {**real(self), "enrolled": trained, "stale": False})
    prefs.set("voice_on", False)
    assert ("Forget my voice" in _texts(_built(_window(), "voice").doc)) is trained


def test_search_offers_the_switch_only_where_it_is(fresh_prefs):
    label = "General ▸ Voice on or off"
    found = lambda: [hit[2] for hit in settings_window.search("wake word off")]                  # noqa: E731
    prefs.set("voice_on", False)
    assert label in found()
    prefs.set("assistant_on", False)
    assert label not in found()


@pytest.mark.parametrize("name", ["waveform", "waveform.slash", "rectangle.topthird.inset.filled"])
def test_the_pictures_exist(name):
    import AppKit
    assert AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None) is not None


# --- the launcher -------------------------------------------------------------------------------------------------------

def test_the_launcher_reads_the_same_setting():
    ear = ROOT / "launcher/ear"
    assert 'prefs["voice_on"] as? Bool ?? true' in (ear / "Listener.swift").read_text()
    main = (ear / "main.swift").read_text()
    assert "let micOn = Settings.hears(prefs)" in main and "if micOn { startListener() }" in main
    assert "self.listening, Settings.hears(Settings.read()) { self.startListener() }" in main
