# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Found in review: things kept twice, run twice or thrown away although they could be read."""
import json
import sqlite3
import time

import pytest

from mint.agents import team
from mint.knowledge import memory, screen_memory
from mint.tools import automations, everyday


class _Event:
    def __init__(self, ident, begins, minutes=60):
        self.ident, self.begins, self.ends = ident, begins, begins + 60 * minutes

    def eventIdentifier(self):
        return self.ident

    def title(self):
        return "Standup"

    def isAllDay(self):
        return False

    def startDate(self):
        begins = self.begins
        return type("D", (), {"timeIntervalSince1970": lambda self: begins})()


@pytest.fixture
def calendar(monkeypatch, tmp_path):
    """A calendar that, like the real one, gives every event that overlaps the time asked about."""
    pytest.importorskip("EventKit")
    events = []

    class Store:
        def predicateForEventsWithStartDate_endDate_calendars_(self, start, end, _):
            return start.timeIntervalSince1970(), end.timeIntervalSince1970()

        def eventsMatchingPredicate_(self, span):
            return [e for e in events if e.begins < span[1] and e.ends > span[0]]

    monkeypatch.setattr(everyday, "_event_store", lambda kind: (Store(), ""))
    monkeypatch.setattr(automations, "PATH", tmp_path / "automations.json", raising=False)
    monkeypatch.setattr(automations, "_fired_events", {})
    monkeypatch.setattr(automations, "_looked", {})
    ran = []
    rows = {}
    monkeypatch.setattr(automations, "load", lambda: json.loads(rows.get("saved", "[]")))
    monkeypatch.setattr(automations, "save", lambda r: rows.update(saved=json.dumps(r)))
    monkeypatch.setattr(automations, "halted", lambda: False)
    monkeypatch.setattr(automations, "_dispatch", lambda auto, detail="": ran.append(auto["id"]))
    return events, ran


def _auto(**more):
    return {"id": "e1", "name": "notes", "trigger": {"type": "before_event", "minutes": 10},
            "action": {"how": "notify", "text": "open the notes"}, "enabled": True, "runs": [], **more}


def _restart(monkeypatch):
    monkeypatch.setattr(automations, "_fired_events", {})
    monkeypatch.setattr(automations, "_looked", {})


def test_a_meeting_is_not_announced_again_after_a_restart(calendar, monkeypatch):
    events, ran = calendar
    now = time.time()
    events.append(_Event("a", now + 300))
    automations.save([_auto(next_run=now - 1)])
    automations._tick()
    assert ran == ["e1"]
    _restart(monkeypatch)                                   # five minutes before the meeting
    automations._tick()
    automations._tick()
    assert ran == ["e1"]


def test_a_meeting_under_way_starts_nothing(calendar):
    events, ran = calendar
    now = time.time()
    events.append(_Event("a", now - 120))
    automations.save([_auto(next_run=now + 7000)])
    automations._tick()
    automations._tick()
    assert ran == []
    events.append(_Event("b", now + 1800))                  # ... and one added later is still noticed
    automations._looked.clear()
    automations._tick()
    assert abs(automations.load()[0]["next_run"] - (now + 1200)) < 5


def test_a_damaged_search_index_does_not_cost_the_captures(tmp_path):
    store = screen_memory.Store(tmp_path)
    if not store.fts:
        pytest.skip("no FTS5")
    for i in range(200):
        store.add({"t": time.time() - i, "app": "Notes", "title": f"page {i}", "text": f"kayak {i} " * 60,
                   "hash": str(i)}, thumb=b"jpg")
    store.close()
    conn = sqlite3.connect(store.path)
    conn.execute("UPDATE captures_fts_data SET block = "
                 "CAST(substr(replace(hex(zeroblob(8192)), '00', 'Z'), 1, length(block)) AS BLOB) WHERE id > 10")
    conn.commit()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    store = screen_memory.Store(tmp_path)
    assert store.search("kayak")
    assert store.count() == 200 and len(list(store.thumbs.rglob("*.jpg"))) == 200
    store.add({"t": time.time(), "app": "Notes", "title": "new", "text": "walrus", "hash": "n"})
    assert len(store.search("walrus")) == 1                 # new captures go into the new index
    store.close()


def test_two_readers_of_a_damaged_memory_bank_keep_the_damaged_one(tmp_path, monkeypatch):
    bank = tmp_path / "bank.json"
    monkeypatch.setattr(memory, "BANK", bank)
    monkeypatch.setattr(memory, "_p", lambda name: tmp_path / name)
    (tmp_path / "backups").mkdir()
    (tmp_path / "backups" / "bank-2026-01-01.json").write_text('[{"id": "old", "kind": "fact", "text": "old"}]')
    bank.write_text('[{"id": "newest", "kind": "fact", "te')
    first, second = memory._set_aside("damaged"), memory._set_aside("damaged")
    assert [n["id"] for n in first] == [n["id"] for n in second] == ["old"]
    kept = list(tmp_path.glob("bank.json.broken-*"))
    assert len(kept) == 1 and "newest" in kept[0].read_text()


def test_the_team_still_finds_work_from_before_its_log_was_turned_over(tmp_path, monkeypatch):
    log = tmp_path / "experience.jsonl"
    monkeypatch.setattr(team, "EXPERIENCE", log)
    old = {"at": "2026-01-01T10:00", "agent": "Cody", "task": "build the kayak website", "result": "done", "files": []}
    log.with_name(log.name + ".1").write_text(json.dumps(old) + "\n")
    log.write_text("")
    assert "kayak website" in team.recall("change the kayak website")
