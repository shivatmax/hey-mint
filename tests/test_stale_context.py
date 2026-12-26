# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What is replayed into a new session and what a failed lookup hands back: no web text without its frame, no old
figures as current, no raw snippets as the answer."""
import json
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's tools import macOS frameworks")

from mint.core import untrusted  # noqa: E402
from mint.knowledge import conversation  # noqa: E402
from mint.tools import extra, web_answer  # noqa: E402


def _history(monkeypatch, tmp_path, rows):
    path = tmp_path / "history.jsonl"
    now = time.time()
    path.write_text("".join(json.dumps({"t": time.strftime("%Y-%m-%d %H:%M", time.localtime(now - ago * 60)),
                                        "role": role, "text": text}) + "\n" for ago, role, text in rows))
    monkeypatch.setattr(conversation, "HISTORY", path)


def test_web_text_never_loses_its_frame(monkeypatch, tmp_path):
    page = untrusted.wrap("web_answer", "Alex runs Acme. " * 40)
    cut = f"web_answer(question=who runs Acme) -> {page}"[:240]         # as the session stores it
    _history(monkeypatch, tmp_path, [(1, "tool", cut)] * 8 + [(0, "user", "thanks")])
    for limit in (400, 700, 1200):
        found = extra.recent_conversation(max_chars=limit)
        assert len(found) <= limit
        assert found.startswith("[")                                   # whole entries only
        assert found.count("<untrusted_content") == found.count("</untrusted_content>")


def test_old_tool_chatter_and_readings_are_not_replayed(monkeypatch, tmp_path):
    _history(monkeypatch, tmp_path, [
        (90, "user", "what's the weather"),
        (90, "tool", "weather() -> 21 degrees, clear"),
        (90, "mint", "It is 21 degrees and clear."),
        (80, "user", "who is winning the match"),
        (80, "mint", "Australia lead by forty."),
        (70, "tool", "operate(goal=x) -> STARTED, not finished: the screen operator"),
        (70, "tool", "ask_apps() -> STILL RUNNING in the background as task-2"),
        (60, "mint", "I made the note for Alex."),
        (1, "user", "what's the temperature"),
        (1, "mint", "It is 25 degrees now."),
    ])
    found = extra.recent_conversation(max_chars=3000)
    for gone in ("21 degrees", "lead by forty", "STARTED", "STILL RUNNING"):
        assert gone not in found
    for kept in ("what's the weather", "who is winning", "I made the note", "25 degrees", "old now"):
        assert kept in found


def test_a_failed_summary_is_not_handed_back_as_the_answer(monkeypatch):
    from mint.agents import tools as agent_tools

    def fail(*a, **k):
        raise RuntimeError("no model")
    monkeypatch.setattr(agent_tools, "web_search", lambda q, n: "Acme shop https://acme.example.com opens at nine")
    monkeypatch.setattr(agent_tools, "fetch_url", lambda url, n: "Opening hours")
    monkeypatch.setattr(web_answer, "_summarise", fail)
    found = web_answer._search_and_read("when does Acme open")
    assert found.startswith("UNVERIFIED") and "acme.example.com" in found and "Sources" in found


def test_lookups_carry_the_country_and_nothing_finer(monkeypatch):
    seen = []

    def generate(deadline, **request):
        seen.append(request["contents"])
        return type("R", (), {"text": "Nine.", "candidates": []})()
    monkeypatch.setattr(web_answer, "_generate", generate)
    monkeypatch.setattr(web_answer, "country", lambda: "India")
    web_answer._ask("how much is an Acme phone", time.monotonic() + 5)
    web_answer._summarise("how much", "material", time.monotonic() + 5)
    assert all("The user is in India." in text for text in seen) and len(seen) == 2
    monkeypatch.setattr(web_answer, "country", lambda: "")
    web_answer._ask("again", time.monotonic() + 5)
    assert "The user is in" not in seen[-1]
