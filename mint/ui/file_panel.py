# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The File Actions panel (the full card): what can be done with the chosen files, one click away - or say it in words.

    ┌──────────────────────────────────────────────────────┐
    │ ● ● ●                                                │
    │ [icon]  report.pdf                                   │
    │         PDF · 3.9 MB                                 │
    │ ┌───────────────────────────────────────┐ ( Go )    │
    │ │ ✦  first 3 pages, under 1 MB, to Word… │           │
    │ └───────────────────────────────────────┘            │
    │ CONVERT TO   [Word] [Markdown] [Text] [Images]       │
    │ MAKE SMALLER [Smaller] [Much smaller] [Under…]       │
    │ PAGES        [Keep pages…] [Split] [Rotate]          │
    │ SMART ✦      [Summarise] [Translate…] [Tables]       │
    │ ┌────────────────────────────────────────────────┐   │
    │ │ ✓ Kept pages 1-3. Saved report (pages 1-3).pdf │   │
    │ │   (Open) (Show in Finder) (Use the result)     │   │
    │ └────────────────────────────────────────────────┘   │
    └──────────────────────────────────────────────────────┘

    panel.open(paths, text="")    main thread. No paths: an empty panel to drop files on (or Choose Files…).

A button that needs a value (Keep pages…, Under a size…, Translate…) turns the box into that question; Return runs
it. Anything typed in the box goes through file_ops.plan (plain rules, then a small model). Jobs run in their own
process (file_ops.run); closing the panel doesn't stop a job - a notification says when it is done. Esc closes (or
leaves a question). Files can be dropped on the panel at any time. Opened by ⌃⌥⇧F, the wheel's centre ("All actions")
and Finder's Quick Action. The look (glass, chips, group colours) is file_style's.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

import AppKit
import objc
from PyObjCTools import AppHelper

from mint.tools import file_ops
from mint.ui import file_style
from mint.ui import look

log = logging.getLogger("mint.ui.file_panel")

W = 500
PAD = 22
LABEL_W = 104
GROUPS = ("Convert to", "Make smaller", "Pages", "Edit", "Smart", "Files")
GROUP_TITLES = file_style.GROUP_TITLES


class _FilePanelTarget(AppKit.NSObject):
    def initWithOwner_(self, owner):
        self = objc.super(_FilePanelTarget, self).init()
        if self is None:
            return None
        self.owner = owner
        return self

    def go_(self, sender):
        self.owner._go()

    def windowWillClose_(self, note):
        self.owner._closed()

    def control_textView_doCommandBySelector_(self, control, view, selector):
        if selector == "cancelOperation:":
            self.owner._escape()
            return True
        return False


class _FilePanelView(AppKit.NSView):
    """Flipped (top-down) and a drop target for files."""

    def isFlipped(self):
        return True

    def viewDidChangeEffectiveAppearance(self):
        """Redraw only when light/dark really changed. (This also fires when a freshly built view joins the window: a
        redraw on that built a new view, which fired it again - the card rebuilt itself ~15 times a second, ate CPU,
        and a click on its close button could land between two rebuilds and do nothing.)"""
        owner = getattr(self, "owner", None)
        if owner is None or getattr(owner, "window", None) is None or getattr(owner, "solid", False):
            return
        dark = look.dark(self)
        if dark == getattr(owner, "drawn_dark", dark):
            return
        AppHelper.callAfter(owner._draw)

    def draggingEntered_(self, info):
        return AppKit.NSDragOperationCopy if _dropped(info) else AppKit.NSDragOperationNone

    def performDragOperation_(self, info):
        paths = _dropped(info)
        if paths and getattr(self, "owner", None) is not None:
            self.owner.set_paths(paths)
            return True
        return False


class _FilePanelWindow(AppKit.NSWindow):
    def cancelOperation_(self, sender):
        owner = getattr(self, "owner", None)
        if owner is not None:
            owner._escape()

    def canBecomeKeyWindow(self):
        return True


class _GradientLabel(AppKit.NSView):
    """"SMART ✦": small caps with a purple-to-blue gradient (a gradient layer masked by the text)."""

    def isFlipped(self):
        return True


