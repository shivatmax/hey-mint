# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Numbers on the screen, for when one name fits several controls, and for "show numbers".

Three "Delete" buttons and "click Delete": each gets a numbered tag, the user says which, and exactly that control
is acted on - found again in a fresh reading of the window first. It may have moved (followed) or gone (said so);
a different control that took its place is never pressed.

The tags are drawn by ui/effects.py on Mint's click-through overlay, which screen captures leave out. While they
are up a small thread watches for Stop, the window going away or scrolling, and the 20 seconds; with no tags there
is no thread and nothing running.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass

log = logging.getLogger("mint.screen.numbers")

SHOWN_FOR = 20.0          # seconds the tags stay up
KEPT_FOR = 30.0           # ... and a spoken answer still counts (it can come a moment after them)
ASKED_FOR = 200.0         # ... and while the guard is asking about the picked one (guard.WAIT_MAC)
GONE_FOR = 180.0          # "number 2" this long after the tags went is refused, never guessed at
MOST_ALIKE = 9
MOST_ALL = 40
TICK = 0.4


@dataclass
class Choice:
    items: list                 # [(element, context)] - number n is items[n-1]
    pid: int
    window_id: int
    action: str
    text: str = ""
    press_return: bool = False
    replace: bool = True
    at: float = 0.0
    keep: float = KEPT_FOR
    generation: int = 0
    showing: bool = False
    request: str = ""           # what the user had asked for: "two" goes with it


@dataclass
class Picked:
    element: dict | None = None
    app: object = None
    action: str = "click"
    text: str = ""
    press_return: bool = False
    replace: bool = True
    number: int = 0
    problem: str = ""
    request: str = ""           # the request that "two" answers for, when the user said only that


_lock = threading.RLock()
_choice: Choice | None = None
_gone_at = -1e9


# --- what the user said ----------------------------------------------------------------------

_NUMBERS = {
    1: "one first ek pehla pahla pehle pehli एक पहला पहले पहली 1st",
    2: "two second do dusra doosra dusre doosre dusri doosri दो दूसरा दूसरे दूसरी 2nd",
    3: "three third teen tisra teesra tisre teesre tisri तीन तीसरा तीसरे तीसरी 3rd",
    4: "four fourth char chaar chautha chauthe chauthi चार चौथा चौथे चौथी 4th",
    5: "five fifth paanch panch paanchva paanchwa पांच पाँच पांचवा पाँचवाँ 5th",
    6: "six sixth chhe chah chhah chhata छह छः छठा 6th",
    7: "seven seventh saat saatva सात सातवां 7th",
    8: "eight eighth aath aathva आठ आठवां 8th",
    9: "nine ninth nau nauva नौ नौवां 9th",
    10: "ten tenth das dasva दस दसवां 10th",
    11: "eleven eleventh", 12: "twelve twelfth", 13: "thirteen thirteenth", 14: "fourteen fourteenth",
    15: "fifteen fifteenth", 16: "sixteen sixteenth", 17: "seventeen seventeenth", 18: "eighteen eighteenth",
    19: "nineteen nineteenth", 20: "twenty twentieth", 30: "thirty thirtieth", 40: "forty fortieth",
}
_WORD = {word: n for n, words in _NUMBERS.items() for word in words.split()}
_TENS = {"twenty": 20, "thirty": 30}
_SAY_FILLER = set("click press tap select choose pick open on the number no num option tag please ji wala wale wali "
                  "vala vale vali नंबर नम्बर वाला वाले वाली पर को".split())
_EXPLICIT = re.compile(r"(^|\s)(number|no\.|नंबर|नम्बर)(\s|$)|#", re.I)


