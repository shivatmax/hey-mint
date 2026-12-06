# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
# ruff: noqa: RUF059, DTZ005, DTZ006, DTZ011
"""meeting_context: the calendar event, the index and search, people, the brief, the watch's timing, speaker names."""
import datetime as dt
import json
import time

import pytest

try:
    from mint.tools import meeting_context as mc
except ImportError:
    try:
        from mint.tools import meeting_context as mc
    except ImportError:
        from mint import meeting_context as mc

def _real(flat: str, packaged: str):
    """An existing Mint module by its packaged name (the public repo) or its flat name (the source tree)."""
    import importlib
    try:
        return importlib.import_module(packaged)
    except ImportError:
        return importlib.import_module(f"mint.{flat}")



# --- fakes for EventKit -------------------------------------------------------------------------------------

class URL:
    def __init__(self, text):
        self.text = text

    def absoluteString(self):
        return self.text


class Date:
    def __init__(self, ts):
        self.ts = ts

    def timeIntervalSince1970(self):
        return self.ts


class Person:
    def __init__(self, name, email, me=False, kind=1, status=0):
        self._n, self._e, self._me, self._k, self._s = name, email, me, kind, status

    def name(self):
        return self._n

    def URL(self):
        return URL("mailto:" + self._e) if self._e else None

    def isCurrentUser(self):
        return self._me

    def participantType(self):
        return self._k

    def participantStatus(self):
        return self._s


class Ev:
    def __init__(self, title, start, end, attendees=(), organizer=None, location="", notes="", url=None,
                 all_day=False, ident="E1"):
        self.__dict__.update(t=title, b=start, e=end, a=list(attendees), o=organizer, loc=location, n=notes,
                             u=url, ad=all_day, i=ident)

    def title(self): return self.t
    def startDate(self): return Date(self.b)           
    def endDate(self): return Date(self.e)             
    def attendees(self): return self.a                 
    def organizer(self): return self.o                 
    def location(self): return self.loc                
    def notes(self): return self.n
    def URL(self): return URL(self.u) if self.u else None
    def isAllDay(self): return self.ad                 
    def eventIdentifier(self): return self.i           


ME = Person("Sam Doe", "sam@acme.test", me=True)
RAHUL = Person("Rahul", "rahul@acme.test")
ALEX = Person("Alex", "alex@client.test")


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    support = tmp_path / "support"
    support.mkdir()
    root = tmp_path / "Meetings"
    root.mkdir()
    monkeypatch.setattr(mc, "support_dir", lambda: support)
    monkeypatch.setattr(mc, "meetings_root", lambda: root)
    prefs = {}
    monkeypatch.setattr(mc, "_pref", lambda k, d: prefs.get(k, d))
    mc._cache.clear()
    mc.env_prefs = prefs
    return root


def make(root, name, title, notes="", transcript="", event=None, **meta):
    folder = root / name
    folder.mkdir()
    data = {"title": title, "started": name[:10] + "T10:00:00", **meta}
    if event:
        data["event"] = event
    (folder / "meta.json").write_text(json.dumps(data))
    if notes:
        (folder / "notes.md").write_text(notes)
    if transcript:
        (folder / "transcript.md").write_text(transcript)
    return folder


def ago(days):
    return (dt.date.today() - dt.timedelta(days=days)).isoformat()


NOTES = """# Pricing sync
**Date:** x · **Length:** 20 min
**Attendees:** You, Rahul, Alex

## Summary
We discussed the new pricing tiers and the launch plan.

## Decisions
- Ship the Pro tier at 29 dollars [3:10]

## Action items
- [ ] **Rahul** - send the revised pricing deck (due Friday) [5:00]
- [ ] **You** - book the launch review [6:00]
- [x] **Alex** - share the contract

## Key points
### Pricing
- Competitors charge more.
"""


# --- the event ----------------------------------------------------------------------------------------------

def test_parse_event_attendees_self_external_and_link():
    now = time.time()
    ev = Ev("Pricing", now, now + 1800, [ME, RAHUL, ALEX, Person("Room 4", "room@acme.test", kind=2)],
            organizer=ME, location="Room 4", notes="Join: <https://meet.google.com/abc-defg-hij>. Agenda below",
            ident="X9")
    e = mc.parse_event(ev)
    assert e["id"] == "X9" and e["title"] == "Pricing" and e["organizer"] == "Sam Doe"
    assert [(p["name"], p["self"]) for p in e["attendees"]] == [("Sam Doe", True), ("Rahul", False), ("Alex", False)]
    assert e["attendees"][1]["email"] == "rahul@acme.test"
    assert e["external"] is True                      # alex@client.test is not acme.test
    assert e["url"] == "https://meet.google.com/abc-defg-hij"
    assert e["end"] > e["start"]


