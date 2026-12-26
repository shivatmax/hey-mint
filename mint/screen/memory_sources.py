# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Screen memory's eyes on macOS: what the front window says, read only when something happened.

mint.knowledge.screen_memory decides WHEN to look and what to keep; this module only answers questions about the
screen, as cheaply as the system allows. Nothing here repeats on a timer.

    front()                  the app in front: {pid, bundle, name}, or None
    read(pid)                its focused window through Accessibility: {title, url, text, secure, window_id, ms,
                             truncated} - a walk capped by nodes and time, one AX message per element
    window_image(window_id)  a picture of that one window at 1x (other windows, Mint's included, are not in it), or
                             None when there is nothing to see (no Screen Recording permission, an empty window);
                             a CGImage that stays in CoreGraphics' memory
    grey(image)              its text area as 96 x 72 greys (for the OCR gate's hash)
    jpeg(image)              a small JPEG thumbnail
    ocr(image)               Apple Vision's fast text recognition, on this Mac
    signals()                seconds since the last key press / scroll / any input, and the clipboard's change
                             count - counters the window server keeps; never which key, never the clipboard itself
    power()                  {low_power, on_battery, percent, thermal}
    private_window(bundle, window_id, title)   a private / incognito browser window (asked once per window)
    browsers()               the apps that open web pages (Launch Services), known to Mint or not
    Events(on_event)         app switches (NSWorkspace) and the focused window's title / focus changes (one
                             AXObserver on the front app), as calls of on_event(kind) on the main thread - which
                             only wake the screen memory's thread. close() removes every observer.

Ideas from studying screenpipe's public design notes (event-triggered capture, Accessibility text first, OCR as a
gated fallback); written from Apple's documented APIs, no code of theirs.
"""

from __future__ import annotations

import logging
import os
import subprocess
import threading
import time

log = logging.getLogger("mint.screen.memory_sources")

WALK_NODES = 1200          # elements read per look at most
WALK_SECONDS = 0.15        # ... and this long at most (an Electron app's tree can be huge and slow)
AX_MESSAGE = 0.25          # s per AX message: a hung app must not hold the look
TEXT_MAX = 8000            # characters kept per look

# Roles whose value is text on screen, and roles whose title / description is.
_VALUE_ROLES = {"AXStaticText", "AXTextArea", "AXTextField", "AXComboBox", "AXCell", "AXHeading"}
_LABEL_ROLES = {"AXLink", "AXHeading", "AXImage", "AXTab", "AXRadioButton", "AXCheckBox", "AXMenuButton", "AXRow",
                "AXDisclosureTriangle"}
# Never read, nor anything inside them: password boxes, and the app's menus (not what the user looks at).
_SKIP_ROLES = {"AXSecureTextField", "AXMenuBar", "AXMenu", "AXScrollBar"}
_ATTRS = ["AXRole", "AXSubrole", "AXValue", "AXTitle", "AXDescription", "AXChildren"]

_PRIVATE_CACHE: dict = {}      # (bundle, window id) -> (private, until)
_PRIVATE_KEEP = 6 * 3600.0     # a window's mode never changes; the cache only forgets closed windows
_PRIVATE_RETRY = 600.0         # a failed ask counts as private, asked again (for that window) after this long
# "normal" is the mode of the browser's FRONT window at the time of asking, cached under the window that was read: if
# another window came to the front in between, the answer may be about it. So "normal" is trusted for 10 minutes only
# (chosen over matching titles, which differ between Chrome's AppleScript and Accessibility).
_NORMAL_KEEP = 600.0
_ASK_FAILS: dict = {}          # bundle -> (failures in a row, resting until): a browser that never answers rests
ASK_FAILS_MAX = 3              # ... after this many failures in a row (an error or a timeout, not an empty answer)
ASK_REST = 600.0               # ... for this long (every window of it counts as private meanwhile); then one probe
_now = time.monotonic
# (each ask is an osascript run: ~0.15-0.2 s of CPU. Asked every 30 s while failing, it was the screen memory's
# biggest cost after a capture - perf-guardian, Dec 2026.)


def _pool():
    from mint.core import pools
    return pools.pool()


def front() -> dict | None:
    """The app in front, or None."""
    import AppKit
    with _pool():
        app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        if app is None:
            return None
        return {"pid": int(app.processIdentifier()), "bundle": str(app.bundleIdentifier() or ""),
                "name": str(app.localizedName() or app.bundleIdentifier() or "")}


def _is_error(value) -> bool:
    """An AXValue of the error type: what CopyMultipleAttributeValues puts where an attribute is missing."""
    if value is None:
        return True
    if type(value).__name__ != "AXValueRef":
        return False
    try:
        import ApplicationServices as AX
        return AX.AXValueGetType(value) == AX.kAXValueAXErrorType
    except Exception:
        return True


def _attrs(element) -> dict:
    import ApplicationServices as AX
    try:
        err, values = AX.AXUIElementCopyMultipleAttributeValues(element, _ATTRS, 0, None)
    except Exception:
        return {}
    if err != 0 or values is None:
        return {}
    return {name: value for name, value in zip(_ATTRS, values) if not _is_error(value)}


def _attr(element, name: str):
    import ApplicationServices as AX
    try:
        err, value = AX.AXUIElementCopyAttributeValue(element, name, None)
        return value if err == 0 else None
    except Exception:
        return None


def _bound(element):
    import ApplicationServices as AX
    try:
        AX.AXUIElementSetMessagingTimeout(element, AX_MESSAGE)
    except Exception:
        pass
    return element


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def read(pid: int, nodes: int = WALK_NODES, seconds: float = WALK_SECONDS) -> dict:
    """The focused window of app `pid`: {title, url, text, secure, window_id, ms, truncated}. `secure`: the
    focused control is a password box (the caller then keeps nothing). Mint's own windows are never read. `ms` is
    the time taken on every path, so an app that answers slowly is looked at less often (screen_memory.Budget)."""
    started = time.perf_counter()
    out = {"title": "", "url": "", "text": "", "secure": False, "window_id": None, "ms": 0.0, "truncated": False}
    try:
        if int(pid) != os.getpid():
            with _pool():
                _read_into(out, int(pid), nodes, started + seconds)
    finally:
        out["ms"] = round((time.perf_counter() - started) * 1000, 1)
    return out


def _read_into(out: dict, pid: int, nodes: int, deadline: float) -> None:
    import collections
    import itertools

    import ApplicationServices as AX
    app = _bound(AX.AXUIElementCreateApplication(pid))
    focused = _attr(app, "AXFocusedUIElement")
    if focused is not None:
        _bound(focused)
        if "AXSecureTextField" in (str(_attr(focused, "AXRole") or ""), str(_attr(focused, "AXSubrole") or "")):
            out["secure"] = True
            return
    window = _attr(app, "AXFocusedWindow") or _attr(app, "AXMainWindow")
    if window is None:
        return
    _bound(window)
    out["title"] = _text(_attr(window, "AXTitle"))[:300]
    try:
        from mint.screen import axkit
        out["window_id"] = axkit.window_id(window)
    except Exception:
        out["window_id"] = None
    lines: list[str] = []
    seen: set[str] = set()
    size = 0
    queue = collections.deque([window])
    count = 0
    while queue and size < TEXT_MAX:          # enough text: done (not "truncated": that means slow)
        if count >= nodes or time.perf_counter() > deadline:
            out["truncated"] = True
            break
        node = _bound(queue.popleft())
        count += 1
        values = _attrs(node)
        role, subrole = str(values.get("AXRole") or ""), str(values.get("AXSubrole") or "")
        if role in _SKIP_ROLES or subrole == "AXSecureTextField":
            continue
        if role == "AXWebArea":
            out["web"] = True
            if not out["url"]:
                url = _attr(node, "AXURL")
                text_url = str(url.absoluteString()) if url is not None and hasattr(url, "absoluteString") else ""
                if text_url.startswith(("http://", "https://")):
                    out["url"] = text_url[:500]
        found = []
        if role in _VALUE_ROLES:
            found.append(_text(values.get("AXValue")))
        if role in _VALUE_ROLES or role in _LABEL_ROLES:
            found += [_text(values.get("AXTitle")), _text(values.get("AXDescription"))]
        for piece in found:
            if piece and len(piece) > 1 and piece not in seen:
                seen.add(piece)
                lines.append(piece)
                size += len(piece) + 1
        room = nodes - count - len(queue)
        children = values.get("AXChildren")
        if room > 0 and children:
            queue.extend(itertools.islice(children, room))      # never a proxy for every child of a huge list
    out["text"] = "\n".join(lines)[:TEXT_MAX]


def window_image(window_id: int | None):
    """One window at 1x as a CGImage (its own pixels only: CGWindowListCreateImage with just that id; it stays in
    CoreGraphics' memory, never copied into Python), or None when there is nothing to see: no Screen Recording
    permission gives a flat picture, a closed window none."""
    if not window_id:
        return None
    import Quartz

    from mint.screen import capture
    bounds = capture.window_bounds(int(window_id))
    if bounds is None:
        return None
    try:
        # The window's own bounds, not CGRectNull: reading that struct constant through PyObjC's lazy loader
        # crashed the process now and then (Dec 2026, a segfault in get_constant).
        image = Quartz.CGWindowListCreateImage(
            Quartz.CGRectMake(*bounds), Quartz.kCGWindowListOptionIncludingWindow, int(window_id),
            Quartz.kCGWindowImageBoundsIgnoreFraming | Quartz.kCGWindowImageNominalResolution)
    except Exception:
        return None
    if image is None or Quartz.CGImageGetWidth(image) < 40 or Quartz.CGImageGetHeight(image) < 40:
        return None
    probe = _draw(image, 48, 32, grey=True)
    if not probe or max(probe) - min(probe) < 10:
        return None                              # flat: nothing there, or no Screen Recording permission
    return image


def _draw(image, w: int, h: int, grey: bool, crop_top: float = 0.0) -> bytes:
    """`image` scaled into a w x h bitmap (8-bit grey, or RGBX), optionally without its top strip: bytes."""
    import Quartz
    if image is None:
        return b""
    if crop_top:
        iw, ih = Quartz.CGImageGetWidth(image), Quartz.CGImageGetHeight(image)
        top = min(int(ih * crop_top), 60)
        image = Quartz.CGImageCreateWithImageInRect(image, Quartz.CGRectMake(0, top, iw, ih - top)) or image
    if grey:
        space, info, per_row = Quartz.CGColorSpaceCreateDeviceGray(), Quartz.kCGImageAlphaNone, w
    else:
        space, info, per_row = Quartz.CGColorSpaceCreateDeviceRGB(), Quartz.kCGImageAlphaNoneSkipLast, w * 4
    context = Quartz.CGBitmapContextCreate(None, w, h, 8, per_row, space, info)
    if context is None:
        return b""
    Quartz.CGContextSetInterpolationQuality(context, Quartz.kCGInterpolationMedium)
    Quartz.CGContextDrawImage(context, Quartz.CGRectMake(0, 0, w, h), image)
    made = Quartz.CGBitmapContextCreateImage(context)
    return bytes(Quartz.CGDataProviderCopyData(Quartz.CGImageGetDataProvider(made))) if made is not None else b""


def grey(image) -> bytes:
    """The window's text area (without its title bar / toolbar strip) as 96 x 72 greys: what the OCR gate hashes."""
    return _draw(image, 96, 72, grey=True, crop_top=0.08)


def jpeg(image, side: int = 480, quality: float = 0.45) -> bytes:
    """A small JPEG of the window (the longer side `side` px), made by ImageIO."""
    import Foundation
    import Quartz
    if image is None:
        return b""
    with _pool():
        iw, ih = Quartz.CGImageGetWidth(image), Quartz.CGImageGetHeight(image)
        if not iw or not ih:
            return b""
        scale = min(1.0, side / max(iw, ih))
        w, h = max(1, int(iw * scale)), max(1, int(ih * scale))
        context = Quartz.CGBitmapContextCreate(None, w, h, 8, w * 4, Quartz.CGColorSpaceCreateDeviceRGB(),
                                               Quartz.kCGImageAlphaNoneSkipLast)
        if context is None:
            return b""
        Quartz.CGContextSetInterpolationQuality(context, Quartz.kCGInterpolationMedium)
        Quartz.CGContextDrawImage(context, Quartz.CGRectMake(0, 0, w, h), image)
        small = Quartz.CGBitmapContextCreateImage(context)
        data = Foundation.NSMutableData.data()
        target = Quartz.CGImageDestinationCreateWithData(data, "public.jpeg", 1, None)
        if target is None or small is None:
            return b""
        Quartz.CGImageDestinationAddImage(target, small,
                                          {Quartz.kCGImageDestinationLossyCompressionQuality: quality})
        if not Quartz.CGImageDestinationFinalize(target):
            return b""
        return bytes(data)


def ocr(image) -> str:
    """The text in a window picture (CGImage), by Apple Vision's fast recognizer (on this Mac; no language
    correction: UI text, not prose)."""
    if image is None:
        return ""
    import Vision
    with _pool():
        request = Vision.VNRecognizeTextRequest.alloc().init()
        request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelFast)
        request.setUsesLanguageCorrection_(False)
        handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(image, None)
        ok, _error = handler.performRequests_error_([request], None)
        if not ok:
            return ""
        lines = []
        for observation in request.results() or []:
            candidate = observation.topCandidates_(1)
            if candidate:
                text = str(candidate[0].string()).strip()
                if text:
                    lines.append(text)
        return "\n".join(lines)[:TEXT_MAX]


