# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What the Agent MCP server (`python -m mint.tools.agent_mcp`) costs while a Claude Code session has it open (Dec 2026).

One copy runs per open Claude Code session and sits there all day. Measured live: 52-57 MB (a bare import is 22 MB) and
1.5 CPU-minutes in 17 hours. The causes, each pinned here:
  - its watcher thread woke every 0.6 s (while any agent wrote) or 4 s to look at the logs, with no tool called;
  - that thread pulled in AppKit / Quartz / PyObjC (powerstate, the change hook): ~75 MB the server never uses;
  - it read each log in one piece (up to 8 MB per line) and kept the history file's records in memory;
  - every copy re-recorded each finished request it replayed from the logs (67 of 177 records were duplicates).
It answers from the logs when a tool is called, on the calling thread, and does nothing in between."""
import io
import json
import os
import subprocess
import sys
import textwrap
import time

import pytest

try:
    from mint.tools import agent_checks, agent_history, agent_mcp, agent_watch
    MODULE = "mint.tools.agent_mcp"
except ImportError:
    from mint import agent_checks, agent_history, agent_mcp, agent_watch
    MODULE = "mint.agent_mcp"

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(sys.modules["mint"].__file__)))   # the folder holding mint/

PASS = "============ 3 passed in 0.02s ============"
FAIL = ("FAILED test_calc.py::test_add - assert 1 == 2\n============ 1 failed, 2 passed in 0.03s ============")


def _stamp(offset=0.0):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() + offset)) + ".000Z"


def _row(d):
    return json.dumps({"sessionId": "s1", "cwd": "/repo", "timestamp": _stamp(), **d})


def _prompt(text):
    return _row({"type": "user", "message": {"role": "user", "content": text}})


def _bash(n, cmd, out, code=0):
    use = _row({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"t{n}", "name": "Bash",
                                                              "input": {"command": cmd}}], "stop_reason": "tool_use"}})
    res = _row({"type": "user", "toolUseResult": {"stdout": out, "stderr": "", "interrupted": False},
                "message": {"content": [{"type": "tool_result", "tool_use_id": f"t{n}",
                                         "content": (f"Exit code {code}\n" if code else "") + out,
                                         "is_error": bool(code)}]}})
    return [use, res]


def _edit(n, path):
    use = _row({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"e{n}", "name": "Edit",
                                                              "input": {"file_path": path, "old_string": "a = 1",
                                                                        "new_string": "a = 2"}}],
                                                 "stop_reason": "tool_use"}})
    res = _row({"type": "user", "toolUseResult": {"filePath": path, "structuredPatch": [
        {"oldStart": 1, "newStart": 1, "lines": ["-a = 1", "+a = 2"]}]},
        "message": {"content": [{"type": "tool_result", "tool_use_id": f"e{n}", "content": "ok"}]}})
    return [use, res]


def _write(path, rows, mode="w"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode) as fh:
        fh.write("\n".join(rows) + "\n")


@pytest.fixture
def home(tmp_path):
    """A made-up HOME with one Claude Code session in /repo that changed a file and ran its tests (passing)."""
    log = tmp_path / ".claude" / "projects" / "-repo" / "s1.jsonl"
    _write(str(log), [_prompt("fix add")] + _edit(1, "/repo/calc.py") + _bash(1, "pytest -q", PASS))
    return tmp_path, str(log)


# --- the whole server, in a fresh interpreter: what it loads and what it leaves running -----------------------------

CHILD = textwrap.dedent('''
    import io, json, os, sys, threading
    try:
        from mint.tools import agent_mcp
    except ImportError:
        from mint import agent_mcp
    log, extra = sys.argv[1], json.loads(sys.argv[2])

    def requests():
        call = lambda i, n: json.dumps({"jsonrpc": "2.0", "id": i, "method": "tools/call",
                                        "params": {"name": n, "arguments": {}}})
        yield json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        yield json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        yield call(3, "agents_now")
        yield call(4, "check_my_work")
        with open(log, "a") as fh:                       # the agent works on, between two calls
            fh.write("\\n".join(extra) + "\\n")
        yield call(5, "check_my_work")
        yield call(6, "today")

    out = io.StringIO()
    agent_mcp.serve(requests(), out)
    replies = {r["id"]: r for r in map(json.loads, out.getvalue().splitlines())}
    heavy = [m for m in ("objc", "AppKit", "Foundation", "Quartz", "PyObjCTools", "CoreFoundation")
             if m in sys.modules]
    print(json.dumps({"text": {i: r["result"]["content"][0]["text"] for i, r in replies.items() if i > 2},
                      "heavy": heavy, "threads": [t.name for t in threading.enumerate()]}))
''')


def _serve(home_dir, log, extra):
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH",)}
    env.update(HOME=str(home_dir), PYTHONPATH=os.pathsep.join(filter(None, [ROOT, os.environ.get("PYTHONPATH", "")])),
               PATH="/usr/bin:/bin")
    out = subprocess.run([sys.executable, "-c", CHILD, log, json.dumps(extra)], capture_output=True, text=True,
                         env=env, cwd=str(home_dir), timeout=60)
    assert out.returncode == 0, out.stderr[-1500:]
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_the_server_leaves_no_thread_running_and_loads_no_appkit(home):
    tmp, log = home
    got = _serve(tmp, log, _bash(2, "pytest -q", FAIL, code=1))
    assert got["threads"] == ["MainThread"], got["threads"]       # nothing wakes between tool calls
    assert got["heavy"] == [], got["heavy"]                       # ~75 MB of PyObjC the server never uses
    assert "Claude Code in repo" in got["text"]["3"]


def test_a_later_call_sees_what_the_agent_wrote_in_between(home):
    tmp, log = home
    got = _serve(tmp, log, _edit(2, "/repo/calc.py") + _bash(2, "pytest -q", FAIL, code=1))
    assert "Looks ready" in got["text"]["4"] or "passed" in got["text"]["4"]
    assert "failed" in got["text"]["5"] and "Not done yet" in got["text"]["5"]


# --- the watcher without a thread ----------------------------------------------------------------------------------

@pytest.fixture
def one_shot(monkeypatch, tmp_path):
    """A Watcher on a made-up ~/.claude, asked for one look at a time."""
    monkeypatch.setattr(agent_watch, "CLAUDE_DIR", str(tmp_path / ".claude" / "projects"))
    monkeypatch.setattr(agent_watch, "CODEX_DIR", str(tmp_path / ".codex" / "sessions"))
    monkeypatch.setattr(agent_history, "PATH", str(tmp_path / "agent-history.json"))
    monkeypatch.setattr(agent_history, "_items", None)
    monkeypatch.setattr(agent_history, "_unsaved", False)

    def no_pgrep():
        raise AssertionError("a one-shot look must not run pgrep")
    monkeypatch.setattr(agent_watch, "_agent_processes", no_pgrep)
    return tmp_path


def _first(w):
    return w._sessions["claude:s1"]


def test_step_looks_once_on_the_calling_thread(one_shot):
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    _write(str(log), [_prompt("fix add")] + _bash(1, "pytest -q", PASS))
    w = agent_watch.Watcher(record_history=False)
    w.step()
    assert w._thread is None and _first(w).tests["state"] == "passed"
    _write(str(log), _bash(2, "pytest -q", FAIL, code=1), mode="a")
    w.step()                                                       # only what is new is read
    assert _first(w).tests["state"] == "failed"
    assert w._thread is None


def test_a_line_over_the_limit_is_never_parsed(one_shot, monkeypatch):
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    huge = _row({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "x",
                                                          "content": "A" * 2_000_000}]}})
    _write(str(log), [_prompt("fix add"), huge] + _bash(1, "pytest -q", PASS))
    sizes = []
    real = json.loads
    monkeypatch.setattr(json, "loads", lambda s, *a, **k: sizes.append(len(s)) or real(s, *a, **k))
    w = agent_watch.Watcher(record_history=False, max_line=400_000)
    w.step()
    assert sizes and max(sizes) <= 400_000
    assert _first(w).tests["state"] == "passed"                    # the lines around it still read


def test_a_log_is_read_in_small_pieces(one_shot, monkeypatch):
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    rows = [_prompt("fix add")] + [_row({"type": "assistant", "message": {"content": [
        {"type": "text", "text": f"thinking {i} " + "x" * 300}]}}) for i in range(14_000)] + _bash(1, "pytest -q", PASS)
    _write(str(log), rows)
    assert os.path.getsize(log) > agent_watch.FIRST_READ
    spy = _ReadSpy(monkeypatch)
    reads = spy.reads
    w = agent_watch.Watcher(record_history=False)
    w.step()
    assert sum(reads) >= agent_watch.FIRST_READ - 1000 and max(reads) <= agent_watch.CHUNK
    assert _first(w).tests["state"] == "passed"                    # a line cut by a chunk edge is still whole


class _ReadSpy:
    """Wraps open() in agent_watch: records the size of every read."""
    def __init__(self, monkeypatch):
        self.reads = []
        real_open = open
        spy = self

        class Spy:
            def __init__(self, fh):
                self.fh = fh

            def read(self, n=-1):
                data = self.fh.read(n)
                spy.reads.append(len(data))
                return data

            def __getattr__(self, name):
                return getattr(self.fh, name)

            def __enter__(self):
                self.fh.__enter__()
                return self

            def __exit__(self, *a):
                return self.fh.__exit__(*a)

        monkeypatch.setattr(agent_watch, "open", lambda p, *a, **k: Spy(real_open(p, *a, **k)), raising=False)


def _filler(n):
    return [_row({"type": "assistant", "message": {"content": [{"type": "text", "text": "y" * 500}]}})
            for _ in range(n)]


def test_a_very_long_gap_reads_only_the_end(one_shot, monkeypatch):
    monkeypatch.setattr(agent_watch, "MAX_GAP", 1_000_000)
    monkeypatch.setattr(agent_watch, "FIRST_READ", 500_000)
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    _write(str(log), [_prompt("fix add")] + _bash(1, "pytest -q", PASS))
    w = agent_watch.Watcher(record_history=False)
    w.step()
    _write(str(log), _filler(5_000) + _bash(2, "pytest -q", FAIL, code=1), mode="a")      # ~2.5 MB while nobody asked
    spy = _ReadSpy(monkeypatch)
    w.step()
    assert sum(spy.reads) <= agent_watch.FIRST_READ + agent_watch.CHUNK
    assert _first(w).tests["state"] == "failed"


def test_a_gap_is_read_whole_so_no_request_in_it_is_lost(one_shot):
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    _write(str(log), [_prompt("first")] + _bash(1, "pytest -q", PASS))
    w = agent_watch.Watcher(record_history=False)
    w.step()
    middle = [_prompt("second")] + _filler(8_000) + _bash(2, "pytest -q", PASS)       # > FIRST_READ of log in between
    _write(str(log), middle + _filler(8_000) + [_prompt("third")], mode="a")
    w.step()
    assert agent_watch.MAX_GAP > agent_watch.FIRST_READ
    assert _first(w).prompt == "third" and _first(w).runs == 2          # "second"'s test run was read too


def test_test_output_too_long_to_read_is_never_a_pass(one_shot, monkeypatch):
    """A pytest -v of thousands of tests is one long log line: skipped unread, it must not read as "ready"."""
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    out = "\n".join(f"test_x.py::test_{i} PASSED" for i in range(20_000)) + "\n" + FAIL
    _write(str(log), [_prompt("fix add")] + _edit(1, "/repo/calc.py") + _bash(1, "pytest -v", out, code=1))
    w = agent_watch.Watcher(record_history=False, max_line=400_000)
    w.step()
    s = _first(w)
    assert s.tests["state"] != "running"
    assert agent_checks.test_state(s) == "unclear"                 # never a pass, never "running" for ever
    monkeypatch.setattr(agent_mcp, "_watcher", w)
    monkeypatch.setattr(agent_mcp, "_trim", lambda: None)
    assert "Looks ready" not in _tool_text("check_my_work")


def test_after_a_skipped_gap_an_older_pass_does_not_stand_in(one_shot, monkeypatch):
    monkeypatch.setattr(agent_watch, "MAX_GAP", 1_000_000)
    monkeypatch.setattr(agent_watch, "FIRST_READ", 500_000)
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    _write(str(log), [_prompt("fix add")] + _edit(1, "/repo/calc.py") + _bash(1, "pytest -q", PASS))
    w = agent_watch.Watcher(record_history=False)
    w.step()
    assert _first(w).tests["state"] == "passed"
    _write(str(log), _edit(2, "/repo/calc.py") + _bash(2, "pytest -q", FAIL, code=1) + _filler(5_000), mode="a")
    w.step()                                                       # the failing run is in the part never read
    assert _first(w).tests is None                                 # unknown, not "passed"


def test_a_session_written_during_a_gap_and_quiet_since_is_still_read(one_shot):
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    finish = _row({"type": "assistant", "message": {"content": [{"type": "text", "text": "done"}],
                                                    "stop_reason": "end_turn"}})
    _write(str(log), [_prompt("first")] + _bash(1, "pytest -q", PASS) + [finish])        # idle: not "busy"
    w = agent_watch.Watcher(record_history=False)
    w.step()
    _write(str(log), [_prompt("second")] + _bash(2, "pytest -q", FAIL, code=1), mode="a")
    old = time.time() - 40 * 60                                           # written 40 min ago, nobody asked since
    os.utime(log, (old, old))
    w.step()
    assert _first(w).prompt == "second" and _first(w).tests["state"] == "failed"


def test_requests_finished_before_the_call_still_reach_the_history(one_shot):
    """The server only looks when a tool is called, so a request is always older than 30 s by then."""
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    done = lambda text: _row({"type": "assistant", "message": {"content": [{"type": "text", "text": text}],
                                                                "stop_reason": "end_turn"}})
    _write(str(log), [_prompt("fix add")] + _bash(1, "pytest -q", PASS) + [done("All done.")])
    rows = [json.loads(x) for x in open(log).read().splitlines()]
    for r in rows:
        r["timestamp"] = _stamp(-300)
    open(log, "w").write("\n".join(json.dumps(r) for r in rows) + "\n")
    w = agent_watch.Watcher(max_line=400_000, record_replayed=True)
    w.step()
    agent_history.flush()
    got = agent_history.items()
    assert len(got) == 1 and got[0]["prompt"] == "fix add" and got[0]["tests"]["state"] == "passed"
    w2 = agent_watch.Watcher(max_line=400_000, record_replayed=True)         # another copy reads the same log
    w2.step()
    agent_history.flush()
    assert len(agent_history.items()) == 1


def test_the_app_does_not_record_what_it_only_replays_at_start(one_shot):
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    rows = [_prompt("fix add")] + _bash(1, "pytest -q", PASS) + [_row({"type": "assistant", "message": {
        "content": [{"type": "text", "text": "done"}], "stop_reason": "end_turn"}})]
    parsed = [json.loads(x) for x in rows]
    for r in parsed:
        r["timestamp"] = _stamp(-300)
    _write(str(log), [json.dumps(r) for r in parsed])
    agent_watch.Watcher().step()
    agent_history.flush()
    assert agent_history.items() == []


# --- the history: no copies, nothing kept after a call -----------------------------------------------------------------

def _finished(key="claude:s1", started=100.0, state="done"):
    s = agent_watch.Session(key=key, app="claude", id=key.split(":")[1], cwd="/repo", state=state, prompt="fix add",
                            turn_started=started, turn_steps=2)
    return s


def test_a_request_replayed_from_the_log_is_recorded_once(monkeypatch, tmp_path):
    monkeypatch.setattr(agent_history, "PATH", str(tmp_path / "h.json"))
    monkeypatch.setattr(agent_history, "_items", None)
    now = time.time()
    agent_history.record(_finished(started=100.0), now - 300)
    agent_history.record(_finished(started=200.0), now - 200)
    agent_history.record(_finished(started=100.0), now - 300)      # the next copy of Mint reads the same log again
    agent_history.record(_finished(key="claude:s2", started=100.0), now - 100)
    rows = agent_history.items()
    assert [(r["key"], r["started"]) for r in rows] == [("claude:s1", 100.0), ("claude:s1", 200.0),
                                                        ("claude:s2", 100.0)]
    agent_history.flush()


def test_nothing_of_the_history_stays_in_memory_after_a_tool_call(one_shot, monkeypatch, tmp_path):
    _server_on(one_shot, monkeypatch)                              # (a server on a made-up ~/.claude, not this Mac's)
    path = tmp_path / "h.json"
    monkeypatch.setattr(agent_history, "PATH", str(path))
    monkeypatch.setattr(agent_history, "_items", None)
    now = time.time()
    agent_history.record(_finished(), now - 60)
    agent_history.flush()
    agent_history.items()                                          # loaded again
    assert agent_history._items is not None
    reply = agent_mcp.handle({"jsonrpc": "2.0", "id": 9, "method": "tools/call",
                              "params": {"name": "today", "arguments": {}}})
    assert "fix add" in reply["result"]["content"][0]["text"]
    assert agent_history._items is None                            # up to 3000 records, freed after the answer
    assert agent_history._timer is None                            # and no write pending on a timer thread
    assert json.load(open(path))["items"]                          # (what was recorded is on disk)


def test_the_freed_memory_is_handed_back_after_every_call(one_shot, monkeypatch):
    _server_on(one_shot, monkeypatch)
    trims = []
    monkeypatch.setattr(agent_mcp, "_trim", lambda: trims.append(1))
    monkeypatch.setattr(agent_mcp, "_sessions", lambda: [])
    for name in ("agents_now", "today"):
        agent_mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name}})
    agent_mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert len(trims) == 2                                         # once per tool call, not for the handshake


# --- round 2 of the audits ---------------------------------------------------------------------------------------

def _server_on(one_shot, monkeypatch):
    """The MCP module's own watcher, fresh, reading the made-up ~/.claude."""
    monkeypatch.setattr(agent_mcp, "_watcher", None)
    monkeypatch.setattr(agent_mcp, "_trim", lambda: None)


