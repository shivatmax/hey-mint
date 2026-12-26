# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""An app that does not answer in time may have done it all the same: never called a failure, never repeated."""
import pytest

from mint.tools import apple_apps, everyday

LATE = ("timed out", "execution error: Notes got an error: AppleEvent timed out. (-1712)")


@pytest.fixture(params=LATE)
def late(request, monkeypatch):
    monkeypatch.setattr(everyday, "_osascript", lambda script, timeout=12: (False, request.param))


def test_a_late_note_or_draft_is_unverified(late, monkeypatch):
    monkeypatch.setattr(everyday, "_note_folders", lambda: (["Notes"], ""))
    for said in (everyday.create_note("Plan", "milk"), everyday._mail_draft("sam@example.com", "Hi", "Hello")):
        assert said.startswith("UNVERIFIED") and "FAILED" not in said and "look first" in said


def test_a_late_change_to_a_note_is_unverified(late):
    ok, said, _ = apple_apps._note_set("x-coredata://1", "<div>a</div>")
    assert not ok and said.startswith("UNVERIFIED")


def test_a_real_refusal_is_still_a_failure(monkeypatch):
    monkeypatch.setattr(everyday, "_osascript", lambda script, timeout=12: (False, "Not authorized (-1743)"))
    ok, said, _ = apple_apps._note_set("x-coredata://1", "<div>a</div>")
    assert not ok and said.startswith("FAILED") and "Automation" in said
    assert everyday._mail_draft("sam@example.com", "Hi", "Hello").startswith("FAILED: could not make the draft")


@pytest.mark.parametrize("folders, word", [(("Work", "Home"), "which folder"), (("Notes", "Notes"), "rename one")])
def test_two_notes_with_the_same_title_are_a_question_before_a_change(monkeypatch, folders, word):
    rows = [{"id": f"n{i}", "name": "Plan", "folder": f, "folder_id": f, "trash": False} for i, f in enumerate(folders)]
    monkeypatch.setattr(apple_apps, "_catalog", lambda dates=False: (rows, ""))
    monkeypatch.setattr(apple_apps, "_asked_to_delete", lambda: True)
    monkeypatch.setattr(apple_apps, "_osa", lambda *a, **k: pytest.fail("a note was changed"))
    assert word in apple_apps.notes_delete("Plan")
    assert word in apple_apps._change_note("Plan", "", lambda body: (body, ""), "x")[0]
    assert apple_apps._find_note("Plan")[0]["id"] == "n0"            # reading one is no harm


@pytest.mark.parametrize("script, never", [
    ("find ~/Downloads -name '*.tmp' -delete", True), ("echo hi > ~/notes.txt", True), ('echo hi > "$HOME/a"', True),
    ("echo hi >> ~/log.txt", False), ("find ~/Downloads -name '*.tmp' | wc -l", False), ("date > out.txt", False),
    ("echo x >> /etc/hosts", True)])
def test_shell_commands_a_shortcut_never_gets(script, never):
    from mint.tools import shortcut_maker
    assert bool(shortcut_maker._SHELL_NEVER.search(script)) is never
