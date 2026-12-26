# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Drawn cards on screen: sketches on sheets of paper in the middle of the screen, drawn stroke by stroke as Mint
speaks.

mint.tools.drawn validates what the model sent, mint.ui.sketch lays it out and times every stroke; this module only
turns that into Core Animation: a CAShapeLayer per stroke whose strokeEnd runs 0 -> 1 when its turn comes, a filled
CAShapeLayer that fades in, a CATextLayer revealed left to right by a gradient mask. All timing is set up front as
animation begin times, so the render server draws it: Python runs no timer while a card shows (one call-later
closes it; a series has one call-later per card still to come). Reduce Motion: each card finished at once.

Each card is a borderless panel that never becomes key (the user keeps typing where they were), out of screen
sharing and Mint's own screenshots, on the screen the user is on (card_desk: centred, zoomed to be read, under the
menu bar and the notch). Several can be open (card_desk.MAX_OPEN; the oldest goes): side by side, or cascaded. A
card is dragged anywhere by its body; a click without a drag only brings it to the front - it closes with the small
x that shows while the pointer is on it (a click to close would throw a card away on every missed drag). While the
pointer rests on a card it stays. When a card closes its panel and every layer are released.

    card.show([validated_card, ...])   from any thread: one card, or a series drawn one after another
    card.close()                       every card, and the ones of a series still to come
    snapshot(validated_card, path, at=None, zoom=1.0)   a card drawn into a PNG off screen
