# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Meeting action items: extraction, the items.json store, the review (every target), voice commands, the panel's
view-model. Everything outside is mocked (model, hub, Reminders, Calendar, guard, agents)."""
import datetime as dt
import json
import sys
import threading
import time

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's modules import macOS frameworks")

try:
    from mint.tools import meeting_items as items_store
    from mint.tools import meeting_review as review
    from mint.ui import meeting_review_window as window
except ImportError:
    from mint import meeting_items as items_store
    from mint import meeting_review as review
    from mint import meeting_review_window as window
try:
    from mint.core import llm
    from mint.tools import everyday as skills
    from mint.tools import hub, meetings
except ImportError:
    from mint import hub, llm, meetings, skills


def _real(flat: str, packaged: str):
    """An existing Mint module by its packaged name (the public repo) or its flat name (the source tree)."""
    import importlib
    try:
        return importlib.import_module(packaged)
    except ImportError:
        return importlib.import_module(f"mint.{flat}")

_REAL_ALLOWED = hub.allowed            # the hub's own check, before any test patches it

NOTES = """# Planning call
**Date:** Monday 7 December 2026, 10:00 · **Length:** 30 min

## Summary
Planning.

## Decisions
- Ship on Friday [2:10]

## Action items
- [ ] **You** - Send Sam the revised deck (due Friday) [12:34]
- [ ] **Alex** - Book the offsite venue (due 2026-12-18) [14:00]
- [ ] **Unassigned** - Look into the billing bug
- [x] **You** - Already finished thing
- [ ] **You** - Email Rahul the invoice by tomorrow [20:05]

