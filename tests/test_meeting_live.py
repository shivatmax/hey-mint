# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
# ruff: noqa: RUF059
"""Live in-call suggestions: WAV tail reader, action-language prefilter, model answers, rate limits, approval."""
import json
import struct
import sys
import threading
import time
import types

import pytest

try:
    from mint.tools import meeting_live as ml
except ImportError:
    from mint import meeting_live as ml
try:
    from mint.core import prefs
except ImportError:
    from mint import prefs

_PACKAGED = {"meeting_review": "mint.tools.meeting_review", "meeting_items": "mint.tools.meeting_items",
             "local_speech": "mint.voice.local_speech", "voicelock": "mint.voice.voicelock",
             "powerstate": "mint.core.powerstate", "prefs": "mint.core.prefs", "meetings": "mint.tools.meetings"}


def _real(flat: str, packaged: str | None = None):
    """An existing Mint module by its packaged name (the public repo) or its flat name (the source tree)."""
    import importlib
    try:
        return importlib.import_module(packaged or _PACKAGED[flat])
    except (ImportError, KeyError):
        return importlib.import_module(f"mint.{flat}")


def _swap(monkeypatch, flat: str, fake) -> None:
    """Put `fake` (None: make it unimportable) where the code under test imports `flat` from, in either layout."""
    import importlib
    for full in (f"mint.{flat}", _PACKAGED.get(flat)):
        if not full:
            continue
        monkeypatch.setitem(sys.modules, full, fake)
        parent, _, leaf = full.rpartition(".")
        try:
            pkg = importlib.import_module(parent)
        except ImportError:
            continue
        if fake is None:
            monkeypatch.delattr(pkg, leaf, raising=False)
        else:
            monkeypatch.setattr(pkg, leaf, fake, raising=False)



def header(size_field=0, riff_field=0):
    return (b"RIFF" + struct.pack("<I", riff_field) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16)
            + b"data" + struct.pack("<I", size_field))


def loud(n):
    return struct.pack("<h", 3000) * n


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    values = {}
    monkeypatch.setattr(prefs, "get", lambda k: values.get(k))
    monkeypatch.setattr(ml, "_low_power", lambda: False)
    ml.stop()
    ml._last.update(folder=None, item=None, at=0.0, text="")
    ml._gemini_calls.clear()
    monkeypatch.setattr(ml, "suggest_hook", lambda text, item: shown.append((text, item)))
    shown.clear()
    monkeypatch.setattr(ml, "items_texts", lambda folder: [])
    yield values
    ml.stop()


shown = []


# --- tail reader -------------------------------------------------------------------------------------------------

def test_tail_ignores_bogus_header_sizes_and_advances(tmp_path):
    p = tmp_path / "you.wav"
    p.write_bytes(header(0, 0) + loud(100))
    t = ml.Tail(p)
    assert t.read_new() == loud(100)
    assert t.read_new() == b""
    with open(p, "ab") as f:
        f.write(loud(50))
    assert t.read_new() == loud(50)
    assert t.offset == 300


def test_tail_keeps_half_frames_for_next_read(tmp_path):
    p = tmp_path / "you.wav"
    p.write_bytes(header() + loud(10) + b"\x01")
    t = ml.Tail(p)
    assert len(t.read_new()) == 20
    with open(p, "ab") as f:
        f.write(b"\x02")
    assert t.read_new() == b"\x01\x02"


def test_tail_missing_then_created_and_never_raises(tmp_path):
    t = ml.Tail(tmp_path / "others.wav")
    assert t.read_new() == b""
    (tmp_path / "others.wav").write_bytes(header()[:20])      # header still being written
    assert t.read_new() == b""
    (tmp_path / "others.wav").write_bytes(header() + loud(5))
    assert t.read_new() == loud(5)


def test_tail_swapped_or_shorter_file_starts_over_and_m4a_is_ignored(tmp_path):
    p = tmp_path / "you.wav"
    p.write_bytes(header() + loud(100))
    t = ml.Tail(p)
    t.read_new()
    new = tmp_path / "x.wav"
    new.write_bytes(header() + loud(10))
    new.replace(p)                                            # a different file in its place
    assert t.read_new() == loud(10)
    p.write_bytes(b"ftypM4A " + b"\0" * 400)                  # replaced by an m4a: not RIFF
    assert t.read_new() == b""


def test_tail_takes_only_newest_limit_and_skips_the_rest(tmp_path):
    p = tmp_path / "you.wav"
    p.write_bytes(header() + b"\x00\x00" * 16000 * 4 + loud(16000))
    t = ml.Tail(p)
    got = t.read_new(limit_seconds=1)
    assert got == loud(16000)
    assert t.read_new() == b""


def test_tail_skip_to_end(tmp_path):
    p = tmp_path / "you.wav"
    p.write_bytes(header() + loud(100))
    t = ml.Tail(p)
    t.skip_to_end()
    assert t.read_new() == b""
    with open(p, "ab") as f:
        f.write(loud(3))
    assert t.read_new() == loud(3)


def test_level_and_wav_bytes():
    assert ml.level(b"\x00\x00" * 1000) == 0
    assert ml.level(loud(1000)) == 3000
    w = ml.wav_bytes(loud(10))
    assert w[:4] == b"RIFF" and w[44:] == loud(10)