def test_internal_only_is_not_external_and_url_field_wins():
    now = time.time()
    e = mc.parse_event(Ev("Standup", now, now + 900, [ME, RAHUL], url="https://zoom.us/j/12345?pwd=a",
                          location="https://meet.google.com/aaa-bbbb-ccc"))
    assert e["external"] is False and e["url"] == "https://zoom.us/j/12345?pwd=a"
    assert mc.parse_event(Ev("Lunch", now, now + 900, [ME], location="Cafe 12"))["url"] == ""


def test_no_own_domain_known_means_external_so_mint_asks():
    now = time.time()
    # own domains unknown (nobody flagged self, pref unset) and attendees have emails: consent-safe, treat as external
    assert mc.parse_event(Ev("x", now, now + 60, [RAHUL, ALEX]))["external"] is True
    mc.env_prefs["meeting_own_domains"] = "acme.test"
    assert mc.parse_event(Ev("x", now, now + 60, [RAHUL, ALEX]))["external"] is True
    assert mc.parse_event(Ev("x", now, now + 60, [RAHUL]))["external"] is False
    mc.env_prefs.clear()
    assert mc.parse_event(Ev("x", now, now + 60, [Person("No Mail", "")]))["external"] is False   # no emails at all


def test_event_now_picks_current_call_and_never_raises(monkeypatch):
    now = time.time()
    evs = [Ev("Block", now - 600, now + 600, [ME], ident="a"),
           Ev("Sync", now - 300, now + 900, [ME, RAHUL], location="https://meet.google.com/aaa-bbbb-ccc", ident="b"),
           Ev("Later", now + 3600, now + 5000, [ME, RAHUL], ident="c"),
           Ev("All day", now - 9000, now + 90000, all_day=True, ident="d"),
           Ev("Declined", now - 100, now + 900, [Person("Sam Doe", "sam@acme.test", me=True, status=3), RAHUL],
              ident="e")]
    monkeypatch.setattr(mc, "_fetch_raw", lambda t0, t1: evs)
    assert mc.event_now()["id"] == "b"
    soon = [Ev("Soon", now + 240, now + 2000, [ME, RAHUL], ident="s")]
    mc._cache.clear()
    monkeypatch.setattr(mc, "_fetch_raw", lambda t0, t1: soon)
    assert mc.event_now(5)["id"] == "s"
    mc._cache.clear()
    assert mc.event_now(2) is None                    # starts in 4 minutes: outside a 2-minute window

    def boom(t0, t1):
        raise RuntimeError("no calendar")
    mc._cache.clear()
    monkeypatch.setattr(mc, "_fetch_raw", boom)
    assert mc.event_now() is None


def test_event_now_is_cached_for_a_minute(monkeypatch):
    calls = []
    now = time.time()
    monkeypatch.setattr(mc, "_fetch_raw", lambda a, b: calls.append(1) or [Ev("S", now - 10, now + 900, [ME, RAHUL])])
    mc.event_now()
    mc.event_now()
    assert len(calls) == 1


def test_attach_event_keeps_other_fields(env):
    folder = make(env, "2026-12-01 10.00 Sync", "Sync", app="zoom", rule="auto", auto=True, template="general")
    event = {"id": "E1", "title": "Sync", "start": "2026-12-01T10:00:00", "end": "2026-12-01T10:30:00",
             "attendees": [{"name": "Rahul", "email": "r@x.test", "self": False}], "organizer": "Sam", "url": "",
             "external": False, "junk": 1}
    assert mc.attach_event(folder, event)
    meta = json.loads((folder / "meta.json").read_text())
    assert meta["app"] == "zoom" and meta["auto"] is True and meta["template"] == "general" and meta["title"] == "Sync"
    assert meta["event"]["id"] == "E1" and "junk" not in meta["event"]
    assert not list(folder.glob("*.tmp"))
    assert mc.attach_event(folder, None) is False


# --- index and search -----------------------------------------------------------------------------------------

def build(env):
    ev = {"id": "E1", "title": "Pricing sync", "attendees": [
        {"name": "Rahul", "email": "rahul@acme.test", "self": False}, {"name": "Sam Doe", "email": "", "self": True}]}
    a = make(env, f"{ago(40)} 10.00 Pricing sync", "Pricing sync", NOTES, "[0:01] **You:** pricing tiers", event=ev)
    b = make(env, f"{ago(2)} 10.00 Pricing sync", "Pricing sync", NOTES.replace("29 dollars", "39 dollars"), event=ev)
    c = make(env, f"{ago(1)} 15.00 Hiring", "Hiring", "# Hiring\n**Attendees:** You, Priyanka\n\n## Summary\n"
             "Reviewed two candidates for the design role.\n\n## Decisions\n- None recorded.\n\n"
             "## Action items\n- [ ] **Unassigned** - schedule onsite\n")
    return a, b, c


