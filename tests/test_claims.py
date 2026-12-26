# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Every "I did it" needs a successful tool call behind it (pending_work.unbacked)."""
import sys
import time
import types as pytypes

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's tools import macOS frameworks")

from mint.app import autopilot, live, pending_work  # noqa: E402

# What Mint says after a request to DO something, with nothing done: each must be corrected.
CLAIMS = [
    "I've sent it.", "Sent!", "I opened it.", "Your reminder is set.", "Added to your calendar.", "I've added it.",
    "It's saved in Downloads.", "Done.", "All done.", "Done, I moved the files.", "I sent Alex the message.",
    "I have created the note.", "Okay, deleted.", "Booked it for 3 pm.", "I've just emailed Alex.",
    "Your meeting is scheduled for Friday.", "Reminder set for six.", "I set a timer for five minutes.",
    "I've turned on dark mode.", "I muted it.", "Saved it to your notes.", "That's done.", "It's been sent.",
    "I moved it to the Acme folder.", "I've gone ahead and booked the room.", "The event has been added.",
    "Sure. I've copied the link.", "I've added it, let me know if the time is wrong.",
]
# Not claims of work done now: offers, plans, denials, earlier work, quoting, the user's own work, plain talk.
NOT_CLAIMS = [
    "Shall I send it?", "Do you want me to add it to your calendar?", "I can set a reminder for six.",
    "I'll send it once you say so.", "Once I've sent it, I'll tell you.", "If I add it now, it clashes.",
    "I haven't sent it.", "I couldn't add it to the calendar.", "Nothing was sent.", "It isn't saved yet.",
    "I already sent that this morning.", "I sent it yesterday.", "You've sent three mails to Alex.",
    "You added it yourself.", 'The mail says "I have sent the invoice".', "Alex wrote that he added the file.",
    "The store is closed on Sundays.", "Paris is set on the Seine.", "I'm sending it now.",
    "Here's what I found.", "I've checked your calendar: you're free.", "Your next meeting is at three.",
    "A VPN sends your traffic through another server.", "I've made sure of the spelling.",
    "Deleting it can't be undone.", "Your flight is delayed.",
]


@pytest.fixture(autouse=True)
def _fresh():
    autopilot.reset()
    yield
    autopilot.reset()


def test_the_table_is_large():
    assert len(CLAIMS) + len(NOT_CLAIMS) >= 40


@pytest.mark.parametrize("said", CLAIMS)
def test_a_claim_with_nothing_done_is_corrected(said):
    live.typed("send Alex a note and add it to my calendar")
    note = pending_work.unbacked(said)
    assert note.startswith("(Mint note - not the user"), said


@pytest.mark.parametrize("said", NOT_CLAIMS)
def test_other_talk_is_left_alone(said):
    live.typed("send Alex a note and add it to my calendar")
    assert pending_work.unbacked(said) == "", said


def test_a_successful_call_backs_the_claim():
    live.typed("add it to my calendar")
    autopilot.note("create_event", {}, "Booked: Acme review, Friday 3 pm.")
    assert pending_work.unbacked("I've added it to your calendar.") == ""


@pytest.mark.parametrize("result", ["FAILED: no calendar.", "NOT BOOKED: it clashes.", "UNVERIFIED: nothing changed.",
                                    "REFUSED by the guard.", "STOPPED: the user said stop."])
def test_a_failed_call_backs_nothing(result):
    live.typed("add it to my calendar")
    autopilot.note("create_event", {}, result)
    assert pending_work.unbacked("Added to your calendar.")


@pytest.mark.parametrize("name,args", [("web_answer", {}), ("calendar_events", {}), ("read_window", {}),
                                       ("find_tools", {}), ("notes", {"action": "search"}), ("open_app", {})])
def test_looking_or_opening_is_not_doing(name, args):
    live.typed("add it to my calendar")
    autopilot.note(name, args, "fine")
    assert pending_work.unbacked("Added to your calendar.")


def test_opening_is_backed_by_an_opener():
    live.typed("open Figma")
    autopilot.note("open_app", {"name": "Figma"}, "Opened Figma.")
    assert pending_work.unbacked("I opened it.") == ""


@pytest.mark.parametrize("request_text", ["did you send that mail?", "what did you do", "is it done?",
                                          "(Background work update - not from the user.) task-1 finished.",
                                          "stop", "never mind"])
