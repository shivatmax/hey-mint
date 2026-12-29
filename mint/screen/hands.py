# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors
"""Mint's one set of hands: every click, drag, scroll, key and piece of typing the screen operator does.

Each action takes the quietest route that works, so the user keeps their own pointer and keyboard while Mint
works in another app's window:

1. accessibility - the control's own press or a write into a text field (no pointer, no keys, works on a window
   behind others);
2. Mint's background pointer (bg_pointer) - events sent to that one window; the user's cursor doesn't move and the
   window isn't raised;
3. the real pointer - only when neither works: the app comes forward, the click is made, and the pointer goes back
   where the user had it (unless they moved it meanwhile).

Every action returns a Result: how it went (route) and what is known about the effect (`confirmed` - the window or
the control read back a change; `unverifiable` - sent, nothing to compare; `no_change` - sent and nothing changed;
`refused` - not done, with why). The operator reads it back to the model, which then knows whether to check, retry
another way, or go on.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass

from mint.screen import terminals

log = logging.getLogger("mint.hands")

ACCESSIBILITY = "accessibility"
BACKGROUND = "in the background"
REAL = "with your pointer"
KEYS = "keys to the app"

CONFIRMED = "confirmed"
UNVERIFIABLE = "unverifiable"
NO_CHANGE = "no_change"
REFUSED = "refused"
DRAG_STOPPED = "the user said stop on the way, so nothing was dropped there"
UNSEEN = "unseen"                # sent from behind, nothing visible changed (yet)


@dataclass
class Result:
    route: str
    effect: str
    detail: str = ""

    @property
    def done(self) -> bool:
        return self.effect != REFUSED

    def words(self, what: str) -> str:
        """`what` plus how it went, for the model: 'clicked "Save" (accessibility; confirmed)'."""
        if self.effect == REFUSED:
            return f"NOT DONE: {self.detail or what}"
        note = {CONFIRMED: "confirmed: the app changed", UNVERIFIABLE: "sent; check the next screenshot",
                NO_CHANGE: "sent, but nothing changed - try another way",
                UNSEEN: "sent, but nothing visible changed - look at the next picture first; only if it really "
                        "didn't happen, do it again (it then goes another way)"}[self.effect]
        return f"{what} ({self.route}; {note}{'; ' + self.detail if self.detail else ''})"


# --- where things are ------------------------------------------------------------------------------------

def front_pid() -> int | None:
    try:
        import AppKit
        front = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        return int(front.processIdentifier()) if front is not None else None
    except Exception:
        return None


def app_of(pid: int | None):
    if not pid:
        return None
    try:
        import AppKit
        return AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(int(pid))
    except Exception:
        return None


BUSY_IDLE = 2.0        # s: the user touched keyboard or mouse more recently than this - they are working
PAUSE_WAIT = 8.0       # s: how long Mint waits for a pause in their typing before borrowing the front anyway


def _hands_idle() -> float:
    from mint.screen import focus_guard
    return focus_guard._hands_idle()


FROM_BEHIND = ("done with the app behind - if the next picture shows no change, do it once more and it will be done "
               "with the app in front")
AWAY = "its window is on another desktop"      # in a refusal: only bringing the app forward would help
_needs_front: set[int] = set()    # apps whose controls did nothing from behind (this session)
front_note: dict = {"text": "", "until": 0.0}   # a few seconds on the notch when an app is brought forward

def needs_front(pid: int | None) -> None:
    """App `pid` ignored an action Mint did from behind (the model had to do it again): from now on its actions
    are done with it in front."""
    if pid:
        _needs_front.add(int(pid))


def behind(pid: int | None) -> bool:
    """Is app `pid` behind another app now (and not one that needs the front)?"""
    return bool(pid) and front_pid() != pid and int(pid) not in _needs_front


class Front:
    """App `pid` in front for one step that needs it (formatting, menu commands, the real pointer). When the user
    is working in another app meanwhile, Mint waits for a pause in their typing, borrows the front for the step,
    then puts their app back; when they are idle (watching Mint), the app just stays in front."""

    def __init__(self, pid: int | None, sleep=time.sleep, clock=time.monotonic, keep: bool = False) -> None:
        self.pid, self.sleep, self.clock, self.keep = pid, sleep, clock, keep
        self.previous: int | None = None
        self.borrowed = False
        self.ok = True
        self.away = False
        self.typing = False
        self.stopped = False

    def __enter__(self) -> "Front":
        if not self.pid:
            return self
        if front_pid() == self.pid:
            return self
        from mint.screen import operator
        from mint.tools import fastinput
        if not operator.on_current_space(self.pid):
            # Its window is on another Space (behind a full-screen app, another desktop): bringing it forward would
            # switch the user's whole screen. Not without asking them.
            if not operator.may_switch_desktop():
                self.ok, self.away = False, True
                return self
            self.keep = True                            # they said yes: it stays, not back and forth between desktops
        if _hands_idle() < BUSY_IDLE:                   # the user is busy elsewhere: wait for a pause first
            until = self.clock() + PAUSE_WAIT
            while _hands_idle() < BUSY_IDLE * 0.6 and self.clock() < until and not fastinput.stop_asked():
                self.sleep(0.2)
            if _hands_idle() < BUSY_IDLE * 0.6:          # still typing: their keys would land in Mint's app
                self.ok, self.typing = False, True
                return self
            self.borrowed = True
            self.previous = front_pid()
        if fastinput.stop_asked():                      # said meanwhile: nothing comes forward
            self.ok, self.stopped = False, True
            return self
        self.ok = _forward(self.pid)
        if self.ok:                                # said on the notch: why the app came forward, and how to stop
            app = app_of(self.pid)
            named = getattr(app, "localizedName", None)
            name = str(named() or "") if callable(named) else "The app"
            front_note.update(text=f"{name} in front for a moment · Esc stops", until=time.monotonic() + 4.0)
        return self

    def __exit__(self, *exc) -> None:
        if self.borrowed and not self.keep and self.previous and self.previous != self.pid and \
                front_pid() == self.pid:
            back = app_of(self.previous)
            if back is not None:
                from mint.screen import ground
                try:
                    ground.bring_forward(back, wait=1.0)
                except Exception:
                    log.debug("give the front back", exc_info=True)

    def why(self, what: str) -> str:
        if self.stopped:
            return "stopped by the user"
        if self.typing:
            return (f"this needs the app in front {what}, but the user is typing in another app right now - their "
                    "keys would land in it. Try again in a moment, or ask them.")
        if self.away:
            return (f"this needs the app in front {what}, but {AWAY}, minimised or behind a "
                    "full-screen app - bringing it forward would switch the user's screen. Ask the user first, or do it another "
                    "way that works from behind (an element's own button, typing into a field).")
        return f"couldn't bring the app forward {what}"

    def note(self) -> str:
        if self.borrowed:
            return "the app came to the front for this step, then your app went back in front"
        return "the app came to the front"


def _forward(pid: int | None) -> bool:
    """Bring app `pid` to the front for a real-pointer action (its window must be on top where it clicks)."""
    if not pid or front_pid() == pid:
        return True
    app = app_of(pid)
    if app is None:
        return False
    from mint.screen import ground
    try:
        return bool(ground.bring_forward(app, wait=1.5))
    except Exception:
        log.debug("bring forward", exc_info=True)
        return False


def visible(x: float, y: float, pid: int | None) -> bool:
    """Is app `pid`'s window the one the user sees at (x, y)? (Not when it works behind their windows.)"""
    if not pid:
        return True
    try:
        from mint.screen import bg_pointer
        top = bg_pointer.target_at(x, y)
        return top is not None and top.pid == int(pid)
    except Exception:
        return False


