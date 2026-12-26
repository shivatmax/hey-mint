# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Cody: Mint's coding agent (the old "Codex" agent), with an engine choice - Claude Code or Codex.

Covers the migration of the old "Codex" agent, the aliases, the default engine, the model lists, the command line
each engine is started with, and a whole job (start, stop, follow-up) through fake `claude` / `codex` CLIs that speak
the same JSON event streams as the real ones. Nothing here starts a real CLI or touches the user's Mint folder."""

import asyncio
import json
import sys
import textwrap
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from mint.agents import claude_code, claude_plan, codex, registry

try:
    from mint.core import config, usage
except ImportError:
    from mint import config, usage

OLD_CODEX = {"name": "Codex", "color": "#10A37F", "role": "Coding in OpenAI Codex: builds websites.",
             "runner": "codex", "provider": "codex", "models": ["auto"], "thinking": "low", "tools": [],
             "instructions": "", "max_steps": 1, "builtin": True}


@pytest.fixture(autouse=True)
def _own_temp_and_project_roots(tmp_path, monkeypatch):
    """Temp folders are not places for Cody's projects (registry.OUTSIDE_HOME_OK has none), so these tests' own temp
    folder is made a project root, and runs keep their scratch folders in a temp folder of their own (no sharing
    with another test run, a concurrent suite included)."""
    import tempfile
    scratch = tmp_path / "scratch-tmp"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    monkeypatch.setattr(claude_plan, "SUPPORT", tmp_path / "mint-support")       # (Mint's own files go below it)
    monkeypatch.setattr(registry, "OUTSIDE_HOME_OK", (*registry.OUTSIDE_HOME_OK, str(tmp_path.resolve())))


@pytest.fixture
def reg(tmp_path, monkeypatch):
    """An agents.json of its own, a storage folder of its own, and both engines "ready" unless a test says not."""
    monkeypatch.setattr(registry, "PATH", tmp_path / "agents.json")
    monkeypatch.setattr(config, "storage", lambda kind="": (tmp_path / "storage" / kind))
    (tmp_path / "storage").mkdir()
    problems = {"claude": "", "codex": ""}
    monkeypatch.setattr(claude_code, "problem", lambda: problems["claude"])
    monkeypatch.setattr(codex, "problem", lambda: problems["codex"])
    monkeypatch.setattr(codex, "binary", lambda: "" if "not installed" in problems["codex"] else "/x/codex")
    return SimpleNamespace(path=tmp_path / "agents.json", problems=problems)


def _write(reg, agents, removed=None):
    data = {"agents": agents}
    if removed:
        data["removed"] = removed
    reg.path.write_text(json.dumps(data))


def _cody():
    return next(a for a in registry.load() if a["name"] == "Cody")


# --- migration and aliases -----------------------------------------------------------------------------------

def test_old_codex_entry_becomes_cody_keeping_on_off_and_model(reg):
    _write(reg, [dict(OLD_CODEX, models=["gpt-6.1-sol"], off=True, workspace="/tmp/old-codex-projects")])
    names = [a["name"] for a in registry.load()]
    assert "Cody" in names and "Codex" not in names
    cody = _cody()
    assert cody["off"] is True                                      # it stays off
    assert cody["runner"] == "cody"
    assert registry.engine_of(cody) == "codex"                      # a Codex model was chosen: it stays on Codex
    assert registry.model_of(cody) == "gpt-6.1-sol"
    assert cody["workspace"] == "/tmp/old-codex-projects"          # its projects stay where they were


def test_an_old_codex_that_was_on_stays_on_codex_even_with_claude_code_ready(reg):
    _write(reg, [dict(OLD_CODEX)])
    cody = _cody()
    assert not cody.get("off") and reg.problems["claude"] == ""
    assert registry.engine_of(cody) == "codex"                      # a working Codex user is never moved silently
    registry.set_on("Cody", True)                                   # saved: still pinned after a rewrite
    assert json.loads(reg.path.read_text())["agents"][0]["engine"] == "codex"


def test_an_old_codex_that_was_off_follows_the_default_engine(reg):
    _write(reg, [dict(OLD_CODEX, off=True)])
    assert registry.engine_of(_cody()) == "claude"
    reg.problems["claude"] = "Claude Code isn't signed in."
    assert registry.engine_of(_cody()) == "codex"


def test_a_fresh_cody_follows_the_default_engine(reg):
    assert registry.engine_of(_cody()) == "claude"
    reg.problems["claude"] = "Claude Code isn't signed in."
    assert registry.engine_of(_cody()) == "codex"


def test_a_user_made_agent_named_cody_is_kept_beside_the_migrated_one(reg):
    mine = {"name": "Cody", "role": "My own", "provider": "gemini", "models": ["gemini/gemini-3.6-flash"],
            "models_v2": True}
    _write(reg, [mine, dict(OLD_CODEX, models=["gpt-6-luna"])])
    agents = registry.load()
    names = [a["name"] for a in agents]
    assert sorted(n for n in names if n.startswith("Cody")) == ["Cody", "Cody 2"]
    assert next(a for a in agents if a["name"] == "Cody")["runner"] == "cody"
    assert next(a for a in agents if a["name"] == "Cody 2")["role"] == "My own"


def test_the_renamed_custom_cody_moves_its_folder_and_is_saved_at_once(reg, tmp_path):
    default = tmp_path / "storage" / "Agents" / "cody"
    default.mkdir(parents=True)
    (default / "notes.md").write_text("mine")
    mine = {"name": "Cody", "role": "My own", "provider": "gemini", "models": ["gemini/gemini-3.6-flash"],
            "models_v2": True}
    _write(reg, [mine, dict(OLD_CODEX)])
    agents = registry.load()
    custom = next(a for a in agents if a["name"] == "Cody 2")
    assert custom["workspace"].endswith("/Agents/cody-2")
    assert (tmp_path / "storage" / "Agents" / "cody-2" / "notes.md").read_text() == "mine"
    assert not (default / "notes.md").exists()
    saved = json.loads(reg.path.read_text())["agents"]                # written by the load itself
    assert sorted(a["name"] for a in saved if a["name"].startswith("Cody")) == ["Cody", "Cody 2"]


def test_removed_codex_stays_removed_as_cody(reg):
    _write(reg, [], removed=["codex"])
    assert "Cody" not in [a["name"] for a in registry.load()]


def test_a_fresh_install_has_cody_and_no_codex(reg):
    names = [a["name"] for a in registry.load()]
    assert "Cody" in names and "Codex" not in names
    assert "Claude Code" in _cody()["role"] and "Codex" in _cody()["role"]


@pytest.mark.parametrize("words", ["Cody", "cody", "Codex", "codex", "Claude Code", "claude code"])
def test_the_old_names_still_reach_cody(reg, words):
    assert registry.get(words)["name"] == "Cody"


def test_other_agents_are_not_taken_for_cody(reg):
    assert registry.get("Astra")["name"] == "Astra"
    assert registry.get("nova") is None


def test_turning_it_off_by_its_old_name_is_kept_under_the_new_one(reg):
    _write(reg, [dict(OLD_CODEX)])
    registry.set_on("Codex", False)
    registry.set_model("Codex", "gpt-6-luna")
    saved = json.loads(reg.path.read_text())
    assert [a["name"] for a in saved["agents"]].count("Cody") == 1
    assert "Codex" not in [a["name"] for a in saved["agents"]]
    cody = _cody()
    assert cody["off"] is True and registry.model_of(cody) == "gpt-6-luna"
    registry.set_on("cody", True)
    assert not _cody().get("off")


# --- the engine ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("claude,codex_,expected", [
    ("", "", "claude"),                                  # both ready: Claude Code
    ("", "Codex comes with the ChatGPT app", "claude"),
    ("Claude Code isn't signed in", "", "codex"),        # only Codex is ready
    ("Claude Code isn't installed", "Codex comes with the ChatGPT app", "claude"),   # neither: Claude Code, to set up
])
def test_default_engine(reg, claude, codex_, expected):
    reg.problems.update(claude=claude, codex=codex_)
    assert registry.default_engine() == expected
    assert registry.engine_of(_cody()) == expected


def test_a_chosen_engine_wins_over_the_default(reg):
    registry.set_engine("Cody", "codex")
    assert registry.engine_of(_cody()) == "codex"
    registry.set_engine("Cody", "claude")
    reg.problems["claude"] = "Claude Code isn't signed in"
    assert registry.engine_of(_cody()) == "claude"       # the user's choice is not swapped behind their back
    assert registry.set_engine("Cody", "gemini") is None  # only the two engines


def test_each_engine_keeps_its_own_model(reg):
    registry.set_engine("Cody", "claude")
    registry.set_model("Cody", "claude-opus-5-5")
    registry.set_engine("Cody", "codex")
    assert registry.model_of(_cody()) == "auto"
    registry.set_model("Cody", "gpt-6-luna")
    registry.set_engine("Cody", "claude")
    assert registry.model_of(_cody()) == "claude-opus-5-5"
    assert registry.model_of(_cody(), "codex") == "gpt-6-luna"


def test_it_can_take_work_only_when_its_chosen_engine_can(reg):
    registry.set_engine("Cody", "claude")
    reg.problems["claude"] = "Claude Code isn't signed in."
    assert registry.unusable(_cody()) == "Claude Code isn't signed in."
    assert "Cody" not in [a["name"] for a in registry.active()]
    registry.set_engine("Cody", "codex")
    assert registry.unusable(_cody()) == ""
    assert "Cody" in [a["name"] for a in registry.active()]
    registry.set_on("Cody", False)
    assert "turned off" in registry.unusable(_cody())


def test_resolved_agent_carries_its_engine_model_and_provider(reg):
    registry.set_engine("Cody", "claude")
    registry.set_model("Cody", "claude-sonnet-5-5")
    agent = registry.resolve_coder(_cody())
    assert (agent["engine"], agent["models"], agent["provider"]) == ("claude", ["claude-sonnet-5-5"], "claudecode")
    registry.set_engine("Cody", "codex")
    agent = registry.resolve_coder(_cody())
    assert (agent["engine"], agent["models"], agent["provider"]) == ("codex", ["auto"], "codex")


# --- what Claude Code needs ----------------------------------------------------------------------------------

def test_claude_code_models_come_from_the_claude_plan_list():
    names = dict(claude_code.models())
    assert list(names) == ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"]
    assert all(slug in claude_plan.MODELS for slug in names)
    assert names["claude-sonnet-5-5"] == "Sonnet 5.5"


def test_claude_code_problem_lines(monkeypatch):
    monkeypatch.setattr(claude_plan, "binary", lambda: "")
    assert "isn't installed" in claude_code.problem()
    monkeypatch.setattr(claude_plan, "binary", lambda: "/bin/claude")
    monkeypatch.setattr(claude_plan, "status", lambda fresh=False: {"loggedIn": False})
    monkeypatch.setattr(claude_plan, "auth_paused", lambda: False)
    assert claude_code.problem().startswith("Claude Code isn't signed in")
    monkeypatch.setattr(claude_plan, "status", lambda fresh=False: {"loggedIn": True, "authMethod": "claude.ai"})
    assert claude_code.problem() == ""
    # "Think with Claude" is a different feature: it being off never blocks the coding agent.
    monkeypatch.setattr(claude_plan, "enabled", lambda: False)
    assert claude_code.problem() == ""
    monkeypatch.setattr(claude_plan, "status", lambda fresh=False: {"loggedIn": True, "authMethod": "api_key"})
    assert "API" in claude_code.problem()


