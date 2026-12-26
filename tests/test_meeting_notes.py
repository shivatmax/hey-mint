# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Notes / minutes section: note templates, the daily minutes file, the 15/30-day window and its audio sweep, the
Notes window's view-model and the `notes` / `note_templates` tools. No window is created; nothing leaves tmp_path."""
import datetime as dt
import json
import os
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's modules import macOS frameworks")

try:
    from mint.tools import meeting_templates as mt
    from mint.tools import minutes
except ImportError:
    from mint import meeting_templates as mt
    from mint import minutes
try:
    from mint.ui import meeting_notes_window as nw
    from mint.tools import meeting_window as mw
except ImportError:
    from mint import meeting_notes_window as nw
    from mint import meeting_window as mw

NOW = dt.datetime(2026, 12, 5, 15, 0)        # a Saturday

def _real(flat: str, packaged: str):
    """An existing Mint module by its packaged name (the public repo) or its flat name (the source tree)."""
    import importlib
    try:
        return importlib.import_module(packaged)
    except ImportError:
        return importlib.import_module(f"mint.{flat}")



@pytest.fixture(autouse=True)
def world(monkeypatch, tmp_path):
    """Prefs in memory, the support / storage folders and history in tmp_path."""
    values: dict = {}
    prefs = _real("prefs", "mint.core.prefs")
    monkeypatch.setattr(prefs, "get", lambda key: values.get(key))
    monkeypatch.setattr(prefs, "set", lambda key, value: values.__setitem__(key, value))
    monkeypatch.setenv("MINT_SUPPORT", str(tmp_path / "support"))
    meet = tmp_path / "Meetings"
    meet.mkdir()
    monkeypatch.setattr(minutes, "minutes_root", lambda: tmp_path / "Minutes")
    monkeypatch.setattr(minutes, "meetings_dir", lambda: meet)
    history = tmp_path / "history.jsonl"
    monkeypatch.setattr(minutes, "_history_paths", lambda day: [history])
    monkeypatch.setattr(mw, "_meetings_root", lambda: meet)
    monkeypatch.setattr(mw, "_busy_folders", lambda: set())
    monkeypatch.setattr(nw, "_meetings_root", lambda: meet)
    return {"values": values, "meetings": meet, "history": history, "tmp": tmp_path}


def make_meeting(world, stamp, title, notes="", transcript="", items=None, audio=(), **meta):
    folder = world["meetings"] / f"{stamp} {title}"
    folder.mkdir()
    started = dt.datetime.strptime(stamp, "%Y-%m-%d %H.%M").isoformat()
    data = {"title": title, "started": started, "seconds": 1800, "status": "done"} | meta
    (folder / "meta.json").write_text(json.dumps(data))
    if notes:
        (folder / "notes.md").write_text(notes)
    if transcript:
        (folder / "transcript.md").write_text(transcript)
    if items is not None:
        (folder / "items.json").write_text(json.dumps({"version": 1, "items": items}))
    for name in audio:
        (folder / name).write_bytes(b"x" * 100)
    return folder


def old(path, hours=48):
    t = NOW.timestamp() - hours * 3600
    os.utime(path, (t, t))


# --- templates ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("title,expect", [
    ("Daily standup", "standup"), ("Eng Stand-up", "standup"), ("Scrum", "standup"),
    ("1:1 with Alex", "one_on_one"), ("Sam / Rahul one on one", "one_on_one"), ("1-1 Sam", "one_on_one"),
    ("Backend engineer interview", "interview"), ("Candidate screening call", "interview"),
    ("Acme demo", "sales_call"), ("Pricing discussion with Acme", "sales_call"), ("Discovery call", "sales_call"),
    ("Weekly sync", "general"), ("Quarterly planning", "general"), ("", "general"),
    ("Interview prep standup", "interview"),
])
def test_pick_by_title(title, expect):
    assert mt.pick({"title": title}) == expect


def test_pick_uses_the_calendar_event_title_and_two_person_sync():
    assert mt.pick({"title": "Meeting", "event": {"title": "Sprint standup"}}) == "standup"
    two = {"title": "Sync", "event": {"title": "Sync", "attendees": [{"name": "You"}, {"name": "Alex"}]}}
    assert mt.pick(two) == "one_on_one"
    five = {"title": "Sync", "event": {"title": "Sync", "attendees": [{}] * 5}}
    assert mt.pick(five) == "general"


def test_pick_falls_back_to_the_first_minutes_of_talk():
    assert mt.pick({"title": "Call"}, "So yesterday I fixed the login, today I'm on billing, no blockers") == "standup"
    assert mt.pick({"title": "Call"}, "Tell me about yourself and why do you want to work here") == "interview"
    assert mt.pick({"title": "Call"}, "Hello everyone, good to see you") == "general"
    assert mt.pick({"title": "Acme demo"}, "yesterday i did stuff, blockers none") == "sales_call"   # title wins


def test_default_template_pref_wins_and_bad_values_mean_auto(world):
    world["values"]["meeting_template"] = "interview"
    assert mt.pick({"title": "Daily standup"}) == "interview"
    world["values"]["meeting_template"] = "no_such"
    assert mt.pick({"title": "Daily standup"}) == "standup"


@pytest.mark.parametrize("tid", list(mt.BUILTIN))
def test_every_prompt_carries_the_rules(tid):
    text = mt.prompt_for(tid)
    assert "Never invent an owner" in text and "NOTHING_TO_SUMMARIZE" in text
    assert "- [ ] **<owner>** - <task> (due YYYY-MM-DD if said) [m:ss]" in text
    assert "## Action items" in text
    for heading, _how in mt.BUILTIN[tid]["sections"]:
        assert f"## {heading}" in text


def test_section_lists_of_the_built_ins():
    heads = {t: [h for h, _ in v["sections"]] for t, v in mt.BUILTIN.items()}
    assert heads["general"] == ["Summary", "Decisions", "Action items", "Open questions", "Key points"]
    assert heads["standup"][:2] == ["Summary", "Updates"] and "Blockers" in heads["standup"]
    assert "Wins" in heads["one_on_one"] and "Follow-ups" in heads["one_on_one"]
    assert {"Needs", "Objections", "Budget and timeline", "Next steps"} <= set(heads["sales_call"])
    assert {"Role", "Signals", "Concerns", "Recommendation"} <= set(heads["interview"])
    assert "Yesterday" in mt.prompt_for("standup")


def test_interview_has_no_protected_attribute_commentary():
    text = mt.prompt_for("interview")
    assert "Never comment on or infer age, gender, race" in text
    assert "Never comment on" not in mt.prompt_for("general")


def test_build_prompt_is_the_whole_prompt_and_keeps_the_transcript_marker():
    text = mt.build_prompt("standup", "; it was recorded as 'Daily'", "Saturday 5 December 2026", "12 min")
    assert text.startswith("You are writing the notes of a meeting")
    assert "**Date:** Saturday 5 December 2026 · **Length:** 12 min" in text
    assert "recorded as 'Daily'" in text and text.rstrip().endswith("Transcript:")


@pytest.mark.parametrize("text,expect", [
    ("NOTHING_TO_SUMMARIZE", True), ("  nothing_to_summarize.\n", True), ("```\nNOTHING_TO_SUMMARIZE\n```", True),
    ("# Standup\n\n## Summary\nNOTHING_TO_SUMMARIZE is a token", False), ("", False), ("# Notes", False)])
def test_is_nothing(text, expect):
    assert mt.is_nothing(text) is expect


USER_TPL = """---
name: Weekly review
when: weekly review, retro
---
## Wins
what went well
## To improve
what to change
"""


def test_user_template_parsing(world):
    tpl = mt.parse_template(USER_TPL)
    assert tpl["name"] == "Weekly review" and tpl["when"] == "weekly review, retro"
    assert tpl["sections"] == [("Wins", "what went well"), ("To improve", "what to change")]
    assert mt.parse_template("no sections here") is None
    assert mt.parse_template("## A\n## B\nlines\nmore")["sections"] == [("A", ""), ("B", "lines more")]


def test_user_templates_are_found_picked_listed_and_used_in_the_prompt(world):
    folder = mt.templates_dir()
    folder.mkdir(parents=True)
    (folder / "weekly_review.md").write_text(USER_TPL)
    (folder / "broken.md").write_text("nothing useful")
    assert list(mt.user_templates()) == ["weekly_review"]
    assert mt.pick({"title": "Team retro"}) == "weekly_review"
    assert mt.pick({"title": "Daily standup"}) == "standup"
    text = mt.prompt_for("weekly_review")
    assert "## Wins" in text and "## To improve" in text and "NOTHING_TO_SUMMARIZE" in text
    assert "weekly_review: Weekly review (yours)" in mt.listing()
    assert mt.get("missing")["name"] == "General meeting"


