# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Screen work the operator has done once, done again without a model. Off unless prefs "operator_repeat".

After a run that ends really done (its last change was checked), the steps are kept: the app, the kind of action,
the control's role and name, the menu path or keys. Never coordinates or pictures; typed text only as a slot that
the request's own words filled; nothing from a window with a password field, nor from a run that paused for the user.

"Do that again", or the same request with other words in the slots, replays them. The replay is a stand-in brain
(Replayer) inside the operator's own loop, so approvals, per-app rules, stop, the queue, the screen turn and the
user's typing are handled by the same code as ever. Before each step it looks: exactly one enabled control of that
role and name, the same window title, no surprise dialog. At the first doubt the operator's usual model takes over,
told what is already done.

"The same request" is strict on purpose - a wrong match does the wrong thing on someone's Mac: every word outside
the slots must be identical, and a slot's new words must look like the old ones did (short, no extra clause).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from pathlib import Path

log = logging.getLogger("mint.screen.repeat")

PREF = "operator_repeat"
KEEP = 40                    # kept requests
MAX_STEPS = 12
MAX_BYTES = 64 * 1024
NAME_MAX = 48                # a longer control name is content, not a control
SLOT_MAX = 80
AGAIN_FOR = 1800             # s "do that again" still means the last screen job
WAITS, WAIT = 3, 0.6         # looks for a control that isn't there yet, this far apart

_TEXT_ROLES = {"AXTextField", "AXTextArea", "AXComboBox", "AXSearchField"}
# Controls only. Rows, cells, text, images and groups are named by their content (a message, a file, a person).
_ROLES = _TEXT_ROLES | {"AXButton", "AXCheckBox", "AXRadioButton", "AXMenuButton", "AXPopUpButton", "AXLink",
                        "AXTab", "AXSwitch", "AXDisclosureTriangle", "AXMenuItem"}
_TOGGLES = {"AXCheckBox", "AXRadioButton", "AXSwitch", "AXDisclosureTriangle"}
_SECRET_ASK = re.compile(r"\b(pass(word|code|phrase)s?|pins?|otp|2fa|cvv|cvc|secret|token|api key|"
                         r"(card|account) number|verification code|security code)\b", re.I)
_AGAIN = re.compile(r"(do (that|it|this)( same( thing)?)? again|(do )?(the )?same( thing)? again|again|"
                    r"repeat (that|it|this|the last one)|once more|one more time)", re.I)
# Words that, new in a slot, mean the request says more than the kept one did.
_EXTRA = set("and then also but not no instead except without with only after before unless if or twice again every "
             "all both or rather in on into to from for at by via using tomorrow tonight today later now".split())

_lock = threading.RLock()
_last: dict = {}             # the last screen job: {"at", "id" (None: not kept), "values", "why"}


def enabled() -> bool:
    try:
        from mint.core import prefs
        return bool(prefs.get(PREF))
    except Exception:
        return False


# --- the file ------------------------------------------------------------------------------------------------

def _file() -> Path:
    return Path.home() / "Library" / "Application Support" / "Mint" / "operator-repeats.json"


def _load() -> list[dict]:
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
        return [r for r in data["routines"] if isinstance(r, dict) and r.get("steps") and r.get("request")]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def _save(routines: list[dict]) -> None:
    routines = sorted(routines, key=lambda r: r.get("used", 0))[-KEEP:]
    text = json.dumps({"routines": routines}, ensure_ascii=False)
    while routines and len(text.encode()) > MAX_BYTES:
        routines = routines[1:]
        text = json.dumps({"routines": routines}, ensure_ascii=False)
    try:
        path = _file()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.unlink(missing_ok=True)
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
            out.write(text)
        os.replace(tmp, path)
    except OSError:
        log.warning("couldn't save the kept steps", exc_info=True)


def forget_all() -> None:
    with _lock:
        _last.clear()
        for path in (_file(), _file().with_suffix(".tmp")):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                log.warning("couldn't forget the kept steps", exc_info=True)


# --- words ---------------------------------------------------------------------------------------------------

def _clean(goal: str) -> str:
    text = " ".join(str(goal or "").replace("’", "'").replace("‘", "'").split())
    text = re.sub(r"^(?:(?:hey )?mint\b[,:]?\s*)?(?:(?:please|can you|could you)\b[,]?\s*)*", "", text, flags=re.I)
    return re.sub(r"(?:[,]?\s*\bplease)?[\s.!?]*$", "", text, flags=re.I)


def _whole(value: str) -> re.Pattern:
    return re.compile(r"(?<!\w)" + re.escape(value) + r"(?!\w)", re.I)


