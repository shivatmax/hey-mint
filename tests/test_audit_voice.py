# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Seven faults an audit found in the voice path (22 Dec), each with the test that keeps the fix from going too far.
No sound, no audio device, no model: the fakes of test_voice_path.py."""
import asyncio
import threading
import time

import pytest
from test_voice_path import (NS, _chunk, _content, _frames, _hold, _Live, _Talk, _msg, _queued, _run, _tone, mint,  # noqa: F401
                             models)

from mint.agents import runtime
from mint.app import autopilot, live, pending_work, session
from mint.voice import listening


@pytest.fixture(autouse=True)
def _fresh_autopilot():
    autopilot.reset()
    yield
    autopilot.reset()


async def _utter(m, words):
    m.asleep, m.text_mode, m.hands_free, m._gate = False, False, True, None
    for f in _frames((1.0, 6000)):
        await m._route_audio(f, False)
    await m._handle(_msg(server_content=_content(input_transcription=NS(text=words))))
    for f in _frames((1.5, 0)):
        await m._route_audio(f, False)


def _moves(m, monkeypatch):
    del m._start_addressee_check
    moved = []
    m._move_model = lambda why, **k: moved.append(why)
    monkeypatch.setattr(session, "STALL_AFTER", 0.3)
    return moved


def _quick_watch(m):
    real = session.Mint._voice_watch
    m._voice_watch = lambda wait=0.4: real(m, 0.4)


# --- 1. a turn that is silent on purpose benches nothing ----------------------------------------------------------

def test_silent_turn_is_no_stall(mint, monkeypatch):
    moved = _moves(mint, monkeypatch)

    async def s():
        await _utter(mint, "I want to")
        await mint._handle(_msg(server_content=_content(turn_complete=True)))
        await asyncio.sleep(0.8)
        assert not moved
    _run(mint, s)


def test_ignored_talk_is_not_deafness(mint, models):
    async def s():
        _quick_watch(mint)
        await _utter(mint, "kal subah chalenge market")
        mint._decide("ignore", "test")
        await mint._handle(_msg(server_content=_content(turn_complete=True)))
        await asyncio.sleep(1.2)
        assert mint.session.closed == 0
    _run(mint, s)


def test_an_acknowledgement_answered_with_nothing_is_no_stall(mint, monkeypatch):
    moved = _moves(mint, monkeypatch)
    monkeypatch.setattr(listening, "quick", lambda *a: "act")        # "okay" passes as meant for Mint

    async def s():
        await _utter(mint, "okay")
        await mint._handle(_msg(server_content=_content(turn_complete=True)))
        await asyncio.sleep(0.8)
        assert not moved
    _run(mint, s)


def test_an_empty_turn_on_a_real_request_is_still_a_stall(mint, monkeypatch):
    moved = _moves(mint, monkeypatch)
    monkeypatch.setattr(listening, "quick", lambda *a: "act")

    async def s():
        await _utter(mint, "what time is it in London")
        await mint._handle(_msg(server_content=_content(turn_complete=True)))
        await asyncio.sleep(0.8)
        assert moved
    _run(mint, s)


def test_real_deafness_still_reconnects(mint, models):
    async def s():
        _quick_watch(mint)
        await _utter(mint, "what time is it in London")
        await asyncio.sleep(1.2)
        assert mint.session.closed == 1
    _run(mint, s)


# --- 2. a typed request replaces held words ------------------------------------------------------------------------

def test_typed_replaces_sent_hold(mint):
    async def s():
        mint._held_clip = {"pcm": b"\1\0" * 100, "at": time.monotonic(), "sends": 1, "words": "", "on": mint.session}
        await mint.inject_text("open the calendar please")
        assert mint._held_clip is None
    _run(mint, s)


def test_a_timer_note_keeps_the_held_words(mint):
    async def s():
        mint._held_clip = clip = {"pcm": b"\1\0" * 100, "at": time.monotonic(), "sends": 1, "words": ""}
        await mint.inject_text("(System: the timer is up.)")
        assert mint._held_clip is clip
    _run(mint, s)


def test_words_held_after_an_older_typed_request_are_kept(mint):
    async def s():
        mint._held_clip = clip = {"pcm": b"\1\0" * 100, "at": time.monotonic(), "sends": 0, "words": ""}
        mint._pending_text = ["typed while offline"]
        await mint._send_pending_text()
        assert mint._held_clip is clip
    _run(mint, s)


# --- 3. a lookup backs what it found, not a deed -------------------------------------------------------------------

def test_read_backs_a_true_answer():
    live.typed("check my calendar")
    autopilot.note("calendar_events", {}, "10:00 standup")
    assert pending_work.unbacked("Your standup meeting is scheduled for 10.") == ""


@pytest.mark.parametrize("request_,said", [
    ("check my calendar", "I've scheduled it."),
    ("check my calendar", "Added to your calendar."),
    ("schedule a standup at 10", "Your standup meeting is scheduled for 10."),
    ("check my calendar and then schedule a standup", "Your standup meeting is scheduled for 10."),
])
def test_a_read_does_not_back_a_deed(request_, said):
    live.typed(request_)
    autopilot.note("calendar_events", {}, "10:00 standup")
    assert pending_work.unbacked(said)


def test_a_failed_read_backs_nothing():
    live.typed("check my calendar")
    autopilot.note("calendar_events", {}, "FAILED: no access")
    assert pending_work.unbacked("Your standup meeting is scheduled for 10.")


# --- 4. more of the transcript is not a new request ----------------------------------------------------------------

def test_late_transcript():
    live.heard("send Alex the", new_turn=True)
    autopilot.note("send_message", {}, "Sent to Alex.")
    live.heard(" notes")
    assert pending_work.unbacked("Sent.") == ""


@pytest.mark.parametrize("how", ["a new turn", "new speech in the same turn"])
def test_a_new_utterance_is_not_backed_by_the_last_ones_calls(how):
    live.heard("send Alex the notes", new_turn=True)
    autopilot.note("send_message", {}, "Sent to Alex.")
    if how == "a new turn":
        live.heard("send Alex the notes", new_turn=True)            # asked again: nothing sent for this one yet
    else:
        live.new_utterance()
        live.heard(" and email Sam the file")
    assert pending_work.unbacked("Sent.")


@pytest.mark.parametrize("verdict,new", [("act", True), ("ignore", False)])
def test_new_speech_mid_turn_is_a_new_utterance_only_if_it_is_for_mint(mint, verdict, new):
    async def s():
        mint._turn_open, mint._voice_turn = True, False
        await mint._on_heard("email Sam the file")
        before = live.turn()
        mint._decide(verdict, "test")
        assert (live.turn() != before) is new
    _run(mint, s)


# --- 5. audio kept while reconnecting goes with Stop and with sleep -------------------------------------------------

@pytest.mark.parametrize("how", ["stop", "sleep"])
def test_stop_drops_backlog(mint, how):
    async def s():
        mint.asleep, mint.session, mint.hands_free = False, None, True
        mint._outbound(_tone(3000))
        if how == "stop":
            await mint.stop_everything("menu")
        else:
            mint.go_to_sleep("x")
        mint._connected(_Live())
        assert mint.out_queue.empty()
    _run(mint, s)


@pytest.mark.parametrize("here, stopped", [(True, ["voice"]), (False, [])])
def test_stop_after_a_question_nothing_came_back_to_yet(mint, here, stopped):
    """On this Mac it is a sentence of its own. From Gemini it may be the end of "where is the bus stop"."""
    async def s():
        calls = []
        mint.session.local, mint.session.answering, mint.session.hush = here, lambda: False, lambda *a: None

        async def stop(source, read=False):
            calls.append(source)
        mint.stop_everything = stop
        await mint._on_heard("Tell me about the French revolution and where the bus")
        await mint._on_heard("stop")
        assert calls == stopped
    _run(mint, s)


def test_two_sentences_read_on_this_mac_stay_apart(mint):
    """They come whole, without Gemini's spaces: "what is the timeStop." was no stop."""
    async def s():
        mint.session.local, mint.session.answering, mint.session.hush = True, lambda: False, lambda: None
        await mint._on_heard("Send a message to Alex")
        await mint._on_heard("that I will be late")
        assert mint._heard == "Send a message to Alex that I will be late"
        mint.session.local = False
        await mint._on_heard("r")                                # (a piece of a word, from Gemini)
        assert mint._heard.endswith("later")
    _run(mint, s)


