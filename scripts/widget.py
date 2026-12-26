#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Make a widget for the notch (mint/widgets/README.md is the guide).

    python scripts/widget.py new coffee "Coffee"     a folder with a small widget that works, to change
    python scripts/widget.py check [coffee]          is everything there, in every size?
    python scripts/widget.py show [coffee]           a picture of it in every size, with its example state (opens it)
    python scripts/widget.py show coffee --live      the same with what it reads on this Mac now
"""

from __future__ import annotations

import argparse
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
WIDGETS = ROOT / "mint" / "widgets"

TEMPLATE = '''# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) {year} {author} and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""{title}: say here in one line what it shows."""

from mint.widgets import kit


class {name}(kit.Widget):
    id, title, symbol, tint = "{ident}", "{title}", "star.fill", "mint"
    about = "One short sentence for the gallery."
    group = "Everyday"                          # Everyday | Mac | Work
    sizes = ("2x1", "1x1")                      # the first is the one it is added with
    every = 5.0                                 # seconds between readings while it shows
    options = (kit.words("name", "Your name", "Alex"),
               kit.switch("loud", "In big letters", False))

    def read(self, chosen):
        """In the background, only while it shows: look at the Mac, a file, the web..."""
        return {{"hello": f"Hello {{chosen['name']}}"}}

    def sample(self):
        """An example for the gallery and the tests, nobody's real data."""
        return {{"hello": "Hello Alex"}}

    def card(self, state, size, chosen):
        """What is on it, from the blocks in kit.py. `state` is {{}} until the first reading is done."""
        words = kit.text(state.get("hello", "…"), "l" if chosen["loud"] else "m", bold=True)
        if size.w == 1:
            return words
        return kit.row(kit.icon(self.symbol, self.tint, "l"), words, kit.space(), kit.button("wave", "Wave", tint=self.tint))

    def do(self, action, value, chosen):
        """A button was pressed (in the background). Return what went wrong, in words for the user, or None."""
        return None