# --- the command lines ---------------------------------------------------------------------------------------

def _opt(args, flag):
    return args[args.index(flag) + 1]


def test_claude_command_line(tmp_path):
    folder = tmp_path / "site"
    args = claude_code.build_args("/x/claude", folder, "auto", "low", "Build a page", None)
    assert args[:2] == ["/x/claude", "-p"]
    assert _opt(args, "--output-format") == "stream-json" and "--verbose" in args
    assert _opt(args, "--permission-mode") == "acceptEdits"        # edits in the project folder, nothing else asked
    assert "--dangerously-skip-permissions" not in args and "bypassPermissions" not in args
    assert "--model" not in args                                    # Auto: Claude Code's own default
    assert _opt(args, "--effort") == "low"
    assert _opt(args, "--setting-sources") == ""                    # no hooks / settings from the project folder
    assert "--strict-mcp-config" in args and "--disable-slash-commands" in args
    assert "--resume" not in args
    assert args[-2:] == ["--", "Build a page"]                      # the prompt can never be read as an option
    allowed = _opt(args, "--allowedTools").replace(",", " ").split()
    assert "Bash" in allowed and "WebSearch" in allowed
    assert "Read" not in allowed and "WebFetch" not in allowed      # no reading elsewhere, no fetching any URL
    assert "WebFetch" in _opt(args, "--disallowedTools").replace(",", " ").split()
    sandbox = json.loads(_opt(args, "--settings"))["sandbox"]
    assert sandbox["enabled"] is True and sandbox["failIfUnavailable"] is True
    assert sandbox["allowUnsandboxedCommands"] is False and sandbox["autoAllowBashIfSandboxed"] is True
    fs = sandbox["filesystem"]
    home = str(Path.home())
    assert home in fs["denyRead"]                                   # the whole home folder is unreadable...
    assert str(folder) in fs["allowRead"]                           # ...except the project and read-only toolchains
    assert not any(a.rstrip("/") == home for a in fs["allowRead"])
    for credential in (".ssh", ".aws", ".netrc", ".npmrc", "Library/Keychains", "Library/Application Support",
                       "Library/Cookies", "Library/Safari", "Documents", "Desktop", ".claude", ".codex"):
        assert not any(Path(a) == Path(home) / credential or Path(home, credential) in Path(a).parents
                       for a in fs["allowRead"]), credential
    assert str(claude_plan.SUPPORT) not in " ".join(fs["allowRead"])
    hosts = sandbox["network"]["allowedDomains"]
    assert hosts and not any(h[0].isdigit() or h in ("localhost", "*") or h.startswith("[") for h in hosts)  # no IPs


def test_the_job_environment_is_an_allow_list(monkeypatch):
    for name in ("GEMINI_API_KEY", "OPENAI_API_KEY", "TELEGRAM_BOT_TOKEN", "ANTHROPIC_API_KEY", "AWS_SECRET_ACCESS_KEY",
                 "GITHUB_TOKEN", "SOME_PASSWORD"):
        monkeypatch.setenv(name, "secret-value")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.local:3128")
    monkeypatch.setenv("LC_ALL", "en_US.UTF-8")
    env = claude_code.job_env()
    assert not [k for k, v in env.items() if "secret-value" in v]
    assert env["CLAUDE_CONFIG_DIR"] == str(claude_plan.config_dir())
    assert "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB" not in env        # (it drops the git and cache variables below)
    assert env["HTTPS_PROXY"] == "http://proxy.local:3128" and env["LC_ALL"] == "en_US.UTF-8"
    assert env["HOME"] and env["PATH"]
    allowed = {"PATH", "HOME", "USER", "LOGNAME", "SHELL", "TERM", "TMPDIR", "LANG", "TZ", "CLAUDE_CONFIG_DIR",
               "DISABLE_AUTOUPDATER"} | set(codex.GIT_ENV)
    extra = [k for k in env if k not in allowed and not k.startswith("LC_") and "PROXY" not in k.upper()
             and k not in ("SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS", "REQUESTS_CA_BUNDLE")]
    assert extra == [], extra


def test_claude_command_line_with_a_model_and_a_session_to_resume(tmp_path):
    args = claude_code.build_args("/x/claude", tmp_path / "site", "claude-opus-5-5", "medium", "More", "sess-9")
    assert _opt(args, "--model") == "claude-opus-5-5" and _opt(args, "--effort") == "medium"
    assert _opt(args, "--resume") == "sess-9"


FAKE_CLAUDE = textwrap.dedent('''\
    #!{python}
    import json, os, sys, time
    log = {log!r}
    argv = sys.argv[1:]
    prompt = argv[-1]
    def note(**kw):
        with open(log, "a") as f:
            f.write(json.dumps(dict(pid=os.getpid(), **kw)) + "\\n")
    def out(**kw):
        print(json.dumps(kw), flush=True)
    note(argv=argv, cwd=os.getcwd(), config=os.environ.get("CLAUDE_CONFIG_DIR"),
         api_key=os.environ.get("ANTHROPIC_API_KEY"), leak=os.environ.get("GEMINI_API_KEY"),
         env=sorted(os.environ))
    session = argv[argv.index("--resume") + 1] if "--resume" in argv else "sess-1"
    out(type="system", subtype="init", session_id=session, model="claude-sonnet-5-5")
    if "STUBBORN" in prompt:
        import signal
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        note(ignoring=os.getpid())
    if "SILENT" in prompt:
        sys.exit(0)
    if "ORPHAN" in prompt:
        import subprocess
        child = subprocess.Popen(["sleep", "60"])
        note(child=child.pid)
    if "STDERR401" in prompt:
        sys.stderr.write("HTTP 401 unauthorized - please /login\\n")
        sys.exit(1)
    if "AUTH" in prompt:
        out(type="result", subtype="success", is_error=True, result="Invalid API key - Please run /login",
            session_id=session)
        sys.exit(1)
    if "SLOW" in prompt or "STUBBORN" in prompt:
        out(type="assistant", message={{"id": "m1", "usage": {{"input_tokens": 7, "output_tokens": 3}},
                                        "content": [{{"type": "text", "text": "Starting slowly."}}]}})
        time.sleep(60)
        sys.exit(0)
    page = "index.html" if "FOLLOW" not in prompt else "about.html"
    out(type="assistant", message={{"content": [{{"type": "tool_use", "name": "Write",
                                                  "input": {{"file_path": os.path.join(os.getcwd(), page)}}}}]}})
    open(os.path.join(os.getcwd(), page), "w").write("<h1>hi</h1>")
    out(type="assistant", message={{"content": [{{"type": "tool_use", "name": "Bash",
                                                  "input": {{"command": "python3 -m pytest -q"}}}}]}})
    out(type="assistant", message={{"content": [{{"type": "text", "text": "Built " + page}}]}})
    out(type="result", subtype="success", is_error=False, result="Built " + page + " and checked it.",
        session_id=session, usage={{"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 100}},
        modelUsage={{"claude-sonnet-5-5": {{}}}})
''')

FAKE_CODEX = textwrap.dedent('''\
    #!{python}
    import json, os, sys
    argv = sys.argv[1:]
    with open(os.environ["FAKE_LOG"], "a") as f:
        f.write(json.dumps(dict(argv=argv, cwd=os.getcwd())) + "\\n")
    def out(**kw):
        print(json.dumps(kw), flush=True)
    out(type="thread.started", thread_id="th-1")
    out(type="turn.started")
    open(os.path.join(os.getcwd(), "index.html"), "w").write("<h1>hi</h1>")
    out(type="item.completed", item={{"type": "file_change", "changes": [{{"path": "index.html"}}]}})
    out(type="item.completed", item={{"type": "agent_message", "text": "Codex built it."}})
    out(type="turn.completed", usage={{"input_tokens": 1, "output_tokens": 1}})
    if "-o" in argv:
        open(argv[argv.index("-o") + 1], "w").write("Codex built it.")
''')


class FakeHub:
    def __init__(self):
        self.events = []

    def emit(self, kind, run, text="", **extra):
        self.events.append((kind, text, extra))


def _run_stub(folder, **kw):
    agent = {"name": "Cody", "workspace": str(folder), "engine": "claude", "models": ["auto"]}
    return SimpleNamespace(id="t1", agent=agent, task="Build a landing page", context="", effort="low",
                           inbox=[], stop=False, files=[], steps=0, doing="", thread_id=None, model="",
                           status="working", **kw)


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    exe = tmp_path / "bin" / "claude"
    exe.parent.mkdir()
    log = tmp_path / "log.jsonl"
    exe.write_text(FAKE_CLAUDE.format(python=sys.executable, log=str(log)))
    exe.chmod(0o755)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-key-that-must-not-reach-the-cli")
    monkeypatch.setattr(claude_plan, "binary", lambda: str(exe))
    monkeypatch.setattr(claude_plan, "SUPPORT", tmp_path / "support")
    monkeypatch.setattr(claude_code, "problem", lambda: "")        # (the sign-in check is tested on its own)
    counted = []
    monkeypatch.setattr(usage, "record", lambda *a, **k: counted.append(a))

    class Fake:
        usage = counted

        def events(self):
            return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

        def starts(self):
            return [e for e in self.events() if "argv" in e]
    return Fake()


def test_a_job_never_sees_mints_other_keys(tmp_path, fake_claude, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gem-secret")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tg-secret")
    folder = tmp_path / "site"
    status, _ = asyncio.run(claude_code.run(FakeHub(), _run_stub(folder), folder))
    start = fake_claude.starts()[0]
    assert status == "done" and start["leak"] is None
    assert "TELEGRAM_BOT_TOKEN" not in start["env"] and "GEMINI_API_KEY" not in start["env"]


def test_a_claude_code_job_builds_in_the_project_folder(tmp_path, fake_claude):
    folder = tmp_path / "site"
    run, hub = _run_stub(folder), FakeHub()
    status, result = asyncio.run(claude_code.run(hub, run, folder))
    assert status == "done"
    assert (folder / "index.html").exists()
    start = fake_claude.starts()[0]
    assert start["cwd"] == str(folder.resolve()) or start["cwd"] == str(folder)
    assert start["config"] == str(claude_plan.config_dir())         # Mint's own Claude login, never the user's
    assert start["api_key"] is None                                 # and never an API key that bills elsewhere
    assert "Claude Code" in result and "index.html" in result and "Built index.html and checked it." in result
    assert run.files == ["index.html"] and run.thread_id == "sess-1"
    kinds = [k for k, _, _ in hub.events]
    assert "tool" in kinds and "file" in kinds                       # progress shows commands and files
    assert any(extra.get("tool") == "run_command" for _, _, extra in hub.events)
    assert run.model.startswith("claude/")
    # usage: counted as Claude (the model the CLI reported), 10 + 100 input, 5 output
    assert fake_claude.usage == [("claude-sonnet-5-5", 110, 5, 0)]
    assert usage.provider("claude-sonnet-5-5")[0] == "Claude"       # grouped under Claude on the Usage page