def _spark(kind: str, *args, label: str = "", pid: int | None = None, box=None) -> None:
    """Mint's cursor shows where it acts - it flies there, rings the control, and the press ripples - but only
    where the user can see the app: a cursor flying over their own window to an app hidden behind it would only
    confuse (the notch shows that work instead)."""
    if not visible(args[0], args[1], pid):
        return
    try:
        from mint.ui.effects import fx
        if kind == "click":
            time.sleep(fx.click(args[0], args[1], label[:40], box=box))
        elif kind == "drag":
            time.sleep(fx.drag(*args, 0.7, label=label[:40]))
    except Exception:
        pass


# --- clicking ---------------------------------------------------------------------------------------------

def _ax_click(element: dict, inv: dict) -> Result | None:
    """The control's own accessibility press, when it has one that does what a click does. None: not tried."""
    from mint.screen import effect, ground
    if not element or element.get("ref") is None:
        return None
    plan = ground._ax_plan_for(element, inv or {})
    # A press, or what a click on a text field or a list row does: give it the keyboard focus, select the row.
    if plan not in ("AXPress", "AXConfirm", "AXPick", "focus", "select"):
        return None
    try:
        delivered, evidence, problem = effect.ax_deliver(element["ref"], plan)
    except Exception:
        log.debug("ax press", exc_info=True)
        return None
    if delivered:
        if plan == "focus":
            return Result(ACCESSIBILITY, CONFIRMED, "the field has the keyboard focus now - type into it next (a "
                                                    "focused field may look the same in the picture)")
        if plan == "select":
            return Result(ACCESSIBILITY, CONFIRMED if evidence else UNVERIFIABLE, "the row is selected")
        return Result(ACCESSIBILITY, CONFIRMED if evidence else UNVERIFIABLE, "pressed")
    if effect.maybe_acted(problem):         # an error after the app may already have acted: never press again
        return Result(ACCESSIBILITY, UNVERIFIABLE, "the app answered with an error but may have acted")
    return None


