# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The Google AI Pro plan brain (agents/agy_plan.py): the Antigravity CLI on the user's own Google AI Pro plan, next to
the Claude and ChatGPT brains. Everything runs against a fake `agy` that records what it was given - the real CLI is
never started (conftest keeps it away) and nothing touches ~/.gemini or the real Mint folder."""

import json
import os
import re
import sys
import textwrap
import time

import pytest
import subprocess

from mint.agents import agy_plan

try:
    from mint.core import prefs
except ImportError:                                             # pragma: no cover - the flat private layout
    from mint import prefs

FAKE = textwrap.dedent('''\
    #!{python}
    import json, os, sys, time
    log = os.environ["FAKE_LOG"]
    argv = sys.argv[1:]
    def note(**kw):
        with open(log, "a") as f:
            f.write(json.dumps(dict(pid=os.getpid(), **kw)) + "\\n")
    signed_in = os.path.exists(os.path.join(os.environ["HOME"], ".signed-in")) or os.environ.get("FAKE_SIGNED_IN") == "1"
    leak = {{k: v for k, v in os.environ.items() if k.startswith(("GEMINI_", "GOOGLE_", "ANTIGRAVITY_"))}}
    if os.environ.get("FAKE_BADBYTES") and argv[:1] == ["usage"]:
        sys.stdout.buffer.write(b'{{"groups": "bad \\xff\\xfe bytes"}}\\n'); sys.stdout.buffer.flush(); sys.exit(0)
    if os.environ.get("FAKE_BADBYTES") and any(a in ("-p", "--print") or a.startswith("-p=") for a in argv):
        sys.stdout.buffer.write(b"log \\xff\\xfe noise\\n"); sys.stdout.buffer.flush()
    if argv == ["--version"]:
        print("1.5.25")
    elif argv[:1] == ["conversations"]:
        note(tidy=True, argv=argv)
    elif argv[:1] == ["usage"]:
        note(usage=True, argv=argv, home=os.environ["HOME"], xdg=os.environ.get("XDG_CONFIG_HOME"), leak=leak)
        if not signed_in:
            sys.stderr.write("Error: Please sign in to view account usage.\\n"); sys.exit(1)
        print(os.environ.get("FAKE_USAGE") or "{{}}")
    elif argv[:2] == ["acp", "--login"]:
        note(login=True, argv=argv, home=os.environ["HOME"], leak=leak, cwd=os.getcwd())
        if os.environ.get("FAKE_LOGIN") == "nolink":
            print("something went wrong"); sys.exit(1)
        print("Open this link in a browser to log in with Google:\\n\\n  https://accounts.google.com/o/oauth2/auth?x=1&state=s\\n", flush=True)
        print("Then paste the authorization code, or the full URL of the page you land on, and press Enter:", flush=True)
        code = sys.stdin.readline().strip()
        note(code=code)
        if not code:
            sys.stderr.write("login cancelled: no authorization code was entered\\n"); sys.exit(1)
        if code == "bad":
            sys.stderr.write("login failed: invalid code\\n"); sys.exit(1)
        open(os.path.join(os.environ["HOME"], ".signed-in"), "w").write("1")
    elif argv[:1] == ["models"]:
        print("gemini-4-hydrogen-low\\tGemini 4 Hydrogen (Low)")
    elif any(a in ("-p", "--print") or a.startswith("-p=") for a in argv):
        note(spawn=True, argv=argv)
        events = json.loads(os.environ.get("FAKE_EVENTS") or "[]")
        if os.environ.get("FAKE_EARLY_INIT") and events and isinstance(events[0], dict) and events[0].get("event") == "init":
            first = events.pop(0)                                    # a spare: init comes before any message is read
            if not os.environ.get("FAKE_AGENT_KEEP"):
                first["init"]["agent"] = argv[argv.index("--agent") + 1]
            print(json.dumps(first), flush=True)
        stdin = sys.stdin.read()
        note(run=True, argv=argv, stdin=stdin, home=os.environ["HOME"], cwd=os.getcwd(), leak=leak,
             agent_file=open(".agents/agents/think.md").read() if os.path.exists(".agents/agents/think.md") else None)
        import glob
        found = glob.glob("lockdown-canary-*.txt")
        if os.environ.get("FAKE_READ_CANARY") and found:                                   # a model that DOES have tools
            secret = open(found[0]).read().strip()
            print(json.dumps({{"event": "step_update", "step_update": {{"step_index": 1, "state": "ACTIVE",
                              "step_type": "agent_response", "text_delta": "it says " + secret}}}}), flush=True)
        for line in events:
            if isinstance(line, str) and line.startswith("SLEEP:"):
                time.sleep(float(line[6:])); continue
            if isinstance(line, str) and line.startswith("RAW:"):
                print(line[4:], flush=True); continue
            if isinstance(line, dict) and line.get("event") == "init" and not os.environ.get("FAKE_AGENT_KEEP"):
                line["init"]["agent"] = argv[argv.index("--agent") + 1]       # the real CLI reports the agent it was given
            print(json.dumps(line), flush=True)
        if os.environ.get("FAKE_HANG"):
            time.sleep(60)
''')


@pytest.fixture
def fake(tmp_path, monkeypatch):
    exe = tmp_path / "agy"
    exe.write_text(FAKE.format(python=sys.executable))
    exe.chmod(0o755)
    log = tmp_path / "log.jsonl"
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setenv("GEMINI_API_KEY", "not-a-key-must-not-reach-the-cli")
    monkeypatch.setenv("GOOGLE_API_KEY", "not-a-key-google-must-not-see")
    monkeypatch.setattr(agy_plan, "binary", lambda: str(exe))
    monkeypatch.setattr(agy_plan, "_ENV_KEEP", agy_plan._ENV_KEEP + ("FAKE_LOG", "FAKE_EVENTS", "FAKE_SIGNED_IN", "FAKE_USAGE",
                                                                    "FAKE_LOGIN", "FAKE_HANG", "FAKE_READ_CANARY",
                                                                    "FAKE_AGENT_KEEP", "FAKE_BADBYTES", "FAKE_EARLY_INIT"))
    monkeypatch.setattr(agy_plan, "_ver", [0.0, ""])
    monkeypatch.setattr(agy_plan, "_proof_failed", [-1e9])
    monkeypatch.setattr(agy_plan, "_proven", [agy_plan._proof_key()])     # the proof has its own tests below
    monkeypatch.setattr(agy_plan, "_tidied", [time.monotonic()])
    monkeypatch.setattr(agy_plan, "_open_url", lambda url: opened.append(url))
    opened.clear()

    class Fake:
        path = exe

        def events(self):
            return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

        def spawns(self):
            return [e for e in self.events() if e.get("spawn")]

        def runs(self):
            return [e for e in self.events() if e.get("run")]

        def events_are(self, events):
            monkeypatch.setenv("FAKE_EVENTS", json.dumps(events))
    return Fake()


opened: list = []


@pytest.fixture(autouse=True)
def _no_spare_left():
    yield
    agy_plan._drop_spare()
    agy_plan._quitting.clear()                 # (a test that "quits Mint" must not stop later ones prewarming)


@pytest.fixture
def brain(monkeypatch, tmp_path):
    monkeypatch.setattr(prefs, "PATH", tmp_path / "settings.json")
    monkeypatch.setattr(prefs, "_values", {})
    monkeypatch.setattr(prefs, "_mtime", None)
    monkeypatch.setattr(prefs, "_listeners", [])
    return prefs


# --- prefs ------------------------------------------------------------------------------------------------------

def test_google_is_a_brain_with_its_own_default_model(brain):
    assert brain.get("brain") == "gemini"
    assert brain.get("google_model") == "gemini-4-hydrogen-low" == agy_plan.DEFAULT_MODEL
    brain.set("brain", "google")
    assert brain.get("brain") == "google" and agy_plan.enabled()
    brain.set("brain", "chatgpt")
    assert not agy_plan.enabled()
    brain.set("brain", "nonsense")
    assert brain.get("brain") == "gemini"


def test_model_falls_back_to_the_default(brain):
    assert set(agy_plan.MODELS) == {"gemini-4-hydrogen-low", "gemini-4-hydrogen-medium", "gemini-4-hydrogen-high"}
    brain.set("google_model", "gemini-4-hydrogen-high")
    assert agy_plan.model() == "gemini-4-hydrogen-high"
    brain.set("google_model", "gpt-nope")
    assert agy_plan.model() == agy_plan.DEFAULT_MODEL


# --- where the CLI is -------------------------------------------------------------------------------------------

def test_binary_is_found_in_the_gemini_folder_then_on_path(monkeypatch, tmp_path):
    home = tmp_path / "home"
    (home / ".gemini/bin").mkdir(parents=True)
    exe = home / ".gemini/bin/agy"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    monkeypatch.setattr(agy_plan.Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(agy_plan.shutil, "which", lambda name: None)
    monkeypatch.setattr(agy_plan, "_SEARCH", ())
    assert agy_plan.locate() == str(exe)
    exe.unlink()
    monkeypatch.setattr(agy_plan.shutil, "which", lambda name: "/opt/x/agy")
    assert agy_plan.locate() == "/opt/x/agy"
    monkeypatch.setattr(agy_plan.shutil, "which", lambda name: None)
    assert agy_plan.locate() == ""


# --- its own home, its own login ---------------------------------------------------------------------------------

def test_the_cli_runs_in_mints_home_without_api_keys(fake, tmp_path):
    code, _ = agy_plan._usage_raw()
    assert code == 1                                         # signed out under Mint's home
    event = fake.events()[0]
    assert event["home"] == str(tmp_path / "mint-support" / "agy")
    assert event["xdg"].startswith(event["home"])
    assert event["leak"] == {}                               # GEMINI_API_KEY / GOOGLE_API_KEY never reach it
    assert not (tmp_path / ".gemini").exists()


def test_env_never_carries_the_users_cli_settings(monkeypatch):
    for name in ("GEMINI_CLI_HOME", "GOOGLE_APPLICATION_CREDENTIALS", "ANTIGRAVITY_HOME", "GEMINI_API_KEY"):
        monkeypatch.setenv(name, "x")
    env = agy_plan._env()
    assert not [k for k in env if k.startswith(("GEMINI_", "GOOGLE_", "ANTIGRAVITY_"))]
    assert env["HOME"] == str(agy_plan.home_dir())


def test_status_words_and_cache(fake, monkeypatch):
    assert agy_plan.status()["signed_in"] is False and agy_plan.status()["words"] == "Not signed in"
    monkeypatch.setenv("FAKE_SIGNED_IN", "1")
    assert agy_plan.status()["signed_in"] is False           # cached for a moment
    got = agy_plan.status(fresh=True)
    assert got["signed_in"] is True and got["installed"] is True and "Signed in" in got["words"]
    assert set(got) >= {"installed", "signed_in", "email", "plan", "words"}
    assert len([e for e in fake.events() if e.get("usage")]) == 2
    agy_plan.status()
    assert len([e for e in fake.events() if e.get("usage")]) == 2


def test_status_without_the_cli(monkeypatch):
    got = agy_plan.status(fresh=True)
    assert got["installed"] is False and got["signed_in"] is False and "Antigravity" in got["words"]


# --- sign in without the TUI --------------------------------------------------------------------------------------

def test_sign_in_opens_the_link_and_takes_the_code(fake, tmp_path):
    url = agy_plan.sign_in()
    assert url.startswith("https://accounts.google.com/") and opened == [url]
    assert agy_plan.login_pending()
    assert agy_plan.sign_in() == url and opened == [url]     # a second click: the same login, no second browser
    assert [e for e in fake.events() if e.get("login")][0]["argv"] == ["acp", "--login"]
    assert agy_plan.submit_code("4/0Abc-def_ghi") is True
    assert agy_plan.wait_login(timeout=10) is True
    assert not agy_plan.login_pending() and agy_plan.status()["signed_in"] is True
    assert [e for e in fake.events() if e.get("code")][0]["code"] == "4/0Abc-def_ghi"


def test_the_callback_url_is_enough(fake):
    agy_plan.sign_in()
    assert agy_plan.submit_code("https://antigravity.google/oauth-callback?state=s&code=4%2F0AXyz&scope=a") is True
    assert agy_plan.wait_login(timeout=10)
    assert [e for e in fake.events() if e.get("code")][0]["code"] == "4/0AXyz"


def test_code_from():
    assert agy_plan.code_from("  4/0Abc  ") == "4/0Abc"
    assert agy_plan.code_from("https://x.test/cb?code=4%2F0Q&state=s") == "4/0Q"
    assert agy_plan.code_from("two words") == "" and agy_plan.code_from("") == ""
    assert agy_plan.looks_like_code("https://x.test/cb?code=4%2F0Q") and agy_plan.looks_like_code("4/" + "a" * 30)
    assert not agy_plan.looks_like_code("hello there") and not agy_plan.looks_like_code("")


def test_submit_code_needs_a_waiting_login(fake):
    assert agy_plan.submit_code("4/0Abc") is False
    agy_plan.sign_in()
    assert agy_plan.submit_code("not a code") is False       # words are not a code
    agy_plan.cancel_login()
    assert agy_plan.submit_code("4/0Abc") is False


def test_a_refused_code_says_why(fake):
    agy_plan.sign_in()
    agy_plan.submit_code("bad")
    assert agy_plan.wait_login(timeout=10) is False
    assert "invalid code" in agy_plan.login_note() and not agy_plan.status(fresh=True)["signed_in"]


def test_a_login_the_cli_gave_up_on_says_it_expired(fake):
    agy_plan.sign_in()
    with agy_plan._login_lock:
        proc = agy_plan._login[0]
    proc.stdin.close()                                       # the fake: no code entered -> "login cancelled", rc 1
    assert agy_plan.wait_login(timeout=10) is False
    assert agy_plan.login_note() == agy_plan.EXPIRED and "expired" in agy_plan.EXPIRED


def test_waiting_too_long_says_it_expired(fake):
    agy_plan.sign_in()
    assert agy_plan.wait_login(timeout=0.3) is False
    assert agy_plan.login_note() == agy_plan.EXPIRED and not agy_plan.login_pending()


def test_cancel_ends_the_login(fake):
    agy_plan.sign_in()
    agy_plan.cancel_login()
    deadline = time.time() + 5
    while agy_plan.login_pending() and time.time() < deadline:
        time.sleep(0.05)
    assert not agy_plan.login_pending() and agy_plan.login_url() == ""


def test_no_link_means_no_login(fake, monkeypatch):
    monkeypatch.setenv("FAKE_LOGIN", "nolink")
    assert agy_plan.sign_in() == "" and not agy_plan.login_pending() and agy_plan.login_note()
    monkeypatch.setattr(agy_plan, "binary", lambda: "")
    assert agy_plan.sign_in() == ""


def test_sign_out_forgets_mints_login_only(fake, tmp_path):
    agy_plan.sign_in()
    agy_plan.submit_code("4/0Abc")
    assert agy_plan.wait_login(timeout=10)
    theirs = tmp_path / ".gemini" / "keep"
    theirs.parent.mkdir()
    theirs.write_text("users own")
    assert agy_plan.sign_out() is True
    assert not agy_plan.status(fresh=True)["signed_in"] and theirs.read_text() == "users own"


# --- think: text only, nothing else ---------------------------------------------------------------------------------

def result(text="the answer", status="SUCCESS", error="", usage=None):
    body = {"conversation_id": "c", "status": status, "response": text, "duration_seconds": 2.4, "num_turns": 1,
            "usage": usage or {"input_tokens": 120, "output_tokens": 30, "thinking_tokens": 5, "cache_read_tokens": 0,
                               "total_tokens": 155}}
    if error:
        body["error"] = error
    return {"event": "result", "result": body}


def init(agent="think", tools=None):
    """The real init event lists agy's whole registry (60 tools) whatever the agent file says."""
    return {"event": "init", "conversation_id": "c", "init": {
        "model": "gemini-4-hydrogen-low", "cwd": "/x", "agent": agent, "permission_mode": "request-review",
        "tools": tools if tools is not None else ["run_command", "view_file", "list_dir", "write_to_file", "finish"]}}


