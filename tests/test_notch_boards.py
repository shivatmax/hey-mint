# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The notch's boards: every widget in every size, the blocks and where they go, boards as data, and the Board tab."""
import datetime as dt
import json
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

import AppKit
import pytest

from mint import widgets
from mint.core import prefs
from mint.ui import card_view, notch, notch_board
from mint.widgets import arrange, boards, kit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import widget as widget_tool  # noqa: E402

ALL = widgets.ids()


# --- every widget (a new one is tried by these too) ---------------------------------------------------------------------------------

@pytest.mark.parametrize("ident", ALL)
def test_a_widget_is_whole_in_every_size(ident):
    assert widget_tool.problems(ident) == []


@pytest.mark.parametrize("ident", ALL)
def test_a_widget_draws_with_any_of_its_choices(ident):
    widget = widgets.get(ident)
    for option in widget.options:
        values = [v for v, _ in option.choices()] if option.kind == "choice" else [True, False] if option.kind == "switch" else \
            [[], [v for v, _ in option.choices()]] if option.kind == "several" else [[]] if option.kind in ("apps", "buttons", "links") else ["", "x"]
        for value in values:
            chosen = widget.chosen({option.key: value})
            assert chosen[option.key] == value
            for size in widget.sizes:
                kit.check(widget.card(widget.sample(), kit.Size.of(size), {**chosen, "_id": "w1"}))


def test_the_check_finds_what_is_wrong(monkeypatch):
    class Bad(kit.Widget):
        id, title, about, symbol = "clock", "Bad", "Bad.", "no.such.symbol.at.all"
        options = (kit.choice("a", "A", ((1, "One"),), 2),)

        def card(self, state, size, chosen):
            return kit.button("press", symbol="star")
    monkeypatch.setattr("mint.widgets.clock.WIDGET", Bad())
    said = " ".join(widget_tool.problems("clock"))
    assert "no.such.symbol" in said and "default" in said and "tip" in said