def _tool_text(name):
    reply = agent_mcp.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                              "params": {"name": name, "arguments": {}}})
    return reply["result"]["content"][0]["text"]


def test_a_big_edit_result_in_the_log_is_still_read(one_shot, monkeypatch):
    """An Edit's result carries the whole old file: a big file makes a long line, and its change still counts."""
    _server_on(one_shot, monkeypatch)
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    use = _row({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "e9", "name": "Edit", "input": {
        "file_path": "/repo/calc.py", "old_string": "a = 1", "new_string": "a = 2"}}], "stop_reason": "tool_use"}})
    res = _row({"type": "user", "toolUseResult": {"filePath": "/repo/calc.py", "originalFile": "x = 1\n" * 90_000,
                                                  "structuredPatch": [{"oldStart": 1, "newStart": 1,
                                                                       "lines": ["-a = 1", "+a = 2"]}]},
                "message": {"content": [{"type": "tool_result", "tool_use_id": "e9", "content": "ok"}]}})
    assert len(res) > 400_000
    _write(str(log), [_prompt("fix add")] + _bash(1, "pytest -q", PASS) + [use, res])
    text = _tool_text("check_my_work")
    assert "Looks ready" not in text and "calc.py" in text          # changed after the last test run


def test_a_session_that_went_quiet_before_the_next_call_is_still_seen(one_shot, monkeypatch):
    _server_on(one_shot, monkeypatch)
    first = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    _write(str(first), [_prompt("fix add")] + _bash(1, "pytest -q", PASS))
    assert "repo" in _tool_text("agents_now")
    agent_mcp._watch()._seen_until -= 3 * 3600                     # (that was the last look, 3 hours ago)
    other = one_shot / ".claude" / "projects" / "-other" / "s2.jsonl"          # started and finished in between
    _write(str(other), [x.replace('"s1"', '"s2"').replace('"/repo"', '"/other"') for x in
                        [_prompt("write docs")] + _bash(2, "pytest -q", PASS)])
    old = time.time() - 30 * 60                                    # written 2.5 h after that look, quiet for 30 min
    os.utime(other, (old, old))
    assert "other" in _tool_text("agents_now")