def test_questions_about_the_past_and_mints_own_notes_are_not_checked(request_text):
    live.typed(request_text)
    assert pending_work.unbacked("Yes, I sent it.") == ""


def test_thanks_after_real_work_may_mention_it_but_a_new_order_may_not():
    live.typed("set a timer for ten minutes")
    autopilot.note("set_timer", {}, "Timer set.")
    live.typed("thanks")
    assert pending_work.unbacked("Sure, I set it for ten minutes.") == ""
    live.typed("remind me to call Alex")
    assert pending_work.unbacked("Reminder set.")


def test_work_the_app_did_itself_counts():
    live.typed("pause the music")
    autopilot.acted("media_key")             # an instant command: no tool call from the model
    assert pending_work.unbacked("Paused.") == ""


def test_the_session_corrects_once_per_request():
    from mint.app.session import Mint
    sent = []

    class Loop:
        def create_task(self, work):
            sent.append(work)

    fake = pytypes.SimpleNamespace(_suppress_turn=False, _print=lambda *a: None, loop=Loop(), session=object(),
                                   _turn_open=False, _tool_task=None, _batch=[],
                                   _window=pytypes.SimpleNamespace(handling=lambda: None),
                                   _send_note=lambda note: note)
    live.typed("send Alex the link")
    Mint._check_unbacked(fake, "Sent!")
    assert len(sent) == 1 and fake._turn_open and fake._nudge_turn
    Mint._check_unbacked(fake, "Sent, really.")
    assert len(sent) == 1                     # said once: no loop
    live.typed("and add it to my notes")
    time.sleep(0)
    Mint._check_unbacked(fake, "Added.")
    assert len(sent) == 2


@pytest.mark.parametrize("request_text,said", [
    ("explain how a VPN works", "The message is sent through an encrypted tunnel."),
    ("explain how a VPN works", "Your traffic goes in, and it's sent on by the server."),
    ("describe how mail delivery works", "Sent mail is queued first. The file is saved on the server."),
    ("tell me about reminders", "The reminder is set on the server and synced."),
    ("thanks", "No problem. The message is sent over TLS either way."),
])
def test_explanations_are_not_claims(request_text, said):
    live.typed(request_text)
    assert pending_work.unbacked(said) == "", said


@pytest.mark.parametrize("request_, said, corrected", [
    ("Check for updates and install the new version of Mint now", "I'm already up to date, Boss! Anything else?", True),
    ("update yourself", "You have the newest version.", True), ("are you up to date?", "Yes, I'm on the latest version.", True),
    ("check for updates", "No new updates, Boss.", True), ("is there a new version of you?", "Nope, no newer version.", True),
    ("check for Mint updates", "I'm up to date.", True), ("is there a Mint update?", "There aren't any updates.", True),
    ("check for an update", "I'm already on the latest.", True), ("check for updates and install them", "You're up to date.", True),
    ("Hey Mint, is there an update?", "No updates, Boss.", True), ("are there any updates available?", "I'm up to date.", True),
    ("update to the latest version", "I\u2019m on the newest version.", True), ("are you running the latest version?", "I'm up to date.", True),
    ("is there a new version?", "I am fully up to date.", True), ("open Slack and check for updates", "Slack is open, and I'm up to date.", True),
    ("check for updates", "I'm up to date now.", True), ("check for updates", "You're up to date now, Boss.", True),
    ("check for updates", "I'm running the latest version of Mint.", True), ("check for updates", "Already up to date, Boss!", True),
    ("check for updates", "Mint is up to date already.", True), ("check for updates", "Everything is up to date.", True),
    ("check for updates", "I'm checking for the latest version.", False), ("update yourself", "I'm downloading the latest version.", False),
    ("open Chrome and check for updates", "I'm opening the latest one.", False),
    ("check for updates", "You're on the latest version of macOS.", False),
    ("check for updates", "No, I'm up to date.", True), ("check for updates", "There isn't any newer version.", True),
    ("are you up to date?", "No, I'm not up to date. 1.3.0 is available.", False), ("check for updates", "I'm not on the latest version.", False),
    ("are you up to date?", "You're not on the newest version, 1.3.0 is out.", False),
    ("check for updates", "I'm unable to check for the latest version.", False),
    ("check for updates", "I couldn't confirm I'm on the latest version.", False),
    ("check for updates", "I can't tell you I'm up to date, the check failed.", False),
    ("check for updates", "I'm about to install the latest version.", False),
    ("what is your new version of the plan?", "Everything is up to date.", False),
    # about something else, or no claim
    ("check for updates in Slack", "Slack is up to date.", False), ("is my spreadsheet up to date?", "It's up to date.", False),
    ("what's the latest version of Python?", "The latest version is 3.14.", False), ("any updates?", "No new updates from Sam.", False),
    ("Mint, any updates?", "No new updates yet.", False), ("open Slack and check for updates", "Slack is up to date.", False),
    ("open VS Code, then check for updates", "No updates there.", False), ("install any updates", "Your Mac is up to date.", False),
    ("pull the repo and get the updates", "The branch is up to date.", False), ("bring the notes up to date", "They're up to date.", False),
    ("are you up to date on my emails?", "Yes, I'm up to date.", False), ("don't install any updates", "You're on the latest version anyway.", False),
    ("update yourself", "Let me check whether I'm up to date.", False), ("update yourself", "I'm not sure I'm up to date.", False),
    ("check for updates", "Do you mean whether I'm up to date?", False),
])
def test_mint_never_calls_itself_up_to_date_without_looking(request_, said, corrected):
    """22 Dec, live: said a minute after a release, with no call at all."""
    live.typed(request_)
    assert ("call the update tool" in pending_work.unbacked(said)) is corrected
    autopilot.note("update", {"action": "status"}, "Hey Mint 1.2.0. Last checked: never.")
    autopilot.note("update", {"action": "check"}, "Couldn't check for updates: offline")
    assert ("call the update tool" in pending_work.unbacked(said)) is corrected              # (neither asked GitHub)
    autopilot.note("update", {"action": "check"}, "Hey Mint 1.3.0 is the newest version.")
    assert "call the update tool" not in pending_work.unbacked(said)