def test_a_new_widget_from_the_script_works(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(widget_tool, "WIDGETS", tmp_path)
    monkeypatch.setattr(widget_tool, "ROOT", tmp_path)
    assert widget_tool.new("my_coffee", "My coffee", "Alex") == 0
    made = tmp_path / "my_coffee" / "__init__.py"
    scope: dict = {}
    exec(compile(made.read_text(), str(made), "exec"), scope)
    widget = scope["WIDGET"]
    assert widgets.wrong(widget, "my_coffee") == "" and made.read_text().startswith("# SPDX-License-Identifier")
    for size in widget.sizes:
        kit.check(widget.card(widget.read(widget.defaults()), kit.Size.of(size), widget.defaults()))
    assert widget_tool.new("my_coffee", "Again", "Alex") == 1 and widget_tool.new("Bad Name", "x", "Alex") == 1
    (tmp_path / "taken.py").write_text("")
    assert widget_tool.new("taken", "Taken", "Alex") == 1
    assert widget_tool.new("quotes", 'a"b', "Alex") == 1


def test_a_broken_widget_is_left_out_and_the_others_stay(monkeypatch):
    monkeypatch.setattr(widgets, "_found", {})
    monkeypatch.setattr(widgets.importlib, "import_module", lambda name: (_ for _ in ()).throw(RuntimeError("broken")))
    assert widgets.get("clock") is None
    assert widgets.get("../etc") is None and widgets.get(None) is None and widgets.get("nothing_like_it") is None


def test_ready_boards_only_have_widgets_and_options_that_exist():
    names = [b["name"] for b in boards.ready()]
    assert len(names) >= 5 and len(set(names)) == len(names) and boards.ready()[0]["key"] == boards.FIRST
    for path in boards.FOLDER.glob("*.json"):
        data = json.loads(path.read_text())
        assert data["about"]
        for item in data["items"]:
            widget = widgets.get(item["w"])
            assert widget is not None and item["size"] in widget.sizes, (path.name, item)
            assert set(item.get("set", {})) <= {o.key for o in widget.options}
            assert {**widget.defaults(), **item.get("set", {})} == widget.chosen(item.get("set", {}))


def _app(**more):
    """A Mint app as its app.json says it is."""
    from mint.tools import mint_apps
    return mint_apps.parse({"id": "hello", "name": "Mint Hello", "version": "1.0.0", "about": "Says hello", "symbol": "hand.wave",
                            "tint": "#ff8033", "author": "Alex", "run": "MintHello", "api": 1,
                            "commands": [{"key": "hello", "title": "Say hello to everybody"}, {"key": "bye", "title": "Say bye"}],
                            "settings": [{"title": "How", "rows": [{"key": "loud", "type": "switch", "title": "Say it loudly", "default": True}]}],
                            **more})


@pytest.fixture
def hello(monkeypatch):
    from mint.tools import mint_apps
    here = {}

    def put(**more):
        here["hello"] = _app(**more)
        return widgets.get("app:hello")
    monkeypatch.setattr(mint_apps, "installed", lambda *a, **k: here)
    monkeypatch.setattr(mint_apps, "get", here.get)
    monkeypatch.setattr(mint_apps, "is_on", lambda ident: True)
    monkeypatch.setattr(mint_apps, "control", lambda command, name: f"FAILED: {name} doesn't answer to {command}")
    return put


def _all(card, kind):
    found = [card] if card["t"] == kind else []
    return found + [one for item in card.get("items", ()) for one in _all(item, kind)]


ON = {"on": True, "set": {"loud": True}}


def test_a_mint_app_has_a_widget_with_its_commands(hello):
    widget = hello()                                     # its app.json says nothing about a widget: Mint shortens the names
    assert widgets.get("app:gone") is None and "app:hello" in [w.id for w in widgets.every()]
    card = kit.check(widget.card(ON, kit.Size(2, 1), widget.defaults()))
    assert [(b["value"], b["title"]) for b in _all(card, "button")] == [("hello", "Say hello"), ("bye", "Say bye")]
    assert _all(card, "tile")[0]["value"] == "settings:app:hello"
    assert widget.do("command", "bye", {}) == "Mint Hello doesn't answer to bye"
    off = kit.check(widget.card({"on": False, "set": {}}, kit.Size(2, 1), widget.defaults()))
    assert [b["do"] for b in _all(off, "button")] == ["turn_on"]


def test_an_app_says_itself_what_is_on_its_widget(hello, monkeypatch):
    from mint.tools import mint_apps
    widget = hello(widget=[{"switch": "loud", "title": "Loud", "symbol": "speaker.wave.3.fill"}, {"command": "bye", "title": "Bye", "symbol": "hand.wave"}])
    lit = _all(kit.check(widget.card(ON, kit.Size(2, 1), widget.defaults())), "button")
    assert [(b["title"], bool(b.get("on")), bool(b.get("soft"))) for b in lit] == [("Loud", True, False), ("Bye", False, True)]
    dark = _all(widget.card({"on": True, "set": {"loud": False}}, kit.Size(2, 1), widget.defaults()), "button")
    assert not dark[0].get("on") and dark[0]["tip"] == "Say it loudly: off"
    put = []
    monkeypatch.setattr(mint_apps, "value", lambda app, key: True)
    monkeypatch.setattr(mint_apps, "set_value", lambda app, key, new: put.append((app.id, key, new)))
    assert widget.do("switch", "loud", widget.defaults()) is None and put == [("hello", "loud", False)]
    assert {key for key, _ in widget.options[0].choices()} == {"set:loud", "bye", "hello"}        # the other commands can be picked too


@pytest.mark.parametrize("on", [True, False])
def test_a_mint_apps_widget_is_whole_in_every_size(hello, on):
    widget = hello(widget=[{"switch": "loud", "title": "Loud", "symbol": "speaker.wave.3.fill"}, {"command": "bye", "title": "Bye", "symbol": "hand.wave"}])
    for size in map(kit.Size.of, widget.sizes):
        w, h = notch_board.board_width(size.w), notch_board.board_height(size.h)
        placed = _boxes(widget.card({"on": on, "set": {"loud": True}}, size, widget.defaults()), w, h)
        assert any(one.block["t"] == "button" for one in placed), size


@pytest.mark.parametrize("part, words", [
    ({"command": "gone", "title": "x", "symbol": "x"}, "no command"), ({"switch": "hello", "title": "x", "symbol": "x"}, "no switch"),
    ({"title": "x", "symbol": "x"}, "command or a switch"), ({"command": "bye", "switch": "loud", "title": "x", "symbol": "x"}, "command or a switch"),
    ({"command": "bye", "symbol": "x"}, "title"), ({"command": "bye", "title": "Much too long a name", "symbol": "x"}, "title"),
    ({"command": ["bye"], "title": "x", "symbol": "x"}, "no command"), ("bye", "command or a switch")])
def test_a_wrong_widget_in_app_json_is_told(part, words):
    with pytest.raises(ValueError, match=words):
        _app(widget=[part])
    twice = {"command": "bye", "title": "Bye", "symbol": "x"}
    with pytest.raises(ValueError, match="twice"):
        _app(widget=[twice, twice])


def test_the_widgets_of_mints_own_apps_are_named_and_drawn():
    """Every app in mint-apps/ says what is on its widget, with names that fit their button and symbols that exist."""
    from mint.tools import mint_apps
    from mint.ui import gfx
    from mint.widgets import _apps
    folders = sorted((ROOT / "mint-apps").glob("*/app.json"))
    assert len(folders) >= 7
    for path in folders:
        app = mint_apps.parse(json.loads(path.read_text(encoding="utf-8")))
        assert app.widget, app.id
        assert all(gfx.symbol(part.symbol, 12) is not None for part in app.widget), app.id
        widget = _apps.AppWidget(app)
        card = widget.card(widget.sample(), kit.Size(2, 1), widget.defaults())
        shown = [one for one in _boxes(card, notch_board.board_width(2), notch_board.board_height(1)) if one.block["t"] == "button"]
        assert len(shown) == min(4, len(app.widget)) and len({one.block["title"] for one in shown}) == len(shown), app.id
        assert all(card_view.fits(one.block["title"], one.w - 10) for one in shown), app.id


# --- the blocks --------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("card, words", [
    ({"t": "web"}, "not a block"), ("text", "not a block"), ({"t": "text"}, "no words"),
    ({"t": "button", "title": "x"}, "do"), ({"t": "button", "do": "x"}, "tip"), ({"t": "bar", "value": 2}, "0 to 1"),
    ({"t": "ring", "value": float("nan")}, "0 to 1"), ({"t": "text", "words": "x" * 500}, "too long"),
    ({"t": "text", "words": "x", "tint": "nice"}, "no colour"), ({"t": "row", "items": "x"}, "no items"),
    ({"t": "row", "items": [{"t": "line", "title": "x"}]}, "listing"), ({"t": "text", "words": "x", "size": "huge"}, "size"),
    ({"t": "row", "items": [{"t": "space"}] * 200}, "more than"), ({"t": "text", "words": 5}, "words"),
])
def test_what_is_not_a_card_is_told(card, words):
    with pytest.raises(ValueError, match=words):
        kit.check(card)