def test_a_typed_request_keeps_its_watch_when_side_talk_is_ignored(mint):
    async def s():
        mint._turn_open, mint._typed_turn, mint._voice_turn = True, True, False
        mint._asked_at = 5.0
        await mint._on_heard("kal subah chalenge market")
        mint._decide("ignore", "test")
        assert mint._asked_at == 5.0
    _run(mint, s)


def test_the_backlog_survives_a_sleep_that_does_not_happen(mint):
    async def s():
        mint.asleep, mint.session, mint.hands_free = False, None, False   # no hands-free: there is no sleep
        mint._outbound(_tone(3000))
        mint.go_to_sleep("x")
        mint._connected(_Live())
        assert not mint.out_queue.empty()
    _run(mint, s)


# --- 6. only a successful report backs a claim ----------------------------------------------------------------------

def _report(m, message):
    hub = runtime.Hub()
    hub.mint = m

    async def s():
        live.typed("send Alex the file")
        hub._outbox.append(message)
        await hub.flush()
        return pending_work.unbacked("I've sent it.")
    out = []

    async def go():
        out.append(await s())
    _run(m, go)
    return out[0]


@pytest.mark.parametrize("message", [
    "(FINISHED: background job) FAILED: no file.",
    "(FAILED: Mint's screen operator, about the user's request \"x\".) No window.",
    "(Background work update - not from the user.) Background job task-1 \"x\" could not finish: no file",
    "Background job task-1 (send) was stopped before it answered: tell the user it did not finish.",
    "Background job task-1 \"x\" ended without saying what it found. Do NOT guess a result.",
    "Cody [a1] finished \"send\". Result: done. It could NOT be saved at /tmp/x (no room) - tell the user.",
    "(Mint - not the user: background job task-1 is stuck - several steps in a row didn't work.)",
])
def test_failed_report_backs_nothing(mint, message):
    assert _report(mint, message)


@pytest.mark.parametrize("message", [
    "(FINISHED: Mint's screen operator, about the user's request \"send\".) Sent to Alex.",
    "(Background work update - not from the user.) Background job task-1 \"x\" finished. Result: sent the file; "
    "the first try failed, the second worked.",
    "(A message from your sub-agent, not from the user.) Cody [a1] finished \"send\". Result: sent.",
    "The answer to your interrupted call send (task-2) is in: sent.",
])
def test_a_successful_report_backs_it(mint, message):
    assert _report(mint, message) == ""


# --- 7. a tap on the talk keys does not eat the answer on its way ---------------------------------------------------

def test_empty_tap_keeps_the_answer(mint, monkeypatch):
    async def s():
        mint.asleep, mint._asked_at = False, time.monotonic()
        await _hold(mint, monkeypatch, bytes(3200))
        await mint._handle(_chunk())
        assert _queued(mint)
    _run(mint, s)


def test_a_tap_during_a_reply_still_cuts_it(mint, monkeypatch):
    async def s():
        mint.asleep, mint._turn_open = False, True
        await mint._handle(_chunk())
        _queued(mint)
        await _hold(mint, monkeypatch, bytes(3200))
        await mint._handle(_chunk(2))
        assert not _queued(mint)
    _run(mint, s)


# === the second audit (22 Dec) ======================================================================================

# --- 8. Stop drops what was typed while offline ---------------------------------------------------------------------

@pytest.mark.parametrize("how", ["menu", "typed"])
def test_stop_drops_a_request_typed_offline(mint, how):
    async def s():
        mint.session = None
        await mint.inject_text("email Bob the salary file")
        if how == "menu":
            await mint.stop_everything("menu")
        else:
            await mint.inject_text("stop")
        new = _Live()
        mint._connected(new)
        await mint._send_pending_text()
        assert not any("salary" in str(t) or str(t) == "stop" for t in new.text)
    _run(mint, s)


def test_what_is_typed_after_stop_is_kept(mint):
    async def s():
        mint.session = None
        await mint.stop_everything("menu")
        await mint.inject_text("open the calendar")
        new = _Live()
        mint._connected(new)
        await mint._send_pending_text()
        assert any("calendar" in str(t) for t in new.text)
    _run(mint, s)


# --- 9. each sender says whether it succeeded -----------------------------------------------------------------------

@pytest.mark.parametrize("message", [
    "(Mint's spreadsheet maker, not the user.) Saved 20 rows to ~/Downloads/e.xlsx. Tell the user briefly.",
    "(Mint's file action, not the user.) Compressed 3 files. Tell the user briefly.",
    "(Mint's convert job, not the user.) Saved ~/a.pdf. Tell the user briefly.",
    "(Mint's connector sign-in, not the user.) Slack is connected. Tell the user now, in one short sentence.",
])
def test_a_report_that_says_nothing_of_failing_backs_it(mint, message):
    assert _report(mint, message) == ""


@pytest.mark.parametrize("ok,backed", [(True, True), (False, False)])
def test_the_senders_own_word_decides(mint, ok, backed):
    words = "(Mint's file action.) It could not be done the first way." if ok else "(Mint's tracker.) Waiting for you."
    assert (_report(mint, pending_work.Report(words, ok)) == "") is backed


@pytest.mark.parametrize("result,ok", [("Saved 7 rows to /tmp/e.xlsx.", True), ("FAILED: no file.", False)])
def test_the_spreadsheet_maker_says_how_it_went(monkeypatch, result, ok):
    from mint.tools import saveto, sheets, work
    told = []
    done = threading.Event()
    monkeypatch.setattr(work, "_notify_mint", lambda text: (told.append(text), done.set()))
    monkeypatch.setattr(sheets, "_files", lambda *a: list(range(9)))
    monkeypatch.setattr(sheets, "make_spreadsheet", lambda *a: result)
    monkeypatch.setattr(saveto, "requested", lambda *a: "")
    sheets.tool({"source": "x"})
    assert done.wait(5)
    assert told[0].ok is ok


@pytest.mark.parametrize("ok", [True, False])
def test_a_connector_sign_in_says_how_it_went(monkeypatch, ok):
    from mint.tools import composio, everyday, work
    told = []
    monkeypatch.setattr(work, "_notify_mint", told.append)
    monkeypatch.setattr(everyday, "notify", lambda *a: None)
    composio.tell(pending_work.Report("Slack.", ok))
    assert told[0].ok is ok


