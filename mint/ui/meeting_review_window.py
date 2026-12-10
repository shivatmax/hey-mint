# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The post-call review panel: the action items of a meeting, one row each, to tick, edit and do.

    [x] Send Sam the deck            You   Fri 12 Dec   [Linear v]   suggested
    [ ] Book the offsite             Alex  -            [Note v]     suggested
        [Do selected]  [Skip]  [Open notes]                                             [Close]

A small floating panel in Mint's style: it never takes focus from the call (non-activating) and never shows
in screen shares (sharingType none). Rows: a tick, the text (editable), the owner, the due day (a day or words
like "Friday"), the place it goes (only apps that are connected, plus Reminders, Calendar, Agent, Note, None), and
the status or receipt. A Slack / email item shows its DRAFT after "Do selected" and gets its own "Send" button:
nothing is sent before that second click.

ReviewModel holds everything the panel shows and every edit (plain Python, no AppKit: tested on its own);
ReviewWindow is the thin AppKit view over it (main thread only).

Threads: the model's reads (rows, selected_ids, notice) take a lock and only look at memory; everything that reads or
writes a file (refresh, edit, skip, run, send) runs on a worker thread, which then hands the new state to the main
thread with AppHelper.callAfter. The list scrolls, so every item is on it - and every action covers exactly the
items the list shows. Rows are updated in place; the list is rebuilt only when the set of rows changes, and never
while a field is being typed in.
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from mint.tools import meeting_items as items_store
from mint.ui import spaces

log = logging.getLogger("mint.ui.meeting_review_window")

try:                                  # the model must work (and be tested) where there is no window system
    import AppKit
    import objc
    from PyObjCTools import AppHelper
except Exception:                     # pragma: no cover
    AppKit = objc = AppHelper = None

TARGET_LABELS = {"reminders": "Reminders", "calendar": "Calendar", "linear": "Linear", "notion": "Notion",
                 "todoist": "Todoist", "jira": "Jira", "slack": "Slack (draft)", "email": "Email (draft)",
                 "agent": "Agent", "note": "Note", "none": "None"}
DONE_STATES = ("done", "skipped")


# --- the view-model --------------------------------------------------------------------------------------------------