def signals() -> dict:
    """Counters, not content: seconds since the last key press, scroll and any input (the window server's own
    clock), and the clipboard's change count. No permission is needed for these and nothing is recorded."""
    import AppKit
    import Quartz
    state = Quartz.kCGEventSourceStateCombinedSessionState

    def since(kind) -> float:
        try:
            return float(Quartz.CGEventSourceSecondsSinceLastEventType(state, kind))
        except Exception:
            return 1e9
    with _pool():
        try:
            clipboard = int(AppKit.NSPasteboard.generalPasteboard().changeCount())
        except Exception:
            clipboard = 0
    return {"key": since(Quartz.kCGEventKeyDown), "scroll": since(Quartz.kCGEventScrollWheel),
            "input": since(Quartz.kCGAnyInputEventType), "clipboard": clipboard}


_battery = {"at": -1e9, "info": {}}
BATTERY_RECHECK = 60.0


def power() -> dict:
    """{low_power, on_battery, percent, thermal}: thermal is NSProcessInfo's thermalState (0 nominal, 1 fair,
    2 serious, 3 critical). The battery is read at most once a minute (IOKit, about a millisecond)."""
    import Foundation
    info = Foundation.NSProcessInfo.processInfo()
    now = time.monotonic()
    if now - _battery["at"] > BATTERY_RECHECK:
        try:
            from mint.ui import notch_battery
            reading = notch_battery.read()
            _battery["info"] = {"on_battery": bool(reading.get("present")) and not reading.get("plugged"),
                                "percent": int(reading.get("percent") or 100) if reading.get("present") else 100}
        except Exception:
            _battery["info"] = {"on_battery": False, "percent": 100}
        _battery["at"] = now
    try:
        thermal = int(info.thermalState())
    except Exception:
        thermal = 0
    try:
        low = bool(info.isLowPowerModeEnabled())
    except Exception:
        low = False
    return {"low_power": low, "thermal": thermal, **_battery["info"]}


