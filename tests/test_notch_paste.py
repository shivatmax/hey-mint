# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A copied file (or a path) pasted into the notch's search is found exactly, and its path can be copied."""
import os
import threading
import time
import types

import AppKit
import pytest

from mint import drops
from mint.ui import notch_search as ns
from mint.ui import notch_shelf


@pytest.fixture
def board():
    one = AppKit.NSPasteboard.pasteboardWithUniqueName()
    one.clearContents()
    yield one
    one.releaseGlobally()


@pytest.fixture
def box(monkeypatch):
    """The search view (616 x 150) in a window that is never shown. What Spotlight would be asked is kept in box.asked."""
    asked = []
    monkeypatch.setattr(ns, "_attach", lambda: None)
    monkeypatch.setattr(ns, "_on_main", lambda fn: None)                    # (the tests reload by themselves)
    monkeypatch.setattr(ns, "installed_apps", lambda: {})
    monkeypatch.setattr(ns, "_mdfind", lambda gen, args, limit: asked.append(args[-1]) or [])
    monkeypatch.setattr(ns.AppHelper, "callLater", lambda *a: None)
    monkeypatch.setattr(ns.disk_names, "volumes", lambda: [])               # (what the disk itself says: test_disk_names.py)
    ns.clear()
    view, _ = ns.view(616, 150)
    one = ns._owner(view)
    window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        AppKit.NSMakeRect(0, 0, 640, 170), AppKit.NSWindowStyleMaskBorderless, AppKit.NSBackingStoreBuffered, False)
    window.setReleasedWhenClosed_(False)
    window.contentView().addSubview_(view)
    one.asked, one.window = asked, window
    yield one
    ns.clear()
    ns._views.remove(one)


def _files(board, *paths):
    board.clearContents()
    board.writeObjects_([AppKit.NSURL.fileURLWithPath_(str(p)) for p in paths])


def _done(box):
    end = time.monotonic() + 5
    while ns.searching() and time.monotonic() < end:
        time.sleep(0.005)
    assert not ns.searching()
    box.reload()
    return [e["path"] for e in ns.items()]


def test_a_copied_file_is_found_exactly_and_without_spotlight(box, board, tmp_path):
    hidden = tmp_path / "node_modules" / ".odd  place"                      # (a search would never show it)
    hidden.mkdir(parents=True)
    path = hidden / "Lease  2026 (1).pdf"
    path.write_bytes(b"x")
    (tmp_path / "Lease  2026 (1).pdf").write_bytes(b"x")                    # the same name elsewhere
    _files(board, path)
    assert box.paste(board) and _done(box) == [str(path)] and not box.asked
    assert not box.card.isHidden() and str(box.card_path.stringValue()).endswith("/Lease  2026 (1).pdf")
    box.set_scope("files")
    assert _done(box) == [str(path)] and not box.asked


def test_a_folder_and_several_files(box, board, tmp_path):
    folder = tmp_path / "Holiday"
    folder.mkdir()
    file = tmp_path / "b.txt"
    file.write_text("x")
    _files(board, folder)
    assert box.paste(board) and _done(box) == [str(folder)] and ns.items()[0]["kind"] == "folder"
    _files(board, file, folder, tmp_path / "gone.txt")
    assert box.paste(board) and _done(box) == [str(file), str(folder)] and ns.title() == "2 copied items"
    assert str(box.field.stringValue()) == f"{file} {folder}" and not box.card.isHidden() and not box.clear_btn.isHidden()
    assert box.field_command("cancelOperation:") and ns.items() == []
    box.reload()
    assert box.card.isHidden()


def test_a_file_that_is_gone_is_searched_by_its_name(box, board, tmp_path):
    _files(board, tmp_path / "old report.pdf")
    assert box.paste(board)
    end = time.monotonic() + 5
    while not box.asked and time.monotonic() < end:
        time.sleep(0.005)
    assert _done(box) == [] and box.asked[0] == ns._name_query("old report.pdf") and ns.query() == "old report.pdf"
    assert box.card.isHidden()