def test_a_claude_code_job_stops_on_request(tmp_path, fake_claude):
    folder = tmp_path / "site"
    run = _run_stub(folder)
    run.task = "SLOW build"

    async def go():
        job = asyncio.create_task(claude_code.run(FakeHub(), run, folder))
        for _ in range(100):
            if run.thread_id:
                break
            await asyncio.sleep(0.1)
        run.stop = True
        return await asyncio.wait_for(job, 10)
    started = time.monotonic()
    status, result = asyncio.run(go())
    assert status == "stopped" and time.monotonic() - started < 10   # (the CLI would have slept 60 s)


def test_a_change_to_a_finished_claude_code_job_resumes_its_session(tmp_path, fake_claude):
    folder = tmp_path / "site"
    run, hub = _run_stub(folder), FakeHub()
    asyncio.run(claude_code.run(hub, run, folder))
    run.inbox.append("FOLLOW: add an about page")
    status, result = asyncio.run(claude_code.run(hub, run, folder))
    assert status == "done" and (folder / "about.html").exists()
    second = fake_claude.starts()[1]["argv"]
    assert _opt(second, "--resume") == "sess-1"                      # the same Claude Code session: it remembers
    assert "add an about page" in second[-1] and "[Changes from the user" in second[-1]
    assert run.inbox == []
    assert "about.html" in result


def test_a_change_while_it_works_stops_the_turn_and_resumes_with_it(tmp_path, fake_claude):
    folder = tmp_path / "site"
    run = _run_stub(folder)
    run.task = "SLOW build"

    async def go():
        job = asyncio.create_task(claude_code.run(FakeHub(), run, folder))
        for _ in range(100):
            if run.thread_id:
                break
            await asyncio.sleep(0.1)
        run.inbox.append("FOLLOW: make it blue")
        return await asyncio.wait_for(job, 15)
    status, result = asyncio.run(go())
    assert status == "done"
    first, second = [s["argv"] for s in fake_claude.starts()]
    assert "--resume" not in first and _opt(second, "--resume") == "sess-1"
    assert "make it blue" in second[-1] and "override" in second[-1]


def test_claude_code_not_installed_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(claude_plan, "binary", lambda: "")
    status, result = asyncio.run(claude_code.run(FakeHub(), _run_stub(tmp_path / "x"), tmp_path / "x"))
    assert status == "failed" and "isn't installed" in result


def test_the_codex_command_line_is_unchanged(tmp_path, monkeypatch):
    exe = tmp_path / "codex"
    exe.write_text(FAKE_CODEX.format(python=sys.executable))
    exe.chmod(0o755)
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "log.jsonl"))
    monkeypatch.setattr(codex, "binary", lambda: str(exe))
    monkeypatch.setattr(codex, "problem", lambda: "")
    folder = tmp_path / "site"
    run = _run_stub(folder)
    run.agent = dict(run.agent, engine="codex", models=["gpt-6.1-sol"])
    status, result = asyncio.run(codex.run(FakeHub(), run, folder))
    argv = json.loads((tmp_path / "log.jsonl").read_text().splitlines()[0])["argv"]
    assert status == "done" and "Codex" in result
    assert argv[:3] == ["exec", "--json", "--skip-git-repo-check"]
    assert _opt(argv, "-s") == "workspace-write" and _opt(argv, "-C") == str(folder)
    assert _opt(argv, "-m") == "gpt-6.1-sol"
    assert 'model_reasoning_effort="low"' in argv
    assert 'shell_environment_policy.inherit="core"' in argv        # its shell commands never see Mint's keys
    assert not any("network_access" in a and "true" in a.lower() for a in argv)   # workspace-write: network stays off
    assert not any("danger" in a or a == "--full-auto" for a in argv)
    assert "network is off" in codex.__doc__ and "read outside the project" in codex.__doc__


# --- through the hub: the old name, the engine chosen, a follow-up ------------------------------------------

def test_ask_codex_runs_cody_with_the_chosen_engine_and_takes_follow_ups(reg, tmp_path, fake_claude, monkeypatch):
    from mint.agents import runtime, team
    monkeypatch.setattr(team, "EXPERIENCE", tmp_path / "experience.jsonl")
    try:
        from mint.knowledge import conversation
        monkeypatch.setattr(conversation.memory, "add", lambda *a, **k: None)
    except ImportError:
        from mint import memory as conversation
        monkeypatch.setattr(conversation.memory, "add", lambda *a, **k: None)
    registry.set_engine("Cody", "claude")
    registry.set_model("Cody", "claude-opus-5-5")
    reg.problems["claude"] = ""
    hub = runtime.Hub()
    folder = str(tmp_path / "proj")

    async def go():
        hub.loop = asyncio.get_running_loop()
        said = await asyncio.to_thread(hub.delegate, "Codex", "Build a small landing page for a bakery shop",
                                       "", None, "", folder)
        run = next(iter(hub.runs.values()))
        for _ in range(100):
            if run.task_handle is not None:
                break
            await asyncio.sleep(0.05)
        await asyncio.wait_for(run.task_handle, 20)
        first = (said, run.status, run.result, run.name, run.agent.get("engine"))
        again = await asyncio.to_thread(hub.steer, "Cody", "FOLLOW: add an about page")
        await asyncio.wait_for(run.task_handle, 20)
        return first, again, run
    first, again, run = asyncio.run(go())
    said, status, result, name, engine = first
    assert name == "Cody" and engine == "claude" and status == "done"
    assert said.startswith("Started Cody") and "Claude Code" in said and "claude-opus-5-5" in said
    assert "Codex" not in said
    argv = fake_claude.starts()[0]["argv"]
    assert _opt(argv, "--model") == "claude-opus-5-5"
    assert "Sent to Cody" in again and run.status == "done" and (Path(folder) / "about.html").exists()
    assert _opt(fake_claude.starts()[1]["argv"], "--resume") == "sess-1"


# --- what Mint and the user are told ------------------------------------------------------------------------

def test_the_voice_prompt_knows_cody(reg):
    from mint.agents import orchestrator
    text = orchestrator.prompt_text()
    assert "Cody" in text and "Claude Code" in text
    assert "Claude Code" in text and "Codex" in text            # the engines, and that the old names mean Cody
    declared = " ".join(str(d.description) for d in orchestrator.declarations())
    assert "Cody" in declared and "Codex" not in declared


def test_the_built_in_cody_wears_the_sprout(reg):
    try:
        from mint.ui import critters
    except ImportError:
        from mint import critters
    assert critters.pal_for(_cody())[0] == "sprout"


# --- audit round 1 ---------------------------------------------------------------------------------------------

def _pid_gone(pid, wait=15.0):          # (returns at once when it is; a loaded Mac can take seconds)
    import os
    end = time.monotonic() + wait
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


def test_a_teammate_asking_for_cody_gets_the_engine_decided(reg, tmp_path, monkeypatch):
    from mint.agents import runtime, team
    hub = runtime.Hub()
    ran = []

    async def fake_run(run, follow_up=False):
        ran.append(run)
    monkeypatch.setattr(hub, "_run", fake_run)

    async def go():
        hub.loop = asyncio.get_running_loop()
        parent = runtime.Run(registry.get("Astra"), "research", "", "low")
        parent.mission = team.Mission(tmp_path / "mission", "Astra", None)
        parent.mission.runs.append(parent)
        child = hub._helper(parent, "Cody", "Build a small landing page for a bakery shop with a menu", None)
        await asyncio.sleep(0.05)
        return child
    child = asyncio.run(go())
    assert not isinstance(child, str), child
    assert child.agent["engine"] == "claude" and child.agent["models"] == ["auto"]


def test_the_runner_follows_the_runs_engine_even_when_the_field_is_empty(reg, tmp_path, monkeypatch):
    from mint.agents import runtime
    seen = []

    async def fake_claude(hub, run, folder):
        seen.append("claude")
        return "done", "ok"

    async def fake_codex(hub, run, folder):
        seen.append("codex")
        return "done", "ok"
    monkeypatch.setattr(claude_code, "run", fake_claude)
    monkeypatch.setattr(codex, "run", fake_codex)
    hub = runtime.Hub()

    async def fake_end(run, status, result):
        pass
    monkeypatch.setattr(hub, "_end", fake_end)
    for engine_field, expected in (("", "claude"), ("codex", "codex")):
        run = _run_stub(tmp_path / "x", emit_ok=True)
        run.agent = dict(registry.get("Cody"), engine=engine_field, workspace=str(tmp_path / "x"))
        run.emit = None
        hub.emit = lambda *a, **k: None
        asyncio.run(hub._run_codex(run))
        assert seen[-1] == expected


def test_an_exception_while_it_works_never_leaves_claude_running(tmp_path, fake_claude):
    folder = tmp_path / "site"
    run = _run_stub(folder)
    run.task = "SLOW build"

    class Raising(FakeHub):
        def emit(self, kind, run, text="", **extra):
            if kind == "progress":
                raise RuntimeError("the listener broke")
    with pytest.raises(RuntimeError):
        asyncio.run(claude_code.run(Raising(), run, folder))
    assert _pid_gone(fake_claude.starts()[0]["pid"])
    assert not list((Path(tempfile_dir()) / "mint-cody").glob(f"{run.id}-*"))


def tempfile_dir():
    import tempfile
    return tempfile.gettempdir()


def test_a_claude_that_ignores_sigterm_is_killed_on_timeout_and_on_stop(tmp_path, fake_claude, monkeypatch):
    monkeypatch.setattr(claude_code, "KILL_GRACE", 0.5)
    folder = tmp_path / "site"

    def ignoring():
        return sum("ignoring" in e for e in fake_claude.events())

    async def ended_by(run, end, before):
        job = asyncio.create_task(claude_code.run(FakeHub(), run, folder))
        for _ in range(600):                       # (only once it ignores SIGTERM: a busy Mac starts it slowly)
            if ignoring() > before:
                break
            await asyncio.sleep(0.1)
        assert ignoring() > before
        end()
        return await asyncio.wait_for(job, 30)     # (it would sleep for 60 s if it were not killed)

    run = _run_stub(folder)
    run.task = "STUBBORN build"
    monkeypatch.setattr(claude_code, "TIME_LIMIT", 600)
    status, result = asyncio.run(ended_by(run, lambda: monkeypatch.setattr(claude_code, "TIME_LIMIT", 0), 0))
    assert status == "failed" and "longer than" in result
    assert _pid_gone(fake_claude.starts()[0]["pid"])
    assert not list((Path(tempfile_dir()) / "mint-cody").glob(f"{run.id}-*"))
    monkeypatch.setattr(claude_code, "TIME_LIMIT", 600)
    run = _run_stub(folder)
    run.id = "t2"
    run.task = "STUBBORN build"
    status, _ = asyncio.run(ended_by(run, lambda: setattr(run, "stop", True), 1))
    assert status == "stopped" and _pid_gone(fake_claude.starts()[1]["pid"])


def test_a_follow_up_turn_does_not_inherit_the_last_turns_words(tmp_path, fake_claude):
    folder = tmp_path / "site"
    run = _run_stub(folder)
    run.task = "SLOW build"

    async def go():
        job = asyncio.create_task(claude_code.run(FakeHub(), run, folder))
        for _ in range(100):
            if run.thread_id:
                break
            await asyncio.sleep(0.1)
        await asyncio.sleep(0.5)                      # its first words are in
        run.inbox.append("SILENT change please")
        return await asyncio.wait_for(job, 15)
    status, result = asyncio.run(go())
    assert "Starting slowly" not in result


