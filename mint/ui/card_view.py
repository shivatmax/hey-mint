# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Draws a widget's card (mint/widgets/kit.py) and says what was pressed. One view for a whole widget, drawn only when its
card changed: a board of twelve widgets is twelve views, not two hundred labels.

    view = MintCardView.make(width, height)
    view.show(card)                       # blocks
    view.act = lambda do, value, final: …     # final: False while a slider is still being dragged
    view.say("It isn't there any more.")   # what went wrong, for a few seconds

Always light on black, as the notch is. Every button, slider and line is an element of its own for VoiceOver.
"""

from __future__ import annotations

import logging
import time

import AppKit
import objc
import Quartz
from PyObjCTools import AppHelper

from mint.ui import gfx, kinetics
from mint.widgets import arrange, kit

log = logging.getLogger("mint.ui.card_view")

PAD_X, PAD_Y, RADIUS = 11.0, 8.0, 14.0
SAY_FOR = 6.0                          # s a sentence about what went wrong stays
SLIDE_EVERY = 0.05                     # s between the values of a slider that is being dragged
AMBER = (1.0, 0.78, 0.40)
SMALL_W, SMALL_H = 100.0, 40.0         # a card narrower or lower than this is one small button (kit.Size.small)
_widths: dict = {}
_images: dict = {}
MOST_KEPT = 400


def _color(rgb, alpha: float = 1.0):
    return AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(rgb[0], rgb[1], rgb[2], alpha)


def _white(alpha: float):
    return AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(1, 1, 1, alpha)


def _font(size: str, bold: bool):
    points = arrange.FONT[size]
    weight = AppKit.NSFontWeightSemibold if bold else AppKit.NSFontWeightMedium if size in ("s", "m") else AppKit.NSFontWeightRegular
    if size in ("l", "xl"):                        # numbers mostly: they don't dance as they count
        font = AppKit.NSFont.monospacedDigitSystemFontOfSize_weight_(points, weight)
        rounded = font.fontDescriptor().fontDescriptorWithDesign_(AppKit.NSFontDescriptorSystemDesignRounded)
        return AppKit.NSFont.fontWithDescriptor_size_(rounded, points) or font if rounded is not None else font
    return AppKit.NSFont.monospacedDigitSystemFontOfSize_weight_(points, weight)


_fonts: dict = {}


def font(size: str, bold: bool):
    if (size, bold) not in _fonts:
        _fonts[size, bold] = _font(size, bold)
    return _fonts[size, bold]


def measure(words: str, size: str = "m", bold: bool = False) -> float:
    key = (words, size, bold)
    if key not in _widths:
        if len(_widths) > MOST_KEPT:
            _widths.clear()
        _widths[key] = float(AppKit.NSString.stringWithString_(words).sizeWithAttributes_(
            {AppKit.NSFontAttributeName: font(size, bold)}).width)
    return _widths[key]


def symbol(name: str, points: float, rgb=(1, 1, 1), alpha: float = 1.0):
    """An SF Symbol in one colour, or a window layout's picture ("layout:left_half"). None when there is none."""
    key = (name, round(points, 1), tuple(rgb), round(alpha, 2))
    if key in _images:
        return _images[key]
    if len(_images) > MOST_KEPT:
        _images.clear()
    color, image = _color(rgb, alpha), None
    if name.startswith("layout:"):
        from mint.ui import window_art
        try:
            plain = window_art.image(name[7:], points * 1.5)
        except KeyError:
            plain = None
        if plain is not None:
            def draw(rect):
                plain.drawInRect_(rect)
                color.set()
                AppKit.NSRectFillUsingOperation(rect, AppKit.NSCompositingOperationSourceAtop)
                return True
            image = AppKit.NSImage.imageWithSize_flipped_drawingHandler_(plain.size(), False, draw)
    else:
        image = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
        if image is not None:
            image = image.imageWithSymbolConfiguration_(
                AppKit.NSImageSymbolConfiguration.configurationWithPointSize_weight_(points, AppKit.NSFontWeightSemibold)
                .configurationByApplyingConfiguration_(AppKit.NSImageSymbolConfiguration.configurationWithPaletteColors_([color])))
    _images[key] = image
    return image


def app_image(bundle: str):
    key = ("app", bundle)
    if key not in _images:
        _images[key] = gfx.app_icon("bundle", bundle)
    return _images[key]


def draw_image(image, x: float, y: float, w: float, h: float, alpha: float = 1.0) -> None:
    """In the middle of a box, never larger than it (the view is flipped)."""
    if image is None:
        return
    size = image.size()
    scale = min(1.0, w / max(1.0, size.width), h / max(1.0, size.height))
    iw, ih = size.width * scale, size.height * scale
    image.drawInRect_fromRect_operation_fraction_respectFlipped_hints_(
        AppKit.NSMakeRect(x + (w - iw) / 2, y + (h - ih) / 2, iw, ih), AppKit.NSZeroRect,
        AppKit.NSCompositingOperationSourceOver, alpha, True, None)


