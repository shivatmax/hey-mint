# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The look the File Actions windows share (the wheel, its editor, the panel, the order sheet): the colour of each
group of actions, tinted SF Symbols, and the action chip - a small layer-backed button with a faint fill, a hover
and a press state, a focus ring and an accessibility label.

Light: AppKit and look only (Mint Lite keeps the panel loaded)."""

from __future__ import annotations

import AppKit
import objc

from mint.ui import look

CHIP_H = 28
CHIP_RADIUS = 8

# Convert = blue, Make smaller = teal, Pages = orange, Edit = pink, Smart = purple, Files = gray.
GROUP_COLORS = {"Convert to": "systemBlueColor", "Make smaller": "systemTealColor", "Pages": "systemOrangeColor",
                "Edit": "systemPinkColor", "Smart": "systemPurpleColor", "Files": "systemGrayColor"}
GROUP_TITLES = {"Smart": "Smart ✦"}


def group_color(group: str):
    return getattr(AppKit.NSColor, GROUP_COLORS.get(group, "systemGrayColor"))()


def group_rgb(group: str, dark: bool) -> tuple:
    """The group's colour as (r, g, b) for light or dark."""
    return _resolve(group_color(group), dark)


def appearance(dark: bool):
    return AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameDarkAqua if dark
                                                else AppKit.NSAppearanceNameAqua)


def _resolve(color, dark: bool) -> tuple:
    out = []

    def pick():
        c = color.colorUsingColorSpace_(AppKit.NSColorSpace.sRGBColorSpace())
        out.append((c.redComponent(), c.greenComponent(), c.blueComponent(), c.alphaComponent()) if c is not None
                   else (0.5, 0.5, 0.5, 1.0))
    try:
        appearance(dark).performAsCurrentDrawingAppearance_(pick)
    except Exception:
        pick()
    return out[0][:3]


def cg_rgba(rgb: tuple, alpha: float = 1.0):
    import Quartz
    return Quartz.CGColorCreateGenericRGB(rgb[0], rgb[1], rgb[2], alpha)


def label_rgb(dark: bool, secondary: bool = False, tertiary: bool = False) -> tuple:
    color = (AppKit.NSColor.tertiaryLabelColor() if tertiary else
             AppKit.NSColor.secondaryLabelColor() if secondary else AppKit.NSColor.labelColor())
    return _resolve(color, dark)


def symbol(name: str, size: float = 14, weight=AppKit.NSFontWeightMedium, rgb: tuple | None = None,
           description: str | None = None, under: tuple | None = None):
    """An SF Symbol image (tinted when rgb is given; `under`: the colour of the disc a "….fill" symbol sits on, with
    rgb as its mark), or None where the symbol doesn't exist."""
    image = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, description)
    if image is None:
        return None
    config = AppKit.NSImageSymbolConfiguration.configurationWithPointSize_weight_(size, weight)
    if rgb is not None:
        tint = AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(rgb[0], rgb[1], rgb[2], 1.0)
        colours = [tint]
        if under is not None:
            colours.append(AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(under[0], under[1], under[2], 1.0))
        config = config.configurationByApplyingConfiguration_(
            AppKit.NSImageSymbolConfiguration.configurationWithPaletteColors_(colours))
    return image.imageWithSymbolConfiguration_(config)


def cg_image(image, scale: float = 2.0):
    """A CGImage of an NSImage (symbols included), drawn at `scale` x its size, for CALayer contents; None if it
    can't be made."""
    if image is None:
        return None
    w, h = max(1, int(image.size().width * scale + 0.5)), max(1, int(image.size().height * scale + 0.5))
    rep = AppKit.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, w, h, 8, 4, True, False, AppKit.NSCalibratedRGBColorSpace, 0, 0)
    context = AppKit.NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep)
    AppKit.NSGraphicsContext.saveGraphicsState()
    AppKit.NSGraphicsContext.setCurrentContext_(context)
    image.drawInRect_fromRect_operation_fraction_(AppKit.NSMakeRect(0, 0, w, h), AppKit.NSZeroRect,
                                                  AppKit.NSCompositingOperationSourceOver, 1.0)
    AppKit.NSGraphicsContext.restoreGraphicsState()
    return rep.CGImage()


