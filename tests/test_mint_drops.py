# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint Drops (mint-apps/drops): its parts, driven by mint_drops_check.swift. It uses clipboards and folders of its own, never the user's, and
nothing shows on the screen."""
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("xcrun"), reason="needs macOS and swiftc")


@pytest.fixture(scope="module")
def program(tmp_path_factory):
    folder = tmp_path_factory.mktemp("drops")
    main = folder / "main.swift"                              # (only a file of this name may have code outside functions)
    shutil.copy(ROOT / "tests/mint_drops_check.swift", main)
    sources = [*sorted((ROOT / "mint-apps/kit").glob("*.swift")),
               *(p for p in sorted((ROOT / "mint-apps/drops/Sources").glob("*.swift")) if p.name != "main.swift"), main]
    done = subprocess.run(["xcrun", "swiftc", "-swift-version", "5", "-Onone", "-target", "arm64-apple-macos14.2", *map(str, sources),
                           "-module-name", "DropsCheck", "-o", str(folder / "check")], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-3000:]
    return folder / "check"


@pytest.mark.parametrize("what", ["forget", "due", "borrowed", "words", "read", "paste", "shots", "watch", "place", "tray"])
def test_mint_drops(program, tmp_path, what):
    done = subprocess.run([str(program), what, str(tmp_path)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, f"{done.returncode} {done.stdout[-1500:]} {done.stderr[-1500:]}"


def test_mint_marks_what_it_puts_back():
    """Between two looks of Mint Drops a dictation can borrow the clipboard and put it back: without the mark that is a copy."""
    import AppKit

    from mint.tools import everyday
    board = AppKit.NSPasteboard.pasteboardWithUniqueName()
    try:
        board.clearContents()
        board.setString_forType_("mine", AppKit.NSPasteboardTypeString)
        everyday._put_items(board, everyday._board_items(board))
        everyday._put_items(board, everyday._board_items(board))                    # (borrowed again)
        assert board.stringForType_(AppKit.NSPasteboardTypeString) == "mine" and everyday.PUT_BACK in board.types()
        assert f'"{everyday.PUT_BACK}"' in (ROOT / "mint-apps/drops/Sources/Board.swift").read_text()
        everyday._put_items(board, [])
        assert not board.types()
    finally:
        board.releaseGlobally()


def test_a_borrow_that_wrote_nothing_leaves_the_clipboard_alone(monkeypatch):
    """Nothing was selected, so nothing was copied: what is there may be a copy the user made a moment ago, not something to put back."""
    import AppKit

    from mint.tools import everyday
    board = AppKit.NSPasteboard.pasteboardWithUniqueName()
    ours = types.SimpleNamespace(**{name: getattr(AppKit, name) for name in ("NSPasteboardTypeString", "NSPasteboardItem", "NSData")},
                                 NSPasteboard=types.SimpleNamespace(generalPasteboard=lambda: board))
    monkeypatch.setattr(everyday, "AppKit", ours)
    restores = []
    monkeypatch.setattr(everyday.threading, "Timer", lambda _s, act: type("T", (), {"start": lambda self: restores.append(act)})())
    monkeypatch.setattr(everyday, "_borrowed", {"count": None, "items": []})
    try:
        board.clearContents()
        board.setString_forType_("mine", AppKit.NSPasteboardTypeString)
        count = board.changeCount()
        with everyday._Clipboard():
            pass
        assert not restores and board.changeCount() == count and everyday.PUT_BACK not in board.types()
        with everyday._Clipboard() as clip:
            clip.board.clearContents()
            clip.board.setString_forType_("borrowed", AppKit.NSPasteboardTypeString)
        restores.pop()()
        assert board.stringForType_(AppKit.NSPasteboardTypeString) == "mine" and everyday.PUT_BACK in board.types()
        assert everyday.BOARD_LOCK._depth == 0
    finally:
        board.releaseGlobally()
