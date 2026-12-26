# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Colours, themes, icons: shared by the HUD and the on-screen effects."""

from __future__ import annotations

import functools
import logging
import time
import weakref

import AppKit
import objc

from mint.core import nudge, powerstate, prefs

log = logging.getLogger("mint.ui.gfx")

GREY = (0.55, 0.57, 0.60)
RED = (1.00, 0.35, 0.35)
GREEN = (0.30, 0.85, 0.50)

# theme -> colours for the live states, and the accent used by effects.
THEMES = {
    "blue":   {"awake": (0.30, 0.62, 1.00), "thinking": (0.66, 0.55, 0.98),
               "working": (0.96, 0.65, 0.14), "speaking": (0.20, 0.83, 0.60),
               "accent": (0.40, 0.78, 1.00)},
    "aurora": {"awake": (0.18, 0.86, 0.80), "thinking": (0.62, 0.42, 1.00),
               "working": (1.00, 0.45, 0.75), "speaking": (0.45, 0.95, 0.55),
               "accent": (0.35, 0.95, 0.85)},
    "sunset": {"awake": (1.00, 0.55, 0.35), "thinking": (0.95, 0.38, 0.58),
               "working": (1.00, 0.78, 0.25), "speaking": (1.00, 0.45, 0.30),
               "accent": (1.00, 0.66, 0.40)},
    "mint":   {"awake": (0.30, 0.90, 0.70), "thinking": (0.40, 0.80, 0.95),
               "working": (0.85, 0.95, 0.40), "speaking": (0.25, 0.88, 0.55),
               "accent": (0.50, 1.00, 0.80)},
    "rose":   {"awake": (1.00, 0.50, 0.70), "thinking": (0.80, 0.55, 1.00),
               "working": (1.00, 0.70, 0.45), "speaking": (1.00, 0.60, 0.82),
               "accent": (1.00, 0.65, 0.82)},
    "mono":   {"awake": (0.86, 0.88, 0.92), "thinking": (0.72, 0.74, 0.78),
               "working": (0.95, 0.95, 0.95), "speaking": (1.00, 1.00, 1.00),
               "accent": (1.00, 1.00, 1.00)},
}


def palette() -> dict:
    return THEMES.get(prefs.get("theme"), THEMES["mint"])


def state_rgb(state: str) -> tuple:
    if state in ("starting", "sleeping", "paused"):
        return GREY
    if state == "offline":
        return RED
    return palette().get(state, palette()["awake"])


def accent() -> tuple:
    return palette()["accent"]


def ns(rgb, alpha=1.0):
    return AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(rgb[0], rgb[1], rgb[2], alpha)


def cg(rgb, alpha=1.0):
    return ns(rgb, alpha).CGColor()


def light(rgb) -> tuple:
    return tuple(min(1.0, c * 0.35 + 0.72) for c in rgb)


def dark(rgb) -> tuple:
    return tuple(c * 0.55 for c in rgb)


def mix(a, b, t: float) -> tuple:
    return tuple(x + (y - x) * t for x, y in zip(a, b))


@functools.lru_cache(maxsize=128)
def symbol(name: str, size: float = 14, weight: str = "semibold", white: bool = False):
    """An SF Symbol as an NSImage. `white` bakes the colour in, for layers
    whose colour is multiplied in later (particles)."""
    image = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
    if image is None:
        image = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_("sparkles", None)
    weights = {"regular": AppKit.NSFontWeightRegular, "medium": AppKit.NSFontWeightMedium,
               "semibold": AppKit.NSFontWeightSemibold, "bold": AppKit.NSFontWeightBold}
    config = AppKit.NSImageSymbolConfiguration.configurationWithPointSize_weight_(
        size, weights.get(weight, AppKit.NSFontWeightSemibold))
    if white:
        config = config.configurationByApplyingConfiguration_(
            AppKit.NSImageSymbolConfiguration.configurationWithHierarchicalColor_(AppKit.NSColor.whiteColor()))
    return image.imageWithSymbolConfiguration_(config)


_PICTURES: dict = {}              # (path, mtime_ns, max_px) -> NSImage, oldest first
PICTURE_BYTES = 8 * 1024 * 1024   # the thumbnails kept (a 96 px one is ~37 KB: a whole clipboard list, never a second decode)


