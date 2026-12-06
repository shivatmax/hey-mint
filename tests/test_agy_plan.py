"""The Google AI Pro plan brain (agents/agy_plan.py): the Antigravity CLI on the user's own Google AI Pro plan, next to
the Claude and ChatGPT brains. Everything runs against a fake `agy` that records what it was given - the real CLI is
never started (conftest keeps it away) and nothing touches ~/.gemini or the real Mint folder."""

import json
import os
import sys
import textwrap
import time

import pytest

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
    if argv[:1] == ["usage"]:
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
        stdin = sys.stdin.read()
        note(run=True, argv=argv, stdin=stdin, home=os.environ["HOME"], cwd=os.getcwd(), leak=leak,
             agent_file=open(".agents/agents/think.md").read() if os.path.exists(".agents/agents/think.md") else None)
        for line in json.loads(os.environ.get("FAKE_EVENTS") or "[]"):
            if isinstance(line, str) and line.startswith("SLEEP:"):
                time.sleep(float(line[6:])); continue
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
    monkeypatch.setattr(agy_plan, "_open_url", lambda url: opened.append(url))
    opened.clear()

    class Fake:
        path = exe

        def events(self):
            return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

        def runs(self):
            return [e for e in self.events() if e.get("run")]

        def events_are(self, events):
            monkeypatch.setenv("FAKE_EVENTS", json.dumps(events))
    return Fake()


opened: list = []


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
    return {"event": "result", "result": {"conversation_id": "c", "status": status, "response": text, "error": error,
                                          "num_turns": 1, "finished_reason": "stop",
                                          "usage": usage or {"input_tokens": 120, "output_tokens": 30,
                                                             "thinking_tokens": 5, "total_tokens": 155}}}


def test_think_runs_text_only_with_the_prompt_on_stdin(fake, tmp_path, brain):
    fake.events_are([result("{\"ok\": true, \"sum\": 5}")])
    text = agy_plan.think("-p --dangerously-skip-permissions please", "Be brief.")
    assert text == "{\"ok\": true, \"sum\": 5}"
    run = fake.runs()[0]
    argv = run["argv"]
    assert "--dangerously-skip-permissions" not in argv and "--yolo" not in argv
    assert argv[argv.index("--agent") + 1] == "think" and argv[argv.index("--mode") + 1] == "plan"
    assert "--disable-slash-commands" in argv and argv[argv.index("--model") + 1] == "gemini-4-hydrogen-low"
    assert argv[argv.index("--output-format") + 1] == "stream-json" and argv[argv.index("--input-format") + 1] == "stream-json"
    assert argv[-1] == "-p="                                   # the empty value: the prompt comes on stdin
    message = json.loads(run["stdin"].splitlines()[0])
    assert message["message"]["role"] == "user"
    assert "-p --dangerously-skip-permissions please" in message["message"]["content"]
    assert "Be brief." in message["message"]["content"]
    assert not any("please" in a for a in argv)                # never on the command line (size, and "-" starts)
    assert run["home"] == str(tmp_path / "mint-support" / "agy") and run["leak"] == {}
    assert run["cwd"].endswith("agy-work")
    assert "tools: []" in run["agent_file"]                    # found in the folder it runs in
    assert (tmp_path / "mint-support" / "agy-work" / ".agents" / "agents" / "think.md").read_text() == agy_plan.AGENT_FILE


def test_the_agent_file_has_no_tools():
    assert "tools: []" in agy_plan.AGENT_FILE and agy_plan.AGENT_FILE.startswith("---\nname: think\n")


def test_run_args_never_skip_permissions():
    args = agy_plan.run_args("/x/agy", "gemini-4-hydrogen-high")
    assert not [a for a in args if "dangerous" in a or "yolo" in a or "auto" == a or "accept-edits" in a]
    assert args[args.index("--mode") + 1] == "plan"


@pytest.mark.parametrize("event", [
    {"event": "tool_call", "name": "view_file", "args": {"path": "~/.ssh/id_rsa"}},
    {"event": "step", "step": {"type": "run_command", "command": "cat ~/.ssh/id_rsa"}},
    {"event": "something_new_in_a_later_version"},
    {"event": "text", "text": "hi", "toolCall": {"name": "x"}},
    {"type": "function_call", "name": "x"},
    {"event": "assistant", "message": {"content": [{"type": "tool_use", "name": "bash"}]}},
])
def test_any_tool_event_ends_the_run(fake, event):
    fake.events_are([event, result("never")])
    with pytest.raises(agy_plan.AgyError) as error:
        agy_plan.think("read my keys", "")
    assert error.value.kind == "unsafe"


def test_plain_text_and_thinking_events_are_fine(fake):
    fake.events_are([{"event": "init"}, {"event": "thinking", "text": "hmm"}, {"event": "text", "text": "par"},
                     {"event": "text_delta", "delta": "tial"}, result("final")])
    assert agy_plan.think("q", "") == "final"


