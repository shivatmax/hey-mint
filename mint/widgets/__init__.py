# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The notch's widgets: one folder here for each. README.md in this folder is the guide for making one.

A folder's __init__.py ends with `WIDGET = Battery()`. Nothing has to be registered: a folder that is there is a widget, and
its code is only loaded when it is on a board or the gallery opens. A widget that can't be loaded is left out and logged;
it never takes the notch down with it. Every Mint app that is installed has a widget too (`app:<id>`, _apps.py).
"""

from __future__ import annotations

import importlib
import logging
import pkgutil
import re

from mint.widgets.kit import Size, Widget

log = logging.getLogger("mint.widgets")

GROUPS = ("Everyday", "Mac", "Work", "Mint apps")
_ID = re.compile(r"[a-z][a-z0-9_]{1,31}")
_found: dict[str, Widget | None] = {}


def ids() -> list[str]:
    """The widgets that come with Mint. (Only looks at the folders' names.)"""
    return sorted(m.name for m in pkgutil.iter_modules(__path__) if m.ispkg and _ID.fullmatch(m.name))


def get(ident: str) -> Widget | None:
    """The widget with this id, or None when there is none (any more)."""
    if not isinstance(ident, str):
        return None
    if ident.startswith("app:"):
        from mint.widgets import _apps
        return _apps.get(ident[4:])
    if ident in _found:
        return _found[ident]
    widget = None
    if _ID.fullmatch(ident):
        try:
            widget = importlib.import_module(f"{__name__}.{ident}").WIDGET
            problem = wrong(widget, ident)
            if problem:
                log.warning("the widget %s is left out: %s", ident, problem)
                widget = None
        except ModuleNotFoundError as error:
            if error.name != f"{__name__}.{ident}":
                log.warning("the widget %s can't be loaded", ident, exc_info=True)
        except Exception:
            log.warning("the widget %s can't be loaded", ident, exc_info=True)
    _found[ident] = widget
    return widget


def wrong(widget, ident: str) -> str:
    """What is wrong with how a widget describes itself ("" = nothing)."""
    if not isinstance(widget, Widget):
        return "WIDGET isn't a Widget"
    if widget.id != ident:
        return f"its id is “{widget.id}”, its folder “{ident}”"
    if not widget.title or not widget.about:
        return "it needs a title and a line about it"
    if widget.group not in GROUPS:
        return f"group is one of {', '.join(GROUPS)}"
    if not widget.sizes:
        return "it has no sizes"
    try:
        [Size.of(size) for size in widget.sizes]
    except ValueError as error:
        return str(error)
    keys = [option.key for option in widget.options]
    return "two options have the same key" if len(keys) != len(set(keys)) else ""


def every() -> list[Widget]:
    """All of them, for the gallery: those that make sense on this Mac, grouped."""
    from mint.widgets import _apps
    out = []
    for widget in [get(ident) for ident in ids()] + _apps.every():
        try:
            if widget is not None and widget.available():
                out.append(widget)
        except Exception:
            log.warning("the widget %s: available() failed", widget.id, exc_info=True)
    return sorted(out, key=lambda w: (GROUPS.index(w.group), w.title.lower()))
