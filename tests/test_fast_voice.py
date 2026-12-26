# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Simple voice questions are fast (7 Dec): the quick model first, a direct weather tool, one measurable line per
turn."""
import json
import time
import types
from types import SimpleNamespace as NS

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
    assert live_models.pool() == ["models/gemini-3.1-flash-live-preview", "models/gemini-3.8-live",
                                  "models/gemini-4-live"]
    found = ["models/gemini-4-live", "models/gemini-3.8-live", "models/gemini-3.1-flash-live-preview",
             "models/gemini-3.8-live-extended-thinking", "models/gemini-4-live-thinking", "models/other-transcribe-live"]
    ranked = live_models.rank(found)
    assert ranked == ["models/gemini-3.1-flash-live-preview", "models/gemini-3.8-live", "models/gemini-4-live"]
    assert "thinking" not in " ".join(ranked) and "transcribe" not in " ".join(ranked)     # they end turns unanswered
    assert live_models.POOL[0].endswith("gemini-3.1-flash-live-preview")     # (config.MODEL is moved by other tests)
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


def test_weather_other_days_and_unknown_ones(monkeypatch):
    data = {"current_condition": [{"temp_C": "5", "weatherDesc": [{"value": "Fog"}]}],
            "weather": [{"date": "2026-12-07", "maxtempC": "9", "mintempC": "2", "hourly": [{"chanceofrain": "0"}]},
                        {"date": "2026-12-08", "maxtempC": "8", "mintempC": "1", "hourly": [{"chanceofrain": "5"}]},
                        {"date": "2026-12-09", "maxtempC": "7", "mintempC": "0", "hourly": [
                            {"chanceofrain": "60", "weatherDesc": [{"value": "Rain"}]}]}]}
    monkeypatch.setattr(briefing, "_wttr", lambda place: data)
    assert briefing.weather("x", "day after tomorrow").startswith("Wednesday in x: 0 to 7°C, rain")
    assert briefing.weather("x", "Wednesday").startswith("Wednesday in x")
    assert briefing.weather("x", "tonight").startswith("x now: 5°C")
    for wrong in ("friday", "next week", "in ten days"):
        out = briefing.weather("x", wrong)
        assert out.startswith("FAILED") and "only gives today, tomorrow" in out and "now:" not in out
    monkeypatch.setattr(briefing, "_wttr", lambda place: {**data, "weather": data["weather"][:1]})
    assert briefing.weather("x", "tomorrow").startswith("FAILED")      # no tomorrow in the answer: not today's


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
    monkeypatch.setattr(session, "time", types.SimpleNamespace(monotonic=lambda: 1000.0, time=time.time))
    m._asked_at = 998.0
    m._note_latency(998.8)                     # the first output (the tool call) 0.8 s after the ask
    m._turn_hops = [("weather", 0.9)]
    m._turn_mark("audio")
    m._turn_line("It is 21 degrees.")
    assert len(m.printed) == 1
    line = m.printed[0]
    assert line.startswith("[turn] gemini-3.1-flash-live-preview first=0.8s audio=2.0s")
    assert "tools=weather 0.9s" in line and "total=" in line
    m._turn_line("")                                            # nothing happened since: no second line
    assert len(m.printed) == 1


# --- (model, key) attempts: one policy table ----------------------------------------------------------------

@pytest.fixture
def keys3(pool, monkeypatch):
    from mint.core import gemini_keys
    for env in gemini_keys.ENVS:
        monkeypatch.delenv(env, raising=False)
    for env, key in zip(gemini_keys.ENVS, ("k1", "k2", "k3")):
        monkeypatch.setenv(env, key)
    monkeypatch.setattr(gemini_keys, "_bench", {})
    monkeypatch.setattr(live_models, "POOL", ("models/a-live", "models/b-live"))
    return gemini_keys


def test_attempts_walk_each_model_over_every_key(keys3):
    k1, k2, k3 = keys3.ENVS[:3]
    assert live_models.attempts() == [("models/a-live", k1), ("models/a-live", k2), ("models/a-live", k3),
                                      ("models/b-live", k1), ("models/b-live", k2), ("models/b-live", k3)]


def test_quota_and_auth_try_the_next_key_on_the_same_model(keys3):
    k1, k2, k3 = keys3.ENVS[:3]
    live_models.record("quota", "models/a-live", k1, "429")
    assert live_models.benched("models/a-live") == 0                   # not the model's fault
    assert live_models.next_attempt("quota", "models/a-live", k1) == ("models/a-live", k2)
    assert keys3.live_key("models/a-live")[0] == k2 and keys3.live_key("models/b-live")[0] == k1
    live_models.record("auth", "models/a-live", k2, "refused")
    assert live_models.next_attempt("auth", "models/a-live", k2) == ("models/a-live", k3)
    live_models.record("quota", "models/a-live", k3, "429")            # no key left for a: the next model, key 1
    assert live_models.choose("models/a-live") == "models/b-live"
    assert live_models.next_attempt("quota", "models/a-live", k3) == ("models/b-live", k1)


def test_silence_and_stalls_try_the_next_model_first(keys3):
    k1 = keys3.ENVS[0]
    live_models.record("silent", "models/a-live", k1, "silent after tools")
    assert live_models.benched("models/a-live") > 0                    # the model, on every key
    assert live_models.next_attempt("silent", "models/a-live", k1) == ("models/b-live", k1)
    assert live_models.choose("models/a-live") == "models/b-live"


def test_a_dropped_connection_hops_a_key_once_and_never_blames_the_model(keys3):
    k1, k2 = keys3.ENVS[:2]
    live_models.record("disconnect", "models/a-live", k1, "1006")
    assert live_models.benched("models/a-live") == 0 and keys3.live_key("models/a-live")[0] == k2
    live_models.record("disconnect", "models/a-live", k2, "1006")      # again soon: the line, still not the model
    assert live_models.benched("models/a-live") == 0


def test_the_policy_is_one_table_and_one_key_falls_back_to_the_model(keys3, monkeypatch):
    k1 = keys3.ENVS[0]
    monkeypatch.setitem(live_models.FAILURE_POLICY, "silent", "key")   # a one-word change flips the order
    live_models.record("silent", "models/a-live", k1, "x")
    assert live_models.next_attempt("silent", "models/a-live", k1) == ("models/a-live", keys3.ENVS[1])
    for env in keys3.ENVS[1:3]:
        monkeypatch.delenv(env)
    live_models.reset_for_tests(live_models.STATE)
    live_models.record("quota", "models/b-live", k1, "429")            # a single key: nothing to hop to
    assert live_models.benched("models/b-live") > 0


def test_a_turn_that_ended_unanswered_leaves_nothing_in_the_next_turn_line(monkeypatch):
    m = session.Mint.__new__(session.Mint)
    m.printed = []
    m._print = m.printed.append
    monkeypatch.setattr(config, "MODEL", "models/a-live")
    m._asked_at = time.monotonic() - 3.0
    m._note_latency(time.monotonic() - 2.0)
    m._turn_hops = [("web_search", 1.0)]                         # request A: unanswered, its line was never written
    m._asked_at = time.monotonic() - 1.0
    m._note_latency(time.monotonic() - 0.5)                      # request B begins
    m._turn_hops = [("weather", 0.4)]
    m._turn_line("ok")
    assert "web_search" not in m.printed[0] and "first=0.5s" in m.printed[0]


def test_a_second_drop_blames_the_network(keys3):
    k1, k2 = keys3.ENVS[:2]
    assert live_models.record("disconnect", "models/a-live", k1, "1006") == "key"
    assert live_models.record("disconnect", "models/a-live", k2, "1006") == "network"


def test_blaming_the_model_never_offers_the_same_model_on_another_key(keys3, monkeypatch):
    k1 = keys3.ENVS[0]
    monkeypatch.setattr(live_models, "POOL", ("models/a-live",))             # a one-model pool, three keys
    assert live_models.next_attempt("silent", "models/a-live", k1) is None
    assert live_models.next_attempt("quota", "models/a-live", k1) == ("models/a-live", keys3.ENVS[1])


# --- web_answer: one grounded call instead of search -> read chains -----------------------------------------------

def _grounded(text, sites=()):
    chunks = [NS(web=NS(title=s, uri=f"https://{s}/x")) for s in sites]
    return NS(text=text, candidates=[NS(grounding_metadata=NS(grounding_chunks=chunks))])


def test_web_answer_gives_one_spoken_answer_with_sources(monkeypatch):
    from mint.core import llm
    from mint.tools import web_answer
    asked = []

    class Models:
        def generate_content(self, model, contents, config):
            asked.append((model, contents, config))
            return _grounded("**Springfield won** 3-1 on Sunday.\n\n- final", ("example.com", "news.example.org", "example.com"))
    monkeypatch.setattr(llm, "client", lambda: NS(models=Models()))
    out = web_answer.web_answer("Who won the Springfield match on Sunday?")
    assert out == "Springfield won 3-1 on Sunday. - final (Sources: example.com, news.example.org.)"
    model, contents, cfg = asked[0]
    assert model == llm.LITE[0] and "Springfield match" in contents and "Today is" in contents
    assert cfg.tools[0].google_search is not None                      # grounded in Google Search


@pytest.fixture
def ungrounded(monkeypatch):
    """Grounding answers 429; the plain text model works. Search and page reads are faked (no network)."""
    from mint.agents import tools as agent_tools
    from mint.core import llm
    from mint.tools import web_answer
    monkeypatch.setattr(web_answer, "_ground_off_until", 0.0)
    calls = {"grounded": 0, "plain": 0, "search": [], "fetch": []}

    class Models:
        def generate_content(self, model, contents, config):
            if getattr(config, "tools", None):
                calls["grounded"] += 1
                raise RuntimeError("429 RESOURCE_EXHAUSTED. retryDelay: 120s")
            calls["plain"] += 1
            assert "Material:" in contents and "Springfield Gazette says 21 degrees" in contents
            return NS(text="It is **21 degrees** in Springfield.", candidates=[])
    monkeypatch.setattr(llm, "client", lambda: NS(models=Models()))
    monkeypatch.setattr(agent_tools, "web_search", lambda q, n=6: calls["search"].append(q) or (
        "1. Springfield weather\n   https://www.example.com/a\n   hot\n2. Gazette\n   https://news.example.org/b\n"))
    monkeypatch.setattr(agent_tools, "fetch_url", lambda url, n=8000: calls["fetch"].append(url) or (
        f"{url}\n\nSpringfield Gazette says 21 degrees"))
    return web_answer, calls


def test_web_answer_never_fails_just_because_grounding_is_unavailable(ungrounded):
    web_answer, calls = ungrounded
    started = time.monotonic()
    out = web_answer.web_answer("How hot is Springfield?")
    assert out == "It is 21 degrees in Springfield. (Sources: example.com, news.example.org.)"
    assert calls["grounded"] == 1 and calls["plain"] == 1 and len(calls["search"]) == 1
    assert sorted(calls["fetch"]) == ["https://news.example.org/b", "https://www.example.com/a"]
    assert time.monotonic() - started < web_answer.FALLBACK_BUDGET


def test_a_grounding_429_is_remembered_and_not_retried(ungrounded):
    web_answer, calls = ungrounded
    web_answer.web_answer("first")
    assert web_answer._ground_off_until > time.monotonic() + 60            # its retry-after (120 s) respected
    web_answer.web_answer("second")
    assert calls["grounded"] == 1 and calls["plain"] == 2                  # no paid failing call the second time


def test_web_answer_gives_the_snippets_when_the_summary_fails_or_times_out(ungrounded, monkeypatch):
    from mint.core import llm
    web_answer, calls = ungrounded

    def boom(*a, **k):
        raise RuntimeError("503")
    monkeypatch.setattr(llm, "client", lambda: NS(models=NS(generate_content=boom)))
    out = web_answer.web_answer("How hot is Springfield?")
    assert "Springfield weather" in out and not out.startswith("FAILED")


def test_web_answer_only_fails_when_nothing_at_all_was_found(ungrounded, monkeypatch):
    from mint.agents import tools as agent_tools
    web_answer, _ = ungrounded

    def down(q, n=6):
        raise OSError("offline")
    monkeypatch.setattr(agent_tools, "web_search", down)
    assert web_answer.web_answer("x").startswith("FAILED")
    assert web_answer.web_answer("  ").startswith("FAILED: no question")
    assert web_answer.TIMEOUT <= 10


def test_web_answer_is_declared_everywhere_and_the_prompts_steer_to_it():
    from mint.core import guides
    from mint.tools import harness
    assert "web_answer" in diet.CORE
    declared = {d.name: d for t in tools.tools() for d in (t.function_declarations or [])}
    assert "web_answer" in declared and "Do NOT open a browser" in declared["web_answer"].description
    assert "web_answer" in guides.WEB and "weather" in guides.WEB and "web_answer" in harness.PROMPT
    assert "web_answer" in tools._SYNC


def test_an_empty_search_is_failed_not_read_out_as_an_answer(ungrounded, monkeypatch):
    """Audit: "No results (DuckDuckGo)." came back as the spoken answer when the summariser was down."""
    from mint.agents import tools as agent_tools
    from mint.core import llm
    web_answer, _ = ungrounded
    monkeypatch.setattr(agent_tools, "web_search", lambda q, n=6: "No results (DuckDuckGo).")

    def boom(*a, **k):
        raise RuntimeError("503")
    monkeypatch.setattr(llm, "client", lambda: NS(models=NS(generate_content=boom)))
    assert web_answer.web_answer("zzz").startswith("FAILED")


def test_one_budget_covers_the_grounded_try_and_the_fallback(ungrounded, monkeypatch):
    """Audit: a slow non-429 grounding failure plus a fresh fallback budget added up to ~14 s of silence."""
    from mint.core import llm
    web_answer, _ = ungrounded
    monkeypatch.setattr(web_answer, "TIMEOUT", 2.0)
    monkeypatch.setattr(web_answer, "GROUND_TIMEOUT", 1.5)
    monkeypatch.setattr(web_answer, "FALLBACK_BUDGET", 2.0)

    class Slow:
        def generate_content(self, model, contents, config):
            time.sleep(1.4)                                            # a grounding 503, slow; not a 429
            raise RuntimeError("503 unavailable")
    monkeypatch.setattr(llm, "client", lambda: NS(models=Slow()))
    started = time.monotonic()
    web_answer.web_answer("How hot is Springfield?")
    assert time.monotonic() - started < 2.3


def test_a_429_retry_phrase_is_not_read_as_seconds():
    from mint.tools import web_answer
    web_answer._grounding_failed(RuntimeError("retry later: 429 Server busy"))
    assert web_answer._ground_off_until - time.monotonic() <= web_answer.GROUND_OFF + 1
    web_answer._ground_off_until = 0.0


def test_every_gemini_call_asks_for_a_deadline_gemini_accepts(ungrounded, monkeypatch):
    """Live 7 Dec: the summary asked for a 2-4 s deadline and Gemini refused every call ("deadline 2s is too short"),
    so web_answer only ever read out raw snippets."""
    from mint.core import llm
    web_answer, calls = ungrounded
    seen = []

    class Models:
        def generate_content(self, model, contents, config):
            seen.append(config.http_options.timeout)
            if getattr(config, "tools", None):
                raise RuntimeError("429 RESOURCE_EXHAUSTED")
            return NS(text="It is 21 degrees in Springfield.", candidates=[])
    monkeypatch.setattr(llm, "client", lambda: NS(models=Models()))
    assert web_answer.web_answer("How hot is Springfield?").startswith("It is 21 degrees")
    assert seen and min(seen) >= web_answer.MIN_DEADLINE * 1000


# --- search engine down -> Claude plan (WebSearch only); DuckDuckGo gap and back-off; slow tool is waited for ----------

@pytest.fixture
def engine_down(monkeypatch):
    from mint.agents import claude_plan
    from mint.agents import tools as agent_tools
    from mint.core import llm
    from mint.tools import web_answer
    monkeypatch.setattr(web_answer, "_ground_off_until", time.monotonic() + 999)      # grounding already skipped
    calls = {"claude": []}

    def down(q, n=6):
        raise RuntimeError("the search engine did not answer (ddg_html: blocked by a bot check (HTTP 202))")
    monkeypatch.setattr(agent_tools, "web_search", down)
    monkeypatch.setattr(claude_plan, "_ready_cached", lambda: True)
    monkeypatch.setattr(claude_plan, "ask_search", lambda q, timeout=20.0, **k: calls["claude"].append((q, timeout))
                        or "The store opens at 11 AM. Sources: apple.com")
    monkeypatch.setattr(llm, "client", lambda: pytest.fail("no Gemini call expected"))
    return web_answer, calls, claude_plan


def test_a_blocked_search_engine_falls_back_to_the_claude_plan_with_a_20_s_cap(engine_down):
    web_answer, calls, _ = engine_down
    assert web_answer.web_answer("When does the store open?") == "The store opens at 11 AM. Sources: apple.com"
    assert calls["claude"] == [("When does the store open?", 20.0)]


def test_claude_is_not_asked_when_it_is_off_or_when_the_search_merely_found_nothing(engine_down, monkeypatch):
    from mint.agents import tools as agent_tools
    web_answer, calls, claude_plan = engine_down
    monkeypatch.setattr(claude_plan, "_ready_cached", lambda: False)               # not the brain / not signed in
    assert web_answer.web_answer("x").startswith("FAILED") and calls["claude"] == []
    monkeypatch.setattr(claude_plan, "_ready_cached", lambda: True)
    monkeypatch.setattr(agent_tools, "web_search", lambda q, n=6: "No results (DuckDuckGo).")   # the engine worked
    assert web_answer.web_answer("x").startswith("FAILED") and calls["claude"] == []


def test_the_claude_search_has_only_the_websearch_tool(monkeypatch):
    from mint.agents import claude_plan
    seen = []
    monkeypatch.setattr(claude_plan, "_one_shot", lambda prompt, system, which, tools, timeout:
                        seen.append((tools, timeout)) or "ok")
    assert claude_plan.ask_search("q", 20.0) == "ok" and seen == [("WebSearch", 20.0)]


def test_duckduckgo_is_spaced_out_and_backs_off_after_a_block(monkeypatch):
    from mint.agents import tools as agent_tools
    monkeypatch.setattr(agent_tools, "DDG_GAP", 1.0)
    slept = []
    monkeypatch.setattr(agent_tools.time, "sleep", slept.append)
    monkeypatch.delenv("EXA_API_KEY", raising=False)
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    attempts = []

    def blocked(query, limit):
        attempts.append(query)
        raise RuntimeError("blocked by a bot check (HTTP 202)")
    monkeypatch.setattr(agent_tools, "_ddg_html", blocked)
    monkeypatch.setattr(agent_tools, "_ddg_lite", blocked)
    with pytest.raises(RuntimeError, match="did not answer"):
        agent_tools.web_search("a")
    assert attempts == ["a"] and agent_tools.ddg_blocked() > 500                      # blocked: lite not tried either
    with pytest.raises(RuntimeError, match="not asking again"):
        agent_tools.web_search("b")
    assert attempts == ["a"]                                                          # no request during the back-off
    monkeypatch.setitem(agent_tools._ddg_state, "blocked_until", 0.0)
    monkeypatch.setitem(agent_tools._ddg_state, "last", time.monotonic())
    monkeypatch.setattr(agent_tools, "_ddg_html", lambda q, n: [("T", "https://example.com", "s")])
    assert "example.com" in agent_tools.web_search("c")
    assert slept and 0 < slept[-1] <= agent_tools.DDG_GAP                            # the minimum gap between searches


def test_a_slow_web_answer_is_waited_for_and_never_rescued_while_it_runs():
    import asyncio
    from mint.app import background
    assert background.detach_after("web_answer") >= 30
    from tests.test_never_silent import _mint
    m = _mint()
    m._tool_task = None

    async def run():
        m._tool_task = asyncio.ensure_future(asyncio.sleep(1.0))                   # the tool is still running
        await m._silence_watch(1, time.monotonic() - 10, 0.1)                      # (long past the wait)
        m._tool_task.cancel()
    asyncio.run(run())
    assert m.session.sent == [] and not m.ui.said


def test_the_voice_model_is_told_to_say_one_moment_first():
    from mint.tools import web_answer
    assert "One moment" in web_answer.PROMPT and "One moment" in web_answer.declarations()[0].description


def test_digits_in_the_query_never_count_as_a_block(monkeypatch):
    """Audit: a plain 500 for "http error 429 meaning" matched 429 in the URL text and blocked search for 10 min."""
    import httpx
    from mint.agents import tools as agent_tools
    request = httpx.Request("GET", "https://html.duckduckgo.com/html/?q=http+error+429+meaning")
    error = httpx.HTTPStatusError("Server error '500' for url " + str(request.url), request=request,
                                  response=httpx.Response(500, request=request))

    def down(q, n):
        raise error
    blocked = []
    monkeypatch.setattr(agent_tools, "_ddg_html", down)
    monkeypatch.setattr(agent_tools, "_ddg_lite", down)
    monkeypatch.setattr(agent_tools, "_ddg_block", lambda *a, **k: blocked.append(1))
    monkeypatch.setattr(agent_tools, "_ddg_wait", lambda: None)
    with pytest.raises(Exception):
        agent_tools.web_search("http error 429 meaning")
    assert blocked == []