def parse(said, count: int = 0) -> int | None:
    """The number in an answer that is only a number: "2", "number two", "the second one", "do number", "last one".
    None for anything else ("delete", "2 files", "7 button")."""
    text = re.sub(r"[\"'“”‘’.,!?#:()\[\]]", " ", str(said or "").lower())
    words = [w for w in text.replace("-", " ").split() if w not in _SAY_FILLER]
    if len(words) == 2 and words[0] in _TENS and 0 < _WORD.get(words[1], 0) < 10:
        return _TENS[words[0]] + _WORD[words[1]]
    if len(words) > 1:
        words = [w for w in words if w != "one"] or ["one"]        # "the second one"
    if len(words) != 1:
        return None
    word = words[0]
    if word == "last" and count:
        return count
    digits = re.fullmatch(r"(\d{1,2})(st|nd|rd|th)?", word)
    if digits:
        return int(digits.group(1)) or None
    return _WORD.get(word)


_COMMAND = re.compile(r"\s*(?:(show|put|hide|remove|clear)\s+)?(?:the\s+|me\s+(?:the\s+)?)?numbers"
                      r"(?:\s+(?:on\s+)?(?:the\s+)?(?:screen|everything|window))?\s*", re.I)


def command(action: str, target: str) -> str:
    """"show" / "hide" when the call is about the tags themselves, else ''."""
    found = _COMMAND.fullmatch(target or "")
    if not found or (not found.group(1) and action != "show"):      # a button really called "Numbers"
        return ""
    return "hide" if (found.group(1) or "").lower() in ("hide", "remove", "clear") else "show"


# --- which controls share a name -------------------------------------------------------------

def _norm(label: str) -> str:
    return " ".join(re.findall(r"\w+", str(label or "").lower()))


def _same_spot(a: dict, b: dict) -> bool:
    """Two entries for one thing: a button and the group or text drawn over it."""
    from mint.screen import ground
    ax, ay, aw, ah = a["box"]
    bx, by, bw, bh = b["box"]
    cx, cy = bx + bw / 2, by + bh / 2
    return ground._overlap(a["box"], b["box"]) > 0.5 or (ax <= cx <= ax + aw and ay <= cy <= ay + ah)


def _distinct(elements: list) -> list:
    kept = []
    for e in sorted(elements, key=lambda e: (not e.get("interactive"), e["box"][2] * e["box"][3])):
        if not any(_same_spot(e, k) for k in kept):
            kept.append(e)
    return kept


def _reading_order(elements: list) -> list:
    return sorted(elements, key=lambda e: (round(e["box"][1] / 12), e["box"][0]))


def tied(target: str, pool: list, area=None) -> list:
    """The controls that are equally what `target` names - same name, nothing said to tell them apart - in reading
    order. [] when there is one best, or none."""
    from mint.screen import ground
    core = ground._core(target)
    if not core:
        return []
    said = " ".join(w for w in ground._words(target) if w not in ("the", "a", "an"))
    usable = [e for e in pool if e.get("interactive") and e.get("actionable") is not False and e.get("label")]
    hits = [e for e in usable if _norm(e["label"]) in (core, said)]
    if not hits:                                   # "delete" for three "Delete draft" buttons
        hits = [e for e in usable if f" {core} " in f" {_norm(e['label'])} "]
        if len({_norm(e["label"]) for e in hits}) != 1:
            return []                              # different names: the usual choosing can tell them apart
    words = ground._words(target)
    roles = set().union(*(ground._KIND_HINTS.get(w, set()) for w in words)) if words else set()
    hits = [e for e in hits if e["role"] in roles] or hits
    places = [w for w in words if w in ground._PLACES]
    if places and area:
        hits = [e for e in hits if ground._place_ok(e, places, area) > 0] or hits
    hits = _distinct(hits)
    return _reading_order(hits) if len(hits) > 1 else []


_WEIGHT = {"AXButton": 5, "AXTextField": 5, "AXTextArea": 5, "AXSearchField": 5, "AXComboBox": 5, "AXPopUpButton": 5,
           "AXMenuButton": 5, "AXCheckBox": 5, "AXSwitch": 5, "AXRadioButton": 5, "AXLink": 4, "AXTab": 4,
           "AXMenuItem": 4, "AXCell": 2, "AXRow": 2}


