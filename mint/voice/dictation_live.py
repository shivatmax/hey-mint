"""Live dictation text: while the dictation key is held, a small dark panel grows out of the notch (or hangs near the
orb on a Mac without one) and shows the words as they are heard, Handy style. Let go: "Typed ✓" for a moment, then it
folds back up. Nothing heard / cancelled: it just folds away.

    skip()                 live text is off / not available for this dictation (the island's own scene shows it)
    show()                 key held, preview words will follow
    update(text, level)    text: words heard so far (None = keep what is shown), level: 0..1 mic loudness
    working()              key let go, the final text is being written
    done(final)            the final text was typed
    cancel()               thrown away / nothing heard

Display only. Non-activating, click-through, out of screenshots like the other Mint overlays. Every call may come from
any thread; all window work is hopped to the main thread with AppHelper.callAfter.
"""

from __future__ import annotations

import logging
import threading

import AppKit
import Quartz
from PyObjCTools import AppHelper

log = logging.getLogger("mint.voice.dictation_live")

W = 400.0                  # the panel (and so the widest the view grows)
H_MAX = 96.0
PILL_W = 330.0
LINE_H = 20.0
SURFACE = (0.075, 0.078, 0.09)
MINT = (0.36, 0.91, 0.69)
ORANGE = (1.0, 0.65, 0.3)
TYPED = "Typed ✓"
NOT_TYPED = "Not typed - say \"paste my last dictation\""
SHOW_SECONDS = 0.9         # how long "Typed" stays
ERROR_SECONDS = 3.5        # how long the reason a dictation failed stays ("Didn't hear anything")

_FONT_SIZE = 15.0


def tail_lines(text: str, width: float, measure, lines: int = 2) -> str:
    """The last `lines` lines of `text` word-wrapped to `width` (measure(str) -> pixel width). Pure: no window."""
    words = text.split()
    out: list[str] = []
    cur = ""
    for word in words:
        trial = f"{cur} {word}".strip()
        if cur and measure(trial) > width:
            out.append(cur)
            cur = word
        else:
            cur = trial
    out.append(cur)
    return " ".join(out[-lines:]) if out != [""] else ""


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