def test_search_ranks_recent_and_filters(env):
    a, b, c = build(env)
    hits = mc.search("pricing tier")
    assert [h["folder"] for h in hits][:2] == [str(b), str(a)]       # same text, the newer one first
    assert "pricing" in hits[0]["snippet"].lower() or "Pricing" in hits[0]["snippet"]
    assert [h["title"] for h in mc.search("design candidates")] == ["Hiring"]
    assert mc.search("pricing", days=10)[0]["folder"] == str(b) and len(mc.search("pricing", days=10)) == 1
    assert mc.search("zzzznothing") == []
    assert mc.search("") == []


def test_search_date_words(env):
    a, b, c = build(env)
    yesterday = mc.search("what happened yesterday")
    assert [h["title"] for h in yesterday] == ["Hiring"]
    assert [h["folder"] for h in mc.search(f"pricing {ago(40)}")] == [str(a)]
    assert mc.search("pricing today") == []
    ranges, rest = mc.date_ranges("what did Rahul promise last week", today=dt.date(2026, 12, 9))   # a Wednesday
    assert ranges == [(dt.date(2026, 11, 30), dt.date(2026, 12, 6))] and "week" not in rest
    ranges, _ = mc.date_ranges("on tuesday", today=dt.date(2026, 12, 9))
    assert ranges == [(dt.date(2026, 12, 8),) * 2]
    ranges, _ = mc.date_ranges("last tuesday", today=dt.date(2026, 12, 8))                           # a Tuesday
    assert ranges == [(dt.date(2026, 12, 1),) * 2]


def test_search_person_filter_and_people(env):
    a, b, c = build(env)
    assert {h["folder"] for h in mc.search("", person="rahul")} == {str(a), str(b)}
    assert [h["folder"] for h in mc.search("pricing", person="priyanka")] == []
    assert [h["title"] for h in mc.search("candidates", person="Priyanka")] == ["Hiring"]
    info = mc.people("Rahul")
    assert [m["date"] for m in info["meetings"]] == [ago(2), ago(40)]
    texts = [i["text"] for i in info["open_items"]]
    assert any("revised pricing deck" in t for t in texts)
    assert not any("contract" in t for t in texts)                   # checked off
    assert mc.people("Nobody")["meetings"] == []


def test_reindex_is_idempotent_and_picks_up_changes(env):
    a, b, c = build(env)
    assert mc.reindex_all() == 3
    assert mc.reindex_all() == 0
    assert mc.index(a) is False
    time.sleep(0.01)
    (c / "notes.md").write_text("# Hiring\n\n## Summary\nOffer sent to the finalist.\n")
    assert mc.index(c) is True
    assert [h["title"] for h in mc.search("finalist")] == ["Hiring"]
    assert mc.search("onsite") == []                                 # old text gone
    import shutil
    shutil.rmtree(c)
    mc.reindex_all(force=True)
    assert mc.search("finalist") == []


def test_answer_block_has_relevant_lines(env):
    build(env)
    block = mc.answer("what did Rahul promise about the pricing deck")
    assert "Pricing sync" in block and "revised pricing deck" in block
    assert mc.answer("zzzznothing") == ""


def test_facts_and_remember_deduped(env, monkeypatch):
    a, b, c = build(env)
    fs = mc.facts(b)
    assert any(f.startswith("Decision in 'Pricing sync'") and "39 dollars" in f for f in fs)
    assert any("Rahul committed to: send the revised pricing deck" in f for f in fs)
    assert any(f.startswith("The user committed to: book the launch review") for f in fs)
    assert not any("contract" in f for f in fs)
    assert mc.facts(c) == []                                         # unassigned owner, no decisions
    saved = []
    membank = _real("membank", "mint.knowledge.memory")
    monkeypatch.setattr(membank, "add", lambda text, **kw: saved.append((text, kw)) or "ok")
    n = mc.remember(b)
    assert n == len(fs) and saved and saved[0][1]["kind"] == "episode" and saved[0][1]["day"] == ago(2)
    assert mc.remember(b) == 0                                       # each fact only once


def test_remember_off_by_pref(env):
    a, b, c = build(env)
    mc.env_prefs["meeting_facts_to_memory"] = False
    assert mc.remember(b) == 0


# --- the brief ------------------------------------------------------------------------------------------------

def test_brief_for_uses_last_meeting_decisions_and_open_items(env):
    a, b, c = build(env)
    event = {"id": "E2", "title": "Pricing sync", "start": dt.datetime.now().replace(microsecond=0).isoformat(),
             "attendees": [{"name": "Rahul", "email": "rahul@acme.test", "self": False}], "url": ""}
    text = mc.brief_for(event)
    assert ago(2) in text and "Ship the Pro tier at 39 dollars" in text
    assert "Still open" in text and "revised pricing deck" in text and "contract" not in text
    assert "Hiring" not in text
    assert mc.brief_for(None) == ""
    other = dict(event, title="Dinner", attendees=[{"name": "Zed", "email": "zed@x.test", "self": False}])
    assert mc.brief_for(other) == ""