_browsers = {"at": -1e9, "set": frozenset()}
BROWSERS_RECHECK = 3600.0


def browsers() -> frozenset:
    """Bundle ids of the apps that can open web pages (registered for https with Launch Services): what counts as a
    browser even when Mint doesn't know it. Asked at most once an hour."""
    now = time.monotonic()
    if now - _browsers["at"] > BROWSERS_RECHECK:
        found = set()
        try:
            import AppKit
            import Foundation
            with _pool():
                url = Foundation.NSURL.URLWithString_("https://example.com/")
                for app_url in AppKit.NSWorkspace.sharedWorkspace().URLsForApplicationsToOpenURL_(url) or []:
                    bundle = Foundation.NSBundle.bundleWithURL_(app_url)
                    if bundle is not None and bundle.bundleIdentifier():
                        found.add(str(bundle.bundleIdentifier()))
        except Exception:
            log.debug("screen memory: the browsers list", exc_info=True)
        _browsers.update(at=now, set=frozenset(found))
    return _browsers["set"]


def preflight() -> bool:
    """Does the system say this process may record the screen? (It can say yes and still give empty pictures: see
    screen_memory's capture breaker.)"""
    try:
        import Quartz
        return bool(Quartz.CGPreflightScreenCaptureAccess())
    except Exception:
        return True