_unseen_at: dict = {}            # pid -> (x, y) of the last background action that showed no change


_set_aside: set[int] = set()     # apps whose Mint pointer hands set aside (cleared with the job)


def reset() -> None:
    """A new job: nothing carried over from the last one (which apps needed the front, unseen spots, apps Mint's
    pointer was set aside for by these hands)."""
    from mint.screen import bg_pointer
    _needs_front.clear()
    _unseen_at.clear()
    front_note.update(text="", until=0.0)
    for pid in list(_set_aside):
        getattr(bg_pointer, "_no_reach", {}).pop(pid, None)
    _set_aside.clear()


def _done(pid: int | None, result: "Result") -> "Result":
    """Anything that worked (or was refused) for app `pid` ends a pending unseen spot: only a send that showed
    nothing, with nothing since, makes the next action there a retry."""
    if result.effect != UNSEEN:
        _unseen_at.pop(pid, None)
    return result


def new_step(pid: int | None) -> None:
    """The operator's next step is not the last one again: an unseen spot from before is no retry any more."""
    _unseen_at.pop(pid, None)


def _retry_spot(pid: int | None, x: float, y: float, kind: str = "click") -> None:
    """The same spot again right after a background send that showed nothing: not through Mint's pointer again (a
    slow Send would go twice from behind) - it is set aside for that app, so this goes a visible way."""
    last = _unseen_at.get(pid)
    if last is not None and (last[2:3] != (kind,) or not (abs(last[0] - x) <= 20 and abs(last[1] - y) <= 20)):
        _unseen_at.pop(pid, None)             # another spot or another kind of action: no retry of that one
        return
    if pid and last is not None:
        from mint.screen import bg_pointer
        try:
            if int(pid) not in getattr(bg_pointer, "_no_reach", {}):    # only a mark these hands made is undone later
                _set_aside.add(int(pid))
            bg_pointer.mark_no_reach(pid, "its window didn't change, and the same step came again")
        except Exception:
            log.debug("mark no reach", exc_info=True)
        _unseen_at.pop(pid, None)


def _unseen(mine, pid: int | None, x: float = 0.0, y: float = 0.0, kind: str = "click") -> Result:
    """Mint's pointer sent it but the window showed no change (clicking into a field often shows none): never sent
    again another way now - a slow Send or Pay would run twice. Only when the same spot shows nothing a second time
    is Mint's pointer set aside for that app, so that retry goes another way."""
    who = pid or (mine.target.pid if getattr(mine, "target", None) is not None else None)
    if kind != "scroll":                      # a scroll again sends nothing twice: it never sets Mint's pointer aside
        _unseen_at[who] = (x, y, kind)
    return Result(BACKGROUND, UNSEEN)


MOVED = 6.0             # points: the pointer is somewhere else than Mint put it - the user has the mouse
THEIR_MOUSE = "the user moved the mouse at that moment, so nothing was clicked: try again"


def _real_click(x: float, y: float, button: str, count: int) -> bool:
    """False: the user moved the mouse meanwhile, and nothing was pressed."""
    import Quartz

    from mint.screen import effect, ground
    point = Quartz.CGPointMake(x, y)
    down, up, which = Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp, Quartz.kCGMouseButtonLeft
    if button == "right":
        down, up, which = Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp, Quartz.kCGMouseButtonRight
    ground._post(Quartz.kCGEventMouseMoved, point, which)        # enter first: Chromium ignores a press without
    time.sleep(0.09)
    at = effect.pointer_at()
    if at is not None and max(abs(at[0] - x), abs(at[1] - y)) > MOVED:
        return False
    for n in range(count):
        ground._post(down, point, which, n + 1)
        try:
            time.sleep(0.045)
        finally:                                                   # the button always comes up
            event = Quartz.CGEventCreateMouseEvent(None, up, point, which)
            Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventClickState, n + 1)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
        time.sleep(0.06)
    return True


