# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Short-term working context (core/recent.py) and the router that uses it: follow-ups need no model, a request
about the user's own files never goes to the web or a sub-agent, and listings carry real names and titles."""
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's tools import macOS frameworks")

from mint.core import recent  # noqa: E402
from mint.tools import diet as tool_diet  # noqa: E402
from mint.tools import harness, router  # noqa: E402
from mint.tools import registry as tools  # noqa: E402


def _label(route) -> list[str]:
    return [tool_diet.FAMILIES[g].get("label", g) for g in route.groups]


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    tool_diet.reset()
    tool_diet._on = True
    tool_diet.live_tools(tools.tools())
    router.reset()
    recent.reset()

    def no_network(*a, **k):
        raise AssertionError("the router asked a model")
    monkeypatch.setattr(router, "_by_jev", no_network)
    monkeypatch.setattr(router, "_by_gemini", no_network)
    monkeypatch.setattr(router, "mode", lambda: "gemini")
    yield
    router.reset()
    recent.reset()
    tool_diet.reset()


MOVIES = ["Hot Fuzz, 2007, 720p", "Superbad, 2007, 720p", "Kick-Ass, 2010, 720p"]


def _listed():
    recent.note_listing("~/Downloads/Media/Movies", MOVIES, "Movies", 14)
    recent.note_groups([next(f for f, i in tool_diet.FAMILIES.items() if i.get("label") == "files")])


@pytest.mark.parametrize("text", [
    "I just want to recommend from my local movies",
    "give me three in order and why",
    "open it",
    "which of those is the shortest",
])
def test_followups_decide_without_a_model_and_stay_on_files(text):
    _listed()
    started = time.monotonic()
    found = router.route(text)                       # a model call would raise
    assert time.monotonic() - started < 0.3
    assert _label(found)[0] == "files"
    for banned in ("sub-agents", "web, browser and websites", "chat apps"):
        assert banned not in _label(found)
    assert found.source in ("context", "words")


def test_old_bad_route_local_recommendation_does_not_reach_sub_agents():
    # Seen 9 Dec: 'Tell me the name and order, give me three recommendations' -> sub-agents + web_answer x20.
    _listed()
    assert "sub-agents" not in _label(router.route("Tell me the name. And order also. Give me three "
                                                    "recommendations in the order. And why?"))


def test_asking_for_the_web_still_gets_it():
    _listed()
    assert recent.wants_online("search the web for reviews of those")
    assert "web, browser and websites" in _label(router.route("search the web for reviews of those"))


def test_without_context_a_clear_request_needs_no_model():
    assert _label(router.route("find the PDF I downloaded yesterday"))[0] == "files"
    assert router.route("how are you").groups == []


def test_my_files_request_drops_web_and_chat_groups():
    found = router.route("find where my movies are stored")
    assert _label(found)[0] == "files"
    assert "chat apps" not in _label(found) and "web, browser and websites" not in _label(found)


def test_context_expires():
    recent.note_listing("~/x", ["a.txt"], "x", 1)
    recent._state["listing"]["at"] -= recent.MAX_AGE + 1
    assert recent.listing() is None and recent.snapshot() == ""


def test_snapshot_names_the_listing_and_forbids_a_web_search():
    _listed()
    recent.note_opened("~/Downloads/Media/Movies")
    text = recent.snapshot()
    assert "Hot Fuzz, 2007" in text and "14 items" in text and "Last opened: ~/Downloads/Media/Movies" in text
    assert "no web search" in text


def test_folder_listing_has_real_names_titles_sizes_and_notes_itself(tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "_resolve", lambda raw, must_exist=True: (tmp_path, ""))
    (tmp_path / "Hot.Fuzz.2007.720p.BluRay.mkv").write_bytes(b"x" * 10)
    (tmp_path / "notes.txt").write_text("hi")
    answer = harness.find_files({"folder": str(tmp_path)})
    assert "Hot.Fuzz.2007.720p.BluRay.mkv" in answer and "Hot Fuzz, 2007, 720p" in answer
    assert "notes.txt" in answer and "10 bytes" in answer
    assert "Hot Fuzz, 2007, 720p" in recent.snapshot()
    assert recent.listing()["total"] == 2


@pytest.mark.parametrize("name,title", [
    ("Hot Fuzz (2007) Dual Audio {Hindi-English} 720p (10bit) Bluray ESub [BollyFlix].mkv", "Hot Fuzz, 2007, 720p"),
    ("21.Jump.Street.2012.720p.BluRay.x264.mkv", "21 Jump Street, 2012, 720p"),
    ("video.mp4", ""),
])
def test_media_title_from_release_names(name, title):
    assert harness._media_title(Path(name)) == title