@pytest.mark.parametrize("words,ok", [("DONE: Connected to Slack.", True), ("FAILED: Slack isn't connected.", False)])
def test_a_background_connect_flags_its_outcome(monkeypatch, words, ok):
    from mint.tools import hub
    told, done = [], threading.Event()
    monkeypatch.setattr(hub, "get", lambda name: NS(id="slack", name="Slack", fields=None))
    monkeypatch.setattr(hub, "status", lambda s: "setup")
    monkeypatch.setattr(hub, "connect", lambda *a, **k: words)
    monkeypatch.setattr(hub, "_tell", lambda text: (told.append(text), done.set()))
    hub._connect_in_background("slack")
    assert done.wait(5)
    assert told[0].ok is ok


# --- 10. a second "next" is still the same request ------------------------------------------------------------------

def test_a_second_next_keeps_the_request():
    live.heard("open slack, notes and mail one by one", new_turn=True)
    autopilot.note("open_app", {}, "Opened Slack")
    for _ in range(2):
        live.heard("next", new_turn=True)
        assert autopilot._sync_request() == "open slack, notes and mail one by one"


def test_a_repeated_full_request_still_resets():
    for _ in range(2):
        live.heard("continue sending the notes", new_turn=True)
        autopilot._sync_request()
        nothing = not autopilot.backed(False, True)
        autopilot.note("send_message", {}, "Sent.")
    assert nothing


# --- 11. after a reconnect the older typed request goes first -------------------------------------------------------

def test_held_words_go_after_the_older_typed_request(mint):
    order = []

    class Live(_Live):
        async def send_realtime_input(self, **kw):
            order.append("audio" if "audio" in kw else "text" if "text" in kw else "end")

    async def s():
        mint.session = None
        await mint.inject_text("open the calendar")
        mint._held_clip = {"pcm": b"\1\0" * 100, "at": time.monotonic(), "sends": 0, "words": ""}
        mint.asleep = False
        mint._connected(Live())
        await mint._send_pending_text()
        assert [o for o in order if o != "end"][:2] == ["text", "audio"]
    _run(mint, s)


def test_the_keys_coming_up_do_not_jump_the_queue(mint, monkeypatch):
    order = []

    class Live(_Live):
        async def send_realtime_input(self, **kw):
            order.append("audio" if "audio" in kw else "text" if "text" in kw else "end")

    async def s():
        mint.session, mint.asleep = None, False
        await mint.inject_text("open the calendar")
        hold = asyncio.ensure_future(_hold(mint, monkeypatch, _tone(3000, 32000)))
        await asyncio.sleep(0.2)
        mint._connected(Live())
        await asyncio.gather(hold, mint._send_pending_text())
        assert [o for o in order if o != "end"][0] == "text"
        assert "audio" in order
    _run(mint, s)


# --- 12. "thanks" is not a new request ------------------------------------------------------------------------------

async def _sent_then(m, more):
    m._turn_open = False
    await m._on_heard("send Alex the notes")
    m._decide("act", "rule")
    autopilot.note("send_message", {}, "Sent to Alex.")
    m._last_chunk_at -= 1.5
    m._model_active_at = time.monotonic() - 0.2
    await m._on_heard(more)
    m._decide("act", "rule")
    return pending_work.unbacked("I've sent it.")


@pytest.mark.parametrize("more", [" thanks", " okay, thank you so much", " अच्छा ठीक है"])
def test_thanks_does_not_undo_the_send(mint, more):
    async def s():
        assert await _sent_then(mint, more) == ""
    _run(mint, s)


@pytest.mark.parametrize("addressee_check", [True, False])
def test_a_new_order_is_still_a_new_utterance(mint, monkeypatch, addressee_check):
    from mint.core import prefs
    real = prefs.get
    monkeypatch.setattr(prefs, "get", lambda key, *a: addressee_check if key == "addressee_check" else real(key, *a))

    async def s():
        assert await _sent_then(mint, " and email Sam the file")
    _run(mint, s)


# --- 13. a tap does not lose a reply that ends while the keys are down ----------------------------------------------

async def _held_through_a_reply(m, monkeypatch, clip):
    from mint.voice import dictation
    m.asleep, m._asked_at, m._turn_open = False, time.monotonic(), True
    talk = _Talk(clip)
    monkeypatch.setattr(dictation, "talk", talk)
    await m.hold_to_talk(True)
    await m._handle(_chunk())
    await m._handle(_msg(server_content=_content(turn_complete=True)))
    assert not _queued(m)                       # nothing plays while the keys are down
    await m.hold_to_talk(False)


def test_a_tap_keeps_a_reply_that_ended_under_it(mint, monkeypatch):
    async def s():
        await _held_through_a_reply(mint, monkeypatch, bytes(3200))
        assert _queued(mint)
    _run(mint, s)


def test_real_words_still_drop_that_reply(mint, monkeypatch):
    async def s():
        await _held_through_a_reply(mint, monkeypatch, _tone(3000, 32000))
        assert not _queued(mint)
    _run(mint, s)


def test_an_answer_still_missing_after_a_tap_is_watched(mint, monkeypatch):
    moved = _moves(mint, monkeypatch)

    async def s():
        mint.asleep, mint._asked_at = False, time.monotonic()
        mint._watch_stall(mint._asked_at)
        from mint.voice import dictation
        monkeypatch.setattr(dictation, "talk", _Talk(bytes(3200)))
        await mint.hold_to_talk(True)
        await asyncio.sleep(0.5)                     # longer than the stall limit: the watch looks, and leaves
        assert not moved
        await mint.hold_to_talk(False)
        await asyncio.sleep(0.8)
        assert moved
    _run(mint, s)


def test_resending_old_words_keeps_newer_held_ones(mint, monkeypatch):
    monkeypatch.setattr(session, "ANSWER_NUDGE", 0.05)
    monkeypatch.setattr(session, "ANSWER_RESEND", 0.05)

    async def s():
        mint._turn_open, mint._heard, mint._after_wake, mint.asleep = True, "what time is it", True, False
        mint._turn_heard_at, mint._verdict, mint._typed_turn = time.monotonic(), None, False
        mint._held_clip = clip = {"pcm": b"\1\0" * 100, "at": time.monotonic(), "sends": 0, "words": ""}
        await mint._voice_answer_watch(time.monotonic())
        assert mint._held_clip is clip
    _run(mint, s)


# --- 14. Hindi words are words -------------------------------------------------------------------------------------

@pytest.mark.parametrize("said,filler", [("ok कल का मौसम बताओ", False), ("बताओ", False), ("अच्छा ठीक है", True),
                                         ("हम्म", True), ("okay ठीक", True)])
def test_hindi_requests_are_not_filler(mint, said, filler):
    assert mint._only_filler(said) is filler


# === the third audit (22 Dec) =======================================================================================

# --- 15. every sender of a report says how it went ------------------------------------------------------------------

