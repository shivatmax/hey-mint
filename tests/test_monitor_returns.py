# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A global event monitor's handler is a void block: PyObjC raises when it returns anything, AppKit swallows that,
and the event is never freed (60 a minute in the running app)."""
from __future__ import annotations

import ast
import sys
import time
import types
from pathlib import Path

import pytest

if sys.platform != "darwin":
    pytest.skip("AppKit", allow_module_level=True)


def _monitors(monkeypatch, module):
    """The handlers `module` puts up, with AppKit's monitors faked."""
    real = module.AppKit
    handlers = {"global": [], "local": []}
    event_class = types.SimpleNamespace(
        addGlobalMonitorForEventsMatchingMask_handler_=lambda mask, fn: handlers["global"].append(fn),
        addLocalMonitorForEventsMatchingMask_handler_=lambda mask, fn: handlers["local"].append(fn),
        mouseLocation=lambda: real.NSMakePoint(-10000, -10000), removeMonitor_=lambda monitor: None)

    class Fake:
        NSEvent = event_class

        def __getattr__(self, name):
            return getattr(real, name)
    monkeypatch.setattr(module, "AppKit", Fake())
    return handlers


def test_drag_watch_returns_nothing(monkeypatch):
    from mint.ui import gfx
    handlers = _monitors(monkeypatch, gfx)
    monkeypatch.setattr(gfx, "_follow", [])
    monkeypatch.setattr(gfx.prefs, "on_change", lambda fn: None)
    monkeypatch.setattr(gfx.AppKit, "NSNotificationCenter", types.SimpleNamespace(
        defaultCenter=lambda: types.SimpleNamespace(addObserverForName_object_queue_usingBlock_=lambda *a: None)),
        raising=False)
    gfx.follow_changes()
    assert handlers["global"] and all(fn(object()) is None for fn in handlers["global"])


def test_notch_menu_outside_click(monkeypatch):
    from mint.ui import notch_menu
    handlers = _monitors(monkeypatch, notch_menu)
    menu = types.SimpleNamespace(is_open=lambda: False, opened_at=time.monotonic())
    notch_menu.NotchMenu._watch(menu)
    event = object()
    assert all(fn(event) is None for fn in handlers["global"])
    assert handlers["local"][0](event) is event          # a local monitor hands the click on


VOID_BLOCKS = ("addGlobalMonitorForEventsMatchingMask_handler_", "usingBlock_", "ompletionHandler_",
               "setCompletionBlock_", "requestAuthorizationForAccessLevel_handler_")
RETURNS_NOTHING = {"callAfter", "fire", "append"}          # called from a lambda, defined elsewhere


def _returned(function) -> list[str]:
    out, left = [], list(function.body)
    while left:
        node = left.pop()
        if isinstance(node, (ast.FunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        if isinstance(node, ast.Return) and node.value is not None and ast.unparse(node.value) != "None":
            out.append(ast.unparse(node))
        left += ast.iter_child_nodes(node)
    return out


def _wrong(source: str) -> list[str]:
    tree, functions, wrong = ast.parse(source), {}, []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            functions.setdefault(node.name, []).append(node)

    def problem(handler) -> str:
        if isinstance(handler, ast.Constant):
            return ""
        if isinstance(handler, ast.IfExp):
            return problem(handler.body) or problem(handler.orelse)
        if isinstance(handler, ast.Lambda):
            body = handler.body
            return problem(body.func) if isinstance(body, ast.Call) else problem(body)
        name = getattr(handler, "attr", getattr(handler, "id", ""))
        if isinstance(handler, ast.Call):
            return problem(handler.func)
        if name in RETURNS_NOTHING:
            return ""
        found = functions.get(name)
        if found is None:
            return f"unknown: {ast.unparse(handler)}" if not isinstance(handler, ast.Name) else ""   # (a parameter)
        # Two functions of one name: the innermost one that is handed over returns nothing if any of them does.
        return "" if any(not _returned(f) for f in found) else f"{name}: {_returned(found[0])}"
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr.endswith(VOID_BLOCKS):
            handlers = node.args if node.func.attr.startswith("runAnimationGroup") else node.args[-1:]
            wrong += [f"line {node.lineno}: {why}" for why in map(problem, handlers) if why]
    return wrong


def test_no_block_that_returns_nothing_is_given_one_that_returns_something():
    root = Path(__file__).parents[1] / "mint"
    found = {str(p.relative_to(root)): wrong for p in sorted(root.rglob("*.py")) if (wrong := _wrong(p.read_text()))}
    assert found == {}, "PyObjC raises on the caller's side and what the block was given leaks"


def test_the_scan_sees_the_mistakes_that_were_made():
    assert _wrong("def on(e):\n  return e\nN.addGlobalMonitorForEventsMatchingMask_handler_(1, on)")
    assert _wrong("s.requestAccessForEntityType_completionHandler_(0, lambda ok, e: (r.update(ok=ok), d.set()))")
    assert _wrong("N.runAnimationGroup_completionHandler_(lambda c: (c.setDuration_(1), fn()), None)")
    assert not _wrong("def on(e):\n  seen()\nN.addGlobalMonitorForEventsMatchingMask_handler_(1, on)")


def test_the_clipboard_watch(monkeypatch):
    from mint.tools import clipboard
    event = object()
    assert clipboard._on_input(event) is None
    assert clipboard._on_own_input(event) is event          # a local monitor hands the key on
