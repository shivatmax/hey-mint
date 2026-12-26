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
        self._when = ""
        self._me = ""
        self._people: list[tuple[str, bool]] = []
        self._voices: list[dict] = []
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

    @property
    def when_text(self) -> str:
        """'Mon 7 Dec · 10:00 · 38 min' (what is known of when and how long)."""
        with self._lock:
            return self._when

    @property
    def me_name(self) -> str:
        """The user's own name (Settings > You, or the calendar's 'self' attendee); '' when unknown."""
        with self._lock:
            return self._me

    def people_chips(self) -> list[tuple[str, bool]]:
        """Who was in the meeting, for the header: [(name, is_the_user)], the user first."""
        with self._lock:
            return list(self._people)

    def unnamed_voices(self) -> list[dict]:
        """The call's voices nobody has a name for yet: [{"label": "Others (2)", "sample": "first words..."}], from the
        last refresh. The panel offers "Who is this?" for them."""
        with self._lock:
            return list(self._voices)

    def name_voice(self, label: str, name: str) -> tuple[bool, str]:
        """The user says who a voice is: every line, note mention and task of that voice gets the name
        (meeting_speakers.rename_voice), and Mint learns the voice when voice profiles are on. File work."""
        from mint.tools import meeting_speakers
        done = meeting_speakers.rename_voice(self.folder, label, name)
        if done["ok"]:
            try:
                from mint.tools import meeting_voices
                if meeting_voices.enabled():
                    meeting_voices.learn(self.folder, names=[name])
            except Exception:
                log.info("learning a named voice", exc_info=True)
        self.notice = done["message"]
        self.refresh()
        return bool(done["ok"]), done["message"]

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
        when, me, chips = self._header_info()
        try:
            from mint.tools import meeting_speakers
            voices = meeting_speakers.unnamed(self.folder)
        except Exception:
            log.info("unnamed voices", exc_info=True)
            voices = []
        with self._lock:
            self._voices = voices
            self._items = fresh
            self._targets, self._title, self._date_text = targets, title, date_text
            self._when, self._me, self._people = when, me, chips
            for i in fresh:
                if i["id"] not in self.checked:
                    self.checked[i["id"]] = i["status"] == "suggested" and i["owner"] in (None, "You") \
                        and i["target"] != "none"
                if i["status"] in ("done", "running"):
                    self.checked[i["id"]] = False
        return self.rows()

    def _header_info(self) -> tuple[str, str, list[tuple[str, bool]]]:
        """(when and how long, the user's name, the people) - read from meta.json and the transcript (file work)."""
        meta = items_store.meeting_meta(self.folder)
        parts = []
        try:
            import datetime as dt
            started = dt.datetime.fromisoformat(str(meta["started"]))
            parts += [started.strftime("%a %-d %b"), started.strftime("%H:%M")]
        except (KeyError, ValueError, TypeError):
            parts.append(items_store.meeting_date(self.folder).strftime("%a %-d %b"))
        try:
            minutes = round(float(meta.get("seconds") or 0) / 60)
            if minutes >= 1:
                parts.append(f"{minutes // 60} h {minutes % 60:02d} min" if minutes >= 60 else f"{minutes} min")
        except (TypeError, ValueError):
            pass
        try:
            people = items_store.people_for(self.folder)
        except Exception:
            log.info("people", exc_info=True)
            people = items_store.People()
        me = people.me
        chips = [(me or "You", True)] + [(n, False) for n in people.names if not people._is_me(n)]
        return " · ".join(parts), me, chips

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
                        "owner_label": i["owner"] or "Someone", "quote": i.get("quote") or "",
                        "at": i.get("at"),
                        "target": i["target"], "target_label": TARGET_LABELS.get(i["target"], i["target"]),
                        "status": i["status"], "label": label, "draft": draft,
                        "can_send": bool(draft), "editable": i["status"] not in ("done", "running"),
                        "selectable": i["status"] not in ("done", "running") and not draft})
        return out

    def grouped(self, rows=None) -> list[dict]:
        """The rows by person: [{"name": "You" | a name | "Someone", "rows": [...]}] - You first, people in the order
        they first appear, Someone last. Rows keep their order inside a person."""
        rows = self.rows() if rows is None else rows
        by: dict[str, list[dict]] = {}
        for r in rows:
            by.setdefault(r["owner_label"], []).append(r)
        order = list(by)
        names = sorted(by, key=lambda n: (n == "Someone", n != "You", order.index(n)))
        return [{"name": n, "rows": by[n]} for n in names]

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

    def skip_ids(self, ids) -> str:
        """Skip these rows (file work: call it from a worker thread)."""
        from mint.tools import meeting_review
        msg = meeting_review.skip(self.folder, list(ids))
        self.notice = msg
        self.refresh()
        return msg

    def mark_done(self, ids) -> str:
        """These were done by the user: done, nothing run (file work: call it from a worker thread)."""
        from mint.tools import meeting_review
        msg = meeting_review.mark_done(self.folder, list(ids))
        self.notice = msg
        self.refresh()
        return msg

    def notes_path(self) -> Path:
        return self.folder / "notes.md"