def _senders_without_a_flag() -> list[str]:
    """Every call that hands the model a report, directly or through a function that only passes its text on (a
    module's own _notify / _tell / _say): its text must be a Report."""
    import ast
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "mint"
    flagged = {"report", "Report", "finish_message"}
    bad = []

    def name(call):
        f = call.func
        return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""

    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text())
        functions = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        senders, forwarders = {"_notify_mint", "tell_mint"}, set()

        def is_send(call):
            f = call.func
            if name(call) == "append" and isinstance(f.value, ast.Attribute):
                return f.value.attr in ("_outbox", "_finished")
            if name(call) == "_tell" and isinstance(f, ast.Attribute):
                return isinstance(f.value, ast.Name) and f.value.id == "hub"      # (music._tell is AppleScript)
            return name(call) in senders

        grew = True
        while grew:                                 # a function that passes its own parameter on is a sender too
            grew = False
            for fn in functions:
                params = {a.arg for a in fn.args.args} - {"self"}
                for call in (n for n in ast.walk(fn) if isinstance(n, ast.Call) and is_send(n)):
                    if call.args and isinstance(call.args[0], ast.Name) and call.args[0].id in params:
                        forwarders.add(id(call))
                        if fn.name not in senders and fn.name not in ("later", "go", "work", "run"):
                            senders.add(fn.name)
                            grew = True
        for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call) and is_send(n)):
            text = call.args[0] if call.args else None
            if id(call) in forwarders or (isinstance(text, ast.Call) and name(text) in flagged):
                continue
            bad.append(f"{path.relative_to(root)}:{call.lineno}")
    return bad


def test_every_report_sender_gives_a_flag():
    assert _senders_without_a_flag() == []


class _Now:
    def __init__(self, monkeypatch):
        from mint.ui import island
        self.told = []
        monkeypatch.setattr(island, "_later", lambda fn: fn())
        monkeypatch.setattr(island, "_notify_mint", self.told.append)
        self.island = island


@pytest.mark.parametrize("scene,method,module,function,result,ok", [
    ("ScreenScene", "cancel", "mint.tools.screenrec", "cancel", "Nothing to cancel.", False),
    ("ScreenScene", "stop", "mint.tools.screenrec", "stop", "Saved the screen recording of the screen (3 s) as x.",
     True),
    ("ScreenScene", "stop", "mint.tools.screenrec", "stop", "Not recording the screen.", False),
    ("ScreenScene", "confirm", "mint.tools.screenrec", "confirm", "Recording the screen (10x10).", True),
    ("OperatorScene", "stop", "mint.screen.operator", "stop", "Stopping.", False),
])
def test_a_click_on_the_island_says_how_it_went(monkeypatch, scene, method, module, function, result, ok):
    import importlib
    now = _Now(monkeypatch)
    monkeypatch.setattr(importlib.import_module(module), function, lambda *a, **k: result)
    getattr(getattr(now.island, scene), method)(object.__new__(getattr(now.island, scene)))
    assert now.told[0].ok is ok


def test_the_operators_own_message_is_flagged():
    assert pending_work.finish_message("send it", "Sent.", "done").ok is True
    assert pending_work.finish_message("send it", "No window.", "failed").ok is False
    assert pending_work.finish_message("send it", "NOT DONE: no window.", "done").ok is False
    assert pending_work.finish_message("tidy up", "Not much to do, three files moved.", "done").ok is True


# --- 16. real words in any script, and a yes to a question ----------------------------------------------------------

@pytest.mark.parametrize("more", [" சாமுக்கும் அனுப்பு", " স্যামকেও পাঠাও", " и Сэму тоже", " 5"])
def test_words_in_another_script_are_words(mint, more):
    async def s():
        assert await _sent_then(mint, more)
    _run(mint, s)


@pytest.mark.parametrize("said,more,new", [
    ("I sent Alex the notes. Should I email Sam too?", " yes", True),
    ("I sent Alex the notes. Should I email Sam too?", " haan", True),
    ("I sent Alex the notes. Should I email Sam too?", " हाँ", True),
    ("I sent Alex the notes. Should I email Sam too?", " thanks", False),
    ("Sent it to Alex.", " yes", False),
    ("I sent Alex the notes. Should I email Sam too?", " okay", True),
    ("I sent Alex the notes. Should I email Sam too?", " yes thanks", True),
    ("I sent Alex the notes. Should I email Sam too?", " yes please", True),
    ("I sent Alex the notes. Should I email Sam too?", " yes do it", True),
    ("I sent Alex the notes. Should I email Sam too?", " go ahead", True),
    ("I sent Alex the notes. Should I email Sam too?", " okay thanks", False),
    ("I sent Alex the notes. Kya main Sam ko bhi bhej doon?", " haan", True),
    ("I sent Alex the notes. क्या मैं सैम को भी भेज दूँ?", " हाँ", True),
    ("I've sent it to Alex. Anything else?", " okay", False),
    ("I've sent it to Alex. Anything else?", " okay great", False),
    ("I've sent it. Want me to do anything more?", " alright", False),
    ("I've sent it. Does that look right?", " yes thanks", False),
])
def test_a_yes_to_mints_question_is_a_request(mint, said, more, new):
    async def s():
        mint._turn_open = False
        await mint._on_heard("send Alex the notes")
        mint._decide("act", "rule")
        autopilot.note("send_message", {}, "Sent to Alex.")
        mint._said = said
        mint._last_chunk_at -= 1.5
        mint._model_active_at = time.monotonic() - 0.2
        await mint._on_heard(more)
        mint._decide("act", "rule")
        assert bool(pending_work.unbacked("I've emailed Sam.", live.newest(), live.said_yes())) is new
    _run(mint, s)


@pytest.mark.parametrize("said, offer", [
    ("Send them to Sam as well?", True), ("Should I email Sam when he replies?", True), ("Ready to send it?", True),
    ("Do you want the same sent to Sam?", True), ("Should we send it?", True), ("Do you want to send it now?", True),
    ("If you'd like, I can send it to Sam too?", True), ("If you like, I could email Sam too?", True),
    ("If you'd like, I'll send it to Sam too.", True), ("I can email Sam too if you'd like?", True),
    ("Email sent to Alex - all good?", False), ("Email sent to Alex — okay?", False), ("Email sent to Alex?", False),
    ("Reply sent to Sam; does that look right?", False), ("Call logged for Friday - does that work?", False),
    ("Message sent to Sam and Lee okay?", False), ("Should it go to Sam as well.", True),
    ("Kya aap chahte hain ki main bhej du?", True),
    ("Email was sent to Alex, all good?", False), ("Message is sent, okay?", False), ("Order was placed, okay?", False),
    ("Call was logged, does that work?", False), ("Email forwarded to Sam, all good?", False),
    ("Email successfully sent, okay?", False), ("Reply now sent, okay?", False), ("I'll be here if you want.", False),
    ("I'll be around if you like.", False), ("Should it bounce, I'll tell you.", False), ("Email went to Sam, all good?", False),
    ("Email sent successfully, okay?", False), ("Message sent just now, okay?", False), ("Reply sent via Gmail, all good?", False),
    ("Call scheduled Friday at 5, does that work?", False), ("Order placed successfully, does that work?", False),
    ("I can always email Sam too if you'd like.", True), ("I'll be happy to send it to Sam if you like.", True),
    ("Should it also go to Sam?", True), ("I'll wait if you want.", False),
    ("Let me know if you want me to make changes.", False), ("Is that how you want me to write them?", False),
    ("Do you want to check it?", False), ("If you want me to send it again, just ask.", False), ("Message sent to Sam too?", False),
    ("Email sent to Sam as well?", False), ("If you like, I can also email Sam.", True), ("Should I send Sam the help page?", True),
    ("I can forward it to Sam if you like.", True), ("Want me to help?", False), ("Do you want me to email Sam?", True),
    ("Email sent to Karun.", False), ("I sent it to Karun.", False), ("Sam ko bhi bhej doon kya?", True),
    ("Should I email Sam, who was on the call, too?", True), ("Want me to send it to Sam, when he's back?", True),
    ("Sent it to Alex, should I email Sam too?", True), ("Email Ted, too?", True),
    ("I'll be happy to help if you like.", False), ("I'll always be around if you want.", False), ("Can I help?", False),
    ("I'll keep an eye out if you like.", False), ("Email on its way to Sam, all good?", False), ("Order confirmed, okay?", False),
    ("Post published, all good?", False), ("Share link copied, okay?", False), ("Save complete, all good?", False),
    ("Email Ted too?", True), ("Text Fred as well?", True), ("Send the attached file to Sam too?", True),
    ("Email sent?", False), ("Should be there in a minute.", False),
    ("Should take about two minutes.", False), ("Shall be done.", False), ("Kya baat hai.", False),
    ("Should I email Sam.", True), ("Let me know if you like it?", False),
    ("Email sent to Alex, all good?", False), ("Reply sent, does that look right?", False), ("Message sent, okay?", False),
    ("Call logged, does that work?", False), ("Book added to your list, is that right?", False),
    ("Would you like me to email Sam too.", True), ("Let me know if you want me to email Sam.", False),
    ("Can I send it for you.", True), ("मैं भेज दूँ।", True), ("Main bhej doon.", True), ("Let me know if you need anything.", False),
    ("Okay, so which one do you want?", False), ("At what time should I set it?", False),
    ("Want me to send it? Just say yes.", True), ("Should I email Sam too? Just say the word. It takes a second.", True),
    ("Want me to tell you when he replies?", True), ("Should I send Sam what I sent him?", True),
    ("क्या मैं सैम को कुछ नोट्स भेज दूँ?", True), ("और कुछ?", False), ("क्या मैं कुछ और करूँ?", False), ("Anything else?", False), ("Can I help with anything else?", False),
    ("Which one should I send?", False), ("So, what should I do next?", False), ("I can send it soon.", False),
    ("Is it done?", False), ("Aur kuch?", False), ("Sent it. Save it for later if you like.", False)])