def picture(path: str, max_px: int = 96):
    """A picture file as an NSImage that holds at most `max_px` pixels on its long side, but reports the size in points
    of the whole file. NSImage.initWithContentsOfFile_ keeps the full decoded bitmap (3-6 MB for a retina screenshot): a
    clipboard list of 70 screenshots made Mint Lite 580 MB. ImageIO decodes straight to the small size instead.
    -> None when the file cannot be read as a picture."""
    import os
    try:
        key = (str(path), os.stat(path).st_mtime_ns, int(max_px))
    except OSError:
        return None
    cached = _PICTURES.pop(key, None)
    if cached is not None:
        _PICTURES[key] = cached                              # (most recently used last)
        return cached
    image = _decode_picture(str(path), int(max_px))
    if image is not None:
        _PICTURES[key] = image
        while len(_PICTURES) > 1 and sum(k[2] ** 2 * 4 for k in _PICTURES) > PICTURE_BYTES:
            _PICTURES.pop(next(iter(_PICTURES)))
    return image


def _decode_picture(path: str, max_px: int):
    try:
        import Foundation
        import Quartz
        url = Foundation.NSURL.fileURLWithPath_(path)
        source = Quartz.CGImageSourceCreateWithURL(url, {Quartz.kCGImageSourceShouldCache: False})
        if source is None or Quartz.CGImageSourceGetCount(source) < 1:
            return None
        info = Quartz.CGImageSourceCopyPropertiesAtIndex(source, 0, None) or {}
        width = float(info.get(Quartz.kCGImagePropertyPixelWidth) or 0)
        height = float(info.get(Quartz.kCGImagePropertyPixelHeight) or 0)
        dpi = float(info.get(Quartz.kCGImagePropertyDPIWidth) or 72.0) or 72.0       # (NSImage.size() is in points at that dpi)
        thumb = Quartz.CGImageSourceCreateThumbnailAtIndex(source, 0, {
            Quartz.kCGImageSourceCreateThumbnailFromImageAlways: True,
            Quartz.kCGImageSourceCreateThumbnailWithTransform: True,
            Quartz.kCGImageSourceThumbnailMaxPixelSize: int(max_px),
            Quartz.kCGImageSourceShouldCacheImmediately: True})
        if thumb is None or width < 1 or height < 1:
            return None
        points = (width * 72.0 / dpi, height * 72.0 / dpi)
        if int(info.get(Quartz.kCGImagePropertyOrientation) or 1) in (5, 6, 7, 8):      # (turned a quarter: the thumbnail is too)
            points = (points[1], points[0])
        return AppKit.NSImage.alloc().initWithCGImage_size_(thumb, AppKit.NSMakeSize(*points))
    except Exception:
        return None


def cg_image(image, scale: float = 2.0):
    """NSImage -> CGImage (particle cells want a CGImage).

    Drawn into a bitmap by hand: CGImageForProposedRect returns nothing for
    SF Symbol images, which left the particle cells empty in testing."""
    size = image.size()
    w, h = max(1, size.width), max(1, size.height)
    rep = AppKit.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, int(w * scale), int(h * scale), 8, 4, True, False, AppKit.NSDeviceRGBColorSpace, 0, 0)
    rep.setSize_((w, h))
    AppKit.NSGraphicsContext.saveGraphicsState()
    AppKit.NSGraphicsContext.setCurrentContext_(AppKit.NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep))
    image.drawInRect_(AppKit.NSMakeRect(0, 0, w, h))
    AppKit.NSGraphicsContext.restoreGraphicsState()
    return rep.CGImage()


@functools.lru_cache(maxsize=64)
def app_icon(kind: str, value: str):
    """The real icon of an app: ('bundle', id), ('name', 'Figma') or ('path', ...)."""
    workspace = AppKit.NSWorkspace.sharedWorkspace()
    path = None
    try:
        if kind == "bundle":
            url = workspace.URLForApplicationWithBundleIdentifier_(value)
            path = url.path() if url is not None else None
        elif kind == "name":
            path = workspace.fullPathForApplication_(value)
            if path is None:
                for app in workspace.runningApplications():
                    if (app.localizedName() or "").lower() == value.lower() and app.bundleURL():
                        path = app.bundleURL().path()
                        break
        elif kind == "path":
            path = value
    except Exception:
        path = None
    if not path:
        return None
    return workspace.iconForFile_(path)