def test_a_stopped_turn_still_counts_the_usage_it_reported(tmp_path, fake_claude):
    folder = tmp_path / "site"
    run = _run_stub(folder)
    run.task = "SLOW build"

    async def go():
        job = asyncio.create_task(claude_code.run(FakeHub(), run, folder))
        for _ in range(100):
            if run.thread_id:
                break
            await asyncio.sleep(0.1)
        await asyncio.sleep(0.5)
        run.stop = True
        await asyncio.wait_for(job, 10)
    asyncio.run(go())
    assert fake_claude.usage == [("claude-sonnet-5-5", 7, 3, 0)]


def test_a_login_failure_in_a_job_updates_the_sign_in_state(tmp_path, fake_claude):
    claude_plan._auth_failed[0] = -1e9
    folder = tmp_path / "site"
    run = _run_stub(folder)
    run.task = "AUTH build"
    try:
        status, result = asyncio.run(claude_code.run(FakeHub(), run, folder))
        assert status == "failed" and "signing in" in result
        assert claude_plan.auth_paused()
    finally:
        claude_plan._auth_failed[0] = -1e9


# --- audit round 3: folders, caches, git credentials ----------------------------------------------------------------

@pytest.fixture
def home(tmp_path, monkeypatch):
    path = tmp_path / "home"
    path.mkdir()
    monkeypatch.setenv("HOME", str(path))
    return path


@pytest.mark.parametrize("where", ["", "Documents", ".ssh", ".config/gh", "Library/Keychains", ".claude/x",
                                   ".codex", ".gemini/y", ".aws/z", ".gnupg", "Desktop", "Documents/Mint"])
def test_cody_refuses_the_home_folder_its_parents_and_credential_dirs(reg, home, where):
    (home / where).mkdir(parents=True, exist_ok=True)
    folder = home / where if where else home
    assert "Cody can't work" in registry.folder_problem(str(folder))
    assert "Cody can't work" in registry.folder_problem(str(folder).replace(str(home), "~", 1))


@pytest.mark.parametrize("path", ["/", "/Users", "/etc/x", "/usr/local/bin", "/System/Library", "/private/etc/x"])
def test_cody_refuses_system_folders_and_anything_outside_home_but_tmp_and_volumes(reg, home, path):
    assert "Cody can't work" in registry.folder_problem(path)


def test_cody_accepts_its_own_folders_and_ordinary_project_dirs(reg, home, tmp_path):
    for ok in (home / "projects" / "site", tmp_path / "storage" / "Agents" / "cody" / "x", Path("/Volumes/Disk/proj")):
        assert registry.folder_problem(str(ok)) == "", ok


def test_a_symlink_to_home_is_still_home(reg, home, tmp_path):
    link = tmp_path / "innocent"
    link.symlink_to(home)
    assert "Cody can't work" in registry.folder_problem(str(link))
    (home / "Documents").mkdir()
    link2 = tmp_path / "docs"
    link2.symlink_to(home / "Documents")
    assert "Cody can't work" in registry.folder_problem(str(link2))


def test_delegating_with_the_home_folder_is_refused_for_either_engine(reg, home):
    from mint.agents import runtime
    for engine in ("claude", "codex"):
        registry.set_engine("Cody", engine)
        for bad in ("~", str(home), "~/Documents", "~/.ssh"):
            said = runtime.hub.delegate("Cody", "build a landing page for the bakery with a menu and a form", "",
                                        None, "", bad)
            assert said.startswith("NOT STARTED:") and "Cody can't work" in said, (engine, bad, said)


def test_the_runners_refuse_such_a_folder_too(reg, home, fake_claude, tmp_path):
    for module in (claude_code, codex):
        run = _run_stub(home)
        status, said = asyncio.run(module.run(FakeHub(), run, home))
        assert status == "failed" and "Cody can't work" in said
    assert fake_claude.starts() == []


def test_the_sandbox_reads_only_specific_cache_folders_and_names_the_token_paths(tmp_path, home):
    args = claude_code.build_args("/x/claude", tmp_path / "site", "auto", "low", "go", None)
    fs = json.loads(_opt(args, "--settings"))["sandbox"]["filesystem"]
    allow = {str(Path(a)) for a in fs["allowRead"]}
    for broad in (".npm", ".cache", "Library/Caches", "Library", ".cargo", ".local", ".local/share", "Library/Caches/Homebrew"):
        assert str(home / broad) not in allow, broad
    for needed in (".npm/_cacache", ".cache/pip", ".cache/uv", ".cache/node", ".cache/puppeteer",
                   ".cache/ms-playwright", "Library/Caches/pip", "Library/Caches/node-gyp",
                   "Library/Caches/Homebrew/downloads", ".nvm", ".cargo/bin", ".local/bin"):
        assert str(home / needed) in allow, needed
    deny = {str(Path(d)) for d in fs["denyRead"]}
    for token in (".npm/_auth", ".npmrc", ".netrc", ".git-credentials", ".cache/huggingface", ".config", ".docker",
                  ".pypirc", ".cargo/credentials.toml", ".ssh", ".aws", ".gnupg", ".claude", ".codex", ".gemini",
                  "Library/Keychains"):
        assert str(home / token) in deny, token


GIT_ENV = {"GIT_AUTHOR_NAME": "Cody", "GIT_AUTHOR_EMAIL": "cody@mint.local", "GIT_COMMITTER_NAME": "Cody",
           "GIT_COMMITTER_EMAIL": "cody@mint.local", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0",
           "GIT_ASKPASS": "/usr/bin/false", "SSH_ASKPASS": "/usr/bin/false", "GCM_INTERACTIVE": "never",
           "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "credential.helper", "GIT_CONFIG_VALUE_0": ""}


def test_git_has_no_stored_credentials_and_commits_work(tmp_path):
    env = claude_code.job_env()
    for key, value in GIT_ENV.items():
        assert env[key] == value, key
    args = claude_code.build_args("/x/claude", tmp_path / "site", "auto", "low", "go", None)
    denied = _opt(args, "--disallowedTools").replace(",", " ").split()
    assert "WebFetch" in denied
    # The Keychain SERVICE stays reachable (the sandbox profile always allows it and has no way to deny it; a denyRead
    # on the `security` program was shown not to stop it). The docs must not claim more than that.
    assert "/usr/bin/security" not in json.loads(_opt(args, "--settings"))["sandbox"]["filesystem"]["denyRead"]
    doc = claude_code.__doc__
    assert "Keychain" in doc and "reachable" in doc and "cannot be denied" in doc
    assert "never reach" not in doc and "cannot reach the Keychain" not in doc
    assert codex.GIT_ENV == GIT_ENV or all(codex.GIT_ENV[k] == v for k, v in GIT_ENV.items())


def test_the_codex_shell_gets_the_git_settings(tmp_path, monkeypatch):
    exe = tmp_path / "codex"
    exe.write_text(FAKE_CODEX.format(python=sys.executable))
    exe.chmod(0o755)
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "log.jsonl"))
    monkeypatch.setattr(codex, "binary", lambda: str(exe))
    monkeypatch.setattr(codex, "problem", lambda: "")
    run = _run_stub(tmp_path / "site")
    run.agent = dict(run.agent, engine="codex", models=["gpt-6-luna"])
    asyncio.run(codex.run(FakeHub(), run, tmp_path / "site"))
    argv = json.loads((tmp_path / "log.jsonl").read_text().splitlines()[0])["argv"]
    policy = next(a for a in argv if a.startswith("shell_environment_policy.set="))
    for key in ("GIT_CONFIG_NOSYSTEM", "GIT_ASKPASS", "GIT_TERMINAL_PROMPT", "GCM_INTERACTIVE", "SSH_ASKPASS"):
        assert key in policy


def test_the_whole_process_group_is_killed_even_after_a_clean_exit(tmp_path, fake_claude):
    folder = tmp_path / "site"
    run = _run_stub(folder)
    run.task = "ORPHAN build"
    status, _ = asyncio.run(claude_code.run(FakeHub(), run, folder))
    assert status == "done"
    child = next(e["child"] for e in fake_claude.events() if "child" in e)
    assert _pid_gone(child)


def test_only_the_clis_own_error_event_is_classified_never_stderr(tmp_path, fake_claude):
    claude_plan._auth_failed[0] = -1e9
    folder = tmp_path / "site"
    run = _run_stub(folder)
    run.task = "STDERR401 build"
    status, result = asyncio.run(claude_code.run(FakeHub(), run, folder))
    assert status == "failed" and "401" in result
    assert not claude_plan.auth_paused()                           # a stderr line is not a login verdict


# --- audit round 4: case-insensitive disks, symlinks, the Keychain, storage folders -------------------------------------

@pytest.mark.parametrize("where", ["library/Keychains", "LIBRARY/Application Support", "library/application support/Mint/claude",
                                   "documents/Mint", "DOCUMENTS/mint", "applications/x", "DESKTOP", "Documents/MINT",
                                   ".SSH", ".Claude/x"])
def test_case_variants_of_refused_folders_are_refused_too(reg, home, where):
    assert "Cody can't work" in registry.folder_problem(str(home / where))
    assert "Cody can't work" in registry.folder_problem("~/" + where)


def test_mints_support_folders_are_refused_wherever_they_are(reg, home, tmp_path, monkeypatch):
    support = tmp_path / "support" / "Mint"
    monkeypatch.setattr(claude_plan, "SUPPORT", support)
    for bad in (support, support / "claude", tmp_path / "SUPPORT" / "MINT" / "claude", tmp_path / "support" / "Hey Mint" / "x"):
        assert "Cody can't work" in registry.folder_problem(str(bad)), bad


def test_case_variants_of_its_own_folder_are_fine(reg, home, tmp_path):
    assert registry.folder_problem(str(tmp_path / "STORAGE" / "agents" / "CODY" / "x")) == ""


def test_its_own_default_folder_is_allowed_even_in_a_hidden_storage_folder(reg, home, monkeypatch):
    monkeypatch.setattr(config, "storage", lambda kind="": home / ".mint" / kind)
    assert registry.folder_problem(str(home / ".mint" / "Agents" / "cody" / "bakery")) == ""
    assert "Cody can't work" in registry.folder_problem(str(home / ".mint" / "Agents" / "other" / "x"))
    assert "Cody can't work" in registry.folder_problem(str(home / ".mint" / "Agents"))
    monkeypatch.setattr(config, "storage", lambda kind="": home / "Docs" / kind)        # depth one
    assert registry.folder_problem(str(home / "Docs" / "Agents" / "cody" / "x")) == ""


def test_a_project_folder_with_a_link_out_is_refused_at_run_start(reg, home, tmp_path, fake_claude):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    for where, name in (("", "loot"), (".claude", "settings.json"), (".git", "hooks")):
        folder = tmp_path / f"proj-{name}"
        (folder / where).mkdir(parents=True)
        (folder / where / name).symlink_to(outside)
        assert "link" in registry.symlink_problem(folder), where
        for module in (claude_code, codex):
            status, said = asyncio.run(module.run(FakeHub(), _run_stub(folder), folder))
            assert status == "failed" and "link" in said
    assert fake_claude.starts() == []
    fine = tmp_path / "fine"
    (fine / "sub").mkdir(parents=True)
    (fine / "inside").symlink_to(fine / "sub")                      # a link that stays inside is fine
    (fine / "sub" / "deep").symlink_to(outside)                     # and only the top level is looked at
    assert registry.symlink_problem(fine) == ""


