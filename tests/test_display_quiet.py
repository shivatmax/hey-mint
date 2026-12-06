# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""8 Oct: a quieter Mint. Coding agents pop up only when one asks you something (Allow / Deny, or pick the answer to
its question right there) or finishes - nothing while they work. A hidden Mint that comes out for "Hey Mint" hides
again when it goes back to sleep. Little sounds are off until turned on. Claude's usage limits are read from the
Claude app's own samples (a status line never runs there)."""
import json
import os
import subprocess
import sys
import threading
import time

try:                                    # the published layout
    from mint.core import prefs
    from mint.tools import agent_checks, agent_hooks, agent_watch
except ImportError:                     # the private working copy
    from mint import agent_checks, agent_hooks, agent_watch, prefs


QUESTION = {"questions": [{"question": "Which database?", "header": "DB", "multiSelect": False,
                           "options": [{"label": "Postgres", "description": "a"}, {"label": "SQLite", "description": "b"}]}]}


# --- answering a question from the pop-up ---------------------------------------------------------------------

def _serve(tmp_path, monkeypatch):
    sock = f"/tmp/mint-q-{os.getpid()}.sock"
    monkeypatch.setattr(agent_hooks, "SUPPORT", str(tmp_path))
    monkeypatch.setattr(agent_hooks, "SOCK", sock)
    monkeypatch.setattr(agent_hooks, "_started", False)
    monkeypatch.setattr(agent_hooks, "installed", lambda: False)
    script = tmp_path / "hook.py"
    script.write_text(agent_hooks.HOOK_SCRIPT.replace(
        'os.path.expanduser("~/Library/Application Support/Mint/agents.sock")', repr(sock)))
    agent_hooks.start()
    for _ in range(50):
        if os.path.exists(sock):
            break
        time.sleep(0.05)
    return sock, script