def test_a_user_file_replaces_a_built_in_with_the_same_id(world):
    folder = mt.templates_dir()
    folder.mkdir(parents=True)
    (folder / "standup.md").write_text("---\nname: My standup\n---\n## Done\n## Next\n")
    assert mt.get("standup")["name"] == "My standup"


def test_tool_list_show_default_create(world):
    assert "standup" in mt.tool({"action": "list"}) and "[default]" in mt.tool({"action": "list"})
    assert "Yesterday" in mt.tool({"action": "show", "id": "standup"})
    assert mt.tool({"action": "show", "id": "nope"}).startswith("NOT DONE")
    assert mt.tool({"action": "set_default", "id": "interview"}).startswith("DONE")
    assert world["values"]["meeting_template"] == "interview"
    assert mt.tool({"action": "set_default", "id": "bogus"}).startswith("NOT DONE")
    assert world["values"]["meeting_template"] == "interview"
    assert "picks the template by the meeting" in mt.tool({"action": "set_default", "id": "auto"})
    made = mt.tool({"action": "create", "name": "Retro", "sections": "Went well, To improve; Actions",
                    "when": "retro, retrospective"})
    assert made.startswith("DONE") and (mt.templates_dir() / "retro.md").exists()
    assert mt.pick({"title": "Sprint retrospective"}) == "retro"
    assert "Action items" in mt.prompt_for("retro")                    # one is added when missing
    assert mt.tool({"action": "create", "name": "Retro", "sections": "A"}).startswith("NOT DONE")   # never overwrites
    assert mt.tool({"action": "create", "name": "", "sections": "A"}).startswith("NOT DONE")


def test_non_latin_template_names_work_end_to_end(world):
    made = mt.create("Ретро", "Что хорошо, Что улучшить")
    assert made.startswith("DONE"), made
    assert (mt.templates_dir() / "ретро.md").exists()
    assert "ретро" in mt.user_templates() and mt.exists("Ретро") and mt.exists("ретро")
    assert mt.get("Ретро")["name"] == "Ретро"
    assert mt.create("Ретро", "A").startswith("NOT DONE")                 # never overwrites
    assert mt.set_default("Ретро").startswith("DONE") and mt.default_id() == "ретро"
    assert mt.show("РЕТРО").startswith("Ретро")


def test_a_user_template_file_with_an_uppercase_or_cyrillic_name_is_found(world):
    folder = mt.templates_dir()
    folder.mkdir(parents=True)
    (folder / "Ретро.md").write_text("---\nname: Ретро\nwhen: ретро\n---\n## Итоги\nкратко\n")
    (folder / "会议.md").write_text("## 总结\nx\n")
    assert mt.get("Ретро")["sections"][0][0] == "Итоги" and mt.get("会议")["sections"][0][0] == "总结"
    assert mt.pick({"title": "Командное ретро"}) == "ретро"


def test_create_refuses_built_in_ids_and_a_built_in_file_keeps_its_guardrail(world):
    for name in ("Interview", "interview", "General", "standup"):
        out = mt.create(name, "A, B")
        assert out.startswith("NOT DONE") and "built-in" in out
    assert not mt.templates_dir().exists() or not list(mt.templates_dir().glob("*.md"))
    mt.templates_dir().mkdir(parents=True)
    (mt.templates_dir() / "interview.md").write_text("## Notes\nx\n")        # a file named like a built-in
    assert "Never comment on or infer age" in mt.prompt_for("interview")


@pytest.mark.parametrize("sections,count", [("Went well, To improve, Actions", 1), ("Wins; Action items", 1),
                                            ("Wins, To-dos", 1), ("Wins, Action", 1), ("Wins, Actions, Action items", 1)])
def test_create_never_adds_a_second_action_section(world, sections, count):
    assert mt.create("Retro", sections).startswith("DONE")
    tpl = mt.get("retro")
    assert sum(1 for h, _ in tpl["sections"] if mt._is_actions(h)) == count
    heads = [h for h, _ in tpl["sections"]]
    assert "Action items" not in heads or not any(h in ("Actions", "Action", "To-dos") for h in heads)


@pytest.mark.parametrize("talk,expect", [
    ("Welcome to planning. Your background in design helps here, so you own the mockups.", "general"),
    ("Let's talk about the candidate list for next quarter", "general"),
    ("Tell me about yourself. Your background in design is interesting.", "interview"),
    ("Tell me about yourself and why do you want to work here", "interview"),
    ("Tell me about yourself", "general"),                                  # one phrase alone is not enough
])
def test_weak_talk_words_do_not_pick_interview(talk, expect):
    assert mt.pick({"title": "Planning"}, talk) == expect
    assert mt.pick({"title": "Backend engineer interview"}, "hello there") == "interview"   # a title hit is enough


def test_declarations_and_handlers():
    assert mt.HANDLERS["note_templates"] is mt.tool and mw.HANDLERS["meeting_notes"] is mw.tool
    assert mt.declarations()[0].name == "note_templates" and mw.declarations()[0].name == "meeting_notes"
    assert "Apple Notes" in mw.PROMPT and mt.PROMPT


# --- minutes -----------------------------------------------------------------------------------------------------

def write_history(world, rows):
    world["history"].write_text("".join(json.dumps({"t": t, "role": r, "text": x}) + "\n" for t, r, x in rows))


@pytest.mark.parametrize("text,keep", [
    ("remind me to call Sam on Friday", True), ("Remember that the Acme contract renews in March", True),
    ("create a Linear ticket for the login bug", True), ("send Rahul the report by email", True),
    ("we decided to go with the annual plan", True),
    ("hey", False), ("thanks", False), ("what's the weather today", False), ("ok", False),
    ("good morning how are you", False), ("what time is it", False), ("yes please", False),
    ("tell me a joke about cats", False), ("is it going to rain", False)])
def test_important_request_filter(text, keep):
    assert minutes.important_request(text) is keep


def test_requests_of_keeps_tasks_with_their_outcome_and_drops_chit_chat(world):
    write_history(world, [
        ("2026-12-05 09:00", "user", "hey"),
        ("2026-12-05 09:01", "mint", "Hi!"),
        ("2026-12-05 09:10", "user", "remind me to call Sam on Friday"),
        ("2026-12-05 09:10", "tool", "create_reminder -> DONE: reminder set for Friday 10:00"),
        ("2026-12-05 09:10", "mint", "Done, I will remind you."),
        ("2026-12-05 11:00", "user", "send Alex the pricing deck by email"),
        ("2026-12-05 11:00", "mint", "FAILED: no mail account is connected"),
        ("2026-12-05 12:00", "user", "what's the weather"),
        ("2026-12-04 10:00", "user", "remind me to buy milk"),             # another day
        ("2026-12-05 13:00", "user", "send Alex the pricing deck by email"),   # said again: once
        ("2026-12-05 14:00", "user", "remember that Rahul prefers calls in the morning"),
        ("2026-12-05 14:00", "mint", "Noted."),
    ])
    got = minutes.requests_of(dt.date(2026, 12, 5))
    assert [(r["time"], r["text"]) for r in got] == [
        ("09:10", "remind me to call Sam on Friday"), ("11:00", "send Alex the pricing deck by email"),
        ("14:00", "remember that Rahul prefers calls in the morning")]
    assert got[0]["outcome"].startswith("done: reminder set for Friday")
    assert got[1]["outcome"].startswith("failed: no mail account")
    assert got[2]["outcome"] == "Noted."


def sample_day(world):
    notes = ("# Weekly sync\n**Date:** Saturday\n\n## Summary\nPlanned the launch and agreed the budget.\n\n"
             "## Action items\n- [ ] **You** - send the plan [3:10]\n- [x] **Alex** - book the room [4:00]\n")
    make_meeting(world, "2026-12-05 10.00", "Weekly sync", notes=notes)
    make_meeting(world, "2026-12-05 16.00", "Minutes", notes="# Minutes\n\n## Summary\nRoom talk about hiring.\n",
                 seconds=600)
    make_meeting(world, "2026-12-04 10.00", "Yesterday call", notes="# Y\n## Summary\nx\n")
    write_history(world, [("2026-12-05 09:10", "user", "remind me to call Sam on Friday"),
                          ("2026-12-05 09:10", "mint", "DONE: reminder set")])


