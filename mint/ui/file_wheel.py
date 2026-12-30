# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The quick wheel: a radial menu with the few smart actions that fit the selected files (⌃⌥F).

         ┌── Smaller ──┐
     Copy text   [icon]  Split
         │  report.pdf  │
     To Word  All actions  Summarise
         └──── Zip ────┘

    wheel.open(paths, point=None)       main thread: at the pointer; no paths: "Choose files" and "All actions"

Wedges come from file_ops.wheel_ops (the table in plans/file-wheel.md, the user's own wheel from Settings). Click or
press 1-6, move with the arrows and press Return, Esc or a click outside closes. An action that needs a value turns the
centre into a small field. The centre opens the full panel for the same files; the gear opens the wheel editor.
Click: the wheel collapses into a small progress ring at the pointer that follows the job, then a check and a compact
toast (Open · Show in Finder). Errors show in orange with the reason.

Light on purpose: this module is loaded by Mint Lite on the first press only (no QuickLook, no heavy imports); the
geometry and the keys are plain functions (wedge_mids, hit_test, key_action) so they are tested without a window.
All AppKit work is on the main thread; animations are Core Animation (no timers; the toast's 4 s fade is one
delayed call, not a timer that ticks).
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

log = logging.getLogger("mint.ui.file_wheel")

SIZE = 360.0                     # the window: the wheel plus room for its shadow
C = SIZE / 2
R_OUT, R_IN, R_DISC = 143.0, 66.0, 59.0     # the wedges (and the disc)
R_GLASS = 152.0                           # the glass reaches past the wedges: a lifted wedge stays on it
GAP = 3.0                        # points between wedges
CORNER = 9.0
GEAR = (C + 38, C - 40)          # the small gear on the centre disc


# --- geometry and keys: plain functions ------------------------------------------------------------------------------

def step_for(n: int) -> float:
    """Degrees one wedge spans: 360 / n (one wedge is the whole ring)."""
    return 360.0 / max(n, 1)


def wedge_mids(n: int) -> list[float]:
    """The middle angle of each wedge in degrees, 0 = right, counter-clockwise (the maths way). The first wedge is at
    the top and they go clockwise; two wedges are the left and right halves, left first."""
    if n == 2:
        return [180.0, 0.0]
    step = step_for(n)
    return [90 - i * step for i in range(n)]


def hit_test(x: float, y: float, n: int) -> tuple:
    """What is at (x, y), relative to the wheel's centre (y up): ("wedge", i), ("gear",), ("centre",) or None."""
    if (x - (GEAR[0] - C)) ** 2 + (y - (GEAR[1] - C)) ** 2 <= 11 ** 2:
        return ("gear",)
    r = math.hypot(x, y)
    if r <= R_DISC:
        return ("centre",)
    if r < R_IN or r > R_GLASS:
        return None
    angle = math.degrees(math.atan2(y, x))
    half = step_for(n) / 2
    for i, mid in enumerate(wedge_mids(n)):
        if abs((angle - mid + 180) % 360 - 180) <= half:
            return ("wedge", i)
    return None


def key_action(chars: str, focus: int | None, n: int) -> tuple | None:
    """What a key does: ("run", i) for 1-n or Return on a focused wedge, ("all",) for Return with nothing focused,
    ("focus", i) for the arrows, ("close",) for Esc; None for anything else."""
    if not chars:
        return None
    ch = chars[0]
    if n <= 0:                                           # no wedges: only Esc does anything
        return ("close",) if ch == "\x1b" else None
    if ch == "\x1b":
        return ("close",)
    if ch in ("\r", "\x03", "\n"):
        return ("run", focus) if focus is not None and 0 <= focus < n else ("all",)
    if ch.isdigit() and ch != "0":
        i = int(ch) - 1
        return ("run", i) if i < n else None
    forward = (AppKit.NSRightArrowFunctionKey, AppKit.NSDownArrowFunctionKey)
    backward = (AppKit.NSLeftArrowFunctionKey, AppKit.NSUpArrowFunctionKey)
    if ch in forward:
        return ("focus", 0 if focus is None else (focus + 1) % n)
    if ch in backward:
        return ("focus", n - 1 if focus is None else (focus - 1) % n)
    return None


def summary(paths: list[Path]) -> tuple[str, str]:
    """(name, what) for the centre: "report.pdf", "PDF · 3.9 MB" - or "3 PDFs" for several of one kind."""
    if not paths:
        return "No files", ""
    if len(paths) == 1:
        return paths[0].name, ""
    kinds = {file_ops.kind(p) for p in paths}
    if len(kinds) == 1:
        word = file_ops.NAMES[next(iter(kinds))]
        word = "PDF" if word == "PDF" else word
        return f"{len(paths)} {word}s", ""
    return f"{len(paths)} files", ""


# --- paths of the shapes --------------------------------------------------------------------------------------------

def _rad(deg: float) -> float:
    return math.radians(deg)


def wedge_path(mid: float, step: float, r_in: float = R_IN, r_out: float = R_OUT, gap: float = GAP,
               corner: float = CORNER, cx: float = C, cy: float = C):
    """A rounded sector of the ring, one gap-width clear of its neighbours. Built inside, then grown by `corner`
    with a round stroke: the result has constant gaps and round corners at every size."""
    ri, ro = r_in + corner, r_out - corner
    if step >= 359.9:                                       # one wedge: the whole ring
        return ring_path(ri, ro, cx, cy)
    d = gap / 2 + corner
    hi, lo = mid + step / 2, mid - step / 2
    di, do = math.degrees(math.asin(min(1.0, d / ri))), math.degrees(math.asin(min(1.0, d / ro)))
    path = Quartz.CGPathCreateMutable()
    Quartz.CGPathAddArc(path, None, cx, cy, ro, _rad(hi - do), _rad(lo + do), True)
    Quartz.CGPathAddArc(path, None, cx, cy, ri, _rad(lo + di), _rad(hi - di), False)
    Quartz.CGPathCloseSubpath(path)
    return path


def ring_path(r_in: float, r_out: float, cx: float = C, cy: float = C):
    path = Quartz.CGPathCreateMutable()
    Quartz.CGPathAddEllipseInRect(path, None, Quartz.CGRectMake(cx - r_out, cy - r_out, 2 * r_out, 2 * r_out))
    Quartz.CGPathAddEllipseInRect(path, None, Quartz.CGRectMake(cx - r_in, cy - r_in, 2 * r_in, 2 * r_in))
    return path


def disc_path(r: float, cx: float = C, cy: float = C):
    path = Quartz.CGPathCreateMutable()
    Quartz.CGPathAddEllipseInRect(path, None, Quartz.CGRectMake(cx - r, cy - r, 2 * r, 2 * r))
    return path


def _mask_image(size: float, draw) -> AppKit.NSImage:
    def handler(rect):
        AppKit.NSColor.blackColor().set()
        draw()
        return True
    return AppKit.NSImage.imageWithSize_flipped_drawingHandler_(AppKit.NSMakeSize(size, size), False, handler)


def _ring_mask() -> AppKit.NSImage:
    """The glass is the ring and the centre disc, with the gap between them clear."""
    def draw():
        ring = AppKit.NSBezierPath.bezierPath()
        ring.appendBezierPathWithOvalInRect_(AppKit.NSMakeRect(C - R_GLASS, C - R_GLASS, 2 * R_GLASS, 2 * R_GLASS))
        ring.appendBezierPathWithOvalInRect_(AppKit.NSMakeRect(C - R_IN + 3, C - R_IN + 3, 2 * R_IN - 6, 2 * R_IN - 6))
        ring.setWindingRule_(AppKit.NSWindingRuleEvenOdd)
        ring.fill()
        AppKit.NSBezierPath.bezierPathWithOvalInRect_(
            AppKit.NSMakeRect(C - R_DISC, C - R_DISC, 2 * R_DISC, 2 * R_DISC)).fill()
    return _mask_image(SIZE, draw)


def _transform_about(point: tuple, scale: float = 1.0, shift: tuple = (0.0, 0.0)):
    """Scale about `point` (relative to the layer's anchor at the stage centre) and move by `shift`."""
    px, py = point
    t = Quartz.CATransform3DMakeTranslation(shift[0] + px, shift[1] + py, 0)
    t = Quartz.CATransform3DScale(t, scale, scale, 1)
    return Quartz.CATransform3DTranslate(t, -px, -py, 0)


# --- the wheel itself: a view ---------------------------------------------------------------------------------------

class _WheelPassive(AppKit.NSView):
    """A container that lets every click and move through to the wheel view beneath."""

    def hitTest_(self, point):
        return None

    def isFlipped(self):
        return False


class WheelView(AppKit.NSView):
    """SIZE x SIZE, not flipped (y up). Everything is layers on one stage layer, so the open and close animations
    move the whole wheel. `solid` draws the glass as plain colour (for the offscreen pictures: a behind-window
    blur only exists on screen)."""

    def mouseDownCanMoveWindow(self):
        return False                      # a drag on a wedge moves that action (in the editor), never the window

    def initWithFrame_(self, frame):
        self = objc.super(WheelView, self).initWithFrame_(frame)
        if self is None:
            return None
        self.items, self.paths = [], []
        self.hover, self.focus = None, None          # a wedge index, "centre", "gear" or None
        self.solid, self.owner = False, None
        self.name_override = None
        self.editor = None                           # the wheel editor drives the mouse when this is set
        self.depth = False                           # the editor's wheel has thickness and a gloss
        self.centre_title = self.centre_caption = None
        self.dark = False
        self.wedges: list[dict] = []
        self.setWantsLayer_(True)
        return self

    def isFlipped(self):
        return False

    def acceptsFirstResponder(self):
        return True

    def acceptsFirstMouse_(self, event):
        return True

    def isOpaque(self):
        return False

    # --- building --------------------------------------------------------------------------------------------------

    @objc.python_method
    def teardown(self) -> None:
        """Let go of everything the wheel holds (layers, images, subviews, callbacks) when it closes."""
        self.owner = self.editor = None
        if getattr(self, "stage", None) is not None:
            self.stage.setSublayers_(None)
        for view in list(self.subviews()):
            view.removeFromSuperview()
        self.wedges, self.items, self.paths = [], [], []
        self.stage = self.pivot = self.container = self.effect = None
        self.disc = self.gear = self.centre_icon = self.centre_name = self.centre_sub = None
        self.built = False
        for area in list(self.trackingAreas()):
            self.removeTrackingArea_(area)

    @objc.python_method
    def configure(self, paths: list[Path], items: list, solid: bool = False, blocked: bool = False, dark=None):
        self.paths, self.items, self.solid, self.blocked = list(paths), list(items), solid, blocked
        self.dark = look.dark(self) if dark is None else dark
        self.fixed_dark = dark is not None                      # (a picture in a chosen mode)
        self.hover = self.focus = None
        self.rebuild()
        return self

    def viewDidChangeEffectiveAppearance(self):
        if getattr(self, "built", False) and not getattr(self, "fixed_dark", False):
            dark = look.dark(self)
            if dark == getattr(self, "dark", None):
                return                                    # (fired without a light/dark change: nothing to redraw)
            self.dark = dark
            self.rebuild()

    def rebuild(self) -> None:
        dark = self.dark
        for view in list(self.subviews()):
            view.removeFromSuperview()
        self.built = True
        scale = (self.window().backingScaleFactor() if self.window() is not None else 2.0)
        self.scale = scale
        full = AppKit.NSMakeRect(0, 0, SIZE, SIZE)
        container = _WheelPassive.alloc().initWithFrame_(full)         # the whole wheel: scaled and faded as one
        container.setWantsLayer_(True)
        self.addSubview_(container)
        self.container = container
        self.pivot = container.layer()
        self.pivot.setAnchorPoint_(Quartz.CGPointMake(0.5, 0.5))
        self.pivot.setPosition_(Quartz.CGPointMake(C, C))
        self.effect = None
        if not self.solid:                                        # the system blur, behind everything else
            effect = AppKit.NSVisualEffectView.alloc().initWithFrame_(full)
            effect.setMaterial_(AppKit.NSVisualEffectMaterialHUDWindow if dark else AppKit.NSVisualEffectMaterialPopover)
            effect.setBlendingMode_(AppKit.NSVisualEffectBlendingModeBehindWindow)
            effect.setState_(AppKit.NSVisualEffectStateActive)
            effect.setMaskImage_(_ring_mask())
            container.addSubview_(effect)
            self.effect = effect
        stage_view = _WheelPassive.alloc().initWithFrame_(full)
        stage_view.setWantsLayer_(True)
        container.addSubview_(stage_view)
        stage = stage_view.layer()
        self.stage = stage

        ink = file_style.label_rgb(dark) if dark else (0.05, 0.05, 0.07)          # (light: as dark as it goes)
        quiet = file_style.label_rgb(dark, secondary=True) if dark else (0.28, 0.28, 0.32)
        self.ink, self.quiet = ink, quiet
        neutral = (1.0, 1.0, 1.0) if dark else (0.0, 0.0, 0.0)
        self.neutral = neutral

        # the glass: the system blur on screen, plain colour in the pictures
        if self.solid:
            for path, alpha in ((ring_path(R_IN - 1.5, R_GLASS), 0.9), (disc_path(R_DISC), 0.92)):
                glass = Quartz.CAShapeLayer.layer()
                glass.setFrame_(Quartz.CGRectMake(0, 0, SIZE, SIZE))
                glass.setPath_(path)
                glass.setFillRule_(Quartz.kCAFillRuleEvenOdd)
                glass.setFillColor_(file_style.cg_rgba((0.12, 0.12, 0.14) if dark else (0.95, 0.95, 0.965), alpha))
                glass.setShadowColor_(file_style.cg_rgba((0, 0, 0), 1))
                glass.setShadowOpacity_(0.35 if dark else 0.22)
                glass.setShadowRadius_(18)
                glass.setShadowOffset_(Quartz.CGSizeMake(0, -8))
                glass.setShadowPath_(path)
                stage.addSublayer_(glass)

        if self.depth:                                   # thickness: the ring seen slightly from above, and a gloss
            slab = Quartz.CAShapeLayer.layer()
            slab.setFrame_(Quartz.CGRectMake(0, 0, SIZE, SIZE))
            slab.setPath_(ring_path(R_IN - 1.5, R_GLASS))
            slab.setFillRule_(Quartz.kCAFillRuleEvenOdd)
            slab.setFillColor_(file_style.cg_rgba((0, 0, 0), 0.42 if dark else 0.16))
            slab.setAffineTransform_(Quartz.CGAffineTransformMakeTranslation(0, -7))
            stage.insertSublayer_atIndex_(slab, 0)
        # a hairline on the glass's edges (and the gap's), catching a little light
        for path in (ring_path(R_IN - 1.5, R_GLASS), disc_path(R_DISC)):
            edge = Quartz.CAShapeLayer.layer()
            edge.setFrame_(Quartz.CGRectMake(0, 0, SIZE, SIZE))
            edge.setPath_(path)
            edge.setFillColor_(None)
            edge.setStrokeColor_(file_style.cg_rgba(neutral, 0.16 if dark else 0.20))
            edge.setLineWidth_(0.75)
            stage.addSublayer_(edge)

        # wedges
        self.wedges = []
        n = len(self.items)
        step = step_for(n)
        for i, (item, mid) in enumerate(zip(self.items, wedge_mids(n))):
            self.wedges.append(self._wedge(i, item, mid, step))
        self._centre()
        if self.depth:
            self._gloss()
        self.apply_state(animated=False)

    @objc.python_method
    def _wedge(self, i: int, item, mid: float, step: float) -> dict:
        dark = self.dark
        if item is None:
            return self._empty(i, mid, step)
        tint = file_style.group_rgb(item.group, dark)
        holder = Quartz.CALayer.layer()
        holder.setFrame_(Quartz.CGRectMake(0, 0, SIZE, SIZE))
        shape_path = wedge_path(mid, step, corner=CORNER)
        fill = Quartz.CAShapeLayer.layer()
        fill.setFrame_(Quartz.CGRectMake(0, 0, SIZE, SIZE))
        fill.setPath_(shape_path)
        fill.setFillColor_(file_style.cg_rgba(self.neutral, 1.0))
        fill.setStrokeColor_(file_style.cg_rgba(self.neutral, 1.0))
        fill.setLineWidth_(2 * CORNER)
        fill.setLineJoin_(Quartz.kCALineJoinRound)
        fill.setFillRule_(Quartz.kCAFillRuleEvenOdd)
        fill.setOpacity_(self._fill_alpha(False))                    # (opaque colour, group opacity: no double edges)
        glow = Quartz.CAShapeLayer.layer()
        glow.setFrame_(Quartz.CGRectMake(0, 0, SIZE, SIZE))
        glow.setPath_(shape_path)
        glow.setFillColor_(file_style.cg_rgba(tint, 1.0))
        glow.setStrokeColor_(file_style.cg_rgba(tint, 1.0))
        glow.setLineWidth_(2 * CORNER)
        glow.setLineJoin_(Quartz.kCALineJoinRound)
        glow.setFillRule_(Quartz.kCAFillRuleEvenOdd)
        glow.setOpacity_(0.0)
        holder.addSublayer_(fill)
        holder.addSublayer_(glow)

        r_mid = (R_IN + R_OUT) / 2 + 1
        px, py = C + r_mid * math.cos(_rad(mid)), C + r_mid * math.sin(_rad(mid))
        icon = Quartz.CALayer.layer()
        image = file_style.cg_image(file_style.symbol(item.symbol or "circle", 21, AppKit.NSFontWeightRegular, tint,
                                                     item.label), self.scale)
        iw, ih = 26.0, 26.0
        icon.setFrame_(Quartz.CGRectMake(px - iw / 2, py + 1, iw, ih))
        icon.setContents_(image)
        icon.setContentsGravity_(Quartz.kCAGravityResizeAspect)
        icon.setContentsScale_(self.scale)
        label = self._text(item.label, 11, AppKit.NSFontWeightSemibold, self.ink, 74, 28, wrap=True)
        label.setFrame_(Quartz.CGRectMake(px - 37, py - 30, 74, 28))
        number = self._text(str(i + 1), 9, AppKit.NSFontWeightSemibold, self.quiet, 12, 11)
        nr = R_OUT - 11
        number.setFrame_(Quartz.CGRectMake(C + nr * math.cos(_rad(mid)) - 6, C + nr * math.sin(_rad(mid)) - 5.5, 12, 11))
        number.setOpacity_(0.0)
        for layer in (icon, label, number):
            holder.addSublayer_(layer)
        self.stage.addSublayer_(holder)
        return {"holder": holder, "fill": fill, "glow": glow, "icon": icon, "label": label, "number": number,
                "centre": (px - C, py - C), "mid": mid, "item": item, "tint": tint}

    @objc.python_method
    def _gloss(self) -> None:
        """A soft light across the top of the glass (a radial gradient clipped to the ring)."""
        gloss = Quartz.CAGradientLayer.layer()
        gloss.setFrame_(Quartz.CGRectMake(0, 0, SIZE, SIZE))
        gloss.setType_(Quartz.kCAGradientLayerRadial)
        gloss.setColors_([file_style.cg_rgba((1, 1, 1), 0.20 if self.dark else 0.55), file_style.cg_rgba((1, 1, 1), 0.0)])
        gloss.setStartPoint_(Quartz.CGPointMake(0.38, 0.86))
        gloss.setEndPoint_(Quartz.CGPointMake(1.0, 0.1))
        mask = Quartz.CAShapeLayer.layer()
        mask.setFrame_(Quartz.CGRectMake(0, 0, SIZE, SIZE))
        mask.setPath_(ring_path(R_IN - 1.5, R_GLASS))
        mask.setFillRule_(Quartz.kCAFillRuleEvenOdd)
        gloss.setMask_(mask)
        self.stage.addSublayer_(gloss)

    @objc.python_method
    def tilt(self, dx: float, dy: float) -> None:
        """Lean toward the pointer: dx, dy in -1...1 (a small angle, with perspective)."""
        t = Quartz.CATransform3DIdentity
        t.m34 = -1.0 / 900
        t = Quartz.CATransform3DRotate(t, math.radians(-7 * dy), 1, 0, 0)
        t = Quartz.CATransform3DRotate(t, math.radians(7 * dx), 0, 1, 0)
        Quartz.CATransaction.begin()
        Quartz.CATransaction.setAnimationDuration_(0.12)
        self.pivot.setTransform_(t)
        Quartz.CATransaction.commit()

    @objc.python_method
    def _empty(self, i: int, mid: float, step: float) -> dict:
        """A free slot (in the editor): a dashed outline and a plus."""
        holder = Quartz.CALayer.layer()
        holder.setFrame_(Quartz.CGRectMake(0, 0, SIZE, SIZE))
        outline = Quartz.CAShapeLayer.layer()
        outline.setFrame_(Quartz.CGRectMake(0, 0, SIZE, SIZE))
        outline.setPath_(wedge_path(mid, step, R_IN + 7, R_OUT - 7, GAP + 12, 6))
        outline.setFillColor_(file_style.cg_rgba(self.neutral, 1.0))
        outline.setFillRule_(Quartz.kCAFillRuleEvenOdd)
        outline.setStrokeColor_(file_style.cg_rgba(self.neutral, 0.38 if self.dark else 0.3))
        outline.setLineWidth_(1.2)
        outline.setLineDashPattern_([5, 4])
        outline.setLineJoin_(Quartz.kCALineJoinRound)
        r_mid = (R_IN + R_OUT) / 2
        px, py = C + r_mid * math.cos(_rad(mid)), C + r_mid * math.sin(_rad(mid))
        outline.setOpacity_(1.0)
        fill = outline                                   # (its fill is the faint slot colour: see _apply)
        outline.setFillColor_(None)
        plus = Quartz.CALayer.layer()
        plus.setFrame_(Quartz.CGRectMake(px - 11, py - 11, 22, 22))
        plus.setContents_(file_style.cg_image(file_style.symbol("plus", 17, AppKit.NSFontWeightRegular, self.quiet,
                                                                "Add an action"), self.scale))
        plus.setContentsGravity_(Quartz.kCAGravityResizeAspect)
        plus.setContentsScale_(self.scale)
        holder.addSublayer_(outline)
        holder.addSublayer_(plus)
        self.stage.addSublayer_(holder)
        number = self._text("", 9, AppKit.NSFontWeightSemibold, self.quiet, 12, 11)
        return {"holder": holder, "fill": fill, "glow": plus, "icon": plus, "label": number, "number": number,
                "centre": (px - C, py - C), "mid": mid, "item": None, "tint": self.accent_rgb(), "empty": True,
                "outline": outline}

    @objc.python_method
    def accent_rgb(self) -> tuple:
        return file_style._resolve(AppKit.NSColor.controlAccentColor(), self.dark)

    def _centre(self) -> None:
        dark, stage = self.dark, self.stage
        disc = Quartz.CAShapeLayer.layer()
        disc.setFrame_(Quartz.CGRectMake(0, 0, SIZE, SIZE))
        disc.setPath_(disc_path(R_DISC - 1))
        disc.setFillColor_(file_style.cg_rgba(self.neutral, 1.0))
        disc.setOpacity_(0.0)
        stage.addSublayer_(disc)
        self.disc = disc
        name, what = summary(self.paths)
        self.centre_icon = Quartz.CALayer.layer()
        self.centre_icon.setFrame_(Quartz.CGRectMake(C - 21, C + 6, 42, 42))
        self.centre_icon.setContentsGravity_(Quartz.kCAGravityResizeAspect)
        self.centre_icon.setContentsScale_(self.scale)
        picture = self._file_icon()
        if picture is not None:
            self.centre_icon.setContents_(picture)
        self.centre_name = self._text(name, 11, AppKit.NSFontWeightSemibold, self.ink, 104, 15, truncate=True)
        self.centre_name.setFrame_(Quartz.CGRectMake(C - 52, C - 14, 104, 15))
        accent = file_style._resolve(AppKit.NSColor.controlAccentColor(), dark)
        self.accent = accent
        self.centre_sub = self._text("All actions", 10, AppKit.NSFontWeightMedium,
                                    accent, 96, 13)
        self.centre_sub.setFrame_(Quartz.CGRectMake(C - 48, C - 29, 96, 13))
        for layer in (self.centre_icon, self.centre_name, self.centre_sub):
            stage.addSublayer_(layer)
        gear = Quartz.CALayer.layer()
        gear.setFrame_(Quartz.CGRectMake(GEAR[0] - 7, GEAR[1] - 7, 14, 14))
        gear.setContents_(file_style.cg_image(file_style.symbol("gearshape", 11, AppKit.NSFontWeightMedium,
                                                                self.quiet, "Customize wheel"), self.scale))
        gear.setContentsGravity_(Quartz.kCAGravityResizeAspect)
        gear.setContentsScale_(self.scale)
        gear.setOpacity_(1.0)
        stage.addSublayer_(gear)
        self.gear = gear
        if self.centre_title is not None:
            gear.setHidden_(True)
            self.centre_name.setString_(self.centre_title)
            self.centre_sub.setString_(self.centre_caption or "")
            self.centre_sub.setForegroundColor_(file_style.cg_rgba(self.quiet, 1.0))
        if getattr(self, "blocked", False):
            self.centre_name.setString_("Not on for these files")
            self.centre_name.setWrapped_(True)
            self.centre_name.setFrame_(Quartz.CGRectMake(C - 44, C - 24, 88, 40))
            self.centre_name.setAlignmentMode_(Quartz.kCAAlignmentCenter)
            self.centre_icon.setOpacity_(0.35)
            self.centre_sub.setString_("Open Settings")
            self.centre_sub.setForegroundColor_(file_style.cg_rgba(self.accent, 1.0))

    @objc.python_method
    def _text(self, string: str, size: float, weight, rgb: tuple, w: float, h: float, wrap: bool = False,
              truncate: bool = False):
        layer = Quartz.CATextLayer.layer()
        layer.setString_(string)
        layer.setFont_(AppKit.NSFont.systemFontOfSize_weight_(size, weight))
        layer.setFontSize_(size)
        layer.setForegroundColor_(file_style.cg_rgba(rgb, 1.0))
        layer.setAlignmentMode_(Quartz.kCAAlignmentCenter)
        layer.setWrapped_(wrap)
        layer.setContentsScale_(self.scale)
        if truncate:
            layer.setTruncationMode_(Quartz.kCATruncationMiddle)
        layer.setFrame_(Quartz.CGRectMake(0, 0, w, h))
        return layer

    def _file_icon(self):
        try:
            workspace = AppKit.NSWorkspace.sharedWorkspace()
            if not self.paths:
                image = file_style.symbol("tray.and.arrow.down", 30, AppKit.NSFontWeightLight, self.quiet)
            elif len(self.paths) == 1:
                image = workspace.iconForFile_(str(self.paths[0]))
            else:
                image = workspace.iconForFiles_([str(p) for p in self.paths[:12]])
            image.setSize_(AppKit.NSMakeSize(42, 42))
            return file_style.cg_image(image, self.scale)
        except Exception:
            log.debug("file icon", exc_info=True)
            return None

    # --- state: hover and focus ------------------------------------------------------------------------------------

    @objc.python_method
    def _fill_alpha(self, lit: bool) -> float:
        return (0.17 if lit else 0.075) if self.dark else (0.20 if lit else 0.10)

    @objc.python_method
    def apply_state(self, animated: bool = True) -> None:
        """Lift and brighten the wedge that is hovered or focused; the centre says what it would do."""
        lit = self.hover if self.hover is not None else self.focus
        Quartz.CATransaction.begin()
        Quartz.CATransaction.setDisableActions_(not animated)
        Quartz.CATransaction.setAnimationDuration_(0.16)
        try:
            self._apply(lit)
        finally:
            Quartz.CATransaction.commit()

    @objc.python_method
    def _apply(self, lit) -> None:
        for i, wedge in enumerate(self.wedges):
            on = lit == i
            if wedge.get("empty"):                              # a free slot lights up in the accent colour
                wedge["outline"].setStrokeColor_(file_style.cg_rgba(wedge["tint"] if on else self.neutral,
                                                                    0.95 if on else (0.38 if self.dark else 0.3)))
                wedge["outline"].setLineWidth_(2.0 if on else 1.2)
                wedge["icon"].setOpacity_(1.0 if on else 0.7)
                continue
            wedge["fill"].setOpacity_(self._fill_alpha(on))
            wedge["glow"].setOpacity_(0.2 if on else 0.0)
            wedge["number"].setOpacity_(0.8 if on and not self.editing_mode() else 0.0)
            wedge["holder"].setOpacity_(1.0)
            cx, cy = wedge["centre"]
            r = math.hypot(cx, cy) or 1.0
            wedge["holder"].setTransform_(_transform_about((cx, cy), 1.045 if on else 1.0,
                                                           (cx / r * 3.5, cy / r * 3.5) if on else (0.0, 0.0)))
        centre_on = lit == "centre"
        self.disc.setOpacity_(self._fill_alpha(centre_on) * 0.8 if centre_on else 0.0)
        item = self.wedges[lit]["item"] if isinstance(lit, int) and lit < len(self.wedges) else None
        name, _what = summary(self.paths)
        if getattr(self, "blocked", False):
            return
        if self.centre_title is not None:                       # the editor says what the wheel is for
            self.centre_name.setString_(item.full if item is not None else self.centre_title)
            self.centre_name.setForegroundColor_(file_style.cg_rgba(self.wedges[lit]["tint"], 1.0) if item is not None
                                                 else file_style.cg_rgba(self.ink, 1.0))
            self.centre_sub.setString_(self.centre_caption or "")
            self.centre_sub.setForegroundColor_(file_style.cg_rgba(self.quiet, 1.0))
            return
        if item is not None:
            self.centre_name.setString_(item.full)
            self.centre_name.setForegroundColor_(file_style.cg_rgba(self.wedges[lit]["tint"], 1.0))
            self.centre_sub.setString_("Click or press %d" % (lit + 1))
        else:
            self.centre_name.setString_(name)
            self.centre_name.setForegroundColor_(file_style.cg_rgba(self.ink, 1.0))
            self.centre_sub.setString_("All actions")
        self.centre_sub.setForegroundColor_(file_style.cg_rgba(self.accent if lit in (None, "centre") else self.quiet, 1.0))
        self.gear.setOpacity_(1.0)

    @objc.python_method
    def editing_mode(self) -> bool:
        return self.editor is not None

    @objc.python_method
    def set_hover(self, value, animated: bool = True) -> None:
        if value != self.hover:
            self.hover = value
            if value is not None:
                self.focus = None                              # the pointer takes over from the keys
            self.apply_state(animated)

    @objc.python_method
    def set_focus(self, value) -> None:
        self.focus = value
        self.apply_state()

    # --- animation ---------------------------------------------------------------------------------------------------

    def animate_open(self) -> None:
        """Scale 0.85 → 1 with a spring and a fade; the wedges bloom ~15 ms apart."""
        now = Quartz.CACurrentMediaTime()
        spring = Quartz.CASpringAnimation.animationWithKeyPath_("transform.scale")
        spring.setFromValue_(0.85)
        spring.setToValue_(1.0)
        spring.setMass_(1.0)
        spring.setStiffness_(320)
        spring.setDamping_(21)
        spring.setDuration_(spring.settlingDuration())
        self.pivot.addAnimation_forKey_(spring, "open-scale")
        self.pivot.addAnimation_forKey_(self._fade(0.0, 1.0, 0.16), "open-fade")
        for i, wedge in enumerate(self.wedges):
            fade = self._fade(0.0, 1.0, 0.2)
            fade.setBeginTime_(now + 0.015 * i)
            fade.setFillMode_(Quartz.kCAFillModeBackwards)
            wedge["holder"].addAnimation_forKey_(fade, "bloom-fade")
            grow = Quartz.CASpringAnimation.animationWithKeyPath_("transform.scale")
            grow.setFromValue_(0.78)
            grow.setToValue_(1.0)
            grow.setMass_(1.0)
            grow.setStiffness_(300)
            grow.setDamping_(19)
            grow.setDuration_(grow.settlingDuration())
            grow.setBeginTime_(now + 0.015 * i)
            grow.setFillMode_(Quartz.kCAFillModeBackwards)
            wedge["holder"].addAnimation_forKey_(grow, "bloom-scale")

    @objc.python_method
    def _fade(self, start: float, end: float, seconds: float):
        animation = Quartz.CABasicAnimation.animationWithKeyPath_("opacity")
        animation.setFromValue_(start)
        animation.setToValue_(end)
        animation.setDuration_(seconds)
        animation.setTimingFunction_(Quartz.CAMediaTimingFunction.functionWithName_(Quartz.kCAMediaTimingFunctionEaseOut))
        return animation

    @objc.python_method
    def pulse(self, i: int) -> None:
        wedge = self.wedges[i]
        animation = Quartz.CAKeyframeAnimation.animationWithKeyPath_("transform.scale")
        animation.setValues_([1.0, 1.09, 0.97, 1.0])
        animation.setKeyTimes_([0.0, 0.35, 0.7, 1.0])
        animation.setDuration_(0.2)
        wedge["holder"].addAnimation_forKey_(animation, "pulse")

    @objc.python_method
    def collapse(self, done) -> None:
        """Shrink and fade out; done() when it has finished."""
        Quartz.CATransaction.begin()
        Quartz.CATransaction.setCompletionBlock_(done)
        scale = Quartz.CABasicAnimation.animationWithKeyPath_("transform.scale")
        scale.setFromValue_(1.0)
        scale.setToValue_(0.3)
        scale.setDuration_(0.2)
        scale.setTimingFunction_(Quartz.CAMediaTimingFunction.functionWithName_(Quartz.kCAMediaTimingFunctionEaseIn))
        scale.setFillMode_(Quartz.kCAFillModeForwards)
        scale.setRemovedOnCompletion_(False)
        fade = self._fade(1.0, 0.0, 0.2)
        fade.setFillMode_(Quartz.kCAFillModeForwards)
        fade.setRemovedOnCompletion_(False)
        self.pivot.addAnimation_forKey_(scale, "collapse-scale")
        self.pivot.addAnimation_forKey_(fade, "collapse-fade")
        Quartz.CATransaction.commit()

    # --- events ------------------------------------------------------------------------------------------------------

    @objc.python_method
    def _where(self, event) -> tuple | None:
        point = self.convertPoint_fromView_(event.locationInWindow(), None)
        return hit_test(point.x - C, point.y - C, len(self.items))

    def updateTrackingAreas(self):
        objc.super(WheelView, self).updateTrackingAreas()
        for area in list(self.trackingAreas()):
            self.removeTrackingArea_(area)
        self.addTrackingArea_(AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(), AppKit.NSTrackingMouseMoved | AppKit.NSTrackingMouseEnteredAndExited
            | AppKit.NSTrackingActiveAlways | AppKit.NSTrackingInVisibleRect, self, None))

    def mouseMoved_(self, event):
        if self.editor is not None:
            self.editor.moved(self, event)
            return
        hit = self._where(event)
        self.set_hover(hit[1] if hit and hit[0] == "wedge" else (hit[0] if hit else None))

    def mouseExited_(self, event):
        if self.editor is not None and getattr(self.editor, "dragging", None):
            return
        self.set_hover(None)
        if self.editor is not None:
            self.tilt(0, 0)

    def mouseDown_(self, event):
        if self.editor is not None:
            self.editor.down(self, event)
            return
        hit = self._where(event)
        owner = self.owner
        if owner is None:
            return
        if hit is None:
            owner.close()
        elif hit[0] == "wedge":
            owner.pick(hit[1])
        elif hit[0] == "centre":
            owner.show_all()
        elif hit[0] == "gear":
            owner.customize()

    def mouseDragged_(self, event):
        if self.editor is not None:
            self.editor.dragged(self, event)

    def mouseUp_(self, event):
        if self.editor is not None:
            self.editor.up(self, event)

    def rightMouseDown_(self, event):
        hit = self._where(event)
        if hit and hit[0] in ("centre", "gear") and self.owner is not None:
            self.owner.customize()
        elif self.owner is not None:
            self.owner.close()

    def keyDown_(self, event):
        if getattr(self, "blocked", False) and (event.characters() or "")[:1] in ("\r", "\x03", "\n") \
                and self.owner is not None:
            self.owner.show_all()                                # "Not on for these files": Return goes to the switch
            return
        action = key_action(event.characters() or "", self.focus if isinstance(self.focus, int) else None,
                            len(self.items))
        owner = self.owner
        if action is None or owner is None:
            return
        if action[0] == "close":
            owner.close()
        elif action[0] == "run":
            owner.pick(action[1])
        elif action[0] == "all":
            owner.show_all()
        elif action[0] == "focus":
            self.hover = None
            self.set_focus(action[1])
            self.apply_state()

    def cancelOperation_(self, sender):
        if self.owner is not None:
            self.owner.close()

    def accessibilityChildren(self):
        return []

    def isAccessibilityElement(self):
        return True

    def accessibilityLabel(self):
        return "File actions wheel: " + ", ".join(w.label for w in self.items)