def private_window(bundle: str, window_id: int | None, title: str = "") -> bool:
    """A private / incognito browser window? Chrome, Brave, Edge and Arc are asked for their front window's mode
    (once per window: a window never changes mode). Safari cannot say, so every Safari window counts as private.
    When the answer cannot be had, it counts as private: better a gap than a private page kept."""
    from mint.tools import harness as harness_tools
    if bundle == "com.apple.Safari":
        return True
    entry = harness_tools._BROWSERS.get(bundle)
    if entry is None or entry[1] != "chrome":
        return False
    key = (bundle, window_id) if window_id else None      # without an id, never cached: two windows share titles
    now = _now()
    cached = _PRIVATE_CACHE.get(key) if key else None
    if cached and cached[1] > now:
        return cached[0]
    fails, resting = _ASK_FAILS.get(bundle, (0, 0.0))
    if resting > now:
        return True                       # it doesn't answer: fail closed without asking
    if resting:
        fails = ASK_FAILS_MAX - 1         # the rest is over: one probe, and a failure rests it again
    name = entry[0]
    script = harness_tools._if_running(bundle, f'tell application "{name}" to return mode of front window')
    failed = False
    try:
        done = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=3)
        failed = done.returncode != 0
        answer = "" if failed else done.stdout.strip().lower()
    except Exception:                     # a timeout, osascript missing
        failed, answer = True, ""
    private = answer != "normal"
    if failed:
        fails += 1
        _ASK_FAILS[bundle] = (fails, now + ASK_REST if fails >= ASK_FAILS_MAX else 0.0)
    else:
        _ASK_FAILS.pop(bundle, None)      # it answered (even "no front window"): not resting
    if key is None:
        return private
    keep = _NORMAL_KEEP if answer == "normal" else _PRIVATE_KEEP if answer else _PRIVATE_RETRY
    _PRIVATE_CACHE[key] = (private, now + keep)
    if len(_PRIVATE_CACHE) > 200:
        for old in [k for k, v in _PRIVATE_CACHE.items() if v[1] <= now]:
            _PRIVATE_CACHE.pop(old, None)
    return private


