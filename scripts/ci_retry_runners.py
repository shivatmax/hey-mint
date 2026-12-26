# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Start a CI run's jobs again when GitHub never gave them a Mac.

GitHub is often short of macOS runners. A job that waits about 15 minutes for one is cancelled ("The job was not
acquired by Runner of type hosted even after multiple attempts") and the whole run turns red although no test ran.
.github/workflows/ci-retry.yml calls this after a red CI run. It starts those jobs again, waits, and looks once more.

It only ever retries a run in which every job that is not green never started. A job that ran and failed is a real
result: the run is left red. A run that a newer one has replaced is left alone too.

    GITHUB_REPOSITORY=owner/name GH_TOKEN=... python3 scripts/ci_retry_runners.py RUN_ID
"""
import json
import os
import subprocess
import sys
import time

ATTEMPTS = 6           # of the run, the first one included
LOOK_EVERY = 60        # s between looks at a run that is going
LOOKS = 60             # looks at one attempt (an hour: up to 20 minutes for a Mac, then the tests)
GOOD = ("success", "skipped", "neutral")


def never_started(job: dict) -> bool:
    """Cancelled before any runner took it: no runner and not one step."""
    return job.get("conclusion") == "cancelled" and not job.get("runner_id") and not job.get("steps")


def verdict(run: dict, jobs: list, newest_id: int) -> str:
    """"" = start the unstarted jobs again; otherwise why not."""
    if run["conclusion"] in GOOD:
        return "the run is green"
    if run["conclusion"] != "failure":
        return f"the run was {run['conclusion']}"            # (cancelled by a newer push, or by hand)
    bad = [j for j in jobs if j.get("conclusion") not in GOOD]
    ran = [j["name"] for j in bad if not never_started(j)]
    if ran:
        return "these jobs ran and failed: " + ", ".join(ran)
    if not bad:
        return "no job is red"
    if newest_id != run["id"]:
        return "a newer run has replaced this one"
    if run["run_attempt"] >= ATTEMPTS:
        return f"no Mac after {run['run_attempt']} attempts"
    return ""


def gh(path: str, method: str = "GET") -> dict:
    """One GitHub API call. A read is tried three times: a hiccup must not end an hour of waiting."""
    for left in ((2, 1, 0) if method == "GET" else (0,)):
        try:
            done = subprocess.run(["gh", "api", "--method", method, path], capture_output=True, text=True, timeout=60)
            if done.returncode == 0:
                return json.loads(done.stdout or "{}")
            wrong = done.stderr.strip()[:300]
        except (subprocess.TimeoutExpired, ValueError) as e:
            wrong = str(e)[:300]
        if left:
            time.sleep(5)
    raise RuntimeError(f"{method} {path}: {wrong}")


def _line(run: dict) -> tuple:
    """The branch a run is for. Two forks can have branches of the same name."""
    return run["head_branch"], (run.get("head_repository") or {}).get("id")


def watch(repo: str, run_id: int, api=gh, sleep=time.sleep) -> str:
    """Retry until there is a real result. -> why it stopped."""
    base = f"repos/{repo}/actions"
    after = 0                                                # the attempt that was already dealt with
    looks = 0
    while True:
        run = api(f"{base}/runs/{run_id}")
        if run["status"] != "completed" or run["run_attempt"] <= after:
            looks += 1
            if looks > LOOKS:
                return "the run is still going"
            sleep(LOOK_EVERY)
            continue
        jobs = api(f"{base}/runs/{run_id}/jobs?per_page=100")["jobs"]
        same = api(f"{base}/workflows/{run['workflow_id']}/runs?event={run['event']}&per_page=100")["workflow_runs"]
        newest = max((r["id"] for r in same if _line(r) == _line(run)), default=run_id)
        why = verdict(run, jobs, newest)
        if why:
            return why
        after, looks = run["run_attempt"], 0
        print(f"attempt {after}: no Mac for " + ", ".join(j["name"] for j in jobs if never_started(j)) + "; again",
              flush=True)
        api(f"{base}/runs/{run_id}/rerun-failed-jobs", "POST")
        sleep(LOOK_EVERY)


if __name__ == "__main__":
    print("Stopped: " + watch(os.environ["GITHUB_REPOSITORY"], int(sys.argv[1])))