def _ask(script, request):
    proc = subprocess.Popen([sys.executable, str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    proc.stdin.write(json.dumps(request))
    proc.stdin.close()
    key = "claude:" + request["session_id"]
    for _ in range(60):
        if agent_hooks.pending(key):
            break
        time.sleep(0.05)
    return proc, key


def test_a_question_is_answered_with_the_option_clicked(tmp_path, monkeypatch):
    sock, script = _serve(tmp_path, monkeypatch)
    request = {"hook_event_name": "PermissionRequest", "session_id": "q1", "tool_name": "AskUserQuestion",
               "tool_input": QUESTION, "tool_use_id": "tq1"}
    proc, key = _ask(script, request)
    assert agent_hooks.answerable(key) == ["Postgres", "SQLite"]
    assert not agent_hooks.decide(key, "allow")             # an Allow without an answer would deny it
    assert not agent_hooks.answer(key, "MySQL")              # not one of its options
    threading.Timer(0.05, agent_hooks.answer, args=(key, "SQLite")).start()
    out = json.loads(proc.stdout.read())["hookSpecificOutput"]["decision"]
    proc.wait(timeout=5)
    assert out["behavior"] == "allow"
    assert out["updatedInput"]["answers"] == {"Which database?": "SQLite"}
    assert out["updatedInput"]["questions"] == QUESTION["questions"]       # the rest of its input as it was
    os.unlink(sock)


def test_questions_the_pop_up_cannot_answer_go_to_the_window(tmp_path, monkeypatch):
    sock, script = _serve(tmp_path, monkeypatch)
    multi = {"questions": [{**QUESTION["questions"][0], "multiSelect": True}]}
    two = {"questions": QUESTION["questions"] + [{**QUESTION["questions"][0], "question": "Which ORM?"}]}
    for sid, tool_input in (("m1", multi), ("m2", two)):
        proc, key = _ask(script, {"hook_event_name": "PermissionRequest", "session_id": sid,
                                  "tool_name": "AskUserQuestion", "tool_input": tool_input})
        assert agent_hooks.answerable(key) == []
        assert not agent_hooks.answer(key, "Postgres")
        agent_hooks.decide(key, "deny")                      # Deny still works
        assert json.loads(proc.stdout.read())["hookSpecificOutput"]["decision"]["behavior"] == "deny"
        proc.wait(timeout=5)
    os.unlink(sock)


def test_a_held_question_reads_as_asking_and_answering_resumes_the_work():
    w = agent_watch.Watcher()
    w.ingest_hook({"hook_event_name": "UserPromptSubmit", "session_id": "h2", "cwd": "/a/b", "prompt": "go"})
    w.ingest_hook({"hook_event_name": "PermissionRequest", "session_id": "h2", "_mint_id": "q9",
                   "tool_name": "AskUserQuestion", "tool_input": QUESTION, "tool_use_id": "tq9"})
    s = w.get("claude:h2")
    assert s.state == "asking" and s.question["text"] == "Which database?"
    assert s.question["options"] == ["Postgres", "SQLite"] and s.approval["tool"] == "AskUserQuestion"
    w.approval_closed("claude:h2", "q9", "answer")
    s = w.get("claude:h2")
    assert s.approval is None and s.state == "working"


# --- Claude's usage limits from the Claude app ----------------------------------------------------------------

def _app_usage(tmp_path, monkeypatch, samples):
    path = tmp_path / "plan-usage-history.json"
    path.write_text(json.dumps({"version": 2, "samples": samples}))
    monkeypatch.setattr(agent_watch, "CLAUDE_APP_USAGE", str(path))
    monkeypatch.setattr(agent_watch, "CLAUDE_LIMITS", (str(tmp_path / "none.json"),))
    monkeypatch.setattr(agent_watch, "LIMITS", {})
    monkeypatch.setattr(agent_watch, "_app_usage", {"mtime": 0.0, "data": {}})
    # (Claude Code is signed in to the same account as the Claude app here: one reading; another account's
    # would be "claude_app", see test_live_limits_and_alerts)
    monkeypatch.setattr(agent_watch, "_acct", {"data": {"orgId": "o"}, "at": time.monotonic(), "busy": False,
                                               "confirmed": True, "signed_out": False, "loaded": True})
    return path


def test_claude_limits_come_from_the_claude_apps_newest_sample(tmp_path, monkeypatch):
    now = time.time() * 1000
    _app_usage(tmp_path, monkeypatch, [{"t": now - 3_600_000, "org": "o", "u": {"fh": 40, "sd": 30}},
                                       {"t": now - 60_000, "org": "o", "u": {"fh": 3, "sd": 36}}])
    claude = agent_watch.limits()["claude"]
    assert claude["5h"] == 3 and claude["week"] == 36
    assert agent_checks.limits_line() == "Claude 5h 3% · week 36%"
    assert "97% of the 5-hour limit left" in agent_checks._limits()


def test_an_old_sample_is_not_shown_at_all(tmp_path, monkeypatch):
    """Claude's numbers (the app notes them only now and then) show until their window could have started over -
    the 5 hours for five hours, the week for a day - "As of" when they were noted; older ones are left out."""
    now = time.time() * 1000
    _app_usage(tmp_path, monkeypatch, [{"t": now - 30 * 60_000, "org": "o", "u": {"fh": 80, "sd": 50}}])
    claude = agent_watch.limits()["claude"]
    assert claude["5h"] == 80 and claude["week"] == 50 and not claude["live"]
    _app_usage(tmp_path, monkeypatch, [{"t": now - 6 * 3_600_000, "org": "o", "u": {"fh": 80, "sd": 50}}])
    claude = agent_watch.limits()["claude"]
    assert "5h" not in claude and claude["week"] == 50
    _app_usage(tmp_path, monkeypatch, [{"t": now - 30 * 3_600_000, "org": "o", "u": {"fh": 80, "sd": 50}}])
    assert "claude" not in agent_watch.limits()
    assert agent_checks.limits_line() == ""
    assert "aren't known right now" in agent_checks._limits()


def test_a_window_that_has_reset_since_is_unknown_not_zero():
    now = time.time()
    old = agent_watch._limit_pair({"used_percent": 70, "resets_at": now - 10}, {"used_percent": 20, "resets_at": now + 9e4},
                                  "used_percent", now - 60)
    assert "5h" not in old and old["week"] == 20


def test_codex_live_reading():
    now = time.time()
    x = agent_watch._codex_reading({"primary": {"usedPercent": 43, "windowDurationMins": 300, "resetsAt": now + 600},
                                    "secondary": {"usedPercent": 16, "windowDurationMins": 10080,
                                                  "resetsAt": now + 86400}, "planType": "team"})
    assert x["5h"] == 43 and x["week"] == 16 and x["live"] and x["plan"] == "team"
    assert agent_watch._codex_reading(None) is None
    assert agent_watch._codex_reading({"primary": None, "secondary": None}) is None


def test_live_codex_beats_its_logs(tmp_path, monkeypatch):
    _app_usage(tmp_path, monkeypatch, [])
    now = time.time()
    monkeypatch.setattr(agent_watch, "LIMITS", {"codex": {"5h": 7.0, "week": 10.0, "at": now - 4 * 3600}})
    assert "codex" not in agent_watch.limits(live=False)          # 4 hours old: not shown
    agent_watch._live["at"] = time.monotonic()                     # (just asked: no new reading started)
    agent_watch.LIVE["codex"] = {"5h": 43.0, "5h_resets": now + 600, "week": 16.0, "week_resets": now + 9e4,
                                 "at": now, "live": True}
    codex = agent_watch.limits(live=False)["codex"]
    assert codex["5h"] == 43.0 and codex["week"] == 16.0 and codex["live"]
    assert agent_checks.limits_line() == "Codex 5h 43% · week 16%"


def test_the_status_line_file_no_longer_feeds_limits(tmp_path, monkeypatch):
    now = time.time()
    _app_usage(tmp_path, monkeypatch, [{"t": (now - 600) * 1000, "org": "o", "u": {"fh": 3, "sd": 36}}])
    line = tmp_path / "claude-limits.json"
    line.write_text(json.dumps({"rate_limits": {"five_hour": {"used_percentage": 12}, "seven_day": {"used_percentage": 40}},
                                "updatedAt": int(now * 1000)}))
    monkeypatch.setattr(agent_watch, "CLAUDE_LIMITS", (str(line),))
    monkeypatch.setattr(agent_watch, "_claude_file", {"mtime": 0.0, "data": {}})
    claude = agent_watch.limits()["claude"]
    assert claude["5h"] == 3 and claude["week"] == 36                # the app's (same account); the file has no org


def test_no_claude_app_no_limits(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_watch, "CLAUDE_APP_USAGE", str(tmp_path / "missing.json"))
    monkeypatch.setattr(agent_watch, "CLAUDE_LIMITS", (str(tmp_path / "none.json"),))
    monkeypatch.setattr(agent_watch, "LIMITS", {})
    assert agent_watch.limits() == {} and agent_checks.limits_line() == ""


# --- the new defaults, and moving an existing settings file to them ---------------------------------------------

def _settings(tmp_path, monkeypatch, stored):
    path = tmp_path / "settings.json"
    if stored is not None:
        path.write_text(json.dumps(stored))
    monkeypatch.setattr(prefs, "PATH", path)
    monkeypatch.setattr(prefs, "_values", {})
    monkeypatch.setattr(prefs, "_mtime", None)
    return path


def test_defaults_are_quiet():
    assert prefs.DEFAULTS["agent_mode"] == "quiet"
    assert prefs.DEFAULTS["ui_sounds"] is False
    assert prefs.DEFAULTS["agent_approvals"] is True and prefs.DEFAULTS["agent_open_on_done"] is True


def test_an_old_settings_file_moves_to_pop_ups_once(tmp_path, monkeypatch):
    path = _settings(tmp_path, monkeypatch, {"agent_mode": "auto", "agent_open_on_done": False, "ui_sounds": True})
    assert prefs.get("agent_mode") == "quiet" and prefs.get("agent_open_on_done") is True
    assert prefs.get("ui_sounds") is True                      # a choice the user made stays
    saved = json.loads(path.read_text())
    assert saved["display_version"] == prefs.DISPLAY_VERSION and "agent_open_on_done" not in saved
    prefs.set("agent_mode", "auto")                            # chosen again after the move: kept
    monkeypatch.setattr(prefs, "_values", {})
    monkeypatch.setattr(prefs, "_mtime", None)
    assert prefs.get("agent_mode") == "auto"


def test_off_stays_off_and_a_new_user_is_never_moved(tmp_path, monkeypatch):
    _settings(tmp_path, monkeypatch, {"agent_mode": "off"})
    assert prefs.get("agent_mode") == "off"
    (tmp_path / "new").mkdir()
    path = _settings(tmp_path / "new", monkeypatch, None)
    assert prefs.get("agent_mode") == "quiet" and not path.exists()      # nothing written just by reading
    prefs.set("agent_mode", "auto")
    assert json.loads(path.read_text())["display_version"] == prefs.DISPLAY_VERSION
    monkeypatch.setattr(prefs, "_values", {})
    monkeypatch.setattr(prefs, "_mtime", None)
    assert prefs.get("agent_mode") == "auto"


# --- what the closed notch shows: only asks and finishes ---------------------------------------------------------

def _agents(monkeypatch, sessions, **settings):
    try:
        from mint.ui import notch_agents
    except ImportError:
        from mint import notch_agents
    values = {"agent_mode": "quiet", "agent_approvals": True, "agent_open_on_done": True, **settings}
    monkeypatch.setattr(notch_agents.prefs, "get", lambda key: values.get(key, prefs.DEFAULTS.get(key)))
    monkeypatch.setattr(notch_agents, "ordered", lambda items=None: list(sessions))
    monkeypatch.setattr(notch_agents, "pal_of", lambda key: ("cat", (1.0, 1.0, 1.0)))
    # As on a Mac with Claude Code: without it Claude mode is off by itself (mode()), which is what the CI runner
    # has - these tests are about what shows, not about detecting the apps.
    monkeypatch.setattr(agent_watch, "installed", lambda: {"claude": True, "codex": True})
    return notch_agents


def _s(key, state, busy=False, approval=None, since=None):
    s = agent_watch.Session(key=key, app="claude", id=key, cwd="/srv/x", where="cli", state=state,
                            updated=time.time(), since=since or time.time())
    s.approval = approval
    if busy:
        s.state = "working"
    return s


def test_quiet_shows_nothing_while_they_work(monkeypatch):
    working = _s("claude:w", "working", busy=True)
    na = _agents(monkeypatch, [working])
    assert working.busy and na.wing() is None and na._wing_items() == []
    assert not na.live()
    na = _agents(monkeypatch, [working], agent_mode="auto")
    assert na.live() and na.wing()["state"] == "working"


def test_quiet_pops_up_when_one_asks_or_finishes(monkeypatch):
    asking = _s("claude:a", "waiting", approval={"id": "1", "tool": "Bash", "verb": "Run", "target": "npm test"})
    done = _s("claude:d", "done")
    na = _agents(monkeypatch, [asking, done])
    assert [s.key for s in na._wing_items()] == ["claude:a", "claude:d"]
    na = _agents(monkeypatch, [asking, done], agent_open_on_done=False)
    assert [s.key for s in na._wing_items()] == ["claude:a"]
    na = _agents(monkeypatch, [asking, done], agent_approvals=False, agent_open_on_done=False)
    assert na._wing_items() == [] and na.wing() is None
    old = _s("claude:o", "done", since=time.time() - 60)
    assert _agents(monkeypatch, [old]).wing() is None          # long finished: nothing to pop up for


# --- Cody on and off (Settings ▸ Models & agents) -----------------------------------------------------------------

def _registry(tmp_path, monkeypatch, problem="", claude_problem=""):
    from mint.agents import claude_code, codex, registry
    monkeypatch.setattr(registry, "PATH", tmp_path / "agents.json")
    monkeypatch.setattr(codex, "problem", lambda: problem)
    monkeypatch.setattr(claude_code, "problem", lambda: claude_problem)        # (never the real `claude auth status`)
    return registry


def test_cody_can_be_turned_off_and_on(tmp_path, monkeypatch):
    registry = _registry(tmp_path, monkeypatch)
    assert "Cody" in [a["name"] for a in registry.active()]
    registry.set_on("Cody", False)
    assert "Cody" not in [a["name"] for a in registry.active()]
    assert "turned off" in registry.unusable(registry.get("Cody"))
    assert registry.get("Cody")["runner"] == "cody"              # still itself, only off
    registry.set_on("Codex", True)                               # (its old name works too)
    assert "Cody" in [a["name"] for a in registry.active()] and not registry.get("Cody").get("off")


def test_without_its_engine_on_this_mac_cody_is_never_offered(tmp_path, monkeypatch):
    registry = _registry(tmp_path, monkeypatch, problem="Codex is not installed (it comes with the ChatGPT app).",
                         claude_problem="Claude Code isn't installed on this Mac (claude.com/download).")
    assert [a["name"] for a in registry.active()] == ["Astra", "Luna", "Sage"]
    from mint.agents import orchestrator
    text = orchestrator.prompt_text()
    assert "give it to Luna" in text and "Cody -" not in text
    from mint.agents import runtime
    said = runtime.hub.delegate("Codex", "build a landing page for the bakery with a menu and an order form")
    assert said.startswith("NOT STARTED: Claude Code isn't installed") and "Luna" in said      # the default engine
    registry.set_engine("Cody", "codex")
    said = runtime.hub.delegate("Cody", "build a landing page for the bakery with a menu and an order form")
    assert said.startswith("NOT STARTED: Codex is not installed") and "Luna" in said


# --- no Claude Code or Codex on this Mac: Claude mode is off by itself ---------------------------------------------

def _mode(monkeypatch, apps, stored=None):
    na = _agents(monkeypatch, [], **({"agent_mode": stored} if stored else {}))
    monkeypatch.setattr(agent_watch, "installed", lambda: dict(apps))
    monkeypatch.setattr(na.prefs, "is_set", lambda key: stored is not None and key == "agent_mode")
    return na


def test_without_claude_or_codex_claude_mode_is_off(monkeypatch):
    na = _mode(monkeypatch, {"claude": False, "codex": False})
    assert na.mode() == "off" and not na.available() and na.wing() is None
    hooked = []
    monkeypatch.setattr(na, "_hook", lambda: hooked.append(1))
    monkeypatch.setattr(na, "_event_fns", [])
    na.on_event(lambda kind, s: None)
    assert hooked == [] and len(na._event_fns) == 1          # listening waits; nothing is watched
    for apps in ({"claude": True, "codex": False}, {"claude": False, "codex": True}):
        assert _mode(monkeypatch, apps).mode() == "quiet"
    assert _mode(monkeypatch, {"claude": False, "codex": False}, stored="auto").mode() == "auto"   # chosen: kept


def test_installed_reads_the_sessions_folders(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_watch, "CLAUDE_DIR", str(tmp_path / ".claude" / "projects"))
    monkeypatch.setattr(agent_watch, "CODEX_DIR", str(tmp_path / ".codex" / "sessions"))
    monkeypatch.setattr(agent_watch, "CODEX_APPS", (str(tmp_path / "Codex.app"),))
    monkeypatch.setattr("shutil.which", lambda name: None)
    monkeypatch.setattr(agent_watch, "_installed", {"at": -1e9, "apps": {}})
    assert agent_watch.installed() == {"claude": False, "codex": False}
    (tmp_path / ".claude" / "projects").mkdir(parents=True)
    (tmp_path / ".codex").mkdir()
    monkeypatch.setattr(agent_watch, "_installed", {"at": -1e9, "apps": {}})
    assert agent_watch.installed() == {"claude": True, "codex": True}


# --- Codex's model: Auto (what Codex is set to) or one Codex offers -------------------------------------------------

def _codex_home(tmp_path, monkeypatch):
    from mint.agents import codex
    home = tmp_path / ".codex"
    home.mkdir(exist_ok=True)
    (home / "models_cache.json").write_text(json.dumps({"models": [
        {"slug": "gpt-6-luna", "display_name": "GPT-6-Luna", "visibility": "list", "priority": 4},
        {"slug": "gpt-6.1-sol", "display_name": "GPT-6.1-Sol", "visibility": "list", "priority": 0},
        {"slug": "codex-auto-review", "display_name": "Codex Auto Review", "visibility": "hide", "priority": 43}]}))
    (home / "config.toml").write_text('model = "gpt-6.1-sol"\nmodel_reasoning_effort = "xhigh"\n')
    monkeypatch.setattr(codex, "CODEX_HOME", home)
    return codex, home


def test_codex_models_come_from_codex_itself(tmp_path, monkeypatch):
    codex, home = _codex_home(tmp_path, monkeypatch)
    assert codex.models() == [("gpt-6.1-sol", "GPT-6.1-Sol"), ("gpt-6-luna", "GPT-6-Luna")]   # best first, no hidden
    assert codex.selected() == "gpt-6.1-sol"
    (home / "models_cache.json").unlink()
    (home / "config.toml").unlink()
    assert codex.models() == [] and codex.selected() == ""


def _codex_args(tmp_path, monkeypatch, model):
    import asyncio
    import types
    codex, _ = _codex_home(tmp_path, monkeypatch)
    from mint.agents import claude_plan, registry
    monkeypatch.setattr(claude_plan, "SUPPORT", tmp_path / "mint-support")
    monkeypatch.setattr(registry, "OUTSIDE_HOME_OK", (*registry.OUTSIDE_HOME_OK, str(tmp_path.resolve())))  # (a test's temp dir)
    monkeypatch.setattr(codex, "binary", lambda: "/usr/bin/true")
    monkeypatch.setattr(codex, "problem", lambda: "")
    seen = []

    class Stop(Exception):
        pass

    async def spawn(*args, **kw):
        seen.append(list(args))
        raise Stop
    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    run = types.SimpleNamespace(agent={"models": [model]}, task="build a page", context="", inbox=[], effort="low",
                                id="t1", thread_id=None, model="")
    try:
        asyncio.run(codex.run(None, run, tmp_path / "out"))
    except Stop:
        pass
    return seen[0], run


def test_auto_lets_codex_use_its_own_model(tmp_path, monkeypatch):
    args, run = _codex_args(tmp_path, monkeypatch, "auto")
    assert "-m" not in args and run.model == "codex/gpt-6.1-sol"
    args, run = _codex_args(tmp_path, monkeypatch, "gpt-6-luna")
    assert args[args.index("-m") + 1] == "gpt-6-luna" and run.model == "codex/gpt-6-luna"


def test_choosing_codexs_model_is_kept(tmp_path, monkeypatch):
    registry = _registry(tmp_path, monkeypatch)
    registry.set_engine("Cody", "codex")
    assert registry.get("Cody")["models"] == ["auto"]                   # new installs follow Codex's own model
    registry.set_model("Cody", "gpt-6-luna")
    assert registry.get("Cody")["models"] == ["gpt-6-luna"]
    assert registry.model_of(registry.get("Cody"), "claude") == "auto"  # (Claude Code's choice is its own)
    registry.save({**registry.get("Cody"), "role": "Coding in OpenAI Codex (GPT-6 Luna): builds websites"})
    assert "GPT-6" not in registry.get("Cody")["role"]                  # the built-in role; the model shows on its own


# --- agents run on Gemini Flash by default (everyone has a Gemini key; few have an OpenAI one) -----------------------

FLASH = ["gemini/gemini-3.8-flash", "gemini/gemini-3.7-flash", "gemini/gemini-3.6-flash"]


def test_built_in_agents_default_to_the_gemini_flash_chain(tmp_path, monkeypatch):
    registry = _registry(tmp_path, monkeypatch)
    for name in ("Astra", "Luna", "Sage"):
        assert registry.get(name)["models"] == FLASH
    from mint.agents import providers
    chain = [f"{p}/{m}" for p, m in providers.chain(registry.get("Luna"))]
    assert chain[:3] == FLASH and all(r.startswith("gemini/") for r in chain)       # no OpenAI anywhere


def test_old_saved_agents_move_off_the_openai_default(tmp_path, monkeypatch):
    registry = _registry(tmp_path, monkeypatch)
    (tmp_path / "agents.json").write_text(json.dumps({"agents": [
        {"name": "Astra", "provider": "openai", "models": ["openai/gpt-6-luna"]},                        # legacy
        {"name": "Luna", "provider": "openai", "models": ["openai/gpt-6-luna"], "models_v2": True},     # stock
        {"name": "Sage", "provider": "openai", "models": ["openai/gpt-6-luna"], "models_v2": True,
         "chose_models": True},                                                                       # chosen
        {"name": "Nova", "models": ["anthropic/claude-sonnet-5-5"], "models_v2": True}]}))
    assert registry.get("Astra")["models"] == FLASH and registry.get("Luna")["models"] == FLASH
    assert registry.get("Sage")["models"] == ["openai/gpt-6-luna"]          # the user picked it: kept
    assert registry.get("Nova")["models"] == ["anthropic/claude-sonnet-5-5"]


def test_a_new_agent_without_a_model_is_on_gemini(tmp_path, monkeypatch):
    registry = _registry(tmp_path, monkeypatch)
    from mint.agents import catalog, orchestrator
    orchestrator._create({"name": "Nova", "role": "Writes tweets"})
    assert registry.get("Nova")["models"] == FLASH
    assert catalog.resolve("gemini") == "gemini/gemini-3.8-flash"
    assert catalog.GEMINI_LAST[:3] == FLASH                                   # the last resort is the same chain


def test_refresh_asks_codex_again_at_once(monkeypatch):
    asked = []
    monkeypatch.setattr(agent_watch, "codex_live", lambda *a, **k: asked.append(1) or None)
    agent_watch._live.update(at=time.monotonic(), failed=-1e9)
    agent_watch.refresh_live(block=True)
    assert asked == []                                  # asked just now: not again
    agent_watch.refresh_live(force=True)
    agent_watch.refresh_live(block=True)
    assert asked == [1]