def test_an_offline_install_is_under_way_and_a_check_a_moment_ago_still_counts(monkeypatch):
    live.typed("update yourself")
    autopilot.note("update", {"action": "install"}, "Couldn't check for updates: offline I'll keep trying; it installs itself "
                                                    "once it's downloaded and Mint is idle.")
    assert pending_work.unbacked("I've started the update; it'll install when I'm idle.") == ""
    assert "call the update tool" in pending_work.unbacked("I'm up to date.")          # (that it does not know)
    autopilot.note("update", {"action": "check"}, "Hey Mint 1.3.0 is the newest version.")
    live.typed("so are you up to date?")
    assert pending_work.unbacked("Yes, I'm up to date.") == ""
    later = time.monotonic() + 400
    monkeypatch.setattr(autopilot.time, "monotonic", lambda: later)
    live.typed("are you up to date?")
    assert "call the update tool" in pending_work.unbacked("Yes, I'm up to date.")


def test_only_an_answer_from_github_counts_as_a_check():
    live.typed("update yourself")
    autopilot.note("update", {"action": "install"}, "Mint is running from source at /tmp/x: update it with git.")
    assert "call the update tool" in pending_work.unbacked("I'm up to date.")
    live.typed("is there an update?")
    autopilot.note("agent_status", {}, "Still working on it.")
    assert pending_work.unbacked("No new updates yet.") == ""
    for answer in ("Hey Mint 1.3.0 is available; downloading it in the background.", "Hey Mint 9.0.0 needs macOS 30 or later.",
                   "Downloading Hey Mint 1.3.0 (114 MB); it installs itself as soon as Mint is idle.",
                   "Installing Hey Mint 1.3.0 - Mint restarts in a few seconds.", "Hey Mint 1.3.0 is out (this is 1.2.2). Download it"):
        autopilot.reset()
        live.typed("check for updates")
        autopilot.note("update", {"action": "check"}, answer)
        assert autopilot.called("update"), answer


def test_a_long_paste_costs_no_time():
    started = time.perf_counter()
    pending_work.unchecked_version("I'm up to date.", "check " + "." * 20000)
    pending_work.unchecked_version("I'm " + "up to " * 5000, "check for updates")
    assert time.perf_counter() - started < 1


def test_an_unchecked_version_does_not_hide_another_false_claim():
    live.typed("send Sam the file and check for updates")
    note = pending_work.unbacked("I've sent it, and I'm up to date.")
    assert "Either do it now" in note and "call the update tool" in note