def test_streamed_text_is_the_answer_when_the_result_has_none(fake):
    fake.events_are([{"event": "text", "text": "he"}, {"event": "text", "text": "llo"}, result("")])
    assert agy_plan.think("q", "") == "hello"


def test_parse_events_is_pure():
    lines = [json.dumps(result("a")), "not json", "", json.dumps({"event": "text", "text": "b"})]
    state = agy_plan.parse_events(lines)
    assert state["done"] and state["text"] == "a" and not state["unsafe"]
    assert agy_plan.parse_events([json.dumps({"event": "run_command"})])["unsafe"] == "run_command"


def test_think_counts_usage(fake, monkeypatch):
    try:
        from mint.core import usage
    except ImportError:                                         # pragma: no cover
        from mint import usage
    seen = []
    monkeypatch.setattr(usage, "record", lambda *a, **k: seen.append(a))
    fake.events_are([result("x")])
    agy_plan.think("q", "")
    assert seen == [("gemini-4-hydrogen-low", 120, 30, 5)]


def test_a_failed_turn_is_classified(fake):
    fake.events_are([result("", status="ERROR", error="authentication failed or timed out")])
    with pytest.raises(agy_plan.AgyError) as error:
        agy_plan.think("q", "")
    assert error.value.kind == "auth" and agy_plan.auth_paused()
    agy_plan.clear_pauses()


def test_think_times_out_and_stops_the_cli(fake, monkeypatch):
    monkeypatch.setenv("FAKE_HANG", "1")
    fake.events_are([{"event": "text", "text": "x"}])
    with pytest.raises(agy_plan.AgyError) as error:
        agy_plan.think("q", "", timeout=1.0)
    assert error.value.kind == "timeout"


def test_nothing_runs_without_the_cli(monkeypatch):
    with pytest.raises(agy_plan.AgyError) as error:
        agy_plan.think("q", "")
    assert error.value.kind == "missing"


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
    fake.events_are([result("", status="ERROR", error="429 quota exceeded, resets in 2h 15m")])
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


# --- see ---------------------------------------------------------------------------------------------------------------

def test_see_attaches_the_picture_to_the_message_and_nothing_else(fake):
    fake.events_are([result("a red box")])
    assert agy_plan.see("what is it?", [(b"\xff\xd8jpegdata", "image/jpeg")], "Look.") == "a red box"
    run = fake.runs()[0]
    content = json.loads(run["stdin"].splitlines()[0])["message"]["content"]
    assert content[0]["type"] == "text" and "what is it?" in content[0]["text"]
    assert content[1]["type"] == "image" and content[1]["source"]["media_type"] == "image/jpeg"
    assert "--add-dir" not in run["argv"] and "--dangerously-skip-permissions" not in run["argv"]


def test_see_reads_paths_and_refuses_other_kinds(fake, tmp_path):
    shot = tmp_path / "a.png"
    shot.write_bytes(b"\x89PNG")
    fake.events_are([result("ok")])
    assert agy_plan.see("q", [str(shot)], "") == "ok"
    doc = tmp_path / "a.pdf"
    doc.write_bytes(b"%PDF")
    with pytest.raises(agy_plan.AgyError):
        agy_plan.see("q", [str(doc)], "")
    with pytest.raises(agy_plan.AgyError):
        agy_plan.see("q", [str(tmp_path / "missing.png")], "")


def test_see_takes_sounds(fake, tmp_path):
    clip = tmp_path / "a.wav"
    clip.write_bytes(b"RIFF")
    fake.events_are([result("heard")])
    assert agy_plan.see("what was said?", [str(clip)], "") == "heard"
    assert json.loads(fake.runs()[0]["stdin"].splitlines()[0])["message"]["content"][1]["source"]["media_type"] == "audio/wav"


# --- limits -----------------------------------------------------------------------------------------------------------

USAGE = {"plan": "Google AI Pro", "email": "me@example.test", "quotas": [
    {"name": "5-hour", "usedPercent": 12, "resetsAt": 1900000000},
    {"name": "Weekly", "remainingFraction": 0.6, "resetTime": "2030-03-18T03:00:00Z"}]}


def test_parse_limits_reads_both_windows():
    got = agy_plan.parse_limits(USAGE, now=5.0)
    assert got["5h"] == 12.0 and got["5h_resets"] == 1900000000.0
    assert got["week"] == 40.0 and got["week_resets"] > 1.9e9
    assert got["plan"] == "Google AI Pro" and got["account"] == {"plan": "Google AI Pro", "email": "me@example.test"}
    assert got["at"] == 5.0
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
    exe.write_text(f"#!/bin/sh\nsleep 30 &\necho $! > {pidfile}\nwait\n")
    exe.chmod(0o755)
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
