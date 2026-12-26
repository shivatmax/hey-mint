# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Long words and long sentences in Mint's windows: nothing is silently cut off."""
from __future__ import annotations

import sys

import pytest

if sys.platform != "darwin":
    pytest.skip("AppKit", allow_module_level=True)

import AppKit  # noqa: E402

FILE = "Opening Quarterly_planning_document_revised_by_Alex_and_Sam_really_final_version_two_for_Acme.docx"
HINDI = "मैंने वह तिमाही योजना वाला दस्तावेज़ ढूँढ लिया है जिसके बारे में आपने पूछा था, साथ में तीन पुराने मसौदे भी हैं।"


def test_every_chat_row_is_tall_enough_for_its_words():
    from mint.ui import chat
    panel = chat.ChatPanel(lambda *a: None, lambda: None)
    panel._doc = chat._Flipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, chat.W, 10))
    panel._scroll = AppKit.NSScrollView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, chat.W, 200))
    panel._scroll.setDocumentView_(panel._doc)
    panel._empty = AppKit.NSTextField.labelWithString_("")
    for kind in ("action", "fail", "note", "mint", "user"):
        for text in (FILE, HINDI, FILE + " " + HINDI):
            label = panel._add(kind, text)["label"]
            width, height = label.frame().size.width, label.frame().size.height
            need = label.cell().cellSizeForBounds_(AppKit.NSMakeRect(0, 0, width, 10000)).height
            assert height >= need, (kind, text[:20], height, need)


def test_a_toast_that_cannot_show_it_all_says_so_with_an_ellipsis():
    from mint.ui import file_toast
    view = file_toast.ToastView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, file_toast.W, 64))
    view.configure("failed", (HINDI + " ") * 3, (FILE + " ") * 3, dark=False)
    fields = [v for v in view.subviews() if isinstance(v, AppKit.NSTextField)]
    assert len(fields) == 2 and all(f.cell().truncatesLastVisibleLine() for f in fields)


def test_the_order_sheets_title_fits_beside_its_sort_buttons(tmp_path):
    from mint.ui import file_order
    for name in ("Make", "Merge"):
        suffix = ".png" if name == "Make" else ".pdf"
        sheet = file_order.OrderSheet()
        sheet.build([tmp_path / f"{i}{suffix}" for i in range(120)])
        label = sheet.title_label
        assert label.fittingSize().width <= label.frame().size.width, label.stringValue()


# --- Dec 2026, the user about Settings: words that end in "…" look cut off -------------------------------------------------

IN_PROGRESS_OR_HINT = ("Ask Mint anything", "Describe a change", "Message ", "One moment", "Press the keys", "Follow the steps",
                       "Let me know when", "Say “", "Add ⌘", "Hold two", "ChatGPT, Slack", "Hindi,", "Claude Code · checking",
                       "Mint is working")


def _dotted(tree):
    """(line, text) of every short text of the UI that ends in "…" and is neither something going on nor an example."""
    import ast
    import re
    inside = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in inside:
            text = n.value
        elif isinstance(n, ast.JoinedStr) and n.values and isinstance(n.values[0], ast.Constant):
            last = n.values[-1]
            text = n.values[0].value + (last.value if isinstance(last, ast.Constant) else "")
        else:
            continue
        going_on = re.match(r"(?!Meeting)\w+ing\b", text)
        if text.endswith("…") and 2 < len(text) < 46 and text[0].isupper() and not going_on and not text.startswith(IN_PROGRESS_OR_HINT):
            yield n.lineno, text


def test_no_button_or_menu_row_ends_in_dots():
    import ast
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    files = [*sorted((root / "mint" / "ui").glob("*.py")), root / "mint/tools/file_ops.py", root / "mint/core/guard.py"]
    found = [f"{f.name}:{line} {text}" for f in files for line, text in _dotted(ast.parse(f.read_text(encoding="utf-8")))]
    assert found == []
    assert sorted(t for _, t in _dotted(ast.parse('a = "Settings…"; b = "Checking…"; c = f"What {a} can do…"; d = "Meeting notes…"'))) == \
        ["Meeting notes…", "Settings…", "What  can do…"]


def test_no_button_or_menu_row_of_an_added_app_ends_in_dots():
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    found = []
    for f in [*root.glob("mint-apps/*/Sources/*.swift"), *root.glob("launcher/ear/*.swift")]:
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            for text in re.findall(r"""(?:\bline\(|\bbutton\(|\bPill\(|withTitle: |title: |label: |\[\(|, \()"([^"]*…)\"""", line):
                if not re.match(r"\w+ing\b", text) and "is starting" not in text:
                    found.append(f"{f.name}:{n} {text}")
    assert found == []


def test_a_settings_tile_grows_until_its_words_fit(monkeypatch):
    """The user, 25 Dec: "Makes pictures with I…", "Issues, pull reque…" - a tile showed one line of its description."""
    from test_settings_responsive import _column, _window

    from mint.ui import settings
    long = "Search messages and files, read channels and threads, and send a message when you ask for it."
    items = [{"title": "Slack", "sub": long, "icon": lambda *a: None, "chip": ("Not tested", "off")},
             {"title": "Music", "sub": "Plays songs.", "icon": lambda *a: None, "chip": ("Ready", "ok")},
             {"title": "Mint Do Not Disturb and other quiet things", "sub": "", "chip": ("Add", "ok")},
             {"title": "Notes", "sub": "Short"}]
    win = _window()
    page = settings._Page(win, _column(), 560)
    page.section("Tiles")
    before = page.card_y
    tiles = win._tiles(page, items, cols=2)
    for tile in tiles:
        for label in tile.subviews():
            if not isinstance(label, AppKit.NSTextField):
                continue
            size, text = label.frame().size, label.attributedStringValue()
            if label.maximumNumberOfLines() == 1:
                assert text.size().width <= size.width, label.stringValue()
            else:
                need = text.boundingRectWithSize_options_(AppKit.NSMakeSize(size.width - 4, 10000),
                                                          AppKit.NSStringDrawingUsesLineFragmentOrigin).size.height
                assert need <= size.height + 2, (label.stringValue(), need, size.height)
            assert label.frame().origin.y >= 6 and label.frame().origin.y + size.height <= tile.frame().size.height - 6
    a, b, c, d = (t.frame() for t in tiles)
    assert a.size.height == b.size.height > 80 and c.size.height == d.size.height >= 58                  # a row is one height
    assert c.origin.y >= a.origin.y + a.size.height + 10                                    # the next row starts below it
    assert page.card_y - before >= a.size.height + c.size.height + 10


def test_a_connectors_line_is_shortened_at_a_word():
    from mint.ui.settings_connectors import _brief
    assert _brief("Plays songs. And more.") == "Plays songs. And more." and _brief("Plays songs. " + "And more " * 20) == "Plays songs" and _brief(None) == ""
    short = _brief("Mint can open WhatsApp, jump to a chat with a phone number, draft a message for a person you name, tell you "
                   "how many are unread, and mark the ones from people you do not know so that you can look at them later")
    assert len(short) <= 151 and short.endswith("…") and " " not in short[-3:-1] and not short[:-1].endswith((" ", ","))


def test_the_order_sheets_numbers_fit_past_99(tmp_path):
    from mint.ui import file_order
    sheet = file_order.OrderSheet()
    sheet.build([tmp_path / f"{i}.png" for i in range(120)])
    number = next(v for v in sheet.row_view(114).subviews() if isinstance(v, AppKit.NSTextField) and str(v.stringValue()) == "115")
    assert number.attributedStringValue().size().width + 4 <= number.frame().size.width
