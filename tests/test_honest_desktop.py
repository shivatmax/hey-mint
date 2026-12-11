# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Honest desktop tasks (7 Dec 2026): no "done" before the real outcome, Desktop icons moved by Finder's own positions
(saved first, put back exactly, never Cmd-Z), the operator's step log always written, a long read that says it is
reading, and an answer that arrives after Stop is kept and shown. A fake Finder stands in for AppleScript: the real
Desktop is never touched."""
import re
import threading

import pytest

from mint.app import pending_work
from mint.screen import operator as op
from mint.tools import tidy

# --- a fake Finder -------------------------------------------------------------------------------------------------


class FakeFinder:
    """Understands exactly the scripts tidy.py writes. `snap` = Finder pulls icons to its grid while it is on."""

    GRID = 90

    def __init__(self, icons, arrangement="not arranged"):
        self.icons = {n: list(p) for n, p in icons.items()}
        self.arrangement = arrangement
        self.scripts = []

    def __call__(self, script, timeout=30):
        self.scripts.append(script)
        if "repeat with i in" in script:
            rows = [f"ARR\t{self.arrangement}", "BOUNDS\t0\t0\t1440\t900"]
            rows += [f"ICON\t{n}\t{x}\t{y}" for n, (x, y) in self.icons.items()]
            return True, "\n".join(rows) + "\n"
        for line in script.splitlines():
            if line.strip() == "set arrangement of icon view options of window of desktop to not arranged":
                self.arrangement = "not arranged"
            elif line.strip().endswith("to snap to grid"):
                self.arrangement = "snap to grid"
                for pos in self.icons.values():
                    pos[0], pos[1] = round(pos[0] / self.GRID) * self.GRID, round(pos[1] / self.GRID) * self.GRID
            elif m := re.search(r"to (arranged by [a-z ]+)$", line.strip()):
                self.arrangement = m[1]
            elif m := re.search(r'set desktop position of item "(.*)" of desktop to \{(\d+), (\d+)\}', line):
                if self.arrangement == "snap to grid":
                    continue                                  # Finder keeps pulling them to the grid
                if m[1] in self.icons:
                    self.icons[m[1]] = [int(m[2]), int(m[3])]
        return True, ""


START = {"Notes.app": [100, 100], "Safari.app": [100, 212], "Slack.app": [100, 324], "Mail.app": [100, 436],
         "Chrome.app": [100, 548], "Zoom.app": [100, 660], "Keep.app": [500, 100], "Also.app": [500, 212],
         "Stay.app": [500, 324]}


@pytest.fixture
def finder(tmp_path, monkeypatch):
    fake = FakeFinder(START)
    monkeypatch.setattr(tidy, "_osa", fake)
    monkeypatch.setattr(tidy, "JOURNALS", tmp_path / "tidy")
    return fake


SIX = "Notes, Safari, Slack, Mail, Chrome, Zoom"


def test_moving_six_icons_leaves_three_and_saves_the_places_first(finder):
    said = tidy.tool({"action": "move_icons", "names": SIX, "where": "right", "leave": "Keep, Also, Stay"})
    assert said.startswith("DONE") and "moved 6" in said and "tidy action=undo" in said
    assert all(finder.icons[n][0] > 1000 for n in ("Notes.app", "Zoom.app"))       # the right edge
    assert [finder.icons[n] for n in ("Keep.app", "Also.app", "Stay.app")] == [START[n] for n in
                                                                              ("Keep.app", "Also.app", "Stay.app")]
    snaps = sorted((tidy._snap_dir()).glob("*.json"))
    assert len(snaps) == 1 and '"Notes.app"' in snaps[0].read_text()
    assert snaps[0].stat().st_mode & 0o777 == 0o600


def test_snapshot_is_taken_before_the_first_icon_moves(finder):
    tidy.tool({"action": "move_icons", "names": "Notes", "where": "top"})
    first_set = next(i for i, s in enumerate(finder.scripts) if "set desktop position" in s)
    assert any(tidy._snap_dir().glob("*.json")) and first_set >= 1
    assert "repeat with i in" in finder.scripts[0]                 # the read came first


def test_put_it_back_restores_exactly_not_cmd_z(finder, monkeypatch):
    pressed = []
    import mint.tools.fastinput as fastinput
    monkeypatch.setattr(fastinput, "press_keys", lambda *a, **k: pressed.append(a), raising=False)
    tidy.tool({"action": "move_icons", "names": SIX, "where": "right", "leave": "Keep, Also, Stay"})
    assert finder.icons != START
    said = tidy.tool({"action": "undo"})
    assert said.startswith("DONE") and "put 9 Desktop icons back exactly" in said
    assert finder.icons == {n: list(p) for n, p in START.items()} and not pressed
    assert tidy.tool({"action": "undo"}).startswith("There is no tidy-up")           # nothing left to put back


def test_each_change_has_its_own_snapshot_and_undo_walks_back(finder):
    tidy.tool({"action": "move_icons", "names": "Notes", "where": "left"})
    after_first = {n: list(p) for n, p in finder.icons.items()}
    tidy.tool({"action": "move_icons", "names": "Safari", "where": "bottom"})
    tidy.tool({"action": "undo"})
    assert finder.icons == after_first
    tidy.tool({"action": "undo"})
    assert finder.icons == {n: list(p) for n, p in START.items()}


def test_snap_to_grid_is_switched_off_to_place_and_back_on_with_an_explanation(tmp_path, monkeypatch):
    fake = FakeFinder(START, "snap to grid")
    monkeypatch.setattr(tidy, "_osa", fake)
    monkeypatch.setattr(tidy, "JOURNALS", tmp_path / "tidy")
    said = tidy.tool({"action": "move_icons", "names": "Notes", "where": "right"})
    assert said.startswith("DONE") and "snap to grid" in said.lower() and "nearest grid spot" in said
    script = next(s for s in fake.scripts if "set desktop position" in s)
    assert script.index("to not arranged") < script.index("set desktop position") < script.index("to snap to grid")
    assert fake.arrangement == "snap to grid" and fake.icons["Notes.app"][0] > 1000


def test_when_finder_refuses_to_place_it_says_so(tmp_path, monkeypatch):
    class Stubborn(FakeFinder):
        def __call__(self, script, timeout=30):
            if "set desktop position" in script:
                self.scripts.append(script)
                return True, ""                                   # accepted, but nothing moved
            return super().__call__(script, timeout)
    fake = Stubborn(START)
    monkeypatch.setattr(tidy, "_osa", fake)
    monkeypatch.setattr(tidy, "JOURNALS", tmp_path / "tidy")
    said = tidy.tool({"action": "move_icons", "names": "Notes", "where": "right"})
    assert said.startswith("PARTIAL") and "Notes.app" in said and "did not land" in said


def test_unknown_names_change_nothing(finder):
    said = tidy.tool({"action": "move_icons", "names": "Nonesuch"})
    assert said.startswith("NOT DONE") and "Nothing was changed" in said
    assert finder.icons == {n: list(p) for n, p in START.items()} and not list(tidy._snap_dir().glob("*.json"))


def test_a_finder_that_cannot_be_read_changes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(tidy, "_osa", lambda script, timeout=30: (False, "Not authorized (-1743)"))
    monkeypatch.setattr(tidy, "JOURNALS", tmp_path / "tidy")
    assert tidy.tool({"action": "move_icons", "names": "Notes"}).startswith("NEEDS PERMISSION")
    assert tidy.tool({"action": "arrange"}).startswith("NEEDS PERMISSION")


def test_arrange_saves_the_places_first_so_it_can_be_undone(finder, monkeypatch):
    import subprocess
    ran = []
    monkeypatch.setattr(subprocess, "run", lambda argv, **k: ran.append(argv) or subprocess.CompletedProcess(
        argv, 0, "", ""))
    said = tidy.tool({"action": "arrange"})
    assert said.startswith("DONE") and "put them back" in said and len(list(tidy._snap_dir().glob("*.json"))) == 1


def test_list_icons_names_each_place(finder):
    said = tidy.tool({"action": "list_icons"})
    assert "9 icons" in said and "Notes.app (100,100)" in said


def test_the_undo_log_restores_icons_too(finder):
    from mint.tools import undo as undo_log
    tidy.tool({"action": "move_icons", "names": "Notes", "where": "right"})
    snap = next(tidy._snap_dir().glob("*.json"))
    assert undo_log._tidy({"journal": str(snap)}).startswith("DONE")
    assert finder.icons["Notes.app"] == START["Notes.app"]


# --- no false "done" -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("said, claim", [
    ("Done, Boss! Everything back.", True), ("All done.", True), ("I've moved them back.", True),
    ("Everything is back where it was.", True), ("Finished!", True),
    ("I'm on it, I'll tell you when it's done.", False), ("Working on it.", False),
    ("Should I put them back?", False), ("It's not done yet.", False), ("", False)])
def test_what_counts_as_a_completion_claim(said, claim):
    assert pending_work.claims_done(said) is claim


@pytest.fixture
def operator_rig(monkeypatch):
    import mint.tools.fastinput as fastinput
    monkeypatch.setattr(op, "enabled", lambda: True)
    monkeypatch.setattr(fastinput, "has_accessibility", lambda: True)
    sent, gate = [], threading.Event()

    def loop(run):
        gate.wait(5)
        run.state, run.answer = "failed", "Finder keeps snapping the icons back to the grid, so I couldn't place them."
    monkeypatch.setattr(op, "_loop", loop)
    import mint.tools.work as work
    monkeypatch.setattr(work, "_notify_mint", lambda text: sent.append(text))
    op._run = None
    yield sent, gate
    gate.set()
    op._run = None


def test_the_replayed_sequence_never_claims_done_before_the_finish(operator_rig, monkeypatch):
    """The 7 Dec log: operate started, the model said "Done, Boss!" at once, the real result came 40 s later."""
    sent, gate = operator_rig
    started = op.start("open Notes and write a shopping list")
    assert started.startswith("STARTED, not finished") and "on it" in started.lower()
    assert not pending_work.claims_done(started)                        # the start result claims nothing
    assert sent == [] and pending_work.running()                       # nothing pushed, work still running

    # the model says it is done anyway: Mint answers with a correction, never with agreement
    note = pending_work.correction("Done, Boss! Everything back.")
    assert "NOT" in note and "still running" in note and "screen operator" in note
    assert pending_work.correction("I'm on it.") == ""
    assert sent == []                                                  # still no completion message anywhere

    gate.set()
    for _ in range(100):
        if sent:
            break
        threading.Event().wait(0.05)
    assert len(sent) == 1 and sent[0].startswith("(FAILED:") and "snapping the icons back" in sent[0]
    assert "I couldn't finish" in sent[0] and "Tell the user" in sent[0]
    threading.Event().wait(0.1)
    assert pending_work.correction("All done.") == "" or not pending_work.running()


def test_session_corrects_a_false_done_once(monkeypatch):
    from mint.app import session
    monkeypatch.setattr(pending_work, "running", lambda jobs=True: ["the screen operator (\"tidy\")"])
    sent = []

    class Loop:
        def create_task(self, coroutine):
            coroutine.close()
            sent.append(1)

    class Session:
        async def send_realtime_input(self, text):
            return None

    class Window:
        def handling(self):
            pass

    class Fake:
        _suppress_turn = False
        loop, session, _window = Loop(), Session(), Window()
        _turn_open = False

        def _print(self, text):
            pass

        async def _send_note(self, text):
            return None
    fake = Fake()
    session.Mint._check_false_done(fake, "Done, Boss! Everything back")
    session.Mint._check_false_done(fake, "All done.")              # not twice in 20 s
    session.Mint._check_false_done(Fake(), "Okay, I'm on it.")
    assert len(sent) == 1


def test_a_desktop_icon_job_is_not_given_to_the_operator(operator_rig):
    for goal in ("organise my desktop: move six loose app icons, leave three", "line up the icons on my desktop"):
        said = op.start(goal)
        assert said.startswith("NOT STARTED") and "action=move_icons" in said and "Cmd-Z" in said
    assert op._run is None


def test_the_voice_prompt_forbids_done_for_started_work():
    from mint.core import config
    assert "STARTED, not finished" in config.SYSTEM_INSTRUCTION and "Stopped by you." in config.SYSTEM_INSTRUCTION
    assert "list_icons" in tidy.PROMPT and "Cmd-Z" in tidy.PROMPT


# --- the operator always writes its log ----------------------------------------------------------------------------

def test_the_operator_logs_every_step_and_writes_a_report_without_report_true(tmp_path, monkeypatch):
    from mint.app import session
    from mint.core import config
    monkeypatch.setattr(config, "storage", lambda kind="": tmp_path / (kind or "x"))
    lines = []
    monkeypatch.setattr(session, "_trace", lambda name, args, result: lines.append((name, result)))
    monkeypatch.setattr(op, "capture", lambda display=None, desktop_only=False, **k: _plain_shot())
    monkeypatch.setattr(op, "read_elements", lambda shot, **k: None)
    monkeypatch.setattr(op, "act", lambda a, shot: "did " + a["action"])
    monkeypatch.setattr(op, "SETTLE", 0)

    class Brain:
        name = "fake"
        actions = [{"action": "click", "x": 1, "y": 1, "thought": "press it"},
                   {"action": "fail", "reason": "Finder snapped the icons back"}]

        def decide(self, shot, note):
            return self.actions.pop(0)

        def record(self, line):
            pass

        def close(self):
            pass
    monkeypatch.setattr(op, "_brain", lambda goal: Brain())
    monkeypatch.setattr(op, "_brains", lambda: [])
    run = op.Run("do the thing")                                      # report=False
    op._loop(run)
    names = [n for n, _ in lines]
    assert "operate:step 1" in names and "operate:result" in names
    assert any("press it -> click -> did click" in r for _, r in lines)
    report = run.log_folder / "report.md"
    assert report.exists() and "Finder snapped the icons back" in report.read_text()
    assert run.state == "failed" and run.folder is None


def _plain_shot():
    from PIL import Image
    shot = op.Shot(1, Image.new("RGB", (100, 100)), (0.0, 0.0), 1.0, (100, 100), 0, "Finder", "Desktop")
    shot.elements = []
    return shot


def test_stopped_wording_is_honest(tmp_path, monkeypatch):
    run = op.Run("x")
    assert op._stopped_words(run).startswith("Stopped by you.") and "not done anything" in op._stopped_words(run)
    run.steps.append("1. -> click -> did click")
    assert "1 step" in op._stopped_words(run)


# --- long reads: one line at once, and an answer after Stop is kept ------------------------------------------------

def test_a_long_read_gets_a_short_spoken_line():
    assert pending_work.slow_line("ask_apps", {"question": "x", "apps": "Slack"}) == "Reading Slack, about 20 seconds"
    assert pending_work.slow_line("ask_apps", {"question": "x"}) == "Reading your apps, about 20 seconds"
    assert pending_work.slow_line("ask_apps", {"action": "show_again"}) == ""
    assert pending_work.slow_line("find_files", {}) == ""
    assert "NOT finished" in pending_work.slow_note("Reading Slack, about 20 seconds")


def test_the_session_shows_the_line_but_sends_nothing_while_a_read_runs():
    """The line used to go to the model as realtime text; the Live server took it as the user talking over the pending
    call and cancelled it (9 Dec: web_answer cancelled 0.6 s in, asked again 14 times)."""
    import asyncio

    from mint.app import session
    sent, shown = [], []

    class Session:
        async def send_realtime_input(self, text):
            sent.append(text)

    class Fake:
        session = Session()

        def _print(self, text):
            shown.append(text)

    async def go():
        work = asyncio.ensure_future(asyncio.sleep(5))
        await session._announce_slow(Fake(), "ask_apps", {"apps": "Slack"}, work)
        work.cancel()
        quick = asyncio.ensure_future(asyncio.sleep(0))
        await quick
        await session._announce_slow(Fake(), "ask_apps", {"apps": "Slack"}, quick)   # already done: silent
    asyncio.run(go())
    assert sent == [] and len(shown) == 1 and "Reading Slack, about 20 seconds" in shown[0]


def test_an_answer_that_arrives_after_stop_is_kept_and_shown(monkeypatch):
    from mint.agents import providers
    from mint.app import control
    from mint.tools import connector_agent, connector_guide, hub
    from mint.ui import data_view
    service = hub.Service(id="sl", name="Slack", what="chat", kind="oauth", servers=(("sl", "https://x.test/mcp"),))
    monkeypatch.setattr(hub, "SERVICES", (service,))
    hub._update("sl", connected=True, tools={"sl": [{"name": "list_messages", "read": True,
                                                     "schema": {"type": "object"}, "description": "m"}]})
    monkeypatch.setattr(hub, "connected", lambda: [service])
    monkeypatch.setattr(connector_guide, "ensure", lambda cid: "## Recipes")
    before = control.generation()

    def chat(agent, system, messages, tools, effort=None):
        control.stop()                              # the user presses Stop while the read is under way
        return {"text": "Two new messages in #general.\n\n- Alex: lunch?", "tool_calls": [], "provider": "gemini",
                "model": "m"}
    monkeypatch.setattr(providers, "chat", chat)
    shown = []
    monkeypatch.setattr(data_view, "show", lambda v: shown.append(v) or True)
    try:
        out = connector_agent.ask("anything new in slack?")
    finally:
        control.resume()
    assert control.generation() > before
    assert shown and shown[0]["title"].startswith("Here's what I found before you stopped")
    assert "lunch" in shown[0]["markdown"] or "Two new messages" in shown[0]["markdown"]
    assert "pressed Stop" in out and "on screen" in out


# --- audit findings (regression tests) -----------------------------------------------------------------------------

def test_undo_puts_the_desktops_own_sort_back(tmp_path, monkeypatch):
    fake = FakeFinder(START, "arranged by name")
    monkeypatch.setattr(tidy, "_osa", fake)
    monkeypatch.setattr(tidy, "JOURNALS", tmp_path / "tidy")
    said = tidy.tool({"action": "move_icons", "names": "Notes", "where": "right"})
    assert "keep icons sorted" in said and fake.arrangement == "not arranged"
    assert tidy.tool({"action": "undo"}).startswith("DONE") and fake.arrangement == "arranged by name"


def test_a_move_that_fails_leaves_no_snapshot_to_restore(tmp_path, monkeypatch):
    class Fails(FakeFinder):
        def __call__(self, script, timeout=30):
            if "set desktop position" in script:
                return False, "boom"
            return super().__call__(script, timeout)
    monkeypatch.setattr(tidy, "_osa", Fails(START))
    monkeypatch.setattr(tidy, "JOURNALS", tmp_path / "tidy")
    assert tidy.tool({"action": "move_icons", "names": "Notes"}).startswith("FAILED")
    assert not list(tidy._snap_dir().glob("*.json"))


def test_snapshots_made_in_the_same_second_keep_their_order(finder, monkeypatch):
    monkeypatch.setattr(tidy.time, "strftime", lambda fmt: "20261207-120000")
    tidy.tool({"action": "move_icons", "names": "Notes", "where": "left"})
    after_first = {n: list(p) for n, p in finder.icons.items()}
    tidy.tool({"action": "move_icons", "names": "Safari", "where": "bottom"})
    tidy.tool({"action": "undo"})
    assert finder.icons == after_first


def test_a_short_name_never_picks_a_longer_look_alike(tmp_path, monkeypatch):
    fake = FakeFinder({"Gmail.app": [100, 100], "Mailchimp.app": [100, 212], "Notes.app": [100, 324]})
    monkeypatch.setattr(tidy, "_osa", fake)
    monkeypatch.setattr(tidy, "JOURNALS", tmp_path / "tidy")
    assert tidy.tool({"action": "move_icons", "names": "Mail"}).startswith("NOT DONE")
    assert tidy.tool({"action": "move_icons", "names": "Gmail"}).startswith("DONE")


def test_an_unrelated_job_does_not_turn_a_true_done_into_a_retraction(monkeypatch):
    monkeypatch.setattr(pending_work, "running", lambda jobs=True: ["task-3 (research)"] if jobs else [])
    assert pending_work.correction("Done, I moved the file.") == ""                  # nothing started this turn
    assert pending_work.correction("Done, I moved the file.", jobs=True) != ""       # a job this turn started


def test_a_stopped_operator_is_not_still_running(operator_rig):
    sent, gate = operator_rig
    op.start("open Notes and write a shopping list")
    assert pending_work.correction("All done.") != ""
    op._run.stop_flag.set()                                              # "Stopped by you."
    assert pending_work.correction("Stopped by you. Everything is back as it was.") == ""
