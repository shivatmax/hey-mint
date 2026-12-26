# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""scripts/ci_retry_runners.py: a CI run is started again only when its red jobs never got a runner."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ci_retry_runners", ROOT / "scripts" / "ci_retry_runners.py")
retry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(retry)

# As GitHub's API gave them on 22 December 2026 (run 51052285501).
NO_MAC = {"name": "test (3.12)", "conclusion": "cancelled", "runner_id": 0, "steps": []}
GREEN = {"name": "test (3.13)", "conclusion": "success", "runner_id": 7, "steps": [{"name": "Set up job"}]}
BROKEN = {"name": "test (3.11)", "conclusion": "failure", "runner_id": 8, "steps": [{"name": "Offline checks"}]}
TIMED_OUT = {"name": "test (3.11)", "conclusion": "cancelled", "runner_id": 9, "steps": [{"name": "Offline checks"}]}


def run(attempt=1, conclusion="failure", status="completed"):
    return {"id": 5, "status": status, "conclusion": conclusion, "run_attempt": attempt, "workflow_id": 3,
            "event": "push", "head_branch": "main"}


@pytest.mark.parametrize("jobs, newest, attempt, conclusion, why", [
    ([GREEN, NO_MAC], 5, 1, "failure", ""),
    ([GREEN, NO_MAC, BROKEN], 5, 1, "failure", "ran and failed: test (3.11)"),
    ([GREEN, TIMED_OUT], 5, 1, "failure", "ran and failed: test (3.11)"),       # a hung test is a real result
    ([GREEN, NO_MAC], 6, 1, "failure", "newer run"),
    ([GREEN, NO_MAC], 5, 6, "failure", "no Mac after 6"),
    ([GREEN, NO_MAC], 5, 1, "cancelled", "was cancelled"),                      # a newer push stopped it
    ([GREEN], 5, 1, "success", "green"),
])
def test_only_a_run_without_a_mac_is_started_again(jobs, newest, attempt, conclusion, why):
    got = retry.verdict(run(attempt, conclusion), jobs, newest)
    assert (got == "") if why == "" else why in got


class GitHub:
    """Each attempt's jobs in turn; the API still shows the finished attempt for a moment after a restart."""

    def __init__(self, *attempts):
        self.attempts, self.now, self.lag, self.starts = attempts, 0, 0, 0

    def __call__(self, path, method="GET"):
        if method == "POST":
            assert path == "repos/o/r/actions/runs/5/rerun-failed-jobs"
            self.starts += 1
            self.now, self.lag = self.now + 1, 2
            return {}
        jobs = self.attempts[self.now]
        if path.endswith("/runs/5"):
            if self.lag:
                self.lag -= 1
                return run(self.now) if self.lag else run(self.now + 1, None, "in_progress")
            return run(self.now + 1, "success" if all(j is GREEN for j in jobs) else "failure")
        if "/jobs?" in path:
            return {"jobs": jobs}
        return {"workflow_runs": [{"id": 5, "head_branch": "main"}, {"id": 9, "head_branch": "other"}]}


def test_it_goes_on_until_the_macs_came():
    github = GitHub([GREEN, NO_MAC], [GREEN, NO_MAC], [GREEN, GREEN])
    assert "green" in retry.watch("o/r", 5, github, lambda s: None)
    assert github.starts == 2


def test_it_stops_at_the_first_real_failure_and_after_the_last_attempt():
    github = GitHub([NO_MAC], [BROKEN])
    assert "ran and failed" in retry.watch("o/r", 5, github, lambda s: None)
    assert github.starts == 1
    github = GitHub(*[[NO_MAC]] * 9)
    assert "no Mac after 6" in retry.watch("o/r", 5, github, lambda s: None)
    assert github.starts == retry.ATTEMPTS - 1


def test_the_workflow_never_runs_code_from_the_pull_request():
    text = (ROOT / ".github" / "workflows" / "ci-retry.yml").read_text()
    assert "ref: main" in text and "head_sha" not in text and "head_branch" not in text
    assert 'workflows: [CI]' in text and "\nname: CI\n" in "\n" + (ROOT / ".github/workflows/ci.yml").read_text()


@pytest.mark.parametrize("other_fork, starts", [(True, 1), (False, 0)])
def test_only_a_newer_run_of_the_same_fork_replaces_one(other_fork, starts):
    """Two forks can both have a branch called patch-1."""
    mine, theirs = {"id": 100}, {"id": 200}
    github = GitHub([NO_MAC], [GREEN])

    def api(path, method="GET"):
        got = github(path, method)
        if path.endswith("/runs/5"):
            return {**got, "head_branch": "patch-1", "head_repository": mine}
        if "workflow_runs" in got:
            return {"workflow_runs": [{"id": 5, "head_branch": "patch-1", "head_repository": mine},
                                      {"id": 9, "head_branch": "patch-1",
                                       "head_repository": theirs if other_fork else mine}]}
        return got

    retry.watch("o/r", 5, api, lambda s: None)
    assert github.starts == starts


@pytest.mark.parametrize("hiccup", ["hang", "not json", "error"])
def test_a_read_survives_a_hiccup_and_a_restart_is_never_sent_twice(monkeypatch, hiccup):
    calls = []

    def fake(cmd, **kw):
        calls.append(cmd)
        if len(calls) == 1:
            if hiccup == "hang":
                raise retry.subprocess.TimeoutExpired(cmd, 60)
            return retry.subprocess.CompletedProcess(cmd, int(hiccup == "error"), "<html>", "502")
        return retry.subprocess.CompletedProcess(cmd, 0, '{"ok": 1}', "")

    monkeypatch.setattr(retry.subprocess, "run", fake)
    monkeypatch.setattr(retry.time, "sleep", lambda s: None)
    assert retry.gh("x") == {"ok": 1} and len(calls) == 2
    calls.clear()
    with pytest.raises(RuntimeError):
        retry.gh("x", "POST")
    assert len(calls) == 1