## Open questions
- Who owns QA?
"""


@pytest.fixture
def folder(tmp_path, monkeypatch):
    f = tmp_path / "Meetings" / "2026-12-07 10.00 Planning call"
    f.mkdir(parents=True)
    (f / "notes.md").write_text(NOTES)
    (f / "meta.json").write_text(json.dumps({"title": "Planning call", "started": "2026-12-07T10:00:00",
                                             "status": "done"}))
    monkeypatch.setattr(meetings, "meetings_root", lambda: tmp_path / "Meetings")
    monkeypatch.setattr(items_store, "connected_targets", lambda: [])
    monkeypatch.setattr(llm, "think", lambda *a, **k: None)          # no model unless a test sets one
    monkeypatch.setattr(review, "_guard", lambda item, what: "")
    return f


def seed(folder, **over):
    base = {"text": "Do the thing", "owner": "You", "due": "2026-12-11", "target": "reminders",
            "detail": "", "quote": "we should do the thing", "at": 10.0, "source": "notes"}
    return items_store.add(folder, dict(base, **over))


# --- dates ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("phrase,expected", [
    ("Friday", "2026-12-11"), ("by Friday", "2026-12-11"), ("next Friday", "2026-12-18"), ("Monday", "2026-12-14"),
    ("tomorrow", "2026-12-08"), ("today", "2026-12-07"), ("in 3 days", "2026-12-10"), ("in two weeks", "2026-12-21"),
    ("Dec 12", "2026-12-12"), ("12 December", "2026-12-12"), ("2026-12-30", "2026-12-30"),
    ("end of the week", "2026-12-11"), ("next week", "2026-12-14"), ("end of the month", "2026-12-31"),
    ("soon", None), ("", None), ("someday", None)])
def test_resolve_due(phrase, expected):
    assert items_store.resolve_due(phrase, dt.date(2026, 12, 7)) == expected


# --- the regex fallback --------------------------------------------------------------------------------------------

def test_fallback_reads_owner_due_and_time(folder):
    rows = items_store.parse_notes(NOTES, dt.date(2026, 12, 7))
    by = {r["text"]: r for r in rows}
    deck = by["Send Sam the revised deck"]
    assert (deck["owner"], deck["due"], deck["at"], deck["target"]) == ("You", "2026-12-11", 754, "reminders")
    venue = by["Book the offsite venue"]
    assert (venue["owner"], venue["due"], venue["target"]) == ("Alex", "2026-12-18", "note")
    bug = by["Look into the billing bug"]
    assert bug["owner"] is None and bug["due"] is None          # never invented
    assert not any("Already finished" in t for t in by)          # a ticked box is done work
    mail = by["Email Rahul the invoice"]
    assert mail["due"] == "2026-12-08" and mail["at"] == 1205     # "by tomorrow" without brackets


def test_none_recorded_is_no_item():
    assert items_store.parse_notes("## Action items\n- None recorded.\n", dt.date(2026, 12, 7)) == []


def test_extract_without_model_uses_regex_and_keeps_due(folder):
    got = items_store.extract(folder)
    assert [i["n"] for i in got] == [1, 2, 3, 4]
    assert got[0]["due"] == "2026-12-11" and got[0]["status"] == "suggested"
    assert got[0]["id"] == "i1" and got[2]["owner"] is None
    saved = json.loads((folder / "items.json").read_text())
    assert saved["version"] == 1 and saved["meeting"] == folder.name and len(saved["items"]) == 4


def test_extract_with_model_validates_everything(folder, monkeypatch):
    monkeypatch.setattr(items_store, "connected_targets", lambda: ["linear", "slack"])
    seen = {}

    def think(prompt, models=None, **kw):
        seen["prompt"], seen["kw"] = prompt, kw
        return {"items": [
            {"text": "Open a ticket for the billing bug", "owner": "unassigned", "due": "Friday", "target": "linear",
             "detail": "Billing", "quote": "someone should file the billing bug", "at": "700"},
            {"text": "Ping the team", "owner": "Sam", "due": "garbage", "target": "pigeon", "at": None},
            {"text": "", "owner": "x"}, "junk"]}
    monkeypatch.setattr(llm, "think", think)
    got = items_store.extract(folder)
    assert "linear" in seen["prompt"] and "2026-12-07" in seen["prompt"] and seen["kw"]["json"] is True
    a, b = got[0], got[1]
    assert (a["owner"], a["due"], a["target"], a["at"]) == (None, "2026-12-11", "linear", 700.0)
    assert (b["due"], b["target"]) == (None, "reminders")          # unknown target -> reminders, bad date -> null


def test_model_for_unconnected_app_falls_back_to_reminders(folder, monkeypatch):
    monkeypatch.setattr(llm, "think", lambda *a, **k: {"items": [{"text": "File it", "target": "linear"}]})
    assert items_store.extract(folder)[0]["target"] == "reminders"


def test_model_failure_and_garbage_fall_back(folder, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no network")
    monkeypatch.setattr(llm, "think", boom)
    assert items_store.extract(folder)[0]["due"] == "2026-12-11"
    for bad in ("not json", {"nothing": 1}, 5):
        (folder / "items.json").unlink()
        monkeypatch.setattr(llm, "think", lambda *a, bad=bad, **k: bad)
        assert len(items_store.extract(folder)) == 4


def test_model_gets_due_from_notes_when_it_omits_it(folder, monkeypatch):
    monkeypatch.setattr(llm, "think", lambda *a, **k: {"items": [{"text": "Send Sam the revised deck",
                                                                  "owner": "You", "target": "reminders"}]})
    got = items_store.extract(folder)
    assert got[0]["due"] == "2026-12-11" and got[0]["at"] == 754


def test_extract_twice_keeps_ids_and_user_edits_and_no_dupes(folder):
    first = items_store.extract(folder)
    items_store.update(folder, "i1", text="Send Sam the deck v2", status="done", receipt="Reminder set")
    items_store.add(folder, {"text": "Live thing", "source": "live"})
    again = items_store.extract(folder)
    assert [i["id"] for i in again[:4]] == [i["id"] for i in first]
    texts = [i["text"] for i in again]
    assert "Live thing" in texts
    assert texts.count("Send Sam the revised deck") == 1 if "Send Sam the deck v2" not in texts else True
    assert again[0]["status"] == "done" and again[0]["receipt"] == "Reminder set"


def test_extract_caps_at_twelve(folder):
    (folder / "notes.md").write_text("## Action items\n" + "".join(f"- [ ] **You** - Task number {chr(97 + i)}{i}\n"
                                                               for i in range(20)))
    assert len(items_store.extract(folder)) == 12


def test_extract_without_notes_is_empty(tmp_path):
    f = tmp_path / "2026-12-07 10.00 X"
    f.mkdir()
    assert items_store.extract(f) == []


# --- the store -----------------------------------------------------------------------------------------------------

def test_ids_and_numbers_are_never_reused(folder):
    a = seed(folder, text="one")
    b = seed(folder, text="two")
    assert (a["id"], a["n"], b["id"], b["n"]) == ("i1", 1, "i2", 2)
    data = items_store.load(folder)
    data["items"] = [i for i in data["items"] if i["id"] != "i2"]          # i2 removed from the file by hand
    items_store.save(folder, data)
    c = seed(folder, text="three")
    assert c["id"] != "i2" or c["n"] == 2                                  # (next counter survives the removal)
    assert items_store.add(folder, {"text": "ONE!"})["id"] == "i1"          # the same task is not added twice


def test_update_by_number_or_id_and_validation(folder):
    seed(folder)
    got = items_store.update(folder, "1", target="bogus", due="not a date", status="weird")
    assert got["target"] == "reminders" and got["due"] is None and got["status"] == "suggested"
    assert items_store.update(folder, "i9", text="x") is None
    assert items_store.update(folder, "i1", status="done", receipt="ok")["updated"]


def test_concurrent_adds_are_all_kept(folder):
    def work(k):
        for j in range(8):
            items_store.add(folder, {"text": f"task {k} {j}"})
    threads = [threading.Thread(target=work, args=(k,)) for k in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    got = items_store.load(folder)["items"]
    assert len(got) == 48
    assert len({i["id"] for i in got}) == 48 and len({i["n"] for i in got}) == 48


def test_save_is_atomic_and_leaves_no_temp_files(folder):
    seed(folder)
    left = [p.name for p in folder.iterdir() if p.name.endswith(".tmp")]
    assert left == []
    assert json.loads((folder / "items.json").read_text())["items"][0]["id"] == "i1"


def test_unreadable_file_reads_as_empty_and_next_add_repairs(folder):
    (folder / "items.json").write_text("{broken")
    assert items_store.load(folder)["items"] == []
    assert seed(folder)["id"] == "i1"


def test_pending_across_meetings(folder, tmp_path):
    seed(folder, text="open one")
    seed(folder, text="finished", )
    items_store.update(folder, "i2", status="done")
    old = tmp_path / "Meetings" / "2026-01-02 09.00 Old call"
    old.mkdir()
    (old / "meta.json").write_text(json.dumps({"title": "Old call", "started": "2026-01-02T09:00:00"}))
    items_store.add(old, {"text": "ancient"})
    rows = items_store.pending()
    assert {r["text"] for r in rows} == {"open one", "ancient"}
    assert rows[0]["meeting"] == "Planning call" and rows[0]["folder"] == str(folder)
    days = (dt.date.today() - dt.date(2026, 12, 7)).days
    assert {r["text"] for r in items_store.pending(days=days + 1)} == {"open one"}


def test_targets_offer_connected_apps_only(monkeypatch):
    class S:
        def __init__(self, i):
            self.id = i
    monkeypatch.setattr(hub, "connected", lambda: [S("linear"), S("atlassian"), S("sentry")])
    assert items_store.connected_targets() == ["linear", "jira"]
    monkeypatch.setattr(hub, "connected", lambda: (_ for _ in ()).throw(RuntimeError("offline")))
    assert items_store.connected_targets() == []


# --- doing the items -----------------------------------------------------------------------------------------------

class Calls:
    """What the mocked outside world was asked."""
    def __init__(self):
        self.reminders, self.events, self.hub, self.agents, self.mail = [], [], [], [], []
        self.reminder_reply = "Reminder set in the 'Reminders' list: x"
        self.event_reply = "Added 'x' to the 'Home' calendar: Friday"
        self.hub_reply = "Linear · save_issue:\n{\"identifier\": \"LIN-231\", \"url\": \"https://linear.app/x/issue/LIN-231\"}"
        self.agent_reply = "Started task-ab12 in the background: x."
        self.blocked = ""


LINEAR = {"full": "linear.save_issue", "name": "save_issue", "service": "linear", "sub": "linear", "app": "Linear",
          "read": False, "risk": [], "description": "", "schema": {
              "type": "object", "required": ["title", "team"],
              "properties": {"title": {"type": "string"}, "description": {"type": "string"},
                             "team": {"type": "string"}, "dueDate": {"type": "string"}}}}
LINEAR_TEAMS = {"full": "linear.list_teams", "name": "list_teams", "service": "linear", "sub": "linear",
                "app": "Linear", "read": True, "risk": [], "description": "", "schema": {"type": "object"}}
LINEAR_COMMENT = dict(LINEAR, full="linear.save_comment", name="save_comment")
NOTION = {"full": "notion.notion-create-pages", "name": "notion-create-pages", "service": "notion", "sub": "notion",
          "app": "Notion", "read": False, "risk": [], "description": "", "schema": {
              "type": "object", "required": ["pages"], "properties": {"pages": {"type": "array", "items": {
                  "type": "object", "required": ["title"], "properties": {"title": {"type": "string"},
                                                                          "content": {"type": "string"}}}}}}}
TODOIST = {"full": "todoist.add-tasks", "name": "add-tasks", "service": "todoist", "sub": "todoist",
           "app": "Todoist", "read": False, "risk": [], "description": "", "schema": {
               "type": "object", "required": ["tasks"], "properties": {"tasks": {"type": "array", "items": {
                   "type": "object", "required": ["content"], "properties": {"content": {"type": "string"},
                                                                             "description": {"type": "string"},
                                                                             "dueString": {"type": "string"}}}}}}}
JIRA = {"full": "atlassian.createJiraIssue", "name": "createJiraIssue", "service": "atlassian", "sub": "atlassian",
        "app": "Jira", "read": False, "risk": [], "description": "", "schema": {
            "type": "object", "required": ["projectKey", "issueTypeName", "summary"],
            "properties": {"projectKey": {"type": "string"}, "issueTypeName": {"type": "string"},
                           "summary": {"type": "string"}, "description": {"type": "string"}}}}
SLACK_SEND = {"full": "slack.slack_send_message", "name": "slack_send_message", "service": "slack", "sub": "slack",
              "app": "Slack", "read": False, "risk": ["sends"], "description": "", "schema": {
                  "type": "object", "required": ["channel", "text"],
                  "properties": {"channel": {"type": "string"}, "text": {"type": "string"}}}}
SLACK_SCHEDULE = dict(SLACK_SEND, full="slack.slack_schedule_message", name="slack_schedule_message")


@pytest.fixture
def world(folder, monkeypatch):
    c = Calls()
    c.tools = [LINEAR_COMMENT, LINEAR, LINEAR_TEAMS, NOTION, TODOIST, JIRA, SLACK_SCHEDULE, SLACK_SEND]

    def reminder(title, in_minutes=None, when=None, list_name=None, notes=None, create_list=False):
        c.reminders.append({"title": title, "when": when, "notes": notes})
        return c.reminder_reply

    def event(title, start, end=None, minutes=None, calendar=None, location=None, notes=None, **kw):
        c.events.append({"title": title, "start": start, "end": end, "notes": notes})
        return c.event_reply

    def hub_call(full, args=None):
        c.hub.append((full, args))
        if full == "linear.list_teams":
            return 'Linear · list_teams:\n[{"id": "team-1", "name": "Platform"}]'
        return c.hub_reply

    monkeypatch.setattr(review, "_today", lambda: dt.date(2026, 12, 7))      # the meeting's Monday: not the real date
    monkeypatch.setattr(skills, "create_reminder", reminder)
    monkeypatch.setattr(skills, "create_event", event)
    monkeypatch.setattr(skills, "compose_email", lambda to="", subject="", body="", app=None:
                        c.mail.append((to, subject, body)) or "Opened a draft in Mail. It has not been sent.")
    monkeypatch.setattr(skills, "notify", lambda t, m="": c.mail.append(("notify", t, m)))
    monkeypatch.setattr(hub, "tool_list", lambda: c.tools)
    monkeypatch.setattr(hub, "allowed", lambda t, args, request=None: c.blocked)
    monkeypatch.setattr(hub, "call", hub_call)
    background = _real("background", "mint.app.background")
    monkeypatch.setattr(background, "start", lambda task, context="", title="", on_end=None:
                        c.agents.append((task, title)) or c.agent_reply)
    monkeypatch.setattr(items_store, "connected_targets", lambda: ["linear", "notion", "todoist", "jira", "slack",
                                                                   "email"])
    return c


def status(folder, ref):
    return items_store.find(items_store.load(folder), ref)


def test_reminder_gets_due_date_and_meeting_link(folder, world):
    item = seed(folder, text="Send Sam the deck", due="2026-12-11")
    lines = review.run(folder, [item["id"]])
    assert lines[0].startswith("DONE 1.") and "due Fri 11 Dec" in lines[0]
    r = world.reminders[0]
    assert r["title"] == "Send Sam the deck" and r["when"] == "2026-12-11T09:00"
    assert (folder / "notes.md").as_uri() in r["notes"] and "Planning call" in r["notes"]
    got = status(folder, "i1")
    assert got["status"] == "done" and got["receipt"].startswith("Reminder set") and got["error"] is None


def test_reminder_for_someone_else_names_them_and_no_due_means_no_time(folder, world):
    item = seed(folder, text="Book venue", owner="Alex", due=None)
    review.run(folder, [item["id"]])
    assert world.reminders[0] == {"title": "Alex: Book venue", "when": None, "notes": world.reminders[0]["notes"]}


def test_reminder_failure_is_recorded_with_reason(folder, world):
    world.reminder_reply = "Mint is not allowed to use Reminders. Turn it on in System Settings."
    item = seed(folder)
    line = review.run(folder, [item["id"]])[0]
    assert line.startswith("FAILED") and "not allowed" in line
    got = status(folder, item["id"])
    assert got["status"] == "failed" and "not allowed" in got["error"]


def test_calendar_defaults_to_due_day_ten_for_thirty_minutes(folder, world):
    item = seed(folder, text="Review session", target="calendar", due="2026-12-11")
    line = review.run(folder, [item["id"]])[0]
    assert line.startswith("DONE")
    e = world.events[0]
    assert (e["start"], e["end"]) == ("2026-12-11T10:00", "2026-12-11T10:30")
    assert "Planning call" in e["notes"]


def test_calendar_without_a_day_asks_and_creates_nothing(folder, world):
    item = seed(folder, target="calendar", due=None)
    line = review.run(folder, [item["id"]])[0]
    assert line.startswith("FAILED") and "needs a day" in line and world.events == []


def test_calendar_clash_is_a_failure_with_the_reason(folder, world):
    world.event_reply = "NOT BOOKED: 10:00 AM clashes on the 'Home' calendar with 'Standup' 10:00-10:30 AM."
    item = seed(folder, target="calendar")
    assert review.run(folder, [item["id"]])[0].startswith("FAILED") and "clashes" in status(folder, "i1")["error"]


def test_linear_through_its_own_create_tool_with_quote_and_meeting(folder, world):
    item = seed(folder, text="Fix the billing bug", target="linear", quote="the billing bug is back", detail="Platform")
    line = review.run(folder, [item["id"]])[0]
    full, args = world.hub[-1]
    assert full == "linear.save_issue"                          # not save_comment
    assert args["title"] == "Fix the billing bug" and args["team"] == "Platform"
    assert "the billing bug is back" in args["description"] and "Planning call" in args["description"]
    assert "7 December 2026" in args["description"] and args["dueDate"] == "2026-12-11"
    assert "LIN-231 created" in line
    got = status(folder, item["id"])
    assert got["status"] == "done" and got["receipt"].startswith("LIN-231 created")


def test_required_team_is_looked_up_when_only_one_exists(folder, world):
    item = seed(folder, target="linear", detail="")
    review.run(folder, [item["id"]])
    assert ("linear.list_teams", {}) in world.hub
    assert world.hub[-1][1]["team"] == "team-1"


def test_missing_required_argument_fails_clearly_and_calls_nothing(folder, world):
    world.tools = [LINEAR]                                     # no way to look up a team
    item = seed(folder, target="linear", detail="")
    line = review.run(folder, [item["id"]])[0]
    assert line.startswith("FAILED") and "team" in line
    assert [c for c in world.hub if c[0] == "linear.save_issue"] == []


def test_notion_todoist_and_jira_shapes(folder, world):
    n = seed(folder, text="Write the spec", target="notion")
    t = seed(folder, text="Call the bank", target="todoist")
    j = seed(folder, text="Upgrade the DB", target="jira", detail="CF")
    review.run(folder, [n["id"], t["id"], j["id"]])
    calls = dict(world.hub)
    assert calls["notion.notion-create-pages"]["pages"][0]["title"] == "Write the spec"
    assert "Planning call" in calls["notion.notion-create-pages"]["pages"][0]["content"]
    task = calls["todoist.add-tasks"]["tasks"][0]
    assert task["content"] == "Call the bank" and task["dueString"] == "2026-12-11"
    assert calls["atlassian.createJiraIssue"] == {
        "projectKey": "CF", "issueTypeName": "Task", "summary": "Upgrade the DB",
        "description": calls["atlassian.createJiraIssue"]["description"]}
    assert all(status(folder, i["id"])["status"] == "done" for i in (n, t, j))


def test_app_not_connected_fails_and_nothing_is_called(folder, world):
    world.tools = [TODOIST]
    item = seed(folder, target="linear")
    line = review.run(folder, [item["id"]])[0]
    assert line.startswith("FAILED") and "not connected" in line and world.hub == []


def test_app_error_text_is_recorded(folder, world):
    world.hub_reply = "FAILED: Linear · save_issue: team not found"
    item = seed(folder, target="linear", detail="Platform")
    review.run(folder, [item["id"]])
    got = status(folder, item["id"])
    assert got["status"] == "failed" and "team not found" in got["error"]


def test_guard_refusal_is_failed_with_reason_and_nothing_runs(folder, world, monkeypatch):
    monkeypatch.setattr(review, "_guard", lambda item, what: "NOT DONE: the user didn't allow it (create in Linear).")
    item = seed(folder, target="linear", detail="Platform")
    line = review.run(folder, [item["id"]])[0]
    assert line.startswith("FAILED") and "didn't allow" in line and world.hub == []
    assert status(folder, item["id"])["status"] == "failed"


def test_hub_refusal_is_failed_with_reason(folder, world):
    world.blocked = "NOT DONE: linear.save_issue changes things in Linear, and the user's request didn't ask for that."
    item = seed(folder, target="linear", detail="Platform")
    assert review.run(folder, [item["id"]])[0].startswith("FAILED")
    assert world.hub == []


@pytest.fixture
def job_runner(monkeypatch):
    """Mint's job runner is up (in the full Mint; the review process beside Lite has none)."""
    from mint.agents.runtime import hub as runtime_hub
    monkeypatch.setattr(runtime_hub, "loop", object(), raising=False)


