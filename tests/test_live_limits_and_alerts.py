# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Claude's plan limits read live (one tiny `claude -p` request on the user's own login), and the notch pop-up
mode for coding agents (prefs "agent_alerts"). The CLI is faked: no network, no real claude."""
import json
import os
import subprocess
import types

import pytest

try:                                    # the published layout
    from mint.tools import agent_watch
except ImportError:                     # the private working copy
    from mint import agent_watch

_REAL_LIVE = agent_watch.claude_live


def _event(windows, **info):
    body = {"status": "allowed", "rateLimitType": "five_hour", "unifiedWindows": windows}
    body.update(info)
    return json.dumps({"type": "rate_limit_event", "rate_limit_info": body})


STREAM = "\n".join([
    json.dumps({"type": "system", "subtype": "init"}),
    _event({"five_hour": {"utilization": 12, "resetsAt": 1796417400, "status": "allowed"},
            "seven_day": {"utilization": 34, "resetsAt": 1796853600, "status": "allowed"}}),
    json.dumps({"type": "result", "result": "ok"}),
])


@pytest.fixture(autouse=True)
def _clean(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_watch, "claude_live", _REAL_LIVE)       # (conftest stubs it out)
    monkeypatch.setattr(agent_watch, "ACCOUNT_FILE", str(tmp_path / "account.json"))
    monkeypatch.setattr(agent_watch, "claude_account_fetch", lambda *a, **k: dict(TEAM))    # (signed in)
    monkeypatch.setattr(agent_watch, "_acct", {"data": {}, "at": -1e9, "busy": False,
                                                  "confirmed": False, "signed_out": False, "loaded": False})
    monkeypatch.setattr(agent_watch, "CLAUDE_LIVE_FILE", str(tmp_path / "live.json"))
    monkeypatch.setattr(agent_watch, "CLAUDE_LIMITS", (str(tmp_path / "none.json"),))
    monkeypatch.setattr(agent_watch, "CLAUDE_APP_USAGE", str(tmp_path / "none-app.json"))
    monkeypatch.setattr(agent_watch, "_app_usage", {"mtime": 0.0, "data": {}})
    monkeypatch.setattr(agent_watch, "_claude_file", {"mtime": 0.0, "data": {}})
    monkeypatch.setattr(agent_watch, "_claude_live", {"reading": None, "loaded": False, "busy": False,
                                                      "started": -1e9, "auto": -1e9})


def test_parse_percent_and_fraction():
    r = agent_watch.parse_claude_events(STREAM, now=1000.0)
    assert r["5h"] == 12.0 and r["5h_resets"] == 1796417400.0     # whole numbers: percent
    assert r["week"] == 34.0
    f = agent_watch.parse_claude_events(_event({"seven_day": {"utilization": 0.34}}))
    assert f["week"] == pytest.approx(34.0)                       # fractional and <= 1: a fraction
    assert r["at"] == 1000.0 and r["live"] and r["source"] == "cli"
    assert agent_watch._percent(0) == 0 and agent_watch._percent(1) == 1 and agent_watch._percent(34.5) == 34.5
    assert agent_watch._percent(0.5) == 50 and agent_watch._percent(None) is None


def test_parse_weekly_only_and_other_windows():
    r = agent_watch.parse_claude_events(_event({"seven_day": {"utilization": 41, "resetsAt": 1796853600}}))
    assert "5h" not in r and r["week"] == 41 and "extra" not in r
    r = agent_watch.parse_claude_events(_event({"seven_day": {"utilization": 0.03, "resetsAt": 5},
                                                "seven_day_opus": {"utilization": 0.5, "resetsAt": 6}}))
    assert r["extra"]["seven_day_opus"] == {"used": 50.0, "resets": 6.0}
    assert agent_watch.window_label("seven_day_opus") == "Week (Opus)"
    assert agent_watch.parse_claude_events("nothing\n{bad json") is None
    assert agent_watch.parse_claude_events(json.dumps({"type": "result"})) is None


def test_env_has_no_api_billing_or_config_dir(monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "ANTHROPIC_FOO", "CLAUDE_CONFIG_DIR",
              "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_OAUTH_TOKEN"):
        monkeypatch.setenv(k, "x")
    monkeypatch.setenv("HOME_KEEP", "yes")
    env = agent_watch.claude_live_env()
    assert not [k for k in env if k.startswith("ANTHROPIC_") or k.startswith("CLAUDE_CODE_USE_")]
    assert "CLAUDE_CONFIG_DIR" not in env and "CLAUDE_CODE_OAUTH_TOKEN" not in env
    assert env["HOME_KEEP"] == "yes"


def _fake_cli(monkeypatch, calls, stdout=STREAM):
    def run(args, **kw):
        calls.append((args, kw))
        return types.SimpleNamespace(stdout=stdout, returncode=0)
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(agent_watch.shutil if hasattr(agent_watch, "shutil") else __import__("shutil"),
                        "which", lambda name: "/fake/claude")
    try:
        from mint.agents import claude_plan
        monkeypatch.setattr(claude_plan, "binary", lambda: "/fake/claude")
    except ImportError:
        pass


def test_live_run_is_tiny_and_side_effect_free(monkeypatch):
    calls = []
    _fake_cli(monkeypatch, calls)
    r = agent_watch.claude_live()
    args, kw = calls[0]
    for flag in ("--tools", "--setting-sources", "--strict-mcp-config", "--disable-slash-commands",
                 "--no-session-persistence", "--system-prompt"):
        assert flag in args
    assert args[args.index("--tools") + 1] == "" and args[args.index("--setting-sources") + 1] == ""
    assert kw["stdin"] == subprocess.DEVNULL and kw["timeout"] <= 60
    assert "CLAUDE_CONFIG_DIR" not in kw["env"] and os.path.basename(kw["cwd"]).startswith("mint-limits-")
    assert r["week"] == 34.0


def test_rate_limited_runs(monkeypatch):
    calls = []
    _fake_cli(monkeypatch, calls)
    assert agent_watch.refresh_claude(block=True) == "started"
    assert agent_watch.refresh_claude(block=True) == "skipped"             # < 60 s after the last one
    assert len(calls) == 1
    agent_watch._claude_live["started"] = -1e9                             # a minute later: manual is fine
    assert agent_watch.refresh_claude(block=True) == "started" and len(calls) == 2
    agent_watch._claude_live["started"] = -1e9
    assert agent_watch.refresh_claude(block=True, auto=True) == "skipped"  # automatic: the reading is fresh
    assert len(calls) == 2


def test_auto_only_when_old_and_not_again(monkeypatch):
    calls = []
    _fake_cli(monkeypatch, calls)
    agent_watch._claude_live["reading"] = {"at": __import__("time").time() - 3600, "week": 5.0, "live": True,
                                           "source": "cli", "week_resets": 0.0}
    agent_watch._claude_live["loaded"] = True
    done = []
    assert agent_watch.refresh_claude(block=True, auto=True, done=lambda: done.append(1)) == "started" and done
    agent_watch._claude_live["started"] = -1e9
    agent_watch._claude_live["reading"] = None
    assert agent_watch.refresh_claude(block=True, auto=True) == "skipped"  # one automatic attempt per 10 min
    assert len(calls) == 1


def test_failure_keeps_the_old_reading(monkeypatch):
    calls = []
    _fake_cli(monkeypatch, calls)
    agent_watch.refresh_claude(block=True)
    old = agent_watch.claude_live_reading()
    _fake_cli(monkeypatch, calls, stdout="Not logged in")
    agent_watch._claude_live["started"] = -1e9
    agent_watch.refresh_claude(block=True)
    assert agent_watch.claude_live_reading() == old and not agent_watch.claude_live_busy()


def test_cache_file_is_read_back(monkeypatch):
    calls = []
    _fake_cli(monkeypatch, calls)
    agent_watch.refresh_claude(block=True)
    monkeypatch.setattr(agent_watch, "_claude_live", {"reading": None, "loaded": False, "busy": False,
                                                      "started": -1e9, "auto": -1e9})
    assert agent_watch.claude_live_reading()["week"] == 34.0


def test_limits_come_from_the_live_reading_not_the_status_line(tmp_path, monkeypatch):
    import time
    now = time.time()
    (tmp_path / "none.json").write_text(json.dumps({
        "updatedAt": (now - 60) * 1000,
        "rate_limits": {"five_hour": {"used_percentage": 90, "resets_at": now + 3600},
                        "seven_day": {"used_percentage": 80, "resets_at": now + 86400}}}))
    monkeypatch.setattr(agent_watch, "CLAUDE_LIMITS", (str(tmp_path / "none.json"),))
    agent_watch._acct.update(data=dict(TEAM), at=time.monotonic(), confirmed=True, loaded=True)
    assert "claude" not in agent_watch.limits(live=False)             # a status line has no account: not used
    agent_watch._claude_live.update(loaded=True, reading={"at": now - 120, "week": 7.0, "week_resets": now + 86400,
                                                          "live": True, "source": "cli", "org": "team-org"})
    got = agent_watch.limits(live=False)["claude"]
    assert got["week"] == 7.0 and "5h" not in got                    # weekly-only: no 5-hour slot at all


def test_live_reading_stays_until_its_window_resets_and_keeps_extras():
    import time
    now = time.time()
    agent_watch._claude_live.update(loaded=True, reading={
        "at": now - 3 * 3600, "5h": 10.0, "5h_resets": now + 3600, "week": 7.0, "week_resets": now + 86400,
        "extra": {"seven_day_opus": {"used": 20.0, "resets": now + 86400},
                  "gone": {"used": 5.0, "resets": now - 10}}, "live": True, "source": "cli", "org": "team-org"})
    agent_watch._acct.update(data=dict(TEAM), at=time.monotonic(), confirmed=True, loaded=True)
    got = agent_watch.limits(live=False)["claude"]
    assert got["5h"] == 10.0 and got["week"] == 7.0              # 3 h old, but still true (not reset)
    assert list(got["extra"]) == ["seven_day_opus"]


# --- notch pop-up mode -----------------------------------------------------------------------------------

try:
    from mint.ui import notch_agents
except ImportError:
    from mint import notch_agents
try:
    from mint.core import prefs
except ImportError:
    from mint import prefs


def test_alerts_for_both_modes(monkeypatch):
    monkeypatch.setattr(prefs, "get", lambda k, d=None: "important" if k == "agent_alerts" else d)
    assert [notch_agents.alerts_for(k) for k in ("started", "waiting", "asking", "finished", "failed")] == \
        [False, True, True, True, True]
    monkeypatch.setattr(prefs, "get", lambda k, d=None: "all" if k == "agent_alerts" else d)
    assert all(notch_agents.alerts_for(k) for k in ("started", "waiting", "asking", "finished", "failed"))


def _notch(monkeypatch, mode):
    try:
        from mint.ui import notch
    except ImportError:
        from mint import notch
    monkeypatch.setattr(prefs, "get", lambda k, d=None: mode if k == "agent_alerts" else d)
    seen = {}
    fake_mod = types.SimpleNamespace(on_event=lambda fn: seen.setdefault("fn", fn), alerts_for=notch_agents.alerts_for,
                                     live=lambda: True)
    n = notch.Notch.__new__(notch.Notch)
    n._agents_hooked = False
    n._agents_mod = lambda: fake_mod
    n.mode = "compact"
    n.orb = types.SimpleNamespace(hop=lambda: seen.setdefault("hop", True))
    n.st = types.SimpleNamespace(alert=lambda *a, **k: seen.setdefault("alerts", []).append(a[1]),
                                 resolve=lambda *a, **k: seen.setdefault("resolved", True))
    monkeypatch.setattr(notch.gfx, "kick_soon", lambda: None)
    n._hook_agents()
    return n, seen


def test_notch_handler_respects_the_mode(monkeypatch):
    s = types.SimpleNamespace(key="k1", since=1.0)
    n, seen = _notch(monkeypatch, "important")
    for kind in ("started", "waiting", "finished", "failed"):
        seen["fn"](kind, s)
    assert seen["alerts"] == ["need", "done", "error"] and "hop" not in seen
    n, seen = _notch(monkeypatch, "all")
    seen["fn"]("started", s)
    assert seen.get("hop") is True


# --- audit round: limits reached, one scale per event, Refresh feedback ----------------------------------

def test_a_window_at_its_limit_is_not_one_percent():
    r = agent_watch.parse_claude_events(_event({"seven_day": {"utilization": 1.0, "resetsAt": 5,
                                                              "status": "rejected"}}))
    assert r["week"] == 100.0
    r = agent_watch.parse_claude_events(_event({"seven_day": {"utilization": 1, "resetsAt": 5}},
                                               rateLimitType="seven_day", status="allowed"))
    assert r["week"] == 1.0                                   # allowed and alone: a real 1%
    r = agent_watch.parse_claude_events(json.dumps({"type": "rate_limit_event", "rate_limit_info": {
        "status": "exceeded", "rateLimitType": "seven_day", "utilization": 0.4, "resetsAt": 5}}))
    assert r["week"] == 100.0
    r = agent_watch.parse_claude_events(_event({"seven_day": {"utilization": 0.2, "status": "allowed_warning"}}))
    assert r["week"] == pytest.approx(20.0)                   # a warning is not a limit


def test_one_scale_per_event():
    r = agent_watch.parse_claude_events(_event({"five_hour": {"utilization": 1.0}, "seven_day": {"utilization": 0.34}}))
    assert r["5h"] == 100.0 and r["week"] == pytest.approx(34.0)       # fractions: 1.0 is full
    r = agent_watch.parse_claude_events(_event({"five_hour": {"utilization": 1.0}, "seven_day": {"utilization": 34}}))
    assert r["5h"] == 1.0 and r["week"] == 34.0                        # percents: 1.0 is 1%
    r = agent_watch.parse_claude_events(_event({"five_hour": {"utilization": 0.5}, "seven_day": {"utilization": 34}}))
    assert r["5h"] == 0.5                                              # any value > 1: all are percent


def test_refresh_inside_the_minimum_shows_when_it_last_checked(monkeypatch):
    assert agent_watch.claude_live_checked_ago() is None
    _fake_cli(monkeypatch, [])
    agent_watch.refresh_claude(block=True)
    assert agent_watch.refresh_claude(block=True) == "skipped"
    assert 0 <= agent_watch.claude_live_checked_ago() < 5


def test_stamp_words_never_make_old_numbers_look_fresh(monkeypatch):
    import time
    now = time.time()
    ago = lambda at, n: f"{int((n - at) // 60)} min ago"            # noqa: E731
    old = now - 40 * 60
    words = agent_watch.claude_stamp_words
    assert words(old, ago, now) == "Updated 40 min ago"
    _fake_cli(monkeypatch, [], stdout="Not logged in")
    agent_watch.refresh_claude(block=True)                           # a check that found nothing
    assert agent_watch.claude_live_failed()
    assert words(old, ago, now) == "Couldn't check just now · updated 40 min ago"
    agent_watch._claude_live["started"] = -1e9
    _fake_cli(monkeypatch, [])
    agent_watch.refresh_claude(block=True)                           # a good one: the reading is recent
    assert not agent_watch.claude_live_failed()
    assert words(time.time(), ago, time.time()) == "Checked just now"
    assert words(old, ago, now) == "Updated 40 min ago"              # (an old reading beside a recent check)
    agent_watch._claude_live["busy"] = True
    assert words(old, ago, now) == "Checking…"


# --- two accounts: Claude Code's and the Claude app's ------------------------------------------------------

TEAM = {"orgId": "team-org", "orgName": "Acme Co", "plan": "team"}


def _accounts(tmp_path, monkeypatch, app_org, cli_org="team-org"):
    import time
    now = time.time()
    app = tmp_path / "app.json"
    app.write_text(json.dumps({"samples": [{"t": (now - 5.7 * 3600) * 1000, "org": app_org, "u": {"sd": 21}}]}))
    monkeypatch.setattr(agent_watch, "CLAUDE_APP_USAGE", str(app))
    monkeypatch.setattr(agent_watch, "_app_usage", {"mtime": 0.0, "data": {}})
    agent_watch._acct.update(data=dict(TEAM, orgId=cli_org), at=__import__("time").monotonic(), confirmed=True,
                             loaded=True)
    agent_watch._claude_live.update(loaded=True, reading={
        "at": now - 60, "5h": 0.0, "5h_resets": now + 3600, "week": 0.0, "week_resets": now + 86400,
        "live": True, "source": "cli", "org": cli_org})
    return now


def test_parse_account():
    ok = agent_watch.parse_account(json.dumps({"loggedIn": True, "orgId": "o", "orgName": "Acme Co",
                                               "subscriptionType": "team"}))
    assert ok == {"orgId": "o", "orgName": "Acme Co", "plan": "team"}
    assert agent_watch.parse_account(json.dumps({"loggedIn": False})) == {"signedOut": True}
    assert agent_watch.parse_account("x") == {}
    assert agent_watch.account_title(ok) == "Acme Co (Team plan)"


def test_different_orgs_never_merge(tmp_path, monkeypatch):
    _accounts(tmp_path, monkeypatch, app_org="personal-org")
    got = agent_watch.limits(live=False)
    assert got["claude"]["week"] == 0.0 and got["claude"]["source"] == "cli"      # the live Team reading, alone
    assert got["claude"]["account"] == {"orgName": "Acme Co", "plan": "team"}
    app = got["claude_app"]                                                       # the app's own plan
    assert app["week"] == 21.0 and "5h" not in app and app["source"] == "app" and not app["live"]


def test_same_org_merges(tmp_path, monkeypatch):
    _accounts(tmp_path, monkeypatch, app_org="team-org")
    got = agent_watch.limits(live=False)
    assert "claude_app" not in got and got["claude"]["source"] == "cli"       # newest of the two, one block


def test_app_reading_is_never_shown_as_claude_code_without_a_known_account(tmp_path, monkeypatch):
    _accounts(tmp_path, monkeypatch, app_org="personal-org")
    agent_watch._acct.update(data={}, confirmed=False)            # the CLI account isn't known (just started, failed)
    agent_watch._claude_live.update(reading=None)
    got = agent_watch.limits(live=False)
    assert "claude" not in got and got["claude_app"]["week"] == 21.0


def test_app_sample_without_an_org_is_app_only(tmp_path, monkeypatch):
    _accounts(tmp_path, monkeypatch, app_org="")
    agent_watch._claude_live.update(reading=None)
    got = agent_watch.limits(live=False)
    assert "claude" not in got and got["claude_app"]["week"] == 21.0


def test_live_check_stamps_the_account_fetched_with_it(monkeypatch):
    _fake_cli(monkeypatch, [])
    agent_watch._acct.update(data=dict(TEAM), at=__import__("time").monotonic(), loaded=True)         # cached: the old login
    monkeypatch.setattr(agent_watch, "claude_account_fetch",
                        lambda *a, **k: {"orgId": "other-org", "orgName": "Other", "plan": "pro"})
    agent_watch.refresh_claude(block=True)
    assert agent_watch.claude_live_reading()["org"] == "other-org"
    assert agent_watch.claude_account()["orgId"] == "other-org" and agent_watch.claude_account_state() == "ok"


def test_a_reading_of_another_login_is_dropped(tmp_path, monkeypatch):
    _accounts(tmp_path, monkeypatch, app_org="personal-org")
    agent_watch._claude_live["reading"]["org"] = "old-org"          # (the account now is team-org)
    (tmp_path / "live.json").write_text("{}")
    got = agent_watch.limits(live=False)
    assert "claude" not in got and agent_watch.claude_live_reading() is None
    assert not (tmp_path / "live.json").exists()


def test_account_fetch_is_cached_and_off_thread(monkeypatch):
    calls = []
    monkeypatch.setattr(agent_watch, "claude_account_fetch", lambda *a, **k: calls.append(1) or dict(TEAM))
    assert agent_watch.claude_account(block=True) == TEAM
    assert agent_watch.claude_account(block=True) == TEAM and len(calls) == 1      # cached for an hour


# --- one fail-closed rule: Claude Code's numbers only from a known, current account ----------------------

def _reset_acct(monkeypatch, tmp_path, **state):
    import threading
    # A read an earlier test started (claude_account() with a stale stamp) ends on its own thread and would take this
    # test's waiters: let it end first.
    for t in threading.enumerate():
        if t.name == "claude-account":
            t.join(10)
    monkeypatch.setattr(agent_watch, "_account_waiters", [])
    monkeypatch.setattr(agent_watch, "ACCOUNT_FILE", str(tmp_path / "acct.json"))
    monkeypatch.setattr(agent_watch, "_acct", dict({"data": {}, "at": -1e9, "busy": False, "confirmed": False, "signed_out": False,
                                                     "loaded": False}, **state))


def test_failed_read_never_forgets_then_a_switch_is_noticed(tmp_path, monkeypatch):
    _reset_acct(monkeypatch, tmp_path)
    agent_watch._set_account(dict(TEAM))
    agent_watch._claude_live.update(loaded=True, reading={"at": 1.0, "week": 1.0, "org": "team-org", "live": True})
    agent_watch._set_account({})                                           # a failed read
    assert agent_watch.claude_account()["orgId"] == "team-org"
    agent_watch._set_account({"orgId": "new-org", "orgName": "New", "plan": "pro"})   # then a switch
    assert agent_watch.claude_live_reading() is None


def test_a_reading_without_a_fetched_org_is_discarded(tmp_path, monkeypatch):
    _fake_cli(monkeypatch, [])
    _reset_acct(monkeypatch, tmp_path)
    agent_watch._set_account(dict(TEAM))
    monkeypatch.setattr(agent_watch, "claude_account_fetch", lambda *a, **k: {})
    agent_watch.refresh_claude(block=True)
    assert agent_watch.claude_live_reading() is None and agent_watch.claude_live_failed()
    assert not os.path.exists(agent_watch.CLAUDE_LIVE_FILE)
    agent_watch._claude_live.update(loaded=True, reading={"at": __import__("time").time(), "week": 3.0, "org": "",
                                                          "live": True, "source": "cli"})   # an old org-less file
    assert "claude" not in agent_watch.limits(live=False)                 # never relabelled as the current account


def test_failed_account_read_is_retried_after_a_minute(tmp_path, monkeypatch):
    import time
    _reset_acct(monkeypatch, tmp_path)
    calls = []
    monkeypatch.setattr(agent_watch, "claude_account_fetch", lambda *a, **k: calls.append(1) or {})
    agent_watch.claude_account(block=True)
    agent_watch.claude_account(block=True)
    assert len(calls) == 1
    agent_watch._acct["at"] -= 61                                       # a minute on: asked again (not an hour)
    agent_watch.claude_account(block=True)
    assert len(calls) == 2


def test_same_org_app_sample_merges_window_by_window_and_keeps_the_label(tmp_path, monkeypatch):
    now = _accounts(tmp_path, monkeypatch, app_org="team-org")
    agent_watch._claude_live["reading"].update(**{"5h": 4.0, "5h_resets": now + 3600, "week": 1.0})
    app = tmp_path / "app.json"
    app.write_text(json.dumps({"samples": [{"t": (now - 5) * 1000, "org": "team-org", "u": {"sd": 21}}]}))
    monkeypatch.setattr(agent_watch, "_app_usage", {"mtime": 0.0, "data": {}})
    got = agent_watch.limits(live=False)["claude"]
    assert got["week"] == 21.0 and got["5h"] == 4.0                       # the app has no 5h: the CLI's is kept
    assert got["account"]["orgName"] == "Acme Co" and "claude_app" not in agent_watch.limits(live=False)


# --- the rule: only live readings of an account confirmed in this session ----------------------------------

def test_nothing_under_claude_code_until_the_account_is_confirmed_this_session(tmp_path, monkeypatch):
    import time
    now = _accounts(tmp_path, monkeypatch, app_org="personal-org")
    agent_watch._acct.update(confirmed=False)                    # (loaded from the file: a label, not a proof)
    got = agent_watch.limits(live=False)
    assert "claude" not in got and got["claude_app"]["week"] == 21.0
    assert agent_watch.claude_account_state() == "checking"
    agent_watch._acct.update(confirmed=True)
    assert agent_watch.limits(live=False)["claude"]["week"] == 0.0


def test_the_status_line_file_is_not_a_source_of_claude_limits(tmp_path, monkeypatch):
    import time
    now = _accounts(tmp_path, monkeypatch, app_org="personal-org")
    agent_watch._claude_live.update(reading=None)
    (tmp_path / "none.json").write_text(json.dumps({
        "updatedAt": now * 1000, "rate_limits": {"seven_day": {"used_percentage": 9, "resets_at": now + 9999}}}))
    monkeypatch.setattr(agent_watch, "CLAUDE_LIMITS", (str(tmp_path / "none.json"),))
    assert "claude" not in agent_watch.limits(live=False)


def test_persisted_account_is_only_a_label_until_confirmed(tmp_path, monkeypatch):
    _reset_acct(monkeypatch, tmp_path)
    agent_watch._set_account(dict(TEAM))
    _reset_acct(monkeypatch, tmp_path)                            # a restart
    monkeypatch.setattr(agent_watch, "claude_account_fetch", lambda *a, **k: {})      # (the read keeps failing)
    assert agent_watch.claude_account(block=True)["orgId"] == "team-org" and agent_watch.claude_account_state() == "checking"
    agent_watch._set_account({})                                   # a failed read doesn't confirm
    assert agent_watch.claude_account_state() == "checking"
    agent_watch._set_account(dict(TEAM))
    assert agent_watch.claude_account_state() == "ok"


def test_api_key_login_and_signed_out():
    got = agent_watch.parse_account(json.dumps({"loggedIn": True, "authMethod": "api_key"}))
    assert got["orgId"] == "api" and agent_watch.account_title(got) == "API key login"
    assert agent_watch.parse_account(json.dumps({"loggedIn": False})) == {"signedOut": True}
    agent_watch._claude_live.update(loaded=True, reading={"at": 1.0, "week": 1.0, "org": "team-org"})
    agent_watch._set_account({"signedOut": True})
    assert agent_watch.claude_account_state() == "signed_out" and agent_watch.claude_live_reading() is None
    assert "claude" not in agent_watch.limits(live=False)


def test_merge_uses_each_windows_own_age(tmp_path, monkeypatch):
    now = _accounts(tmp_path, monkeypatch, app_org="team-org")
    old = now - 7 * 3600                                          # the CLI reading is old: its 5h is long stale
    agent_watch._claude_live["reading"].update(**{"at": old, "5h": 50.0, "5h_resets": now + 3600})
    app = tmp_path / "app.json"
    app.write_text(json.dumps({"samples": [{"t": (now - 60) * 1000, "org": "team-org", "u": {"fh": 8, "sd": 21}}]}))
    monkeypatch.setattr(agent_watch, "_app_usage", {"mtime": 0.0, "data": {}})
    got = agent_watch.limits(live=False)["claude"]
    assert got["5h"] == 8.0 and got["week"] == 21.0               # the app's fresh 5h isn't judged by the old `at`
    agent_watch._claude_live["reading"].update(**{"at": now - 6 * 60})
    app.write_text(json.dumps({"samples": [{"t": (now - 60) * 1000, "org": "team-org", "u": {"sd": 22}}]}))
    monkeypatch.setattr(agent_watch, "_app_usage", {"mtime": 0.0, "data": {}})
    got = agent_watch.limits(live=False)["claude"]
    assert got["week"] == 22.0 and got["5h"] == 50.0              # no fh in the sample: the CLI's own 5h stays


def test_account_file_is_written_through_a_unique_temp_file(tmp_path, monkeypatch):
    _reset_acct(monkeypatch, tmp_path)
    seen = []
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: seen.append(a) or real(a, b))
    agent_watch._set_account(dict(TEAM))
    agent_watch._acct["at"] = -1e9
    agent_watch._set_account(dict(TEAM, orgName="X"))
    assert len(seen) == 2 and seen[0] != seen[1] and not any(str(a).endswith(".tmp") for a in seen)
    assert json.load(open(agent_watch.ACCOUNT_FILE))["orgName"] == "X"


def test_one_live_check_starts_after_launch_only_with_claude_and_agents_on(monkeypatch):
    started = []
    monkeypatch.setattr(agent_watch, "refresh_claude", lambda **k: started.append(k))
    monkeypatch.setattr(agent_watch, "installed", lambda: {"claude": True})
    monkeypatch.setattr(prefs, "get", lambda k, d=None: "quiet" if k == "agent_mode" else d)
    notch_agents._auto_limits()
    assert started == [{"auto": True}]
    monkeypatch.setattr(prefs, "get", lambda k, d=None: "off" if k == "agent_mode" else d)
    notch_agents._auto_limits()
    monkeypatch.setattr(prefs, "get", lambda k, d=None: "quiet" if k == "agent_mode" else d)
    monkeypatch.setattr(agent_watch, "installed", lambda: {"claude": False, "codex": True})
    notch_agents._auto_limits()
    assert len(started) == 1


# --- audit round: account read hook, back-off, signed-out recheck, temp cleanup, wording ------------------------

def test_account_read_calls_its_done_hook(tmp_path, monkeypatch):
    _reset_acct(monkeypatch, tmp_path)
    done = []
    agent_watch.claude_account(block=True, done=lambda: done.append(agent_watch.claude_account_state()))
    assert done == ["ok"]                                              # the page can redraw: "checking" is over
    agent_watch.claude_account(block=True, done=lambda: done.append(1))
    assert done == ["ok"]                                              # (fresh: no read, no call)


def test_failed_account_reads_back_off(tmp_path, monkeypatch):
    _reset_acct(monkeypatch, tmp_path)
    monkeypatch.setattr(agent_watch, "claude_account_fetch", lambda *a, **k: {})
    waits = []
    for _ in range(7):
        agent_watch._set_account({})
        waits.append(round(agent_watch.ACCOUNT_TTL - (__import__("time").monotonic() - agent_watch._acct["at"])))
    assert waits == [60, 120, 300, 900, 3600, 3600, 3600]
    agent_watch._set_account(dict(TEAM))
    assert agent_watch._acct["fails"] == 0


def test_signed_out_is_rechecked_in_a_minute(tmp_path, monkeypatch):
    import time
    _reset_acct(monkeypatch, tmp_path)
    agent_watch._set_account({"signedOut": True})
    assert agent_watch.ACCOUNT_TTL - (time.monotonic() - agent_watch._acct["at"]) <= 61


def test_temp_file_is_removed_on_any_exception(tmp_path, monkeypatch):
    class Boom(BaseException):
        pass

    def bad(*a, **k):
        raise Boom()
    monkeypatch.setattr(agent_watch.json, "dump", bad)
    with pytest.raises(Boom):
        agent_watch._write_json(str(tmp_path / "x.json"), {})
    assert os.listdir(tmp_path) == [] or all(not f.startswith(".tmp-") for f in os.listdir(tmp_path))


def test_no_words_promise_limits_from_the_status_line():
    try:
        from mint.tools import agent_checks, agent_hooks
    except ImportError:
        from mint import agent_checks, agent_hooks
    assert "passes them to Mint" not in agent_checks._limits()
    assert "limits" not in agent_hooks.statusline_preview(True).lower()
    assert "limits" not in agent_hooks.statusline_preview(False).lower()


def test_a_call_with_done_while_a_read_is_running_is_called_when_it_ends(tmp_path, monkeypatch):
    import threading
    _reset_acct(monkeypatch, tmp_path)
    gate = threading.Event()
    monkeypatch.setattr(agent_watch, "claude_account_fetch", lambda *a, **k: gate.wait(5) and dict(TEAM))
    first, second = [], []
    agent_watch.claude_account(done=lambda: first.append(1))              # starts the read (on a thread)
    assert agent_watch._acct["busy"]
    agent_watch.claude_account(done=lambda: second.append(agent_watch.claude_account_state()))   # while busy
    assert agent_watch.claude_account_peek() == {} and not second         # (peek starts nothing)
    gate.set()
    for _ in range(100):
        if second:
            break
        threading.Event().wait(0.05)
    assert second == ["ok"] and first == [1]