# --- the panel (AppKit; main thread only) ----------------------------------------------------------------------------

W = 660
CARD_W = W - 40             # a row's card: 20 pt in from each side
CARD_H = 70
ROW_H = CARD_H + 8          # a card and the gap under it
SECTION_H = 42              # a person's heading: avatar, name, how many items
GROUP_GAP = 6
HEAD_H = 108
FOOT_H = 60
MAX_LIST_H = 440            # the list scrolls beyond this
MAX_ROWS = 8                # kept for callers: more rows than this and the list is likely to scroll
CLOSING_NOTICE = "All handled - closing."
CLOSE_AFTER = 3.0           # every item done or skipped: the panel closes itself after this many seconds
CLOSE_EMPTY_AFTER = 8.0     # no items at all: the panel says so and closes itself after this many seconds
FADE = 0.18                 # seconds: the panel fading in, a finished row fading back
_open: dict[str, "ReviewWindow"] = {}
_open_lock = threading.Lock()
closed_once = threading.Event()     # a panel was closed in this process: its review process may end now

# one colour per person, picked from their name so it is the same every time (the user is always the accent colour)
_PALETTE = ("systemPurple", "systemOrange", "systemPink", "systemTeal", "systemGreen", "systemIndigo", "systemBrown",
            "systemCyan")


def initials(name: str) -> str:
    """'Sam Rivera' -> 'SR', 'Alex' -> 'A', '' -> '?'."""
    words = [w for w in str(name or "").replace("-", " ").split() if w[:1].isalnum()]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][0].upper()
    return (words[0][0] + words[-1][0]).upper()


def person_color(name: str):
    """The colour for a person. 'You' is the accent colour, nobody (Someone) is grey."""
    if name == "You":
        return AppKit.NSColor.systemBlueColor()
    if not name or name == "Someone":
        return AppKit.NSColor.systemGrayColor()
    index = sum(ord(c) * (k + 1) for k, c in enumerate(str(name).lower())) % len(_PALETTE)
    return getattr(AppKit.NSColor, _PALETTE[index] + "Color")()


def due_style(iso: str, today=None) -> tuple[str, str]:
    """(caption, colour name) for a due day: 'Overdue' red, 'Today' / 'Tomorrow' orange, 'in 4 days' grey."""
    import datetime as dt
    try:
        day = dt.date.fromisoformat(str(iso))
    except (TypeError, ValueError):
        return "", "secondary"
    delta = (day - (today or dt.date.today())).days
    if delta < 0:
        return ("Overdue", "red")
    if delta == 0:
        return ("Today", "orange")
    if delta == 1:
        return ("Tomorrow", "orange")
    return (f"in {delta} days" if delta < 14 else day.strftime("%-d %b"), "secondary")


def _make_panel_class():
    class _ReviewPanel(AppKit.NSPanel):
        def canBecomeKeyWindow(self):
            return True

        def cancelOperation_(self, sender):          # Esc
            owner = getattr(self, "owner", None)
            if owner is not None:
                owner.close()

        def performKeyEquivalent_(self, event):      # Cmd-W
            owner = getattr(self, "owner", None)
            try:
                if owner is not None and event.modifierFlags() & AppKit.NSEventModifierFlagCommand \
                        and str(event.charactersIgnoringModifiers()).lower() == "w":
                    owner.close()
                    return True
            except Exception:
                pass
            return objc.super(_ReviewPanel, self).performKeyEquivalent_(event)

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

        def whoIsThis_(self, sender):
            self.window.pick_voice(sender)

        def voicePicked_(self, sender):
            self.window.ask_name(int(sender.tag()))

        def openNotes_(self, sender):
            import subprocess
            subprocess.run(["open", str(self.window.model.notes_path())], capture_output=True, check=False)

        def sendDraft_(self, sender):
            self.window.send_draft(self.window.id_for(sender))

        def markDone_(self, sender):
            self.window.mark_done(self.window.id_for(sender))

        def skipOne_(self, sender):
            self.window.skip_one(self.window.id_for(sender))

        def controlTextDidEndEditing_(self, note):      # Enter, Tab and a click elsewhere all end up here, once
            self.window.on_field(note.object())

    return _ReviewController


