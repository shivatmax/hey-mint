# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint's on-screen presence: a menu bar item, the floating HUD, and the
on-screen effects.

The Cocoa run loop owns the main thread; the asyncio session runs on a worker
thread and calls into `Presence`, which hops to the main thread as needed.
"""

from __future__ import annotations

import logging
import subprocess
import threading
import time

import AppKit
import objc
from PyObjCTools import AppHelper

from mint.core import hotkeys, parts, prefs
from mint.ui import effects
from mint.ui.hud import HUD
from mint.ui.menubar import (  # noqa: F401 - the face moved to menubar.py
    IDLE,
    VOICE_OFF,
    ANSWER, DOT, DOT_AT, FACE, FACES, GLYPHS, LABELS, RUNNING, STOP, FaceView, face_image, recent_menu)

log = logging.getLogger("mint.ui.presence")

LITE_LOOK_EVERY = 30.0      # seconds between full looks at what Mint Lite owns (see watch_lite)
# The menu bar face (FACES, face_image, FaceView) lives in menubar.py: Mint Lite draws it too.


THEME_NAMES = {"mint": "Mint", "blue": "Classic blue", "aurora": "Aurora", "sunset": "Sunset",
               "rose": "Rose", "mono": "Mono"}
POSITION_NAMES = {"top-right": "Top right", "top-left": "Top left", "top-center": "Top centre",
                  "bottom-right": "Bottom right", "bottom-left": "Bottom left"}
TOGGLES = (("face", "Face on the orb"), ("word_animation", "Word-by-word captions"),
           ("cursor_effects", "On-screen effects (sparks, ripples, highlights)"),
           ("listen_while_working", "Listen while working"),
           ("cute_agents", "Cute critter helpers (sub-agents)"),
           ("cute_effects", "Cute action flourishes"),
           ("auto_emotions", "Expressions during conversation"),
           ("notch_mode", "Dynamic Island at the notch"),
           ("share_visible", "Visible in screen sharing"))


def _status_bar():
    return AppKit.NSStatusBar.systemStatusBar()


class _Handler(AppKit.NSObject):
    """Target for menu items, and delegate that refreshes the menu as it opens."""

    def initWithOwner_(self, owner):
        self = objc.super(_Handler, self).init()
        if self is None:
            return None
        self.owner = owner
        return self

    def fire_(self, sender):
        self.owner._menu_action(str(sender.representedObject()))

    def menuNeedsUpdate_(self, menu):
        self.owner._fill_menu(menu)

    def poll_(self, timer):
        prefs.check_file()
        try:
            self.owner.watch_lite()
            if self.owner._lite_has_menubar():       # what Mint Lite's menu shows (written only when it changes)
                from mint.app import outcomes
                outcomes.publish()
        except Exception:
            pass
        try:
            from mint.tools import automations
            if automations.flag_differs():          # Mint Lite's menu paused / resumed everything by the flag file
                threading.Thread(target=automations.follow_flag, daemon=True, name="pause-flag").start()
        except Exception:
            pass


POLL_EVERY = 6.0


class Presence:
    """Menu bar item, HUD and effects. Safe to call from any thread."""

    def __init__(self, wake_word: str = "hey_mint", hands_free: bool = True,
                 show_hud: bool = True, log_path: str | None = None) -> None:
        self.wake_word = wake_word.replace("_", " ")
        self.hands_free = hands_free
        self.hud = HUD() if show_hud else None
        self.log_path = log_path
        self.callbacks: dict[str, callable] = {}
        self._item = None
        self._view = None                  # FaceView of our own item (None while Lite owns the menu bar icon)
        self._flash = None                 # (face, until): "done" / "error" for a moment
        self._lite_owned = frozenset()
        self._push_lock = threading.Lock()
        self._face_want = None
        self._face_sent = None             # the face Lite was last told
        self._pushing = False
        self._state = "starting"
        self._note = ""
        self._hotkeys = None

    # --- construction (main thread) ------------------------------------------

    def build(self) -> None:
        self._handler = _Handler.alloc().initWithOwner_(self)
        self._look_for_lite()
        self._sync_item()
        self._observe_lite()
        prefs.on_change(lambda key, value: key in ("menubar_face", "menubar_icon")
                        and AppHelper.callAfter(self._sync_item))
        self.callbacks.setdefault("log", self._open_log)
        self.callbacks.setdefault("settings", self._open_settings)
        self.callbacks.setdefault("customize_notch", lambda: self.fire("open_settings", "notch_board"))

        if self.hud is not None:
            self.hud.fire = self.fire
            self.hud.menu_factory = self._settings_menu
            self.hud.build()
        effects.fx.build()
        self.register_shortcuts()
        # Hand edits to settings.json, Lite's pause flag and Lite coming or going apply within POLL_EVERY seconds
        # (it was 2: a wake-up and three file looks, all day).
        AppKit.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            POLL_EVERY, self._handler, "poll:", None, True).setTolerance_(POLL_EVERY / 2)

    # --- the menu bar item: Mint Lite's when it runs (menubar.py), this one only as the fallback ------------------------

    def _lite_has_menubar(self) -> bool:
        return "menubar" in getattr(self, "_lite_owned", frozenset())

    def _observe_lite(self) -> None:
        """Mint Lite says "the icon is mine" the moment it shows it: drop our fallback then, not at the next 2 s poll."""
        from Foundation import NSDistributedNotificationCenter, NSOperationQueue
        self._lite_observer = NSDistributedNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
            "local.mint.lite-owns-menubar", None, NSOperationQueue.mainQueue(), lambda _note: self._lite_took_menubar())

    def _lite_took_menubar(self) -> None:
        from mint.app import lite_client
        self._lite_owned = frozenset(self._lite_owned) | (lite_client.owned_jobs() & {"menubar"})
        self._face_sent = None
        self._sync_item()

    def _sync_item(self) -> None:
        """Main thread: this Mint has its own menu bar item only when the user wants one (pref menubar_icon) and no live
        Lite owns it - never two icons (Lite's announcement removes ours at once; the 2 s poll is the backstop). Lite owns it: its face follows this Mint's state through `_push_face`."""
        want = prefs.get("menubar_icon") is not False and not self._lite_has_menubar()
        if want and self._item is None:
            from mint.app import lite_client
            if "menubar" in lite_client.owned_jobs():       # a Lite published it since our last look: never two icons
                self._lite_owned = frozenset(self._lite_owned) | {"menubar"}
                return self._apply_face()
            bar = _status_bar()
            self._item = bar.statusItemWithLength_(AppKit.NSVariableStatusItemLength)
            self._item.button().setTitle_(GLYPHS["starting"])
            self._item.button().setToolTip_(prefs.name())
            self._view = FaceView(self._item.button())
            menu = AppKit.NSMenu.alloc().init()
            menu.setAutoenablesItems_(False)
            menu.setDelegate_(self._handler)
            self._fill_menu(menu)
            self._item.setMenu_(menu)
        elif not want and self._item is not None:
            _status_bar().removeStatusItem_(self._item)
            self._item = self._view = None
        self._apply_face()

    def _push_face(self, state: str) -> None:
        """Tell Lite (which draws the one menu bar icon) what this Mint is doing. Any thread; the newest state wins and
        one worker sends it, so a burst of changes is one or two small socket calls."""
        with self._push_lock:
            self._face_want = state
            if self._pushing or state == self._face_sent:
                return
            self._pushing = True
        threading.Thread(target=self._push_loop, daemon=True, name="menubar-face").start()

    def refresh_usage(self) -> None:
        """From the 2 s poll (no timer of its own): while Lite draws the icon, write the usage line again when the last one is
        a minute old - the file is only trusted for ten minutes, so an idle Mint keeps it fresh. A thread: it reads caches
        but is not for the main thread."""
        if self._lite_has_menubar() and time.monotonic() - getattr(self, "_usage_at", -1e9) >= 60:
            threading.Thread(target=self._push_usage, daemon=True, name="usage-line").start()

    def _push_usage(self) -> None:
        """Write the plan-usage line (from agent_checks' cache, no network) where Lite's menu reads it, at most once a minute."""
        now = time.monotonic()
        if now - getattr(self, "_usage_at", -1e9) < 60:
            return
        self._usage_at = now
        try:
            from mint.app import lite_client
            from mint.tools import agent_checks
            lite_client.write_usage(agent_checks.limits_line(live=False, fetch_account=False))
        except Exception:
            log.debug("usage line", exc_info=True)

    def _push_loop(self) -> None:
        import os

        from mint.app import lite_client
        self._push_usage()
        while True:
            with self._push_lock:
                want = self._face_want
                if want == self._face_sent:
                    self._pushing = False
                    return
            answer = lite_client.request("face", 1.0, state=want, pid=os.getpid())
            with self._push_lock:
                if not answer.get("ok"):
                    self._pushing = False              # Lite is busy or gone: the next change (or its return) tries again
                    return
                self._face_sent = want

    def register_shortcuts(self) -> None:
        """(Re)register the global shortcuts from settings.json."""
        if self._hotkeys is None:
            self._hotkeys = hotkeys.HotKeys()
        self._hotkeys.clear()
        self._look_for_lite()
        keys = prefs.get("shortcuts")
        if self._hotkeys.register(keys.get("toggle", ""), lambda: self.fire("console")):
            print(f"  [shortcut: {hotkeys.display(keys['toggle'])} opens and closes {prefs.name()}]", flush=True)
        if keys.get("close"):
            self._hotkeys.register(keys["close"], lambda: self.fire("dismiss"))
        if prefs.voice() and keys.get("talk") and self._hotkeys.register(keys["talk"], lambda: self.fire("wake")):
            print(f"  [shortcut: {hotkeys.display(keys['talk'])} - talk to {prefs.name()} without the wake word]",
                  flush=True)
        self._register_talk_hold(keys)
        if keys.get("clipboard") and "clipboard_key" not in self._lite_owned and parts.on("clipboard"):
            from mint.app import lite_client
            from mint.ui import clipboard_window

            def toggle_clipboard():
                if not lite_client.owns("clipboard_key"):     # (Lite came back since: its window answers this key)
                    clipboard_window.toggle()
            if self._hotkeys.register(keys["clipboard"], toggle_clipboard):
                print(f"  [shortcut: {hotkeys.display(keys['clipboard'])} opens the clipboard]", flush=True)
        if keys.get("hide") and self.hud is not None and self._hotkeys.register(keys["hide"], self.hud.toggle_hidden):
            print(f"  [shortcut: {hotkeys.display(keys['hide'])} hides or shows {prefs.name()}]", flush=True)
        if "files" not in self._lite_owned and parts.on("files"):
            from mint.app import lite_client
            from mint.tools import file_ops

            def gated(call):
                def run():
                    if not lite_client.owns("files"):         # (Lite came back since: its keys answer these)
                        call()
                return run

            for name, call, what in (("files", file_ops.hotkey, "the File actions wheel"),
                                     ("files_all", file_ops.hotkey_all, "the File actions full card")):
                if keys.get(name) and self._hotkeys.register(keys[name], gated(call)):
                    print(f"  [shortcut: {hotkeys.display(keys[name])} - {what}]", flush=True)
        self._register_dictation(keys)

    def _register_talk_hold(self, keys: dict) -> None:
        """Hold to talk: listen while held (no wake word), act when let go. fn+⌃ by default (a chord of modifiers),
        or any key combo."""
        if getattr(self, "_talk_chord", None) is not None:
            self._talk_chord.stop()
            self._talk_chord = None
        key = str(keys.get("talk_hold") or "") if prefs.voice() else ""
        press, release = (lambda: self.fire("talk_hold")), (lambda: self.fire("talk_release"))
        if hotkeys.is_chord(key):
            from mint.voice import dictation
            # Recording starts as the keys go down, before the hold is sure: no first word lost.
            self._talk_chord = hotkeys.ModifierChord(key, press, release, on_down=dictation.talk.begin,
                                                     speech=str(keys.get("dictate") or ""),
                                                     on_drop=dictation.talk.end)
            self._talk_chord.start()
        elif not (key and self._hotkeys.register(key, press, on_release=release)):
            return
        print(f"  [shortcut: hold {hotkeys.display(key)} and talk to {prefs.name()} - let go and it works on it]",
              flush=True)

    def _look_for_lite(self) -> None:
        """What Mint Lite (the small helper the Ear keeps running) does now: it owns the dictation key and the clipboard
        (history, window, shortcut) while alive; this Mint does those jobs only as the fallback when Lite is gone, so they
        never stop working - and steps aside when Lite is back (watch_lite below)."""
        from mint.app import lite_client
        self._lite_owned = lite_client.owned_jobs()
        self._lite_pid = int((lite_client.read_owner() or {}).get("pid") or 0)
        self._lite_look = (lite_client.pid_stamp(), time.monotonic())

    def _register_dictation(self, keys: dict) -> None:
        """Dictation (dictation.py): hold the key to dictate at the cursor, tap it twice for hands-free."""
        from mint.app import lite_client
        from mint.voice import dictation
        if getattr(self, "_dictation_hold", None) is not None:
            self._dictation_hold.stop()
            self._dictation_hold = None
        if not parts.on("speech"):
            dictation.switched_off()
            return
        if "dictation" in self._lite_owned:
            print("  [dictation: Mint Lite owns the key]", flush=True)
            return
        from mint.ui import fn_offer
        from mint.voice import fn_key
        fn_key.OFFER_HOOK = fn_offer.hook           # the picker opened after an fn tap: offer the one-click fix
        self._dictation_hold = dictation.register(keys, self._hotkeys,
                                                  guard=lambda: not lite_client.owns_dictation())

    def watch_lite(self) -> None:
        """From the 2 s settings poll: one stat of lite.pid; a full look when it was replaced or removed, and every 30 s
        (a Lite that was killed leaves its file behind). The shortcuts move to whoever owns them now."""
        from mint.app import lite_client
        self.refresh_usage()
        if self._lite_has_menubar() and (self._face_want is None or self._face_sent != self._face_want):
            self._apply_face()                     # a push that failed (Lite busy) is tried again here
        stamp, looked = getattr(self, "_lite_look", (None, 0.0))
        now = time.monotonic()
        current = lite_client.pid_stamp()
        dead = self._lite_has_menubar() and bool(getattr(self, "_lite_pid", 0)) and not lite_client.alive(self._lite_pid)
        if current == stamp and now - looked < LITE_LOOK_EVERY and not dead:
            return                                 # (a killed Lite is found here, by one kill(pid, 0) per poll - not 30 s later)
        was = getattr(self, "_lite_owned", frozenset())
        self._lite_look = (current, now)
        if current != stamp:
            self._face_sent = None                 # a new Lite (even one owning the same jobs) knows nothing of our state yet
        if lite_client.owned_jobs() != was:
            self.register_shortcuts()
            self._sync_item()
        elif current != stamp:
            self._apply_face()

    # --- menus --------------------------------------------------------------------

    def _row(self, menu, title, action=None, enabled=True, key="", checked=None):
        item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            title, "fire:" if action else None, key)
        item.setEnabled_(enabled)
        if action:
            item.setTarget_(self._handler)
            item.setRepresentedObject_(action)
        if checked is not None:
            item.setState_(AppKit.NSControlStateValueOn if checked else AppKit.NSControlStateValueOff)
        menu.addItem_(item)
        return item

    def _submenu(self, menu, title):
        item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, None, "")
        sub = AppKit.NSMenu.alloc().initWithTitle_(title)
        sub.setAutoenablesItems_(False)
        item.setSubmenu_(sub)
        menu.addItem_(item)
        return sub

    def _add_settings(self, menu) -> None:
        """What changes from minute to minute: the microphone and spoken replies (with voice off, the way back to it). Everything you set once
        (voice lock, theme, position, the orb's looks, the notch, screen sharing) lives in Settings."""
        if prefs.voice():
            self._row(menu, "Microphone", "toggle:mic", checked=bool(prefs.get("mic")))
            self._row(menu, "Spoken replies", "toggle:voice", checked=bool(prefs.get("voice")))
        else:
            self._row(menu, "Turn voice on", "voice_on")
        hidden = bool(getattr(self.hud, "hidden", False))
        key = (prefs.get("shortcuts") or {}).get("hide") or ""
        self._row(menu, ("Show " if hidden else "Hide ") + prefs.name()
                  + (f"  ({hotkeys.display(key)})" if key else ""), "hide")
        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        if prefs.get("notch_mode") and prefs.get("notch_boards_on") is not False:
            self._row(menu, "Customize notch", "customize_notch")
        self._row(menu, "Settings", "open_settings", key=",")

    def _settings_menu(self):
        menu = AppKit.NSMenu.alloc().init()
        menu.setAutoenablesItems_(False)
        if prefs.voice():
            self._row(menu, "Go to sleep", "sleep")
            menu.addItem_(AppKit.NSMenuItem.separatorItem())
        self._add_settings(menu)
        return menu

    def _fill_menu(self, menu) -> None:
        menu.removeAllItems()
        label = LABELS.get(self._state, self._state) if prefs.voice() or self._state not in IDLE else VOICE_OFF
        self._row(menu, f"{label} — {self._note}" if self._note else label, enabled=False)
        if self.hands_free and prefs.voice():
            self._row(menu, f'Say "{self.wake_word}" to wake', enabled=False)
        from mint.app import outcomes, questions
        if outcomes.running() or self._state in RUNNING:
            self._row(menu, STOP, "stop_all")
        if questions.waiting(guard=True):
            self._row(menu, ANSWER, "answer")
        if outcomes.recent():
            recent_menu(menu, lambda m, title, hook: self._row(m, title, hook or "", enabled=bool(hook)),
                        outcomes.menu_rows(), True)
        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        shortcut = hotkeys.display(prefs.get("shortcuts").get("toggle", ""))
        self._row(menu, "Open chat" + (f"   {shortcut}" if shortcut else ""), "console")
        if prefs.voice():
            self._row(menu, "Wake now", "wake")
            self._row(menu, "Go to sleep", "sleep")
        try:
            from mint.tools import automations
            if automations.halted():
                self._row(menu, "Paused — Resume everything", "halt:off")
            else:
                self._row(menu, "Pause everything", "halt:on")
        except Exception:
            pass
        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        try:
            from mint.tools import meetings
            if meetings.is_recording():
                seconds = int(meetings.elapsed())
                self._row(menu, f"● Stop recording ({seconds // 60}:{seconds % 60:02d})", "meeting:stop")
            elif parts.on("meetings"):
                self._row(menu, "Record meeting", "meeting:start")
            if parts.on("meetings"):
                self._row(menu, "Meeting notes", "meeting:folder")
            if parts.on("clipboard"):
                clip_key = hotkeys.display(prefs.get("shortcuts").get("clipboard", ""))
                self._row(menu, "Clipboard" + (f"  {clip_key}" if clip_key else ""), "clipboard:open")
        except Exception:
            pass
        try:
            from mint.tools import agent_checks
            usage = agent_checks.limits_line()          # Claude's / Codex's plan limits, percent used
            if usage:
                menu.addItem_(AppKit.NSMenuItem.separatorItem())
                self._row(menu, "Usage used:  " + usage, enabled=False)
        except Exception:
            pass
        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        self._add_settings(menu)
        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        self._row(menu, f"What {prefs.name()} can do", "onboarding:tour")
        self._row(menu, "Welcome tour", "onboarding:show")
        self._row(menu, "Grant Accessibility", "grant")
        self._row(menu, "Forget conversations and memories", "forget")
        if self.log_path:
            self._row(menu, "Open log", "log")
        self._row(menu, "Report a problem", "report:open")
        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        from mint.app import power
        if power.can_restart():
            self._row(menu, f"Restart {prefs.name()}", "power:restart")
        self._row(menu, f"Quit {prefs.name()}", "quit", key="q")

    def _menu_action(self, action: str) -> None:
        """Main thread. Settings change at once; everything else goes to callbacks."""
        kind, _, value = action.partition(":")
        if kind == "toggle":
            prefs.toggle(value)
        elif kind == "voice_on":
            prefs.hear_again()
        elif kind == "theme":
            prefs.set("theme", value)
        elif kind == "position":
            prefs.set("position", value)
        elif kind == "meeting" and value == "folder":
            from mint.ui import meeting_notes_window  # the Notes window: meetings and minutes by day
            meeting_notes_window.open_notes()
        elif kind == "meeting":
            self.fire(f"meeting_{value}")
        elif kind == "clipboard":
            from mint.ui import clipboard_window
            clipboard_window.open_anywhere()
        elif kind == "report":
            from mint.app import report
            report.open_issue()
        elif kind == "onboarding":
            from mint.ui import onboarding
            if value == "tour":
                onboarding.show_tour()
            else:
                onboarding.onboarding.show()
        elif kind == "halt":
            from mint.tools import automations  # stops running jobs: off the main thread
            threading.Thread(target=automations.halt, args=(value == "on", "menu"), daemon=True).start()
        elif kind == "brain":
            from mint.ui import brain as brain_window
            brain_window.open_window(value or "skills")
        elif action == "power:restart":
            from mint.app import power
            power.restart("menu")
        else:
            self.fire(action)

    def fire(self, action: str, *args) -> None:
        """Run a callback. UI actions stay on the main thread; the rest get a thread."""
        if action == "console" and self.hud is not None:
            AppHelper.callAfter(self._toggle_console)
            return
        if action == "console_open" and self.hud is not None:
            AppHelper.callAfter(self._open_console)            # open it; never close one that is already open
            return
        if action == "answer":
            from mint.ui import answer_window
            AppHelper.callAfter(answer_window.show)
            return
        if action == "result":
            from mint.app import outcomes
            outcomes.show_again()
            return
        if action == "hide" and self.hud is not None:
            self.hud.toggle_hidden()                 # main thread inside
            return
        callback = self.callbacks.get(action)
        if callback:
            threading.Thread(target=callback, args=args, daemon=True).start()

    def _open_console(self) -> None:
        if not self.hud.console_open:
            self._toggle_console()

    def _toggle_console(self) -> None:
        opening = not self.hud.console_open
        self.hud.toggle_console()
        callback = self.callbacks.get("console_opened" if opening else "console_closed")
        if callback:
            threading.Thread(target=callback, daemon=True).start()

    def _open_log(self) -> None:
        if self.log_path:
            subprocess.run(["open", "-a", "Console", self.log_path], check=False)

    def _open_settings(self) -> None:
        prefs.write_full()      # every setting spelled out, so there is something to edit
        subprocess.run(["open", "-e", str(prefs.PATH)], check=False)

    # --- public API (any thread) ------------------------------------------------

    def on(self, action: str, callback) -> None:
        self.callbacks[action] = callback

    def set_state(self, state: str, note: str = "") -> None:
        self._state, self._note = state, note
        try:
            from mint.ui import sfx
            sfx.set_state(state, note)     # sounds keep out of the microphone while listening
        except Exception:
            pass
        AppHelper.callAfter(self._apply_face)
        if self.hud is not None:
            self.hud.set_state(state, note)

    # --- the menu bar face (main thread) ---------------------------------------------

    def flash_face(self, face: str, seconds: float = 3.0) -> None:
        """Show "done" or "error" on the menu bar face for a moment, then the state again. Any thread."""
        import time
        self._flash = (face, time.monotonic() + seconds)
        AppHelper.callAfter(self._apply_face)
        AppHelper.callLater(seconds + 0.05, self._apply_face)

    def _apply_face(self) -> None:
        state = self._state
        if self._flash is not None:
            if time.monotonic() < self._flash[1]:
                state = self._flash[0]
            else:
                self._flash = None
        if self._lite_has_menubar():
            self._push_face(state)                 # Lite draws it
        elif self._view is not None:
            self._view.apply(state)

    def set_paused(self, paused: bool) -> None:
        self.set_state("paused" if paused and prefs.voice() else "sleeping" if paused or self.hands_free else "awake")
        if self.hud is not None:
            self.hud.refresh()

    def refresh(self) -> None:
        if self.hud is not None:
            self.hud.refresh()

    def close_console(self) -> None:
        if self.hud is not None:
            AppHelper.callAfter(self.hud.close_console)

    # Captions and activity, forwarded to the HUD.
    def user_said(self, text: str, new_turn: bool = False) -> None:
        if self.hud is not None:
            self.hud.user_said(text, new_turn)

    def assistant_said(self, text: str, new_turn: bool = False) -> None:
        if self.hud is not None:
            self.hud.assistant_said(text, new_turn)

    def reply_done(self) -> None:
        """Mint's reply is complete: what it says next is another one (its own bubble)."""
        if self.hud is not None:
            self.hud.reply_done()

    def job(self, key, words: str, state: str) -> None:
        """A job Mint works on by itself started or ended (nudge.on_job): a line in the chat. Any thread."""
        if self._chat() is not None:
            self._chat().job(key, words, state)

    def action(self, text: str) -> None:
        if self.hud is not None:
            self.hud.action(text)

    def activity_start(self, name: str, args: dict) -> None:
        if self.hud is not None:
            self.hud.activity_start(name, args)

    def activity_note(self, name: str, text: str, key: int | None = None) -> None:
        """A live progress line for the running step `name` (connector_agent's reads). Any thread."""
        if self.hud is not None:
            self.hud.activity_note(name, text, key)

    def activity_end(self, name: str, ok: bool) -> None:
        if not ok:
            self.flash_face("error", 2.5)
        if self.hud is not None:
            self.hud.activity_end(name, ok)

    def needs_screen(self, name: str) -> bool:
        return self.hud.needs_screen(name) if self.hud is not None else False

    def stopped(self) -> None:
        if self.hud is not None:
            self.hud.stopped()

    def show_chat(self, want: bool) -> None:
        if self.hud is not None:
            self.hud.show_chat(want)

    # --- chat: clear, summarise, new session ---------------------------------------
    def _chat(self):
        return self.hud.chat if self.hud is not None and getattr(self.hud, "_built", False) else None

    def chat_reset(self, note: str = "") -> None:
        if self._chat() is not None:
            AppHelper.callAfter(self._chat().reset, note)

    def chat_clear(self) -> None:
        if self._chat() is not None:
            AppHelper.callAfter(self._chat().clear)

    def chat_note(self, text: str) -> None:
        if self._chat() is not None:
            self._chat().note(text)

    def chat_card(self, text: str) -> None:
        if self._chat() is not None:
            AppHelper.callAfter(lambda: self._chat()._add("summary", text))

    def chat_transcript(self) -> str:
        """Blocking; call from a worker thread."""
        if self._chat() is None:
            return ""
        from mint.screen.ground import _on_main
        return _on_main(self._chat().transcript)

    def celebrate(self) -> None:
        self.flash_face("done", 3.0)
        if self.hud is not None:
            self.hud.celebrate()

    def new_exchange(self) -> None:
        if self.hud is not None:
            self.hud.new_exchange()

    def set_level(self, level: float) -> None:
        if self.hud is not None:
            self.hud.set_level(level)

    def progress(self, done: int, total: int, label: str = "") -> None:
        if self.hud is not None:
            self.hud.progress(done, total, label)


def run_cocoa(build) -> None:
    """Start the Cocoa app on the current (main) thread and never return."""
    app = AppKit.NSApplication.sharedApplication()
    # Accessory: a menu bar item with no Dock icon and no main window.
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)
    _edit_keys(app)
    build()
    from mint.tools import keyboard_layout
    keyboard_layout.prime()
    AppHelper.runEventLoop(installInterrupt=True)


def _edit_keys(app) -> None:
    """A hidden Edit menu so ⌘V, ⌘C, ⌘X, ⌘A and ⌘Z work in Mint's text fields (editmenu.py, shared with Mint Lite)."""
    from mint.ui import editmenu
    editmenu.install(app)


def quit_app() -> None:
    AppHelper.callAfter(lambda: AppKit.NSApplication.sharedApplication().terminate_(None))
