# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A request never ends in silence (10 Oct): the user asked for a "build" folder, find_files found nothing, the
model ended its turn without a word and Mint fell asleep 6 s later - "it just died". Talking over the reply put Mint
to sleep in the same second; the model once *said* ",name:find_files}" instead of calling it; and Spotlight timing
out under load came back as "Nothing found"."""
import asyncio
import time

try:
    from mint.app import session
    from mint.voice import listening
    from mint.tools import harness as ht
except ImportError:
    from mint import session, listening
    from mint import harness_tools as ht


class _Live:
    def __init__(self):
        self.sent = []

    async def send_realtime_input(self, text=None, **_):
        self.sent.append(text)

    async def close(self):
        self.sent.append("closed")


class _Audio:
    playing = False


class _Queue:
    def empty(self):
        return True


class _UI:
    def __init__(self):
        self.said = []

    def assistant_said(self, text):
        self.said.append(text)


def _mint(**kw):
    m = session.Mint.__new__(session.Mint)
    m.session = _Live()
    m._stop_epoch = 1
    m._heard, m._said = "", ""
    m._busy = False
    m._tool_task = None
    m._model_active_at = 0.0
    m.audio, m.audio_in, m.ui = _Audio(), _Queue(), _UI()
    m._window = listening.Window()
    m.printed = []
    m._print = m.printed.append
    m._tools_unspoken = 1
    m._flush_playback = lambda: None
    m.loop = None
    m.__dict__.update(kw)
    return m


def _quiet(monkeypatch):
    try:
        from mint.app import control, live
    except ImportError:
        from mint import control, live
    monkeypatch.setattr(control, "stopped", lambda: False)
    monkeypatch.setattr(live, "request", lambda: "find the build folder in the chrome extension")
    monkeypatch.setattr(live, "current_request", lambda: "find the build folder in the chrome extension")


def test_quiet_after_tools_asks_the_model_to_answer(monkeypatch):
    _quiet(monkeypatch)
    m = _mint()
    asyncio.run(m._silence_watch(1, time.monotonic(), 0.3))
    assert len(m.session.sent) == 1 and "said nothing" in m.session.sent[0]
    assert "build folder" in m.session.sent[0]
    assert m._window.until == float("inf")                  # still handling: no follow-up clock, no sleep


def test_no_rescue_when_the_model_carries_on(monkeypatch):
    _quiet(monkeypatch)
    m = _mint()
    since = time.monotonic()

    async def run():
        task = asyncio.create_task(m._silence_watch(1, since, 0.6))
        await asyncio.sleep(0.2)
        m._model_active_at = time.monotonic()               # the model's answer arrives
        await task
    asyncio.run(run())
    assert m.session.sent == []


def test_no_rescue_when_it_already_spoke_or_the_user_stopped(monkeypatch):
    _quiet(monkeypatch)
    spoke = _mint(_tools_unspoken=0)
    asyncio.run(spoke._silence_watch(1, time.monotonic(), 0.2))
    stopped = _mint(_stop_epoch=2)
    asyncio.run(stopped._silence_watch(1, time.monotonic(), 0.2))
    assert spoke.session.sent == [] and stopped.session.sent == []


def test_after_one_nudge_the_next_model_takes_the_request(monkeypatch):
    """7 Dec: gemini-4-live said nothing after web_search, was nudged twice (2 x 8 s) and then the screen said "ask me
    again". Now one nudge, then the model is benched and the request goes to the next one at once."""
    _quiet(monkeypatch)
    from mint.voice import live_models
    struck, moved = [], []
    monkeypatch.setattr(live_models, "record", lambda kind, model, env, why: struck.append((kind, model)))
    monkeypatch.setattr(live_models, "next_attempt", lambda kind, model, env, now=None: ("models/other-live", env))
    m = _mint(_rescues=session.Mint.MAX_RESCUES,
              _fresh_retry="find the build folder in the chrome extension")      # (the fresh session was tried)

    async def run():
        m.loop = asyncio.get_running_loop()

        async def switch(why, at_once=False):
            moved.append((why, at_once))
        m._switch_model = switch
        await m._silence_watch(1, time.monotonic(), 0.2)
        await asyncio.sleep(0.05)
    asyncio.run(run())
    assert m.session.sent == []                              # no second nudge, no second wait
    assert struck == [("silent", session.config.MODEL)] and moved == [("silent after its tool results", True)]
    assert m._unanswered == "find the build folder in the chrome extension"
    assert m.ui.said == []                                   # never "ask me again" while another model is there


