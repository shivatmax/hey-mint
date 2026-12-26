# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The Claude plan's usage limit (5 Dec: "add Claude limit benching so it skips Claude when limited"). Claude's
stream reports each turn's rate_limit_event; once it says "rejected", every Claude path skips the plan until the reset
time it gives (or a back-off when a limit error names none), and Gemini answers meanwhile. Mint's own background
thinking also leaves a window's last RESERVE% to the user."""
import json
import queue
import subprocess
import time

import pytest

try:
    from mint.agents import claude_plan
    from mint.core import llm
    from mint.screen import operator as screen_operator
except ImportError:                       # the private layout
    from mint import llm, screen_operator
    from mint.agents import claude_plan


def _event(status="rejected", resets=None, windows=None, **extra):
    info = {"status": status, "resetsAt": resets, "rateLimitType": "five_hour", **extra}
    if windows is not None:
        info["unifiedWindows"] = windows
    return {"type": "rate_limit_event", "rate_limit_info": info}


@pytest.fixture
def signed_in(monkeypatch):
    """Claude chosen, installed and signed in - only the limit can stop it."""
    monkeypatch.setattr(claude_plan, "enabled", lambda: True)
    monkeypatch.setattr(claude_plan, "binary", lambda: "/bin/claude")
    monkeypatch.setattr(claude_plan, "auth_paused", lambda: False)
    monkeypatch.setattr(claude_plan, "_cached_or_refresh", lambda assume_ok=False: {"loggedIn": True,
                                                                                    "authMethod": "claude.ai"})
    monkeypatch.setattr(claude_plan, "status", lambda fresh=False: {"loggedIn": True, "authMethod": "claude.ai"})
    monkeypatch.setattr(claude_plan, "_on_loop", lambda: False)
    monkeypatch.setattr(llm, "_brain_scope", lambda: True)


def test_a_rejected_event_benches_claude_until_its_reset_time(signed_in):
    resets = time.time() + 2 * 3600
    claude_plan.note_rate_limit(_event("rejected", resets))
    assert abs(claude_plan.limit_state()["until"] - resets) < 1
    why = claude_plan.limited()
    assert "limit" in why and "Gemini" in why
    assert claude_plan.problem() == why
    assert not claude_plan._ready_cached()
    assert not llm.claude_thinks("memory notes") and not llm.claude_thinks("pointing")
    assert not screen_operator._claude_ready()


def test_an_allowed_event_clears_the_bench(signed_in):
    claude_plan.note_rate_limit(_event("rejected", time.time() + 3600))
    claude_plan.note_rate_limit(_event("allowed", time.time() + 3600))
    assert claude_plan.limited() == "" and claude_plan.limit_state()["strikes"] == 0
    assert claude_plan._ready_cached() and llm.claude_thinks("memory notes")


def test_a_full_window_paid_by_overage_is_not_a_limit(signed_in):
    """The top status is what happened to the request: allowed (overage) even with a window rejected."""
    windows = {"five_hour": {"utilization": 1.0, "resetsAt": time.time() + 3600, "status": "rejected"}}
    claude_plan.note_rate_limit(_event("allowed", time.time() + 3600, windows, isUsingOverage=True))
    assert claude_plan.limited() == ""


def test_a_window_rejected_without_a_top_status_benches_to_that_window(signed_in):
    later = time.time() + 5 * 3600
    windows = {"five_hour": {"utilization": 0.4, "resetsAt": time.time() + 600, "status": "allowed"},
               "seven_day": {"utilization": 1.0, "resetsAt": later, "status": "rejected"}}
    claude_plan.note_rate_limit({"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": windows}})
    assert abs(claude_plan.limit_state()["until"] - later) < 1


def test_a_reset_time_far_in_the_future_is_a_misread_and_backs_off_instead(signed_in):
    claude_plan.note_rate_limit(_event("rejected", time.time() + 30 * 86400))
    left = claude_plan.limit_state()["until"] - time.time()
    assert 100 < left <= claude_plan.LIMIT_BACKOFF[0] + 1


