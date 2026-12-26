# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors
"""mint/screen/stale.py: right before acting, is the target still what the model saw? Accessibility and the screen
are faked: pictures are drawn here."""
import types

import pytest
from PIL import Image, ImageDraw

from mint.screen import axkit, stale


def screen(label="Save", at=(100, 100), extra=None, fill=(255, 255, 255)) -> Image.Image:
    """A 400x300 window with a button (top-left `at`, 80x30) on it."""
    image = Image.new("RGB", (400, 300), fill)
    draw = ImageDraw.Draw(image)
    draw.rectangle((at[0], at[1], at[0] + 80, at[1] + 30), fill=(225, 225, 230), outline=(150, 150, 150))
    draw.text((at[0] + 24, at[1] + 9), label, fill=(20, 20, 20))
    if extra:
        extra(draw)
    return image


CENTRE = (140.0, 115.0)


@pytest.fixture
def world(monkeypatch):
    """What is on the fake screen now, and the fake control behind `ref`."""
    w = types.SimpleNamespace(now=screen(), error=0, frame=(100.0, 100.0, 80.0, 30.0),
                              attrs={"AXRole": "AXButton", "AXTitle": "Save", "AXEnabled": True}, grabs=0)

    def grab(shot, area):
        w.grabs += 1
        x, y, width, height = area
        return w.now.crop((x, y, x + width, y + height)).resize((int(width) * 2, int(height) * 2), Image.NEAREST)   # a sharp 2x screen

    monkeypatch.setattr(stale, "_grab", grab)
    monkeypatch.setattr(stale, "_error", lambda ref: w.error)
    monkeypatch.setattr(axkit, "bound", lambda el, seconds=2.0: el)
    monkeypatch.setattr(axkit, "attr", lambda el, name: w.attrs.get(name))
    monkeypatch.setattr(axkit, "frame", lambda el: w.frame)
    return w


def shot(image=None, **kw):
    return types.SimpleNamespace(image=image or screen(), origin=(0.0, 0.0), scale=1.0, size=(400, 300), pid=200,
                                 window_id=7, alone=True, app="Acme", title="Order", **kw)


def button(**kw):
    return {"ref": "ref", "role": "AXButton", "kind": "button", "label": "Save", "enabled": True,
            "box": (100.0, 100.0, 80.0, 30.0), **kw}


def test_an_unchanged_button_is_ok(world):
    found = stale.check(shot(), button())
    assert found.status == stale.OK and found.ok and found.point == CENTRE and found.ms >= 0


def test_a_button_that_moved_gives_the_new_centre(world):
    world.frame, world.now = (100.0, 160.0, 80.0, 30.0), screen(at=(100, 160))
    found = stale.check(shot(), button())
    assert found.status == stale.MOVED and found.ok and found.point == (140.0, 175.0)


def test_a_point_on_a_moved_control_keeps_its_place_on_it(world):
    world.frame, world.now = (130.0, 100.0, 80.0, 30.0), screen(at=(130, 100))
    assert stale.check(shot(), button(), point=(110.0, 105.0)).point == (140.0, 105.0)


def test_a_gone_control_is_changed_and_says_so(world):
    world.error, world.now = -25202, screen(label="", at=(0, 250))
    found = stale.check(shot(), button())
    assert found.status == stale.CHANGED and not found.ok and "gone" in found.reason and "Save" in found.reason


def test_a_rebuilt_control_that_looks_the_same_is_ok(world):
    world.error = -25202
    assert stale.check(shot(), button()).status == stale.OK


def test_a_relabelled_control_is_changed(world):
    world.attrs["AXTitle"] = "Delete"
    found = stale.check(shot(), button())
    assert found.status == stale.CHANGED and "Delete" in found.reason


def test_a_greyed_out_control_is_changed(world):
    world.attrs["AXEnabled"] = False
    assert "greyed out" in stale.check(shot(), button()).reason


def test_a_dialog_drawn_over_the_control_is_changed(world):
    world.now = screen(extra=lambda d: (d.rectangle((60, 60, 260, 220), fill=(60, 60, 70)),
                                        d.text((110, 110), "Discard changes?", fill=(255, 255, 255))))
    found = stale.check(shot(), button())
    assert found.status == stale.CHANGED and "over it" in found.reason


def test_a_half_scrolled_control_is_not_moved(world):
    world.frame = (100.0, 80.0, 80.0, 50.0)        # the box held only the visible 30 points of it
    assert stale.check(shot(), button()).status == stale.OK


def test_a_busy_app_is_ok(world):
    world.error, world.attrs = -25204, {}
    assert stale.check(shot(), button()).status == stale.OK


def test_the_same_point_is_ok(world):
    assert stale.check(shot(), CENTRE).status == stale.OK and world.grabs == 1


def test_a_caret_and_a_hover_highlight_are_forgiven(world):
    world.now = screen(extra=lambda d: d.line((150, 104, 150, 122), fill=(0, 0, 0), width=2))
    assert stale.check(shot(), CENTRE).status == stale.OK
    world.now = Image.eval(screen(), lambda v: max(0, v - 22))
    assert stale.check(shot(), CENTRE).status == stale.OK


def test_antialiasing_noise_and_a_one_pixel_shift_are_forgiven(world):
    world.now = screen(at=(101, 100))
    assert stale.check(shot(), CENTRE).status == stale.OK
    noisy = screen()
    for x in range(0, 400, 3):
        for y in range(0, 300, 3):
            noisy.putpixel((x, y), tuple(max(0, v - 12) for v in noisy.getpixel((x, y))))
    world.now = noisy
    assert stale.check(shot(), CENTRE).status == stale.OK


def test_another_word_at_that_point_is_changed(world):
    world.now = screen(label="Remove")
    found = stale.check(shot(), CENTRE)
    assert found.status == stale.CHANGED and "changed" in found.reason


def test_a_list_row_that_moved_under_a_point_is_changed(world):
    world.now = screen(at=(100, 134))
    assert stale.check(shot(), CENTRE).status == stale.CHANGED


def test_a_shot_that_was_scaled_down_maps_back(world):
    small = screen().resize((200, 150), Image.LANCZOS)
    seen = shot(small)
    seen.scale, seen.size = 2.0, (200, 150)
    assert stale.check(seen, CENTRE).status == stale.OK
    world.now = screen(extra=lambda d: d.rectangle((110, 100, 170, 130), fill=(10, 90, 200)))
    assert stale.check(seen, CENTRE).status == stale.CHANGED


def test_it_fails_open(world, monkeypatch):
    def boom(*a):
        raise RuntimeError("no screen")

    monkeypatch.setattr(stale, "_grab", boom)
    assert stale.check(shot(), CENTRE).status == stale.OK
    monkeypatch.setattr(stale, "_error", boom)
    assert stale.check(shot(), button()).status == stale.OK
    assert stale.check(None, None).status == stale.OK


def test_no_fair_picture_is_no_verdict(world):
    world.now = screen(label="Remove")
    seen = shot()
    seen.title = "Order [no picture: its window hasn't drawn yet - work from the element list]"
    assert stale.check(seen, CENTRE).status == stale.OK and world.grabs == 0