def test_update_day_writes_the_minutes_with_meetings_sessions_and_requests(world):
    sample_day(world)
    path = minutes.update_day(dt.date(2026, 12, 5))
    assert path == world["tmp"] / "Minutes" / "2026-12-05.md"
    text = path.read_text()
    assert text.startswith("# Minutes - Saturday 5 December 2026")
    meetings_part = text.split("## Meetings")[1].split("## Minutes sessions")[0]
    assert "**10:00** Weekly sync (30 min) - Planned the launch and agreed the budget." in meetings_part
    assert "[notes](" in meetings_part and "Weekly%20sync/notes.md" in meetings_part
    assert "open: **You** - send the plan" in meetings_part and "book the room" not in meetings_part
    assert "Yesterday call" not in text
    sessions = text.split("## Minutes sessions")[1].split("## Asked of Mint")[0]
    assert "**16:00** Minutes (10 min) - Room talk about hiring." in sessions
    assert "- 09:10 remind me to call Sam on Friday -> done: reminder set" in text
    assert text.rstrip().endswith(minutes.MY_NOTES_HINT)


def test_update_day_is_idempotent_and_keeps_my_notes(world):
    sample_day(world)
    path = minutes.update_day("2026-12-05")
    first = path.read_text()
    assert minutes.update_day("2026-12-05").read_text() == first
    path.write_text(first.replace(minutes.MY_NOTES_HINT, "Call the bank.\n\nBuy stamps."))
    make_meeting(world, "2026-12-05 17.00", "Late call", notes="# L\n## Summary\nlate\n")
    again = minutes.update_day("2026-12-05").read_text()
    assert "Late call" in again and "Call the bank.\n\nBuy stamps." in again
    assert again.count(minutes.MY_NOTES) == 1
    assert minutes.update_day("2026-12-05").read_text() == again


@pytest.mark.parametrize("heading", ["## my notes", "## MY NOTES", "## My Notes ", "# My notes", "### my  notes"])
def test_update_day_keeps_my_notes_when_the_heading_changed_case(world, heading):
    sample_day(world)
    path = minutes.update_day("2026-12-05")
    path.write_text(path.read_text().replace(minutes.MY_NOTES, heading).replace(minutes.MY_NOTES_HINT,
                                                                               "Call the bank."))
    again = minutes.update_day("2026-12-05").read_text()
    assert "Call the bank." in again and again.count("Call the bank.") == 1
    assert len(minutes._MY_HEADING.findall(again)) == 1


def test_update_day_keeps_text_when_the_heading_is_gone_and_backs_the_file_up(world):
    sample_day(world)
    path = minutes.update_day("2026-12-05")
    path.write_text(path.read_text().split(minutes.MY_NOTES)[0] + "Call the bank.\n\nBuy stamps.\n")
    before = path.read_text()
    again = minutes.update_day("2026-12-05").read_text()
    assert "Call the bank.\n\nBuy stamps." in again
    assert again.count(minutes.MY_NOTES) == 1
    assert path.with_suffix(".md.bak").read_text() == before
    assert minutes.update_day("2026-12-05").read_text() == again          # settled: no further change


def test_open_items_come_from_items_json_with_status(world):
    folder = make_meeting(world, "2026-12-05 10.00", "Planning", notes="# P\n## Action items\n- [ ] **You** - old\n",
                          items=[{"id": "i1", "text": "send plan", "owner": "You", "due": "2026-12-12",
                                  "status": "suggested"},
                                 {"id": "i2", "text": "book room", "owner": "Alex", "status": "done"},
                                 {"id": "i3", "text": "ping legal", "owner": None, "status": "failed"}])
    assert minutes.open_items(folder) == ["**You** - send plan (due 2026-12-12)", "ping legal"]


def test_an_empty_day_makes_no_file(world):
    assert minutes.update_day("2026-11-01") is None
    assert not (world["tmp"] / "Minutes").exists()
    assert minutes.read_day("2026-11-01") == ""


def test_list_days_and_update_recent(world):
    sample_day(world)
    monkey = dt.date(2026, 12, 5)
    minutes.update_day(monkey)
    minutes.update_day(dt.date(2026, 12, 4))
    assert minutes.list_days() == [dt.date(2026, 12, 5), dt.date(2026, 12, 4)]


def test_take_minutes_calls_meetings_start_and_stop(world, monkeypatch):
    meetings = _real("meetings", "mint.tools.meetings")
    calls = []
    monkeypatch.setattr(meetings, "start", lambda title="", **k: calls.append(("start", title)) or "Recording.")
    monkeypatch.setattr(meetings, "stop", lambda: calls.append(("stop",)) or "Stopped; notes coming.")
    monkeypatch.setattr(minutes, "_tag_session", lambda: None)
    assert minutes.take_minutes("start") == "Recording."
    assert minutes.take_minutes("start", "hiring chat") == "Recording."
    assert minutes.take_minutes("start", "Minutes of the board") == "Recording."
    assert minutes.take_minutes("stop") == "Stopped; notes coming."
    assert calls == [("start", "Minutes"), ("start", "Minutes - hiring chat"), ("start", "Minutes of the board"),
                     ("stop",)]


# --- the 15 / 30 day window and the sweep ------------------------------------------------------------------------

@pytest.mark.parametrize("value,expect", [(None, 30), ("", 30), (15, 15), ("15", 15), (30, 30), (7, 15), (22, 15),
                                          (23, 30), (90, 30), ("abc", 30), ("15 days", 15), (0, 15)])
def test_clamp(value, expect):
    assert mw.clamp_days(value) == expect


def test_window_days_reads_the_pref(world):
    assert mw.window_days() == 30
    world["values"]["meeting_window_days"] = 15
    assert mw.window_days() == 15
    world["values"]["meeting_window_days"] = 99
    assert mw.window_days() == 30
    assert mw.set_window("15 days") == 15 and world["values"]["meeting_window_days"] == 15


def test_in_window_by_meta_name_or_folder(world):
    f = make_meeting(world, "2026-11-19 10.00", "Old", notes="x")
    assert mw.in_window(f, NOW, 30) and not mw.in_window(f, NOW, 15)
    assert mw.in_window({"started": "2026-12-05T09:00:00"}, NOW, 15)
    assert not mw.in_window({"name": "2026-11-01 09.00 Old"}, NOW, 30)
    assert mw.in_window({"name": "2026-11-21 09.00 Edge"}, NOW, 15)                  # inside
    assert mw.in_window({"name": "2026-11-20 09.00 Edge"}, NOW, 15)                  # exactly 15 days back: kept
    assert not mw.in_window({"name": "2026-11-19 09.00 Edge"}, NOW, 15)
    assert mw.in_window("no date here", NOW, 15)                                      # undated: never hidden


def test_sweep_deletes_old_audio_but_keeps_everything_else(world):
    keep = dict(notes="# n", transcript="t", items=[{"id": "i1", "text": "x", "status": "done"}])
    old_f = make_meeting(world, "2026-10-01 10.00", "Old", audio=("you.m4a", "others.m4a", "video.mp4"), **keep)
    (old_f / "mine.pdf").write_bytes(b"pdf")                 # the user's own file
    (old_f / "you.wav.txt").write_text("not audio")
    (old_f / "voice memo.m4a").write_bytes(b"x")            # not Mint's name
    recent = make_meeting(world, "2026-12-01 10.00", "Recent", audio=("you.m4a",), **keep)
    for f in (old_f, recent):
        for p in f.iterdir():
            old(p)
    stray = world["meetings"] / "2026-10-01 other stuff"     # no meta.json: not a meeting folder
    stray.mkdir()
    (stray / "you.wav").write_bytes(b"x")
    old(stray / "you.wav")
    summary = mw.sweep(NOW, days=30)
    assert summary["meetings"] == 1 and summary["files"] == 3 and summary["names"] == [old_f.name]
    assert sorted(p.name for p in old_f.iterdir() if not p.name.startswith(".")) == [
        "items.json", "meta.json", "mine.pdf", "notes.md", "transcript.md", "voice memo.m4a", "you.wav.txt"]
    assert json.loads((old_f / "meta.json").read_text())["audio_expired"] is True
    assert (recent / "you.m4a").exists() and (stray / "you.wav").exists()
    assert "1 meeting" in mw.sweep_text(summary)
    assert mw.sweep(NOW, days=30)["meetings"] == 0                       # idempotent