def test_what_is_an_offer(said, offer):
    from mint.voice import listening
    assert listening.offered("I sent Alex the notes. " + said) is offer


@pytest.mark.parametrize("came, words, ok", [
    (pending_work.started("x"), "yes", True), (pending_work.started("x"), "the second one", True),
    (pending_work.started("x"), "no", False), ("Okay - I won't bring it forward; nothing was done.", "no", False),
    ("I couldn't bring Notes to the front - nothing was done.", "yes", False),
    ("Just to be sure: may I bring Notes to the front? Say yes or no.", "yes", False)])
def test_an_answer_on_a_card_is_work_only_when_it_went_on(monkeypatch, came, words, ok):
    from mint.app import questions
    from mint.screen import operator
    now = _Now(monkeypatch)
    monkeypatch.setattr(operator, "click_answer", lambda *a: came)
    ask = questions._screen({"run": NS(goal="send it"), "at": 1.0, "why": "ask", "question": "Which?"})
    now.island.AskScene.answer(NS(close=lambda ask: None), ask, words, words.title())
    assert [t.ok for t in now.told] == [ok]


def test_an_answer_to_a_job_is_work_unless_it_is_a_no():
    from mint.app import questions
    hub = NS(reply_to=lambda *a: True)
    ask = questions._job(hub, NS(answer=object(), asking_why="ask", id="task-1", title="t", question="Which?"))
    assert ask["send"]("the second").ok is True and ask["send"]("no", "No").ok is False
    assert not any(ask["send"](no).ok for no in ("skip it", "leave it", "forget it", "not now"))
    assert all(ask["send"](go).ok for go in ("Don't worry, send it", "No problem, go ahead", "No, send it now", "No, the other one"))
    assert not ask["send"]("nope leave that alone").ok


def test_a_finished_turn_leaves_nothing_of_its_yes_behind(mint):
    """The next turn may be a report, which no words of the user open: its offer must not be cut off by the last one's."""
    async def s():
        await mint._on_heard("send Alex the notes")
        mint._decide("act", "rule")
        mint._said, mint._yes_to = "Sent. Should I email Sam too?", 29
        await mint._handle(_msg(server_content=_content(turn_complete=True)))
        assert mint._yes_to == 0
    _run(mint, s)


@pytest.mark.parametrize("more", [" yes", " okay", " yeah send it to Sam"])
@pytest.mark.parametrize("after, caught", [("", False), (" I've emailed Sam.", True)])
def test_a_yes_mid_turn_leaves_what_was_done_before_it_alone(mint, more, after, caught):
    """"Sent it to Alex. Should I email Sam too?" - "yes": the send to Alex stays real, a false one after it is caught."""
    async def s():
        mint._turn_open = False
        await mint._on_heard("send Alex the notes")
        mint._decide("act", "rule")
        autopilot.note("send_message", {}, "Sent to Alex.")
        mint._said = "Sent it to Alex. Should I email Sam too?"
        mint._last_chunk_at -= 1.5
        mint._model_active_at = time.monotonic() - 0.2
        await mint._on_heard(more)
        mint._decide("act", "rule")
        mint._said += after
        mint._unbacked_for = None
        await mint._handle(_msg(server_content=_content(turn_complete=True)))
        assert (mint._unbacked_for is not None) is caught
    _run(mint, s)


@pytest.mark.parametrize("more, reply, caught", [
    (" did it go?", "Yes, I've sent it.", False), (" thanks Mint", "Sent it to Alex.", False),
    (" and what time is it?", "I've sent it to Alex. It's three o'clock.", False),
    (" what's the weather like?", "Sent it. It's sunny.", False),
    (" and did you send it?", "Yes, I sent it to Alex.", False), (" wait, did you send the message?", "Yes, I sent it.", False),
    (" you did send it, right?", "Yes, I sent it.", False), (" and did the message go through?", "Yes, I sent it.", False),
    (" make sure it went", "Yes, I sent it.", False), (" let me know once you send it", "I sent it to Alex.", False),
    (" and tell me the time", "I sent it to Alex. It's three.", False), (" and make it quick", "I sent it to Alex.", False),
    (" thanks, great message", "I sent it to Alex.", False), (" can you send it to Sam too", "I sent it to Sam.", True),
    (" yes please email Sam too", "I've emailed Sam.", True), (" I want you to send it to Sam too", "I sent it to Sam.", True),
    (" just send it to Sam too", "I sent it to Sam.", True), (" thanks, message Sam too", "I messaged Sam.", True),
    (" and did you manage to send it?", "Yes, I sent it.", False), (" no need to send it again", "I sent it to Alex.", False),
    (" good, that's all I wanted to send", "I sent it.", False), (" wait did you just send it?", "Yes, I sent it.", False),
    (" thanks, message looks good", "I sent it to Alex.", False), (" copy that", "I sent it to Alex.", False),
    (" and email Sam the file", "I've emailed Sam.", True), (" send one to Sam too", "Sent it to Sam.", True)])
@pytest.mark.parametrize("next_turn", [False, True])
def test_only_a_new_order_needs_a_call_of_its_own(mint, more, reply, caught, next_turn):
    async def s():
        mint._turn_open = False
        await mint._on_heard("send Alex the notes")
        mint._decide("act", "rule")
        autopilot.note("send_message", {}, "Sent to Alex.")
        mint._last_chunk_at -= 1.5
        mint._model_active_at = time.monotonic() - 0.2
        await mint._on_heard(more)
        mint._decide("act", "rule")
        mint._unbacked_for = None
        if next_turn:
            await mint._handle(_msg(server_content=_content(turn_complete=True)))
        mint._said = reply
        await mint._handle(_msg(server_content=_content(turn_complete=True)))
        assert (mint._unbacked_for is not None) is caught
    _run(mint, s)