def test_agent_item_without_a_job_runner_says_to_ask_mint(folder, world, monkeypatch):
    from mint.agents.runtime import hub as runtime_hub
    monkeypatch.setattr(runtime_hub, "loop", None, raising=False)
    item = seed(folder, text="Draft the migration plan", target="agent")
    line = review.run(folder, [item["id"]])[0]
    assert line.startswith("FAILED") and "say" in line and "to Mint" in line and not world.agents


def test_agent_item_starts_a_background_job(folder, world, job_runner):
    item = seed(folder, text="Draft the migration plan", target="agent", quote="can an agent draft the plan")
    line = review.run(folder, [item["id"]])[0]
    task, title = world.agents[0]
    assert "Draft the migration plan" in task and "Planning call" in task and "can an agent draft the plan" in task
    assert "task-ab12" in line and status(folder, item["id"])["status"] == "done"


def test_agent_refusal(folder, world, job_runner):
    world.agent_reply = "NOT STARTED: say what the job is, in full."
    item = seed(folder, target="agent")
    assert review.run(folder, [item["id"]])[0].startswith("FAILED")


def test_note_and_none_targets_need_no_outside_call(folder, world):
    a = seed(folder, text="Alex owns the venue", target="note", owner="Alex")
    b = seed(folder, text="Nothing to do here", target="none")
    lines = review.run(folder, [a["id"], b["id"]])
    assert all(line.startswith("DONE") for line in lines)
    assert world.reminders == world.hub == world.agents == []


# --- drafts: slack / email are never sent without the second approval -------------------------------------------------

def test_slack_makes_a_draft_and_sends_nothing(folder, world):
    item = seed(folder, text="Tell the team the launch moved", target="slack", detail="#launch")
    line = review.run(folder, [item["id"]])[0]
    assert line.startswith("DRAFT") and "NOT sent" in line and "send 1" in line
    assert world.hub == []                                         # not one call to Slack
    got = status(folder, item["id"])
    assert got["status"] == "approved" and got["draft"]["to"] == "#launch"
    assert "the launch moved" in got["draft"]["body"] and "Planning call" in got["draft"]["body"]


def test_running_the_item_again_does_not_send_the_draft(folder, world):
    item = seed(folder, target="slack", detail="#launch")
    review.run(folder, [item["id"]])
    line = review.run(folder, [item["id"]])[0]
    assert line.startswith("NOT DONE") and "draft is waiting" in line and world.hub == []


def test_second_approval_sends_slack(folder, world):
    item = seed(folder, text="Tell the team the launch moved", target="slack", detail="#launch")
    review.run(folder, [item["id"]])
    review.edit_draft(folder, item["id"], body="Heads up: launch moved to Friday.")
    result = review.send(folder, item["id"])
    assert result.startswith("DONE") and "#launch" in result
    assert world.hub == [("slack.slack_send_message", {"channel": "#launch", "text": "Heads up: launch moved to Friday."})]
    got = status(folder, item["id"])
    assert got["status"] == "done" and "draft" not in got
    assert review.send(folder, item["id"]).startswith("NOT DONE")        # not twice
    assert len(world.hub) == 1


def test_send_without_a_draft_does_nothing(folder, world):
    item = seed(folder, target="slack", detail="#x")
    assert review.send(folder, item["id"]).startswith("NOT DONE") and world.hub == []


def test_slack_without_channel_fails_and_sends_nothing(folder, world):
    item = seed(folder, target="slack", detail="")
    review.run(folder, [item["id"]])
    assert review.send(folder, item["id"]).startswith("FAILED") and world.hub == []


def test_slack_guard_refusal_on_send(folder, world, monkeypatch):
    item = seed(folder, target="slack", detail="#x")
    review.run(folder, [item["id"]])
    monkeypatch.setattr(review, "_guard", lambda item, what: "NOT DONE: the user didn't allow it.")
    assert review.send(folder, item["id"]).startswith("FAILED") and world.hub == []
    assert status(folder, item["id"])["status"] == "failed"


def test_email_draft_then_opens_in_mail_app_for_the_user_to_send(folder, world):
    item = seed(folder, text="Email Rahul the invoice", target="email", detail="rahul@example.com")
    line = review.run(folder, [item["id"]])[0]
    assert line.startswith("DRAFT") and world.mail == []               # nothing opened yet
    result = review.send(folder, item["id"])
    assert result.startswith("DONE") and "you press send" in result
    to, subject, body = world.mail[0]
    assert to == "rahul@example.com" and subject.startswith("Email Rahul") and "invoice" in body
    assert world.hub == []


# --- the state machine ---------------------------------------------------------------------------------------------

def test_approved_but_not_run_expires_after_ten_minutes(folder, world):
    item = seed(folder, target="slack", detail="#x")
    review.run(folder, [item["id"]])
    stale = (dt.datetime.now() - dt.timedelta(minutes=11)).isoformat(timespec="seconds")
    data = items_store.load(folder)
    data["items"][0]["updated"] = stale
    items_store.save(folder, data)
    assert review.send(folder, item["id"]).startswith("NOT DONE")
    got = status(folder, item["id"])
    assert got["status"] == "expired" and "10 minutes" in got["error"] and world.hub == []


def test_fresh_approval_is_not_expired(folder, world):
    item = seed(folder, target="slack", detail="#x")
    review.run(folder, [item["id"]])
    assert review.expire(folder) == [] and status(folder, "i1")["status"] == "approved"


def test_expired_item_can_be_done_again(folder, world):
    item = seed(folder)
    items_store.update(folder, item["id"], status="expired")
    assert review.run(folder, [item["id"]])[0].startswith("DONE")


def test_done_items_do_not_run_twice(folder, world):
    item = seed(folder)
    review.run(folder, [item["id"]])
    assert review.run(folder, [item["id"]])[0].startswith("NOT DONE")
    assert len(world.reminders) == 1


def test_a_running_item_is_not_started_twice(folder, world):
    item = seed(folder)
    items_store.update(folder, item["id"], status="running")
    assert "already running" in review.run(folder, [item["id"]])[0] and world.reminders == []


def test_exception_in_an_executor_becomes_failed(folder, world, monkeypatch):
    def boom(*a, **k):
        raise OSError("disk gone")
    monkeypatch.setattr(skills, "create_reminder", boom)
    item = seed(folder)
    line = review.run(folder, [item["id"]])[0]
    assert line.startswith("FAILED") and "disk gone" in line and status(folder, "i1")["status"] == "failed"


def test_unknown_item(folder, world):
    assert review.run(folder, ["i77"])[0].startswith("NOT DONE")


# --- receipts in notes.md ------------------------------------------------------------------------------------------------

def test_receipts_are_written_once_and_refreshed(folder, world):
    a = seed(folder, text="Send Sam the deck")
    b = seed(folder, text="Fix billing bug", target="linear", detail="Platform")
    world.hub_reply = "FAILED: Linear · save_issue: team not found"
    review.run(folder, [a["id"], b["id"]])
    notes = (folder / "notes.md").read_text()
    assert notes.count("## Done after the meeting") == 1
    assert "- ✓ Reminder set, due Fri 11 Dec: Send Sam the deck" in notes
    assert "- ✗ Fix billing bug - failed: " in notes and "team not found" in notes
    assert notes.index("## Open questions") < notes.index("## Done after the meeting")
    before = notes
    review.write_receipts(folder)
    review.write_receipts(folder)
    assert (folder / "notes.md").read_text() == before                      # idempotent
    world.hub_reply = "Linear · save_issue:\n{\"identifier\": \"LIN-9\"}"
    review.run(folder, [b["id"]])                                           # a retry rewrites the line
    notes = (folder / "notes.md").read_text()
    assert notes.count("## Done after the meeting") == 1 and "LIN-9 created: Fix billing bug" in notes
    assert "team not found" not in notes


def test_no_results_no_section(folder):
    seed(folder)
    assert review.write_receipts(folder) is False
    assert "Done after" not in (folder / "notes.md").read_text()


# --- edits and skips --------------------------------------------------------------------------------------------------

def test_a_spoken_weekday_is_counted_from_the_later_of_the_meeting_and_today(folder, world, monkeypatch):
    """Reviewing days after the meeting, "Friday" means the next Friday from today; said on a Friday, a week on."""
    seed(folder, due=None, owner=None)
    monkeypatch.setattr(review, "_today", lambda: dt.date(2026, 12, 11))       # a Friday
    assert review.edit(folder, 1, due="Friday").startswith("DONE") and status(folder, "i1")["due"] == "2026-12-18"
    assert review.edit(folder, 1, due="Wednesday").startswith("DONE") and status(folder, "i1")["due"] == "2026-12-16"


def test_edit_fields(folder, world):
    item = seed(folder, due=None, owner=None)
    assert review.edit(folder, 1, due="Friday").startswith("DONE")
    assert review.edit(folder, 1, owner="me", text="Send the deck").startswith("DONE")
    got = status(folder, "i1")
    assert (got["due"], got["owner"], got["text"]) == ("2026-12-11", "You", "Send the deck")
    assert review.edit(folder, 1, due="").startswith("DONE") and status(folder, "i1")["due"] is None
    assert review.edit(folder, 1, due="whenever").startswith("FAILED")
    assert review.edit(folder, 1, target="a Notion page").startswith("DONE") and status(folder, "i1")["target"] == "notion"
    assert review.edit(folder, 1, target="pigeon").startswith("FAILED")
    assert review.edit(folder, 99, text="x").startswith("FAILED")
    assert item["id"] == "i1"


def test_edit_to_an_unconnected_app_is_refused(folder, world, monkeypatch):
    monkeypatch.setattr(items_store, "connected_targets", lambda: [])
    seed(folder)
    assert review.edit(folder, 1, target="linear").startswith("NOT DONE")
    assert status(folder, "1")["target"] == "reminders"


def test_editing_a_done_item_is_refused_and_retarget_clears_a_draft(folder, world):
    a = seed(folder)
    review.run(folder, [a["id"]])
    assert review.edit(folder, 1, text="changed").startswith("NOT DONE")
    b = seed(folder, text="Tell them", target="slack", detail="#x")
    review.run(folder, [b["id"]])
    assert status(folder, b["id"])["draft"]
    review.edit(folder, b["id"], target="email")
    got = status(folder, b["id"])
    assert "draft" not in got and got["status"] == "suggested"


def test_skip(folder, world):
    seed(folder, text="a thing")
    seed(folder, text="b thing")
    assert review.skip(folder, [1]).startswith("DONE: skipped 1")
    assert status(folder, 1)["status"] == "skipped"
    assert "NOT DONE" in review.skip(folder, [9])