# --- prefilter ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "Let's create a ticket for the login bug",
    "Can you file an issue for that?",
    "someone open a Jira ticket for the export problem",
    "Add that to Linear please",
    "add it to Notion after this",
    "Remind me to call Sam tomorrow",
    "remind us on Monday about the demo",
    "I'll send you the deck after this",
    "Send them the notes when we're done",
    "I'll send an email to Alex",
    "Let's schedule a follow-up for next week",
    "Can you book a meeting with the design team?",
    "I'll get that to you by Friday",
    "Can you review the draft by Monday?",
    "We'll ship the fix before the end of the week",
    "I need to follow up with Rahul on pricing",
])
def test_prefilter_positive(text):
    assert ml.needs_action(text), text


@pytest.mark.parametrize("text", [
    "The weather is lovely today",
    "He reminded me of my brother",
    "I sent the deck yesterday",
    "We had a ticket to the game last year",
    "That was a great follow up question",
    "I opened the window",
    "Yeah, that makes sense, thanks",
    "ok",
    "",
    "I'll be there",
    "The issue is that nobody knows",
])
def test_prefilter_negative(text):
    assert not ml.needs_action(text), text


# --- model answers -----------------------------------------------------------------------------------------------

GOOD = {"text": "Fix login bug", "owner": "You", "due": "2026-12-11", "target": "linear", "detail": "Web",
        "quote": "create a ticket", "confidence": 0.9}


def test_parse_suggestion_variants():
    assert ml.parse_suggestion(GOOD)["target"] == "linear"
    assert ml.parse_suggestion(json.dumps(GOOD))["text"] == "Fix login bug"
    assert ml.parse_suggestion("```json\n" + json.dumps(GOOD) + "\n```")["due"] == "2026-12-11"
    assert ml.parse_suggestion([GOOD])["text"] == "Fix login bug"
    for bad in ("not json", None, 5, [], {}, {"text": "", "confidence": 0.9}, {"text": "x"},
                {"text": "x", "confidence": "high"}, {**GOOD, "confidence": 0.59}, {**GOOD, "confidence": 7}):
        assert ml.parse_suggestion(bad) is None, bad
    odd = ml.parse_suggestion({**GOOD, "target": "carrier pigeon", "due": "Friday", "owner": ""})
    assert odd["target"] == "none" and odd["due"] is None and odd["owner"] is None


def test_similar():
    assert ml.similar("Create a ticket for the login bug", "create ticket for login bug")
    assert ml.similar("Send Sam the deck", "send the deck to Sam")
    assert not ml.similar("Send Sam the deck", "Book a follow-up meeting")


# --- the session -------------------------------------------------------------------------------------------------

class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


def make(tmp_path, monkeypatch, answers, words=("Them", "let's create a ticket for the login bug")):
    clock = Clock()
    monkeypatch.setattr(ml, "_clock", clock)
    calls = []

    def fake_ask(prompt):
        calls.append(prompt)
        return answers.pop(0) if answers else None

    monkeypatch.setattr(ml, "ask", fake_ask)
    spoken = {"You": "", "Them": ""}
    spoken[words[0]] = words[1]
    monkeypatch.setattr(ml, "transcribe_pcm", lambda pcm, who: spoken[who])
    for name in ("you", "others"):
        (tmp_path / f"{name}.wav").write_bytes(header() + loud(1000))
    s = ml.Session(tmp_path, clock=clock)
    ml._sessions[str(tmp_path)] = s                  # a call is being recorded here
    return s, clock, calls


def grow(tmp_path):
    for name in ("you", "others"):
        with open(tmp_path / f"{name}.wav", "ab") as f:
            f.write(loud(1000))


def test_suggestion_stored_and_hooked(tmp_path, monkeypatch):
    s, clock, calls = make(tmp_path, monkeypatch, [GOOD])
    item = s.tick()
    assert item["source"] == "live" and item["status"] == "suggested"
    stored = json.loads((tmp_path / "items.json").read_text())["items"]
    assert stored[0]["text"] == "Fix login bug" and stored[0]["source"] == "live"
    assert "confidence" not in stored[0]
    assert shown[0][0].startswith("Create a Linear ticket: Fix login bug") and "OK, do it" in shown[0][0]
    assert "Them: let's create a ticket" in calls[0]
    assert ml.last_suggestion()["item"]["id"] == item["id"]


def test_no_model_call_without_action_language(tmp_path, monkeypatch):
    s, clock, calls = make(tmp_path, monkeypatch, [GOOD], words=("Them", "the weather is nice and sunny today"))
    assert s.tick() is None and calls == []
    assert [w[2] for w in s.window] == ["the weather is nice and sunny today"]


def test_bad_json_low_confidence_and_none_answers(tmp_path, monkeypatch):
    s, clock, calls = make(tmp_path, monkeypatch, ["garbage", {**GOOD, "confidence": 0.3}, {"text": ""}, None])
    for _ in range(4):
        grow(tmp_path)
        clock.t += 45
        assert s.tick() is None
    assert len(calls) == 4 and not (tmp_path / "items.json").exists() and not shown


def test_model_exception_is_swallowed(tmp_path, monkeypatch):
    s, clock, calls = make(tmp_path, monkeypatch, [])
    monkeypatch.setattr(ml, "ask", lambda p: (_ for _ in ()).throw(RuntimeError("boom")))
    assert s.tick() is None


