# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The app map: which apps are on this Mac and how Mint works each one - and the `apps` tool.

This is not a connector. A connector (hub.py) signs in to an app's own server and reads its data without a
window. The map says how Mint drives an app on the Mac: its scripting dictionary, its links, its window, or the
browser (app_library.py has the catalog and the states; connectors.py the scans; connector_maker.py makes the
scripted actions for one app). Here:

    rebuild()        scan again (every app folder, scripting dictionaries, links), write
                     ~/Library/Application Support/Mint/app-map.json, and say what is new or gone since last time.
                     Runs after setup, when the user asks ("map my apps again", "I installed Figma"), when an app
                     folder changed (checked at most every CHECK_EVERY), and once when open_app can't find an app.
    changed()        an app folder's modification time moved since the last map (a few stat calls)
    cleanup_links()  once: connectors that only opened a web page or a link are moved to the Trash (they were
                     never real connectors); the names are logged and kept in connections/cleanup-v1.json

The tool `apps`: list / map / find <app> / actions (make scripted actions for a Mac app: plan, then save after
the user's yes) / run / test / remove.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path

log = logging.getLogger("mint.tools.app_map")

SUPPORT = Path.home() / "Library" / "Application Support" / "Mint"
MAP_FILE = SUPPORT / "app-map.json"
CLEANUP_FLAG = SUPPORT / "connections" / "cleanup-v1.json"
CHECK_EVERY = 1800.0
_lock = threading.Lock()
_last_check = 0.0


def _folders() -> list[Path]:
    from mint.tools import connectors
    return [p for p in connectors.APP_DIRS if p.exists()]


def _stamp() -> dict[str, float]:
    out = {}
    for folder in _folders():
        try:
            out[str(folder)] = folder.stat().st_mtime
        except OSError:
            pass
    return out


def load() -> dict:
    try:
        return json.loads(MAP_FILE.read_text())
    except (OSError, ValueError):
        return {}


def changed() -> bool:
    saved = load().get("stamp") or {}
    return not saved or _stamp() != saved


def rebuild(reason: str = "") -> str:
    """Scan again and write the map; plain words about what changed."""
    from mint.tools import app_library
    from mint.tools import connectors
    with _lock:
        before = {a["bundle_id"]: a["name"] for a in load().get("apps") or []}
        apps = connectors.installed_apps(fresh=True)
        try:
            scriptable = {a["bundle_id"] for a in connectors.scriptable_apps(fresh=True)}
        except Exception:
            scriptable = set()
        try:
            from mint.tools import appfinder
            appfinder._cache = (0.0, {})
        except Exception:
            pass
        app_library.invalidate()
        rows = {r.get("bundle_id"): r for r in app_library.all_rows(fresh=True) if r.get("bundle_id")}
        entries = []
        for bundle, info in sorted(apps.items(), key=lambda kv: kv[1]["name"].lower()):
            if bundle in app_library.NEVER or info["path"].startswith("/System/Library"):
                continue
            row = rows.get(bundle) or {}
            how = row.get("how") or ("scripting" if bundle in scriptable else "links" if info.get("schemes")
                                     else "window")
            entries.append({"bundle_id": bundle, "name": info["name"], "path": info["path"], "how": how,
                            "scriptable": bundle in scriptable, "links": list(info.get("schemes") or [])[:4],
                            "catalog": row.get("id", ""), "connector": _hub_for(bundle, info["name"])})
        data = {"at": time.strftime("%Y-%m-%d %H:%M"), "reason": reason, "stamp": _stamp(), "apps": entries}
        SUPPORT.mkdir(parents=True, exist_ok=True)
        tmp = MAP_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False))
        tmp.replace(MAP_FILE)
    after = {a["bundle_id"]: a["name"] for a in entries}
    new = sorted(after[b] for b in after if b not in before)
    gone = sorted(before[b] for b in before if b not in after)
    words = f"Mapped {len(entries)} apps on this Mac"
    if before and (new or gone):
        words += (f"; new: {', '.join(new[:12])}" if new else "") + (f"; gone: {', '.join(gone[:12])}" if gone else "")
    elif before:
        words += "; nothing new since last time"
    offers = [e for e in entries if e["connector"] and e["bundle_id"] in {b for b in after if b not in before or
                                                                         not before}]
    if offers:
        from mint.tools import hub
        names = sorted({hub.get(e["connector"]).name for e in offers if hub.get(e["connector"]) and
                        hub.status(hub.get(e["connector"])) != "connected"})
        if names:
            words += f". These can be connected for real (their data without opening them): {', '.join(names)}"
    return words + "."


def _hub_for(bundle: str, name: str) -> str:
    try:
        from mint.tools import hub
        for s in hub.services():
            if bundle in s.bundles:
                return s.id
    except Exception:
        pass
    return ""


def check_later() -> None:
    """Cheap: at most every CHECK_EVERY, rebuild in the background when an app folder changed."""
    global _last_check
    now = time.time()
    if now - _last_check < CHECK_EVERY:
        return
    _last_check = now

    def run():
        try:
            if changed():
                log.info("app map: %s", rebuild("an app folder changed"))
        except Exception:
            log.exception("app map")
    threading.Thread(target=run, name="app-map", daemon=True).start()