@pytest.mark.parametrize("ask, call, said, note", [
    ("open Slack", "open_app", "Done.", ""), ("open Slack", "open_app", "Done, Slack is open.", ""),
    ("switch to Chrome", "switch_to", "Done.", ""), ("open YouTube", "open_url", "Okay, done.", ""),
    ("open Mail", "open_app", "Done, Mail is open.", ""), ("open my email", "open_app", "Done.", ""),
    ("launch Slack", "open_app", "All set.", ""), ("go to YouTube", "open_url", "Done.", ""), ("scroll down", "scroll", "Done.", ""),
    ("show me the desktop folder", "open_folder", "Done.", ""), ("Slack kholo", "open_app", "Done.", ""),
    ("open Mail and send Alex the notes", "open_app", "Done.", "Either do it now"),
    ("open Slack", None, "Done.", "Either do it now"), ("send Alex the notes", "open_app", "Done.", "Either do it now")])
def test_done_after_opening_something(mint, ask, call, said, note):
    live.typed(ask)
    if call:
        autopilot.note(call, {}, "Opened it.")
    got = pending_work.unbacked(said)
    assert note in got and bool(got) is bool(note)


@pytest.mark.parametrize("ask, call, url, said, fine", [
    ("play lofi girl on YouTube", "open_url", "https://www.youtube.com/watch?v=abc", "Done.", True),
    ("create a new Google Doc", "open_url", "https://docs.new", "I've created a new doc.", True),
    ("start a new Google Meet", "open_url", "https://meet.new", "Done.", True),
    ("create a doc", "open_chrome", "docs.new", "Done.", True), ("start Spotify", "open_app", "", "Done.", True),
    ("play lofi girl on YouTube", "open_url", "https://www.youtube.com", "I've started it.", False),
    ("create an event for Monday", "open_url", "https://calendar.google.com", "I've created it.", False),
    ("create a new doc and email it to Sam", "open_url", "docs.new", "Sent.", False),
    ("play a lofi video and text Sam I'm late", "open_url", "https://youtu.be/abc", "Done.", False),
    ("start a 10 minute timer", "open_app", "", "Done.", False), ("put milk on my shopping list", "open_app", "", "Done.", False),
    ("send Alex the notes", "open_url", "https://mail.google.com", "Sent.", False)])
def test_an_address_that_does_the_job_counts(mint, ask, call, url, said, fine):
    live.typed(ask)
    autopilot.note(call, {"url": url}, "Opened it.")
    assert (pending_work.unbacked(said) == "") is fine


@pytest.mark.parametrize("ask, call, args, result, said, fine", [
    ("draft a reply to Alex saying I'll be there", "mail", {"action": "draft_reply"}, "Made a draft reply to Alex in the Mail app - NOT "
     "sent.", "I've drafted a reply to Alex.", True),
    ("sort my mail", "mail", {"action": "triage"}, "Three need an answer.", "I've deleted them.", False),
    ("go to github.com", "browser", {"action": "go", "url": "github.com"}, "Opened a new tab: GitHub", "I've opened GitHub.", True),
    ("add it on github.com", "browser", {"action": "go", "url": "github.com"}, "Opened a new tab: GitHub", "Added it.", False),
    ("add milk to Things", "apps", {"action": "run"}, "Added milk.", "Added it.", True),
    ("find my booking screenshot and open it", "find_screenshot", {"open": True}, "Opened booking.png.", "I've opened it.", True),
    ("tick the subtitles box", "desktop", {"action": "set"}, "Nothing to do; it was already in that state.", "Done, it's on.", True)])
def test_what_a_call_did_is_not_judged_by_the_text_it_brings(mint, ask, call, args, result, said, fine):
    live.typed(ask)
    autopilot.note(call, args, result)
    assert (pending_work.unbacked(said) == "") is fine


@pytest.mark.parametrize("ask, tool, said, fine", [
    ("create a Linear issue for the login bug", "create_issue", "Created the issue.", True),
    ("move that issue to done", "update_issue", "Done, I've updated it.", True),
    ("create a Linear issue for the login bug", "list_issues", "Created the issue.", False),
    ("create a Linear issue for the login bug", "no_such_tool", "Created the issue.", False)])
def test_a_change_in_a_connected_app_counts_and_a_read_does_not(mint, monkeypatch, ask, tool, said, fine):
    from mint.tools import hub
    known = {f"linear.{n}": {"read": r} for n, r in (("create_issue", False), ("update_issue", False), ("list_issues", True))}
    monkeypatch.setattr(hub, "find_tool", known.get)
    live.typed(ask)
    autopilot.note("app_data", {"tool": f"linear.{tool}", "args": {}}, "Linear: ok")
    assert (pending_work.unbacked(said) == "") is fine


FINISHED = "Chrome is done (42s: its window stopped changing). The end of its window now reads:\n...ok"


@pytest.mark.parametrize("ask, result, said, fine", [
    ("tell me when the download is done", FINISHED, "It's done.", True),
    ("wait for Claude to finish and tell me", FINISHED, "Done.", True),
    ("tell me when the download is done", "Chrome was still busy after 600s; stopped waiting.", "It's done.", False),
    ("tell me when the download is done", FINISHED, "It's done and I've sent it to Sam.", False),
    ("wait for the download and then email it to Sam", FINISHED, "Done.", False),
    ("wait for the download and tell Sam", FINISHED, "Done.", False),
    ("Okay, let me know when the build finishes, please.", FINISHED, "It's done.", True),
    ("wait until the render ends, then tell me", FINISHED, "Done.", True),
    ("wait for Claude to finish, then tell me what it says", FINISHED, "Done.", True),
    ("wait until Codex is done and give me a summary", FINISHED, "It's done.", True),
    ("watch the download and tell me when it's done", FINISHED, "It's done.", True),
    ("tell me when the download and the unzip are done", FINISHED, "It's done.", True),
    ("let me know if the build passes", FINISHED, "It's done.", True)])
def test_a_wait_that_ended_backs_done_and_nothing_more(mint, ask, result, said, fine):
    live.typed(ask)
    autopilot.note("wait_until_done", {"app": "Chrome"}, result)
    assert (pending_work.unbacked(said) == "") is fine


def test_a_wait_does_not_answer_a_yes(mint):
    live.heard("is the build ready", new_turn=True)
    live.heard(" yes")
    live.new_utterance(" yes", "Should I deploy it?")
    autopilot.note("wait_until_done", {"app": "Chrome"}, FINISHED)
    assert pending_work.unbacked("Done.", live.newest(), live.said_yes())


