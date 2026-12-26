# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A window that is made again for every question is let go again."""
from __future__ import annotations

import gc
import sys
import weakref

import pytest

if sys.platform != "darwin":
    pytest.skip("AppKit", allow_module_level=True)

import objc  # noqa: E402


@pytest.mark.parametrize("approval", [True, False])
def test_a_closed_answer_window_is_freed(approval):
    from mint.ui import answer_window
    with objc.autorelease_pool():
        window = answer_window.build({"id": ("1", 1), "title": "Delete files", "question": "Delete 3 files?",
                                      "approval": approval, "source": ""})
        kept = weakref.ref(window)
        window.panel.close()
        del window
    gc.collect()
    assert kept() is None