def draw_words(words: str, x: float, y: float, w: float, h: float, size: str = "m", bold: bool = False, color=None,
               align: str = "", lines: int = 1) -> None:
    style = AppKit.NSMutableParagraphStyle.alloc().init()
    style.setAlignment_({"center": AppKit.NSTextAlignmentCenter, "right": AppKit.NSTextAlignmentRight}.get(
        align, AppKit.NSTextAlignmentNatural))
    style.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail if lines == 1 else AppKit.NSLineBreakByWordWrapping)
    text = AppKit.NSAttributedString.alloc().initWithString_attributes_(words, {
        AppKit.NSFontAttributeName: font(size, bold), AppKit.NSForegroundColorAttributeName: color or _white(0.94),
        AppKit.NSParagraphStyleAttributeName: style})
    text.drawWithRect_options_context_(AppKit.NSMakeRect(x, y, w, h), AppKit.NSStringDrawingUsesLineFragmentOrigin
                                       | AppKit.NSStringDrawingTruncatesLastVisibleLine, None)


def fill(x: float, y: float, w: float, h: float, radius: float, color) -> None:
    color.set()
    AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(AppKit.NSMakeRect(x, y, w, h), radius, radius).fill()


def shade(x: float, y: float, w: float, h: float, radius: float, rgb, top: float, end: float, angle: float = 35.0) -> None:
    """A rounded box from more of a colour (at the top left; angle 90: at the top) to less of it."""
    path = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(AppKit.NSMakeRect(x, y, w, h), radius, radius)
    AppKit.NSGradient.alloc().initWithStartingColor_endingColor_(_color(rgb, top), _color(rgb, end)).drawInBezierPath_angle_(path, angle)


def pads(w: float, h: float) -> tuple[float, float]:
    """The air around what is on a card of this size."""
    return (5.0, 3.0) if h < SMALL_H else (5.0, 5.0) if w < SMALL_W else (PAD_X, PAD_Y)


def draw_letter(words: str, x: float, y: float, side: float, points: float) -> None:
    """One letter or emoji in the middle of a square."""
    key = ("letter", round(points, 1))
    if key not in _fonts:
        plain = AppKit.NSFont.systemFontOfSize_weight_(points, AppKit.NSFontWeightBold)
        rounded = plain.fontDescriptor().fontDescriptorWithDesign_(AppKit.NSFontDescriptorSystemDesignRounded)
        _fonts[key] = AppKit.NSFont.fontWithDescriptor_size_(rounded, points) or plain if rounded is not None else plain
    text = AppKit.NSAttributedString.alloc().initWithString_attributes_(words, {
        AppKit.NSFontAttributeName: _fonts[key], AppKit.NSForegroundColorAttributeName: _white(1.0)})
    size = text.size()
    text.drawAtPoint_(AppKit.NSMakePoint(x + (side - size.width) / 2, y + (side - size.height) / 2))


def draw_face(b: dict, x: float, y: float, side: float) -> None:
    """The icon of something that opens (kit.launch), with its badge."""
    corner = side * 0.26
    image = gfx.picture(b["path"], 128) if b.get("path") else None
    if b.get("app"):
        art, more = app_image(b["app"]), side * 0.085               # (an app's icon has air around it: as large as the others)
        if art is None:
            draw_image(symbol("app.dashed", side * 0.6, (1, 1, 1), 0.5), x, y, side, side)
        else:
            art.drawInRect_fromRect_operation_fraction_respectFlipped_hints_(
                AppKit.NSMakeRect(x - more, y - more, side + 2 * more, side + 2 * more), AppKit.NSZeroRect,
                AppKit.NSCompositingOperationSourceOver, 1.0, True, None)
    elif image is not None:
        reps = image.representations()
        inset = side * 0.13 if len(reps) and reps[0].hasAlpha() else 0.0
        AppKit.NSGraphicsContext.saveGraphicsState()
        box = AppKit.NSMakeRect(x, y, side, side)
        AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(box, corner, corner).addClip()
        _white(0.97).set()
        AppKit.NSRectFill(box)
        image.drawInRect_fromRect_operation_fraction_respectFlipped_hints_(
            AppKit.NSInsetRect(box, inset, inset), AppKit.NSZeroRect, AppKit.NSCompositingOperationSourceOver, 1.0, True, None)
        AppKit.NSGraphicsContext.restoreGraphicsState()
    else:
        rgb, letter = kit.rgb(b.get("tint", ""), "teal"), b.get("letter", "")
        if letter and not letter.isascii() and not letter.isalnum():             # (an emoji has colours of its own)
            fill(x, y, side, side, corner, _color(rgb, 0.30))
            draw_letter(letter, x, y, side, side * 0.56)
        else:
            shade(x, y, side, side, corner, lighter(rgb, 0.05), 1.0, 1.0, 90.0)
            shade(x, y, side, side, corner, (0, 0, 0), 0.0, 0.24, 90.0)
            if letter:
                draw_letter(letter[:2], x, y, side, side * 0.52)
            else:
                draw_image(symbol(b.get("symbol") or "link", side * 0.44), x, y, side, side)
    small = max(12.0, side * 0.44)
    bx, by = x + side - small * 0.72, y + side - small * 0.72
    if b.get("badge"):
        fill(bx - 1.5, by - 1.5, small + 3, small + 3, (small + 3) / 2, _color((0.09, 0.09, 0.10)))
        draw_image(app_image(b["badge"]), bx, by, small, small)
    elif b.get("mark"):
        fill(bx - 1.5, by - 1.5, small + 3, small + 3, (small + 3) / 2, _color((0.09, 0.09, 0.10)))
        fill(bx, by, small, small, small / 2, _color(kit.rgb("blue")))
        draw_letter(b["mark"], bx, by, small, small * 0.62)


