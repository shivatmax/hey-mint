# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Autopilot does not push on after an answered question, an undo, a correction or a request for help, and still
does for real work half done."""
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's tools import macOS frameworks")

from mint.app import autopilot, live  # noqa: E402

LONG = "It will be 24 degrees with light rain in the evening, so take an umbrella."


@pytest.fixture(autouse=True)
def _fresh():
    autopilot.reset()
    yield
    autopilot.reset()


def nudge(request, calls, said):
    live.typed(request)
    for name, args in calls:
        autopilot.note(name, args, "ok")
    return autopilot.decide(said)


@pytest.mark.parametrize("request_text,calls,said", [
    ("will it rain today and should I carry an umbrella", [("weather", {})], LONG),
    ("will it rain today and should I carry an umbrella", [("weather", {})], "No rain today."),
    ("who won the match and what was the score", [("web_answer", {})], "India won by five wickets, chasing 180."),
    ("is Alex free and when is the next meeting", [("ask_apps", {})], "Alex is free until four."),
    ("what's on this page and who wrote it", [("browser", {"action": "read"})], "It is Alex's note on Acme."),
    ("undo that", [("undo", {})], "I undid the last move."),
    ("put everything back where it was", [("press_key", {"key": "z"})], "I undid one move."),
    ("revert all of those changes", [("undo", {})], "One change is reverted."),
    ("no, that's wrong, move only the two photos and the notes", [("file_action", {})], "Moved the photos."),
    ("not that one, open the budget and the plan", [("open_app", {})], "Opened the budget."),
    ("I meant every screenshot, not all the files", [("find_files", {})], "Looking at the screenshots."),
    ("how do I export a page and share it", [("ui_act", {})], "Open File, then Export, then choose Share."),
    ("help me set up Telegram and connect it", [("show_chat", {})], "First make a bot with BotFather."),
    ("open the app and sign in to Acme", [("open_app", {})], "Please sign in, then tell me."),
    ("open Acme and download all the invoices", [("open_app", {})], "You'll need to click Allow first."),
])
def test_no_push_when_it_should_stop(request_text, calls, said):
    assert nudge(request_text, calls, said) == ""


@pytest.mark.parametrize("request_text,calls,said", [
    ("find the price and put it in a note", [("web_answer", {})], "It costs 40 dollars at Acme right now."),
    ("check the weather and add a reminder to carry an umbrella", [("weather", {})], "It will rain."),
    ("open slack, gmail and notion", [("open_app", {})], "I opened Slack."),
    ("do all the tricks one by one", [("move_orb", {})], "Doing hops, and next I will do a figure eight."),
    ("undo the last rename and then move the photos, the notes and the videos", [("undo", {})],
     "The rename is undone."),
    ("send all the drafts", [("ui_act", {})], "One is away."),
])
def test_real_multi_step_work_is_still_nudged(request_text, calls, said):
    assert nudge(request_text, calls, said).startswith("(Mint autopilot")
