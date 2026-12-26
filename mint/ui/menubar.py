# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint's menu bar face and the menu bar item of Mint Lite.

Lite is always running, so its item is the one thing on screen that says "Hey Mint is installed and running", whether or
not the full Mint is loaded. The full Mint draws the same face (FaceView) on its own item only when no live Lite owns the
menu bar (the fallback); otherwise it tells Lite its state ("face" on lite.sock) and Lite draws it. One owner, one icon.

Imports AppKit, Quartz and prefs only (Lite's import budget). All AppKit work happens on the main thread; nothing here
runs on a timer: the status line is worked out when the menu opens, the face changes on events.
"""

from __future__ import annotations

import AppKit
import objc

from mint.core import prefs

GLYPHS = {
    "starting": "◌", "sleeping": "○", "awake": "●", "thinking": "◐",
    "working": "◈", "speaking": "◉", "paused": "⏸", "offline": "⊘",
}
# The menu bar face (pref menubar_face): state -> (eyes, mouth, dot colour, dot blinks).
FACES = {
    "starting": ("open", "w", None, False),
    "sleeping": ("closed", "w", None, False),
    "awake": ("open", "w", (0.24, 0.86, 0.62), False),          # mint: listening
    "thinking": ("up", "w", (0.62, 0.45, 1.0), False),          # violet, eyes up
    "working": ("open", "w", (0.28, 0.6, 1.0), True),           # blue, blinking
    "speaking": ("open", "talk", None, False),
    "paused": ("closed", "w", (0.62, 0.62, 0.66), False),       # grey: microphone off
    "offline": ("dash", "flat", (1.0, 0.62, 0.22), False),      # orange
    "error": ("dash", "flat", (1.0, 0.3, 0.32), False),         # red
    "done": ("happy", "w", (0.3, 0.84, 0.42), False),           # green
}
FACE = 18.0                 # points; drawn in code, crisp at any scale
DOT = 4.6
DOT_AT = (2.7, 2.7)         # the dot's centre, from the image's top left


def face_image(eyes: str, mouth: str = "w", gap: bool = False):
    """Mint's round face as an 18 pt template image (the menu bar tints it for light and dark): a disc
    with the eyes and ω mouth cut out of it, and with `gap`, a notch cut for the status dot."""
    def draw(rect):
        AppKit.NSColor.blackColor().set()
        AppKit.NSBezierPath.bezierPathWithOvalInRect_(AppKit.NSMakeRect(1.5, 1.5, 15.0, 15.0)).fill()
        AppKit.NSGraphicsContext.currentContext().setCompositingOperation_(
            AppKit.NSCompositingOperationDestinationOut)

        def line(points, width=1.35, curve=None):
            path = AppKit.NSBezierPath.bezierPath()
            path.setLineWidth_(width)
            path.setLineCapStyle_(AppKit.NSLineCapStyleRound)
            path.setLineJoinStyle_(AppKit.NSLineJoinStyleRound)
            path.moveToPoint_(points[0])
            if curve is None:
                for p in points[1:]:
                    path.lineToPoint_(p)
            else:
                start = points[0]
                for (end, c) in curve:            # a quadratic curve through `c`, as a cubic
                    c1 = (start[0] + 2 / 3 * (c[0] - start[0]), start[1] + 2 / 3 * (c[1] - start[1]))
                    c2 = (end[0] + 2 / 3 * (c[0] - end[0]), end[1] + 2 / 3 * (c[1] - end[1]))
                    path.curveToPoint_controlPoint1_controlPoint2_(end, c1, c2)
                    start = end
            path.stroke()

        for cx in (6.3, 11.7):
            if eyes in ("open", "up"):
                h = 4.4 if eyes == "open" else 3.8
                cy = 7.9 if eyes == "open" else 6.7
                cx += 0.0 if eyes == "open" else 0.5             # looking up and away: thinking
                AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                    AppKit.NSMakeRect(cx - 1.15, cy - h / 2, 2.3, h), 1.15, 1.15).fill()
            elif eyes == "closed":                               # ‿ asleep
                line([(cx - 1.5, 7.9)], curve=[((cx + 1.5, 7.9), (cx, 9.7))])
            elif eyes == "happy":                                # ∩ done
                line([(cx - 1.5, 8.6)], curve=[((cx + 1.5, 8.6), (cx, 6.4))])
            else:                                                # – error
                line([(cx - 1.3, 8.0), (cx + 1.3, 8.0)])
        if mouth == "talk":
            AppKit.NSBezierPath.bezierPathWithOvalInRect_(AppKit.NSMakeRect(7.7, 10.9, 2.6, 2.2)).fill()
        elif mouth == "flat":
            line([(7.8, 12.0), (10.2, 12.0)], width=1.15)
        else:                                                    # ω
            line([(7.0, 11.2)], width=1.1, curve=[((9.0, 11.4), (8.0, 13.0)), ((11.0, 11.2), (10.0, 13.0))])
        if gap:
            r = DOT / 2 + 0.95
            AppKit.NSColor.blackColor().set()
            AppKit.NSBezierPath.bezierPathWithOvalInRect_(
                AppKit.NSMakeRect(DOT_AT[0] - r, DOT_AT[1] - r, 2 * r, 2 * r)).fill()
        return True
    image = AppKit.NSImage.imageWithSize_flipped_drawingHandler_(AppKit.NSMakeSize(FACE, FACE), True, draw)
    image.setTemplate_(True)
    image.setAccessibilityDescription_(prefs.name())
    return image


class FaceView:
    """Mint's state drawn on a status item's button: the face (a template image the menu bar tints) with a coloured dot
    layer over it, or a plain glyph when the face is switched off (pref menubar_face). Main thread."""

    def __init__(self, button) -> None:
        self.button = button
        self._faces: dict = {}             # (eyes, mouth, gap) -> NSImage, drawn once
        self.key = None                    # what the button shows now
        self._dot = None
        self.dim = False

    def apply(self, state: str, dim: bool = False) -> None:
        button = self.button
        if dim != self.dim:                # everything paused: the whole icon is dimmed (and back)
            self.dim = dim
            button.setAlphaValue_(DIMMED if dim else 1.0)
        if not prefs.get("menubar_face"):
            if self.key is not None:
                button.setImage_(None)
                self.key = None
                self._show_dot(None, False)
            button.setTitle_(GLYPHS.get(state, "○"))
            return
        eyes, mouth, colour, blink = FACES.get(state, FACES["starting"])
        key = (eyes, mouth, colour, blink)
        if key == self.key:
            return                         # redraw only when the face changes
        self.key = key
        shape = (eyes, mouth, colour is not None)
        if shape not in self._faces:
            self._faces[shape] = face_image(*shape)
        button.setTitle_("")
        button.setImage_(self._faces[shape])
        button.setImagePosition_(AppKit.NSImageOnly)
        self._show_dot(colour, blink)

    def _show_dot(self, colour, blink: bool) -> None:
        """The state dot at the face's top left: a coloured layer over the template image, so the
        face keeps the menu bar's own tint and the dot keeps its colour."""
        button = self.button
        if colour is None:
            if self._dot is not None:
                self._dot.setHidden_(True)
            return
        import Quartz

        from mint.ui import kinetics  # (only a state with a dot needs them: Lite at rest loads neither)
        if self._dot is None:
            self._dot = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, DOT, DOT))
            self._dot.setWantsLayer_(True)
            self._dot.layer().setCornerRadius_(DOT / 2)
            button.addSubview_(self._dot)
        bounds = button.bounds()
        ox = (bounds.size.width - FACE) / 2 + DOT_AT[0] - DOT / 2
        top = (bounds.size.height - FACE) / 2 + DOT_AT[1] - DOT / 2
        y = top if button.isFlipped() else bounds.size.height - top - DOT
        self._dot.setFrame_(AppKit.NSMakeRect(round(ox * 2) / 2, round(y * 2) / 2, DOT, DOT))
        self._dot.setHidden_(False)
        layer = self._dot.layer()
        layer.setBackgroundColor_(Quartz.CGColorCreateSRGB(*colour, 1.0))
        layer.removeAnimationForKey_("blink")
        if blink and not kinetics.reduce_motion():
            kinetics.pulse(layer, key="blink", seconds=1.1, low=0.25, high=1.0)