def test_a_file_let_go_when_quiet_is_followed_again_when_it_grows(one_shot):
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    finish = _row({"type": "assistant", "message": {"content": [{"type": "text", "text": "done"}],
                                                    "stop_reason": "end_turn"}})
    _write(str(log), [_prompt("first")] + [finish])
    w = agent_watch.Watcher(record_history=False)
    w.step()
    old = time.time() - 40 * 60
    os.utime(log, (old, old))
    w.step()                                                       # quiet for long: let go of the file
    assert not w._files
    _write(str(log), [_prompt("second")] + _bash(2, "pytest -q", FAIL, code=1), mode="a")
    os.utime(log, (old + 60, old + 60))                            # written, then quiet again, before the next look
    w.step()
    assert _first(w).prompt == "second" and _first(w).tests["state"] == "failed"


def test_history_that_could_not_be_written_is_kept_for_the_next_try(monkeypatch, tmp_path):
    monkeypatch.setattr(agent_history, "PATH", str(tmp_path / "h.json"))
    monkeypatch.setattr(agent_history, "_items", None)
    agent_history.record(_finished(), time.time() - 60)
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    agent_history.release()
    agent_history.release()                                        # the next tool call
    monkeypatch.setattr(os, "replace", real)
    agent_history.release()
    assert [r["key"] for r in json.load(open(tmp_path / "h.json"))["items"]] == ["claude:s1"]


