# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A window asked for from a card over a full-screen app opens there, not on the desktop behind it."""
from __future__ import annotations

import sys

import pytest

if sys.platform != "darwin":
    pytest.skip("AppKit", allow_module_level=True)

import AppKit  # noqa: E402


def test_the_answer_window_comes_to_the_space_you_are_on():
    from mint.ui import answer_window
    window = answer_window.build({"id": ("1", 1), "title": "Delete files", "question": "Delete 3 files?",
                                  "approval": True, "source": ""})
    behaviour = window.panel.collectionBehavior()
    assert behaviour & AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
    assert behaviour & AppKit.NSWindowCollectionBehaviorMoveToActiveSpace