WIDGET = {name}()
'''


def new(ident: str, title: str, author: str) -> int:
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,31}", ident):
        print("The short name is small letters, digits and _, like “coffee” or “next_train”.")
        return 1
    folder = WIDGETS / ident
    if folder.exists() or folder.with_suffix(".py").exists():
        print(f"{folder.relative_to(ROOT)} is there already.")
        return 1
    if any(c in title + author for c in '"\\\n{}'):
        print("The title and the author can't have quotes or braces in them.")
        return 1
    import datetime as dt
    folder.mkdir()
    name = "".join(part.capitalize() for part in ident.split("_") if part)
    path = folder / "__init__.py"
    path.write_text(TEMPLATE.format(ident=ident, title=title, name=name, author=author, year=dt.date.today().year), encoding="utf-8")
    print(f"Made {path.relative_to(ROOT)}. Change it, then:\n"
          f"  python scripts/widget.py check {ident}\n  python scripts/widget.py show {ident}")
    return 0


def problems(ident: str) -> list[str]:
    """What is wrong with a widget, in every size, with and without a state."""
    import importlib

    from mint import widgets
    from mint.ui import card_view
    from mint.ui.notch_board import board_height, board_width
    from mint.widgets import arrange, kit
    try:
        widget = importlib.import_module(f"mint.widgets.{ident}").WIDGET
    except Exception as error:
        return [f"it can't be loaded: {type(error).__name__}: {error}"]
    said = widgets.wrong(widget, ident)
    if said:
        return [said]
    out = []
    if len(widget.about) > 90:
        out.append("`about` is one short sentence (90 characters at most)")
    if widget.symbol and card_view.symbol(widget.symbol, 12) is None:
        out.append(f"there is no SF Symbol “{widget.symbol}”")
    if widget.tint not in kit.TINTS:
        out.append(f"there is no colour “{widget.tint}”")
    if widget.every and widget.every < 0.5:
        out.append("`every` under half a second costs too much battery")
    for option in widget.options:
        if option.kind == "choice" and option.default not in [value for value, _ in option.choices()]:
            out.append(f"option “{option.key}”: its default isn't one of the choices")
    for size in widget.sizes:
        cells = kit.Size.of(size)
        for state, what in (({}, "without a state"), (widget.sample(), "with its sample")):
            try:
                card = kit.check(widget.card(state, cells, {**widget.defaults(), "_id": "w1"}))
            except Exception as error:
                out.append(f"{size} {what}: {type(error).__name__}: {error}")
                continue
            placed = arrange.place(card, board_width(cells.w) - 2 * card_view.PAD_X, board_height(cells.h) - 2 * card_view.PAD_Y,
                                   card_view.measure)
            if not placed:
                out.append(f"{size} {what}: nothing of it fits")
            for one in placed:
                name = one.block.get("symbol")
                if name and not name.startswith("layout:") and card_view.symbol(name, 12) is None:
                    out.append(f"{size}: there is no SF Symbol “{name}”")
    return list(dict.fromkeys(out))


def check(which: list[str]) -> int:
    from mint import widgets
    bad = 0
    for ident in which or widgets.ids():
        said = problems(ident)
        bad += bool(said)
        print(f"{ident}: " + ("fine" if not said else ""))
        for line in said:
            print(f"  - {line}")
    return 1 if bad else 0


def black():
    """The class of a black view to lay the widgets on."""
    import AppKit
    import objc
    try:
        return objc.lookUpClass("MintWidgetSheet")
    except objc.nosuchclass_error:
        pass

    class MintWidgetSheet(AppKit.NSView):
        def isFlipped(self):
            return True

        def drawRect_(self, rect):
            AppKit.NSColor.blackColor().set()
            AppKit.NSRectFill(self.bounds())
    return MintWidgetSheet


def picture(which: list[str], path: pathlib.Path, live: bool = False) -> None:
    """Every size of these widgets, on black, as in the notch."""
    import AppKit

    from mint import widgets
    from mint.ui.card_view import MintCardView
    from mint.ui.notch_board import GAP, board_height, board_width
    from mint.widgets import kit
    AppKit.NSApplication.sharedApplication()
    wide, x, y, tall, views = board_width(5) + 2 * GAP, GAP, GAP, 0.0, []
    for ident in which:
        widget = widgets.get(ident)
        chosen = {**widget.defaults(), "_id": "w1"}
        state = widget.read(chosen) if live else widget.sample()
        for size in widget.sizes:
            cells = kit.Size.of(size)
            w, h = board_width(cells.w), board_height(cells.h)
            if x + w > wide - GAP + 1:
                x, y, tall = GAP, y + tall + GAP, 0.0
            view = MintCardView.make(w, h, widget.title)
            view.show(widget.card(state, cells, chosen))
            view.setFrameOrigin_(AppKit.NSMakePoint(x, y))
            views.append(view)
            x, tall = x + w + GAP, max(tall, h)
    size = AppKit.NSMakeSize(wide, y + tall + GAP)
    sheet = black().alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, size.width, size.height))
    for view in views:
        sheet.addSubview_(view)
    rep = AppKit.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(  # noqa: E501
        None, int(size.width * 2), int(size.height * 2), 8, 4, True, False, AppKit.NSCalibratedRGBColorSpace, 0, 0)
    rep.setSize_(size)
    sheet.cacheDisplayInRect_toBitmapImageRep_(sheet.bounds(), rep)
    path.parent.mkdir(parents=True, exist_ok=True)
    rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {}).writeToFile_atomically_(str(path), True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    does = parser.add_subparsers(dest="what", required=True)
    one = does.add_parser("new", help="start a widget")
    one.add_argument("id")
    one.add_argument("title")
    one.add_argument("--author", default="shivatmax", help="your name or GitHub name, for the file's header")
    one = does.add_parser("check", help="is everything there?")
    one.add_argument("id", nargs="*")
    one = does.add_parser("show", help="draw it in every size")
    one.add_argument("id", nargs="*")
    one.add_argument("--live", action="store_true", help="with what it reads on this Mac now")
    one.add_argument("--to", type=pathlib.Path, default=ROOT / "build" / "widgets.png", help="where the picture goes")
    one.add_argument("--no-open", action="store_true")
    args = parser.parse_args()
    if args.what == "new":
        return new(args.id, args.title, args.author)
    if args.what == "check":
        return check(args.id)
    from mint import widgets
    unknown = [ident for ident in args.id if widgets.get(ident) is None]
    if unknown:
        print(f"{', '.join(unknown)}: no such widget, or it can't be loaded (python scripts/widget.py check says why)")
        return 1
    picture(args.id or widgets.ids(), args.to, args.live)
    print(args.to)
    if not args.no_open:
        subprocess.run(["open", str(args.to)], check=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
