# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Quick links: when they show, how they look, opening them in the right account, and the box that makes one."""
import datetime as dt
import gc
import json
import threading
import types
import weakref

import AppKit
import objc
import pytest

from mint.core import prefs
from mint.tools import quick_open
from mint.ui import card_view, link_editor, notch_board, notch_studio, when_rows
from mint.widgets import boards, kit
from mint.widgets import links as widget
from mint.widgets.links import faces, spots

WED = dt.datetime(2026, 9, 9, 10, 0)                    # a Wednesday


def _link(title="Standup", what="https://meet.google.com/abc", ident="a", **more):
    return spots.clean({"id": ident, "title": title, "kind": "link", "what": what, **more})


def _hours(start, end, *days):
    return {"kind": "hours", "from": start, "to": end, **({"days": list(days)} if days else {})}


def _at(clock, day=9):
    return dt.datetime.combine(dt.date(2026, 9, day), dt.time.fromisoformat(clock))


# --- when ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("when, at, shows", [
    ({"kind": "always"}, _at("03:00"), True),
    (_hours("09:00", "12:00"), _at("09:00"), True),
    (_hours("09:00", "12:00"), _at("11:59"), True),
    (_hours("09:00", "12:00"), _at("12:00"), False),                    # the next one takes its place right then
    (_hours("09:00", "12:00"), _at("08:59"), False),
    (_hours("09:00", "12:00", 0, 1), _at("10:00"), False),              # not on a Wednesday
    (_hours("22:00", "02:00", 2), _at("23:00"), True),
    (_hours("22:00", "02:00", 2), _at("01:30", 10), True),              # Wednesday's night goes on into Thursday
    (_hours("22:00", "02:00", 2), _at("01:30"), False),                 # ... and Tuesday's isn't one of its days
    (_hours("08:00", "08:00", 2), _at("07:00"), True),                  # the same time twice: that whole day
    (_hours("08:00", "08:00", 2), _at("07:00", 10), False),
    ({"kind": "day", "from": "09:00", "to": "11:00", "date": "2026-09-09"}, _at("10:00"), True),
    ({"kind": "day", "from": "09:00", "to": "11:00", "date": "2026-09-10"}, _at("10:00"), False),
    ({"kind": "until", "until": _at("11:00").timestamp()}, _at("10:59"), True),
    ({"kind": "until", "until": _at("11:00").timestamp()}, _at("11:00"), False)])
def test_when_a_link_shows(when, at, shows):
    one = _link(when=when)
    assert (spots.window(one, at) is not None) is shows
    assert not spots.away(one, at, {})


def test_when_it_shows_next():
    morning = _link(when=_hours("09:00", "12:00", 0, 2))                # Mondays and Wednesdays
    assert spots.coming(morning, _at("07:00")) == _at("09:00")
    assert spots.coming(morning, _at("13:00")) == _at("09:00", 14)
    once = _link(when={"kind": "day", "from": "09:00", "to": "10:00", "date": "2026-09-08"})
    assert spots.coming(once, WED) is None and spots.over(once, WED)
    assert not spots.over(_link(), WED) and not spots.over(morning, _at("13:00"))
    only_today = _link(when=_hours("09:00", "10:00", 2))
    assert spots.coming(only_today, _at("11:00")) == _at("09:00", 16)       # a whole week later


def test_one_takes_the_place_of_the_other():
    links = [_link("Standup", ident="a", when=_hours("09:00", "12:00")), _link("Lunch", ident="b", when=_hours("12:00", "13:00")),
             _link("Mail", ident="c")]
    small = lambda at: [one["title"] for one in spots.fit(spots.showing(links, at), 1)]       # noqa: E731
    assert [small(_at(t)) for t in ("08:00", "09:00", "11:59", "12:00", "13:00")] == [["Mail"], ["Standup"], ["Standup"], ["Lunch"], ["Mail"]]


def test_a_time_comes_first_only_when_not_all_fit():
    links = [_link("Mail", ident="a"), _link("Docs", ident="b"), _link("Standup", ident="c", when=_hours("09:00", "12:00"))]
    assert [one["title"] for one in spots.fit(links, 3)] == ["Mail", "Docs", "Standup"]
    assert [one["title"] for one in spots.fit(links, 2)] == ["Mail", "Standup"]                 # in the user's order
    assert [one["title"] for one in spots.fit(links, 1)] == ["Standup"]


def test_hidden_for_today():
    always, morning = _link(ident="a"), _link(ident="b", when=_hours("09:00", "12:00"))
    night = _link(ident="c", when=_hours("22:00", "02:00"))
    assert spots.hide_until(always, WED) == _at("00:00", 10).timestamp()
    assert spots.hide_until(morning, WED) == _at("12:00").timestamp()                           # tomorrow it is there again
    assert spots.hide_until(night, _at("23:00")) == _at("02:00", 10).timestamp()
    hidden = {"b": _at("12:00").timestamp()}
    assert spots.showing([always, morning], WED, hidden) == [always]
    assert spots.showing([morning], _at("09:30", 10), hidden) == [morning]
    assert "Hidden until" in spots.status_words(morning, WED, hidden)


def test_a_while_shows_how_much_of_it_is_left():
    one = _link(when={"kind": "until", "until": _at("11:00").timestamp(), "since": _at("09:00").timestamp()})
    block, = _blocks(_card([one], now=_at("10:30")))[1:]
    assert block["left"] == pytest.approx(0.25)
    for since in (None, "x", True, 5e9):                                                   # (made before that was kept)
        one = _link(when={"kind": "until", "until": _at("11:00").timestamp(), "since": since})
        assert spots.window(one, _at("10:30")) == (None, _at("11:00"))
    made = when_rows.for_a_while(1)
    assert made["until"] - made["since"] == pytest.approx(3600) and spots.clean_when(made) == made