"""

from __future__ import annotations

import logging
import math
import threading
import time

import AppKit
import objc
import Quartz
from PyObjCTools import AppHelper

from mint.ui import card_desk, sketch

log = logging.getLogger("mint.ui.drawn_card")

PAPER = (0.995, 0.985, 0.955)
COLORS = {
    "ink": (0.17, 0.18, 0.22), "muted": (0.44, 0.45, 0.50), "blue": (0.16, 0.42, 0.92), "red": (0.90, 0.25, 0.21),
    "green": (0.15, 0.63, 0.34), "orange": (0.96, 0.52, 0.10), "note": (1.0, 0.93, 0.58),
    "dot_red": (1.0, 0.42, 0.38), "dot_yellow": (1.0, 0.78, 0.25), "dot_green": (0.35, 0.80, 0.40),
    "paper": PAPER,
}
# Hand fonts that ship with macOS (Patrick Hand and Barlow are not bundled: no OFL copy of them was at hand).
HAND = ("Noteworthy-Bold", "ChalkboardSE-Regular", "MarkerFelt-Thin")
HAND_BOLD = ("Noteworthy-Bold", "ChalkboardSE-Bold", "MarkerFelt-Wide")
ISLAND_ROOM = 72.0         # under the notch in island mode: room for what the island shows while Mint talks
CLOSE = 22.0               # the close button's size, at zoom 1


def _cg(rgb, alpha: float = 1.0):
    return Quartz.CGColorCreateGenericRGB(rgb[0], rgb[1], rgb[2], alpha)


_fonts: dict = {}


def _font(size: float, bold: bool = False):
    key = (round(size * 2) / 2, bold)
    if key not in _fonts:
        found = None
        for name in (HAND_BOLD if bold else HAND):
            found = AppKit.NSFont.fontWithName_size_(name, key[0])
            if found is not None:
                break
        if found is None:
            base = AppKit.NSFont.systemFontOfSize_weight_(key[0], AppKit.NSFontWeightSemibold if bold
                                                          else AppKit.NSFontWeightRegular)
            rounded = base.fontDescriptor().fontDescriptorWithDesign_(AppKit.NSFontDescriptorSystemDesignRounded)
            found = AppKit.NSFont.fontWithDescriptor_size_(rounded, key[0]) if rounded is not None else base
        _fonts[key] = found
    return _fonts[key]


def _fit(text: str, width: float, height: float, size: float, bold: bool):
    """The largest font (at most `size`, at least 70% of it) whose wrapped text fits -> (font, text height)."""
    string = AppKit.NSString.stringWithString_(text)
    floor = max(9.0, size * 0.7)
    while True:
        font = _font(size, bold)
        bound = string.boundingRectWithSize_options_attributes_(
            AppKit.NSMakeSize(max(width, 1), 10000), AppKit.NSStringDrawingUsesLineFragmentOrigin,
            {AppKit.NSFontAttributeName: font})
        if bound.size.height <= height + 1 or size <= floor:
            return font, min(bound.size.height, height)
        size -= 0.5


def _path(points, height: float, close: bool = False):
    path = Quartz.CGPathCreateMutable()
    for n, (x, y) in enumerate(points):
        if n == 0:
            Quartz.CGPathMoveToPoint(path, None, x, height - y)
        else:
            Quartz.CGPathAddLineToPoint(path, None, x, height - y)
    if close:
        Quartz.CGPathCloseSubpath(path)
    return path


def _progress(op, at) -> float:
    """How much of `op` is drawn `at` seconds in (None: all of it)."""
    if at is None:
        return 1.0
    if at <= op.begin:
        return 0.0
    if op.seconds <= 0 or at >= op.begin + op.seconds:
        return 1.0
    return (at - op.begin) / op.seconds


def _animate(layer, key: str, start, end, begin: float, seconds: float, base: float) -> None:
    anim = Quartz.CABasicAnimation.animationWithKeyPath_(key)
    anim.setFromValue_(start)
    anim.setToValue_(end)
    anim.setDuration_(max(seconds, 0.01))
    anim.setBeginTime_(base + begin)
    anim.setFillMode_(Quartz.kCAFillModeBackwards)
    anim.setTimingFunction_(Quartz.CAMediaTimingFunction.functionWithName_(Quartz.kCAMediaTimingFunctionEaseInEaseOut))
    layer.addAnimation_forKey_(anim, "draw")


def build(plan: sketch.Sketch, base: float | None = None, at: float | None = None, scale: float = 2.0):
    """The layer tree of a scheduled sketch. base: CACurrentMediaTime() the drawing starts at (animations attached);
    None: no animations, each layer as it is `at` seconds in (or finished)."""
    width, height = plan.width, plan.height
    root = Quartz.CALayer.layer()
    root.setFrame_(Quartz.CGRectMake(0, 0, width, height))
    root.setBackgroundColor_(_cg(PAPER))
    root.setCornerRadius_(16)
    root.setBorderColor_(_cg((0, 0, 0), 0.10))
    root.setBorderWidth_(0.5)
    root.setMasksToBounds_(True)
    for op in plan.ops:
        animated = base is not None and op.seconds > 0
        shown = _progress(op, at)
        rgb = COLORS.get(op.color, COLORS["ink"])
        if op.kind in ("line", "fill"):
            shape = Quartz.CAShapeLayer.layer()
            shape.setFrame_(root.bounds())
            if op.kind == "line":
                shape.setPath_(_path(op.points, height))
                shape.setFillColor_(None)
                shape.setStrokeColor_(_cg(rgb, op.alpha))
                shape.setLineWidth_(op.width)
                shape.setLineCap_(Quartz.kCALineCapRound)
                shape.setLineJoin_(Quartz.kCALineJoinRound)
                if op.dash:
                    shape.setLineDashPattern_(list(op.dash))
                shape.setStrokeEnd_(shown)
                if animated:
                    _animate(shape, "strokeEnd", 0.0, 1.0, op.begin, op.seconds, base)
            else:
                shape.setPath_(_path(op.points, height, close=True))
                shape.setFillColor_(_cg(rgb, op.alpha))
                shape.setOpacity_(shown)
                if animated:
                    _animate(shape, "opacity", 0.0, 1.0, op.begin, op.seconds, base)
            root.addSublayer_(shape)
            continue
        x, y, w, h = op.rect
        font, text_h = _fit(op.text, w, h, op.size, op.bold)
        text = Quartz.CATextLayer.layer()
        text.setString_(op.text)
        text.setFont_(font)
        text.setFontSize_(font.pointSize())
        text.setForegroundColor_(_cg(rgb))
        text.setWrapped_(True)
        text.setTruncationMode_(Quartz.kCATruncationEnd)
        text.setAlignmentMode_({"left": Quartz.kCAAlignmentLeft, "right": Quartz.kCAAlignmentRight}.get(
            op.align, Quartz.kCAAlignmentCenter))
        text.setContentsScale_(scale)
        top = y + (h - text_h) / 2                       # centred in its rect, top-left coordinates
        text.setFrame_(Quartz.CGRectMake(x, height - top - text_h - 1, w, text_h + 2))
        text.setOpacity_(1.0 if shown > 0 else 0.0)
        if animated:
            _reveal(text, op.begin, op.seconds, base)
        root.addSublayer_(text)
    return root


def _reveal(layer, begin: float, seconds: float, base: float, soft: float = 0.25) -> None:
    """Written left to right: a gradient mask sweeps across (kinetics.wipe_in, timed up front, mask kept)."""
    mask = Quartz.CAGradientLayer.layer()
    mask.setFrame_(layer.bounds())
    mask.setStartPoint_(Quartz.CGPointMake(0, 0.5))
    mask.setEndPoint_(Quartz.CGPointMake(1, 0.5))
    mask.setColors_([_cg((0, 0, 0)), _cg((0, 0, 0)), _cg((0, 0, 0), 0.0), _cg((0, 0, 0), 0.0)])
    mask.setLocations_([0.0, 1.0, 1.0 + soft, 2.0])
    layer.setMask_(mask)
    _animate(mask, "locations", [-soft, -soft, 0.0, 1.0], [0.0, 1.0, 1.0 + soft, 2.0], begin, seconds, base)


def prepare(card: dict, reduce: bool = False, zoom: float = 1.0) -> tuple[sketch.Sketch, float]:
    """(the scheduled sketch, zoomed, and how long the card stays when shown alone) for a validated card."""
    says = [step["say"] for step in card["steps"]]
    plan = sketch.schedule(sketch.layout(card), says, reduce)
    if zoom != 1.0:
        plan = sketch.zoomed(plan, zoom)
    pieces = sum(len(step["pieces"]) for step in card["steps"])
    return plan, sketch.lifetime(says, pieces)


def snapshot(card: dict, path: str, at: float | None = None, scale: float = 2.0, zoom: float = 1.0) -> str:
    """Draw the card into a PNG off screen (no window): finished, or as it looks `at` seconds in."""
    plan, _ = prepare(card, zoom=zoom)
    root = build(plan, None, at, scale)
    w, h = int(math.ceil(plan.width * scale)), int(math.ceil(plan.height * scale))
    space = Quartz.CGColorSpaceCreateDeviceRGB()
    context = Quartz.CGBitmapContextCreate(None, w, h, 8, 0, space, Quartz.kCGImageAlphaPremultipliedLast)
    Quartz.CGContextScaleCTM(context, scale, scale)
    root.renderInContext_(context)
    image = Quartz.CGBitmapContextCreateImage(context)
    url = AppKit.NSURL.fileURLWithPath_(path)
    target = Quartz.CGImageDestinationCreateWithURL(url, "public.png", 1, None)
    Quartz.CGImageDestinationAddImage(target, image, None)
    if not Quartz.CGImageDestinationFinalize(target):
        raise OSError(f"could not write {path}")
    return path


def _close_button(width: float, height: float, zoom: float):
    """The small x in the top right corner (y up: layer coordinates), hidden until the pointer is on the card."""
    size = CLOSE * zoom
    layer = Quartz.CAShapeLayer.layer()
    layer.setFrame_(Quartz.CGRectMake(width - size - 10 * zoom, height - size - 10 * zoom, size, size))
    disc = Quartz.CGPathCreateWithEllipseInRect(Quartz.CGRectMake(0, 0, size, size), None)
    layer.setPath_(disc)
    layer.setFillColor_(_cg(COLORS["ink"], 0.10))
    cross = Quartz.CAShapeLayer.layer()
    cross.setFrame_(Quartz.CGRectMake(0, 0, size, size))
    path = Quartz.CGPathCreateMutable()
    k = size * 0.32
    Quartz.CGPathMoveToPoint(path, None, k, k)
    Quartz.CGPathAddLineToPoint(path, None, size - k, size - k)
    Quartz.CGPathMoveToPoint(path, None, k, size - k)
    Quartz.CGPathAddLineToPoint(path, None, size - k, k)
    cross.setPath_(path)
    cross.setStrokeColor_(_cg(COLORS["ink"], 0.75))
    cross.setLineWidth_(1.8 * zoom)
    cross.setLineCap_(Quartz.kCALineCapRound)
    layer.addSublayer_(cross)
    layer.setOpacity_(0.0)
    return layer


# --- the panels ---------------------------------------------------------------------------------------------------

class _DrawnPanel(AppKit.NSPanel):
    def canBecomeKeyWindow(self):
        return False

    def canBecomeMainWindow(self):
        return False


class _DrawnView(AppKit.NSView):
    owner = None

    def acceptsFirstMouse_(self, event):
        return True

    def mouseDown_(self, event):
        if self.owner is not None:
            self.owner.press(self.convertPoint_fromView_(event.locationInWindow(), None))

    def mouseDragged_(self, event):
        if self.owner is not None:
            self.owner.drag_to()

    def mouseUp_(self, event):
        if self.owner is not None:
            self.owner.release()

    def mouseEntered_(self, event):
        if self.owner is not None:
            self.owner.hover(True)

    def mouseExited_(self, event):
        if self.owner is not None:
            self.owner.hover(False)

    @objc.python_method
    def watch(self):
        area = AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(), AppKit.NSTrackingMouseEnteredAndExited | AppKit.NSTrackingActiveAlways
            | AppKit.NSTrackingInVisibleRect, self, None)
        self.addTrackingArea_(area)


def _frames(screens) -> list:
    return [(f.origin.x, f.origin.y, f.size.width, f.size.height) for f in (s.frame() for s in screens)]


def _visible(screen) -> tuple:
    f = screen.visibleFrame()
    return (f.origin.x, f.origin.y, f.size.width, f.size.height)


class _Card:
    """One card on screen: its panel, its hover and drag, its own close."""

    def __init__(self, owner, key, plan, life: float, zoom: float) -> None:
        self.owner, self.key, self.plan, self.zoom = owner, key, plan, zoom
        self.panel = self.view = self.close_layer = None
        self.token = 0
        self.hovering = self.due = False
        self.press_at = self.press_origin = None
        self.dragging = False
        self.life = life

    def open(self, frame, reduce: bool) -> None:
        plan = self.plan
        panel = _DrawnPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            frame, AppKit.NSWindowStyleMaskBorderless | AppKit.NSWindowStyleMaskNonactivatingPanel,
            AppKit.NSBackingStoreBuffered, False)
        panel.setOpaque_(False)
        panel.setBackgroundColor_(AppKit.NSColor.clearColor())
        panel.setHasShadow_(True)
        panel.setLevel_(AppKit.NSStatusWindowLevel)
        panel.setHidesOnDeactivate_(False)
        panel.setReleasedWhenClosed_(False)
        panel.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                                     | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
                                     | AppKit.NSWindowCollectionBehaviorIgnoresCycle)
        try:
            from mint.ui.effects import SHARING
            panel.setSharingType_(SHARING)
        except Exception:
            panel.setSharingType_(AppKit.NSWindowSharingNone)
        view = _DrawnView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, plan.width, plan.height))
        view.setWantsLayer_(True)
        view.owner = self
        view.watch()
        scale = panel.backingScaleFactor() or 2.0
        base = None if reduce else Quartz.CACurrentMediaTime() + 0.05
        view.layer().addSublayer_(build(plan, base, None, scale))
        self.close_layer = _close_button(plan.width, plan.height, self.zoom)
        view.layer().addSublayer_(self.close_layer)
        panel.setContentView_(view)
        self.panel, self.view = panel, view
        panel.setAlphaValue_(0.0)
        panel.orderFrontRegardless()
        AppKit.NSAnimationContext.beginGrouping()
        AppKit.NSAnimationContext.currentContext().setDuration_(0.18)
        panel.animator().setAlphaValue_(1.0)
        AppKit.NSAnimationContext.endGrouping()
        self.token += 1
        token = self.token
        AppHelper.callLater(self.life, lambda: self._due(token))

    def _due(self, token: int) -> None:
        if token != self.token or self.panel is None:
            return
        if self.hovering or self.dragging:                 # being read or moved: closes when the pointer leaves
            self.due = True
            return
        self.close_now()

    def hover(self, inside: bool) -> None:
        self.hovering = inside
        if self.close_layer is not None:
            self.close_layer.setOpacity_(1.0 if inside else 0.0)
        if not inside and self.due and not self.dragging:
            token = self.token
            AppHelper.callLater(1.2, lambda: self._due(token))

    def on_close_button(self, point) -> bool:
        if self.close_layer is None:
            return False
        f = self.close_layer.frame()
        slop = 6 * self.zoom
        return (f.origin.x - slop <= point.x <= f.origin.x + f.size.width + slop
                and f.origin.y - slop <= point.y <= f.origin.y + f.size.height + slop)

    def press(self, point) -> None:
        if self.panel is None:
            return
        if self.on_close_button(point):
            self.close_now()
            return
        where = AppKit.NSEvent.mouseLocation()
        origin = self.panel.frame().origin
        self.press_at, self.press_origin = (where.x, where.y), (origin.x, origin.y)
        self.dragging = False

    def drag_to(self) -> None:
        if self.panel is None or self.press_at is None:
            return
        where = AppKit.NSEvent.mouseLocation()
        now = (where.x, where.y)
        if not self.dragging and not card_desk.is_drag(self.press_at, now):
            return
        self.dragging = True
        size = (self.plan.width, self.plan.height)
        x, y = card_desk.drag(self.press_origin, self.press_at, now, size,
                              _frames(AppKit.NSScreen.screens() or []))
        self.panel.setFrameOrigin_(AppKit.NSMakePoint(x, y))

    def release(self) -> None:
        if self.panel is None:
            return
        if self.dragging:
            self.owner.moved(self.key)                     # stays where the user put it
        else:
            self.panel.orderFrontRegardless()              # a click: to the front, nothing else
        self.dragging = False
        self.press_at = None
        if self.due and not self.hovering:
            token = self.token
            AppHelper.callLater(1.2, lambda: self._due(token))

    def close_now(self) -> None:
        panel = self.panel
        if panel is None:
            return
        self.token += 1
        token = self.token
        self.owner.forget(self.key)
        AppKit.NSAnimationContext.beginGrouping()
        AppKit.NSAnimationContext.currentContext().setDuration_(0.2)
        panel.animator().setAlphaValue_(0.0)
        AppKit.NSAnimationContext.endGrouping()
        AppHelper.callLater(0.24, lambda: token == self.token and self.free())

    def free(self) -> None:
        """Off screen, and every layer let go: nothing of the card stays in memory."""
        panel, view = self.panel, self.view
        self.panel = self.view = self.close_layer = None
        self.hovering = self.due = self.dragging = False
        self.owner.forget(self.key)
        if panel is not None:
            panel.orderOut_(None)                  # first: off screen whatever happens below
        try:
            if view is not None:
                view.owner = None
                for area in list(view.trackingAreas() or []):
                    view.removeTrackingArea_(area)
                host = view.layer()
                for layer in list((host.sublayers() if host is not None else None) or []):
                    for child in list(layer.sublayers() or []):
                        child.removeAllAnimations()
                    layer.removeFromSuperlayer()
        finally:
            if panel is not None:
                panel.setContentView_(None)
        self.plan = None


class DrawnCards:
    """The cards on screen (at most card_desk.MAX_OPEN) and the series being drawn."""

    def __init__(self) -> None:
        self.cards: dict = {}                      # key -> _Card, open
        self.desk = card_desk.Desk()
        self.series = 0                            # a new show() cancels the cards still to come of the last one
        self.next_key = 0
        self.place = ((0.0, 0.0, 1440.0, 900.0), None)   # (visible frame, ceiling) of the series' screen
        self._lock = threading.Lock()              # the series token: bumped from the session's thread too
        self._quiet = False                        # opening a card: the one it pushes out doesn't re-arrange
        self._tail = None                          # (floor, when its last line ends): a series still being said

    # --- from any thread ---

    def show(self, cards: list) -> None:
        """Asked now (the floor counter read on the calling thread): a stop before it starts on the main thread
        cancels it."""
        from mint.app import control
        AppHelper.callAfter(self._show_series, list(cards), control.floor())

    def close(self) -> None:
        AppHelper.callAfter(self.close_all)

    # --- main thread ---

    def is_open(self) -> bool:
        return bool(self.cards)

    def close_all(self) -> None:
        with self._lock:
            self.series += 1                       # nothing more of the series being drawn
        self._quiet = True                         # all going: no re-arranging on the way
        self._tail = None                          # nothing on screen: the next drawing starts at once
        try:
            for one in list(self.cards.values()):
                one.close_now()
        finally:
            self._quiet = False

    def _show_series(self, cards: list, asked: int | None = None) -> None:
        try:
            self._start(cards, asked)
        except Exception:
            log.exception("could not draw the cards")

    def _start(self, cards: list, asked: int | None = None) -> None:
        from mint.app import control
        if asked is None:
            asked = control.floor()
        if not cards or control.floor() != asked:
            return                                 # the user took the floor after asking: not drawn at all
        from mint.ui import kinetics
        reduce = bool(kinetics.reduce_motion())
        now = time.monotonic()
        tail = self._tail
        # Asked again while the last drawing is still being said (11 Dec live: the model split one explanation into
        # two draw_card calls, drawn on top of each other at once): these cards come next, as their lines do.
        after = max(tail[1] - sketch.LEAD - now, 0.0) if tail and tail[0] == asked and tail[1] > now else None
        with self._lock:
            if after is None:
                self.series += 1
                self.place = self._where()
            series = self.series
        plans = [prepare(c, reduce)[0] for c in cards]
        zoom = card_desk.zoom_for(self.place[0], sketch.W, [p.height for p in plans])
        plans = [sketch.zoomed(p, zoom) for p in plans]
        start = after or 0.0
        self._tail = (asked, now + start + sketch.speech_end(cards))
        for (offset, life), plan in zip(sketch.series(cards), plans):
            offset += start
            if offset <= 0:
                self._open(plan, life, zoom, reduce)
            else:
                AppHelper.callLater(offset, lambda p=plan, lf=life: series == self.series
                                    and control.floor() == asked and self._open_safely(p, lf, zoom, reduce))

    def _open_safely(self, plan, life, zoom, reduce) -> None:
        try:
            self._open(plan, life, zoom, reduce)
        except Exception:
            log.exception("could not draw the next card")

    def _open(self, plan, life: float, zoom: float, reduce: bool) -> None:
        self.next_key += 1
        key = self.next_key
        size = (plan.width, plan.height)
        spots = self.desk.trial(key, size).placed(*self.place)
        x, y = spots.get(key, (0.0, 0.0))
        one = _Card(self, key, plan, life, zoom)
        try:
            one.open(AppKit.NSMakeRect(x, y, plan.width, plan.height), reduce)
        except Exception:
            one.free()
            raise                                          # nothing else closed for a card that never came
        self.cards[key] = one
        self._quiet = True                                 # the oldest goes; the arranging is done below, once
        try:
            for old in self.desk.open(key, size):
                gone = self.cards.get(old)
                if gone is not None:
                    gone.close_now()
        finally:
            self._quiet = False
        self._arrange(spots, skip=key, animate=not reduce)

    def stop_series(self) -> None:
        """Any thread: the cards still to come of the series being drawn never open (the user talked over Mint or
        said stop); the open ones stay."""
        from mint.app import control
        control.take_floor()

    def relayout(self) -> None:
        """A card closed: the others the user hasn't moved close the gap."""
        if self._quiet or not self.cards:
            return
        from mint.ui import kinetics
        self._arrange(self.desk.placed(*self.place), animate=not kinetics.reduce_motion())

    def _arrange(self, spots: dict, skip=None, animate: bool = True) -> None:
        """The cards the user hasn't moved, to their places (side by side, or cascaded)."""
        for key, (x, y) in spots.items():
            one = self.cards.get(key)
            if key == skip or one is None or one.panel is None:
                continue
            frame = AppKit.NSMakeRect(x, y, one.plan.width, one.plan.height)
            if animate:
                AppKit.NSAnimationContext.beginGrouping()
                AppKit.NSAnimationContext.currentContext().setDuration_(0.28)
                one.panel.animator().setFrame_display_(frame, True)
                AppKit.NSAnimationContext.endGrouping()
            else:
                one.panel.setFrame_display_(frame, True)

    def moved(self, key) -> None:
        self.desk.moved(key)

    def forget(self, key) -> None:
        if self.cards.pop(key, None) is not None:
            self.desk.close(key)
            if not self.cards:
                self._tail = None                  # the last card went: a new drawing need not wait for its words
            try:
                self.relayout()                    # never in the way of the card leaving the screen
            except Exception:
                log.debug("could not re-arrange the cards", exc_info=True)
        else:
            self.desk.close(key)

    def _where(self) -> tuple:
        """(visible frame, ceiling) of the screen the user is on: the pointer's; under the island on the notch's."""
        screens = list(AppKit.NSScreen.screens() or [])
        where = AppKit.NSEvent.mouseLocation()
        n = card_desk.pick_screen(_frames(screens), (where.x, where.y))
        screen = screens[n] if n >= 0 else AppKit.NSScreen.mainScreen()
        if screen is None:
            return self.place
        visible = _visible(screen)
        top = None
        try:
            from mint.ui import notch
            if notch.enabled() and getattr(notch.notch, "top", None) and getattr(notch.notch, "screen", None) is screen:
                n = notch.notch
                top = n.top - getattr(n, "nh", 32) - ISLAND_ROOM
        except Exception:
            top = None
        return visible, top


card = DrawnCards()