def _make_view_classes():
    class _FlippedView(AppKit.NSView):
        def isFlipped(self):
            return True

    class _CardView(AppKit.NSView):
        """A row's card: a soft rounded tile with a stripe in the owner's colour."""
        def isFlipped(self):
            return True

        def drawRect_(self, rect):
            b = self.bounds()
            tile = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(b, 11, 11)
            AppKit.NSColor.labelColor().colorWithAlphaComponent_(0.055).set()
            tile.fill()
            AppKit.NSColor.separatorColor().set()
            tile.setLineWidth_(0.5)
            tile.stroke()
            stripe = getattr(self, "stripe", None)
            if stripe is not None:
                stripe.colorWithAlphaComponent_(0.9).set()
                AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                    AppKit.NSMakeRect(0, 12, 3, b.size.height - 24), 1.5, 1.5).fill()

    class _AvatarView(AppKit.NSView):
        """A coloured circle with the person's initials."""
        def isFlipped(self):
            return True

        def drawRect_(self, rect):
            b = self.bounds()
            color = getattr(self, "color", None) or AppKit.NSColor.systemGrayColor()
            circle = AppKit.NSBezierPath.bezierPathWithOvalInRect_(AppKit.NSInsetRect(b, 1, 1))
            color.set()
            circle.fill()
            if getattr(self, "ring", False):
                AppKit.NSColor.windowBackgroundColor().set()
                circle.setLineWidth_(2)
                circle.stroke()
            text = str(getattr(self, "text", "") or "?")
            size = b.size.height * (0.38 if len(text) < 3 else 0.32)
            attrs = {AppKit.NSFontAttributeName: AppKit.NSFont.systemFontOfSize_weight_(size, AppKit.NSFontWeightSemibold),
                     AppKit.NSForegroundColorAttributeName: AppKit.NSColor.whiteColor()}
            s = AppKit.NSAttributedString.alloc().initWithString_attributes_(text, attrs)
            w, h = s.size().width, s.size().height
            s.drawAtPoint_(((b.size.width - w) / 2, (b.size.height - h) / 2))

    class _TileView(AppKit.NSView):
        """The header's app-icon style tile: a blue-to-purple gradient."""
        def drawRect_(self, rect):
            b = self.bounds()
            path = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(b, 11, 11)
            grad = AppKit.NSGradient.alloc().initWithStartingColor_endingColor_(
                AppKit.NSColor.systemBlueColor(), AppKit.NSColor.systemPurpleColor())
            grad.drawInBezierPath_angle_(path, -60)

    return _FlippedView, _CardView, _AvatarView, _TileView


_ControllerClass = None
_FlippedClass = _CardClass = _AvatarClass = _TileClass = None


def _symbol(name: str, size: float = 13, weight=None):
    """An SF Symbol image (None where the symbol does not exist)."""
    try:
        img = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
        if img is None:
            return None
        cfg = AppKit.NSImageSymbolConfiguration.configurationWithPointSize_weight_(
            size, AppKit.NSFontWeightMedium if weight is None else weight)
        return img.imageWithSymbolConfiguration_(cfg) or img
    except Exception:
        return None


