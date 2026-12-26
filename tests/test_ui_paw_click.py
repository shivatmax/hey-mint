# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The paw stamp on Mint's clicks keeps the cursor and ripple it wraps working."""
from __future__ import annotations

import sys
import types

import pytest

if sys.platform != "darwin":
    pytest.skip("AppKit", allow_module_level=True)


def test_a_click_still_draws_with_the_paw_attached(monkeypatch):
    from mint.ui import effects, flourishes
    drawn = []
    monkeypatch.setattr(effects.fx, "_click", lambda x, y, label, glide=0.0, box=None: drawn.append((x, y, glide, box)))
    monkeypatch.setattr(effects.fx, "_cute_paws", False, raising=False)
    monkeypatch.setattr(flourishes, "enabled", lambda: False)
    hud = types.SimpleNamespace(activity_start=None, activity_end=None, celebrate=None)
    flourishes.attach(hud)
    effects.fx._click(10, 20, "Press", 0.3, (1, 2, 3, 4))          # what effects.click hands to the main thread
    assert drawn == [(10, 20, 0.3, (1, 2, 3, 4))]