def lighter(rgb, by: float) -> tuple:
    return tuple(c + (1.0 - c) * by for c in rgb)


def fits(words: str, w: float) -> int:
    """How many lines of a button these words need: 1, 2, or 0 when they don't fit on two either."""
    if measure(words, "s", True) <= w:
        return 1
    said = words.split()
    for n in range(1, len(said)):
        if measure(" ".join(said[:n]), "s", True) <= w and measure(" ".join(said[n:]), "s", True) <= w:
            return 2
    return 0


class MintCardElement(AppKit.NSAccessibilityElement):
    """A button, slider or line of a card, for VoiceOver."""

    def accessibilityPerformPress(self):
        self.press()
        return True

    def accessibilityPerformIncrement(self):
        self.nudge(0.1)
        return True

    def accessibilityPerformDecrement(self):
        self.nudge(-0.1)
        return True


class MintCardView(AppKit.NSView):
    @objc.python_method
    @classmethod
    def make(cls, w: float, h: float, name: str = ""):
        view = cls.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, w, h))
        view.name, view.card, view.placed = name, None, []
        view.act = None                             # act(do, value, final)
        view.over = view.down = -1                  # the block under the pointer, and the one that is pressed
        view.slid = None                            # (do, value) of a slider in the user's hand
        view.slid_at = view.slid_until = 0.0
        view.words, view.words_until = "", 0.0
        view.own = None                             # a view of Mint's own instead of blocks (host)
        view.quiet = False                          # True: a picture of the widget, nothing on it can be pressed
        view.setWantsLayer_(True)
        view.setLayerContentsRedrawPolicy_(AppKit.NSViewLayerContentsRedrawOnSetNeedsDisplay)
        return view

    def isFlipped(self):
        return True

    def acceptsFirstMouse_(self, event):
        return True

    def hitTest_(self, point):
        return None if self.quiet else objc.super(MintCardView, self).hitTest_(point)

    # --- what is on it --------------------------------------------------------------------------------------------------------

    @objc.python_method
    def show(self, card: dict) -> None:
        """These blocks from now on. Nothing is drawn again when they are the same."""
        if card == self.card:
            return
        before, self.card = self.card, card
        if before is not None and self.window() is not None and shape(before) != shape(card) and not kinetics.reduce_motion():
            change = Quartz.CATransition.animation()
            change.setType_(Quartz.kCATransitionFade)
            change.setDuration_(0.18)
            self.layer().addAnimation_forKey_(change, "card")
        self.lay()

    @objc.python_method
    def host(self, view) -> None:
        """This view on the card, instead of blocks (None: blocks again)."""
        if self.own is not None:
            self.own.removeFromSuperview()
        self.own = view
        if view is not None:
            self.card, self.placed, self.over, self.down = None, [], -1, -1
            self.removeAllToolTips()
            self.addSubview_(view)
        self.setNeedsDisplay_(True)

    @objc.python_method
    def lay(self) -> None:
        size = self.bounds().size
        px, py = pads(size.width, size.height)
        self.placed = arrange.place(self.card, size.width - 2 * px, size.height - 2 * py, measure, px, py) if self.card is not None else []
        if self.over >= len(self.placed):
            self.over = -1
        self.removeAllToolTips()
        if not self.quiet:
            for n, one in enumerate(self.placed):
                if self.tip(n):
                    self.addToolTipRect_owner_userData_(AppKit.NSMakeRect(*one[1:]), self, None)
        self.setNeedsDisplay_(True)

    @objc.python_method
    def tip(self, n: int) -> str:
        block = self.placed[n].block
        if block["t"] == "line":
            return block["title"] if measure(block["title"]) > self.placed[n].w - 40 else ""
        return block.get("tip", "") if block.get("do") else ""

    def view_stringForToolTip_point_userData_(self, view, tag, point, data):
        n = self.at(point)
        return self.words or (self.tip(n) if n >= 0 else "")

    def setFrameSize_(self, size):
        old = self.frame().size
        objc.super(MintCardView, self).setFrameSize_(size)
        if (old.width, old.height) != (size.width, size.height) and getattr(self, "card", None) is not None:
            self.lay()

    @objc.python_method
    def say(self, words: str) -> None:
        self.words, self.words_until = words, time.monotonic() + SAY_FOR
        self.setNeedsDisplay_(True)
        if words:
            AppHelper.callLater(SAY_FOR + 0.1, self.hush)
            if not kinetics.reduce_motion() and self.layer() is not None:
                kinetics.shake(self.layer(), 3, 0.35)

    @objc.python_method
    def hush(self) -> None:
        if self.words and time.monotonic() >= self.words_until:
            self.words = ""
            self.setNeedsDisplay_(True)

    # --- drawing ----------------------------------------------------------------------------------------------------------------

    def drawRect_(self, rect):
        size = self.bounds().size
        fill(0, 0, size.width, size.height, RADIUS, _white(0.075))
        if self.card is not None and self.card.get("wash"):
            shade(0, 0, size.width, size.height, RADIUS, kit.rgb(self.card["wash"]), 0.24, 0.07)
        elif self.own is not None:                  # (Mint's own view: a little of Mint's light on it)
            shade(0, 0, size.width, size.height, RADIUS, gfx.accent(), 0.11, 0.015, 90.0)
        for n, one in enumerate(self.placed):
            try:
                getattr(self, "draw_" + one.block["t"])(one.block, one.x, one.y, one.w, one.h, n == self.over, n == self.down)
            except Exception:
                log.debug("block %s", one.block.get("t"), exc_info=True)
        if self.words:
            if size.width < SMALL_W:                # (no room to say it: a sign, its tip has the words)
                fill(0, 0, size.width, size.height, RADIUS, _color((0.13, 0.11, 0.08), 0.97))
                draw_image(symbol("exclamationmark.triangle.fill", 14, AMBER), 0, 0, size.width, size.height)
                return
            tall = min(size.height, 38.0 if measure(self.words, "s") > size.width - 20 else 24.0)
            fill(0, size.height - tall, size.width, tall, min(RADIUS, tall / 2), _color((0.13, 0.11, 0.08), 0.97))
            draw_words(self.words, 10, size.height - tall + 5, size.width - 20, tall - 8, "s", False, _color(AMBER), "center", 2)

    @objc.python_method
    def draw_text(self, b, x, y, w, h, over, down):
        color = _color(kit.rgb(b["tint"])) if b.get("tint") else _white(0.55 if b.get("dim") else 0.94)
        draw_words(b["words"], x, y, w, h, b.get("size", "m"), b.get("bold", False), color, b.get("align", ""),
                   int(b.get("lines", 1)))

    @objc.python_method
    def draw_icon(self, b, x, y, w, h, over, down):
        if b.get("app"):
            draw_image(app_image(b["app"]), x, y, w, h)
        elif b.get("symbol"):
            draw_image(symbol(b["symbol"], arrange.ICON[b.get("size", "m")] * 0.82, kit.rgb(b.get("tint", ""))), x, y, w, h)

    @objc.python_method
    def draw_picture(self, b, x, y, w, h, over, down):
        box = AppKit.NSMakeRect(x, y, w, h)
        AppKit.NSGraphicsContext.saveGraphicsState()
        AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(box, w * 0.17, w * 0.17).addClip()
        image = gfx.picture(b["path"], 192) if b.get("path") else None
        if image is not None:
            size = image.size()                     # it fills the square; what is longer is cut off evenly
            side = min(size.width, size.height) or 1.0
            image.drawInRect_fromRect_operation_fraction_respectFlipped_hints_(
                box, AppKit.NSMakeRect((size.width - side) / 2, (size.height - side) / 2, side, side),
                AppKit.NSCompositingOperationSourceOver, 1.0, True, None)
        else:
            _color((0.98, 0.56, 0.66), 0.28).set()
            AppKit.NSRectFillUsingOperation(box, AppKit.NSCompositingOperationSourceOver)
            draw_image(symbol(b.get("symbol") or "photo", w * 0.36, (1, 1, 1), 0.85), x, y, w, h)
        if over and b.get("do"):
            _white(0.14).set()
            AppKit.NSRectFillUsingOperation(box, AppKit.NSCompositingOperationSourceOver)
        AppKit.NSGraphicsContext.restoreGraphicsState()

    @objc.python_method
    def draw_button(self, b, x, y, w, h, over, down):
        on, words, name = b.get("on", False), b.get("title", ""), b.get("symbol", "")
        rgb = kit.rgb(b.get("tint", ""))
        round_one = not words and abs(w - h) < 6
        radius = min(w, h) / 2 if round_one else min(11.0, h / 2)
        if on:
            fill(x, y, w, h, radius, _color(rgb, 0.92 if not over else 1.0))
        elif b.get("soft"):
            fill(x, y, w, h, radius, _color(rgb, 0.52 if down else 0.40 if over else 0.27))
        elif not b.get("plain") or over or down:
            fill(x, y, w, h, radius, _white(0.22 if down else 0.15 if over else 0.09))
        light = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]
        ink = (0.06, 0.07, 0.09) if on and light > 0.62 else (1.0, 1.0, 1.0)
        mark = ink if on else lighter(rgb, 0.45) if b.get("soft") else rgb
        if b.get("app"):
            side = min(w, h, 44.0) * (1.0 if over and not down else 0.92)
            draw_image(app_image(b["app"]) or symbol("app.dashed", 18, (1, 1, 1), 0.5), x + (w - side) / 2, y + (h - side) / 2,
                       side, side)
            return
        if not words or name and w < (44 if h >= 46 else 56):
            art = symbol(name, min(17.0, h * 0.46 if round_one else h * 0.38), mark, 0.95) if name else None
            draw_image(art, x, y, w, h)
            return
        color = _color(ink, 0.94)
        if name and h >= 46:
            lines = fits(words, w - 6)
            if not lines and b.get("tip") and w < 84:
                draw_image(symbol(name, 17, mark), x, y, w, h)                     # (better than "Compre…": its tip has the name)
                return
            tall, gap = 13.0 * max(1, lines), 1.0 if lines == 2 and h < 58 else 4.0
            top = y + (h - 17 - gap - tall) / 2
            draw_image(symbol(name, 13.5, mark), x, top, w, 17)
            draw_words(words, x + 3, top + 17 + gap, w - 6, tall + 2, "s", True, color, "center", max(1, lines))
            return
        if name and b.get("tip") and measure(words, "s", True) > w - 28:
            draw_image(symbol(name, min(14.0, h * 0.6), mark), x, y, w, h)         # (better than "Dar…": its tip has the name)
            return
        wide = min(measure(words, "s", True) + 1, w - 12 - (18 if name else 0))
        left = x + (w - wide - (18 if name else 0)) / 2
        if name:
            draw_image(symbol(name, 10.5, mark), left, y, 14, h)
            left += 18
        draw_words(words, left, y + (h - 14) / 2, wide + 2, 15, "s", True, color)

    @objc.python_method
    def draw_tile(self, b, x, y, w, h, over, down):
        side = min(w, h)
        x, y = x + (w - side) / 2, y + (h - side) / 2
        rgb = kit.rgb(b.get("tint", ""), "grey")
        fill(x, y, side, side, side * 0.27, _color(rgb))
        shade(x, y, side, side, side * 0.27, (1, 1, 1), 0.22 if over and b.get("do") and not down else 0.12, 0.0)
        draw_image(symbol(b.get("symbol") or "square", side * 0.46), x, y, side, side)

    @objc.python_method
    def level(self, b) -> float:
        """Where a slider's knob is: in the user's hand, or as the card says."""
        if self.slid is not None and self.slid[0] == b["do"]:
            return self.slid[1]
        return b["value"]

    @objc.python_method
    def draw_slider(self, b, x, y, w, h, over, down):
        rgb, value = kit.rgb(b.get("tint", ""), "mint"), self.level(b)
        thick, knob = (7.0, 15.0) if over or down else (5.0, 12.0)
        fill(x, y + (h - thick) / 2, w, thick, thick / 2, _white(0.16))
        at = x + knob / 2 + (w - knob) * value
        fill(x, y + (h - thick) / 2, max(thick, at - x), thick, thick / 2, _color(rgb))
        fill(at - knob / 2, y + (h - knob) / 2, knob, knob, knob / 2, _white(1.0))

    @objc.python_method
    def draw_bar(self, b, x, y, w, h, over, down):
        fill(x, y, w, h, h / 2, _white(0.14))
        if b["value"] > 0:
            fill(x, y, max(h, w * b["value"]), h, h / 2, _color(kit.rgb(b.get("tint", ""), "mint")))

    @objc.python_method
    def draw_ring(self, b, x, y, w, h, over, down):
        thick = max(3.0, w * 0.1)
        center, radius = AppKit.NSMakePoint(x + w / 2, y + h / 2), (w - thick) / 2
        for start, end, color in ((0, 360, _white(0.14)), (-90, -90 + 360 * b["value"], _color(kit.rgb(b.get("tint", ""), "mint")))):
            if end - start < 1:
                continue
            path = AppKit.NSBezierPath.bezierPath()
            path.appendBezierPathWithArcWithCenter_radius_startAngle_endAngle_clockwise_(center, radius, start, end, False)
            path.setLineWidth_(thick)
            path.setLineCapStyle_(AppKit.NSLineCapStyleRound)
            color.set()
            path.stroke()
        if b.get("symbol"):
            draw_image(symbol(b["symbol"], w * 0.27, kit.rgb(b.get("tint", ""))), x, y, w, h)
        elif b.get("words"):
            draw_words(b["words"], x, y + (h - 14) / 2, w, 15, "s", True, None, "center")

    @objc.python_method
    def draw_launch(self, b, x, y, w, h, over, down):
        rgb, timed, sub = kit.rgb(b.get("tint", ""), "mint"), "left" in b, b.get("sub", "")
        radius = min(12.0, h / 2)
        if timed and sub:                           # (its time is now: it stands out)
            shade(x, y, w, h, radius, rgb, 0.46 if down else 0.38 if over else 0.30, 0.20 if over else 0.12)
        elif sub or over or down:
            fill(x, y, w, h, radius, _white(0.22 if down else 0.14 if over else 0.08))
        grow = 1.0 if over and not down else 0.95
        if h < 30:                                  # one line: the icon, its name, and until when if there is room
            quiet = _color(AMBER) if b.get("soon") else _color(lighter(rgb, 0.55), 0.95) if timed else _white(0.55)
            b = {**b, "badge": "", "mark": ""}      # (they would hide an icon as small as this)
            if timed and not sub:
                shade(x, y, w, h, radius, rgb, 0.46 if down else 0.38 if over else 0.30, 0.20 if over else 0.12)
            side, name = min(19.0, h - 3) * grow, measure(b["title"], "s" if w < SMALL_W else "m", True)
            if w < SMALL_W and name > w - side - 9:  # (its name doesn't fit: its tip has it)
                draw_face(b, x + (w - side) / 2, y + (h - side) / 2, side)
                return
            wide = min(w - side - 9, name + 2)
            left = x + 3 if w >= SMALL_W else x + (w - side - 5 - wide) / 2
            draw_face(b, left, y + (h - side) / 2, side)
            short = sub.partition(" · ")[0]
            draw_words(b["title"], left + side + 6, y + (h - 15) / 2, wide, 16, "s" if w < SMALL_W else "m", True)
            room = measure(short, "s")
            if short and room < w - side - wide - 18:
                draw_words(short, x + w - room - 6, y + (h - 14) / 2, room + 2, 15, "s", False, quiet)
            return
        if not sub:                                 # small: the icon, its name under it
            named = h >= 44 and w >= 34
            side = min(34.0, w - 4, h - (17 if named else 4)) * grow
            top = y + (h - side - (15 if named else 0)) / 2
            if timed and w >= 50 and h >= 50:       # (alone on its card)
                shade(x, y, w, h, radius, rgb, 0.46 if down else 0.38 if over else 0.30, 0.20 if over else 0.12)
            draw_face(b, x + (w - side) / 2, top, side)
            if named:
                draw_words(b["title"], x + 1, y + h - 14, w - 2, 14, "s", timed, _color(lighter(rgb, 0.5)) if timed else _white(0.85), "center")
            return
        roomy = h >= 84 and w >= 90
        tile = min(34.0 if w >= 140 else 31.0, h - 9)
        room = w - 20 if roomy else w - 16 - tile
        if " · " in sub and measure(sub, "s") > room:                    # (half a word more says nothing)
            sub = sub.partition(" · ")[0]
        quiet = _color(AMBER) if b.get("soon") else _color(lighter(rgb, 0.55), 0.95) if timed else _white(0.55)
        if roomy:                                   # the icon over the words
            side = min(42.0, h - 58)
            draw_face(b, x + 11, y + 11, side)
            draw_words(b["title"], x + 11, y + h - 43, w - 20, 17, "m", True)
            draw_words(sub, x + 11, y + h - 26, w - 20, 15, "s", False, quiet)
        else:
            side = tile * grow
            draw_face(b, x + 6 + (tile - side) / 2, y + (h - side) / 2, side)
            left, two = x + tile + 13, h >= 32
            draw_words(b["title"], left, y + (h - (31 if two else 16)) / 2, x + w - left - 3, 17, "m", True)
            if two:
                draw_words(sub, left, y + (h - 31) / 2 + 16, x + w - left - 3, 15, "s", False, quiet)
        if timed:                                   # how much of its time is left
            fill(x + 10, y + h - 4, w - 20, 1.6, 0.8, _white(0.14))
            fill(x + 10, y + h - 4, max(2.0, (w - 20) * b["left"]), 1.6, 0.8, _color(AMBER) if b.get("soon") else _color(rgb))

    @objc.python_method
    def draw_line(self, b, x, y, w, h, over, down):
        rgb, done = kit.rgb(b.get("tint", "")), b.get("tick")
        if over and b.get("do"):
            fill(x - 5, y, w + 10, h, 7, _white(0.16 if down else 0.09))
        left, right = x, x + w
        if done is not None:
            draw_image(symbol("checkmark.circle.fill" if done or down else "circle", 12.5, kit.rgb("mint") if done or over else (1, 1, 1),
                              1.0 if done or over else 0.55), left, y, 15, h)
            left += 21
        elif b.get("app"):
            draw_image(app_image(b["app"]), left, y, 16, h)
            left += 22
        elif b.get("symbol"):
            dot = b["symbol"] == "circle.fill"
            draw_image(symbol(b["symbol"], 6.0 if dot else 10.5, rgb, 1.0 if b.get("tint") else 0.7), left, y, 9 if dot else 15, h)
            left += 15 if dot else 21
        if b.get("side"):
            wide = min(measure(b["side"], "s") + 2, w * 0.5)
            draw_words(b["side"], right - wide, y + (h - 14) / 2, wide, 15, "s", False,
                       _color(rgb) if b.get("tint") in ("red", "amber") else _white(0.5), "right")
            right -= wide + 6
        if b.get("sub") and h >= 28:
            top = y + (h - 30) / 2
            draw_words(b["title"], left, top, right - left, 16, "m")
            draw_words(b["sub"], left, top + 16, right - left, 15, "s", False, _white(0.5))
        else:
            draw_words(b["title"], left, y + (h - 16) / 2, right - left, 17, "m")

    # --- the pointer ----------------------------------------------------------------------------------------------------------------

    @objc.python_method
    def at(self, point) -> int:
        """The block that can be pressed at this point, or -1."""
        for n, one in enumerate(self.placed):
            if one.block.get("do") and one.x - 3 <= point.x <= one.x + one.w + 3 and one.y - 2 <= point.y <= one.y + one.h + 2:
                return n
        return -1

    def updateTrackingAreas(self):
        for area in list(self.trackingAreas()):
            if area.owner() is self:
                self.removeTrackingArea_(area)
        self.addTrackingArea_(AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(), AppKit.NSTrackingMouseEnteredAndExited | AppKit.NSTrackingMouseMoved | AppKit.NSTrackingActiveAlways
            | AppKit.NSTrackingInVisibleRect, self, None))
        objc.super(MintCardView, self).updateTrackingAreas()

    @objc.python_method
    def spot(self, event):
        return self.convertPoint_fromView_(event.locationInWindow(), None)

    @objc.python_method
    def hover(self, n: int) -> None:
        if n != self.over:
            self.over = n
            self.setNeedsDisplay_(True)

    def mouseMoved_(self, event):
        if not self.quiet:
            self.hover(self.at(self.spot(event)))

    def mouseEntered_(self, event):
        self.mouseMoved_(event)

    def mouseExited_(self, event):
        self.hover(-1)

    def mouseDown_(self, event):
        n = self.at(self.spot(event))
        self.down = self.over = n
        self.pressed = same(self.placed[n].block) if n >= 0 else None
        self.setNeedsDisplay_(True)
        if n >= 0 and self.placed[n].block["t"] == "slider":
            self.slide(self.spot(event), False)

    def mouseDragged_(self, event):
        n = self.down
        if n < 0 or n >= len(self.placed) or same(self.placed[n].block) != self.pressed:
            return
        if self.placed[n].block["t"] == "slider":
            self.slide(self.spot(event), False)
        else:
            self.hover(n if self.at(self.spot(event)) == n else -1)

    def mouseUp_(self, event):
        n, self.down = self.down, -1
        self.setNeedsDisplay_(True)
        if n < 0 or n >= len(self.placed) or same(self.placed[n].block) != self.pressed:
            return                                  # (the card changed under the finger: this is something else now)
        if self.placed[n].block["t"] == "slider":
            self.slide(self.spot(event), True, n)
        elif self.at(self.spot(event)) == n:
            self.press(self.placed[n].block)

    def menuForEvent_(self, event):
        n = -1 if self.quiet else self.at(self.spot(event))
        more = self.placed[n].block.get("more") if n >= 0 else None
        if not more:
            return objc.super(MintCardView, self).menuForEvent_(event)
        menu = AppKit.NSMenu.alloc().initWithTitle_("")
        for title, do, value in more:
            item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, "picked:", "")
            item.setTarget_(self)
            item.setRepresentedObject_([do, value])
            menu.addItem_(item)
        return menu

    @objc.python_method
    def act_on(self, do: str, value: str) -> bool:
        if self.act is not None:
            self.act(do, value, True)
        return self.act is not None

    def picked_(self, item):
        do, value = item.representedObject()
        self.act_on(str(do), str(value))

    @objc.python_method
    def slide(self, point, final: bool, n: int | None = None) -> None:
        one = self.placed[self.down if n is None else n]
        value = max(0.0, min(1.0, (point.x - one.x - 7) / max(1.0, one.w - 14)))
        self.slide_to(one.block, value, final)

    @objc.python_method
    def slide_to(self, block, value: float, final: bool) -> None:
        now = time.monotonic()
        self.slid = (block["do"], value)
        self.setNeedsDisplay_(True)
        if final:                                   # the knob stays where it was let go until the Mac's answer is in
            self.slid_until = now + 1.2
            AppHelper.callLater(1.3, self.let_go)
        if final or now - self.slid_at >= SLIDE_EVERY:
            self.slid_at = now
            if self.act is not None:
                self.act(block["do"], value, final)

    @objc.python_method
    def let_go(self) -> None:
        if self.slid is not None and self.down < 0 and time.monotonic() >= self.slid_until:
            self.slid = None
            self.setNeedsDisplay_(True)

    @objc.python_method
    def press(self, block) -> None:
        from mint.ui import feel
        feel.haptic("alignment")
        if self.act is not None:
            self.act(block["do"], block.get("value"), True)

    # --- VoiceOver -------------------------------------------------------------------------------------------------------------------

    def isAccessibilityElement(self):
        return True

    def accessibilityRole(self):
        return AppKit.NSAccessibilityGroupRole

    def accessibilityLabel(self):
        words = [one.block.get("words", "") for one in self.placed if one.block["t"] in ("text", "ring")]
        return ", ".join(filter(None, [self.name, *words]))

    def accessibilityChildren(self):
        if self.quiet:
            return []
        if self.own is not None:
            return AppKit.NSAccessibilityUnignoredChildrenForOnlyChild(self.own)
        out, tall = [], self.bounds().size.height
        for one in self.placed:
            b = one.block
            if not b.get("do") and b["t"] != "line":
                continue
            role = AppKit.NSAccessibilitySliderRole if b["t"] == "slider" else AppKit.NSAccessibilityCheckBoxRole \
                if "tick" in b else AppKit.NSAccessibilityButtonRole if b.get("do") else AppKit.NSAccessibilityStaticTextRole
            label = ", ".join(filter(None, (b.get("title") or b.get("tip") or b["do"], b.get("sub"), b.get("side"))))
            element = MintCardElement.alloc().init()
            element.setAccessibilityRole_(role)
            element.setAccessibilityLabel_(label)
            element.setAccessibilityParent_(self)
            element.setAccessibilityFrameInParentSpace_(AppKit.NSMakeRect(one.x, tall - one.y - one.h, one.w, one.h))
            if b["t"] == "slider":
                element.setAccessibilityValue_(f"{self.level(b):.0%}")
                element.nudge = lambda by, b=b: self.slide_to(b, max(0.0, min(1.0, self.level(b) + by)), True)
            elif "tick" in b or b.get("on"):
                element.setAccessibilityValue_(AppKit.NSNumber.numberWithBool_(bool(b.get("tick") or b.get("on"))))
            if b.get("more"):
                element.setAccessibilityCustomActions_([
                    AppKit.NSAccessibilityCustomAction.alloc().initWithName_handler_(title, lambda do=do, value=value: self.act_on(do, value))
                    for title, do, value in b["more"]])
            element.press = lambda b=b: b.get("do") and b["t"] != "slider" and self.press(b)
            out.append(element)
        return out


def same(block) -> tuple:
    """What a press does: a block with the same is the same thing to press."""
    return block["t"], block.get("do"), None if block["t"] == "slider" else block.get("value")


def shape(card) -> tuple:
    """What makes a card look like another one: its blocks and songs, not its numbers."""
    if card["t"] in ("row", "column", "grid", "listing"):
        return (card["t"], *map(shape, card["items"]))
    return (card["t"], card.get("path"), card.get("title") if card["t"] in ("line", "launch") else None)