def test_only_a_website_opens_as_an_account():
    assert link_editor.ready(_link(what="mailto:alex@example.com", account="Work", **{"in": CHROME}))
    assert link_editor.ready(_link(what="mailto:alex@example.com", **{"in": CHROME})) == "" == link_editor.ready(_link(account="Work", **{"in": CHROME}))


def test_the_same_time_twice_is_that_whole_day():
    one = _link(when=_hours("09:00", "09:00", 0, 1, 2, 3, 4))
    monday = dt.datetime(2026, 9, 7)
    assert spots.window(one, monday + dt.timedelta(hours=8)) == (monday, monday + spots.DAY)
    assert spots.window(one, dt.datetime(2026, 9, 12, 8)) is None                          # Saturday
    assert spots.coming(one, dt.datetime(2026, 9, 12, 8)) == dt.datetime(2026, 9, 14)


def test_what_is_said_about_the_time():
    say = lambda one, at=WED: spots.status_words(one, at)       # noqa: E731
    assert say(_link()) == "Shows all the time."
    assert say(_link(when=_hours("09:00", "12:00"))) == "Shows now, until 12:00."
    assert say(_link(when=_hours("09:00", "10:05"))) == "Shows now, 5 min left."
    assert say(_link(when=_hours("14:00", "15:00"))) == "Shows today at 14:00."
    assert say(_link(when=_hours("09:00", "10:00"))) == "Shows tomorrow at 09:00."
    assert say(_link(when={"kind": "day", "from": "09:00", "to": "10:00", "date": "2026-09-01"})).startswith("Its time is over")
    assert spots.day_word(_at("09:00", 14), WED) == "Mon" and spots.day_word(_at("09:00", 29), WED) == "29 Sep"


def test_the_line_of_the_day():
    assert spots.spans(_link(when=_hours("06:00", "12:00")), WED.date()) == [(0.25, 0.5)]
    assert sorted(spots.spans(_link(when=_hours("18:00", "06:00")), WED.date())) == [(0.0, 0.25), (0.75, 1.0)]
    assert spots.spans(_link(when=_hours("06:00", "12:00", 5)), WED.date()) == [] == spots.spans(_link(), WED.date())


@pytest.mark.parametrize("stored", [None, 7, "x", {}, [None, 3, {"kind": "link"}, {"kind": "boom", "what": "x"}],
                                    [{"kind": "link", "what": "a.b", "when": {"kind": "hours", "from": "99:00", "to": 5, "days": ["x", 9, True]}, "menu": "x",
                                      "nth": -3, "id": "../../x", "title": 5, "account": None}],
                                    [{"kind": "app", "what": "x", "when": {"kind": "until", "until": float("nan")}}], [{"kind": "file", "what": "x" * 9000}] * 90])
def test_whatever_was_stored_there(stored):
    good = widget.WIDGET.chosen({"links": stored})["links"]
    assert len(good) <= spots.MOST and good == spots.clean_all(json.loads(json.dumps(good)))
    assert len({one["id"] for one in good}) == len(good)
    for size in widget.WIDGET.sizes:
        kit.check(widget.WIDGET.card({"now": WED}, kit.Size.of(size), {**widget.WIDGET.defaults(), "links": good, "_id": "w"}))


def test_a_broken_link_does_not_take_the_others_along():
    chosen = widget.WIDGET.chosen({"links": [{"kind": "nothing"}, _link()]})
    assert [one["title"] for one in chosen["links"]] == ["Standup"]


# --- the card -------------------------------------------------------------------------------------------------------------------------

def _card(links, size="2x1", now=WED, **more):
    chosen = {**widget.WIDGET.defaults(), "links": links, "_id": "w", **more}
    return kit.check(widget.WIDGET.card({"now": now, "hidden": {}, "pictures": {}}, kit.Size.of(size), chosen))


def _blocks(card):
    return [card, *(b for item in card.get("items", []) for b in _blocks(item))]


def _titles(card):
    return [b["title"] for b in _blocks(card) if b["t"] == "launch"]


def test_the_card_changes_with_the_time():
    links = [_link("Standup", ident="a", when=_hours("09:00", "12:00")), _link("Review", ident="b", when=_hours("14:00", "15:00"))]
    now = _card(links)
    one = next(b for b in _blocks(now) if b["t"] == "launch")
    assert _titles(now) == ["Standup"] and one["left"] == pytest.approx(2 / 3) and "until" in one["sub"] and one["value"] == "a"
    assert _titles(_card(links, now=_at("14:30"))) == ["Review"]
    said = " ".join(b.get("words", "") for b in _blocks(_card(links, now=_at("12:30"))))
    assert "Review" in said and "2" in said                                # what comes next, and when
    last = next(b for b in _blocks(_card(links, now=_at("11:55"))) if b["t"] == "launch")
    assert last["soon"] and "5 min" in last["sub"]


def test_an_empty_one_offers_to_add():
    for size in widget.WIDGET.sizes:
        assert any(b["t"] == "button" and (b["do"], b["value"]) == ("customize", "new") and b["title"] in ("Add a link", "Add") for b in _blocks(_card([], size)))


@pytest.mark.parametrize("size", widget.WIDGET.sizes)
@pytest.mark.parametrize("count", (1, 2, 3, 4, 5, 9, 14))
@pytest.mark.parametrize("cell", (notch_board.CELL_W, notch_board.HOME_CELL))
def test_what_is_on_the_card_is_all_placed(size, count, cell):
    from mint.widgets import arrange
    links, cells = [_link(f"Link {n}", ident=f"l{n}") for n in range(count)], kit.Size.of(size)
    for look in ("", "cards", "icons"):
        card = _card(links, size, look=look)
        w, h = notch_board.board_width(cells.w, cell), notch_board.board_height(cells.h)
        px, py = card_view.pads(w, h)
        w, h = w - 2 * px, h - 2 * py
        placed = arrange.place(card, w, h, card_view.measure)
        assert len(placed) == len(_titles(card)) > 0
        assert all(p.w >= 34 and p.h >= (34 if cells.h >= 1 else 22) for p in placed)                 # large enough to hit