class ReviewModel:
    """Rows <-> items.json. Edits are saved at once through meeting_review.edit, so the panel, the voice and the tool
    always agree."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.checked: dict[str, bool] = {}
        self._lock = threading.RLock()
        self._notice = ""
        self._items: list[dict] = []
        self._targets: list[tuple[str, str]] = []
        self._title = ""
        self._date_text = ""
        self.refresh()

    @property
    def notice(self) -> str:
        with self._lock:
            return self._notice

    @notice.setter
    def notice(self, text: str) -> None:
        with self._lock:
            self._notice = text

    # what the panel shows
    @property
    def title(self) -> str:
        with self._lock:
            return self._title

    @property
    def date_text(self) -> str:
        with self._lock:
            return self._date_text

    def targets(self) -> list[tuple[str, str]]:
        """(key, label) for the place popup: connected apps only, plus the built-in places. As of the last refresh
        (the Keychain is read there, on a worker - never while the panel draws)."""
        with self._lock:
            return list(self._targets)

    def refresh(self) -> list[dict]:
        """Read items.json (expiring what lapsed) and swap the result in. File work: never on the main thread."""
        from mint.tools import meeting_review
        meeting_review.expire(self.folder)
        fresh = [i for i in items_store.items(self.folder) if i["status"] != "skipped"]
        targets = [(t, TARGET_LABELS[t]) for t in items_store.allowed_targets()]
        title = items_store.meeting_title(self.folder)
        date_text = items_store.meeting_date(self.folder).strftime("%A %-d %B %Y")
        with self._lock:
            self._items = fresh
            self._targets, self._title, self._date_text = targets, title, date_text
            for i in fresh:
                if i["id"] not in self.checked:
                    self.checked[i["id"]] = i["status"] == "suggested" and i["owner"] in (None, "You") \
                        and i["target"] != "none"
                if i["status"] in ("done", "running"):
                    self.checked[i["id"]] = False
        return self.rows()

    def rows(self) -> list[dict]:
        """What the panel shows now - from memory only (safe on the main thread)."""
        from mint.tools import meeting_review
        with self._lock:
            items = list(self._items)
            checked = dict(self.checked)
        out = []
        for i in items:
            draft = i.get("draft") if i["status"] == "approved" else None
            if draft:
                label = ("Draft - NOT sent: " + (f"to {draft['to']}: " if draft.get("to") else "")
                         + meeting_review._short(draft.get("body", ""), 90))
            elif i.get("receipt") and i["status"] == "done":
                label = "✓ " + i["receipt"]
            elif i.get("error") and i["status"] in ("failed", "expired"):
                label = ("✗ " if i["status"] == "failed" else "⌛ ") + i["error"]
            else:
                label = i["status"]
            out.append({"id": i["id"], "n": i["n"], "checked": checked.get(i["id"], False),
                        "text": i["text"], "owner": i["owner"] or "", "due": i["due"] or "",
                        "target": i["target"], "target_label": TARGET_LABELS.get(i["target"], i["target"]),
                        "status": i["status"], "label": label, "draft": draft,
                        "can_send": bool(draft), "editable": i["status"] not in ("done", "running"),
                        "selectable": i["status"] not in ("done", "running") and not draft})
        return out

    def nothing_left(self) -> bool:
        """Every item is done or skipped (skipped ones leave the list): the panel has nothing more to ask."""
        return all(r["status"] == "done" for r in self.rows())

    def row(self, item_id: str) -> dict | None:
        return next((r for r in self.rows() if r["id"] == item_id), None)

    # what the user does
    def set_checked(self, item_id: str, on: bool) -> None:
        with self._lock:
            self.checked[item_id] = bool(on)

    def selected_ids(self) -> list[str]:
        return [r["id"] for r in self.rows() if r["checked"] and r["selectable"]]

    def edit(self, item_id: str, **fields) -> tuple[bool, str]:
        """Apply an edit from a field ("text", "owner", "due", "target", "detail"). -> (ok, message). An unchanged
        value is not an edit."""
        from mint.tools import meeting_review
        row = self.row(item_id)
        if row is None:
            return False, "no such item"
        same = {"text": row["text"], "owner": row["owner"], "due": row["due"], "target": row["target"]}
        fields = {k: v for k, v in fields.items() if v is not None and (k not in same or str(v).strip() != same[k])}
        if not fields:
            return True, ""
        msg = meeting_review.edit(self.folder, item_id, **fields)
        self.notice = msg
        ok = msg.startswith("DONE")
        self.refresh()
        return ok, msg

    def edit_draft(self, item_id: str, body: str) -> str:
        from mint.tools import meeting_review
        msg = meeting_review.edit_draft(self.folder, item_id, body=body)
        self.refresh()
        return msg

    def do_selected(self, done=None) -> bool:
        """Run the ticked rows on a worker thread (slack / email only make drafts). False when nothing is ticked."""
        from mint.tools import meeting_review
        ids = self.selected_ids()
        if not ids:
            self.notice = "Tick the items to do."
            return False
        with self._lock:
            for i in ids:
                self.checked[i] = False

        def finished(lines):
            self.notice = " | ".join(lines)[:300]
            self.refresh()
            if done:
                done(lines)
        meeting_review.run_async(self.folder, ids, finished)
        return True

    def send_draft(self, item_id: str, done=None) -> bool:
        from mint.tools import meeting_review

        def go():
            self.notice = meeting_review.send(self.folder, item_id)
            self.refresh()
            if done:
                done([self.notice])
        threading.Thread(target=go, daemon=True, name="meeting-review-send").start()
        return True

    def skip_selected(self) -> str:
        """Skip the ticked rows (file work: call it from a worker thread)."""
        from mint.tools import meeting_review
        ids = self.selected_ids()
        msg = meeting_review.skip(self.folder, ids) if ids else "Tick the items to skip."
        self.notice = msg
        self.refresh()
        return msg

    def notes_path(self) -> Path:
        return self.folder / "notes.md"


# --- the panel (AppKit; main thread only) ----------------------------------------------------------------------------

W = 780
ROW_H = 58
HEAD_H = 54
FOOT_H = 56
MAX_ROWS = 8                # rows visible at once: the list scrolls for the rest
CLOSING_NOTICE = "All handled - closing."
CLOSE_AFTER = 3.0           # every item done or skipped: the panel closes itself after this many seconds
_open: dict[str, "ReviewWindow"] = {}
_open_lock = threading.Lock()
closed_once = threading.Event()     # a panel was closed in this process: its review process may end now


def _make_panel_class():
    class _ReviewPanel(AppKit.NSPanel):
        def canBecomeKeyWindow(self):
            return True

        def cancelOperation_(self, sender):          # Esc
            owner = getattr(self, "owner", None)
            if owner is not None:
                owner.close()

    return _ReviewPanel


_PanelClass = None


def _make_controller_class():
    class _ReviewController(AppKit.NSObject):
        def initWithWindow_(self, window):
            self = objc.super(_ReviewController, self).init()
            if self is None:
                return None
            self.window = window
            return self

        def tick_(self, sender):
            self.window.on_tick(sender)

        def targetPicked_(self, sender):
            self.window.on_target(sender)

        def doSelected_(self, sender):
            self.window.do_selected()

        def skipSelected_(self, sender):
            self.window.skip_selected()

        def closePanel_(self, sender):
            self.window.close()

        def openNotes_(self, sender):
            import subprocess
            subprocess.run(["open", str(self.window.model.notes_path())], capture_output=True, check=False)

        def sendDraft_(self, sender):
            self.window.send_draft(self.window.id_for(sender))

        def controlTextDidEndEditing_(self, note):      # Enter, Tab and a click elsewhere all end up here, once
            self.window.on_field(note.object())

    return _ReviewController


def _make_flipped_class():
    class _FlippedView(AppKit.NSView):
        def isFlipped(self):
            return True

    return _FlippedView


_ControllerClass = None
_FlippedClass = None


class ReviewWindow:
    def __init__(self, folder, model: ReviewModel | None = None):
        self.model = model or ReviewModel(folder)
        self.panel = None
        self.controls: dict[int, str] = {}       # a control's tag -> the item id it belongs to
        self.views: dict[str, dict] = {}         # item id -> that row's controls
        self.scroll = None
        self.doc = None
        self.subtitle = None
        self.notice_label = None
        self.close_button = None
        self._closing = False                    # every item handled: a close is on its way
        self._sig = None                         # what the built rows are for (ids + the places on offer)
        self._last_commit = (None, 0.0)          # (tag, value) of the last field edit, to drop a doubled one
        self._last_thread = None
        self._retries = 0
        self.watcher = spaces.SpaceWatcher(self.reshow)    # registered only while the panel is open
        self._retry_pending = False              # one retry at a time while a field is being edited

    # -- building --------------------------------------------------------------------------------------------
    def build(self):
        global _PanelClass, _ControllerClass, _FlippedClass
        if _PanelClass is None:
            _PanelClass = _make_panel_class()
            _ControllerClass = _make_controller_class()
            _FlippedClass = _make_flipped_class()
        self.controller = _ControllerClass.alloc().initWithWindow_(self)
        rows = max(1, min(MAX_ROWS, len(self.model.rows())))
        height = HEAD_H + rows * ROW_H + FOOT_H
        screen = AppKit.NSScreen.mainScreen().visibleFrame() if AppKit.NSScreen.mainScreen() else None
        x = (screen.origin.x + screen.size.width - W - 24) if screen else 100
        y = (screen.origin.y + screen.size.height - height - 40) if screen else 100
        style = AppKit.NSWindowStyleMaskBorderless | AppKit.NSWindowStyleMaskNonactivatingPanel
        panel = _PanelClass.alloc().initWithContentRect_styleMask_backing_defer_(
            AppKit.NSMakeRect(x, y, W, height), style, AppKit.NSBackingStoreBuffered, False)
        panel.owner = self
        panel.setOpaque_(False)
        panel.setBackgroundColor_(AppKit.NSColor.clearColor())
        panel.setHasShadow_(True)
        spaces.configure(panel, 0)                  # every Space, over full-screen apps, never hidden
        panel.setAppearance_(AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameDarkAqua))
        try:
            from mint.ui.effects import SHARING
            panel.setSharingType_(SHARING)
        except Exception:
            panel.setSharingType_(AppKit.NSWindowSharingNone)
        self.panel = panel
        self.layout()
        return panel

    def _label(self, text, size=12, weight=AppKit.NSFontWeightRegular if AppKit else 0, dim=False):
        f = AppKit.NSTextField.labelWithString_(str(text))
        f.setFont_(AppKit.NSFont.systemFontOfSize_weight_(size, weight))
        f.setTextColor_(AppKit.NSColor.secondaryLabelColor() if dim else AppKit.NSColor.whiteColor())
        f.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
        return f

    def _field(self, text, frame, tag, placeholder=""):
        f = AppKit.NSTextField.alloc().initWithFrame_(frame)
        f.setStringValue_(str(text))
        f.setPlaceholderString_(placeholder)
        f.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        f.setTag_(tag)
        f.setDelegate_(self.controller)           # no action: controlTextDidEndEditing_ is the one place it ends
        return f

    def _subtitle_text(self, rows) -> str:
        n = len(rows)
        more = "  (scroll for more)" if n > MAX_ROWS else ""
        return f"{self.model.date_text} - {n} action item{'s' if n != 1 else ''}{more}"

    def _popup_items(self, row) -> list[tuple[str, str]]:
        popups = self.model.targets()
        if row["target"] not in [k for k, _l in popups]:
            popups = popups + [(row["target"], TARGET_LABELS.get(row["target"], row["target"]))]
        return popups

    def _signature(self, rows) -> tuple:
        return (tuple(r["id"] for r in rows), tuple(tuple(k for k, _l in self._popup_items(r)) for r in rows))

    def layout(self):
        """Build everything from the model (memory only): header, a scrolling list of ALL the rows, the buttons."""
        rows = self.model.rows()
        n = max(1, min(MAX_ROWS, len(rows)))
        height = HEAD_H + n * ROW_H + FOOT_H
        frame = self.panel.frame()
        top = frame.origin.y + frame.size.height
        self.panel.setFrame_display_(AppKit.NSMakeRect(frame.origin.x, top - height, W, height), True)
        root = AppKit.NSVisualEffectView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, height))
        root.setMaterial_(AppKit.NSVisualEffectMaterialHUDWindow)
        root.setBlendingMode_(AppKit.NSVisualEffectBlendingModeBehindWindow)
        root.setState_(AppKit.NSVisualEffectStateActive)
        root.setWantsLayer_(True)
        root.layer().setCornerRadius_(16)
        root.layer().setMasksToBounds_(True)
        self.controls, self.views = {}, {}
        title = self._label(self.model.title, 15, AppKit.NSFontWeightSemibold)
        title.setFrame_(AppKit.NSMakeRect(18, height - 30, W - 150, 20))
        self.subtitle = self._label(self._subtitle_text(rows), 11, dim=True)
        self.subtitle.setFrame_(AppKit.NSMakeRect(18, height - 48, W - 36, 16))
        root.addSubview_(title)
        root.addSubview_(self.subtitle)
        scroll = AppKit.NSScrollView.alloc().initWithFrame_(AppKit.NSMakeRect(0, FOOT_H, W, n * ROW_H))
        scroll.setHasVerticalScroller_(True)
        scroll.setAutohidesScrollers_(True)
        scroll.setDrawsBackground_(False)
        scroll.setBorderType_(AppKit.NSNoBorder)
        doc = _FlippedClass.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W - 4, max(len(rows), 1) * ROW_H))
        for idx, row in enumerate(rows):
            self._build_row(doc, idx, row)
        scroll.setDocumentView_(doc)
        root.addSubview_(scroll)
        self.scroll, self.doc = scroll, doc
        self.notice_label = self._label(self.model.notice[:110], 11, dim=True)
        self.notice_label.setFrame_(AppKit.NSMakeRect(18, 36, W - 36, 14))
        root.addSubview_(self.notice_label)
        x = 18
        for title_, action, width in (("Do selected", "doSelected:", 110), ("Skip", "skipSelected:", 70),
                                      ("Open notes", "openNotes:", 100)):
            b = AppKit.NSButton.buttonWithTitle_target_action_(title_, self.controller, action)
            b.setFrame_(AppKit.NSMakeRect(x, 8, width, 26))
            if action == "doSelected:":
                b.setKeyEquivalent_("\r")
            root.addSubview_(b)
            x += width + 8
        # The panel never takes focus from the call, so Esc usually goes to the app in front, not here: a real
        # Close button is the way out (8 Dec: a panel with every item skipped stayed on screen, on every Space).
        close = AppKit.NSButton.buttonWithTitle_target_action_("Close", self.controller, "closePanel:")
        close.setFrame_(AppKit.NSMakeRect(W - 18 - 80, 8, 80, 26))
        root.addSubview_(close)
        self.close_button = close
        self.panel.setContentView_(root)
        self._sig = self._signature(rows)
        self.update(rows)

    def _build_row(self, doc, idx, row):
        top = idx * ROW_H + 6                        # the list is flipped: y grows downwards
        base = (idx + 1) * 10
        self.controls[base] = row["id"]
        box = AppKit.NSButton.checkboxWithTitle_target_action_("", self.controller, "tick:")
        box.setFrame_(AppKit.NSMakeRect(14, top, 22, 22))
        box.setTag_(base)
        text = self._field(row["text"], AppKit.NSMakeRect(40, top, 330, 22), base + 1)
        owner = self._field(row["owner"], AppKit.NSMakeRect(376, top, 70, 22), base + 2, "owner")
        due = self._field(row["due"], AppKit.NSMakeRect(452, top, 92, 22), base + 3, "due day")
        popup = AppKit.NSPopUpButton.alloc().initWithFrame_pullsDown_(AppKit.NSMakeRect(550, top - 1, 130, 24), False)
        popups = self._popup_items(row)
        popup.addItemsWithTitles_([label for _k, label in popups])
        popup.setTag_(base + 4)
        popup.setTarget_(self.controller)
        popup.setAction_("targetPicked:")
        status = self._label("", 11, dim=True)
        status.setFrame_(AppKit.NSMakeRect(40, top + 28, W - 140, 16))
        send = AppKit.NSButton.buttonWithTitle_target_action_("Send", self.controller, "sendDraft:")
        send.setFrame_(AppKit.NSMakeRect(W - 92, top + 24, 68, 24))
        send.setTag_(base + 5)
        self.controls[base + 5] = row["id"]
        for v in (box, text, owner, due, popup, status, send):
            doc.addSubview_(v)
        self.views[row["id"]] = {"box": box, "text": text, "owner": owner, "due": due, "popup": popup,
                                 "status": status, "send": send, "keys": [k for k, _l in popups]}

    # -- updating in place (main thread; memory only) ----------------------------------------------------------
    def _editing_field(self):
        """The text field being typed in now, or None."""
        if self.panel is None:
            return None
        try:
            fr = self.panel.firstResponder()
            if isinstance(fr, AppKit.NSText):
                return fr.delegate()
        except Exception:
            pass
        return None

    def update(self, rows=None):
        """Put the model's rows into the controls that exist. A field being typed in is left alone."""
        rows = self.model.rows() if rows is None else rows
        editing = self._editing_field()
        for row in rows:
            v = self.views.get(row["id"])
            if v is None:
                continue
            v["box"].setState_(1 if row["checked"] else 0)
            v["box"].setEnabled_(row["selectable"])
            for key in ("text", "owner", "due"):
                f = v[key]
                if f is not editing and str(f.stringValue()) != row[key]:
                    f.setStringValue_(row[key])
                f.setEnabled_(row["editable"])
            if row["target"] in v["keys"]:
                v["popup"].selectItemAtIndex_(v["keys"].index(row["target"]))
            v["popup"].setEnabled_(row["editable"] and not row["draft"])
            v["status"].setStringValue_(f"{row['n']}.  {row['label']}")
            f = v["status"].frame()
            v["status"].setFrame_(AppKit.NSMakeRect(f.origin.x, f.origin.y, W - 140 if row["can_send"] else W - 60,
                                                    f.size.height))
            v["send"].setHidden_(not row["can_send"])
        if self.subtitle is not None:
            self.subtitle.setStringValue_(self._subtitle_text(rows))
        if self.notice_label is not None:
            self.notice_label.setStringValue_(self.model.notice[:110])

    def render(self):
        """Show the model's current state: in place when the rows are the same ones, else rebuild the list - but
        never while a field is being typed in (that would drop the cursor and break Tab): then try again shortly."""
        if self.panel is None:
            return
        rows = self.model.rows()
        if self._signature(rows) == self._sig:
            self._retries = 0
            self.update(rows)
        elif self._editing_field() is not None:
            self.update([r for r in rows if r["id"] in self.views])
            if not self._retry_pending and self._retries < 40 and AppHelper is not None:
                self._retry_pending = True               # one chain, however many renders come meanwhile
                self._retries += 1
                AppHelper.callLater(0.5, self._retry)
            # at the cap: leave the list as it is until the editing ends (its end-of-edit render rebuilds it)
        else:
            self._retries = 0
            self.layout()
        self._close_when_nothing_left()

    def _nothing_to_ask(self) -> bool:
        return self.panel is not None and self.model.nothing_left() and self._editing_field() is None

    def _close_when_nothing_left(self):
        """Every item done or skipped: say so, then close shortly (not under a field being typed in)."""
        if not self.model.nothing_left():
            self._stand_down()                   # an item is open again: a pending auto-close stands down
            return
        if self._closing or not self._nothing_to_ask():
            return
        self._closing = True
        self.model.notice = CLOSING_NOTICE
        if self.notice_label is not None:
            self.notice_label.setStringValue_(self.model.notice)
        if AppHelper is not None:
            AppHelper.callLater(CLOSE_AFTER, self._auto_close)
        else:
            self._auto_close()

    def _auto_close(self):
        """The timer: close only if it still holds (an item may have come back, or a field is being typed in)."""
        if self._closing and self._nothing_to_ask():
            self.close()
            self._closing = False
        else:
            self._stand_down()

    def _stand_down(self):
        self._closing = False
        if self.model.notice == CLOSING_NOTICE:  # a real notice (an error) is left alone
            self.model.notice = ""
            if self.notice_label is not None:
                self.notice_label.setStringValue_("")

    def _retry(self):
        self._retry_pending = False
        self.render()

    # -- file work goes to a worker; the result comes back to the main thread -------------------------------------
    def _bg(self, fn, *args):
        """Run fn (file work) on a worker thread, then show the result on the main thread."""
        def work():
            try:
                fn(*args)
            except Exception:
                log.exception("review panel action")
            try:
                self.model.refresh()
            except Exception:
                log.exception("review panel refresh")
            self._to_main(self.render)
        th = threading.Thread(target=work, daemon=True, name="meeting-review-ui")
        self._last_thread = th
        th.start()
        return th

    def _to_main(self, fn):
        if AppHelper is not None:
            AppHelper.callAfter(fn)

    def do_selected(self):
        self.model.do_selected(lambda _l: self._to_main(self.render))
        self.render()

    def skip_selected(self):
        self._bg(self.model.skip_selected)

    def send_draft(self, item_id):
        self.model.send_draft(item_id, lambda _l: self._to_main(self.render))
        self.render()

    # -- events ----------------------------------------------------------------------------------------------
    def id_for(self, control) -> str:
        return self.controls.get(int(control.tag()), "")

    def _row_base(self, control) -> int:
        return (int(control.tag()) // 10) * 10

    def on_tick(self, sender):
        self.model.set_checked(self.controls.get(self._row_base(sender), ""), bool(sender.state()))

    def on_field(self, sender):
        item = self.controls.get(self._row_base(sender), "")
        key = {1: "text", 2: "owner", 3: "due"}.get(int(sender.tag()) % 10)
        if not item or not key:
            return
        value = str(sender.stringValue())
        stamp = (int(sender.tag()), value)
        last, when = self._last_commit
        now = time.monotonic()
        if last == stamp and now - when < 0.5:           # the same edit reported twice
            return
        self._last_commit = (stamp, now)

        def work():
            ok, _msg = self.model.edit(item, **{key: value})
            if not ok:
                self._to_main(AppKit.NSBeep)
        self._bg(work)

    def on_target(self, sender):
        item = self.controls.get(self._row_base(sender), "")
        keys = [k for k, _l in self.model.targets()]
        index = int(sender.indexOfSelectedItem())
        if item and 0 <= index < len(keys):
            self._bg(lambda: self.model.edit(item, target=keys[index]))

    def reload(self):
        """Read the files again (on a worker) and show them (on the main thread)."""
        self._bg(lambda: None)

    def place(self):
        """Top right of the display the user is on now (not where the panel was built)."""
        screen = spaces.target_screen()
        if screen is None or self.panel is None:
            return
        area, frame = screen.visibleFrame(), self.panel.frame()
        self.panel.setFrameOrigin_(AppKit.NSMakePoint(area.origin.x + area.size.width - frame.size.width - 24,
                                                      area.origin.y + area.size.height - frame.size.height - 40))

    def show(self):
        if self.panel is None:
            self.build()
        self.place()
        self.panel.orderFrontRegardless()
        self.panel.makeKeyWindow()
        self.watcher.start()

    def reshow(self):
        """A Space or display change while the panel is open: it comes along."""
        if self.panel is not None and self.panel.isVisible():
            self.place()
            self.panel.orderFrontRegardless()

    def close(self):
        self.watcher.stop()
        if self.panel is not None:
            self.panel.orderOut_(None)
        with _open_lock:
            if _open.get(str(self.model.folder)) is self:      # a panel opened again since then stays registered
                _open.pop(str(self.model.folder), None)
        closed_once.set()


def can_show() -> bool:
    """A window can be shown from here: AppKit is there and this process runs Mint's UI (not a headless worker)."""
    if AppKit is None:
        return False
    try:
        from mint.tools import meetings
        if getattr(meetings, "WORKER", False):
            return False
    except Exception:
        pass
    return AppKit.NSApp() is not None


def show(folder) -> bool:
    """Open (or refresh) the review panel for a meeting from any thread. -> True when it was asked to open, False
    when this process cannot show windows (the caller then notifies instead). The files are read on a worker thread;
    the panel is built and shown on the main thread."""
    if not can_show():
        return False
    key = str(folder)

    def present(model):
        try:
            with _open_lock:
                win = _open.get(key)
                if win is None:
                    win = _open[key] = ReviewWindow(folder, model)
            if win.panel is not None:
                win.render()
            win.show()
        except Exception:
            log.exception("review panel")
            with _open_lock:
                _open.pop(key, None)

    def read():
        try:
            with _open_lock:
                win = _open.get(key)
            model = win.model if win is not None else ReviewModel(folder)
            model.refresh()
        except Exception:
            log.exception("review panel")
            return
        AppHelper.callAfter(present, model)
    threading.Thread(target=read, daemon=True, name="meeting-review-open").start()
    return True