class ReviewWindow:
    def __init__(self, folder, model: ReviewModel | None = None):
        self.model = model or ReviewModel(folder)
        self.panel = None
        self.controls: dict[int, str] = {}       # a control's tag -> the item id it belongs to
        self.views: dict[str, dict] = {}         # item id -> that row's controls
        self.scroll = None
        self.doc = None
        self.subtitle = None
        self.progress_label = None
        self.notice_label = None
        self.close_button = None
        self._closing = False                    # every item handled: a close is on its way
        self._sig = None                         # what the built rows are for (ids + the places on offer)
        self._last_commit = (None, 0.0)          # (tag, value) of the last field edit, to drop a doubled one
        self._last_thread = None
        self._edit_ok = True                     # did the last typed edit save?
        self._doing = False                      # "Do" was pressed and waits for that edit to be saved
        self._retries = 0
        self.watcher = spaces.SpaceWatcher(self.reshow)    # registered only while the panel is open
        self._retry_pending = False              # one retry at a time while a field is being edited

    # -- building --------------------------------------------------------------------------------------------
    def build(self):
        global _PanelClass, _ControllerClass, _FlippedClass, _CardClass, _AvatarClass, _TileClass
        if _PanelClass is None:
            _PanelClass = _make_panel_class()
            _ControllerClass = _make_controller_class()
            _FlippedClass, _CardClass, _AvatarClass, _TileClass = _make_view_classes()
        self.controller = _ControllerClass.alloc().initWithWindow_(self)
        height = self._height(self.model.rows())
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
        panel.setReleasedWhenClosed_(False)
        try:
            from mint.ui.effects import SHARING
            panel.setSharingType_(SHARING)
        except Exception:
            panel.setSharingType_(AppKit.NSWindowSharingNone)
        self.panel = panel
        self.layout()
        return panel

    def _label(self, text, size=12, weight=AppKit.NSFontWeightRegular if AppKit else 0, dim=False, color=None):
        f = AppKit.NSTextField.labelWithString_(str(text))
        f.setFont_(AppKit.NSFont.systemFontOfSize_weight_(size, weight))
        f.setTextColor_(color or (AppKit.NSColor.secondaryLabelColor() if dim else AppKit.NSColor.labelColor()))
        f.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
        return f

    def _field(self, text, frame, tag, placeholder="", size=12, weight=None, color=None):
        f = AppKit.NSTextField.alloc().initWithFrame_(frame)
        f.setStringValue_(str(text))
        f.setPlaceholderString_(placeholder)
        f.setFont_(AppKit.NSFont.systemFontOfSize_weight_(size, AppKit.NSFontWeightRegular if weight is None else weight))
        f.setTextColor_(color or AppKit.NSColor.labelColor())
        f.setBordered_(False)                     # clean rows: the field shows its focus ring only while typing
        f.setDrawsBackground_(False)
        f.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
        f.setTag_(tag)
        f.setDelegate_(self.controller)           # no action: controlTextDidEndEditing_ is the one place it ends
        return f

    def _icon(self, name, frame, color=None, size=12):
        view = AppKit.NSImageView.alloc().initWithFrame_(frame)
        img = _symbol(name, size)
        if img is not None:
            view.setImage_(img)
        view.setContentTintColor_(color or AppKit.NSColor.secondaryLabelColor())
        return view

    def _avatar(self, name, frame, ring=False):
        a = _AvatarClass.alloc().initWithFrame_(frame)
        a.color = person_color(name)
        a.text = initials(self.model.me_name if name == "You" and self.model.me_name else name) \
            if name not in ("", "Someone") else "?"
        a.ring = ring
        return a

    def _button(self, title, action, frame, symbol=None, primary=False, small=False):
        b = AppKit.NSButton.buttonWithTitle_target_action_(title, self.controller, action)
        b.setFrame_(frame)
        b.setBezelStyle_(AppKit.NSBezelStyleRounded)
        if small:
            b.setControlSize_(AppKit.NSControlSizeSmall)
            b.setFont_(AppKit.NSFont.systemFontOfSize_(11.5))
        img = _symbol(symbol, 12) if symbol else None
        if img is not None:
            b.setImage_(img)
            b.setImagePosition_(AppKit.NSImageLeft)
        if primary:                                # no Return key: Enter ends an edit, it must not run the items
            b.setBezelColor_(AppKit.NSColor.controlAccentColor())
        return b

    def _subtitle_text(self, rows) -> str:
        n = len(rows)
        when = self.model.when_text
        return f"{when} · {n} action item{'s' if n != 1 else ''}" if when else \
            f"{self.model.date_text} - {n} action item{'s' if n != 1 else ''}"

    def _popup_items(self, row) -> list[tuple[str, str]]:
        popups = self.model.targets()
        if row["target"] not in [k for k, _l in popups]:
            popups = popups + [(row["target"], TARGET_LABELS.get(row["target"], row["target"]))]
        return popups

    def _signature(self, rows) -> tuple:
        ordered = [r for g in self.model.grouped(rows) for r in g["rows"]]
        return (tuple((r["id"], r["owner"] or "") for r in ordered),
                tuple(tuple(k for k, _l in self._popup_items(r)) for r in ordered),
                tuple(v["label"] for v in self.model.unnamed_voices()),
                tuple(n for n, _me in self.model.people_chips()))

    # sizes
    def _content_height(self, rows) -> int:
        groups = self.model.grouped(rows)
        if not groups:
            return 96
        return 8 + sum(SECTION_H + len(g["rows"]) * ROW_H + GROUP_GAP for g in groups) + 4

    def _list_height(self, rows) -> int:
        return min(MAX_LIST_H, self._content_height(rows))

    def _height(self, rows) -> int:
        return HEAD_H + self._list_height(rows) + FOOT_H

    def layout(self):
        """Build everything from the model (memory only): header, a scrolling list of ALL the rows, the buttons."""
        rows = self.model.rows()
        list_h = self._list_height(rows)
        height = HEAD_H + list_h + FOOT_H
        frame = self.panel.frame()
        top = frame.origin.y + frame.size.height
        self.panel.setFrame_display_(AppKit.NSMakeRect(frame.origin.x, top - height, W, height), True)
        root = AppKit.NSVisualEffectView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, height))
        root.setMaterial_(AppKit.NSVisualEffectMaterialPopover)
        root.setBlendingMode_(AppKit.NSVisualEffectBlendingModeBehindWindow)
        root.setState_(AppKit.NSVisualEffectStateActive)
        root.setWantsLayer_(True)
        root.layer().setCornerRadius_(16)
        root.layer().setMasksToBounds_(True)
        self.controls, self.views = {}, {}
        keep = self._scroll_offset()
        self._build_header(root, rows, height)
        self._rule(root, height - HEAD_H)
        scroll = AppKit.NSScrollView.alloc().initWithFrame_(AppKit.NSMakeRect(0, FOOT_H, W, list_h))
        scroll.setHasVerticalScroller_(True)
        scroll.setAutohidesScrollers_(True)
        scroll.setDrawsBackground_(False)
        scroll.setBorderType_(AppKit.NSNoBorder)
        doc = _FlippedClass.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, self._content_height(rows)))
        self._build_list(doc, rows)
        scroll.setDocumentView_(doc)
        root.addSubview_(scroll)
        self.scroll, self.doc = scroll, doc
        if keep > 0:                                 # a rebuild must not throw the user back to the top
            clip = scroll.contentView()
            clip.scrollToPoint_((0, min(keep, max(0, self._content_height(rows) - list_h))))
            scroll.reflectScrolledClipView_(clip)
        self._rule(root, FOOT_H)
        self._build_footer(root)
        self.panel.setContentView_(root)
        self._sig = self._signature(rows)
        self.update(rows)

    def _scroll_offset(self) -> float:
        """How far the list is scrolled now (0 when there is no list yet)."""
        try:
            return float(self.scroll.contentView().bounds().origin.y) if self.scroll is not None else 0.0
        except Exception:
            return 0.0

    def _rule(self, root, y):
        line = AppKit.NSBox.alloc().initWithFrame_(AppKit.NSMakeRect(0, y, W, 1))
        line.setBoxType_(AppKit.NSBoxSeparator)
        root.addSubview_(line)

    def _build_header(self, root, rows, height):
        tile = _TileClass.alloc().initWithFrame_(AppKit.NSMakeRect(20, height - 20 - 46, 46, 46))
        glyph = self._icon("checklist", AppKit.NSMakeRect(9, 9, 28, 28), AppKit.NSColor.whiteColor(), 20)
        tile.addSubview_(glyph)
        root.addSubview_(tile)
        title = self._label(self.model.title, 19, AppKit.NSFontWeightSemibold)
        title.setFrame_(AppKit.NSMakeRect(78, height - 20 - 24, W - 78 - 170, 24))
        root.addSubview_(title)
        self.subtitle = self._label(self._subtitle_text(rows), 12, dim=True)
        self.subtitle.setFrame_(AppKit.NSMakeRect(78, height - 20 - 24 - 20, W - 78 - 20, 16))
        root.addSubview_(self.subtitle)
        self.progress_label = self._label("", 11.5, AppKit.NSFontWeightSemibold)
        self.progress_label.setAlignment_(AppKit.NSTextAlignmentRight)
        self.progress_label.setFrame_(AppKit.NSMakeRect(W - 20 - 150, height - 20 - 22, 150, 16))
        root.addSubview_(self.progress_label)
        # who was there: overlapping avatars, then the names
        people = self.model.people_chips()
        shown = people[:7]
        x = 78
        for k, (name, _me) in enumerate(shown):
            av = self._avatar("You" if _me else name, AppKit.NSMakeRect(x, height - 98 + 4, 26, 26), ring=True)
            av.setToolTip_("You" if _me else name)
            root.addSubview_(av)
            x += 21
        if len(people) > len(shown):
            more = self._avatar("", AppKit.NSMakeRect(x, height - 98 + 4, 26, 26), ring=True)
            more.text = f"+{len(people) - len(shown)}"
            root.addSubview_(more)
            x += 21
        names = ", ".join(("You" if me else (name.split() or ["?"])[0]) for name, me in shown[:4])
        if len(people) > 4:
            names += f" and {len(people) - 4} more"
        unknown = self.model.unnamed_voices()
        if people:
            who = self._label(names, 11.5, dim=True)
            who.setFrame_(AppKit.NSMakeRect(x + 16, height - 98 + 9, W - x - 36 - (118 if unknown else 0), 16))
            root.addSubview_(who)
        if unknown:                                    # a voice without a name: the user can say who it is, once
            ask = self._button("Who is this?", "whoIsThis:", AppKit.NSMakeRect(W - 20 - 112, height - 98 + 5, 112, 24),
                               "person.crop.circle.badge.questionmark", small=True)
            ask.setToolTip_("Some voices in the call have no name yet. Say who one is: all their lines and tasks "
                            "are updated.")
            root.addSubview_(ask)

    def _build_footer(self, root):
        self.notice_label = self._label(self.model.notice[:110], 11, dim=True)
        self.notice_label.setAlignment_(AppKit.NSTextAlignmentRight)
        self.notice_label.setFrame_(AppKit.NSMakeRect(372, 22, W - 372 - 20 - 84 - 12, 16))
        root.addSubview_(self.notice_label)
        x = 20
        for title_, action, width, symbol, primary in (("Do selected", "doSelected:", 124, "checkmark.circle", True),
                                                       ("Skip", "skipSelected:", 74, "forward", False),
                                                       ("Open notes", "openNotes:", 108, "doc.text", False)):
            root.addSubview_(self._button(title_, action, AppKit.NSMakeRect(x, 16, width, 28), symbol, primary))
            x += width + 8
        # The panel never takes focus from the call, so Esc usually goes to the app in front, not here: a real
        # Close button is the way out (8 Dec: a panel with every item skipped stayed on screen, on every Space).
        close = self._button("Close", "closePanel:", AppKit.NSMakeRect(W - 20 - 84, 16, 84, 28))
        close.setToolTip_("Close  (Esc or Cmd-W)")
        root.addSubview_(close)
        self.close_button = close

    def _build_list(self, doc, rows):
        groups = self.model.grouped(rows)
        if not groups:
            empty = self._label("No action items from this meeting.", 13, dim=True)
            empty.setAlignment_(AppKit.NSTextAlignmentCenter)
            empty.setFrame_(AppKit.NSMakeRect(0, 38, W, 18))
            doc.addSubview_(empty)
            return
        y, idx = 8, 0
        for g in groups:
            self._build_section(doc, y, g)
            y += SECTION_H
            for row in g["rows"]:
                self._build_row(doc, idx, row, y, person_color(g["name"]))
                idx += 1
                y += ROW_H
            y += GROUP_GAP

    def _build_section(self, doc, y, group):
        doc.addSubview_(self._avatar(group["name"], AppKit.NSMakeRect(22, y + 10, 26, 26)))
        name = self._label(group["name"], 13.5, AppKit.NSFontWeightSemibold)
        name.setFrame_(AppKit.NSMakeRect(58, y + 12, 220, 18))
        name.sizeToFit()
        name.setFrame_(AppKit.NSMakeRect(58, y + 12, min(name.frame().size.width, 200), 18))   # long names truncate
        doc.addSubview_(name)
        left = sum(1 for r in group["rows"] if r["status"] != "done")
        extra = f"{self.model.me_name}   " if group["name"] == "You" and self.model.me_name else ""
        count = self._label(f"{extra}{left} to do" if left else f"{extra}all done", 11.5, dim=True)
        count.setFrame_(AppKit.NSMakeRect(58 + name.frame().size.width + 10, y + 14, 260, 16))
        doc.addSubview_(count)

    def _build_row(self, doc, idx, row, y, color):
        base = (idx + 1) * 10
        self.controls[base] = row["id"]
        card = _CardClass.alloc().initWithFrame_(AppKit.NSMakeRect(20, y, CARD_W, CARD_H))
        card.stripe = color
        box = AppKit.NSButton.alloc().initWithFrame_(AppKit.NSMakeRect(14, 12, 24, 24))
        box.setButtonType_(AppKit.NSButtonTypeToggle)
        box.setBordered_(False)
        box.setImage_(_symbol("circle", 20, AppKit.NSFontWeightLight))
        box.setAlternateImage_(_symbol("checkmark.circle.fill", 20))
        box.setContentTintColor_(AppKit.NSColor.controlAccentColor())
        box.setImagePosition_(AppKit.NSImageOnly)
        box.setTarget_(self.controller)
        box.setAction_("tick:")
        box.setTag_(base)
        box.setToolTip_("Select to do it")
        text = self._field(row["text"], AppKit.NSMakeRect(44, 11, CARD_W - 44 - 266, 24), base + 1, size=14,
                           weight=AppKit.NSFontWeightMedium)
        popup = AppKit.NSPopUpButton.alloc().initWithFrame_pullsDown_(AppKit.NSMakeRect(CARD_W - 12 - 246, 9, 112, 26),
                                                                       False)
        popup.setControlSize_(AppKit.NSControlSizeSmall)
        popup.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        popups = self._popup_items(row)
        popup.addItemsWithTitles_([label for _k, label in popups])
        popup.setTag_(base + 4)
        popup.setTarget_(self.controller)
        popup.setAction_("targetPicked:")
        popup.setToolTip_("Where it goes")
        done = self._button("Done", "markDone:", AppKit.NSMakeRect(CARD_W - 12 - 126, 9, 68, 26), "checkmark", small=True)
        done.setTag_(base + 6)
        done.setToolTip_("I did this myself: mark it done")
        skip = self._button("Skip", "skipOne:", AppKit.NSMakeRect(CARD_W - 12 - 54, 9, 54, 26), None, small=True)
        skip.setTag_(base + 7)
        skip.setToolTip_("Not needed: skip it")
        self.controls[base + 6] = self.controls[base + 7] = row["id"]
        owner_icon = self._icon("person.fill", AppKit.NSMakeRect(44, 42, 14, 14), color)
        owner = self._field(row["owner"], AppKit.NSMakeRect(60, 40, 104, 18), base + 2, "Someone", color=color)
        due_icon = self._icon("calendar", AppKit.NSMakeRect(172, 42, 14, 14))
        due = self._field(row["due"], AppKit.NSMakeRect(188, 40, 86, 18), base + 3, "No date")
        caption = self._label("", 11, AppKit.NSFontWeightMedium)
        caption.setFrame_(AppKit.NSMakeRect(276, 41, 66, 16))
        status = self._label("", 11.5, dim=True)
        status.setFrame_(AppKit.NSMakeRect(346, 41, CARD_W - 346 - 12, 16))
        send = self._button("Send", "sendDraft:", AppKit.NSMakeRect(CARD_W - 12 - 70, 36, 70, 26), "paperplane", small=True)
        send.setTag_(base + 5)
        self.controls[base + 5] = row["id"]
        for v in (box, text, popup, done, skip, owner_icon, owner, due_icon, due, caption, status, send):
            card.addSubview_(v)
        doc.addSubview_(card)
        self.views[row["id"]] = {"box": box, "text": text, "owner": owner, "due": due, "popup": popup,
                                 "status": status, "send": send, "done": done, "skip": skip, "caption": caption,
                                 "card": card, "keys": [k for k, _l in popups], "state": None}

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

    def _status_line(self, row):
        """(text, colour) of the small line under an item: what was said, or how it went."""
        s = row["status"]
        if row["draft"]:
            return row["label"], AppKit.NSColor.systemOrangeColor()
        if s == "done":
            return row["label"], AppKit.NSColor.systemGreenColor()
        if s == "failed":
            return row["label"], AppKit.NSColor.systemRedColor()
        if s == "expired":
            return row["label"], AppKit.NSColor.systemOrangeColor()
        if s == "running":
            return "Working on it...", AppKit.NSColor.systemBlueColor()
        if s == "approved":
            return "Approved - waiting for the call to end", AppKit.NSColor.systemBlueColor()
        quote = row.get("quote") or ""
        return (f"“{quote}”" if quote else ""), AppKit.NSColor.secondaryLabelColor()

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
            finished = row["status"] == "done"
            v["done"].setHidden_(finished or not (row["selectable"] or row["can_send"]))
            v["skip"].setHidden_(finished or row["status"] == "running")
            text, color = self._status_line(row)
            v["status"].setStringValue_(text)
            v["status"].setTextColor_(color)
            v["status"].setToolTip_("\n".join(x for x in (text, row.get("quote")) if x))
            f = v["status"].frame()
            width = CARD_W - 346 - 12 - (78 if row["can_send"] else 0)
            v["status"].setFrame_(AppKit.NSMakeRect(f.origin.x, f.origin.y, width, f.size.height))
            v["send"].setHidden_(not row["can_send"])
            caption, cname = due_style(row["due"]) if row["due"] and not finished else ("", "secondary")
            v["caption"].setStringValue_(caption)
            v["caption"].setTextColor_({"red": AppKit.NSColor.systemRedColor(),
                                        "orange": AppKit.NSColor.systemOrangeColor()}.get(
                                            cname, AppKit.NSColor.secondaryLabelColor()))
            if finished:
                v["box"].setState_(1)
                v["box"].setContentTintColor_(AppKit.NSColor.systemGreenColor())
            else:
                v["box"].setContentTintColor_(AppKit.NSColor.controlAccentColor())
            if v["state"] != finished:                       # a row that just finished fades back, softly
                first = v["state"] is None
                v["state"] = finished
                target = 0.62 if finished else 1.0
                if first:
                    v["card"].setAlphaValue_(target)
                else:
                    self._animate(lambda t=target, c=v["card"]: c.animator().setAlphaValue_(t))
        if self.subtitle is not None:
            self.subtitle.setStringValue_(self._subtitle_text(rows))
        if self.progress_label is not None:
            done = sum(1 for r in rows if r["status"] == "done")
            left = len(rows) - done
            if rows and not left:
                self.progress_label.setStringValue_("All done")
                self.progress_label.setTextColor_(AppKit.NSColor.systemGreenColor())
            else:
                self.progress_label.setStringValue_(f"{left} to do" + (f"  ·  {done} done" if done else ""))
                self.progress_label.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        if self.notice_label is not None:
            self.notice_label.setStringValue_(self.model.notice[:110])

    def _animate(self, fn, duration=FADE):
        def changes(ctx) -> None:                    # (a value returned here raised, and fn ran a second time)
            ctx.setDuration_(duration)
            fn()
        try:
            AppKit.NSAnimationContext.runAnimationGroup_completionHandler_(changes, None)
        except Exception:
            fn()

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
        empty = not self.model.rows()                # a meeting with no items: say so, stay a little longer
        if not empty:
            self.model.notice = CLOSING_NOTICE
        if self.notice_label is not None:
            self.notice_label.setStringValue_(self.model.notice)
        if AppHelper is not None:
            AppHelper.callLater(CLOSE_EMPTY_AFTER if empty else CLOSE_AFTER, self._auto_close)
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
        def run():
            self.model.do_selected(lambda _l: self._to_main(self.render))
        if self._doing:
            return
        saving = self._commit_typing()
        if saving is None:
            run()
            self.render()
            return

        def after_the_edit():                    # a click leaves the field open: its words are saved first
            try:
                saving.join(10)
                if self._edit_ok and not saving.is_alive():
                    run()
            finally:
                self._doing = False
            self._to_main(self.render)
        self._doing = True
        self._last_thread = threading.Thread(target=after_the_edit, daemon=True, name="meeting-review-ui")
        self._last_thread.start()

    def _commit_typing(self):
        """End the edit of the field being typed in. -> the thread saving it, else None."""
        if self._editing_field() is None:
            return None
        before = self._last_thread
        self.panel.makeFirstResponder_(None)
        return self._last_thread if self._last_thread is not before else None

    def skip_selected(self):
        self._bg(self.model.skip_selected)

    def send_draft(self, item_id):
        self.model.send_draft(item_id, lambda _l: self._to_main(self.render))
        self.render()

    def mark_done(self, item_id):
        if item_id:
            self._bg(self.model.mark_done, [item_id])

    def skip_one(self, item_id):
        if item_id:
            self._bg(self.model.skip_ids, [item_id])

    # -- events ----------------------------------------------------------------------------------------------
    def id_for(self, control) -> str:
        return self.controls.get(int(control.tag()), "")

    def _row_base(self, control) -> int:
        return (int(control.tag()) // 10) * 10

    def pick_voice(self, sender):
        """The "Who is this?" button: a menu of the unnamed voices, each with a few of its words."""
        voices = self.model.unnamed_voices()
        if not voices:
            return
        menu = AppKit.NSMenu.alloc().init()
        for k, v in enumerate(voices):
            sample = v.get("sample") or ""
            title = f"{v['label']}: \u201c{sample}\u2026\u201d" if sample else v["label"]
            item = menu.addItemWithTitle_action_keyEquivalent_(title[:80], "voicePicked:", "")
            item.setTarget_(self.controller)
            item.setTag_(k)
        menu.popUpMenuPositioningItem_atLocation_inView_(None, AppKit.NSMakePoint(0, sender.frame().size.height),
                                                         sender)

    def ask_name(self, index: int):
        """A small question: the name of that voice. Answered, the work runs on a worker thread."""
        voices = self.model.unnamed_voices()
        if not 0 <= index < len(voices):
            return
        voice = voices[index]
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_(f"Who is {voice['label']}?")
        sample = voice.get("sample") or ""
        alert.setInformativeText_((f"They said: \u201c{sample}\u2026\u201d\n" if sample else "")
                                  + "Their lines and tasks in this meeting will use the name.")
        field = AppKit.NSTextField.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 240, 24))
        field.setPlaceholderString_("Name")
        alert.setAccessoryView_(field)
        alert.addButtonWithTitle_("Save")
        alert.addButtonWithTitle_("Cancel")
        alert.window().setInitialFirstResponder_(field)
        if int(alert.runModal()) != int(AppKit.NSAlertFirstButtonReturn):
            return
        name = str(field.stringValue()).strip()
        if not name:
            return

        def work():
            ok, _msg = self.model.name_voice(voice["label"], name)
            if not ok:
                self._to_main(AppKit.NSBeep)
        self._bg(work)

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
            self._edit_ok = ok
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
        fresh = not self.panel.isVisible()
        if fresh:
            self.panel.setAlphaValue_(0.0)
        self.panel.orderFrontRegardless()          # (not key: it must not take what is being typed in the call)
        if fresh:                                    # a soft fade in, like a native window appearing
            self._animate(lambda: self.panel.animator().setAlphaValue_(1.0), 0.2)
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