def click(x: float, y: float, *, pid: int | None = None, element: dict | None = None, inv: dict | None = None,
          button: str = "left", count: int = 1, label: str = "") -> Result:
    """Click at screen point (x, y) - on `element` (an inventory entry) when known - in app `pid`'s window."""
    _retry_spot(pid, x, y)
    _address_text[:] = [None, "", 0.0]
    return _done(pid, _click(x, y, pid=pid, element=element, inv=inv, button=button, count=count, label=label))


def _click(x: float, y: float, *, pid: int | None = None, element: dict | None = None, inv: dict | None = None,
           button: str = "left", count: int = 1, label: str = "") -> Result:
    """Click at screen point (x, y) - on `element` (an inventory entry) when known - in app `pid`'s window."""
    from mint.app import control
    from mint.screen import bg_pointer, effect, ground
    if control.stopped():
        return Result("", REFUSED, "stopped by the user")
    button = "right" if button == "right" else "left"
    count = max(1, min(3, int(count or 1)))
    _spark("click", x, y, label=label, pid=pid, box=(element or {}).get("box"))
    if pid and int(pid) in _needs_front and front_pid() != pid:
        with Front(pid) as front:                     # it ignores Mint from behind: the same routes, in front
            if not front.ok:
                return Result(REAL, REFUSED, front.why("to click it"))
            done = _ax_click(element, inv or {}) if element is not None and button == "left" and count == 1 \
                else None
            if done is None:
                mine = bg_pointer.click(x, y, button=button, count=min(count, 2), pid=pid)
                done = Result(BACKGROUND, CONFIRMED if mine.checked else UNVERIFIABLE) if mine.landed else \
                    _unseen(mine, pid, x, y) if mine.sent else None
            if done is None:
                was = effect.pointer_at()
                if _real_click(x, y, button, count) is False:
                    return Result(REAL, REFUSED, THEIR_MOUSE)
                if button != "right":
                    effect.give_pointer_back(was, (x, y))
                done = Result(REAL, UNVERIFIABLE)
        done.detail = "; ".join(p for p in (done.detail, front.note()) if p)
        return done
    if element is not None and button == "left" and count == 1:
        done = _ax_click(element, inv or {})
        if done is not None:
            if front_pid() != pid and pid and done.detail == "pressed":
                done.detail = FROM_BEHIND
            return done
    mine = bg_pointer.click(x, y, button=button, count=min(count, 2), pid=pid)
    if mine.landed:
        return Result(BACKGROUND, CONFIRMED if mine.checked else UNVERIFIABLE)
    if mine.sent:
        return _unseen(mine, pid, x, y)
    log.info("hands: background pointer not used at (%d, %d): %s", x, y, mine.why)
    if button == "right":                   # a context menu must stay open: the app comes forward and stays
        with Front(pid, keep=True) as front:
            if not front.ok:
                return Result(REAL, REFUSED, front.why("to right-click it"))
            if _real_click(x, y, button, count) is False:
                return Result(REAL, REFUSED, THEIR_MOUSE)
        ground._learn(mine)
        return Result(REAL, UNVERIFIABLE, "the app came to the front")
    with Front(pid) as front:
        if not front.ok:
            return Result(REAL, REFUSED, front.why("to click it"))
        was = effect.pointer_at()
        if _real_click(x, y, button, count) is False:
            return Result(REAL, REFUSED, THEIR_MOUSE)
        time.sleep(0.05)
        effect.give_pointer_back(was, (x, y))
    ground._learn(mine)                     # Mint's pointer didn't reach this app: straight to this route next time
    return Result(REAL, UNVERIFIABLE, front.note())


# --- dragging, scrolling, hovering ------------------------------------------------------------------------

def drag(x0: float, y0: float, x1: float, y1: float, *, pid: int | None = None, seconds: float = 0.7,
         label: str = "", real_drag=None) -> Result:
    """Press at (x0, y0), travel, release at (x1, y1) (see _drag)."""
    _retry_spot(pid, x0, y0, "drag")
    return _done(pid, _drag(x0, y0, x1, y1, pid=pid, seconds=seconds, label=label, real_drag=real_drag))