class _View:
    def __init__(self) -> None:
        self.generation = 0
        self.panel = None
        self.pill = None
        self.dot = None
        self.label = None
        self.hint = None
        self.text = ""
        self.visible = False
        self.handled = False       # the live view owns this dictation: the island's own scene stays out of it
        self.xpanel = None
        self.monitors: list = []
        self.target = None

    # --- building -----------------------------------------------------------------------------------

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

        pill = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect((W - PILL_W) / 2, H_MAX - 40, PILL_W, 40))
        pill.setWantsLayer_(True)
        layer = pill.layer()
        layer.setBackgroundColor_(_cg(SURFACE))
        layer.setCornerRadius_(20)
        layer.setBorderColor_(_cg((1, 1, 1), 0.09))
        layer.setBorderWidth_(0.5)
        layer.setMasksToBounds_(True)
        root.addSubview_(pill)

        dot = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(16, 0, 12, 12))
        dot.setWantsLayer_(True)
        dot.layer().setBackgroundColor_(_cg(MINT))
        dot.layer().setCornerRadius_(6)
        pill.addSubview_(dot)

        label = AppKit.NSTextField.labelWithString_("")
        label.setFont_(AppKit.NSFont.systemFontOfSize_weight_(_FONT_SIZE, AppKit.NSFontWeightMedium))
        label.setTextColor_(AppKit.NSColor.whiteColor())
        label.setMaximumNumberOfLines_(2)
        label.setLineBreakMode_(AppKit.NSLineBreakByWordWrapping)
        label.setWantsLayer_(True)
        pill.addSubview_(label)

        hint = AppKit.NSTextField.labelWithString_("Release to type")
        hint.setFont_(AppKit.NSFont.systemFontOfSize_weight_(11, AppKit.NSFontWeightMedium))
        hint.setTextColor_(AppKit.NSColor.colorWithWhite_alpha_(1.0, 0.45))
        pill.addSubview_(hint)
        self.panel, self.pill, self.dot, self.label, self.hint = panel, pill, dot, label, hint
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
        button.setImage_(AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_("xmark", "Throw it away"))
        button.setContentTintColor_(AppKit.NSColor.colorWithWhite_alpha_(1.0, 0.7))
        button.setToolTip_("Throw it away (Esc)")
        button.setTarget_(self.target)
        button.setAction_("cancel:")
        xpanel.setContentView_(button)
        self.xpanel = xpanel

    def _place_x(self, frame, animated: bool) -> None:
        """The ✕ at the pill's right end, in screen coordinates (the pill's frame is inside the panel)."""
        if self.xpanel is None:
            return
        origin = self.panel.frame().origin
        x = origin.x + frame.origin.x + frame.size.width - 12 - 24
        y = origin.y + frame.origin.y + frame.size.height - 12 - 20
        rect = AppKit.NSMakeRect(x, y, 24, 24)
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

    # --- main-thread work ---------------------------------------------------------------------------

    def _show(self, generation: int) -> None:
        if generation != self.generation:
            return
        if self.panel is None:
            self._build()
        x, top = self._top_left()
        self.panel.setFrame_display_(AppKit.NSMakeRect(x, top - H_MAX, W, H_MAX), False)
        self.text = ""
        self.hint.setStringValue_("Release to type")
        self.label.setStringValue_("Listening…")
        self.label.setAlphaValue_(0.5)
        self._layout(animated=False, start_small=True)
        self.panel.setAlphaValue_(1.0)
        self.panel.orderFrontRegardless()
        self.visible = True
        self._layout(animated=True)
        self.xpanel.setAlphaValue_(1.0)
        self.xpanel.orderFrontRegardless()
        self._watch_esc()

    def _measure(self, text: str) -> float:
        attrs = {AppKit.NSFontAttributeName: self.label.font()}
        return AppKit.NSString.stringWithString_(text).sizeWithAttributes_(attrs).width

    def _layout(self, animated: bool, start_small: bool = False) -> None:
        text = self.text
        inner = PILL_W - 76
        shown = tail_lines(text, inner, self._measure) if text else self.label.stringValue()
        lines = 1 if (not text or self._measure(shown) <= inner) else 2
        height = 22 + lines * LINE_H + 22 if text else 40
        if lines == 1 and text:
            height = 22 + LINE_H + 20
        width = PILL_W if text else 168.0
        if start_small:
            width, height = 70.0, 34.0
        frame = AppKit.NSMakeRect((W - width) / 2, H_MAX - height, width, height)
        if start_small:
            self.pill.setFrame_(frame)
        else:
            if animated:
                AppKit.NSAnimationContext.beginGrouping()
                ctx = AppKit.NSAnimationContext.currentContext()
                ctx.setDuration_(0.28)
                ctx.setTimingFunction_(Quartz.CAMediaTimingFunction.functionWithControlPoints____(0.2, 0.9, 0.25, 1.0))
                self.pill.animator().setFrame_(frame)
                AppKit.NSAnimationContext.endGrouping()
            else:
                self.pill.setFrame_(frame)
        self.dot.setFrame_(AppKit.NSMakeRect(16, height - 28 if text else height / 2 - 6, 12, 12))
        self.label.setFrame_(AppKit.NSMakeRect(38, 22 if text else 8, width - 72, lines * LINE_H))
        self.hint.sizeToFit()
        self.hint.setFrameOrigin_((38, 5))
        self.hint.setHidden_(not text and not self.hint.stringValue())
        self._place_x(frame, animated and not start_small)

    def _update(self, generation: int, text, level: float) -> None:
        if generation != self.generation or not self.visible or self.panel is None:
            return
        # The dot breathes with the voice.
        scale = 1.0 + 0.55 * max(0.0, min(1.0, level))
        layer = self.dot.layer()
        layer.setTransform(Quartz.CATransform3DMakeScale(scale, scale, 1.0))
        if text is None or not text.strip() or text == self.text:
            return
        self.text = text
        shown = tail_lines(text, PILL_W - 76, self._measure)
        old = set((self.label.stringValue() or "").split())
        attributed = AppKit.NSMutableAttributedString.alloc().initWithString_(shown)
        full = AppKit.NSMakeRange(0, len(shown))
        attributed.addAttribute_value_range_(AppKit.NSForegroundColorAttributeName, AppKit.NSColor.whiteColor(), full)
        attributed.addAttribute_value_range_(AppKit.NSFontAttributeName, self.label.font(), full)
        # Words that were not there a moment ago are mint-tinted for a beat: they "fade in" to white next update.
        position = 0
        for word in shown.split(" "):
            if word and word not in old:
                attributed.addAttribute_value_range_(AppKit.NSForegroundColorAttributeName,
                                                     AppKit.NSColor.colorWithRed_green_blue_alpha_(*MINT, 0.9),
                                                     AppKit.NSMakeRange(position, len(word)))
            position += len(word) + 1
        self.label.setAttributedStringValue_(attributed)
        fade = Quartz.CATransition.animation()
        fade.setType_(Quartz.kCATransitionFade)
        fade.setDuration_(0.18)
        self.label.layer().addAnimation_forKey_(fade, "words")
        self.label.setAlphaValue_(1.0)
        self._layout(animated=True)

    def _working(self, generation: int) -> None:
        if generation == self.generation and self.visible:
            self.xpanel.orderOut_(None)
            self.hint.setStringValue_("Typing…")
            self.hint.sizeToFit()

    def _done(self, generation: int, final: str, pasted: bool = True) -> None:
        if generation != self.generation or not self.visible:
            return
        self.text = final or self.text
        self.xpanel.orderOut_(None)                             # typed: nothing left to throw away
        self._unwatch_esc()
        self.hint.setStringValue_(TYPED if pasted else NOT_TYPED)
        self.hint.setTextColor_(AppKit.NSColor.colorWithRed_green_blue_alpha_(*(MINT if pasted else ORANGE), 1.0))
        self.hint.sizeToFit()
        if final:
            self._update_final(final)
        threading.Timer(SHOW_SECONDS if pasted else 3.5, lambda: AppHelper.callAfter(self._fold, generation)).start()

    def _failed(self, generation: int, reason: str) -> None:
        """It failed (nothing heard, no network, the model...): say why, then fold. (Esc / ✕ is _cancel: nothing to say.)"""
        if generation != self.generation or not self.visible:
            return
        self.xpanel.orderOut_(None)
        self._unwatch_esc()
        self.hint.setStringValue_(reason or "Didn't work")
        self.hint.setTextColor_(AppKit.NSColor.colorWithRed_green_blue_alpha_(*ORANGE, 1.0))
        self.hint.sizeToFit()
        self.label.setStringValue_("")
        self._layout(animated=True)
        threading.Timer(ERROR_SECONDS, lambda: AppHelper.callAfter(self._fold, generation)).start()

    def _update_final(self, final: str) -> None:
        shown = tail_lines(final, PILL_W - 76, self._measure)
        self.label.setStringValue_(shown)
        self.label.setTextColor_(AppKit.NSColor.whiteColor())
        self._layout(animated=True)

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
            self.hint.setTextColor_(AppKit.NSColor.colorWithWhite_alpha_(1.0, 0.45))
        threading.Timer(0.3, lambda: AppHelper.callAfter(close)).start()


def _cg(rgb, alpha=1.0):
    return AppKit.NSColor.colorWithRed_green_blue_alpha_(rgb[0], rgb[1], rgb[2], alpha).CGColor()


_view = _View()


def _post(method: str, *args) -> None:
    """Every window touch on the main thread, tied to the show it belongs to (a late call can't hit a later one)."""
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


def show() -> None:
    _view.generation += 1
    _view.handled = True
    _post("_show")


def update(text, level: float = 0.0) -> None:
    _post("_update", text, float(level or 0.0))


def working() -> None:
    _post("_working")


def done(final: str = "", pasted: bool = True) -> None:
    _post("_done", str(final or ""), bool(pasted))


def cancel() -> None:
    _post("_cancel")


def failed(reason: str = "") -> None:
    """The dictation failed: show the reason for ERROR_SECONDS (from any thread)."""
    _post("_failed", str(reason or ""))


def showing() -> bool:
    """The live view is on screen (the island's own dictation timer can hide meanwhile)."""
    return bool(_view.visible)