def test_brief_reads_items_json_when_present(env):
    a, b, c = build(env)
    (b / "items.json").write_text(json.dumps({"version": 1, "meeting": b.name, "items": [
        {"id": "i1", "n": 1, "text": "Send the contract", "owner": "Rahul", "due": "2026-12-12", "status": "suggested"},
        {"id": "i2", "n": 2, "text": "Old thing", "owner": "Rahul", "due": None, "status": "done"}]}))
    text = mc.brief_for({"id": "z", "title": "Pricing sync", "start": dt.datetime.now().isoformat(), "attendees": []})
    assert "Send the contract" in text and "(due 2026-12-12)" in text and "Old thing" not in text
    assert text.count("revised pricing deck") == 1                  # only the older meeting (no items.json) falls back to its boxes


# --- the watch ------------------------------------------------------------------------------------------------

def _ev(i, start, attendees=2, url=""):
    return {"id": i, "title": i, "start": dt.datetime.fromtimestamp(start).isoformat(),
            "attendees": [{"name": "x", "email": "", "self": False}] * attendees, "url": url}


def test_next_fire_math():
    now = 1_800_000_000.0
    soon, later = _ev("a", now + 600), _ev("b", now + 3600)
    at, ev = mc.next_fire([later, soon], now, set())
    assert ev["id"] == "a" and at == pytest.approx(now + 540, abs=1)          # one minute before the start
    at, ev = mc.next_fire([later, soon], now, {mc._brief_key(soon)})
    assert ev["id"] == "b" and at == pytest.approx(now + 3540, abs=1)
    at, ev = mc.next_fire([_ev("c", now + 30)], now, set())
    assert at == now and ev["id"] == "c"                                      # already inside the minute: now
    assert mc.next_fire([_ev("d", now - 30)], now, set()) is None             # started already
    assert mc.next_fire([_ev("e", now + 600, attendees=1)], now, set()) is None   # a solo block
    assert mc.next_fire([_ev("f", now + 600, attendees=1, url="https://zoom.us/j/1")], now, set())
    assert mc.next_fire([], now, set()) is None


def test_fire_calls_hook_with_mode_and_link(monkeypatch):
    got = []
    monkeypatch.setattr(mc, "on_brief", lambda e, t, u, m: got.append((e["id"], t, u, m)))
    monkeypatch.setattr(mc, "brief_for", lambda e: "Last time: x")
    monkeypatch.setattr(mc, "_mode_for", lambda e: "auto")
    mc._fire({"id": "q", "url": "https://zoom.us/j/1"})
    assert got == [("q", "Last time: x", "https://zoom.us/j/1", "auto")]
    monkeypatch.setattr(mc, "on_brief", lambda *a: 1 / 0)
    mc._fire({"id": "q"})                                                     # a failing hook never escapes


def test_mode_comes_from_rules_when_present(monkeypatch):
    mode = mc._mode_for({"url": "https://zoom.us/j/1", "external": False})
    assert mode in ("auto", "ask", "never")


# --- speakers -------------------------------------------------------------------------------------------------

TRANSCRIPT = """# Sync

Monday · 20 min

[0:00] **You:** Hi, who is on the line?

[0:05] **Others:** Hi, it's Rahul here.

[0:20] **Others (2):** Thanks everyone.

[0:40] **Alex:** Already named.
"""


def _transcript_folder(env):
    ev = {"id": "E", "title": "Sync", "attendees": [{"name": "Sam Doe", "email": "", "self": True},
                                                      {"name": "Rahul Rao", "email": "", "self": False},
                                                      {"name": "Alex", "email": "", "self": False}]}
    return make(env, "2026-12-01 10.00 Sync", "Sync", transcript=TRANSCRIPT, event=ev)


def _numbers(prompt):
    return {ln.split(". ", 1)[1].split("]")[0] + "]": ln.split(".")[0] for ln in prompt.splitlines() if ". [" in ln}


def test_name_speakers_names_only_what_is_clear(env, monkeypatch):
    llm = _real("llm", "mint.core.llm")
    folder = _transcript_folder(env)
    seen = {}

    def think(prompt, models=None, **kw):
        seen["prompt"] = prompt
        n = _numbers(prompt)
        # line 0:05 is clear (first name only -> the invited full name); 0:20 is named wrongly; "x" is junk
        return {n["[0:05]"]: "rahul", n["[0:20]"]: "Mallory", n["[0:00]"]: "Alex", "x": "Bob", "99": "Alex"}
    monkeypatch.setattr(llm, "think", think)
    assert mc.name_speakers(folder) == 1
    text = (folder / "transcript.md").read_text()
    assert "**Rahul Rao:** Hi, it's Rahul here." in text
    assert "**Others (2):** Thanks everyone." in text                         # not an invited name: unchanged
    assert "**You:** Hi, who is on the line?" in text                         # never renames You
    assert "Rahul Rao, Alex" in seen["prompt"] and "Sam Doe" not in seen["prompt"]