@pytest.mark.parametrize("ask, call, args, said, fine", [
    ("start Notes", "open_app", {}, "Done.", True), ("start the Calendar app", "open_app", {}, "Done.", True),
    ("put my calendar on screen", "open_app", {}, "Done.", True), ("start a note", "open_app", {}, "Done.", False),
    ("Can you put the calendar app up on my screen please", "open_app", {}, "Done.", True),
    ("start a timer in the Clock app", "open_app", {}, "Done.", False),
    ("start a recording in the Voice Memos app", "open_app", {}, "Done.", False),
    ("put eggs on my shopping list in the Reminders app", "open_app", {}, "Done.", False),
    ("start a new note on my screen", "open_app", {}, "Done.", False),
    ("add a meeting with Sam to my calendar", "task", {"action": "add_steps"}, "I've added it.", False),
    ("Mint, start Notes for me", "open_app", {}, "Done.", True), ("put Notes in front", "open_app", {}, "Done.", True),
    ("add a step to check the totals", "task", {"action": "add_steps"}, "Added.", True),
    ("also add checking the totals", "task", {"action": "add_steps"}, "Added.", True),
    ("add 'email Sam' to the list", "task", {"action": "add_steps"}, "Added.", True),
    ("add milk to my shopping list", "task", {"action": "add_steps"}, "Added.", False),
    ("add a step to check the totals", "task", {"action": "list"}, "Added.", False),
    ("create a doc", "open_url", {"url": "https://docs.google.com/document/create"}, "Created it.", True)])
def test_shown_apps_added_steps_and_a_new_document(mint, ask, call, args, said, fine):
    live.typed(ask)
    autopilot.note(call, args, "OK.")
    assert (pending_work.unbacked(said) == "") is fine


@pytest.mark.parametrize("offer, call, said, fine", [
    ("It isn't running. Should I open it?", "open_app", "Done.", True), ("Shall I scroll down?", "scroll", "Done.", True),
    ("Should I email Sam too?", "open_app", "Done.", False), ("Should I email Sam too?", None, "Done.", False)])
def test_done_after_a_yes(mint, offer, call, said, fine):
    live.heard("is Slack running", new_turn=True)
    live.heard(" yes")
    live.new_utterance(" yes", offer)
    if call:
        autopilot.note(call, {}, "Opened it.")
    assert (pending_work.unbacked(said, live.newest(), live.said_yes()) == "") is fine


def test_an_app_opened_before_does_not_back_quitting_it(mint):
    live.typed("open Slack")
    autopilot.note("open_app", {}, "Opened Slack.")
    live.typed("quit Slack")
    assert pending_work.unbacked("I closed Slack.") and pending_work.unbacked("Done.")


def test_after_a_send_mint_is_never_told_to_do_it_now(mint):
    """Whatever the words were taken for: a send that went through is not to be repeated on a guess."""
    live.typed("send Alex the notes")
    autopilot.note("send_message", {}, "Sent to Alex.")
    live.typed("email Sam the file")
    note = pending_work.unbacked("I've sent it.")
    assert "do NOT do it again" in note and "do it now" not in note
    live.typed("and open Slack")
    autopilot.note("open_app", {}, "Opened Slack.")
    assert pending_work.unbacked("I sent it to Alex and opened Slack.") == ""


def test_an_okay_after_the_yes_is_no_second_request(mint):
    """Mint asked in its last turn, the user said yes and the send went through: "okay" must not undo it."""
    async def s():
        mint._last_said = "Should I email Sam too?"
        mint._turn_open = False
        await mint._on_heard("yes email Sam")
        mint._decide("act", "rule")
        autopilot.note("send_message", {}, "Sent to Sam.")
        mint._last_chunk_at -= 1.5
        mint._model_active_at = time.monotonic() - 0.2
        await mint._on_heard(" okay")
        mint._decide("act", "rule")
        assert pending_work.unbacked("I've emailed Sam.") == ""
    _run(mint, s)


def test_a_click_that_started_something_counts(monkeypatch):
    from mint.screen import operator
    now = _Now(monkeypatch)
    for said, ok in ((pending_work.started("the screen operator"), True), ("NOT STARTED: a job is running.", False)):
        now.told.clear()
        monkeypatch.setattr(operator, "retry", lambda run, said=said: said)
        monkeypatch.setattr(operator, "start", lambda goal, said=said: said)
        now.island.FailedScene.again(object.__new__(now.island.FailedScene), NS(goal="send it"))
        assert [t.ok for t in now.told] == [ok]


# --- 17 and 18. the reply kept under the keys -----------------------------------------------------------------------

QUESTION = "Should I email Sam too?"


async def _tapped(m, monkeypatch, then=None, end=True):
    from mint.voice import dictation
    m.asleep, m._asked_at, m._turn_open, m.hands_free = False, time.monotonic(), True, True
    monkeypatch.setattr(dictation, "talk", _Talk(bytes(3200)))
    await m.hold_to_talk(True)
    words = _content(output_transcription=NS(text=QUESTION))
    await m._handle(_msg(data=bytes([1, 0]) * 2400, server_content=words))
    if end:
        await m._handle(_msg(server_content=_content(turn_complete=True)))
    if then:
        await then()
    await m.hold_to_talk(False)


@pytest.mark.parametrize("how", ["stop", "sleep"])
def test_a_kept_reply_does_not_play_after_stop_or_sleep(mint, monkeypatch, how):
    async def s():
        async def then():
            if how == "stop":
                await mint.stop_everything("menu")
            else:
                mint.go_to_sleep("x")
        await _tapped(mint, monkeypatch, then)
        assert not _queued(mint)
    _run(mint, s)


def test_a_replayed_reply_is_remembered(mint, monkeypatch):
    from mint.knowledge.conversation import memory
    added = []
    monkeypatch.setattr(memory, "add", lambda who, text, *a, **k: added.append((who, text)))

    async def s():
        await _tapped(mint, monkeypatch)
        assert mint._last_said == QUESTION
        assert added.count(("mint", QUESTION)) == 1
        assert not mint._only_filler("yes")
    _run(mint, s)


def test_a_replayed_reply_still_under_way_is_recorded_once(mint, monkeypatch):
    from mint.knowledge.conversation import memory
    added = []
    monkeypatch.setattr(memory, "add", lambda who, text, *a, **k: added.append((who, text)))

    async def s():
        await _tapped(mint, monkeypatch, end=False)
        assert mint._said == QUESTION and not added
        await mint._handle(_msg(server_content=_content(turn_complete=True)))
        assert added.count(("mint", QUESTION)) == 1
    _run(mint, s)


# --- live, 22 Dec: "cancel that timer" ------------------------------------------------------------------------------

def test_cancel_heard_word_by_word_stops_at_once_and_stays_stopped(mint):
    """It may be meant for what is running; and a "stop" right after must never be lost."""
    async def s():
        for word in ("cancel", " my", " 3pm", " meeting.", " No,", " stop!"):
            await mint._on_heard(word)
            assert mint._halted
    _run(mint, s)


def test_cancel_my_meeting_heard_whole_is_a_request(mint):
    async def s():
        await mint._on_heard("Cancel my 3 p.m. meeting")
        assert not mint._halted
        await mint._on_heard(" no, stop")
        assert mint._halted
    _run(mint, s)