def test_today_and_the_limits_look_at_the_logs_first(one_shot, monkeypatch):
    _server_on(one_shot, monkeypatch)
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    done = _row({"type": "assistant", "message": {"content": [{"type": "text", "text": "done"}],
                                                  "stop_reason": "end_turn"}})
    rows = [json.loads(x) for x in [_prompt("fix add")] + _bash(1, "pytest -q", PASS) + [done]]
    for r in rows:
        r["timestamp"] = _stamp(-120)
    _write(str(log), [json.dumps(r) for r in rows])
    assert "fix add" in _tool_text("today")                        # a request that finished 2 min ago
    looked = []
    monkeypatch.setattr(agent_mcp._watch(), "step", lambda: looked.append(1))
    monkeypatch.setattr(agent_checks, "_limits", lambda: "none")
    _tool_text("usage_limits")
    assert looked == [1]


def test_a_part_of_the_log_never_read_is_said_not_assumed_clean(one_shot, monkeypatch):
    _server_on(one_shot, monkeypatch)
    monkeypatch.setattr(agent_watch, "FIRST_READ", 300_000)
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    _write(str(log), [_prompt("fix add")] + _edit(1, "/repo/calc.py") + _filler(3_000) + _bash(1, "pytest -q", FAIL, 1))
    text = _tool_text("check_my_work")                             # the edit is before the part that is read
    assert "nothing more to check" not in text and "wasn't read" in text


