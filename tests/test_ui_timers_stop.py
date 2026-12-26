# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A window that is put away keeps no repeating timer."""
from __future__ import annotations

import sys
import types

import pytest

if sys.platform != "darwin":
    pytest.skip("AppKit", allow_module_level=True)


class Timer:
    stopped = False

    def invalidate(self):
        self.stopped = True


def test_a_closed_image_card_stops_looking(monkeypatch):
    from mint.ui import image_card
    monkeypatch.setattr(image_card.AppHelper, "callLater", lambda seconds, fn: fn())
    card = image_card.ImageCard()
    timer = card.ticker = Timer()
    card.opened = True
    card._images = {'/tmp/a.png': object()}
    card.panel = types.SimpleNamespace(orderOut_=lambda sender: None)
    card.card = types.SimpleNamespace(layer=lambda: types.SimpleNamespace(removeAnimationForKey_=lambda key: None))
    card._morph = lambda on: None
    card._orb_alpha = lambda *a: None
    card.close()
    assert timer.stopped and card.ticker is None and not card._images


def test_the_hidden_critter_stage_stops_looking(monkeypatch):
    from mint.ui import critters
    monkeypatch.setattr(critters.AppHelper, "callLater", lambda seconds, fn: fn())
    stage = critters.Stage()
    timer = stage._timer = Timer()
    stage._showing = True
    stage.window = types.SimpleNamespace(orderOut_=lambda sender: None)
    stage.toy = types.SimpleNamespace(vanish=lambda: None, close=lambda force=False: None)
    stage._maybe_hide()
    assert timer.stopped and stage._timer is None


def test_the_hidden_music_card_stops_looking():
    from mint.ui import music_player
    card = music_player.MusicPlayer()
    timer = card.timer = Timer()
    card.opened = False
    card.tick()
    assert timer.stopped and card.timer is None
