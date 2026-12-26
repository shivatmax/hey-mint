# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The order sheet: put the files in the order they should be joined, then Merge (PDFs) or Make PDF (pictures).

    ┌────────────────────────────────────────────┐
    │ Merge 3 PDFs                  [Name A-Z] [Date] │
    │ ≡ [thumb] contract.pdf   12 pages · 1.2 MB  ✕ │
    │ ≡ [thumb] terms.pdf       3 pages · 80 KB   ✕ │
    │ ≡ [thumb] scan.jpg       Image · 2.4 MB     ✕ │
    │                          [Cancel]  [ Merge ]   │
    └────────────────────────────────────────────┘

Drag a row to reorder (or use the sort buttons); ✕ takes a file out. The order is passed to the merge job as the path
order (file_ops "merge" with ordered=True). Used by the wheel and by the panel's merge button:

    file_order.ask(paths, on_confirm)       main thread; on_confirm(ordered paths)

The list operations (reorder, remove, sort_name, sort_date) are plain functions on a list of paths.
Light: PDFKit is imported when a row needs a thumbnail, not before.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

import AppKit
import objc

from mint.tools import file_ops
from mint.ui import file_style, look, spaces

log = logging.getLogger("mint.ui.file_order")

W, ROW_H = 440.0, 56.0
HINT = "Drag the rows to change the order. The top file comes first."
NEED_TWO = "Add at least 2 files"
DRAG_TYPE = "io.github.shivatmax.heymint.file-order-row"


# --- the list: plain functions ---------------------------------------------------------------------------------------

def reorder(items: list, src: int, dst: int) -> list:
    """Move the item at `src` to sit before the item that was at `dst` (0..len: len = the end), as a table's drop
    row says it."""
    if not 0 <= src < len(items):
        return list(items)
    dst = max(0, min(len(items), dst))
    out = list(items)
    item = out.pop(src)
    out.insert(dst - 1 if dst > src else dst, item)
    return out


def remove(items: list, index: int) -> list:
    return [x for i, x in enumerate(items) if i != index]


def _natural(path: Path):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", Path(path).name)]


def sort_name(items: list) -> list:
    """Name A-Z, numbers by value ("page 2" before "page 10")."""
    return sorted(items, key=_natural)


def sort_date(items: list) -> list:
    """Oldest first, by modification time (a file that can't be read goes last)."""
    def when(p):
        try:
            return Path(p).stat().st_mtime
        except OSError:
            return float("inf")
    return sorted(items, key=when)


def labels(paths: list) -> tuple[str, str]:
    """(the sheet's title, the primary button): pictures only → "Make PDF"; else "Merge"."""
    only_images = bool(paths) and all(file_ops.kind(p) == "image" for p in paths)
    n = len(paths)
    if only_images:
        return f"One PDF from {n} pictures", "Make PDF"
    noun = "PDFs" if all(file_ops.kind(p) == "pdf" for p in paths) else "files"
    return f"Merge {n} {noun}", "Merge"


def info(path: Path) -> str:
    """"12 pages · 1.2 MB" for a PDF, "JPG · 2.4 MB" for a picture."""
    p = Path(path)
    try:
        size = file_ops.human(p.stat().st_size)
    except OSError:
        size = ""
    if file_ops.kind(p) == "pdf":
        try:
            import Quartz
            doc = Quartz.PDFDocument.alloc().initWithURL_(AppKit.NSURL.fileURLWithPath_(str(p)))
            pages = int(doc.pageCount()) if doc is not None else 0
            what = f"{pages} page{'s' if pages != 1 else ''}" if pages else "PDF"
        except Exception:
            what = "PDF"
    else:
        what = (p.suffix.lstrip(".").upper() or "File")
    return " · ".join(x for x in (what, size) if x)


def thumbnail(path: Path, side: float = 40):
    """A small picture of the file: the first page of a PDF, the picture itself, else its Finder icon."""
    p = Path(path)
    try:
        k = file_ops.kind(p)
        if k == "pdf":
            import Quartz
            doc = Quartz.PDFDocument.alloc().initWithURL_(AppKit.NSURL.fileURLWithPath_(str(p)))
            page = doc.pageAtIndex_(0) if doc is not None and doc.pageCount() else None
            if page is not None:
                return page.thumbnailOfSize_forBox_(AppKit.NSMakeSize(side * 2, side * 2), Quartz.kPDFDisplayBoxCropBox)
        elif k == "image":
            image = AppKit.NSImage.alloc().initByReferencingFile_(str(p))
            if image is not None and image.isValid():
                return image
    except Exception:
        log.debug("thumbnail", exc_info=True)
    return AppKit.NSWorkspace.sharedWorkspace().iconForFile_(str(p))