def test_duplicates_and_two_minute_gap_and_cap(tmp_path, monkeypatch):
    other = {**GOOD, "text": "Send Sam the deck", "target": "email"}
    s, clock, calls = make(tmp_path, monkeypatch, [GOOD, GOOD, other, other])
    assert s.tick()
    grow(tmp_path)
    clock.t += 60
    assert s.tick() is None and len(calls) == 1          # under 2 min: not even asked
    grow(tmp_path)
    clock.t += 70
    assert s.tick() is None and len(calls) == 2          # asked, duplicate of the first
    grow(tmp_path)
    clock.t += 130
    assert s.tick()["text"] == "Send Sam the deck"
    s.count = ml.MAX_PER_MEETING
    grow(tmp_path)
    clock.t += 500
    assert s.tick() is None and len(calls) == 3          # cap: no model call
    assert len(shown) == 2


def test_dedupe_against_items_already_in_the_meeting(tmp_path, monkeypatch):
    s, clock, calls = make(tmp_path, monkeypatch, [GOOD])
    monkeypatch.setattr(ml, "items_texts", lambda folder: ["Fix the login bug"])
    assert s.tick() is None and not shown


def test_window_is_three_minutes_and_echo_dropped(tmp_path, monkeypatch):
    s, clock, calls = make(tmp_path, monkeypatch, [])
    s.window.append((clock.t - 400, "Them", "old"))
    s.window.append((clock.t - 100, "Them", "newer"))
    monkeypatch.setattr(ml, "transcribe_pcm", lambda pcm, who: "yes please send the notes to everyone")
    s.tick()
    assert [w[2] for w in s.window if w[1] == "You"] == []          # the mic only heard the speakers
    assert [w[2] for w in s.window] == ["newer", "yes please send the notes to everyone"]


def test_pause_and_low_power_skip_audio_without_catching_up(tmp_path, monkeypatch):
    s, clock, calls = make(tmp_path, monkeypatch, [GOOD])
    s.paused = True
    assert s.tick() is None
    s.paused = False
    assert s.tick() is None and calls == []             # the paused audio is gone, nothing new yet
    monkeypatch.setattr(ml, "_low_power", lambda: True)
    grow(tmp_path)
    assert s.tick() is None
    monkeypatch.setattr(ml, "_low_power", lambda: False)
    assert s.tick() is None and calls == []


def test_gemini_budget_per_minute(monkeypatch, _env):
    _env["meeting_live_budget"] = 2
    monkeypatch.setattr(ml, "_clock", lambda: 5.0)
    assert ml._gemini_allowed(0) and ml._gemini_allowed(1)
    assert not ml._gemini_allowed(2)
    assert ml._gemini_allowed(70)


def test_transcribe_pcm_silence_is_free_and_budget_blocks(monkeypatch, _env):
    _env["meeting_transcriber"] = "gemini"
    assert ml.transcribe_pcm(b"\x00\x00" * 4000, "You") == ""
    monkeypatch.setattr(ml, "_gemini_allowed", lambda now: False)
    assert ml.transcribe_pcm(loud(40000), "You") == ""


def test_transcribe_pcm_local_path(monkeypatch, _env):
    _env["meeting_transcriber"] = "local"
    fake = types.ModuleType("mint.local_speech")
    fake.ready = lambda: True
    fake.speaks = lambda lang: True
    fake.transcribe = lambda pcm, language=None, **kw: {"text": " hello   there "}
    _swap(monkeypatch, "local_speech", fake)
    import mint
    _swap(monkeypatch, "local_speech", fake)
    assert ml.transcribe_pcm(loud(40000), "You") == "hello there"


# --- items fallback + approval -----------------------------------------------------------------------------------

def test_items_fallback_when_meeting_items_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(ml, "_items_module", lambda: None)
    a = ml.items_add(tmp_path, {"text": "one", "status": "suggested"})
    b = ml.items_add(tmp_path, {"text": "two", "status": "suggested"})
    assert (a["id"], b["id"]) == ("i1", "i2")
    ml.items_update(tmp_path, "i2", status="approved")
    data = json.loads((tmp_path / "items.json").read_text())
    assert [i["status"] for i in data["items"]] == ["suggested", "approved"]


def suggest_one(tmp_path, monkeypatch):
    monkeypatch.setattr(ml, "_items_module", lambda: None)
    s, clock, calls = make(tmp_path, monkeypatch, [GOOD])
    return s.tick(), clock


def test_approve_last_marks_approved(tmp_path, monkeypatch):
    item, clock = suggest_one(tmp_path, monkeypatch)
    out = ml.approve_last()
    assert out.startswith("DONE") and "when the call ends" in out
    assert json.loads((tmp_path / "items.json").read_text())["items"][0]["status"] == "approved"
    assert ml.approve_last().startswith("NOT DONE")           # already approved


def test_approve_last_run_now_with_fake_review(tmp_path, monkeypatch):
    item, clock = suggest_one(tmp_path, monkeypatch)
    ran = []
    fake = types.ModuleType("mint.meeting_review")
    fake.run = lambda folder, ids: ran.append((folder, ids)) or ["LIN-231 created"]
    _swap(monkeypatch, "meeting_review", fake)
    import mint
    _swap(monkeypatch, "meeting_review", fake)
    out = ml.approve_last(run_now=True)
    assert out == "DONE: LIN-231 created" and ran == [(tmp_path, [item["id"]])]