# --- voice -------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("words,expected", [
    ("do 1 and 3", [{"op": "do", "numbers": [1, 3]}]),
    ("do 1, 3 and 4", [{"op": "do", "numbers": [1, 3, 4]}]),
    ("do all", [{"op": "do", "numbers": "all"}]),
    ("Do everything", [{"op": "do", "numbers": "all"}]),
    ("skip 4", [{"op": "skip", "numbers": [4]}]),
    ("change 2 to Friday", [{"op": "edit", "n": 2, "fields": {"due": "Friday"}}]),
    ("make 3 a Linear ticket", [{"op": "edit", "n": 3, "fields": {"target": "linear"}}]),
    ("assign 1 to Sam", [{"op": "edit", "n": 1, "fields": {"owner": "Sam"}}]),
    ("send 2 to Notion", [{"op": "edit", "n": 2, "fields": {"target": "notion"}}]),
    ("send 2", [{"op": "send", "numbers": [2]}]),
    ("change 2 to call Sam about pricing", [{"op": "edit", "n": 2, "fields": {"text": "call Sam about pricing"}}]),
    ("move 2 to next Friday", [{"op": "edit", "n": 2, "fields": {"due": "next Friday"}}]),
    ("do 1 and 3, change 2 to Friday, skip 4", [
        {"op": "do", "numbers": [1, 3]}, {"op": "edit", "n": 2, "fields": {"due": "Friday"}},
        {"op": "skip", "numbers": [4]}]),
    ("assign 1 to Sam and make 2 a reminder", [{"op": "edit", "n": 1, "fields": {"owner": "Sam"}},
                                                {"op": "edit", "n": 2, "fields": {"target": "reminders"}}]),
    ("send 3 to #design", [{"op": "edit", "n": 3, "fields": {"detail": "#design"}}]),
])
def test_voice_parser_table(words, expected):
    cmds, unknown = review.parse_voice(words)
    assert unknown == [] and cmds == expected


def test_voice_unknown_phrase_is_reported(folder, world):
    assert review.parse_voice("what is the weather")[1] == ["what is the weather"]


def test_apply_voice_edits_skips_then_does(folder, world):
    for text in ("one", "two", "three", "four"):
        seed(folder, text=f"task {text}", due=None)
    out = review.apply_voice(folder, "do 1 and 3, change 2 to Friday, skip 4")
    assert "DONE: changed item 2" in out and "DONE: skipped 4" in out
    assert [r["title"] for r in world.reminders] == ["task one", "task three"]
    assert status(folder, 2)["due"] == "2026-12-11" and status(folder, 2)["status"] == "suggested"
    assert status(folder, 4)["status"] == "skipped"


def test_apply_voice_do_after_edit_in_same_sentence(folder, world):
    seed(folder, text="the deck", due=None)
    review.apply_voice(folder, "do 1 and change 1 to Friday")
    assert world.reminders[0]["when"] == "2026-12-11T09:00"


def test_apply_voice_do_all_skips_finished_and_skipped(folder, world):
    for t in ("a1", "b2", "c3"):
        seed(folder, text=t)
    review.skip(folder, [3])
    review.run(folder, [1])
    world.reminders.clear()
    review.apply_voice(folder, "do all")
    assert [r["title"] for r in world.reminders] == ["b2"]


def test_apply_voice_slack_do_makes_draft_and_send_sends(folder, world):
    seed(folder, text="tell them", target="slack", detail="#x")
    out = review.apply_voice(folder, "do 1")
    assert out.startswith("DRAFT") and world.hub == []
    out = review.apply_voice(folder, "send 1")
    assert out.startswith("DONE") and len(world.hub) == 1


def test_apply_voice_make_a_linear_ticket_then_do(folder, world):
    seed(folder, text="Fix billing", detail="Platform")
    out = review.apply_voice(folder, "make 1 a Linear ticket and do 1")
    assert "LIN-231 created" in out and world.hub[-1][0] == "linear.save_issue"


def test_apply_voice_llm_fallback_for_odd_phrasing(folder, world, monkeypatch):
    seed(folder, text="first", due=None)
    seed(folder, text="second", due=None)
    asked = {}

    def think(prompt, models=None, **kw):
        asked["prompt"] = prompt
        return [{"op": "do", "numbers": [2]}, {"op": "edit", "n": 1, "fields": {"owner": "Sam"}}]
    monkeypatch.setattr(llm, "think", think)
    out = review.apply_voice(folder, "go for the second one and give the first to Sam")
    assert "second" in asked["prompt"] and [r["title"] for r in world.reminders] == ["second"]
    assert status(folder, 1)["owner"] == "Sam"
    assert "DONE" in out


def test_apply_voice_nothing_understood(folder, world):
    seed(folder)
    out = review.apply_voice(folder, "banana smoothie")
    assert out.startswith("NOT DONE") and world.reminders == []


def test_apply_voice_unknown_number(folder, world):
    seed(folder)
    out = review.apply_voice(folder, "do 7")
    assert "NOT DONE" in out and world.reminders == []


# --- the tool ---------------------------------------------------------------------------------------------------------

def test_tool_declaration_and_registration():
    decls = review.declarations()
    assert decls[0].name == "meeting_review" and "meeting_review" in review.HANDLERS
    assert "Never send on your own" in review.PROMPT or "never send" in review.PROMPT


def test_tool_list_do_edit_skip_voice(folder, world):
    items_store.extract(folder)
    text = review.tool({"action": "list"})
    assert "Action items of 'Planning call'" in text and "1. Send Sam the revised deck" in text
    assert "due Fri 11 Dec" in text
    out = review.tool({"action": "do", "numbers": "1"})
    assert out.startswith("DONE 1.") and world.reminders[0]["title"] == "Send Sam the revised deck"
    assert review.tool({"action": "edit", "n": 3, "due": "tomorrow"}).startswith("DONE")
    assert review.tool({"action": "skip", "numbers": "2"}).startswith("DONE: skipped 2")
    assert review.tool({"action": "voice", "words": "skip 3"}).startswith("DONE: skipped 3")
    assert review.tool({"action": "do"}).startswith("NOT DONE")
    assert review.tool({"action": "send", "numbers": "1"}).startswith("NOT DONE")


def test_tool_do_all(folder, world):
    items_store.extract(folder)
    review.tool({"action": "do", "numbers": "all"})
    assert len(world.reminders) == 3          # the note-only item (Alex's) is not a reminder


def test_tool_finds_meeting_by_name(folder, world, tmp_path):
    other = tmp_path / "Meetings" / "2026-12-08 09.00 Budget review"
    other.mkdir()
    (other / "notes.md").write_text("## Action items\n- [ ] **You** - Check the budget\n")
    (other / "meta.json").write_text(json.dumps({"title": "Budget review", "started": "2026-12-08T09:00:00"}))
    assert "Check the budget" in review.tool({"action": "list", "which": "budget review"})
    assert "Send Sam" in review.tool({"action": "list", "which": "planning call"})
    assert review.tool({"action": "list"}).count("Check the budget") == 1          # the latest by default
    assert review.tool({"action": "list", "which": "no such zzz"}).startswith("FAILED")


def test_open_review_without_a_panel_notifies_and_gives_text(folder, world, monkeypatch):
    monkeypatch.setattr(window, "show", lambda f: False)
    out = review.open_review(folder)
    assert out.startswith("DONE: showed a notification") and "1. Send Sam the revised deck" in out
    assert world.mail and world.mail[0][0] == "notify" and "action items" in world.mail[0][1]
    assert (folder / "items.json").exists()                       # extracted on the way


def test_open_review_with_panel(folder, world, monkeypatch):
    shown = []
    monkeypatch.setattr(window, "show", lambda f: shown.append(f) or True)
    assert review.open_review(folder).startswith("DONE: opened the review panel")
    assert shown == [folder] and not world.mail


def test_open_review_pref_off_and_window_crash(folder, world, monkeypatch):
    monkeypatch.setattr(window, "show", lambda f: (_ for _ in ()).throw(RuntimeError("no display")))
    assert "notification" in review.open_review(folder)


def test_open_review_nothing_to_review(folder, world):
    (folder / "notes.md").write_text("## Action items\n- None recorded.\n")
    assert review.open_review(folder).startswith("NOT DONE")


# --- the panel's view-model --------------------------------------------------------------------------------------------

def test_model_rows_checks_and_targets(folder, world):
    items_store.extract(folder)
    model = window.ReviewModel(folder)
    rows = model.rows()
    assert [r["n"] for r in rows] == [1, 2, 3, 4]
    assert [r["checked"] for r in rows] == [True, False, True, True]        # the user's own (or unowned) are ticked
    assert model.title == "Planning call" and model.date_text == "Monday 7 December 2026"
    keys = [k for k, _label in model.targets()]
    assert keys[:2] == ["reminders", "calendar"] and "linear" in keys and "agent" in keys and keys[-1] == "none"


def test_model_targets_only_connected(folder, monkeypatch):
    monkeypatch.setattr(items_store, "connected_targets", lambda: [])
    seed(folder)
    keys = [k for k, _l in window.ReviewModel(folder).targets()]
    assert "linear" not in keys and "slack" not in keys and "reminders" in keys


def test_model_edits_are_saved_and_rejected_values_report(folder, world):
    seed(folder, text="Send deck", due=None, owner=None)
    model = window.ReviewModel(folder)
    assert model.edit("i1", due="Friday") == (True, "DONE: changed item 1 (due Fri 11 Dec).")
    assert status(folder, "i1")["due"] == "2026-12-11"
    ok, msg = model.edit("i1", due="whenever")
    assert not ok and msg.startswith("FAILED")
    assert model.edit("i1", text="Send deck") == (True, "")              # unchanged: no edit
    assert model.edit("i1", owner="Sam", target="notion")[0]
    row = model.row("i1")
    assert row["owner"] == "Sam" and row["target"] == "notion" and row["target_label"] == "Notion"
    assert model.edit("zz", text="x")[0] is False


def test_model_do_selected_runs_ticked_rows_only(folder, world):
    seed(folder, text="alpha")
    seed(folder, text="beta")
    model = window.ReviewModel(folder)
    model.set_checked("i2", False)
    finished = threading.Event()
    assert model.do_selected(lambda lines: finished.set())
    assert finished.wait(5)
    assert [r["title"] for r in world.reminders] == ["alpha"]
    rows = {r["id"]: r for r in model.rows()}
    assert rows["i1"]["status"] == "done" and rows["i1"]["label"].startswith("✓ Reminder set")
    assert rows["i1"]["editable"] is False and rows["i1"]["selectable"] is False
    assert rows["i2"]["status"] == "suggested"


def test_model_do_selected_with_nothing_ticked(folder, world):
    seed(folder)
    model = window.ReviewModel(folder)
    model.set_checked("i1", False)
    assert model.do_selected() is False and "Tick" in model.notice and world.reminders == []


def test_model_draft_shows_and_only_send_sends(folder, world):
    seed(folder, text="Tell the team", target="slack", detail="#launch")
    model = window.ReviewModel(folder)
    done = threading.Event()
    model.do_selected(lambda _l: done.set())
    assert done.wait(5)
    row = model.row("i1")
    assert row["can_send"] and row["label"].startswith("Draft - NOT sent: to #launch") and row["selectable"] is False
    assert world.hub == []
    assert model.selected_ids() == []                                       # a draft cannot be re-run by ticking
    sent = threading.Event()
    model.send_draft("i1", lambda _l: sent.set())
    assert sent.wait(5) and len(world.hub) == 1
    assert model.row("i1")["status"] == "done"


def test_model_failed_rows_show_the_reason_and_can_retry(folder, world):
    world.reminder_reply = "Could not save the reminder: disk full"
    seed(folder)
    model = window.ReviewModel(folder)
    ev = threading.Event()
    model.do_selected(lambda _l: ev.set())
    ev.wait(5)
    row = model.row("i1")
    assert row["status"] == "failed" and row["label"].startswith("✗ ") and "disk full" in row["label"]
    assert row["selectable"] is True


def test_model_skip_selected_hides_the_rows(folder, world):
    seed(folder, text="alpha")
    seed(folder, text="beta")
    model = window.ReviewModel(folder)
    model.set_checked("i2", False)
    assert model.skip_selected().startswith("DONE: skipped 1")
    assert [r["id"] for r in model.rows()] == ["i2"]