# --- the sheet --------------------------------------------------------------------------------------------------------

class _OrderSource(AppKit.NSObject):
    def initWithOwner_(self, owner):
        self = objc.super(_OrderSource, self).init()
        if self is None:
            return None
        self.owner = owner
        return self

    def numberOfRowsInTableView_(self, table):
        return len(self.owner.items)

    def tableView_viewForTableColumn_row_(self, table, column, row):
        return self.owner.row_view(row)

    def tableView_heightOfRow_(self, table, row):
        return ROW_H

    def tableView_pasteboardWriterForRow_(self, table, row):
        item = AppKit.NSPasteboardItem.alloc().init()
        item.setString_forType_(str(row), DRAG_TYPE)
        return item

    def tableView_validateDrop_proposedRow_proposedDropOperation_(self, table, info_, row, operation):
        table.setDropRow_dropOperation_(row, AppKit.NSTableViewDropAbove)
        return AppKit.NSDragOperationMove

    def tableView_acceptDrop_row_dropOperation_(self, table, info_, row, operation):
        text = info_.draggingPasteboard().stringForType_(DRAG_TYPE)
        if text is None:
            return False
        self.owner.move(int(text), int(row))
        return True

    def tableView_shouldSelectRow_(self, table, row):
        return False


class _OrderButtons(AppKit.NSObject):
    def initWithOwner_(self, owner):
        self = objc.super(_OrderButtons, self).init()
        if self is None:
            return None
        self.owner = owner
        return self

    def remove_(self, sender):
        self.owner.remove_row(int(sender.tag()))

    def confirm_(self, sender):
        self.owner.confirm()

    def cancel_(self, sender):
        self.owner.close()

    def sortName_(self, sender):
        self.owner.sort("name")

    def sortDate_(self, sender):
        self.owner.sort("date")

    def windowWillClose_(self, note):
        self.owner.closed()


class _OrderWindow(AppKit.NSPanel):
    def canBecomeKeyWindow(self):
        return True

    def cancelOperation_(self, sender):
        owner = getattr(self, "owner", None)
        if owner is not None:
            owner.close()

    def keyDown_(self, event):
        owner = getattr(self, "owner", None)
        if owner is None or not owner.keyboard_confirm(event.characters() or ""):
            objc.super(_OrderWindow, self).keyDown_(event)