def test_name_speakers_unclear_or_no_model_or_no_attendees(env, monkeypatch):
    llm = _real("llm", "mint.core.llm")
    folder = _transcript_folder(env)
    before = (folder / "transcript.md").read_text()
    monkeypatch.setattr(llm, "think", lambda *a, **k: {})
    assert mc.name_speakers(folder) == 0 and (folder / "transcript.md").read_text() == before
    monkeypatch.setattr(llm, "think", lambda *a, **k: None)
    assert mc.name_speakers(folder) == 0
    monkeypatch.setattr(llm, "think", lambda *a, **k: 1 / 0)
    assert mc.name_speakers(folder) == 0
    bare = make(env, "2026-12-02 10.00 Bare", "Bare", transcript=TRANSCRIPT)
    monkeypatch.setattr(llm, "think", lambda *a, **k: pytest.fail("no attendees: no model call"))
    assert mc.name_speakers(bare) == 0


# --- briefing and the tool ------------------------------------------------------------------------------------

def test_today_lines(env, monkeypatch):
    a, b, c = build(env)
    day = dt.date.today()
    rec = make(env, f"{day.isoformat()} 09.00 Standup", "Standup", NOTES, event={"id": "S1", "title": "Standup",
                                                                                 "attendees": []})
    base = dt.datetime.combine(day, dt.time(9, 0)).timestamp()
    evs = [Ev("Standup", base, base + 900, [ME, RAHUL, ALEX], ident="S1"),
           Ev("Design review", base + 7200, base + 9000, [ME, RAHUL], ident="S2")]
    monkeypatch.setattr(mc, "_fetch_raw", lambda t0, t1: evs)
    lines = mc.today()
    assert lines[0].startswith("9:00 AM Standup with 2 others - recorded, 2 open items")
    assert lines[1] == "11:00 AM Design review"
    assert rec.exists()


def test_tool_texts(env, monkeypatch):
    build(env)
    monkeypatch.setattr(mc, "_fetch_raw", lambda a, b: [])
    out = mc.tool({"action": "search", "query": "pricing"})
    assert out.startswith("DONE: 2 meeting(s) match") and "Relevant lines" in out
    assert mc.tool({"action": "search", "query": "zzzz"}).startswith("NOT DONE")
    assert mc.tool({"action": "search"}).startswith("NOT DONE")
    out = mc.tool({"action": "person", "name": "Rahul"})
    assert out.startswith("DONE: 2 recorded meeting(s) with Rahul") and "Still open" in out
    assert mc.tool({"action": "person", "name": "Nobody"}).startswith("NOT DONE")
    assert mc.tool({"action": "person"}).startswith("NOT DONE")
    assert mc.tool({"action": "brief"}).startswith("NOT DONE")
    assert mc.tool({"action": "today"}).startswith("NOT DONE")                # nothing on the calendar, nothing recorded
    now = time.time()
    monkeypatch.setattr(mc, "_fetch_raw", lambda a, b: [Ev("Pricing sync", now + 120, now + 1800, [ME, RAHUL])])
    mc._cache.clear()
    out = mc.tool({"action": "brief", "which": "next"})
    assert out.startswith("DONE: Pricing sync") and "Rahul" in out and "39 dollars" in out


def test_tool_registration_shape():
    assert set(mc.HANDLERS) == {"meeting_search"}
    assert "meeting_search" in mc.PROMPT and "brief" in mc.PROMPT
    decl = mc.declarations()
    assert decl[0].name == "meeting_search"


# --- audit round: regressions ---------------------------------------------------------------------------------

def test_recurring_occurrences_are_briefed_separately():
    now = 1_800_000_000.0
    first, second = _ev("R", now + 600), _ev("R", now + 600 + 7 * 86400)
    assert mc._brief_key(first) != mc._brief_key(second)
    at, ev = mc.next_fire([first, second], now, {mc._brief_key(first)})
    assert ev["start"] == second["start"]                                     # same id, next week's occurrence
    a, b = _ev("", now + 600), _ev("", now + 600)
    b["title"] = "Other"
    assert mc._brief_key(a) != mc._brief_key(b)                               # empty ids must not collide


def test_briefed_entries_older_than_a_day_are_pruned():
    now = 1_800_000_000.0
    old, fresh = _ev("O", now - 3 * 86400), _ev("F", now + 600)
    briefed = {mc._brief_key(old), mc._brief_key(fresh)}
    mc._prune_briefed(briefed, now)
    assert briefed == {mc._brief_key(fresh)}


