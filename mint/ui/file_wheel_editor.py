# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The wheel editor: choose which actions each kind of file gets on the quick wheel (Settings ▸ File actions ▸
"Customize wheel…", the gear on the wheel's centre, or "customize the file wheel").

    ┌─────────────────────────────────────────────────────────────┐
    │ Customize the wheel                                         │
    │ [PDF] [PDFs] [Image] [Images] [Video] [Audio] [Docs] ...    │
    │        ╭─────────╮        ACTIONS                           │
    │      ╱  wedge ... ╲       CONVERT TO  (Word) (Markdown)     │
    │     │  ( PDF )     │      MAKE SMALLER (Smaller) ...        │
    │      ╲  + (empty) ╱       SMART ✦ (Summarise) ...           │
    │        ╰─────────╯                                          │
    │ [Reset to defaults]   Slots ──●──── 6            [ Done ]   │
    └─────────────────────────────────────────────────────────────┘

Drag an action chip onto a slot to add or replace; drag a wedge out of the wheel to remove it (it poofs); drag one wedge
onto another slot to reorder; click a "+" for a menu (the keyboard and VoiceOver way). The slot count is a slider, 4-8.
Everything saves at once to settings (prefs "file_wheel" and "file_wheel_slots"); Lite reloads it through its settings
watch, so the next ⌃⌥F already shows it.

The changes to a list of action keys are plain functions (place, remove, move, reset, resize...) - tested without a window.
"""

from __future__ import annotations

import logging
import math
from pathlib import Path

import AppKit
import objc

from mint.tools import file_ops
from mint.ui import file_style
from mint.ui import file_wheel
from mint.ui import look

log = logging.getLogger("mint.ui.file_wheel_editor")

W, H = 720.0, 730.0
MIN_SLOTS, MAX_SLOTS = file_ops.SLOTS
# A pretend selection of each type: what the wheel for that type would be asked about.
SAMPLES = {"pdf": ["a.pdf"], "pdf+": ["a.pdf", "b.pdf"], "image": ["a.png"], "image+": ["a.png", "b.png"],
           "video": ["a.mov"], "audio": ["a.wav"], "document": ["a.docx"], "archive": ["a.zip"],
           "mixed": ["a.pdf", "b.png"]}


# --- the model: plain functions on a list of action keys ------------------------------------------------------------

def clamp_slots(n) -> int:
    try:
        return max(MIN_SLOTS, min(MAX_SLOTS, int(n)))
    except (TypeError, ValueError):
        return 6


def place(keys: list, key: str, slot: int, slots: int) -> list:
    """An action chip dropped on slot `slot`: it replaces what was there, or is added at the end when the slot is free.
    A chip that is already on the wheel swaps places with the one there (or goes to the end)."""
    slots = clamp_slots(slots)
    shown, hidden = list(keys[:slots]), [k for k in keys[slots:] if k != key]
    slot = max(0, min(slots - 1, int(slot)))
    if key in shown:
        i = shown.index(key)
        if slot >= len(shown):
            shown.append(shown.pop(i))
        elif i != slot:
            shown[i], shown[slot] = shown[slot], shown[i]
    elif slot < len(shown):
        shown[slot] = key
    else:
        shown.append(key)
    return shown + hidden


def remove(keys: list, key_or_index) -> list:
    """Take an action off the wheel (by key, or by its slot number)."""
    if isinstance(key_or_index, int):
        return [k for i, k in enumerate(keys) if i != key_or_index]
    return [k for k in keys if k != key_or_index]


def move(keys: list, src: int, dst: int, slots: int = MAX_SLOTS) -> list:
    """Reorder: the wedge in slot `src` goes to slot `dst` (the ones between shift by one)."""
    shown = list(keys[:clamp_slots(slots)])
    rest = list(keys[len(shown):])
    if not 0 <= src < len(shown):
        return list(keys)
    dst = max(0, min(len(shown) - 1, dst))
    shown.insert(dst, shown.pop(src))
    return shown + rest


def padded(keys: list, slots: int) -> list:
    """What the wheel shows for `slots` slots: the first ones, and None for each free slot."""
    slots = clamp_slots(slots)
    shown = list(keys[:slots])
    return shown + [None] * (slots - len(shown))


def with_keys(wheels: dict, sel: str, keys: list) -> dict:
    """The saved wheels with this selection type's list replaced."""
    out = dict(wheels or {})
    out[sel] = list(keys)
    return out