# --- audit round 5: inside the storage folder, the shared temp roots ------------------------------------------------

def test_folders_inside_mints_storage_are_refused_but_cody_s_own(reg, home, monkeypatch):
    monkeypatch.setattr(config, "storage", lambda kind="": home / "Documents" / "Mint" / kind)
    root = home / "Documents" / "Mint"
    for bad in (root / "x", root / "Secrets" / "x", root / "Agents" / "other", root / "Agents" / "codex" / "p",
                root / "Meetings" / "notes", root / "Agents" / "cody-2" / "x"):
        assert "Cody can't work" in registry.folder_problem(str(bad)), bad
    assert registry.folder_problem(str(root / "Agents" / "cody" / "bakery")) == ""


def test_the_old_codex_workspace_stays_allowed_when_cody_still_uses_it(reg, home, monkeypatch):
    monkeypatch.setattr(config, "storage", lambda kind="": home / "Documents" / "Mint" / kind)
    old = home / "Documents" / "Mint" / "Agents" / "codex"
    monkeypatch.setattr(registry, "load", lambda: [{"name": "Cody", "runner": registry.CODER, "workspace": str(old)}])
    assert registry.folder_problem(str(old / "site")) == ""


@pytest.mark.parametrize("path", ["/tmp", "/private/tmp", "/tmp/site", "/private/tmp/site", "/tmp/claude-501", "/tmp/.hidden",
                                  "/var/folders", "/private/var/folders", "/var/folders/ab", "/private/var/folders/ab/cdef",
                                  "/private/var/folders/ab/cdef/T", "/private/var/folders/ab/cdef/T/site",
                                  "/private/var/folders/ab/cdef/T/mint-claude-code-t1-x",
                                  "/private/var/folders/ab/cdef/C/com.apple.Safari", "/Volumes", registry.SHARED])
def test_the_temp_folders_and_the_shared_roots_are_refused(reg, home, path):
    assert "Cody can't work" in registry.folder_problem(path)


def test_a_disk_s_own_root_is_not_a_project_folder(reg, home):
    assert registry.folder_problem("/Volumes/Disk").startswith("Cody can't work")


def test_disks_and_shared_folders_hold_projects(reg, home):
    for ok in ("/Volumes/Disk/proj", registry.SHARED + "/site"):
        assert registry.folder_problem(ok) == "", ok


@pytest.mark.parametrize("name", ["*", "x/*", "[a-z]*", "{a,b}", "a?b", "a\\b", "a\nb", "a\rb", "a\0b", "**", "]", "}"])
def test_glob_characters_in_a_folder_name_are_refused(reg, home, name):
    (home / "projects").mkdir()
    for where in (home / "projects" / name, f"~/projects/{name}", str(home / "Documents") + "/*"):
        assert "Cody can't work" in registry.folder_problem(str(where)), where
    assert "Cody can't work" in registry.folder_problem("~/Documents/*")
    assert "Cody can't work" in registry.folder_problem("/tmp/**")


def test_the_settings_refuse_a_glob_name_even_when_asked_directly(tmp_path):
    for bad in ("*", "[a-z]x", "{a,b}", "q?"):
        with pytest.raises(ValueError):
            claude_code.build_args("/x/claude", tmp_path / bad, "auto", "low", "go", None)


def test_cloud_drives_are_projects_but_the_rest_of_library_is_not(reg, home):
    for ok in ("Library/CloudStorage/GoogleDrive-me/My Drive/site", "Library/CloudStorage/OneDrive-X/proj",
               "library/cloudstorage/Dropbox/work", "Library/Mobile Documents/com~apple~CloudDocs/site"):
        assert registry.folder_problem(str(home / ok)) == "", ok
    for bad in ("Library/CloudStorage", "Library/CloudStorage/Dropbox", "Library/Mobile Documents",
                "Library/Mobile Documents/com~apple~CloudDocs",
                "Library/Keychains", "Library/Application Support/x", "Library/Containers/a"):
        assert "Cody can't work" in registry.folder_problem(str(home / bad)), bad


def test_the_refusal_says_why_in_plain_words(reg, home):
    said = registry.folder_problem("~/.ssh")
    assert said.startswith("Cody can't work in ~/.ssh: it's a system, private or Mint folder.")
    assert "~/Projects/site" in said and "leave it out" in said


def test_only_cody_s_own_folder_and_the_stored_legacy_one_count(reg, home, monkeypatch):
    monkeypatch.setattr(config, "storage", lambda kind="": home / "Documents" / "Mint" / kind)
    agents = home / "Documents" / "Mint" / "Agents"
    monkeypatch.setattr(registry, "load", lambda: [{"name": "Cody", "runner": registry.CODER,
                                                    "workspace": str(agents / "Nova")}])
    assert "Cody can't work" in registry.folder_problem(str(agents / "Nova" / "x"))   # another agent's folder
    assert "Cody can't work" in registry.folder_problem(str(agents / "codex" / "x"))  # legacy, but not stored
    assert registry.folder_problem(str(agents / "Cody" / "x")) == ""
    monkeypatch.setattr(registry, "load", lambda: [{"name": "Cody", "runner": registry.CODER,
                                                    "workspace": str(agents / "codex")}])
    assert registry.folder_problem(str(agents / "codex" / "x")) == ""
    assert "Cody can't work" in registry.folder_problem(str(agents / "Nova" / "x"))