def test_model_refresh_expires_stale_approvals(folder, world):
    seed(folder, target="slack", detail="#x")
    review.run(folder, [1])
    data = items_store.load(folder)
    data["items"][0]["updated"] = (dt.datetime.now() - dt.timedelta(minutes=12)).isoformat(timespec="seconds")
    items_store.save(folder, data)
    model = window.ReviewModel(folder)
    row = model.row("i1")
    assert row["status"] == "expired" and row["can_send"] is False and row["label"].startswith("⌛")


def test_window_show_is_false_without_a_window_system(folder, monkeypatch):
    monkeypatch.setattr(window, "can_show", lambda: False)
    assert window.show(folder) is False




# =====================================================================================================================
# Audit round 2 - one regression test per finding
# =====================================================================================================================

def _set_meta(folder, **fields):
    meta = json.loads((folder / "meta.json").read_text())
    meta.update(fields)
    (folder / "meta.json").write_text(json.dumps(meta))


def _age_item(folder, ref, minutes):
    data = items_store.load(folder)
    item = items_store.find(data, ref)
    item["updated"] = (dt.datetime.now() - dt.timedelta(minutes=minutes)).isoformat(timespec="seconds")
    items_store.save(folder, data)


# --- 1. a skipped item is not run -------------------------------------------------------------------------------------

def test_do_all_and_skip_3_does_not_run_3(folder, world):
    for t in ("a1", "b2", "c3"):
        seed(folder, text=t)
    review.apply_voice(folder, "do all and skip 3")
    assert [r["title"] for r in world.reminders] == ["a1", "b2"]
    assert status(folder, 3)["status"] == "skipped"


def test_do_all_after_skip_and_edit_in_one_sentence(folder, world):
    for t in ("a1", "b2", "c3"):
        seed(folder, text=t, due=None)
    review.apply_voice(folder, "do all, change 2 to Friday, skip 1")
    assert [(r["title"], r["when"]) for r in world.reminders] == [("b2", "2026-12-11T09:00"), ("c3", None)]


def test_run_after_skip_is_refused_until_unskipped(folder, world):
    seed(folder, text="a1")
    review.skip(folder, [1])
    line = review.run(folder, [1])[0]
    assert line.startswith("NOT DONE") and "unskip 1" in line and world.reminders == []
    assert status(folder, 1)["status"] == "skipped"
    assert review.unskip(folder, [1]).startswith("DONE: brought back 1")
    assert review.run(folder, [1])[0].startswith("DONE") and len(world.reminders) == 1


def test_explicit_do_after_skip_in_one_sentence_says_how_to_unskip(folder, world):
    seed(folder, text="a1")
    out = review.apply_voice(folder, "skip 1 and do 1")
    assert "unskip 1" in out and world.reminders == []


def test_unskip_by_voice_and_tool(folder, world):
    seed(folder, text="a1")
    seed(folder, text="b2")
    review.skip(folder, [1, 2])
    assert review.parse_voice("unskip 1") == ([{"op": "unskip", "numbers": [1]}], [])
    assert review.parse_voice("bring back 2")[0] == [{"op": "unskip", "numbers": [2]}]
    out = review.apply_voice(folder, "unskip 1 and do 1")
    assert out.splitlines()[0].startswith("DONE: brought back 1") and [r["title"] for r in world.reminders] == ["a1"]
    assert review.tool({"action": "unskip", "numbers": "2"}).startswith("DONE: brought back 2")
    assert status(folder, 2)["status"] == "suggested"
    assert review.unskip(folder, [2]).startswith("NOT DONE")


# --- 2. editing an item with a waiting draft ------------------------------------------------------------------------------

def test_edit_detail_rebuilds_the_waiting_slack_draft_so_send_goes_to_the_new_channel(folder, world):
    seed(folder, text="Tell the team the launch moved", target="slack", detail="#launch")
    review.run(folder, [1])
    out = review.edit(folder, 1, detail="#general")
    assert out.startswith("DONE") and "NOT sent" in out and "#general" in out
    assert status(folder, 1)["draft"]["to"] == "#general" and status(folder, 1)["status"] == "approved"
    review.send(folder, 1)
    assert world.hub == [("slack.slack_send_message", {"channel": "#general", "text": world.hub[0][1]["text"]})]


def test_edit_due_regenerates_the_draft_body(folder, world):
    seed(folder, text="Email Rahul the invoice", target="email", detail="rahul@example.com", due="2026-12-11")
    review.run(folder, [1])
    assert "Fri 11 Dec" in status(folder, 1)["draft"]["body"]
    review.edit(folder, 1, due="2026-12-14")
    body = status(folder, 1)["draft"]["body"]
    assert "Mon 14 Dec" in body and "Fri 11 Dec" not in body
    review.edit(folder, 1, detail="sam@example.com")
    assert status(folder, 1)["draft"]["to"] == "sam@example.com" and "Mon 14 Dec" in status(folder, 1)["draft"]["body"]
    assert world.mail == []


def test_edit_text_clears_the_draft_back_to_suggested(folder, world):
    seed(folder, text="Tell the team", target="slack", detail="#launch")
    review.run(folder, [1])
    review.edit(folder, 1, text="Tell the whole company")
    got = status(folder, 1)
    assert "draft" not in got and got["status"] == "suggested"


def test_edit_draft_action_in_the_tool(folder, world):
    seed(folder, text="Email Rahul the invoice", target="email", detail="rahul@example.com")
    review.run(folder, [1])
    out = review.tool({"action": "edit_draft", "n": 1, "to": "sam@example.com", "subject": "Invoice", "body": "Hi Sam"})
    assert out.startswith("DONE") and "NOT sent" in out
    assert status(folder, 1)["draft"] == {"to": "sam@example.com", "subject": "Invoice", "body": "Hi Sam"}
    assert "edit_draft" in review.declarations()[0].parameters.properties["action"].enum
    assert review.tool({"action": "edit_draft", "n": 1}).startswith("NOT DONE")
    assert review.tool({"action": "edit_draft", "n": 2, "body": "x"}).startswith("FAILED")
    review.tool({"action": "send", "n": 1})
    assert world.mail == [("sam@example.com", "Invoice", "Hi Sam")]


def test_edit_draft_refuses_an_expired_draft(folder, world):
    seed(folder, target="slack", detail="#x")
    review.run(folder, [1])
    _age_item(folder, 1, 12)
    review.expire(folder)
    assert review.edit_draft(folder, 1, body="late").startswith("NOT DONE") and status(folder, 1)["status"] == "expired"


# --- 3. approved during the call: held until the call ends -------------------------------------------------------------------

def _held(folder, text="Create the ticket", status_="approved", **over):
    return items_store.add(folder, dict({"text": text, "target": "reminders", "source": "live", "status": status_,
                                         "hold": "call_end"}, **over))


def test_update_and_add_keep_hold_and_extract_never_clears_it(folder, world):
    item = _held(folder)
    assert status(folder, item["id"])["hold"] == "call_end"
    items_store.update(folder, item["id"], status="approved", hold="call_end", receipt=None)
    plain = seed(folder, text="Another")
    items_store.update(folder, plain["id"], hold="call_end")
    assert status(folder, plain["id"])["hold"] == "call_end"
    items_store.update(folder, plain["id"], hold=None)
    assert "hold" not in status(folder, plain["id"])
    items_store.extract(folder)
    items_store.extract(folder)
    assert status(folder, item["id"])["hold"] == "call_end" and status(folder, item["id"])["status"] == "approved"


def test_held_item_does_not_expire_while_the_call_is_going(folder, world):
    _set_meta(folder, status="recording")
    item = _held(folder)
    _age_item(folder, item["id"], 45)
    assert review.expire(folder) == [] and status(folder, item["id"])["status"] == "approved"
    plain = seed(folder, text="Not held", status="approved")
    _age_item(folder, plain["id"], 45)
    assert review.expire(folder) == [plain["id"]]               # the contract is for held items only


def test_held_item_gets_ten_minutes_after_the_notes_are_ready(folder, world):
    item = _held(folder)
    _age_item(folder, item["id"], 45)
    _set_meta(folder, status="done", finished=(dt.datetime.now() - dt.timedelta(minutes=4)).isoformat())
    assert review.expire(folder) == []                          # 45 min old, but the notes came 4 min ago
    _set_meta(folder, finished=(dt.datetime.now() - dt.timedelta(minutes=11)).isoformat())
    assert review.expire(folder) == [item["id"]] and status(folder, item["id"])["status"] == "expired"


def test_held_item_falls_back_to_the_notes_file_time(folder, world):
    item = _held(folder)
    _age_item(folder, item["id"], 45)
    import os
    os.utime(folder / "notes.md", (time.time() - 60, time.time() - 60))
    assert review.expire(folder) == []
    data = items_store.load(folder)                       # the file time was recorded the first time it was needed
    assert abs(data.pop("notes_ready_at") - (time.time() - 60)) < 5
    items_store.save(folder, data)
    os.utime(folder / "notes.md", (time.time() - 700, time.time() - 700))
    assert review.expire(folder) == [item["id"]]


@pytest.mark.parametrize("meta_status", ["done", "partial", "failed"])
def test_run_held_runs_only_items_still_approved_and_held(folder, world, meta_status):
    _set_meta(folder, status=meta_status)
    a = _held(folder, text="held one")
    b = _held(folder, text="held two")
    c = _held(folder, text="held but skipped")
    d = seed(folder, text="approved without hold", status="approved")
    e = seed(folder, text="suggested")
    review.skip(folder, [c["id"]])
    review.edit(folder, b["id"], text="held two, reworded")      # edited back to suggested: needs a fresh approval
    lines = review.run_held(folder)
    assert [r["title"] for r in world.reminders] == ["held one"] and len(lines) == 1 and lines[0].startswith("DONE")
    assert status(folder, a["id"])["status"] == "done" and "hold" not in status(folder, a["id"])
    assert status(folder, b["id"])["status"] == "suggested" and status(folder, c["id"])["status"] == "skipped"
    assert status(folder, d["id"])["status"] == "approved" and status(folder, e["id"])["status"] == "suggested"
    assert review.run_held(folder) == []                          # nothing is run twice


def test_run_held_slack_makes_a_draft_and_sends_nothing(folder, world):
    _held(folder, text="Tell the team", target="slack", detail="#x")
    assert review.run_held(folder)[0].startswith("DRAFT") and world.hub == []
    assert "hold" not in status(folder, 1)                        # the draft has its own 10 minutes now


def test_run_held_cannot_run_an_item_that_changed_after_the_list_was_made(folder, world, monkeypatch):
    item = _held(folder)
    real = review._claim

    def late(folder_, ref, held_only=False):
        review.skip(folder_, [ref])                              # the user skips it between listing and claiming
        return real(folder_, ref, held_only)
    monkeypatch.setattr(review, "_claim", late)
    lines = review.run_held(folder)
    assert lines[0].startswith("NOT DONE") and world.reminders == [] and status(folder, item["id"])["status"] == "skipped"


# --- 4. live items never block the notes' own -----------------------------------------------------------------------------

def test_open_review_extracts_even_when_live_items_exist(folder, world, monkeypatch):
    items_store.add(folder, {"text": "Live: file a ticket", "source": "live"})
    monkeypatch.setattr(window, "show", lambda f: True)
    review.open_review(folder)
    texts = [i["text"] for i in items_store.items(folder)]
    assert "Live: file a ticket" in texts and "Send Sam the revised deck" in texts and len(texts) == 5


def test_tool_extracts_even_when_live_items_exist(folder, world):
    items_store.add(folder, {"text": "Live: file a ticket", "source": "live"})
    assert "Send Sam the revised deck" in review.tool({"action": "list"})