def fill_for(dark: bool, hover: bool = False, press: bool = False) -> tuple:
    """(rgb, alpha) of a chip: white 6% in dark and black 5% in light; +4% hovered; a bit more pressed."""
    base = 0.06 if dark else 0.05
    alpha = base + (0.04 if hover else 0.0) + (0.03 if press else 0.0)
    return ((1.0, 1.0, 1.0) if dark else (0.0, 0.0, 0.0)), alpha


class Chip(AppKit.NSView):
    """A button with an icon tinted by its group and a label in the primary colour.

    chip = make_chip("Word", "doc.text", "Convert to", on_click)"""

    def isFlipped(self):
        return True

    def acceptsFirstResponder(self):
        return bool(getattr(self, "enabled", True))

    def acceptsFirstMouse_(self, event):
        return True

    def wantsUpdateLayer(self):
        return True

    def isOpaque(self):
        return False

    def hitTest_(self, point):
        local = self.convertPoint_fromView_(point, self.superview())
        return self if AppKit.NSPointInRect(local, self.bounds()) else None

    # --- states ------------------------------------------------------------------------------------------------

    def updateLayer(self):
        dark = look.dark(self)
        enabled = getattr(self, "enabled", True)
        rgb, alpha = fill_for(dark, getattr(self, "hovered", False) and enabled, getattr(self, "pressed", False))
        layer = self.layer()
        layer.setCornerRadius_(getattr(self, "radius", CHIP_RADIUS))
        layer.setCornerCurve_("continuous")
        layer.setBackgroundColor_(cg_rgba(rgb, alpha))
        accent = getattr(self, "accent", False)
        if accent:
            layer.setBackgroundColor_(look.cg(AppKit.NSColor.controlAccentColor().colorWithAlphaComponent_(
                1.0 if enabled else 0.35), self))
        self._tint()

    def _tint(self):
        dark = look.dark(self)
        icon = getattr(self, "icon_view", None)
        if icon is not None and getattr(self, "symbol_name", ""):
            if getattr(self, "accent", False):
                rgb = (1.0, 1.0, 1.0)
            else:
                rgb = group_rgb(self.group, dark)
            icon.setImage_(symbol(self.symbol_name, 12, AppKit.NSFontWeightSemibold, rgb, self.title))
            icon.setAlphaValue_(1.0 if getattr(self, "enabled", True) and not getattr(self, "muted", False) else 0.4)
        label = getattr(self, "label_view", None)
        if label is not None:
            if getattr(self, "accent", False):
                label.setTextColor_(AppKit.NSColor.whiteColor().colorWithAlphaComponent_(
                    1.0 if getattr(self, "enabled", True) else 0.6))
            else:
                label.setTextColor_(AppKit.NSColor.labelColor() if getattr(self, "enabled", True)
                                    and not getattr(self, "muted", False) else AppKit.NSColor.tertiaryLabelColor())

    def viewDidChangeEffectiveAppearance(self):
        self.setNeedsDisplay_(True)
        self._tint()

    def updateTrackingAreas(self):
        objc.super(Chip, self).updateTrackingAreas()
        for area in list(self.trackingAreas()):
            self.removeTrackingArea_(area)
        self.addTrackingArea_(AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(), AppKit.NSTrackingMouseEnteredAndExited | AppKit.NSTrackingActiveAlways
            | AppKit.NSTrackingInVisibleRect, self, None))

    def mouseEntered_(self, event):
        self.hovered = True
        self.setNeedsDisplay_(True)

    def mouseExited_(self, event):
        self.hovered = False
        self.pressed = False
        self.scaleTo_(1.0)
        self.setNeedsDisplay_(True)

    def mouseDownCanMoveWindow(self):
        return False                      # a press on a chip is the chip's (a drag moves the action, never the window)

    def mouseDragged_(self, event):
        handler = getattr(self, "drag_handler", None)
        if handler is None or not getattr(self, "enabled", True):
            return
        start = getattr(self, "down_at", None)
        here = event.locationInWindow()
        if not getattr(self, "dragging", False) and start is not None and \
                (here.x - start.x) ** 2 + (here.y - start.y) ** 2 < 25:
            return
        if not getattr(self, "dragging", False):
            self.dragging = True
            self.pressed = False
            self.scaleTo_(1.0)
            self.setNeedsDisplay_(True)
        handler("move", event)

    def mouseDown_(self, event):
        if not getattr(self, "enabled", True):
            return
        self.dragging = False
        self.down_at = event.locationInWindow()
        self.pressed = True
        self.scaleTo_(0.97)
        self.setNeedsDisplay_(True)
        self.window().makeFirstResponder_(self)

    def mouseUp_(self, event):
        if getattr(self, "dragging", False):
            self.dragging = False
            handler = getattr(self, "drag_handler", None)
            if handler is not None:
                handler("end", event)
            return
        was = getattr(self, "pressed", False)
        self.pressed = False
        self.scaleTo_(1.0)
        self.setNeedsDisplay_(True)
        point = self.convertPoint_fromView_(event.locationInWindow(), None)
        if was and AppKit.NSPointInRect(point, self.bounds()):
            self.press()

    def keyDown_(self, event):
        if event.characters() in (" ", "\r") and getattr(self, "enabled", True):
            self.press()
        else:
            objc.super(Chip, self).keyDown_(event)

    def press(self):
        handler = getattr(self, "on_click", None)
        if handler is not None and getattr(self, "enabled", True):
            handler()

    def scaleTo_(self, value) -> None:
        """Press: the chip shrinks to 0.97 about its centre (Core Animation: the layer's anchor is its corner, so the
        scale carries the matching shift)."""
        layer = self.layer()
        if layer is None:
            return
        import Quartz
        w, h = self.bounds().size.width, self.bounds().size.height
        layer.setAffineTransform_(Quartz.CGAffineTransformMake(value, 0, 0, value, w / 2 * (1 - value),
                                                               h / 2 * (1 - value)))

    # --- focus ring and accessibility ----------------------------------------------------------------------------

    def drawFocusRingMask(self):
        r = getattr(self, "radius", CHIP_RADIUS)
        AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(self.bounds(), r, r).fill()

    def focusRingMaskBounds(self):
        return self.bounds()

    def accessibilityRole(self):
        return AppKit.NSAccessibilityButtonRole

    def accessibilityLabel(self):
        return self.title

    def isAccessibilityElement(self):
        return True

    def accessibilityPerformPress(self):
        self.press()
        return True