def test_paths_as_people_write_them(monkeypatch):
    monkeypatch.setattr(ns, "HOME", "/home/me")
    for text, want in (("/a/b.pdf", "/a/b.pdf"), ("  ~/b  c.pdf\n", "/home/me/b  c.pdf"), ("'/a/b c'", "/a/b c"), ('"~/b"', "/home/me/b"),
                       ("file:///a/b%20c%C3%A9", "/a/b cé"), ("file://localhost/a", "/a"), ("~", "/home/me")):
        assert ns._as_paths(text) == [want]
    assert ns._as_paths("/a/b\\ c\\(1\\)") == ["/a/b\\ c\\(1\\)", "/a/b c(1)"]
    for text in ("", "/", "//", "invoice", "and/or", "~you", "a /b", "file://", "file://server/a", "'", "/a\0b", "https://a.b/c"):
        assert ns._as_paths(text) == [], text


def test_a_path_is_looked_up_and_a_half_typed_one_searches_its_last_part(box, board, tmp_path):
    path = tmp_path / "a  b (1).txt"
    path.write_text("x")
    ns.search(str(path).replace(" ", "\\ ").replace("(", "\\(").replace(")", "\\)"), "files", now=True)
    assert _done(box) == [str(path)] and not box.asked and not box.card.isHidden()
    ns.search(str(path), "folders", now=True)                               # (only folders are wanted: it is none)
    assert _done(box) == [] and box.asked.pop() == ns._name_query("a  b (1).txt")
    box.asked.clear()
    box.clear_field()
    assert _paste_words(box, board, str(path).replace(" ", "\\ ")) and _done(box) == [str(path)] and str(box.field.stringValue()) == str(path)
    ns.search(f"{tmp_path}/inv", now=True)
    assert _done(box) == [] and box.asked[0] == ns._name_query("inv") and box.card.isHidden()
    ns.search("plain   words", now=True)
    assert ns.query() == "plain words"


def test_pasted_words_stay_words_and_a_list_of_paths_is_found(box, board, tmp_path):
    one, two = tmp_path / "1.txt", tmp_path / "2.txt"
    one.write_text("x")
    two.write_text("x")
    for words in ("invoice", "two\nlines", f"{one}\nand more"):
        assert not _paste_words(box, board, words)
    assert not _paste_words(box, board, "")
    box.clear_field()
    assert _paste_words(box, board, f"{one}\n\n{two}\n") and _done(box) == [str(one), str(two)] and str(box.field.stringValue()) == f"{one} {two}"