def test_ready_only_when_the_tests_really_passed(one_shot, monkeypatch):
    _server_on(one_shot, monkeypatch)
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    started = _row({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t7", "name": "Bash",
                                                                  "input": {"command": "pytest -q"}}],
                                                     "stop_reason": "tool_use"}})
    _write(str(log), [_prompt("fix add")] + _edit(1, "/repo/calc.py") + [started])    # the run has no result yet
    assert "Looks ready" not in _tool_text("check_my_work")


def test_a_request_read_from_its_middle_is_not_recorded(one_shot, monkeypatch):
    monkeypatch.setattr(agent_watch, "FIRST_READ", 300_000)
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    done = _row({"type": "assistant", "message": {"content": [{"type": "text", "text": "done"}],
                                                  "stop_reason": "end_turn"}})
    rows = [json.loads(x) for x in [_prompt("fix add")] + _filler(3_000) + _bash(1, "pytest -q", PASS) + [done]]
    for r in rows:
        r["timestamp"] = _stamp(-120)
    _write(str(log), [json.dumps(r) for r in rows])
    agent_watch.Watcher(record_replayed=True).step()               # its start is not in the part that is read
    agent_history.flush()
    assert agent_history.items() == []                             # (a record without its ask would be a duplicate)


# --- round 3 ---------------------------------------------------------------------------------------------------------