def number_badge(text: str, diameter: float, fill, ink, font_size: float = 11, ring=None):
    """A round badge with its number truly centred (by the digits' cap height, not the line box).
    fill/ink/ring are CGColors (ring: an outline, for an empty checkbox). Returns a CALayer."""
    import Quartz
    badge = Quartz.CALayer.layer()
    badge.setBounds_(Quartz.CGRectMake(0, 0, diameter, diameter))
    badge.setCornerRadius_(diameter / 2)
    if fill is not None:
        badge.setBackgroundColor_(fill)
    if ring is not None:
        badge.setBorderColor_(ring)
        badge.setBorderWidth_(1.5)
    if text:
        font = AppKit.NSFont.monospacedDigitSystemFontOfSize_weight_(font_size, AppKit.NSFontWeightBold)
        layer = Quartz.CATextLayer.layer()
        layer.setString_(text)
        layer.setFont_(font)
        layer.setFontSize_(font_size)
        layer.setForegroundColor_(ink)
        layer.setAlignmentMode_(Quartz.kCAAlignmentCenter)
        layer.setContentsScale_(2.0)
        ascender, descender, cap = font.ascender(), font.descender(), font.capHeight()
        height = ascender - descender
        baseline = diameter / 2 - cap / 2
        layer.setFrame_(Quartz.CGRectMake(0, baseline + descender, diameter, height))
        badge.addSublayer_(layer)
    return badge


# --- the close button every card shares ------------------------------------------------------------

CLOSE = 20                 # the × circle's diameter
CLOSE_REST = 0.8           # how visible the × is while the pointer is not on its card (0.5 read as "no close")


class CloseButton(AppKit.NSButton):
    """The small round × a card closes with (island scenes, the image card, the clipboard)."""

    # Read every frame of a card (track_close): class defaults, so each read is a dict hit, not a walk of NSButton's
    # whole class tree (~2 us an attribute set only on the instance, ~0.4 ms one that is missing).
    _mint_hot = _mint_want = None
    _mint_base = 0.12
    _mint_rest = CLOSE_REST

    def acceptsFirstMouse_(self, event):
        return True                          # one click, even on a panel that is not the key window

    def setHot_(self, hot):
        """Brighter while the pointer is on the × itself."""
        hot = bool(hot)
        if getattr(self, "_mint_hot", None) is hot:
            return
        self._mint_hot = hot
        base = getattr(self, "_mint_base", 0.12)
        self.layer().setBackgroundColor_(cg((1.0, 1.0, 1.0), base + 0.14 if hot else base))
        self.setContentTintColor_(ns((1.0, 1.0, 1.0), 1.0 if hot else 0.72 + base))


def close_button(target, action: str, tip: str = "Close", size: float = CLOSE, rest: float = CLOSE_REST,
                 base: float = 0.12) -> CloseButton:
    """A round × (SF Symbol xmark), 20 pt unless `size`, that calls `action` on `target`; place it with
    setFrameOrigin_. `rest`: how visible it is while the pointer is off its card; `base`: its circle's fill."""
    button = CloseButton.buttonWithImage_target_action_(symbol("xmark", max(9, round(size * 0.42)), "bold"), target,
                                                        action)
    button.setBordered_(False)
    button.setFrame_(AppKit.NSMakeRect(0, 0, size, size))
    button.setToolTip_(tip)
    button.setWantsLayer_(True)
    button.layer().setCornerRadius_(size / 2)
    button._mint_base, button._mint_rest = base, rest
    button.setHot_(False)
    button.setAlphaValue_(rest)
    return button


def track_close(button, on_card: bool, mouse) -> None:
    """Every frame of a card: the × shows fully while the pointer is on the card (faint otherwise, with a
    quick fade, as Apple's notifications do) and brightens while it is on the × itself. Polled rather
    than a tracking area: the island's panel ignores the mouse outside its capsule. `mouse` is in
    screen points."""
    window = button.window()
    if window is None:
        return
    want = 1.0 if on_card else getattr(button, "_mint_rest", CLOSE_REST)
    if getattr(button, "_mint_want", None) != want:
        button._mint_want = want
        AppKit.NSAnimationContext.beginGrouping()
        AppKit.NSAnimationContext.currentContext().setDuration_(0.15)
        button.animator().setAlphaValue_(want)
        AppKit.NSAnimationContext.endGrouping()
    local = button.convertPoint_fromView_(window.convertPointFromScreen_(mouse), None)
    button.setHot_(on_card and AppKit.NSPointInRect(local, button.bounds()))


