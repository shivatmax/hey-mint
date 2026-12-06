# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""No test starts the app map's background rebuild by accident. On CI (6 Dec) a test reached
app_map.check_later(); its thread scanned the apps for longer than the test ran, and by the time it saved, the
test's private MAP_FILE had been put back: the user's real ~/Library/Application Support/Mint/app-map.json was
written."""
import threading

try:
    from mint.tools import app_map
except ImportError:
    from mint import app_map


def test_check_later_starts_no_thread_in_tests():
    before = {t.name for t in threading.enumerate()}
    app_map.check_later()
    assert "app-map" not in {t.name for t in threading.enumerate()} - before