def _risky(text: str) -> set[str]:
    from mint.screen import operator as op
    return {m.lower() for m in op.RISKY_WORDS.findall(text) + op.SUSPECT_WORDS.findall(text)}


def _words(text: str) -> list[str]:
    return re.findall(r"\w+(?:'\w+)?", text.lower())


def _secret(text: str) -> bool:
    from mint.knowledge import teach
    return teach._secret_like(text) or bool(_SECRET_ASK.search(text))


def _value_fits(value: str, limit: dict) -> bool:
    """A slot's new words: about as long as before, no second clause, nothing risky that wasn't there."""
    from mint.screen import operator as op
    words = _words(value)
    allowed = set(limit.get("allow") or [])
    if not words or len(value) > SLOT_MAX or len(words) > int(limit.get("words") or 1) + 2:
        return False
    if re.search(r"[,;!?\n\r]|\.\s", value) and "punctuation" not in allowed:
        return False
    if op._NEGATION.search(value) and "negation" not in allowed:
        return False
    return not (((set(words) & _EXTRA) | _risky(value)) - allowed) and not _secret(value)


def _fill(template: str, values: list[str]) -> str:
    return re.sub(r"\{(\d+)\}", lambda m: values[int(m.group(1))], template)


def _match(template: str, limits: list, goal: str) -> list[str] | None:
    """The slot values if `goal` is this kept request, else None."""
    parts = re.split(r"\{(\d+)\}", template)
    pattern, order = "", []
    for i, part in enumerate(parts):
        if i % 2:
            order.append(int(part))
            pattern += "(.+?)"
        else:
            pattern += re.escape(part)
    found = re.fullmatch(pattern, goal, re.I)
    if found is None:
        return None
    values: list = [None] * len(limits)
    for index, value in zip(order, found.groups()):
        value = value.strip()
        if values[index] is not None and values[index].lower() != value.lower():
            return None
        if not _value_fits(value, limits[index]):
            return None
        values[index] = value
    return None if None in values else values


def request(goal: str) -> tuple[str, dict | None, str | None]:
    """What operator.start() was asked, against what is kept. -> (the request to run, a replay plan or None,
    why it can't be run at all or None)."""
    if not enabled():
        return goal, None, None
    said = _clean(goal)
    with _lock:
        routines, last = _load(), dict(_last)
    if _AGAIN.fullmatch(said):
        if not last or time.time() - last["at"] > AGAIN_FOR:
            return goal, None, ("NOT STARTED: there is no recent screen job to repeat. Call operate again with the "
                                "whole request written out as goal.")
        found = next((r for r in routines if r["id"] == last.get("id")), None)
        if found is None:
            return goal, None, (f"NOT STARTED: I didn't keep the steps of the last screen job ({last.get('why')}). "
                                "Call operate again with the whole request written out as goal.")
        values = list(last.get("values") or [])
        return _fill(found["request"], values), {"routine": found, "values": values, "again": True}, None
    named = next((r for r in routines if str(r.get("name") or "").lower() == said.lower() != ""), None)
    if named is not None:
        if named.get("limits"):
            return goal, None, (f"NOT STARTED: \"{named['name']}\" needs its words said: "
                                f"\"{_shown(named['request'])}\". Call operate with that request filled in.")
        return named["request"], {"routine": named, "values": []}, None
    hits = [(r, []) for r in routines if not r.get("limits") and r["request"].lower() == said.lower()]
    if not hits:
        for r in routines:
            if r.get("limits") and r.get("by_words"):
                values = _match(r["request"], r["limits"], said)
                if values is not None:
                    hits.append((r, values))
    if len(hits) == 1:
        return goal, {"routine": hits[0][0], "values": hits[0][1]}, None
    return goal, None, None


def named(name: str) -> bool:
    """Is there a kept request the user gave exactly this name? (run_routine)"""
    said = _clean(name).lower()
    return bool(said) and enabled() and any(str(r.get("name") or "").lower() == said for r in _load())


def target(plan: dict) -> int | None:
    """"Do that again" means in that app, whatever is in front now. -> its pid when it is running with a window."""
    try:
        from mint.screen import ground
        from mint.screen import operator as op
        app = ground.running_app(plan["routine"]["app"])
        pid = int(app.processIdentifier()) if app is not None else None
        return pid if pid and op.app_windows(pid)[0] else None
    except Exception:
        log.debug("target app", exc_info=True)
        return None


# --- looking at the live app ----------------------------------------------------------------------------------