def test_sweep_skips_meetings_in_progress(world, monkeypatch):
    live = make_meeting(world, "2026-09-01 10.00", "Live", audio=("you.wav",), status="recording")
    working = make_meeting(world, "2026-09-02 10.00", "Working", audio=("you.wav",))
    fresh = make_meeting(world, "2026-09-03 10.00", "Fresh", audio=("you.wav",))
    for f in (live, working):
        old(f / "you.wav")
    monkeypatch.setattr(mw, "_busy_folders", lambda: {working.name})
    summary = mw.sweep(NOW, days=15)
    assert summary["meetings"] == 0 and sorted(summary["skipped"]) == sorted([live.name, working.name, fresh.name])
    assert all((f / "you.wav").exists() for f in (live, working, fresh))


def test_sweep_never_follows_links(world, tmp_path):
    f = make_meeting(world, "2026-09-01 10.00", "Linked", notes="n")
    target = tmp_path / "precious.m4a"
    target.write_bytes(b"keep me")
    (f / "you.m4a").symlink_to(target)
    summary = mw.sweep(NOW, days=15)
    assert target.exists() and summary["meetings"] == 0


def test_window_and_sweep_agree_on_the_edge_days(world):
    edge30 = make_meeting(world, "2026-11-05 10.00", "Edge30", notes="n", audio=("you.m4a",))     # exactly 30 days
    over30 = make_meeting(world, "2026-11-04 10.00", "Over30", notes="n", audio=("you.m4a",))
    for f in (edge30, over30):
        old(f / "you.m4a")
    assert mw.in_window(edge30, NOW, 30) and not mw.in_window(over30, NOW, 30)
    summary = mw.sweep(NOW, days=30)
    assert summary["names"] == [over30.name]
    assert (edge30 / "you.m4a").exists() and not (over30 / "you.m4a").exists()
    edge15 = make_meeting(world, "2026-11-20 10.00", "Edge15", notes="n", audio=("you.m4a",))
    old(edge15 / "you.m4a")
    assert mw.sweep(NOW, days=15)["names"] == [edge30.name]          # 15 days: Edge15 kept, the 30-day edge goes
    assert (edge15 / "you.m4a").exists()


@pytest.mark.parametrize("status", ["failed", "partial", "", "weird", "transcribing", "recording"])
def test_sweep_keeps_the_audio_of_meetings_that_are_not_done(world, status):
    f = make_meeting(world, "2026-09-01 10.00", "Broken", audio=("you.wav", "others.wav"), status=status)
    for p in f.glob("*.wav"):
        old(p)
    summary = mw.sweep(NOW, days=15)
    assert summary["meetings"] == 0 and summary["files"] == 0
    assert (f / "you.wav").exists() and (f / "others.wav").exists()
    assert "audio_expired" not in json.loads((f / "meta.json").read_text())


def test_sweep_writes_meta_privately_and_keeps_fields_added_meanwhile(world, monkeypatch):
    f = make_meeting(world, "2026-09-01 10.00", "Old", notes="n", audio=("you.m4a",))
    old(f / "you.m4a")
    real = mw.audio_files

    def files_then_a_writer_adds_a_field(folder):
        found = real(folder)
        meta = json.loads((folder / "meta.json").read_text())
        meta["template"] = "interview"                    # another process wrote after sweep first read meta
        (folder / "meta.json").write_text(json.dumps(meta))
        return found
    monkeypatch.setattr(mw, "audio_files", files_then_a_writer_adds_a_field)
    assert mw.sweep(NOW, days=30)["meetings"] == 1
    meta = json.loads((f / "meta.json").read_text())
    assert meta["audio_expired"] is True and meta["template"] == "interview"
    assert (f / "meta.json").stat().st_mode & 0o777 == 0o600
    assert not list(f.glob("*.tmp"))


def test_sweep_does_not_write_meta_while_a_notes_worker_holds_the_lock(world):
    meetings = _real("meetings", "mint.tools.meetings")
    f = make_meeting(world, "2026-09-01 10.00", "Old", notes="n", audio=("you.m4a",))
    old(f / "you.m4a")
    with meetings.notes_lock(f) as got:
        assert got
        import threading
        out: list = []
        t = threading.Thread(target=lambda: out.append(mw.sweep(NOW, days=30)))
        t.start()
        t.join()
    assert "audio_expired" not in json.loads((f / "meta.json").read_text())


@pytest.mark.parametrize("value", ["1e999", "inf", "-inf", "nan", float("inf"), 10 ** 400])
def test_clamp_never_raises(value):
    assert mw.clamp_days(value) in (15, 30)


def test_window_tool_survives_overflow_input(world):
    assert mw.clamp_days("1e999") == 30
    assert mw.tool({"action": "window", "days": "1e999"}).startswith("DONE")


# --- the window's search / load plumbing --------------------------------------------------------------------------

def test_debouncer_runs_only_the_last_keystroke():
    import threading
    ran, done = [], threading.Event()
    box = {}

    def run(text, token):
        ran.append((text, box["d"].is_current(token)))
        done.set()
    box["d"] = d = nw.Debouncer(run, delay=0.05)
    for text in ("p", "pr", "pri", "pric"):
        d.submit(text)
    assert done.wait(2)
    done.clear()
    assert not done.wait(0.2)
    assert ran == [("pric", True)]


def test_debouncer_cancel_and_stale_token():
    import threading
    import time
    ran = []
    d = nw.Debouncer(lambda text, token: ran.append(text), delay=0.05)
    d.submit("x")
    d.cancel()
    time.sleep(0.2)
    assert ran == []
    token = d.submit("a")
    d.submit("b")
    assert not d.is_current(token)
    threading.Event().wait(0.2)
    assert ran == ["b"]


def test_debouncer_survives_a_failing_search():
    import threading
    import time
    ok = threading.Event()

    def run(text, token):
        if text == "boom":
            raise RuntimeError("x")
        ok.set()
    d = nw.Debouncer(run, delay=0.02)
    d.submit("boom")
    time.sleep(0.15)
    d.submit("fine")
    assert ok.wait(2)


def test_loading_flag_is_cleared_when_delivery_or_load_fails():
    got = []
    t = nw.load_in_background(lambda: [1], lambda rows: got.append(rows), lambda: got.append("reset"))
    t.join(2)
    assert got == [[1]]

    def boom():
        raise OSError("disk")
    got.clear()
    nw.load_in_background(boom, lambda rows: got.append(rows), lambda: got.append("reset")).join(2)
    assert got == [[]]                                                   # a failed load still delivers (empty)

    def bad_deliver(rows):
        raise RuntimeError("no main thread")
    got.clear()
    nw.load_in_background(lambda: [1], bad_deliver, lambda: got.append("reset")).join(2)
    assert got == ["reset"]


# --- the window's view-model -------------------------------------------------------------------------------------

def row(day, title, time="10:00", kind="meeting", path=None):
    d = dt.date.fromisoformat(day)
    return nw.Row(key=f"{day} {title}", title=title, day=d, time=time, kind=kind, path=path or nw.Path("/nonexistent"))


@pytest.mark.parametrize("day,label", [
    ("2026-12-05", "Today"), ("2026-12-04", "Yesterday"), ("2026-12-03", "This week"), ("2026-11-30", "This week"),
    ("2026-11-29", "Earlier"), ("2026-11-20", "Earlier")])
def test_group_of_with_an_injected_today(day, label):
    # 2026-12-05 is a Saturday: this week began on Monday 2026-11-30
    assert nw.group_of(dt.date.fromisoformat(day), dt.date(2026, 12, 5)) == label


def test_group_of_early_in_the_week_and_month():
    monday = dt.date(2026, 12, 7)
    assert nw.group_of(dt.date(2026, 12, 6), monday) == "Yesterday"
    assert nw.group_of(dt.date(2026, 12, 5), monday) == "Earlier this month"      # last week's Saturday
    assert nw.group_of(dt.date(2026, 11, 30), monday) == "Earlier"
    assert nw.group_of(None, monday) == "Earlier"