def test_a_limit_error_with_a_clock_time_benches_until_then():
    claude_plan._classify("You've hit your limit · resets 3pm (Asia/Kolkata)", bench=True)
    # 3 pm in the zone the message names, whatever this Mac's own zone is (CI runs in UTC)
    from datetime import datetime
    from zoneinfo import ZoneInfo
    until = datetime.fromtimestamp(claude_plan.limit_state()["until"], ZoneInfo("Asia/Kolkata"))
    assert (until.hour, until.minute) == (15, 0)
    assert 0 < claude_plan.limit_state()["until"] - time.time() <= 86400


def test_a_limit_error_with_an_epoch_benches_until_it():
    stamp = int(time.time()) + 4000
    error = claude_plan._classify(f"Claude AI usage limit reached|{stamp}", bench=True)
    assert error.kind == "limit" and claude_plan.limit_state()["until"] == stamp


def test_limit_errors_with_no_time_back_off_longer_each_time():
    claude_plan._classify("API Error: 429 rate limit", bench=True)
    first = claude_plan.limit_state()["until"] - time.time()
    claude_plan._plan_limit["out"] = {"plan": time.time() - 1}   # the first bench ran out; still limited
    claude_plan._classify("API Error: 429 rate limit", bench=True)
    second = claude_plan.limit_state()["until"] - time.time()
    assert first == pytest.approx(claude_plan.LIMIT_BACKOFF[0], abs=2)
    assert second == pytest.approx(claude_plan.LIMIT_BACKOFF[1], abs=2)


def test_the_error_after_a_rejected_event_keeps_the_events_reset_time():
    resets = time.time() + 3 * 3600
    claude_plan.note_rate_limit(_event("rejected", resets))
    claude_plan._classify("Claude usage limit reached", bench=True)
    assert abs(claude_plan.limit_state()["until"] - resets) < 1


def test_the_bench_survives_a_restart_and_an_old_one_does_not():
    resets = time.time() + 3600
    claude_plan.note_rate_limit(_event("rejected", resets))
    assert json.loads(claude_plan.LIMIT_FILE.read_text())["out"]["five_hour"] == pytest.approx(resets, abs=1)
    claude_plan._plan_limit.update(out={}, strikes=0, loaded=False)           # a new Mint process
    assert claude_plan.limited()
    claude_plan.LIMIT_FILE.write_text(json.dumps({"out": {"five_hour": time.time() - 5}, "strikes": 3}))
    claude_plan._plan_limit.update(out={}, strikes=0, loaded=False)
    assert claude_plan.limited() == ""


def test_look_and_one_shot_refuse_at_once_without_starting_claude(signed_in, monkeypatch):
    claude_plan.note_rate_limit(_event("rejected", time.time() + 3600))
    monkeypatch.setattr(claude_plan, "seeing_session", lambda *a, **k: pytest.fail("a session was started"))
    monkeypatch.setattr(claude_plan, "_start_fresh_spare", lambda *a, **k: pytest.fail("a spare was started"))
    monkeypatch.setattr(claude_plan, "run_group", lambda *a, **k: pytest.fail("claude -p was run"))
    with pytest.raises(claude_plan.ClaudeError) as error:
        claude_plan.look("which box?", reuse=True)
    assert error.value.kind == "limit"
    with pytest.raises(claude_plan.ClaudeError) as error:
        claude_plan.think("hi", "system")
    assert error.value.kind == "limit"


def test_generate_goes_straight_to_gemini_while_limited(signed_in, monkeypatch):
    claude_plan.note_rate_limit(_event("rejected", time.time() + 3600))
    monkeypatch.setattr(claude_plan, "look", lambda *a, **k: pytest.fail("Claude was asked"))
    monkeypatch.setattr(llm, "gemini", lambda *a, **k: ("from gemini", "gemini-x"))
    assert llm.generate("hello", kind="summary") == ("from gemini", "gemini-x")


def test_the_reserve_keeps_background_work_off_the_last_of_a_window(signed_in, monkeypatch):
    windows = {"five_hour": {"utilization": 0.93, "resetsAt": time.time() + 3600, "status": "allowed"},
               "seven_day": {"utilization": 0.2, "resetsAt": time.time() + 86400, "status": "allowed"}}
    claude_plan.note_rate_limit(_event("allowed", time.time() + 3600, windows))
    assert claude_plan.limited() == ""                                    # a job the user asked for still runs
    assert "93%" in claude_plan.limited(background=True)
    assert not llm.claude_thinks("memory notes")                          # Mint's own chores leave it to the user
    assert llm.claude_thinks("pointing") and llm.claude_thinks("translate screen")   # the user is waiting on these
    monkeypatch.setattr(claude_plan, "_reserve", lambda: 100.0)           # prefs claude_reserve = 100: off
    assert claude_plan.limited(background=True) == ""