FAST = 1 / 30              # a ticker while something moves
CALM = 1.0                 # a ticker while nothing moves and nothing is near: one look a second (Dec 2026, battery:
                           # 10 looks a second on four tickers was ~5% of a core all day). Hover zones (HotZone) and
                           # kick() bring every ticker back to full speed at once, so nothing feels slower.
_paced: dict = {}          # (id(owner), attr) -> [owner ref, attr, target, selector, common, fastest interval]


def _ref(owner):
    try:
        return weakref.ref(owner)
    except TypeError:
        return lambda: owner


def pace(owner, attr: str, target, selector: str, interval: float, common: bool = False):
    """Keep `owner.<attr>` a repeating NSTimer firing every `interval` s, made again only when the interval
    changes: a ticker can run at 30 a second while something moves and slow down when calm (an NSTimer that
    fires and does nothing still wakes the Mac - battery, 14 Oct). A little tolerance lets macOS group wake-ups.
    Every paced ticker is remembered, so kick() can bring it back to its fastest pace at once.
    Nobody looking (the display asleep, the screen locked) every ticker waits powerstate.AWAY_TICK; in Low Power
    Mode the calm ones look half as often (powerstate.stretch). The display waking kicks them all (_watch_power)."""
    key = (id(owner), attr)
    entry = _paced.get(key)
    if entry is None or entry[0]() is not owner:
        _paced[key] = [_ref(owner), attr, target, selector, common, interval]
    else:
        entry[2], entry[3], entry[4] = target, selector, common
        entry[5] = min(entry[5], interval)
    if not _power_watched:
        _watch_power()
    interval = powerstate.stretch(interval)
    timer = getattr(owner, attr, None)
    if timer is not None and timer.isValid() and abs(timer.timeInterval() - interval) < 1e-6:
        return timer
    if timer is not None:
        timer.invalidate()
    timer = AppKit.NSTimer.timerWithTimeInterval_target_selector_userInfo_repeats_(interval, target, selector,
                                                                                    None, True)
    timer.setTolerance_(min(interval * 0.2, 0.5) if interval < CALM else interval * 0.5)
    AppKit.NSRunLoop.currentRunLoop().addTimer_forMode_(
        timer, AppKit.NSRunLoopCommonModes if common else AppKit.NSDefaultRunLoopMode)
    setattr(owner, attr, timer)
    return timer


_power_watched: list = []


def _watch_power() -> None:
    """Main thread (the first pace), once: the display's sleep and wake known at once; waking, every ticker looks
    again now at its full pace (each slows down again by itself once calm)."""
    _power_watched.append(True)
    try:
        powerstate.start()
        powerstate.on_wake(kick_soon)
    except Exception:
        pass


_kick = {"pending": False, "at": -1e9}
LIVELY = 10.0              # s after a kick in which slow tickers keep their full pace (the notch opening after a hover)


def lively() -> bool:
    """Was there a kick (the pointer on Mint, a click, words, a change) in the last LIVELY seconds?"""
    return time.monotonic() - _kick["at"] < LIVELY


def kick() -> None:
    """Main thread: something happened (the pointer reached Mint, a click, words, a state change) - every paced
    ticker that slowed down for calm runs again now, at its full pace. Each slows itself down again once calm."""
    _kick["pending"] = False
    _kick["at"] = time.monotonic()
    for key, entry in list(_paced.items()):
        ref, attr, target, selector, common, fastest = entry
        owner = ref()
        if owner is None:
            _paced.pop(key, None)
            continue
        timer = getattr(owner, attr, None)
        if timer is None or not timer.isValid():
            continue                             # stopped on purpose (closed, torn down): not ours to start
        if timer.timeInterval() > fastest + 1e-6:
            timer = pace(owner, attr, target, selector, fastest, common)
            timer.setFireDate_(AppKit.NSDate.date())     # on the next pass of the run loop, not inside the caller


