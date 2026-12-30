# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Opens a quick link (mint/widgets/links): a page in a certain browser and account, an app with something from its menus, a file.

macOS lets no other app read Chrome's list of accounts (its profiles), so they come from the browser's own Profiles menu, through
Accessibility: accounts(bundle). Opening a page as one of them picks it in that menu, waits until the menu marks it as the one
in use, and only then opens the page. If that never happens nothing is opened: a page never lands in another account.

An app's menus are read the same way: menus(bundle), and press_menu(bundle, ["File", "New Note"]).

Each open_…() -> None when it worked, else why not, for the user. Nothing here is called on the main thread: starting an app and
asking it take a while.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import threading
import time
from pathlib import Path

log = logging.getLogger("mint.tools.quick_open")

PRIVATE = {"com.google.Chrome": "--incognito", "com.brave.Browser": "--incognito", "com.microsoft.edgemac": "--inprivate",
           "com.vivaldi.Vivaldi": "--incognito", "org.chromium.Chromium": "--incognito"}
ACCOUNTS = frozenset(PRIVATE)                       # browsers with a Profiles menu made by Chromium
SWITCH = "switchToProfileFromMenu:"                 # what its rows do, in every language
STARTS, SWITCHES, READY = 12.0, 6.0, 4.0            # s: an app to start, an account to come, a menu row to be ready
MOST_ROWS, MOST_HERE, MOST_DEEP, MENU_TIME = 1500, 60, 3, 5.0
NO_ACCESS = "To do this, allow Accessibility: Settings ▸ Permissions & Privacy."
_one_account = threading.Lock()
_NEVER = ("javascript", "data", "file", "vbscript", "blob", "about", "view-source", "applescript")


def address(what: str) -> str:
    """A link as typed ("example.com") as one that opens; "" for what isn't one. An app's own links (zoommtg://…) are links too."""
    what = what.strip()
    if re.match(r"(mailto|tel|sms|facetime|facetime-audio):[^\s/]\S*$", what, re.I):
        return what
    found = re.match(r"([a-z][a-z0-9+.-]*)://\S+$", what, re.I)
    if found:
        return "" if found[1].lower() in _NEVER else what
    if not re.match(r"(localhost|[\w-]+(\.[\w-]+)+)(:\d+)?([/?#]\S*)?$", what):
        return ""
    return ("http://" if re.match(r"(localhost|\d+(\.\d+){3})(?![\w.-])", what) else "https://") + what       # (a server on this Mac or near it)


