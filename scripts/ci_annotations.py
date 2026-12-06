# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Turn a pytest log (run with -rfER --reruns N) into GitHub annotations: one error per failed test (with its
message when pytest gave one) and one "flaky test" warning per test that failed first and then passed on a retry.

    python3 scripts/ci_annotations.py pytest.log
"""
import re
import sys


def _escape(text: str) -> str:
    return text[:600].replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A").replace("::", ": :")


def annotations(log: str) -> list[str]:
    failed: dict[str, str] = {}
    reran: set[str] = set()
    for line in log.splitlines():
        # a test id is path::name, plus [parameters] that may hold spaces or " - "
        m = re.match(r"^(FAILED|ERROR) ([^\s\[]+(?:\[.*?\])?)(?: - (.*))?$", line)
        if m:
            kind, test, why = m.groups()
            if why or test not in failed:
                failed[test] = f"{kind} {test}" + (f" - {why}" if why else "")
            continue
        if line.startswith(("FAILED ", "ERROR ")):        # an id this parser does not understand: still shown
            failed.setdefault(line, line)
            continue
        m = re.match(r"^RERUN (.+?)\s*$", line)          # nothing follows the id on a RERUN line
        if m:
            reran.add(m.group(1))
    texts = list(failed.values())
    out = [f"::error title=pytest::{_escape(text)}" for text in texts[:20]]
    if len(texts) > 20:
        out.append(f"::error title=pytest::{len(texts) - 20} more failed tests: see the full log")
    out += [f"::warning title=flaky test (passed on retry)::{_escape(test)}"
            for test in sorted(reran - set(failed))[:20]]
    return out


if __name__ == "__main__":
    print("\n".join(annotations(open(sys.argv[1], errors="replace").read())))