def _drag(x0: float, y0: float, x1: float, y1: float, *, pid: int | None = None, seconds: float = 0.7,
          label: str = "", real_drag=None) -> Result:
    """Press at (x0, y0), travel, release at (x1, y1). `real_drag(x0, y0, x1, y1)`: the fallback with the user's
    pointer (the operator's, which can be stopped half way: it then answers False)."""
    from mint.app import control
    from mint.screen import bg_pointer, effect
    if control.stopped():
        return Result("", REFUSED, "stopped by the user")
    _spark("drag", x0, y0, x1, y1, label=label, pid=pid)
    mine = bg_pointer.drag(x0, y0, x1, y1, seconds, pid=pid)
    if mine.cancelled:
        return Result(BACKGROUND, REFUSED, DRAG_STOPPED)
    if mine.landed:
        return Result(BACKGROUND, CONFIRMED if mine.checked else UNVERIFIABLE)
    if mine.sent:
        return _unseen(mine, pid, x0, y0, "drag")
    log.info("hands: background drag not used: %s", mine.why)
    with Front(pid) as front:
        if not front.ok:
            return Result(REAL, REFUSED, front.why("to drag there"))
        was = effect.pointer_at()
        if real_drag is None:
            from mint.screen import ground
            stopped = ground.mouse_drag(x0, y0, x1, y1, seconds) == bg_pointer.CANCELLED
        else:
            stopped = real_drag(x0, y0, x1, y1) is False
        effect.give_pointer_back(was, (x1, y1))
    if stopped:
        return Result(REAL, REFUSED, DRAG_STOPPED)
    return Result(REAL, UNVERIFIABLE, front.note())


def scroll(x: float, y: float, direction: str, amount: int, *, pid: int | None = None) -> Result:
    """Turn the wheel over (x, y) (see _scroll)."""
    _retry_spot(pid, x, y, "scroll")
    return _done(pid, _scroll(x, y, direction, amount, pid=pid))


def _scroll(x: float, y: float, direction: str, amount: int, *, pid: int | None = None) -> Result:
    """Turn the wheel over (x, y): `amount` notches of 3 lines."""
    from mint.app import control
    from mint.screen import bg_pointer, effect
    if control.stopped():
        return Result("", REFUSED, "stopped by the user")
    ticks = max(1, min(15, int(amount or 3)))
    dy = {"up": 3, "down": -3}.get(direction, 0)
    dx = {"left": 3, "right": -3}.get(direction, 0)
    mine = bg_pointer.scroll(x, y, dy=dy, dx=dx, ticks=ticks, pid=pid)
    if mine.landed:
        return Result(BACKGROUND, CONFIRMED if mine.checked else UNVERIFIABLE)
    if mine.sent:
        return _unseen(mine, pid, x, y, "scroll")
    import Quartz

    from mint.screen import ground
    with Front(pid) as front:
        if not front.ok:
            return Result(REAL, REFUSED, front.why("to scroll it"))
        was = effect.pointer_at()
        ground._post(Quartz.kCGEventMouseMoved, Quartz.CGPointMake(x, y))
        time.sleep(0.05)
        for _ in range(ticks):
            event = Quartz.CGEventCreateScrollWheelEvent(None, Quartz.kCGScrollEventUnitLine, 2, dy, dx)
            Quartz.CGEventSetLocation(event, Quartz.CGPointMake(x, y))
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
            time.sleep(0.03)
        effect.give_pointer_back(was, (x, y))
    return Result(REAL, UNVERIFIABLE, front.note())


def hover(x: float, y: float, *, pid: int | None = None) -> Result:
    """Rest the pointer at (x, y) (menus that open on hover, tooltips). Needs the real pointer: the app comes
    forward and the pointer stays there for the next screenshot."""
    import Quartz

    from mint.screen import ground
    with Front(pid, keep=True) as front:   # the tooltip or menu must stay open for the next picture
        if not front.ok:
            return Result(REAL, REFUSED, front.why("to hover there"))
        ground._post(Quartz.kCGEventMouseMoved, Quartz.CGPointMake(x, y))
        time.sleep(0.6)                    # tooltips and hover menus open after a moment
    return Result(REAL, UNVERIFIABLE)