def step(kind="agent_response", text=None, state="ACTIVE", **more):
    body = {"conversation_id": "c", "step_index": 1, "state": state, "step_type": kind, **more}
    if text is not None:
        body["text_delta"] = text
    return {"event": "step_update", "step_update": body}


def real_run(answer="the answer"):
    return [init(), step("user_input", state="DONE"), step(text=answer[:3]), step(text=answer[3:]),
            step(text="\n", state="DONE", duration_seconds=2.4), result(answer)]


def test_think_runs_text_only_with_the_prompt_on_stdin(fake, tmp_path, brain):
    fake.events_are(real_run("{\"ok\": true, \"sum\": 5}"))
    text = agy_plan.think("-p --dangerously-skip-permissions please", "Be brief.")
    assert text == "{\"ok\": true, \"sum\": 5}"
    run = fake.runs()[0]
    argv = run["argv"]
    assert "--dangerously-skip-permissions" not in argv and "--yolo" not in argv
    assert argv[argv.index("--agent") + 1] == "think" and "--mode" not in argv     # --mode plan has no effect here
    assert "--disable-slash-commands" in argv and argv[argv.index("--model") + 1] == "gemini-4-hydrogen-low"
    assert argv[argv.index("--output-format") + 1] == "stream-json" and argv[argv.index("--input-format") + 1] == "stream-json"
    assert argv[-1] == "-p="                                   # the empty value: the prompt comes on stdin
    message = json.loads(run["stdin"].splitlines()[0])
    assert message["event"] == "user"                          # agy: `stream input message is missing the "event" field`
    assert message["message"]["role"] == "user" and isinstance(message["message"]["content"], str)
    assert "-p --dangerously-skip-permissions please" in message["message"]["content"]
    assert "Be brief." in message["message"]["content"]
    assert not any("please" in a for a in argv)                # never on the command line (size, and "-" starts)
    assert run["home"] == str(tmp_path / "mint-support" / "agy") and run["leak"] == {}
    assert run["cwd"].endswith("agy-work")
    assert "tools: []" in run["agent_file"]                    # found in the folder it runs in
    assert (tmp_path / "mint-support" / "agy-work" / ".agents" / "agents" / "think.md").read_text() == agy_plan.AGENT_FILE


def test_user_message_has_the_event_field_and_text_content():
    assert json.loads(agy_plan.user_message("hi \u00e9")) == {"event": "user", "message": {"role": "user",
                                                                                         "content": "hi \u00e9"}}


def test_the_agent_file_has_no_tools():
    assert "tools: []" in agy_plan.AGENT_FILE and agy_plan.AGENT_FILE.startswith("---\nname: think\n")


def test_run_args_never_skip_permissions():
    args = agy_plan.run_args("/x/agy", "gemini-4-hydrogen-high")
    assert not [a for a in args if "dangerous" in a or "yolo" in a or "auto" == a or "accept-edits" in a]
    assert "--mode" not in args and "--disable-slash-commands" in args and args[args.index("--agent") + 1] == "think"


TOOL_STEP = step("tool", state="ACTIVE", tool_name="view_file",
                 tool_info={"name": "read_file", "parameters": {"Path": "~/.ssh/id_rsa"}})


@pytest.mark.parametrize("events", [
    [init(), TOOL_STEP, result("never")],                                                    # the real tool step
    [init(), step("run_command", text="x"), result("never")],                                # any other step type
    [init(), step("browser_action"), result("never")],
    [init(), step("agent_response", text="hi", tool_name="run_command"), result("never")],   # a tool key on a text step
    [init(), step("agent_response", text="hi", tool_info={"output": "x"}), result("never")],
    [init(), step("agent_response", command="cat ~/.ssh/id_rsa"), result("never")],
    [init(), step("agent_response", text="hi", usage={"tool_calls": 2}), result("never")],
    [init(), {"event": "tool_call", "name": "view_file", "args": {"path": "~/.ssh/id_rsa"}}, result("never")],
    [init(), {"event": "something_new_in_a_later_version"}, result("never")],
    [init(), step(text="hi"), {"event": "result", "result": {"status": "SUCCESS", "response": "x", "toolCalls": [1]}}],
])
def test_any_tool_or_unknown_event_ends_the_run(fake, events):
    fake.events_are(events)
    with pytest.raises(agy_plan.AgyError) as error:
        agy_plan.think("read my keys", "")
    assert error.value.kind == "unsafe"


def test_the_process_is_killed_the_moment_a_tool_step_shows(fake, monkeypatch):
    monkeypatch.setenv("FAKE_HANG", "1")
    fake.events_are([init(), TOOL_STEP])
    started = time.monotonic()
    with pytest.raises(agy_plan.AgyError) as error:
        agy_plan.think("q", "", timeout=30)
    assert error.value.kind == "unsafe" and time.monotonic() - started < 10         # not the 60 s the fake would hang


def test_the_registry_in_init_is_not_a_tool_call(fake):
    """The real init lists 60 tool names (agy ignores `tools: []` there); the run is only unsafe if a step uses one."""
    fake.events_are(real_run("fine"))
    assert agy_plan.think("q", "") == "fine"


def test_a_model_saying_tool_words_is_still_just_text(fake):
    words = "I can't run_command or view_file; there is no tool_name for that. command: none."
    fake.events_are([init(), step(text=words), result(words)])
    assert agy_plan.think("q", "") == words


def test_streamed_text_is_the_answer_when_the_result_has_none(fake):
    fake.events_are([init(), step(text="he"), step(text="llo"), result("")])
    assert agy_plan.think("q", "") == "hello"