def _dropped(info) -> list[Path]:
    board = info.draggingPasteboard()
    urls = board.readObjectsForClasses_options_([AppKit.NSURL], {AppKit.NSPasteboardURLReadingFileURLsOnlyKey: True})
    return [Path(str(u.path())) for u in (urls or []) if u.path()]


class Panel:
    def __init__(self) -> None:
        self.window = None
        self.glass = None
        self.target = None
        self.view = None
        self.paths: list[Path] = []
        self.field = None
        self.asking: file_ops.Op | None = None     # a button that needs a value, waiting for it
        self.job: file_ops.Job | None = None
        self.status = ""                           # what is happening / the last result
        self.note = ""                             # e.g. "Only the first 200 of 250 files are used."
        self.result: dict | None = None
        self.thinking = False                      # a sentence is being turned into an action
        self.gen = 0
        self.solid = False                         # (the offscreen pictures: no blur, a plain card)
        self.dark = False                          # ...in this mode
        self.fresh = False                         # a result that has just arrived slides in
        self.fraction: float | None = None         # how far the job is, when it says
        self._handlers: dict[int, object] = {}
        self._bar = None

    # --- opening ---------------------------------------------------------------------------------------------

    def open(self, paths: list[Path] | None = None, text: str = "") -> None:
        if paths:
            self.set_paths(paths, redraw=False)
        elif self.job is None:
            self.paths = [p for p in self.paths if p.exists()]
        self._show()
        if text and self.paths:
            self.field.setStringValue_(text)
            self._go()

    def set_paths(self, paths: list[Path], redraw: bool = True) -> None:
        self.paths, self.note = file_ops.clean_paths(paths)
        self.asking = None
        self.gen += 1                   # a sentence still being worked out was about the old files: drop it
        self.thinking = False
        if self.job is None:
            self.status, self.result = "", None
        if redraw and self.window is not None:
            self._draw()
            self._front()

    def _show(self) -> None:
        if self.window is None:
            self.target = _FilePanelTarget.alloc().initWithOwner_(self)
            style = (AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable
                     | AppKit.NSWindowStyleMaskFullSizeContentView)
            window = _FilePanelWindow.alloc().initWithContentRect_styleMask_backing_defer_(
                AppKit.NSMakeRect(0, 0, W, 300), style, AppKit.NSBackingStoreBuffered, False)
            window.owner = self
            window.setTitle_("File Actions")
            window.setTitleVisibility_(AppKit.NSWindowTitleHidden)
            window.setTitlebarAppearsTransparent_(True)
            window.setReleasedWhenClosed_(False)
            window.setDelegate_(self.target)
            window.setLevel_(AppKit.NSFloatingWindowLevel)
            window.setMovableByWindowBackground_(False)   # moved by its title bar only: a drag on a chip or a wedge is that item's, not the window's
            window.setOpaque_(False)
            window.setBackgroundColor_(AppKit.NSColor.clearColor())
            window.setHasShadow_(True)
            window.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorMoveToActiveSpace
                                          | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary)
            glass = AppKit.NSVisualEffectView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, 300))
            glass.setMaterial_(AppKit.NSVisualEffectMaterialPopover)
            glass.setBlendingMode_(AppKit.NSVisualEffectBlendingModeBehindWindow)
            glass.setState_(AppKit.NSVisualEffectStateActive)
            window.setContentView_(glass)
            self.glass = glass
            self.window = window
            self._draw(animate=False)
            self._place()
        else:
            self._draw()
        self._front()

    def _place(self) -> None:
        mouse = AppKit.NSEvent.mouseLocation()
        screen = next((s for s in AppKit.NSScreen.screens() if AppKit.NSPointInRect(mouse, s.frame())),
                      AppKit.NSScreen.mainScreen())
        area = screen.visibleFrame()
        frame = self.window.frame()
        x = area.origin.x + (area.size.width - frame.size.width) / 2
        y = area.origin.y + area.size.height * 0.62 - frame.size.height / 2
        self.window.setFrameOrigin_((x, max(area.origin.y, y)))

    def _front(self) -> None:
        AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        self.window.makeKeyAndOrderFront_(None)
        if self.field is not None:
            self.window.makeFirstResponder_(self.field)

    def _closed(self) -> None:
        self.gen += 1
        self.window = None
        self.view = None                                 # (the card's views go with the window)
        self.glass = None
        self.field = None
        self.asking = None
        self.thinking = False

    def close(self) -> None:
        if self.window is not None:
            self.window.close()

    def _escape(self) -> None:
        if self.asking is not None:
            self.asking = None
            self._draw()
        else:
            self.close()

    # --- doing ---------------------------------------------------------------------------------------------------

    def _choose(self, op: file_ops.Op, extra: dict | None = None) -> None:
        if op.ask:
            self.asking = op
            self._draw()
            return
        if op.id == "merge":                                     # the order is the user's: ask for it first
            from mint.ui import file_order
            file_order.ask(list(self.paths), lambda ordered: self._start("merge", {**op.params, "ordered": True},
                                                                         ordered))
            return
        self._start(op.id, {**op.params, **(extra or {})})

    def _go(self) -> None:
        if self.field is None:
            return
        text = " ".join(str(self.field.stringValue() or "").split())
        if not text or not self.paths or self.job is not None or self.thinking:
            return
        if self.asking is not None:
            op = self.asking
            self.asking = None
            self._start(op.id, {**op.params, op.ask_key: text})
            return
        self.thinking = True
        self.status = "Working out what to do…"
        self.gen += 1
        gen, paths = self.gen, list(self.paths)
        self._draw()

        def run() -> None:
            try:
                op, params, why = file_ops.plan(text, paths)
            except Exception as error:
                log.exception("file plan")
                op, params, why = "", {}, f"something went wrong ({error})"
            AppHelper.callAfter(self._planned, gen, op, params, why)
        threading.Thread(target=run, daemon=True, name="file-plan").start()

    def _planned(self, gen: int, op: str, params: dict, why: str) -> None:
        if gen != self.gen:
            return
        self.thinking = False
        if not op:
            self.status, self.result = "", {"ok": False, "error": why}
            self.fresh = True
            if self.window is not None:
                self._draw()
            return
        self._start(op, params)

    def _start(self, op: str, params: dict, paths: list[Path] | None = None) -> None:
        if not self.paths or self.job is not None:
            return
        self.result = None
        self.fraction = None
        if self.field is not None:
            self.field.setStringValue_("")

        job = file_ops.Job(op, list(paths or self.paths), params)

        def step(text: str, done: int, total: int) -> None:
            AppHelper.callAfter(self._step, job, text, done, total)

        def finished(result: dict) -> None:
            AppHelper.callAfter(self._finished, job, result)
        self.job = job
        self.status = job.title + "…"
        file_ops.track(job)
        job.start(on_step=step, on_done=finished)
        self._draw()

    def _step(self, job, text: str, done: int = 0, total: int = 0) -> None:
        if job is not self.job or self.window is None:
            return
        self.status = f"{job.title} - {text}" if text and text != "starting" else job.title + "…"
        self.fraction = (done / total) if total and total > 1 else None
        label = getattr(self, "_status_label", None)
        if label is not None:
            label.setStringValue_(self.status)
        self._set_bar()

    def _finished(self, job, result: dict) -> None:
        mine = job is self.job
        if mine:
            self.job = None
        # Closed, an older job, or the panel now shows other files: say it in a notification, not under them.
        # (A merge may run on fewer files than the panel holds - the order sheet can take some out.)
        if self.window is None or not mine or not set(Path(p) for p in job.paths) <= set(self.paths):
            if not result.get("cancelled"):
                _notify("File Actions", file_ops.result_text(result))
            if self.window is not None and mine:
                self.status = ""
                self._draw()
            return
        self.result = result
        self.status = ""
        self.fresh = True
        self._draw()

    def _stop(self) -> None:
        if self.job is not None:
            self.job.cancel()

    def _open_outputs(self) -> None:
        outs = [p for p in (self.result or {}).get("outputs", []) if Path(p).exists()]
        for p in outs[:10]:
            AppKit.NSWorkspace.sharedWorkspace().openURL_(AppKit.NSURL.fileURLWithPath_(p))

    def _reveal(self) -> None:
        outs = [AppKit.NSURL.fileURLWithPath_(p) for p in (self.result or {}).get("outputs", []) if Path(p).exists()]
        if outs:
            AppKit.NSWorkspace.sharedWorkspace().activateFileViewerSelectingURLs_(outs)

    def _use_result(self) -> None:
        outs = [Path(p) for p in (self.result or {}).get("outputs", []) if Path(p).exists()]
        if outs:
            self.set_paths(outs)

    def _pick(self) -> None:
        panel = AppKit.NSOpenPanel.openPanel()
        panel.setCanChooseFiles_(True)
        panel.setCanChooseDirectories_(True)
        panel.setAllowsMultipleSelection_(True)
        panel.setPrompt_("Choose")
        AppKit.NSApp.activateIgnoringOtherApps_(True)
        if panel.runModal() == AppKit.NSModalResponseOK:
            self.set_paths([Path(str(u.path())) for u in panel.URLs()])

    # --- drawing -------------------------------------------------------------------------------------------------

    def _text(self, view, text: str, x: float, y: float, w: float, size: float = 13, weight=None, color=None,
              lines: int = 0, align=None) -> float:
        field = AppKit.NSTextField.wrappingLabelWithString_(text)
        field.setFont_(AppKit.NSFont.systemFontOfSize_weight_(size, weight) if weight is not None
                       else AppKit.NSFont.systemFontOfSize_(size))
        field.setTextColor_(color or AppKit.NSColor.labelColor())
        field.setMaximumNumberOfLines_(lines)
        if lines == 1:
            field.setLineBreakMode_(AppKit.NSLineBreakByTruncatingMiddle)
        field.setSelectable_(False)
        field.setPreferredMaxLayoutWidth_(w)
        if align is not None:
            field.setAlignment_(align)
        h = max(15.0, field.fittingSize().height)
        field.setFrame_(AppKit.NSMakeRect(x, y, w, h))
        view.addSubview_(field)
        return h

    def _chip(self, view, title: str, handler, symbol: str, group: str, enabled: bool = True, height: float = 28,
              accent: bool = False, pill: bool = False):
        chip = file_style.make_chip(title, symbol, group, handler, enabled, accent, height, pill)
        return chip

    def _group_label(self, view, group: str, y: float, dark: bool) -> None:
        title = GROUP_TITLES.get(group, group).upper()
        quiet = AppKit.NSColor.tertiaryLabelColor()
        attributes = {AppKit.NSFontAttributeName: AppKit.NSFont.systemFontOfSize_weight_(10, AppKit.NSFontWeightSemibold),
                      AppKit.NSKernAttributeName: 0.9, AppKit.NSForegroundColorAttributeName: quiet}
        text = AppKit.NSAttributedString.alloc().initWithString_attributes_(title, attributes)
        field = AppKit.NSTextField.labelWithAttributedString_(text)
        size = field.fittingSize()
        field.setFrame_(AppKit.NSMakeRect(PAD, y + 8, LABEL_W, size.height))
        if group == "Smart":
            self._gradient_text(view, title, PAD, y + 8, LABEL_W, size.height, dark)
        else:
            view.addSubview_(field)

    def _gradient_text(self, view, title: str, x: float, y: float, w: float, h: float, dark: bool) -> None:
        import Quartz
        host = _GradientLabel.alloc().initWithFrame_(AppKit.NSMakeRect(x, y, w, h))
        host.setWantsLayer_(True)
        gradient = Quartz.CAGradientLayer.layer()
        gradient.setFrame_(Quartz.CGRectMake(0, 0, w, h))
        purple, blue = file_style.group_rgb("Smart", dark), file_style.group_rgb("Convert to", dark)
        gradient.setColors_([file_style.cg_rgba(purple, 1.0), file_style.cg_rgba(blue, 1.0)])
        gradient.setStartPoint_(Quartz.CGPointMake(0, 0.5))
        gradient.setEndPoint_(Quartz.CGPointMake(1, 0.5))
        mask = Quartz.CATextLayer.layer()
        mask.setString_(title)
        mask.setFont_(AppKit.NSFont.systemFontOfSize_weight_(10, AppKit.NSFontWeightSemibold))
        mask.setFontSize_(10)
        mask.setForegroundColor_(file_style.cg_rgba((0, 0, 0), 1.0))
        mask.setContentsScale_(2.0)
        mask.setFrame_(Quartz.CGRectMake(0, 0, w, h))
        gradient.setMask_(mask)
        host.layer().addSublayer_(gradient)
        view.addSubview_(host)

    def _card(self, view, x: float, y: float, w: float, h: float, dark: bool, radius: float = 12.0):
        card = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(x, y, w, h))
        card.setWantsLayer_(True)
        layer = card.layer()
        layer.setCornerRadius_(radius)
        layer.setCornerCurve_("continuous")
        layer.setBackgroundColor_(file_style.cg_rgba((1, 1, 1) if dark else (0, 0, 0), 0.06 if dark else 0.045))
        layer.setBorderWidth_(0.5)
        layer.setBorderColor_(file_style.cg_rgba((1, 1, 1) if dark else (0, 0, 0), 0.10 if dark else 0.08))
        view.addSubview_(card)
        return card

    def build_view(self) -> tuple[AppKit.NSView, float]:
        """The card's contents for the current state, and how tall it is. Needs no window (the pictures use it)."""
        self._handlers.clear()
        self._status_label = None
        self._bar = None
        view = _FilePanelView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, 300))
        view.owner = self
        view.registerForDraggedTypes_([AppKit.NSPasteboardTypeFileURL])
        view.setWantsLayer_(True)
        dark = look.dark(self.glass if self.glass is not None else view) if not self.solid else self.dark
        if self.solid:
            view.layer().setBackgroundColor_(file_style.cg_rgba((0.13, 0.13, 0.15) if dark else (0.97, 0.97, 0.98), 1.0))
            view.layer().setCornerRadius_(16)
        y = 40.0
        inner = W - 2 * PAD
        busy = self.job is not None or self.thinking
        self.field = None

        if not self.paths:
            y += self._text(view, "File Actions", PAD, y, inner, 20, AppKit.NSFontWeightSemibold) + 6
            y += self._text(view, "Drop files here - or select them in Finder and press "
                            f"{_shortcut_text()}, or right-click them ▸ Quick Actions ▸ Mint File Actions.",
                            PAD, y, inner, 12.5, color=AppKit.NSColor.secondaryLabelColor()) + 16
            chip = self._chip(view, "Choose Files…", self._pick, "folder", "Files", height=32)
            chip.setFrameOrigin_((PAD, y))
            view.addSubview_(chip)
            y += 32 + PAD + 4
            return view, y

        # header: the file's icon (a stack for many), its name, what it is
        self._header(view, y, inner, dark)
        y += 62

        if file_ops.wheel_blocked(self.paths):                      # Settings ▸ File actions ▸ Works on says no
            card = self._card(view, PAD, y, inner, 104, dark)
            self._text(card, "Not on for these files", 16, 70, inner - 32, 14, AppKit.NSFontWeightSemibold)
            self._text(card, "File actions are switched off for this kind of file in Settings.", 16, 48, inner - 32, 12,
                       color=AppKit.NSColor.secondaryLabelColor())
            chip = self._chip(card, "Settings…", lambda: file_ops.open_settings("files"), "gearshape", "Files", height=28)
            chip.setFrameOrigin_((16, 10))
            card.addSubview_(chip)
            return view, y + 104 + PAD

        # the box: a rounded field with a sparkle, and Go
        box_h = 36.0
        go = self._chip(view, "Go", self._go, "", "Files", not busy, box_h, accent=True, pill=True)
        go_w = 62.0
        go.setFrame_(AppKit.NSMakeRect(PAD + inner - go_w, y, go_w, box_h))
        go.label_view.setFrameOrigin_(((go_w - go.label_view.frame().size.width) / 2, go.label_view.frame().origin.y))
        box = self._card(view, PAD, y, inner - go_w - 8, box_h, dark, radius=10)
        sparkle = AppKit.NSImageView.imageViewWithImage_(file_style.symbol(
            "sparkles", 14, AppKit.NSFontWeightMedium, file_style.group_rgb("Smart", dark), "Ask"))
        sparkle.setFrame_(AppKit.NSMakeRect(11, (box_h - 18) / 2, 18, 18))
        box.addSubview_(sparkle)
        field = AppKit.NSTextField.alloc().initWithFrame_(AppKit.NSMakeRect(36, (box_h - 20) / 2, inner - go_w - 8 - 46, 20))
        field.setFont_(AppKit.NSFont.systemFontOfSize_(13))
        field.setBordered_(False)
        field.setDrawsBackground_(False)
        field.setFocusRingType_(AppKit.NSFocusRingTypeNone)
        field.setPlaceholderString_(
            f"{self.asking.label.rstrip('…')}: {self.asking.ask}" if self.asking else
             "Say what to do: " + _example(self.paths))
        field.setTarget_(self.target)
        field.setAction_("go:")
        field.setDelegate_(self.target)
        field.setEnabled_(not busy)
        field.setAccessibilityLabel_("What to do with these files")
        box.addSubview_(field)
        view.addSubview_(go)
        self.field = field
        y += box_h + 14
        if self.asking is not None:
            hint = f"{self.asking.label.rstrip('…')} - type it and press Return (Esc to go back)."
            y += self._text(view, hint, PAD, y, inner, 11.5, color=AppKit.NSColor.secondaryLabelColor()) + 10

        # the actions, by group
        kinds = {file_ops.kind(p) for p in self.paths}
        ops = file_ops.ops_for(self.paths)
        formats = file_ops.formats_for(kinds, self.paths)
        for group in GROUPS:
            if group == "Convert to":
                items = [(label, (lambda f=fmt: self._start("convert", {"format": f})), "")
                         for fmt, label in formats]
            else:
                items = [(op.label, (lambda o=op: self._choose(o)), op.symbol) for op in ops if op.group == group]
            if not items:
                continue
            self._group_label(view, group, y, dark)
            chips = [self._chip(view, title, handler, symbol, group, not busy) for title, handler, symbol in items]
            y = file_style.chip_flow(view, chips, PAD + LABEL_W, y, PAD + inner) + 12

        # what is happening / what happened
        y += 2
        if busy:
            y = self._running(view, y, inner, dark)
        elif self.result is not None:
            y = self._result(view, y, inner, dark)
        return view, y + PAD - 2

    def _header(self, view, y: float, inner: float, dark: bool) -> None:
        workspace = AppKit.NSWorkspace.sharedWorkspace()
        if len(self.paths) == 1:
            icon = workspace.iconForFile_(str(self.paths[0]))
            self._icon(view, icon, PAD, y, 48)
        else:                                                      # a stack of the first few
            for n, path in enumerate(list(self.paths[:3])[::-1]):
                depth = min(len(self.paths), 3) - 1 - n
                self._icon(view, workspace.iconForFile_(str(path)), PAD + depth * 5, y + depth * -3 + 3, 42, tilt=depth * -3)
        name = self.paths[0].name if len(self.paths) == 1 else _headline(self.paths)
        text_x = PAD + 62
        h = self._text(view, name, text_x, y + 4, inner - 62, 15, AppKit.NSFontWeightSemibold, lines=1)
        self._text(view, " · ".join(x for x in (_subtitle(self.paths), self.note) if x), text_x, y + 6 + h, inner - 62, 12,
                   color=AppKit.NSColor.secondaryLabelColor(), lines=2)

    def _icon(self, view, image, x: float, y: float, side: float, tilt: float = 0.0) -> None:
        holder = AppKit.NSImageView.imageViewWithImage_(image)
        holder.setImageScaling_(AppKit.NSImageScaleProportionallyUpOrDown)
        holder.setFrame_(AppKit.NSMakeRect(x, y, side, side))
        if tilt:
            holder.setWantsLayer_(True)
            import Quartz
            holder.layer().setAffineTransform_(Quartz.CGAffineTransformMakeRotation(tilt * 3.14159 / 180))
        view.addSubview_(holder)

    def _running(self, view, y: float, inner: float, dark: bool) -> float:
        import Quartz
        stop_w = 0.0
        if self.job is not None:
            stop = self._chip(view, "Stop", self._stop, "stop.fill", "Files", height=24)
            stop.setFrameOrigin_((PAD + inner - stop.frame().size.width, y - 3))
            view.addSubview_(stop)
            stop_w = stop.frame().size.width + 10
        label = AppKit.NSTextField.labelWithString_(self.status or "Working…")
        label.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        label.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        label.setLineBreakMode_(AppKit.NSLineBreakByTruncatingMiddle)
        label.setFrame_(AppKit.NSMakeRect(PAD, y, inner - stop_w, 18))
        view.addSubview_(label)
        self._status_label = label
        track = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(PAD, y + 24, inner, 4))
        track.setWantsLayer_(True)
        track.layer().setCornerRadius_(2)
        track.layer().setMasksToBounds_(True)
        track.layer().setBackgroundColor_(file_style.cg_rgba((1, 1, 1) if dark else (0, 0, 0), 0.10 if dark else 0.08))
        accent = file_style._resolve(AppKit.NSColor.controlAccentColor(), dark)
        bar = Quartz.CALayer.layer()
        bar.setBackgroundColor_(file_style.cg_rgba(accent, 1.0))
        bar.setCornerRadius_(2)
        track.layer().addSublayer_(bar)
        view.addSubview_(track)
        self._bar = (bar, inner)
        self._set_bar()
        return y + 36

    def _set_bar(self) -> None:
        """Indeterminate (a short bar sliding across) until the job reports how far it is, then that far."""
        if self._bar is None:
            return
        import Quartz
        bar, width = self._bar
        bar.removeAllAnimations()
        if self.fraction is None:
            bar.setFrame_(Quartz.CGRectMake(0, 0, width * 0.3, 4))
            slide = Quartz.CABasicAnimation.animationWithKeyPath_("position.x")
            slide.setFromValue_(-width * 0.15)
            slide.setToValue_(width * 1.15)
            slide.setDuration_(1.3)
            slide.setRepeatCount_(1e9)
            slide.setTimingFunction_(Quartz.CAMediaTimingFunction.functionWithName_(Quartz.kCAMediaTimingFunctionEaseInEaseOut))
            bar.addAnimation_forKey_(slide, "slide")
        else:
            Quartz.CATransaction.begin()
            Quartz.CATransaction.setAnimationDuration_(0.25)
            bar.setFrame_(Quartz.CGRectMake(0, 0, max(6.0, width * max(0.0, min(1.0, self.fraction))), 4))
            Quartz.CATransaction.commit()

    def _result(self, view, y: float, inner: float, dark: bool) -> float:
        ok = bool(self.result.get("ok"))
        tint = (0.20, 0.78, 0.35) if ok else (1.0, 0.62, 0.04)
        text = file_ops.result_text(self.result)
        outs = self.result.get("outputs") or []
        pad = 14.0
        probe = AppKit.NSTextField.wrappingLabelWithString_(text)
        probe.setFont_(AppKit.NSFont.systemFontOfSize_(12.5))
        probe.setPreferredMaxLayoutWidth_(inner - 2 * pad - 30)
        th = max(18.0, probe.fittingSize().height)
        buttons = ok and bool(outs)
        height = pad * 2 + th + (36 if buttons else 0)
        card = self._card(view, PAD, y, inner, height, dark, radius=12)
        badge = AppKit.NSImageView.imageViewWithImage_(file_style.symbol(
            "checkmark.circle.fill" if ok else "exclamationmark.triangle.fill", 19, AppKit.NSFontWeightRegular,
            (1.0, 1.0, 1.0), "Done" if ok else "Problem", under=tint))
        badge.setFrame_(AppKit.NSMakeRect(pad, height - pad - 21, 22, 22))
        card.addSubview_(badge)
        self._text(card, text, pad + 32, height - pad - th - 1, inner - 2 * pad - 32, 12.5)
        if buttons:
            chips = [self._chip(card, "Open", self._open_outputs, "arrow.up.forward.app", "Convert to", height=26),
                     self._chip(card, "Show in Finder", self._reveal, "folder", "Files", height=26)]
            if all(Path(p).is_file() for p in outs):
                chips.append(self._chip(card, "Use the result", self._use_result, "arrow.turn.down.right", "Smart", height=26))
            x = pad + 32
            for chip in chips:
                chip.setFrameOrigin_((x, pad - 2))
                card.addSubview_(chip)
                x += chip.frame().size.width + 6
        if self.fresh:                                          # slides up and fades in, once
            self.fresh = False
            self._slide_in(card)
        return y + height + 2

    def _slide_in(self, card) -> None:
        import Quartz
        layer = card.layer()
        fade = Quartz.CABasicAnimation.animationWithKeyPath_("opacity")
        fade.setFromValue_(0.0)
        fade.setToValue_(1.0)
        rise = Quartz.CABasicAnimation.animationWithKeyPath_("transform.translation.y")
        rise.setFromValue_(8.0)
        rise.setToValue_(0.0)
        group = Quartz.CAAnimationGroup.animation()
        group.setAnimations_([fade, rise])
        group.setDuration_(0.2)
        group.setTimingFunction_(Quartz.CAMediaTimingFunction.functionWithName_(Quartz.kCAMediaTimingFunctionEaseOut))
        layer.addAnimation_forKey_(group, "arrive")

    def _draw(self, animate: bool = True) -> None:
        if self.window is None:
            return
        typed = str(self.field.stringValue()) if self.field is not None else ""
        view, height = self.build_view()
        if typed and self.field is not None and not str(self.field.stringValue()):
            self.field.setStringValue_(typed)            # a redraw (light/dark switch) keeps what was being typed
        self.drawn_dark = look.dark(self.glass)          # what this view was drawn for (see viewDidChangeEffectiveAppearance)
        for old in list(self.glass.subviews()):
            old.removeFromSuperview()
        content = AppKit.NSMakeRect(0, 0, W, height)
        view.setFrame_(content)
        self.glass.addSubview_(view)
        self.view = view
        frame = self.window.frame()
        top = frame.origin.y + frame.size.height
        new = self.window.frameRectForContentRect_(content)
        target = AppKit.NSMakeRect(frame.origin.x, top - new.size.height, W, new.size.height)
        visible = self.window.isVisible()
        self.window.setFrame_display_animate_(target, True, bool(animate and visible and abs(new.size.height - frame.size.height) > 1))
        if self.field is not None:
            self.window.makeFirstResponder_(self.field)