def find(name: str) -> str:
    from mint.tools import app_library
    from mint.tools import hub
    words = []
    s = hub.get(name)
    if s is not None:
        words.append(hub.status_text(s.id) + (" (a real connector)" if True else ""))
    hits = app_library.search(name)[:3]
    for r in hits:
        how = r.get("how_words") or r.get("how") or ""
        state = {"connected": "Mint can use it", "ready": "on this Mac", "setup": "needs setting up",
                 "get": "not on this Mac", "web": "works in the browser"}.get(r["state"], r["state"])
        words.append(f"{r['name']}: {state}. {r['what']} ({how}).")
    if not words:
        mapped = [a for a in load().get("apps") or [] if name.lower() in a["name"].lower()]
        words += [f"{a['name']}: on this Mac ({a['how']})." for a in mapped[:3]]
    return " ".join(words) or f"No app called '{name}' on this Mac or in Mint's list. apps action=map scans again."


def summary() -> str:
    from mint.tools import app_library
    from mint.tools import hub
    g = app_library.groups()
    lines = []
    real = hub.connected()
    lines.append("Real connectors (data without opening the app): " + (", ".join(s.name for s in real) or "none yet")
                 + ".")
    if g["connected"]:
        lines.append("Apps Mint can use on this Mac: " + ", ".join(r["name"] for r in g["connected"]) + ".")
    if g["on_mac"]:
        lines.append("Also on this Mac (need a one-time OK): " + ", ".join(r["name"] for r in g["on_mac"]) + ".")
    if g["accounts"]:
        lines.append("Accounts not set up: " + ", ".join(r["name"] for r in g["accounts"]) + ".")
    m = load()
    if m.get("at"):
        lines.append(f"Map from {m['at']} ({len(m.get('apps') or [])} apps).")
    return " ".join(lines)


# --- one-time cleanup: connectors that only opened a link -----------------------------------------------------

def link_only(item: dict) -> bool:
    """A made connector whose every action only opens a web page (or that was a "browser" connector)."""
    acts = [a for a in item.get("actions") or [] if isinstance(a, dict)]
    if item.get("kind") in ("browser", "web"):
        return True
    return bool(acts) and all(a.get("kind") == "web" for a in acts)


def cleanup_links(force: bool = False) -> list[str]:
    """Move link-only connectors to the Trash, once. Returns their names."""
    if CLEANUP_FLAG.exists() and not force:
        return []
    from mint.tools import connectors
    removed, failed = [], []
    for item in connectors.custom_connectors():
        if link_only(item):
            try:
                connectors.trash_file(Path(item["file"]))     # this very file - never another with the same name
                removed.append(item.get("name") or item["id"])
            except Exception:
                log.exception("cleanup %s", item.get("id"))
                failed.append(item.get("id"))
    if failed:
        return removed                                       # tried again next start
    CLEANUP_FLAG.parent.mkdir(parents=True, exist_ok=True)
    CLEANUP_FLAG.write_text(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M"), "removed": removed}))
    if removed:
        log.info("moved link-only connectors to the Trash: %s", ", ".join(removed))
    return removed


# --- the tool -------------------------------------------------------------------------------------------------

PROMPT = """Apps on this Mac (the app map) - how Mint drives apps' windows, links and scripting. "Which apps can \
you use?" -> apps action=list. "Map my apps again", "I installed X" -> apps action=map. "Can you use X?" -> apps \
action=find name=X. Teach Mint a Mac app's own actions (AppleScript / its links: "make actions for Things") -> \
action=make name=<app>: read the plan back, ask, and ONLY after a yes -> action=create plan_id=<id>. Run one -> \
action=run name=<connector id> do=<action> args=<JSON>. Changing actions only when the user asked for them. \
Real connectors to an app's data (Linear, Notion, Google...) are the connector tool, not this one."""


def declarations():
    from google.genai import types
    S = types.Type.STRING
    return [types.FunctionDeclaration(
        name="apps",
        description=("The apps on this Mac and how Mint works them (not data connectors): list, map (scan again "
                     "after installing apps), find an app, make/create scripted actions for a Mac app, run/test/"
                     "remove them."),
        parameters=types.Schema(type=types.Type.OBJECT, properties={
            "action": types.Schema(type=S, enum=["list", "map", "find", "make", "create", "run", "test", "remove"]),
            "name": types.Schema(type=S, description="find/make: the app; run/test/remove: its actions' id"),
            "plan_id": types.Schema(type=S, description="create: the id from make"),
            "do": types.Schema(type=S, description="run: the action id"),
            "args": types.Schema(type=S, description="run: the action's values as JSON")},
            required=["action"]))]


def tool(args: dict) -> str:
    action = str(args.get("action") or "list").lower()
    name = str(args.get("name") or "").strip()
    if action == "list":
        return summary()
    if action == "map":
        return rebuild("asked")
    if action == "find":
        return find(name)
    from mint.tools import connector_maker
    mapped = {"make": "make", "create": "create", "run": "run", "test": "test", "remove": "remove"}
    if action in mapped:
        inner = {"action": mapped[action], "name": name, "plan_id": args.get("plan_id") or "",
                 "connector": name, "do": args.get("do") or "", "args": args.get("args") or ""}
        return connector_maker.tool(inner)
    return f"FAILED: apps has no action '{action}' (list, map, find, make, create, run, test, remove)."


HANDLERS = {"apps": tool}