def make_view(paths: list[Path], items: list | None = None, solid: bool = False, dark=None, blocked=None,
              cfg: dict | None = None, editor=None, depth: bool = False, title=None, caption=None) -> WheelView:
    """A wheel view for these files (the wedges from file_ops.wheel_ops unless given)."""
    paths = list(paths)
    if blocked is None:
        blocked = file_ops.wheel_blocked(paths, cfg)
    items = items if items is not None else file_ops.wheel_ops(paths, cfg)
    view = WheelView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, SIZE, SIZE))
    view.editor, view.depth, view.centre_title, view.centre_caption = editor, depth, title, caption
    view.configure(paths, items, solid=solid, blocked=blocked, dark=dark)
    return view


# --- the window and what a click does ---------------------------------------------------------------------------------

class _WheelPanel(AppKit.NSPanel):
    def canBecomeKeyWindow(self):
        return True

    def canBecomeMainWindow(self):
        return False

    def cancelOperation_(self, sender):
        owner = getattr(self, "owner", None)
        if owner is not None:
            owner.close()


class _WheelDelegate(AppKit.NSObject):
    def initWithOwner_(self, owner):
        self = objc.super(_WheelDelegate, self).init()
        if self is None:
            return None
        self.owner = owner
        return self

    def windowDidResignKey_(self, note):
        self.owner.resigned()

    def control_textView_doCommandBySelector_(self, control, view, selector):
        if selector == "cancelOperation:":
            self.owner.cancel_ask()
            return True
        return False

    def ask_(self, sender):
        self.owner.submit_ask()