def test_a_timer_is_picked_by_its_exact_name_or_its_length_and_not_once_it_rings(mint, monkeypatch):
    from mint.app import updater
    monkeypatch.setattr(session.skills, "notify", lambda *a: None)
    said, busy = asyncio.Event(), []

    async def s():
        async def told(text):
            await asyncio.sleep(0.05)
            mint.asleep = True
            busy.append((len(mint._timers), updater.session_busy(mint), mint._can_unload()))
            said.set()
        monkeypatch.setattr(mint, "inject_text", told)
        for minutes, label in ((5, "tea"), (6, "green tea"), (10, "")):
            await mint._run_one("set_timer", {"minutes": minutes, "label": label})
        cancel = lambda label: mint._run_one("set_timer", {"cancel": True, "label": label})     # noqa: E731
        assert (await cancel("tea"))[0] == "Timer cancelled: tea."
        assert (await cancel("the 10 minute timer"))[0] == "Timer cancelled: timer."
        assert (await cancel("green"))[0] == "Timer cancelled: green tea."
        mint._start_timer(0.0, "eggs")                        # (one second at least)
        await asyncio.sleep(1.02)
        assert (await cancel("eggs"))[0].startswith("NOT DONE")
        await asyncio.wait_for(said.wait(), 1)
        assert busy == [(0, "a timer is running", False)]      # (no restart while it is being said)
    _run(mint, s)


def test_two_timers_that_fit_are_asked_about_and_lengths_are_understood(mint):
    async def s():
        async def cancel(label):
            return (await mint._run_one("set_timer", {"cancel": True, "label": label}))[0]
        for minutes, label in ((5, "tea"), (5, "laundry"), (1, ""), (60, ""), (90, "roast"), (3, "\u091a\u093e\u092f")):
            await mint._run_one("set_timer", {"minutes": minutes, "label": label})
        assert (await cancel("5 minute timer")).startswith("NOT DONE: more than one") and len(mint._timers) == 6
        assert "tea (5 minutes, " in mint._timers_left()
        assert (await cancel("\u091a\u0942\u092f")).startswith("NOT DONE: no timer")           # (another word, not this one)
        assert (await cancel("\u091a\u093e\u092f")).startswith("Timer cancelled")
        assert await cancel("5 min laundry") == "Timer cancelled: laundry."
        assert await cancel("the 1 minute timer") == "Timer cancelled: timer."
        assert await cancel("one hour") == "Timer cancelled: timer."
        assert await cancel("1 hour 30 min") == "Timer cancelled: roast."
        assert await cancel("the 5 minute one") == "Timer cancelled: tea."
    _run(mint, s)


def test_a_wrapped_timer_call_is_unwrapped():
    from mint.tools import diet
    assert diet.unwrap("use_tool", {"name": "set_timer", "args": {"args": {"minutes": 5}}})[1] == {"minutes": 5}
    assert diet.unwrap("use_tool", {"name": "set_timer", "args": {"cancel": True}})[1] == {"cancel": True}


def test_an_answer_talked_over_by_a_typed_request_is_not_judged_by_it(mint, monkeypatch):
    checked = []
    monkeypatch.setattr(mint, "_check_unbacked", checked.append)
    monkeypatch.setattr(mint, "_check_empty_done", lambda said: None)

    async def s():
        mint._turn_open, mint._said = True, "Your tea timer is set."
        await mint.inject_text("Set a 10 minute timer")
        await mint._handle(_msg(server_content=_content(turn_complete=True)))
        assert checked == []                                  # that answer was about the tea
        mint._turn_open, mint._said = True, "Set!"
        await mint._handle(_msg(server_content=_content(turn_complete=True)))
        assert checked == ["Set!"]                            # this one is the new request's
        mint._talked_over = True                              # (that turn never ended: the connection dropped)
        await mint._on_heard("what time is it")
        assert not mint._talked_over
    _run(mint, s)


def test_timers_are_cancelled_by_name_and_listed(mint, monkeypatch):
    from mint.app import session
    monkeypatch.setattr(session.skills, "get_status", lambda: "It is noon.")
    async def s():
        assert (await mint._run_one("set_timer", {"cancel": True}))[0].startswith("NOT DONE: no timer")
        assert (await mint._run_one("set_timer", {}))[0].startswith("FAILED")
        await mint._run_one("set_timer", {"minutes": 10, "label": "tea"})
        await mint._run_one("set_timer", {"minutes": 2, "label": "eggs"})
        sent = []

        async def send(text=None, **kw):
            sent.append(text)
        monkeypatch.setattr(mint, "session", NS(send_realtime_input=send))
        await mint.inject_text("Cancel that timer")
        assert "eggs (2 minutes, 2 minutes left)" in sent[-1] and "cancel=true" in sent[-1]
        both = (await mint._run_one("get_status", {}))[0]
        assert "Timers running: eggs (2 minutes, 2 minutes left), tea (10 minutes, 10 minutes left)" in both
        assert (await mint._run_one("set_timer", {"cancel": True}))[0].startswith("NOT DONE: several")
        assert (await mint._run_one("set_timer", {"cancel": True, "label": "pasta"}))[0].startswith("NOT DONE: no timer by")
        running = list(mint._timers)
        assert (await mint._run_one("set_timer", {"cancel": True, "label": "the tea timer"}))[0] == "Timer cancelled: tea."
        assert (await mint._run_one("set_timer", {"cancel": True, "label": "timer"}))[0] == "Timer cancelled: eggs."
        await asyncio.sleep(0)
        assert not mint._timers and all(t.cancelled() for t in running)
        await mint._run_one("set_timer", {"minutes": 1})
        await mint._run_one("set_timer", {"minutes": 2})
        assert (await mint._run_one("set_timer", {"cancel": True, "label": "all"}))[0].startswith("Timer cancelled")
        assert not mint._timers
    _run(mint, s)


# --- a yes is to Mint's last question, not to one a "stop" ended ----------------------------------------------------

@pytest.mark.parametrize("how,pressed", [(None, True), ("typed", False), ("voice", False), ("cut", False),
                                         ("no typed", False), ("no said", False)])
def test_a_yes_after_stop_buys_nothing(mint, how, pressed):
    from mint.tools import harness

    async def s():
        if how != "cut":
            mint._remember_reply("It is $24. Shall I place the order?")
        if how == "typed":
            await mint.inject_text("stop")
        elif how == "voice":
            await mint._on_heard("stop")
            mint._turn_open = False
        elif how in ("no typed", "no said"):                 # a no over the question, which is recorded after it
            live.said("")
            mint._turn_open, mint._voice_turn, mint._said = True, False, "It is $24. Shall I place the order?"
            await (mint.inject_text if how == "no typed" else mint._on_heard)("no")
            mint._remember_reply(mint._said)
            mint._turn_open = False
        elif how == "cut":                                   # stopped before its turn was over: recorded after the stop
            mint._turn_open, mint._said = True, "It is $24. Shall I place the order?"
            await mint.stop_everything("menu")
            mint._remember_reply(mint._said)
        await mint.inject_text("yes")
        assert (harness._risky("Place your order") == "") is pressed
    _run(mint, s)


# --- the chat: which words belong to which reply (28 Dec) -----------------------------------------------------------

def test_words_held_for_the_check_belong_to_the_reply_they_came_with(mint, monkeypatch):
    """The turn ends while "was that for me?" is still open. Its words come out after that, and only then is the reply
    complete: told before, the next reply went into the same bubble."""
    async def verdict(_timeout):
        mint.ui.assistant_said("It is noon.")
    monkeypatch.setattr(mint, "_verdict_pending", lambda: True)
    monkeypatch.setattr(mint, "_await_verdict", verdict)

    async def s():
        mint._heard, mint._seg = "what time is it", 0
        await mint._handle(_msg(server_content=_content(turn_complete=True)))
        order = [c[0] for c in mint.ui.method_calls if c[0] in ("assistant_said", "reply_done")]
        assert order == ["assistant_said", "reply_done"]
    _run(mint, s)
