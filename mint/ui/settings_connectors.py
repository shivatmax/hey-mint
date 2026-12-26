# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings ▸ Connectors (round 2): what works first, as compact coloured tiles; everything else behind one button.

    hero                 "4 connected · 1 needs setup" and the one main action, Add a connector
    Connected            tiles (data connectors from hub.py and the apps Mint already works with), each with a chip:
                         Ready (green) / Needs setup (orange). A tile opens its details sheet (Test, Disconnect…)
    On this Mac          installed apps Mint has not tested yet (grey chip Not tested; Test in its details)
    Make your own        the connectors made from plain words: one tile each ("3 actions · tested"); and Teach Mint an
                         app's actions (More… row: a sheet, or inline with All settings)

Add a connector opens a picker sheet: a search field over everything not connected yet (Connect / Set up / Get it /
Use in browser), and "Find it online" for anything else (connector_popup.py: finds the official server, checks it,
connects on Connect). The sheet keeps its search field when it is rebuilt, so typing never loses focus.

Every status comes from `facts` (read off the main thread); a row is only ever described with its own app (Brave is
never "Google Chrome is installed").
"""

from __future__ import annotations

import re
import threading
import time

import AppKit
import objc
from PyObjCTools import AppHelper

from mint.core import prefs
from mint.tools import connectors
from mint.ui import settings_art

ICON = 28
STATUS_W = 150
BUTTONS_W = 96
FIRST_TILES = 8                # tiles per group before the "Show all N" row (which opens a sheet)
UNTESTED_TILES = 4
PICKER_FIRST = 40              # rows in the picker before anything is typed
GREEN, ORANGE = (0.2, 0.7, 0.4), (1.0, 0.6, 0.2)
_TILE_TINT = {"ok": GREEN, "warn": ORANGE}
# A row's state -> the colour of its status badge (settings_window.TONES).
_TONES = {"connected": "ok", "ready": "info", "setup": "warn", "get": "off", "web": "off", "missing": "off",
          "scriptable": "info"}
_BROWSERS = ("Google Chrome", "Chrome", "Brave", "Microsoft Edge", "Edge", "Arc", "Safari", "Firefox")


def _icon(card, row: dict, x: float, y: float, size: float = ICON) -> None:
    """The app's own icon when it is on this Mac, else its brand (brands.py), else a letter tile on its colour -
    the app library window's own helper, so a brand looks the same in both places."""
    try:
        from mint.ui.library_window import LibraryWindow
        LibraryWindow._icon(None, card, row, x, y, size)
        return
    except Exception:
        pass
    from mint.ui import brands
    brands.icon_tile(card, x, y, row.get("slug") or "", size)


def _scroll_view(win):
    for view in win.window.contentView().subviews() if win.window is not None else []:
        if isinstance(view, AppKit.NSScrollView):
            return view
    return None


def _refresh_keep(win, to: float | None = None) -> None:
    """Rebuild the page where the user was scrolled (Settings' refresh starts at the top), or at `to`."""
    view = _scroll_view(win)
    y = float(view.contentView().bounds().origin.y) if view is not None else 0.0
    win.refresh()
    view = _scroll_view(win)
    if view is not None:
        view.documentView().scrollPoint_(AppKit.NSMakePoint(0, y if to is None else to))


def facts(win) -> dict:
    """Settings' reader thread: the app library's groups, the data connectors, the connectors made here and the apps
    whose last Test failed (reused for a minute or two, unless something was just connected or removed)."""
    from mint.tools import app_library
    state = win.__dict__.get("_connectors_ui") or {}
    fresh = bool(state.pop("fresh", False))
    if fresh:
        app_library.invalidate()
    snap = connectors.snapshot(deep=False, max_age=0 if fresh else 120)
    try:
        from mint.tools import hub
        real = [{"service": s, "status": hub.status(s), "state": hub.state(s.id)} for s in hub.services()]
    except Exception:
        real = []
    try:                                         # each row's own last Test (the chip says Needs setup when it failed)
        with app_library._lock:
            failed = dict(app_library._failed_checks)
    except Exception:
        failed = {}
    try:                                         # the Keychain answers here, off the main thread
        from mint.tools import composio
        composio_key = composio.has_key()
    except Exception:
        composio_key = False
    return {"snap": snap, "groups": app_library.groups(), "real": real, "failed": failed,
            "composio_key": composio_key}


# --- words (pure) ------------------------------------------------------------------------------------------------

def _norm(name) -> str:
    return "".join(ch for ch in str(name or "").lower() if ch.isalnum())


def _clean(item: dict, words: str) -> str:
    """A sentence about this row, only ever naming this row's own app: a shared connector's status (Chrome and
    friends: "Connected - Google Chrome + Brave") and another browser's name are dropped."""
    text = " ".join(str(words or "").split())
    text = re.sub(r"\s*\((?:Connected|Ready|Checked|Not checked|Set up)\b[^)]*\)", "", text)
    own = str(item.get("name") or "").lower()
    for other in _BROWSERS:
        if other.lower() not in own and re.search(rf"\b{re.escape(other)}\b", text):
            mark = "✓" if text.startswith("✓") else "✗" if text.startswith("✗") else ""
            return f"{mark} {item.get('name') or 'This app'}: checked.".strip()
    return text