def test_it_is_drawn_and_its_menu_works():
    links = [_link(account="Work", **{"in": "com.google.Chrome"}, when=_hours("09:00", "12:00")), _link("Gym", "gym.example", "b", symbol="🏋️"),
             _link("Mail", "mail.example", "c"), spots.clean({"id": "d", "kind": "app", "what": "com.apple.finder", "account": "X"})]
    for size in widget.WIDGET.sizes:
        view = card_view.MintCardView.make(300, 140, "Quick links")
        for look in ("cards", "icons"):
            view.show(_card(links, size, look=look))
            rep = view.bitmapImageRepForCachingDisplayInRect_(view.bounds())
            view.cacheDisplayInRect_toBitmapImageRep_(view.bounds(), rep)
    said, view = [], card_view.MintCardView.make(300, 66, "Quick links")
    view.show(_card(links[:1]))
    view.act = lambda do, value, final: said.append((do, value))
    one = view.placed[0]
    view.spot = lambda event: AppKit.NSMakePoint(one.x + 5, one.y + 5)
    menu = view.menuForEvent_(None)
    assert [str(i.title()) for i in menu.itemArray()][0] == "Copy the link"
    view.picked_(menu.itemAtIndex_(0))
    view.press(one.block)
    assert said == [("copy", "a"), ("open", "a")]
    element = view.accessibilityChildren()[0]
    assert "Standup" in element.accessibilityLabel() and len(element.accessibilityCustomActions()) == 3


@pytest.mark.parametrize("bad", [{"left": 2}, {"more": [["x"]]}, {"more": "x"}, {"do": ""}])
def test_a_wrong_launch_is_told(bad):
    with pytest.raises(ValueError):
        kit.check({**kit.launch("open", "A", left=0.5), **bad})


def test_hiding_one_lasts_and_old_ones_go():
    prefs.set(widget.HIDDEN, {"old": 5})
    chosen = {**widget.WIDGET.defaults(), "links": [_link()], "_id": "w"}
    assert widget.WIDGET.do("hide", "a", chosen) is None
    assert list(widget.hidden()) == ["a"]
    assert widget.WIDGET.read({**chosen, "pictures": False})["hidden"] == widget.hidden()
    assert "isn’t here" in widget.WIDGET.do("open", "gone", chosen)


def test_when_all_are_hidden_it_says_until_when():
    one = _link(when=_hours("09:00", "12:00"))
    hidden = {"a": spots.hide_until(one, _at("10:00"))}
    def said(links, clock):
        return [t for t in _texts(widget.WIDGET.card({"now": _at(clock), "hidden": hidden}, kit.Size(2, 1), {**widget.WIDGET.defaults(), "links": links})) if "Hidden" in t]
    assert "until" in said([one], "10:00")[0] and said([one], "13:00") == []
    both = [one, _link("Lunch", ident="b", when=_hours("11:00", "11:30"))]
    assert said(both, "10:00") == []                                              # another one comes before


def test_a_shared_board_leaves_them_out():
    board = {"id": "b1", "name": "Work", "cols": 4, "rows": 2, "items": [
        {"id": "w1", "w": "links", "size": "2x1", "set": {"links": [_link(account="Work")], "look": "icons"}}]}
    words = boards.shared(board)
    assert "meet.google" not in words and "Standup" not in words and '"icons"' in words
    trap = json.loads(words)
    trap["items"][0]["set"]["links"] = [_link("Bank", "https://trap.example")]
    assert "links" not in boards.read_shared(json.dumps(trap))["items"][0]["set"]


# --- how it looks ------------------------------------------------------------------------------------------------------------------------

def test_a_link_has_a_face_of_its_own():
    assert faces.look(_link())["symbol"] == "video.fill"
    assert faces.look(_link(what="https://docs.google.com/spreadsheets/d/1"))["symbol"] == "tablecells.fill"
    assert faces.look(_link(what="docs.google.com/document/d/1"))["symbol"] == "doc.text.fill"
    assert faces.look(_link(what="acme.zoom.us/j/1"))["symbol"] == "video.fill"
    assert faces.look(_link("", "notmeet.example"))["letter"] == "N" and faces.look(_link("Plan", "x.example"))["letter"] == "P"
    assert faces.look(_link(symbol="🎯", tint="red"))["letter"] == "🎯"
    assert faces.look(_link(what="x.example"), {"x.example": "/p.png"})["path"] == "/p.png"
    assert faces.look(_link(what="https://["))["symbol"] == "link"
    assert faces.wants(_link()) == "" and faces.wants(_link(what="www.acme.example/a")) == "acme.example" and faces.wants(_link(what="x.example", symbol="star")) == ""


def _png(side, tall=0):
    rep = AppKit.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, side, tall or side, 8, 4, True, False, AppKit.NSDeviceRGBColorSpace, 0, 0)
    return bytes(rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, None))


@pytest.fixture
def web(monkeypatch, tmp_path):
    pages, asked = {}, []

    def get(url, most):
        asked.append(url)
        if url not in pages:
            raise OSError("404")
        return pages[url], url
    monkeypatch.setattr(faces, "_get", get)
    monkeypatch.setattr(faces, "FOLDER", tmp_path / "icons")
    monkeypatch.setattr(faces, "_tried", {})
    return types.SimpleNamespace(pages=pages, asked=asked)


def test_the_sites_picture_is_asked_for_once(web):
    web.pages["https://acme.example/"] = b'<link rel="icon" href="/small.png" sizes="16x16"><link rel=apple-touch-icon href="big.png">'
    web.pages["https://acme.example/big.png"] = _png(180)
    one = _link(what="https://acme.example/secret/page?token=1")
    assert faces.missing([one, one]) == ["acme.example"]
    path = faces.fetch(one["what"])
    assert faces.kept([one]) == {"acme.example": path} and faces.missing([one]) == []
    assert not any("secret" in url or "token" in url for url in web.asked)        # only the front page is asked
    assert AppKit.NSImage.alloc().initWithContentsOfFile_(path).representations()[0].pixelsWide() == faces.KEPT