def _state(element: dict) -> str | None:
    """A switch or checkbox now ("0"/"1"...), None when it can't be read."""
    from mint.screen import axkit
    ref = element.get("ref")
    value = axkit.attr(ref, "AXValue") if ref is not None else None
    return None if value is None else str(value)


def _menu(pid: int, parts: list[str], exact: bool) -> tuple[list[str], str] | None:
    """The menu command at `parts` in app `pid`'s menu bar -> (its real titles, its checkmark). exact: every title
    identical and the only one so named; else matched as the menu tool matches (to learn the real titles)."""
    try:
        from mint.tools import harness
        ax = harness._ax()
        bar = harness._attr(ax.AXUIElementCreateApplication(int(pid)), "AXMenuBar")
        items = list(harness._attr(bar, "AXChildren") or [])
        node, titles = None, []
        for part in parts:
            if node is not None:
                items = harness._menu_children(node)
            if exact:
                same = [i for i in items if harness._attr(i, "AXTitle") == part]
                node = same[0] if len(same) == 1 else None
            else:
                node = harness._match(items, part)
            if node is None:
                return None
            titles.append(str(harness._attr(node, "AXTitle")))
        if len(titles) < 2 or harness._attr(node, "AXEnabled") is False or harness._menu_children(node):
            return None
        return titles, str(harness._attr(node, "AXMenuItemMarkChar") or "")
    except Exception:
        log.debug("menu lookup", exc_info=True)
        return None


def _flat(text) -> str:
    return " ".join(str(text or "").split())


def _window(shot) -> str:
    return _flat((shot.inv or {}).get("title") or shot.title)


def _title(window: str, values: list[str]) -> str:
    """The window title as a hash (titles hold content), the slots' words taken out."""
    title = window.lower()
    for i, value in enumerate(values):
        title = _whole(value).sub(f"{{{i}}}", title)
    title = re.sub(r"\buntitled( \d+)?\b", "untitled", title)
    return hashlib.sha256(title.encode()).hexdigest()[:16]


def _elements(shot) -> list[dict]:
    return (shot.inv or {}).get("elements") or []


def _secure(shot) -> bool:
    return any("AXSecureTextField" in (e.get("role"), e.get("subrole")) for e in _elements(shot))


def _same_controls(shot, role: str, name: str, within: str = "") -> tuple[list[dict], int]:
    """(the visible controls with this role and name, how many more are scrolled out of view)."""
    shown = [e for e in _elements(shot) if e.get("role") == role and _flat(e.get("label")) == name
             and (not within or _flat(e.get("within")) == within)]
    hidden = sum(1 for e in (shot.inv or {}).get("offscreen") or []
                 if e.get("role") == role and _flat(e.get("label")) == name)
    return shown, hidden


def _toggle(element: dict) -> bool:
    return element.get("role") in _TOGGLES or element.get("subrole") in ("AXSwitch", "AXToggle")


def _element_id(shot, element: dict) -> int:
    """The element's id in the shot's list (added if the list was cut short before it)."""
    for n, _role, _label, _xy, e in shot.elements:
        if e is element:
            return n
    n = max((row[0] for row in shot.elements), default=0) + 1
    box = element["box"]
    xy = shot.to_pixels(box[0] + box[2] / 2, box[1] + box[3] / 2)
    shot.elements.append((n, str(element.get("kind") or ""), _flat(element.get("label"))[:60],
                          (round(xy[0]), round(xy[1])), element))
    return n


# --- recording ------------------------------------------------------------------------------------------------

class _Cant(Exception):
    pass