def test_a_request_that_finishes_again_replaces_its_record_even_after_others(monkeypatch, tmp_path):
    """The fix loop: finished with failing tests, sent back, finished again; another session recorded in between."""
    monkeypatch.setattr(agent_history, "PATH", str(tmp_path / "h.json"))
    monkeypatch.setattr(agent_history, "_items", None)
    now = time.time()
    a = _finished(started=100.0)
    a.tests = {"state": "failed", "line": "1 failed"}
    agent_history.record(a, now - 300)
    agent_history.record(_finished(key="claude:s2", started=150.0), now - 250)
    a.tests = {"state": "passed", "line": "3 passed"}
    agent_history.record(a, now - 100)
    rows = [r for r in agent_history.items() if r["key"] == "claude:s1"]
    assert len(rows) == 1 and rows[0]["tests"]["state"] == "passed"
    agent_history.record(a, now - 100)                             # the same moment again (a replay): unchanged
    agent_history.flush()
    assert len(agent_history.items()) == 2


def test_a_huge_change_in_the_log_is_never_a_ready(one_shot):
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    use = _row({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "w1", "name": "Write", "input": {
        "file_path": "/repo/data.py", "content": "x = 1\n" * 100_000}}], "stop_reason": "tool_use"}})
    _write(str(log), [_prompt("fix add")] + _bash(1, "pytest -q", PASS) + [use])
    w = agent_watch.Watcher(record_history=False, max_line=300_000)
    w.step()
    s = _first(w)
    assert s.partial and agent_checks.test_state(s) != "passed"
    assert "couldn't be read" in agent_checks._why_not_done(s) or not s.turn_files


def test_a_request_read_from_its_middle_is_not_recorded_when_it_just_finished_either(one_shot, monkeypatch):
    monkeypatch.setattr(agent_watch, "FIRST_READ", 300_000)
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    done = _row({"type": "assistant", "message": {"content": [{"type": "text", "text": "done"}],
                                                  "stop_reason": "end_turn"}})
    _write(str(log), [_prompt("fix add")] + _filler(3_000) + _bash(1, "pytest -q", PASS) + [done])
    agent_watch.Watcher().step()                                   # (the app's own watcher, a request just finished)
    agent_history.flush()
    assert agent_history.items() == []


def test_failing_tests_are_not_hidden_by_no_changed_files(one_shot, monkeypatch):
    _server_on(one_shot, monkeypatch)
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    _write(str(log), [_prompt("why does it fail?")] + _bash(1, "pytest -q", FAIL, code=1))
    text = _tool_text("check_my_work")
    assert "nothing more to check" not in text and "failed" in text


def test_two_servers_do_not_share_a_temp_file(monkeypatch, tmp_path):
    monkeypatch.setattr(agent_history, "PATH", str(tmp_path / "h.json"))
    monkeypatch.setattr(agent_history, "_items", None)
    seen = []
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: seen.append(a) or real(a, b))
    agent_history.record(_finished(), time.time() - 60)
    agent_history.flush()
    assert seen and str(os.getpid()) in seen[0]


# --- round 3, the server flow --------------------------------------------------------------------------------------

