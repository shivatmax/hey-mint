# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Where drawn cards go on screen (card_desk.py, pure): the screen the user is on, centred and readable, never under
the menu bar or the notch, several side by side or cascaded, at most a few open, dragged anywhere."""
import pytest

from mint.ui import card_desk as desk

SCREEN = (0.0, 0.0, 1440.0, 875.0)              # a MacBook's visible frame (Cocoa: y up, menu bar above it)


def _inside(frame, outer):
    x, y, w, h = frame
    ox, oy, ow, oh = outer
    return x >= ox - 0.5 and y >= oy - 0.5 and x + w <= ox + ow + 0.5 and y + h <= oy + oh + 0.5


def _overlap(a, b):
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def test_the_card_opens_on_the_screen_with_the_pointer():
    frames = [(0, 0, 1440, 900), (1440, -200, 2560, 1440)]
    assert desk.pick_screen(frames, (2000, 300)) == 1
    assert desk.pick_screen(frames, (100, 100)) == 0
    assert desk.pick_screen(frames, (-500, -500)) == 0            # nowhere: the main screen
    assert desk.pick_screen([], (0, 0)) == -1


def test_cards_are_scaled_up_to_read_but_never_taller_than_the_screen():
    z = desk.zoom_for(SCREEN, 420, [300])
    assert 1.25 <= z <= desk.MAX_ZOOM
    tall = desk.zoom_for(SCREEN, 420, [520])
    assert 520 * tall <= SCREEN[3] * 0.8
    small = desk.zoom_for((0, 0, 800, 500), 420, [520])
    assert small >= desk.MIN_ZOOM and 420 * small <= 800


def test_one_card_sits_in_the_middle_below_the_menu_bar_and_notch():
    (x, y), = desk.arrange(SCREEN, [(588, 400)])
    assert x == pytest.approx((1440 - 588) / 2)
    assert y + 400 <= 875 - desk.EDGE
    assert abs((y + 200) - 875 / 2) < 60                         # about the middle
    (x, y), = desk.arrange(SCREEN, [(588, 400)], top=700)       # the island hangs to 700: under it
    assert y + 400 <= 700 - desk.EDGE


def test_two_cards_sit_side_by_side_three_cascade_with_titles_showing():
    two = desk.arrange(SCREEN, [(588, 400), (588, 300)])
    frames = [(x, y, w, h) for (x, y), (w, h) in zip(two, [(588, 400), (588, 300)])]
    assert not _overlap(*frames) and all(_inside(f, SCREEN) for f in frames)
    assert frames[0][0] < frames[1][0]                            # the older on the left
    sizes = [(588, 400)] * 3
    three = desk.arrange(SCREEN, sizes)
    frames = [(x, y, w, h) for (x, y), (w, h) in zip(three, sizes)]
    assert all(_inside(f, SCREEN) for f in frames)
    for older, newer in zip(frames, frames[1:]):                  # each older card's title strip stays visible
        assert older[1] + older[3] - (newer[1] + newer[3]) >= 36 or older[0] + older[2] < newer[0]


def test_at_most_three_open_the_oldest_goes_and_moved_cards_stay_put():
    d = desk.Desk()
    assert d.open("a", (500, 300)) == [] and d.open("b", (500, 300)) == [] and d.open("c", (500, 300)) == []
    assert d.open("d", (500, 300)) == ["a"]
    assert d.keys() == ["b", "c", "d"]
    d.moved("c")
    assert set(d.placed(SCREEN)) == {"b", "d"}                     # c stays where the user put it
    d.close("b")
    d.close("nope")
    assert d.keys() == ["c", "d"]


def test_dragging_moves_the_card_and_keeps_it_reachable():
    assert desk.drag((100, 100), (150, 150), (400, 120), (300, 200), [SCREEN]) == (350, 70)
    x, y = desk.drag((100, 100), (150, 150), (5000, 5000), (300, 200), [SCREEN])
    assert x <= 1440 - desk.GRIP and y <= 875 - 200 + 0.5 + desk.GRIP   # a strip of it stays on screen to grab
    assert desk.is_drag((10, 10), (12, 11)) is False and desk.is_drag((10, 10), (20, 10)) is True