class Wheel:
    def __init__(self) -> None:
        self.window = None
        self.view = None
        self.paths: list[Path] = []
        self.point = None
        self.field = None
        self.asking = None
        self.delegate = None
        self.monitor = None

    # --- opening -----------------------------------------------------------------------------------------------------

    def open(self, paths: list[Path], point=None) -> None:
        if self.window is not None and self.window.isVisible():
            self.close()                                  # the shortcut again closes it
            return
        self.paths = list(paths)
        self.point = point or AppKit.NSEvent.mouseLocation()
        self.asking = None
        items = file_ops.wheel_ops(self.paths)
        view = make_view(self.paths, items)
        view.owner = self
        self.view = view
        self.delegate = _WheelDelegate.alloc().initWithOwner_(self)
        panel = _WheelPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            AppKit.NSMakeRect(0, 0, SIZE, SIZE), AppKit.NSWindowStyleMaskBorderless
            | AppKit.NSWindowStyleMaskNonactivatingPanel, AppKit.NSBackingStoreBuffered, False)
        panel.owner = self
        panel.setOpaque_(False)
        panel.setBackgroundColor_(AppKit.NSColor.clearColor())
        panel.setHasShadow_(True)
        panel.setLevel_(AppKit.NSPopUpMenuWindowLevel)
        panel.setHidesOnDeactivate_(False)
        panel.setReleasedWhenClosed_(False)
        panel.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                                     | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
                                     | AppKit.NSWindowCollectionBehaviorIgnoresCycle)
        panel.setAcceptsMouseMovedEvents_(True)
        panel.setDelegate_(self.delegate)
        panel.setContentView_(view)
        panel.setFrameOrigin_(self._origin())
        self.window = panel
        view.rebuild()                                    # (now that the window's scale and appearance are known)
        panel.makeKeyAndOrderFront_(None)
        panel.makeFirstResponder_(view)
        view.animate_open()
        self._watch_outside_clicks()

    def _origin(self):
        mouse = self.point
        screen = next((s for s in AppKit.NSScreen.screens() if AppKit.NSPointInRect(mouse, s.frame())),
                      AppKit.NSScreen.mainScreen())
        area = screen.visibleFrame()
        margin = R_OUT + 14
        x = min(max(mouse.x, area.origin.x + margin), area.origin.x + area.size.width - margin)
        y = min(max(mouse.y, area.origin.y + margin), area.origin.y + area.size.height - margin)
        return (x - C, y - C)

    def _watch_outside_clicks(self) -> None:
        self._unwatch()
        mask = (AppKit.NSEventMaskLeftMouseDown | AppKit.NSEventMaskRightMouseDown | AppKit.NSEventMaskOtherMouseDown)
        self.monitor = AppKit.NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(
            mask, lambda event: AppHelper.callAfter(self.close))

    def _unwatch(self) -> None:
        if self.monitor is not None:
            AppKit.NSEvent.removeMonitor_(self.monitor)
            self.monitor = None

    def resigned(self) -> None:
        if self.asking is None and self.field is None:
            AppHelper.callAfter(self.close)

    def close(self) -> None:
        self._unwatch()
        window, self.window = self.window, None
        self.field = self.asking = None
        view, self.view = self.view, None
        if window is not None:
            window.setDelegate_(None)
            window.orderOut_(None)
            window.setContentView_(None)
            window.close()
        if view is not None:
            view.teardown()
        self.delegate = None
        self.field = None

    # --- what a wedge does ---------------------------------------------------------------------------------------------

    def pick(self, i: int) -> None:
        if self.view is None or not 0 <= i < len(self.view.items):
            return
        item = self.view.items[i]
        self.view.pulse(i)
        if item.key == "choose":
            self.close()
            self._choose()
            return
        if item.ask:
            self._ask(item)
            return
        if item.op == "merge":
            point, paths = self.point, list(self.paths)
            self.close()
            self.do(item, paths, point)
            return
        self.run(item, self.paths, self.point, collapse=True)

    def do(self, item, paths, point) -> None:
        """An action for these files, from the wheel or a tile of the notch they were dropped on. Merging asks for the order first;
        one that needs a value ("Under a size") opens the wheel at the point with its box ready."""
        if item.ask:
            self.close()                                  # (open() closes a wheel that is there, instead of opening one)
            self.open(paths, point)
            if self.view is not None:
                self._ask(item)
        elif item.op == "merge":
            from mint.ui import file_order
            file_order.ask(list(paths), lambda ordered: self.run(item, ordered, point))
        else:
            self.run(item, paths, point)

    def show_all(self) -> None:
        paths = list(self.paths)
        blocked = bool(getattr(self.view, "blocked", False))
        self.close()
        if blocked:                                       # "Not on for these files": the centre leads to the switch
            file_ops.open_settings("files")
        else:
            file_ops.open_panel(paths)

    def customize(self) -> None:
        self.close()
        try:
            from mint.ui import file_wheel_editor
            file_wheel_editor.open_editor(self.paths)
        except Exception:
            log.exception("wheel editor")

    def _choose(self) -> None:
        panel = AppKit.NSOpenPanel.openPanel()
        panel.setCanChooseFiles_(True)
        panel.setCanChooseDirectories_(True)
        panel.setAllowsMultipleSelection_(True)
        panel.setPrompt_("Choose")
        AppKit.NSApp.activateIgnoringOtherApps_(True)
        if panel.runModal() == AppKit.NSModalResponseOK:
            chosen, _note = file_ops.clean_paths([str(u.path()) for u in panel.URLs()])
            if chosen:
                self.open(chosen, self.point)

    # --- asking for a value ------------------------------------------------------------------------------------------

    def _ask(self, item) -> None:
        """The centre turns into a small field with the hint as its placeholder; Return runs it."""
        self.asking = item
        view = self.view
        field = AppKit.NSTextField.alloc().initWithFrame_(AppKit.NSMakeRect(C - 46, C - 12, 92, 24))
        field.setPlaceholderString_(item.ask.split(",")[0].replace("e.g. ", "")[:22])
        field.setBezelStyle_(AppKit.NSTextFieldRoundedBezel)
        field.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        field.setAlignment_(AppKit.NSTextAlignmentCenter)
        field.setFocusRingType_(AppKit.NSFocusRingTypeNone)
        field.setTarget_(self.delegate)
        field.setAction_("ask:")
        field.setDelegate_(self.delegate)
        self.window.makeKeyAndOrderFront_(None)
        view.addSubview_(field)
        view.centre_name.setString_(item.label.rstrip("…"))
        view.centre_sub.setString_("Press Return")
        view.centre_icon.setOpacity_(0.0)
        self.field = field
        self.window.makeFirstResponder_(field)

    def cancel_ask(self) -> None:
        if self.field is not None:
            self.field.removeFromSuperview()
        self.field = self.asking = None
        if self.view is not None:
            self.view.centre_icon.setOpacity_(1.0)
            self.view.apply_state(animated=False)
            self.window.makeFirstResponder_(self.view)

    def submit_ask(self) -> None:
        item, field = self.asking, self.field
        text = " ".join(str(field.stringValue() or "").split()) if field is not None else ""
        if item is None or not text:
            return
        self.run(item, self.paths, self.point, extra={item.ask_key: text}, collapse=True)

    # --- doing it -----------------------------------------------------------------------------------------------------

    def run(self, item, paths, point, extra: dict | None = None, collapse: bool = False) -> None:
        """Start the job and hand over to the progress ring at the pointer."""
        paths, params = list(paths), {**item.params, **(extra or {})}
        if item.op == "merge":
            params["ordered"] = True                       # the order sheet's order is the merge order
        job = file_ops.Job(item.op, paths, params)
        point = point or AppKit.NSEvent.mouseLocation()

        def go() -> None:
            self.close()
            from mint.ui import file_toast
            file_toast.toast.follow(job, item, point)
        if collapse and self.view is not None:
            self.view.collapse(lambda: AppHelper.callAfter(go))
        else:
            go()


wheel = Wheel()