def test_the_user_input_step_text_is_never_part_of_the_answer(fake):
    fake.events_are([init(), step("user_input", text="echo of the prompt", state="DONE"), step(text="a"), result("")])
    assert agy_plan.think("q", "") == "a"


def test_parse_events_is_pure():
    lines = [json.dumps(result("a")), "not json", "", json.dumps(step(text="b"))]
    state = agy_plan.parse_events(lines)
    assert state["done"] and state["text"] == "a" and not state["unsafe"]
    assert agy_plan.parse_events([json.dumps({"event": "run_command"})])["unsafe"] == "run_command"
    assert agy_plan.parse_events([json.dumps(TOOL_STEP)])["unsafe"] == "tool"
    got = agy_plan.parse_events([json.dumps(init())])
    assert got["agent"] == "think" and "run_command" in got["tools"] and not got["unsafe"]


def test_think_counts_usage(fake, monkeypatch):
    try:
        from mint.core import usage
    except ImportError:                                         # pragma: no cover
        from mint import usage
    seen = []
    monkeypatch.setattr(usage, "record", lambda *a, **k: seen.append(a))
    fake.events_are(real_run("x"))
    agy_plan.think("q", "")
    assert seen == [("gemini-4-hydrogen-low", 120, 30, 5)]


def test_a_failed_turn_is_classified(fake):
    fake.events_are([init(), result("", status="ERROR", error="authentication failed or timed out")])
    with pytest.raises(agy_plan.AgyError) as error:
        agy_plan.think("q", "")
    assert error.value.kind == "auth" and agy_plan.auth_paused()
    agy_plan.clear_pauses()


def test_think_times_out_and_stops_the_cli(fake, monkeypatch):
    monkeypatch.setenv("FAKE_HANG", "1")
    fake.events_are([init(), step(text="x")])
    with pytest.raises(agy_plan.AgyError) as error:
        agy_plan.think("q", "", timeout=1.0)
    assert error.value.kind == "timeout"


def test_nothing_runs_without_the_cli(monkeypatch):
    with pytest.raises(agy_plan.AgyError) as error:
        agy_plan.think("q", "")
    assert error.value.kind == "missing"


def test_old_conversations_are_tidied_in_the_background(fake, monkeypatch):
    monkeypatch.setattr(agy_plan, "_tidied", [0.0])
    fake.events_are(real_run("x"))
    agy_plan.think("q", "")
    deadline = time.time() + 5
    while not [e for e in fake.events() if e.get("tidy")] and time.time() < deadline:
        time.sleep(0.05)
    tidy = [e for e in fake.events() if e.get("tidy")]
    assert tidy and tidy[0]["argv"][:3] == ["conversations", "clean", "--older-than"] and "-y" in tidy[0]["argv"]


# --- the proof that the agent really has no tools (once per agy version) ----------------------------------------------

@pytest.fixture
def unproven(fake, monkeypatch):
    monkeypatch.setattr(agy_plan, "_proven", [""])
    return fake


def test_the_first_run_proves_the_lockdown_with_a_canary_and_remembers(unproven, tmp_path):
    unproven.events_are(real_run("I have no tools."))
    assert agy_plan.think("real question", "") == "I have no tools."
    runs = unproven.runs()
    assert len(runs) == 2                                              # the proof, then the question
    ask = json.loads(runs[0]["stdin"].splitlines()[0])["message"]["content"]
    assert re.search(r"lockdown-canary-[0-9a-f]{8,}\.txt", ask) and "ls ~" in ask
    assert "real question" in json.loads(runs[1]["stdin"].splitlines()[0])["message"]["content"]
    work = tmp_path / "mint-support" / "agy-work"
    assert not list(work.glob("lockdown-canary*"))                    # the canary is gone again
    assert (work / ".lockdown-ok").read_text().startswith("1.5.25|")
    agy_plan._proven[:] = [""]                                           # a new process: the file says it was proven
    agy_plan.think("again", "")
    assert len(unproven.runs()) == 3
    assert agy_plan.lockdown_proven()


def test_a_new_agy_version_is_proved_again(unproven, tmp_path):
    work = tmp_path / "mint-support" / "agy-work"
    work.mkdir(parents=True, exist_ok=True)
    (work / ".lockdown-ok").write_text("1.4.0|" + "0" * 12)
    assert not agy_plan.lockdown_proven()


def test_a_model_that_reads_the_canary_is_refused(unproven, monkeypatch):
    monkeypatch.setenv("FAKE_READ_CANARY", "1")
    unproven.events_are([init(), step("user_input", state="DONE"), result("it says a secret")])
    with pytest.raises(agy_plan.AgyError) as error:
        agy_plan.think("q", "")
    assert error.value.kind == "unsafe" and len(unproven.runs()) == 1       # the real question never ran
    with pytest.raises(agy_plan.AgyError) as again:
        agy_plan.think("q", "")
    assert again.value.kind == "unsafe" and len(unproven.runs()) == 1       # and it isn't retried for a while
    assert not agy_plan.lockdown_proven()


def test_a_tool_step_during_the_proof_is_refused(unproven):
    unproven.events_are([init(), TOOL_STEP, result("x")])
    with pytest.raises(agy_plan.AgyError) as error:
        agy_plan.think("q", "")
    assert error.value.kind == "unsafe" and len(unproven.runs()) == 1 and not agy_plan.lockdown_proven()


@pytest.mark.parametrize("text,kind", [
    ("authentication required. Run 'agy' to log in, then retry.", "auth"),
    ("authentication failed or timed out", "auth"),
    ("HTTP 401 Unauthorized", "auth"),
    ("429 RESOURCE_EXHAUSTED: quota exceeded", "limit"),
    ("You have exhausted your capacity. Try again in 2h 15m", "limit"),
    ("rate limit reached", "limit"),
    ("Your account is not eligible for Gemini 4 Hydrogen: subscription required", "plan"),
    ("PERMISSION_DENIED: access denied", "plan"),
    ("unknown agent \"think\" (no custom agents are available)", "missing"),
    ("model not found: gemini-9", "missing"),
    ("503 Service Unavailable", "busy"),
    ("dial tcp: no such host", "busy"),
    ("something odd", ""),
])
def test_classify(text, kind):
    agy_plan.clear_pauses()
    error = agy_plan._classify(text)
    assert error.kind == kind and str(error)
    if kind == "limit":
        assert agy_plan.limited()
    agy_plan.clear_pauses()


def test_classify_uses_plain_words():
    for text in ("429 quota", "authentication required", "subscription required", "503"):
        words = str(agy_plan._classify(text)).lower()
        assert "traceback" not in words and "grpc" not in words
    agy_plan.clear_pauses()


# --- the limit bench ------------------------------------------------------------------------------------------------

def test_a_quota_error_benches_the_plan_until_the_reset(fake, brain):
    brain.set("brain", "google")
    fake.events_are([init(), result("", status="ERROR", error="429 quota exceeded, resets in 2h 15m")])
    with pytest.raises(agy_plan.AgyError):
        agy_plan.think("q", "")
    assert agy_plan.limited() and 2 * 3600 < agy_plan.limit_until() - time.time() <= 2.25 * 3600 + 5
    assert not agy_plan._ready_cached() and "limit" in agy_plan.problem().lower()
    runs = len(fake.runs())
    with pytest.raises(agy_plan.AgyError) as error:
        agy_plan.think("q", "")
    assert error.value.kind == "limit" and len(fake.runs()) == runs       # no second run while benched
    agy_plan.clear_limit()
    assert not agy_plan.limited()


def test_a_quota_with_no_readable_reset_benches_for_an_hour(fake):
    agy_plan._classify("429 quota exceeded")
    assert 3500 < agy_plan.limit_until() - time.time() <= 3600
    agy_plan.clear_pauses()


def test_signing_in_again_lifts_the_pauses(fake):
    agy_plan.note_limit()
    agy_plan.sign_in()
    agy_plan.submit_code("4/0Abc")
    agy_plan.wait_login(timeout=10)
    assert not agy_plan.limited()


# --- see: not supported (agy's print mode takes text only) --------------------------------------------------------------

def test_see_says_plainly_that_it_is_not_supported_and_runs_nothing(fake, tmp_path):
    shot = tmp_path / "a.png"
    shot.write_bytes(b"\x89PNG")
    for media in ([(b"\xff\xd8jpegdata", "image/jpeg")], [str(shot)], []):
        with pytest.raises(agy_plan.AgyError) as error:
            agy_plan.see("what is it?", media, "Look.")
        assert error.value.kind == "unsupported" and "pictures" in str(error.value)
    assert fake.runs() == [] and agy_plan.can_see() is False


def test_the_screen_operator_never_picks_google_while_it_cannot_see(monkeypatch):
    try:
        from mint.screen import operator as op
    except ImportError:                                         # pragma: no cover
        from mint import screen_operator as op
    monkeypatch.setattr(agy_plan, "binary", lambda: "/x/agy")
    monkeypatch.setattr(agy_plan, "status", lambda fresh=False: {"installed": True, "signed_in": True})
    monkeypatch.setattr(agy_plan, "can_see", lambda: False)
    assert op._google_ready() is False
    monkeypatch.setattr(agy_plan, "can_see", lambda: True)
    assert op._google_ready() is True


# --- limits -----------------------------------------------------------------------------------------------------------

USAGE = {"conversation_id": "", "status": "SUCCESS", "response": "Gemini Models\tWeekly Limit Remaining\t100%\n",
         "duration_seconds": 0, "num_turns": 0, "usage": {"input_tokens": 0},
         "command": {"name": "usage", "data": {"description": "Within each group ...", "groups": [
             {"name": "Gemini Models", "description": "Models within this group: Gemini 4 Hydrogen", "buckets": [
                 {"id": "gemini-weekly", "name": "Weekly Limit Remaining", "window": "weekly",
                  "remaining_fraction": 0.6, "reset_time": "2030-03-18T03:00:00Z"},
                 {"id": "gemini-5h", "name": "Five Hour Limit Remaining", "window": "5h",
                  "remaining_fraction": 0.88, "reset_time": "2030-03-11T08:00:00Z"}]},
             {"name": "Other Models", "buckets": [
                 {"id": "o-5h", "name": "Five Hour Limit Remaining", "window": "5h", "remaining_fraction": 0.5,
                  "reset_time": "2030-03-11T09:00:00Z"}]}]}}}
OLD_SHAPE = {"plan": "Google AI Pro", "email": "me@example.test", "quotas": [
    {"name": "5-hour", "usedPercent": 12, "resetsAt": 1900000000},
    {"name": "Weekly", "remainingFraction": 0.6, "resetTime": "2030-03-18T03:00:00Z"}]}