class OrderSheet:
    def __init__(self) -> None:
        self.window = None
        self.items: list[Path] = []
        self.on_confirm = None
        self.table = None
        self.merge_button = None
        self.title_label = None
        self.source = self.buttons = None
        self.cache: dict = {}

    def build(self, paths: list[Path], on_confirm=None, solid: bool = False) -> AppKit.NSView:
        """The sheet's content view (also what the offscreen pictures draw)."""
        self.items, self.on_confirm = list(paths), on_confirm
        self.source = _OrderSource.alloc().initWithOwner_(self)
        self.buttons = _OrderButtons.alloc().initWithOwner_(self)
        height = self.height()
        root = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, height))
        root.setWantsLayer_(True)
        if solid:
            root.layer().setBackgroundColor_(file_style.cg_rgba((0.13, 0.13, 0.15) if look.dark(root) else
                                                                (0.97, 0.97, 0.98), 1.0))
            root.layer().setCornerRadius_(14)
        title, primary = labels(self.items)
        label = AppKit.NSTextField.labelWithString_(title)
        label.setFont_(AppKit.NSFont.systemFontOfSize_weight_(15, AppKit.NSFontWeightSemibold))
        label.setFrame_(AppKit.NSMakeRect(20, height - 42, W - 40 - 190, 20))
        root.addSubview_(label)
        self.title_label = label
        hint = AppKit.NSTextField.labelWithString_(HINT)
        hint.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        hint.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        hint.setFrame_(AppKit.NSMakeRect(20, height - 62, W - 40, 14))
        root.addSubview_(hint)
        self.hint_label = hint
        by_name = file_style.make_chip("Name A-Z", "textformat.abc", "Files", lambda: self.sort("name"))
        by_date = file_style.make_chip("Date", "calendar", "Files", lambda: self.sort("date"))
        x = W - 20 - by_date.frame().size.width
        by_date.setFrameOrigin_((x, height - 48))
        by_name.setFrameOrigin_((x - 6 - by_name.frame().size.width, height - 48))
        root.addSubview_(by_date)
        root.addSubview_(by_name)

        rows_h = height - 132
        scroll = AppKit.NSScrollView.alloc().initWithFrame_(AppKit.NSMakeRect(12, 62, W - 24, rows_h))
        scroll.setHasVerticalScroller_(True)
        scroll.setDrawsBackground_(False)
        scroll.setBorderType_(AppKit.NSNoBorder)
        table = AppKit.NSTableView.alloc().initWithFrame_(scroll.bounds())
        column = AppKit.NSTableColumn.alloc().initWithIdentifier_("file")
        column.setWidth_(W - 40)
        table.addTableColumn_(column)
        table.setHeaderView_(None)
        table.setRowHeight_(ROW_H)
        table.setIntercellSpacing_(AppKit.NSMakeSize(0, 4))
        table.setBackgroundColor_(AppKit.NSColor.clearColor())
        table.setSelectionHighlightStyle_(AppKit.NSTableViewSelectionHighlightStyleNone)
        table.setDataSource_(self.source)
        table.setDelegate_(self.source)
        table.registerForDraggedTypes_([DRAG_TYPE])
        table.setDraggingSourceOperationMask_forLocal_(AppKit.NSDragOperationMove, True)
        table.setVerticalMotionCanBeginDrag_(True)
        scroll.setDocumentView_(table)
        root.addSubview_(scroll)
        self.table = table

        go = file_style.make_chip(primary, "", "Files", self.confirm, accent=True, height=30)
        go.setFrame_(AppKit.NSMakeRect(W - 20 - 96, 16, 96, 30))
        go.label_view.setFrameOrigin_(((96 - go.label_view.frame().size.width) / 2, go.label_view.frame().origin.y))
        cancel = file_style.make_chip("Cancel", "", "Files", self.close, height=30)
        cancel.setFrame_(AppKit.NSMakeRect(W - 20 - 96 - 8 - 78, 16, 78, 30))
        cancel.label_view.setFrameOrigin_(((78 - cancel.label_view.frame().size.width) / 2, cancel.label_view.frame().origin.y))
        root.addSubview_(cancel)
        root.addSubview_(go)
        self.merge_button = go
        self.root = root
        return root

    def height(self) -> float:
        return 132 + 6 + min(max(len(self.items), 2), 7) * (ROW_H + 4)

    # --- rows -----------------------------------------------------------------------------------------------------------

    def row_view(self, row: int) -> AppKit.NSView:
        path = self.items[row]
        view = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W - 40, ROW_H))
        view.setWantsLayer_(True)
        dark = look.dark(view)
        layer = view.layer()
        layer.setCornerRadius_(10)
        layer.setBackgroundColor_(file_style.cg_rgba((1, 1, 1) if dark else (0, 0, 0), 0.06 if dark else 0.04))
        grip = AppKit.NSImageView.imageViewWithImage_(file_style.symbol("line.3.horizontal", 13, rgb=file_style.label_rgb(
            dark, tertiary=True)))
        grip.setFrame_(AppKit.NSMakeRect(10, (ROW_H - 16) / 2, 16, 16))
        view.addSubview_(grip)
        key = str(path)
        if key not in self.cache:
            self.cache[key] = (thumbnail(path), info(path))
        picture, detail = self.cache[key]
        thumb = AppKit.NSImageView.imageViewWithImage_(picture)
        thumb.setImageScaling_(AppKit.NSImageScaleProportionallyUpOrDown)
        thumb.setFrame_(AppKit.NSMakeRect(34, 8, 40, 40))
        thumb.setWantsLayer_(True)
        thumb.layer().setCornerRadius_(5)
        thumb.layer().setMasksToBounds_(True)
        thumb.layer().setBorderWidth_(0.5)
        thumb.layer().setBorderColor_(file_style.cg_rgba((1, 1, 1) if dark else (0, 0, 0), 0.15))
        view.addSubview_(thumb)
        number = AppKit.NSTextField.labelWithString_(str(row + 1))
        number.setFont_(AppKit.NSFont.monospacedDigitSystemFontOfSize_weight_(11, AppKit.NSFontWeightMedium))
        number.setTextColor_(AppKit.NSColor.tertiaryLabelColor())
        number.setAlignment_(AppKit.NSTextAlignmentCenter)
        number.setFrame_(AppKit.NSMakeRect(75, (ROW_H - 14) / 2, 28, 14))
        view.addSubview_(number)
        name = AppKit.NSTextField.labelWithString_(path.name)
        name.setFont_(AppKit.NSFont.systemFontOfSize_weight_(13, AppKit.NSFontWeightMedium))
        name.setLineBreakMode_(AppKit.NSLineBreakByTruncatingMiddle)
        name.setFrame_(AppKit.NSMakeRect(104, 28, W - 40 - 104 - 44, 17))
        view.addSubview_(name)
        sub = AppKit.NSTextField.labelWithString_(detail)
        sub.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        sub.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        sub.setFrame_(AppKit.NSMakeRect(104, 11, W - 40 - 104 - 44, 14))
        view.addSubview_(sub)
        x = AppKit.NSButton.buttonWithImage_target_action_(
            file_style.symbol("xmark.circle.fill", 15, rgb=file_style.label_rgb(dark, tertiary=True), description="Remove"),
            self.buttons, "remove:")
        x.setBordered_(False)
        x.setTag_(row)
        x.setToolTip_("Take out of the list")
        x.setAccessibilityLabel_(f"Remove {path.name}")
        x.setFrame_(AppKit.NSMakeRect(W - 40 - 34, (ROW_H - 22) / 2, 22, 22))
        view.addSubview_(x)
        return view

    # --- changing the list ------------------------------------------------------------------------------------------------

    def refresh(self) -> None:
        if self.table is not None:
            self.table.reloadData()
        enough = len(self.items) >= 2
        if self.merge_button is not None:
            self.merge_button.enabled = enough
            self.merge_button.setNeedsDisplay_(True)
            self.merge_button._tint()
        if getattr(self, "hint_label", None) is not None:
            self.hint_label.setStringValue_(HINT if enough else NEED_TWO)
            self.hint_label.setTextColor_(AppKit.NSColor.secondaryLabelColor() if enough
                                          else AppKit.NSColor.systemOrangeColor())
        if self.title_label is not None and self.items:
            self.title_label.setStringValue_(labels(self.items)[0])

    def move(self, src: int, dst: int) -> None:
        self.items = reorder(self.items, src, dst)
        self.refresh()

    def remove_row(self, row: int) -> None:
        self.items = remove(self.items, row)
        self.refresh()
        if len(self.items) < 2 and self.window is not None:
            pass                                        # the button greys out: a merge needs two

    def sort(self, how: str) -> None:
        self.items = sort_name(self.items) if how == "name" else sort_date(self.items)
        self.refresh()

    def keyboard_confirm(self, chars: str) -> bool:
        """Return runs the primary button (when there are two files to join). -> whether it did."""
        if chars in ("\r", "\x03", "\n") and len(self.items) >= 2:
            self.confirm()
            return True
        return False

    def confirm(self) -> None:
        ordered, callback = list(self.items), self.on_confirm
        if len(ordered) < 2:
            return
        self.close()
        if callback is not None:
            callback(ordered)

    # --- the window ---------------------------------------------------------------------------------------------------------

    def show(self, paths: list[Path], on_confirm) -> None:
        self.close()
        root = self.build(paths, on_confirm)
        frame = AppKit.NSMakeRect(0, 0, W, self.height())
        window = _OrderWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            frame, AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable
            | AppKit.NSWindowStyleMaskFullSizeContentView | AppKit.NSWindowStyleMaskNonactivatingPanel,
            AppKit.NSBackingStoreBuffered, False)
        window.owner = self
        window.setTitleVisibility_(AppKit.NSWindowTitleHidden)
        window.setTitlebarAppearsTransparent_(True)
        window.setReleasedWhenClosed_(False)
        window.setLevel_(AppKit.NSFloatingWindowLevel)
        spaces.dialog(window)
        window.setDelegate_(self.buttons)
        window.setMovableByWindowBackground_(False)   # moved by its title bar only: a drag on a chip or a wedge is that item's, not the window's
        glass = look.glass(frame, 14, AppKit.NSVisualEffectMaterialPopover)
        glass.addSubview_(root)
        window.setContentView_(glass)
        window.setOpaque_(False)
        window.setBackgroundColor_(AppKit.NSColor.clearColor())
        mouse = AppKit.NSEvent.mouseLocation()
        screen = next((s for s in AppKit.NSScreen.screens() if AppKit.NSPointInRect(mouse, s.frame())),
                      AppKit.NSScreen.mainScreen()).visibleFrame()
        window.setFrameOrigin_((min(max(mouse.x - W / 2, screen.origin.x + 10), screen.origin.x + screen.size.width - W - 10),
                                min(max(mouse.y - self.height() / 2, screen.origin.y + 10),
                                    screen.origin.y + screen.size.height - self.height() - 10)))
        self.window = window
        AppKit.NSApp.activateIgnoringOtherApps_(True)
        window.makeKeyAndOrderFront_(None)

    def close(self) -> None:
        window, self.window = self.window, None
        if window is not None:
            window.setDelegate_(None)
            window.close()

    def closed(self) -> None:
        self.window = None


sheet = OrderSheet()


def ask(paths: list[Path], on_confirm) -> None:
    """Show the order sheet for these files; on_confirm(ordered paths) when the user presses Merge / Make PDF."""
    sheet.show(list(paths), on_confirm)
