# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A display plugged in or out changes the notch's size: what sits beside the camera moves with it."""
from __future__ import annotations

import sys
import types

import pytest

if sys.platform != "darwin":
    pytest.skip("AppKit", allow_module_level=True)

from mint.ui import gfx, notch  # noqa: E402


class Layer:
    def __init__(self, x=0.0, y=0.0):
        self.at = types.SimpleNamespace(x=x, y=y)

    def position(self):
        return self.at

    def setPosition_(self, at):
        self.at = types.SimpleNamespace(x=at.x, y=at.y)


def test_the_face_and_the_icon_follow_a_narrower_notch(monkeypatch):
    nw, nh = 185.0, 32.0                                   # the MacBook's own notch
    face = (notch.WIN_W / 2 - nw / 2 - notch.WING / 2 + 3, notch.WIN_H - nh / 2)
    ind = (notch.WIN_W / 2 + nw / 2 + notch.WING / 2 - 3, notch.WIN_H - nh / 2)
    n = object.__new__(notch.Notch)
    n.nw, n.nh, n.size, n.face_center, n.ind_center, n._face_where = nw, nh, (nw + 2 * notch.WING, nh), face, ind, "wing"
    n.face_host, n.ring, n.glyph, n.rest_dot_layer = Layer(*face), Layer(*ind), Layer(*ind), Layer()
    n.bars = [Layer(ind[0] - 7.5, ind[1])]
    n.panel = types.SimpleNamespace(setFrame_display_=lambda *a: None)
    drawn = []
    n._resize = lambda w, h, **kwargs: drawn.append((w, h, n.size))
    monkeypatch.setattr(gfx, "kick", lambda: None)
    monkeypatch.setattr(notch, "geometry", lambda: (None, 960.0, 1080.0, 150.0, 24.0, False))    # the lid closed

    n._moved()

    left = notch.WIN_W / 2 - 150 / 2 - notch.WING / 2 + 3
    right = notch.WIN_W / 2 + 150 / 2 + notch.WING / 2 - 3
    assert (n.face_host.at.x, n.face_host.at.y) == (left, notch.WIN_H - 12)
    assert (n.ring.at.x, n.glyph.at.y, n.bars[0].at.x) == (right, notch.WIN_H - 12, right - 7.5)
    assert drawn == [(150 + 2 * notch.WING, 24.0, (0, 0))]
    # the little Mint is inside the shape again
    assert left > notch.WIN_W / 2 - 150 / 2 - notch.WING