# --- the item Lite owns -------------------------------------------------------------------------------------------------------

RESTING = "{name} is resting - say 'Hey Mint'"
LABELS = {                                   # what the full Mint is doing (the same words as its own menu had)
    "starting": "Starting…", "sleeping": "Asleep — say the wake word",
    "awake": "Listening", "thinking": "Thinking…", "working": "Working on the screen",
    "speaking": "Speaking", "paused": "Microphone off", "offline": "Disconnected",
    "error": "Something went wrong", "done": "Done",
}
STOP = "Stop what I'm doing"
ANSWER = "Answer the question"
RUNNING = ("working", "speaking", "thinking")   # states with something to stop, whatever the work file says
HOOKS = ("stop", "answer", "result", "talk", "notes", "record", "clipboard", "files", "window", "window_settings", "pause", "settings", "customize_notch", "chat", "sleep", "restart", "log", "report",
         "more_settings", "mic_on", "voice_on", "talk_on", "quit")


TALK_OFF = "The notch and chat are off"       # Settings ▸ General: the full Mint never loads
VOICE_OFF = "Ready - voice is off"            # Settings ▸ General ▸ Voice: nothing listens, the notch and the chat are there
IDLE = ("sleeping", "awake", "paused")        # nothing going on: with voice off neither "asleep" nor "listening"
MIC_OFF = "Microphone off - Hey Mint can't hear you"
HIDDEN_MIC_OFF = "Mint is hidden and the microphone is off"
PAUSED = "Paused - automations off"
BUSY = ("thinking", "working", "speaking", "error", "offline", "done")     # states worth showing over "mic off / paused"
DIMMED = 0.45                    # the icon's alpha while everything is paused
KEY = "Hey Mint"