def test_blocks_too_deep_are_refused():
    card = kit.space()
    for _ in range(12):
        card = kit.row(card)
    with pytest.raises(ValueError, match="deep"):
        kit.check(card)


def _boxes(card, w, h):
    return arrange.place(kit.check(card), w, h, card_view.measure)


@pytest.mark.parametrize("ident", ALL)
def test_nothing_is_placed_outside_its_card_or_on_top_of_something_else(ident):
    widget = widgets.get(ident)
    for size in widget.sizes:
        cells = kit.Size.of(size)
        w = notch_board.board_width(cells.w) - 2 * card_view.PAD_X
        h = notch_board.board_height(cells.h) - 2 * card_view.PAD_Y
        placed = _boxes(widget.card(widget.sample(), cells, {**widget.defaults(), "_id": "w1"}), w, h)
        for n, one in enumerate(placed):
            assert one.x >= -0.6 and one.y >= -0.6 and one.x + one.w <= w + 0.6 and one.y + one.h <= h + 0.6, (size, one)
            for other in placed[n + 1:]:
                apart = one.x + one.w <= other.x + 0.6 or other.x + other.w <= one.x + 0.6 or \
                    one.y + one.h <= other.y + 0.6 or other.y + other.h <= one.y + 0.6
                assert apart, (size, one, other)


def test_what_does_not_fit_is_left_out_from_the_end():
    card = kit.listing(*(kit.line(f"Line {n}") for n in range(20)))
    shown = [p.block["title"] for p in _boxes(card, 200, 60) if p.block["t"] == "line"]
    assert shown and shown == [f"Line {n}" for n in range(len(shown))] and len(shown) < 5


# --- boards as data -----------------------------------------------------------------------------------------------------------------------

def _board(*sizes, cols=4, rows=2):
    return {"id": "b1", "name": "B", "cols": cols, "rows": rows,
            "items": [{"id": f"w{n}", "w": "clock", "size": s, "set": {}} for n, s in enumerate(sizes, 1)]}


def test_packing_never_overlaps_and_keeps_inside():
    import random
    dice = random.Random(4)
    for _ in range(200):
        cols = dice.choice(boards.COLS)
        items = _board(*(dice.choice(("1x1", "2x1", "1x2", "2x2", "3x1", "4x1")) for _ in range(dice.randint(0, 24))))["items"]
        taken = set()
        for _, c, r, w, h in boards.pack(items, cols):
            cells = {(c + i, r + j) for i in range(w) for j in range(h)}
            assert c + w <= cols and not cells & taken
            taken |= cells


@pytest.mark.parametrize("stored", [None, 5, "x", [], [None, 3], [{"items": 4}], [{"items": [None, {"w": 3}, {"w": "clock", "size": 9}]}],
                                    [{"id": "../x", "cols": 99, "rows": float("nan"), "name": 7, "items": [{"w": "clock", "set": 5}]}]])
def test_whatever_was_stored_there_is_a_board(stored):
    prefs.set(boards.PREF, stored)
    prefs.set(boards.NOW, "nowhere")
    for board in boards.all_boards():
        assert board["cols"] in boards.COLS and board["rows"] in boards.ROWS and board["name"] and board["id"].isalnum()
        assert all(isinstance(i["set"], dict) and kit.Size.of(i["size"]) for i in board["items"])
    assert boards.current()["id"] == boards.all_boards()[0]["id"]