def test_one_nudge_only_then_a_spoken_sorry_when_no_model_is_left(monkeypatch):
    _quiet(monkeypatch)
    from mint.voice import live_models
    monkeypatch.setattr(live_models, "record", lambda *a, **k: None)
    monkeypatch.setattr(live_models, "next_attempt", lambda *a, **k: None)
    spoken = []
    m = _mint(_rescues=session.Mint.MAX_RESCUES)
    m._speak_sorry = spoken.append
    asyncio.run(m._silence_watch(1, time.monotonic(), 0.2))
    assert session.Mint.MAX_RESCUES == 1
    assert m.session.sent == []
    assert m.ui.said and "ask me again" not in m.ui.said[0] and spoken == m.ui.said     # said out loud too
    assert m._window.until != float("inf")                  # now the follow-up window may end


def test_first_silence_retries_in_a_fresh_session_on_the_next_key_then_the_next_model(monkeypatch):
    """7 Dec benchmark: the silences were per session, not per model or key. First one: the same model, fresh
    session, next key, request sent again - never a 2 minute wait."""
    _quiet(monkeypatch)
    from mint.core import gemini_keys
    from mint.voice import live_models
    for env in gemini_keys.ENVS:
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "k1")
    monkeypatch.setenv("GEMINI_API_KEY_2", "k2")
    monkeypatch.setattr(gemini_keys, "_bench", {})
    monkeypatch.setattr(session, "_live_env", "GEMINI_API_KEY")
    struck = []
    monkeypatch.setattr(live_models, "record", lambda kind, model, env, why: struck.append(kind))
    monkeypatch.setattr(live_models, "next_attempt", lambda kind, model, env, now=None: ("models/other-live", env))
    m = _mint()
    moved = []

    async def run():
        m.loop = asyncio.get_running_loop()

        async def switch(why, at_once=False):
            moved.append(why)
        m._switch_model = switch
        await m._silence_watch(1, time.monotonic(), 0.2)                 # first silence
        await asyncio.sleep(0.05)
        assert m.session.sent == ["closed"] and m._restarting and m._resume_handle is None
        assert m._unanswered == "find the build folder in the chrome extension" and moved == [] and struck == []
        assert gemini_keys.live_key(session.config.MODEL)[0] == "GEMINI_API_KEY_2"        # the next key
        m._speed_switching = False
        await m._silence_watch(1, time.monotonic(), 0.2)                 # silent again: now the next model
        await asyncio.sleep(0.05)
    asyncio.run(run())
    assert struck == ["silent"] and moved == ["silent after its tool results"]


def test_an_old_request_is_never_sent_again_and_a_changing_tool_is_not_run_twice(monkeypatch):
    _quiet(monkeypatch)
    from mint.app import live
    m = _mint()
    m.loop = asyncio.new_event_loop()
    try:
        monkeypatch.setattr(live, "current_request", lambda: "")        # nothing current: only a stale learner line
        asyncio.run(m._silence_watch(1, time.monotonic(), 0.2))
        assert m.session.sent and "said nothing" in m.session.sent[0] and not getattr(m, "_unanswered", "")   # the nudge, no resend
        monkeypatch.setattr(live, "current_request", lambda: "send the contract to Alex")
        m2 = _mint(_turn_hops=[("compose_email", 0.4)])
        m2._resend("send the contract to Alex")
        assert not getattr(m2, "_unanswered", "") and "must not be repeated: compose_email" in m2._carry_note
        m3 = _mint(_turn_hops=[("find_tools", 1.0), ("weather", 0.4)])
        m3._resend("what is the weather")
        assert m3._unanswered == "what is the weather" and not getattr(m3, "_carry_note", "")
    finally:
        m.loop.close()


