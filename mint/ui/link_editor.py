# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Makes or changes one quick link (mint/widgets/links), over "Customize your notch".

    ┌ (how it will look)                       ┐
    │ Opens    [A link ▾]  [example.com      ] │      what
    │ In       [Google Chrome ▾]  [Work ▾]     │      where: a browser, one of its accounts, a private window, another app
    │ Shows    (Always|Hours|One day|A while)  │      when
    │          [09:00] to [12:00]  M T W T F S S
    │ Looks    [name]  [picture ▾]  [colour ▾] │
    │ Shows now, until 12:00.                  │
    │ [Try it]                [Cancel]  [Add]  │
    └──────────────────────────────────────────┘

LinkEditor(over, link or None, done, closed, pictures). done(link) with the finished one; closed() always, after it is gone. What a browser's
accounts or an app's menus are is asked on a thread of its own, once they are wanted. DayLine is the line of the day in the options.
"""

from __future__ import annotations

import copy
import datetime as dt
import logging
import threading

import AppKit
import objc
from PyObjCTools import AppHelper

from mint.core import prefs
from mint.tools import quick_open
from mint.ui import gfx, look
from mint.ui.card_view import MintCardView, draw_face
from mint.ui.studio_ask import MintAskBox, MintAskShade
from mint.ui.when_rows import WhenRows
from mint.widgets import kit
from mint.widgets import links as widget
from mint.widgets.links import faces, spots

log = logging.getLogger("mint.ui.link_editor")

W, LEFT, ROW = 520.0, 84.0, 34.0
KINDS = (("link", "A link"), ("app", "An app"), ("file", "A file or folder"), ("ask", "Ask {}"), ("shortcut", "A shortcut"))
SYMBOLS = (("video.fill", "Camera"), ("phone.fill", "Phone"), ("envelope.fill", "Letter"), ("bubble.left.fill", "Message"), ("calendar", "Calendar"),
           ("doc.text.fill", "Page"), ("folder.fill", "Folder"), ("tablecells.fill", "Table"), ("chart.bar.fill", "Chart"), ("checklist", "List"),
           ("hammer.fill", "Tools"), ("terminal.fill", "Terminal"), ("paintbrush.fill", "Brush"), ("book.fill", "Book"), ("graduationcap.fill", "School"),
           ("music.note", "Music"), ("play.fill", "Play"), ("gamecontroller.fill", "Games"), ("cart.fill", "Shopping"), ("creditcard.fill", "Card"),
           ("house.fill", "House"), ("heart.fill", "Heart"), ("star.fill", "Star"), ("bolt.fill", "Bolt"))
EMOJI = ("☕️", "🎯", "🚀", "🧠", "💼", "🎧", "🏋️", "🍽️", "📚", "🌿")
COLOURS = (("blue", "Blue"), ("green", "Green"), ("teal", "Teal"), ("mint", "Mint"), ("purple", "Purple"), ("indigo", "Indigo"), ("pink", "Pink"),
           ("red", "Red"), ("orange", "Orange"), ("amber", "Yellow"), ("grey", "Grey"))
OPENS = ("kind", "what", "in", "account", "nth", "private", "menu")     # what of a link decides what opens
LAUNCH = " started"                     # (a browser that is started to be asked, beside one that is only looked at)
_mint_act = "mint-act"


def fresh(address: str = "") -> dict:
    return spots.clean({"kind": "link", "what": address})


def ready(one: dict) -> str:
    """What is still missing ("" = it can be saved)."""
    if len(one["what"]) >= spots.WORDS["what"]:         # (it was cut there, so it isn't what was typed any more)
        return "This is too long for a quick link."
    if one["kind"] == "link":
        url = quick_open.address(one["what"])
        if not url:
            return "That isn’t an address yet." if one["what"].strip() else "Type or paste the address."
        return "Only a website can open like that. Choose “The account in front”." if (one["account"] or one["private"]) and not url.lower().startswith("http") else ""
    if one["what"].strip():
        return ""
    return {"app": "Choose the app.", "file": "Choose the file or folder.", "ask": "Type what to ask.", "shortcut": "Choose the shortcut."}[one["kind"]]


BROWSERS = ("com.apple.Safari", "com.google.Chrome", "com.google.Chrome.beta", "com.google.Chrome.dev", "com.google.Chrome.canary", "com.brave.Browser",
            "com.microsoft.edgemac", "org.mozilla.firefox", "org.mozilla.firefoxdeveloperedition", "company.thebrowser.Browser", "company.thebrowser.dia",
            "com.vivaldi.Vivaldi", "com.operasoftware.Opera", "com.duckduckgo.macos.browser", "com.kagi.kagimacOS", "app.zen-browser.zen",
            "ai.perplexity.comet", "com.openai.atlas", "org.chromium.Chromium", "io.gitlab.librewolf-community", "org.torproject.torbrowser")


def browsers() -> list[str]:
    """The browsers on this Mac, the usual one first. (By name: macOS also counts terminals and the like. "Another app" has the rest.)"""
    usual = AppKit.NSWorkspace.sharedWorkspace().URLForApplicationToOpenURL_(AppKit.NSURL.URLWithString_("https://example.com"))
    bundle = AppKit.NSBundle.bundleWithURL_(usual) if usual is not None else None
    first = str(bundle.bundleIdentifier() or "") if bundle is not None else ""
    return ([first] if first else []) + [app for app in BROWSERS if app != first and kit.installed(app)]


def pasted(words: str | None = None) -> str:
    """The address on the clipboard, if there is nothing else on it: a new link begins with it."""
    if words is None:
        words = str(AppKit.NSPasteboard.generalPasteboard().stringForType_(AppKit.NSPasteboardTypeString) or "")
    words = words.strip()
    return words if len(words) < 2000 and words.lower().startswith(("https://", "http://")) and quick_open.address(words) else ""


class MintLinkAct(AppKit.NSObject):
    """A control's target, and a field's delegate: calls a function with the control."""

    def fire_(self, sender):
        try:
            self.fn(sender)
        except Exception:
            log.exception("quick link")

    def controlTextDidChange_(self, note):
        self.fire_(note.object())


class MintLinkShade(MintAskShade):
    """Esc closes the editor, also from a field."""

    def cancelOperation_(self, sender):
        if self.editor is not None:
            self.editor.end(False)


class LinkEditor(WhenRows):
    stays = True                                    # (when the window is asked for again: see Studio.show)

    def __init__(self, over, one: dict | None, done, closed, pictures: bool = True, when: dict | None = None) -> None:
        """when: the hours a new one begins with (None: always)."""
        self.wanted = pictures                      # may a website be asked for its picture?
        self.new, self.done, self.closed = one is None, done, closed
        self.one = copy.deepcopy(one) if one is not None else {**fresh(pasted()), **({"when": copy.deepcopy(when)} if when else {})}
        self.known: dict = {}                       # {browser: (accounts, why there are none)}
        self.asking: set = set()                    # what is being asked on a thread: a browser, "menus"
        self.said = ""                              # what a try answered
        self.gone = False
        self.controls: dict = {}                    # {what it is for: the control}, in the order of the Tab key
        self.fields: dict = {}
        self.pictures = self._kept()
        self.shade = MintLinkShade.alloc().initWithFrame_(over.bounds())
        self.shade.editor = self
        self.box = MintAskBox.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, 10))
        self.box.setAccessibilityElement_(True)
        self.box.setAccessibilityRole_(AppKit.NSAccessibilityGroupRole)
        self.box.setAccessibilityLabel_("Quick link")
        self.box.setAccessibilityModal_(True)
        self.shade.addSubview_(self.box)
        over.addSubview_(self.shade)
        self.draw()
        if self.one["in"] in quick_open.ACCOUNTS or self.one["kind"] == "app" and self.one["what"] in quick_open.ACCOUNTS:
            self.ask_accounts(False)

    # --- small pieces ----------------------------------------------------------------------------------------------------------

    def _on(self, control, fn):
        act = MintLinkAct.alloc().init()
        act.fn = fn
        control.setTarget_(act)
        control.setAction_("fire:")
        objc.setAssociatedObject(control, _mint_act, act, objc.OBJC_ASSOCIATION_RETAIN_NONATOMIC)
        return control

    def _put(self, key: str, control):
        self.box.addSubview_(control)
        self.controls[key] = control
        return control

    def _clear(self) -> None:
        """The controls go, and what they call: that holds this editor, so it would stay in memory for good."""
        for control in self.controls.values():
            if isinstance(control, AppKit.NSTextField):
                control.setDelegate_(None)
            control.setTarget_(None)
            control.setNextKeyView_(None)
            objc.setAssociatedObject(control, _mint_act, None, objc.OBJC_ASSOCIATION_RETAIN_NONATOMIC)
        for old in list(self.box.subviews()):
            old.removeFromSuperview()
        self.controls, self.fields = {}, {}

    def _focused(self) -> tuple[str, tuple | None]:
        """(which control has the keyboard, what is selected in it). ("", None): none of them."""
        window = self.shade.window()
        at = window.firstResponder() if window is not None else None
        for key, control in self.controls.items():
            if key in self.fields and (editor := control.currentEditor()) is not None:
                return key, tuple(editor.selectedRange())
            if at is not None and (at is control or isinstance(at, AppKit.NSView) and at.isDescendantOf_(control)):
                return key, None
        return "", None

    def _focus(self, key: str, chosen: tuple | None) -> None:
        window = self.shade.window()
        if window is None:
            return
        window.setAutorecalculatesKeyViewLoop_(False)               # the Tab key stays in the box
        order = list(self.controls.values())
        for one, following in zip(order, [*order[1:], order[0]], strict=True):
            one.setNextKeyView_(following)
        control = self.controls.get(key) or (self.controls["kind"] if key else None)        # (what had it isn't asked any more)
        if control is None or key not in self.fields and not control.canBecomeKeyView():
            return
        window.makeFirstResponder_(control)
        editor = control.currentEditor() if key in self.fields else None
        if editor is not None:
            most = len(str(control.stringValue()).encode("utf-16-le")) // 2
            at, long = chosen or (most, 0)
            editor.setSelectedRange_(AppKit.NSMakeRange(min(at, most), min(long, most - min(at, most))))

    def _label(self, words: str, x: float, y: float, w: float, h: float = 17, size: float = 12, bold: bool = False, dim: bool = False):
        label = AppKit.NSTextField.labelWithString_(words)
        label.setFont_(AppKit.NSFont.systemFontOfSize_weight_(size, AppKit.NSFontWeightSemibold if bold else AppKit.NSFontWeightRegular))
        label.setTextColor_(AppKit.NSColor.secondaryLabelColor() if dim else AppKit.NSColor.labelColor())
        label.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
        label.setFrame_(AppKit.NSMakeRect(x, y, w, h))
        self.box.addSubview_(label)
        return label

    def _field(self, key: str, x: float, y: float, w: float, words: str, example: str, name: str, changed):
        field = AppKit.NSTextField.textFieldWithString_(words)
        field.setBezelStyle_(AppKit.NSTextFieldRoundedBezel)
        field.setFrame_(AppKit.NSMakeRect(x, y, w, 26))
        field.setPlaceholderString_(example)
        field.setAccessibilityLabel_(name)
        field.cell().setScrollable_(True)
        act = MintLinkAct.alloc().init()
        act.fn = lambda f: changed(str(f.stringValue()))
        field.setDelegate_(act)
        objc.setAssociatedObject(field, _mint_act, act, objc.OBJC_ASSOCIATION_RETAIN_NONATOMIC)
        self.fields[key] = field
        return self._put(key, field)

    def _popup(self, key: str, x: float, y: float, w: float, rows, at: int, name: str, chosen):
        """rows: (title, image) or None for a line; chosen(n)."""
        popup = AppKit.NSPopUpButton.alloc().initWithFrame_pullsDown_(AppKit.NSMakeRect(x, y, w, 26), False)
        popup.menu().setAutoenablesItems_(False)
        for row in rows:
            if row is None:
                popup.menu().addItem_(AppKit.NSMenuItem.separatorItem())
                continue
            item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(row[0], None, "")
            if row[1] is not None:
                item.setImage_(row[1])
            popup.menu().addItem_(item)
        popup.selectItemAtIndex_(at)
        popup.cell().setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
        popup.setAccessibilityLabel_(name)
        self._on(popup, lambda c: chosen(c.indexOfSelectedItem()))
        return self._put(key, popup)

    def _button(self, name: str, title: str, x: float, y: float, w: float, fn, key: str = ""):
        button = self._on(AppKit.NSButton.buttonWithTitle_target_action_(title, None, None), lambda c: fn(c))
        button.setBezelStyle_(AppKit.NSBezelStyleRounded)
        button.setFrame_(AppKit.NSMakeRect(x, y, w, 28))
        button.cell().setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
        if key:
            button.setKeyEquivalent_(key)
        return self._put(name, button)

    def _icon(self, bundle: str):
        art = gfx.app_icon("bundle", bundle)
        if art is None:
            return None
        art = art.copy()
        art.setSize_(AppKit.NSMakeSize(16, 16))
        return art

    # --- the box -----------------------------------------------------------------------------------------------------------------

    def change(self, draw: bool = True, **new) -> None:
        self.one = spots.clean({**self.one, **new})
        self.said = ""
        if draw:
            AppHelper.callAfter(self.draw)          # (not in the middle of the control's own click)
        else:
            self.update()

    def draw(self) -> None:
        """Everything again: what is asked depends on what was chosen."""
        if self.gone:
            return
        if AppKit.NSRunLoop.currentRunLoop().currentMode() == AppKit.NSEventTrackingRunLoopMode:
            AppHelper.callLater(0.05, self.draw)    # (one of its menus is open: once that is closed)
            return
        window = self.shade.window()
        focus = self._focused() if self.controls else ("what", None)
        if window is not None and focus[0]:
            window.makeFirstResponder_(None)
        self._clear()
        self._label("New quick link" if self.new else "Quick link", 22, 18, 240, 20, 15, bold=True)
        self._label("It opens with one click in your notch.", 22, 41, 240, 17, dim=True)
        dark = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(W - 22 - 200, 14, 200, 82))
        dark.setWantsLayer_(True)
        dark.layer().setBackgroundColor_(AppKit.NSColor.blackColor().CGColor())
        dark.layer().setCornerRadius_(18)
        self.box.addSubview_(dark)
        self.preview = MintCardView.make(184, 66, "How it will look")
        self.preview.quiet = True
        self.preview.setFrameOrigin_(AppKit.NSMakePoint(8, 8))
        dark.addSubview_(self.preview)
        y = self._what(112.0)
        y = self._where(y)
        y = self._when(y + 6)
        y = self._looks(y + 6)
        self.status = self._label("", 22, y + 8, W - 44, dim=True)
        y += 38
        self.trial = self._button("try", "Try it", 18, y, 84, lambda _: self.try_it())
        self.ok = self._button("ok", "Add" if self.new else "Save", W - 18 - 96, y, 96, lambda _: self.end(True), "\r")
        self._button("no", "Cancel", W - 18 - 96 - 96, y, 92, lambda _: self.end(False), "\x1b")
        y += 46
        size = self.shade.bounds().size
        self.box.setFrame_(AppKit.NSMakeRect((size.width - W) / 2, max(8.0, (size.height - y) / 2), W, y))
        self.box.setNeedsDisplay_(True)
        self.update()
        self._focus(*focus)

    def update(self) -> None:
        """What changes with every letter: the picture, the line under it, the buttons."""
        if self.gone:
            return
        now, missing = dt.datetime.now(), ready(self.one)
        self.preview.show(widget.launch(self.one, now, self.pictures))
        self.fields["title"].setPlaceholderString_(widget.name_of({**self.one, "title": ""}))
        words = self.said or missing or spots.status_words(self.one, now, {}, widget.clock)
        self.status.setStringValue_(words)
        self.status.setToolTip_(words)
        self.status.setTextColor_(AppKit.NSColor.systemOrangeColor() if self.said and not self.said.endswith("…") else AppKit.NSColor.secondaryLabelColor())
        self.ok.setEnabled_(not missing)
        self.trial.setEnabled_(not missing and self.one["kind"] != "ask" and "try" not in self.asking)

    # --- what

    def _what(self, y: float) -> float:
        one, room = self.one, W - 22 - LEFT - 158
        self._label("Opens", 22, y + 5, 60, dim=True)
        kinds = [key for key, _ in KINDS]
        self._popup("kind", LEFT, y, 150, [(title.format(prefs.name()), None) for _, title in KINDS], kinds.index(one["kind"]), "What it opens",
                    lambda n: kinds[n] != one["kind"] and self.change(kind=kinds[n], what="", menu=[], account="", nth=0, private=False, **{"in": ""}))
        x = LEFT + 156
        if one["kind"] == "link":
            self._field("what", x, y, room, one["what"], "Paste or type an address", "The address", self.typed)
        elif one["kind"] == "ask":
            self._field("what", x, y, room, one["what"], "What does my day look like?", "What to ask", lambda v: self.change(False, what=v))
        else:
            words = {"app": kit.app_name, "file": lambda path: path.rstrip("/").rpartition("/")[2]}.get(one["kind"], str)(one["what"]) if one["what"] else "Choose"
            pick = self._button("what", words, x - 4, y - 1, room + 8, lambda c: self.choose(c))
            if one["kind"] == "app" and one["what"] and (art := self._icon(one["what"])) is not None:
                pick.setImage_(art)
                pick.setImagePosition_(AppKit.NSImageLeading)
            pick.setAccessibilityLabel_(f"{words}. Choose another")
        return y + ROW

    def typed(self, words: str) -> None:
        """(Its website isn't asked for its picture yet: only once the link is tried or added.)"""
        self.pictures = self._kept(words.strip())
        self.change(False, what=words.strip())

    def _kept(self, what: str | None = None) -> dict:
        return faces.kept([self.one if what is None else {**self.one, "what": what}]) if self.wanted else {}

    def look_for_picture(self) -> None:
        """The link was tried, so its website may be asked how it looks."""
        def got(path):
            self.pictures = self._kept()
            self.update()
        if self.wanted and faces.missing([self.one]):
            self._later("picture", lambda what=self.one["what"]: faces.fetch(what), got)

    def choose(self, sender) -> None:
        if self.one["kind"] == "app":
            self._panel(True, lambda path, bundle: self.change(what=bundle, menu=[], account="", nth=0, private=False) or self.ask_accounts(False))
        elif self.one["kind"] == "file":
            self._panel(False, lambda path, bundle: self.change(what=path))
        else:
            self._shortcuts(sender)

    def _panel(self, app: bool, done) -> None:
        panel = AppKit.NSOpenPanel.openPanel()
        panel.setPrompt_("Choose")
        if app:
            panel.setDirectoryURL_(AppKit.NSURL.fileURLWithPath_("/Applications"))
            panel.setAllowedFileTypes_(["app"])
        else:
            panel.setCanChooseDirectories_(True)

        def chosen(answer):
            url = panel.URL()
            if answer != AppKit.NSModalResponseOK or url is None or self.gone:
                return
            bundle = AppKit.NSBundle.bundleWithURL_(url) if app else None
            if not app:
                done(str(url.path()), "")
            elif bundle is not None and bundle.bundleIdentifier():
                done(str(url.path()), str(bundle.bundleIdentifier()))
        panel.beginSheetModalForWindow_completionHandler_(self.shade.window(), chosen)

    def _shortcuts(self, sender) -> None:
        def ask():
            from mint.tools import shortcuts
            return list(shortcuts.names(fresh=True))

        def show(names):
            if sender.window() is not None:
                self._menu([(name, lambda n=name: self.change(what=n)) for name in names or []]
                           or [("No shortcuts yet: make one in the Shortcuts app" if names is not None else "Your shortcuts can’t be read now", None)], sender)
        self._later("shortcuts", ask, show)

    def _menu(self, rows, sender) -> None:
        """rows: (title, fn), or (title, rows) for a menu in it."""
        self._built(rows).popUpMenuPositioningItem_atLocation_inView_(None, AppKit.NSMakePoint(0, sender.bounds().size.height + 4), sender)

    def _built(self, rows):
        menu = AppKit.NSMenu.alloc().initWithTitle_("")
        menu.setAutoenablesItems_(False)
        for title, what in rows:
            item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, None, "")
            if isinstance(what, list):
                item.setSubmenu_(self._built(what))
            elif what is None:
                item.setEnabled_(False)
            else:
                act = MintLinkAct.alloc().init()
                act.fn = lambda _, f=what: f()
                item.setTarget_(act)
                item.setAction_("fire:")
                item.setRepresentedObject_(act)
            menu.addItem_(item)
        return menu

    # --- where

    def _where(self, y: float) -> float:
        one = self.one
        if one["kind"] == "link":
            self._label("In", 22, y + 5, 60, dim=True)
            found = browsers()
            usual = found[0] if found else ""
            others = [app for app in dict.fromkeys([*found, *([one["in"]] if one["in"] else [])])]
            rows = [(f"Your usual browser ({kit.app_name(usual)})" if usual else "Your usual browser", None), None,
                    *((kit.app_name(app), self._icon(app)) for app in others), None, ("Another app", None)]

            def chosen(n):
                if n == len(rows) - 1:
                    AppHelper.callAfter(self.draw)  # (the menu says what is chosen, until another app is)
                    self._panel(True, lambda path, bundle: self.change(account="", nth=0, private=False, **{"in": bundle}))
                    return
                app = others[n - 2] if n >= 2 else ""
                self.change(account="", nth=0, private=False, **{"in": app})
                self.ask_accounts(False)
            wide = 196 if one["in"] in quick_open.ACCOUNTS else W - 22 - LEFT
            self._popup("in", LEFT, y, wide, rows, others.index(one["in"]) + 2 if one["in"] else 0, "Which browser or app", chosen)
            if one["in"] in quick_open.ACCOUNTS:
                self._account(one["in"], LEFT + 202, y, W - 22 - LEFT - 202)
            return y + ROW
        if one["kind"] == "file":
            self._label("With", 22, y + 5, 60, dim=True)
            rows = [("Its usual app", None), *([(kit.app_name(one["in"]), self._icon(one["in"]))] if one["in"] else []), None, ("Another app", None)]

            def picked(n):
                if n == len(rows) - 1:
                    AppHelper.callAfter(self.draw)
                    self._panel(True, lambda path, bundle: self.change(**{"in": bundle}))
                elif n == 0:
                    self.change(**{"in": ""})
            self._popup("in", LEFT, y, W - 22 - LEFT, rows, 1 if one["in"] else 0, "Which app", picked)
            return y + ROW
        if one["kind"] == "app" and one["what"]:
            if one["what"] in quick_open.ACCOUNTS:
                self._label("As", 22, y + 5, 60, dim=True)
                self._account(one["what"], LEFT, y, W - 22 - LEFT)
                y += ROW
            if not one["private"]:
                self._label("Then", 22, y + 5, 60, dim=True)
                words = " ▸ ".join(one["menu"]) if one["menu"] else "Only open it"
                self._button("menu", "Looking" if "menus " + one["what"] in self.asking else words, LEFT - 4, y - 1, W - 22 - LEFT + 8 - (34 if one["menu"] else 0),
                             lambda c: self.choose_menu(c)).setToolTip_("Something from its menus, like File ▸ New")
                if one["menu"]:
                    clear = self._on(AppKit.NSButton.buttonWithImage_target_action_(gfx.symbol("xmark", 9), None, None), lambda _: self.change(menu=[]))
                    clear.setBordered_(False)
                    clear.setFrame_(AppKit.NSMakeRect(W - 48, y + 1, 26, 24))
                    clear.setToolTip_("Only open it")
                    clear.setAccessibilityLabel_("Only open it")
                    self._put("clear", clear)
                y += ROW
        return y

    def _account(self, browser: str, x: float, y: float, w: float) -> None:
        """Which of the browser's accounts (Chrome calls them profiles)."""
        one = self.one
        found, why = self.known.get(browser, ([], ""))
        names = list(found)
        mine = (one["account"], one["nth"])
        if one["account"] and mine not in names:
            names.insert(0, mine)                   # (closed, or it isn't there any more: it says so when it is opened)

        def title(name, nth):
            same = [n for other, n in names if other == name]
            return name if len(same) < 2 else f"{name} ({sorted(same).index(nth) + 1})"
        rows = [("The account in front", None), *((title(*n), None) for n in names), ("A private window", None)]
        if not found:
            rows += [None, ("Looking" if {browser, browser + LAUNCH} & self.asking else f"Show its accounts ({why})" if why else "Show its accounts", None)]

        def chosen(n):
            if n == 0:
                self.change(account="", nth=0, private=False)
            elif n <= len(names):
                self.change(account=names[n - 1][0], nth=names[n - 1][1], private=False)
            elif n == len(names) + 1:
                self.change(account="", nth=0, private=True, menu=[])
            else:
                self.ask_accounts(True)
        self._popup("account", x, y, w, rows, len(names) + 1 if one["private"] else names.index(mine) + 1 if one["account"] else 0, "Which account", chosen)

    def ask_accounts(self, launch: bool) -> None:
        """launch: the user asked for them, so a closed browser is started."""
        browser = self.one["in"] if self.one["kind"] == "link" else self.one["what"] if self.one["kind"] == "app" else ""
        if browser not in quick_open.ACCOUNTS or self.known.get(browser, ([], ""))[0]:
            return

        def got(answer):
            answer = answer if answer is not None else ([], "Its accounts can’t be read.")
            if answer[0] or not self.known.get(browser, ([], ""))[0]:
                self.known[browser] = answer
            if launch and browser in (self.one["in"], self.one["what"]):
                self.said = "" if answer[0] else answer[1]
            self.draw()
        self._later(browser + LAUNCH * launch, lambda: quick_open.accounts(browser, launch), got)
        if launch:
            self.said = f"Asking {kit.app_name(browser)} for its accounts…"
            AppHelper.callAfter(self.draw)

    def choose_menu(self, sender) -> None:
        app = self.one["what"]

        def rows_of(found):
            return [(row["title"], rows_of(row["rows"]) if row["rows"] else lambda path=row["path"]: self.change(menu=path)) for row in found]

        def got(answer):
            self.draw()
            if self.one["kind"] != "app" or self.one["what"] != app:
                return                                  # (something else was chosen meanwhile)
            found, why = answer if answer is not None else ([], "Its menus can’t be read.")
            if not found:
                self.say(why)
                return
            button = self.controls.get("menu")
            if button is not None:
                self._menu([("Only open it", lambda: self.change(menu=[])), *rows_of(found)], button)
        self._later("menus " + app, lambda: quick_open.menus(app, True), got)
        AppHelper.callAfter(self.draw)

    def _later(self, what: str, ask, got) -> None:
        """got(ask()) on the main thread; None when it failed. One at a time of each."""
        if what in self.asking:
            return
        self.asking.add(what)

        def back(answer):
            self.asking.discard(what)
            if not self.gone:
                got(answer)

        def work():
            answer = None
            try:
                answer = ask()
            except Exception:
                log.warning("quick link: %s", what if what in ("shortcuts", "try", "picture") else "accounts or menus", exc_info=True)
            AppHelper.callAfter(back, answer)
        threading.Thread(target=work, daemon=True, name="quick-link").start()

    # --- when

    def _when(self, y: float) -> float:
        self._label("Shows", 22, y + 4, 60, dim=True)
        self.when_tabs(LEFT, y, W - 22 - LEFT)
        return y + ROW + self.when_details(LEFT, y + ROW, W - 22 - LEFT, ROW)

    def when_now(self) -> dict:
        return self.one["when"]

    def when_is(self, new: dict, draw: bool) -> None:
        self.change(draw, when=new)

    # --- looks

    def _looks(self, y: float) -> float:
        one = self.one
        self._label("Name", 22, y + 5, 60, dim=True)
        room = W - 22 - LEFT
        self._field("title", LEFT, y, room - 216, one["title"], widget.name_of({**one, "title": ""}), "Its name", lambda v: self.change(False, title=v))
        keys = ["", *(key for key, _ in SYMBOLS), *EMOJI]
        art = [("Picture", None), None, *((title, gfx.symbol(key, 11)) for key, title in SYMBOLS), None, *((e, None) for e in EMOJI)]
        order = ["", None, *keys[1:len(SYMBOLS) + 1], None, *EMOJI]
        if one["symbol"] and one["symbol"] not in order:
            order.append(one["symbol"])
            art.append((one["symbol"], None))
        self._popup("symbol", LEFT + room - 210, y, 112, art, order.index(one["symbol"]), "Picture", lambda n: self.change(symbol=order[n] or ""))
        tints = ["", *(key for key, _ in COLOURS)]
        rows = [("Colour", None), *((title, dot(key)) for key, title in COLOURS)]
        self._popup("tint", LEFT + room - 94, y, 94, rows, tints.index(one["tint"]) if one["tint"] in tints else 0, "Colour", lambda n: self.change(tint=tints[n]))
        return y + ROW

    # --- the end

    def say(self, words: str) -> None:
        self.said = words
        self.update()

    def try_it(self) -> None:
        one = copy.deepcopy(self.one)

        def tried(said):
            if any(self.one[key] != one[key] for key in OPENS):         # (changed meanwhile: that answer isn't about this one)
                self.update()
                return
            self.say(said[0] or "" if said is not None else "That didn’t work.")
            if said == (None,):
                self.look_for_picture()
        self._later("try", lambda: (quick_open.run(one),), tried)
        self.update()

    def end(self, do: bool) -> None:
        if self.gone or do and ready(self.one):
            return
        self.gone = True
        window = self.shade.window()
        if window is not None:
            window.makeFirstResponder_(None)
        self.shade.editor = None
        self._clear()
        self.preview = self.ok = self.trial = self.status = None
        self.shade.removeFromSuperview()
        if window is not None:
            window.setAutorecalculatesKeyViewLoop_(True)
            window.recalculateKeyViewLoop()
        self.closed()
        if do:
            if self.one["kind"] == "link":
                self.one["what"] = self.one["what"].strip()
            self.done(self.one)


