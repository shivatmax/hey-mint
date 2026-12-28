# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors
"""Mint asked to update itself: the update tool does it, at once, without a card (27 Dec, live: it told the time, then searched the web)."""
import asyncio

import pytest

from mint.app import autopilot, live, pending_work
from mint.core import guard


@pytest.mark.parametrize("words", [
    "Update yourself now", "Hey Mint, update yourself please.", "can you update yourself?", "Update Mint", "update Hey Mint to the latest version",
    "Check for a new version of Mint and install it", "install the latest version of Mint", "Install the update", "Mint, download the new update now",
    "Check for updates and install the new version of Mint", "is there an update for you? If so, install it",
    "Can you update yourself, please?", "Update yourself right now, please.", "Update yourself, thanks", "Update yourself. Thank you.",
    "Okay. Please, update yourself."])
def test_plainly_asked_to_update(words):
    assert pending_work.asked_to_update(words)


@pytest.mark.parametrize("words", [
    "Don't update yourself", "is there an update for you?", "what version of Mint is this", "should I update Mint", "update yourself tonight",
    "update the budget sheet", "install Slack", "install the latest version of Slack", "check my mail and install it", "update Mint's logo in the deck",
    "never update yourself", "update yourself on my emails", "", "Open Slack and install the update", "update yourself? no",
    "My Mac has a system update, install the update", "Reply to Sam, install the new version", "Mint, check my mail for an update and install it",
    "Add to my todo list: buy milk, update mint, call dad", "He said, update yourself",
    "Draft an email to the team. Install the latest version of Mint.", "Search YouTube for how to make tea and update yourself",
    "get the latest version", "download the new release", "install the version", "get any update"])
def test_not_asked_to_update(words):
    assert not pending_work.asked_to_update(words)


@pytest.fixture
def asked(monkeypatch):
    """What the user has just said, with no update tool called yet."""
    now = {"words": "", "called": False}
    monkeypatch.setattr(pending_work, "_sent_on", ())
    monkeypatch.setattr(autopilot, "called", lambda *a, **k: now["called"])
    monkeypatch.setattr(live, "current_request", lambda *a, **k: now["words"])
    return now


@pytest.mark.parametrize("words,about", [
    ("Update yourself now", True), ("is there a new version of Mint?", True), ("Check for a new version of Mint and install it", True),
    ("what version are you running?", True), ("are you up to date?", True), ("what's the latest version of Linux Mint", False),
    ("latest version of macOS", False), ("how is the weather", False), ("search for the mint version of the iPhone case", False),
    ("update yourself on the Tokyo weather", False), ("how do I update Mint on my Linux laptop", False),
    ("search for ideas to update Mint's logo", False), ("don't update yourself, just search the web for train times", False)])
def test_only_the_update_tool_knows_mints_version(monkeypatch, asked, words, about):
    asked["words"] = words
    assert pending_work.wrong_place("open_app") == ""
    for name in ("get_status", "web_answer", "web_search"):
        monkeypatch.setattr(pending_work, "_sent_on", ())
        said = pending_work.wrong_place(name)
        assert bool(said) is about
        assert ('"install"' in said) is (about and ("install" in words or words.startswith("Update")))
    monkeypatch.setattr(pending_work, "_sent_on", ())
    asked["called"] = True                                       # it has been asked: the web may add to it
    assert pending_work.wrong_place("web_answer") == ""


def test_it_is_sent_on_once_and_never_from_a_job(monkeypatch, asked):
    from mint.app import background
    asked["words"] = "is there a new version of Mint?"
    monkeypatch.setattr(background, "current", lambda: object())
    assert pending_work.wrong_place("web_search") == ""           # (a job has no update tool to go to)
    monkeypatch.setattr(background, "current", lambda: None)
    assert pending_work.wrong_place("get_status", look=True)      # (only looked: nothing was sent on yet)
    assert pending_work.wrong_place("web_search") and pending_work.wrong_place("web_search") == ""     # offline, say: the web then
    monkeypatch.setattr(live, "turn", lambda: 10 ** 6)            # the same words, said again
    assert pending_work.wrong_place("web_search")