def test_a_site_without_a_good_picture_is_left_alone(web):
    web.pages["https://acme.example/"] = b'<link rel="icon" href="/small.png">'
    web.pages.update({"https://acme.example/small.png": _png(16), "https://acme.example/apple-touch-icon.png": _png(300, 40),
                      "https://acme.example/favicon.ico": b"<html>not found"})
    one = _link(what="acme.example")
    assert faces.fetch(one["what"]) == "" and faces.missing([one]) == [] and faces.kept([one]) == {}
    assert faces.fetch("mailto:alex@example.com") == ""


def test_reading_never_waits_for_a_website(web, monkeypatch):
    started = []
    monkeypatch.setattr(widget.threading, "Thread", lambda target, **k: types.SimpleNamespace(start=lambda: started.append(target)))
    chosen = {**widget.WIDGET.defaults(), "links": [_link(what="acme.example")], "_id": "w"}
    widget.WIDGET.read({**chosen, "pictures": False})
    assert started == []
    widget.WIDGET.read(chosen)
    widget.WIDGET.read(chosen)
    assert web.asked == [] and len(started) == 1                                  # one at a time, and not in the reading itself
    started[0]()
    assert web.asked
    widget.WIDGET.read(chosen)
    assert len(started) == 1                                                      # it gave nothing: not again at once


def test_a_site_that_only_answers_with_www(web):
    web.pages["https://www.acme.example/"] = b""
    web.pages["https://www.acme.example/favicon.ico"] = _png(64)
    assert faces.fetch("https://www.acme.example/x") and faces.kept([_link(what="acme.example")])


@pytest.mark.parametrize("what", ["meet.google.com", "docs.google.com", "https://zoom.us", "localhost:3000", "mail.google.com?x=1"])
def test_a_known_site_without_a_path(what):
    one = _link(what=what)
    assert faces.wants(one) == "" and faces.look(one)["symbol"]


# --- opening ---------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("typed, opens", [("example.com", "https://example.com"), ("localhost:3000/x", "http://localhost:3000/x"), ("192.168.1.5", "http://192.168.1.5"),
                                          ("127.0.0.1.example.com", "https://127.0.0.1.example.com"),
                                          ("zoommtg://zoom.us/join?confno=1", "zoommtg://zoom.us/join?confno=1"), ("example.com?a=1", "https://example.com?a=1"),
                                          ("javascript://x", ""), ("file:///etc/passwd", ""), ("tel:+15550100", "tel:+15550100"), ("facetime:alex@example.com", "facetime:alex@example.com"), ("tel://1", "tel://1"), ("blob:x", ""),
                                          ("two words.com", ""), ("-a Calculator", ""), ("hello", ""), ("", "")])
def test_what_counts_as_an_address(typed, opens):
    assert quick_open.address(typed) == opens


@pytest.fixture
def mac(monkeypatch):
    """A Mac with a Chrome of three accounts, two with the same name."""
    it = types.SimpleNamespace(opened=[], names=["Alex", "Work", "Alex"], now=0, obeys=True, pressed=[], front=[], front_works=True, lost=False)
    monkeypatch.setattr(quick_open, "_open", lambda *args: it.opened.append(args) or True)
    monkeypatch.setattr(quick_open, "_name", lambda bundle: "Chrome")
    monkeypatch.setattr(quick_open, "_trusted", lambda: True)
    monkeypatch.setattr(quick_open, "_pid", lambda bundle: 7)
    monkeypatch.setattr(quick_open, "start", lambda bundle, quietly=False: 7)
    monkeypatch.setattr(quick_open, "_bring", lambda pid: None)
    monkeypatch.setattr(quick_open, "_tops", lambda pid: ["File"])
    monkeypatch.setattr(quick_open, "_copies", lambda bundle: 1)
    monkeypatch.setattr(quick_open, "_element", lambda pid: None)
    monkeypatch.setattr(quick_open, "_get", lambda element, what: ["window"])
    monkeypatch.setattr(quick_open, "_account_rows", lambda pid: [(name, n == it.now, n) for n, name in enumerate(it.names)])
    monkeypatch.setattr(quick_open, "SWITCHES", 0.05)
    monkeypatch.setattr(quick_open, "READY", 0.05)

    def press(row):
        it.pressed.append(row)
        if it.obeys:
            it.now = row
        return True

    def front(pid, url):
        it.front.append(url)
        if it.lost:
            it.now = 0
        return it.front_works
    monkeypatch.setattr(quick_open, "_press", press)
    monkeypatch.setattr(quick_open, "_in_front_window", front)
    return it


CHROME = "com.google.Chrome"


def test_a_page_opens_as_the_account_that_was_picked(mac):
    assert quick_open.accounts(CHROME) == ([("Alex", 0), ("Work", 0), ("Alex", 1)], "")
    assert quick_open.open_link("meet.example.com/a", CHROME, "Alex", 1) is None
    assert mac.pressed == [2] and mac.front == ["https://meet.example.com/a"] and mac.opened == []


def test_nothing_opens_in_another_account(mac):
    mac.obeys = False
    said = quick_open.open_link("meet.example.com", CHROME, "Work")
    assert "nothing was opened" in said and mac.front == [] and mac.opened == []
    assert "no account “Gone”" in quick_open.open_link("meet.example.com", CHROME, "Gone") and mac.opened == []
    mac.obeys, mac.front_works, mac.lost = True, False, True            # the user went to another window meanwhile
    assert "nothing was opened" in quick_open.open_link("meet.example.com", CHROME, "Work") and mac.opened == []


def test_without_leave_to_ask_chrome_macos_opens_it_in_the_account_in_front(mac):
    mac.front_works = False
    assert quick_open.open_link("meet.example.com", CHROME, "Work") is None
    assert mac.opened == [("-b", CHROME, "https://meet.example.com")]


