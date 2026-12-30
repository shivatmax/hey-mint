# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Report a problem: what it copies from the log holds Mint's own words only, never the user's."""
from pathlib import Path

from mint.app import report

LOG = f"""  [heard: the biopsy results failed to arrive]
  (not for me: she refused to sign)
FAILED: no file ~/Documents/Divorce settlement - Jane Roe.pdf
2026-12-30 10:00:00,123 WARNING mint.app.telegram: remote.log: [Errno 28] No space left on device: '/Users/@jane/Taxes 2025.pdf'
2026-12-30 10:00:01,123 INFO mint.app.telegram: telegram paste: failed for Jane
2026-12-30 10:00:02,123 ERROR mint.app.telegram: telegram button run Jane's divorce error
Traceback (most recent call last):
  File "{Path.home()}/Library/Application Support/Hey Mint/mint/app/telegram.py", line 912, in _button
    act()
  File "/Users/@jane/Private project/mint/../secret plan.py", line 3, in jane_function
    open("Divorce settlement.pdf")
  File "/opt/python3.12/urllib/request.py", line 5, in http_error_default
    raise HTTPError("https://example.org/?q=biopsy")
urllib.error.HTTPError: HTTP Error 429: too many biopsy lookups for jane@example.org
2026-12-30 10:00:03,123 WARNING mint.app.telegram: a sentence that is in no line of Mint about Jane
2026-12-30 10:00:04,123 ERROR somelibrary.Jane: Jane Roe refused
mint: error: Jane said the test failed
"""


def excerpt(tmp_path, monkeypatch, text=LOG) -> str:
    file = tmp_path / "mint.log"
    file.write_text(text)
    monkeypatch.setattr(report, "LOG", file)
    return report.excerpt()


def test_nothing_of_the_user_is_copied(tmp_path, monkeypatch):
    found = excerpt(tmp_path, monkeypatch)
    for private in ("biopsy", "refused", "Jane", "jane", "Divorce", "Taxes", "secret plan", "/Users/", "sentence",
                    str(Path.home())):
        assert private not in found, private


def test_what_helps_to_find_the_bug_stays(tmp_path, monkeypatch):
    lines = excerpt(tmp_path, monkeypatch).splitlines()
    assert lines[0] == "2026-12-30 10:00:00,123 WARNING mint.app.telegram: remote.log: … ([Errno 28])"
    assert lines[1] == "2026-12-30 10:00:02,123 ERROR mint.app.telegram: telegram button …"
    assert "  File mint/app/telegram.py, line 912, in _button" in lines
    assert "urllib.error.HTTPError (HTTP Error 429)" in lines
    assert any(line.startswith("2026-12-30 10:00:04,123 ERROR") for line in lines)


def test_mints_own_kinds_of_error_are_named(tmp_path, monkeypatch):
    log = "Traceback (most recent call last):\nmint.core.extras.Unavailable: Jane's disk is full\nJane said: Error\n"
    assert excerpt(tmp_path, monkeypatch, log).splitlines()[1:] == ["mint.core.extras.Unavailable"]


def test_no_log_no_excerpt(tmp_path, monkeypatch):
    monkeypatch.setattr(report, "LOG", tmp_path / "none.log")
    assert report.excerpt() == ""
    assert excerpt(tmp_path, monkeypatch, "  [heard: it failed]\n") == ""