def test_a_window_that_already_reset_is_not_reserved(signed_in):
    windows = {"five_hour": {"utilization": 0.97, "resetsAt": time.time() - 10, "status": "allowed"}}
    claude_plan.note_rate_limit(_event("allowed", time.time() - 10, windows))
    assert claude_plan.limited(background=True) == ""


def test_one_shot_reads_the_rate_limit_lines_of_the_stream(monkeypatch):
    resets = int(time.time()) + 7200
    lines = [json.dumps({"type": "system", "subtype": "init"}),
             json.dumps(_event("rejected", resets)),
             json.dumps({"type": "result", "is_error": True, "result": "Claude usage limit reached"})]
    seen = {}

    def run(args, **k):
        seen["args"] = args
        return subprocess.CompletedProcess(args, 1, "\n".join(lines), "")
    monkeypatch.setattr(claude_plan, "binary", lambda: "/bin/claude")
    monkeypatch.setattr(claude_plan, "run_group", run)
    with pytest.raises(claude_plan.ClaudeError) as error:
        claude_plan.think("hi", "system", "haiku")
    assert error.value.kind == "limit"
    assert seen["args"][seen["args"].index("--output-format") + 1] == "stream-json"
    assert claude_plan.limit_state()["until"] == resets


def test_one_shot_success_on_the_stream_clears_the_bench_and_answers(monkeypatch):
    claude_plan._plan_limit.update(out={"five_hour": time.time() - 1}, strikes=2)
    lines = [json.dumps(_event("allowed", time.time() + 3600)),
             json.dumps({"type": "result", "is_error": False, "result": "fine"})]
    monkeypatch.setattr(claude_plan, "binary", lambda: "/bin/claude")
    monkeypatch.setattr(claude_plan, "run_group", lambda args, **k: subprocess.CompletedProcess(args, 0, "\n".join(lines), ""))
    assert claude_plan.think("hi", "system", "haiku") == "fine"
    assert claude_plan.limit_state()["strikes"] == 0


def test_a_sessions_stream_notes_the_limit_before_the_error(monkeypatch):
    """The warm sessions (jobs, the operator, pointing) see the same event in their stream."""
    resets = time.time() + 3600

    class _Stdin:
        def write(self, text):
            pass

        def flush(self):
            pass

    class _Proc:
        stdin = _Stdin()

        def poll(self):
            return None

        def kill(self):
            pass

    session = object.__new__(claude_plan._Session)
    session.proc, session.model, session.native_misses = _Proc(), "haiku", []
    session.lines = queue.Queue()
    for event in (_event("rejected", resets), {"type": "result", "is_error": True, "subtype": "success",
                                               "result": "usage limit reached"}):
        session.lines.put(json.dumps(event) + "\n")
    with pytest.raises(claude_plan.ClaudeError) as error:
        session.ask("hi", 5)
    assert error.value.kind == "limit" and abs(claude_plan.limit_state()["until"] - resets) < 1


# --- audit 1 (6 Dec) ------------------------------------------------------------------------------------------------

def test_classifying_a_coding_jobs_output_never_benches_the_plan():
    """claude_code reads a Cody job's own failure through _classify (for the sign-in state): a "429" or "quota" in
    the user's build output is not Mint's plan running out."""
    assert claude_plan._classify("curl: HTTP 429 from the user's own API in tests").kind == "limit"
    assert claude_plan.limited() == "" and claude_plan.limit_state()["strikes"] == 0


def test_a_one_window_event_keeps_the_other_windows_reading(signed_in):
    windows = {"five_hour": {"utilization": 0.2, "resetsAt": time.time() + 3600, "status": "allowed"},
               "seven_day": {"utilization": 0.95, "resetsAt": time.time() + 86400, "status": "allowed"}}
    claude_plan.note_rate_limit(_event("allowed", time.time() + 3600, windows))
    claude_plan.note_rate_limit({"type": "rate_limit_event", "rate_limit_info": {
        "status": "allowed", "rateLimitType": "five_hour", "utilization": 0.25, "resetsAt": time.time() + 3600}})
    assert "weekly" in claude_plan.limited(background=True)