def test_sections_window_and_older():
    thursday = dt.datetime(2026, 12, 10, 15, 0)             # this week began on Monday 7 December
    rows = [row("2026-12-10", "A"), row("2026-12-10", "B", "09:00"), row("2026-12-09", "C"), row("2026-12-08", "D"),
            row("2026-12-03", "E"), row("2026-11-20", "F"), row("2026-11-05", "G"), row("2026-10-01", "H")]
    found, older = nw.sections(rows, thursday, 30)
    assert [(g, [r.title for r in rs]) for g, rs in found] == [
        ("Today", ["A", "B"]), ("Yesterday", ["C"]), ("This week", ["D"]), ("Earlier this month", ["E"]),
        ("Earlier", ["F"])]
    assert older == 2                                                             # G (35 days) and H
    found15, older15 = nw.sections(rows, thursday, 15)
    assert [r.title for _g, rs in found15 for r in rs] == ["A", "B", "C", "D", "E"] and older15 == 3
    shown, _ = nw.sections(rows, thursday, 15, show_older=True)
    assert shown[-1][0] == "Older" and [r.title for r in shown[-1][1]] == ["F", "G", "H"]


def test_the_window_edge_is_days_back_inclusive():
    rows = [row("2026-11-21", "Edge"), row("2026-11-20", "Past")]
    found, older = nw.sections(rows, NOW, 15)
    assert [r.title for _g, rs in found for r in rs] == ["Edge"] and older == 1


def model_for(world, **kw):
    sample = [
        make_meeting(world, "2026-12-05 10.00", "Weekly sync", notes="# Weekly sync\n## Summary\nPricing review\n",
                     transcript="# t\n[0:05] **You:** hello pricing", audio=("others.m4a",),
                     items=[{"id": "i1", "n": 1, "text": "send plan", "owner": "You", "due": "2026-12-12",
                             "target": "linear", "status": "done", "receipt": "LIN-231 created"},
                            {"id": "i2", "n": 2, "text": "ping legal", "owner": "Alex", "status": "failed",
                             "error": "no access", "target": "email"}]),
        make_meeting(world, "2026-12-04 15.30", "Acme demo", notes="# Acme demo\n## Summary\nBudget talk\n"),
        make_meeting(world, "2026-10-01 09.00", "Ancient", notes="# Ancient\n"),
    ]
    assert sample
    day = world["tmp"] / "Minutes"
    day.mkdir()
    (day / "2026-12-05.md").write_text("# Minutes - Saturday\n\n## Asked of Mint\n- 09:10 remind me about pricing\n")
    meetings = _real("meetings", "mint.tools.meetings")
    lister = lambda limit: [  # noqa: E731
        {"name": f.name, "title": json.loads((f / "meta.json").read_text())["title"], "folder": str(f),
         "started": json.loads((f / "meta.json").read_text())["started"], "seconds": 1800, "status": "done"}
        for f in sorted(world["meetings"].iterdir(), reverse=True)]
    assert meetings
    rows = nw.load_rows(lister, [dt.date(2026, 12, 5)], day)
    return nw.NotesModel(rows, NOW, 30, **kw)


def test_view_model_lists_groups_and_counts(world):
    m = model_for(world)
    found, older = m.sections()
    assert [(g, [r.title for r in rs]) for g, rs in found] == [
        ("Today", ["Weekly sync", "Minutes - Sat 5 Dec"]), ("Yesterday", ["Acme demo"])]
    assert older == 1 and m.summary() == "3 in the last 30 days · 1 older"
    m.show_older = True
    assert m.sections()[0][-1][0] == "Older" and m.summary() == "4 in the last 30 days"


def test_view_model_tabs_and_content(world):
    m = model_for(world)
    m.select_first()
    assert m.current().title == "Weekly sync" and m.heading() == "Weekly sync"
    assert "Pricing review" in m.markdown() and not m.markdown().startswith("# ")
    m.set_tab("transcript")
    assert "hello pricing" in m.markdown()
    m.set_tab("items")
    text = m.markdown()
    assert "- [x]" in text and "send plan" in text and "LIN-231 created" in text and "to linear" in text
    assert "failed" in text and "no access" in text and "ping legal" in text
    assert m.buttons() == {"editor": True, "audio": True, "review": True, "delete": True}
    m.select("minutes-2026-12-05")
    assert m.tab == "notes" and "remind me about pricing" in m.markdown()
    assert [t[2] for t in m.tabs()] == [True, False, False]
    assert m.tabs_visible() is False                  # no dead Transcript / Action items tabs on a day's minutes
    assert m.buttons() == {"editor": True, "audio": False, "review": False, "delete": False}
    m.select("2026-12-04 15.30 Acme demo")
    assert m.tabs_visible() is True
    assert m.buttons()["audio"] is False and m.buttons()["review"] is False
    m.set_tab("items")
    assert m.markdown() == "No action items were found for this meeting."


def test_view_model_search_uses_the_finder_and_the_minutes_text(world):
    seen = []
    m = model_for(world, finder=lambda q: seen.append(q) or [{"folder": str(world["meetings"] / "2026-12-04 15.30 Acme demo")}])
    m.search("budget")
    assert seen == ["budget"]
    assert [r.title for r in m.visible()] == ["Acme demo"]
    m.search("pricing")                      # the finder says Acme; the minutes text mentions pricing
    assert [r.title for r in m.visible()] == ["Acme demo", "Minutes - Sat 5 Dec"]
    m.search("")
    assert len(m.visible()) == 4
    m.show_older = False
    m.finder = lambda q: ["2026-10-01 09.00 Ancient"]
    m.search("old")
    assert [g for g, _r in m.sections()[0]] == [] and m.sections()[1] == 1       # older hits wait behind Older…


def test_resolve_open_by_query_and_date(world):
    m = model_for(world, finder=lambda q: [{"folder": str(world["meetings"] / "2026-12-04 15.30 Acme demo")}]
                  if "acme" in q else [])
    assert nw.resolve_open(m, "acme") == "Acme demo" and m.selected.endswith("Acme demo")
    assert nw.resolve_open(m, "zzz") is False and m.query == ""
    assert nw.resolve_open(m, None, "2026-12-04") == "Acme demo"
    assert nw.resolve_open(m, None, "2026-10-01") == "Ancient" and m.show_older
    assert nw.resolve_open(m, None, "2026-09-09") is False
    assert nw.resolve_open(m) == "" and m.selected.startswith("2026-12-05")


def test_delete_goes_to_the_trash_with_checks(world):
    m = model_for(world)
    target = m.row("2026-12-04 15.30 Acme demo")
    moved = []
    assert nw.delete_meeting(target, lambda p: moved.append(p) or True, world["meetings"]).startswith("DONE")
    assert moved == [target.path]
    assert nw.delete_meeting(target, lambda p: False, world["meetings"]).startswith("FAILED")
    assert nw.delete_meeting(m.row("minutes-2026-12-05"), lambda p: True, world["meetings"]).startswith("NOT DONE")
    assert nw.delete_meeting(None, lambda p: True, world["meetings"]).startswith("NOT DONE")
    outside = nw.Row(key="x", title="x", day=None, path=world["tmp"])
    assert nw.delete_meeting(outside, lambda p: moved.append(p) or True, world["meetings"]).startswith("NOT DONE")
    busy = nw.Row(key="b", title="b", day=None, path=target.path, status="recording")
    assert nw.delete_meeting(busy, lambda p: True, world["meetings"]).startswith("NOT DONE")
    assert len(moved) == 1


def test_page_html_is_the_safe_answer_page():
    page = nw.page_html("Weekly <sync>", "## Hi\n- [ ] **You** - <script>alert(1)</script>")
    assert "default-src 'none'" in page and "<script>" not in page and "Weekly &lt;sync&gt;" in page


# --- the notes tool ----------------------------------------------------------------------------------------------

def test_notes_tool_window_action(world):
    assert "last 30 days" in mw.tool({"action": "window"})
    assert mw.tool({"action": "window", "days": 15}).startswith("DONE")
    assert world["values"]["meeting_window_days"] == 15 and "last 15 days" in mw.tool({"action": "window"})
    assert mw.tool({"action": "window", "days": "30"}).startswith("DONE")
    assert world["values"]["meeting_window_days"] == 30