def clickable(inv: dict, most: int = MOST_ALL) -> list:
    """What can be clicked in the window, the most useful `most`, in reading order."""
    from mint.screen import ground
    pool = [e for e in ground.candidates(inv, "click") if e.get("interactive") and e.get("actionable") is not False
            and e["box"][2] >= 8 and e["box"][3] >= 8]
    pool = _distinct(pool)
    pool.sort(key=lambda e: -(_WEIGHT.get(e["role"], 1) + (2 if e.get("label") else 0)))
    return _reading_order(pool[:most])


# --- the same control, later -----------------------------------------------------------------

_AGES = re.compile(r"\b\d+\s*(?:s|sec|secs|seconds?|m|min|mins|minutes?|h|hr|hrs|hours?|d|days?)\s+ago\b|"
                   r"\b\d{1,2}:\d{2}(?::\d{2})?\b|\bjust now\b", re.I)


def context(element: dict, elements: list) -> tuple:
    """What the row around a control says: what tells three "Delete" buttons apart."""
    within = element.get("within") or ""
    top, bottom = element["box"][1] - 4, element["box"][1] + element["box"][3] + 4
    near = []
    for e in elements:
        if e is element or not e.get("label") or e["label"] == element["label"]:
            continue
        cy = e["box"][1] + e["box"][3] / 2
        if (e.get("within") == within) if within else (top <= cy <= bottom):
            near.append(" ".join(_AGES.sub("", e["label"]).split()))
    return tuple(sorted(near))[:12]


def _key(e: dict) -> tuple:
    return (e["role"], _norm(e.get("label")), e.get("within") or "")


def told_apart(element: dict, elements: list) -> bool:
    """Would this control be known again by its row alone? Only when no other one looks like it, and its row says
    something of its own: "Alex" beside it, not just the next button - every row has an "Edit"."""
    row = context(element, elements)
    if sum(_key(e) == _key(element) and context(e, elements) == row for e in elements) != 1:
        return False
    if element.get("within"):
        return True
    said = {" ".join(_AGES.sub("", e["label"]).split()) for e in elements if e.get("label") and not e.get("interactive")}
    return any(words in said for words in row)


def refind(element: dict, row: tuple, inv: dict, same_only: bool = False) -> dict | None:
    """`element` (with the row text `row`) in a fresh reading `inv`; None when it is not certainly there: the very
    same control, or (not `same_only`) the one that looks like it when that was enough to tell it by."""
    elements = inv.get("elements") or []
    alike = [e for e in elements if _key(e) == _key(element) and context(e, elements) == row]
    same = [e for e in alike if e.get("ref") is not None and e["ref"] == element.get("ref")]
    if same:
        return same[0]
    return alike[0] if len(alike) == 1 and not same_only and element.get("_told_apart") else None


# --- showing them ----------------------------------------------------------------------------

def available() -> bool:
    """Tags can be drawn, and there is a user in this conversation to answer (not a background job)."""
    from mint.ui.effects import fx
    if not fx.built:
        return False
    try:
        from mint.app import background
        return background.current() is None
    except Exception:
        return True


def _describe(n: int, e: dict, row: tuple, area) -> str:
    from mint.screen import ground
    name = " ".join(str(e.get("label") or "").split())[:40]
    beside = " ".join(str(e.get("within") or ", ".join(row[:2])).split())[:40]
    place = ground._where(e["box"], area) if area else ""
    return (f"{n} {e.get('kind') or 'control'} '{name}'" + (f" (by {beside})" if beside else "")
            + (f" {place.strip()}" if place else ""))