def status_lines(loaded: bool, state: str = "awake", mic: bool = True, paused: bool = False,
                 hidden: bool = False, voice: bool = True) -> list[str]:
    """What the top of the menu says, one or two plain lines. The first is the answer to "why is nothing happening?":
    the microphone is off (and Mint hidden too: one line), or everything is paused, else what Mint is doing. The
    second, only when both are true, says what is paused."""
    if loaded and state in BUSY:
        return [LABELS.get(state, state)]
    lines: list[str] = []
    if not mic and voice:
        lines.append(HIDDEN_MIC_OFF if hidden else MIC_OFF)
    if paused:
        lines.append(PAUSED)
    if lines:
        return lines
    if not voice and (not loaded or state in IDLE):
        return [VOICE_OFF]
    return [LABELS.get(state, state) if loaded else RESTING.format(name=prefs.name())]


def status_line(loaded: bool, state: str = "awake", mic: bool = True, paused: bool = False,
                hidden: bool = False, voice: bool = True) -> str:
    return status_lines(loaded, state, mic, paused, hidden, voice)[0]


class _MenuBarTarget(AppKit.NSObject):
    """Target of the menu rows, and the delegate that fills the menu each time it opens."""

    def initWithOwner_(self, owner):
        self = objc.super(_MenuBarTarget, self).init()
        if self is None:
            return None
        self.owner = owner
        return self

    def fire_(self, sender):
        self.owner.perform(str(sender.representedObject()))

    def menuNeedsUpdate_(self, menu):
        self.owner.fill(menu)


class _WindowsMenuTarget(AppKit.NSObject):
    """The delegate of the Windows submenu: its rows and pictures are made when it opens, not with the menu."""

    def menuNeedsUpdate_(self, menu):
        self.fill(menu)


KEY_CHARS = {"left": "\uf702", "right": "\uf703", "up": "\uf700", "down": "\uf701", "return": "\r", "enter": "\r", "delete": "\x08", "backspace": "\x08",
             "space": " ", "tab": "\t", "equal": "=", "minus": "-", "comma": ",", "period": ".", "slash": "/", "grave": "`"}
KEY_MASKS = {"ctrl": 1 << 18, "control": 1 << 18, "option": 1 << 19, "opt": 1 << 19, "alt": 1 << 19, "shift": 1 << 17,
             "cmd": 1 << 20, "command": 1 << 20}


def recent_menu(menu, row, rows: list, loaded: bool) -> None:
    """The last few things done, newest first; the newest can be shown again as a card."""
    sub = AppKit.NSMenu.alloc().initWithTitle_("Recent")
    sub.setAutoenablesItems_(False)
    for words in rows[:10]:
        row(sub, words, None)
    if loaded:
        sub.addItem_(AppKit.NSMenuItem.separatorItem())
        row(sub, "Show the last one", "result")
    parent = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Recent", None, "")
    parent.setSubmenu_(sub)
    menu.addItem_(parent)


