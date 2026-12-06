# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Simple voice questions are fast (7 Dec): the quick model first, a direct weather tool, one measurable line per
turn."""
import json
import time

import pytest

from mint.app import session
from mint.core import config, prefs
from mint.tools import briefing, diet
from mint.tools import registry as tools
from mint.voice import live_models


@pytest.fixture
def pool(monkeypatch, tmp_path):
    live_models.reset_for_tests(tmp_path / "voice-models.json")
    monkeypatch.delenv("MINT_MODEL", raising=False)
    monkeypatch.setattr(prefs, "get", lambda key, *a: None)
    yield
    live_models.reset_for_tests()


def test_the_default_order_is_fast_first_and_the_newest_is_not_first(pool):
    assert live_models.pool()[:2] == ["models/gemini-3.1-flash-live-preview", "models/gemini-3.8-live"]
    found = ["models/gemini-4-live", "models/gemini-3.8-live", "models/gemini-3.1-flash-live-preview",
             "models/gemini-3.8-live-extended-thinking", "models/gemini-4-live-thinking", "models/other-transcribe-live"]
    ranked = live_models.rank(found)
    assert ranked[:3] == ["models/gemini-3.1-flash-live-preview", "models/gemini-3.8-live", "models/gemini-4-live"]
    assert "thinking" in ranked[-1] and "transcribe" not in " ".join(ranked)
    assert config.MODEL.endswith("gemini-3.1-flash-live-preview")
    assert config.FALLBACK_MODEL.endswith("gemini-3.8-live")


def test_the_discovered_list_is_ranked_again_and_the_users_pref_still_wins(pool, monkeypatch):
    live_models._load()["_found"] = {"at": time.time(), "models": ["models/gemini-4-live", "models/gemini-3.8-live",
                                                                  "models/gemini-3.1-flash-live-preview"]}
    assert live_models.pool()[0] == "models/gemini-3.1-flash-live-preview"
    monkeypatch.setattr(prefs, "get", lambda key, *a: ["gemini-4-live"] if key == "voice_models" else None)
    assert live_models.pool() == ["models/gemini-4-live"]


def test_weather_gives_a_short_plain_answer(monkeypatch):
    seen = []
    data = {"current_condition": [{"temp_C": "21", "FeelsLikeC": "20", "weatherDesc": [{"value": "Partly cloudy "}]}],
            "weather": [{"maxtempC": "25", "mintempC": "15",
                         "hourly": [{"chanceofrain": "10", "weatherDesc": [{"value": "Sunny"}]},
                                    {"chanceofrain": "40", "weatherDesc": [{"value": "Light rain"}]}]},
                        {"maxtempC": "23", "mintempC": "14",
                         "hourly": [{"chanceofrain": "70", "weatherDesc": [{"value": "Light rain"}]}] * 3}],
            "nearest_area": [{"areaName": [{"value": "Lisbon"}]}]}
    monkeypatch.setattr(briefing, "_wttr", lambda place: seen.append(place) or data)
    now = briefing.weather("Springfield")
    assert seen == ["Springfield"]
    assert now == ("Springfield now: 21°C (feels like 20°C), partly cloudy. Today: high 25°C, low 15°C, "
                   "rain chance up to 40%.")
    assert briefing.weather("", "tomorrow") == "Tomorrow in Lisbon: 14 to 23°C, light rain, rain chance up to 70%."
    assert seen[-1] == ""                                        # no place: wttr.in finds where the user is


def test_weather_fails_gracefully_and_fast(monkeypatch):
    def down(place):
        raise TimeoutError("timed out")
    monkeypatch.setattr(briefing, "_wttr", down)
    started = time.monotonic()
    out = briefing.weather("Springfield")
    assert out.startswith("FAILED") and "Springfield" in out and "web_search" in out
    assert time.monotonic() - started < 1
    monkeypatch.setattr(briefing, "_wttr", lambda place: {"weather": []})      # an answer of the wrong shape
    assert briefing.weather("x").startswith("FAILED")
    assert briefing.WEATHER_TIMEOUT <= 6


def test_weather_is_declared_in_every_session_and_runs_through_the_registry(monkeypatch):
    assert "weather" in diet.CORE                               # no find_tools hop, no web_search hop
    declared = {d.name for t in tools.tools() for d in (t.function_declarations or [])}
    assert "weather" in declared
    monkeypatch.setattr(briefing, "_wttr", lambda place: {"current_condition": [
        {"temp_C": "3", "weatherDesc": [{"value": "Snow"}]}], "weather": [{"maxtempC": "4", "mintempC": "-1"}]})
    out = tools._SYNC["weather"]({"place": "Springfield"})
    assert "3°C" in out and "snow" in out


def test_one_line_per_turn_has_model_timing_and_tool_hops(monkeypatch):
    m = session.Mint.__new__(session.Mint)
    m.printed = []
    m._print = m.printed.append
    monkeypatch.setattr(config, "MODEL", "models/gemini-3.1-flash-live-preview")
    m._asked_at = time.monotonic() - 2.0
    m._note_latency(time.monotonic() - 1.2)                     # the first output (the tool call) 0.8 s after the ask
    m._turn_hops = [("weather", 0.9)]
    m._turn_mark("audio")
    m._turn_line("It is 21 degrees.")
    assert len(m.printed) == 1
    line = m.printed[0]
    assert line.startswith("[turn] gemini-3.1-flash-live-preview first=0.8s audio=2.0s")
    assert "tools=weather 0.9s" in line and "total=" in line
    m._turn_line("")                                            # nothing happened since: no second line
    assert len(m.printed) == 1