STANDBY = 30.0             # a ticker whose owner is asleep, settled and unwatched: a safety net only. Everything that
                           # can change what it shows kicks (the pointer reaching Mint's hover zone, words, a state,
                           # a setting, an agent's news, a song, a battery event, a drag towards the top, the screens).
                           # Dec 2026: five such tickers at 1 s were 5 wakeups a second, all day, for nothing.


def rest_pace(zone=None) -> float:
    """The interval for a calm ticker: STANDBY, once nothing has kicked for LIVELY seconds and its hover zone is
    armed (the pointer is off it, so the next arrival is an event). A disarmed zone (the pointer is resting on it)
    keeps the ticker at CALM: it re-arms the zone when the pointer leaves, and no event tells it that."""
    if lively():
        return CALM
    rect = getattr(zone, "rect", None)
    if zone is not None and not getattr(zone, "armed", True) and rect and rect[2] > 0 and rect[3] > 0:
        return CALM
    return STANDBY


_follow: list = []


def follow_changes() -> None:
    """Main thread, once: a setting changing (the mic, the idle face, hand edits), the screens changing, and a
    drag starting anywhere near the top of the screen (a file dragged to the notch or the island: macOS sends no
    hover events to Mint during another app's drag) kick the tickers. Global mouse monitors cost nothing until a
    button is pressed; the handler returns at once unless the pointer is near the top."""
    if _follow:
        return
    _follow.append(True)
    try:
        prefs.on_change(lambda key, value: kick_soon())
    except Exception:
        pass
    try:
        center = AppKit.NSNotificationCenter.defaultCenter()
        center.addObserverForName_object_queue_usingBlock_(
            AppKit.NSApplicationDidChangeScreenParametersNotification, None, None, lambda note: kick())
    except Exception:
        pass

    def pressed(event):
        try:
            where = AppKit.NSEvent.mouseLocation()
            for screen in AppKit.NSScreen.screens() or []:
                frame = screen.frame()
                if frame.origin.x <= where.x <= frame.origin.x + frame.size.width \
                        and where.y > frame.origin.y + frame.size.height - DRAG_BAND:
                    kick_soon()
                    break
        except Exception:
            pass
        # Returns nothing: a global monitor's block is void, and a value there makes PyObjC raise for every event
        # (AppKit swallows it, and the exception keeps the event for good).
    try:
        mask = AppKit.NSEventMaskLeftMouseDown | AppKit.NSEventMaskLeftMouseDragged
        _follow.append(AppKit.NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(mask, pressed))
    except Exception:
        log.debug("no global mouse monitor: drags towards the notch are found by the ticker", exc_info=True)


DRAG_BAND = 260.0          # points under the top edge in which a pressed button wakes the tickers


def kick_soon() -> None:
    """Any thread: kick() on the main thread (once, however many ask before it runs)."""
    if _kick["pending"]:
        return
    _kick["pending"] = True
    try:
        from PyObjCTools import AppHelper
        AppHelper.callAfter(kick)
    except Exception:
        _kick["pending"] = False


nudge.listen(kick_soon)       # a tool's state changed (a call, a recording, a download, a dictation): look now


class _HotView(AppKit.NSView):
    """The pointer arriving on Mint (the notch, the orb) is noticed by macOS itself: a tracking area costs nothing
    until it fires, where looking for the pointer 10 times a second cost battery all day."""

    def updateTrackingAreas(self):
        for area in list(self.trackingAreas()):
            self.removeTrackingArea_(area)
        options = (AppKit.NSTrackingMouseEnteredAndExited | AppKit.NSTrackingActiveAlways
                   | AppKit.NSTrackingInVisibleRect | AppKit.NSTrackingEnabledDuringMouseDrag)
        self.addTrackingArea_(AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            AppKit.NSZeroRect, options, self, None))
        objc.super(_HotView, self).updateTrackingAreas()

    def _arrived(self):
        kick()
        zone = getattr(self, "mint_zone", None)       # (not "zone": every NSObject has a -zone method)
        if isinstance(zone, HotZone):
            zone.disarm()                        # the clicks that follow go through, as before the zone existed

    def mouseEntered_(self, event):
        self._arrived()

    def mouseMoved_(self, event):
        self._arrived()

    def mouseDown_(self, event):
        self._arrived()                          # (only if the pointer appeared without moving: a warp)

    def rightMouseDown_(self, event):
        self._arrived()

    def acceptsFirstMouse_(self, event):
        return True