class Trail:
    """What a run does, step by step, as far as it could be done again. Held in memory; typed words leave it only
    as slots (keep())."""

    def __init__(self) -> None:
        self.steps: list[dict] = []
        self.spoiled = ""                # why this run can't be repeated ("": it still can)
        self._new: list[dict] = []

    def spoil(self, why: str) -> None:
        self.spoiled = self.spoiled or why

    def before(self, shot, a: dict) -> None:
        """A step about to be acted: what it acts on, read from the picture it was decided on."""
        self._new = []
        if self.spoiled:
            return
        try:
            subs = a.get("steps") or [] if str(a.get("action") or "").lower() == "steps" else [a]
            for i, sub in enumerate(subs):
                step = self._step(shot, sub, i)
                if step is not None:
                    self._new.append(step)
        except _Cant as why:
            self.spoil(str(why))
        except Exception:
            log.debug("keeping a step", exc_info=True)
            self.spoil("a step couldn't be read")

    def after(self, result: str) -> None:
        if re.search(r"(^|\| )(\d+\. \w+: )?(NOT |STOPPED|CHECKED: (no|unsure))", result) or \
                result.startswith("NOT"):
            self.spoil("a step didn't work first time")
        self.steps += self._new
        self._new = []
        if len(self.steps) > MAX_STEPS:
            self.spoil("it took too many steps")

    def _step(self, shot, a: dict, i: int) -> dict | None:
        from mint.screen import operator as op
        kind = str(a.get("action") or "").lower()
        if kind in ("wait", "zoom"):
            return None
        if kind == "verify":
            return None if a.get("gone") else {"action": "verify", "app": shot.app, "_text": str(a.get("text") or "")}
        if kind == "open_app":
            name = _flat(a.get("name") or a.get("app") or a.get("text"))
            return {"action": "open_app", "app": "", "name": name}
        if shot.inv is None or shot.inv.get("truncated") or shot.inv.get("degraded"):
            raise _Cant("the window couldn't be read fully")
        if _secure(shot):
            raise _Cant("there was a password field")
        dialog = any(e.get("in_dialog") for e in _elements(shot))
        step = {"action": kind, "app": shot.app, "dialog": dialog}
        if i == 0:
            step["_title"] = _window(shot)        # hashed once the slots are known
        if kind == "click":
            x, y, _label = op._point(shot, a)
            element = op._element_of(shot, a, sx=x, sy=y)
            step.update(self._control(shot, element))
            step["button"] = "right" if str(a.get("button") or "").lower() == "right" else "left"
            step["clicks"] = max(1, min(3, int(a.get("clicks") or 1)))
            if _toggle(element):
                step["state"] = _state(element)
                if step["state"] is None:
                    raise _Cant("a switch couldn't be read")
        elif kind == "type":
            self._typing(shot, a, i, step)
        elif kind == "key":
            step["keys"] = _flat(a.get("keys"))
        elif kind == "menu":
            parts = [p.strip() for p in re.split(r"\s*(?:>|›|→|»|/|\bthen\b)\s*", str(a.get("path") or ""))
                     if p.strip()]
            other = a.get("app") and _flat(a["app"]).lower() != shot.app.lower()
            found = None if other or len(parts) < 2 else _menu(shot.pid, parts, False)
            if found is None or any(len(p) > NAME_MAX or re.search(r"[>›→»/]|\bthen\b", p) for p in found[0]):
                raise _Cant("a menu command couldn't be read")
            step["path"], step["mark"] = found
        else:
            raise _Cant(f"it used {kind or 'a step'}, which I don't repeat")
        return step

    def _control(self, shot, element: dict | None, typing: bool = False) -> dict:
        if not element:
            raise _Cant("it clicked a spot without a name")
        role, name = element.get("role"), _flat(element.get("label"))
        if role not in _ROLES or len(name) > NAME_MAX or (not name and not typing):
            raise _Cant("a control has no name that would stay the same")
        shown, hidden = _same_controls(shot, role, name)
        within = ""
        if len(shown) + hidden > 1:
            within = _flat(element.get("within"))
            shown, hidden = _same_controls(shot, role, name, within)
            if not within or len(within) > NAME_MAX or len(shown) + hidden != 1:
                raise _Cant("two controls look the same")
        return {"role": role, "name": name, "within": within}

    def _typing(self, shot, a: dict, i: int, step: dict) -> None:
        from mint.screen import operator as op
        step.update(_text=str(a.get("text") or ""), enter=bool(a.get("enter")), clear=bool(a.get("clear")),
                    at=str(a.get("at") or "").lower())
        element = None
        if "click_x" in a:
            x, y = shot.to_screen(float(a["click_x"]), float(a["click_y"]))
            element = op._element_of(shot, {}, sx=x, sy=y)
            step["click"] = True
        elif i:                                   # in a batch: the picture is from before the steps ahead of it
            prior = self._new[-1] if self._new else {}
            if prior.get("action") == "click" and prior.get("role") in _TEXT_ROLES:
                step.update(role=prior["role"], name=prior["name"], within=prior["within"], empty=False)
            else:
                step.update(role="", name="", within="", empty=True)        # whatever empty field has the focus
            return
        else:
            focused = [e for e in _elements(shot) if e.get("focused") and e.get("role") in _TEXT_ROLES]
            element = focused[0] if len(focused) == 1 else None
        if element is None or element.get("role") not in _TEXT_ROLES:
            raise _Cant("it typed where there is no named field")
        step.update(self._control(shot, element, typing=True))
        step["empty"] = not element.get("value")