def test_a_replay_keeps_what_the_app_knew_about_the_request(monkeypatch, tmp_path):
    monkeypatch.setattr(agent_history, "PATH", str(tmp_path / "h.json"))
    monkeypatch.setattr(agent_history, "_items", None)
    now = time.time()
    app = _finished(started=100.0)
    app.sent_back, app.flags = 2, ["Mint sent it back: tests fail"]
    agent_history.record(app, now - 200)
    replay = _finished(started=100.0)                              # an MCP server reads the same log: no hook data
    agent_history.record(replay, now - 200)
    later = _finished(started=100.0)
    agent_history.record(later, now - 100)                         # (or it finishes again a little later)
    row = agent_history.items()[-1]
    assert row["sent_back"] == 2 and row["flags"] == ["Mint sent it back: tests fail"] and row["ended"] == now - 100
    assert len(agent_history.items()) == 1


def test_a_pending_record_survives_another_copy_writing_the_file(monkeypatch, tmp_path):
    path = tmp_path / "h.json"
    monkeypatch.setattr(agent_history, "PATH", str(path))
    monkeypatch.setattr(agent_history, "_items", None)
    now = time.time()
    agent_history.record(_finished(key="claude:a", started=1.0), now - 100)          # pending, not written yet
    other = {"version": 1, "items": [{"key": "claude:b", "app": "claude", "project": "x", "started": 2.0,
                                      "ended": now - 50, "prompt": "b", "files": []}]}
    path.write_text(json.dumps(other))                                                  # another process wrote
    os.utime(path, (time.time() + 5, time.time() + 5))
    agent_history.release()
    keys = sorted(r["key"] for r in json.load(open(path))["items"])
    assert keys == ["claude:a", "claude:b"]


def test_a_record_that_cannot_be_encoded_does_not_lose_the_others(monkeypatch, tmp_path):
    monkeypatch.setattr(agent_history, "PATH", str(tmp_path / "h.json"))
    monkeypatch.setattr(agent_history, "_items", None)
    s = _finished()
    s.summary = "cut \ud83d here"                                  # a lone surrogate half
    agent_history.record(s, time.time() - 60)
    agent_history.record(_finished(key="claude:s2", started=5.0), time.time() - 30)
    agent_history.release()
    assert len(json.load(open(tmp_path / "h.json"))["items"]) == 2


def test_risky_steps_and_test_status_say_when_the_start_was_not_read(one_shot, monkeypatch):
    _server_on(one_shot, monkeypatch)
    monkeypatch.setattr(agent_watch, "FIRST_READ", 300_000)
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    _write(str(log), [_prompt("clean up")] + _bash(1, "rm -rf /repo/build", "") + _filler(3_000))
    assert "wasn't read" in _tool_text("risky_steps")
    assert "wasn't read" in _tool_text("test_status")


# --- round 4 ---------------------------------------------------------------------------------------------------------

def test_untested_code_from_an_earlier_request_is_not_nothing_to_check(one_shot, monkeypatch):
    _server_on(one_shot, monkeypatch)
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    done = _row({"type": "assistant", "message": {"content": [{"type": "text", "text": "done"}],
                                                  "stop_reason": "end_turn"}})
    _write(str(log), [_prompt("fix add")] + _edit(1, "/repo/calc.py") + _bash(1, "pytest -q", PASS)
           + _edit(2, "/repo/calc.py") + [done, _prompt("ok commit it")])          # a new request, no edits of its own
    text = _tool_text("check_my_work")
    assert "nothing more to check" not in text and "calc.py" in text


def test_recap_says_when_the_latest_request_was_not_recorded(one_shot, monkeypatch):
    _server_on(one_shot, monkeypatch)
    monkeypatch.setattr(agent_watch, "FIRST_READ", 300_000)
    old = _finished(started=10.0)
    old.prompt = "OLD TASK"
    agent_history.record(old, time.time() - 3600)
    agent_history.flush()
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    _write(str(log), [_prompt("new task")] + _filler(3_000) + _bash(1, "pytest -q", FAIL, 1))
    text = _tool_text("recap")
    assert "wasn't recorded" in text and "OLD TASK" in text


def test_a_record_made_while_the_file_is_written_is_not_forgotten(monkeypatch, tmp_path):
    monkeypatch.setattr(agent_history, "PATH", str(tmp_path / "h.json"))
    monkeypatch.setattr(agent_history, "_items", None)
    now = time.time()
    agent_history.record(_finished(key="claude:a", started=1.0), now - 100)
    real = os.replace
    late = []

    def replace(a, b):
        real(a, b)
        if not late:
            late.append(1)
            agent_history.record(_finished(key="claude:b", started=2.0), now - 50)    # another thread, mid-write
    monkeypatch.setattr(os, "replace", replace)
    agent_history.flush()
    monkeypatch.setattr(os, "replace", real)
    agent_history.release()
    assert sorted(r["key"] for r in json.load(open(tmp_path / "h.json"))["items"]) == ["claude:a", "claude:b"]