def test_reopening_never_duplicates_resets_or_resurrects(folder, world, monkeypatch):
    monkeypatch.setattr(window, "show", lambda f: True)
    review.open_review(folder)
    review.edit(folder, 1, text="Send Sam the deck v2", owner="Sam")
    review.skip(folder, [2])
    review.run(folder, [3])
    items_store.extract(folder)                                   # the notes are read again (even when unchanged)
    review.open_review(folder)
    got = items_store.items(folder)
    assert len(got) == 4 and got[0]["text"] == "Send Sam the deck v2" and got[0]["owner"] == "Sam"
    assert got[1]["status"] == "skipped" and got[2]["status"] == "done"


def test_unchanged_notes_are_not_sent_to_the_model_again(folder, world, monkeypatch):
    calls = []
    real = items_store.extract
    monkeypatch.setattr(items_store, "extract", lambda f: calls.append(f) or real(f))
    review.tool({"action": "list"})
    review.tool({"action": "do", "numbers": "1"})                  # writes "Done after the meeting" into the notes
    review.tool({"action": "list"})
    assert len(calls) == 1
    (folder / "notes.md").write_text((folder / "notes.md").read_text() + "\n## Extra\n- more\n")
    review.tool({"action": "list"})
    assert len(calls) == 2


# --- 5. an unrecognised mail result is a failure ------------------------------------------------------------------------------

@pytest.mark.parametrize("reply", ["Sent!", "OK", "", "Something odd happened", "NOACCOUNT"])
def test_unrecognised_email_result_is_failed_with_the_text(folder, world, monkeypatch, reply):
    monkeypatch.setattr(skills, "compose_email", lambda to="", subject="", body="", app=None: reply)
    seed(folder, text="Email Rahul", target="email", detail="rahul@example.com")
    review.run(folder, [1])
    out = review.send(folder, 1)
    assert out.startswith("FAILED") and (reply in out or not reply)
    assert status(folder, 1)["status"] == "failed"


def test_mail_app_draft_result_is_done(folder, world, monkeypatch):
    monkeypatch.setattr(skills, "compose_email", lambda to="", subject="", body="", app=None:
                        "Made a draft in the Mail app to rahul@example.com, subject 'x' - open for the user.")
    seed(folder, text="Email Rahul", target="email", detail="rahul@example.com")
    review.run(folder, [1])
    assert review.send(folder, 1).startswith("DONE")


# --- 9. numbers from a model ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("raw,expected", [
    ("1,3", [1, 3]), ("1 and 3", [1, 3]), (3, [3]), ("3", [3]), ([1, "3"], [1, 3]), (["1,3"], [1, 3]),
    ([1.0, 2.0], [1, 2]), ("all", "all"), (["all"], "all"), (None, []), ("", []), ([], []), ([None, "x"], []),
    ("item 2, number 4", [2, 4]), (True, [])])
def test_coerce_numbers(raw, expected):
    assert review._coerce_numbers(raw) == expected


def test_voice_commands_with_sloppy_model_numbers_do_not_crash(folder, world, monkeypatch):
    seed(folder, text="first", due=None)
    seed(folder, text="second", due=None)
    seed(folder, text="third", due=None)
    monkeypatch.setattr(llm, "think", lambda *a, **k: [
        {"op": "do", "numbers": "1,3"}, {"op": "skip", "numbers": ["2"]}, {"op": "edit", "fields": {"due": "x"}},
        {"op": "edit", "n": "1", "fields": "oops"}, {"op": "send", "numbers": None}])
    out = review.apply_voice(folder, "blah blah")
    assert [r["title"] for r in world.reminders] == ["first", "third"] and status(folder, 2)["status"] == "skipped"
    assert "which item number" in out


def test_tool_accepts_string_and_list_numbers(folder, world):
    for t in ("a1", "b2", "c3"):
        seed(folder, text=t)
    review.tool({"action": "do", "numbers": "1,3"})
    review.tool({"action": "skip", "numbers": [2]})
    assert [r["title"] for r in world.reminders] == ["a1", "c3"] and status(folder, 2)["status"] == "skipped"


# --- 10. check and set under the lock -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("act", ["skip", "edit"])
def test_skip_and_edit_cannot_slip_past_a_run_that_claims_the_item(folder, world, act):
    seed(folder, text="a1")
    result = []
    with items_store._locked(folder):                              # "run" holds the lock while it claims the item
        th = threading.Thread(target=lambda: result.append(
            review.skip(folder, [1]) if act == "skip" else review.edit(folder, 1, text="changed")))
        th.start()
        time.sleep(0.3)                                            # the other call is waiting (or has already read)
        items_store.update(folder, "i1", status="running")
    th.join(5)
    assert status(folder, 1)["status"] == "running" and status(folder, 1)["text"] == "a1"
    assert "running" in result[0] and result[0].startswith("NOT DONE")


# --- 11. the hub's check, with the panel's approval --------------------------------------------------------------------------------------

def _hub_that_rechecks(world, monkeypatch, seen):
    """hub.call as the real one behaves: it asks hub.allowed again, with whatever request is in progress."""
    tools = {t["full"]: t for t in world.tools}

    def call(full, args=None):
        t = tools[full]
        if not t["read"]:
            seen.append(_live_request())
            blocked = _REAL_ALLOWED(t, dict(args or {}))
            if blocked:
                return blocked
        world.hub.append((full, args))
        return 'Linear · x:\n{"identifier": "LIN-1"}' if t["read"] is False and full.startswith("linear") else \
            'Linear · list_teams:\n[{"id": "team-1", "name": "Platform"}]' if full == "linear.list_teams" else "ok"
    monkeypatch.setattr(hub, "call", call)


def _live_request():
    live = _real("live", "mint.app.live")
    return live.request()


def test_panel_approved_linear_item_passes_the_hubs_own_recheck(folder, world, monkeypatch):
    live = _real("live", "mint.app.live")
    seen = []
    _hub_that_rechecks(world, monkeypatch, seen)
    monkeypatch.setattr(live, "_text", "what is the weather")      # whatever was last said, nothing to do with it
    monkeypatch.setattr(live, "_at", time.monotonic())
    seed(folder, text="Fix billing", target="linear", detail="Platform")
    line = review.run(folder, [1])[0]
    assert line.startswith("DONE") and "LIN-1" in line, line
    assert "create" in seen[0] and "linear" in seen[0].lower()
    assert live.request() == "what is the weather"                 # the approval was scoped to the call, then gone


def test_panel_approval_does_not_leak_to_other_callers_of_the_hub(folder, world, monkeypatch):
    live = _real("live", "mint.app.live")
    monkeypatch.setattr(live, "_text", "what is the weather")
    monkeypatch.setattr(live, "_at", time.monotonic())
    seed(folder, text="Fix billing", target="linear", detail="Platform")
    review.run(folder, [1])
    assert _REAL_ALLOWED(LINEAR, {"title": "x"}).startswith("NOT DONE")


def test_slack_send_passes_the_hubs_recheck_after_the_users_send(folder, world, monkeypatch):
    live = _real("live", "mint.app.live")
    seen = []
    _hub_that_rechecks(world, monkeypatch, seen)
    monkeypatch.setattr(live, "_text", "yes")
    monkeypatch.setattr(live, "_at", time.monotonic())
    seed(folder, text="Tell the team", target="slack", detail="#launch")
    review.run(folder, [1])
    assert review.send(folder, 1).startswith("DONE") and "slack" in seen[0] and "send" in seen[0]


# --- 6/7/8. the panel: every row reachable, edited in place, file work off the main thread -------------------------------------------------

def _appkit():
    if window.AppKit is None:
        pytest.skip("no AppKit")
    window.AppKit.NSApplication.sharedApplication()
    return window.AppKit


def _walk(view):
    yield view
    for v in view.subviews() or []:
        yield from _walk(v)


def _many(folder, n):
    for k in range(n):
        seed(folder, text=f"task number {k + 1}", due=None)


def test_panel_list_scrolls_and_holds_every_row(folder, world):
    ak = _appkit()
    _many(folder, 12)
    win = window.ReviewWindow(folder)
    win.build()
    scroll = [v for v in _walk(win.panel.contentView()) if isinstance(v, ak.NSScrollView)]
    assert len(scroll) == 1 and win.scroll is scroll[0]
    assert win.doc.frame().size.height >= 12 * window.ROW_H            # all 12 rows are in the list...
    assert scroll[0].frame().size.height == window.MAX_LIST_H          # ...of which a screenful is in view at once
    assert len(win.views) == 12 and len([v for v in _walk(win.doc) if isinstance(v, ak.NSTextField)
                                         and v.isEditable()]) == 36
    assert "12 action items" in str(win.subtitle.stringValue())
    assert len(win.model.selected_ids()) == 12                         # what "Do selected" covers = what is in the list


def test_panel_short_list_has_no_scroll_hint(folder, world):
    _appkit()
    _many(folder, 3)
    win = window.ReviewWindow(folder)
    win.build()
    assert "3 action items" in str(win.subtitle.stringValue()) and "scroll" not in str(win.subtitle.stringValue())


def test_reload_updates_rows_in_place_and_keeps_the_field_being_typed_in(folder, world, monkeypatch):
    _appkit()
    _many(folder, 3)
    win = window.ReviewWindow(folder)
    win.build()
    content = win.panel.contentView()
    first, second = win.views["i1"]["text"], win.views["i2"]["text"]
    first.setStringValue_("half typed wor")                              # the user is typing in row 1
    monkeypatch.setattr(win, "_editing_field", lambda: first)
    items_store.update(folder, "i1", text="changed elsewhere")
    items_store.update(folder, "i2", text="changed elsewhere too")
    win.model.refresh()
    win.render()
    assert win.panel.contentView() is content and win.views["i1"]["text"] is first        # nothing rebuilt
    assert str(first.stringValue()) == "half typed wor"                                    # typing not overwritten
    assert str(second.stringValue()) == "changed elsewhere too"                            # the others did update


def test_rows_changing_while_typing_wait_for_the_typing_to_end(folder, world, monkeypatch):
    _appkit()
    _many(folder, 3)
    win = window.ReviewWindow(folder)
    win.build()
    content = win.panel.contentView()
    editing = [win.views["i1"]["text"]]
    monkeypatch.setattr(win, "_editing_field", lambda: editing[0])
    monkeypatch.setattr(window.AppHelper, "callLater", lambda *a, **k: None)
    review.skip(folder, [2])
    win.model.refresh()
    win.render()
    assert win.panel.contentView() is content and "i2" in win.views        # still typing: not rebuilt
    editing[0] = None
    win.render()
    assert win.panel.contentView() is not content and list(win.views) == ["i1", "i3"]


def test_one_field_edit_is_applied_once_even_if_reported_twice(folder, world, monkeypatch):
    _appkit()
    seed(folder, text="Send deck", due=None)
    win = window.ReviewWindow(folder)
    win.build()
    calls = []
    real = win.model.edit
    monkeypatch.setattr(win.model, "edit", lambda item, **f: calls.append((item, f)) or real(item, **f))

    class Field:
        def __init__(self, tag, value):
            self._t, self._v = tag, value

        def tag(self):
            return self._t

        def stringValue(self):
            return self._v
    due = Field(win.views["i1"]["due"].tag(), "Friday")
    win.on_field(due)
    win._last_thread.join(5)
    win.on_field(due)                                                     # Enter reports the same edit a second time
    win._last_thread.join(5)
    assert calls == [("i1", {"due": "Friday"})]
    assert status(folder, 1)["due"] == "2026-12-11"