def test_approve_last_run_now_without_or_failing_review(tmp_path, monkeypatch):
    item, clock = suggest_one(tmp_path, monkeypatch)
    _swap(monkeypatch, "meeting_review", None)
    out = ml.approve_last(run_now=True)
    assert out.startswith("DONE") and "not available" in out


def test_approve_last_run_now_reports_a_failed_action_as_failed(tmp_path, monkeypatch):
    item, clock = suggest_one(tmp_path, monkeypatch)
    fake = types.ModuleType("mint.meeting_review")
    fake.run = lambda folder, ids: ["FAILED 1. Fix login bug: Linear is not connected"]
    _swap(monkeypatch, "meeting_review", fake)
    import mint
    _swap(monkeypatch, "meeting_review", fake)
    out = ml.approve_last(run_now=True)
    assert out.startswith("FAILED") and "Linear is not connected" in out and "DONE" not in out


def test_approve_last_failing_review_is_reported(tmp_path, monkeypatch):
    item, clock = suggest_one(tmp_path, monkeypatch)
    fake = types.ModuleType("mint.meeting_review")

    def boom(folder, ids):
        raise RuntimeError("linear down")
    fake.run = boom
    _swap(monkeypatch, "meeting_review", fake)
    import mint
    _swap(monkeypatch, "meeting_review", fake)
    assert ml.approve_last(run_now=True).startswith("FAILED")


def test_approve_expired_nothing_and_dismiss(tmp_path, monkeypatch):
    assert ml.approve_last().startswith("NOT DONE")
    assert ml.dismiss_last().startswith("NOT DONE")
    item, clock = suggest_one(tmp_path, monkeypatch)
    clock.t += ml.APPROVAL_TTL + 1
    assert "more than 10 minutes" in ml.approve_last()
    clock.t = 1000.0
    assert ml.dismiss_last().startswith("DONE")
    assert json.loads((tmp_path / "items.json").read_text())["items"][0]["status"] == "skipped"
    assert ml.approve_last().startswith("NOT DONE")


def test_tool_actions(tmp_path, monkeypatch):
    assert ml.tool({"action": "status"}).startswith("Live suggestions are not running")
    assert ml.tool({"action": "pause"}).startswith("NOT DONE")
    assert ml.tool({"action": "approve_last"}).startswith("NOT DONE")
    assert "meeting_live" in ml.HANDLERS and "approve_last" in ml.PROMPT


# --- threads and prefs -------------------------------------------------------------------------------------------

def test_pref_off_or_low_power_starts_no_thread(tmp_path, monkeypatch, _env):
    before = threading.active_count()
    _env["meeting_live"] = False
    assert ml.start(tmp_path) is False and ml.active() == []
    _env["meeting_live"] = True
    assert threading.active_count() == before


def test_start_stop_joins_quickly_and_is_idempotent(tmp_path, monkeypatch):
    assert ml.start(tmp_path) is True
    assert ml.start(tmp_path) is False
    assert ml.active() == [str(tmp_path)]
    assert ml.pause() == 1 and ml.resume() == 1 and "listening" in ml.status()
    begin = time.perf_counter()
    ml.stop(tmp_path)
    assert time.perf_counter() - begin < 0.5
    assert ml.active() == []
    ml.stop(tmp_path)


def test_run_loop_survives_errors_and_backs_off(tmp_path, monkeypatch):
    s = ml.Session(tmp_path)
    waits = []
    n = {"i": 0}

    def fake_wait(delay):
        waits.append(delay)
        n["i"] += 1
        return n["i"] > 3

    s.stop_event = types.SimpleNamespace(wait=fake_wait, set=lambda: None)
    monkeypatch.setattr(s, "tick", lambda: (_ for _ in ()).throw(RuntimeError("x")))
    s.run()
    assert waits[0] == 45 and waits[1] > waits[0] and waits[2] > waits[1]


# --- review round: approve on a stale copy, hold marker, low power start, stop race, quiet speech ----------------

def _real_items(monkeypatch):
    try:
        from mint.tools import meeting_items as mi
    except ImportError:
        from mint import meeting_items as mi
    monkeypatch.setattr(ml, "_items_module", lambda: mi)
    return mi


@pytest.mark.parametrize("real", [False, True])
def test_approve_last_never_revives_a_done_or_skipped_item(tmp_path, monkeypatch, real):
    if real:
        mi = _real_items(monkeypatch)
        s, clock, calls = make(tmp_path, monkeypatch, [GOOD])
        item = s.tick()
    else:
        item, clock = suggest_one(tmp_path, monkeypatch)
        mi = None
    ml.items_update(tmp_path, item["id"], status="done")        # the review ran it meanwhile
    out = ml.approve_last()
    assert out.startswith("NOT DONE") and "already done" in out
    assert json.loads((tmp_path / "items.json").read_text())["items"][0]["status"] == "done"
    ml.items_update(tmp_path, item["id"], status="skipped")
    assert "already skipped" in ml.approve_last()
    assert json.loads((tmp_path / "items.json").read_text())["items"][0]["status"] == "skipped"


def test_approve_last_run_now_does_not_run_a_done_item_again(tmp_path, monkeypatch):
    item, clock = suggest_one(tmp_path, monkeypatch)
    ml.items_update(tmp_path, item["id"], status="done")
    ran = []
    fake = types.ModuleType("mint.meeting_review")
    fake.run = lambda folder, ids: ran.append(ids) or ["again"]
    _swap(monkeypatch, "meeting_review", fake)
    import mint
    _swap(monkeypatch, "meeting_review", fake)
    assert ml.approve_last(run_now=True).startswith("NOT DONE") and ran == []


