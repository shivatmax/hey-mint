# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The "Add a connector" popup: type an app's name or paste its MCP link, see what Mint found, press Connect.

    open(text="", link=False, after=None)   main thread or any thread. `text`: what the user typed or said
                                            ("Zepto", "connect to the Zepto MCP", a link) - Mint starts looking
                                            at once. `link`: the "Add by link" form (a name and a server link,
                                            like a custom connector in Claude or ChatGPT). `after()` runs on the
                                            main thread when something was connected or removed (Settings redraws).

One window, a few steps, all in plain words:
    ask         a box ("Zepto, Notion, or a link…") and Find
    looking     what Mint is doing now (the registry, the web search, checking the server answers)
    found       the app, who runs the server, how signing in works, any box to paste a key into; Connect
    connecting  "sign in in your browser and press Allow"
    done        connected: how many things it can do, and something to try
    failed      why, in plain words; Try again / Add by link

Nothing is saved and nothing signs in until Connect (connector_finder.connect). Keys typed here go straight into
the vault (vault.py) - never through the chat or the voice model.
"""

from __future__ import annotations

import logging
import threading
import urllib.parse

import AppKit
import objc
from PyObjCTools import AppHelper

from mint.ui import spaces

log = logging.getLogger("mint.ui.connector_popup")

W = 520
PAD = 24
LABELS = {"token": "API key or token", "client_id": "Client ID", "client_secret": "Client secret (if it has one)",
          "account": "Your account's address part"}
SECRET = {"token", "client_secret"}


class _ConnectorPopupTarget(AppKit.NSObject):
    def initWithOwner_(self, owner):
        self = objc.super(_ConnectorPopupTarget, self).init()
        if self is None:
            return None
        self.owner = owner
        return self

    def clicked_(self, sender):
        self.owner._clicked(sender)

    def controlTextDidChange_(self, note):
        self.owner._typed(note.object())

    def windowWillClose_(self, note):
        self.owner._closed()


class _ConnectorPopupFlipped(AppKit.NSView):
    def isFlipped(self):
        return True


class Popup:
    def __init__(self) -> None:
        self.window = None
        self.target = None
        self.state = "ask"
        self.link_mode = False
        self.text = ""
        self.link_name = ""
        self.link_url = ""
        self.plan: dict | None = None
        self.status = ""
        self.error = ""
        self.result = ""
        self.values: dict[str, str] = {}
        self.gen = 0                     # moves on at every new search / close: a stale worker's answer is dropped
        self.after = None
        self._handlers: dict[int, object] = {}
        self._fields: dict[str, object] = {}

    # --- opening -------------------------------------------------------------------------------------------

    def open(self, text: str = "", link: bool = False, after=None) -> None:
        if after is not None:
            self.after = after
        if self.window is not None and (self.state == "connecting" or self.state == "looking" and not text):
            self._front()                # a sign-in under way finishes first (no second sign-in on top of it)
            return
        self.link_mode = bool(link)
        self.text = text.strip()
        self.plan, self.error, self.result, self.values = None, "", "", {}
        self.state = "ask"
        self._show()
        if self.text and not link:
            self.find(self.text)

    def _show(self) -> None:
        if self.window is None:
            self.target = _ConnectorPopupTarget.alloc().initWithOwner_(self)
            style = (AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable
                     | AppKit.NSWindowStyleMaskFullSizeContentView)
            window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
                AppKit.NSMakeRect(0, 0, W, 300), style, AppKit.NSBackingStoreBuffered, False)
            window.setTitle_("Add a connector")
            window.setTitleVisibility_(AppKit.NSWindowTitleHidden)
            window.setTitlebarAppearsTransparent_(True)
            window.setReleasedWhenClosed_(False)
            window.setDelegate_(self.target)
            window.setLevel_(AppKit.NSFloatingWindowLevel)
            spaces.dialog(window)
            self.window = window
            self._draw()
            window.center()
        else:
            self._draw()
        self._front()

    def _front(self) -> None:
        AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        self.window.makeKeyAndOrderFront_(None)

    def _clear_secrets(self) -> None:
        """Keys typed in the boxes never outlive the step they were typed for."""
        self.values = {}
        for key, field in list(self._fields.items()):
            if not key.startswith("_"):
                try:
                    field.setStringValue_("")
                except Exception:
                    log.debug("clear field", exc_info=True)

    def _closed(self) -> None:
        self._clear_secrets()
        self.gen += 1
        self.window = None
        if self.state != "connecting":       # a sign-in under way finishes on its own (and says so)
            self.state = "ask"

    def close(self) -> None:
        if self.window is not None:
            self.window.close()

    # --- the work (worker threads) -------------------------------------------------------------------------

    def find(self, text: str) -> None:
        from mint.tools import connector_finder
        text = " ".join(text.split())
        if not text:
            return
        self.gen += 1
        gen = self.gen
        self.text, self.plan, self.error, self.values = text, None, "", {}
        self.state, self.status = "looking", "Looking…"
        self._draw()

        def say(words: str) -> None:
            AppHelper.callAfter(self._say, gen, words)

        def run() -> None:
            try:
                plan = connector_finder.find(text, say=say)
            except Exception as error:
                log.exception("connector finder")
                plan = {"error": f"something went wrong ({error})"}
            AppHelper.callAfter(self._found, gen, plan)
        threading.Thread(target=run, name="connector-find", daemon=True).start()

    def check_link(self) -> None:
        from mint.tools import connector_finder
        name, url = self.link_name.strip(), self.link_url.strip()
        problem = connector_finder.link_ok(url)
        if problem:
            self.error = problem[:1].upper() + problem[1:] + "."
            self._draw()
            return
        self.gen += 1
        gen = self.gen
        self.plan, self.error, self.values = None, "", {}
        self.state, self.status = "looking", "Checking the link…"
        self._draw()

        def run() -> None:
            try:
                plan = connector_finder.from_url(url, name, say=lambda w: AppHelper.callAfter(self._say, gen, w))
            except Exception as error:
                log.exception("connector link")
                plan = {"error": f"something went wrong ({error})"}
            AppHelper.callAfter(self._found, gen, plan)
        threading.Thread(target=run, name="connector-link", daemon=True).start()

    def connect(self) -> None:
        from mint.tools import connector_finder
        plan = dict(self.plan or {})
        if not plan or plan.get("error"):
            return
        values = {k: str(f.stringValue() or "") for k, f in self._fields.items()}
        self.values = values
        if plan.get("kind") == "ready" and plan.get("status") == "setup" and not any(values.values()):
            self._ready_setup(plan)
            return
        gen = self.gen
        self.state = "connecting"
        self.status = ("Opening your browser - sign in there and press Allow"
                       if plan.get("kind") in ("oauth", "own_client", "ready") else "Connecting…")
        self._draw()

        def run() -> None:
            try:
                ok, words = connector_finder.connect(plan, values,
                                                     say=lambda w: AppHelper.callAfter(self._say, gen, w))
            except Exception as error:
                log.exception("connector connect")
                ok, words = False, str(error)
            AppHelper.callAfter(self._connected, gen, plan, ok, words)
        threading.Thread(target=run, name="connector-connect", daemon=True).start()

    def _ready_setup(self, plan: dict) -> None:
        """One of Mint's own connectors that needs a one-time setup (Google, Slack, GitHub): its steps and form."""
        from mint.tools import hub
        from mint.ui import hub_setup
        s = hub.get(plan["id"])
        if s is None:
            return
        text, _what = hub.to_copy(s)
        if text:
            hub_setup._copy(text)
        if s.setup_url:
            from mint.tools.connectors import open_url
            open_url(s.setup_url)
        self.close()
        hub_setup.show(s, after=lambda _t: self._changed())

    # --- answers (main thread) -----------------------------------------------------------------------------

    def _say(self, gen: int, words: str) -> None:
        if gen != self.gen or self.window is None:
            return
        self.status = words
        label = self._fields.get("_status")
        if label is not None:
            label.setStringValue_(words)

    def _found(self, gen: int, plan: dict) -> None:
        if gen != self.gen:
            return
        self.plan = plan
        if plan.get("error"):
            self.state, self.error = "failed", _sentence(plan["error"])
        else:
            self.state, self.error = "found", ""
        if self.window is not None:
            self._draw()

    def _connected(self, gen: int, plan: dict, ok: bool, words: str) -> None:
        self._changed()
        if gen != self.gen or self.window is None:
            # The window was closed, or moved on to another search: say the outcome, never paint it over that.
            if gen == self.gen:
                self.state = "ask"
            try:
                from mint.app.pending_work import report
                from mint.tools import hub
                hub._tell(report(f"{plan.get('name')} needs its one-time setup first: Settings ▸ Connectors ▸ "
                                 f"{plan.get('name')} ▸ Set up." if words == "needs_setup" else
                                 f"{plan.get('name')}: {words}", ok and words != "needs_setup"))
            except Exception:
                pass
            return
        if words == "needs_setup":
            self._ready_setup(plan)
            return
        if ok:
            self._clear_secrets()
            self.state, self.result = "done", _sentence(words)
        else:
            self.state, self.error = "failed", _sentence(words)
        self._draw()

    def _changed(self) -> None:
        if self.after is not None:
            try:
                self.after()
            except Exception:
                log.debug("after", exc_info=True)

    # --- controls ------------------------------------------------------------------------------------------

    def _clicked(self, sender) -> None:
        handler = self._handlers.get(objc.pyobjc_id(sender))
        if handler is not None:
            handler()

    def _typed(self, field) -> None:
        key = next((k for k, f in self._fields.items() if f is field), "")
        value = str(field.stringValue() or "")
        if key == "_ask":
            self.text = value
        elif key == "_name":
            self.link_name = value
        elif key == "_url":
            self.link_url = value
        elif key:
            self.values[key] = value

    def _button(self, view, title: str, x: float, y: float, w: float, handler, primary: bool = False,
                enabled: bool = True):
        from mint.ui import settings_art
        button = settings_art.push_button(title, AppKit.NSMakeRect(x, y, w, 30))
        if primary:
            from mint.ui.settings import _prominent
            _prominent(button)
            button.setKeyEquivalent_("\r")
        button.setTarget_(self.target)
        button.setAction_("clicked:")
        button.setEnabled_(enabled)
        self._handlers[objc.pyobjc_id(button)] = handler
        view.addSubview_(button)
        return button

    def _label(self, view, text: str, x: float, y: float, w: float, size: float = 13, bold: bool = False,
               alpha: float = 1.0, color=None) -> float:
        """A wrapping label; -> its height."""
        from mint.ui.settings import _text_height
        h = max(18.0, _text_height(text, size, w) + (2 if bold else 0))
        field = AppKit.NSTextField.labelWithString_(text)
        field.setFrame_(AppKit.NSMakeRect(x, y, w, h))
        field.setFont_(AppKit.NSFont.systemFontOfSize_weight_(size, AppKit.NSFontWeightSemibold) if bold
                       else AppKit.NSFont.systemFontOfSize_(size))
        field.setTextColor_(color or AppKit.NSColor.labelColor().colorWithAlphaComponent_(alpha))
        field.setMaximumNumberOfLines_(0)
        field.setLineBreakMode_(AppKit.NSLineBreakByWordWrapping)
        field.setSelectable_(True)
        view.addSubview_(field)
        return h

    def _field(self, view, key: str, x: float, y: float, w: float, placeholder: str, value: str = "",
               secret: bool = False):
        cls = AppKit.NSSecureTextField if secret else AppKit.NSTextField
        field = cls.alloc().initWithFrame_(AppKit.NSMakeRect(x, y, w, 26))
        field.setStringValue_(value)
        field.setPlaceholderString_(placeholder)
        field.setBezelStyle_(AppKit.NSTextFieldRoundedBezel)
        field.cell().setUsesSingleLineMode_(True)
        field.cell().setScrollable_(True)
        field.setDelegate_(self.target)
        view.addSubview_(field)
        self._fields[key] = field
        return field

    def _spinner(self, view, x: float, y: float) -> None:
        spin = AppKit.NSProgressIndicator.alloc().initWithFrame_(AppKit.NSMakeRect(x, y, 16, 16))
        spin.setStyle_(AppKit.NSProgressIndicatorStyleSpinning)
        spin.setControlSize_(AppKit.NSControlSizeSmall)
        spin.startAnimation_(None)
        view.addSubview_(spin)

    def _icon(self, view, x: float, y: float, size: float = 44) -> None:
        from mint.ui import brands
        plan = self.plan or {}
        kind = plan.get("slug") or ""
        if not kind or not (brands.logo_file(kind) or brands.app_path(kind)):
            symbol = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(
                "puzzlepiece.extension.fill" if not plan.get("name") else "bolt.horizontal.circle.fill", None)
            tile = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(x, y, size, size))
            tile.setWantsLayer_(True)
            tile.layer().setCornerRadius_(size * 0.24)
            tile.layer().setBackgroundColor_(AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(
                0.1, 0.72, 0.5, 1.0).CGColor())
            view.addSubview_(tile)
            letter = (plan.get("name") or "")[:1].upper()
            if letter:
                label = AppKit.NSTextField.labelWithString_(letter)
                label.setFont_(AppKit.NSFont.systemFontOfSize_weight_(size * 0.5, AppKit.NSFontWeightBold))
                label.setTextColor_(AppKit.NSColor.whiteColor())
                label.setAlignment_(AppKit.NSTextAlignmentCenter)
                label.setFrame_(AppKit.NSMakeRect(0, size * 0.18, size, size * 0.64))
                tile.addSubview_(label)
            elif symbol is not None:
                config = AppKit.NSImageSymbolConfiguration.configurationWithPointSize_weight_(
                    size * 0.48, AppKit.NSFontWeightSemibold)
                image = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, size, size))
                image.setImage_(symbol.imageWithSymbolConfiguration_(config))
                image.setContentTintColor_(AppKit.NSColor.whiteColor())
                tile.addSubview_(image)
            return
        brands.icon_tile(view, x, y, kind, size)

    # --- drawing -------------------------------------------------------------------------------------------

    def _draw(self) -> None:
        if self.window is None:
            return
        self._handlers.clear()
        self._fields = {}
        doc = _ConnectorPopupFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, 600))
        inner = W - 2 * PAD
        y = 40.0                                         # under the transparent title bar
        plan = self.plan or {}
        grey = AppKit.NSColor.secondaryLabelColor()

        # Header: icon, title, one line under it.
        self._icon(doc, PAD, y)
        if self.state in ("found", "connecting", "done") and plan.get("name"):
            title = plan["name"] if self.state != "done" else f"{plan['name']} is connected"
            sub = self._who(plan)
        elif self.state == "failed" and plan.get("name"):
            title = f"Couldn't connect {plan['name']}" if plan.get("kind") else f"No connector found for {plan['name']}"
            sub = self._who(plan) if plan.get("kind") else f"You typed: “{self.text}”" if self.text else ""
        elif self.link_mode:
            title, sub = "Add a connector by link", "Like a custom connector in Claude or ChatGPT: its name and its MCP server link."
        else:
            title, sub = "Add a connector", "Type an app (for example Zepto, Notion, Swiggy) or paste an MCP link. Mint finds the official one and sets it up."
        tx = PAD + 56
        h1 = self._label(doc, title, tx, y + 1, inner - 56, size=17, bold=True)
        h2 = self._label(doc, sub, tx, y + h1 + 3, inner - 56, size=12, color=grey)
        y += max(48.0, h1 + h2 + 8) + 16

        if self.state == "ask" or (self.state == "failed" and not plan.get("name") and not self.link_mode):
            y = self._draw_ask(doc, y, inner)
        elif self.state == "looking":
            self._spinner(doc, PAD, y + 1)
            label = AppKit.NSTextField.labelWithString_(self.status or "Looking…")
            label.setFrame_(AppKit.NSMakeRect(PAD + 26, y, inner - 26, 18))
            label.setTextColor_(grey)
            doc.addSubview_(label)
            self._fields["_status"] = label
            y += 30
            y += self._label(doc, "This takes a few seconds: Mint checks its own list and the official MCP "
                                  "Registry, searches the web, then makes sure the server really answers.",
                             PAD, y, inner, size=11, color=AppKit.NSColor.tertiaryLabelColor()) + 16
            self._button(doc, "Cancel", W - PAD - 96, y, 96, self._cancel)
            y += 46
        elif self.state == "found":
            y = self._draw_found(doc, y, inner, plan)
        elif self.state == "connecting":
            self._spinner(doc, PAD, y + 1)
            label = AppKit.NSTextField.labelWithString_(self.status)
            label.setFrame_(AppKit.NSMakeRect(PAD + 26, y, inner - 26, 18))
            label.setTextColor_(grey)
            doc.addSubview_(label)
            self._fields["_status"] = label
            y += 30
            if plan.get("kind") in ("oauth", "own_client", "ready"):
                y += self._label(doc, "Your browser opened the app's own sign-in page. Sign in there (with your "
                                      "phone number, email or the usual way) and allow access - then come back. "
                                      "Mint never sees your password.", PAD, y, inner, size=12, color=grey) + 16
            self._button(doc, "Close", W - PAD - 96, y, 96, self.close)
            y += 46
        elif self.state == "done":
            y += self._label(doc, "✓ " + self.result, PAD, y, inner, size=13,
                             color=AppKit.NSColor.systemGreenColor()) + 12
            tries = self._examples(plan)
            if tries:
                y += self._label(doc, "Try asking: " + "  ·  ".join(f"“{t}”" for t in tries), PAD, y, inner,
                                 size=12, color=grey) + 12
            y += self._label(doc, "Reading happens on its own. Anything that changes, orders, sends or deletes "
                                  "only happens when you ask for exactly that.", PAD, y, inner, size=11,
                             color=AppKit.NSColor.tertiaryLabelColor()) + 16
            self._button(doc, "Add another", W - PAD - 96 - 8 - 120, y, 120, lambda: self.open(after=self.after))
            self._button(doc, "Done", W - PAD - 96, y, 96, self.close, primary=True)
            y += 46
        elif self.state == "failed":
            y = self._draw_failed(doc, y, inner, plan)

        height = y + 8
        doc.setFrame_(AppKit.NSMakeRect(0, 0, W, height))
        frame = self.window.frame()
        top = frame.origin.y + frame.size.height
        self.window.setContentView_(doc)
        new = self.window.frameRectForContentRect_(AppKit.NSMakeRect(0, 0, W, height))
        self.window.setFrame_display_animate_(AppKit.NSMakeRect(frame.origin.x, top - new.size.height, W,
                                                                new.size.height), True, False)
        first = self._fields.get("_ask") or self._fields.get("_name") or next(
            (f for k, f in self._fields.items() if not k.startswith("_")), None)
        if first is not None:
            self.window.makeFirstResponder_(first)

    def _draw_ask(self, doc, y: float, inner: float) -> float:
        if self.error:
            y += self._label(doc, self.error, PAD, y, inner, size=12, color=AppKit.NSColor.systemOrangeColor()) + 10
        if self.link_mode:
            self._label(doc, "Name", PAD, y, inner, size=12, bold=True)
            self._field(doc, "_name", PAD, y + 20, inner, "For example Zepto (optional)", self.link_name)
            y += 56
            self._label(doc, "MCP server link", PAD, y, inner, size=12, bold=True)
            self._field(doc, "_url", PAD, y + 20, inner, "https://mcp.example.com/mcp", self.link_url)
            y += 60
            y += self._label(doc, "Only add servers you trust: the server sees what Mint asks it. Mint checks the "
                                  "link answers and shows how it signs in before anything is saved.", PAD, y, inner,
                             size=11, color=AppKit.NSColor.tertiaryLabelColor()) + 16
            self._button(doc, "Find by name instead", PAD, y, 170, lambda: self.open(after=self.after))
            self._button(doc, "Cancel", W - PAD - 96 - 8 - 96, y, 96, self.close)
            self._button(doc, "Check", W - PAD - 96, y, 96, self.check_link, primary=True)
            return y + 46
        self._field(doc, "_ask", PAD, y, inner, "Zepto, Notion, “connect my Swiggy”, or https://…/mcp", self.text)
        y += 42
        self._button(doc, "Add by link", PAD, y, 120, lambda: self.open(link=True, after=self.after))
        self._button(doc, "Cancel", W - PAD - 96 - 8 - 96, y, 96, self.close)
        self._button(doc, "Find", W - PAD - 96, y, 96, lambda: self.find(self.text), primary=True)
        return y + 46

    def _who(self, plan: dict) -> str:
        host = urllib.parse.urlsplit(plan.get("server") or "").hostname or plan.get("site") or ""
        if plan.get("kind") == "ready":
            return f"Mint's ready connector · {host}" if host else "Mint's ready connector"
        if plan.get("source") == "link":
            return f"The link you added · {host}"
        return (f"Official {plan.get('name')} connector · {host}" if plan.get("official") else
                f"Connector at {host}")

    def _draw_found(self, doc, y: float, inner: float, plan: dict) -> float:
        grey = AppKit.NSColor.secondaryLabelColor()
        if plan.get("what"):
            y += self._label(doc, plan["what"], PAD, y, inner, size=13) + 10
        facts = []
        if plan.get("kind") == "ready" and plan.get("status") in ("connected", "failing"):
            facts.append(("checkmark.circle.fill", AppKit.NSColor.systemGreenColor(), "Already connected. Connect "
                          "again checks it (and signs in again if needed)."))
        if plan.get("official") or plan.get("kind") == "ready":
            facts.append(("checkmark.seal.fill", AppKit.NSColor.systemGreenColor(),
                          f"Run by {plan.get('name')} itself ({plan.get('site') or 'its own site'})."))
        elif plan.get("source") == "link":
            facts.append(("link", AppKit.NSColor.systemBlueColor(), f"You added this link. Mint checked that "
                          f"{plan.get('site')} answers like an MCP server."))
        else:
            facts.append(("exclamationmark.triangle.fill", AppKit.NSColor.systemOrangeColor(),
                          f"Not run by {plan.get('name')} itself - this server is at {plan.get('site')}. Connect "
                          "only if you trust it."))
        facts.append(("person.badge.key.fill", AppKit.NSColor.systemBlueColor(), plan.get("how") or ""))
        if plan.get("source") and plan.get("source") != "link":
            facts.append(("magnifyingglass", grey, f"Found through {plan['source']}."))
        for symbol, tint, words in facts:
            if not words:
                continue
            image = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(symbol, None)
            if image is not None:
                view = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(PAD, y, 16, 16))
                view.setImage_(image)
                view.setContentTintColor_(tint)
                doc.addSubview_(view)
            y += self._label(doc, words, PAD + 24, y, inner - 24, size=12, color=grey) + 8
        steps = plan.get("setup") or []
        if steps and plan.get("kind") != "ready":
            y += 4
            y += self._label(doc, "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1)), PAD, y, inner,
                             size=12) + 8
            if plan.get("setup_url"):
                self._button(doc, "Open the page", PAD, y, 140, lambda: self._open(plan["setup_url"]))
                y += 40
        for key in list(plan.get("fields") or []) + list(plan.get("optional") or []):
            if plan.get("kind") == "ready":
                break
            self._label(doc, LABELS.get(key, key.replace("_", " ").capitalize()), PAD, y, inner, size=12, bold=True)
            self._field(doc, key, PAD, y + 20, inner, "paste here", self.values.get(key, ""), secret=key in SECRET)
            y += 58
        y += 8
        connect = ("Connect again" if plan.get("status") in ("connected", "failing") else
                   "Set up" if plan.get("status") == "setup" else
                   "Connect anyway" if not plan.get("official") and plan.get("source") not in ("link",) and
                   plan.get("kind") != "ready" else "Connect")
        back = "Back"
        self._button(doc, back, PAD, y, 80, self._back)
        self._button(doc, "Cancel", W - PAD - 130 - 8 - 96, y, 96, self.close)
        self._button(doc, connect, W - PAD - 130, y, 130, self.connect, primary=True)
        return y + 46

    def _draw_failed(self, doc, y: float, inner: float, plan: dict) -> float:
        y += self._label(doc, self.error or "That didn't work.", PAD, y, inner, size=13,
                         color=AppKit.NSColor.systemOrangeColor()) + 12
        y += self._label(doc, "Have the server's link (from the app's website or its GitHub)? Add by link "
                              "connects any MCP server.", PAD, y, inner, size=11,
                         color=AppKit.NSColor.tertiaryLabelColor()) + 16
        self._button(doc, "Add by link", PAD, y, 120,
                     lambda: self._to_link(plan))
        self._button(doc, "Close", W - PAD - 110 - 8 - 96, y, 96, self.close)
        self._button(doc, "Try again", W - PAD - 110, y, 110, self._again, primary=True)
        return y + 46

    def _examples(self, plan: dict) -> list[str]:
        if plan.get("examples"):
            return list(plan["examples"])[:2]
        return [f"what can you do with {plan.get('name') or 'it'}?"]

    def _back(self) -> None:
        self._clear_secrets()
        self.state, self.plan, self.error = "ask", None, ""
        self._draw()

    def _again(self) -> None:
        plan = self.plan or {}
        if self.link_mode or plan.get("source") == "link":
            self.state, self.error, self.plan = "ask", "", None
            self.link_mode = True
            self._draw()
        elif self.state == "failed" and plan.get("kind") and plan.get("id"):
            self.state = "found"
            self._draw()
        else:
            self.find(self.text) if self.text else self._back()

    def _to_link(self, plan: dict) -> None:
        self.link_name = self.link_name or (plan.get("name") or "")
        self.open(link=True, after=self.after)

    def _cancel(self) -> None:
        self._clear_secrets()
        self.gen += 1
        self.state = "ask"
        self._draw()

    def _open(self, url: str) -> None:
        from mint.tools.connectors import open_url
        open_url(url)


def _sentence(words: str) -> str:
    words = " ".join(str(words or "").split())
    if not words:
        return ""
    words = words[:1].upper() + words[1:]
    return words if words.endswith((".", "!", "?", ")")) else words + "."


_popup: Popup | None = None


def popup() -> Popup:
    global _popup
    if _popup is None:
        _popup = Popup()
    return _popup


def open(text: str = "", link: bool = False, after=None) -> bool:     # noqa: A001 - the module's verb
    """From anywhere: the popup on the main thread. False when the window couldn't be opened (known at once on the
    main thread; from another thread the answer is waited for a few seconds, and "asked" counts as True after that)."""
    done = threading.Event()
    result = {"ok": False}

    def show() -> None:
        try:
            popup().open(text, link=link, after=after)
            result["ok"] = True
        except Exception:
            log.exception("connector popup")
        finally:
            done.set()
    if threading.current_thread() is threading.main_thread():
        show()
        return result["ok"]
    AppHelper.callAfter(show)
    return result["ok"] if done.wait(3.0) else True