def reset(wheels: dict, sel: str) -> dict:
    """The saved wheels without this type's list (it goes back to the default)."""
    out = dict(wheels or {})
    out.pop(sel, None)
    return out


def current(sel: str, cfg: dict | None = None) -> list[str]:
    """The action keys now on the wheel for this type, in order: the user's list or the default, those that work here."""
    c = {**file_ops.SETTINGS, **(cfg if cfg is not None else file_ops.settings())}
    sample = [Path(n) for n in SAMPLES[sel]]
    chosen = (c.get("file_wheel") or {}).get(sel)
    keys = chosen if isinstance(chosen, list) else file_ops.WHEEL_DEFAULTS[sel]
    out: list[str] = []
    for key in keys:
        item = file_ops._item(key, sample, c)
        if item is not None and item.key not in out:
            out.append(item.key)
    return out or [w.key for w in file_ops.wheel_ops(sample, {**c, "file_wheel": {}})]


def tray(sel: str, cfg: dict | None = None) -> list:
    """Every action that fits this type, as wheel items (the chips under "Actions")."""
    c = {**file_ops.SETTINGS, **(cfg if cfg is not None else file_ops.settings())}
    sample = [Path(n) for n in SAMPLES[sel]]
    out = []
    for key in file_ops.available_keys(sample, c, every_format=True):
        item = file_ops._item(key, sample, c)
        if item is not None:
            out.append(item)
    return out


def items_for(sel: str, keys: list, slots: int, cfg: dict | None = None) -> list:
    """The wheel's wedges for these keys: a WheelItem per key and None for a free slot."""
    c = {**file_ops.SETTINGS, **(cfg if cfg is not None else file_ops.settings())}
    sample = [Path(n) for n in SAMPLES[sel]]
    return [None if k is None else file_ops._item(k, sample, c) for k in padded(keys, slots)]


# --- saving ---------------------------------------------------------------------------------------------------------

def save(sel: str, keys: list) -> None:
    """Save this type's list. An empty list is never saved (a wheel always keeps one wedge)."""
    if not keys:
        return
    from mint.core import prefs
    prefs.set("file_wheel", with_keys(prefs.get("file_wheel") or {}, sel, keys))


def save_reset(sel: str) -> None:
    from mint.core import prefs
    prefs.set("file_wheel", reset(prefs.get("file_wheel") or {}, sel))


def save_slots(n: int) -> None:
    from mint.core import prefs
    prefs.set("file_wheel_slots", clamp_slots(n))


# --- the window ---------------------------------------------------------------------------------------------------------

class _EditorRoot(AppKit.NSView):
    def isFlipped(self):
        return True


class _EditorTarget(AppKit.NSObject):
    def initWithOwner_(self, owner):
        self = objc.super(_EditorTarget, self).init()
        if self is None:
            return None
        self.owner = owner
        return self

    def segment_(self, sender):
        self.owner.select(file_ops.SELECTIONS[int(sender.selectedSegment())])

    def slots_(self, sender):
        self.owner.set_slots(int(round(sender.doubleValue())))

    def pick_(self, sender):
        info = sender.representedObject()
        if info is not None:
            self.owner.add_from_menu(str(info))

    def windowWillClose_(self, note):
        self.owner.closed()


class _EditorWindow(AppKit.NSWindow):
    def canBecomeKeyWindow(self):
        return True

    def cancelOperation_(self, sender):
        owner = getattr(self, "owner", None)
        if owner is not None:
            owner.close()