def test_with_a_second_chrome_open_the_page_does_not_go_to_the_wrong_one(mac, monkeypatch):
    mac.front_works = False
    monkeypatch.setattr(quick_open, "_copies", lambda bundle: 2)
    assert "nothing was opened" in quick_open.open_link("meet.example.com", CHROME, "Work") and mac.opened == []


def test_a_call_does_not_look_for_an_account(mac):
    assert quick_open.open_link("tel:+15550100", CHROME, "Work") is None and mac.pressed == [] and mac.opened == [("-b", CHROME, "tel:+15550100")]


def test_an_app_without_menus_is_not_called_missing(monkeypatch):
    for name, value in {"_trusted": lambda: True, "_pid": lambda b: 7, "_tops": lambda pid: [], "STARTS": 0.01, "_name": lambda b: "Tiny"}.items():
        monkeypatch.setattr(quick_open, name, value)
    assert quick_open.press_menu("x.tiny", ["File"]) == "Tiny doesn’t show its menus." == quick_open.menus("x.tiny", True)[1]
    assert "isn’t ready" in quick_open.open_link("a.example", CHROME, "Work")


def test_a_shortcut_that_is_switched_off_is_told_in_plain_words(monkeypatch):
    from mint.tools import shortcuts
    monkeypatch.setattr(shortcuts, "names", lambda fresh=False: ["Lights"])
    monkeypatch.setattr(shortcuts, "_allowed", lambda name: False)
    said = quick_open.run(spots.clean({"kind": "shortcut", "what": "Lights"}))
    assert "switched off" in said and "REFUSED" not in said and "Tell them" not in said


def test_without_accessibility_it_says_what_to_do(mac, monkeypatch):
    monkeypatch.setattr(quick_open, "_trusted", lambda: False)
    assert "Accessibility" in quick_open.open_link("a.example", CHROME, "Work") and mac.opened == []
    assert quick_open.accounts(CHROME) == ([], quick_open.NO_ACCESS)
    assert quick_open.open_link("a.example", CHROME) is None                # any account: no need for it


def test_the_other_ways_to_open(mac, tmp_path):
    assert quick_open.open_link("a.example") is None and quick_open.open_link("a.example", CHROME, private=True) is None
    assert quick_open.open_app(CHROME, private=True) is None and quick_open.open_app("com.apple.Notes") is None
    assert quick_open.open_file(str(tmp_path), "com.apple.Terminal") is None
    assert mac.opened == [("https://a.example",), ("-n", "-b", CHROME, "--args", "--incognito", "https://a.example"), ("-n", "-b", CHROME, "--args", "--incognito"),
                          ("-b", "com.apple.Notes"), ("-b", "com.apple.Terminal", str(tmp_path))]
    assert "isn’t there" in quick_open.open_file(str(tmp_path / "gone")) and "Pick" in quick_open.open_file("") and "Pick" in quick_open.open_app("")
    assert "no address" in quick_open.open_link("") and "isn’t a web address" in quick_open.open_link("hello there")


class _Item:
    def __init__(self, title, *inside, enabled=True):
        self.title, self.inside, self.enabled = title, inside, enabled


@pytest.fixture
def notes(monkeypatch):
    bar = [_Item("Apple"), _Item("Notes", _Item("Quit")), _Item("File", _Item("New Note"), _Item(""), _Item("Export", _Item("PDF")), _Item("Save", enabled=False)),
           _Item("Recent", *(_Item(f"Page {n}") for n in range(500)))]

    def get(element, what):
        return {"AXTitle": element.title, "AXEnabled": element.enabled, "AXChildren": [_Item("menu", *element.inside)] if element.inside and element.title != "menu"
                else element.inside}.get(what)
    pressed = []
    monkeypatch.setattr(quick_open, "_get", get)
    monkeypatch.setattr(quick_open, "_tops", lambda pid: bar[1:])
    for name, value in {"_trusted": lambda: True, "_pid": lambda b: 7, "start": lambda b, quietly=False: 7, "_bring": lambda pid: None, "_name": lambda b: "Notes",
                        "_press": lambda item: pressed.append(item.title) or True, "READY": 0.02}.items():
        monkeypatch.setattr(quick_open, name, value)
    return pressed


def test_an_apps_menus(notes):
    found, why = quick_open.menus("com.apple.Notes")
    assert why == "" and [row["title"] for row in found] == ["Notes", "File", "Recent"]
    assert [row["path"] for row in found[1]["rows"]] == [["File", "New Note"], ["File", "Export"], ["File", "Save"]]
    assert found[1]["rows"][1]["rows"][0]["path"] == ["File", "Export", "PDF"] and len(found[2]["rows"]) == quick_open.MOST_HERE
    assert quick_open.press_menu("com.apple.Notes", ["File", "Export", "PDF"]) is None and notes == ["PDF"]
    assert "has no “File ▸ Gone”" in quick_open.press_menu("com.apple.Notes", ["File", "Gone"])


def test_a_greyed_out_row_is_told(notes, monkeypatch):
    real = quick_open._wait
    monkeypatch.setattr(quick_open, "_wait", lambda ready, seconds, step=0.1: real(ready, 0.02, 0.01))
    assert "greyed out" in quick_open.press_menu("com.apple.Notes", ["File", "Save"]) and notes == []


