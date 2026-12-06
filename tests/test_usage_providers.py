# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings ▸ Usage: Gemini and Claude counted and shown apart (each with its logo), Claude's plan limits, and the
page redrawing itself while counts come in."""
import time

import pytest

try:
    from mint.agents import claude_plan
    from mint.core import usage
    from mint.ui import settings as settings_window
    from mint.ui import settings_models
except ImportError:
    from mint import settings_models, settings_window, usage
    from mint.agents import claude_plan

AppKit = pytest.importorskip("AppKit")


@pytest.fixture
def fresh_usage(monkeypatch, tmp_path):
    monkeypatch.setattr(usage, "PATH", tmp_path / "usage.json")
    monkeypatch.setattr(usage, "_days", {})
    monkeypatch.setattr(usage, "_save_soon", lambda: None)


def test_a_claude_code_turn_counts_its_own_tokens(fresh_usage):
    before = usage.VERSION[0]
    # The result event of one turn (shape seen from Claude Code 4 Dec): usage is that turn only.
    usage.from_claude_code("claude-haiku-5-5", {"input_tokens": 2, "cache_creation_input_tokens": 3250,
                                                "cache_read_input_tokens": 649, "output_tokens": 3,
                                                "output_tokens_details": {"thinking_tokens": 1}})
    usage.from_claude_code("claude-haiku-5-5", {"input_tokens": "x", "output_tokens": None})   # odd: no crash
    usage.from_claude_code("claude-haiku-5-5", None)
    for odd in ({"output_tokens_details": {"thinking_tokens": "x"}}, {"output_tokens_details": {"thinking_tokens": [1]}},
                {"input_tokens": float("inf")}):
        usage.from_claude_code("claude-haiku-5-5", odd)     # each still counts as a request, odd field as 0
    row = usage.totals(1)[0]
    assert row["model"] == "claude-haiku-5-5" and row["requests"] == 6
    assert row["input"] == 3901 and row["output"] == 3 and row["thinking"] == 1
    assert usage.VERSION[0] == before + 6


def test_models_are_grouped_by_provider_gemini_first():
    rows = [{"model": m, "requests": 1, "input": 1, "output": 1, "thinking": 0}
            for m in ("claude-haiku-5-5", "deepseek-chat", "gemini-3.6-flash", "anthropic/claude-sonnet-5-5",
                      "gpt-5", "gemini-4-live")]
    groups = usage.by_provider(rows)
    assert [(name, kind) for name, kind, _ in groups] == [("Gemini", "gemini"), ("Claude", "anthropic"),
                                                           ("OpenAI", "openai"), ("Other", "")]
    assert [r["model"] for r in groups[1][2]] == ["claude-haiku-5-5", "anthropic/claude-sonnet-5-5"]


def test_the_claude_session_records_each_answer(monkeypatch, fresh_usage):
    seen = []
    monkeypatch.setattr(usage, "from_claude_code", lambda model, used: seen.append((model, used)))
    session = claude_plan._Session.__new__(claude_plan._Session)
    session.model, session.native_misses = "claude-sonnet-5-5", []
    session.proc = type("P", (), {"stdin": type("S", (), {"write": lambda *a: None, "flush": lambda *a: None})()})()
    import queue
    session.lines = queue.Queue()
    session.lines.put('{"type": "result", "subtype": "success", "result": "hi", "usage": {"output_tokens": 5}}\n')
    assert session.ask("hello", 5) == "hi"
    assert seen == [("claude-sonnet-5-5", {"output_tokens": 5})]


def _page(monkeypatch, facts):
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_usage", lambda self: facts)
    win = settings_window.SettingsWindow({"audio_status": lambda: "ok"})
    win.target = settings_window._SettingsTarget.alloc().initWithOwner_(win)
    win.page_key = "usage"
    column = settings_window._SettingsFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 500, 10))
    win._build_page(column, 480)
    win._jobs["usage"]["done"].wait(5)
    page = win._build_page(column, 480)

    from mint_test_meters import meter_words

    def texts(view, out):
        if isinstance(view, AppKit.NSTextField):
            out.append(str(view.stringValue()))
        out.extend(meter_words(view))
        for sub in view.subviews():
            texts(sub, out)
        return out
    return texts(page.doc, [])


DAILY = [(f"2026-12-{d:02d}", d) for d in range(1, 15)]


def test_usage_page_shows_gemini_and_claude_apart_with_plan_limits(monkeypatch):
    rows = [{"model": "gemini-4-live", "requests": 10, "input": 1000, "output": 200, "thinking": 0},
            {"model": "claude-haiku-5-5", "requests": 2, "input": 3900, "output": 30, "thinking": 0}]
    reset = time.time() + 3600
    words = _page(monkeypatch, {"rows": rows, "daily": DAILY,
                                "claude_limits": {"5h": 12.0, "5h_resets": reset, "week": 30.4}})
    assert "Gemini" in " ".join(words) and "Claude" in " ".join(words)
    assert "1,200 tokens" in words and "3,930 tokens" in words
    # Since 5 Dec: one meter per window the plan has (label + "N% used"), not a line of words.
    assert "meter:5 hours:12% used" in words and "meter:Week:30% used" in words
    assert "Total" in words


def test_plan_limits_show_even_before_mint_used_claude(monkeypatch):
    rows = [{"model": "gemini-4-live", "requests": 1, "input": 10, "output": 2, "thinking": 0}]
    words = _page(monkeypatch, {"rows": rows, "daily": DAILY, "claude_limits": {"week": 5.0}})
    assert "meter:Week:5% used" in words and not any(w.startswith("meter:5 hours") for w in words)


def test_the_usage_page_redraws_itself_when_counts_change(monkeypatch):
    win = settings_window.SettingsWindow({"audio_status": lambda: "ok"})
    drawn = []
    monkeypatch.setattr(win, "refresh", lambda keep_scroll=False: drawn.append(keep_scroll))
    win.window = type("W", (), {"isVisible": lambda self: True})()
    win.page_key = "usage"
    win._usage_seen = usage.VERSION[0]
    win._usage_check()
    assert drawn == []                                       # nothing new: no redraw
    usage.VERSION[0] += 1
    win._usage_check()
    win._usage_check()                                       # within USAGE_EVERY: once only
    assert drawn == [True]
    win.page_key = "general"
    usage.VERSION[0] += 1
    win._usage_drawn = 0.0
    win._usage_check()
    assert drawn == [True]                                   # another page: never


def test_claude_rows_in_models_carry_claudes_logo():
    """The Claude plan's row (Subscriptions) and its sheet wear Claude's logo."""
    assert settings_models.PLAN_ICONS["claude"] == "anthropic"
    assert settings_models.PLAN_ICONS["chatgpt"] == "openai"


def test_claude_model_aliases_are_grouped_under_claude():
    for alias in ("sonnet", "opus", "haiku", "claude-opus-5-1"):
        assert usage.provider(alias) == ("Claude", "anthropic")


def test_the_session_counts_the_real_model_id_from_the_result(monkeypatch, fresh_usage):
    seen = []
    monkeypatch.setattr(usage, "from_claude_code", lambda model, used: seen.append((model, used)))
    claude_plan._count_usage("sonnet", {"usage": {"output_tokens": 7}, "modelUsage": {"claude-sonnet-5-5": {}}})
    claude_plan._count_usage("opus", {"usage": {"output_tokens": 1}})               # no modelUsage: the alias
    claude_plan._count_usage("opus", {"usage": {"output_tokens": 2},
                                      "modelUsage": {"claude-haiku-5-5": {}, "claude-opus-5-1": {}}})
    assert seen == [("claude-sonnet-5-5", {"output_tokens": 7}), ("opus", {"output_tokens": 1}),
                    ("claude-opus-5-1", {"output_tokens": 2})]


def test_a_one_shot_run_is_counted_from_its_json_result(monkeypatch, fresh_usage):
    import subprocess
    reply = ('{"type": "result", "result": "answer", "usage": {"input_tokens": 10, "cache_read_input_tokens": 90, '
             '"output_tokens": 4}, "modelUsage": {"claude-haiku-5-5": {"inputTokens": 100, "outputTokens": 4}}}')
    monkeypatch.setattr(claude_plan, "binary", lambda: "/fake/claude")
    monkeypatch.setattr(claude_plan, "run_group", lambda *a, **k: subprocess.CompletedProcess(a, 0, reply, ""))
    assert claude_plan.ask_web("q", which="haiku") == "answer"
    row = next(r for r in usage.totals(1) if r["model"] == "claude-haiku-5-5")
    assert row["requests"] == 1 and row["input"] == 100 and row["output"] == 4
    assert not any(r["model"] == "haiku" for r in usage.totals(1))
    # no top-level usage: each model's modelUsage is what counts
    reply = '{"type": "result", "result": "x", "modelUsage": {"claude-opus-5-1": {"inputTokens": 5, "outputTokens": 6}}}'
    claude_plan.ask_web("q", which="opus")
    row = next(r for r in usage.totals(1) if r["model"] == "claude-opus-5-1")
    assert (row["input"], row["output"]) == (5, 6)