def make_chip(title: str, symbol_name: str, group: str, on_click, enabled: bool = True, accent: bool = False,
              height: float = CHIP_H, pill: bool = False):
    chip = Chip.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 80, height))
    chip.title, chip.symbol_name, chip.group, chip.on_click = title, symbol_name, group, on_click
    chip.enabled, chip.accent, chip.hovered, chip.pressed = enabled, accent, False, False
    chip.radius = height / 2 if pill else CHIP_RADIUS
    chip.setWantsLayer_(True)
    chip.setFocusRingType_(AppKit.NSFocusRingTypeDefault)
    x = 10.0 if symbol_name else 11.0
    chip.icon_view = None
    if symbol_name:
        icon = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(x, (height - 16) / 2, 16, 16))
        icon.setImageScaling_(AppKit.NSImageScaleProportionallyDown)
        chip.addSubview_(icon)
        chip.icon_view = icon
        x += 21
    label = AppKit.NSTextField.labelWithString_(title)
    label.setFont_(AppKit.NSFont.systemFontOfSize_weight_(12, AppKit.NSFontWeightMedium))
    label.setLineBreakMode_(AppKit.NSLineBreakByClipping)
    label.sizeToFit()
    lw = label.frame().size.width
    label.setFrame_(AppKit.NSMakeRect(x, (height - label.frame().size.height) / 2, lw, label.frame().size.height))
    chip.addSubview_(label)
    chip.label_view = label
    chip.setFrameSize_(AppKit.NSMakeSize(x + lw + 11, height))
    chip.setAccessibilityLabel_(title)
    chip._tint()
    return chip


def chip_flow(view, chips: list, x0: float, y: float, right: float, gap: float = 6.0) -> float:
    """Place chips left to right, wrapping; -> the y below them."""
    x, row = x0, 0.0
    for chip in chips:
        w, h = chip.frame().size.width, chip.frame().size.height
        if x > x0 and x + w > right:
            x, y = x0, y + row + gap
            row = 0.0
        chip.setFrameOrigin_((x, y))
        view.addSubview_(chip)
        x += w + gap
        row = max(row, h)
    return y + row