def windows_menu(menu, row) -> None:
    """Every window layout with its picture and shortcut; the ones for several windows, and the rarer ones, one step deeper."""
    from mint.core import prefs as settings
    from mint.tools import windows
    from mint.ui import window_art
    menu.removeAllItems()
    keyed = bool(settings.get("window_keys_on"))

    def add(into, layout) -> None:
        item = row(into, layout.title, f"window:{layout.key}")
        item.setImage_(window_art.image(layout.key, 18))
        *mods, key = [p for p in windows.shortcut(layout.key).split("+") if p] or [""]
        char = KEY_CHARS.get(key, key if len(key) == 1 else "")
        if keyed and char:
            item.setKeyEquivalent_(char)
            item.setKeyEquivalentModifierMask_(sum(KEY_MASKS.get(m, 0) for m in mods))
    deeper = {}
    for group in windows.GROUPS:
        into = menu
        if group in ("Quarters", "Sixths") or group.endswith("windows") or group.startswith("All windows"):
            into = AppKit.NSMenu.alloc().initWithTitle_(group)
            into.setAutoenablesItems_(False)
            deeper[group] = into
        elif menu.numberOfItems():
            menu.addItem_(AppKit.NSMenuItem.separatorItem())
        for layout in windows.LAYOUTS:
            if layout.group == group:
                add(into, layout)
    menu.addItem_(AppKit.NSMenuItem.separatorItem())
    for group, sub in deeper.items():
        parent = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(group, None, "")
        parent.setSubmenu_(sub)
        menu.addItem_(parent)
    menu.addItem_(AppKit.NSMenuItem.separatorItem())
    row(menu, "Shortcuts and dragging", "window_settings")


