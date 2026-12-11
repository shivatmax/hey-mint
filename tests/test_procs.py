# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Which processes run is asked of the kernel in this process, not of a `pgrep` started every few seconds (Dec 2026,
battery: a fork and about half a dozen wake-ups for each answer; the agent and music watchers did it all day)."""
import os
import subprocess
import sys

from mint.core import procs
from mint.tools import agent_watch, music


def test_the_process_list_has_this_process_and_comes_fast():
    names = procs.names()
    assert names
    me = subprocess.run(["ps", "-o", "comm=", "-p", str(os.getpid())], capture_output=True, text=True).stdout.strip()
    # The kernel names a process after the file it ran: through a venv's `python` link that is the real binary
    # (python3.11), while ps shows the link's name - either one is this process.
    mine = {os.path.basename(me)[:15], os.path.basename(os.path.realpath(sys.executable))[:15]}
    assert mine & {n[:15] for n in names}
    assert procs.any_running("no-such-process-xyz") is False


def test_the_watchers_start_no_process_to_look(monkeypatch):
    def no_process(*a, **k):
        raise AssertionError("a look at the process list must not start a process")
    monkeypatch.setattr(subprocess, "run", no_process)
    monkeypatch.setattr(procs, "names", lambda: {"claude", "Spotify", "Finder"})
    assert agent_watch._agent_processes() is True
    assert music._running_apps() == {"Spotify"}
    monkeypatch.setattr(procs, "names", lambda: {"Finder"})
    assert agent_watch._agent_processes() is False and music._running_apps() == set()


def test_without_libproc_pgrep_is_still_asked(monkeypatch):
    monkeypatch.setattr(procs, "names", lambda: None)
    asked = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: asked.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    assert agent_watch._agent_processes() is True
    assert asked and asked[0][0] == "pgrep"
