# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
""""Where is the Export button?": find the control, outline it and say where it is. Nothing is ever pressed.

In order: a control in the window; one scrolled out of view (brought into view through Accessibility); one in the
menu bar (its path is said and the menu's title outlined, the menu stays closed); one in a pop-up menu Mint has
read before; and, last, looking at the screen itself (screen/pointer.py).
"""

from __future__ import annotations

import logging
import time

from mint.screen import axkit, ground, numbers

log = logging.getLogger("mint.screen.where")

OUTLINE_FOR = 8.0
MENU_MOST = 1500          # menu items read at most


def menu_path(pid: int, target: str) -> tuple | None:
    """(["File", "Export as PDF…"], box of the "File" title, enabled) for the menu command `target` names, read
    from the closed menus. None when there is none, or several different ones."""
    core = ground._core(target)
    if not core or not pid:
        return None
    app = ground.AX.AXUIElementCreateApplication(pid)
    axkit.bound(app)
    bar = axkit.attr(app, "AXMenuBar")
    tops = list(axkit.attr(bar, "AXChildren") or []) if bar is not None else []
    hits, read = [], 0
    stack = [(t, [str(axkit.attr(t, "AXTitle") or "")], t) for t in reversed(tops[1:])]     # (not the Apple menu)
    while stack and read < MENU_MOST:
        node, path, top = stack.pop()
        children = list(axkit.attr(node, "AXChildren") or [])
        for menu in [c for c in children if axkit.attr(c, "AXRole") == "AXMenu"]:
            children = list(axkit.attr(menu, "AXChildren") or [])
        for item in children:
            if axkit.attr(item, "AXRole") != "AXMenuItem":
                continue
            read += 1
            title = str(axkit.attr(item, "AXTitle") or "")
            words = " ".join(ground._words(title))
            if not words:
                continue
            rank = 2 if words == core else 1 if len(core) > 3 and f" {core} " in f" {words} " else 0
            if rank:
                hits.append((rank, len(path), path + [title], top, axkit.attr(item, "AXEnabled") is not False))
            if len(path) < 3:
                stack.append((item, path + [title], top))
    if not hits:
        return None
    best = max(h[0] for h in hits)
    hits = [h for h in hits if h[0] == best]
    if len(hits) > 1 and best < 2:
        return None
    _rank, _depth, path, top, enabled = min(hits, key=lambda h: h[1])
    return path, axkit.frame(top), enabled


def _outline(box, label: str) -> bool:
    from mint.ui.effects import fx
    shown = fx.highlight(*box, seconds=OUTLINE_FOR, label=label[:40], always=True)
    if shown:
        try:
            from mint.screen import pointer
            pointer._visit(box)
        except Exception:
            log.debug("visit", exc_info=True)
    return shown


def _found(element: dict, inv: dict, how: str = "") -> str:
    x, y, w, h = element["box"]
    name = f"{element.get('kind') or 'control'} '{str(element.get('label') or '')[:50]}'"
    place = ground._where(element["box"], inv.get("window")).strip() if inv.get("window") else ""
    row = f" next to '{str(element['within'])[:40]}'" if element.get("within") else ""
    covered = ground.owner_at(x + w / 2, y + h / 2) not in (inv.get("pid"), None)
    drawn = not covered and _outline(element["box"], str(element.get("label") or "here"))
    return ("SHOWN, nothing pressed: the " + name + row + (f" is {place}" if place else " is")
            + f" in {inv.get('app')}" + (f" ({how})" if how else "")
            + (", outlined on screen now." if drawn else
               ", behind another window." if covered else ".")
            + " Say where it is; the user presses it.")


def _by_looking(target: str, app: str) -> str:
    from mint.screen import pointer
    result = pointer.show(target, "box", "", True, app=app)
    return result if result.startswith("FAILED") else "SHOWN, nothing pressed. " + result


def show(target: str, app=None) -> str:
    """Point at `target` in the front window (or `app`'s)."""
    target = " ".join(str(target or "").split())
    if not target:
        return "FAILED: say which control to point at."
    if app is not None and ground.front_app() is not None \
            and ground.front_app().processIdentifier() != app.processIdentifier():
        ground.bring_forward(app)                     # they want to see it
        time.sleep(0.2)
    numbers.clear()
    name = app.localizedName() if app is not None else ""
    inv = ground.inventory(app)
    inv = ground.settle_pending(inv) or inv
    pool = ground.candidates(inv, "click")
    ties = numbers.tied(target, pool, inv.get("window"))
    if ties and numbers.available() and len(ties) <= numbers.MOST_ALIKE:
        lines = numbers.offer(ties, inv, "show")
        return (f"SHOWN, nothing pressed: {len(ties)} controls in {inv.get('app')} are called that, now tagged "
                f"1-{len(ties)} on screen: " + "; ".join(lines) + ". Say so and ask which they mean.")
    chosen, _why = ground.choose_by_text(target, pool, inv.get("window"))
    if chosen is not None:
        return _found(chosen, inv)
    scrolled = ground._scroll_to_named(target, "click", inv)
    if scrolled is not None:
        element, fresh, _why = scrolled
        return _found(element, fresh, "it was further along; scrolled it into view")
    menu = menu_path(inv.get("pid"), target)
    if menu is not None:
        path, box, enabled = menu
        words = " > ".join(path)
        if box:
            _outline(box, words)
        return (f"SHOWN, nothing pressed or opened: it is in {inv.get('app')}'s menu bar: {words}"
                + ("" if enabled else " (greyed out right now)") + ". Say that path; the menu stays closed.")
    held = ground._menus.get(inv.get("pid"))
    if held and ground._option_named(target, held):
        button = next((e for e in pool if e.get("ref") == held["ref"]), None)
        if button is not None:
            _outline(button["box"], held["label"])
        return (f"SHOWN, nothing pressed: '{ground._option_named(target, held)}' is a choice in the {held['name']}"
                f" in {inv.get('app')}. Say to open that and pick it.")
    chosen, fresh, _why = ground.ground(target, "click", inv)
    if chosen is not None:
        return _found(chosen, fresh)
    return _by_looking(target, name or "")