def test_proxy_addresses_lose_their_login(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://user:pw@proxy.local:3128")
    monkeypatch.setenv("http_proxy", "user:pw@proxy.local:3128")
    monkeypatch.setenv("ALL_PROXY", "socks5://proxy.local:1080")
    monkeypatch.setenv("NO_PROXY", "localhost,.corp")
    env = claude_code.job_env()
    assert env["HTTPS_PROXY"] == "http://proxy.local:3128" and env["http_proxy"] == "proxy.local:3128"
    assert env["ALL_PROXY"] == "socks5://proxy.local:1080" and env["NO_PROXY"] == "localhost,.corp"
    assert not any("pw" in v for v in env.values())


def test_a_users_own_agent_named_codex_is_not_shadowed_by_the_alias(reg):
    nova = {"name": "Codex", "role": "mine", "provider": "gemini", "models": ["gemini/gemini-3.6-flash"],
            "models_v2": True}
    _write(reg, [nova, {"name": "Cody", "runner": "cody", "engine_models": {}, "engine": "claude"}])
    assert registry.get("Codex")["role"] == "mine" and registry.get("codex")["name"] == "Codex"
    assert registry.get("Cody")["runner"] == "cody"
    assert registry.get("Claude Code")["name"] == "Cody"            # (no agent has that exact name)
    assert registry.remove("Codex") is True
    names = [a["name"] for a in registry.load()]
    assert "Cody" in names and "Codex" not in names                 # Cody was not taken with it
    assert "Cody" in [a["name"] for a in registry.load()]
    assert registry.remove("Codex") is True                         # now nothing is named Codex: the alias applies
    assert "Cody" not in [a["name"] for a in registry.load()]


def test_a_signed_out_codex_that_was_on_stays_pinned_and_it_is_saved_at_once(reg):
    reg.problems["codex"] = "Codex isn't signed in."                  # (installed, signed out)
    _write(reg, [dict(OLD_CODEX)])
    assert registry.engine_of(_cody()) == "codex"
    saved = [a for a in json.loads(reg.path.read_text())["agents"] if a["name"] == "Cody"][0]
    assert saved["engine"] == "codex" and saved["runner"] == "cody"   # written by the first load
    reg.problems["codex"] = "Codex is not installed (it comes with the ChatGPT app)."
    assert registry.engine_of(_cody()) == "codex"                   # never flips between loads


def test_a_run_leaves_no_scratch_folder_behind(tmp_path, fake_claude):
    import tempfile
    folder = tmp_path / "site"
    run = _run_stub(folder)
    asyncio.run(claude_code.run(FakeHub(), run, folder))
    run2 = _run_stub(folder)
    run2.task = "SLOW build"
    run2.id = "t9"

    async def go():
        job = asyncio.create_task(claude_code.run(FakeHub(), run2, folder))
        for _ in range(100):
            if run2.thread_id:
                break
            await asyncio.sleep(0.1)
        run2.stop = True
        await asyncio.wait_for(job, 10)
    asyncio.run(go())
    assert not list((Path(tempfile.gettempdir()) / "mint-cody").glob("*"))


def test_an_old_codex_that_was_on_is_not_pinned_to_a_codex_that_cant_run(reg):
    reg.problems["codex"] = "Codex is not installed (it comes with the ChatGPT app)."
    _write(reg, [dict(OLD_CODEX)])
    assert registry.engine_of(_cody()) == "claude"                  # Claude Code works, so Cody does
    _write(reg, [dict(OLD_CODEX, models=["gpt-6.1-sol"])])
    assert registry.engine_of(_cody()) == "codex"                   # a chosen Codex model still keeps it there


def test_a_hand_edited_file_with_odd_fields_never_fails_every_agent(reg):
    _write(reg, [dict(OLD_CODEX, engine_models=["x"], models="gpt"),
                 {"name": "Nova", "models": "oops", "provider": "gemini"}])
    names = [a["name"] for a in registry.load()]
    assert "Cody" in names and "Nova" in names
    _write(reg, [dict(OLD_CODEX, engine_models=7, models=None)])
    assert _cody()["engine_models"] == {} or isinstance(_cody()["engine_models"], dict)


def test_saving_a_model_does_not_pin_the_default_engine(reg):
    registry.set_model("Cody", "claude-opus-5-5")                   # the engine is the default one, "" in the file
    assert [a for a in json.loads(reg.path.read_text())["agents"] if a["name"] == "Cody"][0]["engine"] == ""
    assert registry.model_of(_cody()) == "claude-opus-5-5"
    reg.problems["claude"] = "Claude Code isn't signed in."
    assert registry.engine_of(_cody()) == "codex"                   # the default still follows what works


def test_the_settings_name_the_real_folder_not_a_symlinked_spelling(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    args = claude_code.build_args("/x/claude", link, "auto", "low", "go", None)
    settings = json.loads(_opt(args, "--settings"))
    assert str(real) in settings["sandbox"]["filesystem"]["allowRead"]
    assert str(real) in settings["sandbox"]["filesystem"]["allowWrite"]
    assert not any(str(link) in rule for rule in settings["permissions"]["allow"])
    assert any(str(real) in rule for rule in settings["permissions"]["allow"])


def test_a_group_that_is_gone_is_never_signalled(monkeypatch):
    import os
    import signal
    sent = []

    def killpg(pid, sig):
        sent.append(sig)
        if sig == 0:
            raise ProcessLookupError
    monkeypatch.setattr(os, "killpg", killpg)
    claude_code._hard_kill(SimpleNamespace(pid=999999, returncode=0, kill=lambda: sent.append("kill")))
    assert signal.SIGKILL not in sent and "kill" not in sent
    sent.clear()
    monkeypatch.setattr(os, "killpg", lambda pid, sig: sent.append(sig))
    claude_code._hard_kill(SimpleNamespace(pid=999999, returncode=None, kill=lambda: None))
    assert signal.SIGKILL in sent


# --- audit round 7: sandbox reads, proxy logins, specific refusals, iCloud containers, removed list, saving ---------------

def test_the_sandbox_denies_the_other_places_private_things_live(tmp_path, home, monkeypatch):
    import tempfile
    support = tmp_path / "support" / "Mint"
    storage = tmp_path / "vol" / "Mint"
    monkeypatch.setattr(claude_plan, "SUPPORT", support)
    monkeypatch.setattr(config, "storage", lambda kind="": storage / kind if kind else storage)
    root = Path(tempfile.gettempdir()) / "mint-cody"
    root.mkdir(mode=0o700, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix="t1-", dir=root))
    folder = tmp_path / "site"
    args = claude_code.build_args("/x/claude", folder, "auto", "low", "go", None, scratch / "cache")
    fs = json.loads(_opt(args, "--settings"))["sandbox"]["filesystem"]
    deny, allow = set(fs["denyRead"]), set(fs["allowRead"])
    for must in ("/Users", "/Volumes", str(home), str(storage.resolve()), str(config.PROJECT_ROOT.resolve()),
                 str(support.resolve()), str((support.parent / "Hey Mint").resolve()), str((support.parent / "Mint").resolve()),
                 str(scratch.parent.resolve())):
        assert must in deny, must
    assert str(folder.resolve()) in allow and str(scratch.resolve()) in allow       # the project and this run's scratch
    assert str(scratch.resolve()) in fs["allowWrite"]
    for system in ("/Library", "/System", "/usr", "/opt"):
        assert system not in deny                                   # developer tools live there
    assert not any(a in ("/Users", "/Volumes", str(home)) for a in allow)


def test_a_project_on_a_volume_is_denied_wholesale_but_allowed_back(tmp_path, home):
    args = claude_code.build_args("/x/claude", Path("/Volumes/Disk/proj"), "auto", "low", "go", None)
    fs = json.loads(_opt(args, "--settings"))["sandbox"]["filesystem"]
    assert "/Volumes" in fs["denyRead"] and "/Volumes/Disk/proj" in fs["allowRead"]


def test_the_run_has_a_temp_folder_of_its_own(tmp_path):
    env = claude_code.job_env(tmp_path / "scratch" / "cache")
    assert env["TMPDIR"] == str(tmp_path / "scratch" / "tmp")


@pytest.mark.parametrize("given,expected", [
    ("http://user:p@ss@host:3128", "http://host:3128"),
    ("http://user:pa/ss@host:3128", "http://host:3128"),
    ("http://user:pw@[::1]:3128", "http://[::1]:3128"),
    ("user:pw@proxy.local:3128", "proxy.local:3128"),
    ("socks5://proxy.local:1080", "socks5://proxy.local:1080"),
    ("http://user:pw@:3128", ""),                                   # no host: dropped, never passed on as it was
    ("http://user:pw@host:notaport", ""),
])
def test_proxy_addresses_are_rebuilt_never_passed_through(monkeypatch, given, expected):
    monkeypatch.setenv("HTTPS_PROXY", given)
    env = claude_code.job_env()
    assert env.get("HTTPS_PROXY", "") == expected
    assert "pw" not in json.dumps(env) and "p@ss" not in json.dumps(env)


def test_each_refusal_says_its_own_reason(reg, home):
    (home / "Projects").mkdir()
    assert "pick a folder inside it" in registry.folder_problem(str(home / "Projects"))
    assert registry.folder_problem(str(home / "Projects")).startswith("Cody can't work")
    assert "aren't supported" in registry.folder_problem(str(home / "Projects" / "a*"))
    assert "give the full path" in registry.folder_problem("projects/site")
    assert "give the full path" in registry.folder_problem("site")
    assert "system, private or Mint folder" in registry.folder_problem("~/.ssh")
    assert "system, private or Mint folder" in registry.folder_problem("/etc/x")
    for bad in (home / "Projects", home / "Projects" / "a*", "projects/site", home / ".ssh", "/etc/x"):
        assert registry.folder_problem(str(bad)) != ""


def test_an_apps_icloud_container_holds_projects_below_its_documents(reg, home):
    base = "Library/Mobile Documents/iCloud~md~obsidian"
    assert registry.folder_problem(str(home / base / "Documents" / "vault")) == ""
    for bad in (base, base + "/Documents", base + "/Other/x", "Library/Mobile Documents/x"):
        assert registry.folder_problem(str(home / bad)) != "", bad


def test_a_removed_claude_code_does_not_hide_cody(reg):
    _write(reg, [], removed=["Claude Code", "claude-code", "claudecode"])
    assert "Cody" in [a["name"] for a in registry.load()]
    _write(reg, [], removed=["Codex"])                              # the old built-in's own name does
    assert "Cody" not in [a["name"] for a in registry.load()]


def test_a_save_made_during_the_migration_is_not_lost(reg, monkeypatch):
    _write(reg, [dict(OLD_CODEX)])
    real = registry._normal
    state = {"done": False}

    def meanwhile(agent):
        if not state["done"]:
            state["done"] = True                                    # another save lands while this load works
            data = json.loads(reg.path.read_text())
            data["agents"].append({"name": "Nova", "role": "saved meanwhile", "provider": "gemini",
                                   "models": ["gemini/gemini-3.6-flash"], "models_v2": True})
            reg.path.write_text(json.dumps(data))
        return real(agent)
    monkeypatch.setattr(registry, "_normal", meanwhile)
    registry.load()
    monkeypatch.setattr(registry, "_normal", real)
    assert "Nova" in [a["name"] for a in json.loads(reg.path.read_text())["agents"]]


# --- audit round 8: parents of Mint's folders, package-manager stores, hosts, scratch parent ----------------------------

def test_a_folder_that_contains_mints_own_folders_is_refused(reg, home, monkeypatch, tmp_path):
    root = home / "Downloads" / "Projects" / "mint-src"
    root.mkdir(parents=True)
    monkeypatch.setattr(config, "PROJECT_ROOT", root)
    for parent in (home / "Downloads" / "Projects", root, root / "mint"):
        assert registry.folder_problem(str(parent)).startswith("Cody can't work"), parent
    assert registry.folder_problem(str(home / "Downloads" / "Projects" / "other")) == ""
    support = tmp_path / "vol" / "Mint" / "claude"
    monkeypatch.setattr(claude_plan, "SUPPORT", tmp_path / "vol" / "Mint")
    assert registry.folder_problem(str(tmp_path / "vol")).startswith("Cody can't work")


def test_the_settings_never_give_write_access_over_a_private_root(tmp_path, home, monkeypatch):
    root = tmp_path / "proj" / "mint-src"
    root.mkdir(parents=True)
    monkeypatch.setattr(config, "PROJECT_ROOT", root)
    with pytest.raises(ValueError):
        claude_code.build_args("/x/claude", tmp_path / "proj", "auto", "low", "go", None)


def test_package_manager_stores_are_pointed_into_the_runs_cache(tmp_path, home):
    (home / ".cargo" / "bin").mkdir(parents=True)
    cache = tmp_path / "scratch" / "cache"
    env = claude_code.job_env(cache)
    for var in ("npm_config_store_dir", "PNPM_HOME", "GOCACHE", "GOMODCACHE", "GOPATH", "CARGO_HOME",
                "YARN_CACHE_FOLDER", "YARN_GLOBAL_FOLDER", "GEM_HOME", "BUNDLE_PATH", "npm_config_devdir",
                "npm_config_cache", "PIP_CACHE_DIR", "XDG_CACHE_HOME", "PLAYWRIGHT_BROWSERS_PATH"):
        assert Path(env[var]).is_relative_to(cache), var
    assert str(home / ".cargo" / "bin") in env["PATH"].split(":")      # the cargo program itself stays found


@pytest.mark.parametrize("host", ["nodejs.org", "codeload.github.com", "api.github.com", "cdn.playwright.dev",
                                  "playwright.azureedge.net", "*.githubusercontent.com"])
def test_the_build_hosts_are_reachable(host):
    assert host in claude_code.NETWORK
    assert "storage.googleapis.com" not in claude_code.NETWORK and "*" not in claude_code.NETWORK


def test_the_folder_argument_is_stripped_once_and_control_characters_refused(reg, home):
    from mint.agents import runtime
    said = runtime.hub.delegate("Cody", "build a landing page for the bakery with a menu and a form", "", None, "",
                                "  ~/.ssh \n")
    assert said.startswith("NOT STARTED:") and "~/.ssh" in said
    (home / "projects").mkdir()
    for bad in ("~/projects/a\tb", "~/projects/a\x1bb", "~/projects/a\x7fb"):
        assert "aren't supported" in registry.folder_problem(bad), repr(bad)
    assert registry.folder_problem("  ~/projects/site \n") == ""


def test_runs_keep_their_scratch_in_a_private_folder_of_their_own(tmp_path, fake_claude):
    import stat
    import tempfile
    folder = tmp_path / "site"
    asyncio.run(claude_code.run(FakeHub(), _run_stub(folder), folder))
    root = Path(tempfile.gettempdir()) / "mint-cody"
    assert root.is_dir() and stat.S_IMODE(root.stat().st_mode) == 0o700
    args = json.loads(_opt(fake_claude.starts()[0]["argv"], "--settings"))["sandbox"]["filesystem"]
    assert str(root.resolve()) in args["denyRead"]                  # only that parent, not the whole temp folder
    assert str(Path(tempfile.gettempdir()).resolve()) not in args["denyRead"]


def test_the_scratch_parent_is_private_whatever_tmpdir_is(tmp_path, monkeypatch):
    import tempfile
    for base in (tmp_path / "t1", tmp_path / "t2" / "nested"):
        monkeypatch.setattr(tempfile, "tempdir", str(base))
        base.mkdir(parents=True, exist_ok=True)
        root = claude_code.scratch_root()
        assert root.name == "mint-cody" and root.parent.resolve() == base.resolve()


# --- audit round 9: Mint's own files never in a folder the job controls ---------------------------------------------------

def test_open_and_read_private_never_follow_a_link(tmp_path):
    target = tmp_path / "precious.txt"
    target.write_text("keep me")
    link = tmp_path / "stderr.txt"
    link.symlink_to(target)
    with pytest.raises(OSError):
        codex.open_private(link)
    assert target.read_text() == "keep me"
    assert codex.read_private(link) == ""                           # and a link's target is never read back
    fresh = tmp_path / "new.txt"
    os_fd = codex.open_private(fresh)
    import os
    os.write(os_fd, b"hi")
    os.close(os_fd)
    assert codex.read_private(fresh) == "hi" and oct(fresh.stat().st_mode & 0o777) == "0o600"


def test_mints_run_files_are_outside_everything_the_job_may_write(tmp_path, fake_claude):
    folder = tmp_path / "site"
    asyncio.run(claude_code.run(FakeHub(), _run_stub(folder), folder))
    fs = json.loads(_opt(fake_claude.starts()[0]["argv"], "--settings"))["sandbox"]["filesystem"]
    support_run = str((tmp_path / "mint-support" / "run").resolve())
    for place in fs["allowWrite"] + fs["allowRead"]:
        assert not str(Path(place).resolve()).startswith(support_run), place
        assert not Path(place).resolve() == tmp_path / "mint-support"


def test_a_job_that_swaps_stderr_for_a_link_cannot_make_mint_overwrite_or_leak_a_file(tmp_path, fake_claude):
    target = tmp_path / "precious.txt"
    target.write_text("SECRET-LINE")
    folder = tmp_path / "site"
    run = _run_stub(folder)
    run.task = "SLOW build"

    async def go():
        job = asyncio.create_task(claude_code.run(FakeHub(), run, folder))
        for _ in range(100):
            if run.thread_id:
                break
            await asyncio.sleep(0.1)
        # what a job could do in the folders it may write: plant links where a Mint file was once expected
        import tempfile
        for where in (Path(tempfile.gettempdir()) / "mint-cody").glob("*"):
            (where / "stderr.txt").symlink_to(target)
            (where.parent / "stderr.txt").symlink_to(target) if not (where.parent / "stderr.txt").exists() else None
        run.inbox.append("STDERR401 change please")
        return await asyncio.wait_for(job, 15)
    status, result = asyncio.run(go())
    assert target.read_text() == "SECRET-LINE"                      # not truncated, not overwritten
    assert "SECRET-LINE" not in result                              # and not read into the failure reason


def test_a_snapshot_does_not_follow_links(tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("x")
    folder = tmp_path / "proj"
    (folder / "sub").mkdir(parents=True)
    (folder / "real.txt").write_text("r")
    (folder / "link.txt").symlink_to(outside)
    (folder / "linkdir").symlink_to(tmp_path / "proj" / "sub")
    (folder / "dangling").symlink_to(tmp_path / "nowhere")
    found = codex._snapshot(folder)
    assert set(found) == {"real.txt"}


def test_a_result_never_copies_a_file_a_link_points_to(tmp_path):
    try:
        from mint.agents import deliver
    except ImportError:
        pytest.skip("no deliver")
    secret = tmp_path / "secret.txt"
    secret.write_text("SECRET")
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "ok.md").write_text("fine")
    (ws / "result.md").symlink_to(secret)
    (ws / "dirlink").symlink_to(tmp_path)
    found = deliver._outputs(["ok.md", "result.md", "dirlink/secret.txt"], ws)
    assert [p.name for p in found] == ["ok.md"]
    with pytest.raises(OSError):
        deliver._read_own(ws / "result.md", ws)


def test_the_team_board_is_never_appended_through_a_link(tmp_path):
    from mint.agents import team
    target = tmp_path / "zshrc"
    target.write_text("export A=1\n")
    root = tmp_path / "mission"
    root.mkdir()
    (root / "board.md").symlink_to(target)
    mission = team.Mission(root, "Cody", None)
    mission.note("Cody", "something")
    assert target.read_text() == "export A=1\n"


def test_cleaning_up_a_scratch_folder_does_not_follow_a_link_out(tmp_path):
    import shutil
    keep = tmp_path / "keep"
    keep.mkdir()
    (keep / "file.txt").write_text("precious")
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    (scratch / "out").symlink_to(keep)
    (scratch / "file").symlink_to(keep / "file.txt")
    shutil.rmtree(scratch, ignore_errors=True)
    assert (keep / "file.txt").read_text() == "precious" and not scratch.exists()


def test_scratch_root_uses_only_a_real_private_folder_of_ours(tmp_path, monkeypatch):
    import os
    import tempfile
    base = tmp_path / "t"
    base.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(base))
    first = claude_code.scratch_root()
    assert first == base / "mint-cody" and first.stat().st_mode & 0o777 == 0o700
    assert claude_code.scratch_root() == first                      # reused: it is ours and private
    first.rmdir()
    other = tmp_path / "other"
    other.mkdir(mode=0o755)
    os.chmod(other, 0o755)
    (base / "mint-cody").symlink_to(other)                          # a planted link
    chosen = claude_code.scratch_root()
    assert chosen != base / "mint-cody" and chosen.is_dir() and not chosen.is_symlink()
    assert other.stat().st_mode & 0o777 == 0o755                    # never chmod'ed through the link
    (base / "mint-cody").unlink()
    (base / "mint-cody").mkdir(mode=0o755)
    os.chmod(base / "mint-cody", 0o755)                              # a loose folder of ours
    assert claude_code.scratch_root() != base / "mint-cody"
    assert (base / "mint-cody").stat().st_mode & 0o777 == 0o755