def _explain(item: dict) -> str:
    """The long explanation a chip stands for (a tile's tooltip and its details sheet), about this row's own app."""
    name = item.get("name") or "This app"
    kind = item.get("kind_", "")
    if kind == "hub":
        st = item.get("hub_status")
        if st == "connected":
            return f"{name} is connected and its last check passed. Mint reads it when you ask."
        if st == "failing":
            return f"{name} is signed in, but its last check didn't work. {item.get('what') or ''}".strip()
        if st == "needs_signin":
            return f"{name} needs you to sign in again."
        return f"{name}: {item.get('what') or 'press Connect to sign in once in your browser.'}"
    if kind == "custom":
        return item.get("what") or f"{name} was made from plain words."
    if item.get("failed"):
        return _clean(item, f"{name} didn't pass its last check: {item['failed']}")
    chip = (item.get("chip") or ("", ""))[0]
    if chip == "Ready":
        return _clean(item, f"{name} works with Mint: {item.get('detail') or 'ready'}.")
    if chip == "Not tested":
        return f"{name} is installed on this Mac, but Mint hasn't tested it yet. Press Test in its details."
    if item.get("what"):
        return f"{name}: {item['what']}"
    return name


def _chip_for_app(row: dict, failed: dict) -> tuple:
    if row.get("id") in failed:
        return ("Needs setup", "warn")
    state = row.get("state")
    if state == "connected":
        return ("Ready", "ok")
    if state == "setup":
        return ("Needs setup", "warn")
    if state == "ready" and row.get("installed"):
        return ("Not tested", "off")
    return None


def _own_check_only(item: dict) -> bool:
    """A browser-like row of a connector shared by several apps (Chrome and friends: Chrome, Brave, Edge, Arc): its
    button is Test - a check of this app - never the connector's own connect, which looks at the first app found."""
    lib = connectors.BY_ID.get(item.get("connector") or "")
    return bool(lib is not None and len(lib.bundles) > 1 and item.get("bundle_id") and not lib.do_connect
                and not lib.settings_page and "scripting" not in lib.how)


def _matches(item: dict, query: str) -> bool:
    q = _norm(query)
    if not q:
        return True
    return any(q in _norm(n) for n in [item.get("name")] + list(item.get("aliases") or []))


def _hub_names(facts: dict) -> set:
    """The data connectors' names (Linear, Notion…): an app of the same name is not listed again."""
    names = set()
    for entry in facts.get("real") or []:
        try:
            names.add(_norm(entry["service"].name))
        except (KeyError, AttributeError):
            pass
    return names


def _brief(text: str, most: int = 150) -> str:
    """A tile's line about an app, whole (the tile grows with it). Only a long one is its first sentence, shortened at a
    word if need be; its details have it all."""
    words = " ".join(str(text or "").split())
    if len(words) > most:
        words = words.split(". ")[0]
    return words if len(words) <= most else words[:most].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"


def _no_html(text: str) -> str:
    """An error saved with a web page in it (an nginx 403) in plain words: its title, not its tags."""
    import html
    title = re.search(r"<title>(.*?)</title>", text or "", re.I | re.S)
    if title:
        text = re.sub(r"<html.*", title.group(1) + ")" if text.rstrip().endswith(")") else title.group(1), text,
                      flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text or "")
    return " ".join(html.unescape(text).split())[:160]


def _custom_failed(item: dict) -> bool | None:
    """From the snapshot's own row (no file reads while drawing)."""
    try:
        from mint.tools import app_library
        return app_library.custom_failed(item)
    except Exception:
        return None