# --- events: app switches and the focused window's title --------------------------------------------------------

_classes: list = []
_ax_callbacks: list = []       # the one AXObserver callback (a PyObjC closure, made once and kept alive)
_ax_sinks: list = []           # [(AXObserver, handler)]: each observer's own handler (one per Events)
_sinks_lock = threading.Lock()


def _sink_add(observer, fn) -> None:
    with _sinks_lock:
        _ax_sinks.append((observer, fn))


def _sink_drop(observer) -> None:
    """Only this observer's handler: a watcher closing late never silences the one that replaced it."""
    with _sinks_lock:
        _ax_sinks[:] = [(o, f) for o, f in _ax_sinks if not (o is observer or o == observer)]


def _dispatch(observer, notification: str) -> None:
    with _sinks_lock:
        handlers = [f for o, f in _ax_sinks if o is observer or o == observer]
    for fn in handlers:
        fn(str(notification))


def _ax_callback():
    if not _ax_callbacks:
        import ApplicationServices as AX
        import objc

        @objc.callbackFor(AX.AXObserverCreate)
        def callback(observer, element, notification, refcon):
            _dispatch(observer, str(notification))
        _ax_callbacks.append(callback)
    return _ax_callbacks[0]


def _observer_class():
    if _classes:
        return _classes[0]
    import Foundation

    class MintScreenMemoryObserver(Foundation.NSObject):
        def appActivated_(self, note):
            fn = getattr(self, "fn", None)
            if fn is not None:
                fn("app")

    _classes.append(MintScreenMemoryObserver)
    return MintScreenMemoryObserver