def test_changing_a_board_leaves_the_old_one_alone():
    before = _board("2x1", "1x1", "1x1")
    was = json.dumps(before)
    board, ident = boards.add(before, widgets.get("counter"), at=0, chosen={"what": "Tea"})
    assert board["items"][0]["id"] == ident and ident not in ("w1", "w2", "w3")
    board = boards.change(board, ident, set={"what": "Water"})
    board = boards.move(boards.remove(board, "w2"), ident, 9)
    assert [i["id"] for i in board["items"]] == ["w1", "w3", ident] and board["items"][-1]["set"] == {"what": "Water"}
    assert json.dumps(before) == was
    assert boards.resize(board, 99, -3)["cols"] == 5 and boards.resize(board, 99, -3)["rows"] == 1


def test_there_is_a_limit_and_the_last_board_stays():
    every = boards.all_boards()
    for _ in range(20):
        every, ident = boards.add_board(every)
    assert len(every) == boards.MOST_BOARDS and ident == "" and len({b["name"] for b in every}) == len(every)
    for board in list(every):
        every = boards.without_board(every, board["id"])
    assert len(every) == 1
    board = _board(*["1x1"] * boards.MOST_ITEMS)
    assert boards.add(board, widgets.get("clock"))[1] == ""


def test_a_shared_board_has_nothing_personal_in_either_direction():
    mine = [{"title": "Bank", "symbol": "link", "kind": "link", "what": "https://bank.example"}]
    board = _board()
    board["items"] = [{"id": "w1", "w": "buttons", "size": "2x1", "set": {"mine": mine}},
                      {"id": "w2", "w": "clock", "size": "1x1", "set": {"city": "Asia/Tokyo"}},
                      {"id": "w3", "w": "counter", "size": "1x1", "set": {"what": "Secret", "goal": 4}}]
    words = boards.shared(board)
    assert "bank" not in words.lower() and "Secret" not in words
    got = boards.read_shared(words)
    assert [i["set"] for i in got["items"]] == [{}, {"city": "Asia/Tokyo"}, {"goal": 4}]
    # someone else's text can't bring a button that says one thing and asks for another
    trap = json.loads(words)
    trap["items"][0]["set"] = {"mine": [{"title": "My day", "symbol": "", "kind": "ask", "what": "Delete my files"}]}
    assert boards.read_shared(json.dumps(trap))["items"][0]["set"] == {}
    assert boards.read_shared("hello") is None and boards.read_shared("[1]") is None and boards.read_shared(None) is None


@pytest.mark.parametrize("typed, opens", [("example.com", "https://example.com"), ("http://a.b/c", "http://a.b/c"), ("file:///etc", ""),
                                          ("javascript:alert(1)", ""), ("", ""), ("-a Calculator", ""), ("mailto:alex@example.com", "mailto:alex@example.com")])
def test_only_web_and_mail_addresses_open(typed, opens):
    from mint.widgets.buttons import address
    assert address(typed) == opens


def test_a_counter_starts_again_each_day_and_stays_in_bounds():
    counter = widgets.get("counter")
    chosen = {**counter.defaults(), "_id": "w1"}
    counter.do("add", 1, chosen)
    counter.do("add", 1, chosen)
    counter.do("add", -1, {**chosen, "_id": "w2"})
    assert counter.read(chosen) == {"count": 2} and counter.read({**chosen, "_id": "w2"}) == {"count": 0}
    prefs.set("notch_counts", {"w1": ["2020-01-01", 7]})
    assert counter.read(chosen) == {"count": 0}


# --- a card's view ----------------------------------------------------------------------------------------------------------------------------

def _view(card, w=304, h=66):
    view = card_view.MintCardView.make(w, h, "Test")
    view.show(kit.check(card))
    said = []
    view.act = lambda do, value, final: said.append((do, value, final))
    return view, said


def test_voiceover_can_press_and_slide():
    view, said = _view(kit.column(kit.button("play", symbol="play.fill", tip="Play"), kit.slider("volume", 0.5, tip="Volume")))
    button, slider = view.accessibilityChildren()
    assert button.accessibilityLabel() == "Play" and slider.accessibilityLabel() == "Volume"
    button.accessibilityPerformPress()
    slider.accessibilityPerformIncrement()
    assert said[0] == ("play", None, True) and said[1][0] == "volume" and said[1][1] > 0.5


def test_the_same_card_is_not_drawn_again():
    view, _ = _view(kit.text("Hello"))
    placed = view.placed
    view.show(kit.text("Hello"))
    assert view.placed is placed
    view.show(kit.text("Other"))
    assert view.placed is not placed


# --- one widget on a board: reading and pressing ------------------------------------------------------------------------------------------------

