# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Numbered tags when several controls share a name, "show numbers", and "where is X" (screen/numbers.py, where.py).
Fakes only: no screen, no Accessibility, no clicks."""
import sys
import types

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's screen code imports macOS frameworks")

try:
    from mint.app import control, live, telegram
    from mint.core import guard
    from mint.screen import ground, numbers, where
    from mint.ui import tags
    from mint.ui.effects import fx
except ImportError:
    pytest.skip("not this layout", allow_module_level=True)


def el(i, label, x, y, w=60, h=22, role="AXButton", ref=None, within="", **more):
    kind = {"AXButton": "button", "AXStaticText": "text", "AXTextField": "text field"}.get(role, "control")
    return {"id": i, "label": label, "role": role, "kind": kind, "box": (x, y, w, h), "enabled": True,
            "interactive": role != "AXStaticText", "actionable": True, "ref": ref or f"ref{i}", "within": within,
            "in_dialog": False, "value": "", "focused": False, "subrole": "", **more}


def rows(names=("Alex", "Sam", "Priti"), y=100):
    out = []
    for k, name in enumerate(names):
        out.append(el(2 * k + 1, name, 100, y + 40 * k + 3, 80, 16, "AXStaticText"))
        out.append(el(2 * k + 2, "Delete", 400, y + 40 * k, ref=f"del-{name}"))
    return out


def inventory(elements, **more):
    return {"app": "Notes", "pid": 77, "window_id": 5, "title": "People", "window": (50, 50, 600, 500),
            "dialog": None, "dialog_title": "", "elements": elements, "offscreen": [], "snapshot": "s1", **more}


@pytest.fixture
def screen(monkeypatch):
    now = types.SimpleNamespace(inv=inventory(rows()), drawn=[], cleared=0, clicked=[], clock=[1000.0],
                                front=types.SimpleNamespace(processIdentifier=lambda: 77, localizedName=lambda: "Notes",
                                                            isTerminated=lambda: False))
    monkeypatch.setattr(fx, "built", True)
    monkeypatch.setattr(fx, "numbers", lambda boxes, others=(), seconds=20: now.drawn.append(list(boxes)))
    monkeypatch.setattr(fx, "clear_numbers", lambda: setattr(now, "cleared", now.cleared + 1))
    monkeypatch.setattr(numbers, "_watch", lambda choice: None)
    monkeypatch.setattr(numbers, "time", types.SimpleNamespace(monotonic=lambda: now.clock[0], sleep=lambda s: None))
    monkeypatch.setattr(ground, "inventory", lambda app=None, **k: now.inv)
    monkeypatch.setattr(ground, "front_app", lambda: now.front)
    monkeypatch.setattr(ground, "show_window", lambda *a, **k: True)
    monkeypatch.setattr(ground, "is_own", lambda app: False)
    monkeypatch.setattr(ground, "settle_pending", lambda inv: None)
    monkeypatch.setattr(ground.AppKit, "NSRunningApplication", types.SimpleNamespace(
        runningApplicationWithProcessIdentifier_=lambda pid: now.front))

    class Front:
        raised, prior = False, None

        def __init__(self, *a):
            pass

        def need(self):
            return True

        def in_front(self):
            return True

        def give_back(self):
            return ""
    monkeypatch.setattr(ground, "_Front", Front)
    monkeypatch.setattr(ground.axkit, "frame", lambda ref: None)
    monkeypatch.setattr(ground.axkit, "is_chromium_app", lambda app: False)
    monkeypatch.setattr(ground.effect if hasattr(ground, "effect") else __import__(
        "mint.screen.effect", fromlist=["x"]), "window_snapshot", lambda *a, **k: {})

    def clicked(action, chosen, name, why, *a, **k):
        now.clicked.append((action, chosen["ref"], chosen["box"]))
        return f"CONFIRMED: {action} {chosen['ref']} ({why})"
    monkeypatch.setattr(ground, "_act_click", clicked)
    monkeypatch.setattr(ground, "_act_type", lambda chosen, name, why, text, *a, **k:
                        now.clicked.append(("type", chosen["ref"], text)) or "CONFIRMED: typed")
    for name in ("_text", "_at", "_typed", "_turn", "_newest", "_said", "_before", "_answered"):
        monkeypatch.setattr(live, name, getattr(live, name))         # (put back afterwards)
    now.say = live.typed
    now.say("delete it")
    numbers.clear()
    numbers._gone_at = -1e9
    yield now
    numbers.clear()
    control.resume()


# --- which number --------------------------------------------------------------------------------

@pytest.mark.parametrize("said,n", [
    ("2", 2), ("two", 2), ("Number 2.", 2), ("number two", 2), ("the second one", 2), ("click 12", 12),
    ("do number", 2), ("number do", 2), ("dusra wala", 2), ("दो नंबर", 2), ("तीसरा", 3), ("number one", 1),
    ("the first one", 1), ("one", 1), ("twenty one", 21), ("last one", 3)])
def test_the_answer_is_read(said, n):
    assert numbers.parse(said, 3) == n


@pytest.mark.parametrize("said", ["delete", "7 button", "2 files", "kar do", "do it", "", "Page 2", "delete one"])
def test_other_words_are_no_number(said):
    assert numbers.parse(said, 3) is None


def test_three_delete_buttons_are_tagged_and_nothing_is_clicked(screen):
    said = ground.act("click", "Delete")
    assert said.startswith("WHICH ONE?") and "Which number?" in said and "target='number N'" in said
    assert "Alex" in said and "Sam" in said and not screen.clicked
    assert screen.drawn == [[(400, 100, 60, 22), (400, 140, 60, 22), (400, 180, 60, 22)]]


def test_the_answer_acts_on_exactly_that_control_and_the_tags_go(screen):
    ground.act("click", "Delete")
    ground.act("click", "number 2")
    assert screen.clicked == [("click", "del-Sam", (400, 140, 60, 22))]
    assert numbers.current() is None and screen.cleared == 1


def test_a_control_that_moved_is_followed(screen):
    ground.act("click", "Delete")
    screen.inv = inventory(rows(y=300))
    ground.act("click", "two")
    assert screen.clicked == [("click", "del-Sam", (400, 340, 60, 22))]


def test_rebuilt_references_are_matched_by_the_row(screen):
    ground.act("click", "Delete")
    fresh = rows()
    for e in fresh:
        e["ref"] = "new-" + e["ref"]
    screen.inv = inventory(fresh)
    ground.act("click", "number 3")
    assert screen.clicked[0][1] == "new-del-Priti"


def test_a_gone_control_is_said_and_never_guessed(screen):
    ground.act("click", "Delete")
    screen.inv = inventory(rows(("Alex", "Priti")))           # Sam's row is gone
    said = ground.act("click", "number 2")
    assert said.startswith("FAILED") and "gone or has changed" in said and not screen.clicked


def test_a_recycled_row_is_not_the_same_control(screen):
    ground.act("click", "Delete")
    swapped = rows(("Alex", "Lee", "Priti"))
    swapped[3]["ref"] = "del-Sam"                             # the table reuses Sam's button for Lee
    screen.inv = inventory(swapped)
    assert "gone or has changed" in ground.act("click", "number 2") and not screen.clicked


def _alike(n, y=100):
    out = []
    for k in range(n):
        out.append(el(2 * k + 1, "Edit", 300, y + 40 * k, ref=f"edit-{k}"))
        out.append(el(2 * k + 2, "Delete", 400, y + 40 * k, ref=f"del-{k}"))
    return out


def test_rows_that_look_alike_are_never_taken_for_each_other(screen, monkeypatch):
    everything = _alike(3)
    screen.inv = inventory(everything)
    assert "WHICH ONE" in ground.act("click", "Delete")
    screen.inv = inventory(everything[2:])                     # the first row went: the rest are not it
    assert "gone" in ground.act("click", "number 1") and not screen.clicked
    screen.inv = inventory(everything[:2])                     # only one such row to be seen when it was tagged
    ground.act("show", "numbers")
    screen.inv = inventory([dict(e, ref="new" + e["ref"]) for e in everything[:2]])
    assert "gone" in ground.act("click", "number 2") and not screen.clicked


def test_scrolled_away_it_is_scrolled_back_to_not_swapped(screen, monkeypatch):
    mine = rows(("Alex", "Sam"))
    screen.inv = inventory(mine)
    ground.act("click", "Delete")
    other = [dict(e, ref="x" + str(e["ref"])) for e in mine]          # another "Alex" row is in sight now
    screen.inv = inventory(other, offscreen=[mine[1]])
    monkeypatch.setattr(ground, "scroll_into_view", lambda ref: setattr(screen, "inv", inventory(mine)) or True)
    ground.act("click", "number 1")
    assert [c[1] for c in screen.clicked] == ["del-Alex"]


def test_which_one_is_asked_before_the_yes(screen):
    from mint.tools import registry
    asked = registry.ui_act_which({"action": "click", "target": "Delete"})
    assert asked.startswith("WHICH ONE?") and len(screen.drawn) == 1 and not screen.clicked
    assert registry.ui_act_which({"action": "click", "target": "number 2"}) == ""
    assert registry.ui_act_which({"action": "click", "target": "Delete", "_number": 2}) == ""
    screen.inv = inventory(rows(("Alex",)))
    assert registry.ui_act_which({"action": "click", "target": "Delete"}) == ""


def test_stop_and_time_end_the_choice(screen):
    ground.act("click", "Delete")
    control.stop()
    control.resume()
    assert numbers.current() is None and screen.cleared == 1
    assert "no longer up" in ground.act("click", "number 2") and not screen.clicked
    ground.act("click", "Delete")
    screen.clock[0] += numbers.KEPT_FOR + 1
    assert "no longer up" in ground.act("click", "number 2") and not screen.clicked


def test_a_number_past_the_end_keeps_the_tags(screen):
    ground.act("click", "Delete")
    assert "there is no number 9" in ground.act("click", "9")
    assert numbers.current() is not None


def test_a_right_click_stays_a_right_click_and_typed_text_is_kept(screen):
    ground.act("right_click", "Delete")
    ground.act("click", "number 1")
    assert screen.clicked[-1][0] == "right_click"
    screen.inv = inventory([el(1, "Name", 100, 100, role="AXTextField", within="a"),
                            el(2, "Name", 100, 200, role="AXTextField", within="b")])
    assert ground.act("type", "Name", "Acme").startswith("WHICH ONE?")
    ground.act("type", "number 2")
    assert screen.clicked[-1] == ("type", "ref2", "Acme")


def test_one_best_match_is_clicked_as_before(screen):
    screen.inv = inventory([el(1, "Delete", 100, 100), el(2, "Delete draft", 100, 150)])
    ground.act("click", "Delete")
    assert screen.clicked[0][1] == "ref1" and not screen.drawn


def test_words_that_tell_them_apart_are_left_to_the_chooser(screen):
    assert numbers.tied("Delete next to Sam", screen.inv["elements"]) == []
    side = [el(1, "New", 60, 100), el(2, "New", 600, 100)]
    assert numbers.tied("New button in the left sidebar", side, (50, 50, 600, 500)) == []


def test_without_the_overlay_nothing_changes(screen, monkeypatch):
    monkeypatch.setattr(fx, "built", False)
    monkeypatch.setattr(ground, "ground", lambda target, action, inv, **k: (None, inv, "ambiguous: Delete"))
    monkeypatch.setattr(ground, "_by_screen_text", lambda *a: "")
    assert "ambiguous" in ground.act("click", "Delete")


def test_the_guard_judges_the_numbered_control(screen):
    ground.act("click", "Delete")
    args = numbers.named({"action": "click", "target": "number 2"})
    assert args["target"] == "Delete" and args["_number"] == 2
    danger = guard.assess("ui_act", {"action": "click", "target": "number 2"})
    assert danger is not None and "Delete" in danger.title
    assert guard.assess("ui_act", args) is not None
    screen.clock[0] += 100                                    # the guard is asking: the choice waits
    ground.act("click", args["target"], number=args["_number"])
    assert screen.clicked[0][1] == "del-Sam"


@pytest.mark.parametrize("request_,answer,pressed", [
    ("send it to Sam", "two", True), ("send it to Sam", "the second one, please", True), ("read my chats", "two", False),
    ("send it to Sam", "number two, but don't send it yet", False), ("send it to Sam", "one", False),
    ("show numbers", "two", False)])
def test_the_number_goes_with_the_request_it_answers(screen, request_, answer, pressed):
    """"Two" alone asks to send nothing; as the answer to "Which number?" it does what was asked for."""
    screen.inv = inventory([el(1, "Send", 100, 100, within="a"), el(2, "Send", 100, 200, within="b")])
    screen.say(request_)
    ground.act("click", "Send")
    screen.say(answer)
    said = ground.act("click", "number 2")
    assert bool(screen.clicked) is pressed and said.startswith("REFUSED") is not pressed


def test_a_number_of_the_models_own_making_is_dropped(screen):
    assert "_number" not in numbers.named({"target": "Save", "_number": 2})
    ground.act("click", "Delete")
    said = ground.act("click", "Save", number=2)
    assert "numbers changed" in said and not screen.clicked


def test_a_send_button_picked_by_number_is_still_refused_unasked(screen, monkeypatch):
    screen.inv = inventory([el(1, "Send", 100, 100, within="a"), el(2, "Send", 100, 200, within="b")])
    ground.act("click", "Send")
    monkeypatch.setattr(telegram, "_frontmost", lambda: "Telegram")
    args = numbers.named({"action": "click", "target": "number 2"})
    assert telegram.send_guard("ui_act", args, "read my chats").startswith("REFUSED")
    assert telegram.send_guard("ui_act", {"action": "show", "target": "Send"}, "where is send") == ""


# --- show numbers ----------------------------------------------------------------------------------

def test_show_numbers_tags_the_clickable_and_caps_them(screen):
    many = [el(i, f"Item {i}", 60 + 70 * (i % 8), 60 + 30 * (i // 8)) for i in range(1, 61)]
    many.append(el(99, "A heading", 60, 400, role="AXStaticText"))
    screen.inv = inventory(many)
    said = ground.act("show", "numbers")
    assert said.startswith("SHOWN") and len(screen.drawn[0]) == numbers.MOST_ALL
    assert "A heading" not in said and not screen.clicked
    ground.act("click", "12")
    assert screen.clicked[0][1] == "ref12"
    assert ground.act("click", "show numbers").startswith("SHOWN")
    assert ground.act("click", "hide numbers") == "The numbers are gone."


def test_an_app_called_numbers_is_no_command():
    assert numbers.command("click", "Numbers") == ""
    assert numbers.command("show", "numbers") == "show"


# --- when the tags come down -------------------------------------------------------------------------

def test_a_scroll_or_a_window_change_takes_the_tags_down():
    first = (77, (0, 0, 500, 400), ((10, 10, 40, 20),), 5)
    assert not numbers.changed(first, first, 77)
    assert numbers.changed(first, (77, (0, 0, 500, 400), ((10, 60, 40, 20),), 5), 77)     # scrolled
    assert numbers.changed(first, (77, None, first[2], 5), 77)                            # the window went
    assert numbers.changed(first, (88, first[1], first[2], 5), 77)                        # another app in front
    assert numbers.changed(first, (*first[:3], 6), 77)                                    # another window of that app
    assert not numbers.changed(first, (*first[:3], None), 77)                             # not said just now


def test_a_list_scrolling_under_a_still_toolbar_takes_the_tags_down(monkeypatch):
    elements = [el(i, f"tool {i}", 40 * i, 10) for i in range(8)] + [el(9, "Delete", 100, 300, ref="row")]
    frames = {e["ref"]: e["box"] for e in elements}
    monkeypatch.setattr(numbers, "_front_pid", lambda: 77)
    monkeypatch.setattr(numbers, "_window_box", lambda window_id: (0, 0, 500, 400))
    monkeypatch.setattr(ground.axkit, "frame", lambda ref: frames[ref])
    monkeypatch.setattr(ground.axkit, "focused_window", lambda pid: "window")
    monkeypatch.setattr(ground.axkit, "window_id", lambda window: 5)
    choice = numbers.Choice([(e, ()) for e in elements], 77, 5, "click")
    first = numbers._look(choice)
    assert not numbers.changed(first, numbers._look(choice), 77)
    frames["row"] = (100, 260, 60, 22)
    assert numbers.changed(first, numbers._look(choice), 77)


def test_tags_stay_off_their_words_and_on_their_display():
    areas = [(0, 0, 1440, 900), (1440, 0, 1920, 1080)]
    boxes = [(2, 100, 60, 22), (70, 100, 60, 22), (1442, 500, 80, 22), (3300, 1, 60, 20)]
    spots = tags.place(boxes, [], areas)
    for box, spot in zip(boxes, spots):
        inner = (box[0] + 6, box[1] + 4, box[2] - 12, box[3] - 8)          # where the words are
        assert not tags._over(spot, inner), (box, spot)
        area = areas[0] if box[0] < 1440 else areas[1]
        assert tags._over(spot, area) == pytest.approx(spot[2] * spot[3])
    assert not any(tags._over(a, b) for i, a in enumerate(spots) for b in spots[i + 1:])


# --- where is it -------------------------------------------------------------------------------------

@pytest.fixture
def pointing(screen, monkeypatch):
    screen.outlined = []
    monkeypatch.setattr(fx, "highlight", lambda *box, **k: screen.outlined.append(box) or True)
    monkeypatch.setattr(ground, "owner_at", lambda x, y: 77)
    monkeypatch.setattr(where, "menu_path", lambda pid, target: None)
    from mint.screen import pointer
    monkeypatch.setattr(pointer, "_visit", lambda box: None)
    monkeypatch.setattr(pointer, "show", lambda *a, **k: "FAILED: could not find it.")
    monkeypatch.setattr(ground, "_menus", {})
    return screen


def test_where_points_and_never_presses(pointing):
    pointing.inv = inventory([el(1, "Export", 560, 60), el(2, "Cancel", 100, 500)])
    said = ground.act("show", "export button")
    assert said.startswith("SHOWN, nothing pressed") and "'Export'" in said and "right" in said
    assert pointing.outlined == [(560, 60, 60, 22)] and not pointing.clicked


def test_where_further_down_is_scrolled_into_view(pointing, monkeypatch):
    pointing.inv = inventory([], offscreen=[{"label": "Export", "role": "AXButton", "ref": "far", "box": (0, 2000, 60, 22),
                                             "within": "", "kind": "button"}])

    def scrolled(ref):
        pointing.inv = inventory([el(1, "Export", 100, 480, ref="far")])
        return "scroll to visible"
    monkeypatch.setattr(ground, "scroll_into_view", scrolled)
    said = ground.act("show", "export button")
    assert "scrolled it into view" in said and pointing.outlined and not pointing.clicked


def test_where_in_a_closed_menu_says_the_path(pointing, monkeypatch):
    pointing.inv = inventory([el(1, "Share", 100, 100)])
    monkeypatch.setattr(where, "menu_path", lambda pid, target: (["File", "Export as PDF…"], (80, 0, 40, 24), True))
    said = ground.act("show", "export as pdf")
    assert "menu bar: File > Export as PDF…" in said and "nothing pressed or opened" in said
    assert pointing.outlined == [(80, 0, 40, 24)] and not pointing.clicked


def test_where_with_two_of_them_tags_both(pointing):
    said = ground.act("show", "Delete")
    assert "3 controls" in said and len(pointing.drawn[0]) == 3 and not pointing.clicked
    assert ground.act("click", "number 2").startswith("CONFIRMED")         # "click 2" after that is a click


def test_where_not_found_looks_at_the_screen(pointing, monkeypatch):
    pointing.inv = inventory([])
    monkeypatch.setattr(ground, "ground", lambda target, action, inv: (None, inv, "no"))
    assert ground.act("show", "export button").startswith("FAILED")


def test_the_menu_bar_is_read_without_opening_anything(monkeypatch):
    def node(role, title="", children=(), enabled=True):
        return {"AXRole": role, "AXTitle": title, "AXChildren": list(children), "AXEnabled": enabled}

    def menu(title, *items):
        return node("AXMenuBarItem", title, [node("AXMenu", children=items)])
    export = node("AXMenuItem", "Export as PDF…")
    bar = node("AXMenuBar", children=[
        menu("Apple", node("AXMenuItem", "Export as PDF")),
        menu("File", node("AXMenuItem", "New"), node("AXMenuItem", "Share", [node("AXMenu", children=[export])])),
        menu("Edit", node("AXMenuItem", "Copy"))])
    monkeypatch.setattr(ground.AX, "AXUIElementCreateApplication", lambda pid: {"AXMenuBar": bar})
    monkeypatch.setattr(where.axkit, "bound", lambda e: e)
    monkeypatch.setattr(where.axkit, "attr", lambda e, name: e.get(name))
    monkeypatch.setattr(where.axkit, "frame", lambda e: (80, 0, 40, 24))
    path, box, enabled = where.menu_path(77, "the export as PDF option")
    assert path == ["File", "Share", "Export as PDF…"] and box == (80, 0, 40, 24) and enabled
    assert where.menu_path(77, "rotate") is None