class FakeStop:
    """Event stand-in: wait() advances a fake wall clock; the first wait can jump (the Mac slept)."""
    def __init__(self, clock, max_waits=200, jump_at=None, jump=0.0):
        self.clock, self.max_waits, self.jump_at, self.jump = clock, max_waits, jump_at, jump
        self.waits, self.stopped = [], False

    def is_set(self):
        return self.stopped

    def wait(self, timeout=None):
        self.waits.append(timeout)
        self.clock[0] += (timeout or 0) + (self.jump if len(self.waits) == self.jump_at else 0)
        if len(self.waits) >= self.max_waits:
            self.stopped = True
        return self.stopped


def _watch_env(monkeypatch, clock, events):
    got = []
    monkeypatch.setattr(mc, "_now", lambda: clock[0])
    monkeypatch.setattr(mc, "upcoming", lambda hours=24, since=None: [e for e in events if True])
    monkeypatch.setattr(mc, "on_brief", lambda e, t, u, m: got.append(e["id"]))
    monkeypatch.setattr(mc, "brief_for", lambda e: "")
    monkeypatch.setattr(mc, "_mode_for", lambda e: "ask")
    return got


def test_watch_does_not_brief_late_after_the_mac_slept(monkeypatch):
    clock = [1_800_000_000.0]
    ev = _ev("A", clock[0] + 600)
    got = _watch_env(monkeypatch, clock, [ev])
    briefed = set()
    stop = FakeStop(clock, max_waits=60, jump_at=3, jump=1000.0)             # woke 1000 s later: the meeting began
    mc._watch_loop(stop, briefed)
    assert got == []                                                          # skipped, not "starts in a minute"
    assert mc._brief_key(ev) in briefed
    assert max(w for w in stop.waits if w) <= 60                              # short slices notice a wake quickly


def test_watch_briefs_normally_and_only_slightly_late(monkeypatch):
    clock = [1_800_000_000.0]
    ev = _ev("A", clock[0] + 600)
    got = _watch_env(monkeypatch, clock, [ev])
    mc._watch_loop(FakeStop(clock, max_waits=60), set())
    assert got == ["A"]
    clock = [1_800_000_000.0]
    ev = _ev("B", clock[0] + 600)
    got = _watch_env(monkeypatch, clock, [ev])
    mc._watch_loop(FakeStop(clock, max_waits=60, jump_at=3, jump=590.0), set())    # woke 50 s after the lead began
    assert got == ["B"]                                                       # still before / just at the start


def test_watch_survives_bad_prefs_and_errors(monkeypatch):
    clock = [1_800_000_000.0]
    ev = _ev("A", clock[0] + 600)
    got = _watch_env(monkeypatch, clock, [ev])
    mc.env_prefs["meeting_brief_lead_sec"] = "soon"
    calls = []
    real = mc.upcoming

    def flaky(hours=24, since=None):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("calendar hiccup")
        return real(hours, since)
    monkeypatch.setattr(mc, "upcoming", flaky)
    mc._watch_loop(FakeStop(clock, max_waits=80), set())
    assert len(calls) >= 2 and got == ["A"]                                   # the thread outlived both problems


def test_stop_then_start_watch_works(monkeypatch):
    def slow_loop(stop, briefed):
        stop.wait()
        time.sleep(0.2)                                                       # slow to leave
    monkeypatch.setattr(mc, "_watch_loop", slow_loop)
    mc._watch.update(thread=None, stop=mc.threading.Event())
    assert mc.start_watch() is True
    mc.stop_watch()
    assert mc.start_watch() is True                                           # the old thread was joined first
    mc.stop_watch()


def test_facts_key_only_after_confirmed_save(env, monkeypatch):
    a, b, c = build(env)
    membank = _real("membank", "mint.knowledge.memory")
    fs = mc.facts(b)
    monkeypatch.setattr(membank, "add", lambda text, **kw: 1 / 0)
    assert mc.remember(b) == 0
    monkeypatch.setattr(membank, "add", lambda text, **kw: "Refused: this memory is odd.")
    assert mc.remember(b) == 0
    saved = []
    monkeypatch.setattr(membank, "add", lambda text, **kw: saved.append(text) or "Remembered [m1] (work): x")
    assert mc.remember(b) == len(fs)                                          # nothing was lost by the failures
    assert mc.remember(b) == 0


def test_today_non_latin_titles_do_not_match_wrong_meetings(env, monkeypatch):
    day = dt.date.today()
    make(env, f"{day.isoformat()} 09.00 weekly", "朝会", NOTES, event={"id": "", "title": "朝会", "attendees": []})
    base = dt.datetime.combine(day, dt.time(9, 0)).timestamp()
    evs = [Ev("週次会議", base, base + 900, [ME, RAHUL], ident="X1"),
           Ev("朝会", base + 3600, base + 4500, [ME, RAHUL], ident="X2"),
           Ev("2026", base + 7200, base + 8000, [ME, RAHUL], ident="X3")]    # digits only: empty title
    monkeypatch.setattr(mc, "_fetch_raw", lambda t0, t1: evs)
    lines = mc.today()
    assert "recorded" not in lines[0]
    assert "recorded" in lines[1]
    assert "recorded" not in lines[2]
    assert mc._norm_title("朝会") == "朝会" and mc._norm_title("2026-12-01") == ""