class Events:
    """App switches and the front window's focus / title changes, as on_event("app" | "title"). Notifications only:
    nothing polls. AX notifications arrive on the main run loop (common modes, so menus and drags don't hold them);
    each only calls on_event, which sets a flag for the screen memory's thread."""

    def __init__(self, on_event):
        self.on_event = on_event
        self._lock = threading.Lock()
        self._observer = None          # NSWorkspace observer
        self._ax = None                # (pid, AXObserver, run loop source, [(element, notification)], app)

    def start(self) -> None:
        import AppKit
        observer = _observer_class().alloc().init()
        observer.fn = self.on_event
        center = AppKit.NSWorkspace.sharedWorkspace().notificationCenter()
        center.addObserver_selector_name_object_(observer, "appActivated:",
                                                 AppKit.NSWorkspaceDidActivateApplicationNotification, None)
        self._observer = observer

    def _ax_event(self, notification: str) -> None:
        try:
            self.on_event("title" if notification == "AXTitleChanged" else "window")
        except Exception:
            pass

    def follow(self, pid: int) -> None:
        """Watch app `pid`'s focused window (its title) and window focus; the previous app is let go. Call it from
        the screen memory's thread after an app switch (cheap: a few AX messages)."""
        import ApplicationServices as AX
        import Quartz
        with self._lock:
            if self._ax is not None and self._ax[0] == pid:
                self._rewatch_title_locked()
                return
            self._drop_ax_locked()
            if not pid or pid == os.getpid():
                return
            try:
                err, observer = AX.AXObserverCreate(int(pid), _ax_callback(), None)
                if err != 0 or observer is None:
                    return
                app = _bound(AX.AXUIElementCreateApplication(int(pid)))
                watched = []
                if AX.AXObserverAddNotification(observer, app, "AXFocusedWindowChanged", None) == 0:
                    watched.append((app, "AXFocusedWindowChanged"))
                source = AX.AXObserverGetRunLoopSource(observer)
                Quartz.CFRunLoopAddSource(Quartz.CFRunLoopGetMain(), source, Quartz.kCFRunLoopCommonModes)
                _sink_add(observer, self._ax_event)
                self._ax = (pid, observer, source, watched, app)
                self._rewatch_title_locked()
            except Exception:
                log.debug("screen memory: no AX observer for %s", pid, exc_info=True)
                self._ax = None

    def _rewatch_title_locked(self) -> None:
        """Title changes of the focused window only (a page's own elements change titles all the time)."""
        import ApplicationServices as AX
        if self._ax is None:
            return
        pid, observer, source, watched, app = self._ax
        for element, name in [w for w in watched if w[1] == "AXTitleChanged"]:
            try:
                AX.AXObserverRemoveNotification(observer, element, name)
            except Exception:
                pass
        watched[:] = [w for w in watched if w[1] != "AXTitleChanged"]
        window = _attr(app, "AXFocusedWindow")
        if window is not None:
            try:
                if AX.AXObserverAddNotification(observer, window, "AXTitleChanged", None) == 0:
                    watched.append((window, "AXTitleChanged"))
            except Exception:
                pass

    def _drop_ax_locked(self) -> None:
        if self._ax is None:
            return
        import ApplicationServices as AX
        import Quartz
        pid, observer, source, watched, app = self._ax
        for element, name in watched:
            try:
                AX.AXObserverRemoveNotification(observer, element, name)
            except Exception:
                pass
        try:
            Quartz.CFRunLoopRemoveSource(Quartz.CFRunLoopGetMain(), source, Quartz.kCFRunLoopCommonModes)
        except Exception:
            pass
        self._ax = None
        _sink_drop(observer)

    def close(self) -> None:
        with self._lock:
            self._drop_ax_locked()
        if self._observer is not None:
            try:
                import AppKit
                AppKit.NSWorkspace.sharedWorkspace().notificationCenter().removeObserver_(self._observer)
            except Exception:
                pass
            self._observer.fn = None
            self._observer = None


class MacSources:
    """The real sources, as the screen memory's watcher uses them (tests pass fakes with the same methods)."""

    front = staticmethod(front)
    read = staticmethod(read)
    window_image = staticmethod(window_image)
    grey = staticmethod(grey)
    jpeg = staticmethod(jpeg)
    ocr = staticmethod(ocr)
    signals = staticmethod(signals)
    power = staticmethod(power)
    private_window = staticmethod(private_window)
    preflight = staticmethod(preflight)
    browsers = staticmethod(browsers)

    def events(self, on_event):
        return Events(on_event)