def test_an_allowed_event_for_another_window_keeps_the_bench(signed_in):
    claude_plan.note_rate_limit(_event("rejected", time.time() + 3600))             # five_hour is out
    claude_plan.note_rate_limit({"type": "rate_limit_event", "rate_limit_info": {
        "status": "allowed", "rateLimitType": "seven_day", "utilization": 0.3, "resetsAt": time.time() + 86400}})
    assert claude_plan.limited()


def test_a_stream_with_no_result_line_is_an_error_not_an_empty_answer(monkeypatch):
    lines = [json.dumps({"type": "system", "subtype": "init"}), json.dumps(_event("allowed", time.time() + 60))]
    monkeypatch.setattr(claude_plan, "binary", lambda: "/bin/claude")
    monkeypatch.setattr(claude_plan, "run_group", lambda args, **k: subprocess.CompletedProcess(args, 0, "\n".join(lines), ""))
    with pytest.raises(claude_plan.ClaudeError):
        claude_plan.think("hi", "system", "haiku")


# --- audit 2 (6 Dec) ------------------------------------------------------------------------------------------------

def test_a_whole_1_0_utilization_is_a_full_window_not_one_percent(signed_in):
    """Claude reports fractions (measured 5 Dec: 0.01 = 1%): 1.0 beside 0.0 is a full window (paid by overage)."""
    windows = {"five_hour": {"utilization": 1.0, "resetsAt": time.time() + 3600, "status": "allowed"},
               "seven_day": {"utilization": 0.0, "resetsAt": time.time() + 86400, "status": "allowed"}}
    claude_plan.note_rate_limit(_event("allowed", time.time() + 3600, windows))
    assert claude_plan.limit_state()["windows"]["5h"]["used"] == 100.0
    assert "100%" in claude_plan.limited(background=True)


_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _day_after_tomorrow() -> int:
    """A weekday 2 days ahead: "resets <day> 9am" is then always more than an hour away (a fixed "Mon 9am" was 54
    minutes away on a Monday at 08:06 and the test failed by the clock, not by the code)."""
    return (time.localtime().tm_wday + 2) % 7


def test_a_limit_text_that_names_a_day_backs_off_an_hour_at_least():
    claude_plan._classify(f"You've hit your weekly limit · resets {_DAYS[_day_after_tomorrow()]} 9am", bench=True)
    assert claude_plan.limit_state()["until"] - time.time() >= 3600 - 2


def test_a_limit_text_with_a_weekday_and_time_benches_until_that_day():
    day = _day_after_tomorrow()
    claude_plan._classify(f"You've hit your weekly limit · resets {_DAYS[day]} 9am", bench=True)
    until = time.localtime(claude_plan.limit_state()["until"])
    assert (until.tm_wday, until.tm_hour) == (day, 9)
    assert 0 < claude_plan.limit_state()["until"] - time.time() <= 7 * 86400 + 3600


def test_a_limit_text_with_a_date_it_cannot_read_backs_off_an_hour():
    claude_plan._classify("Claude usage limit reached · resets Dec 9, 3pm", bench=True)
    assert claude_plan.limit_state()["until"] - time.time() >= 3600 - 2


@pytest.mark.parametrize("text", ["You've hit your weekly limit", "5-hour limit reached ∙ resets 3pm",
                                  "Opus limit exceeded", "You have reached your usage limit"])
def test_plan_limit_wordings_are_limits(text):
    assert claude_plan._classify(text).kind == "limit"


@pytest.mark.parametrize("text", ["Context limit reached - /compact or /clear to continue",
                                  "Output token limit exceeded", "the file size limit reached"])
def test_other_limits_are_not_the_plans(text):
    assert claude_plan._classify(text).kind != "limit"


# --- audit 3 (6 Dec) ------------------------------------------------------------------------------------------------

def test_signing_in_or_out_lifts_the_bench(monkeypatch):
    """Another account (what a limit message suggests) must not wait for the old account's reset."""
    claude_plan.note_rate_limit(_event("rejected", time.time() + 3 * 86400))
    monkeypatch.setattr(claude_plan, "binary", lambda: "")
    claude_plan.sign_in()
    assert claude_plan.limited() == "" and not claude_plan.LIMIT_FILE.exists()
    claude_plan.note_rate_limit(_event("rejected", time.time() + 3 * 86400))
    monkeypatch.setattr(claude_plan, "close_all", lambda: None)
    claude_plan.sign_out()
    assert claude_plan.limited() == ""


