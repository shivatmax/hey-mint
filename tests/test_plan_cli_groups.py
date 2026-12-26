# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Perf sweep 6 Dec: a CLI call of a *_plan module that times out must end the CLI's whole process group.
subprocess.run only kills the direct child (codex is a node wrapper around a native binary): what it started stayed."""
import ast
import os
import subprocess
import time
from pathlib import Path

import pytest

from mint.agents import agy_plan, claude_plan, codex_plan

AGENTS = Path(claude_plan.__file__).parent
STARTS = 3.0       # s before the call is given up


def _gone(pid: int, wait: float = 3.0) -> bool:
    end = time.monotonic() + wait
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    try:
        os.kill(pid, 9)
    except OSError:
        pass
    return False


def _fake(tmp_path, body=""):
    exe = tmp_path / "cli"
    pidfile = tmp_path / "child.pid"
    exe.write_text(f"#!/bin/sh\n[ \"$1\" = first ] && exit 0\nsleep 30 &\necho $! > {pidfile}\n{body}wait\n")
    exe.chmod(0o755)
    subprocess.run([str(exe), "first"], check=True, timeout=60)      # macOS checks a new script once, before its first run
    return exe, pidfile


def test_no_plan_module_runs_a_cli_with_subprocess_run():
    for name in ("agy_plan.py", "claude_plan.py", "codex_plan.py"):
        tree = ast.parse((AGENTS / name).read_text())
        calls = [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                 and n.func.attr == "run" and getattr(n.func.value, "id", "") == "subprocess"]
        assert not calls, f"{name} line {calls}: subprocess.run leaves a timed-out CLI's children running (use run_group)"


def test_run_group_returns_the_output_and_raises_on_timeout_after_killing_the_group(tmp_path):
    done = claude_plan.run_group(["/bin/sh", "-c", "echo out; echo err >&2; exit 3"], timeout=5)
    assert (done.returncode, done.stdout.strip(), done.stderr.strip()) == (3, "out", "err")
    exe, pidfile = _fake(tmp_path)
    with pytest.raises(subprocess.TimeoutExpired):
        claude_plan.run_group([str(exe)], timeout=STARTS, stdin=subprocess.DEVNULL)
    assert _gone(int(pidfile.read_text())), "the process the CLI started is still running"


def test_one_shot_leaves_nothing_running_after_its_timeout(tmp_path, monkeypatch):
    exe, pidfile = _fake(tmp_path)
    monkeypatch.setattr(claude_plan, "SUPPORT", tmp_path / "support")
    monkeypatch.setattr(claude_plan, "binary", lambda: str(exe))
    monkeypatch.setattr(claude_plan, "limited", lambda *a, **k: "")
    with pytest.raises(claude_plan.ClaudeError) as caught:
        claude_plan._one_shot("hi", "sys", "sonnet", "", STARTS)
    assert caught.value.kind == "slow"
    assert _gone(int(pidfile.read_text()))


@pytest.mark.parametrize("call", ["claude_status", "claude_sign_out", "codex_login_status", "codex_version",
                                  "codex_catalog", "codex_sign_out"])
def test_every_status_and_sign_out_call_ends_its_group_when_it_hangs(tmp_path, monkeypatch, call):
    exe, pidfile = _fake(tmp_path)
    real = claude_plan.run_group
    monkeypatch.setattr(claude_plan, "run_group", lambda args, timeout=None, **kw: real(args, timeout=STARTS, **kw))
    for mod in (claude_plan, codex_plan, agy_plan):
        monkeypatch.setattr(mod, "SUPPORT", tmp_path / "support", raising=False)
        monkeypatch.setattr(mod, "binary", lambda: str(exe))
    if call == "claude_status":
        claude_plan.status(fresh=True)
    elif call == "claude_sign_out":
        claude_plan.sign_out()
    elif call == "codex_login_status":
        codex_plan._login_status()
    elif call == "codex_version":
        codex_plan._version(str(exe))
    elif call == "codex_catalog":
        codex_plan.catalog_path(str(exe), False)
    else:
        codex_plan.sign_out()
    assert _gone(int(pidfile.read_text())), f"{call}: the CLI's child is still running"