def test_notes_tool_open_reports_what_the_window_found(world, monkeypatch):
    seen = []
    monkeypatch.setattr(nw, "open_notes", lambda q=None, d=None: seen.append((q, d)) or "Acme demo")
    assert mw.tool({"action": "open", "query": "acme"}) == "DONE: opened Notes matching 'acme' (showing Acme demo)."
    assert mw.tool({"action": "open"}).startswith("DONE: opened Notes")
    monkeypatch.setattr(nw, "open_notes", lambda q=None, d=None: False)
    assert mw.tool({"action": "open", "query": "zzz"}).startswith("NOT DONE: no notes matching 'zzz'")

    def boom(q=None, d=None):
        raise RuntimeError("no display")
    monkeypatch.setattr(nw, "open_notes", boom)
    assert mw.tool({"action": "open"}).startswith("FAILED")
    assert seen[0] == ("acme", None)


def test_notes_tool_minutes_and_take_minutes(world, monkeypatch):
    sample_day(world)
    monkeypatch.setattr(nw, "open_notes", lambda q=None, d=None: "")
    text = mw.tool({"action": "minutes", "date": "2026-12-05"})
    assert text.startswith("DONE: minutes for 2026-12-05") and "Weekly sync" in text
    assert mw.tool({"action": "minutes", "date": "2020-01-01"}).startswith("NOT DONE")
    assert mw.tool({"action": "minutes", "date": "tomorrowish"}).startswith("NOT DONE")
    monkeypatch.setattr(minutes, "take_minutes", lambda mode, title: f"{mode}:{title}")
    assert mw.tool({"action": "take_minutes", "mode": "stop"}) == "stop:"
    assert mw.tool({"action": "take_minutes", "title": "board"}) == "start:board"


# --- audit round: a reload asked for during a load is queued; deleted meetings never come back ------------------

def test_reload_during_a_load_is_queued_not_dropped():
    g = nw.ReloadGate()
    assert g.request() is True
    assert g.request() is False                      # asked while loading
    rows, again = g.finish([row("2026-12-05", "A")])
    assert again is True and len(rows) == 1
    assert g.request() is True                       # and a fresh one can start
    assert g.finish([])[1] is False


def test_rows_deleted_since_the_load_started_are_dropped():
    keep, gone = row("2026-12-05", "keep", path=nw.Path("/m/keep")), row("2026-12-05", "gone", path=nw.Path("/m/gone"))
    g = nw.ReloadGate()
    g.request()                                      # load A starts and has already read both folders
    g.deleted(gone.path)
    g.request()                                      # the delete asked for a reload
    rows, again = g.finish([keep, gone])
    assert rows == [keep] and again is True


def test_a_later_load_is_not_filtered_by_old_deletes():
    r = row("2026-12-05", "back", path=nw.Path("/m/back"))
    g = nw.ReloadGate()
    g.request()
    g.deleted(r.path)
    g.finish([r])
    g.request()                                      # restored from the Trash, then a fresh load
    assert g.finish([r])[0] == [r]


def test_reset_clears_loading_after_a_failed_delivery():
    g = nw.ReloadGate()
    g.request()
    g.reset()
    assert g.request() is True


def test_outcomes_are_cut_at_a_word_with_an_ellipsis_not_mid_word():
    text = "What exactly are you hoping to find in the pricing sheet before Friday's call with Acme about the renewal terms"
    got = minutes.cut(text, 60)
    assert got.endswith("…") and len(got) <= 60 and not got[:-1].endswith("are y") and text.startswith(got[:-1].rstrip())
    assert got == minutes.cut(got, 60) or len(minutes.cut(got, 60)) <= 60
    assert minutes.cut("short one", 60) == "short one"
    assert minutes.cut("x" * 500, 40) == "x" * 39 + "…"            # no space to cut at: a hard cut, still marked
    assert minutes.OUTCOME_MAX > 110 and minutes.REQUEST_MAX > 200


def test_outcome_stopped_by_the_user_and_questions_are_not_recorded_as_results():
    mint = lambda text: {"role": "mint", "text": text}  # noqa: E731
    assert minutes._outcome([mint("Stopped.")]) == "stopped by you"
    assert minutes._outcome([mint("Stopped")]) == "stopped by you"
    assert minutes._outcome([mint("What exactly are you hoping to send?")]) == "asked a question"
    assert minutes._outcome([mint("Sent it to Alex.")]) == "Sent it to Alex."
    assert minutes._outcome([mint("FAILED: no mail account is connected")]) == "failed: no mail account is connected"
    long = "I opened the pricing sheet and compared every plan with last quarter and wrote the summary " * 4
    out = minutes._outcome([mint(long)])
    assert out.endswith("…") and len(out) <= minutes.OUTCOME_MAX


def test_a_long_request_is_kept_whole_up_to_the_new_limit(world):
    long = "remind me to " + "call the people at Acme about the renewal terms and the pricing " * 3
    write_history(world, [("2026-12-05 09:10", "user", long.strip()), ("2026-12-05 09:10", "mint", "Done, noted.")])
    got = minutes.requests_of(dt.date(2026, 12, 5))
    assert got[0]["text"] == " ".join(long.split()) or got[0]["text"].endswith("…")
    assert len(got[0]["text"]) > 200


# --- the live transcript in the Notes window ---------------------------------------------------------------------

REAL_ACTIVE_NAMES = nw.active_names
REAL_RECORDING_NAME = getattr(nw, "recording_name", None)
ACTIVE = set()           # folder names the (faked) recorder is working on right now
LIVE_ON = [True]


@pytest.fixture(autouse=True)
def _live_env(monkeypatch):
    ACTIVE.clear()
    LIVE_ON[:] = [True]
    monkeypatch.setattr(nw, "active_names", lambda: set(ACTIVE), raising=False)
    monkeypatch.setattr(nw, "live_on", lambda: LIVE_ON[0], raising=False)


def live_world(world, status="recording", transcript="", lines=("Hello there.",), active=True):
    from mint.tools import meeting_live_log as ll
    folder = make_meeting(world, "2026-12-05 14.00", "Acme call", status=status, transcript=transcript)
    if active:
        ACTIVE.add(folder.name)
    for i, text in enumerate(lines):
        ll.append(folder, "Them" if i % 2 == 0 else "You", i * 20.0, text)
    listing = [{"name": folder.name, "title": "Acme call", "folder": str(folder), "started": "2026-12-05T14:00:00",
                "seconds": 0, "status": status}]
    model = nw.NotesModel(nw.load_rows(lambda limit: listing, [], world["tmp"]), NOW, 30)
    return model, folder


def test_a_recording_meeting_opens_on_the_live_transcript_marked_rough(world):
    model, _f = live_world(world)
    model.select_first()
    assert model.tab == "transcript" and model.live_showing()
    text = model.markdown()
    assert text.startswith("> Live, rough - the full transcript comes after the call.") and "Hello there." in text


def test_live_poll_returns_text_only_when_something_changed(world):
    from mint.tools import meeting_live_log as ll
    model, folder = live_world(world)
    model.select_first()
    assert "Hello there." in model.live_poll()
    assert model.live_poll() is None                       # nothing new: no redraw
    ll.append(folder, "You", 70.0, "Second line.")
    assert "Second line." in model.live_poll() and model.live_poll() is None
    model.live_reset()
    assert model.live_poll() is not None                   # a fresh page always gets its first paint


def test_live_poll_follows_the_meeting_status_and_the_final_transcript(world):
    model, folder = live_world(world)
    model.select_first()
    model.live_poll()
    (folder / "meta.json").write_text(json.dumps({"title": "Acme call", "status": "transcribing"}))
    text = model.live_poll()
    assert "being written" in text and "comes after the call" not in text
    (folder / "transcript.md").write_text("# t\n[0:05] **You:** the real words")
    assert not model.live_showing() and model.live_poll() is None
    assert "the real words" in model.markdown() and "Live" not in model.markdown()


def test_a_finished_meeting_with_a_transcript_never_shows_live_text(world):
    model, _f = live_world(world, status="done", transcript="# t\nfull transcript")
    model.select_first()
    model.set_tab("transcript")
    assert not model.live_showing() and model.markdown() == "full transcript" and model.live_poll() is None


def test_other_meetings_and_tabs_have_no_live_refresh(world):
    model = model_for(world)
    model.select_first()
    assert not model.live_showing() and model.live_poll() is None
    model2, _f = live_world(world)
    model2.select_first()
    model2.set_tab("notes")
    assert not model2.live_showing() and model2.live_poll() is None     # nothing to refresh on the Notes tab


def test_before_the_first_words_the_page_says_so(world):
    from mint.tools import meeting_live_log as ll
    model, folder = live_world(world, lines=())
    assert not ll.exists(folder)
    model.select_first()
    assert model.tab == "transcript" and model.live_showing()
    assert "Words appear here" in model.markdown() and "Live, rough" in model.markdown()
    ll.append(folder, "Them", 1, "First words.")
    assert "First words." in model.live_poll()