def offer(elements: list, inv: dict, action: str, text: str = "", press_return: bool = False,
          replace: bool = True) -> list[str]:
    """Tag these controls. -> one line about each, numbered as tagged."""
    global _choice
    from mint.app import control, live
    from mint.ui.effects import fx
    everything = inv.get("elements") or []
    items = [(dict(e, _told_apart=told_apart(e, everything)), context(e, everything)) for e in elements]
    clear()
    choice = Choice(items, inv.get("pid") or 0, inv.get("window_id") or 0, action, text, press_return, replace,
                    at=time.monotonic(), generation=control.generation(), showing=True, request=live.request() or "")
    with _lock:
        _choice = choice
    boxes = [e["box"] for e, _ in items]
    mine = {e.get("id") for e, _ in items}
    others = [e["box"] for e in everything if e.get("label") and e.get("id") not in mine
              and e["box"][2] * e["box"][3] < 60_000]
    fx.numbers(boxes, others, SHOWN_FOR)
    _watch(choice)
    return [_describe(n, e, row, inv.get("window")) for n, (e, row) in enumerate(items, 1)]


def clear() -> None:
    """Take the tags down and forget what they stood for."""
    global _choice, _gone_at
    with _lock:
        had, _choice = _choice, None
        if had is not None:
            _gone_at = time.monotonic()
    if had is not None:
        _hide(had)


def _hide(choice: Choice) -> None:
    if choice.showing:
        choice.showing = False
        from mint.ui.effects import fx
        fx.clear_numbers()


def current() -> Choice | None:
    """The open choice, or None: answered, stopped or too old."""
    from mint.app import control
    with _lock:
        choice = _choice
    if choice is None:
        return None
    if control.generation() != choice.generation or time.monotonic() - choice.at > choice.keep:
        clear()
        return None
    return choice


def _window_box(window_id: int):
    from mint.screen import capture
    info = capture.window_info(window_id) if window_id else None
    if not window_id:
        return ()
    if not info or not info.get("kCGWindowIsOnscreen"):
        return None
    b = info.get("kCGWindowBounds") or {}
    return (b.get("X"), b.get("Y"), b.get("Width"), b.get("Height"))


def _front_pid() -> int | None:
    from mint.screen import ground
    app = ground.front_app()
    return app.processIdentifier() if app is not None else None


def _look(choice: Choice) -> tuple:
    """Where the window and the tagged controls are now, whose window is in front, and which one that is."""
    from mint.screen import axkit
    # Every one of them: the first few may be a toolbar's, which stays put while the list under it scrolls.
    frames = tuple(axkit.frame(e["ref"]) if e.get("ref") is not None else None for e, _ in choice.items)
    focused = axkit.window_id(axkit.focused_window(choice.pid)) if choice.pid else None
    return _front_pid(), _window_box(choice.window_id), frames, focused


def changed(first: tuple, now: tuple, pid: int) -> bool:
    """The tags no longer sit on their controls: another app in front, the window gone or moved, another window
    of the same app, or scrolled."""
    (front0, window0, frames0, focused0), (front, window, frames, focused) = first, now
    if front != front0 and front != pid:
        return True
    if window != window0 or (focused and focused0 and focused != focused0):
        return True
    return any((a is None) != (b is None) or (a and any(abs(p - q) > 3 for p, q in zip(a, b)))
               for a, b in zip(frames0, frames))


def _watch(choice: Choice) -> None:
    def run() -> None:
        try:
            first = _look(choice)
            while choice.showing and current() is choice:
                time.sleep(TICK)
                if time.monotonic() - choice.at > SHOWN_FOR or changed(first, _look(choice), choice.pid):
                    break
        except Exception:
            log.debug("watching the numbers", exc_info=True)
        with _lock:
            _hide(choice)           # the tags go; a spoken answer still finds the control (or says it can't)

    threading.Thread(target=run, daemon=True, name="numbers-watch").start()


# --- the answer ------------------------------------------------------------------------------