def test_settings_test_asks_claude_even_while_benched(signed_in, monkeypatch):
    try:
        from mint.ui import settings_models
    except ImportError:
        from mint import settings_models
    claude_plan.note_rate_limit(_event("rejected", time.time() + 3600))
    monkeypatch.setattr(claude_plan, "think", lambda *a, **k: "ok")
    assert settings_models.claude_test().startswith("Works")


def test_a_reset_time_with_a_zone_is_read_in_that_zone(monkeypatch):
    claude_plan._classify("5-hour limit reached ∙ resets 3pm (America/New_York)", bench=True)
    from datetime import datetime
    from zoneinfo import ZoneInfo
    at = datetime.fromtimestamp(claude_plan.limit_state()["until"], ZoneInfo("America/New_York"))
    assert (at.hour, at.minute) == (15, 0)


@pytest.mark.parametrize("text", ["You have reached the limit of 20 images per request",
                                  "Prompt reached the limit for tool calls", "hit the limit"])
def test_a_limit_of_something_else_is_not_the_plans(text):
    assert claude_plan._classify(text, bench=True).kind != "limit"
    assert claude_plan.limited() == ""


def test_the_error_texts_reset_time_wins_over_a_short_back_off():
    claude_plan.note_rate_limit(_event("rejected", None))                   # no resetsAt: 2 minutes
    claude_plan._classify("You've hit your weekly limit · resets in 30 hours", bench=True)
    assert claude_plan.limit_state()["until"] - time.time() > 29 * 3600


def test_odd_window_shapes_never_break_a_turn():
    claude_plan.note_rate_limit({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed",
                                                                                 "unifiedWindows": [1, 2]}})
    claude_plan.note_rate_limit({"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {"x": 3}}})
    claude_plan.note_rate_limit({"type": "rate_limit_event", "rate_limit_info": "rejected"})


@pytest.mark.parametrize("text,hours", [("resets in 2 hrs", 2), ("try again in 1 hr", 1), ("resets in 45 mins", 0.75)])
def test_relative_reset_wordings(text, hours):
    now = time.time()
    assert claude_plan._reset_from_text(text, now) == pytest.approx(now + hours * 3600, abs=1)


def test_an_allowed_event_for_one_window_keeps_a_bench_set_from_error_text():
    claude_plan._classify("You've hit your weekly limit · resets in 30 hours", bench=True)
    claude_plan.note_rate_limit({"type": "rate_limit_event", "rate_limit_info": {
        "status": "allowed", "rateLimitType": "five_hour", "utilization": 0.1, "resetsAt": time.time() + 3600}})
    assert claude_plan.limited()


# --- audit 4 (6 Dec): one bench per window ---------------------------------------------------------------------------

def test_clearing_also_forgets_the_reserve_readings(signed_in):
    windows = {"five_hour": {"utilization": 0.95, "resetsAt": time.time() + 3600, "status": "allowed"}}
    claude_plan.note_rate_limit(_event("allowed", time.time() + 3600, windows))
    assert claude_plan.limited(background=True)
    claude_plan.clear_limit()
    assert claude_plan.limited(background=True) == ""


def test_an_event_naming_other_windows_keeps_the_weekly_bench():
    week = time.time() + 3 * 86400
    claude_plan.note_rate_limit({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected",
        "unifiedWindows": {"seven_day": {"utilization": 1.0, "resetsAt": week, "status": "rejected"}}}})
    claude_plan.note_rate_limit({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed",
        "unifiedWindows": {"five_hour": {"utilization": 0.1, "resetsAt": time.time() + 3600, "status": "allowed"}}}})
    assert abs(claude_plan.limit_state()["until"] - week) < 1


def test_a_shorter_window_rejected_later_never_shortens_a_longer_bench():
    week = time.time() + 3 * 86400
    claude_plan.note_rate_limit({"type": "rate_limit_event", "rate_limit_info": {
        "status": "rejected", "rateLimitType": "seven_day", "resetsAt": week}})
    claude_plan.note_rate_limit({"type": "rate_limit_event", "rate_limit_info": {
        "status": "rejected", "rateLimitType": "five_hour", "resetsAt": time.time() + 3600}})
    assert abs(claude_plan.limit_state()["until"] - week) < 1


