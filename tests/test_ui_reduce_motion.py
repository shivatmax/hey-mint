# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Reduce motion: nothing in the notch spins or bounces for ever."""
from __future__ import annotations

import sys
import types

import pytest

if sys.platform != "darwin":
    pytest.skip("AppKit", allow_module_level=True)

from mint.ui import kinetics, notch  # noqa: E402


@pytest.mark.parametrize("state", ["working", "thinking", "waiting", "asking"])
def test_the_agents_mark_holds_still(monkeypatch, state):
    added = []
    glyph = types.SimpleNamespace(removeAnimationForKey_=lambda key: None,
                                  addAnimation_forKey_=lambda animation, key: added.append(key))
    n = object.__new__(notch.Notch)
    n.glyph = glyph
    monkeypatch.setattr(kinetics, "reduce_motion", lambda: True)
    n._agent_motion(f"agent:{state}", "")
    assert added == []
    monkeypatch.setattr(kinetics, "reduce_motion", lambda: False)
    n._agent_motion(f"agent:{state}", "")
    assert added == ["agent"]