def test_every_way_to_paste_goes_through_it(box, monkeypatch, board, tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("x")
    _files(board, path)
    monkeypatch.setattr(AppKit, "NSPasteboard", types.SimpleNamespace(generalPasteboard=lambda: board))
    monkeypatch.setattr(box, "field_focus", lambda on: None)
    assert box.focus_field() and isinstance(box.field.currentEditor(), ns._NotchSearchEditor)
    box.field.currentEditor().paste_(None)                                  # what ⌘V, the menu and pasteable call
    assert _done(box) == [str(path)]
    assert os.path.basename(str(box.field.stringValue())) == "a.txt"


def _key(chars, flags):
    return AppKit.NSEvent.keyEventWithType_location_modifierFlags_timestamp_windowNumber_context_characters_charactersIgnoringModifiers_isARepeat_keyCode_(
        AppKit.NSEventTypeKeyDown, (0, 0), flags, 0, 0, None, chars, chars, False, 8)


def test_copying_the_path(box, board, tmp_path, monkeypatch):
    path = tmp_path / "a.txt"
    path.write_text("x")
    copied, files = [], []
    monkeypatch.setattr(notch_shelf, "copy_paths", lambda paths: copied.append(list(paths)) or True)
    monkeypatch.setattr(notch_shelf, "copy_to_pasteboard", files.append)
    monkeypatch.setattr(ns.feel, "haptic", lambda *a: None)
    _files(board, path)
    box.paste(board)
    _done(box)
    both = AppKit.NSEventModifierFlagCommand | AppKit.NSEventModifierFlagOption
    box.card_buttons["copypath"].performClick_(None)
    assert copied == [[str(path)]] and str(box.count.stringValue()) == "Path copied"
    assert box.view.performKeyEquivalent_(_key("c", both)) and len(copied) == 2 and not files
    path.unlink()
    box.card_clicked("copypath")
    assert len(copied) == 2 and "isn't there" in str(box.card_path.stringValue())


def test_no_room_for_the_card_or_not_pasted_no_card(box, board, tmp_path):
    paths = []
    for n in range(4):
        paths.append(tmp_path / f"{n}.txt")
        paths[-1].write_text("x")
    _files(board, *paths)
    box.paste(board)
    assert len(_done(box)) == 4 and box.card.isHidden()
    ns.show([str(paths[0])], title="From Mint")
    assert _done(box) == [str(paths[0])] and box.card.isHidden()


def test_the_tile_copies_where_the_files_are(monkeypatch):
    drop = drops.get("copy_path")
    assert drop.choices(["/a"])[0].label == "Copy path" and drop.choices(["/a", "/b"])[0].label == "Copy paths"
    assert [d.id for d in drops.every()].index("copy_path") < [d.id for d in drops.every()].index("file_actions")
    got = []
    monkeypatch.setattr(notch_shelf, "copy_paths", lambda paths: got.append(paths) or True)
    assert drop.do("copy", ["/a b", "/c"], None) is True and got == [["/a b", "/c"]]


def test_paths_go_on_the_clipboard_as_text(monkeypatch, board):
    monkeypatch.setattr(AppKit, "NSPasteboard", types.SimpleNamespace(generalPasteboard=lambda: board))
    assert not notch_shelf.copy_paths([])
    assert notch_shelf.copy_paths(["/a b", "/c"]) and str(board.stringForType_(AppKit.NSPasteboardTypeString)) == "/a b\n/c"


# --- the review ----------------------------------------------------------------------------------------------------------------------------------

def _paste_words(box, board, words):
    """As the editor does it. Whether it was taken for a path."""
    board.clearContents()
    board.setString_forType_(words, AppKit.NSPasteboardTypeString)
    assert not box.paste(board)
    editor = box.field.currentEditor()
    if editor is None:
        assert box.window.makeFirstResponder_(box.field)
        editor = box.field.currentEditor()
        editor.setSelectedRange_((len(str(box.field.stringValue())), 0))
    more = box._has_words()
    box.make_room(words)
    editor.insertText_replacementRange_(" ".join(words.splitlines()), editor.selectedRange())      # (one line, as the field keeps it)
    before = ns._state["gen"]
    box.pasted(words, more)
    return ns._state["gen"] != before


def test_a_pasted_path_is_shown_plain_in_the_box(box, board, tmp_path):
    one, two = tmp_path / "1.txt", tmp_path / "2.txt"
    one.write_text("x")
    two.write_text("x")
    assert _paste_words(box, board, f"{one}\n") and _done(box) == [str(one)]
    assert _paste_words(box, board, f"'{two}'") and _done(box) == [str(two)] and str(box.field.stringValue()) == str(two)
    box.clear_field()
    for words in ("and/or", "// a note", "// one\n// two", "invoice"):
        assert not _paste_words(box, board, words), words


def test_the_chips_filter_what_was_pasted(box, board, tmp_path):
    folder, file = tmp_path / "Holiday", tmp_path / "b.txt"
    folder.mkdir()
    file.write_text("x")
    _files(board, folder, file)
    assert box.paste(board) and len(_done(box)) == 2
    for scope, want in (("files", [file]), ("folders", [folder]), ("apps", []), ("all", [folder, file])):
        box.set_scope(scope)
        assert _done(box) == [str(p) for p in want] and ns._state["scope"] == scope and not box.asked
    box.set_scope("apps")
    _files(board, file)
    assert box.paste(board) and _done(box) == [str(file)]                   # (another paste isn't hidden by the last chip)


def test_a_name_that_ends_in_a_space_stays_itself_with_a_chip(box, board, tmp_path):
    plain, spaced = tmp_path / "r", tmp_path / "r "
    plain.write_text("x")
    spaced.write_text("x")
    _files(board, spaced)
    assert box.paste(board) and _done(box) == [str(spaced)]
    box.set_scope("files")
    assert _done(box) == [str(spaced)]


def test_when_all_are_gone_the_box_says_what_is_searched(box, board, tmp_path, monkeypatch):
    monkeypatch.setattr(box, "field_focus", lambda on: None)
    assert box.focus_field()                                                # (while it is being typed in)
    _files(board, tmp_path / "g1.txt", tmp_path / "g2.txt")
    assert box.paste(board)
    _wait(lambda: box.asked)
    _done(box)
    assert str(box.field.stringValue()) == "g1.txt" and not box.clear_btn.isHidden()
    box.clear_field()
    assert _paste_words(box, board, "/no such place/a\n/help me")
    _wait(lambda: not ns._state["asked"])
    _done(box)
    assert str(box.field.stringValue()) == "/no such place/a /help me"      # (nothing of the words is lost)


def _wait(ready):
    end = time.monotonic() + 5
    while not ready() and time.monotonic() < end:
        time.sleep(0.005)
    assert ready()


def test_a_newer_search_is_never_replaced_by_the_name_of_a_missing_file(box, board, tmp_path, monkeypatch):
    real = ns._exactly

    def slow(paths, *more):
        ns.search("typed since", now=True)
        return real(paths, *more)
    monkeypatch.setattr(ns, "_exactly", slow)
    ns.find([str(tmp_path / "gone.txt")])
    _wait(lambda: ns.query() == "typed since" and not ns.searching())
    time.sleep(0.05)
    assert ns.query() == "typed since"


def test_a_failure_ends_the_spinner(box, monkeypatch):
    monkeypatch.setattr(ns, "_exactly", lambda *a: 1 / 0)
    ns.find([["/a b"]], words="/a b")
    _wait(lambda: not ns.searching())
    assert ns.query() == "/a b" and not ns._state["write"]


def test_words_that_only_look_like_a_path_stay_as_they_were_pasted(box, board, tmp_path, monkeypatch):
    monkeypatch.setattr(box, "field_focus", lambda on: None)
    box.field.setStringValue_("hello ")
    assert box.focus_field()
    assert _paste_words(box, board, "/shrug") and _done(box) == [] and str(box.field.stringValue()) == "hello /shrug"
    box.field.setStringValue_("")
    assert _paste_words(box, board, "/remind me at 5\n") and _done(box) == [] and str(box.field.stringValue()) == "/remind me at 5"
    box.asked.clear()
    assert _paste_words(box, board, f"{tmp_path}/old\\ report.pdf") and _done(box) == []
    _wait(lambda: box.asked)
    assert box.asked[0] == ns._name_query("old report.pdf")                 # (its name, without Terminal's backslash)


def test_a_file_that_went_away_keeps_the_chip(box, board, tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("x")
    _files(board, path)
    assert box.paste(board) and _done(box) == [str(path)]
    path.unlink()
    box.set_scope("files")
    _wait(lambda: ns.query() == "a.txt")
    assert ns._state["scope"] == "files"


def test_a_pasted_path_that_ends_in_a_space(box, board, tmp_path):
    for name in ("r", "r "):
        (tmp_path / name).write_text("x")
    text = f"{tmp_path}/r"
    for words, want in ((f"'{text}' ", text), (f'"{text} "', text + " "), (f"file://{text} ", text), (f"file://{text}%20", text + " "),
                        (f"{text}\\ ", text + " "), (f"{text}\\  ", text + " "), (text + "  ", text + " ")):
        assert _paste_words(box, board, words) and _done(box) == [want], words
    ns.search(text + " ", now=True)
    assert _done(box) == [text + " "]                                       # (typed: the same)
    assert _paste_words(box, board, f"{tmp_path}/r \n") and _done(box) == [f"{tmp_path}/r "]
    assert _paste_words(box, board, f"{tmp_path}/r\n") and _done(box) == [f"{tmp_path}/r"]
    (tmp_path / "r ").unlink()
    assert _paste_words(box, board, f"{tmp_path}/r ") and _done(box) == [f"{tmp_path}/r"]


def test_typing_goes_on_behind_what_was_pasted(box, board, tmp_path, monkeypatch):
    monkeypatch.setattr(box, "field_focus", lambda on: None)
    assert _paste_words(box, board, "/remind me at 5")
    _done(box)
    editor = box.field.currentEditor()
    editor.insertText_replacementRange_(" pm", editor.selectedRange())
    assert str(box.field.stringValue()) == "/remind me at 5 pm"
    path = tmp_path / "caf\u00e9 \U0001f33f"
    path.write_text("x")
    _files(board, path)
    assert box.paste(board) and [os.path.samefile(p, path) for p in _done(box)] == [True]       # (macOS writes the é in two parts)
    editor = box.field.currentEditor()
    assert tuple(editor.selectedRange()) == (len(str(box.field.stringValue()).encode("utf-16-le")) // 2, 0)


def test_nothing_changes_in_the_box_until_the_file_is_found(box, board, tmp_path, monkeypatch):
    path = tmp_path / "a.txt"
    path.write_text("x")
    go = threading.Event()
    real = ns._exactly
    monkeypatch.setattr(ns, "_exactly", lambda paths, *more: go.wait(5) and real(paths, *more))
    assert _paste_words(box, board, f"'{path}'")
    box.reload()
    assert str(box.field.stringValue()) == f"'{path}'"                      # (a slow disk)
    go.set()
    assert _done(box) == [str(path)] and str(box.field.stringValue()) == str(path)


def test_two_dots_behind_a_link_are_followed_as_the_disk_does(box, board, tmp_path):
    (tmp_path / "x").mkdir()
    (tmp_path / "y" / "z").mkdir(parents=True)
    (tmp_path / "x" / "link").symlink_to(tmp_path / "y" / "z")
    (tmp_path / "x" / "f").write_text("wrong")
    (tmp_path / "y" / "f").write_text("right")
    assert _paste_words(box, board, f"{tmp_path}/x/link/../f")
    assert [os.path.samefile(p, tmp_path / "y" / "f") for p in _done(box)] == [True]


def test_other_words_in_the_box_are_never_lost(box, board, tmp_path):
    path = tmp_path / "lease.pdf"
    path.write_text("x")
    box.field.setStringValue_("summarize ")
    assert _paste_words(box, board, str(path)) and _done(box) == [str(path)]
    assert str(box.field.stringValue()) == f"summarize {path}" and not box.card.isHidden()
    box.set_scope("files")
    assert _done(box) == [str(path)] and str(box.field.stringValue()) == f"summarize {path}"
    box.field.setStringValue_("summarize ")
    _files(board, path)
    assert box.window.makeFirstResponder_(box.field)
    box.focus_field()
    assert box.paste(board) and _done(box) == [str(path)] and str(box.field.stringValue()) == f"summarize {path}"
    assert box.paste(board) and _done(box) == [str(path)]                   # (again: still nothing lost)
    assert str(box.field.stringValue()) == f"summarize {path} {path}"
    box.clear_field()
    assert _paste_words(box, board, f"/help me\n{path}") and _done(box) == [str(path)]
    assert str(box.field.stringValue()) == f"/help me {path}"               # (one of the lines is no file)


def test_a_chip_during_a_slow_look_up_keeps_the_words(box, board, monkeypatch):
    go = threading.Event()
    real = ns._exactly
    monkeypatch.setattr(ns, "_exactly", lambda paths, *more: go.wait(5) and real(paths, *more))
    box.field.setStringValue_("look at ")
    assert _paste_words(box, board, "/no/such thing")
    box.set_scope("files")
    go.set()
    _wait(lambda: not ns._state["asked"])
    _done(box)
    assert str(box.field.stringValue()) == "look at /no/such thing" and ns._state["scope"] == "files"


def test_the_box_is_written_once(box, board, tmp_path, monkeypatch):
    monkeypatch.setattr(box, "field_focus", lambda on: None)
    path = tmp_path / "\U0001f33f\U0001f33f.txt"
    path.write_text("x")
    _files(board, path)
    assert box.focus_field() and box.paste(board)
    _done(box)
    assert box.focus_field() and box.field.currentEditor().selectedRange()[0] == len(str(box.field.stringValue())) + 2
    box.field.setStringValue_("being composed")                             # (an input method: the search hasn't heard of it yet)
    box.reload()
    assert str(box.field.stringValue()) == "being composed"


def test_one_file_after_another_never_piles_up(box, board, tmp_path, monkeypatch):
    one, two = tmp_path / "1.txt", tmp_path / "2.txt"
    one.write_text("x")
    two.write_text("x")

    def paste(path):
        _files(board, path)
        assert box.paste(board)

    def text():
        return str(box.field.stringValue())
    assert box.window.makeFirstResponder_(box.field)
    box.field.setStringValue_("invoice")
    box.field.currentEditor().selectAll_(None)
    paste(one)
    assert text() == str(one)                                               # (all of it was selected)
    paste(two)                                                              # (before the first look-up is done)
    assert _done(box) == [str(two)] and text() == str(two)
    box.set_scope("folders")
    assert _done(box) == []
    paste(one)
    assert _done(box) == [str(one)] and text() == str(one)
    paste(tmp_path / "gone.pdf")
    _wait(lambda: ns.query() == "gone.pdf")
    _done(box)
    assert text() == "gone.pdf"
    paste(two)
    assert _done(box) == [str(two)] and text() == str(two)
    editor = box.field.currentEditor()
    editor.insertText_replacementRange_(" summarize", editor.selectedRange())
    paste(one)
    assert _done(box) == [str(one)] and text() == f"{two} summarize {one}"  # (the person's own words now)


def test_a_file_pasted_between_words_gets_its_spaces(box, board, tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("x")
    _files(board, path)
    assert box.window.makeFirstResponder_(box.field)
    for words, at, want in (("lease", (5, 0), f"lease {path}"), ("open today", (5, 0), f"open {path} today"),
                            ("\U0001f33fb", (2, 1), f"\U0001f33f {path}"), ("x y", (0, 1), f"{path} y")):
        box.field.setStringValue_(words)
        box.field.currentEditor().setSelectedRange_(at)
        assert box.paste(board) and _done(box) == [str(path)] and str(box.field.stringValue()) == want


def test_a_typed_path_or_mints_own_words_make_room_for_the_next_file(box, board, tmp_path):
    one, two = tmp_path / "1.txt", tmp_path / "2.txt"
    one.write_text("x")
    two.write_text("x")
    _files(board, two)
    box.window.makeFirstResponder_(box.field)
    box.field.setStringValue_(str(one))
    ns.search(str(one), now=True)
    assert _done(box) == [str(one)]
    assert box.paste(board) and _done(box) == [str(two)] and str(box.field.stringValue()) == str(two)
    box.window.makeFirstResponder_(None)
    for tell in (lambda: ns.search("lease", now=True, mints=True), lambda: ns.show(query="lease"), lambda: ns.show([str(one)], query="lease"), lambda: ns.show(query="lease", title="PDFs about the lease")):
        ns.clear()
        box.reload()
        tell()
        _done(box)
        assert str(box.field.stringValue()) == "lease"
        box.window.makeFirstResponder_(box.field)
        assert box.paste(board) and _done(box) == [str(two)] and str(box.field.stringValue()) == str(two)
        box.window.makeFirstResponder_(None)
    box.field.setStringValue_("lease")                                      # typed by the person: it stays
    ns.search("lease", now=True)
    _done(box)
    box.window.makeFirstResponder_(box.field)
    box.focus_field()
    assert box.paste(board) and _done(box) == [str(two)] and str(box.field.stringValue()) == f"lease {two}"


def test_what_the_person_typed_stays_theirs(box, board, tmp_path):
    one, two = tmp_path / "1.txt", tmp_path / "2.txt"
    one.write_text("x")
    two.write_text("x")
    _files(board, two)
    box.window.makeFirstResponder_(box.field)
    box.field.setStringValue_(f"{one} ")                                    # (a space: more was to come)
    ns.search(f"{one} ", now=True)
    assert _done(box) == [str(one)]
    box.focus_field()
    assert box.paste(board) and _done(box) == [str(two)] and str(box.field.stringValue()) == f"{one} {two}"
    box.clear_field()
    box.field.setStringValue_("lease")
    ns.show([str(one)], query="lease")                                      # (Mint looks for the same word)
    _done(box)
    box.focus_field()
    assert box.paste(board) and _done(box) == [str(two)] and str(box.field.stringValue()) == f"lease {two}"


@pytest.mark.parametrize("words,same", [("summarize /a/b.pdf", True), ("~/a.pdf summarize", True), ("lease pdf", False), ("and/or", False),
                                        ("/a/b.pdf", False), ("find it", True)])
def test_a_sentence_with_a_file_goes_to_mint_as_it_is(words, same):
    assert (ns._request(words) == words) is same


def test_the_card_and_return_take_the_right_files(box, board, tmp_path, monkeypatch):
    one, two = tmp_path / "1.txt", tmp_path / "2.txt"
    one.write_text("x")
    two.write_text("x")
    copied, opened = [], []
    monkeypatch.setattr(notch_shelf, "copy_paths", lambda paths: copied.append(list(paths)) or True)
    monkeypatch.setattr(ns, "open_paths", lambda paths: opened.append(list(paths)))
    monkeypatch.setattr(ns.feel, "haptic", lambda *a: None)
    _files(board, one, two)
    box.paste(board)
    _done(box)
    box.card_clicked("copypath")
    box._select_index(1)
    box.card_clicked("copypath")
    assert copied == [[str(one), str(two)], [str(two)]]
    box.set_scope("folders")
    assert _done(box) == [] and ns.title() == "None of that kind"
    ns.show([str(one)])
    _done(box)
    go = threading.Event()
    real = ns._exactly
    monkeypatch.setattr(ns, "_exactly", lambda paths, *more: go.wait(5) and real(paths, *more))
    _files(board, two)
    box.paste(board)
    assert box.field_command("insertNewline:") and not opened               # (the old result is still showing)
    go.set()
    assert _done(box) == [str(two)] and box.field_command("insertNewline:") and opened == [[str(two)]]


def test_return_opens_nothing_old_when_the_pasted_file_is_gone(box, board, tmp_path, monkeypatch):
    one = tmp_path / "1.txt"
    one.write_text("x")
    opened = []
    monkeypatch.setattr(ns, "open_paths", lambda paths: opened.append(list(paths)))
    ns.show([str(one)])
    _done(box)
    go = threading.Event()
    monkeypatch.setattr(ns, "_mdfind", lambda gen, args, limit: go.wait(5) and [])
    _files(board, tmp_path / "gone.pdf")
    box.paste(board)
    _wait(lambda: ns.query() == "gone.pdf")
    box.reload()
    assert ns.searching() and box.field_command("insertNewline:") and not opened
    go.set()
    _done(box)


def test_a_path_with_spaces_alone_is_still_a_search_for_mint(box, board, tmp_path):
    path = tmp_path / "Tax 2026.pdf"
    path.write_text("x")
    _files(board, path)
    box.paste(board)
    _done(box)
    text = str(box.field.stringValue())
    assert ns._request(text).startswith("Find my files") and ns._request(f"summarize {text}") == f"summarize {text}"
    other = tmp_path / "2.txt"
    other.write_text("x")
    box.field.setStringValue_(f"  {path}")
    ns.search(f"  {path}", now=True)
    _done(box)
    _files(board, other)
    assert box.paste(board) and _done(box) == [str(other)] and str(box.field.stringValue()) == str(other)


def test_words_pasted_after_a_file_go_behind_it_and_a_path_takes_its_place(box, board, tmp_path):
    one = tmp_path / "one.txt"
    one.write_text("x")
    gone = f"{tmp_path}/gone.pdf"
    for at, words, want in ((None, gone, gone), (None, "summarize this", f"{one} summarize this"), (None, " now", f"{one} now"),
                            ((0, 0), "compare ", f"compare {one}"), ((len(str(one)) - 4, 4), ".md", str(one)[:-4] + ".md")):
        _files(board, one)
        assert box.window.makeFirstResponder_(box.field)
        box.clear_field()
        assert box.paste(board) and _done(box) == [str(one)]
        if at is not None:
            box.field.currentEditor().setSelectedRange_(at)
        _paste_words(box, board, words)
        assert str(box.field.stringValue()) == want
    box.field.setStringValue_(f"{tmp_path}/")                               # (typed: the name goes behind it)
    box.typed()
    box.focus_field()
    _paste_words(box, board, "one.txt")
    assert str(box.field.stringValue()) == str(one)


def test_several_files_and_words_go_to_mint_with_their_paths(box, board, tmp_path, monkeypatch):
    one, two = tmp_path / "Lease  2026.pdf", tmp_path / "2.txt"
    one.write_text("x")
    two.write_text("x")
    said = []
    monkeypatch.setattr(ns, "_post_say", said.append)
    _files(board, one, two)
    assert box.window.makeFirstResponder_(box.field) and box.paste(board)
    assert _done(box) == [str(one), str(two)] and ns.title() == "2 copied items"
    editor = box.field.currentEditor()
    editor.insertText_replacementRange_(" summarize these", editor.selectedRange())
    box.ask_clicked()
    assert said == [f"{one} {two} summarize these"]                         # (the two spaces in the name too)
    ns.ask("lease   pdf")
    assert said[1] == "Find my files matching \u201clease pdf\u201d and show them in the notch"
    many = []
    for n in range(11):
        many.append(tmp_path / f"{n}.md")
        many[-1].write_text("x")
    _files(board, *many)
    box.clear_field()
    assert box.paste(board) and len(_done(box)) == 11 and str(box.field.stringValue()) == ""
    monkeypatch.setattr(ns, "LIMIT", 11)
    box.clear_field()
    assert box.paste(board) and len(_done(box)) == 11 and ns.title() == "11 copied items"
    monkeypatch.setattr(ns, "LIMIT", 10)                                    # more than fit: it says so
    box.clear_field()
    assert box.paste(board) and len(_done(box)) == 10 and ns.title() == "First 10 copied items"


def test_a_filter_looks_at_everything_that_was_copied_not_only_what_fits(box, board, tmp_path, monkeypatch):
    monkeypatch.setattr(ns, "LIMIT", 3)
    files, folders = [], []
    for n in range(4):
        files.append(tmp_path / f"{n}.txt")
        files[-1].write_text("x")
    for n in range(3):
        folders.append(tmp_path / f"Folder {n}")
        folders[-1].mkdir()
    _files(board, *files, *folders)
    assert box.paste(board) and _done(box) == [str(p) for p in files[:3]] and ns.title() == "First 3 copied items"
    box.set_scope("folders")
    assert _done(box) == [str(p) for p in folders] and ns.title() == "3 copied items"
    box.set_scope("files")
    assert len(_done(box)) == 3 and ns.title() == "First 3 copied items"
    box.set_scope("apps")
    assert _done(box) == [] and ns.title() == "None of that kind"
