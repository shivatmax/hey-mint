# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What the voice prompt must tell the model: when to answer, look or ask, what is not from the user, and the
everyday hidden tools by name."""
import re
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's tools import macOS frameworks")

from mint.core import config  # noqa: E402
from mint.tools import diet, registry  # noqa: E402
from mint.voice import vocab  # noqa: E402

TEXT = " ".join(config.SYSTEM_INSTRUCTION.split())


@pytest.mark.parametrize("phrase", [
    "answer yourself", "web_answer", "never invent a name, number or date", "guess a garbled name",
    '"that error" means the window in front', "read_window", "another operate (it queues)",
    "asked to draw or show it: one draw_card call"])
def test_the_rules_are_there(phrase):
    assert phrase in TEXT


def test_nothing_contradicts_asking_again():
    assert "ask them to repeat" not in TEXT and "drawing or explaining" not in TEXT


@pytest.mark.parametrize("kind", ["Mint note", "Mint autopilot", "Background work update", "sub-agent", "FINISHED",
                                  "FAILED", "NEEDS THE USER", "STOPPED", "ENDED", "System"])
def test_every_kind_of_mints_own_note_is_not_the_user(kind):
    rule = next(p for p in config.SYSTEM_INSTRUCTION.split("\n\n") if "not the user" in p)
    assert kind in " ".join(rule.split())


def test_the_hidden_tools_line_names_everyday_tools_with_real_arguments():
    known = {d.name: d for t in registry.tools() for d in t.function_declarations or []}
    line = diet.prompt_line()
    named = dict(re.findall(r"(\w+)\(([^)]*)\)", line))
    assert {"set_timer", "create_reminder", "calendar_events", "find_files", "get_selected_text", "mac", "browser",
            "web_goal"} <= set(named)
    for tool, inside in named.items():
        takes = set((known[tool].parameters.properties or {}) if known[tool].parameters else {})
        for argument in filter(None, (a.split(":")[0].strip() for a in inside.split(","))):
            assert argument in takes, (tool, argument)
    assert "find_tools" in line and len(line) < 500


def test_the_assistants_own_name_is_not_a_word_to_listen_for(monkeypatch):
    monkeypatch.setattr(vocab, "terms", lambda: ["Hey Mint", "Mint"])
    monkeypatch.setattr(vocab, "corrections", lambda: [])
    assert "this user says often" not in vocab.prompt_text()