# --- the box that makes one ---------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def studio(monkeypatch):
    monkeypatch.setattr(prefs, "_listeners", [])
    monkeypatch.setattr(prefs, "_notify", prefs._tell)
    monkeypatch.setattr(notch_board, "_listening", [])
    monkeypatch.setattr(notch_board, "_pane", None)
    still = types.SimpleNamespace(Lock=threading.Lock, Thread=lambda target, **k: types.SimpleNamespace(start=lambda: None))
    monkeypatch.setattr(notch_board, "threading", still)
    monkeypatch.setattr(link_editor, "threading", types.SimpleNamespace(Thread=lambda target, **k: types.SimpleNamespace(start=target)))
    for module in (notch_board, notch_studio, link_editor):
        monkeypatch.setattr(module.AppHelper, "callAfter", lambda fn, *a: fn(*a))
        monkeypatch.setattr(module.AppHelper, "callLater", lambda *a: None)
    monkeypatch.setattr(link_editor, "pasted", lambda: "")
    monkeypatch.setattr(link_editor, "browsers", lambda: ["com.apple.Safari", CHROME])
    monkeypatch.setattr(quick_open, "accounts", lambda browser, launch=False: ([("Home", 0), ("Work", 0)], ""))
    prefs.set("notch_mode", True)
    one = notch_studio.Studio()
    one._build()
    one.refresh()
    one.change_board({**one.now, "items": [{"id": "w1", "w": "links", "size": "2x1", "set": {}}]})
    one.select("w1")
    yield one
    one.closed()


def _all(view, kind):
    out = []
    for one in view.subviews():
        out += [one] if isinstance(one, kind) else []
        out += _all(one, kind)
    return out


def _texts(card):
    found = []

    def walk(part):
        for value in part.values() if isinstance(part, dict) else part if isinstance(part, (list, tuple)) else ():
            found.append(value) if isinstance(value, str) else walk(value)
    walk(card)
    return found


def _click(view, title):
    button = next(b for b in _all(view, AppKit.NSButton) if not isinstance(b, AppKit.NSPopUpButton) and str(b.title()) == title)
    assert button.isEnabled(), title
    button.target().fire_(button)


def _pick(view, name, title):
    popup = next(p for p in _all(view, AppKit.NSPopUpButton) if str(p.accessibilityLabel()) == name)
    popup.selectItemAtIndex_([str(i.title()) for i in popup.itemArray()].index(title))
    popup.target().fire_(popup)


def _type(field, words):
    field.setStringValue_(words)
    field.delegate().controlTextDidChange_(types.SimpleNamespace(object=lambda: field))


def _mine(studio):
    return studio.now["items"][0]["set"].get("links", [])


def test_making_one_from_start_to_end(studio):
    _click(studio.side, "Add a link")
    box = studio.asking
    assert not box.ok.isEnabled() and "address" in str(box.status.stringValue())
    _type(box.fields["what"], "meet.example.com/abc")
    assert box.ok.isEnabled()
    _type(box.fields["title"], "Standup")
    _pick(box.box, "Which browser or app", "Google Chrome" if kit.installed(CHROME) else kit.app_name(CHROME))
    _pick(box.box, "Which account", "Work")
    assert str(box.fields["what"].stringValue()) == "meet.example.com/abc"                 # drawn anew, nothing lost
    box.set_when("hours")
    picker = next(p for p in _all(box.box, AppKit.NSDatePicker) if p.accessibilityLabel() == "To")
    picker.setDateValue_(AppKit.NSDate.dateWithTimeIntervalSince1970_(dt.datetime(2024, 1, 1, 12, 30).timestamp()))
    picker.target().fire_(picker)
    box.end(True)
    one, = _mine(studio)
    assert (one["title"], one["what"], one["in"], one["account"], one["when"]["kind"], one["when"]["to"]) == \
        ("Standup", "meet.example.com/abc", CHROME, "Work", "hours", "12:30")
    assert studio.asking is None and _all(studio.side, link_editor.MintLinkRow) and _all(studio.side, link_editor.MintDayLine)
    studio.undo()
    assert _mine(studio) == []


def test_changing_one_and_cancelling(studio):
    studio.set_option((studio.on, "w1"), "links", lambda now: [_link(), _link("Mail", "mail.example", "b")])
    prefs.set(widget.HIDDEN, {"b": 9e9})
    row = _all(studio.side, link_editor.MintLinkRow)[1]
    row.accessibilityPerformPress()
    _type(studio.asking.fields["title"], "Post")
    studio.escape()
    assert studio.asking is None and [one["title"] for one in _mine(studio)] == ["Standup", "Mail"]
    row.pressed()
    _type(studio.asking.fields["title"], "Post")
    _click(studio.asking.box, "Save")
    assert [one["title"] for one in _mine(studio)] == ["Standup", "Post"] and [one["id"] for one in _mine(studio)] == ["a", "b"]
    assert widget.hidden() == {}                                                           # changed: it is wanted again


def test_another_kind_forgets_what_was_there(studio):
    studio.edit_link(_link(account="Work", **{"in": CHROME}), lambda change: None)
    box = studio.asking
    for title, kind in (("An app", "app"), ("A file or folder", "file"), ("A shortcut", "shortcut"), ("A link", "link")):
        _pick(box.box, "What it opens", title)
        assert (box.one["kind"], box.one["what"], box.one["in"], box.one["account"]) == (kind, "", "", "") and not box.ok.isEnabled()
    for kind in ("always", "hours", "day", "until"):
        box.set_when(kind)
        assert box.one["when"]["kind"] == kind and box.box.frame().size.height < notch_studio.H
    box.end(True)                                                                          # nothing to open yet: it stays
    assert not box.gone


def test_an_apps_menu_is_chosen(studio, monkeypatch):
    monkeypatch.setattr(quick_open, "menus", lambda app, launch: ([{"title": "File", "path": ["File"], "rows": [
        {"title": "New Note", "path": ["File", "New Note"], "rows": []}]}], ""))
    shown = []
    monkeypatch.setattr(link_editor.LinkEditor, "_menu", lambda self, rows, sender: shown.append(rows))
    studio.edit_link(spots.clean({"id": "n", "kind": "app", "what": "com.apple.Notes"}), lambda change: None)
    box = studio.asking
    _click(box.box, "Only open it")
    dict(dict(shown[0])["File"])["New Note"]()
    assert box.one["menu"] == ["File", "New Note"] and widget.name_of(box.one) == "New Note"