# --- round 5 ---------------------------------------------------------------------------------------------------------

def test_a_flag_that_was_resolved_is_not_kept_when_the_request_finishes_again(monkeypatch, tmp_path):
    monkeypatch.setattr(agent_history, "PATH", str(tmp_path / "h.json"))
    monkeypatch.setattr(agent_history, "_items", None)
    now = time.time()
    a = _finished()
    a.flags = ["removed an assertion in test_x.py while the tests were failing"]
    agent_history.record(a, now - 200)
    a.flags = []                                                   # put the test back, finished again
    agent_history.record(a, now - 100)
    assert agent_history.items()[-1]["flags"] == []


def test_a_request_with_one_line_too_long_to_read_is_still_recorded(one_shot):
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    big = _row({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "x",
                                                         "content": "A" * 500_000}]}})
    done = _row({"type": "assistant", "message": {"content": [{"type": "text", "text": "done"}],
                                                  "stop_reason": "end_turn"}})
    rows = [json.loads(x) for x in [_prompt("fix add"), big] + _bash(1, "pytest -q", PASS) + [done]]
    for r in rows:
        r["timestamp"] = _stamp(-120)
    _write(str(log), [json.dumps(r) for r in rows])
    agent_watch.Watcher(max_line=100_000, record_replayed=True).step()
    agent_history.flush()
    assert [r["prompt"] for r in agent_history.items()] == ["fix add"]


# --- round 6 ---------------------------------------------------------------------------------------------------------

def test_an_unrelated_huge_result_does_not_undo_a_pass(one_shot):
    """A big file or image the agent read is no reason to doubt a test run that passed."""
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    use = _row({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "r1", "name": "Read", "input": {
        "file_path": "/repo/big.pdf"}}], "stop_reason": "tool_use"}})
    res = _row({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "r1",
                                                         "content": "A" * 500_000}]}})
    _write(str(log), [_prompt("fix add")] + _edit(1, "/repo/calc.py") + _bash(1, "pytest -q", PASS) + [use, res])
    w = agent_watch.Watcher(record_history=False, max_line=100_000)
    w.step()
    s = _first(w)
    assert agent_checks.test_state(s) == "passed" and agent_checks._why_not_done(s) == ""


def test_the_gap_limit_is_far_above_what_a_quiet_hour_writes():
    assert agent_watch.MAX_GAP >= 100_000_000                      # reading it costs ~10 ms per MB, in small pieces


def test_a_recap_after_one_unread_line_is_not_called_unrecorded(one_shot, monkeypatch):
    _server_on(one_shot, monkeypatch)
    monkeypatch.setattr(agent_watch.Watcher, "__init__", _with_max_line(agent_watch.Watcher.__init__, 100_000))
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    big = _row({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "x",
                                                         "content": "A" * 500_000}]}})
    done = _row({"type": "assistant", "message": {"content": [{"type": "text", "text": "done"}],
                                                  "stop_reason": "end_turn"}})
    rows = [json.loads(x) for x in [_prompt("fix add"), big] + _bash(1, "pytest -q", PASS) + [done]]
    for r in rows:
        r["timestamp"] = _stamp(-120)
    _write(str(log), [json.dumps(r) for r in rows])
    text = _tool_text("recap")
    assert "fix add" in text and "wasn't recorded" not in text


def _with_max_line(real_init, limit):
    def init(self, *a, **k):
        k.setdefault("max_line", limit)
        real_init(self, *a, **k)
    return init


def test_output_too_large_to_read_does_not_send_the_agent_back_with_the_wrong_advice(one_shot, monkeypatch):
    log = one_shot / ".claude" / "projects" / "-repo" / "s1.jsonl"
    out = "\n".join(f"test_x.py::test_{i} PASSED" for i in range(20_000)) + "\n" + FAIL
    _write(str(log), [_prompt("fix add")] + _edit(1, "/repo/calc.py") + _bash(1, "pytest -v", out, code=1))
    w = agent_watch.Watcher(record_history=False, max_line=400_000)
    w.step()
    s = _first(w)
    assert "no | tail" not in agent_checks._why_not_done(s)        # (cutting the output is not what went wrong)
    monkeypatch.setattr(agent_mcp, "_watcher", w)
    monkeypatch.setattr(agent_mcp, "_trim", lambda: None)
    assert "Not confirmed" in _tool_text("check_my_work")          # but it is still never "Looks ready"
