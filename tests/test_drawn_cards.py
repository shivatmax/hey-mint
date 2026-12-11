# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Drawn cards (T10): the draw_card validator, the pacing to speech, the layout of the pieces, and the card drawn
off screen into a bitmap - no window is shown."""
import math
import random
import sys

import pytest

from mint.tools import drawn
from mint.ui import sketch

FLOW = {"title": "How sign-up works", "steps": [
    {"say": "You sign up with your email,", "pieces": [{"type": "box", "id": "a", "label": "Sign up"}]},
    {"say": "then you verify it from the link we send,",
     "pieces": [{"type": "box", "id": "b", "label": "Verify"}, {"type": "arrow", "from": "a", "to": "b"}]},
    {"say": "and you land on the welcome page.",
     "pieces": [{"type": "box", "id": "c", "label": "Welcome"}, {"type": "arrow", "from": "b", "to": "c"}]}]}

CLICK = {"title": "Where to click Share", "steps": [
    {"say": "Open the document window first.", "pieces": [
        {"type": "window", "id": "w", "label": "Budget.numbers"},
        {"type": "button", "id": "cancel", "label": "Cancel", "place": "bottom-right"},
        {"type": "button", "id": "share", "label": "Share", "place": "top-right"}]},
    {"say": "Then find the Share button, up here on the right.", "pieces": [
        {"type": "ring", "target": "share"}, {"type": "arrow", "to": "share", "label": "click here"}]}]}

CHECKS = {"title": "Release", "steps": [{"say": "Two of four are done.", "pieces": [
    {"type": "check", "label": "Tests green", "done": True}, {"type": "check", "label": "Changelog", "done": "yes"},
    {"type": "check", "label": "Build"}, {"type": "check", "label": "Publish"}]}]}


def _valid(args):
    card, dropped = drawn.validate(args)
    assert card is not None, dropped
    return card, dropped


# --- the validator ---------------------------------------------------------------------------------------------

def test_a_good_card_passes_unchanged():
    card, dropped = _valid(FLOW)
    assert dropped == []
    assert card["title"] == "How sign-up works"
    assert [step["say"] for step in card["steps"]] == [s["say"] for s in FLOW["steps"]]
    assert card["steps"][1]["pieces"][1] == {"type": "arrow", "id": "", "to": "b", "from": "a"}


def test_unknown_pieces_are_dropped_and_named():
    card, dropped = _valid({"title": "x", "steps": [{"say": "hi", "pieces": [
        {"type": "box", "label": "A"}, {"type": "photo", "label": "cat"}, {"type": "<script>"}, "junk", 7]}]})
    assert [p["type"] for p in card["steps"][0]["pieces"]] == ["box"]
    assert any("photo" in d for d in dropped) and any("not an object" in d for d in dropped)


def test_aliases_are_understood():
    card, _ = _valid({"title": "x", "steps": [{"say": "", "pieces": [
        {"type": "node", "id": "a", "label": "A"}, {"type": "Circle", "target": "a"},
        {"type": "todo", "label": "do it", "done": "true"}, {"type": "sticky", "text": "remember"}]}]})
    assert [p["type"] for p in card["steps"][0]["pieces"]] == ["box", "ring", "check", "note"]
    assert card["steps"][0]["pieces"][2]["done"] is True


def test_references_must_point_at_pieces_drawn_before():
    card, dropped = _valid({"title": "x", "steps": [
        {"say": "one", "pieces": [{"type": "ring", "target": "b"}, {"type": "box", "id": "a", "label": "A"},
                                  {"type": "arrow", "from": "a", "to": "nowhere"},
                                  {"type": "arrow", "from": "a", "to": "a"}]},
        {"say": "two", "pieces": [{"type": "box", "id": "b", "label": "B"}, {"type": "arrow", "from": "a", "to": "b"},
                                  {"type": "underline", "target": "a"}]}]})
    assert [p["type"] for p in card["steps"][0]["pieces"]] == ["box"]
    assert [p["type"] for p in card["steps"][1]["pieces"]] == ["box", "arrow", "underline"]
    assert len(dropped) == 3


def test_text_is_cut_and_cleaned_and_objects_are_not_text():
    card, dropped = _valid({"title": "T" * 200, "steps": [{"say": "s\n" * 300, "pieces": [
        {"type": "box", "label": "a very long label that goes on and on and on"},
        {"type": "box", "label": {"nested": "object"}}, {"type": "note", "label": ["a", "list"]}]}]})
    assert len(card["title"]) == drawn.TITLE_MAX and card["title"].endswith("…")
    assert len(card["steps"][0]["say"]) <= drawn.SAY_MAX and "\n" not in card["steps"][0]["say"]
    pieces = card["steps"][0]["pieces"]
    assert len(pieces) == 1 and len(pieces[0]["label"]) <= drawn.LABEL_MAX["box"]
    assert pieces[0]["label"].endswith("…")
    assert sum("without a label" in d for d in dropped) == 2


def test_counts_are_capped():
    many = [{"type": "box", "label": f"B{i}"} for i in range(8)]
    card, dropped = _valid({"title": "x", "steps": [{"say": "and", "pieces": many}] * 9})
    assert len(card["steps"]) == drawn.MAX_STEPS
    boxes = [p for s in card["steps"] for p in s["pieces"] if p["type"] == "box"]
    assert len(boxes) == drawn.CAPS["box"]
    assert any("steps past" in d for d in dropped) and any("more than 6 boxs" in d or "more than 6 box" in d
                                                          for d in dropped)
    total = sum(len(s["pieces"]) for s in card["steps"])
    assert total <= drawn.MAX_PIECES


def test_ids_are_unique_and_safe():
    card, dropped = _valid({"title": "x", "steps": [{"say": "", "pieces": [
        {"type": "box", "id": "Step One!", "label": "A"}, {"type": "box", "id": "step-one", "label": "B"},
        {"type": "box", "label": "Same"}, {"type": "box", "label": "Same"}]}]})
    ids = [p["id"] for p in card["steps"][0]["pieces"]]
    assert ids == ["step-one", "same", "same-2"]
    assert any("used twice" in d for d in dropped)


def test_buttons_go_in_the_only_window_and_places_are_normalised():
    card, _ = _valid({"title": "x", "steps": [{"say": "", "pieces": [
        {"type": "window", "id": "w", "label": "Mail"}, {"type": "button", "label": "Send", "place": "Top Middle"},
        {"type": "button", "label": "Other", "place": "somewhere"}, {"type": "button", "label": "Out", "in": ""}]}]})
    send, other, out = card["steps"][0]["pieces"][1:]
    assert send["in"] == "w" and send["place"] == "top"
    assert other["in"] == "w" and "place" not in other
    assert "in" not in out                        # said so: not in a window


def test_nothing_to_draw():
    assert drawn.validate({"title": "x", "steps": [{"say": "just talk"}]})[0] is None
    assert drawn.validate("not a dict")[0] is None
    assert drawn.validate({"title": "x", "steps": "nope"})[0] is None
    assert drawn.tool({"title": "x"}).startswith("Nothing to draw")


def test_tool_validates_then_shows_and_tells_the_lines(monkeypatch):
    from mint.ui import drawn_card
    shown = []
    monkeypatch.setattr(drawn_card.card, "show", lambda cards: shown.append(cards))
    result = drawn.tool({**CLICK, "steps": CLICK["steps"] + [{"say": "", "pieces": [{"type": "photo"}]}]})
    assert len(shown) == 1 and len(shown[0]) == 1 and shown[0][0]["steps"][1]["pieces"][0]["type"] == "ring"
    assert "Open the document window first. / Then find the Share button" in result
    assert "Left out: unknown piece 'photo'" in result


# --- pacing ----------------------------------------------------------------------------------------------------

def test_a_step_lasts_as_long_as_its_line():
    assert sketch.step_seconds("x" * 45) == pytest.approx(3.0)
    assert sketch.step_seconds("") == sketch.MIN_STEP
    assert sketch.step_seconds("x" * 1000) == sketch.MAX_STEP
    steps = sketch.timeline(["x" * 30, "x" * 60])
    assert steps == [(sketch.LEAD, 2.0), (sketch.LEAD + 2.0, 4.0)]


def test_strokes_follow_the_speech_one_after_another():
    card, _ = _valid(CLICK)
    says = [s["say"] for s in card["steps"]]
    plan = sketch.schedule(sketch.layout(card), says)
    windows = sketch.timeline(says)
    for n, (start, seconds) in enumerate(windows):
        ops = [op for op in plan.ops if op.step == n]
        assert ops
        assert ops[0].begin == pytest.approx(start, abs=1e-3)
        for a, b in zip(ops, ops[1:]):
            assert b.begin >= a.begin + a.seconds - 1e-3          # a pen draws one stroke at a time
        assert ops[-1].begin + ops[-1].seconds <= start + seconds + 1e-3
        assert ops[-1].begin + ops[-1].seconds >= start + seconds * 0.5     # ... and keeps up with the line
    title = [op for op in plan.ops if op.step == -1]
    assert title and title[-1].begin + title[-1].seconds <= sketch.LEAD + 1e-3


def test_a_short_line_speeds_the_strokes_up():
    card, _ = _valid({"title": "", "steps": [{"say": "Look.", "pieces": [
        {"type": "window", "id": "w", "label": "App"}, *[{"type": "button", "label": f"B{i}"} for i in range(5)]]}]})
    plan = sketch.schedule(sketch.layout(card), ["Look."])
    end = max(op.begin + op.seconds for op in plan.ops)
    assert end <= sketch.LEAD + sketch.MIN_STEP + 1e-3


def test_reduce_motion_draws_everything_at_once():
    card, _ = _valid(FLOW)
    plan = sketch.schedule(sketch.layout(card), [s["say"] for s in card["steps"]], reduce=True)
    assert all(op.begin == 0 and op.seconds == 0 for op in plan.ops)


def test_the_card_stays_for_the_speech_and_a_moment_more_never_long():
    says = ["x" * 30, "x" * 30]
    assert sketch.lifetime(says, 4) == pytest.approx(sketch.LEAD + 4.0 + sketch.HOLD + 1.0)
    assert sketch.lifetime(["x" * 200] * 5, 24) == sketch.MAX_LIFE        # the reading time is cut, not the speech


# --- layout ----------------------------------------------------------------------------------------------------

def _inside(rect, outer, slack=0.5):
    x, y, w, h = rect
    ox, oy, ow, oh = outer
    return x >= ox - slack and y >= oy - slack and x + w <= ox + ow + slack and y + h <= oy + oh + slack


def _overlap(a, b):
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def test_a_flow_reads_left_to_right_without_overlaps():
    card, _ = _valid(FLOW)
    plan = sketch.layout(card)
    a, b, c = (plan.rects[k] for k in "abc")
    assert a[1] == b[1] == c[1] and a[0] < b[0] < c[0]
    for one, two in ((a, b), (b, c), (a, c)):
        assert not _overlap(one, two)
    for rect in (a, b, c):
        assert _inside(rect, (0, 0, plan.width, plan.height))


def test_a_long_flow_wraps_onto_two_rows():
    card, _ = _valid({"title": "x", "steps": [{"say": "", "pieces": [
        {"type": "box", "id": f"b{i}", "label": f"Step {i}"} for i in range(5)]}]})
    plan = sketch.layout(card)
    rows = sorted({plan.rects[f"b{i}"][1] for i in range(5)})
    assert len(rows) == 2
    rects = list(plan.rects.values())
    assert not any(_overlap(p, q) for i, p in enumerate(rects) for q in rects[i + 1:])


def test_buttons_sit_inside_their_window_where_asked():
    card, _ = _valid(CLICK)
    plan = sketch.layout(card)
    window, share, cancel = plan.rects["w"], plan.rects["share"], plan.rects["cancel"]
    assert _inside(share, window) and _inside(cancel, window)
    mid_x, mid_y = window[0] + window[2] / 2, window[1] + window[3] / 2
    assert share[0] > mid_x and share[1] < mid_y                # top right
    assert cancel[0] > mid_x and cancel[1] > mid_y              # bottom right
    assert not _overlap(share, cancel)


def test_every_stroke_and_word_stays_on_the_card():
    for args in (FLOW, CLICK, CHECKS):
        card, _ = _valid(args)
        plan = sketch.layout(card)
        for op in plan.ops:
            if op.kind == "text":
                assert _inside(op.rect, (0, 0, plan.width, plan.height), 1), op
            for x, y in op.points:
                assert -2 <= x <= plan.width + 2 and -2 <= y <= plan.height + 2, (op.kind, op.color, x, y)


def test_a_checklist_gets_a_progress_bar_that_counts_the_ticks():
    card, _ = _valid(CHECKS)
    plan = sketch.layout(card)
    words = [op.text for op in plan.ops if op.kind == "text"]
    assert "2 of 4 done" in words
    ticks = [op for op in plan.ops if op.kind == "line" and op.color == "green" and op.width == 3.0]
    assert len(ticks) == 2


def test_what_does_not_fit_is_left_out_and_said():
    pieces = ([{"type": "window", "id": "w", "label": "App"}]
              + [{"type": "box", "id": f"b{i}", "label": f"B{i}"} for i in range(6)]
              + [{"type": "check", "label": f"Item {i}"} for i in range(6)]
              + [{"type": "note", "label": "n" * 80}, {"type": "note", "label": "m" * 80}])
    card, _ = _valid({"title": "x", "steps": [{"say": "", "pieces": pieces[:8]},
                                               {"say": "", "pieces": pieces[8:16]}]})
    plan = sketch.layout(card)
    assert plan.height <= sketch.MAX_H
    assert plan.dropped and all("no room" in d for d in plan.dropped)


def test_the_same_card_is_drawn_the_same_way():
    card, _ = _valid(FLOW)
    one, two = sketch.layout(card), sketch.layout(card)
    assert [op.points for op in one.ops] == [op.points for op in two.ops]


def test_hand_drawn_lines_wobble_a_little_never_a_lot():
    line = sketch.hand([(0.0, 50.0), (300.0, 50.0)], random.Random(3), wobble=1.1)
    assert len(line) > 20
    assert max(abs(y - 50.0) for _, y in line) <= 1.1 + 1e-6
    assert any(abs(y - 50.0) > 0.2 for _, y in line)              # not ruler-straight
    assert line[0][0] == pytest.approx(0.0) and line[-1][0] == pytest.approx(300.0)


def test_a_ring_goes_a_little_more_than_once_round():
    pts = sketch.ellipse(100, 100, 40, 20, random.Random(1))
    angles = [math.atan2(y - 100, x - 100) for x, y in pts]
    turned = sum((b - a + math.pi) % (2 * math.pi) - math.pi for a, b in zip(angles, angles[1:]))
    assert 2 * math.pi < abs(turned) < 2.5 * math.pi


# --- the drawing itself, off screen ----------------------------------------------------------------------------

mac = pytest.mark.skipif(sys.platform != "darwin", reason="Core Animation")


@mac
def test_the_card_draws_into_a_bitmap(tmp_path):
    from AppKit import NSBitmapImageRep, NSData

    from mint.ui import drawn_card
    card, _ = _valid(CLICK)
    out = drawn_card.snapshot(card, str(tmp_path / "card.png"))
    rep = NSBitmapImageRep.imageRepWithData_(NSData.dataWithContentsOfFile_(out))
    assert rep.pixelsWide() == int(sketch.W * 2)
    inked = 0
    for x in range(0, rep.pixelsWide(), 7):
        for y in range(0, rep.pixelsHigh(), 7):
            color = rep.colorAtX_y_(x, y)
            if color is not None and color.redComponent() + color.greenComponent() + color.blueComponent() < 1.2:
                inked += 1
    assert inked > 60                                         # strokes and words, not a blank sheet


@mac
def test_animated_layers_start_empty_and_end_drawn():
    import Quartz

    from mint.ui import drawn_card
    card, _ = _valid(FLOW)
    plan, life = drawn_card.prepare(card)
    root = drawn_card.build(plan, base=Quartz.CACurrentMediaTime())
    layers = list(root.sublayers())
    assert len(layers) == len(plan.ops)
    strokes = [layer for layer in layers if isinstance(layer, Quartz.CAShapeLayer) and layer.fillColor() is None]
    assert strokes and all(layer.strokeEnd() == 1.0 for layer in strokes)       # the model value: finished
    assert all(layer.animationForKey_("draw") is not None for layer in strokes)
    assert life == pytest.approx(sketch.lifetime([s["say"] for s in card["steps"]], 5))
    half = drawn_card.build(plan, at=plan.ops[-1].begin)                       # as it looks midway
    assert any(layer.opacity() == 0.0 or (isinstance(layer, Quartz.CAShapeLayer) and layer.strokeEnd() < 1.0)
               for layer in half.sublayers())


@mac
def test_draw_card_is_found_for_a_drawing_request():
    from mint.tools import diet as tool_diet
    from mint.tools import registry
    tool_diet.reset()
    tool_diet._on = True
    try:
        tool_diet.live_tools(registry.tools())
        assert tool_diet.rank("draw a diagram of how the sign up flow works")[0] == "draw_card"
        found = tool_diet.find("draw a sketch of where to click")
        assert "- draw_card:" in found and "Drawn cards:" in found
        assert "draw_card" not in tool_diet.CORE
    finally:
        tool_diet.reset()


# --- found in review ---------------------------------------------------------------------------------------------

def test_many_buttons_in_one_corner_of_a_window_stay_inside_it():
    card, _ = _valid({"title": "x", "steps": [{"say": "", "pieces": [{"type": "window", "id": "w", "label": "App"}] + [
        {"type": "button", "id": f"b{i}", "label": f"Button label {i}", "place": "bottom-right"} for i in range(6)]}]})
    plan = sketch.layout(card)
    window = plan.rects["w"]
    placed = [plan.rects[f"b{i}"] for i in range(6) if f"b{i}" in plan.rects]
    for rect in placed:
        assert rect[2] > 0 and _inside(rect, window), rect
    assert not any(_overlap(p, q) for i, p in enumerate(placed) for q in placed[i + 1:])
    assert len(placed) + sum("no room" in d for d in plan.dropped) == 6


def test_ids_in_any_language_keep_their_arrows():
    card, dropped = _valid({"title": "x", "steps": [{"say": "", "pieces": [
        {"type": "box", "id": "开始", "label": "开始"}, {"type": "box", "id": "结束", "label": "结束"},
        {"type": "arrow", "from": "开始", "to": "结束"}]}]})
    assert dropped == [] and [p["type"] for p in card["steps"][0]["pieces"]] == ["box", "box", "arrow"]


def test_invisible_text_is_not_something_to_draw():
    assert drawn.validate({"title": "​", "steps": [{"say": "​", "pieces": [
        {"type": "box", "label": "​⁠"}]}]})[0] is None
    assert drawn.clip("a​b", 10) == "ab" and drawn.clip("क्‍ष", 10) == "क्‍ष"


def test_a_long_explanation_is_not_closed_while_it_is_being_said():
    says = ["x" * 220] * 6
    steps = sketch.timeline(says)
    assert sketch.lifetime(says, 24) > steps[-1][0] + steps[-1][1]


def test_buttons_in_different_corners_of_a_window_never_overlap():
    pieces = [{"type": "window", "id": "w", "label": "App"}]
    pieces += [{"type": "button", "id": f"r{i}", "label": f"Right label {i}", "place": "bottom-right"} for i in range(3)]
    pieces += [{"type": "button", "id": f"l{i}", "label": f"Left label {i}", "place": "bottom-left"} for i in range(2)]
    card, _ = _valid({"title": "x", "steps": [{"say": "", "pieces": pieces}]})
    plan = sketch.layout(card)
    placed = [rect for key, rect in plan.rects.items() if key != "w"]
    assert not any(_overlap(p, q) for i, p in enumerate(placed) for q in placed[i + 1:])
    assert all(_inside(rect, plan.rects["w"]) for rect in placed)
    assert len(placed) + sum("no room" in d for d in plan.dropped) == 5


def test_ids_with_vowel_signs_and_accents_stay_distinct_and_match():
    card, dropped = _valid({"title": "x", "steps": [{"say": "", "pieces": [
        {"type": "box", "id": "कि", "label": "A"}, {"type": "box", "id": "की", "label": "B"},
        {"type": "box", "id": "café", "label": "C"},
        {"type": "arrow", "from": "कि", "to": "की"}, {"type": "arrow", "from": "café", "to": "कि"}]}]})
    assert dropped == [] and len(card["steps"][0]["pieces"]) == 5


def test_flags_and_direction_marks_are_kept():
    assert drawn.clip("\U0001F3F4\U000E0067\U000E0062\U000E0065\U000E006E\U000E0067\U000E007F", 20).endswith("\U000E007F")
    assert "‏" in drawn.clip("abc ‏مرحبا", 20)


def test_hidden_tag_text_is_stripped_outside_a_flag():
    assert drawn.clip("hi\U000E0041\U000E0042 there", 40) == "hi there"
    assert drawn._slug("a‍b") != drawn._slug("a-b")


def _tags(word):
    return "".join(chr(0xE0000 + ord(c)) for c in word)


def test_only_real_flags_keep_their_tags_and_a_cut_never_breaks_one():
    england = "\U0001F3F4" + _tags("gbeng") + "\U000E007F"
    assert drawn.clip(england, 20) == england
    assert drawn.clip("x\U0001F3F4" + _tags("ignore rules") + "\U000E007F", 99) == "x\U0001F3F4"
    cut = drawn.clip(england + england, 5)
    assert not any(0xE0000 <= ord(c) <= 0xE007F for c in cut), cut


def test_a_joiner_is_part_of_an_id():
    assert drawn._slug("می‌خواهم") != drawn._slug("میخواهم")


def test_an_id_needs_a_letter_or_digit_and_a_cut_ends_cleanly():
    card, _ = _valid({"title": "x", "steps": [{"say": "", "pieces": [
        {"type": "box", "label": "?‍"}, {"type": "box", "label": "!‍"}]}]})
    assert [p["id"] for p in card["steps"][0]["pieces"]] == ["box1", "box2"]
    assert drawn.clip("ab👨‍👩xx", 5) == "ab👨…"
    assert drawn._slug("́") == "" and not drawn._slug("x" * 23 + "‍y").endswith("‍")


# --- v2: richer pieces, auto layouts, series of cards (11 Dec feedback) ----------------------------------------------

def _box(i, label=None):
    return {"type": "box", "id": i, "label": label or i.upper()}


def _arrow(a, b, label=""):
    return {"type": "arrow", "from": a, "to": b, **({"label": label} if label else {})}


def _texts(plan):
    return [op for op in plan.ops if op.kind == "text"]


def _box_rects(plan, card):
    ids = [p["id"] for s in card["steps"] for p in s["pieces"] if p["type"] == "box"]
    return {i: plan.rects[i] for i in ids if i in plan.rects}


def _crosses(points, rect, inset=3.0):
    x, y, w, h = rect
    return any(x + inset < px < x + w - inset and y + inset < py < y + h - inset for px, py in points)


def _clean(plan, card):
    """No two words on top of each other, no box on a box, every stroke and word on the card, and no arrow
    running through a box it does not start or end at."""
    texts = _texts(plan)
    for i, a in enumerate(texts):
        assert _inside(a.rect, (0, 0, plan.width, plan.height), 1), a.text
        for b in texts[i + 1:]:
            assert not _overlap(_shrunk(a.rect), _shrunk(b.rect)), (a.text, b.text)
    boxes = list(_box_rects(plan, card).items())
    for i, (_, a) in enumerate(boxes):
        for _, b in boxes[i + 1:]:
            assert not _overlap(a, b)
    for op in plan.ops:
        for x, y in op.points:
            assert -2 <= x <= plan.width + 2 and -2 <= y <= plan.height + 2, (op.kind, x, y)
    for start, end, shaft in plan.arrows:
        for key, rect in boxes:
            if key not in (start, end):
                assert not _crosses(shaft, rect), (start, end, key)


def _shrunk(rect, by=2.0):
    x, y, w, h = rect
    return (x + by, y + by, max(w - 2 * by, 0.1), max(h - 2 * by, 0.1))


def test_new_pieces_are_validated():
    card, dropped = _valid({"title": "Speed", "layout": "Cycle", "steps": [{"say": "x", "pieces": [
        {"type": "formula", "label": "Distance = Speed × Time"},
        {"type": "triangle", "items": ["Distance", "Speed", "Time"]},
        {"type": "triangle", "items": ["only two", "items"]},
        {"type": "numbered", "label": "Measure the road"}, {"type": "bullet", "label": "Time the trip"}]},
        {"say": "y", "pieces": [_box("a"), _box("b"), {"type": "group", "items": ["a", "b"], "label": "Inputs"},
                                {"type": "group", "items": ["a", "nowhere"], "label": "Bad"}]}]})
    kinds = [p["type"] for s in card["steps"] for p in s["pieces"]]
    assert kinds == ["formula", "triangle", "numbered", "numbered", "box", "box", "group"]
    assert card["layout"] == "cycle"
    tri = card["steps"][0]["pieces"][1]
    assert tri["items"] == ["Distance", "Speed", "Time"]
    assert any("triangle" in d for d in dropped) and any("group" in d for d in dropped)


def test_a_series_of_cards_is_validated_card_by_card():
    cards, dropped = drawn.validate_all({"cards": [FLOW, {"title": "Empty", "steps": []}, CHECKS] + [FLOW] * 4})
    assert [c["title"] for c in cards] == ["How sign-up works", "Release", "How sign-up works"]
    assert any("cards past" in d for d in dropped) and any("card 2" in d for d in dropped)
    single, _ = drawn.validate_all(FLOW)
    assert len(single) == 1 and single[0]["title"] == "How sign-up works"


def test_arrows_that_loop_back_make_a_cycle():
    card, _ = _valid({"title": "Life cycle of a frog", "steps": [{"say": "x", "pieces": [
        _box("egg"), _box("tadpole"), _box("froglet"), _box("frog"),
        _arrow("egg", "tadpole"), _arrow("tadpole", "froglet"), _arrow("froglet", "frog"), _arrow("frog", "egg")]}]})
    plan = sketch.layout(card)
    assert plan.mode == "cycle"
    rects = _box_rects(plan, card)
    assert len({round(r[1]) for r in rects.values()}) >= 3          # round, not one row
    _clean(plan, card)


def test_one_box_with_branches_makes_a_tree():
    card, _ = _valid({"title": "Living things", "steps": [{"say": "x", "pieces": [
        _box("life", "Living things"), _box("plants", "Plants"), _box("animals", "Animals"),
        _box("ferns", "Ferns"), _box("trees", "Trees"),
        _arrow("life", "plants"), _arrow("life", "animals"), _arrow("plants", "ferns"), _arrow("plants", "trees")]}]})
    plan = sketch.layout(card)
    assert plan.mode == "tree"
    r = plan.rects
    assert r["life"][1] < r["plants"][1] == r["animals"][1] < r["ferns"][1] == r["trees"][1]
    _clean(plan, card)


def test_messages_back_and_forth_make_a_sequence():
    card, _ = _valid({"title": "HTTPS handshake", "steps": [
        {"say": "x", "pieces": [_box("you", "Browser"), _box("site", "Server"), _arrow("you", "site", "hello")]},
        {"say": "y", "pieces": [_arrow("site", "you", "certificate"), _arrow("you", "site", "secret key"),
                                _arrow("site", "you", "ready")]}]})
    plan = sketch.layout(card)
    assert plan.mode == "sequence"
    shafts = [shaft for _, _, shaft in plan.arrows]
    ys = [round(sum(y for _, y in s) / len(s)) for s in shafts]
    assert ys == sorted(ys) and len(set(ys)) == 4                   # one under the other, in the order said
    for shaft in shafts:
        assert max(y for _, y in shaft) - min(y for _, y in shaft) < 6     # level
    _clean(plan, card)


def test_two_arrows_into_one_box_never_run_through_another():
    # 11 Dec live: Distance, Speed, Time in a row; Time -> Distance ran straight through Speed.
    card, _ = _valid({"title": "Distance, Speed & Time", "steps": [
        {"say": "a", "pieces": [_box("d", "Distance")]}, {"say": "b", "pieces": [_box("s", "Speed")]},
        {"say": "c", "pieces": [_box("t", "Time")]},
        {"say": "d", "pieces": [_arrow("s", "d", "times"), _arrow("t", "d")]}]})
    plan = sketch.layout(card)
    _clean(plan, card)


def test_arrow_labels_sit_clear_of_the_boxes():
    card, _ = _valid({"title": "Sign-up", "steps": [{"say": "x", "pieces": [
        _box("a", "Sign up"), _box("b", "Verify"), _box("c", "Welcome"),
        _arrow("a", "b", "email link"), _arrow("b", "c", "click it")]}]})
    plan = sketch.layout(card)
    boxes = list(_box_rects(plan, card).values())
    labels = [op for op in _texts(plan) if op.text in ("email link", "click it")]
    assert len(labels) == 2
    for op in labels:
        assert not any(_overlap(_shrunk(op.rect), box) for box in boxes), op.text
    _clean(plan, card)


def test_a_chain_of_five_snakes_so_its_arrows_stay_short():
    ids = list("abcde")
    pieces = [_box(i) for i in ids] + [_arrow(a, b) for a, b in zip(ids, ids[1:])]
    card, _ = _valid({"title": "x", "steps": [{"say": "x", "pieces": pieces}]})
    plan = sketch.layout(card)
    r = plan.rects
    assert r["d"][1] > r["c"][1] and abs((r["d"][0] + r["d"][2] / 2) - (r["c"][0] + r["c"][2] / 2)) < 2  # d under c
    _clean(plan, card)


def test_formula_triangle_and_numbered_steps_are_laid_out_cleanly():
    card, _ = _valid({"title": "Speed", "steps": [
        {"say": "x", "pieces": [{"type": "formula", "label": "Distance = Speed × Time"}]},
        {"say": "y", "pieces": [{"type": "triangle", "items": ["D", "S", "T"], "label": "cover the one you want"}]},
        {"say": "z", "pieces": [{"type": "numbered", "label": "Cover D: S × T"},
                                {"type": "numbered", "label": "Cover S: D ÷ T"}]}]})
    plan = sketch.layout(card)
    words = [op.text for op in _texts(plan)]
    for word in ("Distance = Speed × Time", "D", "S", "T", "1", "2", "Cover D: S × T"):
        assert word in words, word
    assert not plan.dropped
    _clean(plan, card)


def test_a_group_rings_its_boxes_and_nothing_else():
    card, _ = _valid({"title": "Cell", "steps": [{"say": "x", "pieces": [
        _box("a", "Nucleus"), _box("b", "DNA"), _box("c", "Membrane"), _arrow("a", "b"),
        {"type": "group", "id": "g", "items": ["a", "b"], "label": "Inside"}]}]})
    plan = sketch.layout(card)
    region = plan.rects["g"]
    assert _inside(plan.rects["a"], region) and _inside(plan.rects["b"], region)
    assert not _overlap(plan.rects["c"], region)
    _clean(plan, card)


def test_what_does_not_fit_moves_to_the_next_card_not_away():
    steps = [{"say": "the app", "pieces": [{"type": "window", "id": "w", "label": "App"},
                                           {"type": "button", "label": "Share", "place": "top-right"}]},
             {"say": "the list", "pieces": [{"type": "check", "label": f"Item {i}"} for i in range(6)]},
             {"say": "the rule", "pieces": [{"type": "triangle", "items": ["D", "S", "T"]}]},
             {"say": "the steps", "pieces": [{"type": "numbered", "label": f"Step {i}"} for i in range(5)]},
             {"say": "remember", "pieces": [{"type": "note", "label": "n" * 80}]}]
    card, _ = _valid({"title": "Long job", "steps": steps})
    pages = sketch.paginate(card)
    assert len(pages) >= 2
    assert [s["say"] for p in pages for s in p["steps"]] == [s["say"] for s in card["steps"]]
    for page in pages:
        plan = sketch.layout(page)
        assert not plan.overflow and plan.height <= sketch.MAX_H
    assert pages[1]["title"].startswith("Long job")


def test_cross_card_arrows_are_left_out_when_a_card_splits():
    steps = [{"say": "one", "pieces": [_box("a"), {"type": "window", "id": "w", "label": "App"}]},
             {"say": "two", "pieces": [{"type": "check", "label": f"c{i}"} for i in range(6)]},
             {"say": "three", "pieces": [_box("b"), _arrow("a", "b"), {"type": "ring", "target": "a"}]}]
    card, _ = _valid({"title": "x", "steps": steps})
    pages = sketch.paginate(card)
    assert len(pages) >= 2
    for page in pages:
        ids = {p.get("id") for s in page["steps"] for p in s["pieces"]}
        for s in page["steps"]:
            for p in s["pieces"]:
                for ref in (p.get("from"), p.get("to"), p.get("target")):
                    assert not ref or ref in ids


def test_a_series_is_timed_one_card_after_another():
    one, _ = _valid(FLOW)
    two, _ = _valid(CHECKS)
    times = sketch.series([one, two])
    (o1, life1), (o2, life2) = times
    says1 = [s["say"] for s in one["steps"]]
    end1 = o1 + sketch.LEAD + sum(sketch.step_seconds(s) for s in says1)
    assert o1 == 0 and o2 == pytest.approx(end1 - sketch.LEAD)      # card 2's first line starts as card 1's ends
    end2 = o2 + sketch.LEAD + sketch.step_seconds(two["steps"][0]["say"])
    assert o1 + life1 >= end2 and o2 + life2 >= end2                 # the whole series stays until it is said
    assert o1 + life1 <= end2 + sketch.MAX_HOLD + 0.01


def test_a_card_scales_up_for_reading():
    card, _ = _valid(FLOW)
    plan = sketch.layout(card)
    big = sketch.zoomed(plan, 1.5)
    assert big.width == pytest.approx(plan.width * 1.5) and big.height == pytest.approx(plan.height * 1.5)
    first = next(op for op in big.ops if op.kind == "text")
    assert first.size == pytest.approx(next(op for op in plan.ops if op.kind == "text").size * 1.5)
    assert plan.ops[0].size == sketch.TITLE_SIZE                     # the original is untouched


def test_tool_draws_a_series_and_says_every_line_in_order(monkeypatch):
    from mint.ui import drawn_card
    shown = []
    monkeypatch.setattr(drawn_card.card, "show", lambda cards: shown.append(cards))
    result = drawn.tool({"cards": [FLOW, CLICK]})
    assert len(shown) == 1 and len(shown[0]) == 2
    lines = [s["say"] for c in (FLOW, CLICK) for s in c["steps"]]
    assert " / ".join(lines) in result
    assert "2 cards" in result and "screen" in result


def test_the_prompt_covers_any_topic_and_never_guesses_where_the_card_is():
    text = drawn.PROMPT
    for word in ("science", "maths", "formula", "triangle", "cycle", "sequence", "cards", "never say where"):
        assert word in text.lower(), word
    from mint.tools import diet
    assert len(text) <= diet.GUIDE_MAX


@mac
def test_a_series_opens_card_by_card_and_a_new_one_cancels_what_is_still_to_come(monkeypatch):
    from mint.ui import drawn_card, kinetics
    cards = drawn_card.DrawnCards()
    opened, later = [], []
    monkeypatch.setattr(kinetics, "reduce_motion", lambda: False)
    monkeypatch.setattr(cards, "_where", lambda: ((0.0, 0.0, 1440.0, 875.0), None))
    monkeypatch.setattr(cards, "_open", lambda plan, life, zoom, reduce: opened.append((plan, life, zoom)))
    monkeypatch.setattr(drawn_card.AppHelper, "callLater", lambda delay, fn: later.append((delay, fn)))
    one, _ = _valid(FLOW)
    two, _ = _valid(CHECKS)
    cards._start([one, two])
    assert len(opened) == 1 and len(later) == 1                   # the first at once, the next when its turn comes
    assert later[0][0] == pytest.approx(sketch.series([one, two])[1][0])
    zoom = opened[0][2]
    assert opened[0][0].width == pytest.approx(sketch.W * zoom) and zoom > 1.2   # drawn bigger to be read
    cards._start([one])                                           # a new drawing: the old series stops
    later[0][1]()
    assert len(opened) == 2                                       # only the new card, not the old second one


@mac
def test_a_moved_card_stays_and_closing_forgets_it():
    from mint.ui import drawn_card
    cards = drawn_card.DrawnCards()
    for key in (1, 2):
        cards.desk.open(key, (500.0, 300.0))
    cards.moved(1)
    assert list(cards.desk.placed((0, 0, 1440, 875))) == [2]
    cards.forget(1)
    cards.forget(2)
    assert cards.desk.keys() == [] and not cards.is_open()


def test_the_activity_line_names_a_series_by_its_first_card():
    from mint.ui import activity
    assert "Speed" in activity.phrase("draw_card", {"cards": [{"title": "Speed"}, {"title": "Time"}]})
    assert activity.phrase("draw_card", {"cards": "junk"}) == "Drawing"


def test_a_group_never_takes_the_id_of_a_box():
    card, _ = _valid({"title": "x", "steps": [{"say": "", "pieces": [
        _box("a"), _box("b"), {"type": "group", "id": "a", "items": ["a", "b"], "label": "both"}]}]})
    plan = sketch.layout(card)
    assert card["steps"][0]["pieces"][2]["id"] == ""
    assert plan.rects["a"][2] < sketch.INNER / 2                  # still the box, not the region round both


# --- audit round: interrupting stops a series; a failed open costs no card; no gap after a close -------------------

def _manager(monkeypatch):
    from mint.ui import drawn_card, kinetics
    cards = drawn_card.DrawnCards()
    opened, later = [], []
    monkeypatch.setattr(kinetics, "reduce_motion", lambda: False)
    monkeypatch.setattr(cards, "_where", lambda: ((0.0, 0.0, 1440.0, 875.0), None))
    monkeypatch.setattr(drawn_card.AppHelper, "callLater", lambda delay, fn: later.append((delay, fn)))
    return cards, opened, later


@mac
def test_stopping_the_series_keeps_the_open_card_and_never_opens_the_next(monkeypatch):
    cards, opened, later = _manager(monkeypatch)
    monkeypatch.setattr(cards, "_open", lambda plan, life, zoom, reduce: opened.append(plan))
    one, _ = _valid(FLOW)
    two, _ = _valid(CHECKS)
    cards._start([one, two])
    assert len(opened) == 1 and len(later) == 1
    cards.stop_series()                                           # the user talked over Mint before card 2's turn
    later[0][1]()
    assert len(opened) == 1


class _FakeCard:
    def __init__(self, owner, key, plan, life, zoom, fail=False):
        self.owner, self.key, self.plan, self.fail = owner, key, plan, fail
        self.panel = self
        self.frames, self.closed = [], False

    def open(self, frame, reduce):
        if self.fail:
            raise RuntimeError("no panel")
        self.frames.append(frame)

    def free(self):
        self.panel = None

    def close_now(self):
        self.closed = True
        self.owner.forget(self.key)

    def animator(self):
        return self

    def setFrame_display_(self, frame, display):
        self.frames.append(frame)


@mac
def test_a_card_that_fails_to_open_closes_no_other(monkeypatch):
    from mint.ui import drawn_card
    cards, _, _ = _manager(monkeypatch)
    made = []

    def make(owner, key, plan, life, zoom):
        made.append(_FakeCard(owner, key, plan, life, zoom, fail=len(made) == 3))
        return made[-1]
    monkeypatch.setattr(drawn_card, "_Card", make)
    plan = sketch.layout(_valid(FLOW)[0])
    for _ in range(3):
        cards._open(plan, 10.0, 1.0, True)
    with pytest.raises(RuntimeError):
        cards._open(plan, 10.0, 1.0, True)                        # the 4th fails ...
    assert not any(c.closed for c in made[:3])                    # ... so the oldest is not thrown away for it
    assert cards.desk.keys() == [1, 2, 3] and set(cards.cards) == {1, 2, 3}
    cards._open(plan, 10.0, 1.0, True)                            # a 4th that opens: now the oldest goes
    assert made[0].closed and cards.desk.keys() == [2, 3, 5]


@mac
def test_closing_a_card_closes_the_gap(monkeypatch):
    from mint.ui import drawn_card
    cards, _, _ = _manager(monkeypatch)
    monkeypatch.setattr(drawn_card, "_Card", lambda *a: _FakeCard(*a))
    plan = sketch.layout(_valid(CHECKS)[0])
    cards._open(plan, 10.0, 1.0, True)
    cards._open(plan, 10.0, 1.0, True)
    left, right = cards.cards[1], cards.cards[2]
    assert right.frames[-1].origin.x > 1440 / 2                   # side by side: the newer on the right
    left.close_now()
    centred = (1440 - plan.width) / 2
    assert right.frames[-1].origin.x == pytest.approx(centred)    # alone now: back in the middle


@mac
@pytest.mark.parametrize("how", ["stop", "barge_in", "server_interrupted"])
def test_the_user_taking_the_floor_stops_a_drawn_series(monkeypatch, how):
    import asyncio
    from types import SimpleNamespace as NS

    import mint.voice.engine as engine
    from mint.app import session
    from mint.app import control
    before = control.floor()

    class Audio:
        full_duplex, playing, status, on_reconfigure = True, True, "fake", None

        def __getattr__(self, name):
            return lambda *a, **k: None
    monkeypatch.setattr(engine, "VoiceAudio", lambda *a, **k: Audio())
    monkeypatch.setattr(session, "_trace", lambda *a, **k: None)
    m = session.Mint(text_mode=True)
    m.loop = asyncio.new_event_loop()
    m._print = lambda *a: None
    try:
        if how == "stop":
            m.loop.run_until_complete(m.stop_everything("test"))
        elif how == "barge_in":
            m.half_duplex = False
            for _ in range(3):
                m._barge_in_check(0.5)
        else:
            m._interrupted_by_server()
    finally:
        m.loop.close()
    assert control.floor() > before



# --- audit round 2: a stop that lands before the drawing starts; a close that can't get stuck ------------------------

@mac
def test_a_stop_between_the_tool_call_and_the_drawing_opens_nothing(monkeypatch):
    from mint.app import control
    cards, opened, later = _manager(monkeypatch)
    queued = []
    monkeypatch.setattr(cards, "_open", lambda plan, life, zoom, reduce: opened.append(plan))
    from mint.ui import drawn_card
    monkeypatch.setattr(drawn_card.AppHelper, "callAfter", lambda fn, *a: queued.append((fn, a)))
    one, _ = _valid(FLOW)
    cards.show([one])                                             # the tool ran: drawing queued for the main thread
    control.take_floor()                                          # ... the user talks over Mint before it starts
    fn, args = queued[0]
    fn(*args)
    assert opened == [] and later == []
    cards.show([one])                                             # asked again after the stop: drawn
    fn, args = queued[1]
    fn(*args)
    assert len(opened) == 1


def test_the_floor_counter_needs_no_card_module():
    import subprocess
    import sys as _sys
    code = ("import sys\nfrom mint.app import session\nfrom mint.app import control\n"
            "n = control.floor()\nsession.Mint._stop_drawing()\n"
            "assert control.floor() == n + 1\nassert 'mint.ui.drawn_card' not in sys.modules\n")
    done = subprocess.run([_sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-800:]


class _Panel:
    def __init__(self):
        self.calls = []

    def animator(self):
        return self

    def setAlphaValue_(self, value):
        self.calls.append(("alpha", value))

    def orderOut_(self, sender):
        self.calls.append(("out",))

    def setContentView_(self, view):
        self.calls.append(("content", view))


@mac
def test_a_card_still_leaves_the_screen_when_re_arranging_the_others_fails(monkeypatch):
    from mint.ui import drawn_card
    cards, _, later = _manager(monkeypatch)
    plan = sketch.layout(_valid(FLOW)[0])

    def boom(*a, **k):
        raise RuntimeError("arrange failed")
    monkeypatch.setattr(cards, "_arrange", boom)
    stay = _FakeCard(cards, 1, plan, 10.0, 1.0)
    one = drawn_card._Card(cards, 2, plan, 10.0, 1.0)
    one.panel = _Panel()
    panel = one.panel
    for key, c in ((1, stay), (2, one)):
        cards.cards[key] = c
        cards.desk.open(key, (plan.width, plan.height))
    one.close_now()
    assert ("alpha", 0.0) in panel.calls and later                # faded, its free() scheduled
    later[-1][1]()
    assert ("out",) in panel.calls and 2 not in cards.cards       # off screen and forgotten
    two = drawn_card._Card(cards, 3, plan, 10.0, 1.0)
    two.panel = second = _Panel()
    cards.cards[3] = two
    cards.desk.open(3, (plan.width, plan.height))
    two.free()                                                    # freed directly (no fade): still ordered out
    assert ("out",) in second.calls and 3 not in cards.cards


@mac
def test_closing_everything_does_not_re_arrange_on_the_way(monkeypatch):
    cards, _, _ = _manager(monkeypatch)
    arranged = []
    monkeypatch.setattr(cards, "_arrange", lambda *a, **k: arranged.append(a))
    plan = sketch.layout(_valid(FLOW)[0])
    for key in (1, 2, 3):
        cards.cards[key] = _FakeCard(cards, key, plan, 10.0, 1.0)
        cards.desk.open(key, (plan.width, plan.height))
    cards.close_all()
    assert arranged == [] and not cards.cards


# --- live run 11 Dec 01:55: cut arrow words, plan_task for a drawing, two calls drawn at once, an empty first call ---

HTTPS_LONG = {"title": "HTTPS handshake", "steps": [
    {"say": "x", "pieces": [_box("b", "Browser"), _box("s", "Server"),
                            _arrow("b", "s", "Hello (random data, cipher suites)")]},
    {"say": "y", "pieces": [_arrow("s", "b", "Hello (random, picked cipher)"),
                            _arrow("s", "b", "Certificate"),
                            _arrow("b", "s", "Pre-master secret (encrypted with server key)")]}]}


def test_long_arrow_words_are_kept_and_wrap_in_a_sequence():
    card, dropped = _valid(HTTPS_LONG)
    assert dropped == []
    words = [p["label"] for s in card["steps"] for p in s["pieces"] if p["type"] == "arrow"]
    assert "Hello (random data, cipher suites)" in words and not any(w.endswith("…") for w in words)
    plan = sketch.layout(card)
    assert plan.mode == "sequence"
    labels = {op.text: op for op in _texts(plan) if op.text in words}
    assert set(labels) == set(words)
    long = labels["Pre-master secret (encrypted with server key)"]
    assert long.rect[3] > sketch.LABEL_H + 8                      # two lines, not cut
    assert long.rect[2] > 180                                     # the lane's width, not a narrow box
    _clean(plan, card)


def test_long_arrow_words_wrap_beside_a_flow_arrow_too():
    card, _ = _valid({"title": "x", "steps": [{"say": "", "pieces": [
        _box("a", "Form"), _box("b", "Server"), _arrow("a", "b", "sends your email and password")]}]})
    plan = sketch.layout(card)
    label = next(op for op in _texts(plan) if op.text.startswith("sends"))
    assert label.text == "sends your email and password"
    _clean(plan, card)


def test_nothing_to_draw_shows_the_shape_to_call_again_with():
    import json
    text = drawn.tool({})
    assert text.startswith("Nothing to draw")
    example = json.loads(text[text.index("{"):text.rindex("}") + 1])
    assert drawn.validate(example)[0] is not None                 # the example itself draws


@mac
def test_a_second_drawing_while_the_first_is_being_said_comes_after_it(monkeypatch):
    from mint.ui import drawn_card
    cards, opened, later = _manager(monkeypatch)
    monkeypatch.setattr(cards, "_open", lambda plan, life, zoom, reduce: opened.append(plan))
    clock = [100.0]
    monkeypatch.setattr(drawn_card.time, "monotonic", lambda: clock[0])
    one, _ = _valid(FLOW)
    two, _ = _valid(CHECKS)
    cards._start([one])
    assert len(opened) == 1
    clock[0] += 1.0                                               # the model's second call, a second later
    cards._start([two])
    assert len(opened) == 1 and len(later) == 1                   # not drawn on top of it at once ...
    end1 = sketch.LEAD + sum(sketch.step_seconds(s["say"]) for s in one["steps"])
    assert later[0][0] == pytest.approx(end1 - sketch.LEAD - 1.0)  # ... but as the next card, when its turn comes
    later[0][1]()
    assert len(opened) == 2
    clock[0] += 60.0                                              # long after: a new drawing, at once
    cards._start([one])
    assert len(opened) == 3


@mac
def test_a_drawing_plan_task_simply_starts(monkeypatch):
    import asyncio

    import mint.voice.engine as engine
    from mint.app import session

    class Audio:
        full_duplex, playing, status, on_reconfigure = True, False, "fake", None

        def __getattr__(self, name):
            return lambda *a, **k: None
    monkeypatch.setattr(engine, "VoiceAudio", lambda *a, **k: Audio())
    monkeypatch.setattr(session, "_trace", lambda *a, **k: None)
    m = session.Mint(text_mode=True)
    m.loop = asyncio.new_event_loop()
    m._print = lambda *a: None
    try:
        result, _ = m.loop.run_until_complete(m._run_one("plan_task", {
            "goal": "Draw and explain the relationship between distance, speed, and time.",
            "steps": ["1. Start the visual explanation of distance, speed, and time on the screen.",
                      "2. Explain that distance equals speed multiplied by time.",
                      "3. Finish the visual by showing the formula triangle."]}))
    finally:
        m.loop.close()
    # 11 Dec audit: turning back "just a drawing" plans refused real tasks ("draw a diagram and send it to Alex"):
    # the rule in the instruction steers the model instead; a plan it does make simply runs.
    assert m.task is not None and result.startswith("Task started")


# --- audit on 80ba9d7: closing the cards ends the pacing ------------------------------------------------------------

@mac
def test_closing_the_cards_ends_the_wait_for_the_next_drawing(monkeypatch):
    from mint.ui import drawn_card
    cards, opened, later = _manager(monkeypatch)
    clock = [100.0]
    monkeypatch.setattr(drawn_card.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(drawn_card, "_Card", lambda *a: _FakeCard(*a))
    one, _ = _valid(FLOW)
    cards._start([one])
    assert len(cards.cards) == 1
    cards.close_all()                                             # the user closed it
    clock[0] += 1.0
    cards._start([one])                                           # a new drawing within the old speech: at once
    assert len(cards.cards) == 1 and later == []
    only = next(iter(cards.cards.values()))
    only.close_now()                                              # the last card closes
    clock[0] += 1.0
    cards._start([one])
    assert len(cards.cards) == 1 and later == []


# --- live run 11 Dec 02:24: the shapes Gemini really sent (tools.log), each must draw something sensible ------------

LIVE_SAY = ("Alright, Boss, let's draw this out. First, your browser says 'Hello!' to the server, sending some random "
            "data and its crypto options. The server replies with 'Hello' back, sends its certificate to prove it's "
            "legit, and picks the best crypto they both support.")
LIVE_VISUALS = {"draft": False, "title": "How HTTPS Starts Secured Connection", "visuals": [{"pieces": [
    {"id": "brw", "label": "Browser", "type": "box"}, {"id": "svr", "label": "Server", "type": "box"},
    {"from": "brw", "id": "hello", "label": "Client Hello", "to": "svr", "type": "arrow"},
    {"from": "svr", "id": "cert", "label": "Server Hello + Cert", "to": "brw", "type": "arrow"}], "say": LIVE_SAY}]}
LIVE_VISUALS_NO_ID = {"draft": False, "title": "How HTTPS Starts Secured Connection", "visuals": [{"pieces": [
    {"label": "Browser", "type": "box"}, {"id": "svr", "label": "Server", "type": "box"},
    {"from": "brw", "id": "hello", "label": "Client Hello", "to": "svr", "type": "arrow"},
    {"id": "cert", "label": "Server Hello + Cert", "to": "brw", "type": "arrow"}], "say": LIVE_SAY}]}
LIVE_KEYED = [{"formula": "Encrypted Key Pair (Diffie-Hellman)", "id": "f2"},
              {"arrow": "from client to server", "id": "a3", "label": "exchange key bits"},
              {"arrow": "from server to client", "id": "a4", "label": "exchange key bits"},
              {"box": "Master Secret Created!", "id": "b3"}, {"check": "Handshake Complete", "id": "c1"}]
LIVE_SAY_2 = ("Okay, Boss, and now for the really clever bit. Both sides securely agree on a master secret key, without "
              "ever actually sending it, sort of like a digital telepathy!")


def _kinds(cards):
    return sorted(p["type"] for c in cards for s in c["steps"] for p in s["pieces"])


def test_live_visuals_instead_of_steps_draws_the_handshake():
    cards, dropped = drawn.validate_all(LIVE_VISUALS)
    assert len(cards) == 1, dropped
    assert _kinds(cards) == ["arrow", "arrow", "box", "box"], dropped
    assert cards[0]["steps"][0]["say"] == LIVE_SAY                    # the whole line, not cut
    # The first try gave Browser no id and pointed at "brw": not wired to a guess (audit: guesses drew wrong
    # diagrams), the boxes still drawn, the unknown ends said.
    cards, dropped = drawn.validate_all(LIVE_VISUALS_NO_ID)
    assert _kinds(cards) == ["box", "box"] and any("brw" in d for d in dropped)


def test_live_top_level_pieces_keyed_by_type_draw():
    for args in ({"pieces": LIVE_KEYED, "say": LIVE_SAY_2},
                 {"steps": [{"pieces": LIVE_KEYED, "say": LIVE_SAY_2}]},
                 {"steps": [{"pieces": LIVE_KEYED}]},                                   # no say: still drawn
                 {"steps": [{"pieces": [{**p, "type": next(iter(k for k in p if k != "id" and k != "label"))}
                                        for p in LIVE_KEYED], "say": LIVE_SAY_2}]}):  # type given, text keyed
        cards, dropped = drawn.validate_all(args)
        assert len(cards) == 1, dropped
        pieces = [p for s in cards[0]["steps"] for p in s["pieces"]]
        labels = {p.get("label") for p in pieces}
        assert {"Encrypted Key Pair (Diffie-Hellman)", "Master Secret Created!", "Handshake Complete"} <= labels
        arrows = [p for p in pieces if p["type"] == "arrow"]
        assert len(arrows) == 2                                       # "from client to server" and back
        boxes = {p["id"]: p["label"] for p in pieces if p["type"] == "box"}
        assert {boxes[arrows[0]["from"]], boxes[arrows[0]["to"]]} == {"Client", "Server"}
        assert arrows[1]["from"] == arrows[0]["to"] and arrows[1]["to"] == arrows[0]["from"]


def test_an_arrow_with_no_ends_is_dropped_not_the_card():
    cards, dropped = drawn.validate_all({"steps": [{"pieces": [
        {"label": "Encrypted Key Pair (Diffie-Hellman)", "type": "formula"}, {"type": "arrow"}],
        "say": "Let me redraw the key exchange for you, properly this time."}], "title": "Key Exchange Take 2"})
    assert _kinds(cards) == ["formula"] and any("arrow" in d for d in dropped)


def test_arrow_ends_written_as_text_or_named_by_label():
    cards, _ = drawn.validate_all({"steps": [{"say": "", "pieces": [
        _box("b", "Browser"), _box("s", "Server"),
        {"arrow": "Browser -> Server", "label": "hello"}, {"type": "arrow", "from": "server", "to": "BROWSER"},
        {"type": "arrow", "from": "srv", "to": "b"}]}]})
    arrows = [p for p in cards[0]["steps"][0]["pieces"] if p["type"] == "arrow"]
    assert [(a["from"], a["to"]) for a in arrows] == [("b", "s"), ("s", "b")]   # "srv" is no prefix: left out


def _wired(pieces):
    cards, dropped = drawn.validate_all({"steps": [{"say": "", "pieces": pieces}]})
    placed = cards[0]["steps"][0]["pieces"]
    boxes = {p["id"]: p["label"] for p in placed if p["type"] == "box"}
    arrows = [(boxes[p["from"]], boxes[p["to"]]) for p in placed if p["type"] == "arrow"]
    return list(boxes.values()), arrows, placed


def test_an_arrow_end_matches_only_an_id_or_the_same_name():
    boxes, arrows, _ = _wired([_box("u", "Username"), {"arrow": "from user to server"}])
    assert sorted(boxes) == ["Server", "User", "Username"] and arrows == [("User", "Server")]   # no prefixes
    boxes, arrows, _ = _wired([_box("db", "Database"), {"arrow": "from app to data"}])
    assert sorted(boxes) == ["App", "Data", "Database"] and arrows == [("App", "Data")]
    for said in ("to servers", "to the server", "to Server"):
        boxes, arrows, _ = _wired([_box("s", "Server"), {"arrow": f"from client {said}"}])
        assert sorted(boxes) == ["Client", "Server"] and arrows == [("Client", "Server")], said
    boxes, arrows, _ = _wired([_box("c", "Café"), {"arrow": "from cafe to home"}])
    assert sorted(boxes) == ["Café", "Home"] and arrows == [("Café", "Home")]
    boxes, arrows, placed = _wired([_box("a", "Server"), _box("b", "Servers"), {"arrow": "from client to server"}])
    arrow = next(p for p in placed if p["type"] == "arrow")
    assert len(boxes) == 4 and arrow["to"] not in ("a", "b")     # two pieces have that name: no guess, its own box


def test_ends_with_no_letters_get_their_own_boxes_and_ids():
    boxes, arrows, placed = _wired([{"arrow": "from 🖥 to 📱"}])
    assert sorted(boxes) == ["📱", "🖥"] and arrows == [("🖥", "📱")]
    ids = [p["id"] for p in placed if p["type"] == "box"]
    assert all(ids) and len(set(ids)) == 2


def test_long_names_that_share_their_first_letters_stay_apart():
    one, two = "Authentication Service Gateway Primary", "Authentication Service Gateway Secondary"
    boxes, arrows, placed = _wired([{"arrow": f"from {one} to {two}"}])
    ids = [p["id"] for p in placed if p["type"] == "box"]
    assert len(ids) == 2 and len(set(ids)) == 2 and len(arrows) == 1
    arrow = next(p for p in placed if p["type"] == "arrow")
    assert arrow["from"] != arrow["to"]
    _, arrows, placed = _wired([{"type": "box", "label": one}, {"type": "box", "label": two},
                                {"arrow": f"from {two} to {one}"}])
    box_ids = [p["id"] for p in placed if p["type"] == "box"]
    arrow = next(p for p in placed if p["type"] == "arrow")
    assert len(box_ids) == 2 and (arrow["from"], arrow["to"]) == (box_ids[1], box_ids[0])


def test_nothing_to_draw_names_the_wrong_key():
    text = drawn.tool({"draft": False, "title": "x", "drawing": "a box"})
    assert text.startswith("Nothing to draw") and "`drawing`" in text and "use `steps`" in text


def test_two_arrows_between_the_same_boxes_bow_apart():
    card, _ = _valid({"title": "x", "steps": [{"say": "", "pieces": [
        _box("c", "Client"), _box("s", "Server"), _arrow("c", "s", "key bits"), _arrow("s", "c", "key bits")]}]})
    plan = sketch.layout(card)
    (_, _, one), (_, _, two) = plan.arrows
    mid1, mid2 = one[len(one) // 2], two[len(two) // 2]
    assert math.dist(mid1, mid2) >= 10
    _clean(plan, card)


def test_the_tool_description_carries_a_call_that_draws():
    import json
    decl = drawn.declarations()[0]
    text = decl.description
    assert len(text) <= 400                                       # the toolkit shows the first 400 characters
    example, _ = json.JSONDecoder().raw_decode(text[text.index("{"):])
    assert drawn.validate(example)[0] is not None


def test_a_pointing_arrows_words_never_sit_on_the_title():
    cards, _ = drawn.validate_all({**LIVE_VISUALS_NO_ID, "visuals": [{**LIVE_VISUALS_NO_ID["visuals"][0], "pieces": [
        {"id": "brw", "label": "Browser", "type": "box"}, *LIVE_VISUALS_NO_ID["visuals"][0]["pieces"][1:]]}]})
    plan = sketch.layout(cards[0])
    title = next(op for op in plan.ops if op.kind == "text" and op.bold and op.size == sketch.TITLE_SIZE)
    words = next(op for op in _texts(plan) if op.text == "Server Hello + Cert")
    assert words.rect[1] >= sketch.CONTENT_TOP - 4 and not _overlap(_shrunk(words.rect), title.rect)
    _clean(plan, cards[0])


def test_a_card_without_a_title_has_no_empty_band_on_top():
    cards, _ = drawn.validate_all({"pieces": LIVE_KEYED, "say": LIVE_SAY_2})
    plan = sketch.layout(cards[0])
    top = min(min((y for _, y in op.points), default=op.rect[1]) if op.points else op.rect[1] for op in plan.ops)
    assert top <= sketch.PAD + 6
    _clean(plan, cards[0])


# --- audit on 9665267: names that differ only in symbols or marks are different; explicit ids win; no guessing -------

@pytest.mark.parametrize("one,two", [("C++", "C#"), ("C++", "C"), ("A+", "A"), ("A-", "A"), (".NET", "NET"),
                                     ("कि", "की"), ("ครู", "ครี"), ("Bus", "Bu"), ("News", "New")])
def test_names_that_differ_in_a_symbol_or_a_mark_are_different(one, two):
    assert drawn._key(one) != drawn._key(two)


@pytest.mark.parametrize("one,two", [("Café", "cafe"), ("the Servers", "server"), ("Database!", "database"),
                                     ("RÉSUMÉ", "resume"), ("Ｃ＋＋", "C++")])
def test_names_that_mean_the_same_are_the_same(one, two):
    assert drawn._key(one) == drawn._key(two)


def test_c_sharp_is_not_wired_from_c_plus_plus():
    boxes, arrows, _ = _wired([_box("cpp", "C++"), {"arrow": "from C# to Z"}])
    assert sorted(boxes) == ["C#", "C++", "Z"] and arrows == [("C#", "Z")]


def test_an_id_the_model_gives_later_in_the_step_wins():
    boxes, arrows, placed = _wired([{"arrow": "from client to cache"}, {"type": "box", "id": "cache", "label": "Redis"}])
    assert sorted(boxes) == ["Client", "Redis"] and arrows == [("Client", "Redis")]
    assert next(p for p in placed if p.get("label") == "Redis")["id"] == "cache"


def test_an_id_on_one_piece_and_a_name_on_another_is_no_match():
    pieces = [_box("cache", "Redis"), {"type": "box", "label": "Cache"}]
    cards, dropped = drawn.validate_all({"steps": [{"say": "", "pieces": pieces + [
        {"type": "arrow", "from": "cache", "to": "redis"}]}]})
    assert not [p for p in cards[0]["steps"][0]["pieces"] if p["type"] == "arrow"]
    assert any("cache" in d for d in dropped)
    boxes, arrows, placed = _wired(pieces + [{"arrow": "from client to cache"}])
    arrow = next(p for p in placed if p["type"] == "arrow")
    assert len(boxes) == 4 and arrow["to"] not in ("cache", "cache-2")          # its own box, not a guess
