# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Turn a pytest log (run with -rfER --reruns N) into GitHub annotations: an error for every failed test (with
its message when pytest gave one) and a "flaky test" warning for each test that failed first and then passed on
a retry.

Test ids are never parsed (they can hold spaces, brackets and " - "): an error is a FAILED/ERROR line as pytest
wrote it, and a retried test counts as flaky only if no FAILED/ERROR line names it. When unsure, a test is
reported as failed, never as flaky.

    python3 scripts/ci_annotations.py pytest.log [exit status of that run]
"""
import sys

LIMIT = 20


def _escape(text: str) -> str:
    return text[:600].replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _summaries(lines: list[str]) -> list[str]:
    """The lines of pytest's "short test summary info" and "rerun test summary info" sections (a test's own
    printed output or ERROR log lines elsewhere in the log are not results). No such section (a crash): all lines."""
    out, inside, found = [], False, False
    for line in lines:
        if line.startswith("="):
            inside = "test summary info" in line
            found = found or inside
            continue
        if inside:
            out.append(line)
    return out if found else lines


def _result(line: str, word: str) -> bool:
    return line.startswith(word + " ") and not line.startswith(word + "  ")


def annotations(log: str, status: int = 0) -> list[str]:
    raw = [line.rstrip() for line in log.splitlines()]
    lines = _summaries(raw)
    bad = list(dict.fromkeys(line for line in lines if _result(line, "FAILED") or _result(line, "ERROR")))
    # pytest prints "FAILED id" during the run and "FAILED id - message" in the summary: keep the fuller one
    errors = [line for line in bad if not any(other.startswith(line + " - ") for other in bad)]
    reran = dict.fromkeys(line[len("RERUN "):].strip() for line in lines if _result(line, "RERUN"))

    def failed(test: str) -> bool:
        return any(line.split(" ", 1)[1] == test or line.split(" ", 1)[1].startswith(test + " - ") for line in bad)
    flaky = [test for test in reran if not failed(test)]

    out = [f"::error title=pytest::{_escape(text)}" for text in errors[:LIMIT]]
    if status and not errors:              # the run failed but listed no test (a crash at start-up, a killed run)
        last = next((line for line in reversed(raw) if line.strip()), "")
        out.append(f"::error title=pytest::{_escape(f'pytest exited {status} with no failed test listed; last line: {last}')}")
    if len(errors) > LIMIT:
        out.append(f"::error title=pytest::{len(errors) - LIMIT} more failed tests: see the full log")
    out += [f"::warning title=flaky test (passed on retry)::{_escape(test)}" for test in flaky[:LIMIT]]
    if len(flaky) > LIMIT:
        out.append(f"::warning title=flaky test (passed on retry)::{len(flaky) - LIMIT} more: see the full log")
    return out


if __name__ == "__main__":
    status = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    print("\n".join(annotations(open(sys.argv[1], errors="replace").read(), status)))