class MenuBarItem:
    """The status item of Mint Lite. `hooks` maps talk / clipboard / files / settings / quit to callables (fakes in the
    tests); `bar` is the NSStatusBar (a fake in the tests). Everything here runs on the main thread."""

    def __init__(self, hooks: dict, bar=None, paused=None, recording=None, usage=None, check=None, mic=None,
                 hidden=None, work=None, talk=None, voice=None) -> None:
        self.hooks = hooks
        self.talk = talk or (lambda: True)         # "Notch and chat" (pref "assistant_on"); asked when the menu opens
        self.voice = voice or (lambda: True)       # "Voice" (pref "voice_on")
        self.work = work or (lambda: {})           # {"running", "asks", "recent"}; asked when the menu opens
        self.mic = mic or (lambda: True)           # the microphone setting (pref "mic"); asked when the menu opens
        self.hidden = hidden or (lambda: False)    # "Hidden until needed" (pref "stay_hidden")
        self.usage = usage or (lambda: "")         # the plan-usage line (a cached file), only shown while the full Mint is up
        self.check = check or (lambda: None)       # looked at when the menu opens: is the full Mint still there?
        self.recording = recording or (lambda: None)   # seconds of a recording in progress, else None
        self.paused = paused or (lambda: False)     # "everything is paused" now; asked each time the menu opens
        self.bar = bar
        self.item = None
        self.view = None
        self.target = _MenuBarTarget.alloc().initWithOwner_(self)
        self.windows_target = _WindowsMenuTarget.alloc().init()
        self.windows_target.fill = lambda menu: windows_menu(menu, self._row)
        self.loaded = False                # the full Mint is up
        self.state = "sleeping"
        self.keys: dict = {}

    @property
    def shown(self) -> bool:
        return self.item is not None

    def show(self) -> None:
        if self.item is not None:
            return
        bar = self.bar or AppKit.NSStatusBar.systemStatusBar()
        self.bar = bar
        self.item = bar.statusItemWithLength_(AppKit.NSVariableStatusItemLength)
        button = self.item.button()
        button.setToolTip_(prefs.name())
        self.view = FaceView(button)
        menu = AppKit.NSMenu.alloc().init()
        menu.setAutoenablesItems_(False)
        menu.setDelegate_(self.target)
        self.fill(menu)
        self.item.setMenu_(menu)
        self.refresh()

    def hide(self) -> None:
        if self.item is None:
            return
        try:
            self.bar.removeStatusItem_(self.item)
        finally:
            self.item = self.view = None

    def set_state(self, state: str, loaded: bool) -> None:
        """What Mint is doing now (the full Mint's state, or "sleeping" when it is not loaded)."""
        self.state, self.loaded = state, loaded
        self.refresh()

    def lines(self) -> list[str]:
        if not self.talk():
            return [TALK_OFF]
        return status_lines(self.loaded, self.state, bool(self.mic()), bool(self.paused()), bool(self.hidden()), bool(self.voice()))

    def refresh(self) -> None:
        """The icon follows what is true now: the state's face (grey, mouth closed, while the microphone is off), dimmed
        while everything is paused; its tooltip says the same as the menu's first line. Called on events, never on a timer."""
        if self.view is None:
            return
        talk = bool(self.talk())
        mic, paused = bool(self.mic()) or not talk or not self.voice(), bool(self.paused()) and talk
        state = self.state if self.loaded else "sleeping"
        if not mic and state in ("sleeping", "awake"):
            state = "paused"
        self.view.apply(state, dim=paused)
        try:
            self.item.button().setToolTip_(" · ".join(self.lines()) if (paused or not mic) else prefs.name())
        except Exception:
            pass

    def fill(self, menu) -> None:
        """Worked out each time the menu opens (no timers): the state label, the pause and recording rows, the More rows."""
        self.check()
        menu.removeAllItems()
        name = prefs.name()
        sep = AppKit.NSMenuItem.separatorItem
        talk, voice = bool(self.talk()), bool(self.voice())
        for line in self.lines():
            self._row(menu, line, None)
        if not talk:
            self._row(menu, "Turn on the notch and chat", "talk_on")
        elif not voice:
            self._row(menu, "Turn voice on", "voice_on")
        elif not self.mic():
            self._row(menu, "Turn microphone on", "mic_on")
        work = (self.work() or {}) if talk else {}
        if work.get("running") or (talk and self.loaded and self.state in RUNNING):
            self._row(menu, STOP, "stop")
        if self.loaded and work.get("asks"):
            self._row(menu, ANSWER, "answer")
        menu.addItem_(sep())
        if talk:
            self._row(menu, *((f"Talk to {name}", "talk") if voice else ("Open chat", "chat")))
        from mint.core import parts
        if parts.on("meetings"):
            self._row(menu, "Meeting notes", "notes")
        seconds = self.recording()
        if seconds is None and parts.on("meetings"):
            self._row(menu, "Record meeting", "record")
        elif seconds is not None:
            self._row(menu, f"● Stop recording ({int(seconds) // 60}:{int(seconds) % 60:02d})", "record")
        if parts.on("clipboard"):
            self._row(menu, "Clipboard history", "clipboard")
        if parts.on("files"):
            self._row(menu, "File actions", "files")
        if parts.has("windows"):
            layouts = AppKit.NSMenu.alloc().initWithTitle_("Windows")
            layouts.setAutoenablesItems_(False)
            layouts.setDelegate_(self.windows_target)
            parent = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Windows", None, "")
            parent.setSubmenu_(layouts)
            menu.addItem_(parent)
        if work.get("recent"):
            recent_menu(menu, self._row, work["recent"], self.loaded)
        if not menu.itemAtIndex_(menu.numberOfItems() - 1).isSeparatorItem():       # (all of them switched off)
            menu.addItem_(sep())
        if talk:
            self._row(menu, "Resume everything" if self.paused() else "Pause everything", "pause")
        self._row(menu, "Settings", "settings", ",")
        if talk and prefs.get("notch_mode") and prefs.get("notch_boards_on") is not False:
            self._row(menu, "Customize notch", "customize_notch")
        more = AppKit.NSMenu.alloc().initWithTitle_("More")
        more.setAutoenablesItems_(False)
        if talk and voice:
            self._row(more, "Open chat", "chat")
        if talk and self.loaded:
            if voice:
                self._row(more, "Go to sleep", "sleep")
            self._row(more, f"Restart {name}", "restart")
            usage = self.usage()
            if usage:
                self._row(more, "Usage used:  " + usage, None)
        if talk:
            more.addItem_(sep())
        self._row(more, "Open log", "log")
        self._row(more, "Report a problem", "report")
        self._row(more, "More in Settings", "more_settings")
        parent = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("More", None, "")
        parent.setSubmenu_(more)
        menu.addItem_(parent)
        menu.addItem_(sep())
        self._row(menu, "Quit Hey Mint", "quit", "q")

    def _row(self, menu, title, hook, key=""):
        item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, "fire:" if hook else None, key)
        item.setEnabled_(bool(hook))
        if hook:
            item.setTarget_(self.target)
            item.setRepresentedObject_(hook)
        menu.addItem_(item)
        return item

    def perform(self, hook: str) -> None:
        name, _, what = hook.partition(":")          # "window:left_half"
        call = self.hooks.get(name)
        if call is not None:
            call(what) if what else call()