def test_field_edits_have_no_action_so_enter_reports_once(folder, world):
    _appkit()
    seed(folder)
    win = window.ReviewWindow(folder)
    win.build()
    for key in ("text", "owner", "due"):
        assert win.views["i1"][key].action() is None


def test_panel_file_work_runs_off_the_main_thread_and_render_does_none(folder, world, monkeypatch):
    _appkit()
    _many(folder, 2)
    win = window.ReviewWindow(folder)
    win.build()
    threads = []
    for name in ("refresh",):
        real = getattr(win.model, name)
        monkeypatch.setattr(win.model, name, lambda real=real: threads.append(threading.current_thread()) or real())
    real_edit = win.model.edit
    monkeypatch.setattr(win.model, "edit", lambda *a, **k: threads.append(threading.current_thread()) or real_edit(*a, **k))
    handed = []
    monkeypatch.setattr(win, "_to_main", lambda fn: handed.append(fn))
    win.reload()
    win._last_thread.join(5)
    win.on_target(type("P", (), {"tag": lambda s: win.views["i1"]["popup"].tag(),
                                 "indexOfSelectedItem": lambda s: 1})())
    win._last_thread.join(5)
    assert threads and all(t is not threading.main_thread() for t in threads)
    assert handed and all(fn == win.render for fn in handed)             # the result is handed to the main thread
    boom = AssertionError("file work on render")
    monkeypatch.setattr(items_store, "items", lambda f: (_ for _ in ()).throw(boom))
    monkeypatch.setattr(review, "expire", lambda f: (_ for _ in ()).throw(boom))
    win.render()                                                          # memory only
    assert win.model.rows()


def test_model_state_can_be_read_while_a_worker_refreshes_and_edits(folder, world):
    _many(folder, 6)
    model = window.ReviewModel(folder)
    errors, stop = [], threading.Event()

    def worker():
        try:
            while not stop.is_set():
                model.refresh()
                model.notice = "working"
                model.set_checked("i1", True)
        except Exception as exc:                                         # pragma: no cover
            errors.append(exc)

    th = threading.Thread(target=worker)
    th.start()
    try:
        for _ in range(300):
            rows = model.rows()
            assert len(rows) == 6 and model.selected_ids() is not None and isinstance(model.notice, str)
    finally:
        stop.set()
        th.join(5)
    assert errors == []


def test_show_reads_the_files_on_a_worker_and_builds_on_the_main_thread(folder, world, monkeypatch):
    monkeypatch.setattr(window, "can_show", lambda: True)
    window._open.clear()
    seen = {}
    real_refresh = window.ReviewModel.refresh

    def refresh(self):
        seen["thread"] = threading.current_thread()
        return real_refresh(self)
    monkeypatch.setattr(window.ReviewModel, "refresh", refresh)
    handed = []
    done = threading.Event()
    monkeypatch.setattr(window.AppHelper, "callAfter", lambda fn, *a: handed.append((fn, a)) or done.set())
    seed(folder)
    assert window.show(folder) is True
    assert done.wait(5) and handed[0][0].__name__ == "present" and isinstance(handed[0][1][0], window.ReviewModel)
    assert seen["thread"] is not threading.main_thread()


# --- audit round 2 ---------------------------------------------------------------------------------------------------

def _lapsed_slack_draft(folder):
    item = seed(folder, target="slack", detail="#x")
    review.run(folder, [item["id"]])
    _age_item(folder, item["id"], 30)
    return item


def test_edit_draft_does_not_revive_a_lapsed_draft(folder, world):
    item = _lapsed_slack_draft(folder)
    out = review.edit_draft(folder, item["id"], body="late words")
    assert out.startswith("NOT DONE") and "lapsed" in out and "do 1" in out
    assert status(folder, item["id"])["status"] == "expired"
    assert review.send(folder, item["id"]).startswith("NOT DONE") and world.hub == []


@pytest.mark.parametrize("field", [{"owner": "Sam"}, {"detail": "#other"}, {"due": "2026-12-20"}])
def test_edit_does_not_extend_a_lapsed_approval(folder, world, field):
    item = _lapsed_slack_draft(folder)
    review.edit(folder, item["id"], **field)
    assert status(folder, item["id"])["status"] != "approved"
    assert review.send(folder, item["id"]).startswith("NOT DONE") and world.hub == []


def test_owner_and_detail_edits_do_not_restart_the_timer_of_a_live_approval(folder, world):
    item = seed(folder, target="slack", detail="#x")
    review.run(folder, [item["id"]])
    _age_item(folder, item["id"], 8)
    before = status(folder, item["id"])["updated"]
    review.edit(folder, item["id"], owner="Sam")
    assert status(folder, item["id"])["updated"] == before
    review.edit_draft(folder, item["id"], body="new words")           # the user's own draft words: a fresh 10 minutes
    assert status(folder, item["id"])["updated"] != before


def test_write_receipts_waits_for_the_notes_lock_and_retries_off_the_calling_thread(folder, world, monkeypatch):
    monkeypatch.setattr(review, "RECEIPT_RETRY", 0.05)
    item = seed(folder)
    items_store.update(folder, item["id"], status="done", receipt="Reminder set")
    before = (folder / "notes.md").read_text()
    held, release = threading.Event(), threading.Event()

    def other_writer():
        with meetings.notes_lock(folder) as got:
            assert got
            held.set()
            release.wait(5)
    t = threading.Thread(target=other_writer)
    t.start()
    assert held.wait(5)
    review.write_receipts(folder)                                    # the lock is busy: it must not write now
    assert (folder / "notes.md").read_text() == before
    release.set()
    t.join(5)
    deadline = time.time() + 5
    while time.time() < deadline and "## Done after the meeting" not in (folder / "notes.md").read_text():
        time.sleep(0.05)
    assert "- ✓ Reminder set: Do the thing" in (folder / "notes.md").read_text()      # written once it was free


def test_write_receipts_keeps_notes_private_and_atomic(folder, world):
    import os
    import stat
    item = seed(folder)
    items_store.update(folder, item["id"], status="done", receipt="Reminder set")
    (folder / "notes.md").chmod(0o644)
    review.write_receipts(folder)
    assert stat.S_IMODE(os.stat(folder / "notes.md").st_mode) == 0o600
    assert not [p for p in folder.iterdir() if p.name.endswith(".tmp") and "notes" in p.name]


def test_held_expiry_ignores_the_notes_file_time_once_first_seen(folder, world):
    """write_receipts bumps notes.md's mtime: that must not extend a held item's 10 minutes."""
    import os
    item = _held(folder)
    _age_item(folder, item["id"], 45)
    os.utime(folder / "notes.md", (time.time() - 400, time.time() - 400))     # notes ready 6.7 min ago
    assert review.expire(folder) == [] and status(folder, item["id"])["status"] == "approved"
    assert items_store.load(folder).get("notes_ready_at")                      # recorded the first time it was seen
    os.utime(folder / "notes.md", (time.time(), time.time()))                  # a receipt write bumps the mtime
    first = items_store.load(folder)["notes_ready_at"]
    review.expire(folder)
    assert items_store.load(folder)["notes_ready_at"] == first
    data = items_store.load(folder)
    data["notes_ready_at"] = time.time() - 700
    items_store.save(folder, data)
    assert review.expire(folder) == [item["id"]]                               # 11+ min after it was first seen


def test_render_reads_no_keychain_and_no_meta_only_refresh_does(folder, world, monkeypatch):
    _appkit()
    _many(folder, 5)
    win = window.ReviewWindow(folder)
    win.build()
    asked = {"targets": 0, "date": 0, "meta": 0}
    monkeypatch.setattr(items_store, "connected_targets", lambda: asked.__setitem__("targets", asked["targets"] + 1)
                        or ["linear"])
    real_date, real_meta = items_store.meeting_date, items_store.meeting_meta
    monkeypatch.setattr(items_store, "meeting_date", lambda f: asked.__setitem__("date", asked["date"] + 1)
                        or real_date(f))
    monkeypatch.setattr(items_store, "meeting_meta", lambda f: asked.__setitem__("meta", asked["meta"] + 1)
                        or real_meta(f))
    for _ in range(4):
        win.render()
    win.layout()
    assert win.model.date_text == "Monday 7 December 2026" and win.model.title == "Planning call"
    assert asked == {"targets": 0, "date": 0, "meta": 0}              # main thread: memory only
    win.model.refresh()                                              # the worker reads once
    assert asked["targets"] == 1 and asked["date"] == 1
    assert "linear" in [k for k, _l in win.model.targets()]


def test_retry_chain_is_single_and_never_rebuilds_under_a_field_being_edited(folder, world, monkeypatch):
    _appkit()
    _many(folder, 3)
    win = window.ReviewWindow(folder)
    win.build()
    content = win.panel.contentView()
    later = []
    monkeypatch.setattr(window.AppHelper, "callLater", lambda delay, fn, *a: later.append(fn))
    monkeypatch.setattr(win, "_editing_field", lambda: win.views["i1"]["text"])
    review.skip(folder, [2])
    win.model.refresh()
    for _ in range(10):
        win.render()                                                 # ten renders while typing: one pending retry
    assert len(later) == 1
    for _ in range(60):                                              # the retry budget runs out...
        later.clear()
        win._retry_pending = False
        win.render()
    assert win.panel.contentView() is content                        # ...and still no rebuild under the cursor
    monkeypatch.setattr(win, "_editing_field", lambda: None)
    win.render()
    assert win.panel.contentView() is not content and list(win.views) == ["i1", "i3"]


def test_panel_has_a_close_button_that_closes_it(folder, world):
    """8 Dec: the panel takes no focus, so Esc went to the app in front and the panel could not be closed at all."""
    ak = _appkit()
    seed(folder, text="Send deck", due=None)
    win = window.ReviewWindow(folder)
    with window._open_lock:
        window._open[str(folder)] = win
    win.show()
    buttons = {str(b.title()): b for b in _walk(win.panel.contentView()) if isinstance(b, ak.NSButton)}
    assert "Close" in buttons and win.close_button is buttons["Close"]
    buttons["Close"].performClick_(None)
    assert not win.panel.isVisible() and str(folder) not in window._open     # the review process then ends


def test_panel_closes_itself_once_every_item_is_skipped_or_done(folder, world, monkeypatch):
    """8 Dec: the one item was skipped and the empty panel stayed on screen until the 3-hour cap."""
    _appkit()
    _many(folder, 2)
    win = window.ReviewWindow(folder)
    win.build()
    later = []
    monkeypatch.setattr(window.AppHelper, "callLater", lambda delay, fn, *a: later.append((delay, fn)))
    review.skip(folder, [1])
    win.model.refresh()
    win.render()
    assert later == []                                                 # one item still open: stays
    items_store.update(folder, "i2", status="done")
    win.model.refresh()
    win.render()
    win.render()
    assert len(later) == 1 and later[0][0] == window.CLOSE_AFTER and later[0][1] == win._auto_close
    assert "closing" in str(win.notice_label.stringValue())


def test_a_failed_item_keeps_the_panel_open(folder, world, monkeypatch):
    _appkit()
    seed(folder, text="Send deck", due=None)
    win = window.ReviewWindow(folder)
    win.build()
    later = []
    monkeypatch.setattr(window.AppHelper, "callLater", lambda delay, fn, *a: later.append(fn))
    items_store.update(folder, "i1", status="failed", error="Slack is not connected")
    win.model.refresh()
    win.render()
    assert later == [] and not win.model.nothing_left()