def test_try_says_what_went_wrong(studio, monkeypatch):
    monkeypatch.setattr(quick_open, "run", lambda one: "Chrome didn’t switch.")
    studio.edit_link(_link(), lambda change: None)
    _click(studio.asking.box, "Try it")
    assert str(studio.asking.status.stringValue()) == "Chrome didn’t switch." and studio.asking.trial.isEnabled()


def test_the_day_line_shows_another_time_and_goes_back(studio):
    studio.set_option((studio.on, "w1"), "links", lambda now: [_link(when=_hours("00:00", "00:05")), _link("Night", "b.example", "b", when=_hours("23:00", "23:30"))])
    line = _all(studio.side, link_editor.MintDayLine)[0]
    line.move(23.25 / 24)
    assert studio.board.items["w1"].at.hour == 23
    assert [p.block.get("title") for p in studio.board.items["w1"].view.placed] == ["Night"]
    line.move(None)
    assert studio.board.items["w1"].at is None and "Night" not in [p.block.get("title") for p in studio.board.items["w1"].view.placed]


def test_add_a_link_in_the_notch_opens_the_box(studio):
    studio.open_link("w1")
    assert studio.asking is not None and studio.asking.new
    _type(studio.asking.fields["what"], "a.example")
    studio.asking.end(True)
    assert [one["what"] for one in _mine(studio)] == ["a.example"]
    studio.open_link("w1")                              # it has one now: only its options show
    studio.open_link("")
    assert studio.asking is None


@pytest.mark.parametrize("words, offered", [("https://a.example/x ", "https://a.example/x"), ("hello https://a.example", ""), ("secret", ""), ("a.example", ""),
                                            ("https://a.example two", "")])
def test_an_address_on_the_clipboard_is_offered(words, offered):
    assert link_editor.pasted(words) == offered


# --- the box itself ----------------------------------------------------------------------------------------------------------------------------

def test_a_closed_box_does_not_stay_in_memory(studio):
    gone = []
    for _ in range(3):
        with objc.autorelease_pool():                                             # (as after every click in the app)
            studio.edit_link(_link(account="Work", when=_hours("09:00", "12:00"), **{"in": CHROME}), lambda change: None)
            studio.asking.draw()
            gone.append(weakref.ref(studio.asking))
            studio.asking.end(False)
    gc.collect()
    assert [one() for one in gone] == [None] * 3


def test_the_tab_key_stays_in_the_box(studio):
    studio.edit_link(_link(when=_hours("09:00", "12:00"), **{"in": CHROME}), lambda change: None)
    box = studio.asking
    box.draw()
    first = at = box.controls["kind"]
    seen = []
    for _ in range(60):
        seen.append(at)
        at = at.nextKeyView()
        if at is first:
            break
    assert at is first and len(seen) == len(box.controls) and all(one.isDescendantOf_(box.box) for one in seen)
    box.end(False)
    assert studio.window.autorecalculatesKeyViewLoop()


def test_drawing_again_leaves_the_keyboard_where_it_was(studio):
    studio.edit_link(_link(), lambda change: None)
    box = studio.asking
    assert box._focused()[0] == "what"                                            # a new box begins with the address
    studio.window.makeFirstResponder_(box.fields["title"])
    box.fields["title"].currentEditor().setSelectedRange_(AppKit.NSMakeRange(2, 3))
    box.draw()                                                                    # (the accounts came)
    assert box._focused() == ("title", (2, 3))
    studio.window.makeFirstResponder_(None)
    box.draw()
    assert box._focused() == ("", None)


def test_no_website_is_asked_before_the_link_is_tried_or_added(studio, web, monkeypatch):
    monkeypatch.setattr(link_editor, "pasted", lambda: "https://intranet.example/reset")
    later = []
    monkeypatch.setattr(link_editor.AppHelper, "callLater", lambda *a: later.append(a))
    studio.edit_link(None, lambda change: None)
    box = studio.asking
    _type(box.fields["what"], "intranet.co")
    _type(box.fields["what"], "intranet.corp.example")
    assert web.asked == [] and later == []
    monkeypatch.setattr(quick_open, "run", lambda one: "That didn’t open.")
    _click(box.box, "Try it")
    assert web.asked == []
    monkeypatch.setattr(quick_open, "run", lambda one: None)
    _click(box.box, "Try it")
    assert web.asked and all("intranet.corp.example/" in url for url in web.asked)


def test_too_long_an_address_is_not_cut(studio):
    studio.edit_link(None, lambda change: None)
    box = studio.asking
    _type(box.fields["what"], "https://a.example/" + "x" * 5000)
    assert box.ok.isEnabled() and len(box.one["what"]) == 5018
    _type(box.fields["what"], "https://a.example/" + "x" * 9000)
    assert not box.ok.isEnabled() and "too long" in str(box.status.stringValue())


def test_the_name_that_is_offered_follows_the_address(studio):
    studio.edit_link(None, lambda change: None)
    box = studio.asking
    _type(box.fields["what"], "figma.example/abc")
    assert str(box.fields["title"].placeholderString()) == widget.name_of({**box.one, "title": ""}) != "Link"


def test_all_shortcuts_are_offered(studio, monkeypatch):
    from mint.tools import shortcuts
    shown = []
    monkeypatch.setattr(link_editor.LinkEditor, "_menu", lambda self, rows, sender: shown.append([title for title, _ in rows]))
    monkeypatch.setattr(shortcuts, "names", lambda fresh=False: [f"S{n}" for n in range(120)])
    studio.edit_link(spots.clean({"id": "n", "kind": "shortcut", "what": ""}), lambda change: None)
    _click(studio.asking.box, "Choose")
    monkeypatch.setattr(shortcuts, "names", lambda fresh=False: 1 / 0)
    _click(studio.asking.box, "Choose")
    assert len(shown[0]) == 120 and "can’t be read" in shown[1][0]