# --- the keyboard -----------------------------------------------------------------------------------------

def password_focused(pid: int | None = None) -> bool:
    try:
        from mint.screen import axkit
        focused = axkit.focused_element(pid)
        return focused is not None and str(axkit.attr(focused, "AXSubrole") or "") == "AXSecureTextField"
    except Exception:
        return False


def _select_all(pid: int | None) -> bool:
    """Cmd+A in a text field without the keyboard: its selection set through accessibility (works behind)."""
    try:
        from mint.screen import axkit, effect
        focused = axkit.focused_element(pid)
        if focused is None or str(axkit.attr(focused, "AXRole") or "") not in effect.TEXT_INPUT:
            return False
        value = axkit.attr(focused, "AXValue")
        if not isinstance(value, str):
            return False
        whole = effect._utf16(value)
        if effect.LIVE.set(focused, "AXSelectedTextRange", effect.LIVE.text_range(0, whole)) != 0:
            return False
        got = axkit.attr(focused, "AXSelectedTextRange")
        return got is None or "length:%d" % whole in str(got).replace(" ", "")
    except Exception:
        log.debug("select all", exc_info=True)
        return False


def nothing_selected(pid: int | None) -> bool:
    """The cursor is in a text, and no text is selected (False when that can't be read)."""
    try:
        from mint.screen import axkit, effect
        focused = axkit.focused_element(pid)
        if focused is None or str(axkit.attr(focused, "AXRole") or "") not in effect.TEXT_INPUT:
            return False
        return axkit.attr(focused, "AXSelectedText") == "" and bool(axkit.attr(focused, "AXValue"))
    except Exception:
        log.debug("selection", exc_info=True)
        return False


def _puts_text(key: str, mods: list[str]) -> bool:
    """Does this key press put characters in (a letter, a sign, a space, a paste)? Escape, Return, the arrows
    and shortcuts such as Control-C don't."""
    name = key.strip().lower()
    if set(mods) & {"command", "cmd"}:
        return name == "v"
    if set(mods) & {"control", "ctrl"}:
        return False
    from mint.tools import fastinput
    return name in fastinput._CHARS or name == "space" or (len(name) == 1 and name.isprintable())


_address_text: list = [None, "", 0.0]           # (app, what Mint typed into its address bar, when)


_ADDRESS = re.compile(r"localhost\b|(?![\w.-]+\.(?:html?|php|aspx?|pdf|js|css|json|xml|txt|md|png|jpe?g|svg|zip)(?:[?#]|$))"
                      r"[\w-]+(\.[\w-]+)*\.[a-z]{2,}(?:[:/?#]|$)", re.I)


def _goes_on(pid: int | None, focused, text: str) -> bool:
    """Is `text` more of the address Mint typed there last ("/docs" after "example.com")? Else it is an address of its own: the
    next one, or the same once more."""
    from mint.screen import axkit
    app, typed, at = _address_text
    if app != pid or not typed or time.monotonic() - at > 60 or focused is None or "://" in text:
        return False
    there, before = str(axkit.attr(focused, "AXValue") or "").lower(), typed.lower()
    if re.match(r"[/?&#.:=%]", text):                  # (nothing starts so by itself)
        return there.startswith(before)
    if not re.search(r"(?:://|[?&#.:=@%-])$", typed) and not (typed.endswith("/") and not _ADDRESS.match(text)):
        return False
    return there == before or (there.startswith(before)                                       # (the browser filled in the rest)
                               and there[len(before):] == str(axkit.attr(focused, "AXSelectedText") or "").lower())


def _in_address_bar(pid: int | None) -> bool:
    """Has the browser's own address bar the cursor? (Only a browser is looked into.)"""
    try:
        from mint.screen import browser_page
        return browser_page.browser_of(pid) is not None and browser_page.focused_field(pid)[0] == "address"
    except Exception:
        log.debug("address bar", exc_info=True)
        return False


