# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Copilot stays on when a browser call is muted (the browser lets go of the microphone)."""
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's modules import macOS frameworks")

from mint.tools import copilot, meetings
from mint.voice import devices


def test_a_muted_browser_call_is_still_the_call(monkeypatch):
    mic = [{"pid": 1, "bundle": "com.google.Chrome.helper", "name": "Chrome"}]
    monkeypatch.setattr(devices, "mic_users", lambda: list(mic))
    monkeypatch.setattr(devices, "output_bundles", lambda: {"com.google.chrome.helper"})
    monkeypatch.setattr(meetings, "_running_bundles", lambda: {"com.google.Chrome"})
    monkeypatch.setattr(meetings, "meeting_tabs", lambda name, ttl=0: [("Google Meet", "Weekly sync")])
    first = copilot.call_info()
    assert first["name"] == "Google Meet"
    mic.clear()                                          # muted
    assert copilot.call_info(first["key"])["name"] == "Google Meet"
    monkeypatch.setattr(meetings, "meeting_tabs", lambda name, ttl=0: [])
    assert copilot.call_info(first["key"]) is None       # the tab is closed: over