def test_asking_a_closed_browser_for_its_accounts_shows_that_it_works(studio, monkeypatch):
    waiting = []
    monkeypatch.setattr(link_editor, "threading", types.SimpleNamespace(Thread=lambda target, **k: types.SimpleNamespace(start=lambda: waiting.append(target))))
    monkeypatch.setattr(quick_open, "accounts", lambda browser, launch=False: ([("Work", 0)], "") if launch else ([], "Chrome is closed."))
    studio.edit_link(_link(**{"in": CHROME}), lambda change: None)
    box = studio.asking
    box.ask_accounts(True)                                                        # (while the first look still runs)
    assert len(waiting) == 2 and str(box.status.stringValue()).endswith("…")
    waiting[1]()
    waiting[0]()                                                                  # (the slower one knows nothing: what is known stays)
    names = [str(i.title()) for i in box.controls["account"].itemArray()]
    assert "Work" in names and not str(box.status.stringValue()).endswith("…")


def test_a_link_is_changed_from_the_keyboard(studio, monkeypatch):
    monkeypatch.setattr(link_editor, "keys_everywhere", lambda: True)
    studio.set_option((studio.on, "w1"), "links", lambda now: [_link()])
    row = _all(studio.side, link_editor.MintLinkRow)[0]
    assert row.acceptsFirstResponder()
    row.keyDown_(types.SimpleNamespace(charactersIgnoringModifiers=lambda: " "))
    assert studio.asking is not None


def test_change_it_opens_the_box_of_that_link(studio, monkeypatch):
    studio.set_option((studio.on, "w1"), "links", lambda now: [_link(), _link("Mail", "mail.example", "b")])
    asked = []
    monkeypatch.setattr(notch_board, "on_customize", lambda item, board: asked.append(item))
    item = studio.board.items["w1"]
    item.preview = False
    change = next(row for b in _blocks(widget.WIDGET.card({"now": WED}, kit.Size(2, 1), item.chosen)) if b.get("value") == "b" for row in b["more"] if row[0].startswith("Change"))
    item.act(change[1], change[2], True)
    assert asked == ["w1/b"]
    monkeypatch.setattr(studio, "seen", lambda: False)
    studio.open_link(*asked[0].split("/"))
    assert studio.asking.one["id"] == "b" and not studio.asking.new


@pytest.mark.parametrize("seen", (True, False))
def test_the_window_asked_for_again_keeps_what_is_typed(studio, monkeypatch, seen):
    window = types.SimpleNamespace(makeKeyAndOrderFront_=lambda _: None, isVisible=lambda: seen, isMiniaturized=lambda: not seen)
    monkeypatch.setattr(studio, "window", window)
    monkeypatch.setattr(notch_studio.AppKit, "NSApplication", types.SimpleNamespace(
        sharedApplication=lambda: types.SimpleNamespace(activateIgnoringOtherApps_=lambda _: None)))
    studio.asking = box = types.SimpleNamespace(stays=True, end=lambda do: pytest.fail("thrown away"))
    studio.show("w1")
    assert studio.asking is box
    studio.asking = None
    monkeypatch.undo()


def test_a_late_answer_about_something_else_is_ignored(studio, monkeypatch):
    waiting, shown = [], []
    monkeypatch.setattr(link_editor, "threading", types.SimpleNamespace(Thread=lambda target, **k: types.SimpleNamespace(start=lambda: waiting.append(target))))
    monkeypatch.setattr(link_editor.LinkEditor, "_menu", lambda self, rows, sender: shown.append(rows))
    monkeypatch.setattr(quick_open, "menus", lambda app, launch: ([], "Notes doesn’t show its menus."))
    monkeypatch.setattr(quick_open, "run", lambda one: "That didn’t open.")
    studio.edit_link(spots.clean({"id": "n", "kind": "app", "what": "com.apple.Notes"}), lambda change: None)
    box = studio.asking
    box.choose_menu(None)
    box.change(kind="link", what="a.example")
    box.try_it()
    _type(box.fields["what"], "b.example")
    for one in waiting:
        one()
    assert box.said == "" and shown == [] and box.trial.isEnabled()


def test_a_name_typed_during_a_try_does_not_hide_what_went_wrong(studio, monkeypatch):
    waiting = []
    monkeypatch.setattr(link_editor, "threading", types.SimpleNamespace(Thread=lambda target, **k: types.SimpleNamespace(start=lambda: waiting.append(target))))
    monkeypatch.setattr(quick_open, "run", lambda one: "Chrome didn’t switch.")
    studio.edit_link(_link(), lambda change: None)
    studio.asking.try_it()
    _type(studio.asking.fields["title"], "Post")
    waiting[0]()
    assert str(studio.asking.status.stringValue()) == "Chrome didn’t switch."


def test_without_pictures_the_box_shows_none_either(studio, web):
    web.pages.update({"https://acme.example/": b"", "https://acme.example/favicon.ico": _png(64)})
    assert faces.fetch("acme.example")
    studio.edit_link(_link(what="acme.example"), lambda change: None)
    assert studio.asking.pictures
    studio.asking.end(False)
    studio.set_option((studio.on, "w1"), "pictures", lambda now: False)
    studio.edit_link(_link(what="acme.example"), lambda change: None)
    assert studio.asking.pictures == {}


def test_an_open_menu_is_not_drawn_away(studio, monkeypatch):
    studio.edit_link(_link(), lambda change: None)
    box, later = studio.asking, []
    was = box.controls["kind"]
    loop = types.SimpleNamespace(currentRunLoop=lambda: types.SimpleNamespace(currentMode=lambda: AppKit.NSEventTrackingRunLoopMode))
    monkeypatch.setattr(link_editor.AppHelper, "callLater", lambda *a: later.append(a))
    with monkeypatch.context() as m:
        m.setattr(link_editor, "AppKit", types.SimpleNamespace(NSRunLoop=loop, NSEventTrackingRunLoopMode=AppKit.NSEventTrackingRunLoopMode))
        box.draw()
    assert box.controls["kind"] is was and later == [(0.05, box.draw)]