def _recipe(goal: str, trail: Trail) -> dict:
    """The trail as something to keep, or _Cant: what was typed becomes slots filled from the request's words."""
    goal = _clean(goal)
    if "{" in goal or "}" in goal or _secret(goal) or _AGAIN.fullmatch(goal):
        raise _Cant("the request can't be kept")
    spans: list[tuple[int, int]] = []
    typed: list[str] = []
    steps = []
    for step in trail.steps:
        step = dict(step)
        if step["action"] == "type":
            text = step.pop("_text")
            found = [m.span() for m in _whole(text).finditer(goal)] if text.strip() else []
            if len(found) != 1 or len(text) > SLOT_MAX or _secret(text):
                raise _Cant("it typed words that aren't in the request")
            said = goal[found[0][0]:found[0][1]]
            if text == said:
                step["case"] = ""
            elif text == said[:1].upper() + said[1:]:
                step["case"] = "cap"
            else:
                raise _Cant("it typed the words differently from the request")
            if found[0] not in spans:
                if any(found[0][0] < b and a < found[0][1] for a, b in spans):
                    raise _Cant("it typed overlapping words")
                spans.append(found[0])
                typed.append(said)
            step["slot"] = spans.index(found[0])
        steps.append(step)
    kept = []
    for step in steps:
        if step["action"] == "verify":
            text = step.pop("_text").lower()
            slot = next((i for i, v in enumerate(typed) if v.lower() == text), None)
            if slot is None:
                continue                          # words the model chose: not kept
            step["slot"] = slot
        if step.get("role") == "AXLink" and any(s["action"] == "type" for s in kept):
            raise _Cant("it opened a link it had searched for")
        names = [step.get("name"), step.get("within"), *(step.get("path") or [])]
        for value in typed:
            for word in _words(value):
                if len(word) > 1 and any(n and _whole(word).search(n) for n in names):
                    raise _Cant("a control is named after the words typed")
        window = step.pop("_title", None)
        if window is not None:
            step["title"] = _title(window, typed)
        kept.append(step)
    acting = [s for s in kept if s["action"] != "verify"]
    if not acting or len(kept) > MAX_STEPS:
        raise _Cant("there was nothing to repeat" if not acting else "it took too many steps")
    template, at = "", 0
    for index, (a, b) in sorted(enumerate(spans), key=lambda item: item[1]):
        template += goal[at:a] + f"{{{index}}}"
        at = b
    template += goal[at:]
    limits = []
    for value in typed:
        allow = (set(_words(value)) & _EXTRA) | _risky(value)
        if re.search(r"[,;!?]|\.\s", value):
            allow.add("punctuation")
        from mint.screen import operator as op
        if op._NEGATION.search(value):
            allow.add("negation")
        limits.append({"words": len(_words(value)), "allow": sorted(allow)})
    fixed = [w for w in _words(re.sub(r"\{\d+\}", " ", template)) if len(w) > 1]
    return {"request": template, "limits": limits, "by_words": len(fixed) >= 2 or not limits,
            "app": next((s["app"] for s in kept if s["app"]), ""), "steps": kept}


def dropped() -> None:
    """A request was taken off the line before it began: "that" is it now, never the one before."""
    with _lock:
        _last.clear()
        _last.update(at=time.time(), id=None, values=[], why="it was stopped before it began")


def ended(run) -> None:
    """A run of the user's is over: keep what it did if it can be done again, and remember it as "that"."""
    if not enabled():
        return
    if run.on_end is not None or run.state == "needs_user":
        with _lock:                       # "that" is now this job, never one before it
            _last.clear()
            _last.update(at=time.time(), id=None, values=[], why="it was part of a job" if run.on_end is not None
                         else "it stopped to ask you something")
        return
    replay = run.replay if isinstance(run.replay, dict) else None
    player = replay.get("player") if replay else None
    with _lock:
        routines = _load()
        old = next((r for r in routines if replay and r["id"] == replay["routine"]["id"]), None)
        took_over = player is not None and player.why
        _last.clear()
        _last.update(at=time.time(), id=None, values=[], why=f"it ended as {run.state}")
        if old is not None and player is not None and not took_over:
            if run.state == "done":
                old.update(used=time.time(), misses=0)
                _last.update(id=old["id"], values=replay["values"])
                _save(routines)
            return
        recipe, why = None, ""
        trail = run.trail
        if run.state == "done":
            try:
                if trail is None or trail.spoiled:
                    raise _Cant(trail.spoiled if trail else "steps weren't recorded")
                if run.guide or run.changes:
                    raise _Cant("it was guided or changed on the way")
                if run.unchecked or run.unsure:
                    raise _Cant("the result wasn't checked")
                recipe = _recipe(run.goal, trail)
                if recipe["limits"] and not _values(run.goal, recipe):
                    recipe = None
                    raise _Cant("its own words don't fit it")
            except _Cant as no:
                why = str(no)
            _last["why"] = why
        if recipe is not None:
            same = next((r for r in routines if r["request"].lower() == recipe["request"].lower()), None)
            recipe.update(id=same["id"] if same else f"{time.time_ns():x}", name=(same or {}).get("name", ""),
                          used=time.time(), misses=0)
            routines = [r for r in routines if r is not same and r is not old] + [recipe]
            _last.update(id=recipe["id"], values=_values(run.goal, recipe), why="")
            _save(routines)
            log.info("repeat: kept %d step(s) for %s", len(recipe["steps"]), recipe["app"])
        elif old is not None and took_over:
            old["misses"] = int(old.get("misses", 0)) + 1
            _save([r for r in routines if r is not old or r["misses"] < 2])