def dot(tint: str):
    rgb = kit.rgb(tint)

    def draw(rect):
        AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*rgb, 1.0).set()
        AppKit.NSBezierPath.bezierPathWithOvalInRect_(AppKit.NSInsetRect(rect, 1, 1)).fill()
        return True
    return AppKit.NSImage.imageWithSize_flipped_drawingHandler_(AppKit.NSMakeSize(12, 12), False, draw)


# --- a link in the options --------------------------------------------------------------------------------------------------------

def face_image(one: dict, pictures: dict, side: float = 26.0):
    block = widget.launch(one, dt.datetime.now(), pictures)

    def draw(rect):
        draw_face(block, 3, 3, side)
        return True
    return AppKit.NSImage.imageWithSize_flipped_drawingHandler_(AppKit.NSMakeSize(side + 7, side + 7), True, draw)


def keys_everywhere() -> bool:
    """Does the Tab key go to buttons too (System Settings ▸ Keyboard ▸ Keyboard navigation)?"""
    return bool(AppKit.NSApplication.sharedApplication().isFullKeyboardAccessEnabled())


class MintLinkRow(AppKit.NSView):
    """One link: how it looks, its name, when it shows. A click changes it."""

    @objc.python_method
    @classmethod
    def make(cls, w: float, one: dict, pictures: dict, words: str, pressed):
        name = widget.name_of(one)
        return cls.row(w, face_image(one, pictures), name, words, pressed, f"Change “{name}”")

    @objc.python_method
    @classmethod
    def row(cls, w: float, image, name: str, words: str, pressed, tip: str, on: bool = False):
        """on: it is the one that is picked."""
        view = cls.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, w, 36))
        view.pressed, view.over, view.on = pressed, False, on
        art = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(3, 1, 34, 34))
        art.setImage_(image)
        art.setImageScaling_(AppKit.NSImageScaleNone)
        view.addSubview_(art)
        for text, y, size, color in ((name, 2, 12.0, AppKit.NSColor.labelColor()), (words, 18, 10.5, AppKit.NSColor.secondaryLabelColor())):
            label = AppKit.NSTextField.labelWithString_(text)
            label.setFont_(AppKit.NSFont.systemFontOfSize_weight_(size, AppKit.NSFontWeightMedium if size == 12 else AppKit.NSFontWeightRegular))
            label.setTextColor_(color)
            label.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
            label.setFrame_(AppKit.NSMakeRect(41, y, w - 45, 16))
            view.addSubview_(label)
        view.name, view.words = name, label
        view.setToolTip_(tip)
        view.setAccessibilityElement_(True)
        view.setAccessibilityRole_(AppKit.NSAccessibilityButtonRole)
        view.setAccessibilityLabel_(f"{name}. {words}")
        if on:
            view.setAccessibilityValue_("picked")
        return view

    @objc.python_method
    def say(self, words: str) -> None:
        """It shows at other times now."""
        self.words.setStringValue_(words)
        self.setAccessibilityLabel_(f"{self.name}. {words}")

    def isFlipped(self):
        return True

    def acceptsFirstResponder(self):
        return keys_everywhere()

    def keyDown_(self, event):
        if str(event.charactersIgnoringModifiers() or "") in (" ", "\r", "\x03"):
            AppHelper.callAfter(self.pressed)
        else:
            objc.super(MintLinkRow, self).keyDown_(event)

    def drawFocusRingMask(self):
        AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(self.bounds(), 9, 9).fill()

    def focusRingMaskBounds(self):
        return self.bounds()

    def hitTest_(self, point):
        return self if objc.super(MintLinkRow, self).hitTest_(point) is not None else None

    def updateTrackingAreas(self):
        for area in list(self.trackingAreas()):
            self.removeTrackingArea_(area)
        self.addTrackingArea_(AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(), AppKit.NSTrackingMouseEnteredAndExited | AppKit.NSTrackingActiveInActiveApp, self, None))
        objc.super(MintLinkRow, self).updateTrackingAreas()

    def mouseEntered_(self, event):
        self.over = True
        self.setNeedsDisplay_(True)

    def mouseExited_(self, event):
        self.over = False
        self.setNeedsDisplay_(True)

    def drawRect_(self, rect):
        if self.on:
            AppKit.NSColor.controlAccentColor().colorWithAlphaComponent_(0.22).set()
            AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(self.bounds(), 9, 9).fill()
        elif self.over:
            AppKit.NSColor.colorWithWhite_alpha_(1.0 if look.dark(self) else 0.0, 0.08).set()
            AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(self.bounds(), 9, 9).fill()

    def mouseDown_(self, event):
        pass

    def mouseUp_(self, event):
        if AppKit.NSPointInRect(self.convertPoint_fromView_(event.locationInWindow(), None), self.bounds()):
            AppHelper.callAfter(self.pressed)

    def accessibilityPerformPress(self):
        AppHelper.callAfter(self.pressed)
        return True