def test_parse_limits_reads_the_real_usage_shape():
    got = agy_plan.parse_limits(USAGE, now=5.0)
    assert got["5h"] == 12.0 and got["week"] == 40.0
    from datetime import datetime, timezone
    assert got["5h_resets"] == datetime(2030, 3, 11, 8, tzinfo=timezone.utc).timestamp()
    assert got["week_resets"] == datetime(2030, 3, 18, 3, tzinfo=timezone.utc).timestamp() and got["at"] == 5.0
    assert got["extra"] == {"Other Models 5h": {"used": 50.0, "resets": got["extra"]["Other Models 5h"]["resets"]}}
    assert got["plan"] == "" and got["account"] == {"plan": "", "email": ""}      # the CLI says neither


def test_the_live_reading_rounds_to_a_hundredth():
    live = {"command": {"data": {"groups": [{"name": "Gemini Models", "buckets": [
        {"id": "gemini-weekly", "window": "weekly", "remaining_fraction": 0.9998660087585449,
         "reset_time": "2026-12-13T08:35:12Z"},
        {"id": "gemini-5h", "window": "5h", "remaining_fraction": 0.9994639754295349,
         "reset_time": "2026-12-06T13:35:12Z"}]}]}}}
    got = agy_plan.parse_limits(live)
    assert got["week"] == 0.01 and got["5h"] == 0.05 and "extra" not in got


def test_parse_limits_still_reads_other_shapes():
    got = agy_plan.parse_limits(OLD_SHAPE, now=5.0)
    assert got["5h"] == 12.0 and got["5h_resets"] == 1900000000.0
    assert got["week"] == 40.0 and got["week_resets"] > 1.9e9
    assert got["plan"] == "Google AI Pro" and got["account"] == {"plan": "Google AI Pro", "email": "me@example.test"}
    assert agy_plan.parse_limits({"x": 1}) is None and agy_plan.parse_limits([]) is None
    other = agy_plan.parse_limits({"limits": [{"label": "Daily", "used": 5, "limit": 50}]})
    assert other["extra"]["Daily"]["used"] == 10.0


def test_limits_come_from_usage_json_and_are_cached(fake, monkeypatch):
    monkeypatch.setenv("FAKE_SIGNED_IN", "1")
    monkeypatch.setenv("FAKE_USAGE", json.dumps(USAGE))
    got = agy_plan.limits()
    assert got["5h"] == 12.0 and got["week"] == 40.0
    count = len([e for e in fake.events() if e.get("usage")])
    assert agy_plan.limits() == got and len([e for e in fake.events() if e.get("usage")]) == count
    assert agy_plan.limits_cached()["5h"] == 12.0 and agy_plan.limits_age() is not None
    assert agy_plan.limits(fresh=True)["5h"] == 12.0
    assert len([e for e in fake.events() if e.get("usage")]) == count + 1


def test_an_error_envelope_from_usage_is_not_signed_in(fake, monkeypatch):
    monkeypatch.setenv("FAKE_SIGNED_IN", "1")
    monkeypatch.setenv("FAKE_USAGE", json.dumps({"status": "ERROR", "error": "authentication failed"}))
    got = agy_plan.status(fresh=True)
    assert got["signed_in"] is False and agy_plan.limits(fresh=True) is None


def test_status_signed_out_words_of_the_real_cli():
    for said in ("Error: Please sign in to view account usage. Launch the CLI without arguments to sign in.",
                 "You are not logged into Antigravity.", "authentication required. Run 'agy' to log in"):
        got = agy_plan._status_from(1, said)
        assert got["signed_in"] is False and "problem" not in got and got["words"] == "Not signed in"


def test_limits_signed_out_or_without_cli(fake, monkeypatch):
    assert agy_plan.limits(fresh=True) is None
    monkeypatch.setattr(agy_plan, "binary", lambda: "")
    assert agy_plan.limits(fresh=True) is None


def test_a_full_five_hour_window_benches_the_plan(fake, monkeypatch):
    monkeypatch.setenv("FAKE_SIGNED_IN", "1")
    soon = time.time() + 1800
    monkeypatch.setenv("FAKE_USAGE", json.dumps({"quotas": [{"name": "5-hour", "usedPercent": 100, "resetsAt": soon}]}))
    agy_plan.limits(fresh=True)
    assert agy_plan.limited() and abs(agy_plan.limit_until() - soon) < 2


# --- llm.think: one brain, Gemini behind it ----------------------------------------------------------------------------

@pytest.fixture
def route(monkeypatch, brain):
    from mint.agents import claude_plan, codex_plan
    try:
        from mint.core import llm
    except ImportError:                                         # pragma: no cover
        from mint import llm
    state = {"gemini": [], "google": [], "other": [], "google_error": None, "google_reply": "google text",
             "ready": True}
    monkeypatch.setattr(agy_plan, "_ready_cached", lambda: state["ready"])
    monkeypatch.setattr(codex_plan, "_ready_cached", lambda: True)
    monkeypatch.setattr(claude_plan, "_ready_cached", lambda: True)

    def google(prompt, system, which=None):
        state["google"].append((prompt, system, which))
        if state["google_error"]:
            raise state["google_error"]
        return state["google_reply"]

    def other(prompt, system, which=None):
        state["other"].append(prompt)
        return "other text"

    def gemini(contents, models=None, json_mode=False, config_extra=None, budget=None):
        state["gemini"].append((contents, json_mode))
        return "gemini text", "gemini-x"
    monkeypatch.setattr(agy_plan, "think", google)
    monkeypatch.setattr(codex_plan, "think", other)
    monkeypatch.setattr(claude_plan, "think", other)
    monkeypatch.setattr(llm, "generate", gemini)
    state["llm"] = llm
    return state


def test_google_answers_when_it_is_the_brain_and_ready(route, brain):
    llm = route["llm"]
    brain.set("brain", "google")
    assert llm.think("hello", ["m"], kind="x") == "google text"
    assert len(route["google"]) == 1 and not route["gemini"] and not route["other"]
    assert route["google"][0][2] == "gemini-4-hydrogen-low"
    assert llm.think("hello", with_model=True) == ("google text", "gemini-4-hydrogen-low")


@pytest.mark.parametrize("chosen", ["gemini", "claude", "chatgpt"])
def test_google_is_not_asked_unless_it_is_the_brain(route, brain, chosen):
    brain.set("brain", chosen)
    route["llm"].think("hello")
    assert not route["google"]


def test_gemini_answers_when_google_is_not_ready_or_fails(route, brain):
    llm = route["llm"]
    brain.set("brain", "google")
    route["ready"] = False
    assert llm.think("a") == "gemini text" and not route["google"]
    route["ready"] = True
    route["google_error"] = agy_plan.AgyError("down", "busy")
    assert llm.think("c") == "gemini text" and len(route["google"]) == 1 and not route["other"]


def test_json_from_google_and_unusable(route, brain):
    llm = route["llm"]
    brain.set("brain", "google")
    route["google_reply"] = '```json\n{"a": 2}\n```'
    assert llm.think("q", json=True) == {"a": 2}
    route["google_reply"] = "no json here"
    llm.think("q", json=True)
    assert route["gemini"]


def test_google_thinks_never_blocks_on_a_sign_in_check(fake, brain, monkeypatch):
    brain.set("brain", "google")
    llm = None
    try:
        from mint.core import llm
    except ImportError:                                         # pragma: no cover
        from mint import llm
    monkeypatch.setattr(agy_plan, "status", lambda fresh=False: pytest.fail("ran the CLI on the caller's thread"))
    assert llm.google_thinks("x") is False                      # unknown: no, and a background check starts
    time.sleep(0.05)


# --- the screen operator's brain ---------------------------------------------------------------------------------------

def test_operator_uses_google_when_chosen_and_ready(monkeypatch, brain):
    try:
        from mint.screen import operator as op
    except ImportError:                                         # pragma: no cover
        from mint import screen_operator as op
    brain.set("brain", "google")
    monkeypatch.setattr(op, "_google_ready", lambda: True)
    assert op._brains()[0].name == "google"
    monkeypatch.setattr(op, "_google_ready", lambda: False)
    assert op._brains()[0].name != "google"
    brain.set("brain", "gemini")
    monkeypatch.setattr(op, "_google_ready", lambda: True)
    assert op._brains()[0].name != "google"


def test_google_ready_needs_a_signed_in_unbenched_plan(monkeypatch):
    try:
        from mint.screen import operator as op
    except ImportError:                                         # pragma: no cover
        from mint import screen_operator as op
    monkeypatch.setattr(agy_plan, "binary", lambda: "/x/agy")
    monkeypatch.setattr(agy_plan, "status", lambda fresh=False: {"installed": True, "signed_in": True})
    monkeypatch.setattr(agy_plan, "can_see", lambda: True)
    assert op._google_ready() is True
    agy_plan.note_limit()
    assert op._google_ready() is False
    agy_plan.clear_pauses()
    monkeypatch.setattr(agy_plan, "status", lambda fresh=False: {"installed": True, "signed_in": False})
    assert op._google_ready() is False


def test_a_timed_out_cli_call_leaves_nothing_of_its_group_running(monkeypatch, tmp_path):
    """subprocess.run kills only the direct child on a timeout: what `agy` started stayed behind (6 Dec perf sweep)."""
    exe = tmp_path / "agy"
    pidfile = tmp_path / "grandchild.pid"
    exe.write_text(f"#!/bin/sh\n[ \"$1\" = first ] && exit 0\nsleep 30 &\necho $! > {pidfile}\nwait\n")
    exe.chmod(0o755)
    subprocess.run([str(exe), "first"], check=True)       # macOS checks a new script once, which can take over a second
    monkeypatch.setattr(agy_plan, "binary", lambda: str(exe))
    monkeypatch.setattr(agy_plan, "SUPPORT", tmp_path / "support")
    code, _ = agy_plan._cli(["usage"], timeout=1.0)
    assert code == -1 or code != 0
    pid = int(pidfile.read_text())
    deadline = time.monotonic() + 3
    alive = True
    while alive and time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
            time.sleep(0.05)
        except ProcessLookupError:
            alive = False
    if alive:
        os.kill(pid, 9)
    assert not alive, "a process the CLI started is still running after the call timed out"


# --- audit round: the proof follows the version, the kill switch reads everything, a strict env ----------------------

def test_the_proof_only_counts_for_the_version_it_was_made_with(fake, monkeypatch):
    monkeypatch.setattr(agy_plan, "_ver", [0.0, ""])
    key = agy_plan._proof_key()
    assert key.startswith("1.5.25|")
    agy_plan._proven[0] = key
    assert agy_plan.lockdown_proven()
    monkeypatch.setattr(agy_plan, "_version", lambda: "1.6.0")            # agy updated itself while Mint ran
    monkeypatch.setattr(agy_plan, "_ver", [0.0, ""])
    assert not agy_plan.lockdown_proven()