def test_a_failed_close_does_not_leave_the_session_marked_as_restarting():
    m = _mint()

    async def boom():
        raise RuntimeError("closed already")
    m.session.close = boom
    asyncio.run(m._reconnect_fresh())
    assert not m._restarting and not m._speed_switching


def test_a_silent_model_is_not_benched_when_there_is_nowhere_to_go_or_switching_is_off(monkeypatch):
    from mint.core import prefs
    from mint.voice import live_models
    struck = []
    monkeypatch.setattr(live_models, "record", lambda *a, **k: struck.append(a))
    monkeypatch.setattr(live_models, "next_attempt", lambda *a, **k: None)
    m = _mint()
    m.loop = object()
    assert m._hand_to_next_model("x") is False and struck == []         # the only model keeps its place
    monkeypatch.setattr(live_models, "next_attempt", lambda *a, **k: ("models/other-live", ""))
    monkeypatch.setattr(prefs, "get", lambda key, *a: False if key == "switch_when_slow" else None)
    assert m._hand_to_next_model("x") is False and struck == []         # the user turned switching off


def test_the_sorry_is_spoken_with_the_macs_voice(monkeypatch):
    from mint.voice import devices
    calls = []
    monkeypatch.setattr(session.subprocess, "Popen", lambda argv, **kw: calls.append(argv))
    monkeypatch.setattr(session.sys, "platform", "darwin")
    monkeypatch.setattr(devices, "mic_users", lambda exclude_pids=None: [])
    m = _mint()
    m.asleep = m.paused = False
    m.meet = None
    m._speak_sorry("Sorry.")
    assert calls == [["/usr/bin/say", "Sorry."]]


def test_the_sorry_never_talks_over_a_call_or_a_resting_mint(monkeypatch):
    """Audit: the Mac-voice sorry ignored a call in another app, a Meet call and a sleeping Mint."""
    from mint.voice import devices
    calls = []
    monkeypatch.setattr(session.subprocess, "Popen", lambda argv, **kw: calls.append(argv))
    monkeypatch.setattr(session.sys, "platform", "darwin")
    users = [[{"pid": 1, "name": "zoom.us"}]]
    monkeypatch.setattr(devices, "mic_users", lambda exclude_pids=None: users[0])
    m = _mint()
    m.asleep = m.paused = False
    m.meet = None
    m._speak_sorry("Sorry.")                                    # another app has the mic
    users[0] = []
    m.asleep = True
    m._speak_sorry("Sorry.")                                    # resting
    m.asleep, m.meet = False, object()
    m._speak_sorry("Sorry.")                                    # in a Meet call
    assert calls == []


def test_tool_call_text_is_cut_and_the_real_call_requested(monkeypatch):
    _quiet(monkeypatch)
    m = _mint(_tools_unspoken=0)
    assert not m._leak_check("I found the main folders")
    assert m._leak_check(",name:find_files}")
    assert m._leak_check(" and more words after it")         # the rest of that turn is cut too
    asyncio.run(m._silence_watch(1, time.monotonic(), 0.2, leaked=True))
    assert len(m.session.sent) == 1 and "Make the real tool call" in m.session.sent[0]
    for text in (",name:web_goal}", ",name:read_url}", ",name:read_url", "Name:read_url}", '{"name": "open_app"', "use_tool(name='x')", "default_api.find_files(", "tool_code"):
        assert session.Mint._LEAK.search(text), text
    for text in ("Your name is Boss.", "I named the file build.zip", "Here are the arguments for it"):
        assert not session.Mint._LEAK.search(text), text


def test_talking_over_the_reply_keeps_mint_listening():
    w = listening.Window(follow_up=6.0)
    w.finished(100.0)                                       # the window began before the tool ran
    w.hold(110.0)                                           # the user talks over the reply at 110 s
    assert not w.should_sleep(110.5)
    assert w.should_sleep(116.5)