def test_the_tool_is_turned_away_before_it_runs(asked):
    from mint.tools import extra
    asked["words"] = "Update yourself now"

    async def core(name, args):
        raise AssertionError("it ran")
    said, _image = asyncio.run(extra.wrap(core, "get_status", {}))
    assert said.startswith("NOT RUN") and "update" in said


@pytest.mark.parametrize("words,who,level,asks", [
    ("Update yourself now", "Mint", "delete", False), ("what is new in Mint?", "Mint", "delete", True),
    ("Update yourself now", "Mint (background job: x)", "delete", True), ("Update yourself now", "Mint", "all", False)])
def test_no_card_for_what_they_just_asked_for(monkeypatch, words, who, level, asks):
    asked = []
    monkeypatch.setattr(live, "current_request", lambda *a, **k: words)
    monkeypatch.setattr(live, "request", lambda *a, **k: "Update yourself now")          # (hours old: no yes to anything)
    monkeypatch.setattr(guard, "level", lambda: level)
    monkeypatch.setattr(guard, "_ask_showing", lambda *a: asked.append(a) or True)
    assert asyncio.run(guard.check("update", {"action": "install"}, who=who)) == ""
    assert bool(asked) is asks


@pytest.mark.parametrize("here", [True, False])
def test_check_for_updates_and_install_them_needs_no_card_on_this_mac(monkeypatch, here):
    from mint.app import local_actions
    from mint.core import llm
    asked, words = [], "check for updates and install them"
    monkeypatch.setattr(live, "current_request", lambda *a, **k: words)
    monkeypatch.setattr(llm, "runs_here", lambda: here)
    monkeypatch.setattr(guard, "level", lambda: "delete")
    monkeypatch.setattr(guard, "_ask_showing", lambda *a: asked.append(a) or True)
    call, = local_actions.quick(words)
    assert asyncio.run(guard.check(call.tool, call.args, who="Mint")) == "" and bool(asked) is not here


@pytest.mark.parametrize("left,bridged", [(0.0, True), (None, False)])
def test_the_mac_stays_awake_between_the_old_mint_and_the_new(monkeypatch, tmp_path, left, bridged):
    import os
    import signal
    import subprocess
    import time

    from mint.app import power, updater
    from mint.tools import mac
    monkeypatch.setattr(mac, "awake_left", lambda: left)
    wrote = tmp_path / "pid"
    monkeypatch.setattr(updater, "BRIDGE", ("/bin/sh", "-c", f"echo $$ > {wrote}; exec sleep 30"))
    updater._bridge_awake()
    end = time.monotonic() + (10 if bridged else 0.5)
    while time.monotonic() < end and not (wrote.exists() and wrote.read_text().strip()):
        time.sleep(0.02)
    assert wrote.exists() is bridged
    if bridged:
        pid = int(wrote.read_text())
        try:
            parent = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
            assert parent == "1" and pid not in power._children(os.getpid())      # quitting leaves it alone
        finally:
            os.kill(pid, signal.SIGKILL)


@pytest.mark.parametrize("said", ["The email says it has been sent.", "Sam says it's done.", "According to Gmail, your message has been sent."])
def test_reading_out_what_others_say_is_no_claim_of_mints(said):
    assert not pending_work.claimed(said)


def test_no_name_in_the_module_is_defined_twice():
    import ast
    import collections
    import pathlib
    tree = ast.parse(pathlib.Path(pending_work.__file__).read_text())
    names = [t.id for node in tree.body if isinstance(node, ast.Assign) for t in node.targets if isinstance(t, ast.Name)]
    names += [node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.ClassDef))]
    assert not [n for n, count in collections.Counter(names).items() if count > 1]
