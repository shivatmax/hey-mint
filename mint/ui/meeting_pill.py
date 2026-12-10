# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The meeting pill of Mint Lite: a small dark capsule at the top of the screen, plain AppKit (no island, no notch).

    On a call:      "On a call?"  [● Record] [Not this call]
    Recording:      ● title  12:34  [Copilot] [–] [×] [■]       – minimise to a dot and a clock, × hide (the recording goes on), ■ stop
    Writing notes:  "Writing notes…"
    Notes ready:    "Notes ready · title"  [Open] [×]

The pill only draws what `state()` says (lite_meetings.pill_state) and tells `actions` what was pressed; it holds no meeting
logic. A one-second timer runs only while a clock is on screen; nothing runs while it is hidden. Every call to `update()`
is on the main thread (`request_update()` hops there).
"""

from __future__ import annotations

import logging
import time

import AppKit
import objc
from PyObjCTools import AppHelper

from mint.ui import spaces

log = logging.getLogger("mint.ui.meeting_pill")

H = 34.0
PAD = 12.0
GAP = 8.0
SURFACE = (0.075, 0.078, 0.09)
INK = (1.0, 1.0, 1.0)
DIM = (0.62, 0.63, 0.68)
RED = (1.0, 0.27, 0.27)
MINT = (0.36, 0.91, 0.69)
CLOCK_W = 58.0
TITLE_W = 150.0
DONE_SHOW = 12.0                   # seconds "Notes ready" stays
ORANGE = (1.0, 0.65, 0.3)
WORDS = {"stop": "Stop and save notes", "hide": "Hide the recorder (keeps recording)", "minimise": "Make it small",
         "expand": "Show the recorder", "record": "Record this meeting", "dismiss": "Not a meeting",
         "copilot": "Copilot: suggests answers when someone asks you something (text only)",
         "open": "Open the notes", "close": "Close", "retry": "Try recording again"}          # tooltips and accessibility labels: real words


def stamp(seconds: float) -> str:
    seconds = int(max(0, seconds))
    h, rest = divmod(seconds, 3600)
    return f"{h}:{rest // 60:02d}:{rest % 60:02d}" if h else f"{rest // 60}:{rest % 60:02d}"


def layout(state: dict) -> list[tuple]:
    """What the pill shows for a state: [("dot", rgb), ("text", string, width|None, rgb), ("clock",), ("button", label, action)]
    - pure, so it can be checked without a window."""
    mode = state.get("mode")
    title = str(state.get("title") or "")
    pilot = [("button", "Copilot ●" if state.get("copilot") else "Copilot", "copilot")] if state.get("copilot_button") else []
    if mode == "recording" and state.get("view") == "mini":
        return [("dot", RED), ("clock",), ("button", "", "expand")]
    if mode == "recording":
        return [("dot", RED), ("text", title or "Recording", TITLE_W, INK), ("clock",), *pilot,
                ("button", "–", "minimise"), ("button", "×", "hide"), ("button", "■", "stop")]
    if mode == "starting":
        return [("dot", DIM), ("text", "Starting…", None, INK)]
    if mode == "stopping":
        return [("dot", DIM), ("text", "Stopping…", None, INK)]
    if mode == "writing":
        return [("dot", MINT), ("text", "Writing notes…", None, INK)]
    if mode == "done":
        return [("dot", MINT), ("text", f"Notes ready · {title}" if title else "Notes ready", TITLE_W + 60, INK),
                ("button", "Open", "open"), ("button", "×", "close")]
    if mode == "problem":
        words = ("text", str(state.get("text") or "It did not start"), TITLE_W + 120, INK)
        if state.get("sticky"):                 # a recording that did not start: stays until clicked or the call ends
            return [("dot", ORANGE), words, ("button", "Try again", "retry"), ("button", "Dismiss", "close")]
        return [("dot", ORANGE), words, ("button", "×", "close")]
    if mode == "offer":
        return [("dot", RED), ("text", "On a call?", None, INK), ("button", "● Record", "record"), *pilot,
                ("button", "Not this call", "dismiss")]
    return []


def _ns(rgb, alpha=1.0):
    return AppKit.NSColor.colorWithRed_green_blue_alpha_(rgb[0], rgb[1], rgb[2], alpha)


class MintMeetingPillPanel(AppKit.NSPanel):
    def canBecomeKeyWindow(self):
        return False

    def canBecomeMainWindow(self):
        return False


class MintMeetingPillTarget(AppKit.NSObject):
    def initWithPill_(self, pill):
        self = objc.super(MintMeetingPillTarget, self).init()
        if self is None:
            return None
        self.pill = pill
        return self

    def act_(self, sender):
        self.pill.press_tag(int(sender.tag()))

    def tick_(self, timer):
        try:
            self.pill.update()
        except Exception:
            log.debug("meeting pill tick", exc_info=True)


class MintMeetingPillButton(AppKit.NSButton):
    def acceptsFirstMouse_(self, event):
        return True                                    # the click that does it is the first one: the panel never activates


class Pill:
    def __init__(self, state, actions: dict) -> None:
        self.state_fn, self.actions = state, actions
        self.panel = None
        self.target = None
        self.signature = None
        self.clock = None
        self.title_label = None
        self.timer = None
        self.pending = False
        self.visible = False
        self.later_at = 0.0
        self.names: list[str] = []
        self.watcher = spaces.SpaceWatcher(self.reshow)    # (registered only while the pill is on screen)

    # --- any thread ---------------------------------------------------------------------------------------------------

    def request_update(self) -> None:
        """Coalesced: many changes at once make one redraw on the main thread."""
        if self.pending:
            return
        self.pending = True
        AppHelper.callAfter(self._run_update)

    def _run_update(self) -> None:
        self.pending = False
        try:
            self.update()
        except Exception:
            log.debug("meeting pill", exc_info=True)

    # --- main thread --------------------------------------------------------------------------------------------------

    def update(self) -> None:
        state = self.state_fn()
        if not state:
            self._hide()
            return
        items = layout(state)
        signature = (state.get("mode"), state.get("view"), str(state.get("title") or ""), bool(state.get("copilot")),
                     bool(state.get("copilot_button")))
        if signature != self.signature or self.panel is None:
            self._build(items)
            self.signature = signature
        if self.clock is not None:
            self.clock.setStringValue_(stamp(state.get("elapsed") or 0))
        if not self.visible:
            self._place()
            self.panel.orderFrontRegardless()
            self.visible = True
            self.watcher.start()
        self._ticking(state.get("mode") == "recording")           # (only a clock needs a timer)
        if state.get("mode") != "done":
            self.later_at = 0.0                                   # (a later "Notes ready" is folded away again)
        if state.get("mode") == "done" and not self.later_at:
            self.later_at = 1.0                                   # (once: the state ends after DONE_SHOW seconds)
            left = DONE_SHOW - (time.time() - float(state.get("at") or 0))
            AppHelper.callLater(max(0.2, left) + 0.1, self.request_update)

    def _ticking(self, on: bool) -> None:
        if on and self.timer is None:
            self.timer = AppKit.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                1.0, self.target, "tick:", None, True)
            self.timer.setTolerance_(0.5)
        elif not on and self.timer is not None:
            self.timer.invalidate()
            self.timer = None

    def reshow(self) -> None:
        """The user switched Space (or the displays changed): bring the pill to the display they are on and to the front."""
        if self.panel is None or not self.visible:
            return
        self._place()
        self.panel.orderFrontRegardless()

    def _hide(self) -> None:
        self.watcher.stop()
        self._ticking(False)
        self.later_at = 0.0
        if self.panel is not None and self.visible:
            self.panel.orderOut_(None)
        self.visible = False
        self.signature = None

    def _place(self) -> None:
        screen = spaces.target_screen()
        if screen is None:
            return
        area = screen.visibleFrame()
        frame = self.panel.frame()
        self.panel.setFrameOrigin_(AppKit.NSMakePoint(area.origin.x + (area.size.width - frame.size.width) / 2,
                                                      area.origin.y + area.size.height - frame.size.height - 6))

    def _measure(self, text: str, size: float, weight=AppKit.NSFontWeightMedium) -> float:
        font = AppKit.NSFont.systemFontOfSize_weight_(size, weight)
        return float(AppKit.NSString.stringWithString_(text).sizeWithAttributes_({AppKit.NSFontAttributeName: font}).width)

    def _build(self, items: list[tuple]) -> None:
        if self.target is None:
            self.target = MintMeetingPillTarget.alloc().initWithPill_(self)
        if self.panel is None:
            panel = MintMeetingPillPanel.alloc().initWithContentRect_styleMask_backing_defer_(
                AppKit.NSMakeRect(0, 0, 200, H), AppKit.NSWindowStyleMaskBorderless | AppKit.NSWindowStyleMaskNonactivatingPanel,
                AppKit.NSBackingStoreBuffered, False)
            panel.setOpaque_(False)
            panel.setBackgroundColor_(AppKit.NSColor.clearColor())
            panel.setHasShadow_(True)
            spaces.configure(panel)                                     # every Space, over full-screen calls, never hidden
            panel.setAppearance_(AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameDarkAqua))
            panel.setSharingType_(AppKit.NSWindowSharingNone)           # out of screenshots and the shared screen
            self.panel = panel
        root = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 200, H))
        root.setWantsLayer_(True)
        layer = root.layer()
        layer.setBackgroundColor_(_ns(SURFACE).CGColor())
        layer.setCornerRadius_(H / 2)
        layer.setBorderColor_(_ns((1, 1, 1), 0.09).CGColor())
        layer.setBorderWidth_(0.5)
        self.clock = self.title_label = None
        self.names = []
        x = PAD
        for item in items:
            kind = item[0]
            if kind == "dot":
                dot = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(x, (H - 9) / 2, 9, 9))
                dot.setWantsLayer_(True)
                dot.layer().setBackgroundColor_(_ns(item[1]).CGColor())
                dot.layer().setCornerRadius_(4.5)
                root.addSubview_(dot)
                x += 9 + GAP
            elif kind in ("text", "clock"):
                text = item[1] if kind == "text" else "0:00:00"
                width = (min(self._measure(text, 13), item[2] or 1e9) if kind == "text" else CLOCK_W) + 2
                label = AppKit.NSTextField.labelWithString_(text if kind == "text" else "0:00")
                label.setFont_(AppKit.NSFont.monospacedDigitSystemFontOfSize_weight_(13, AppKit.NSFontWeightMedium)
                               if kind == "clock" else AppKit.NSFont.systemFontOfSize_weight_(13, AppKit.NSFontWeightMedium))
                label.setTextColor_(_ns(item[3] if kind == "text" else INK))
                label.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
                label.setFrame_(AppKit.NSMakeRect(x, (H - 17) / 2, width, 17))
                root.addSubview_(label)
                if kind == "clock":
                    self.clock = label
                x += width + GAP
            elif kind == "button":
                label, action = item[1], item[2]
                if not label:                                            # the whole pill is the button (the mini one)
                    continue
                width = max(22.0, self._measure(label, 12, AppKit.NSFontWeightSemibold) + 16)
                button = MintMeetingPillButton.alloc().initWithFrame_(AppKit.NSMakeRect(x, (H - 22) / 2, width, 22))
                button.setTitle_(label)
                button.setBordered_(False)
                button.setWantsLayer_(True)
                button.layer().setCornerRadius_(11)
                button.layer().setBackgroundColor_(_ns((1, 1, 1), 0.12 if action != "stop" else 0.0).CGColor())
                if action == "stop":
                    button.layer().setBackgroundColor_(_ns(RED, 0.9).CGColor())
                button.setFont_(AppKit.NSFont.systemFontOfSize_weight_(12, AppKit.NSFontWeightSemibold))
                button.setContentTintColor_(_ns(INK))
                button.setTag_(len(self.names))
                self.names.append(action)
                button.setToolTip_(WORDS.get(action, label))
                button.setAccessibilityLabel_(WORDS.get(action, label))
                button.setTarget_(self.target)
                button.setAction_("act:")
                root.addSubview_(button)
                x += width + 6
        mini = any(i[0] == "button" and not i[1] for i in items)
        if mini:
            whole = MintMeetingPillButton.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, x + PAD, H))
            whole.setTransparent_(True)
            whole.setTag_(len(self.names))
            self.names.append("expand")
            whole.setToolTip_(WORDS["expand"])
            whole.setAccessibilityLabel_(WORDS["expand"])
            whole.setTarget_(self.target)
            whole.setAction_("act:")
            root.addSubview_(whole)
        width = x - (6 if items and items[-1][0] == "button" and items[-1][1] else GAP) + PAD
        root.setFrame_(AppKit.NSMakeRect(0, 0, width, H))
        self.panel.setContentView_(root)
        self.panel.setContentSize_(AppKit.NSMakeSize(width, H))
        if self.visible:
            self._place()

    def press_tag(self, tag: int) -> None:
        if 0 <= tag < len(self.names):
            self.press(self.names[tag])

    def press(self, action: str) -> None:
        callback = self.actions.get(action)
        if callback is None:
            return
        try:
            callback()
        except Exception:
            log.exception("meeting pill action %s", action)
        self.request_update()


# --- the menu-bar recorder: a red dot and the minutes, only while a meeting records ----------------------------------------------

def item_title(seconds: float) -> str:
    return f"● {int(max(0, seconds) // 60)}m"


class MintRecorderItemTarget(AppKit.NSObject):
    def initWithItem_(self, owner):
        self = objc.super(MintRecorderItemTarget, self).init()
        if self is None:
            return None
        self.owner = owner
        return self

    def act_(self, sender):
        self.owner.press(str(sender.representedObject() or ""))

    def tick_(self, timer):
        try:
            self.owner.update()
        except Exception:
            log.debug("recorder item tick", exc_info=True)


class RecorderItem:
    """A menu-bar item while a meeting is being recorded: the privacy indicator, there whatever the pill does (even hidden).
    A red dot and the elapsed minutes (refreshed every 60 s); Show recorder, Stop and save notes, Minimise. It is created when
    a recording starts and removed when it stops; its 60 s timer exists only in between. Main thread."""

    EVERY = 60.0

    def __init__(self, state, actions: dict, bar=None) -> None:
        self.state_fn, self.actions, self.bar = state, actions, bar
        self.item = None
        self.timer = None
        self.target = None
        self.pending = False

    def request_update(self) -> None:
        if self.pending:
            return
        self.pending = True
        AppHelper.callAfter(self._run)

    def _run(self) -> None:
        self.pending = False
        try:
            self.update()
        except Exception:
            log.debug("recorder item", exc_info=True)

    def update(self) -> None:
        state = self.state_fn() or {}
        if not state.get("recording"):
            self._remove()
            return
        if self.item is None:
            self._build()
        title = item_title(state.get("elapsed") or 0)
        attributed = AppKit.NSAttributedString.alloc().initWithString_attributes_(
            title, {AppKit.NSForegroundColorAttributeName: _ns(RED), AppKit.NSFontAttributeName:
                    AppKit.NSFont.monospacedDigitSystemFontOfSize_weight_(12, AppKit.NSFontWeightSemibold)})
        self.item.button().setAttributedTitle_(attributed)
        if self.timer is None:
            self.timer = AppKit.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                self.EVERY, self.target, "tick:", None, True)
            self.timer.setTolerance_(10.0)

    def _build(self) -> None:
        bar = self.bar or AppKit.NSStatusBar.systemStatusBar()
        self.bar = bar
        self.target = MintRecorderItemTarget.alloc().initWithItem_(self)
        self.item = bar.statusItemWithLength_(AppKit.NSVariableStatusItemLength)
        self.item.button().setToolTip_("Mint is recording a meeting")
        menu = AppKit.NSMenu.alloc().init()
        menu.setAutoenablesItems_(False)
        for words, key in (("Show recorder", "show"), ("Stop and save notes", "stop"), ("Minimise", "minimise")):
            entry = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(words, "act:", "")
            entry.setTarget_(self.target)
            entry.setRepresentedObject_(key)
            menu.addItem_(entry)
        self.item.setMenu_(menu)

    def _remove(self) -> None:
        if self.timer is not None:
            self.timer.invalidate()
            self.timer = None
        if self.item is not None:
            self.bar.removeStatusItem_(self.item)
            self.item = None

    def press(self, key: str) -> None:
        callback = self.actions.get(key)
        if callback is not None:
            try:
                callback()
            except Exception:
                log.exception("recorder item action %s", key)