def _values(goal: str, recipe: dict) -> list[str]:
    if not recipe["limits"]:
        return []
    return _match(recipe["request"], recipe["limits"], _clean(goal)) or []


# --- replaying -----------------------------------------------------------------------------------------------

def _describe(step: dict, values: list[str]) -> str:
    kind = step["action"]
    if kind == "click":
        return f"clicked “{step['name']}”"
    if kind == "type":
        return f"typed “{values[step['slot']]}”" + (" and pressed Return" if step.get("enter") else "")
    if kind == "menu":
        return f"chose the menu command {' > '.join(step['path'])}"
    if kind == "key":
        return f"pressed {step['keys']}"
    if kind == "open_app":
        return f"opened {step['name']}"
    return f"checked for “{values[step['slot']]}”"


class _Doubt(Exception):
    def __init__(self, why: str, may_pass: bool = False) -> None:
        super().__init__(why)
        self.may_pass = may_pass             # a moment may fix it (still loading)


class Replayer:
    """The kept steps as a brain for operator._loop: one action per look, and the operator's usual model (`make`,
    given the request and what is already done) from the first doubt on."""

    def __init__(self, run, make) -> None:
        plan = run.replay
        plan["player"] = self
        self.run, self.make = run, make
        self.steps, self.values = plan["routine"]["steps"], plan["values"]
        self.name = "repeat"
        self.at, self.waits = 0, 0
        self.pending: tuple[int, bool] | None = None    # (len(run.steps) when issued, it was only a wait)
        self.done: list[dict] = []
        self.tried: dict | None = None
        self.why = ""                       # why the model took over ("": it hasn't)
        self.real = None
        self.added = ""
        self._goal = ""

    # What operator._loop reads and sets on a brain goes to the model once it has taken over.
    @property
    def goal(self):
        return getattr(self.real, "goal", self._goal)

    @goal.setter
    def goal(self, value):
        if self.real is not None:
            self.real.goal = value
        else:
            self._goal = value

    @property
    def history(self):
        return getattr(self.real, "history", [])

    def record(self, line: str) -> None:
        if self.real is not None:
            self.real.record(line)

    def close(self) -> None:
        if self.real is not None:
            self.real.close()

    def decide(self, shot, note: str) -> dict:
        if self.real is not None:
            return self._guarded(shot, note)
        if self.pending is not None and len(self.run.steps) > self.pending[0]:      # the step was acted
            waited, self.pending = self.pending[1], None
            if not waited:
                result = self.run.steps[-1].split(" -> ", 2)[-1]
                step = self.steps[self.at]
                if result.startswith(("NOT", "STOPPED", "CHECKED: no", "CHECKED: unsure")):
                    self.tried = step
                    return self._hand_over(shot, "a step didn't work")
                if "(the screen did not change)" in note:
                    self.tried = step
                    return self._hand_over(shot, "a step changed nothing on the screen")
                self.done.append(step)
                self.at, self.waits = self.at + 1, 0
        self.pending = None                            # (not acted: the run paused for the user; look again)
        if self.run.changes:
            return self._hand_over(shot, "the user changed the request")
        if self.at >= len(self.steps):
            said = "Done, the same way as before: " + ", ".join(
                _describe(s, self.values) for s in self.done if s["action"] != "verify") + "."
            if not any(s["action"] == "verify" for s in self.steps):
                said += " Each step changed the screen; I didn't check the result beyond that."
            return {"action": "done", "thought": "the kept steps are done", "answer": said}
        step = self.steps[self.at]
        try:
            action = self._action(step, shot)
        except _Doubt as doubt:
            if doubt.may_pass and self.waits < WAITS:
                self.waits += 1
                self.pending = (len(self.run.steps), True)
                return {"action": "wait", "seconds": WAIT, "thought": "waiting for the window"}
            return self._hand_over(shot, str(doubt))
        except Exception:
            log.warning("repeat: a kept step couldn't be checked", exc_info=True)
            return self._hand_over(shot, "a step couldn't be checked")
        self.pending = (len(self.run.steps), False)
        action["thought"] = f"as before: {_describe(step, self.values)}"
        return action

    def _action(self, step: dict, shot) -> dict:
        kind = step["action"]
        if kind == "open_app":
            return {"action": "open_app", "name": step["name"]}
        if kind == "verify":
            return {"action": "verify", "text": self.values[step["slot"]]}
        if not shot.pid or shot.no_window or shot.app != step["app"]:
            raise _Doubt(f"the window in front isn't {step['app']}'s")
        inv = shot.inv
        if not inv or inv.get("truncated") or inv.get("degraded"):
            raise _Doubt("the window couldn't be read fully", True)
        if _secure(shot):
            raise _Doubt("there is a password field")
        dialog = any(e.get("in_dialog") for e in _elements(shot))
        if dialog != step.get("dialog", False):
            raise _Doubt("a dialog opened" if dialog else "the expected dialog isn't open", True)
        if step.get("title") and _title(_window(shot), self.values) != step["title"]:
            raise _Doubt("the window isn't the same one", True)
        if kind == "key":
            return {"action": "key", "keys": step["keys"]}
        if kind == "menu":
            found = _menu(shot.pid, step["path"], True)
            if found is None or found[0] != step["path"]:
                raise _Doubt("a menu command isn't there as it was", True)
            if found[1] != step.get("mark", ""):
                raise _Doubt("a menu command is already switched the other way")
            return {"action": "menu", "path": " > ".join(step["path"])}
        if kind == "type":
            return self._typing(step, shot)
        element = self._find(step, shot)
        if "state" in step and _state(element) != step["state"]:
            raise _Doubt("a switch isn't set the way it was before")
        return {"action": "click", "element": _element_id(shot, element), "button": step.get("button", "left"),
                "clicks": step.get("clicks", 1)}

    def _find(self, step: dict, shot) -> dict:
        """Exactly one live, enabled control of this role and name."""
        shown, hidden = _same_controls(shot, step["role"], step["name"], step.get("within", ""))
        if not shown and not hidden:
            raise _Doubt("a control isn't there under that name", True)
        if len(shown) + hidden > 1:
            raise _Doubt("more than one control has that name")
        if not shown or not shown[0].get("enabled", True):
            raise _Doubt("a control is out of view or greyed out", True)
        return shown[0]

    def _typing(self, step: dict, shot) -> dict:
        focused = [e for e in _elements(shot) if e.get("focused") and e.get("role") in _TEXT_ROLES]
        if step.get("click"):
            field = self._find(step, shot)
        elif len(focused) != 1:
            raise _Doubt("the field to type in doesn't have the cursor", True)
        else:
            field = focused[0]
            if step["role"] and (field.get("role") != step["role"] or _flat(field.get("label")) != step["name"]):
                raise _Doubt("the cursor is in another field", True)
        if step.get("empty") and field.get("value"):
            raise _Doubt("something is already in the field")
        text = self.values[step["slot"]]
        if step.get("case") == "cap":
            text = text[:1].upper() + text[1:]
        action = {"action": "type", "text": text, "enter": step.get("enter", False),
                  "clear": step.get("clear", False), "at": step.get("at", "")}
        if step.get("click"):
            x, y, w, h = field["box"]
            action["click_x"], action["click_y"] = shot.to_pixels(x + w / 2, y + h / 2)
        return action

    # --- the model takes over ---------------------------------------------------------------------------

    def _hand_over(self, shot, why: str) -> dict:
        from mint.screen import operator as op
        self.why = why
        log.info("repeat: handing over after %d step(s): %s", len(self.done), why)
        acted = [s for s in self.done if s["action"] != "verify"]
        if acted or self.tried:
            said = "\n(Part of this request was just done, by repeating steps kept from last time."
            if acted:
                said += " Do not do any of these again: " + "; ".join(
                    f"{n}. {_describe(s, self.values)}" for n, s in enumerate(acted, 1)) + "."
            if self.tried and self.tried["action"] != "verify":
                said += (f" Then this was tried and may or may not have happened: "
                         f"{_describe(self.tried, self.values)} - check the screen before doing it.")
            self.run.handed = said + f" Stopped repeating because {why}. Do only what is left.)"
        self.real = self.make(op._whole_goal(self.run) + op._in_their_words(self.run))
        self.run.brain_name = f"{self.real.name} (took over from kept steps: {why})"
        return self._guarded(shot, "")

    def _repeats(self, a: dict, shot) -> str:
        """The done step this action would do a second time, in words ("" if none)."""
        subs = a.get("steps") or [] if str(a.get("action") or "").lower() == "steps" else [a]
        for sub in subs:
            kind = str(sub.get("action") or "").lower() if isinstance(sub, dict) else ""
            for step in self.done:
                if step["action"] != kind:
                    continue
                if kind == "type":
                    same = _flat(sub.get("text")).lower() == self.values[step["slot"]].lower()
                elif kind == "menu":
                    same = step["path"][-1].lower() in str(sub.get("path") or "").lower()
                elif kind == "key":
                    same = _flat(sub.get("keys")).lower() == step["keys"].lower()
                elif kind == "click":
                    from mint.screen import operator as op
                    try:
                        x, y, _ = op._point(shot, sub)
                    except ValueError:
                        continue
                    element = op._element_of(shot, sub, sx=x, sy=y) or {}
                    same = element.get("role") == step["role"] and _flat(element.get("label")) == step["name"]
                else:
                    same = False
                if same:
                    self.done.remove(step)          # said once: if it insists, the screen may well need it
                    return _describe(step, self.values)
        return ""

    def _guarded(self, shot, note: str) -> dict:
        if self.added:
            self.real.added, self.added = self.added, ""
        a = self.real.decide(shot, note)
        again = self._repeats(a, shot)
        if not again:
            return a
        warning = (f"NOT DONE: you had already done that ({again}) before you took over. Do it a second time only if "
                   "the screen clearly shows it is needed; otherwise do what is left.")
        self.real.record(f"{a.get('thought') or ''} -> {a.get('action')} -> {warning}")
        return self.real.decide(shot, warning)