def test_the_window_that_was_out_coming_back_lifts_its_bench_only():
    claude_plan.note_rate_limit({"type": "rate_limit_event", "rate_limit_info": {
        "status": "rejected", "rateLimitType": "five_hour", "resetsAt": time.time() + 3600}})
    claude_plan.note_rate_limit({"type": "rate_limit_event", "rate_limit_info": {
        "status": "allowed", "rateLimitType": "five_hour", "utilization": 0.1, "resetsAt": time.time() + 18000}})
    assert claude_plan.limited() == ""


@pytest.mark.parametrize("text,hours", [("try again in 1 hour 30 minutes", 1.5), ("resets in 1 day", 24),
                                        ("resets in 2 days, 3 hours", 51)])
def test_relative_resets_add_up_their_units(text, hours):
    now = time.time()
    assert claude_plan._reset_from_text(text, now) == pytest.approx(now + hours * 3600, abs=1)


def test_a_zone_with_digits_is_read():
    claude_plan._classify("5-hour limit reached ∙ resets 3pm (Etc/GMT+5)", bench=True)
    from datetime import datetime
    from zoneinfo import ZoneInfo
    at = datetime.fromtimestamp(claude_plan.limit_state()["until"], ZoneInfo("Etc/GMT+5"))
    assert (at.hour, at.minute) == (15, 0)


# --- telling the user, and Cody (6 Dec: "build everything") ----------------------------------------------------------

@pytest.fixture
def cards(monkeypatch):
    shown = []
    monkeypatch.setattr(claude_plan, "_tell_user", lambda title, text, tint="orange": shown.append((title, text, tint)))
    return shown


def test_one_card_when_claude_starts_resting(cards):
    resets = time.time() + 3600
    claude_plan.note_rate_limit(_event("rejected", resets))
    claude_plan.note_rate_limit(_event("rejected", resets))               # the same bench again: no second card
    claude_plan._classify("Claude usage limit reached", bench=True)       # the same turn's error: none either
    assert len(cards) == 1
    title, text, _ = cards[0]
    assert title == "Claude is resting" and "Gemini" in text and claude_plan._clock(resets) in text


def test_a_new_bench_after_the_last_one_ended_gets_a_new_card(cards):
    claude_plan.note_rate_limit(_event("rejected", time.time() + 3600))
    claude_plan._told["bench"] = time.time() - 1                          # that bench is over
    claude_plan._plan_limit["out"] = {}
    claude_plan._classify("You've hit your weekly limit · resets in 30 hours", bench=True)
    assert len(cards) == 2


def test_no_card_while_claude_is_allowed(cards):
    claude_plan.note_rate_limit(_event("allowed", time.time() + 3600))
    assert cards == []


def test_one_card_when_the_reserve_moves_background_work_to_gemini(signed_in, cards):
    windows = {"five_hour": {"utilization": 0.92, "resetsAt": time.time() + 3600, "status": "allowed"}}
    claude_plan.note_rate_limit(_event("allowed", time.time() + 3600, windows))
    for _ in range(3):
        llm.claude_thinks("memory notes")
    assert len(cards) == 1 and cards[0][0] == "Saving Claude for you" and "92%" in cards[0][1]
    assert cards[0][2] == "blue"


def _cody():
    try:
        from mint.agents import claude_code
    except ImportError:
        from mint.agents import claude_code
    return claude_code


def test_cody_skips_claude_code_while_the_plan_is_out(signed_in):
    claude_code = _cody()
    assert claude_code.problem() == ""
    claude_plan.note_rate_limit(_event("rejected", time.time() + 3600))
    assert "limit" in claude_code.problem()


def test_codys_own_stream_benches_the_plan():
    """Cody runs on the same login: its rate_limit_event lines count like Mint's own."""
    claude_code = _cody()
    resets = time.time() + 3600
    assert claude_code._event(None, None, json.dumps(_event("rejected", resets))) == ("", "")
    assert abs(claude_plan.limit_state()["until"] - resets) < 1


# --- audit 6 Dec: notices ---------------------------------------------------------------------------------------------

