# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The picture and the outline that go with a question (screen/ask_picture.py): made from the picture the operator
already has, never with a password field in it, and gone with the question."""
import io
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's screen code imports macOS frameworks")

try:
    from PIL import Image

    from mint.app import questions
    from mint.core import guard
    from mint.screen import ask_picture, ground, numbers
    from mint.screen import operator as op
    from mint.ui import island as isl
    from mint.ui.effects import fx
    from tests.test_stuck_cards import _build, world  # noqa: F401  (the paused-run fixture)
except ImportError:
    pytest.skip("not this layout", allow_module_level=True)

CLICK = {"action": "click", "element": 1, "thought": "press it"}


def button(box=(300, 200, 70, 24), label="Delete", **more):
    return {"id": 1, "label": label, "role": "AXButton", "kind": "button", "box": box, "enabled": True,
            "interactive": True, "ref": "r1", "subrole": "", "in_dialog": False, **more}


def shot_with(elements, alone=True, **inv):
    shot = op.Shot(1, Image.new("RGB", (640, 400), (230, 230, 230)), (0.0, 0.0), 1.0, (640, 400), 0, "Notes", "Done")
    shot.pid, shot.alone = 4242, alone
    shot.elements = [(e["id"], e["kind"], e["label"], (e["box"][0] + e["box"][2] / 2, e["box"][1] + e["box"][3] / 2), e)
                     for e in elements]
    shot.inv = {"window": (0, 0, 640, 400), "elements": elements, "truncated": "", "web_pending": False, **inv}
    return shot


def test_a_crop_round_the_control_outlined_from_the_picture_at_hand():
    picture = ask_picture.build(CLICK, shot_with([button()]))
    image = Image.open(io.BytesIO(picture.png))
    assert image.size == (ask_picture.WIDTH * 2, ask_picture.HEIGHT * 2) and picture.name == "Delete"
    assert picture.box == (300, 200, 70, 24) and picture.ref == "r1"
    assert any(c[1] == ask_picture.INK for c in image.getcolors(100_000))


def test_no_picture_with_a_password_field_in_it():
    secret = {"id": 2, "label": "Password", "role": "AXTextField", "subrole": "AXSecureTextField",
              "box": (300, 170, 200, 22), "kind": "text field", "interactive": True}
    assert ask_picture.build(CLICK, shot_with([button(), secret])) is None
    far = dict(secret, box=(20, 10, 100, 20))                   # elsewhere in the window: not in the picture
    assert ask_picture.build(CLICK, shot_with([button(), far])) is not None


@pytest.mark.parametrize("change", [{"truncated": "stopped after 1 s"}, {"web_pending": True}, {"window": None}])
def test_no_picture_when_a_password_field_cannot_be_ruled_out(change):
    assert ask_picture.build(CLICK, shot_with([button()], **change)) is None


def test_no_picture_of_other_apps_or_for_typing():
    assert ask_picture.build(CLICK, shot_with([button()], alone=False)) is None
    assert ask_picture.build({"action": "key", "keys": "cmd+delete"}, shot_with([button()])) is None


def test_the_crop_stays_inside_the_window():
    left, top, w, h = ask_picture.area_for((0, 0, 60, 20), (0, 0, 640, 400))
    assert (left, top) == (0, 0) and w / h == pytest.approx(ask_picture.WIDTH / ask_picture.HEIGHT)
    assert ask_picture.area_for((0, 0, 900, 20), (0, 0, 640, 400)) is None


@pytest.fixture
def paused(world, monkeypatch):  # noqa: F811
    outlines = []
    monkeypatch.setattr(op, "capture", lambda *a, **k: shot_with([button()]))
    monkeypatch.setattr(ask_picture, "outline", lambda box, pid, ref, open_: outlines.append((box, open_)))
    return world, outlines


def test_the_needs_you_card_shows_it_and_it_goes_with_the_question(paused):
    world, outlines = paused
    run, _ = world.pause()
    assert run.state == "needs_user"
    ask = questions.waiting()[0]
    assert ask["picture"] is not None and outlines[0][0] == (300, 200, 70, 24) and outlines[0][1]()
    scene = isl.AskScene()
    view, buttons, words = _build(scene)
    images = [v for v in view.subviews() if type(v).__name__ == "NSImageView" and v.frame().size.width > 100]
    assert len(images) == 1 and "Delete" in str(images[0].accessibilityLabel())
    assert set(buttons) == {"Yes", "No", "Close", "Type an answer"} and "Delete" in words
    with_picture = scene.size()[1]
    scene.ask = {**scene.ask, "picture": None}
    assert with_picture - scene.size()[1] == ask_picture.HEIGHT + 8
    op.stop()
    assert not outlines[0][1]() and scene.provide(time.time()) is None
    assert scene.ask.get("picture") is None and not op.asking()


def test_a_newer_question_takes_the_older_ones_outline_down(paused):
    world, outlines = paused
    world.pause()
    assert outlines[0][1]()
    world.pause(action={"action": "ask", "question": "Which folder?"})
    assert questions.waiting()[0]["picture"] is None and not outlines[0][1]()


def test_closing_a_card_moves_the_outline_to_the_next_ones_control(paused):
    world, outlines = paused
    first, _ = world.pause()
    second, _ = world.pause()
    assert not outlines[0][1]() and outlines[1][1]()
    scene = isl.AskScene()
    scene.provide(time.time())
    scene.close(scene.ask)
    scene.provide(time.time())
    for _ in range(200):
        if len(outlines) > 2:
            break
        time.sleep(0.01)
    assert not outlines[1][1]() and len(outlines) == 3 and outlines[2][1]()
    assert len(op.asking()) == 2                                          # the closed one can still be answered


def test_a_question_without_a_click_has_no_picture(paused):
    world, outlines = paused
    world.pause(action={"action": "ask", "question": "Which folder?"})
    assert questions.waiting()[0]["picture"] is None and not outlines


def test_the_outline_only_when_the_control_can_be_seen(monkeypatch):
    drawn = []
    monkeypatch.setattr(fx, "built", True)
    monkeypatch.setattr(fx, "ask_outline", lambda box: drawn.append(box))
    monkeypatch.setattr(fx, "clear_ask_outline", lambda: drawn.append("off"))
    monkeypatch.setattr(ask_picture, "TICK", 0.01)
    monkeypatch.setattr(ground, "owner_at", lambda x, y: 999)          # another window over it
    monkeypatch.setattr(ground.axkit, "frame", lambda ref: (10, 10, 40, 20))
    ask_picture.outline((10, 10, 40, 20), 77, "ref", lambda: True)
    assert drawn == []
    monkeypatch.setattr(ground, "owner_at", lambda x, y: 77)
    ask_picture.outline((10, 10, 40, 20), 77, None, lambda: True)      # found by sight: a scroll would go unseen
    assert drawn == []
    open_ = [True]
    ask_picture.outline((10, 10, 40, 20), 77, "ref", lambda: open_[0])
    open_[0] = False
    for _ in range(200):
        if "off" in drawn:
            break
        time.sleep(0.01)
    assert drawn == [(10, 10, 40, 20), "off"]


def test_the_guards_question_outlines_the_control_while_open(monkeypatch):
    seen = []
    monkeypatch.setattr(ask_picture, "outline_call", lambda name, args, open_: seen.append((name, open_)))
    monkeypatch.setattr(guard, "ask", lambda danger, who: seen[0][1]())        # True while it is asking
    assert guard.check_sync("ui_act", {"action": "click", "target": "Delete"}, "Mint") == ""
    assert seen[0][0] == "ui_act" and not seen[0][1]()


def test_the_guard_finds_only_a_certain_control(monkeypatch):
    class App:
        def processIdentifier(self):
            return 5
    monkeypatch.setattr(ground, "front_app", App)
    monkeypatch.setattr(ground, "is_own", lambda app: False)
    monkeypatch.setattr(numbers, "current", lambda: None)
    monkeypatch.setattr(ground, "inventory", lambda app, **k: {"pid": 5, "elements": [button()], "dialog": None,
                                                                "window": (0, 0, 640, 400)})
    assert ask_picture.find({"target": "Delete"}) == ((300, 200, 70, 24), 5, "r1")
    assert ask_picture.find({"target": "Archive"}) is None


def test_the_crop_takes_in_the_words_on_the_same_row():
    name = {"id": 2, "label": "sam@example.com", "role": "AXStaticText", "box": (60, 204, 110, 16), "kind": "text"}
    row = ask_picture.with_row((300, 200, 70, 24), [button(), name])
    assert row == (60, 200, 310, 24)
    left, _, width, _ = ask_picture.area_for(row, (0, 0, 640, 400), room=28)
    assert left <= 60 and left + width >= 370
    far = dict(name, box=(300, 300, 110, 16))                                  # another row
    assert ask_picture.with_row((300, 200, 70, 24), [button(), far]) == (300, 200, 70, 24)


def test_a_batch_shows_its_risky_click():
    other = button((40, 40, 60, 24), "Edit", id=2, ref="r2")
    batch = {"action": "steps", "steps": [{"action": "click", "element": 2}, {"action": "click", "element": 1}]}
    assert ask_picture.build(batch, shot_with([button(), other])).name == "Delete"


def test_a_batch_never_shows_a_harmless_click_for_a_risky_menu_command():
    other = button((40, 40, 60, 24), "Search", id=2, ref="r2")
    click = {"action": "click", "element": 2}
    batch = {"action": "steps", "steps": [click, {"action": "menu", "path": "File > Delete All"}]}
    assert ask_picture.build(batch, shot_with([button(), other])) is None
    later = {"action": "steps", "steps": [{"action": "menu", "path": "File > Delete All"}, {"action": "click", "element": 1}]}
    assert ask_picture.build(later, shot_with([button(), other])) is None        # the command comes first
    unsure = {"action": "steps", "risky": True, "steps": [click, {"action": "key", "keys": "return"}]}
    assert ask_picture.build(unsure, shot_with([button(), other])) is None       # which of them is not said
    assert ask_picture.build({"action": "steps", "risky": True, "steps": [click]}, shot_with([button(), other])).name == "Search"