def brain(run, make) -> Replayer:
    return Replayer(run, make)


# --- seeing, naming, forgetting --------------------------------------------------------------------------------

def _shown(template: str) -> str:
    return re.sub(r"\{\d+\}", "…", template)


def listing() -> list[dict]:
    """The kept requests, most recently used first: {"id", "name", "request", "app", "steps"}."""
    return [{"id": r["id"], "name": r.get("name", ""), "request": _shown(r["request"]), "app": r.get("app", ""),
             "steps": len(r["steps"])} for r in sorted(_load(), key=lambda r: -r.get("used", 0))]


def _pick(routines: list[dict], which: str) -> list[dict]:
    """By exact name, request or id; "" = the last screen job's."""
    said = _clean(which).lower()
    if not said:
        return [r for r in routines if r["id"] == _last.get("id")]
    return [r for r in routines if said in (str(r.get("name") or "").lower(), r["id"],
                                             _shown(r["request"]).lower())]


def forget(which: str) -> bool:
    with _lock:
        routines = _load()
        gone = _pick(routines, which)
        if gone:
            _save([r for r in routines if r not in gone])
    return bool(gone)


def manage(what: str, which: str = "", name: str = "") -> str:
    """operate action=kept / forget / name."""
    if what == "forget":
        if _clean(which).lower() in ("all", "everything"):
            forget_all()
            return "Forgot every kept request."
        if forget(which):
            return "Forgot it: that request won't be repeated from memory."
        return "No kept steps by that name. " + manage("kept")
    if what == "name":
        name = _flat(name)[:40]
        with _lock:
            routines = _load()
            found = _pick(routines, which)
            if not name or len(found) != 1 or _AGAIN.fullmatch(_clean(name)):
                return ("Which one, and what name? (goal = which kept request, change = the new name). "
                        + manage("kept"))
            for r in routines:
                if str(r.get("name") or "").lower() == name.lower():
                    r["name"] = ""
            found[0]["name"] = name
            _save(routines)
        return f"Named it \"{name}\". Saying that name runs it."
    kept = listing()
    if not kept:
        return "No screen requests are kept." + ("" if enabled() else " (Repeating them is off in Settings.)")
    return "Kept, to repeat without a model: " + "; ".join(
        (f"\"{r['name']}\" = " if r["name"] else "") + f"\"{r['request']}\" ({r['steps']} steps in {r['app']})"
        for r in kept[:12]) + "."