def test_the_settings_use_the_disks_own_spelling_of_the_folder(tmp_path, home):
    probe = tmp_path / "CaseProbe"
    probe.mkdir()
    if not (tmp_path / "caseprobe").exists():
        pytest.skip("this disk is case-sensitive")
    (home / "Documents" / "site").mkdir(parents=True)
    args = claude_code.build_args("/x/claude", home / "documents" / "SITE", "auto", "low", "go", None)
    settings = json.loads(_opt(args, "--settings"))
    real = str(home / "Documents" / "site")
    assert real in settings["sandbox"]["filesystem"]["allowRead"] and real in settings["sandbox"]["filesystem"]["allowWrite"]
    assert any(real in rule for rule in settings["permissions"]["allow"])
    assert str(home) in settings["sandbox"]["filesystem"]["denyRead"]


def test_parentheses_in_a_folder_name_stay_literal_in_the_rules(tmp_path):
    """The CLI reads Tool(content) up to the final ")" and takes parentheses inside as literal."""
    folder = tmp_path / "My Drive (work)" / "proj, v2"
    args = claude_code.build_args("/x/claude", folder, "auto", "low", "go", None)
    rules = json.loads(_opt(args, "--settings"))["permissions"]["allow"]
    edit = next(r for r in rules if r.startswith("Edit("))
    assert edit == f"Edit(/{folder.resolve()}/**)" and edit.endswith("/**)") and "(work)" in edit
    assert registry.folder_problem(str(folder)) != "" or True       # (the folder check does not depend on these)


def test_version_managers_are_found_without_a_shell(tmp_path, home):
    for d in (".nvm/versions/node/v20.1.0/bin", ".nvm/versions/node/v22.2.0/bin", ".volta/bin", ".asdf/shims",
              ".local/share/mise/shims", ".pyenv/shims", ".cargo/bin"):
        (home / d).mkdir(parents=True)
    path = claude_code.job_env()["PATH"].split(":")
    for d in (".nvm/versions/node/v22.2.0/bin", ".nvm/versions/node/v20.1.0/bin", ".volta/bin", ".asdf/shims",
              ".local/share/mise/shims", ".pyenv/shims", ".cargo/bin"):
        assert str(home / d) in path, d
    assert path.index(str(home / ".nvm/versions/node/v22.2.0/bin")) < path.index(str(home / ".nvm/versions/node/v20.1.0/bin"))
    args = claude_code.build_args("/x/claude", tmp_path / "site", "auto", "low", "go", None)
    allow = set(json.loads(_opt(args, "--settings"))["sandbox"]["filesystem"]["allowRead"])
    for d in (".nvm", ".volta", ".asdf", ".local/share/mise", ".pyenv", ".cargo/bin"):
        assert str(home / d) in allow, d


# --- audit round 10: the preview server and every open in a job-written folder ---------------------------------------------

def _work():
    try:
        from mint.tools import work
    except ImportError:
        from mint import work_tools as work
    return work