# --- the line of the day ---------------------------------------------------------------------------------------------------------

class MintDayLine(AppKit.NSView):
    """Midnight to midnight, with a bar for each thing that has hours. Dragging on it shows how the notch looks then."""

    @objc.python_method
    @classmethod
    def make(cls, w: float, links: list[dict], pointed):
        shown = [one for one in links if spots.spans(one, dt.date.today())]
        return cls.of(w, [(kit.rgb(faces.look(one)["tint"], "blue"), spots.spans(one, dt.date.today())) for one in shown], pointed, "Your links today")

    @objc.python_method
    @classmethod
    def of(cls, w: float, lanes: list[tuple], pointed, words: str, room: int = 1):
        """lanes: [(its colour, [(from, to), ...] as parts of the day)], and room for so many; pointed(when) while it is dragged,
        pointed(None) at the end."""
        lanes = lanes[:5]
        view = cls.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, w, 30 + 6 * max(room, len(lanes))))
        view.lanes = lanes
        view.pointed, view.at = pointed, None
        view.setToolTip_("Drag to see how it looks at another time")
        view.setAccessibilityElement_(True)
        view.setAccessibilityRole_(AppKit.NSAccessibilityImageRole)
        view.setAccessibilityLabel_(words)
        return view

    def isFlipped(self):
        return True

    def acceptsFirstMouse_(self, event):
        return True

    @objc.python_method
    def show(self, lanes: list[tuple]) -> None:
        self.lanes = lanes[:5]
        self.setNeedsDisplay_(True)

    @objc.python_method
    def spot(self, event) -> float:
        x = self.convertPoint_fromView_(event.locationInWindow(), None).x
        return max(0.0, min(0.9999, (x - 2) / max(1.0, self.bounds().size.width - 4)))

    def mouseDown_(self, event):
        self.move(self.spot(event))

    def mouseDragged_(self, event):
        self.move(self.spot(event))

    def mouseUp_(self, event):
        self.move(None)

    @objc.python_method
    def move(self, at: float | None) -> None:
        self.at = at
        self.setNeedsDisplay_(True)
        midnight = dt.datetime.combine(dt.date.today(), dt.time())
        self.pointed(None if at is None else midnight + dt.timedelta(minutes=5 * round(at * 288)))

    def drawRect_(self, rect):
        w, h = self.bounds().size.width - 4, self.bounds().size.height
        ink = 1.0 if look.dark(self) else 0.0
        tall = h - 22

        def bar(x, y, wide, high, color):
            color.set()
            AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(AppKit.NSMakeRect(x, y, wide, high), min(high, wide) / 2, min(high, wide) / 2).fill()
        AppKit.NSColor.colorWithWhite_alpha_(ink, 0.07).set()
        AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(AppKit.NSMakeRect(2, 2, w, tall), 6, 6).fill()
        for n, (rgb, spans) in enumerate(self.lanes):
            for a, b in spans:
                bar(2 + w * a, 5 + n * 6 + (tall - 6 - 6 * len(self.lanes)) / 2 + 1, max(4.0, w * (b - a)), 4, AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*rgb, 1.0))
        small = {AppKit.NSFontAttributeName: AppKit.NSFont.monospacedDigitSystemFontOfSize_weight_(9.5, AppKit.NSFontWeightMedium),
                 AppKit.NSForegroundColorAttributeName: AppKit.NSColor.secondaryLabelColor()}
        now = dt.datetime.now()
        at = self.at if self.at is not None else (now.hour * 60 + now.minute) / 1440
        shown = widget.clock(dt.datetime.combine(now.date(), dt.time()) + dt.timedelta(minutes=5 * round(at * 288))) if self.at is not None else ""
        for hour in (0, 6, 12, 18, 24):
            if shown and abs(hour / 24 - at) < 0.13:
                continue
            words = AppKit.NSAttributedString.alloc().initWithString_attributes_(str(hour), small)
            wide = words.size().width
            words.drawAtPoint_(AppKit.NSMakePoint(max(2.0, min(2 + w - wide, 2 + w * hour / 24 - wide / 2)), h - 15))
        color = AppKit.NSColor.controlAccentColor() if self.at is not None else AppKit.NSColor.systemRedColor()
        bar(2 + w * at - 1, 0, 2, tall + 4, color)
        if shown:
            words = AppKit.NSAttributedString.alloc().initWithString_attributes_(shown, {**small, AppKit.NSForegroundColorAttributeName: color})
            wide = words.size().width
            words.drawAtPoint_(AppKit.NSMakePoint(max(2.0, min(2 + w - wide, 2 + w * at - wide / 2)), h - 15))