class HotZone:
    """An invisible patch of screen just under one of Mint's windows: the pointer entering it wakes Mint's tickers
    (kick). Its window sits one level below the window it guards. It takes the mouse only until the pointer
    arrives: then it lets the mouse through (disarm), so a click lands where it always did - Mint's window once
    that takes the mouse, else the app or menu bar item underneath - and it is armed again once the pointer has
    left (place, every tick of its owner)."""

    def __init__(self, level: int, sharing=None) -> None:
        self.rect = None
        self.level = level
        self.panel = None
        self.sharing = sharing
        self.armed = True

    def disarm(self) -> None:
        if self.armed and self.panel is not None:
            self.armed = False
            self.panel.setIgnoresMouseEvents_(True)

    def _rearm(self) -> None:
        """Armed only while the pointer is off the zone: placed (or shown again) under a resting pointer - no
        entering will come - it stays disarmed, so the first click there isn't kept."""
        if self.panel is None or self.rect is None:
            return
        mouse = AppKit.NSEvent.mouseLocation()
        x, y, w, h = self.rect
        if x <= mouse.x <= x + w and y <= mouse.y <= y + h:
            if self.armed:
                kick()
            self.disarm()
        elif not self.armed:
            self.armed = True
            self.panel.setIgnoresMouseEvents_(False)

    def _build(self, rect) -> None:
        style = AppKit.NSWindowStyleMaskBorderless | AppKit.NSWindowStyleMaskNonactivatingPanel
        panel = AppKit.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            rect, style, AppKit.NSBackingStoreBuffered, False)
        panel.setOpaque_(False)
        # Not quite clear: macOS lets clicks and tracking through fully transparent pixels. Under the notch's black
        # or the orb this 1% is never seen.
        panel.setBackgroundColor_(AppKit.NSColor.colorWithWhite_alpha_(0.0, 0.01))
        panel.setHasShadow_(False)
        panel.setIgnoresMouseEvents_(False)
        panel.setHidesOnDeactivate_(False)
        panel.setFloatingPanel_(True)
        panel.setLevel_(self.level)                # after setFloatingPanel, which resets the level
        panel.setMovable_(False)
        panel.setCollectionBehavior_(
            AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces | AppKit.NSWindowCollectionBehaviorStationary
            | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary | AppKit.NSWindowCollectionBehaviorIgnoresCycle)
        if self.sharing is not None:
            panel.setSharingType_(self.sharing)
        view = _HotView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, rect.size.width, rect.size.height))
        view.mint_zone = self
        view.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        panel.setContentView_(view)
        panel.setAcceptsMouseMovedEvents_(True)
        self.panel = panel

    def place(self, x: float, y: float, w: float, h: float) -> None:
        """Main thread: cover this screen rectangle (points, origin bottom-left); w or h <= 0 takes it away."""
        rect = (round(x), round(y), round(w), round(h))
        if rect == self.rect:
            self._rearm()
            return
        self.rect = rect
        if rect[2] <= 0 or rect[3] <= 0:
            if self.panel is not None:
                self.panel.orderOut_(None)
            return
        frame = AppKit.NSMakeRect(*rect)
        if self.panel is None:
            self._build(frame)
        else:
            self.panel.setFrame_display_(frame, False)
        if not self.panel.isVisible():
            self.panel.orderFrontRegardless()
        self._rearm()

    def hide(self) -> None:
        self.place(0, 0, 0, 0)


def stow(window) -> None:
    """An overlay with nothing to show: 1 x 1 point, but still on screen. A full-screen transparent window is
    blended again whenever anything under it changes (battery); put away entirely (orderOut) it didn't always
    come back into a full-screen Space - a card's window stayed missing and the notch was a black box (14 Oct)."""
    frame = window.frame()
    if frame.size.width > 1 or frame.size.height > 1:
        window.setFrame_display_(AppKit.NSMakeRect(frame.origin.x, frame.origin.y, 1, 1), False)
    if not window.isVisible():
        window.orderFrontRegardless()


def unstow(window, frame) -> None:
    """Back to full size (`frame`) and on screen, before something is drawn in it."""
    if not AppKit.NSEqualRects(window.frame(), frame):
        window.setFrame_display_(frame, False)
    if not window.isVisible():
        window.orderFrontRegardless()