def keys(key: str, modifiers: list[str] | None = None, *, pid: int | None = None) -> Result:
    """Press a key (with modifiers) in app `pid`: the events go to that process only."""
    from mint.app import control
    from mint.tools import fastinput
    if control.stopped():
        return Result("", REFUSED, "stopped by the user")
    pid = pid or front_pid()
    mods = [m.lower() for m in modifiers or []]
    typing = _puts_text(key, mods)
    if key.strip().lower() in ("return", "enter", "tab") or set(mods) & {"command", "cmd"}:     # sent, left or marked
        _address_text[:] = [None, "", 0.0]
    if key.lower() == "a" and mods == ["command"] and front_pid() != pid and _select_all(pid):
        return Result(ACCESSIBILITY, CONFIRMED, "selected all the text in the field")
    # Keys only reach the app in front (macOS gives an app behind no key window - tried 10 Dec: TextEdit ignored
    # them, and its menu commands too), so the app comes forward for them.
    with Front(pid) as front:
        if not front.ok:
            return Result(KEYS, REFUSED, front.why("for the keys"))
        if typing and terminals.asking_password(pid):          # looked at in front (Secure Input is off behind)
            return Result(KEYS, REFUSED, terminals.ASKING)
        said = fastinput.press_key(key, modifiers or [], pid=pid)
    if said and said.lower().startswith(("unknown", "cannot", "did nothing")):
        return Result(KEYS, REFUSED, said)
    return Result(KEYS, UNVERIFIABLE, front.note() if front.borrowed or front.previous else "")


def _read_value(element) -> str | None:
    from mint.screen import axkit
    raw = axkit.attr(element, "AXValue")
    return raw if isinstance(raw, str) else None


def _new_line(element) -> Result | None:
    """Return where the app can't come forward for the key: in a text area of several lines it is a line break, which
    goes in like text (22 Dec: "milk", "eggs", "bread" typed from behind became one word). None: not such a field."""
    from mint.screen import axkit, effect
    if str(axkit.attr(element, "AXRole") or "") != "AXTextArea":
        return None
    try:
        progress, _n, _note = effect.ax_insert(element, "\n", at="caret")
    except Exception:
        log.debug("new line", exc_info=True)
        return None
    return Result(ACCESSIBILITY, CONFIRMED, "Return put in as a new line; if Return sends here, it was not sent") \
        if progress == "complete" else None


def type_text(text: str, *, pid: int | None = None, enter: bool = False, clear: bool = False,
              at_end: bool = False) -> Result:
    """Type `text` into the focused field of app `pid`. A native text field takes it through accessibility (no
    keys, the app may stay behind); anything else gets key events sent to that app only. A browser's address bar
    gets real keys over what it holds (it may not count a written value as typed). Never into a password field or
    a terminal's password prompt. If the focus leaves the field or app where it began, the rest is not typed (and no Return)."""
    from mint.app import control
    from mint.screen import axkit, effect
    from mint.tools import fastinput
    if control.stopped():
        return Result("", REFUSED, "stopped by the user")
    pid = pid or front_pid()
    began = time.monotonic()
    if password_focused(pid):
        return Result("", REFUSED, "the focused field is a password field - ask the user instead")
    if terminals.asking_password(pid):
        return Result("", REFUSED, terminals.ASKING)
    focused = None
    try:
        focused = axkit.focused_element(pid)
    except Exception:
        log.debug("focused element", exc_info=True)
    address = bool(text) and _in_address_bar(pid)
    more = address and not clear and _goes_on(pid, focused, text)
    if address and not at_end and not more:
        clear = True
    total = len(text.replace("\r\n", "\n"))
    if text and not address and focused is not None and str(axkit.attr(focused, "AXRole") or "") in effect.TEXT_INPUT:
        was = _read_value(focused)
        try:
            progress, n, _note = effect.ax_insert(focused, text, at="all" if clear else "end" if at_end else "caret")
        except Exception:
            log.debug("ax insert", exc_info=True)
            progress = "rejected"
        if progress == "complete":
            if enter:
                pressed = keys("return", pid=pid)
                if not pressed.done:
                    return _new_line(focused) or Result(
                        ACCESSIBILITY, REFUSED, f"typed, but Return was not pressed (don't type it again): {pressed.detail}")
            return Result(ACCESSIBILITY, CONFIRMED)
        # partial / unverifiable / skipped (web content) / rejected: the keyboard way below. A partial write
        # left text behind: select all first so the keys replace it rather than add to it - but only when the
        # field held nothing else, or all of it was to be replaced anyway.
        if progress == "partial":
            if was and not clear:
                return Result(ACCESSIBILITY, REFUSED, f"only {n} of {total} characters were typed, then the field "
                                                      "took no more - look before typing anything else; what was "
                                                      "there before is still there")
            clear = True
        # The field changed but doesn't read back as written (a line break turned into something else, say):
        # keys now would put it in a second time. The same when it took the text and can't be read at all.
        elif progress == "unverifiable" and not clear and ((now := _read_value(focused)) is None or now != was):
            if enter:
                return Result(ACCESSIBILITY, REFUSED, "typed, but Return was not pressed: the field doesn't read "
                                                      "back as written - look first")
            return Result(ACCESSIBILITY, UNVERIFIABLE)
    before = _read_value(focused) if focused is not None else None
    with Front(pid) as front:
        if not front.ok:
            return Result(KEYS, REFUSED, front.why("to type there"))
        if terminals.asking_password(pid):                     # behind, a terminal has Secure Input off
            return Result(KEYS, REFUSED, terminals.ASKING)
        # From the field read above: a click elsewhere while waiting for the front is caught too.
        watch = fastinput.TypingWatch(pid, focused, began)
        if watch.moved():          # before select all: never over another field's text
            return Result(KEYS, REFUSED, fastinput.stopped_words(0, total, watch.reason))
        if clear:
            fastinput.press_key("a", ["command"], pid=pid)
        elif at_end:
            fastinput.press_key("down", ["command"], pid=pid)       # the end of the text
        sent = fastinput.type_unicode(text, pid=pid, watch=watch) if text else 0
        if sent < total and fastinput.stop_asked():
            return Result(KEYS, REFUSED, fastinput.stopped_words(sent, total, "the user said stop"))
        if watch.reason or (enter and watch.moved()):
            return Result(KEYS, REFUSED, fastinput.stopped_words(sent, total, watch.reason)
                          if sent < total else f"typed, but Return was not pressed: {watch.reason}")
        if enter:
            fastinput.press_key("return", pid=pid)
        if address:
            _address_text[:] = [None, "", 0.0] if enter else [pid, (_address_text[1] if more else "") + text, time.monotonic()]
    if text and not sent:
        return Result(KEYS, REFUSED, "no keys could be sent (Accessibility permission?)")
    after = _read_value(focused) if focused is not None else None
    note = front.note() if front.borrowed else ""
    if before is not None and after is not None:
        return Result(KEYS, CONFIRMED if after != before else NO_CHANGE, note)
    return Result(KEYS, UNVERIFIABLE, note)