def test_today_prefers_event_id_over_title(env, monkeypatch):
    day = dt.date.today()
    a = make(env, f"{day.isoformat()} 09.00 One", "Sync", NOTES, event={"id": "ID2", "title": "Sync", "attendees": []})
    make(env, f"{day.isoformat()} 10.00 Two", "Sync", "# x", event={"id": "ID1", "title": "Sync", "attendees": []})
    base = dt.datetime.combine(day, dt.time(9, 0)).timestamp()
    monkeypatch.setattr(mc, "_fetch_raw", lambda t0, t1: [Ev("Sync", base, base + 900, [ME, RAHUL], ident="ID2")])
    lines = mc.today()
    assert lines[0].endswith("recorded, 2 open items")                        # NOTES has the open items: folder a
    assert a.exists()


def test_past_related_counts_a_person_once(env):
    build(env)                                                                # Rahul (name + email) in two meetings
    event = {"id": "z", "title": "Budget", "start": dt.datetime.now().isoformat(), "attendees": [
        {"name": "Rahul", "email": "rahul@acme.test", "self": False},
        {"name": "Zed", "email": "zed@other.test", "self": False}]}
    assert mc._past_related(event) == []                                      # one shared person of two: not related
    event["attendees"] = event["attendees"][:1]
    assert len(mc._past_related(event)) == 2                                  # a lone invitee shared: related


def test_name_speakers_aborts_when_transcript_changed_and_is_private(env, monkeypatch):
    llm = _real("llm", "mint.core.llm")
    folder = _transcript_folder(env)
    path = folder / "transcript.md"

    def think(prompt, models=None, **kw):
        path.write_text(TRANSCRIPT + "\n[1:00] **Others:** a late line\n")
        return {_numbers(prompt)["[0:05]"]: "Rahul"}
    monkeypatch.setattr(llm, "think", think)
    assert mc.name_speakers(folder) == 0
    assert "a late line" in path.read_text() and "**Others:** Hi, it's Rahul here." in path.read_text()
    monkeypatch.setattr(llm, "think", lambda prompt, models=None, **kw: {_numbers(prompt)["[0:05]"]: "Rahul"})
    path.write_text(TRANSCRIPT)
    assert mc.name_speakers(folder) == 1
    assert (path.stat().st_mode & 0o777) == 0o600
    assert not list(folder.glob("*.tmp"))


def _many(env, n=210):
    for i in range(n):
        make(env, f"{ago(1)} 10.00 P{i}", "Pricing pricing", "# P\n\n## Summary\npricing pricing pricing pricing\n")
    return make(env, f"{ago(10)} 10.00 Misc", "Misc", "# Misc\n\n## Summary\n" + "filler words " * 80 + "pricing once\n",
                event={"id": "M", "title": "Misc", "attendees": [{"name": "Zed Zane", "email": "zed@x.test", "self": False}]})


def test_search_filters_are_applied_before_the_limit(env):
    target = _many(env)
    assert [h["folder"] for h in mc.search("pricing", person="zed")] == [str(target)]
    assert [h["folder"] for h in mc.search(f"pricing {ago(10)}")] == [str(target)]
    assert [h["folder"] for h in mc.search("pricing", days=15)][:1] != []     # sanity: days still works
    assert str(target) not in [h["folder"] for h in mc.search("pricing", days=5)]


def test_person_matching_is_whole_names_and_wildcards_are_literal(env):
    make(env, f"{ago(3)} 10.00 A", "A", "# A\n\n## Summary\nplan\n", event={"id": "1", "title": "A", "attendees": [
        {"name": "Malik Khan", "email": "malik@x.test", "self": False}]})
    make(env, f"{ago(2)} 10.00 B", "B", "# B\n\n## Summary\nplan\n", event={"id": "2", "title": "B", "attendees": [
        {"name": "Al Pine", "email": "al@x.test", "self": False}]})
    assert [m["title"] for m in mc.people("al")["meetings"]] == ["B"]         # not "Malik"
    assert mc.people("%")["meetings"] == [] and mc.people("_")["meetings"] == []
    assert [h["title"] for h in mc.search("", person="al")] == ["B"]
    assert mc.search("", person="%") == []
    assert [m["title"] for m in mc.people("malik@x.test")["meetings"]] == ["A"]
    assert [m["title"] for m in mc.people("Malik Khan")["meetings"]] == ["A"]


# --- audit round: reindex cost, watch on the main thread, voice profiles flag ----------------------------------