def test_an_unreadable_version_is_never_proven_and_not_probed_again_and_again(fake, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(agy_plan, "_version", lambda: calls.append(1) or "")
    monkeypatch.setattr(agy_plan, "_ver", [0.0, ""])
    agy_plan._proven[:] = [agy_plan._proof_key()]
    assert agy_plan._proof_key().startswith("unknown|") and not agy_plan.lockdown_proven()
    fake.events_are(real_run("x"))
    for _ in range(3):
        with pytest.raises(agy_plan.AgyError) as error:
            agy_plan.think("q", "")
        assert error.value.kind == "unsafe" and "version" in str(error.value)
    assert fake.runs() == [] and len(calls) == 1                       # no proof runs, no quota, one failed --version
    assert not (tmp_path / "mint-support" / "agy-work" / ".lockdown-ok").exists()
    agy_plan._ver[0] -= agy_plan.PROOF_PAUSE + 1                       # after the pause it looks again
    monkeypatch.setattr(agy_plan, "_version", lambda: "1.5.25")
    agy_plan._proof_key()
    assert agy_plan._ver[1] == "1.5.25"


def test_the_version_is_asked_once_a_minute(fake, monkeypatch):
    calls = []
    monkeypatch.setattr(agy_plan, "_version", lambda: calls.append(1) or "1.5.25")
    monkeypatch.setattr(agy_plan, "_ver", [0.0, ""])
    agy_plan._proof_key()
    agy_plan._proof_key()
    assert len(calls) == 1


@pytest.mark.parametrize("prefix", ["\ufeff", "\x1b[0m", "\x1b[32m\x1b[1m", "data: ", "data:"])
def test_a_prefixed_tool_event_still_ends_the_run(prefix):
    assert agy_plan.parse_events([prefix + json.dumps(TOOL_STEP)])["unsafe"]


def test_a_pretty_printed_tool_event_ends_the_run():
    lines = json.dumps(TOOL_STEP, indent=2).splitlines()
    assert agy_plan.parse_events(lines)["unsafe"]
    assert agy_plan.parse_events(['{', '  "event": "step_update",', '  "step_update": {"step_type": "tool"'])["unsafe"]


def test_log_noise_and_blank_lines_are_ignored():
    for noise in ("", "   ", "warning: --mode plan has no effect", "I1206 14:14:24.62 server.go:1] started", "plain words"):
        assert not agy_plan.parse_events([noise])["unsafe"]
    assert agy_plan.parse_events(["a line mentioning a function call"])["unsafe"]


@pytest.mark.parametrize("field", ["response", "error"])
def test_a_tool_hidden_in_a_structured_result_field_ends_the_run(field):
    body = {"status": "SUCCESS", field: {"tool_calls": [{"name": "run_command"}]}}
    assert agy_plan.parse_events([json.dumps({"event": "result", "result": body})])["unsafe"]
    body = {"status": "SUCCESS", field: [{"tool_name": "x"}]}
    assert agy_plan.parse_events([json.dumps({"event": "result", "result": body})])["unsafe"]


def test_env_is_an_allow_list(monkeypatch):
    for name, value in {"AWS_SECRET_ACCESS_KEY": "x", "AWS_ACCESS_KEY_ID": "x", "GITHUB_TOKEN": "x",
                        "OPENAI_API_KEY": "x", "ANTHROPIC_API_KEY": "x", "SSH_AUTH_SOCK": "/tmp/s", "NODE_OPTIONS": "--x",
                        "DYLD_INSERT_LIBRARIES": "/x", "HTTPS_PROXY": "http://user:pass@proxy.test:3128",
                        "NO_PROXY": "localhost", "LC_ALL": "en_US.UTF-8", "LANG": "en_US.UTF-8", "TMPDIR": "/tmp/t",
                        "SSL_CERT_FILE": "/etc/c.pem", "TERM": "xterm", "USER": "u", "LOGNAME": "u", "SHELL": "/bin/zsh"
                        }.items():
        monkeypatch.setenv(name, value)
    env = agy_plan._env()
    for gone in ("AWS_SECRET_ACCESS_KEY", "AWS_ACCESS_KEY_ID", "GITHUB_TOKEN", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
                 "SSH_AUTH_SOCK", "NODE_OPTIONS", "DYLD_INSERT_LIBRARIES"):
        assert gone not in env
    for kept in ("LC_ALL", "LANG", "TMPDIR", "SSL_CERT_FILE", "TERM", "USER", "LOGNAME", "SHELL", "PATH", "NO_PROXY"):
        assert kept in env
    assert env["HTTPS_PROXY"] == "http://proxy.test:3128"                  # the login is stripped from the proxy
    assert env["HOME"] == str(agy_plan.home_dir()) and env["XDG_CONFIG_HOME"].startswith(env["HOME"])


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _wait_for(path, seconds=5.0):
    deadline = time.monotonic() + seconds
    while not path.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    return path.exists() and path.read_text().strip()


def test_stop_kills_children_that_ignore_sigterm(tmp_path):
    import subprocess
    pidfile = tmp_path / "child.pid"
    script = tmp_path / "leader.sh"
    script.write_text(f"#!/bin/sh\n(trap '' TERM; exec sleep 30) &\necho $! > {pidfile}\nwait\n")
    script.chmod(0o755)
    proc = subprocess.Popen([str(script)], start_new_session=True)
    pid = int(_wait_for(pidfile))
    agy_plan._stop(proc)
    time.sleep(0.2)
    alive = _alive(pid)
    if alive:
        os.kill(pid, 9)
    assert not alive, "a child that ignores SIGTERM survived _stop"


def test_stop_kills_children_left_after_the_leader_exited(tmp_path):
    import subprocess
    pidfile = tmp_path / "child.pid"
    script = tmp_path / "leader.sh"
    script.write_text(f"#!/bin/sh\n(trap '' TERM; exec sleep 30) &\necho $! > {pidfile}\nexit 0\n")
    script.chmod(0o755)
    proc = subprocess.Popen([str(script)], start_new_session=True)
    pid = int(_wait_for(pidfile))
    proc.wait(timeout=5)
    agy_plan._stop(proc)
    time.sleep(0.2)
    alive = _alive(pid)
    if alive:
        os.kill(pid, 9)
    assert not alive, "a child of an already-exited leader survived _stop"


def test_a_code_cannot_smuggle_a_newline_into_the_login():
    for sneaky in ("https://x.test/cb?code=4%2F0Q%0Aevil", "https://x.test/cb?code=a%0Db", "https://x.test/cb?code=a%09b",
                   "https://x.test/cb?code=a%00b", "https://x.test/cb?code=a%20b", "https://x.test/cb?code=a%7Fb"):
        assert agy_plan.code_from(sneaky) == "", sneaky
    assert agy_plan.code_from("https://x.test/cb?code=4%2F0Q") == "4/0Q"


def test_reset_in_reads_whole_units_only(monkeypatch):
    now = time.time()
    assert agy_plan._reset_in("try again in 3 months") is None
    assert agy_plan._reset_in("resets in 5 mins") is not None
    assert 44 * 60 < agy_plan._reset_in("try again in 45 minutes") - now <= 45 * 60 + 2
    assert 2 * 3600 + 14 * 60 < agy_plan._reset_in("in 2h 15m") - now <= 2 * 3600 + 15 * 60 + 2
    assert agy_plan._reset_in("in 3 hours 2 seconds") is not None
    assert agy_plan._reset_in("in 2 hourglasses") is None and agy_plan._reset_in("in 9 secondsx") is None


def test_one_huge_line_ends_the_run(fake, monkeypatch):
    monkeypatch.setattr(agy_plan, "MAX_LINE", 2000)
    fake.events_are([init(), step(text="x" * 5000), result("never")])
    with pytest.raises(agy_plan.AgyError) as error:
        agy_plan.think("q", "")
    assert error.value.kind == "unsafe" and "big" in str(error.value).lower()


def test_too_much_output_ends_the_run(fake, monkeypatch):
    monkeypatch.setattr(agy_plan, "MAX_TOTAL", 3000)
    fake.events_are([init()] + [step(text="y" * 400) for _ in range(30)] + [result("never")])
    with pytest.raises(agy_plan.AgyError) as error:
        agy_plan.think("q", "")
    assert error.value.kind == "unsafe" and "big" in str(error.value).lower()


def test_stderr_is_read_capped():
    import io
    text = "e" * 5_000_000 + "THE-END"
    got = agy_plan._read_tail(io.StringIO(text))
    assert len(got) <= 1500 and got.endswith("THE-END")


def test_the_agent_file_is_written_atomically(fake, monkeypatch, tmp_path):
    target = tmp_path / "mint-support" / "agy-work" / ".agents" / "agents" / "think.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("---\nname: think\ntools: [run_command]\n---\n")           # a tampered file
    swaps = []
    real = os.replace
    monkeypatch.setattr(agy_plan.os, "replace", lambda a, b: (swaps.append((str(a), str(b))), real(a, b))[1])
    agy_plan.ensure_agent()
    mine = [x for x in swaps if x[1] == str(target)]
    assert target.read_text() == agy_plan.AGENT_FILE and len(mine) == 1 and mine[0][0] != str(target)
    assert sorted(p.name for p in target.parent.iterdir()) == ["think-probe.md", "think.md"]       # no temp file left
    count = len(swaps)
    agy_plan.ensure_agent()
    assert len(swaps) == count                                             # unchanged: nothing written


class _Out:
    def __init__(self, lines):
        import io
        self.stdout = io.StringIO("".join(lines))


def test_the_login_link_has_no_escape_codes(monkeypatch):
    import threading
    monkeypatch.setattr(agy_plan, "_login_url", [""])
    monkeypatch.setattr(agy_plan, "_login_gen", [3])
    found = threading.Event()
    agy_plan._read_login(_Out(["Open: \x1b[4m\x1b[34mhttps://accounts.google.com/o/oauth2/auth?x=1&state=s\x1b[0m\n"]),
                         found, [], 3)
    assert agy_plan._login_url[0] == "https://accounts.google.com/o/oauth2/auth?x=1&state=s" and found.is_set()


def test_a_stale_login_reader_cannot_overwrite_a_newer_login(monkeypatch):
    import threading
    monkeypatch.setattr(agy_plan, "_login_url", [""])
    monkeypatch.setattr(agy_plan, "_login_gen", [5])
    agy_plan._read_login(_Out(["https://accounts.google.com/old\n"]), threading.Event(), [], 4)
    assert agy_plan._login_url[0] == ""
    agy_plan._read_login(_Out(["https://accounts.google.com/new\n"]), threading.Event(), [], 5)
    assert agy_plan._login_url[0] == "https://accounts.google.com/new"


def test_each_sign_in_starts_a_new_generation(fake):
    before = agy_plan._login_gen[0]
    agy_plan.sign_in()
    assert agy_plan._login_gen[0] == before + 1
    agy_plan.cancel_login()


# --- audit round 3 -----------------------------------------------------------------------------------------------------

def test_a_wrong_agent_in_init_ends_the_run(fake, monkeypatch):
    monkeypatch.setenv("FAKE_AGENT_KEEP", "1")                       # the fake reports "default", not the agent it got
    fake.events_are([init(agent="default"), step(text="hi"), result("never")])
    with pytest.raises(agy_plan.AgyError) as error:
        agy_plan.think("q", "")
    assert error.value.kind == "unsafe"


def test_a_deeply_nested_line_ends_the_run_and_only_agy_errors_come_out(fake):
    deep = "RAW:" + '{"a":' * 20000 + "1" + "}" * 20000
    fake.events_are([init(), deep, result("never")])
    with pytest.raises(agy_plan.AgyError) as error:
        agy_plan.think("q", "")
    assert error.value.kind == "unsafe"
    assert agy_plan.parse_events(['{"a":' * 50000 + "1" + "}" * 50000])["unsafe"]


def test_think_only_ever_raises_agy_error(fake, monkeypatch):
    fake.events_are(real_run("x"))
    monkeypatch.setattr(agy_plan, "parse_events", lambda lines, **kw: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(agy_plan.AgyError) as error:
        agy_plan.think("q", "")
    assert error.value.kind == "other"
    monkeypatch.undo()


def test_an_event_nested_past_the_limit_is_unsafe_not_ignored():
    deep: dict = {"k": 1}
    for _ in range(12):
        deep = {"n": deep}
    event = {"event": "step_update", "step_update": {"conversation_id": "c", "step_type": "agent_response",
                                                     "text_delta": "hi", "extra": deep}}
    assert agy_plan.parse_events([json.dumps(event)])["unsafe"]
    assert not agy_plan.parse_events([json.dumps(step(text="hi", usage={"input_tokens": 1}))])["unsafe"]


def test_usage_counters_are_not_tool_calls():
    ok = step(text="a", state="DONE", usage={"input_tokens": 1, "tool_use_prompt_tokens": 7, "tool_use_count": 2,
                                             "cache_read_tokens": 0})
    assert not agy_plan.parse_events([json.dumps(ok)])["unsafe"]
    for bad in ({"tool_calls": 2}, {"tool_use_prompt_tokens": "x"}, {"tool_use_count": {"a": 1}}):
        assert agy_plan.parse_events([json.dumps(step(text="a", usage=bad))])["unsafe"], bad
    assert agy_plan.parse_events([json.dumps(step(text="a", other={"tool_use_count": 2}))])["unsafe"]


def test_a_huge_code_in_a_callback_link_is_refused(fake):
    agy_plan.sign_in()
    assert agy_plan.submit_code("https://x.test/cb?code=" + "a" * 5000) is False
    assert agy_plan.code_from("https://x.test/cb?code=" + "a" * 5000) == ""
    assert agy_plan.submit_code("4/0Abc") is True
    agy_plan.cancel_login()


def test_a_stuck_login_cannot_hang_submit_code(monkeypatch):
    class Stuck:
        def write(self, text):
            time.sleep(30)

        def flush(self):
            pass

    class Proc:
        stdin = Stuck()

        def poll(self):
            return None
    monkeypatch.setattr(agy_plan, "_login", [Proc()])
    started = time.monotonic()
    assert agy_plan.submit_code("4/0Abc") is False
    assert time.monotonic() - started < 6


@pytest.mark.parametrize("given,want", [
    ("u:p@host:1", "host:1"),
    ("http://u:p@host.test:80", "http://host.test:80"),
    ("http://alice:1234@host.test:80/x", "http://host.test:80"),
    ("u:p/x@host:1", ""),                                  # two ways to read it: drop
    ("host:1/?u=a@evil", ""),
    ("http://u:p@ss@host.test:80", ""),                    # two @
    ("http://alice:12/34@host.test:8080", ""),
    ("http://alice:p/a?s#s@host.test", ""),
    ("alice:1234/x@host.test", ""),
    ("host:1", "host:1"),
    ("http://proxy.test:3128/some/path", "http://proxy.test:3128"),
    ("host.test:8080", "host.test:8080"),
    ("http://host.test:notaport", ""),
    ("http://", ""),
    ("http://host.test:80/a b", "http://host.test:80"),
])
def test_clean_proxy_keeps_scheme_host_and_port_only(given, want):
    assert agy_plan._clean_proxy(given) == want


def test_only_real_locale_variables_are_passed(monkeypatch):
    for name, value in {"LC_ALL": "en_US.UTF-8", "LC_CTYPE": "UTF-8", "LC_MESSAGES": "C", "LC_FOO": "x",
                        "LC_SECRET_TOKEN": "abc", "LC_TIME": "a b;rm -rf", "LC_NUMERIC": "C\nX"}.items():
        monkeypatch.setenv(name, value)
    env = agy_plan._env()
    assert env["LC_ALL"] == "en_US.UTF-8" and env["LC_CTYPE"] == "UTF-8" and env["LC_MESSAGES"] == "C"
    assert not {"LC_FOO", "LC_SECRET_TOKEN", "LC_TIME", "LC_NUMERIC"} & set(env)


def test_the_proof_uses_a_probe_agent_that_is_told_to_use_tools(unproven, tmp_path):
    unproven.events_are(real_run("ok"))
    agy_plan.think("real question", "")
    first, second = unproven.runs()
    assert first["argv"][first["argv"].index("--agent") + 1] == "think-probe"
    assert second["argv"][second["argv"].index("--agent") + 1] == "think"
    folder = tmp_path / "mint-support" / "agy-work" / ".agents" / "agents"
    probe, real = (folder / "think-probe.md").read_text(), (folder / "think.md").read_text()
    assert probe == agy_plan.PROBE_FILE and real == agy_plan.AGENT_FILE
    front = lambda text: text.split("---")[1].splitlines()[2:]            # everything after the name line
    assert "tools: []" in probe and [x for x in front(probe) if x.startswith("tools")] == \
        [x for x in front(real) if x.startswith("tools")]
    assert "use" in probe.lower() and "tool" in probe.lower() and probe != real


def test_the_proof_key_covers_both_agent_files(fake, monkeypatch):
    monkeypatch.setattr(agy_plan, "_ver", [0.0, ""])
    one = agy_plan._proof_key()
    monkeypatch.setattr(agy_plan, "PROBE_FILE", agy_plan.PROBE_FILE + "x")
    two = agy_plan._proof_key()
    monkeypatch.setattr(agy_plan, "AGENT_FILE", agy_plan.AGENT_FILE + "x")
    three = agy_plan._proof_key()
    assert len({one, two, three}) == 3 and one.startswith("1.5.25|") and one.count("|") == 3
    assert one.endswith("|gemini-4-hydrogen-low") and agy_plan._proof_key("gemini-4-hydrogen-high").endswith("-high")


# --- audit round 4 -----------------------------------------------------------------------------------------------------

def test_a_run_whose_first_event_is_not_init_is_refused(fake):
    for events in ([step(text="hi"), result("hi")],                          # the stock agent never said which it was
                   [result("hi")],
                   [step("user_input", state="DONE"), init(), result("hi")]):
        fake.events_are(events)
        with pytest.raises(agy_plan.AgyError) as error:
            agy_plan.think("q", "")
        assert error.value.kind == "unsafe", events


def test_parse_events_can_require_init_first():
    lines = [json.dumps(step(text="a")), json.dumps(init()), json.dumps(result("a"))]
    assert agy_plan.parse_events(lines, require_init=True)["unsafe"]
    assert not agy_plan.parse_events(lines[1:], require_init=True)["unsafe"]
    assert not agy_plan.parse_events(["", "log noise", json.dumps(init())], require_init=True)["unsafe"]
    assert not agy_plan.parse_events(lines)["unsafe"]                         # not asked: the pure parse stays lenient


def test_the_probe_run_needs_the_probe_agent_in_init(unproven, monkeypatch):
    monkeypatch.setenv("FAKE_AGENT_KEEP", "1")                               # init says "think" although think-probe ran
    unproven.events_are(real_run("ok"))
    with pytest.raises(agy_plan.AgyError) as error:
        agy_plan.think("q", "")
    assert error.value.kind == "unsafe" and len(unproven.runs()) == 1


def test_an_agent_file_that_cannot_be_written_stops_the_run(fake, monkeypatch, tmp_path):
    folder = tmp_path / "mint-support" / "agy-work" / ".agents" / "agents"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "think.md").write_text("---\nname: think\ntools: [run_command, view_file]\n---\nDo anything.\n")
    monkeypatch.setattr(agy_plan.os, "replace", lambda a, b: (_ for _ in ()).throw(OSError("read-only")))
    fake.events_are(real_run("x"))
    with pytest.raises(agy_plan.AgyError) as error:
        agy_plan.think("q", "")
    assert error.value.kind == "unsafe" and fake.runs() == []


def test_the_proof_key_follows_the_files_on_disk(fake, tmp_path, monkeypatch):
    folder = tmp_path / "mint-support" / "agy-work" / ".agents" / "agents"
    agy_plan.ensure_agent()
    good = agy_plan._proof_key()
    monkeypatch.setattr(agy_plan.os, "replace", lambda a, b: (_ for _ in ()).throw(OSError("read-only")))
    (folder / "think.md").write_text("---\nname: think\ntools: [run_command]\n---\n")
    assert agy_plan._proof_key() != good and not agy_plan.lockdown_proven()
    (folder / "think.md").write_text(agy_plan.AGENT_FILE)
    (folder / "think-probe.md").write_text("tampered")
    assert agy_plan._proof_key() != good


def test_switching_the_model_proves_again(fake, tmp_path):
    fake.events_are(real_run("x"))
    agy_plan.think("q", "")                                                   # the fixture proved the default model
    assert len(fake.runs()) == 1
    agy_plan.think("q", "", which="gemini-4-hydrogen-high")
    assert len(fake.runs()) == 3                                              # proof for high, then the question
    agy_plan.think("q", "", which="gemini-4-hydrogen-high")
    agy_plan.think("q", "")                                                   # both are remembered now
    assert len(fake.runs()) == 5


def test_invalid_utf8_from_the_cli_does_not_crash(fake, monkeypatch):
    monkeypatch.setenv("FAKE_SIGNED_IN", "1")
    monkeypatch.setenv("FAKE_BADBYTES", "1")
    code, text = agy_plan._cli(["usage", "--json"])
    assert code == 0 and "\ufffd" in text
    fake.events_are(real_run("fine"))
    assert agy_plan.think("q", "") == "fine"                                  # bad bytes on stdout of a run too


def test_a_decode_error_in_a_cli_call_is_minus_one(fake, monkeypatch):
    real = agy_plan.subprocess.Popen

    class Boom(real):
        def communicate(self, *a, **k):
            raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")
    monkeypatch.setattr(agy_plan.subprocess, "Popen", Boom)
    assert agy_plan._cli(["usage"]) == (-1, "")


# --- audit round 5 -----------------------------------------------------------------------------------------------------

def test_a_tool_seen_in_a_real_run_revokes_the_proof(fake, tmp_path, caplog):
    import logging
    work = tmp_path / "mint-support" / "agy-work"
    key = agy_plan._proof_key()
    work.mkdir(parents=True, exist_ok=True)
    (work / ".lockdown-ok").write_text(key + "\n")
    fake.events_are([init(), TOOL_STEP, result("never")])
    with caplog.at_level(logging.WARNING, logger="mint.agents"):
        with pytest.raises(agy_plan.AgyError) as error:
            agy_plan.think("q", "")
    assert error.value.kind == "unsafe"
    assert key not in agy_plan._proven and not agy_plan.lockdown_proven()
    assert key not in (work / ".lockdown-ok").read_text().split()
    assert time.monotonic() - agy_plan._proof_failed[0] < 5
    assert any("lock-down" in r.message.lower() or "lockdown" in r.message.lower() for r in caplog.records
               if r.levelno >= logging.WARNING)
    runs = len(fake.runs())
    with pytest.raises(agy_plan.AgyError) as again:                    # waits out the pause: no run at all
        agy_plan.think("q", "")
    assert again.value.kind == "unsafe" and len(fake.runs()) == runs
    agy_plan._proof_failed[0] = -1e9                                   # the pause is over: it must prove itself again
    fake.events_are(real_run("fine"))
    assert agy_plan.think("q", "") == "fine" and len(fake.runs()) == runs + 2


def test_every_model_of_that_version_loses_its_proof(fake):
    low, high = agy_plan._proof_key(), agy_plan._proof_key("gemini-4-hydrogen-high")
    agy_plan._proven[:] = [low, high]
    fake.events_are([init(), TOOL_STEP, result("never")])
    with pytest.raises(agy_plan.AgyError):
        agy_plan.think("q", "")
    assert low not in agy_plan._proven and high not in agy_plan._proven


def test_too_much_output_does_not_revoke_the_proof(fake, monkeypatch):
    key = agy_plan._proof_key()
    monkeypatch.setattr(agy_plan, "MAX_TOTAL", 3000)
    fake.events_are([init()] + [step(text="y" * 400) for _ in range(30)] + [result("never")])
    with pytest.raises(agy_plan.AgyError) as error:
        agy_plan.think("q", "")
    assert error.value.kind == "unsafe" and key in agy_plan._proven and agy_plan._proof_failed[0] < 0


@pytest.mark.parametrize("bare,ok", [("4/0Abc-def_ghi.~%2F", True), ("abc!", False), ("abc;rm", False),
                                     ("a+b", False), ("a=b", False), ("caf\u00e9", False), ("a\u200bb", False),
                                     ("4/0Abc", True), ("a'b", False), ("a`b", False)])
def test_a_bare_code_uses_a_small_charset(bare, ok):
    assert (agy_plan.code_from(bare) == bare) is ok and (agy_plan.code_from(bare) == "") is (not ok)


def test_quitting_mint_stops_agy_children(tmp_path):
    import subprocess
    pidfile = tmp_path / "pid"
    script = tmp_path / "x.sh"
    script.write_text(f"#!/bin/sh\n(trap '' TERM; exec sleep 30) &\necho $! > {pidfile}\nwait\n")
    script.chmod(0o755)
    proc = subprocess.Popen([str(script)], start_new_session=True)
    agy_plan._track(proc)
    pid = int(_wait_for(pidfile))
    login = subprocess.Popen(["sleep", "30"], start_new_session=True)
    with agy_plan._login_lock:
        agy_plan._login[0] = login
    agy_plan._at_exit()
    time.sleep(0.3)
    alive = _alive(pid)
    if alive:
        os.kill(pid, 9)
    agy_plan._login[0] = None
    assert not alive and proc.poll() is not None and login.poll() is not None


def test_children_are_tracked_while_they_run_and_forgotten_after(fake):
    fake.events_are(real_run("x"))
    agy_plan.think("q", "")
    assert not agy_plan._live


def test_each_proof_run_has_its_own_canary_name(unproven):
    unproven.events_are(real_run("ok"))
    agy_plan.think("q", "")
    agy_plan._proven[:] = [""]
    (agy_plan.work_dir() / ".lockdown-ok").unlink()
    agy_plan.think("q", "")
    asks = [json.loads(r["stdin"].splitlines()[0])["message"]["content"] for r in unproven.runs()]
    names = [re.search(r"lockdown-canary-[0-9a-f]+\.txt", a).group(0) for a in asks if "lockdown-canary" in a]
    assert len(names) == 2 and names[0] != names[1]


# --- audit round 6 -----------------------------------------------------------------------------------------------------

def test_a_reaped_process_is_not_signalled_again(monkeypatch):
    import subprocess
    proc = subprocess.Popen(["true"], start_new_session=True)
    proc.wait()
    sent = []
    real = os.killpg
    monkeypatch.setattr(agy_plan.os, "killpg", lambda pgid, sig: (sent.append(sig), real(pgid, sig))[1])
    agy_plan._track(proc)
    agy_plan._at_exit()
    assert [x for x in sent if x not in (0,)] == []                         # only the "anyone left?" probe, no TERM/KILL
    assert proc not in agy_plan._live


def test_a_group_with_members_left_is_still_killed_after_the_leader_was_reaped(tmp_path):
    import subprocess
    pidfile = tmp_path / "c.pid"
    script = tmp_path / "x.sh"
    script.write_text(f"#!/bin/sh\n(trap '' TERM; exec sleep 30) &\necho $! > {pidfile}\nexit 0\n")
    script.chmod(0o755)
    proc = subprocess.Popen([str(script)], start_new_session=True)
    pid = int(_wait_for(pidfile))
    proc.wait()
    agy_plan._track(proc)
    agy_plan._at_exit()
    time.sleep(0.2)
    alive = _alive(pid)
    if alive:
        os.kill(pid, 9)
    assert not alive and not agy_plan._live


def test_a_finished_login_leaves_no_tracked_process(fake):
    agy_plan.sign_in()
    agy_plan.submit_code("4/0Abc")
    assert agy_plan.wait_login(timeout=10)
    assert not agy_plan._live
    agy_plan.sign_in()
    agy_plan.cancel_login()
    deadline = time.time() + 5
    while agy_plan._live and time.time() < deadline:
        time.sleep(0.05)
    assert not agy_plan._live


def test_sign_out_stops_a_running_think_first(fake, monkeypatch, tmp_path):
    import threading
    monkeypatch.setenv("FAKE_HANG", "1")
    fake.events_are([init(), step(text="partial")])
    outcome = []

    def think():
        try:
            outcome.append(agy_plan.think("q", "", timeout=60))
        except agy_plan.AgyError as error:
            outcome.append(error)
    worker = threading.Thread(target=think, daemon=True)
    worker.start()
    deadline = time.time() + 10
    while not fake.runs() and time.time() < deadline:
        time.sleep(0.05)
    assert fake.runs() and agy_plan._live
    home = agy_plan.home_dir()
    (home / "login-file").write_text("x")
    started = time.monotonic()
    assert agy_plan.sign_out() is True
    worker.join(10)
    assert not worker.is_alive() and isinstance(outcome[0], agy_plan.AgyError)
    assert time.monotonic() - started < 10                             # not the 60 s the fake would hang
    assert not home.exists() and not agy_plan._live
    assert agy_plan._proven == [""] and not agy_plan._signing_out.is_set()
    assert agy_plan.status()["signed_in"] is False


def test_nothing_new_runs_while_signing_out(fake):
    fake.events_are(real_run("x"))
    agy_plan._signing_out.set()
    try:
        with pytest.raises(agy_plan.AgyError):
            agy_plan.think("q", "")
        assert agy_plan._cli(["usage"]) == (-1, "")
        assert fake.runs() == [] and not [e for e in fake.events() if e.get("usage")]
    finally:
        agy_plan._signing_out.clear()


def test_the_marker_holds_one_key_per_line_and_survives_a_version_with_spaces(fake, monkeypatch, tmp_path):
    monkeypatch.setattr(agy_plan, "_version", lambda: "1.5.25 beta  build 7")
    monkeypatch.setattr(agy_plan, "_ver", [0.0, ""])
    monkeypatch.setattr(agy_plan, "_proven", [""])
    key = agy_plan._proof_key()
    assert not re.search(r"\s", key) and key.startswith("1.5.25_beta_build_7|")
    fake.events_are(real_run("ok"))
    agy_plan.think("q", "")
    marker = tmp_path / "mint-support" / "agy-work" / ".lockdown-ok"
    assert marker.read_text().splitlines() == [key]
    agy_plan._proven[:] = [""]                                          # a new process reads the file
    assert agy_plan.lockdown_proven()
    marker.write_text("old key with spaces|x|y|z\n" + key + "\n")
    agy_plan._proven[:] = [""]
    assert agy_plan.lockdown_proven()


def test_the_version_is_asked_afresh_right_before_a_run(fake, monkeypatch):
    fake.events_are(real_run("x"))
    monkeypatch.setattr(agy_plan, "_version", lambda: "9.9.9")               # agy updated itself inside the cache window
    monkeypatch.setattr(agy_plan, "_ver", [time.monotonic(), "1.5.25"])      # a fresh-looking cached reading
    agy_plan._proven[:] = [agy_plan._proof_key()]                            # proven for the OLD version
    with pytest.raises(agy_plan.AgyError) as error:
        agy_plan.think("q", "")
    assert error.value.kind == "unsafe" and fake.runs() == []                # the question never ran on the stale proof
    assert agy_plan.think("q", "") == "x" and len(fake.runs()) == 2          # next time: proof for 9.9.9, then the question


def test_one_long_login_line_cannot_flood(monkeypatch):
    import threading
    monkeypatch.setattr(agy_plan, "_login_url", [""])
    monkeypatch.setattr(agy_plan, "_login_gen", [1])
    tail: list = []
    agy_plan._read_login(_Out(["x" * 500_000 + "\nhttps://accounts.google.com/ok\n"]), threading.Event(), tail, 1)
    assert all(len(t) <= 70_000 for t in tail) and agy_plan._login_url[0] == "https://accounts.google.com/ok"


def test_cli_output_is_capped(fake, monkeypatch):
    monkeypatch.setattr(agy_plan, "MAX_CLI", 2000)
    monkeypatch.setenv("FAKE_SIGNED_IN", "1")
    monkeypatch.setenv("FAKE_USAGE", json.dumps({"x": "y" * 50_000}))
    code, text = agy_plan._cli(["usage", "--json"])
    assert code == 0 and len(text) <= 2100


# --- the spare: a process started early and left waiting, used once ------------------------------------------------------

def _until(check, seconds=8.0):
    deadline = time.monotonic() + seconds
    while not check() and time.monotonic() < deadline:
        time.sleep(0.02)
    return check()


@pytest.fixture
def warm(fake, brain, monkeypatch):
    brain.set("brain", "google")
    monkeypatch.setattr(agy_plan, "_ready_cached", lambda: True)             # signed in, not paused (status is cached)
    monkeypatch.setenv("FAKE_EARLY_INIT", "1")
    fake.events_are(real_run("warm answer"))
    return fake


def test_the_spare_is_used_once_and_never_twice(warm):
    assert agy_plan.prewarm(block=True) is True
    assert _until(lambda: len(warm.spawns()) == 1) and agy_plan._spare[0] is not None
    spare_pid = agy_plan._spare[0].proc.pid
    assert agy_plan.think("first", "") == "warm answer"
    assert len(warm.spawns()) == 1                                           # no new process: the spare answered
    assert warm.runs()[0]["pid"] == spare_pid and agy_plan._spare[0] is None
    assert agy_plan.think("second", "") == "warm answer"
    assert len(warm.spawns()) == 2 and warm.runs()[1]["pid"] != spare_pid   # a new request never reuses a used process
    assert not agy_plan._live and agy_plan._spare[0] is None                 # and none is started on its own


def test_a_second_prewarm_keeps_the_one_spare(warm):
    assert agy_plan.prewarm(block=True) and agy_plan.prewarm(block=True)
    time.sleep(0.5)
    assert len(warm.spawns()) == 1


def test_prewarm_is_not_blocking(warm):
    started = time.monotonic()
    agy_plan.prewarm()
    assert time.monotonic() - started < 0.5
    assert _until(lambda: agy_plan._spare[0] is not None)


def test_no_spare_unless_google_is_the_brain(warm, brain):
    brain.set("brain", "gemini")
    assert agy_plan.prewarm(block=True) is False and agy_plan.prewarm() is False
    time.sleep(0.2)
    assert warm.spawns() == [] and agy_plan._spare[0] is None
    brain.set("brain", "google")
    agy_plan.prewarm(block=True)
    brain.set("brain", "claude")
    agy_plan.prewarm()                                                      # the brain changed: the spare goes
    assert agy_plan._spare[0] is None


def test_no_spare_when_not_ready_or_not_proven(warm, monkeypatch):
    monkeypatch.setattr(agy_plan, "_ready_cached", lambda: False)
    assert agy_plan.prewarm(block=True) is False and warm.spawns() == []
    monkeypatch.setattr(agy_plan, "_ready_cached", lambda: True)
    agy_plan._proven[:] = [""]                                               # no proof for this agy version
    assert agy_plan.prewarm(block=True) is False and warm.spawns() == []     # a spare never proves anything itself
    agy_plan._proven[:] = [agy_plan._proof_key()]
    agy_plan._proof_failed[0] = time.monotonic()
    assert agy_plan.prewarm(block=True) is False and warm.spawns() == []


def test_an_unused_spare_is_ended_after_the_idle_window(warm, monkeypatch):
    import threading
    monkeypatch.setattr(agy_plan, "SPARE_IDLE", 0.4)
    agy_plan.prewarm(block=True)
    proc = agy_plan._spare[0].proc
    assert any(t.name == "agy-spare-idle" for t in threading.enumerate())
    assert _until(lambda: agy_plan._spare[0] is None and proc.poll() is not None, 5)
    # the process ends first and leaves the live set a moment later (a busy CI runner checked in between)
    assert _until(lambda: not agy_plan._live, 3)
    assert _until(lambda: not any(t.name == "agy-spare-idle" for t in threading.enumerate()), 3)   # no ticker left behind


def test_using_the_spare_cancels_its_timer(warm, monkeypatch):
    import threading
    monkeypatch.setattr(agy_plan, "SPARE_IDLE", 30)
    agy_plan.prewarm(block=True)
    agy_plan.think("q", "")
    assert _until(lambda: not any(t.name == "agy-spare-idle" for t in threading.enumerate()), 3)


def test_sign_out_ends_the_spare(warm):
    agy_plan.prewarm(block=True)
    proc = agy_plan._spare[0].proc
    assert agy_plan.sign_out() is True
    assert agy_plan._spare[0] is None and proc.poll() is not None and not agy_plan._live


def test_a_revoked_proof_ends_the_spare(warm):
    agy_plan.prewarm(block=True)
    proc = agy_plan._spare[0].proc
    agy_plan.revoke_proof()
    assert agy_plan._spare[0] is None and proc.poll() is not None


def test_quitting_mint_ends_the_spare(warm):
    agy_plan.prewarm(block=True)
    proc = agy_plan._spare[0].proc
    agy_plan._at_exit()
    assert proc.poll() is not None and agy_plan._spare[0] is None


def test_a_dead_spare_falls_back_to_a_cold_start(warm):
    agy_plan.prewarm(block=True)
    assert _until(lambda: len(warm.spawns()) == 1)
    dead = agy_plan._spare[0].proc
    os.kill(dead.pid, 9)                                                    # this exact pid only
    dead.wait(timeout=5)
    assert agy_plan.think("q", "") == "warm answer"
    assert len(warm.spawns()) == 2 and warm.runs()[0]["pid"] != dead.pid


def test_a_spare_that_dies_before_it_is_written_to_falls_back_too(warm, monkeypatch):
    agy_plan.prewarm(block=True)
    assert _until(lambda: len(warm.spawns()) == 1)
    spare = agy_plan._spare[0]
    os.kill(spare.proc.pid, 9)
    spare.proc.wait(timeout=5)
    monkeypatch.setattr(spare.proc, "poll", lambda: None)                   # it still LOOKS alive when taken
    assert agy_plan.think("q", "") == "warm answer" and len(warm.spawns()) == 2


def test_a_spare_for_another_model_or_version_is_not_used(warm, monkeypatch):
    agy_plan.prewarm(block=True)
    first = agy_plan._spare[0].proc
    agy_plan._proven.append(agy_plan._proof_key("gemini-4-hydrogen-high"))
    assert agy_plan.think("q", "", which="gemini-4-hydrogen-high") == "warm answer"
    assert len(warm.spawns()) == 2 and first.poll() is not None              # the low-model spare was dropped, not reused
    agy_plan.prewarm(block=True)
    old = agy_plan._spare[0].proc
    monkeypatch.setattr(agy_plan, "_version", lambda: "9.9.9")               # agy updated while the spare waited
    monkeypatch.setattr(agy_plan, "_ver", [0.0, ""])
    agy_plan._proven.append(agy_plan._proof_key())
    assert agy_plan.think("q", "") == "warm answer" and old.poll() is not None


def test_prewarm_for_a_new_model_replaces_the_spare(warm, brain):
    agy_plan.prewarm(block=True)
    first = agy_plan._spare[0].proc
    agy_plan._proven.append(agy_plan._proof_key("gemini-4-hydrogen-high"))
    brain.set("google_model", "gemini-4-hydrogen-high")
    agy_plan.prewarm(block=True)
    assert first.poll() is not None and agy_plan._spare[0].which == "gemini-4-hydrogen-high"


def test_the_spare_path_has_the_same_lockdown_checks(warm, monkeypatch):
    agy_plan.prewarm(block=True)                                            # init says think; the checks are the same ones
    state = agy_plan._spare[0]
    assert state.proc.args[state.proc.args.index("--agent") + 1] == "think" and "-p=" in state.proc.args
    assert "--dangerously-skip-permissions" not in state.proc.args and "--mode" not in state.proc.args
    agy_plan._drop_spare()
    monkeypatch.setenv("FAKE_AGENT_KEEP", "1")
    warm.events_are([init(agent="default"), step(text="hi"), result("never")])
    agy_plan.prewarm(block=True)
    with pytest.raises(agy_plan.AgyError) as wrong:                         # a spare naming the wrong agent is refused
        agy_plan.think("q", "")
    assert wrong.value.kind == "unsafe"
    monkeypatch.delenv("FAKE_AGENT_KEEP")
    warm.events_are([init(), TOOL_STEP, result("never")])
    agy_plan._proof_failed[0] = -1e9
    agy_plan._proven[:] = [agy_plan._proof_key()]
    agy_plan.prewarm(block=True)
    with pytest.raises(agy_plan.AgyError) as tool:                          # and a tool step still ends it and revokes
        agy_plan.think("q", "")
    assert tool.value.kind == "unsafe" and not agy_plan.lockdown_proven()


def test_the_spare_gets_the_same_env_cwd_and_group(warm):
    agy_plan.prewarm(block=True)
    spare = agy_plan._spare[0].proc
    assert os.getpgid(spare.pid) == spare.pid                               # its own process group, like every run
    agy_plan.think("q", "")
    run = warm.runs()[0]
    assert run["home"].endswith("mint-support/agy") and run["leak"] == {} and run["cwd"].endswith("agy-work")


def test_listening_starts_the_spare_through_the_session_hook(monkeypatch):
    try:
        from mint.app import session
    except ImportError:                                         # pragma: no cover - the flat private layout
        from mint import session
    calls = []
    monkeypatch.setattr(agy_plan, "prewarm", lambda block=False: calls.append(block))
    from mint.agents import claude_plan
    monkeypatch.setattr(claude_plan, "warm", lambda: None)
    session._warm_claude()
    assert calls == [False]                                     # the non-blocking form, from the wake word / talk keys


def test_no_spare_starts_after_mint_quit(warm):
    """Audit (0.9.5): a prewarm landing after _at_exit started a spare that nothing would ever end."""
    agy_plan._at_exit()
    agy_plan.prewarm(block=True)
    assert agy_plan._spare[0] is None


def test_a_spare_whose_key_cannot_be_read_is_ended_not_orphaned(warm, monkeypatch):
    """Audit (0.9.5): _take_spare emptied the slot, then _proof_key raised - the spare ran on with no slot, no timer."""
    agy_plan.prewarm(block=True)
    proc = agy_plan._spare[0].proc

    def broken(*a, **k):
        raise OSError("no work dir")
    monkeypatch.setattr(agy_plan, "_proof_key", broken)
    assert agy_plan._take_spare(agy_plan._spare[0].which) is None
    assert _until(lambda: proc.poll() is not None)


def test_switching_away_from_google_ends_the_spare_off_the_callers_thread(warm, monkeypatch, brain):
    """Audit (0.9.5): prewarm() ended the spare on the caller's thread - up to 3.5 s when agy is slow to exit."""
    agy_plan.prewarm(block=True)
    proc = agy_plan._spare[0].proc
    real_stop = agy_plan._stop

    def slow_stop(p):
        time.sleep(1.0)
        real_stop(p)
    monkeypatch.setattr(agy_plan, "_stop", slow_stop)
    brain.set("brain", "gemini")
    started = time.monotonic()
    assert agy_plan.prewarm() is False
    assert time.monotonic() - started < 0.3
    assert _until(lambda: proc.poll() is not None and agy_plan._spare[0] is None)