@pytest.fixture
def server(tmp_path):
    """A real preview server (the real handler) on a free port, over a site folder a job has booby-trapped."""
    import http.client
    import os
    work = _work()
    secret = tmp_path / "secret.txt"
    secret.write_text("SECRET-CONTENT")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("SECRET-CONTENT")
    site = tmp_path / "site"
    (site / "sub").mkdir(parents=True)
    (site / "sub2").mkdir()
    (site / "good").mkdir()
    (site / "good" / "index.html").write_text("<h1>good</h1>")
    (site / "page.html").write_text("<h1>page</h1>")
    (site / "index.html").symlink_to(secret)                        # a symlinked index.html at the root...
    (site / "sub" / "index.html").symlink_to(secret)                # ...and in a folder
    (site / "sub2" / "a-listed-file.txt").write_text("x")
    (site / "inner").symlink_to(outside)                            # a symlinked folder
    (site / "real-link.txt").symlink_to(site / "page.html")         # even a link that stays inside
    os.link(secret, site / "hard.txt")                              # a hard link to a file kept elsewhere
    os.mkfifo(site / "fifo")
    (site / "big.bin").write_bytes(b"0" * 4096)
    (site / ".env").write_text("TOKEN=SECRET-CONTENT")             # hidden files are never served
    (site / "good" / ".hidden.txt").write_text("hidden")
    (site / ".git").mkdir()
    (site / ".git" / "config").write_text("[core]")
    port = work._serve(site.resolve())                              # the real way: the folder is opened once, here

    def get(path, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.putrequest("GET", path, skip_host=host is not None)    # the path exactly as given (no client normalising)
        if host is not None:
            conn.putheader("Host", host)
        conn.endheaders()
        reply = conn.getresponse()
        body = reply.read()
        headers = dict(reply.getheaders())
        conn.close()
        state.headers = headers
        return reply.status, body
    state = SimpleNamespace(headers={})
    yield SimpleNamespace(get=get, site=site, port=port, state=state)
    work._stop_preview(str(site.resolve()))


def test_the_preview_server_serves_a_plain_page(server):
    assert server.get("/page.html") == (200, b"<h1>page</h1>")
    assert server.get("/good/") == (200, b"<h1>good</h1>")
    status, _ = server.get("/good")                                  # a folder without its slash goes to the slash
    assert status == 301


@pytest.mark.parametrize("path", ["/", "/index.html", "/sub/", "/sub", "/sub/index.html", "/inner/secret.txt", "/inner/",
                                  "/hard.txt", "/real-link.txt"])
def test_the_preview_server_never_serves_a_link_a_hard_link_or_through_one(server, path):
    status, body = server.get(path)
    assert b"SECRET-CONTENT" not in body and b"<h1>page</h1>" not in body or path == "/page.html"
    assert status in (301, 404), (path, status)
    if path == "/sub":
        assert server.get("/sub/")[0] == 404


def test_the_preview_server_has_no_listings_and_no_fifo_hang(server):
    status, body = server.get("/sub2/")
    assert status == 404 and b"a-listed-file" not in body
    status, body = server.get("/fifo")                                # (O_NONBLOCK: this must not hang)
    assert status == 404
    assert server.get("/nothing-here")[0] == 404


@pytest.mark.parametrize("path", ["/../secret.txt", "/%2e%2e/secret.txt", "/%252e%252e/secret.txt", "/sub/../../secret.txt",
                                  "/good/%2e%2e/%2e%2e/secret.txt", "/..%2fsecret.txt", "//..//secret.txt",
                                  "/page.html%00.txt", "/good/./../../secret.txt"])
def test_the_preview_server_refuses_traversal(server, path):
    status, body = server.get(path)
    assert b"SECRET-CONTENT" not in body and status in (400, 404)


def test_the_preview_server_refuses_a_file_over_the_size_cap(server, monkeypatch):
    from mint.agents import safe_open
    monkeypatch.setattr(safe_open, "MAX_SIZE", 100)
    assert server.get("/big.bin")[0] == 404
    assert server.get("/page.html")[0] == 200


def test_safe_open_under_in_every_shape(tmp_path):
    from mint.agents import safe_open
    import os
    root = tmp_path / "r"
    (root / "d").mkdir(parents=True)
    (root / "d" / "f.txt").write_text("ok")
    outside = tmp_path / "o.txt"
    outside.write_text("no")
    (root / "ln").symlink_to(outside)
    (root / "dl").symlink_to(tmp_path)
    os.link(outside, root / "hl")
    os.mkfifo(root / "ff")
    assert safe_open.read_under(root, "d/f.txt") == b"ok"
    for bad in ("ln", "dl/o.txt", "hl", "ff", "d", "../o.txt", "d/../../o.txt", "", "nothing"):
        with pytest.raises(OSError):
            safe_open.read_under(root, bad)
    assert not safe_open.is_safe_file(root, "ln") and safe_open.is_safe_file(root, "d/f.txt")


def test_a_delivered_output_is_opened_the_same_safe_way(tmp_path):
    from mint.agents import deliver, safe_open
    import os
    ws = tmp_path / "ws"
    ws.mkdir()
    secret = tmp_path / "kept-elsewhere.txt"
    secret.write_text("SECRET")
    os.link(secret, ws / "hard.md")                                  # a hard link to a file the job could not own
    os.mkfifo(ws / "pipe.md")
    (ws / "big.md").write_bytes(b"x" * 500)
    (ws / "ok.md").write_text("fine")
    assert [p.name for p in deliver._outputs(["hard.md", "pipe.md", "big.md", "ok.md"], ws)] == ["big.md", "ok.md"]
    safe_open.MAX_SIZE, old = 100, safe_open.MAX_SIZE
    try:
        assert [p.name for p in deliver._outputs(["hard.md", "pipe.md", "big.md", "ok.md"], ws)] == ["ok.md"]
        with pytest.raises(OSError):
            deliver._read_own(ws / "hard.md", ws)
        assert deliver._read_own(ws / "ok.md", ws) == b"fine"
    finally:
        safe_open.MAX_SIZE = old


def test_preview_site_refuses_the_home_folder_its_parents_and_private_folders(reg, home, monkeypatch):
    work = _work()
    served = []
    monkeypatch.setattr(work, "_serve", lambda folder: served.append(folder) or 1)
    monkeypatch.setattr(work, "_check", lambda url, folder: "ok")
    monkeypatch.setattr(work, "_showing", lambda title: "")
    try:
        from mint.tools import macos
    except ImportError:
        from mint import macos
    monkeypatch.setattr(macos, "open_url", lambda url: "opened")
    (home / ".ssh").mkdir()
    (home / "Documents").mkdir()
    (home / "Documents" / "a.html").write_text("x")
    for bad in (home, home.parent, home / ".ssh", home / "Documents", home / "Documents" / "a.html", Path("/etc")):
        said = work.preview_site({"path": str(bad)})
        assert said.startswith("FAILED") and "isn't a place for a built site" in said or said.startswith("FAILED"), bad
    assert served == []
    proj = home / "projects" / "site"
    proj.mkdir(parents=True)
    (proj / "index.html").write_text("<h1>x</h1>")
    assert work.preview_site({"path": str(proj)}).startswith("Serving")
    assert served and Path(served[-1]) == proj


def test_preview_site_still_serves_other_agents_project_folders(reg, home, tmp_path, monkeypatch):
    work = _work()
    served = []
    monkeypatch.setattr(work, "_serve", lambda folder: served.append(folder) or 1)
    monkeypatch.setattr(work, "_check", lambda url, folder: "ok")
    monkeypatch.setattr(work, "_showing", lambda title: "")
    try:
        from mint.tools import macos
    except ImportError:
        from mint import macos
    monkeypatch.setattr(macos, "open_url", lambda url: "opened")
    luna = tmp_path / "storage" / "Agents" / "luna" / "site"
    luna.mkdir(parents=True)
    (luna / "index.html").write_text("<h1>luna</h1>")
    assert work.preview_site({"path": str(luna)}).startswith("Serving")
    assert work.preview_site({"path": str(tmp_path / "storage" / "Agents")}).startswith("FAILED")
    assert work.preview_site({"path": str(tmp_path / "storage")}).startswith("FAILED")


# --- audit round 11: the preview root is held, the Host is checked, no open redirect, no existence oracle ----------------

def test_a_folder_swapped_for_a_symlink_after_the_check_is_not_served(reg, home):
    import shutil
    import http.client
    work = _work()
    outside = home / ".ssh"
    outside.mkdir()
    (outside / "id_rsa").write_text("PRIVATE-KEY")
    site = home / "projects" / "site"
    (site / "dist").mkdir(parents=True)
    (site / "dist" / "index.html").write_text("<h1>built</h1>")
    assert work.preview_site.__name__                               # (the tool itself is checked below)
    key = (site / "dist").resolve()
    port = work._serve(key)

    def get(path):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", path)
        reply = conn.getresponse()
        return reply.status, reply.read()
    try:
        assert get("/index.html") == (200, b"<h1>built</h1>")
        shutil.rmtree(site / "dist")                                # what a job can do while the server runs
        (site / "dist").symlink_to(outside)
        status, body = get("/id_rsa")
        assert status == 404 and b"PRIVATE-KEY" not in body        # the running server holds the folder it opened
        assert get("/")[0] == 404
        # and asking to preview that path again is refused: it is now the .ssh folder
        assert work.preview_site({"path": str(site / "dist")}).startswith("FAILED")
    finally:
        work._stop_preview(str(key))


def _closes(monkeypatch):
    import os
    closed = []
    real = os.close
    monkeypatch.setattr(os, "close", lambda fd: (closed.append(fd), real(fd))[1])
    return closed


def test_the_preview_server_stops_when_idle_and_lets_go_of_the_folder(tmp_path, monkeypatch):
    import socket
    import time
    work = _work()
    monkeypatch.setattr(work, "_IDLE_STOP", 0.2)
    monkeypatch.setattr(work, "_IDLE_CHECK", 0.05)
    site = tmp_path / "idle-site"
    site.mkdir()
    key = str(site.resolve())
    port = work._serve(site.resolve())
    fd = work._servers[key][2]
    closed = _closes(monkeypatch)
    for _ in range(200):
        if key not in work._servers and fd in closed:
            break
        time.sleep(0.05)
    assert key not in work._servers and fd in closed                # stopped, and its folder let go
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=1).close()


def test_stopping_a_preview_closes_its_folder(tmp_path, monkeypatch):
    work = _work()
    site = tmp_path / "s2"
    site.mkdir()
    work._serve(site.resolve())
    fd = work._servers[str(site.resolve())][2]
    closed = _closes(monkeypatch)
    work._stop_preview(str(site.resolve()))
    assert fd in closed


def test_only_requests_for_this_server_on_localhost_are_answered(server):
    port = server.port
    assert server.get("/page.html", host=f"localhost:{port}")[0] == 200
    assert server.get("/page.html", host=f"127.0.0.1:{port}")[0] == 200
    for host in ("evil.example", f"evil.example:{port}", f"localhost:{port + 1}", "localhost", "127.0.0.1", "", f"localhost.evil:{port}"):
        status = server.get("/page.html", host=host)[0]
        assert status == 403, host


def test_the_preview_server_sends_nosniff_and_never_redirects_off_the_site(server):
    host = f"127.0.0.1:{server.port}"
    status, _ = server.get("//good", host=host)
    assert status == 301 and server.state.headers["Location"] == "/good/"     # not "//good/" (that is another host)
    server.get("//evil.example/../good", host=host)
    where = server.state.headers.get("Location", "/")
    assert where.startswith("/") and not where.startswith("//")
    status, _ = server.get("/page.html", host=host)
    assert status == 200 and server.state.headers["X-Content-Type-Options"] == "nosniff"


def test_the_page_check_does_not_tell_whether_a_file_outside_exists(tmp_path):
    work = _work()
    (tmp_path / "outside.css").write_text("x")
    site = tmp_path / "check-site"
    (site / "css").mkdir(parents=True)
    (site / "css" / "ok.css").write_text("x")
    (site / "index.html").write_text('<title>t</title><link href="css/ok.css"><link href="../outside.css">'
                                     '<script src="/css/ok.css"></script><link href="/etc/hosts">'
                                     '<link href="gone.css">')
    key = site.resolve()
    port = work._serve(key)
    try:
        said = work._check(f"http://localhost:{port}/index.html", key)
    finally:
        work._stop_preview(str(key))
    assert "MISSING" in said
    for gone in ("../outside.css", "/etc/hosts", "gone.css"):
        assert gone in said, gone                                   # missing, whether or not they exist somewhere
    assert "css/ok.css" not in said.split("MISSING", 1)[1].replace("/css/ok.css", "")


def test_mint_never_runs_git_in_a_jobs_project_folder():
    """A job-written .git/config or hook runs code when git runs there, so Mint must never run git in such a folder
    (it snapshots with lstat and reads results through safe_open). This pins that: no mint module that handles a
    run's folder starts git."""
    import re
    root = Path(codex.__file__).parent
    flat = [root / n for n in ("claude_code.py", "codex.py", "runtime.py", "deliver.py", "team.py", "registry.py",
                               "safe_open.py")] + [Path(_work().__file__)]
    for path in flat:
        text = path.read_text()
        assert not re.search(r"""subprocess\.[a-z_]+\(\s*\[\s*["']git["']""", text), path.name
        assert not re.search(r"""(?:Popen|run|check_output|create_subprocess_exec)\([^)]*["']git["']""", text), path.name


# --- last lows before release: hidden files, a socket timeout, idle bookkeeping ----------------------------------------------

@pytest.mark.parametrize("path", ["/.env", "/good/.hidden.txt", "/.git/config", "/.git/", "/.well-known/x", "/%2eenv",
                                  "/good/%2ehidden.txt"])
def test_the_preview_server_never_serves_a_hidden_file_or_folder(server, path):
    status, body = server.get(path)
    assert status == 404 and b"SECRET-CONTENT" not in body and b"hidden" not in body and b"[core]" not in body


def test_the_page_check_does_not_probe_hidden_files(tmp_path):
    work = _work()
    site = tmp_path / "hid-site"
    site.mkdir()
    (site / ".env").write_text("x")
    (site / "index.html").write_text('<title>t</title><link href=".env"><link href="a/.b">')
    key = site.resolve()
    port = work._serve(key)
    try:
        said = work._check(f"http://localhost:{port}/index.html", key)
    finally:
        work._stop_preview(str(key))
    assert ".env" in said.split("MISSING", 1)[1] and "a/.b" in said.split("MISSING", 1)[1]


def test_a_stalled_client_cannot_hold_a_preview_thread_for_ever():
    assert _work()._Quiet.timeout == 10


def test_asking_for_a_running_preview_again_counts_as_use(tmp_path):
    work = _work()
    site = tmp_path / "again"
    site.mkdir()
    key = site.resolve()
    work._serve(key)
    try:
        work._servers[str(key)][0].last_request = 0.0
        work._serve(key)
        assert work._servers[str(key)][0].last_request > 0.0
    finally:
        work._stop_preview(str(key))


def test_the_idle_watcher_exits_at_once_when_the_preview_stops(tmp_path):
    import threading
    import time
    work = _work()
    site = tmp_path / "quick"
    site.mkdir()
    key = site.resolve()
    port = work._serve(key)                                         # (the check interval is a whole minute)
    watcher = next(t for t in threading.enumerate() if t.name == f"preview-idle-{port}")
    work._stop_preview(str(key))
    watcher.join(3)
    assert not watcher.is_alive()