def test_dismiss_last_never_overwrites_a_done_item(tmp_path, monkeypatch):
    item, clock = suggest_one(tmp_path, monkeypatch)
    ml.items_update(tmp_path, item["id"], status="done")
    assert ml.dismiss_last().startswith("NOT DONE")
    assert json.loads((tmp_path / "items.json").read_text())["items"][0]["status"] == "done"


@pytest.mark.parametrize("real", [False, True])
def test_approved_during_call_carries_hold_call_end(tmp_path, monkeypatch, real):
    if real:
        _real_items(monkeypatch)
        s, clock, calls = make(tmp_path, monkeypatch, [GOOD])
        s.tick()
    else:
        suggest_one(tmp_path, monkeypatch)
    assert ml.approve_last().startswith("DONE")
    stored = json.loads((tmp_path / "items.json").read_text())["items"][0]
    assert stored["status"] == "approved" and stored["hold"] == "call_end"


def test_run_now_approval_has_no_hold(tmp_path, monkeypatch):
    item, clock = suggest_one(tmp_path, monkeypatch)
    fake = types.ModuleType("mint.meeting_review")
    fake.run = lambda folder, ids: ["ok"]
    _swap(monkeypatch, "meeting_review", fake)
    import mint
    _swap(monkeypatch, "meeting_review", fake)
    ml.approve_last(run_now=True)
    assert "hold" not in json.loads((tmp_path / "items.json").read_text())["items"][0]


def test_start_in_low_power_still_creates_the_session_and_tick_skips(tmp_path, monkeypatch):
    monkeypatch.setattr(ml, "_low_power", lambda: True)
    assert ml.start(tmp_path) is True and ml.active() == [str(tmp_path)]
    ml.stop(tmp_path)
    s, clock, calls = make(tmp_path, monkeypatch, [GOOD])
    assert s.tick() is None and calls == []
    monkeypatch.setattr(ml, "_low_power", lambda: False)
    grow(tmp_path)
    assert s.tick() is not None                                  # charging later: suggestions work


def test_tick_in_flight_when_stopped_adds_and_notifies_nothing(tmp_path, monkeypatch):
    s, clock, calls = make(tmp_path, monkeypatch, [GOOD])
    real_ask = ml.ask

    def ask_then_stop(prompt):
        out = real_ask(prompt)
        s.stop_event.set()
        s.stopped = True                                         # the call ends during the slow model step
        return out

    monkeypatch.setattr(ml, "ask", ask_then_stop)
    assert s.tick() is None
    assert not (tmp_path / "items.json").exists() and shown == []
    assert ml.last_suggestion() is None


def test_tick_stopped_during_transcription_does_nothing(tmp_path, monkeypatch):
    s, clock, calls = make(tmp_path, monkeypatch, [GOOD])
    real = ml.transcribe_pcm

    def slow(pcm, who):
        s.stop_event.set()
        s.stopped = True
        return real(pcm, who)

    monkeypatch.setattr(ml, "transcribe_pcm", slow)
    assert s.tick() is None and calls == [] and shown == []


def test_module_stop_marks_the_session_stopped(tmp_path):
    assert ml.start(tmp_path)
    session = ml._sessions[str(tmp_path)]
    ml.stop(tmp_path)
    assert session.stopped is True