def test_spotlight_timeout_keeps_what_came_back(monkeypatch):
    import subprocess

    def slow(argv, **kw):
        raise subprocess.TimeoutExpired(argv, kw.get("timeout"), output="/tmp/x/a/build\n/tmp/x/b/build\n")
    monkeypatch.setattr(subprocess, "run", slow)
    assert ht._mdfind(["-name", "build"]) == ["/tmp/x/a/build", "/tmp/x/b/build"]


def test_a_name_with_a_place_finds_the_folder_in_that_place(tmp_path, monkeypatch):
    for place in ("Projects/Work/chrome-plugin/build", "Projects/other/build", "Projects/Task_builder",
                  "Projects/Work/chrome-plugin/src"):
        (tmp_path / place).mkdir(parents=True)
    monkeypatch.setattr(ht, "_mdfind", lambda argv, **kw: [])          # Spotlight has nothing: the walk finds it
    monkeypatch.setattr(ht, "_blocked", lambda path, write=False: "")  # (tmp_path is outside the home folder)
    found = ht._search_paths("chrome build", tmp_path, "folder", 20)
    assert found and found[0] == tmp_path / "Projects/Work/chrome-plugin/build"
    plain = ht._search_paths("build", tmp_path, "folder", 20)
    assert {p.name for p in plain[:2]} == {"build"}                    # exact names before Task_builder


def test_folders_macos_refuses_turn_into_a_permission_ask(tmp_path, monkeypatch):
    try:
        from mint.core import permit
    except ImportError:
        from mint import permit
    locked = tmp_path / "Downloads"
    locked.mkdir()
    real = ht.os.scandir

    def scandir(path):
        if str(path) == str(locked):
            raise PermissionError(1, "Operation not permitted")
        return real(path)
    monkeypatch.setattr(ht.os, "scandir", scandir)
    monkeypatch.setattr(ht, "_mdfind", lambda argv, **kw: [])
    monkeypatch.setattr(ht, "_blocked", lambda path, write=False: "")
    monkeypatch.setattr(ht, "_resolve", lambda raw, must_exist=True: (locked, ""))
    result = ht.find_files({"query": "taxes", "folder": str(locked)})
    assert "lacks Files access" in result
    assert permit.from_result(result) == "files"


def test_the_users_words_rank_the_right_folder_first(tmp_path, monkeypatch):
    try:
        from mint.app import live
    except ImportError:
        from mint import live
    for place in ("a/Task_builder/work/x/build", "b/other/build", "Projects/Work/chrome-plugin/build"):
        (tmp_path / place).mkdir(parents=True)
    paths = [str(tmp_path / p) for p in ("a/Task_builder/work/x/build", "b/other/build",
                                          "Projects/Work/chrome-plugin/build")]
    monkeypatch.setattr(ht, "_mdfind", lambda argv, **kw: paths if "-name" in argv else [])
    monkeypatch.setattr(ht, "_blocked", lambda path, write=False: "")
    monkeypatch.setattr(live, "request", lambda: "find the build folder somewhere in my Chrome extension project")
    found = ht._search_paths("build", None, "folder", 20)
    assert found[0] == tmp_path / "Projects/Work/chrome-plugin/build"


def test_a_key_switch_after_the_answer_does_not_redo_the_job():
    m = _mint(_tools_at=time.monotonic() - 5, _answered_at=time.monotonic() - 1, task=None)
    assert m._working_on_request() and not m._job_open()                # answered after its last tool
    m._answered_at = m._tools_at - 1
    assert m._job_open()                                                # tools since the last words: mid-job


def test_asking_find_tools_again_gives_the_arguments_again(monkeypatch):
    try:
        from mint.tools import diet
    except ImportError:
        from mint import tool_diet as diet
    family = next(f for f, info in diet.FAMILIES.items() if "find_files" in info["tools"])
    diet._shown.clear()
    diet._served.clear()
    first = diet.pack([family], "find files")
    again = diet.pack([family], "find files", again=True)
    assert "find_files" in first and "args:" in first
    assert "- find_files args:" in again and "call use_tool now" in again
