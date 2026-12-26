# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The wheel's progress ring and toast: where a click on a wedge ends up.

    (◔)  Making report.pdf smaller…        [Stop]        a ring that follows the job's steps
    (✓)  Converted to DOCX                                a green check morphs in
         Saved report.docx in Downloads
         [Open] [Show in Finder]                          fades after ~4 s, or when the pointer leaves it
    (!)  The file worker stopped unexpectedly             errors are orange, with the reason

    toast.follow(job, item, point)        main thread; starts the job and follows it at the pointer

Light and layer-backed; the ring's turning and the check's drawing are Core Animation. The 4 s fade is one delayed call.
"""

from __future__ import annotations

import logging
import math
from pathlib import Path

import AppKit
import objc
import Quartz
from PyObjCTools import AppHelper

from mint.tools import file_ops
from mint.ui import file_style, look

log = logging.getLogger("mint.ui.file_toast")

W = 330.0
PAD = 14.0
RING = 36.0
SHOW_FOR = 4.0
GREEN, ORANGE = (0.20, 0.78, 0.35), (1.0, 0.62, 0.04)


def sentences(result: dict) -> tuple[str, str]:
    """(the headline, the detail) of a finished job: "Converted to DOCX" / "Saved report.docx in Downloads"."""
    text = file_ops.result_text(result)
    if not result.get("ok"):
        return text, ""
    head, _, tail = text.partition(". Saved ")
    head = head.rstrip(".")
    if tail:
        return head, "Saved " + tail.rstrip(".")
    outs = result.get("outputs") or []
    if outs:
        name = Path(outs[0]).name if len(outs) == 1 else f"{len(outs)} files"
        return head, f"Saved {name}"
    return head, ""


class ToastView(AppKit.NSView):
    """The card: ring on the left, words, then buttons. States: "running", "done", "failed"."""

    def isFlipped(self):
        return True

    def acceptsFirstMouse_(self, event):
        return True

    def updateTrackingAreas(self):
        objc.super(ToastView, self).updateTrackingAreas()
        for area in list(self.trackingAreas()):
            self.removeTrackingArea_(area)
        self.addTrackingArea_(AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(), AppKit.NSTrackingMouseEnteredAndExited | AppKit.NSTrackingActiveAlways
            | AppKit.NSTrackingInVisibleRect, self, None))

    def mouseEntered_(self, event):
        owner = getattr(self, "owner", None)
        if owner is not None:
            owner.hover(True)

    def mouseExited_(self, event):
        owner = getattr(self, "owner", None)
        if owner is not None:
            owner.hover(False)

    @objc.python_method
    def configure(self, state: str, title: str, detail: str = "", fraction: float | None = None, group: str = "Files",
                  solid: bool = False, dark=None, on_stop=None, on_open=None, on_reveal=None, symbol: str = ""):
        self.state, self.title, self.detail, self.fraction = state, title, detail, fraction
        self.group, self.solid, self.on_stop, self.on_open, self.on_reveal = group, solid, on_stop, on_open, on_reveal
        self.symbol = symbol
        self.dark = look.dark(self) if dark is None else dark
        self.fixed_dark = dark is not None
        self.setWantsLayer_(True)
        self.rebuild()
        return self

    def viewDidChangeEffectiveAppearance(self):
        if getattr(self, "state", None) and not getattr(self, "fixed_dark", False):
            dark = look.dark(self)
            if dark == getattr(self, "dark", None):
                return                                    # (fired without a light/dark change: nothing to redraw)
            self.dark = dark
            self.rebuild()

    def rebuild(self) -> None:
        for view in list(self.subviews()):
            view.removeFromSuperview()
        self.layer().setSublayers_(None)
        dark, W_ = self.dark, W
        ink = file_style.label_rgb(dark)
        quiet = file_style.label_rgb(dark, secondary=True)
        tint = GREEN if self.state == "done" else ORANGE if self.state == "failed" else file_style.group_rgb(self.group, dark)
        # text first, to know how tall the card is
        right = W_ - PAD - (58 if self.state == "running" else 0)
        text_x = PAD + RING + 12
        title = AppKit.NSTextField.wrappingLabelWithString_(self.title)
        title.setFont_(AppKit.NSFont.systemFontOfSize_weight_(13, AppKit.NSFontWeightSemibold))
        title.setTextColor_(AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*ink, 1.0))
        title.setSelectable_(False)
        title.setMaximumNumberOfLines_(3 if self.state != "running" else 1)
        title.setLineBreakMode_(AppKit.NSLineBreakByTruncatingMiddle if self.state == "running"
                                else AppKit.NSLineBreakByWordWrapping)
        title.setPreferredMaxLayoutWidth_(right - text_x)
        title.cell().setTruncatesLastVisibleLine_(True)     # what doesn't fit ends in …
        th = max(17.0, title.fittingSize().height)
        detail = None
        dh = 0.0
        if self.detail:
            detail = AppKit.NSTextField.wrappingLabelWithString_(self.detail)
            detail.setFont_(AppKit.NSFont.systemFontOfSize_(11.5))
            detail.setTextColor_(AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*quiet, 1.0))
            detail.setSelectable_(False)
            detail.setMaximumNumberOfLines_(2)
            detail.setLineBreakMode_(AppKit.NSLineBreakByTruncatingMiddle if self.state == "running"
                                     else AppKit.NSLineBreakByWordWrapping)
            detail.setPreferredMaxLayoutWidth_(right - text_x)
            detail.cell().setTruncatesLastVisibleLine_(True)     # what doesn't fit ends in …
            dh = max(15.0, detail.fittingSize().height)
        body = th + (dh + 2 if detail is not None else 0)
        buttons = self.state == "done" and (self.on_open is not None or self.on_reveal is not None)
        height = PAD * 2 + max(RING, body) + (34 if buttons else 0)
        self.setFrameSize_(AppKit.NSMakeSize(W_, height))
        top = PAD + max(0.0, (RING - body) / 2)
        title.setFrame_(AppKit.NSMakeRect(text_x, top, right - text_x, th))
        self.addSubview_(title)
        if detail is not None:
            detail.setFrame_(AppKit.NSMakeRect(text_x, top + th + 2, right - text_x, dh))
            self.addSubview_(detail)
        if self.state == "running" and self.on_stop is not None:
            stop = file_style.make_chip("Stop", "", "Files", self.on_stop, height=24)
            stop.setFrameOrigin_((W_ - PAD - stop.frame().size.width, (height - 24) / 2))
            self.addSubview_(stop)
        if buttons:
            chips = []
            if self.on_open is not None:
                chips.append(file_style.make_chip("Open", "arrow.up.forward.app", "Convert to", self.on_open, height=26))
            if self.on_reveal is not None:
                chips.append(file_style.make_chip("Show in Finder", "folder", "Files", self.on_reveal, height=26))
            file_style.chip_flow(self, chips, text_x, height - PAD - 26 + 4 - 2, W_ - PAD)
        # card: a solid colour in the pictures (the blur only exists on screen), a hairline either way
        layer = self.layer()
        layer.setCornerRadius_(16)
        layer.setCornerCurve_("continuous")
        if self.solid:
            layer.setBackgroundColor_(file_style.cg_rgba((0.13, 0.13, 0.15) if dark else (0.98, 0.98, 0.99), 0.96))
        layer.setBorderWidth_(0.75)
        layer.setBorderColor_(file_style.cg_rgba((1, 1, 1) if dark else (0, 0, 0), 0.14 if dark else 0.1))
        self._ring(tint, dark, top_y=PAD + max(0.0, (body - RING) / 2) if body > RING else PAD)

    @objc.python_method
    def _ring(self, tint: tuple, dark: bool, top_y: float) -> None:
        """The progress ring (a track, an arc that fills with the job), or the check / exclamation mark that replaces it."""
        host = self.layer()
        cx, cy = PAD + RING / 2, top_y + RING / 2                      # (a flipped view's layers are y-down too)
        full = Quartz.CGRectMake(0, 0, self.frame().size.width, self.frame().size.height)
        track = Quartz.CAShapeLayer.layer()
        track.setFrame_(full)
        track.setPath_(Quartz.CGPathCreateWithEllipseInRect(Quartz.CGRectMake(cx - 15, cy - 15, 30, 30), None))
        running = self.state == "running"
        track.setFillColor_(None if running else file_style.cg_rgba(tint, 0.14))
        track.setStrokeColor_(file_style.cg_rgba((1, 1, 1) if dark else (0, 0, 0), 0.12) if running
                              else file_style.cg_rgba(tint, 0.5))
        track.setLineWidth_(3.0 if running else 1.5)
        host.addSublayer_(track)
        if running:
            arc = Quartz.CAShapeLayer.layer()
            arc.setBounds_(Quartz.CGRectMake(0, 0, 40, 40))
            arc.setPosition_(Quartz.CGPointMake(cx, cy))
            path = Quartz.CGPathCreateMutable()                       # from 12 o'clock, a full turn clockwise
            Quartz.CGPathAddArc(path, None, 20, 20, 15, -math.pi / 2, 3 * math.pi / 2, False)
            arc.setPath_(path)
            arc.setFillColor_(None)
            arc.setStrokeColor_(file_style.cg_rgba(tint, 1.0))
            arc.setLineWidth_(3.0)
            arc.setLineCap_(Quartz.kCALineCapRound)
            self.arc = arc
            if self.fraction is None:                                  # unknown length: a quarter turning round
                arc.setStrokeEnd_(0.27)
                spin = Quartz.CABasicAnimation.animationWithKeyPath_("transform.rotation.z")
                spin.setFromValue_(0.0)
                spin.setToValue_(2 * math.pi)
                spin.setDuration_(1.0)
                spin.setRepeatCount_(1e9)
                arc.addAnimation_forKey_(spin, "spin")
            else:
                arc.setStrokeEnd_(max(0.03, min(1.0, self.fraction)))
            host.addSublayer_(arc)
            return
        name = "checkmark" if self.state == "done" else "exclamationmark"
        mark = Quartz.CALayer.layer()
        mark.setFrame_(Quartz.CGRectMake(cx - 15, cy - 15, 30, 30))
        mark.setContents_(file_style.cg_image(file_style.symbol(name, 16, AppKit.NSFontWeightBold, tint), 2.0))
        mark.setContentsGravity_(Quartz.kCAGravityCenter)
        mark.setContentsScale_(2.0)
        host.addSublayer_(mark)
        if self.animate_in:
            pop = Quartz.CASpringAnimation.animationWithKeyPath_("transform.scale")
            pop.setFromValue_(0.4)
            pop.setToValue_(1.0)
            pop.setMass_(1.0)
            pop.setStiffness_(300)
            pop.setDamping_(15)
            pop.setDuration_(pop.settlingDuration())
            mark.addAnimation_forKey_(pop, "pop")
            track.addAnimation_forKey_(pop, "pop")

    animate_in = False


class Toast:
    def __init__(self) -> None:
        self.window = None
        self.view = None
        self.job = None
        self.item = None
        self.point = None
        self.result = None
        self.hovering = False
        self.token = 0

    # --- following a job ------------------------------------------------------------------------------------------------

    def follow(self, job, item, point) -> None:
        """Start the job and show its progress at the pointer."""
        self.dismiss(animated=False)
        self.job, self.item, self.point, self.result = job, item, point, None
        self.token += 1
        self._show("running", job.title + "…", "", None)
        file_ops.track(job)
        job.start(on_step=lambda text, done, total: AppHelper.callAfter(self._step, job, text, done, total),
                  on_done=lambda result: AppHelper.callAfter(self._finished, job, result))

    def _step(self, job, text: str, done: int, total: int) -> None:
        if job is not self.job or self.view is None or self.result is not None:
            return
        fraction = (done / total) if total and total > 1 else None
        step = "" if text in ("", "starting") else text
        self._show("running", job.title + "…", step, fraction, keep=True)

    def _finished(self, job, result: dict) -> None:
        if job is not self.job:                      # an earlier job that a newer one replaced: say it in a notification
            if not result.get("cancelled"):
                _notify("File Actions", file_ops.result_text(result))
            return
        self.result = result
        if result.get("cancelled"):
            self.dismiss()
            return
        ok = bool(result.get("ok"))
        head, detail = sentences(result)
        self._show("done" if ok else "failed", head, detail, 1.0 if ok else None)
        self.token += 1
        token = self.token
        AppHelper.callLater(SHOW_FOR if ok else 9.0, lambda: self._maybe_fade(token))

    def _maybe_fade(self, token: int) -> None:
        if token == self.token and self.window is not None and not self.hovering:
            self.dismiss()

    def hover(self, inside: bool) -> None:
        self.hovering = inside
        if not inside and self.result is not None:
            self.token += 1
            token = self.token
            AppHelper.callLater(0.7, lambda: self._maybe_fade(token))

    # --- the window ----------------------------------------------------------------------------------------------------

    def _outputs(self) -> list[Path]:
        return [Path(p) for p in (self.result or {}).get("outputs", []) if Path(p).exists()]

    def _open(self) -> None:
        for p in self._outputs()[:10]:
            AppKit.NSWorkspace.sharedWorkspace().openURL_(AppKit.NSURL.fileURLWithPath_(str(p)))
        self.dismiss()

    def _reveal(self) -> None:
        urls = [AppKit.NSURL.fileURLWithPath_(str(p)) for p in self._outputs()]
        if urls:
            AppKit.NSWorkspace.sharedWorkspace().activateFileViewerSelectingURLs_(urls)
        self.dismiss()

    def _stop(self) -> None:
        if self.job is not None:
            self.job.cancel()

    def _show(self, state: str, title: str, detail: str, fraction, keep: bool = False) -> None:
        had = self.window is not None
        view = ToastView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, 64))
        view.owner = self
        view.animate_in = state in ("done", "failed")
        outs = self._outputs() if state == "done" else []
        view.configure(state, title, detail, fraction, self.item.group if self.item else "Files",
                       on_stop=self._stop if state == "running" else None,
                       on_open=self._open if outs else None, on_reveal=self._reveal if outs else None)
        height = view.frame().size.height
        if self.window is None:
            panel = AppKit.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
                AppKit.NSMakeRect(0, 0, W, height), AppKit.NSWindowStyleMaskBorderless
                | AppKit.NSWindowStyleMaskNonactivatingPanel, AppKit.NSBackingStoreBuffered, False)
            panel.setOpaque_(False)
            panel.setBackgroundColor_(AppKit.NSColor.clearColor())
            panel.setHasShadow_(True)
            panel.setLevel_(AppKit.NSPopUpMenuWindowLevel)
            panel.setReleasedWhenClosed_(False)
            panel.setHidesOnDeactivate_(False)
            panel.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                                         | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
                                         | AppKit.NSWindowCollectionBehaviorIgnoresCycle)
            self.window = panel
        frame = self._frame(height)
        self.window.setFrame_display_(frame, True)
        glass = look.glass(AppKit.NSMakeRect(0, 0, W, height), 16, AppKit.NSVisualEffectMaterialHUDWindow
                           if look.dark(view) else AppKit.NSVisualEffectMaterialPopover)
        glass.addSubview_(view)
        self.window.setContentView_(glass)
        self.view = view
        if not had:
            self.window.setAlphaValue_(0.0)
            try:
                from mint.ui import sharing
                sharing.dress(self.window)          # fades in from alpha 0: no occlusion note to dress it
            except Exception:
                pass
            self.window.orderFrontRegardless()
            AppKit.NSAnimationContext.beginGrouping()
            AppKit.NSAnimationContext.currentContext().setDuration_(0.18)
            self.window.animator().setAlphaValue_(1.0)
            AppKit.NSAnimationContext.endGrouping()
        else:
            self.window.orderFrontRegardless()

    def _frame(self, height: float):
        """Under-right of the pointer: the ring sits at the pointer. Kept on screen."""
        p = self.point or AppKit.NSEvent.mouseLocation()
        screen = next((s for s in AppKit.NSScreen.screens() if AppKit.NSPointInRect(p, s.frame())),
                      AppKit.NSScreen.mainScreen()).visibleFrame()
        x = min(max(p.x - PAD - RING / 2, screen.origin.x + 10), screen.origin.x + screen.size.width - W - 10)
        top = min(max(p.y + PAD + RING / 2, screen.origin.y + height + 10), screen.origin.y + screen.size.height - 10)
        return AppKit.NSMakeRect(x, top - height, W, height)

    def dismiss(self, animated: bool = True) -> None:
        window, self.window, self.view = self.window, None, None
        self.token += 1
        if window is None:
            return
        if not animated:
            window.orderOut_(None)
            return

        def finish() -> None:
            window.orderOut_(None)
        AppKit.NSAnimationContext.beginGrouping()
        context = AppKit.NSAnimationContext.currentContext()
        context.setDuration_(0.25)
        context.setCompletionHandler_(finish)
        window.animator().setAlphaValue_(0.0)
        AppKit.NSAnimationContext.endGrouping()


def _notify(title: str, text: str) -> None:
    def run() -> None:
        try:
            from mint.tools.everyday import notify
            notify(title, text)
        except Exception:
            log.debug("notify", exc_info=True)
    import threading
    threading.Thread(target=run, daemon=True, name="file-toast-notify").start()


toast = Toast()