def _headline(paths: list[Path]) -> str:
    kinds = {file_ops.kind(p) for p in paths}
    if len(kinds) == 1:
        word = file_ops.NAMES[next(iter(kinds))]
        return f"{len(paths)} {word}s"
    return f"{len(paths)} files"


def _subtitle(paths: list[Path]) -> str:
    kinds = [file_ops.kind(p) for p in paths]
    total = 0
    for p in paths:
        try:
            total += p.stat().st_size if p.is_file() else 0
        except OSError:
            pass
    size = file_ops.human(total) if total else ""
    if len(paths) == 1:
        k = kinds[0]
        what = "PDF" if k == "pdf" else (paths[0].suffix.lstrip(".").upper() + " " + file_ops.NAMES[k]
                                          if paths[0].suffix and k not in ("folder",) else file_ops.NAMES[k].title())
        return " · ".join(x for x in (what, size) if x)
    return size


def _example(paths: list[Path]) -> str:
    kinds = {file_ops.kind(p) for p in paths}
    if kinds == {"pdf"}:
        return "first 3 pages, under 1 MB, to Word…"
    if kinds == {"image"}:
        return "under 500 KB, to PNG, 50%, remove background…"
    if kinds == {"video"}:
        return "smaller, first 30s, to GIF, to MP3…"
    if kinds == {"audio"}:
        return "to MP3, smaller, first 1 min…"
    if kinds <= {"document"}:
        return "to PDF, summarise, translate to Hindi…"
    return "zip them, to PDF…"


def _shortcut_text() -> str:
    try:
        from mint.core import hotkeys
        from mint.core import prefs
        keys = prefs.get("shortcuts") or {}
        return hotkeys.display(keys.get("files_all") or keys.get("files") or "") or "the File Actions shortcut"
    except Exception:
        return "the File Actions shortcut"


def _notify(title: str, text: str) -> None:
    def run() -> None:
        try:
            from mint.tools.everyday import notify
            notify(title, text)
        except Exception:
            log.debug("notify", exc_info=True)
    threading.Thread(target=run, daemon=True, name="file-notify").start()


panel = Panel()