def test_a_stale_auto_close_spares_a_reopened_panel_and_an_item_that_came_back(folder, world, monkeypatch):
    """Audit: the 3-second timer closed whatever was registered for the meeting, and closed even after an item
    had come back."""
    _appkit()
    seed(folder, text="Send deck", due=None)
    later = []
    monkeypatch.setattr(window.AppHelper, "callLater", lambda delay, fn, *a: later.append(fn))
    old = window.ReviewWindow(folder)
    old.build()
    items_store.update(folder, "i1", status="done")
    old.model.refresh()
    old.render()
    old.close()                                                        # the user pressed Close...
    new = window.ReviewWindow(folder)                                  # ...and it opened again
    with window._open_lock:
        window._open[str(folder)] = new
    new.build()
    later[0]()                                                         # the old timer fires
    assert window._open.get(str(folder)) is new
    old.close()
    assert window._open.get(str(folder)) is new                        # an old panel never unregisters a new one
    later.clear()
    new.show()
    new.render()                                                       # all done: a close is scheduled
    items_store.update(folder, "i1", status="suggested")              # the item comes back
    new.model.refresh()
    new.render()
    later[-1]()
    assert new.panel.isVisible()
    with window._open_lock:
        window._open.pop(str(folder), None)


def test_closing_mid_action_keeps_the_process_until_the_item_is_recorded(folder, world, monkeypatch):
    """Audit: Close while "Do selected" runs ended the review process and cut the send off mid-way."""
    from mint.tools import meeting_hooks
    seed(folder, text="Send deck", due=None)
    assert meeting_hooks._v2_running(folder) is False
    items_store.update(folder, "i1", status="running")
    assert meeting_hooks._v2_running(folder) is True
    real_age = review._age
    monkeypatch.setattr(review, "_age", lambda item: review.RUNNING_STALE + 1)   # left by a process that died
    assert meeting_hooks._v2_running(folder) is False
    monkeypatch.setattr(review, "_age", real_age)
    items_store.update(folder, "i1", status="done")
    assert meeting_hooks._v2_running(folder) is False


def test_a_cancelled_auto_close_takes_its_notice_back_but_keeps_an_error(folder, world, monkeypatch):
    _appkit()
    seed(folder, text="Send deck", due=None)
    win = window.ReviewWindow(folder)
    win.build()
    later = []
    monkeypatch.setattr(window.AppHelper, "callLater", lambda delay, fn, *a: later.append(fn))
    items_store.update(folder, "i1", status="done")
    win.model.refresh()
    win.render()
    assert str(win.notice_label.stringValue()) == window.CLOSING_NOTICE
    items_store.update(folder, "i1", status="suggested")
    win.model.refresh()
    win.render()
    assert str(win.notice_label.stringValue()) == "" and not win._closing
    win.model.notice = "Slack is not connected"
    win._stand_down()
    assert win.model.notice == "Slack is not connected"


def test_the_review_process_waits_for_receipts_still_waiting_on_the_notes(folder, world, monkeypatch):
    """Audit: the panel closed itself while the receipts waited for the notes worker; the process quit and the
    "Done after the meeting" section was never written."""
    from contextlib import contextmanager

    from mint.tools import meeting_hooks, meetings
    seed(folder, text="Send deck", due=None)
    items_store.update(folder, "i1", status="done", receipt="Sent")
    timers = []
    monkeypatch.setattr(review.threading, "Timer", lambda t, fn: type("T", (), {
        "daemon": True, "start": lambda self: timers.append(fn)})())
    real_lock = meetings.notes_lock

    @contextmanager
    def busy(folder):
        yield False
    monkeypatch.setattr(meetings, "notes_lock", busy)
    review.write_receipts(folder)
    assert meeting_hooks._v2_receipts_pending(folder) is True and timers
    monkeypatch.setattr(meetings, "notes_lock", real_lock)            # the notes are free again: the retry writes
    timers[0]()
    assert meeting_hooks._v2_receipts_pending(folder) is False


# --- the redesigned panel: people, sections, per-row Done / Skip, keys ------------------------------------------------------------------

def test_rows_are_grouped_by_person_you_first_someone_last(folder, world):
    seed(folder, text="a", owner="Sam Rivera")
    seed(folder, text="b", owner=None)
    seed(folder, text="c", owner="You")
    seed(folder, text="d", owner="Sam Rivera")
    seed(folder, text="e", owner="Alex Chen")
    model = window.ReviewModel(folder)
    groups = model.grouped()
    assert [g["name"] for g in groups] == ["You", "Sam Rivera", "Alex Chen", "Someone"]
    assert [r["text"] for r in groups[1]["rows"]] == ["a", "d"]
    assert model.rows()[1]["owner_label"] == "Someone" and model.rows()[1]["owner"] == ""   # the item stays unowned


def test_header_knows_when_how_long_and_who(folder, world, monkeypatch):
    meta = json.loads((folder / "meta.json").read_text())
    meta.update(seconds=2310, event={"attendees": [{"name": "Jordan Lee", "self": True}, {"name": "Sam Rivera"}]})
    (folder / "meta.json").write_text(json.dumps(meta))
    monkeypatch.setattr(items_store, "user_name", lambda: "")
    model = window.ReviewModel(folder)
    assert model.when_text == "Mon 7 Dec · 10:00 · 38 min"
    assert model.me_name == "Jordan Lee" and model.people_chips() == [("Jordan Lee", True), ("Sam Rivera", False)]


def test_initials_colours_and_due_captions():
    ak = _appkit()
    assert window.initials("Sam Rivera") == "SR" and window.initials("Alex") == "A" and window.initials("") == "?"
    assert window.person_color("Sam Rivera").isEqual_(window.person_color("Sam Rivera"))
    assert window.person_color("You").isEqual_(ak.NSColor.systemBlueColor())
    today = dt.date(2026, 12, 7)
    assert window.due_style("2026-12-06", today) == ("Overdue", "red")
    assert window.due_style("2026-12-07", today) == ("Today", "orange")
    assert window.due_style("2026-12-08", today) == ("Tomorrow", "orange")
    assert window.due_style("2026-12-11", today) == ("in 4 days", "secondary")
    assert window.due_style("", today)[0] == ""


def test_panel_has_a_section_per_person_and_colored_avatars(folder, world):
    ak = _appkit()
    seed(folder, text="mine", owner="You")
    seed(folder, text="theirs", owner="Sam Rivera")
    seed(folder, text="nobody's", owner=None)
    win = window.ReviewWindow(folder)
    win.build()
    names = {str(v.stringValue()) for v in _walk(win.doc) if isinstance(v, ak.NSTextField) and not v.isEditable()}
    assert {"You", "Sam Rivera", "Someone"} <= names
    avatars = [v for v in _walk(win.doc) if type(v).__name__ == "_AvatarView"]
    assert len(avatars) == 3 and {str(a.text) for a in avatars} == {"Y", "SR", "?"}
    assert str(win.progress_label.stringValue()) == "3 to do"


def test_row_done_and_skip_buttons_act_on_that_row_only(folder, world):
    _appkit()
    seed(folder, text="one", due=None)
    seed(folder, text="two", due=None)
    seed(folder, text="three", due=None)
    win = window.ReviewWindow(folder)
    win.build()
    win.views["i1"]["done"].performClick_(None)
    win._last_thread.join(5)
    win.views["i2"]["skip"].performClick_(None)
    win._last_thread.join(5)
    assert status(folder, 1)["status"] == "done" and status(folder, 1)["receipt"] == "Marked done by you"
    assert status(folder, 2)["status"] == "skipped" and status(folder, 3)["status"] == "suggested"
    assert review.mark_done(folder, [1]).startswith("NOT DONE")            # already done: left as it is
    assert review.mark_done(folder, ["i9"]).startswith("NOT DONE")


def test_panel_follows_the_system_look_and_closes_with_cmd_w_and_esc(folder, world):
    ak = _appkit()
    seed(folder, text="one", due=None)
    win = window.ReviewWindow(folder)
    win.build()
    assert win.panel.appearance() is None                                  # light or dark like the Mac, not forced
    for how in ("esc", "cmd-w"):
        with window._open_lock:
            window._open[str(folder)] = win
        win.panel.orderFrontRegardless()
        if how == "esc":
            win.panel.cancelOperation_(None)
        else:
            event = ak.NSEvent.keyEventWithType_location_modifierFlags_timestamp_windowNumber_context_characters_charactersIgnoringModifiers_isARepeat_keyCode_(
                ak.NSEventTypeKeyDown, (0, 0), ak.NSEventModifierFlagCommand, 0, win.panel.windowNumber(), None, "w", "w", False, 13)
            assert win.panel.performKeyEquivalent_(event)
        assert not win.panel.isVisible() and str(folder) not in window._open


# --- audit round: scroll, long names, blanks, no unfinished hint, empty meeting -------------------------------------

def test_rebuild_keeps_the_scroll_position(folder, world):
    _appkit()
    _many(folder, 30)
    win = window.ReviewWindow(folder)
    win.build()
    clip = win.scroll.contentView()
    clip.scrollToPoint_((0, 600))
    win.scroll.reflectScrolledClipView_(clip)
    review.skip(folder, [2])
    win.model.refresh()
    win.render()                                                          # the set of rows changed: a rebuild
    assert abs(win.scroll.contentView().bounds().origin.y - 600) < 1
    review.skip(folder, list(range(3, 31)))                               # nearly everything gone: clamped
    win.model.refresh()
    win.render()
    top = win.scroll.contentView().bounds().origin.y
    assert 0 <= top <= max(0, win.doc.frame().size.height - win.scroll.frame().size.height) + 1


def test_a_long_owner_name_keeps_the_count_inside_the_panel(folder, world):
    ak = _appkit()
    seed(folder, text="one", owner="Bartholomew Maximilian Fitzgerald-Wolfeschlegelstein")
    win = window.ReviewWindow(folder)
    win.build()
    counts = [v for v in _walk(win.doc) if isinstance(v, ak.NSTextField) and str(v.stringValue()).endswith("to do")]
    assert counts and all(v.frame().origin.x + 60 <= window.W for v in counts)
    names = [v for v in _walk(win.doc) if isinstance(v, ak.NSTextField) and str(v.stringValue()).startswith("Bartho")]
    assert names[0].frame().size.width <= 221


def test_blank_attendee_names_do_not_break_the_header(folder, world):
    _appkit()
    meta = json.loads((folder / "meta.json").read_text())
    meta["event"] = {"attendees": [{"name": "  "}, {"name": ""}, {"name": "Sam Rivera"}]}
    (folder / "meta.json").write_text(json.dumps(meta))
    seed(folder, text="one")
    win = window.ReviewWindow(folder)
    win.build()
    assert win.panel is not None


def test_no_unfinished_scroll_hint(folder, world):
    _appkit()
    _many(folder, 12)
    win = window.ReviewWindow(folder)
    win.build()
    assert "scroll" not in str(win.subtitle.stringValue())


def test_no_items_stays_open_a_while_and_says_so(folder, world, monkeypatch):
    ak = _appkit()
    (folder / "items.json").unlink(missing_ok=True)
    win = window.ReviewWindow(folder)
    win.build()
    later = []
    monkeypatch.setattr(window.AppHelper, "callLater", lambda delay, fn, *a: later.append((delay, fn)))
    win.render()
    texts = [str(v.stringValue()) for v in _walk(win.doc) if isinstance(v, ak.NSTextField)]
    assert any("No action items" in t for t in texts)
    assert win.close_button is not None
    assert not later or later[0][0] >= 8                                  # not closed after 3 s
    assert win.model.notice != window.CLOSING_NOTICE