# --- text and views, through accessibility (from behind) -----------------------------------------------------

def select_text(element, text: str = "") -> Result:
    """Select `text` inside a text field or area (all of it when empty) - the field's own selection, set through
    accessibility: no drag, no keys, works with the app behind."""
    from mint.screen import axkit, effect
    if element is None:
        return Result(ACCESSIBILITY, REFUSED, "no text field there")
    value = axkit.attr(element, "AXValue")
    if not isinstance(value, str):
        return Result(ACCESSIBILITY, REFUSED, "that isn't a text field Mint can read")
    if text:
        import re
        found = re.search(re.escape(text), value, re.I)      # in the original (lower-casing can change lengths)
        if found is None:
            return Result(ACCESSIBILITY, REFUSED, f"“{text[:60]}” isn't in that field")
        start, length = effect._utf16(value[:found.start()]), effect._utf16(value[found.start():found.end()])
    else:
        start, length = 0, effect._utf16(value)
    try:
        if axkit.attr(element, "AXFocused") is not True:
            effect.LIVE.set(element, "AXFocused", True)
            time.sleep(0.08)
        err = effect.LIVE.set(element, "AXSelectedTextRange", effect.LIVE.text_range(start, length))
    except Exception as error:
        return Result(ACCESSIBILITY, REFUSED, f"the app refused the selection ({error})")
    if err != 0:
        return Result(ACCESSIBILITY, REFUSED, f"the app refused the selection (error {err})")
    return Result(ACCESSIBILITY, CONFIRMED, f"selected {length} characters")


def reveal(element) -> Result:
    """Scroll a control into view (lists, long pages, settings panes) through accessibility only."""
    from mint.screen import ground
    if element is None or element.get("ref") is None:
        return Result(ACCESSIBILITY, REFUSED, "no such control")
    try:
        how = ground.scroll_into_view(element["ref"])
    except Exception:
        log.debug("scroll into view", exc_info=True)
        how = ""
    if not how:
        return Result(ACCESSIBILITY, REFUSED, "couldn't scroll it into view that way - scroll over the list instead")
    return Result(ACCESSIBILITY, UNVERIFIABLE, how)