def named(args: dict) -> dict:
    """The ui_act call "number 2" with that control's own name as its target, so everything that reads the target
    before a click (the guard: delete, send, buy) judges the real button."""
    out = dict(args)
    out.pop("_number", None)                # only Mint sets it
    choice = current()
    if choice is None:
        return out
    n = parse(out.get("target"), len(choice.items))
    if n is None or not 1 <= n <= len(choice.items):
        return out
    element = choice.items[n - 1][0]
    choice.keep = ASKED_FOR                 # the guard may be asking for a while yet
    out["_number"] = n
    out["target"] = str(element.get("label") or element.get("kind") or "control")
    return out


_used: tuple = (None, 0.0)           # the tags the last number was taken from, and when


def _for_a_yes() -> Choice | None:
    """The tags of a moment ago, for the one call that the user's yes on the guard's card repeats."""
    from mint.core import guard
    global _used
    if not guard.only()[0]:
        return None
    (choice, at), _used = _used, (None, 0.0)
    return choice if time.monotonic() - at < guard.WAIT_PHONE + 30 else None


def take(action: str, target: str, text: str = "", press_return: bool = False,
         replace: bool = True, number: int | None = None) -> Picked | None:
    """For ground.act: None when this call is not an answer to the tags; else the control, found again (`problem`
    set instead when it can't be)."""
    choice = current() or _for_a_yes()
    said = number or parse(target, len(choice.items) if choice else 0)
    if said is None:
        return None
    if choice is None:
        recent = time.monotonic() - _gone_at < GONE_FOR
        if number or (recent and _EXPLICIT.search(str(target))):
            return Picked(problem="the numbers are no longer up, so nothing was done. Call ui_act again with the "
                                  "control's name, or action=show target=numbers")
        return None                                     # a button called "7" (Calculator)
    if not 1 <= said <= len(choice.items):
        return Picked(problem=f"there is no number {said}: the tags go from 1 to {len(choice.items)}. Ask which")
    element, row = choice.items[said - 1]
    if number and str(target) != str(element.get("label") or element.get("kind") or "control"):
        return Picked(problem="the numbers changed, so nothing was done. Ask which number again")
    if action in ("click", "show", "") and choice.action != "show":
        action = choice.action
    text = text or choice.text
    press_return = press_return or choice.press_return
    found, app, problem = _again(element, row, choice)
    clear()                                              # a number is used once
    global _used
    _used = choice, time.monotonic()
    if problem:
        return Picked(problem=problem)
    from mint.app import live
    answered = parse(live.request(), len(choice.items)) == said
    return Picked(found, app, action or "click", text, press_return, replace and choice.replace, said,
                  request=choice.request if answered else "")


def _again(element: dict, row: tuple, choice: Choice) -> tuple:
    """-> (element now, its app, "") or (None, None, why not)."""
    from mint.screen import ground
    name = f"{element.get('kind') or 'control'} '{str(element.get('label') or '')[:40]}'"
    app = ground.AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(choice.pid)
    if app is None:
        return None, None, f"the app with that {name} has closed, so nothing was done"
    inv = ground.inventory(app, window_id=choice.window_id or None)
    found = refind(element, row, inv, same_only=True)
    if found is None:                        # scrolled out of sight? Before anything that only looks like it
        hidden = [o for o in inv.get("offscreen") or [] if o.get("ref") is not None and o["ref"] == element.get("ref")]
        if hidden and ground.scroll_into_view(hidden[0]["ref"]):
            inv = ground.inventory(app, window_id=choice.window_id or None)
            found = refind(element, row, inv, same_only=True)
        found = found or (None if hidden else refind(element, row, inv))
    if found is None:
        return None, None, (f"the {name} is gone or has changed, so nothing was done. Look again, or call "
                            "action=show target=numbers for fresh numbers")
    if found not in ground.candidates(inv, "type" if choice.action == "type" else "click"):
        return None, None, f"the {name} can't be used now (a dialog or menu is over it), so nothing was done"
    return found, app, ""