def page(win, page, facts: dict) -> None:
    from mint.ui.settings import PAGE_TINTS, _text_height, _text_width
    name = prefs.name()
    state = win.__dict__.setdefault("_connectors_ui", {
        "desc": "", "plan": None, "status": "", "msgs": {}, "deep_at": 0.0, "deep_busy": False, "all": False,
        "planning": False, "creating": False})
    state.setdefault("custom_failed", set())      # your connectors whose last Test failed (their chip says so)

    def later(fn) -> None:
        def run() -> None:
            if win.showing("connectors"):
                fn()
        AppHelper.callAfter(run)

    def refresh() -> None:
        sheet = state.get("sheet")
        if sheet is not None and sheet.panel is not None:      # a details / picker sheet is open: it follows
            state.pop("jump", False)
            sheet.refresh(keep_scroll=True)
            return
        to = state.get("jump_y") if state.pop("jump", False) else None     # after Plan it: show the plan
        _refresh_keep(win, to)

    def background(fn, label: str) -> None:
        threading.Thread(target=fn, daemon=True, name=f"settings-{label}").start()

    def deep_refresh(force: bool = False) -> None:
        if state["deep_busy"] or (not force and time.time() - state["deep_at"] < 90):
            return
        state["deep_busy"] = True

        def run() -> None:
            try:
                from mint.tools import app_library
                connectors.installed_apps(fresh=force)
                app_library.all_rows(fresh=force, deep=True)
            except Exception:
                pass
            state["deep_at"], state["deep_busy"] = time.time(), False
            later(refresh)
        background(run, "connectors-deep")

    # --- one row (a details sheet, the picker) --------------------------------------------------------------
    def row(item: dict, buttons: list, detail: str, w=None, p=None) -> None:
        """Icon, name, what Mint does with it, a status chip, and its buttons.
        `w`, `p`: the window and page to draw in (a sheet's own)."""
        w, p = w or win, p or page
        buttons = [(text, settings_art.button_width(text, bw), *rest) for text, bw, *rest in buttons]   # fit titles
        widths = sum(b[1] for b in buttons) + 8 * max(0, len(buttons) - 1)
        words = ((detail[:40] + " ✓") if item.get("state") == "connected" else detail[:40]) if detail else ""
        # the badge as wide as its words (never "Add in Internet Accou…"), at least STATUS_W
        badge_w = min(240.0, max(STATUS_W, _text_width(words, 11, bold=True) + 20)) if detail else 0
        control_w = badge_w + (12 if badge_w and buttons else 0) + (max(widths, BUTTONS_W) if buttons else 0)
        label_x = 16 + ICON + 12
        label_w = p.width - label_x - 16 - control_w - 12
        hint = state["msgs"].get(item["id"]) or item.get("what") or item.get("enables") or ""
        hint_h = _text_height(hint, 11, label_w) if hint else 0      # the whole hint: never cut off with "…"
        height = max(54, 18 + hint_h + 22)
        card, top, x, h = p.row("", height=height, control_w=control_w)
        _icon(card, item, 16, top + (h - ICON) / 2)
        title_y = top + (h - (18 + (hint_h + 2 if hint else 0))) / 2
        w._label(card, item["name"], label_x, title_y, label_w, h=18, size=13).setLineBreakMode_(
            AppKit.NSLineBreakByTruncatingTail)
        if hint:
            note = w._label(card, hint, label_x, title_y + 19, label_w, h=hint_h, size=11,
                            alpha=0.85 if item["id"] in state["msgs"] else 0.55, lines=0)
            if item["id"] in state["msgs"]:
                note.setTextColor_(AppKit.NSColor.controlAccentColor())
            item["_note"] = note
        from mint.ui.settings import _badge
        if detail:
            tone = item.get("tone") or _TONES.get(item.get("state"), "off")
            badge = _badge(card, words, x + badge_w, top + h / 2, tone, max_w=badge_w)
            badge.setToolTip_(_explain(item) or detail)
        bx = x + control_w - widths
        for text, bw, handler, *style in buttons:
            w._button(card, text, bx, top + (h - 28) / 2, bw, handler, primary=bool(style and style[0]))
            bx += bw + 8

    def say(item: dict, words: str) -> None:
        words = _clean(item, words)
        state["msgs"][item["id"]] = words
        note = item.get("_note")
        if note is not None:
            AppHelper.callAfter(note.setStringValue_, words)
            AppHelper.callAfter(note.setTextColor_, AppKit.NSColor.controlAccentColor())

    def ask_on_main(plan: dict) -> bool:
        """app_library.connect's confirm: the plan as an alert, on the main thread (this runs on a worker)."""
        from mint.tools import app_library
        title, body = app_library.plan_summary(plan)
        done, answer = threading.Event(), [False]

        def show() -> None:
            try:
                alert = AppKit.NSAlert.alloc().init()
                alert.setMessageText_(title)
                alert.setInformativeText_(body)
                alert.addButtonWithTitle_("Connect")
                alert.addButtonWithTitle_("Cancel")
                answer[0] = alert.runModal() == AppKit.NSAlertFirstButtonReturn
            finally:
                done.set()
        AppHelper.callAfter(show)
        done.wait(600)
        return answer[0]

    def connect(item: dict) -> None:
        """Connect / Set up / Get it: app_library.connect, on a thread (it may wait for macOS or the planner). A
        browser-like row (Brave) is checked as itself - never through the connector's first installed app."""
        from mint.tools import app_library
        own = _own_check_only(item) and item.get("state") == "ready"
        say(item, "Testing…" if own else "Connecting…" if item.get("action") == "connect" else "Opening…")

        def run() -> None:
            if own:
                words = app_library.check(item["id"])
            else:
                words = app_library.connect(item["id"], confirm=ask_on_main, say=lambda w: say(item, w))
            say(item, words)
            state["fresh"] = True
            deep_refresh(force=True)
            later(refresh)
        background(run, "app-connect")

    def in_browser(item: dict) -> None:
        from mint.tools import app_library

        def run() -> None:
            say(item, app_library.use_in_browser(item["id"], confirm=ask_on_main, say=lambda w: say(item, w)))
            state["fresh"] = True
            later(refresh)
        background(run, "app-browser")

    def library(category=None) -> None:
        from mint.ui import library_window
        library_window.open_library(category)

    def check(item: dict) -> None:
        from mint.tools import app_library
        say(item, "Testing…")
        later(refresh)                               # the row grows a line for what the test says

        def run() -> None:
            say(item, app_library.check(item["id"]))
            state["fresh"] = True
            later(refresh)
        background(run, "app-check")

    def test_custom(item: dict) -> None:
        say(item, "Testing…")

        def run() -> None:
            try:
                from mint.tools import connector_maker
                found = connectors.custom(item["id"])
                ok, out = connector_maker.test(found) if found else (False, "it was removed")
                words = ("Works: " if ok else "Didn't work: ") + " ".join(out.split())[:160]
            except Exception as error:
                found, ok, out = None, False, str(error)
                words = f"Didn't work: {error}"
            try:                                     # its app's row follows the test too
                from mint.tools import app_library
                app_library.record_custom_check(found or item, ok, out)
            except Exception:
                pass
            if ok:                                   # the chip follows the test
                state["custom_failed"].discard(item["id"])
            else:
                state["custom_failed"].add(item["id"])
            say(item, words)
            state["fresh"] = True
            later(refresh)
        background(run, "connector-test")

    def remove_custom(item: dict) -> None:
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_(f"Remove the {item['name']} connector?")
        alert.setInformativeText_("Its file goes to the Trash; you can make it again any time.")
        alert.addButtonWithTitle_("Remove")
        alert.addButtonWithTitle_("Cancel")
        if alert.runModal() != AppKit.NSAlertFirstButtonReturn:
            return
        connectors.remove_custom(item["id"])
        state["fresh"] = True                        # the page's next read takes a new snapshot
        refresh()

    # --- data connectors (hub.py) ---------------------------------------------------------------------------
    def changed() -> None:                           # the popup connected or removed something: redraw
        state["fresh"] = True
        later(refresh)

    def hub_connect(item: dict, again: bool = False) -> None:
        from mint.tools import hub
        say(item, "Opening your browser - sign in there and press Allow")

        def run() -> None:
            words = hub.connect(item["hub"], say=lambda w: say(item, w), again=again)
            say(item, words.split(": ", 1)[-1])
            state["fresh"] = True
            later(refresh)
        background(run, "hub-connect")

    def hub_setup_form(item: dict) -> None:
        from mint.tools import hub
        from mint.ui import hub_setup
        s = hub.get(item["hub"])
        text, _what = hub.to_copy(s)
        if text:
            hub_setup._copy(text)
        if s.setup_url:
            connectors.open_url(s.setup_url)
        say(item, "Follow the steps in the form…")

        def done(text: str) -> None:
            say(item, text)
            state["fresh"] = True
            later(refresh)
        AppHelper.callAfter(lambda: hub_setup.show(s, after=done))

    def hub_test(item: dict) -> None:
        from mint.tools import hub
        say(item, "Testing…")

        def run() -> None:
            ok, words = hub.test(item["hub"])
            say(item, ("Works: " if ok else "Didn't work: ") + words)
            state["fresh"] = True                # the chip follows the test: never "Ready" next to a failure
            later(refresh)
        background(run, "hub-test")

    def hub_disconnect(item: dict) -> None:
        from mint.tools import hub
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_(f"Disconnect {item['name']}?")
        alert.setInformativeText_("Its sign-in is deleted from this Mac. You can connect it again any time.")
        alert.addButtonWithTitle_("Disconnect")
        alert.addButtonWithTitle_("Cancel")
        if alert.runModal() != AppKit.NSAlertFirstButtonReturn:
            return
        say(item, "Disconnecting…")

        def run() -> None:
            say(item, hub.disconnect(item["hub"]).removeprefix("DONE: "))
            state["fresh"] = True
            later(refresh)
        background(run, "hub-disconnect")

    def hub_remove(item: dict) -> None:
        """An added connector (the popup, the AI builder): signed out and its file removed."""
        if str(item.get("hub") or "").startswith("composio_"):
            return composio_remove(item)
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_(f"Remove {item['name']}?")
        alert.setInformativeText_("Its sign-in is deleted from this Mac and it leaves your connectors. You can add "
                                  "it again any time.")
        alert.addButtonWithTitle_("Remove")
        alert.addButtonWithTitle_("Cancel")
        if alert.runModal() != AppKit.NSAlertFirstButtonReturn:
            return
        say(item, "Removing…")

        def run() -> None:
            from mint.tools import connector_finder
            words = connector_finder.remove(item["hub"])
            if words != "removed":
                say(item, f"Not removed: {words}")
            state["fresh"] = True
            later(refresh)
        background(run, "hub-remove")

    def composio_remove(item: dict) -> None:
        """An app added through Composio: it leaves Mint; its sign-in stays in the user's Composio account."""
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_(f"Remove {item['name']}?")
        alert.setInformativeText_("It leaves Mint. Its sign-in stays in your Composio account - remove it there "
                                  "if you want it gone. You can add it again any time.")
        alert.addButtonWithTitle_("Remove")
        alert.addButtonWithTitle_("Cancel")
        if alert.runModal() != AppKit.NSAlertFirstButtonReturn:
            return
        say(item, "Removing…")

        def run() -> None:
            from mint.tools import composio
            say(item, composio.remove(item["hub"]).split(": ", 1)[-1])
            state["fresh"] = True
            later(refresh)
        background(run, "composio-remove")

    # --- the model: every connector once, with its chip and buttons (rebuilt from fresh facts in a sheet) ------
    def hub_items(f: dict) -> list:
        from mint.tools import hub
        own = {s.id for s in hub.SERVICES}
        order = {"connected": 0, "failing": 1, "needs_signin": 1, "off": 2, "setup": 3}
        out = []
        for entry in sorted(f.get("real") or [], key=lambda e: (order.get(e["status"], 9), e["service"].name.lower())):
            s, st = entry["service"], entry["status"]
            added = s.id not in own
            item = {"id": "hub:" + s.id, "hub": s.id, "name": s.name, "what": s.what, "slug": s.slug, "kind_": "hub",
                    "hub_status": st, "aliases": list(getattr(s, "aliases", ()) or ()),
                    "state": "connected" if st == "connected" else "setup" if st in ("needs_signin", "failing")
                    else "ready" if st == "setup" else "off", "bundle_id": "", "color": (0.3, 0.6, 0.5)}
            extra = [("Remove", 84, lambda i=item: hub_remove(i))] if added else []
            if st == "connected":
                buttons = [("Test", 64, lambda i=item: hub_test(i))] + (extra or [("Disconnect", 100,
                                                                                lambda i=item: hub_disconnect(i))])
                chip, detail = ("Ready", "ok"), "Connected"
            elif st == "failing":                # signed in, but the last check read failed: say so, offer both fixes
                buttons = [("Test", 64, lambda i=item: hub_test(i)),
                           ("Reconnect", 100, lambda i=item: hub_connect(i, True), True)
                           ] + (extra or [("Disconnect", 100, lambda i=item: hub_disconnect(i))])
                chip, detail = ("Needs setup", "warn"), "Didn't work"
                if (entry.get("state") or {}).get("last_error"):
                    item["what"] = "Last check: " + _no_html(entry["state"]["last_error"])
            elif st == "needs_signin":
                buttons = [("Sign in", 84, lambda i=item: hub_connect(i), True)] + extra
                chip, detail = ("Needs setup", "warn"), "Sign in again"
            elif st == "setup":
                buttons = [("Set up", 92, lambda i=item: hub_setup_form(i), True)] + extra
                chip, detail = None, "One-time setup"
            else:
                buttons = [("Connect", 92, lambda i=item: hub_connect(i), True)] + extra
                chip, detail = None, "Added by you" if added else ""
                if added and (entry.get("state") or {}).get("last_error"):
                    item["what"] = "Last try: " + _no_html(entry["state"]["last_error"])
            item.update(buttons=buttons, chip=chip, detail=detail,
                        sub=_brief(item["what"]), tone=chip[1] if chip else None)
            out.append(item)
        return out

    def app_item(row_: dict, failed: dict, kind: str) -> dict:
        item = dict(row_, kind_="app", failed=failed.get(row_.get("id"), ""))
        item["chip"] = _chip_for_app(item, failed)
        item["tone"] = item["chip"][1] if item["chip"] else None
        item["sub"] = _brief(item.get("what"))
        state_ = item.get("state")
        if state_ == "connected":
            item["buttons"] = [("Test", 64, lambda i=item: check(i))]
        elif state_ == "get":
            item["buttons"] = [("Get it", 84, lambda i=item: connect(i), True)]
            if item.get("browser_ok"):
                item["buttons"].insert(0, ("Use in browser", 124, lambda i=item: in_browser(i)))
        elif state_ == "web":
            item["buttons"] = [("Use in browser", 124, lambda i=item: in_browser(i), True)]
        elif _own_check_only(item):
            item["buttons"] = [("Test", 76, lambda i=item: connect(i), True)]
        else:
            item["buttons"] = [(item.get("button") or "Set up", 100, lambda i=item: connect(i), True)]
            if kind == "untested":
                item["buttons"].insert(0, ("Test", 64, lambda i=item: check(i)))
        item["detail"] = (item.get("detail") or "Ready") if state_ == "connected" else (
            item.get("how_words") or item.get("detail") or "")
        return item

    def custom_items(f: dict) -> list:
        out = []
        for c in (f.get("snap") or {}).get("custom") or []:
            acts = c.get("actions") or []
            tested = c.get("tested") or {}
            failed = _custom_failed(c)
            if failed is None:                       # no app row for it: this page's own last Test
                failed = c["id"] in state["custom_failed"]
            failed = failed or bool(tested and not tested.get("ok"))
            n = f"{len(acts)} action{'' if len(acts) == 1 else 's'}"
            tested_ok = bool(tested.get("ok")) or "tested ✓" in str(c.get("detail") or "")
            chip = ("Test failed", "warn") if failed else (f"{n} · tested", "ok") if tested_ok else (
                f"{n} · not tested", "off")
            what = str(c.get("enables") or "").strip()
            item = dict(c, kind_="custom", state="setup" if failed else "connected", chip=chip, tone=chip[1],
                        sub=_brief(what) or "Made from plain words",
                        what=what + (f"  Actions: {', '.join(acts[:6])}." if acts else ""),
                        detail=chip[0],
                        buttons=[("Test", 64, lambda i=c: test_custom(i)), ("Remove", 84,
                                                                          lambda i=c: remove_custom(i))])
            out.append(item)
        return out

    def build_model(f: dict) -> dict:
        groups = f.get("groups") or {}
        failed = f.get("failed") or {}
        taken = _hub_names(f)

        def keep(rows: list) -> list:
            out = []
            for r in rows or []:
                n = _norm(r.get("name"))
                if r.get("id") == "telegram" or not n or n in taken:     # (Telegram: Accounts page)
                    continue
                taken.add(n)
                out.append(r)
            return out
        hubs = hub_items(f)
        apps_connected = [app_item(r, failed, "connected") for r in keep(groups.get("connected"))]
        mac = keep(groups.get("on_mac"))
        untested = [app_item(r, failed, "untested") for r in mac[:UNTESTED_TILES]]
        accounts = keep(groups.get("accounts"))
        rest_rows = mac[UNTESTED_TILES:] + accounts + keep(groups.get("suggested")) + keep(groups.get("get")) + keep(
            groups.get("browser"))
        connected = [i for i in hubs if i["hub_status"] in ("connected", "failing", "needs_signin")] + apps_connected
        picker = [i for i in hubs if i["hub_status"] not in ("connected", "failing", "needs_signin")] + [
            app_item(r, failed, "picker") for r in rest_rows]
        customs = custom_items(f)
        by_id = {i["id"]: i for i in connected + untested + picker + customs}
        return {"connected": connected, "untested": untested, "picker": picker, "custom": customs, "by_id": by_id}

    model = build_model(facts)
    state["model"] = model

    def current(item_id: str, sheet=None) -> dict | None:
        """The item as the newest facts have it (a sheet reads them again), else as this page built it."""
        got = (sheet or win)._facts("connectors")
        if got and got[0]:
            try:
                found = build_model(got[1])["by_id"].get(item_id)
                if found is not None:
                    return found
            except Exception:
                pass
        return model["by_id"].get(item_id)

    # --- tiles, details and the picker -------------------------------------------------------------------------
    def tile(item: dict) -> dict:
        chip = item.get("chip")
        return {"title": item["name"], "sub": item.get("sub") or "", "chip": chip,
                "icon": lambda c, x, y, s, i=item: _icon(c, i, x, y, s),
                "rgb": _TILE_TINT.get(chip[1]) if chip else None,
                "on_click": lambda t, k=item["id"]: open_details(k), "tooltip": _explain(item)}

    def tile_grid(w, p, items: list, title: str, limit: int = FIRST_TILES, cols: int = 2) -> None:
        """The first `limit` tiles in the open card, then one row - Show all N - that opens every tile in a sheet."""
        w._tiles(p, [tile(i) for i in items[:limit]], cols=cols)
        if len(items) <= limit:
            return
        rest = items[limit:]

        def show_all() -> None:
            from mint.ui import settings_sheets

            def fill(sheet, sheet_page) -> None:
                state["sheet"] = sheet
                sheet_page.section()
                sheet._tiles(sheet_page, [tile(i) for i in items], cols=cols)
                sheet_page.end()
            settings_sheets.open_sheet(win, f"{title} ({len(items)})", fill)
        names = ", ".join(str(r.get("name") or "") for r in rest[:5]) + ("…" if len(rest) > 5 else "")
        w._row_buttons(p, f"{len(rest)} more", [(f"Show all {len(items)}", 120, show_all)], hint=names)

    def open_details(item_id: str) -> None:
        from mint.ui import settings_sheets
        first = model["by_id"].get(item_id)
        if first is None:
            return

        def fill(sheet, p) -> None:
            state["sheet"] = sheet
            item = current(item_id, sheet) or first
            p.section()
            chip = item.get("chip")
            row(item, item.get("buttons") or [], chip[0] if chip else item.get("detail") or "", w=sheet, p=p)
            p.end()
            p.section()
            p.text(_explain(item), size=12, alpha=0.8)
            p.end()
        settings_sheets.open_sheet(win, first["name"], fill)

    def open_picker() -> None:
        """Add a connector: everything not connected yet, with a search field (kept when the sheet is rebuilt, so
        typing never loses focus), and Find it online for anything else."""
        from mint.ui import connector_popup, settings_sheets
        pk = {"q": "", "field": None, "sheet": None}
        state["picker"] = pk

        def find_online() -> None:
            wanted = pk["q"].strip()
            connector_popup.open(wanted, after=changed)

        def by_link() -> None:
            connector_popup.open(link=True, after=changed)

        def rebuild() -> None:
            sheet, field = pk["sheet"], pk["field"]
            if sheet is None or sheet.panel is None:
                return
            sheet.refresh()
            try:                                     # the same field, in the new sheet: keep typing where you were
                sheet.panel.makeFirstResponder_(field)
                editor = field.currentEditor()
                if editor is not None:
                    editor.setSelectedRange_(AppKit.NSMakeRange(len(pk["q"]), 0))
            except Exception:
                pass

        def typed(control) -> None:
            pk["q"] = str(control.stringValue())
            AppHelper.callAfter(rebuild)

        def fill(sheet, p) -> None:
            state["sheet"] = pk["sheet"] = sheet
            got = sheet._facts("connectors")
            current_model = build_model(got[1]) if got and got[0] else model
            sheet.extra_buttons = [("Add by link", by_link), ("Browse all apps", lambda: library())]
            p.section()
            card, top, x, h = p.row("", height=52, control_w=p.width - 32)
            field = pk["field"]
            if field is None:
                field = pk["field"] = AppKit.NSSearchField.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 10, 26))
                field.setPlaceholderString_("Search apps and services, e.g. Linear")
                field.setStringValue_(pk["q"])
            field.setFrame_(AppKit.NSMakeRect(16, top + 13, p.width - 32, 26))
            field.setDelegate_(sheet.target)
            sheet._handlers[objc.pyobjc_id(field)] = typed
            card.addSubview_(field)
            p.end()
            hits = [i for i in current_model["picker"] if _matches(i, pk["q"])]
            shown = hits if pk["q"].strip() else hits[:PICKER_FIRST]
            p.section("Ready to connect" if not pk["q"].strip() else f"{len(hits)} found",
                      icon=("bolt.horizontal.circle.fill", (0.1, 0.72, 0.5)))
            if not hits:
                p.text(f"Nothing in the list is called “{pk['q'].strip()}”. Find it online below.", size=12,
                       alpha=0.7)
            for item in shown:
                row(item, item.get("buttons") or [], item.get("detail") or "", w=sheet, p=p)
            if len(hits) > len(shown):
                p.text(f"{len(hits) - len(shown)} more - type to search them.", size=11, alpha=0.6)
            p.end()
            p.section()
            sheet._row_buttons(p, "Not in the list?", [("Find it online", 140, find_online, True)],
                               hint=f"Any app or service - “Zepto”, “Swiggy”, a link. {name} finds its official "
                                    "connector and checks it works before anything is connected.")
            p.end()
        pk["sheet"] = settings_sheets.open_sheet(win, "Add a connector", fill)

    # --- the page -------------------------------------------------------------------------------------------
    connected, untested, customs = model["connected"], model["untested"], model["custom"]
    n_ok = sum(1 for i in connected if (i.get("chip") or ("",))[0] == "Ready")
    n_fix = sum(1 for i in connected + untested if (i.get("chip") or ("",))[0] == "Needs setup")
    if connected:
        title = f"{n_ok} connected" + (f" · {n_fix} need{'s' if n_fix == 1 else ''} setup" if n_fix else "")
        words = f"{name} reads and uses these when you ask. Click one to test it or see what it does."
    else:
        title = "Nothing connected yet"
        words = f"Add Gmail, Slack, Notion… {name} checks each one works before it is connected."
    win._hero(page, title, words, PAGE_TINTS["connectors"], "puzzlepiece.extension.fill",
              buttons=[("Add a connector", 170, open_picker, True)])
    page.end()

    if connected:
        page.section("Connected", icon=("checkmark.circle.fill", GREEN))
        tile_grid(win, page, connected, "Connected")
        page.end("Sign-ins stay encrypted on this Mac. Anything that changes, sends or deletes only happens when "
                 "you ask.")

    if untested:
        page.section("On this Mac", icon=("desktopcomputer", (0.2, 0.6, 1.0)))
        tile_grid(win, page, untested, "On this Mac")
        page.end("Installed apps Mint can use. Grey means not tested yet: open one and press Test.")

    # --- Composio (optional): the user's own key; the apps added through it are tiles in Connected ---
    def composio_said(words: str) -> None:
        state["composio_msg"] = words
        state["fresh"] = True
        later(refresh)

    def composio_key() -> None:
        from mint.ui import composio_setup
        composio_setup.show_key(after=composio_said)

    def composio_add() -> None:
        from mint.ui import composio_setup
        composio_setup.ask_app(after=composio_said)

    def composio_forget() -> None:
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_("Stop using Composio?")
        alert.setInformativeText_("Your Composio key is deleted from this Mac and the apps added through it leave "
                                  "Mint. Their sign-ins stay in your Composio account.")
        alert.addButtonWithTitle_("Remove key")
        alert.addButtonWithTitle_("Cancel")
        if alert.runModal() != AppKit.NSAlertFirstButtonReturn:
            return

        def run() -> None:
            from mint.tools import composio
            composio_said(composio.forget_key().split(": ", 1)[-1])
        background(run, "composio-forget")

    from mint.tools import composio as _composio
    page.section("Composio (optional)", icon=("cloud.fill", (0.45, 0.45, 0.95)))
    page.text(f"Reach apps {name} has no connection of its own for - Jira, HubSpot, Salesforce, Microsoft Teams, "
              f"ClickUp… - through Composio, with your own Composio account. {_composio.CLOUD_NOTE} Mail, "
              "Calendar, Notes, Reminders, Messages and Finder always stay on your Mac. Each app is added only "
              "after a test read works.", size=12, alpha=0.7)
    if facts.get("composio_key"):
        win._row_buttons(page, "Your Composio key is saved",
                         [("Add an app", 120, composio_add, True), ("Remove key", 110, composio_forget)],
                         hint=state.get("composio_msg") or "Added apps appear under Connected.")
    else:
        win._row_buttons(page, "Not set up", [("Add your key", 130, composio_key, True)],
                         hint=state.get("composio_msg") or "Nothing is sent to Composio until you add a key.")
    page.end()

    deep_refresh()
    views = {"field": None, "status": None}

    def plan_it(words: str | None = None) -> None:
        field, status = views["field"], views["status"]
        desc = (words if words is not None else str(field.stringValue()) if field is not None else "").strip()
        state["desc"] = desc
        if not desc:
            if status is not None:
                status.setStringValue_("Name an app first, e.g. “Things”.")
            return
        state.update(planning=True, status=f"Planning… (reading {desc.removeprefix('integrate ')})", plan=None,
                     jump=True)
        refresh()

        def run() -> None:
            from mint.tools import connector_maker
            try:
                text = desc if desc.lower().startswith(("integrate", "connect")) else f"integrate {desc}"
                state["plan"] = connector_maker.plan(text)
                state["status"] = ""
            except Exception as error:
                state["status"] = f"Couldn't plan it: {error}"
            state.update(planning=False, jump=True)
            later(refresh)
        background(run, "connector-plan")

    def create() -> None:
        plan = state["plan"]
        if not plan or not plan.get("actions"):
            return
        state.update(creating=True, status="Saving and testing one read-only action (macOS may ask once)…")
        if views["status"] is not None:
            views["status"].setStringValue_(state["status"])

        def run() -> None:
            from mint.tools import connector_maker
            said = connector_maker.create(plan["id"])
            state.update(creating=False, status=said.removeprefix("DONE: ").removeprefix("FAILED: "))
            connectors.snapshot(deep=False)
            later(refresh)
        background(run, "connector-create")

    def teach_rows(p) -> None:
        w = p.owner
        state["sheet"] = w if w is not win else None
        state["jump_y"] = max(0.0, p.y - 40)
        p.text(f"Name an app on this Mac. {name} reads what the app can be told to do (its scripting dictionary and "
               "links) and plans a few actions; nothing is saved until Create. For an app's data (Linear, Notion, "
               "Zepto…), use Add a connector above.", size=12, alpha=0.7)
        card, top, x, h = p.row("", height=52, control_w=p.width - 32)
        field = AppKit.NSTextField.alloc().initWithFrame_(AppKit.NSMakeRect(16, top + 14, p.width - 32 - 212, 24))
        field.setStringValue_(state["desc"])
        field.setPlaceholderString_("An app on this Mac, e.g. Things")
        field.setBezelStyle_(AppKit.NSTextFieldRoundedBezel)
        field.cell().setUsesSingleLineMode_(True)
        field.cell().setScrollable_(True)
        field.setDelegate_(w.target)
        w._handlers[objc.pyobjc_id(field)] = lambda c: state.update(desc=str(c.stringValue()))
        card.addSubview_(field)
        views["field"] = field
        plan_button = w._button(card, "Plan it", p.width - 16 - 196, top + 12, 96, lambda: plan_it(), primary=True)
        result = state["plan"]
        ready = bool(result and result.get("actions") and not result.get("created"))
        create_button = w._button(card, "Create", p.width - 16 - 92, top + 12, 92, lambda: create())
        create_button.setEnabled_(ready and not state["creating"])
        plan_button.setEnabled_(not state["planning"])
        if result:
            from mint.tools import connector_maker
            words = connector_maker.plan_text(result)
            for prefix in ("FAILED: ", "REFUSED: ", "BUILT IN: "):
                words = words.removeprefix(prefix)
            if result.get("actions"):
                words = words.split("\n", 1)[-1] if "\n" in words else words
                words = f"{result['name']}: {result.get('summary') or ''}\n{words}"
            p.text(words, size=12, alpha=0.85)
        views["status"] = p.text(state["status"] or ("Plan it reads the plan back here first." if not result else
                                                      "Not saved yet." if ready else " "), size=11, alpha=0.6)
        p.text("Actions that change things only run when you ask for them. Mint leaves out anything that could "
               "delete for good, run shell commands that change the system, or type into other apps.", size=11,
               alpha=0.6)

    # --- Make your own: the connectors made so far as tiles, and teaching Mint a new app ---
    under_way = bool(state["plan"] or state["planning"] or state["creating"])
    page.section("Make your own", icon=("wand.and.stars", (0.6, 0.4, 0.95)))
    if customs:
        tile_grid(win, page, customs, "Your app actions", cols=1)
    else:
        page.text(f"None yet. Teach {name} an app below: it plans a few actions for you to check.", size=12,
                  alpha=0.7)
    if under_way and not win._advanced():
        teach_rows(page)
    else:
        win._more(page, "Teach Mint an app's actions", teach_rows,
                  f"Name an app on this Mac and {name} plans actions for it, for you to check.", "Open")
    page.end()