def _count_connects(monkeypatch):
    seen = {"n": 0, "sql": []}
    real = mc.sqlite3.connect

    def counting(*a, **k):
        seen["n"] += 1
        con = real(*a, **k)
        con.set_trace_callback(seen["sql"].append)
        return con
    monkeypatch.setattr(mc.sqlite3, "connect", counting)
    return seen


def _many_folders(env, n=40):
    for i in range(n):
        make(env, f"{ago(i + 1)} 10.00 M{i}", f"M{i}", f"# M{i}\n\n## Summary\nroadmap item {i}\n")


def test_unchanged_reindex_uses_one_connection_and_no_ddl(env, monkeypatch):
    _many_folders(env)
    assert mc.reindex_all(force=True) == 40
    seen = _count_connects(monkeypatch)
    assert mc.reindex_all(force=True) == 0
    assert seen["n"] <= 1
    assert not [q for q in seen["sql"] if "CREATE" in q.upper() or "PRAGMA" in q.upper()]   # schema once per process


def test_search_people_today_do_not_open_a_connection_per_folder(env, monkeypatch):
    _many_folders(env)
    mc.reindex_all(force=True)
    mc._reindex_at.clear()
    monkeypatch.setattr(mc, "_events", lambda t0, t1: [])
    seen = _count_connects(monkeypatch)
    mc.search("roadmap")
    assert seen["n"] <= 3
    mc._reindex_at.clear()
    seen["n"] = 0
    mc.people("nobody")
    assert seen["n"] <= 3
    mc._reindex_at.clear()
    seen["n"] = 0
    mc.today()
    assert seen["n"] <= 3


def test_changed_folder_writes_with_a_single_extra_connection(env, monkeypatch):
    _many_folders(env)
    mc.reindex_all(force=True)
    time.sleep(0.01)
    (env / sorted(p.name for p in env.iterdir())[0] / "notes.md").write_text("# x\n\n## Summary\nnewtext\n")
    seen = _count_connects(monkeypatch)
    assert mc.reindex_all(force=True) == 1
    assert seen["n"] <= 2
    assert len(mc.search("newtext")) == 1


def test_reindex_is_throttled_unless_forced(env, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(mc, "_mono", lambda: clock[0])
    make(env, f"{ago(1)} 10.00 A", "A", "# A\n\n## Summary\nalpha\n")
    assert mc.reindex_all() == 1
    make(env, f"{ago(2)} 10.00 B", "B", "# B\n\n## Summary\nbeta\n")
    seen = _count_connects(monkeypatch)
    assert mc.reindex_all() == 0 and seen["n"] == 0                          # skipped: done a moment ago
    clock[0] += 2
    assert mc.reindex_all() == 0
    assert mc.reindex_all(force=True) == 1                                   # force ignores the throttle
    make(env, f"{ago(3)} 10.00 C", "C", "# C\n\n## Summary\ngamma\n")
    clock[0] += 10
    assert mc.reindex_all() == 1                                             # old enough: runs again


def test_stop_watch_does_not_block_the_main_thread(monkeypatch):
    release = mc.threading.Event()

    def stuck_loop(stop, briefed):
        stop.wait()
        release.wait(10)                                                      # "inside brief_for's LLM call"
    monkeypatch.setattr(mc, "_watch_loop", stuck_loop)
    mc._watch.update(thread=None, stop=mc.threading.Event())
    assert mc.threading.current_thread() is mc.threading.main_thread()
    assert mc.start_watch() is True
    t0 = time.monotonic()
    mc.stop_watch()
    assert time.monotonic() - t0 < 0.5
    t0 = time.monotonic()
    assert mc.start_watch() is True                                           # old one still finishing: no join, no refusal
    assert time.monotonic() - t0 < 0.5
    new = mc._watch["thread"]
    assert new.is_alive() and new is not None
    release.set()
    mc.stop_watch()


def test_old_watch_thread_does_not_fire_after_it_was_stopped(monkeypatch):
    clock = [1_800_000_000.0]
    ev = _ev("A", clock[0] + 600)
    got = _watch_env(monkeypatch, clock, [ev])

    class Stopped(FakeStop):
        def is_set(self):
            return True

        def wait(self, timeout=None):                                         # returns False (timeout), yet stop got set
            self.clock[0] += timeout or 0
            return False
    assert mc._watch_step(Stopped(clock), set()) is False
    assert got == []


def test_voice_profiles_flag_follows_meeting_voices(monkeypatch):
    class Voices:
        on = True

        @staticmethod
        def enabled():
            return Voices.on
    monkeypatch.setattr(mc, "_sibling", lambda name: Voices if name == "meeting_voices" else None)
    assert mc.VOICE_PROFILES_POSSIBLE is True
    Voices.on = False
    assert mc.VOICE_PROFILES_POSSIBLE is False
    monkeypatch.setattr(mc, "_sibling", lambda name: None)
    assert mc.VOICE_PROFILES_POSSIBLE is False