def test_a_notice_never_replaces_the_answer_card_the_user_is_reading(monkeypatch):
    try:
        from mint.ui import island as isl
    except ImportError:
        from mint import island as isl
    monkeypatch.setattr(isl.gfx, "kick_soon", lambda: None)
    board = isl.Island.__new__(isl.Island)
    board.pushed, board.providers, board.hidden, board.shown, board.rect = [], [], set(), False, None
    answer = isl.InfoCard({"title": "Unread emails", "number": 12})
    notice = isl.NoticeCard({"title": "Claude is resting", "subtitle": "until 3 PM"})
    board._push(answer, 20)
    board._push(notice, 30)
    assert [s for s, _ in board.pushed] == [answer, notice]
    assert board._pick(0) is answer                  # the answer first; the notice waits behind it
    board.dismiss(answer)
    assert board._pick(0) is notice


def test_after_clearing_a_new_bench_is_told_again(cards):
    resets = time.time() + 3600
    claude_plan.note_rate_limit(_event("rejected", resets))
    claude_plan.clear_limit()
    claude_plan.note_rate_limit(_event("rejected", resets))
    assert len(cards) == 2


def test_a_jittering_reset_time_is_still_one_reserve_card(signed_in, cards):
    base = time.time() + 3600
    for jitter in (0, 1.4, -0.7, 2.2):
        windows = {"five_hour": {"utilization": 0.95, "resetsAt": base + jitter, "status": "allowed"}}
        claude_plan.note_rate_limit(_event("allowed", base + jitter, windows))
        claude_plan.limited(background=True)
    assert len(cards) == 1


def test_a_notice_waits_behind_every_other_card():
    try:
        from mint.ui import island as isl
    except ImportError:
        from mint import island as isl
    others = [c.priority for c in vars(isl).values() if isinstance(c, type) and issubclass(c, isl.Scene)
              and c not in (isl.NoticeCard, isl.StarScene) and isinstance(getattr(c, "priority", 0), int) and c.priority > 0]
    assert isl.NoticeCard.priority < min(others + [25])         # 25: a tracker that just started (set per frame)
    assert isl.StarScene.priority < isl.NoticeCard.priority     # (the ask for a star never covers a notice)


def test_a_notice_waits_unseen_behind_a_recording_and_then_shows_its_time(monkeypatch):
    try:
        from mint.ui import island as isl
    except ImportError:
        from mint import island as isl
    monkeypatch.setattr(isl.gfx, "kick_soon", lambda: None)
    clock = [1000.0]
    monkeypatch.setattr(isl.time, "time", lambda: clock[0])

    class _Recording(isl.Scene):
        key, priority = "rec", 90

        def signature(self):
            return "rec"
    recording = _Recording()
    board = isl.Island.__new__(isl.Island)
    board.pushed, board.hidden, board.shown, board.rect = [], set(), False, None
    board.providers = [lambda now: recording if clock[0] < 1200 else None]
    notice = isl.NoticeCard({"title": "Claude is resting", "subtitle": "until 3 PM"})
    board._push(notice, 30)
    while clock[0] < 1200:                            # 200 s behind the recording (more than its 30 s)
        assert board._pick(0) is recording
        clock[0] += 1
    assert board._pick(0) is notice                   # then it shows ...
    clock[0] += isl.NoticeCard.shown_for - 1
    assert board._pick(0) is notice                   # ... for its own time
    clock[0] += 2
    assert board._pick(0) is None


def test_a_notice_unseen_for_too_long_is_dropped(monkeypatch):
    try:
        from mint.ui import island as isl
    except ImportError:
        from mint import island as isl
    monkeypatch.setattr(isl.gfx, "kick_soon", lambda: None)
    clock = [1000.0]
    monkeypatch.setattr(isl.time, "time", lambda: clock[0])
    board = isl.Island.__new__(isl.Island)
    board.pushed, board.hidden, board.shown, board.rect = [], set(), False, None

    class _Busy(isl.Scene):
        key, priority = "busy", 90

        def signature(self):
            return "busy"
    busy = _Busy()
    board.providers = [lambda now: busy]
    board._push(isl.NoticeCard({"title": "x"}), 30)
    for _ in range(int(isl.NoticeCard.WAIT) + 40):
        board._pick(0)
        clock[0] += 1
    assert board.pushed == []