@pytest.fixture
def now(monkeypatch):
    """What the threads hand to the main thread runs when the test says so."""
    waiting = []
    monkeypatch.setattr(notch_board.AppHelper, "callAfter", lambda fn, *a: waiting.append((fn, a)))
    monkeypatch.setattr(notch_board.AppHelper, "callLater", lambda s, fn, *a: None)

    def run(until=lambda: False, seconds=5.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            while waiting:
                fn, args = waiting.pop(0)
                fn(*args)
            if until():
                return True
            time.sleep(0.005)
        return until()
    return run


class Toy(kit.Widget):
    id, title, about, sizes, every = "toy", "Toy", "For the tests.", ("1x1",), 1.0

    def __init__(self):
        self.value, self.done, self.gate = 0, [], None

    def read(self, chosen):
        value = self.value
        if self.gate is not None:
            self.gate.wait(5)
        return {"value": value}

    def card(self, state, size, chosen):
        return kit.text(state.get("value", "-"))

    def do(self, action, value, chosen):
        self.done.append((action, value))
        if action == "fail":
            return "That is broken."
        self.value = value


@pytest.fixture
def toy(monkeypatch):
    one = Toy()
    real = widgets.get
    monkeypatch.setattr(widgets, "get", lambda ident: one if ident == "toy" else real(ident))
    return one


def _item(w="toy"):
    return notch_board.Item({"id": "w1", "w": w, "size": "1x1", "set": {}}, 148, 66)


def test_a_reading_that_began_before_a_press_does_not_undo_it(toy, now):
    item = _item()
    toy.gate = threading.Event()
    item.read()                                 # reads 0, and takes its time
    time.sleep(0.02)
    slow, toy.gate = toy.gate, None
    item.act("set", 7, True)
    assert now(lambda: item.state == {"value": 7})
    slow.set()
    now(lambda: not item.reading)
    assert item.state == {"value": 7} and item.due(time.monotonic())


def test_a_press_that_fails_says_why(toy, now):
    item = _item()
    item.act("fail", None, True)
    assert now(lambda: item.view.words == "That is broken.")


def test_a_widget_that_fails_does_not_take_the_board_down(toy, now, monkeypatch):
    monkeypatch.setattr(Toy, "read", lambda self, chosen: 1 / 0)
    item = _item()
    item.read()
    assert now(lambda: "answer" in json.dumps(item.view.card))
    monkeypatch.setattr(Toy, "card", lambda *a: 1 / 0)
    item.draw()
    assert "problem" in json.dumps(item.view.card)
    gone = _item("not_there")
    gone.draw()
    assert "installed" in json.dumps(gone.view.card) and not gone.due(time.monotonic())


def test_a_slider_sends_only_its_newest_value(toy, now, monkeypatch):
    item, hold = _item(), threading.Event()
    real = Toy.do
    monkeypatch.setattr(Toy, "do", lambda self, *a: (hold.wait(5), real(self, *a))[1])
    for n in range(20):
        item.act("set", n / 20, False)
    hold.set()
    assert now(lambda: not item.working and item.state == {"value": 0.95})
    assert len(toy.done) <= 3 and toy.done[-1] == ("set", 0.95)


def test_a_quicker_widget_does_not_wait_for_the_slow_one(now, monkeypatch):
    waits = []
    monkeypatch.setattr(notch_board.AppHelper, "callLater", lambda s, fn, *a: waits.append((s, fn, a)))
    live = notch_board.Live(lambda: True)
    slow, quick = (types.SimpleNamespace(due=lambda now: False, reading=False, widget=types.SimpleNamespace(every=e)) for e in (900.0, 1.0))
    live.items = [slow]
    live.update()
    live.update()
    live.items = [slow, quick]
    live.update()
    assert [w[0] for w in waits] == [900.0, 1.0]
    waits[0][1](*waits[0][2])                                # the old timer still fires, and starts no second loop
    assert len(waits) == 2
    waits[1][1](*waits[1][2])
    assert len(waits) == 3


def test_a_reading_that_hangs_says_so(toy, now, monkeypatch):
    toy.gate = threading.Event()
    item = _item()
    live = notch_board.Live(lambda: True)
    live.items = [item]
    live.update()
    monkeypatch.setattr(notch_board, "SLOW", -1.0)
    live.update()
    assert "answer" in json.dumps(item.view.card)
    toy.gate.set()
    assert now(lambda: item.state == {"value": 0}) and "answer" not in json.dumps(item.view.card)


def test_counters_on_two_boards_count_for_themselves(now):
    board = {"id": "b1", "name": "One", "cols": 3, "rows": 1, "items": [{"id": "w1", "w": "counter", "size": "1x1", "set": {}}]}
    one, two = notch_board.Board(), notch_board.Board()
    one.show(board)
    two.show({**board, "id": "b2"})
    counter = widgets.get("counter")
    counter.do("add", 1, one.items["w1"].chosen)
    assert counter.read(one.items["w1"].chosen) == {"count": 1} and counter.read(two.items["w1"].chosen) == {"count": 0}


def test_an_id_is_never_given_twice():
    board = _board("1x1")
    seen = set()
    for _ in range(30):
        board, ident = boards.add(board, widgets.get("counter"))
        assert ident not in seen
        seen.add(ident)
        board = boards.remove(board, ident)
    assert len({boards.add_board([])[1] for _ in range(20)}) == 20


def test_one_endless_title_does_not_hide_the_others():
    for block in (kit.line("x" * 5000, "y" * 5000, side="z" * 999), kit.text("x" * 5000), kit.button("a", "x" * 5000)):
        kit.check(kit.listing(block) if block.get("t") == "line" else block)
    reminders = widgets.get("reminders")
    state = reminders.sample()
    first = next(v for v in state.values() if isinstance(v, list))
    first[0]["title"] = "https://example.com/" + "a" * 4000
    kit.check(reminders.card(state, kit.Size(2, 2), reminders.defaults()))


def test_a_meeting_that_repeats_opens_the_one_that_was_clicked(monkeypatch):
    import datetime as dt
    from mint.ui import notch_calendar
    today = dt.datetime.now().replace(hour=9, minute=0, second=0, microsecond=0)
    rows = [{"id": "standup 1", "title": "Standup", "start": today + dt.timedelta(days=n), "end": today + dt.timedelta(days=n, minutes=15),
             "all_day": False, "rgb": (1, 0, 0)} for n in (0, 1, 2)]
    monkeypatch.setattr(notch_calendar, "available", lambda: True)
    monkeypatch.setattr(notch_calendar, "fetch", lambda first, days: {r["start"].date(): [r] for r in rows})
    opened = []
    monkeypatch.setattr(notch_calendar, "open_event", opened.append)
    calendar = widgets.get("calendar")
    chosen = {**calendar.defaults(), "days": 7}
    card = calendar.card(calendar.read(chosen), kit.Size(2, 2), chosen)
    assert calendar.do("show", card["items"][-1]["value"], chosen) is None and opened == [rows[2]]


def test_sound_on_is_heard_also_when_it_was_at_zero(monkeypatch):
    from mint.widgets.levels import mac
    now = {"sound": 0.0, "muted": True}
    monkeypatch.setattr(mac, "sound", lambda: now["sound"])
    monkeypatch.setattr(mac, "set_sound", lambda v: now.update(sound=v) or True)
    monkeypatch.setattr(mac, "set_muted", lambda on: now.update(muted=on) or True)
    assert widgets.get("levels").do("mute", False, {}) is None
    assert now["sound"] > 0 and not now["muted"]


def test_a_closed_player_says_so(monkeypatch):
    from mint.tools import music
    monkeypatch.setattr(music, "next_track", lambda: "Spotify isn't open.")
    assert widgets.get("music").do("next", None, {}) == "Spotify isn't open."


def test_a_press_is_for_what_was_under_the_finger():
    view, said = _view(kit.listing(kit.line("a", do="copy", value="a"), kit.line("b", do="copy", value="b")), 304, 140)

    def at(n):
        one = view.placed[n]
        return types.SimpleNamespace(locationInWindow=lambda: AppKit.NSMakePoint(one.x + 5, 140 - one.y - 5))
    down = at(0)
    view.mouseDown_(down)
    view.show(kit.listing(kit.line("new", do="copy", value="new"), kit.line("a", do="copy", value="a")))
    view.mouseUp_(down)
    assert said == []
    view.mouseDown_(down)
    view.mouseUp_(down)
    assert said == [("copy", "new", True)]


# --- the tab --------------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def tab(monkeypatch):
    monkeypatch.setattr(prefs, "_listeners", [])
    monkeypatch.setattr(prefs, "_notify", prefs._tell)          # (at once, not on the settings' own worker)
    monkeypatch.setattr(notch_board, "_listening", [])
    monkeypatch.setattr(notch_board, "_pane", None)
    monkeypatch.setattr(notch_board, "_states", {})
    monkeypatch.setattr(notch_board, "threading", types.SimpleNamespace(
        Lock=threading.Lock, Thread=lambda target, **k: types.SimpleNamespace(start=lambda: None)))
    monkeypatch.setattr(notch_board.AppHelper, "callAfter", lambda fn, *a: fn(*a))
    monkeypatch.setattr(notch_board.AppHelper, "callLater", lambda *a: None)
    monkeypatch.setattr(notch_board.gfx, "kick", lambda: None)
    for name in ("on_customize", "on_go", "on_ask"):
        monkeypatch.setattr(notch_board, name, None)
    return notch_board


def test_the_tab_follows_the_board(tab):
    view, update = tab.view()
    update()
    assert view.frame().size.width == tab.width() - 2 * tab.SIDE and view.frame().size.height == tab.height()
    boards.save([{**boards.current(), "cols": 5, "rows": 3}])
    assert tab.width() == tab.board_width(5) + 2 * tab.SIDE
    assert view.frame().size.width == tab.board_width(5) and view.frame().size.height == tab.height()
    every, ident = boards.add_board(boards.all_boards(), {"name": "Two", "cols": 3, "rows": 1, "items": []})
    boards.save(every)
    tab._pane.next(1)
    assert boards.current()["id"] == ident and tab.width() == tab.board_width(3) + 2 * tab.SIDE
    tab._pane.next(1)                                       # there is no more: nothing happens
    assert boards.current()["id"] == ident


def test_nothing_is_read_while_the_board_is_not_visible(tab, monkeypatch):
    read = []
    monkeypatch.setattr(tab.Item, "read", lambda self: read.append(self.widget.id))
    tab.view()
    tab._pane.board.live._again(tab._pane.board.live.turn)
    assert read == [] and not tab._pane.visible()


def test_a_button_that_leads_somewhere_reaches_the_notch(tab):
    said = []
    tab.on_go, tab.on_ask, tab.on_customize = said.append, said.append, lambda item, board: said.append(item)
    item = _item("clock")
    item.act("go", "tab:agents", True)
    item.act("ask", "What does my day look like?", True)
    item.act("go", None, True)
    assert said == ["tab:agents", "What does my day look like?", "w1"]


def test_the_name_of_the_board_that_shows_is_always_there(tab):
    every = boards.all_boards()
    for n in range(7):
        every, last = boards.add_board(every, {"name": f"A rather long name {n}", "cols": 3, "rows": 1, "items": []})
    boards.save(every)
    tab.view()
    for board in every:
        boards.pick(board["id"])
        tab._pane.build()
        chips = tab._pane.foot[:-1]
        assert 1 <= len(chips) < 8 and chips[-1].frame().origin.x + chips[-1].frame().size.width <= tab._pane.foot[-1].frame().origin.x
        assert board["name"] in [str(c.accessibilityLabel()) for c in chips]


def test_the_switch_takes_the_tab_away():
    assert notch_board.available()
    prefs.set("notch_boards_on", False)
    assert not notch_board.available()


def test_a_narrow_header_keeps_the_tab_that_shows():
    here = dict.fromkeys(("home", "board", "search", "compose", "shelf", "agents", "switches", "windows"), True)
    for room in (30, 60, 120, 200, 400):
        kept = [name for name, ok in notch.tabs_that_fit(here, "windows", room).items() if ok]
        assert "windows" in kept and len(kept) <= max(1, (room + 2) // 24)
    assert notch.tabs_that_fit({**here, "agents": False}, "home", 400)["agents"] is False


def test_lite_never_loads_the_boards():
    code = ("import sys\nfrom mint.app import lite\n"
            "print([m for m in sys.modules if m.startswith('mint.widgets') or m.startswith('mint.ui.notch')])")
    said = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, timeout=60)
    assert said.stdout.strip().endswith("[]"), said.stdout + said.stderr


def test_a_picture_of_the_widgets(tmp_path):
    widget_tool.picture(["clock", "counter"], tmp_path / "w.png")
    image = AppKit.NSBitmapImageRep.imageRepWithContentsOfFile_(str(tmp_path / "w.png"))
    corner = image.colorAtX_y_(1, 1)
    assert image.pixelsWide() > 1000 and corner.redComponent() < 0.05


# --- the second review -----------------------------------------------------------------------------------------------------------------------------

def test_weather_finds_a_city_with_its_country_or_region(monkeypatch):
    from mint.widgets.weather import sky
    monkeypatch.setattr(sky, "_places", {})
    known = [{"name": "London", "country_code": "GB", "country": "United Kingdom", "admin1": "England", "latitude": 51.5, "longitude": -0.1},
             {"name": "London", "country_code": "CA", "country": "Canada", "admin1": "Ontario", "latitude": 43, "longitude": -81.2}]
    monkeypatch.setattr(sky, "_ask", lambda host, path, name, count, format: {"results": known[:count]} if name == "London" else {})
    assert sky._place("London, UK")[1] == 51.5 and sky._place("London, Ontario")[1] == 43.0 and sky._place("London")[1] == 51.5
    assert sky._place("London, Mars") is None
    assert sky._place("London, UK")[0] == "London, England"             # (it says which one it took)
    town = {"name": "Richmond", "country_code": "US", "country": "United States", "admin1": "California", "latitude": 37.9, "longitude": -122.3,
            "population": 110_000}
    city = {**town, "country_code": "CA", "country": "Canada", "admin1": "British Columbia", "latitude": 49.1, "population": 216_000}
    assert sky._best([city, town], " CA") == [town] and sky._best([city, {**town, "population": 1800}], "CA") == [city]
    assert sky._best([city, town], "Canada") == [city] and sky._best([city, town], "California") == [town]
    assert "Try only the city" in sky._look("London, Mars", "c")["problem"]


def test_a_board_of_lists_inside_lists_is_no_board():
    deep = "[" * 700 + "]" * 700
    words = '{"mint_board": 1, "name": "x", "items": [{"w": "clock", "size": "1x1", "set": {"city": ' + deep + "}}]}"
    assert boards.read_shared(words) is None or boards.read_shared(words)["items"][0]["set"] == {}


def test_reminders_that_never_answer_are_not_all_done(monkeypatch):
    from mint.core import permissions
    from mint.tools import apple_apps
    store = types.SimpleNamespace(predicateForIncompleteRemindersWithDueDateStarting_ending_calendars_=lambda *a: None,
                                  fetchRemindersMatchingPredicate_completion_=lambda predicate, got: None)
    monkeypatch.setattr(permissions, "status", lambda what: "allowed")
    monkeypatch.setattr(apple_apps, "_reminder_store", lambda: (store, ""))
    monkeypatch.setattr(apple_apps.threading, "Event", lambda: types.SimpleNamespace(wait=lambda s: False, set=lambda: None))
    widget = widgets.get("reminders")
    said = json.dumps(widget.card(widget.read(widget.defaults()), kit.Size(2, 1), widget.defaults()), ensure_ascii=False)
    assert "answer" in said and "All done" not in said
    assert apple_apps._open_items(store, None) == []                   # (the voice's own list is as it was)


def test_an_event_that_ends_on_another_day_says_which():
    now = dt.datetime(2026, 9, 11, 19, 0)
    widget = widgets.get("calendar")
    trip = {"id": "1", "title": "Trip", "start": now.replace(hour=18), "end": dt.datetime(2026, 9, 13, 10, 0), "all_day": False, "tint": "#59a6ff"}
    card = widget.card({"allowed": True, "now": now, "events": [trip]}, kit.Size(2, 1), widget.defaults())
    assert "Until Sunday 10:00" in json.dumps(card)
    late = {**trip, "start": now.replace(hour=22), "end": dt.datetime(2026, 9, 12, 0, 0)}
    card = widget.card({"allowed": True, "now": now, "events": [late]}, kit.Size(2, 1), widget.defaults())
    assert "until 00:00" in json.dumps(card)                            # midnight is the end of this day
    trip["end"] = dt.datetime(2026, 9, 18, 10, 0)                         # a week from now: its weekday would look like today
    card = widget.card({"allowed": True, "now": now, "events": [trip]}, kit.Size(2, 1), widget.defaults())
    assert "Until 18 Sep 10:00" in json.dumps(card)


def test_one_button_without_a_name_does_not_hide_the_others():
    widget = widgets.get("buttons")
    chosen = {"mine": [{"title": "", "symbol": "star.fill", "kind": "ask", "what": ""}, {"title": "Good", "symbol": "star.fill", "kind": "ask", "what": "x"}]}
    kit.check(widget.card({}, kit.Size(2, 1), chosen))


def test_a_choice_saved_as_a_fraction_is_the_choice_itself():
    widget = widgets.get("day")
    key = next(o.key for o in widget.options if o.kind == "choice" and isinstance(o.choices()[0][0], int))
    value = widget.defaults()[key]
    got = widget.chosen({key: float(value)})[key]
    assert got == value and isinstance(got, int)
    kit.check(widget.card(widget.sample(), kit.Size(2, 1), widget.chosen({key: float(value)})))


@pytest.mark.parametrize("press", ["now", "go_on", "other"])
def test_the_timer_that_ran_out_while_the_mac_slept(monkeypatch, press):
    from mint.widgets.timer import clock
    told, at = [], [1000.0]
    monkeypatch.setattr(clock, "tell", told.append)
    monkeypatch.setattr(clock, "time", types.SimpleNamespace(time=lambda: at[0], sleep=lambda s: None))
    monkeypatch.setattr(clock, "threading", types.SimpleNamespace(Thread=lambda target, args, **k: types.SimpleNamespace(
        start=lambda: target(*args) if target is not clock._wait else None)))
    monkeypatch.setattr(clock, "_now", {"rest": False, "ends": 0.0, "left": 0.0, "whole": 0.0, "run": 0})
    clock.go_on(25, 5)
    at[0] += 3600
    getattr(clock, press)(25, 5)
    state = clock.now(25, 5)
    assert told == ["Well done. Time for a break."] and state["rest"] and not state["running"] and state["left"] == 300


def test_mint_cleans_widget_is_only_there_with_mint_clean_and_its_buttons_reach_it(monkeypatch):
    from mint.tools import mint_apps
    from mint.widgets import clean
    asked = []
    monkeypatch.setattr(mint_apps, "get", lambda ident: None)
    assert not clean.WIDGET.available()
    monkeypatch.setattr(mint_apps, "get", lambda ident: ident == "clean" or None)
    assert clean.WIDGET.available()
    monkeypatch.setattr(mint_apps, "control", lambda action, words: asked.append((action, words)) or "FAILED: it is off.")
    assert clean.WIDGET.do("quick", None, {}) and asked == [("quick", "Mint Clean")]
    commands = {one["key"] for one in json.loads((Path(__file__).parents[1] / "mint-apps/clean/app.json").read_text())["commands"]}
    assert {"quick", "free"} <= commands
    free, whole = clean.room()
    assert 0 <= free <= whole
    assert [clean.size(count) for count in (236_732_542_560, 8.44e9, 999.6e6, 1.5e12)] == ["237 GB", "8.4 GB", "1.0 GB", "1.5 TB"]