def _speech(seconds, amp=1500, total=45):
    """`seconds` of a speech-like tone (alternating sign, so mean-abs = amp) inside `total` seconds of silence."""
    n = int(16000 * seconds)
    tone = struct.pack("<h", amp) * n
    silence = b"\x00\x00" * (16000 * total - n)
    return silence[:len(silence) // 2] + tone + silence[len(silence) // 2:]


def test_short_quiet_speech_in_a_long_silent_slice_is_transcribed():
    pcm = _speech(3, 1500)
    assert ml.level(pcm) < ml.LOUD                              # the old whole-slice measure dropped this
    assert ml.has_speech(pcm)


def test_silence_room_noise_and_clicks_are_not_speech():
    assert not ml.has_speech(b"\x00\x00" * 16000 * 45)
    noise = struct.pack("<h", 40) * (16000 * 45)
    assert not ml.has_speech(noise)
    click = _speech(0.02, 20000)
    assert not ml.has_speech(click)
    assert not ml.has_speech(b"")


def test_transcribe_pcm_sends_short_speech_to_the_model(monkeypatch, _env):
    _env["meeting_transcriber"] = "local"
    fake = types.ModuleType("mint.local_speech")
    fake.ready = lambda: True
    fake.speaks = lambda lang: True
    fake.transcribe = lambda pcm, language=None, **kw: {"text": "send them the deck"}
    _swap(monkeypatch, "local_speech", fake)
    import mint
    _swap(monkeypatch, "local_speech", fake)
    assert ml.transcribe_pcm(_speech(3, 1500), "You") == "send them the deck"


# --- audit round 2 ------------------------------------------------------------------------------------------------

def _fake_review(monkeypatch, run):
    fake = types.ModuleType("mint.meeting_review")
    fake.run = run
    _swap(monkeypatch, "meeting_review", fake)
    import mint
    _swap(monkeypatch, "meeting_review", fake)


@pytest.mark.parametrize("how", ["no_session", "meta_done", "meta_failed"])
def test_approve_after_the_call_ended_runs_now_and_says_so(tmp_path, monkeypatch, how):
    item, clock = suggest_one(tmp_path, monkeypatch)
    if how == "no_session":
        ml._sessions.clear()
    else:
        (tmp_path / "meta.json").write_text(json.dumps({"status": how.split("_")[1]}))
    ran = []
    _fake_review(monkeypatch, lambda folder, ids: ran.append(ids) or ["LIN-9 created"])
    out = ml.approve_last()
    assert ran == [[item["id"]]]
    assert "when the call ends" not in out and "LIN-9 created" in out and out.startswith("DONE")
    assert "call has ended" in out
    assert "hold" not in json.loads((tmp_path / "items.json").read_text())["items"][0]


def test_approve_during_a_recording_call_still_waits_for_the_end(tmp_path, monkeypatch):
    item, clock = suggest_one(tmp_path, monkeypatch)
    (tmp_path / "meta.json").write_text(json.dumps({"status": "recording"}))
    ran = []
    _fake_review(monkeypatch, lambda folder, ids: ran.append(ids) or ["x"])
    out = ml.approve_last()
    assert ran == [] and "when the call ends" in out


def test_run_now_draft_is_not_reported_as_done_and_cache_follows_the_store(tmp_path, monkeypatch):
    item, clock = suggest_one(tmp_path, monkeypatch)

    def run(folder, ids):
        ml.items_update(folder, ids[0], status="approved", receipt="draft ready - not sent")
        return [f"DRAFT 1. Fix login bug: Slack draft ready, NOT sent - say 'send 1' to send it. Text: hi"]
    _fake_review(monkeypatch, run)
    out = ml.approve_last(run_now=True)
    assert not out.startswith("DONE") and "NOT sent" in out and "send 1" in out
    assert ml.last_suggestion()["item"]["status"] == "approved"


def test_run_now_cached_status_comes_from_the_store_not_a_guess(tmp_path, monkeypatch):
    item, clock = suggest_one(tmp_path, monkeypatch)

    def run(folder, ids):
        ml.items_update(folder, ids[0], status="done", receipt="ok")
        return ["LIN-1 created"]
    _fake_review(monkeypatch, run)
    ml.approve_last(run_now=True)
    assert ml.last_suggestion()["item"]["status"] == "done"


def test_model_exception_counts_as_a_failure_and_backs_off(tmp_path, monkeypatch):
    s, clock, calls = make(tmp_path, monkeypatch, [])
    monkeypatch.setattr(ml, "ask", lambda p: (_ for _ in ()).throw(RuntimeError("offline")))
    waits = []

    def fake_wait(delay):
        waits.append(delay)
        grow(tmp_path)
        return len(waits) > 3
    s.stop_event = types.SimpleNamespace(wait=fake_wait, set=lambda: None)
    s.run()
    assert waits[0] == 45 and waits[1] > waits[0] and waits[2] > waits[1]


def test_no_action_found_does_not_back_off(tmp_path, monkeypatch):
    s, clock, calls = make(tmp_path, monkeypatch, [{"text": "", "confidence": 0}] * 5)
    waits = []

    def fake_wait(delay):
        waits.append(delay)
        grow(tmp_path)
        return len(waits) > 3
    s.stop_event = types.SimpleNamespace(wait=fake_wait, set=lambda: None)
    s.run()
    assert set(waits) == {45.0}


def test_stop_on_the_main_thread_does_not_wait_for_a_busy_session(tmp_path):
    release = threading.Event()
    s = ml.Session(tmp_path)
    s.thread = threading.Thread(target=release.wait, args=(5,), daemon=True)
    s.thread.start()
    ml._sessions[str(tmp_path)] = s
    begin = time.perf_counter()
    ml.stop(tmp_path)
    took = time.perf_counter() - begin
    release.set()
    assert took < 0.3 and s.stopped is True


def _run_with_waits(s, limit=12):
    waits = []

    def fake_wait(delay):
        waits.append(delay)
        return len(waits) > limit
    s.stop_event = types.SimpleNamespace(wait=fake_wait, set=lambda: None)
    s.tick = lambda: None
    s.run()
    return waits


def test_session_ends_itself_when_the_recording_is_over(tmp_path):
    (tmp_path / "meta.json").write_text(json.dumps({"status": "done"}))
    s = ml.Session(tmp_path)
    ml._sessions[str(tmp_path)] = s
    waits = _run_with_waits(s)
    assert len(waits) <= 4 and s.stopped is True and ml.active() == []


def test_session_ends_itself_when_the_wavs_are_gone(tmp_path):
    for name in ("you", "others"):
        (tmp_path / f"{name}.wav").write_bytes(header() + loud(10))
    s = ml.Session(tmp_path)
    s.tick = lambda: None
    waits = []

    def fake_wait(delay):
        waits.append(delay)
        if len(waits) == 1:
            for name in ("you", "others"):
                (tmp_path / f"{name}.wav").unlink()
            (tmp_path / "audio.m4a").write_bytes(b"x")
        return len(waits) > 12
    s.stop_event = types.SimpleNamespace(wait=fake_wait, set=lambda: None)
    s.run()
    assert len(waits) <= 5 and s.stopped is True


def test_session_keeps_going_while_recording_or_before_files_exist(tmp_path):
    (tmp_path / "meta.json").write_text(json.dumps({"status": "recording"}))
    s = ml.Session(tmp_path)
    assert len(_run_with_waits(s)) == 13 and s.stopped is False
    s2 = ml.Session(tmp_path / "nowhere")
    assert len(_run_with_waits(s2)) == 13


def test_gemini_calls_deque_is_only_touched_under_its_lock(monkeypatch, _env):
    class Guarded(type(ml._gemini_calls)):
        def _check(self):
            assert ml._gemini_lock.locked()

        def append(self, x):
            self._check()
            super().append(x)

        def popleft(self):
            self._check()
            return super().popleft()

        def __len__(self):
            self._check()
            return super().__len__()

        def __getitem__(self, i):
            self._check()
            return super().__getitem__(i)

        def __bool__(self):
            self._check()
            return super().__len__() > 0
    monkeypatch.setattr(ml, "_gemini_calls", Guarded())
    assert ml._gemini_allowed(1000.0) is True
    ml._gemini_allowed(1100.0)


# --- another process approves: persisted state + the worker --------------------------------------------------------

def _stored_live_item(folder, text="Fix login bug", status="suggested", updated=None, source="live"):
    import datetime as dt
    folder.mkdir(parents=True, exist_ok=True)
    items = [{"id": "i1", "n": 1, "text": text, "target": "linear", "source": source, "status": status,
              "updated": updated or dt.datetime.now().isoformat(timespec="seconds")}]
    (folder / "items.json").write_text(json.dumps({"version": 1, "items": items}))


@pytest.fixture
def root(tmp_path, monkeypatch):
    r = tmp_path / "Meetings"
    r.mkdir()
    monkeypatch.setattr(ml, "_items_module", lambda: None)
    monkeypatch.setattr(ml, "_meetings_root", lambda: r)
    return r


def test_other_process_approve_uses_the_persisted_suggestion_of_the_recording_folder(root):
    old = root / "old"
    live = root / "live-call"
    _stored_live_item(old, "Old thing")
    (old / "meta.json").write_text(json.dumps({"status": "done"}))
    _stored_live_item(live)
    (live / "meta.json").write_text(json.dumps({"status": "recording"}))
    import os
    os.utime(live, (1, 1))                                   # the recording folder is not the newest by mtime
    assert ml.current_folder() == live
    assert ml.last_suggestion()["text"] == "Fix login bug"
    out = ml.approve_last()
    assert out.startswith("DONE") and "when the call ends" in out
    stored = json.loads((live / "items.json").read_text())["items"][0]
    assert stored["status"] == "approved" and stored["hold"] == "call_end"
    assert json.loads((old / "items.json").read_text())["items"][0]["status"] == "suggested"


def test_other_process_dismiss_and_stale_or_foreign_items_are_ignored(root):
    live = root / "c1"
    _stored_live_item(live)
    (live / "meta.json").write_text(json.dumps({"status": "recording"}))
    assert ml.dismiss_last().startswith("DONE")
    assert json.loads((live / "items.json").read_text())["items"][0]["status"] == "skipped"
    assert ml.last_suggestion() is None and ml.approve_last().startswith("NOT DONE")
    _stored_live_item(live, updated="2020-01-01T00:00:00")
    assert ml.last_suggestion() is None
    assert "not suggested" in ml.approve_last() or "NOT DONE" in ml.approve_last()
    _stored_live_item(live, source="notes")
    assert ml.last_suggestion() is None


def test_other_process_approve_after_call_over_runs_now(root, monkeypatch):
    live = root / "c1"
    _stored_live_item(live)
    (live / "meta.json").write_text(json.dumps({"status": "done"}))
    ran = []
    _fake_review(monkeypatch, lambda folder, ids: ran.append((folder, ids)) or ["LIN-3 created"])
    assert ml.approve_last().startswith("DONE: The call has ended")
    assert ran == [(live, ["i1"])]


def test_newest_folder_when_nothing_is_recording(root):
    import os
    a, b = root / "a", root / "b"
    _stored_live_item(a, "A")
    _stored_live_item(b, "B")
    os.utime(a, (1, 1))
    assert ml.current_folder() == b


def test_run_worker_returns_zero_when_the_recording_ends(tmp_path, monkeypatch):
    monkeypatch.setattr(ml, "MIN_EVERY", 0.01)
    monkeypatch.setattr(ml, "EVERY", 0.01)
    (tmp_path / "meta.json").write_text(json.dumps({"status": "done"}))
    begin = time.perf_counter()
    assert ml.run_worker(tmp_path) == 0
    assert time.perf_counter() - begin < 3 and ml.active() == []


def test_run_worker_stops_on_sigterm(tmp_path, monkeypatch):
    import os
    import signal
    monkeypatch.setattr(ml, "MIN_EVERY", 0.01)
    monkeypatch.setattr(ml, "EVERY", 0.01)
    (tmp_path / "meta.json").write_text(json.dumps({"status": "recording"}))
    threading.Timer(0.3, lambda: os.kill(os.getpid(), signal.SIGTERM)).start()
    begin = time.perf_counter()
    assert ml.run_worker(tmp_path) == 0
    assert time.perf_counter() - begin < 3 and ml.active() == []


# --- the live transcript file (live.jsonl) ----------------------------------------------------------------------

def test_a_tick_keeps_each_side_s_text_for_the_live_view(tmp_path, monkeypatch):
    from mint.tools import meeting_live_log as ll
    s, clock, calls = make(tmp_path, monkeypatch, [GOOD], words=("Them", "the weather is nice and sunny today"))
    monkeypatch.setattr(ml, "transcribe_pcm", lambda pcm, who: "the weather is nice" if who == "Them" else "I agree")
    assert s.tick() is None
    lines = ll.read(tmp_path)
    assert {(r["who"], r["text"]) for r in lines} == {("Them", "the weather is nice"), ("You", "I agree")}
    assert all(r["t"] == 0.0 for r in lines)               # the first chunk starts at the start of the call
    grow(tmp_path)
    clock.t += 45
    s.tick()
    later = [r for r in ll.read(tmp_path) if r["t"] > 0]
    assert later and all(abs(r["t"] - 1000 / 16000) < 0.06 for r in later)     # 1000 samples later


def test_the_echo_of_the_call_is_not_kept_as_you(tmp_path, monkeypatch):
    from mint.tools import meeting_live_log as ll
    s, clock, calls = make(tmp_path, monkeypatch, [GOOD])
    monkeypatch.setattr(ml, "transcribe_pcm", lambda pcm, who: "we should ship the new pricing page today")
    s.tick()
    assert [r["who"] for r in ll.read(tmp_path)] == ["Them"]


def test_nothing_is_written_when_live_is_off_paused_or_silent(tmp_path, monkeypatch, _env):
    from mint.tools import meeting_live_log as ll
    s, clock, calls = make(tmp_path, monkeypatch, [GOOD])
    _env["meeting_live"] = False
    s.tick()
    _env["meeting_live"] = True
    s.paused = True
    grow(tmp_path)
    s.tick()
    assert not (tmp_path / ll.NAME).exists()
    s.paused = False
    monkeypatch.setattr(ml, "transcribe_pcm", lambda pcm, who: "")
    grow(tmp_path)
    s.tick()
    assert not (tmp_path / ll.NAME).exists()


def test_a_broken_log_never_breaks_the_tick(tmp_path, monkeypatch):
    from mint.tools import meeting_live_log as ll
    s, clock, calls = make(tmp_path, monkeypatch, [GOOD])
    monkeypatch.setattr(ll, "append", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    assert s.tick() is not None                             # the suggestion still comes


def test_a_stopped_session_writes_no_more_lines(tmp_path, monkeypatch):
    from mint.tools import meeting_live_log as ll
    s, clock, calls = make(tmp_path, monkeypatch, [GOOD])
    s.stopped = True
    s._log({"Them": (0.0, 1.0)}, (("Them", "late words"),))
    assert not (tmp_path / ll.NAME).exists()


def test_speech_that_could_not_be_transcribed_leaves_a_marker_not_a_silent_gap(tmp_path, monkeypatch):
    from mint.tools import meeting_live_log as ll
    s, clock, calls = make(tmp_path, monkeypatch, [GOOD])

    def fake(pcm, who):
        if who == "Them":
            raise RuntimeError("model down")
        return ""                                          # You: silence, no marker
    monkeypatch.setattr(ml, "transcribe_pcm", fake)
    for name in ("you", "others"):
        (tmp_path / f"{name}.wav").write_bytes(header() + loud(16000))      # one second of speech
    s.tick()
    assert [(r["who"], r["text"]) for r in ll.read(tmp_path)] == [("Them", "(not transcribed)")]


def test_a_used_up_budget_leaves_a_marker(tmp_path, monkeypatch, _env):
    from mint.tools import meeting_live_log as ll
    real = ml.transcribe_pcm
    s, clock, calls = make(tmp_path, monkeypatch, [GOOD])
    monkeypatch.setattr(ml, "transcribe_pcm", real)         # the real one, with the Gemini budget refused
    monkeypatch.setattr(ml, "_gemini_allowed", lambda now: False)
    _env["meeting_transcriber"] = "gemini"
    for name in ("you", "others"):
        (tmp_path / f"{name}.wav").write_bytes(header() + loud(16000))      # one second of speech
    s.tick()
    assert {r["text"] for r in ll.read(tmp_path)} == {"(not transcribed)"}


def test_an_echo_blanked_you_gets_no_marker(tmp_path, monkeypatch):
    from mint.tools import meeting_live_log as ll
    s, clock, calls = make(tmp_path, monkeypatch, [GOOD])
    monkeypatch.setattr(ml, "transcribe_pcm", lambda pcm, who: "we should ship the new pricing page today")
    s.tick()
    assert [r["who"] for r in ll.read(tmp_path)] == ["Them"]


def test_a_restarted_worker_does_not_log_the_last_minute_again(tmp_path, monkeypatch):
    from mint.tools import meeting_live_log as ll
    s, clock, calls = make(tmp_path, monkeypatch, [GOOD], words=("Them", "the weather is nice and sunny today"))
    monkeypatch.setattr(ml, "transcribe_pcm", lambda pcm, who: (
        "the weather is nice and sunny today" if who == "Them" and len(pcm) > 1000 else ""))
    s.tick()
    first = ll.read(tmp_path)
    assert first
    s2 = ml.Session(tmp_path, clock=clock)                 # the worker restarted mid-call: a new Tail
    s2.tick()
    assert ll.read(tmp_path) == first
    grow(tmp_path)
    s2.tick()
    assert len(ll.read(tmp_path)) > len(first)             # new audio is still picked up