class Editor:
    """The editor's state and what the mouse does. `build()` makes the view (also for the offscreen pictures)."""

    def __init__(self) -> None:
        self.window = None
        self.sel = "pdf"
        self.keys: list[str] = []
        self.slots = 6
        self.wheel = None
        self.root = None
        self.tray_chips: dict = {}
        self.target = None
        self.cfg: dict | None = None             # settings used instead of the saved ones (tests, pictures)
        self.solid = False
        self.dark = False
        self.persist = True                      # save each change at once
        self.dragging = None                     # {"key", "source", "ghost"} while something is being dragged
        self.pending = None
        self.slider = None
        self.tabs = None
        self.reset_chip = None

    # --- state ----------------------------------------------------------------------------------------------------------

    def load(self, sel: str | None = None) -> None:
        if sel is not None:
            self.sel = sel
        self.slots = clamp_slots((self.cfg if self.cfg is not None else file_ops.settings()).get("file_wheel_slots"))
        self.keys = current(self.sel, self.cfg)

    def commit(self) -> None:
        if self.persist:
            save(self.sel, self.keys)
        elif self.cfg is not None:
            self.cfg["file_wheel"] = with_keys(self.cfg.get("file_wheel") or {}, self.sel, self.keys)

    def select(self, sel: str) -> None:
        self.load(sel)
        self.refresh(animated=True)

    def set_slots(self, n: int) -> None:
        self.slots = clamp_slots(n)
        if self.persist:
            save_slots(self.slots)
        elif self.cfg is not None:
            self.cfg["file_wheel_slots"] = self.slots
        self.refresh(animated=True)

    def do_reset(self) -> None:
        if self.persist:
            save_reset(self.sel)
        elif self.cfg is not None:
            self.cfg["file_wheel"] = reset(self.cfg.get("file_wheel") or {}, self.sel)
        self.keys = current(self.sel, self.cfg)
        self.refresh(animated=True)

    def apply(self, keys: list, animated: bool = True) -> None:
        self.keys = keys
        self.commit()
        self.refresh(animated=animated)

    def add_from_menu(self, key: str) -> None:
        slot = len(self.keys[:self.slots])
        self.apply(place(self.keys, key, slot, self.slots))

    # --- building -----------------------------------------------------------------------------------------------------------

    def build(self) -> AppKit.NSView:
        self.load(self.sel)
        self.target = _EditorTarget.alloc().initWithOwner_(self)
        root = _EditorRoot.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, H))
        root.setWantsLayer_(True)
        dark = self.dark if self.solid else look.dark(root)
        if self.solid:
            root.layer().setBackgroundColor_(file_style.cg_rgba((0.13, 0.13, 0.15) if dark else (0.97, 0.97, 0.98), 1.0))
            root.layer().setCornerRadius_(16)
        self.root = root
        title = self._label(root, "Customize the wheel", 28, 38, 400, 20, AppKit.NSFontWeightSemibold)
        self._label(root, "Pick what each kind of file gets. Changes save as you go.", 28, 62, 480, 15, size=12,
                    color=AppKit.NSColor.secondaryLabelColor())
        title.setAccessibilityLabel_("Customize the wheel")
        tabs = AppKit.NSSegmentedControl.segmentedControlWithLabels_trackingMode_target_action_(
            [file_ops.SELECTION_TITLES[s] for s in file_ops.SELECTIONS], AppKit.NSSegmentSwitchTrackingSelectOne,
            self.target, "segment:")
        tabs.setSegmentStyle_(AppKit.NSSegmentStyleRounded)
        tabs.setSelectedSegment_(file_ops.SELECTIONS.index(self.sel))
        tabs.setFrame_(AppKit.NSMakeRect(28, 90, W - 56, 28))
        root.addSubview_(tabs)
        self.tabs = tabs
        # the wheel (a little room round it for its lean and its shadow)
        self.wheel = file_wheel.make_view([], items=self._items(), solid=self.solid, dark=dark if self.solid else None,
                                          editor=self, depth=True, title=file_ops.SELECTION_TITLES[self.sel],
                                          caption=self._caption(), blocked=False)
        self.wheel.setFrameOrigin_((20, 130))
        root.addSubview_(self.wheel)
        self._tray(root, dark)
        # bottom bar
        self.reset_chip = file_style.make_chip("Reset to defaults", "arrow.counterclockwise", "Files", self.do_reset)
        self.reset_chip.setFrameOrigin_((28, H - 24 - 30))
        root.addSubview_(self.reset_chip)
        self._label(root, "Slots", 190, H - 24 - 24, 40, 16, size=12, color=AppKit.NSColor.secondaryLabelColor())
        slider = AppKit.NSSlider.sliderWithValue_minValue_maxValue_target_action_(float(self.slots), MIN_SLOTS, MAX_SLOTS,
                                                                                  self.target, "slots:")
        slider.setNumberOfTickMarks_(MAX_SLOTS - MIN_SLOTS + 1)
        slider.setAllowsTickMarkValuesOnly_(True)
        slider.setFrame_(AppKit.NSMakeRect(232, H - 24 - 29, 150, 26))
        slider.setAccessibilityLabel_("Number of slots on the wheel")
        root.addSubview_(slider)
        self.slider = slider
        self.count = self._label(root, str(self.slots), 390, H - 24 - 24, 24, 16, size=12, weight=AppKit.NSFontWeightSemibold)
        done = file_style.make_chip("Done", "", "Files", self.close, accent=True, height=30)
        done.setFrame_(AppKit.NSMakeRect(W - 28 - 90, H - 24 - 30, 90, 30))
        done.label_view.setFrameOrigin_(((90 - done.label_view.frame().size.width) / 2, done.label_view.frame().origin.y))
        root.addSubview_(done)
        return root

    def _label(self, view, text: str, x: float, y: float, w: float, h: float, weight=None, size: float = 17, color=None):
        field = AppKit.NSTextField.labelWithString_(text)
        field.setFont_(AppKit.NSFont.systemFontOfSize_weight_(size, weight) if weight is not None
                       else AppKit.NSFont.systemFontOfSize_(size))
        field.setTextColor_(color or AppKit.NSColor.labelColor())
        field.setFrame_(AppKit.NSMakeRect(x, y, w, h))
        view.addSubview_(field)
        return field

    def _caption(self) -> str:
        return f"{len(self.keys[:self.slots])} of {self.slots} slots"

    def _items(self) -> list:
        return items_for(self.sel, self.keys, self.slots, self.cfg)

    def _tray(self, root, dark: bool) -> None:
        before = set(root.subviews())
        self._tray_build(root, dark)
        self.tray_views = [v for v in root.subviews() if v not in before]

    def _tray_build(self, root, dark: bool) -> None:
        x0, y = 410.0, 138.0
        right = W - 28
        self._label(root, "ACTIONS", x0, y - 2, 120, 14, size=10, weight=AppKit.NSFontWeightSemibold,
                    color=AppKit.NSColor.tertiaryLabelColor())
        y += 20
        self.tray_chips = {}
        used = set(self.keys[:self.slots])
        by_group: dict[str, list] = {}
        for item in tray(self.sel, self.cfg):
            by_group.setdefault(item.group, []).append(item)
        for group in ("Convert to", "Make smaller", "Pages", "Edit", "Smart", "Files"):
            items = by_group.get(group)
            if not items:
                continue
            tint = file_style.group_rgb(group, dark)
            dot = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(x0, y + 4, 6, 6))
            dot.setWantsLayer_(True)
            dot.layer().setCornerRadius_(3)
            dot.layer().setBackgroundColor_(file_style.cg_rgba(tint, 1.0))
            root.addSubview_(dot)
            self._label(root, file_style.GROUP_TITLES.get(group, group).upper(), x0 + 12, y, 200, 14, size=10,
                        weight=AppKit.NSFontWeightSemibold, color=AppKit.NSColor.tertiaryLabelColor())
            y += 20
            chips = []
            for item in items:
                title = item.label.replace("Make one PDF…", "Merge…") + (" ✦" if item.ai else "")
                chip = file_style.make_chip(title, item.symbol, item.group, (lambda k=item.key: self.add_from_menu(k)),
                                            height=26)
                chip.muted = item.key in used
                chip.drag_handler = (lambda phase, event, c=chip, k=item.key: self.tray_drag(phase, event, k, c))
                chip.setAccessibilityLabel_(f"{item.full}: add to the wheel")
                chip._tint()
                chips.append(chip)
                self.tray_chips[item.key] = chip
            y = file_style.chip_flow(root, chips, x0, y, right, gap=6) + 14

    def refresh(self, animated: bool = False) -> None:
        """The model changed: the wheel, the tray and the slot count follow."""
        if self.root is None:
            return
        self.wheel.items = self._items()
        self.wheel.centre_caption = self._caption()
        self.wheel.hover = self.wheel.focus = None
        self.wheel.rebuild()
        self.wheel.tilt(0, 0)
        if animated:
            self.wheel.animate_open()
        for view in getattr(self, "tray_views", []):
            view.removeFromSuperview()
        self._tray(self.root, self.dark if self.solid else look.dark(self.root))
        if self.slider is not None:
            self.slider.setDoubleValue_(float(self.slots))
        if getattr(self, "count", None) is not None:
            self.count.setStringValue_(str(self.slots))
        if self.tabs is not None:
            self.tabs.setSelectedSegment_(file_ops.SELECTIONS.index(self.sel))

    # --- the mouse on the wheel ----------------------------------------------------------------------------------------------

    def _hit(self, view, event):
        return view._where(event)

    def moved(self, view, event) -> None:
        point = view.convertPoint_fromView_(event.locationInWindow(), None)
        view.tilt(max(-1, min(1, (point.x - file_wheel.C) / 180)), max(-1, min(1, (point.y - file_wheel.C) / 180)))
        hit = self._hit(view, event)
        view.set_hover(hit[1] if hit and hit[0] == "wedge" else None)

    def down(self, view, event) -> None:
        hit = self._hit(view, event)
        self.pending = None
        if hit and hit[0] == "wedge":
            i = hit[1]
            self.pending = {"slot": i, "start": event.locationInWindow(), "key": self.keys[i] if i < len(self.keys) else None}

    def dragged(self, view, event) -> None:
        pending = self.pending
        if pending is None or pending.get("key") is None:
            return
        start = pending["start"]
        here = event.locationInWindow()
        if self.dragging is None and math.hypot(here.x - start.x, here.y - start.y) < 5:
            return
        if self.dragging is None:
            self.dragging = {"key": pending["key"], "source": pending["slot"], "ghost": None}
            view.wedges[pending["slot"]]["holder"].setOpacity_(0.3)
        self._track(event)

    def up(self, view, event) -> None:
        pending, self.pending = self.pending, None
        drag = self.dragging
        if drag is None:
            if pending is not None and pending.get("key") is None:      # a click on a free slot: the menu
                self.menu(pending["slot"], event)
            elif pending is None:
                hit = self._hit(view, event)
                if hit and hit[0] == "wedge" and hit[1] >= len(self.keys):
                    self.menu(hit[1], event)
            return
        self._drop(event)

    # --- dragging a chip from the tray ----------------------------------------------------------------------------------------

    def tray_drag(self, phase: str, event, key: str, chip) -> None:
        if phase == "move":
            if self.dragging is None:
                self.dragging = {"key": key, "source": None, "ghost": None}
            self._track(event)
        elif phase == "end":
            self._drop(event)

    def _track(self, event) -> None:
        """Move the ghost with the pointer and light the slot under it (or mark "drop to remove")."""
        drag = self.dragging
        point = self.root.convertPoint_fromView_(event.locationInWindow(), None)
        self.drag_to(drag["key"], (point.x, point.y), drag.get("source"))

    def drag_to(self, key: str, point: tuple, source=None) -> None:
        """Show `key` being dragged, with the pointer at `point` (the editor's coordinates, y down)."""
        drag = self.dragging = self.dragging or {"key": key, "source": source, "ghost": None}
        item = file_ops._item(key, [Path(n) for n in SAMPLES[self.sel]], {**file_ops.SETTINGS, **(self.cfg or {})})
        if drag.get("ghost") is None and item is not None:
            ghost = file_style.make_chip(item.label, item.symbol, item.group, None, height=30)
            ghost.setWantsLayer_(True)
            ghost.layer().setShadowOpacity_(0.35)
            ghost.layer().setShadowRadius_(10)
            ghost.layer().setShadowOffset_(AppKit.NSMakeSize(0, -4))
            ghost.layer().setShadowColor_(AppKit.NSColor.blackColor().CGColor())
            ghost.hovered = True
            ghost.accent = False
            self.root.addSubview_(ghost)
            drag["ghost"] = ghost
        ghost = drag.get("ghost")
        if ghost is not None:
            ghost.setFrameOrigin_((point[0] - ghost.frame().size.width / 2, point[1] - 15))
        slot = self.slot_at(point)
        drag["target"] = slot
        self.wheel.set_hover(slot if isinstance(slot, int) else None)
        if ghost is not None:
            ghost.label_view.setAlphaValue_(1.0)
            ghost.setAlphaValue_(0.55 if slot == "out" and drag.get("source") is not None else 1.0)

    def slot_at(self, point: tuple):
        """The slot under a point in the editor's coordinates: its number, "out" beyond the wheel (a wedge dropped
        there is removed), or None."""
        origin = self.wheel.frame().origin
        lx, ly = point[0] - origin.x, self.wheel.frame().size.height - (point[1] - origin.y)      # (this view is y up)
        r = math.hypot(lx - file_wheel.C, ly - file_wheel.C)
        if r > file_wheel.R_GLASS + 14:
            return "out"
        hit = file_wheel.hit_test(lx - file_wheel.C, ly - file_wheel.C, len(self.wheel.items))
        return hit[1] if hit and hit[0] == "wedge" else None

    def _drop(self, event) -> None:
        drag, self.dragging = self.dragging, None
        if drag is None:
            return
        point = self.root.convertPoint_fromView_(event.locationInWindow(), None)
        self.finish_drag(drag, (point.x, point.y))

    def finish_drag(self, drag: dict, point: tuple) -> None:
        """Let go at `point`: place the chip on the slot, move the wedge, or poof it away outside the wheel."""
        slot = self.slot_at(point)
        ghost = drag.get("ghost")
        key, source = drag["key"], drag.get("source")
        if source is not None and slot == "out":
            if len(self.keys[:self.slots]) <= 1:               # the last wedge stays: it snaps back with a shake
                if ghost is not None:
                    ghost.removeFromSuperview()
                self.shake()
                self.refresh()
                return
            self._poof(ghost)
            self.apply(remove(self.keys, key))
            return
        if ghost is not None:
            ghost.removeFromSuperview()
        if isinstance(slot, int):
            if source is not None and slot != source:
                self.apply(move(self.keys, source, slot, self.slots))
                return
            if source is None:
                self.apply(place(self.keys, key, slot, self.slots))
                return
        self.refresh()

    def shake(self) -> None:
        """A gentle side-to-side shake of the wheel: "that one has to stay"."""
        import Quartz
        if self.wheel is None or self.wheel.pivot is None:
            return
        shake = Quartz.CAKeyframeAnimation.animationWithKeyPath_("transform.translation.x")
        shake.setValues_([0, -7, 6, -4, 2, 0])
        shake.setDuration_(0.32)
        self.wheel.pivot.addAnimation_forKey_(shake, "shake")

    def _poof(self, ghost) -> None:
        """The wedge dragged out puffs away: it grows a little and fades (Core Animation)."""
        import Quartz
        if ghost is None:
            return
        layer = ghost.layer()
        grow = Quartz.CABasicAnimation.animationWithKeyPath_("transform.scale")
        grow.setFromValue_(1.0)
        grow.setToValue_(1.6)
        fade = Quartz.CABasicAnimation.animationWithKeyPath_("opacity")
        fade.setFromValue_(1.0)
        fade.setToValue_(0.0)
        group = Quartz.CAAnimationGroup.animation()
        group.setAnimations_([grow, fade])
        group.setDuration_(0.22)
        group.setFillMode_(Quartz.kCAFillModeForwards)
        group.setRemovedOnCompletion_(False)
        layer.addAnimation_forKey_(group, "poof")

        def gone() -> None:
            ghost.removeFromSuperview()
        from PyObjCTools import AppHelper
        AppHelper.callLater(0.24, gone)

    def menu(self, slot: int, event) -> None:
        """Click on a free slot: a menu of the actions that aren't on the wheel yet."""
        menu = AppKit.NSMenu.alloc().initWithTitle_("Add an action")
        used = set(self.keys[:self.slots])
        for item in tray(self.sel, self.cfg):
            if item.key in used:
                continue
            entry = menu.addItemWithTitle_action_keyEquivalent_(item.full + (" ✦" if item.ai else ""), "pick:", "")
            entry.setTarget_(self.target)
            entry.setRepresentedObject_(item.key)
            entry.setImage_(file_style.symbol(item.symbol, 13, rgb=file_style.group_rgb(item.group, look.dark(self.root))))
        if menu.numberOfItems():
            AppKit.NSMenu.popUpContextMenu_withEvent_forView_(menu, event, self.wheel)

    # --- the window ------------------------------------------------------------------------------------------------------------

    def show(self, sel: str | None = None) -> None:
        if self.window is not None:
            self.window.makeKeyAndOrderFront_(None)
            if sel:
                self.select(sel)
            return
        self.sel = sel or self.sel
        self.persist = True
        self.cfg = None
        self.solid = False
        root = self.build()
        window = _EditorWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            AppKit.NSMakeRect(0, 0, W, H), AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable
            | AppKit.NSWindowStyleMaskFullSizeContentView, AppKit.NSBackingStoreBuffered, False)
        window.owner = self
        window.setTitle_("Customize the wheel")
        window.setTitleVisibility_(AppKit.NSWindowTitleHidden)
        window.setTitlebarAppearsTransparent_(True)
        window.setReleasedWhenClosed_(False)
        window.setMovableByWindowBackground_(False)   # moved by its title bar only: a drag on a chip or a wedge is that item's, not the window's
        window.setOpaque_(False)
        window.setBackgroundColor_(AppKit.NSColor.clearColor())
        window.setHasShadow_(True)
        window.setDelegate_(self.target)
        window.setAcceptsMouseMovedEvents_(True)
        glass = AppKit.NSVisualEffectView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, H))
        glass.setMaterial_(AppKit.NSVisualEffectMaterialPopover)
        glass.setBlendingMode_(AppKit.NSVisualEffectBlendingModeBehindWindow)
        glass.setState_(AppKit.NSVisualEffectStateActive)
        glass.addSubview_(root)
        window.setContentView_(glass)
        window.center()
        self.window = window
        self.wheel.rebuild()                                  # (now it has a window: scale and appearance)
        AppKit.NSApp.activateIgnoringOtherApps_(True)
        window.makeKeyAndOrderFront_(None)
        self.wheel.animate_open()

    on_close = None                      # called (once) when the window goes: Settings redraws its preview

    def close(self) -> None:
        window, self.window = self.window, None
        if window is not None:
            window.setDelegate_(None)
            window.close()
            self._told()

    def closed(self) -> None:
        self.window = None
        self._told()

    def _told(self) -> None:
        callback, self.on_close = self.on_close, None
        if callback is not None:
            try:
                callback()
            except Exception:
                log.debug("editor on_close", exc_info=True)


editor = Editor()


def open_editor(paths: list[Path] | None = None) -> None:
    """Open the editor on the wheel for what these files are (the PDF wheel when none); main thread."""
    editor.show(file_ops.selection_key(list(paths)) if paths else None)