def _open(*args: str) -> bool:
    try:
        return subprocess.run(["open", *args], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _name(bundle: str) -> str:
    from mint.widgets import kit
    return kit.app_name(bundle)


# --- asking an app through Accessibility -----------------------------------------------------------------------------------

def _get(element, attribute: str):
    import ApplicationServices as AX
    err, value = AX.AXUIElementCopyAttributeValue(element, attribute, None)
    return value if err == 0 else None


def _press(element) -> bool:
    import ApplicationServices as AX
    return AX.AXUIElementPerformAction(element, "AXPress") == 0


def _trusted() -> bool:
    from mint.tools import fastinput
    return fastinput.has_accessibility()


def _pid(bundle: str) -> int:
    """The process of this app (of a browser, the user's copy and not a coding agent's); 0: it doesn't run."""
    from mint.tools import browser_tabs
    if bundle in browser_tabs.CHROMIUM:
        return next(iter(browser_tabs.instances(bundle)), 0)
    import AppKit

    from mint.core import pools
    with pools.pool():
        found = AppKit.NSRunningApplication.runningApplicationsWithBundleIdentifier_(bundle) or []
        return int(found[0].processIdentifier()) if len(found) else 0


def _copies(bundle: str) -> int:
    from mint.tools import browser_tabs
    return len(browser_tabs.instances(bundle))


def _element(pid: int):
    import ApplicationServices as AX
    element = AX.AXUIElementCreateApplication(pid)
    AX.AXUIElementSetMessagingTimeout(element, 2.0)
    return element


def _tops(pid: int) -> list:
    """The menus in an app's menu bar, without the Apple menu."""
    bar = _get(_element(pid), "AXMenuBar") if pid else None
    return list(_get(bar, "AXChildren") or [])[1:] if bar is not None else []


def _rows(item) -> list:
    """What is in the menu of this row (or of a name in the menu bar)."""
    menu = next(iter(_get(item, "AXChildren") or []), None)
    return list(_get(menu, "AXChildren") or []) if menu is not None else []


def _wait(ready, seconds: float, step: float = 0.1):
    end = time.monotonic() + seconds
    while True:
        found = ready()
        if found or time.monotonic() >= end:
            return found
        time.sleep(step)


def start(bundle: str, quietly: bool = False) -> int:
    """The app's process, started if it has to be, once its menus are there or it had long enough. 0: it didn't open. quietly: not in front."""
    if not _pid(bundle) and not _open(*(["-g"] if quietly else []), "-b", bundle):
        return 0
    _wait(lambda: _tops(_pid(bundle)), STARTS)
    return _pid(bundle)


def _bring(pid: int) -> None:
    import AppKit

    from mint.screen.ground import bring_forward
    app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    if app is not None:
        bring_forward(app, 2.0)


# --- a browser's accounts ---------------------------------------------------------------------------------------------------

def _account_rows(pid: int) -> list[tuple[str, bool, object]]:
    """[(name, is it in use, the row)] of the browser's Profiles menu."""
    for top in reversed(_tops(pid)):                # (it is near the end; History and Bookmarks can be long, so one row tells)
        rows = _rows(top)
        if rows and _get(rows[0], "AXIdentifier") == SWITCH:
            return [(str(_get(row, "AXTitle") or ""), bool(_get(row, "AXMenuItemMarkChar")), row)
                    for row in rows if _get(row, "AXIdentifier") == SWITCH]
    return []


def accounts(bundle: str, launch: bool = False) -> tuple[list[tuple[str, int]], str]:
    """([(name, which one of that name)], "") of this browser, or ([], why not). launch: start it (behind the others) if it is closed."""
    if bundle not in ACCOUNTS:
        return [], ""
    if not _trusted():
        return [], NO_ACCESS
    pid = start(bundle, quietly=True) if launch else _pid(bundle)
    if not pid:
        return [], f"{_name(bundle)} is closed."
    out: list = []
    for name, _, _ in _wait(lambda: _account_rows(pid), 3.0 if launch else 0.0):
        out.append((name, sum(1 for other, _ in out if other == name)))
    return out, "" if out else f"{_name(bundle)} has no Profiles menu."


def _become(bundle: str, name: str, nth: int) -> tuple[int, str]:
    """(the browser's process, "") once this account's window is in front, or (0, why not)."""
    if not _trusted():
        return 0, NO_ACCESS
    pid = start(bundle)
    if not pid:
        return 0, f"{_name(bundle)} didn’t open."
    if not _tops(pid):
        return 0, f"{_name(bundle)} isn’t ready yet. Try once more."

    def mine():
        return [(on, row) for title, on, row in _account_rows(pid) if title == name][nth:nth + 1]
    found = _wait(mine, READY)
    if not found:
        return 0, f"{_name(bundle)} has no account “{name}” any more. Pick it again."
    if not _press(found[0][1]):
        return 0, f"{_name(bundle)} didn’t switch to “{name}”, so nothing was opened."
    _bring(pid)
    if not _wait(lambda: (now := mine()) and now[0][0] and _get(_element(pid), "AXWindows"), SWITCHES):
        return 0, f"{_name(bundle)} didn’t switch to “{name}”, so nothing was opened."
    return pid, ""


_IN_FRONT = """
const app = Application(%d), url = %s;
const w = app.windows.length ? app.windows[0] : null;
if (!w || w.mode() !== "normal") throw new Error("no window");
const plain = u => u.replace(/[#/]+$/, "");
const at = w.tabs.url().map(plain).indexOf(plain(url));
if (at >= 0) w.activeTabIndex = at + 1;
else if (/^(|about:blank|(chrome|brave|edge|vivaldi):\\/\\/(newtab|new-tab-page|startpage).*)$/.test(plain(w.activeTab.url() || ""))) w.activeTab.url = url;
else w.tabs.push(app.Tab({url: url}));
"done"
"""


def _in_front_window(pid: int, url: str) -> bool:
    """The page in the browser's front window: the tab that shows it already, an empty new tab, or one more tab."""
    try:
        done = subprocess.run(["osascript", "-l", "JavaScript", "-e", _IN_FRONT % (pid, json.dumps(url))], capture_output=True, text=True,
                              timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return False
    if done.returncode != 0:
        log.info("the front window can't be asked: %s", done.stderr.strip()[-120:])
    return done.returncode == 0


# --- opening -------------------------------------------------------------------------------------------------------------------

def open_link(what: str, app: str = "", account: str = "", nth: int = 0, private: bool = False) -> str | None:
    """A page, in the usual browser or in this app, as this account of it or in a private window."""
    url = address(what)
    if not url:
        return f"“{what[:60]}” isn’t a web address." if what.strip() else "This link has no address yet."
    if not app:
        return None if _open(url) else "That link didn’t open."
    if private and app in PRIVATE:
        return None if _open("-n", "-b", app, "--args", PRIVATE[app], url) else f"{_name(app)} isn’t on this Mac."
    if account and app in ACCOUNTS and url.lower().startswith("http"):
        pid, problem = _become(app, account, nth)
        if problem:
            return problem
        if _in_front_window(pid, url):
            return None
        rows = [on for title, on, _ in _account_rows(pid) if title == account][nth:nth + 1]      # (still this one: it takes the page)
        if rows != [True]:
            return f"{_name(app)} went to another account, so nothing was opened."
        if _copies(app) > 1:                            # (macOS would choose which of them gets the page)
            return f"{_name(app)} is open twice, so nothing was opened. Allow Mint to control it, or quit the other one."
    return None if _open("-b", app, url) else f"{_name(app)} isn’t on this Mac, or can’t open this link."


def open_app(app: str, account: str = "", nth: int = 0, private: bool = False, menu=()) -> str | None:
    """An app; a browser as one of its accounts; then something from the app's menus."""
    if not app:
        return "Pick an app first."
    if private and app in PRIVATE:
        return None if _open("-n", "-b", app, "--args", PRIVATE[app]) else f"{_name(app)} isn’t on this Mac."
    if account and app in ACCOUNTS:
        problem = _become(app, account, nth)[1]
        if problem:
            return problem
    elif not _open("-b", app):
        return f"{_name(app)} isn’t on this Mac."
    return press_menu(app, list(menu)) if menu else None


def open_file(what: str, app: str = "") -> str | None:
    path = Path(what).expanduser()
    if not what or not path.is_absolute():
        return "Pick a file or folder first."
    if not path.exists():
        return f"“{path.name}” isn’t there any more."
    if _open(*(["-b", app] if app else []), str(path)):
        return None
    return f"{_name(app)} can’t open “{path.name}”." if app else f"No app opens “{path.name}”."


# --- an app's menus ---------------------------------------------------------------------------------------------------------------

def menus(bundle: str, launch: bool = False) -> tuple[list[dict], str]:
    """([{"title", "path", "rows": [...]}], "") as in the app's menu bar, or ([], why not). A row without rows can be picked."""
    if not _trusted():
        return [], NO_ACCESS
    pid = start(bundle, quietly=True) if launch else _pid(bundle)
    if not pid:
        return [], f"{_name(bundle)} is closed."
    left, end = [MOST_ROWS], time.monotonic() + MENU_TIME

    def read(items, path, deep):
        out = []
        for item in items[:MOST_HERE]:              # (a history of hundreds of pages is no list of actions)
            title = str(_get(item, "AXTitle") or "").strip()
            if not title:
                continue
            left[0] -= 1
            if left[0] < 0 or time.monotonic() > end:
                break
            here = [*path, title]
            inside = _rows(item)
            if inside and deep >= MOST_DEEP:
                continue
            rows = read(inside, here, deep + 1) if inside else []
            if deep == 1 and not rows or any(one["title"] == title for one in out):
                continue                                                # (one that shows only with ⌥ has the same place, not the same name)
            out.append({"title": title, "path": here, "rows": rows})
        return out
    found = read(_tops(pid), [], 1)
    return found, "" if found else f"{_name(bundle)} doesn’t show its menus."


def press_menu(bundle: str, path: list[str]) -> str | None:
    """Pick this from the app's menus, as with the pointer."""
    said = " ▸ ".join(path)
    if not _trusted():
        return NO_ACCESS
    pid = start(bundle)
    if not pid:
        return f"{_name(bundle)} didn’t open."
    if not _tops(pid):
        return f"{_name(bundle)} doesn’t show its menus."
    _bring(pid)

    def find():
        items, found = _tops(pid), None
        for n, title in enumerate(path):
            found = next((item for item in items if str(_get(item, "AXTitle") or "").strip() == title), None)
            if found is None:
                return None
            items = _rows(found) if n + 1 < len(path) else []
        return found
    item = _wait(find, READY)
    if item is None:
        return f"{_name(bundle)} has no “{said}” now."
    if not _wait(lambda: _get(find() or item, "AXEnabled"), 1.5):
        return f"“{said}” is greyed out in {_name(bundle)} now."
    return None if _press(find() or item) else f"{_name(bundle)} didn’t do “{said}”."


def run(one: dict) -> str | None:
    """A quick link (spots.clean) is pressed."""
    if one["account"] and one["kind"] in ("link", "app"):
        with _one_account:                          # (a second link must not switch the account under the first one)
            return _run(one)
    return _run(one)


def _run(one: dict) -> str | None:
    kind, what = one["kind"], one["what"]
    if kind == "link":
        return open_link(what, one["in"], one["account"], one["nth"], one["private"])
    if kind == "app":
        return open_app(what, one["account"], one["nth"], one["private"], one["menu"])
    if kind == "file":
        return open_file(what, one["in"])
    if kind == "shortcut":
        from mint.tools import shortcuts
        if not what:
            return "Pick a shortcut first."
        if what not in shortcuts.names(fresh=True):
            return f"There is no shortcut called “{what}”."
        said = shortcuts.run(what)
        if said.startswith("REFUSED"):                  # (those words are for the model)
            return "This shortcut is switched off for Mint: Settings ▸ Apple Shortcuts."
        return None if said.startswith("Ran ") else said.partition(": ")[2] or said
    return "That can’t be opened."
