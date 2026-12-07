# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Live dictation text: a small dark capsule hangs under the notch (or near the orb on a Mac without one) while you
dictate and shows the words as they are heard, Handy style. Hold fn or hands-free, the same capsule:

    [level bars]  Listening                          [x]
                  ...the last words you said, one or two lines,
                  older words fading out on the left

A tiny status line (10-11 pt, secondary) never shares a line with anything: the words sit under it in 13.5 pt. The
capsule's width follows the text up to MAX_W (then the text scrolls: only the newest words are shown), its height
follows the number of lines, both animated by Core Animation. "Writing..." while the text is written down, then a
check ("Done"); a failure shows its reason in orange. Nothing runs while it is hidden: no timers, no display link -
the level bars move only when the dictation hands them a level.

    skip()                      live text is off / not available for this dictation (the island's own scene shows it)
    show(hands_free=False)      the dictation started
    update(text, level)         text: words heard so far (None = keep what is shown), level: 0..1 mic loudness
    working()                   the key was let go / the tap came, the final text is being written
    done(final, pasted)         the final text was typed
    failed(reason)              it failed: the reason, in orange
    cancel()                    thrown away / nothing heard

Display only. Non-activating, click-through (except the x, a window of its own), out of screenshots like the other Mint
overlays. Every call may come from any thread; all window work is hopped to the main thread with AppHelper.callAfter.
"""

from __future__ import annotations

import contextlib
import logging
import threading

import AppKit
import Quartz
from PyObjCTools import AppHelper

log = logging.getLogger("mint.voice.dictation_live")

W = 460.0                  # the panel (the capsule is centred in it and never wider than MAX_W)
H_MAX = 84.0
MIN_W, MAX_W = 150.0, 400.0
TOP_GAP = 8.0              # under the notch
PAD_L, BARS_W, GAP = 14.0, 21.0, 10.0
TEXT_X = PAD_L + BARS_W + GAP             # the text column starts here
X_SIZE, X_PAD = 22.0, 10.0
RIGHT = 8.0 + X_SIZE + X_PAD              # what the x takes at the right end: the text never goes under it
COL_MAX = MAX_W - TEXT_X - RIGHT          # widest the words get before they scroll
H_EMPTY = 32.0
PAD_T, PAD_B, STATUS_H, ROW_H, ROW_GAP = 8.0, 9.0, 13.0, 17.0, 3.0
BARS = (0.55, 0.9, 0.7, 1.0)              # the level bars' relative heights
SURFACE = (0.075, 0.078, 0.09)
MINT = (0.36, 0.91, 0.69)
ORANGE = (1.0, 0.65, 0.3)
STATUS_SIZE, WORDS_SIZE = 10.5, 13.5
LISTENING = "Listening"
WRITING = "Writing…"
DONE = "Done"
NOT_TYPED = "Not typed - say \"paste my last dictation\""
COPIED = "Copied - paste with ⌘V"
SHOW_SECONDS = 0.9         # how long "Done" stays
ERROR_SECONDS = 3.5        # how long the reason a dictation failed stays ("Didn't hear anything")
FADE = 52.0                # the soft edge on the left, for the older words


def tail_rows(text: str, width: float, measure, lines: int = 2) -> tuple[list[str], bool]:
    """The last `lines` lines of `text` word-wrapped to `width` (measure(str) -> pixel width), and whether older words
    were dropped. Pure: no window."""
    out: list[str] = []
    cur = ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if cur and measure(trial) > width:
            out.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        out.append(cur)
    return out[-lines:], len(out) > lines


def tail_lines(text: str, width: float, measure, lines: int = 2) -> str:
    """The last `lines` lines of `text` word-wrapped to `width`, joined by a space ("" for no words). Pure."""
    return " ".join(tail_rows(text, width, measure, lines)[0])


def status_text(mode: str, hands_free: bool, key: str = "fn", pasted: bool = True) -> str:
    """The tiny status line for a state. Pure."""
    if mode == "writing":
        return WRITING
    if mode == "done":
        return DONE if pasted else NOT_TYPED
    if hands_free:
        return f"Hands-free · tap {key} to paste"
    return LISTENING


def capsule_size(status_w: float, row_widths: list[float], right: float = RIGHT) -> tuple[float, float]:
    """(width, height) of the capsule for the measured status line and word rows; `right` is what the end of the line
    keeps free (the ✕ while it can be clicked). Pure."""
    rows = len(row_widths)
    col = min(MAX_W - TEXT_X - right, max([status_w] + row_widths) + 8)
    width = max(MIN_W, min(MAX_W, TEXT_X + col + right))
    height = H_EMPTY if not rows else PAD_T + STATUS_H + ROW_GAP + rows * ROW_H + PAD_B
    return width, height


class MintDictLiveTarget(AppKit.NSObject):
    def cancel_(self, sender):
        try:
            from mint.voice import dictation
            dictation.cancel()
        except Exception:
            log.debug("live dictation cancel", exc_info=True)


class MintDictLiveX(AppKit.NSButton):
    def acceptsFirstMouse_(self, event):
        return True                                        # the click that cancels is the first one: no activation


class MintDictLiveXPanel(AppKit.NSPanel):
    def canBecomeKeyWindow(self):
        return False

    def canBecomeMainWindow(self):
        return False


class MintDictLiveSheet(AppKit.NSView):
    def isFlipped(self):
        return True                                        # the capsule's insides are laid out from the top


class _View:
    def __init__(self) -> None:
        self.generation = 0
        self.panel = None
        self.pill = None           # the capsule (clips and animates its size)
        self.content = None        # a top-left anchored sheet inside it: status, words, bars
        self.meter = None
        self.bars: list = []
        self.glyph = None          # the check (done) / the warning mark (failed), in place of the bars
        self.hint = None           # the status line
        self.rows: list = []       # the word lines
        self.mask = None
        self.text = ""
        self.mode = ""             # listening | handsfree | writing | done | failed
        self.pasted = True
        self.note = ""
        self.reason = ""
        self.level = 0.0
        self.visible = False
        self.handled = False       # the live view owns this dictation: the island's own scene stays out of it
        self.xpanel = None
        self.x_rect = None
        self.monitors: list = []
        self.target = None
        self.size = (MIN_W, H_EMPTY)

    # --- building -----------------------------------------------------------------------------------

    def _label(self, size: float, weight, alpha: float = 1.0, rgb=(1, 1, 1)):
        field = AppKit.NSTextField.labelWithString_("")
        field.setFont_(AppKit.NSFont.systemFontOfSize_weight_(size, weight))
        field.setTextColor_(AppKit.NSColor.colorWithRed_green_blue_alpha_(rgb[0], rgb[1], rgb[2], alpha))
        field.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
        field.setWantsLayer_(True)
        field.setBordered_(False)
        field.setDrawsBackground_(False)
        return field

    def _build(self) -> None:
        panel = AppKit.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            AppKit.NSMakeRect(0, 0, W, H_MAX),
            AppKit.NSWindowStyleMaskBorderless | AppKit.NSWindowStyleMaskNonactivatingPanel,
            AppKit.NSBackingStoreBuffered, False)
        panel.setOpaque_(False)
        panel.setBackgroundColor_(AppKit.NSColor.clearColor())
        panel.setHasShadow_(False)
        panel.setLevel_(AppKit.NSStatusWindowLevel + 1)
        panel.setHidesOnDeactivate_(False)
        panel.setReleasedWhenClosed_(False)
        panel.setIgnoresMouseEvents_(True)                      # click-through
        panel.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                                     | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
                                     | AppKit.NSWindowCollectionBehaviorStationary)
        panel.setAppearance_(AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameDarkAqua))
        try:
            from mint.ui.effects import SHARING
            panel.setSharingType_(SHARING)                      # out of screenshots, like the island
        except Exception:
            panel.setSharingType_(AppKit.NSWindowSharingNone)
        root = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, H_MAX))
        root.setWantsLayer_(True)
        panel.setContentView_(root)

        pill = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect((W - MIN_W) / 2, H_MAX - TOP_GAP - H_EMPTY,
                                                                      MIN_W, H_EMPTY))
        pill.setWantsLayer_(True)
        layer = pill.layer()
        layer.setBackgroundColor_(_cg(SURFACE))
        layer.setCornerRadius_(H_EMPTY / 2)
        layer.setBorderColor_(_cg((1, 1, 1), 0.10))
        layer.setBorderWidth_(0.5)
        layer.setMasksToBounds_(True)
        root.addSubview_(pill)

        content = MintDictLiveSheet.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, H_MAX))
        content.setWantsLayer_(True)
        pill.addSubview_(content)

        meter = MintDictLiveSheet.alloc().initWithFrame_(AppKit.NSMakeRect(PAD_L, 8, BARS_W, 16))
        meter.setWantsLayer_(True)
        for i in range(len(BARS)):
            bar = Quartz.CALayer.layer()
            bar.setBackgroundColor_(_cg(MINT))
            bar.setCornerRadius_(1.5)
            bar.setBounds_(Quartz.CGRectMake(0, 0, 3, 3))
            bar.setPosition_(Quartz.CGPointMake(1.5 + i * 6, 8))
            meter.layer().addSublayer_(bar)
            self.bars.append(bar)
        content.addSubview_(meter)

        glyph = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(PAD_L, 8, 16, 16))
        glyph.setHidden_(True)
        content.addSubview_(glyph)

        hint = self._label(STATUS_SIZE, AppKit.NSFontWeightMedium, 0.55)
        content.addSubview_(hint)
        for _ in range(2):
            row = self._label(WORDS_SIZE, AppKit.NSFontWeightMedium)
            row.setLineBreakMode_(AppKit.NSLineBreakByTruncatingHead)
            row.setHidden_(True)
            content.addSubview_(row)
            self.rows.append(row)
        self.panel, self.pill, self.content, self.meter, self.glyph, self.hint = panel, pill, content, meter, glyph, hint
        self._build_x()

    def _build_x(self) -> None:
        """A ✕ in a window of its own, just its own size: the pill's window ignores the mouse everywhere, so a click
        anywhere else on the screen is never caught. Non-activating, never key."""
        xpanel = MintDictLiveXPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            AppKit.NSMakeRect(0, 0, 24, 24),
            AppKit.NSWindowStyleMaskBorderless | AppKit.NSWindowStyleMaskNonactivatingPanel,
            AppKit.NSBackingStoreBuffered, False)
        xpanel.setOpaque_(False)
        xpanel.setBackgroundColor_(AppKit.NSColor.clearColor())
        xpanel.setHasShadow_(False)
        xpanel.setLevel_(AppKit.NSStatusWindowLevel + 2)
        xpanel.setHidesOnDeactivate_(False)
        xpanel.setReleasedWhenClosed_(False)
        xpanel.setCollectionBehavior_(self.panel.collectionBehavior())
        xpanel.setSharingType_(self.panel.sharingType())
        self.target = MintDictLiveTarget.alloc().init()
        button = MintDictLiveX.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 24, 24))
        button.setBordered_(False)
        button.setWantsLayer_(True)
        button.layer().setCornerRadius_(12)
        button.layer().setBackgroundColor_(_cg((1, 1, 1), 0.10))
        symbol = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_("xmark", "Throw it away")
        try:
            symbol = symbol.imageWithSymbolConfiguration_(
                AppKit.NSImageSymbolConfiguration.configurationWithPointSize_weight_scale_(
                    9, AppKit.NSFontWeightBold, AppKit.NSImageSymbolScaleSmall))
        except Exception:
            pass
        button.setImage_(symbol)
        button.setContentTintColor_(AppKit.NSColor.colorWithWhite_alpha_(1.0, 0.7))
        button.setToolTip_("Throw it away (Esc)")
        button.setTarget_(self.target)
        button.setAction_("cancel:")
        xpanel.setContentView_(button)
        self.xpanel = xpanel
        self.xbutton = button

    def x_frame(self, size=None):
        """The ✕'s rectangle in panel coordinates (bottom-left origin): the capsule's right end, vertically centred."""
        width, height = size or self.size
        left = (W - width) / 2 + width - X_PAD - X_SIZE
        top = H_MAX - TOP_GAP
        return (left, top - height / 2 - 12, 24.0, 24.0)

    def _place_x(self, animated: bool) -> None:
        if self.xpanel is None:
            return
        origin = self.panel.frame().origin
        x, y, w, h = self.x_frame()
        rect = AppKit.NSMakeRect(origin.x + x - 1, origin.y + y, w, h)
        if animated:
            self.xpanel.animator().setFrame_display_(rect, True)
        else:
            self.xpanel.setFrame_display_(rect, True)

    # --- Esc (watched, never swallowed) -------------------------------------------------------------

    def _watch_esc(self) -> None:
        if self.monitors:
            return

        def seen(event):
            try:
                if event.keyCode() == 53 and self.visible:
                    from mint.voice import dictation
                    dictation.cancel()
            except Exception:
                pass

        def local(event):
            seen(event)
            return event
        mask = AppKit.NSEventMaskKeyDown
        try:
            self.monitors = [AppKit.NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(mask, seen),
                             AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(mask, local)]
        except Exception:
            log.debug("no Esc monitor", exc_info=True)

    def _unwatch_esc(self) -> None:
        for monitor in self.monitors:
            try:
                AppKit.NSEvent.removeMonitor_(monitor)
            except Exception:
                pass
        self.monitors = []

    # --- placing ------------------------------------------------------------------------------------

    def _top_left(self) -> tuple[float, float]:
        """(x of the panel's left edge, y of its top edge): centred under the notch, or near the orb / top middle."""
        try:
            from mint.ui import notch
            if notch.enabled() and getattr(notch.notch, "top", None):
                n = notch.notch
                return n.cx - W / 2, n.top - getattr(n, "nh", 32) + 2
            screen, cx, top, _, nh, real = notch.geometry()
            return cx - W / 2, top - (nh if real else 0) - (0 if real else 8)
        except Exception:
            screen = AppKit.NSScreen.mainScreen().visibleFrame()
            return (screen.origin.x + screen.size.width / 2 - W / 2,
                    screen.origin.y + screen.size.height - 8)

    def _key_name(self) -> str:
        try:
            from mint.core import hotkeys
            from mint.core import prefs
            key = str((prefs.get("shortcuts") or {}).get("dictate") or "fn")
            return "fn" if key == "fn" else str(hotkeys.display(key) or "the key")
        except Exception:
            return "fn"

    # --- main-thread work ---------------------------------------------------------------------------

    def _begin(self, hands_free: bool) -> None:
        """Everything for a fresh dictation, no window ordered yet (the offscreen pictures start here too)."""
        if self.panel is None:
            self._build()
        self.text, self.reason, self.level, self.pasted, self.note = "", "", 0.0, True, ""
        self.mode = "handsfree" if hands_free else "listening"
        self.hint.setTextColor_(AppKit.NSColor.colorWithWhite_alpha_(1.0, 0.55))
        self._layout(animated=False)

    def _show(self, generation: int, hands_free: bool = False) -> None:
        if generation != self.generation:
            return
        self._begin(hands_free)
        x, top = self._top_left()
        self.panel.setFrame_display_(AppKit.NSMakeRect(x, top - H_MAX, W, H_MAX), False)
        self._place_x(False)
        self.panel.setAlphaValue_(1.0)
        self.panel.orderFrontRegardless()
        self.visible = True
        self.xpanel.setAlphaValue_(1.0)
        self.xpanel.orderFrontRegardless()
        self._watch_esc()

    def _measure(self, text: str, size: float = WORDS_SIZE) -> float:
        font = self.rows[0].font() if size == WORDS_SIZE else self.hint.font()      # (the status font is set before)
        return AppKit.NSString.stringWithString_(text).sizeWithAttributes_({AppKit.NSFontAttributeName: font}).width

    def _status(self) -> tuple[str, tuple, float]:
        """(text, colour, alpha) of the status line."""
        if self.mode == "failed":
            return self.reason or "Didn't work", ORANGE, 1.0
        if self.mode == "done" and not self.pasted:
            return (COPIED if self.note == "copied" else NOT_TYPED), ORANGE, 1.0
        return status_text(self.mode, self.mode == "handsfree", self._key_name(), self.pasted), (1, 1, 1), 0.55

    def _move(self, view, x: float, y: float, w: float, h: float, animated: bool) -> None:
        rect = AppKit.NSMakeRect(x, y, w, h)
        if animated:
            view.animator().setFrame_(rect)
        else:
            view.setFrame_(rect)

    def _layout(self, animated: bool) -> None:
        """Put every part where the current state says (the capsule's size follows the words)."""
        status, rgb, alpha = self._status()
        failed = self.mode == "failed"
        shown, dropped = ([], False) if failed else tail_rows(self.text, COL_MAX, self._measure)
        self.hint.setFont_(AppKit.NSFont.systemFontOfSize_weight_(11 if failed else STATUS_SIZE, AppKit.NSFontWeightMedium))
        right = RIGHT if self.mode in ("listening", "handsfree") else PAD_L          # (no ✕ once it is on its way)
        width, height = capsule_size(self._measure(status, STATUS_SIZE), [self._measure(r) for r in shown], right)
        self.size = (width, height)
        col = width - TEXT_X - right
        frame = AppKit.NSMakeRect((W - width) / 2, H_MAX - TOP_GAP - height, width, height)

        self.hint.setStringValue_(status)
        self.hint.setTextColor_(AppKit.NSColor.colorWithRed_green_blue_alpha_(rgb[0], rgb[1], rgb[2], alpha))
        status_y = (height - STATUS_H) / 2 if not shown else PAD_T
        for i, row in enumerate(self.rows):
            row.setHidden_(i >= len(shown))
            if i < len(shown):
                row.setStringValue_(shown[i])
                self._move(row, TEXT_X, PAD_T + STATUS_H + ROW_GAP + i * ROW_H, col, ROW_H, animated and not row.isHidden())
        self._fade_older(dropped, col)
        self.glyph.setHidden_(self.mode not in ("done", "failed"))
        self.meter.setHidden_(self.mode in ("done", "failed"))
        if self.mode in ("done", "failed"):
            name, colour = (("checkmark", MINT) if self.mode == "done" and self.pasted else
                            ("exclamationmark.circle", ORANGE))
            image = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, "")
            try:
                image = image.imageWithSymbolConfiguration_(
                    AppKit.NSImageSymbolConfiguration.configurationWithPointSize_weight_scale_(
                        12, AppKit.NSFontWeightBold, AppKit.NSImageSymbolScaleMedium))
            except Exception:
                pass
            self.glyph.setImage_(image)
            self.glyph.setContentTintColor_(AppKit.NSColor.colorWithRed_green_blue_alpha_(colour[0], colour[1], colour[2], 1.0))
        self._bars(self.level if self.mode in ("listening", "handsfree") else 0.12)
        self._pulse(self.mode == "writing")

        def place():
            self._move(self.hint, TEXT_X, status_y, col, STATUS_H, animated)
            self._move(self.meter, PAD_L, (height - 16) / 2, BARS_W, 16, animated)
            self._move(self.glyph, PAD_L + 1, (height - 16) / 2, 16, 16, animated)
            self._move(self.content, 0, height - H_MAX, W, H_MAX, False)
            if animated:
                self.pill.animator().setFrame_(frame)
            else:
                self.pill.setFrame_(frame)
            self.pill.layer().setCornerRadius_(min(height / 2, 20.0) if height <= H_EMPTY else 18.0)
            self._place_x(animated)
        if animated:
            AppKit.NSAnimationContext.beginGrouping()
            ctx = AppKit.NSAnimationContext.currentContext()
            ctx.setDuration_(0.24)
            ctx.setTimingFunction_(Quartz.CAMediaTimingFunction.functionWithControlPoints____(0.2, 0.9, 0.25, 1.0))
            place()
            AppKit.NSAnimationContext.endGrouping()
        else:
            place()

    def _fade_older(self, dropped: bool, col: float) -> None:
        """Older words fade out at the left of the first line, once words have been pushed off the top."""
        layer = self.rows[0].layer()
        if not dropped:
            layer.setMask_(None)
            return
        mask = Quartz.CAGradientLayer.layer()
        mask.setFrame_(Quartz.CGRectMake(0, 0, col, ROW_H))
        mask.setColors_([_cg((0, 0, 0), 0.0), _cg((0, 0, 0), 1.0), _cg((0, 0, 0), 1.0)])
        mask.setLocations_([0.0, min(0.5, FADE / max(col, 1.0)), 1.0])
        mask.setStartPoint_(Quartz.CGPointMake(0.0, 0.5))
        mask.setEndPoint_(Quartz.CGPointMake(1.0, 0.5))
        layer.setMask_(mask)

    def _bars(self, level: float) -> None:
        """The level indicator: four bars that rise with the voice (each change eased over 0.09 s by Core Animation)."""
        level = max(0.0, min(1.0, level))
        Quartz.CATransaction.begin()
        Quartz.CATransaction.setAnimationDuration_(0.09)
        for bar, share in zip(self.bars, BARS):
            height = 3.0 + 13.0 * level * share
            bar.setBounds_(Quartz.CGRectMake(0, 0, 3, height))
        Quartz.CATransaction.commit()

    def _pulse(self, on: bool) -> None:
        layer = self.meter.layer()
        if not on:
            layer.removeAnimationForKey_("writing")
            return
        if layer.animationForKey_("writing") is None:
            pulse = Quartz.CABasicAnimation.animationWithKeyPath_("opacity")
            pulse.setFromValue_(1.0)
            pulse.setToValue_(0.3)
            pulse.setDuration_(0.6)
            pulse.setAutoreverses_(True)
            pulse.setRepeatCount_(1e9)
            layer.addAnimation_forKey_(pulse, "writing")

    def _update(self, generation: int, text, level: float) -> None:
        if generation != self.generation or not self.visible or self.panel is None:
            return
        if self.mode not in ("listening", "handsfree"):
            return
        self.level = level
        self._bars(level)
        if text is None or not text.strip() or text == self.text:
            return
        self.text = text
        fade = Quartz.CATransition.animation()
        fade.setType_(Quartz.kCATransitionFade)
        fade.setDuration_(0.15)
        for row in self.rows:
            row.layer().addAnimation_forKey_(fade, "words")
        self._layout(animated=True)

    def _working(self, generation: int) -> None:
        if generation == self.generation and self.visible:
            self.mode = "writing"
            self.xpanel.orderOut_(None)
            self._layout(animated=True)

    def _done(self, generation: int, final: str, pasted: bool = True, note: str = "") -> None:
        if generation != self.generation or not self.visible:
            return
        self.text = final or self.text
        self.mode, self.pasted, self.note = "done", pasted, note
        self.xpanel.orderOut_(None)                             # typed: nothing left to throw away
        self._unwatch_esc()
        self._layout(animated=True)
        threading.Timer(SHOW_SECONDS if pasted else 3.5, lambda: AppHelper.callAfter(self._fold, generation)).start()

    def _failed(self, generation: int, reason: str) -> None:
        """It failed (nothing heard, no network, the model...): say why, then fold. (Esc / ✕ is _cancel: nothing to say.)"""
        if generation != self.generation or not self.visible:
            return
        self.mode, self.reason = "failed", reason or "Didn't work"
        self.xpanel.orderOut_(None)
        self._unwatch_esc()
        self._layout(animated=True)
        threading.Timer(ERROR_SECONDS, lambda: AppHelper.callAfter(self._fold, generation)).start()

    def _cancel(self, generation: int) -> None:
        if generation == self.generation:
            self._fold(generation)

    def _fold(self, generation: int) -> None:
        """Back up into the notch, then off the screen."""
        if generation != self.generation or self.panel is None or not self.visible:
            return
        self.visible = False
        self.xpanel.orderOut_(None)
        self._unwatch_esc()
        self._pulse(False)
        frame = AppKit.NSMakeRect(W / 2 - 35, H_MAX - 8, 70, 8)
        AppKit.NSAnimationContext.beginGrouping()
        ctx = AppKit.NSAnimationContext.currentContext()
        ctx.setDuration_(0.22)
        self.pill.animator().setFrame_(frame)
        self.panel.animator().setAlphaValue_(0.0)
        AppKit.NSAnimationContext.endGrouping()
        panel = self.panel

        def close():
            if generation == self.generation and not self.visible:
                panel.orderOut_(None)
        threading.Timer(0.3, lambda: AppHelper.callAfter(close)).start()
        threading.Timer(RELEASE_AFTER, lambda: AppHelper.callAfter(self._release, generation)).start()

    def _release(self, generation: int) -> None:
        """Hidden for RELEASE_AFTER seconds: give the two windows and their layers back (~10 MB in Mint Lite, which
        keeps this panel for ever otherwise). The next dictation builds them again (_begin), about 30 ms."""
        if generation != self.generation or self.visible or self.panel is None:
            return
        self._unwatch_esc()
        for window in (self.panel, self.xpanel):
            try:
                window.orderOut_(None)
                window.close()
            except Exception:
                log.debug("live dictation release", exc_info=True)
        self.panel = self.pill = self.content = self.meter = self.glyph = self.hint = None
        self.xpanel = self.xbutton = self.target = self.mask = None
        self.bars, self.rows = [], []


def _cg(rgb, alpha=1.0):
    return AppKit.NSColor.colorWithRed_green_blue_alpha_(rgb[0], rgb[1], rgb[2], alpha).CGColor()


RELEASE_AFTER = 20.0       # s hidden before the panel is released (Mint Lite's memory: a window kept for ever is ~10 MB)

_view = _View()


_tls = threading.local()


@contextlib.contextmanager
def bound(generation):
    """Calls made on this thread inside the block belong to the dictation whose show() made `generation` (not to
    whichever is newest): a late done / update from an earlier dictation is dropped by the view."""
    before = getattr(_tls, "generation", None)
    _tls.generation = generation
    try:
        yield
    finally:
        _tls.generation = before


def _bound_generation():
    return getattr(_tls, "generation", None)


def generation() -> int:
    return _view.generation


def _post(method: str, *args) -> None:
    """Every window touch on the main thread, tied to the show it belongs to (a late call can't hit a later one)."""
    generation = _bound_generation()
    if generation is None:
        generation = _view.generation
    AppHelper.callAfter(lambda: _safe(method, generation, *args))


def _safe(method: str, generation: int, *args) -> None:
    try:
        getattr(_view, method)(generation, *args)
    except Exception:
        log.debug("live dictation view", exc_info=True)


def skip() -> None:
    """No live view for this dictation (off, or no local model): the island shows its own timer."""
    _view.generation += 1
    _view.handled = False


def handled() -> bool:
    """The live view owns the dictation that is running / just ended (the island's scene stays out of it)."""
    return _view.handled


def show(hands_free: bool = False) -> None:
    _view.generation += 1
    _view.handled = True
    if hands_free:
        _post("_show", True)
    else:
        _post("_show")


def update(text, level: float = 0.0) -> None:
    _post("_update", text, float(level or 0.0))


def working() -> None:
    _post("_working")


def done(final: str = "", pasted: bool = True, note: str = "") -> None:
    _post("_done", str(final or ""), bool(pasted), *((str(note),) if note else ()))


def cancel() -> None:
    _post("_cancel")


def failed(reason: str = "") -> None:
    """The dictation failed: show the reason for ERROR_SECONDS (from any thread)."""
    _post("_failed", str(reason or ""))


def showing() -> bool:
    """The live view is on screen (the island's own dictation timer can hide meanwhile)."""
    return bool(_view.visible)
