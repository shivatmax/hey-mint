# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint Clipboard's own choices (core/clip_rules.py): how long, how many, how much room, what is never kept, a pause, formatting,
and what its window does with thousands of clips. No window on the screen, no real clipboard."""
import json
import os
import time
from types import SimpleNamespace

import AppKit
import pytest

from mint.core import clip_rules, parts, prefs
from mint.tools import clipboard as clip
from mint.ui import clipboard_window as cw
from test_settings_redesign import fresh_prefs  # noqa: F401

DAY = 86400.0


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch, fresh_prefs):  # noqa: F811
    monkeypatch.setattr(clip, "STORE", tmp_path / "clipboard")
    monkeypatch.setattr(clip, "HISTORY", [])
    monkeypatch.setattr(clip, "_loaded", False)
    monkeypatch.setattr(clip, "_hist_stamp", [None])
    monkeypatch.setattr(clip, "_known_ids", set())
    monkeypatch.setattr(clip, "_pending_label", {})
    monkeypatch.setattr(clip, "FRESH_PICTURE", -5)           # (a file nothing points to goes at once)
    return tmp_path / "clipboard"


def keep(text="", ago=0.0, **more):
    clip._remember({"kind": "text", "text": text, "label": text[:80], **more})
    clip.HISTORY[0]["at"] -= ago
    clip.HISTORY.sort(key=lambda h: -h["at"])
    clip._save()


def picture(n: int, size=1000, ago=0.0):
    clip._remember({"kind": "image", "png": bytes([n % 256]) * size, "label": f"picture {n}"})
    clip.HISTORY[0]["at"] -= ago
    clip.HISTORY.sort(key=lambda h: -h["at"])
    clip._save()


def texts():
    return [h.get("text") for h in clip.HISTORY]


def on_disk(store):
    return [r.get("text") for r in json.loads((store / "history.json").read_text())]


def files(store, folder):
    return sorted(p.name for p in (store / folder).iterdir())


# --- how long, how many, how much ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("days, left", [(1, ["new"]), (7, ["new", "five"]), (14, ["new", "five", "ten"]),
                                        (30, ["new", "five", "ten"]), (90, ["new", "five", "ten", "forty"]),
                                        (365, ["new", "five", "ten", "forty"]), (0, ["new", "five", "ten", "forty", "years"])])
def test_copies_are_kept_as_long_as_was_chosen(store, days, left):
    prefs.set("clipboard_days", 0)
    for text, ago in (("new", 0), ("five", 5), ("ten", 10), ("forty", 40), ("years", 900)):
        keep(text, ago * DAY)
    assert clip.would_go(days=days) == 5 - len(left)
    prefs.set("clipboard_days", days)
    assert clip.tidy() is (len(left) < 5)
    assert texts() == left == on_disk(store)
    clip._loaded = False                                      # and it is the same after a restart
    clip._load()
    assert texts() == left


def test_how_many_and_the_newest_stay(store):
    prefs.set("clipboard_most", 150)
    for n in range(155):
        clip.HISTORY.insert(0, {"id": str(n), "at": time.time() - 200 + n, "kind": "text", "text": str(n), "label": str(n)})
    clip._save()
    assert clip.tidy() and len(clip.HISTORY) == 150 and texts()[0] == "154" and "4" not in texts() and len(on_disk(store)) == 150


def test_pictures_over_their_room_go_oldest_first_and_texts_stay(store, monkeypatch):
    monkeypatch.setattr(clip_rules, "space", lambda: 2500)
    keep("a text", 100)
    for n in range(4):
        picture(n, ago=50 - n)
    assert [h["label"] for h in clip.HISTORY] == ["picture 3", "picture 2", "a text"] and len(files(store, "images")) == 2
    picture(9, size=9000)                                     # bigger than all the room: it is what was just copied
    assert [h["label"] for h in clip.HISTORY] == ["picture 9", "a text"] and len(files(store, "images")) == 1


def test_a_value_nobody_offered_counts_as_the_default_and_never_deletes():
    for key, call, normal in (("clipboard_days", clip_rules.days, clip_rules.FOREVER), ("clipboard_most", clip_rules.most, 3000),
                              ("clipboard_click", clip_rules.click, "pick"), ("clipboard_secret_minutes", clip_rules.secret_minutes, 15)):
        for odd in (-3, "x", True, None, [1], 1e12):
            prefs.set(key, odd)
            assert call() == normal, (key, odd)
    prefs.set("clipboard_skip_apps", "com.example.App")
    assert clip_rules.skipped_apps() == []


def test_settings_that_cannot_be_read_delete_no_copy(store, monkeypatch):
    prefs.set("clipboard_days", clip_rules.FOREVER)
    keep("a hundred days old", 100 * DAY)
    prefs.PATH.write_text(prefs.PATH.read_text().rstrip().rstrip("}") + ",}")       # a hand edit, and Mint is started again
    monkeypatch.setattr(prefs, "_values", {})
    monkeypatch.setattr(prefs, "_mtime", None)
    monkeypatch.setattr(clip, "_loaded", False)
    clip._load()
    assert not clip.tidy() and texts() == ["a hundred days old"]
    prefs.set("theme", "dark")                                # the file is written anew, with defaults nobody chose
    assert not prefs.lost() and not clip.tidy() and texts() == ["a hundred days old"] and clip_rules.days() == clip_rules.FOREVER
    prefs.set("clipboard_days", 7)
    assert clip.tidy() and texts() == []


def test_what_is_deleted_leaves_the_disk_at_once(store, monkeypatch):
    monkeypatch.setattr(clip, "FRESH_PICTURE", 120)
    prefs.set("clipboard_formatting", True)
    rich = {"rich_data": {"html": b"<b>private</b>"}}
    keep("p" * 9000, **{"rich_data": {"html": b"<i>long</i>"}})
    picture(1)
    keep("private", **rich)
    clip._save_pins({"p": dict(clip.HISTORY[0], name="p")})
    assert len(files(store, "texts")) == 3 and len(files(store, "images")) == 1
    clip.delete([h["id"] for h in clip.HISTORY if h.get("long")])
    assert len(files(store, "texts")) == 1
    clip.clear_since()
    assert files(store, "images") == [] and len(files(store, "texts")) == 1, "the pin keeps its own"
    clip._save_pins({})
    keep("a password from a web page", **{"rich_data": {"html": b"<p>a password from a web page</p>"}})
    monkeypatch.setattr(clip, "_secret_names", lambda: [])
    monkeypatch.setattr(clip, "_keychain_add", lambda *a: True)
    monkeypatch.setattr(clip, "_board", lambda: SimpleNamespace(stringForType_=lambda t: "a password from a web page", clearContents=lambda: None))
    assert clip._secret_action("save_secret", "bank").startswith("Saved")
    assert not any(b"password" in p.read_bytes() for p in (store / "texts").iterdir()) and texts() == []


def test_clearing_everything_also_reaches_the_other_process_and_undo(store, tmp_path, monkeypatch):
    from mint.tools import undo
    monkeypatch.setattr(undo, "JOURNAL", tmp_path / "undo.jsonl")
    undo.record("clipboard", "the clipboard change (copy)", {"kind": "clipboard", "was": {"type": "text", "text": "private"}})
    undo.record("setting", "x", {"kind": "prefs", "values": {"theme": "dark"}})
    undo.record("both", "y", {"kind": "steps", "steps": [{"kind": "clipboard", "was": {"type": "text", "text": "private"}}, {"kind": "window"}]})
    undo.record("sent", "z", None, "it was sent")
    keep("a text")
    clip._remember({"kind": "text", "text": "hush", "label": "Secret", "secret": True})
    lite, known, stamp = list(clip.HISTORY), set(clip._known_ids), clip._hist_stamp[0]
    clip.clear_since()                                        # in Settings, a process of its own
    clip.HISTORY[:] = lite                                    # and now Mint Lite, which has the key in memory
    clip._known_ids.clear()
    clip._known_ids.update(known)
    clip._hist_stamp[0] = stamp
    clip._load()
    assert clip.HISTORY == []
    assert [r["kind"] for r in undo._load()] == ["setting", "both", "sent"] and "private" not in undo.JOURNAL.read_text()
    clip._remember({"kind": "text", "text": "hush", "label": "Secret", "secret": True})
    keep("later")
    assert len(clip.HISTORY) == 2, "what is copied after that stays"


def test_pins_stay_whatever_is_chosen_or_cleared(store):
    keep("pinned one", 5 * DAY)
    clip._save_pins({"it": dict(clip.HISTORY[0], name="it")})
    prefs.set("clipboard_days", 1)
    clip.tidy()
    keep("just now")
    keep("this morning", 5000)
    assert clip.clear_since(time.time() - 3600) == 1 and texts() == ["this morning"]
    assert clip.clear_since() == 1 and texts() == [] and list(clip._pins()) == ["it"]


# --- long texts and formatting -----------------------------------------------------------------------------------------------------

def test_a_long_text_is_in_a_file_and_comes_back_whole(store, monkeypatch):
    long = "é\U0001f600 word " * 3000
    keep(long)
    row = clip.HISTORY[0]
    assert len(row["text"]) == clip.LONG_SHOWN and clip.length(row) == len(long) and len((store / "history.json").read_text()) < 9000
    clip._loaded = False
    clip._load()
    row = clip.HISTORY[0]
    put = []
    monkeypatch.setattr(clip, "_put_text", lambda text, *rich: put.append(text))
    assert clip._put_back(row) == "" and put == [long] == [clip.full_text(row)]
    assert clip.holds(row, "word \u00e9") and not clip.holds(row, "nowhere")
    keep(long)                                                # copied again: no second one
    assert len(clip.HISTORY) == 1 and len(files(store, "texts")) == 1
    assert os.stat(store / "texts" / files(store, "texts")[0]).st_mode & 0o777 == 0o600
    clip.delete([clip.HISTORY[0]["id"]])
    assert files(store, "texts") == []


def test_long_texts_of_an_older_mint_are_put_away_too(store):
    store.mkdir(parents=True)
    (store / "history.json").write_text(json.dumps([{"id": "a", "at": time.time(), "kind": "text", "text": "x" * 15000, "label": "x"}]))
    clip._load()
    keep("another")
    assert [len(h["text"]) for h in clip.HISTORY] == [7, clip.LONG_SHOWN] and clip.full_text(clip.HISTORY[1]) == "x" * 15000


class Board:
    """A clipboard that is only a dict."""

    def __init__(self, **data):
        self.data = {f"public.{k.replace('_', '-')}": v for k, v in data.items()}

    def types(self):
        return list(self.data)

    def stringForType_(self, kind):
        return self.data.get(kind)

    def dataForType_(self, kind):
        return self.data.get(kind)

    def readObjectsForClasses_options_(self, *a):
        return []


def test_formatting_is_kept_and_pasted_only_when_it_was_chosen(store, monkeypatch):
    board = Board(**{"utf8_plain_text": "Bold plan", "html": b"<b>Bold plan</b>", "rtf": b"{\\rtf1 Bold plan}"})
    clip._remember(clip._snapshot(board))
    assert "rich" not in clip.HISTORY[0] and files(store, "texts") == []
    prefs.set("clipboard_formatting", True)
    clip._remember(clip._snapshot(board))
    row = clip.HISTORY[0]
    assert sorted(row["rich"]) == ["html", "rtf"] and "rich_data" not in row and len(files(store, "texts")) == 2
    put = []
    monkeypatch.setattr(clip, "_put_text", lambda text, rich=None: put.append((text, rich)))
    clip._put_back(row)
    clip._put_back(row, plain=True)
    clip._put_back(row, change=str.upper)
    prefs.set("clipboard_formatting", False)
    clip._put_back(row)
    assert put == [("Bold plan", {"html": b"<b>Bold plan</b>", "rtf": b"{\\rtf1 Bold plan}"}), ("Bold plan", None), ("BOLD PLAN", None),
                   ("Bold plan", None)]
    prefs.set("clipboard_formatting", True)
    board.data["public.html"] = b"x" * (clip.RICH_MOST + 1)      # too much: the text alone
    assert "rich_data" not in clip._snapshot(board)
    token = Board(**{"utf8_plain_text": "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8", "html": b"<b>secret</b>"})
    found = clip._snapshot(token)
    assert found["secret"] and "rich_data" not in found


def test_the_same_words_with_another_link(store, monkeypatch):
    prefs.set("clipboard_formatting", True)
    keep("Hello", rich_data={"html": b"old.example"})
    clip._save_pins({"p": dict(clip.HISTORY[0], name="p")})
    keep("Hello", rich_data={"html": b"new.example"})
    assert len(clip.HISTORY) == 1 and clip._rich_of(clip.HISTORY[0]) == {"html": b"new.example"}
    assert clip._rich_of(clip._pins()["p"]) == {"html": b"old.example"}


# --- what is never kept ---------------------------------------------------------------------------------------------------------------

def test_kinds_that_are_off_are_not_kept(store):
    prefs.set("clipboard_text", False)
    keep_text = {"kind": "text", "text": "no", "label": "no"}
    clip._remember(dict(keep_text))
    picture(1)
    prefs.set("clipboard_pictures", False)
    clip._remember({"kind": "image", "png": b"1", "label": "picture"})
    prefs.set("clipboard_text", True)
    clip._remember({"kind": "files", "files": ["/tmp/a.txt"], "label": "a.txt"})
    prefs.set("clipboard_files", False)
    clip._remember({"kind": "files", "files": ["/tmp/b.txt"], "label": "b.txt"})
    assert [h["label"] for h in clip.HISTORY] == ["a.txt", "picture 1"]


def test_a_key_or_token_shows_as_long_as_was_chosen(store):
    prefs.set("clipboard_secret_minutes", 0)
    clip._remember({"kind": "text", "text": "hush", "label": "Secret", "secret": True})
    assert clip.HISTORY == []
    prefs.set("clipboard_secret_minutes", 5)
    clip._remember({"kind": "text", "text": "hush", "label": "Secret", "secret": True})
    clip.HISTORY[0]["at"] -= 4 * 60
    assert not clip.drop_old_secrets() and on_disk(store) == []
    clip.HISTORY[0]["at"] -= 2 * 60
    assert clip.drop_old_secrets() and clip.HISTORY == []


NOTES, BANK, MAIL = ("com.apple.Notes", "Notes"), ("com.example.Bank", "Bank"), ("com.apple.mail", "Mail")


def test_an_app_that_is_left_out_is_left_out_also_when_someone_is_quick():
    board = Board(utf8_plain_text="x")
    assert clip._copied_in(board, NOTES, MAIL) == {"app": NOTES[0], "app_name": "Notes"}     # where they were when they copied
    assert clip._copied_in(board, None, MAIL)["app"] == MAIL[0] and clip._copied_in(board, None, None) == {}
    prefs.set("clipboard_skip_apps", [BANK[0]])
    assert clip._copied_in(board, BANK, MAIL) is None and clip._copied_in(board, NOTES, BANK) is None
    assert clip._copied_in(board, NOTES, MAIL) is not None
    board.data["org.nspasteboard.source"] = BANK[0]           # the clipboard says where it is from
    assert clip._copied_in(board, NOTES, MAIL) is None
    board.data["org.nspasteboard.source"] = MAIL[0]
    assert clip._copied_in(board, NOTES, MAIL) == {"app": MAIL[0], "app_name": "Mail"}


@pytest.fixture
def watched(store, monkeypatch):
    now = SimpleNamespace(count=1, text="before", front=NOTES)
    monkeypatch.setattr(clip, "_watch_started", False)
    monkeypatch.setattr(clip, "LITE", False)
    monkeypatch.setattr(clip, "_own_counts", set())
    monkeypatch.setattr(clip, "_restored", set())
    monkeypatch.setattr(clip, "_screenshots_saved", lambda: None)
    monkeypatch.setattr(clip, "_lite_keeps_history", lambda: False)
    monkeypatch.setattr(clip, "WATCH_LITE_LOOK", 0.01)
    monkeypatch.setattr(clip, "_watch_pause", lambda: time.sleep(0.005))
    monkeypatch.setattr(clip, "_front_now", lambda: now.front)
    monkeypatch.setattr(clip, "_board", lambda: SimpleNamespace(changeCount=lambda: now.count, types=lambda: ["public.utf8-plain-text"]))
    monkeypatch.setattr(clip, "_snapshot", lambda board: {"kind": "text", "text": now.text, "label": now.text})

    def copy(text, wait_for=None):
        now.text, now.count = text, now.count + 1
        until = time.monotonic() + 10
        while wait_for is not None and texts()[:1] != [wait_for] and time.monotonic() < until:
            time.sleep(0.005)
        if wait_for is None:
            time.sleep(0.15)
    now.copy = copy
    yield now
    clip.stop_watching()


def test_a_mint_that_starts_again_does_not_keep_what_was_left_out(watched):
    def kept():
        return [text for text in texts() if text != "before"]     # (was on the clipboard at the start: seen only by a quick watcher)
    prefs.set("clipboard_skip_apps", [BANK[0]])
    clip.start_watching()
    watched.copy("one", "one")
    watched.front = BANK
    time.sleep(0.05)
    watched.copy("account number")
    clip.stop_watching()
    watched.front = NOTES
    clip.start_watching()
    time.sleep(0.1)
    assert kept() == ["one"]
    watched.copy("two", "two")
    clip_rules.pause(1)
    time.sleep(0.05)
    watched.copy("while paused")
    clip.stop_watching()
    prefs.set("clipboard_paused_until", 0)                    # it ended while no Mint was running
    clip.start_watching()
    time.sleep(0.15)
    assert kept() == ["two", "one"]
    watched.copy("three", "three")
    clip.stop_watching()
    clip.start_watching()
    time.sleep(0.1)
    assert kept() == ["three", "two", "one"]
    watched.front = BANK
    time.sleep(0.05)
    watched.copy("account number")
    assert clip._not_kept() == watched.count
    clip._own_counts.add(watched.count + 1)
    clip._restored.add(watched.count + 1)                     # an older clip is put back from the window
    watched.copy("one")
    assert clip._not_kept() is None and clip.undo_snapshot() is not None


def test_copy_what_is_selected_leaves_the_same_apps_out(watched):
    prefs.set("clipboard_skip_apps", [BANK[0]])
    watched.front, watched.text = BANK, "account number"
    clip._note(selected=True)
    assert clip.HISTORY == [] and clip._not_kept() == 1 and clip.undo_snapshot() is None
    clip._note()                                              # (what Mint itself puts there isn't from that app)
    assert texts() == ["account number"]


def test_the_watcher_knows_the_app_and_a_pause_ends_by_itself(watched):
    copy = watched.copy
    clip.start_watching()
    try:
        copy("one", "one")
        assert clip.HISTORY[0]["app_name"] == "Notes"
        clip_rules.pause(1)
        assert 50 < clip_rules.paused() <= 60 and not clip_rules.keeping()
        time.sleep(0.05)
        copy("while paused")
        assert "while paused" not in texts()
        prefs.set("clipboard_paused_until", time.time() + 0.1)      # it ends without anybody doing something
        time.sleep(0.25)
        copy("after", "after")
        assert "while paused" not in texts() and texts()[0] == "after"
    finally:
        clip.stop_watching()
    prefs.set("clipboard_paused_until", time.time() + 5 * DAY)      # the Mac's clock was changed: not paused for days
    assert clip_rules.paused() == 0


def test_a_pins_file_that_cannot_be_read_costs_no_picture(store):
    picture(1)
    clip._save_pins({"p": dict(clip.HISTORY[0], name="p")})
    clip.clear_since()
    assert len(files(store, "images")) == 1
    (store / "pins.json").write_text('{"p": ')
    keep("another copy")
    assert len(files(store, "images")) == 1, "its pin only can't be read now"


def test_removed_with_its_data_nothing_is_left(store):
    prefs.set("clipboard_formatting", True)
    keep("y" * 9000)
    picture(3)
    clip._save_pins({"p": dict(clip.HISTORY[0], name="p")})
    assert clip.usage()[0] == 2 and clip.usage()[1] >= 10000
    parts.forget("clipboard")
    assert len(clip.HISTORY) == 2, "it is still installed: nothing is forgotten"
    parts.remove("clipboard")
    parts.forget("clipboard")
    assert clip.HISTORY == [] and clip._pins() == {} and files(store, "images") == files(store, "texts") == [] and on_disk(store) == []


# --- its window ------------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def win(monkeypatch):
    prefs.set("clipboard_most", 3000)
    at = time.time()
    clip._load()
    clip.HISTORY[:] = [{"id": f"i{n}", "at": at - n, "kind": "text", "text": f"clip {n}", "label": f"clip {n}", "source": "you",
                        "app": (NOTES, MAIL)[n % 2][0], "app_name": (NOTES, MAIL)[n % 2][1], "key": f"k{n}"} for n in range(2000)]
    clip.HISTORY[3].update(text="https://example.com/a", label="https://example.com/a")
    clip.HISTORY[4].update(secret=True, label="Secret")
    clip._save()
    w = cw.ClipboardWindow()
    w._build()
    w.tick(force=True)
    w.pasted = []
    monkeypatch.setattr(w, "paste", lambda ids, plain=False, change=None: w.pasted.append((list(ids), plain, change)))
    monkeypatch.setattr(w, "close", lambda: w.pasted.append("closed"))
    yield w
    w.release()


def shown(w):
    return [str(v.clip_id) for v in w.list.subviews()]


def test_shift_return_pastes_without_formatting_wherever_the_keys_go(win, monkeypatch):
    shift = AppKit.NSEventModifierFlagShift

    def real(flags):
        return AppKit.NSEvent.keyEventWithType_location_modifierFlags_timestamp_windowNumber_context_characters_charactersIgnoringModifiers_isARepeat_keyCode_(
            AppKit.NSEventTypeKeyDown, (0, 0), flags, 0, 0, None, "\r", "\r", False, 36)
    win.selected = ["i2"]
    win.rebuild()
    assert win.panel.performKeyEquivalent_(real(shift)) and win.pasted == [(["i2"], True, None)]
    monkeypatch.setattr(AppKit, "NSApplication", SimpleNamespace(sharedApplication=lambda: SimpleNamespace(currentEvent=lambda: real(shift))))
    assert win.field_key("insertNewline:") and win.pasted[1:] == [(["i2"], True, None)]
    win.selected, win.pasted = [], []
    editor = SimpleNamespace(marked=True, hasMarkedText=lambda: editor.marked)
    monkeypatch.setattr(win, "field", SimpleNamespace(currentEditor=lambda: editor, stringValue=lambda: "clip 1500"))
    assert not win.plain_key(real(shift)) and win.pasted == [], "an input method is still at the word"
    editor.marked = False
    assert win.plain_key(real(shift)) and win.pasted == [(["i1500"], True, None)], "typed a moment ago, not looked for yet"


def test_a_double_click_means_the_clip_that_was_clicked_first(win, monkeypatch):
    prefs.set("clipboard_click", "copy")
    monkeypatch.setattr(clip, "_put_back", lambda h: "")
    at = [60.0]

    def event(row, count):
        return SimpleNamespace(modifierFlags=lambda: 0, clickCount=lambda: count,
                               locationInWindow=lambda: row.convertPoint_toView_(AppKit.NSMakePoint(at[0], 20), None))
    rows = {v.clip_id: v for v in win.list.subviews()}
    first = event(rows["i3"], 1)
    rows["i3"].mouseDown_(first)
    at[0] = 61.0                                              # a hand that isn't quite still
    rows["i3"].mouseDragged_(first)
    rows["i3"].mouseUp_(first)
    assert win.shown_ids[0] == "i3"
    under = next(v for v in win.list.subviews() if v.clip_id == "i2")
    under.mouseDown_(event(under, 2))
    assert win.pasted.pop() == (["i3"], False, None)
    win.clicked = ("i3", time.monotonic() - 60)               # the first click of this one missed every row
    under.mouseDown_(event(under, 2))
    assert win.pasted == [(["i2"], False, None)]


def press(code, chars="", flags=0):
    return SimpleNamespace(keyCode=lambda: code, charactersIgnoringModifiers=lambda: chars, characters=lambda: chars,
                           modifierFlags=lambda: flags)


def test_only_the_rows_in_sight_are_built(win):
    assert len(win.shown_ids) == 2000 and len(shown(win)) < 20 and "i0" in shown(win)
    win.list.scrollPoint_(AppKit.NSMakePoint(0, 1500 * cw.ROW))
    assert "i1503" in shown(win) and "i0" not in shown(win) and len(shown(win)) < 25
    for n in range(0, 2000, 10):
        win.list.scrollPoint_(AppKit.NSMakePoint(0, n * cw.ROW))
    assert len(win._rows) <= cw.ROWS_KEPT + 25
    win.search = "clip 1999"                                  # a short list, seen from far down
    win.rebuild()
    assert shown(win) == ["i1999"]


def test_the_filter(win):
    win.show_only(kind="link")
    assert win.shown_ids == ["i3"] and "1 of" in str(win.count.stringValue())
    win.show_only(kind="", app=MAIL[0])
    assert len(win.shown_ids) == 1000 and win.apps() == [NOTES, MAIL]
    titles = [str(i.title()) for i in win.filter_menu().itemArray()]
    assert "Links" in titles and "From Notes" in titles and "Don’t keep copies for" in titles
    clip_rules.pause(15)
    assert "Keep copies again" in [str(i.title()) for i in win.filter_menu().itemArray()]
    win.rebuild()
    assert "Paused" in str(win.hint.stringValue())


def test_the_keys(win):
    cmd, shift = AppKit.NSEventModifierFlagCommand, AppKit.NSEventModifierFlagShift
    assert win.number_key(press(20, "3", cmd)) and win.pasted == [(["i2"], False, None)]
    assert win.number_key(press(18, "&", cmd)) and win.pasted.pop()[0] == ["i0"], "a French keyboard"
    assert not win.number_key(press(20, "3")) and not win.number_key(press(20, "3", cmd | shift)) and not win.number_key(press(0, "a", cmd))
    win.pasted.clear()
    assert not win.key(press(36)), "nothing is picked: Return does nothing"
    win.key(press(125))
    win.key(press(125))
    assert win.selected == ["i1"]
    win.key(press(125, flags=shift))
    assert win.selected == ["i1", "i2"]
    assert win.key(press(36, flags=shift)) and win.pasted == [(["i1", "i2"], True, None)]
    win.key(press(126))
    assert win.selected == ["i1"]
    for _ in range(30):
        win.key(press(125))
    assert win.selected == ["i31"] and "i31" in shown(win), "the list follows"


def test_return_in_the_search_field_pastes_the_first_one_found(win):
    win.field.setStringValue_("clip 77")
    assert win.field_key("insertNewline:") and win.pasted == [(["i77"], False, None)]
    assert not win.field_key("cancelOperation:"), "Esc empties the field first"
    win.field.setStringValue_("")
    assert win.field_key("cancelOperation:") and win.pasted[-1] == "closed"


def test_the_right_click_menu_and_never_keep_from(win):
    def titles(clip_id):
        return [str(i.title()) for i in win.row_menu(clip_id).itemArray()]
    assert {"Paste", "Paste as", "Copy", "Open link", "Pin", "Never keep copies from Mail", "Delete"} <= set(titles("i3"))
    assert "Open link" not in titles("i0")
    assert not {"Pin", "Save to Downloads", "Paste as"} & set(titles("i4")), "a key or token is never written to disk"
    win.selected = ["i0", "i1"]
    assert titles("i1")[0] == "Paste 2 clips" and win.selected == ["i0", "i1"] and "Never keep copies from Mail" not in titles("i1")
    menu = win.row_menu("i5")
    case = next(i for i in menu.itemArray() if str(i.title()) == "Paste as").submenu().itemArray()
    win.target.do_(case[0])
    assert win.pasted[-1][0] == ["i5"] and win.pasted[-1][2]("straße it's") == "STRASSE IT'S"
    title = next(change for words, change in cw.CHANGES if words == "Title Case")
    assert title("don't PANIC now") == "Don't Panic Now"
    win.target.do_(next(i for i in win.row_menu("i5").itemArray() if str(i.title()).startswith("Never keep")))
    assert clip_rules.skipped_apps() == [MAIL[0]]


def test_a_key_or_token_is_not_pinned(win, store):
    win.selected = ["i4", "i5"]
    win.pin_selection()
    assert [p["text"] for p in clip._pins().values()] == ["clip 5"] and "clip 4" not in (store / "pins.json").read_text()


@pytest.mark.parametrize("does", ["pick", "paste", "copy"])
def test_what_a_click_does(win, monkeypatch, does):
    prefs.set("clipboard_click", does)
    copied = []
    monkeypatch.setattr(win, "copy_one", copied.append)
    row = next(v for v in win.list.subviews() if v.clip_id == "i1")

    def event(x=60.0, flags=0):
        return SimpleNamespace(modifierFlags=lambda: flags, clickCount=lambda: 1,
                               locationInWindow=lambda: row.convertPoint_toView_(AppKit.NSMakePoint(x, 20), None))
    row.mouseDown_(event())
    row.mouseUp_(event())
    assert (win.selected, win.pasted, copied) == {"pick": (["i1"], [], []), "paste": ([], [(["i1"], False, None)], []),
                                                  "copy": ([], [], ["i1"])}[does]
    win.selected = []
    row.mouseDown_(event(x=row.frame().size.width - 10))      # its circle always picks
    assert win.selected == ["i1"]


@pytest.mark.parametrize("place", ["mint", "pointer", "center"])
@pytest.mark.parametrize("size", ["normal", "tall"])
def test_where_it_opens_and_how_big(place, size):
    prefs.set("clipboard_place", place)
    prefs.set("clipboard_size", size)
    w = cw.ClipboardWindow()
    w.h = w._height()
    frame, _at = w._frame()
    screens = [s.visibleFrame() for s in AppKit.NSScreen.screens()]
    assert frame.size.height == w.h >= 480 and any(AppKit.NSContainsRect(s, frame) for s in screens)