def test_the_live_script_swaps_the_text_and_keeps_the_readers_place():
    js = nw.live_script("> Live, rough\n\n**You** `0:05`  hi </script> \"quoted\"", force=False)
    assert "scrollTo" in js and "<48" in js.replace(" ", "") and js.rstrip().endswith(",false)")
    assert "&lt;/script&gt;" in js and nw.live_script("x", force=True).rstrip().endswith(",true)")
    assert nw.live_script("", False).count("(function(h,force)") == 1


def test_the_live_tool_needs_a_recording_and_the_pref(world, monkeypatch):
    meetings = _real("meetings", "mint.tools.meetings")
    monkeypatch.setattr(nw, "recording_name", lambda: None)
    assert mw.tool({"action": "live"}).startswith("NOT DONE: no call is being recorded")
    monkeypatch.setattr(nw, "recording_name", lambda: "2026-12-05 14.00 Acme call")
    world["values"]["meeting_live"] = False
    assert "switched off" in mw.tool({"action": "live"})
    world["values"]["meeting_live"] = True
    seen = []
    monkeypatch.setattr(nw, "open_notes", lambda q=None, d=None, key=None: seen.append(key) or "Acme call")
    text = mw.tool({"action": "live"})
    assert text.startswith("DONE") and "live transcript" in text and "rough" in text
    assert seen == ["2026-12-05 14.00 Acme call"]               # it asked for THAT meeting, not "the newest"
    monkeypatch.setattr(nw, "open_notes", lambda q=None, d=None, key=None: False)
    assert mw.tool({"action": "live"}).startswith("NOT DONE")   # not selected: not reported as done
    assert meetings


@pytest.mark.parametrize("status", ["failed", "partial", "done", "unknown", "stopping"])
def test_a_finished_meeting_without_a_transcript_does_not_show_live_text_or_run_a_timer(world, status):
    model, _f = live_world(world, status=status, active=False)
    model.select_first()
    model.set_tab("transcript")
    assert not model.live_showing() and model.live_poll() is None
    assert model.markdown() == "There is no transcript for this meeting."


def test_an_interrupted_recording_is_not_live_even_though_meta_says_recording(world):
    model, _f = live_world(world, status="recording", active=False)      # the recorder is not on this folder
    model.select_first()
    assert model.tab == "notes" and not model.live_recording() and not model.live_showing()
    assert "No notes yet" in model.markdown()
    model.set_tab("transcript")
    assert not model.live_showing() and model.live_poll() is None


def test_a_stale_transcribing_status_with_no_notes_worker_is_not_live(world):
    model, _f = live_world(world, status="transcribing", active=False)
    model.select_first()
    model.set_tab("transcript")
    assert not model.live_showing()


def test_live_text_switched_off_means_no_forced_tab_and_no_waiting_text(world):
    LIVE_ON[0] = False
    model, folder = live_world(world, lines=())
    (folder / "you.wav").write_bytes(b"RIFF")
    model.select_first()
    assert model.tab == "notes" and not model.live_showing()
    model.set_tab("transcript")
    assert "Words appear here" not in model.markdown() and not model.live_showing()


def test_the_first_paint_is_resent_until_the_page_confirms_it(world):
    model, _f = live_world(world)
    model.select_first()
    assert model.live_poll() is not None and model.live_first
    model.live_ack(False)                                  # the page had not loaded: nothing was drawn
    assert model.live_first and model.live_poll() is not None
    model.live_ack(True)
    assert not model.live_first and model.live_poll() is None


def test_the_script_reports_whether_it_found_the_page():
    js = nw.live_script("hi", True)
    assert "return false" in js and "return true" in js


def fake_recorder(monkeypatch, folder, **rec):
    meetings = _real("meetings", "mint.tools.meetings")
    monkeypatch.setattr(meetings, "lite_owns", lambda: False)
    monkeypatch.setattr(meetings, "_rec", {"folder": folder, "proc": None, **rec})
    monkeypatch.setattr(meetings, "_processing", {})


def test_a_recording_that_is_being_stopped_still_counts_as_active(world, monkeypatch):
    folder = world["meetings"] / "2026-12-05 14.00 Acme call"
    fake_recorder(monkeypatch, folder, stopping=True)               # is_recording() is False now
    assert REAL_ACTIVE_NAMES() == {folder.name}
    assert REAL_RECORDING_NAME() == folder.name
    fake_recorder(monkeypatch, folder)                              # not recording, not stopping: gone
    assert REAL_ACTIVE_NAMES() == set()


def test_a_moment_without_the_folder_does_not_tear_the_live_page_down(world):
    model, folder = live_world(world)
    now = [100.0]
    model.clock = lambda: now[0]
    model.select_first()
    assert model.live_mode() == "recording"
    ACTIVE.clear()                                    # the stop window: neither recording nor processing yet
    now[0] += 5
    assert model.live_mode() == "recording" and model.live_showing()
    ACTIVE.add(folder.name)
    (folder / "meta.json").write_text(json.dumps({"title": "Acme call", "status": "transcribing"}))
    model.live_poll()
    assert model.live_mode() == "after"               # and the "being written" view does appear
    ACTIVE.clear()
    now[0] += 3600                                    # a real, lasting loss (a crash): the page does go back
    assert model.live_mode() == "" and not model.live_showing()


def test_open_notes_can_select_a_given_meeting(world):
    model = model_for(world)
    assert nw.resolve_open(model, None, None, key="2026-12-04 15.30 Acme demo") == "Acme demo"
    assert model.selected == "2026-12-04 15.30 Acme demo"
    model.select_first()
    first = model.selected
    assert nw.resolve_open(model, None, None, key="no such meeting") is False and model.selected == first


def test_a_live_meeting_picked_by_key_opens_on_its_live_tab(world):
    model, folder = live_world(world)
    model.select("something else")
    assert nw.resolve_open(model, None, None, key=folder.name) == "Acme call"
    assert model.tab == "transcript" and model.live_showing()


def test_an_ack_from_the_previous_page_does_not_count_for_the_new_one(world):
    model, _f = live_world(world)
    model.select_first()
    model.live_poll()
    old_page = model.live_gen
    model.live_reset()                                # the page was reloaded meanwhile
    model.live_poll()
    model.live_ack(True, old_page)                    # the late answer of the old page
    assert model.live_first
    model.live_ack(True, model.live_gen)
    assert not model.live_first


@pytest.fixture(autouse=True)
def _private_ask_index(tmp_path, monkeypatch):
    """Deleting a meeting also forgets it in the "ask my meetings" index: that index lives in a tmp folder here."""
    from mint.tools import meeting_context
    monkeypatch.setattr(meeting_context, "support_dir", lambda: tmp_path / "ask-support")


def test_ask_and_the_live_view_work_together(world):
    """A recording meeting shows its live words; an answer replaces the page (and the refresh stops); picking the
    meeting (or a tab) returns to its live view; a marked source line never touches the live page."""
    model, folder = live_world(world)
    model.select(folder.name)
    assert model.live_showing() and "Hello there." in model.markdown()
    token = model.begin_ask()
    assert model.finish_ask(token, {"ok": True, "answer": "It moved.", "citations": []})
    assert model.heading() == "Answer" and not model.live_showing()
    assert model.live_poll() is None                          # the refresh has nothing to draw on an answer page
    assert not any(model.buttons().values())
    gen = model.live_gen
    model.select(folder.name)                                 # pick the meeting: the answer goes, live state restarts
    assert model.answer is None and model.live_gen > gen and model.live_first
    assert model.live_showing() and "Hello there." in model.markdown()
    assert model.live_poll() is not None
    # a source line in a meeting with no transcript yet: no mark, the live view stays
    model.focus = (3, "transcript")
    assert nw.MARK not in model.markdown() and "Hello there." in model.markdown()
    # a tab click while an answer is up also brings the live page back with a fresh first paint
    model.finish_ask(model.begin_ask(), {"ok": True, "answer": "x", "citations": []})
    gen = model.live_gen
    model.set_tab("transcript")
    assert model.answer is None and model.live_gen > gen and model.live_showing()


def test_open_notes_takes_both_the_live_key_and_the_ask_source(world, monkeypatch):
    model, folder = live_world(world)
    assert nw.resolve_open(model, key=folder.name) == model.heading()
    assert model.selected == folder.name and model.tab == "transcript"
    import inspect
    params = inspect.signature(nw.open_notes).parameters
    assert {"query", "date", "key", "folder", "line", "kind"} <= set(params)


# --- audit of the rebased window: each of these failed before the fix -------------------------------------------

def _two_days(world):
    a = make_meeting(world, "2026-12-05 14.00", "Acme call", status="done", transcript="# T\n\n[0:01] **Sam:** one\n\n[0:02] **Sam:** two\n\n[0:03] **Sam:** three\n\n[0:04] **Sam:** four\n")
    b = make_meeting(world, "2026-12-04 10.00", "Other call", status="done", transcript="# T\n\n[0:01] **Alex:** a\n\n[0:02] **Alex:** b\n\n[0:03] **Alex:** c\n\n[0:04] **Alex:** d\n")
    listing = [{"name": f.name, "title": t, "folder": str(f), "started": s, "seconds": 0, "status": "done"}
               for f, t, s in ((a, "Acme call", "2026-12-05T14:00:00"), (b, "Other call", "2026-12-04T10:00:00"))]
    return nw.NotesModel(nw.load_rows(lambda limit: listing, [], world["tmp"]), NOW, 30), a, b


def test_opening_a_day_drops_a_source_mark_and_an_answer(world):
    model, a, b = _two_days(world)
    assert model.show_source(a, 4, "transcript") and model.focus == (4, "transcript")
    nw.resolve_open(model, date="2026-12-04")
    assert model.selected == b.name and model.focus is None and nw.MARK not in model.markdown()
    model.finish_ask(model.begin_ask(), {"ok": True, "answer": "x", "citations": []})
    nw.resolve_open(model, date="2026-12-05")
    assert model.answer is None and model.selected == a.name
    model.finish_ask(model.begin_ask(), {"ok": True, "answer": "x", "citations": []})
    nw.resolve_open(model, query="Other", date="2026-12-04")
    assert model.answer is None


def test_a_search_landing_after_ask_keeps_the_answer(world):
    model, a, b = _two_days(world)
    model.select(a.name)
    token = model.begin_ask()
    model.search_landed("zzz", set())                      # a debounced search arrives: the list empties
    assert model.finish_ask(token, {"ok": True, "answer": "kept", "citations": []})
    assert model.answer is not None
    model.search_landed("Other", {b.key if hasattr(b, "key") else b.name})
    assert model.answer is not None
    model.select(a.name)
    model.search_landed("zzz", set())                      # without an answer the selection still follows the list
    assert model.selected is None


def test_no_table_row_is_highlighted_while_an_answer_shows(world):
    model, a, _b = _two_days(world)
    model.select(a.name)
    assert model.highlighted() == a.name
    model.finish_ask(model.begin_ask(), {"ok": True, "answer": "x", "citations": []})
    assert model.highlighted() is None


def test_the_mark_scroll_is_for_a_page_with_a_mark(world):
    model, a, _b = _two_days(world)
    assert model.show_source(a, 5, "transcript") and model.marked()


def test_the_mark_scroll_is_not_scheduled_on_the_live_view(world):
    live, folder = live_world(world)
    live.select(folder.name)
    live.focus = (3, "transcript")                          # a stale focus on a live page
    assert nw.MARK not in live.markdown() and not live.marked()


def test_a_bad_line_number_is_ignored(world, monkeypatch):
    model, a, _b = _two_days(world)
    assert model.show_source(a, "abc", "transcript") and model.focus is None
    from PyObjCTools import AppHelper
    monkeypatch.setattr(AppHelper, "callAfter", lambda *a, **k: None)
    monkeypatch.setattr(nw, "load_rows", lambda *a, **k: model.rows)
    assert nw.open_notes(folder=str(a), line="abc") not in (False, None)
    assert nw.open_notes(folder=str(a), line=None) is not False


# --- second audit of the window: each of these failed before the fix --------------------------------------------

def test_the_mark_goes_after_the_markdown_prefix_and_keeps_lists_whole(world):
    import re
    md = "# Title\n\n- one\n- two\n- three\n\n1. a\n2. b\n\n> quote\n\n## Head\n"
    rows = md.split("\n")
    for number, expect in ((3, f"- {nw.MARK}one"), (4, f"- {nw.MARK}two"), (7, f"1. {nw.MARK}a"),
                           (10, f"> {nw.MARK}quote"), (12, f"## {nw.MARK}Head")):
        marked = nw.mark_line(md, number)
        assert marked.split("\n")[number - 1] == expect
        assert len(marked.split("\n")) == len(rows)
    html = nw.page_html("T", nw.mark_line(md, 4))
    assert len(re.findall(r"<ul", html)) == 1
    assert re.search(r"<li>[^<]*" + nw.MARK.strip() + r"[^<]*two", html)
    assert nw.mark_line("[0:03] **Sam:** hi", 1) == nw.MARK + "[0:03] **Sam:** hi"


def test_a_tab_click_after_a_search_does_not_show_a_meeting_the_list_dropped(world):
    model, a, b = _two_days(world)
    model.select(a.name)
    model.finish_ask(model.begin_ask(), {"ok": True, "answer": "x", "citations": []})
    model.search_landed("Other", {b.name})                 # the list now shows only the other meeting
    model.set_tab("transcript")
    assert model.answer is None and model.selected == b.name
    model.select(a.name)
    model.finish_ask(model.begin_ask(), {"ok": True, "answer": "x", "citations": []})
    model.search_landed("zzz", set())                      # nothing is listed
    model.set_tab("notes")
    assert model.selected is None and not any(model.buttons().values())


def test_an_odd_citation_does_not_stop_the_answer_from_showing(world):
    good = {"n": 2, "folder": "/m/x", "title": "Plan", "date": "2026-12-01", "kind": "transcript", "line": 3,
            "stamp": "0:03", "quote": "q"}
    text = nw.answer_markdown({"ok": True, "answer": "It moved [2].", "citations": [{"n": 1}, good]})
    assert "It moved [2]." in text and "Plan" in text


def test_a_search_typed_before_an_open_is_stale():
    assert nw.search_is_stale("old words", "") and not nw.search_is_stale("same", "same")


def test_a_huge_line_number_is_ignored(world, monkeypatch):
    model, a, _b = _two_days(world)
    assert model.show_source(a, float("inf"), "transcript") and model.focus is None
    from PyObjCTools import AppHelper
    monkeypatch.setattr(AppHelper, "callAfter", lambda *a, **k: None)
    monkeypatch.setattr(nw, "load_rows", lambda *a, **k: model.rows)
    assert nw.open_notes(folder=str(a), line=float("inf")) not in (False, None)


def _open_and_close_notes(monkeypatch, meanwhile=lambda window: None):
    """Weak references to a Notes window, its page and its delegate, after it was opened, used and closed."""
    import weakref

    import objc
    with objc.autorelease_pool():
        window = nw._state["window"] = nw._make_window()
        window._loaded([])
        assert window.win.delegate() is window.target
        gone = [weakref.ref(window), objc.WeakRef(window.win), objc.WeakRef(window.web)]
        meanwhile(window)
        window.win.close()
        assert nw._state["window"] is None
        late = window._loaded, window._searched, window._answered, window.live_sync
        monkeypatch.setattr(window.model, "live_showing", lambda: True)
        late[0]([])                                              # what was still running ends after the close
        late[1]("acme", [])
        late[2](1, {"ok": True, "citations": []})
        window.render_page()
        assert window._live_timer is None
        del window, late
        monkeypatch.undo()
    return gone


def test_the_notes_window_opens_again_and_a_closed_one_is_gone(world):
    """Dec 2026: its delegate class was defined anew for each window, which Objective-C refuses. And each closed window
    held on to its web page, a process of its own."""
    import gc

    import AppKit
    from PyObjCTools import AppHelper  # noqa: F401 - (loaded before the windows are counted)
    before = sum(str(w.title()) == "Notes" for w in AppKit.NSApplication.sharedApplication().windows())
    gc.collect()
    gc.disable()                                                 # gone at once, not when Python next cleans up
    try:
        for _ in range(3):
            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(nw, "load_rows", lambda *a, **k: [])
                window, win, web = _open_and_close_notes(patch)
            assert window() is None and win() is None and web() is None
    finally:
        gc.enable()
    assert sum(str(w.title()) == "Notes" for w in AppKit.NSApplication.sharedApplication().windows()) == before
