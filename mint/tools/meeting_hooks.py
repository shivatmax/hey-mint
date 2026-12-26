# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Meetings v2 hooks, called from meetings.py: rules, calendar, live suggestions, speakers, action items, review.

Kept out of meetings.py so Mint Lite (which imports meetings for detection and recording) pays for none of this
until a meeting actually happens. Each step is optional and failure-tolerant: a missing or failing piece never costs
the recording or the notes. What needs the speech model, the models or the connectors runs in a worker process.
"""

from __future__ import annotations

import datetime as dt
import fcntl
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from mint.tools import meetings as M

V2_EVENT_KEYS = ("id", "title", "start", "end", "attendees", "organizer", "url", "external")


def _v2(name: str):
    """A meetings-v2 module (it sits in this module's package), or None."""
    try:
        import importlib
        return importlib.import_module(f"{__package__}.{name}")
    except Exception:
        M.log.info("%s is not available", name, exc_info=True)
        return None


def _v2_pref(key: str, default):
    try:
        from mint.core import prefs
        value = prefs.get(key)
    except Exception:
        return default
    return default if value is None else value


def record_mode(app: str, audit: bool = True) -> str:
    """For a call `app` holds the mic in: "auto" (record), "ask" (offer) or "never" - the user's rule for the app or
    site and the calendar event (meeting_rules.py), else the old switches meeting_auto_record / meeting_offer."""
    legacy = ("auto" if _v2_pref("meeting_auto_record", False) else
              "ask" if _v2_pref("meeting_offer", True) is not False else "never")
    rules = _v2("meeting_rules")
    if rules is None:
        return legacy
    try:
        if rules.is_ignored(app):
            return "never"                       # the user said this app is not a meeting
        key = rules.key_for(app, None)
        context = _v2("meeting_context")
        if not ((_v2_pref("meeting_rules", {}) or {}).get(key) or _v2_pref("meeting_event_rules", [])):
            return v2_external_ask(legacy, context)
        mode = rules.decide(key, context.event_now() if context is not None else None)
        if audit:
            rules.audit({"auto": "auto_started", "never": "skipped"}.get(mode, "offered"), key, app, mode)
        return mode
    except Exception:
        M.log.info("meeting rule", exc_info=True)
        return v2_external_ask(legacy, _v2("meeting_context"))


def v2_external_ask(mode: str, context) -> str:
    """Recording by itself becomes asking when the calendar event has people from outside (meeting_external_ask,
    on unless turned off) - the same consent rule meeting_rules.decide applies."""
    if mode != "auto" or context is None or _v2_pref("meeting_external_ask", True) is False:
        return mode
    try:
        event = context.event_now()
    except Exception:
        return mode
    return "ask" if event and event.get("external") else mode


def _v2_at_start(meta: dict) -> None:
    """The calendar event now and the record rule of the call's app or site, into a new meeting's meta."""
    try:
        call = M.on_call()
    except Exception:
        call = {}
    event = None
    context = _v2("meeting_context")
    if context is not None:
        try:
            event = context.event_now()
        except Exception:
            M.log.info("calendar event", exc_info=True)
    if event:
        meta["event"] = {k: event.get(k) for k in V2_EVENT_KEYS}
    rules = _v2("meeting_rules")
    if rules is None:
        return
    try:
        if call.get("app"):
            key = rules.key_for(call.get("app"), None)
            meta.update(app=key, rule=rules.decide(key, event))
        else:
            meta["rule"] = "manual"
    except Exception:
        M.log.info("meeting rule", exc_info=True)


def _v2_spawn(command: str, folder: Path):
    """A detached worker (`live` / `review`) for a meeting folder, logging where the notes worker logs."""
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONPATH=os.pathsep.join(p for p in sys.path if p))
    out = M.logs.open_capped(M.worker_log())
    try:
        proc = subprocess.Popen([sys.executable, "-m", M.worker_module(), command, str(folder)], stdin=subprocess.DEVNULL,
                                stdout=out, stderr=out, env=env, cwd=str(M.config.PROJECT_ROOT), start_new_session=True)
    finally:
        out.close()
    threading.Thread(target=proc.wait, daemon=True, name=f"meeting-{command}-wait").start()   # no zombie
    return proc


def _v2_live_start(rec: dict, folder: Path) -> None:
    """In-call suggestions ("create a ticket?" - "OK, do it"): a worker beside Mint Lite, or a thread in the full Mint."""
    if _v2_pref("meeting_live", True) is False:
        return
    try:
        if M.LITE:
            rec["live_proc"] = _v2_spawn("live", folder)
            return
        live = _v2("meeting_live")
        if live is not None:
            live.start(folder)
    except Exception:
        M.log.info("live suggestions", exc_info=True)


def _v2_active_start(rec: dict, folder: Path) -> None:
    """Who the call window shows speaking, for naming voices afterwards: Google Meet in Chrome (meeting_active,
    `meeting_speaker_timeline`) or the Zoom, Teams and Webex apps (meeting_ax, the preview `meeting_speaker_timeline_apps`).
    Each switch is its own."""
    try:
        active = _v2("meeting_active") if _v2_pref("meeting_speaker_timeline", True) is not False else None
        if active is not None and active.wanted(M.on_call()):
            try:
                tabs = M._read_tabs("Google Chrome")
                known = [str(((M._read_meta(folder).get("event") or {}).get("url")) or "")]
                hint_url, hint_title = active.hint_for(tabs, known)
            except Exception:
                hint_url = hint_title = ""
            sampler = active.Sampler(folder, rec.get("started") or time.time(), hint_url=hint_url,
                                     hint_title=hint_title)
            rec["active"] = sampler
            sampler.start()
            _v2_stopped_meanwhile(rec, sampler)
            return
        _v2_ax_start(rec, folder)
    except Exception:
        M.log.info("speaker timeline", exc_info=True)


def _v2_stopped_meanwhile(rec: dict, sampler) -> None:
    """The recording was stopped between the check that started this reader and its start: nobody else would stop it."""
    if rec.get("stopping"):
        rec.pop("active", None)
        sampler.stop()


def _v2_ax_start(rec: dict, folder: Path) -> None:
    """Zoom, Teams or Webex app: note who the call window shows speaking (meeting_ax, Accessibility). Nothing starts
    unless Mint already has the permission; it is never asked for during a call."""
    if _v2_pref("meeting_speaker_timeline_apps", False) is not True:
        return                                  # a preview, off until the user turns it on: nothing runs
    try:
        ax = _v2("meeting_ax")
        if ax is None:
            return
        try:
            from mint.core import prefs
            pref_name = str(prefs.get("user_name") or "")
        except Exception:
            pref_name = ""
        try:
            meta = M._read_meta(folder)
        except Exception:
            meta = {}
        mine = ax.own_names(prefs_name=pref_name, meta=meta)
        sampler = ax.sampler_for(M.on_call(), folder, rec.get("started") or time.time(), my_names=mine)
        if sampler is not None:
            rec["active"] = sampler
            sampler.start()
            _v2_stopped_meanwhile(rec, sampler)
    except Exception:
        M.log.info("native speaker timeline", exc_info=True)


def _v2_active_stop(rec: dict) -> None:
    sampler = rec.pop("active", None)
    if sampler is not None:
        try:
            sampler.stop()
        except Exception:
            M.log.info("speaker timeline", exc_info=True)


def _v2_live_stop(rec: dict) -> None:
    proc = rec.pop("live_proc", None)
    try:
        if proc is not None:
            proc.terminate()                    # (it also ends by itself once the recording is over)
            return
        live = sys.modules.get(f"{__package__}.meeting_live")
        if live is not None and rec.get("folder") is not None:
            live.stop(rec["folder"], wait=False)
    except Exception:
        M.log.info("stopping live suggestions", exc_info=True)


def _v2_name_speakers(folder: Path, meta: dict, report: dict) -> bool:
    """Before the notes: voices Mint knows (stable labels of a local transcript only), then the calendar's attendees
    where the talk makes it clear - never a guess. True when transcript.md changed."""
    changed = False
    if _v2("meeting_speakers").load(folder):
        return False             # the voices of the whole call were named from evidence while transcribing
    voices = _v2("meeting_voices") if _v2_pref("meeting_voice_profiles", True) is not False else None
    if voices is not None:
        try:
            changed = bool(voices.label_meeting(folder, engine=report.get("engine"))) or changed
        except Exception:
            M.log.info("known voices", exc_info=True)
    context = _v2("meeting_context")
    if context is not None and (meta.get("event") or {}).get("attendees"):
        try:
            changed = bool(context.name_speakers(folder)) or changed
        except Exception:
            M.log.info("speaker names", exc_info=True)
    return changed


def _v2_learn_voices(folder: Path, meta: dict) -> None:
    if meta.get("status") not in ("done", "partial") or _v2_pref("meeting_voice_profiles", True) is False:
        return
    voices = _v2("meeting_voices")
    if voices is not None:
        try:
            voices.learn(folder, engine=meta.get("engine"))
        except Exception:
            M.log.info("learning voices", exc_info=True)


def _v2_after_notes(folder: Path, meta: dict) -> None:
    """Notes written: when (for held approvals), the search index and memory, the action items, the approvals given
    during the call, the day's minutes."""
    if meta.get("status") not in ("done", "partial"):
        return
    try:
        fresh = M._read_meta(folder) or dict(meta)       # (an unreadable meta.json is not replaced by a bare one)
        fresh.pop("folder", None)
        fresh["finished"] = meta["finished"] = dt.datetime.now().isoformat(timespec="seconds")
        M._write_meta(folder, fresh)
    except Exception:
        M.log.info("finished time", exc_info=True)
    steps = (("meeting_context", "index"), ("meeting_context", "remember"), ("meeting_items", "extract"))
    # (approvals given during the call run after the announcement: _v2_review / the review process)
    for module, name in steps:
        found = _v2(module)
        if found is None:
            continue
        try:
            getattr(found, name)(folder)
        except Exception:
            M.log.info("%s.%s", module, name, exc_info=True)
    minutes = _v2("minutes")
    if minutes is not None:
        try:
            minutes.update_day(dt.date.fromisoformat(str(meta.get("started") or "")[:10]))
        except Exception:
            M.log.info("minutes", exc_info=True)
    ask = _v2("meeting_ask")        # last: embeddings are a slow, optional nicety (time-boxed) - never before the minutes
    if ask is not None:
        try:
            ask.embed_in_background(folder)     # a thread: "Notes ready", the review and the lock never wait for it
        except Exception:
            M.log.info("meeting_ask.embed_meeting", exc_info=True)


def _v2_has_items(folder: Path, held: bool = False) -> bool:
    """Items to review - or with held=True, approvals given during the call ("OK, do it") still waiting to run."""
    items = _v2("meeting_items")
    try:
        rows = items.items(folder) if items is not None else []
        if held:
            return any(i.get("status") == "approved" and i.get("hold") == "call_end" for i in rows)
        return any(i.get("status") in ("suggested", "approved", "failed") for i in rows)
    except Exception:
        return False


def _v2_run_held(review, folder: Path) -> None:
    try:
        for line in review.run_held(folder):
            print(f"  [meeting] {line[:160]}", flush=True)
    except Exception:
        M.log.info("held approvals", exc_info=True)


def _v2_review(folder: Path) -> None:
    """Full Mint: the review panel for the meeting's action items (a thread: extraction may ask a model)."""
    review = _v2("meeting_review")
    if review is None:
        return

    def go():
        _v2_run_held(review, folder)             # approvals from the call first - even with the panel turned off
        try:
            if _v2_pref("meeting_review_panel", True) is not False and _v2_has_items(folder):
                review.open_review(folder)
        except Exception:
            M.log.info("review panel", exc_info=True)
    threading.Thread(target=go, daemon=True, name="meeting-review").start()


def _v2_spawn_review(folder: Path) -> None:
    """Notes worker (Mint Lite's): the review panel runs in its own small process, so the connectors it may use to do
    the items never load into Lite."""
    panel = _v2_pref("meeting_review_panel", True) is not False and _v2_has_items(folder)
    if not (panel or _v2_has_items(folder, held=True)):
        return
    try:
        _v2_spawn("review", folder)
    except Exception:
        M.log.info("review worker", exc_info=True)


def _v2_running(folder: Path) -> bool:
    """An item of this meeting is being done right now (its thread lives in the review process). A "running" item
    left by a process that died is stale after RUNNING_STALE and does not count."""
    items, review = _v2("meeting_items"), _v2("meeting_review")
    try:
        return items is not None and review is not None and any(
            i.get("status") == "running" and review._age(i) < review.RUNNING_STALE for i in items.items(folder))
    except Exception:
        return False


def _v2_receipts_pending(folder: Path) -> bool:
    review = _v2("meeting_review")
    try:
        return review is not None and review.receipts_pending(folder)
    except Exception:
        return False


REVIEW_MAX = 3 * 3600.0          # a review panel nobody closes: its process ends after this


def _v2_worker(command: str, folder: Path) -> int:
    """`live <folder>`: in-call suggestions until the recording ends. `review <folder>`: the action-items panel in a
    small window-only app that quits when the panel closes."""
    if command == "live":
        live = _v2("meeting_live")
        return live.run_worker(folder) if live is not None else 1
    M.WORKER = False                             # this one shows a window
    import AppKit
    from PyObjCTools import AppHelper
    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)
    review = _v2("meeting_review")
    if review is None:
        return 1
    held = open(folder / ".review.lock", "a")      # one review process per meeting (a retry spawns another)
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print(f"  [meeting review: {folder.name} is already open]", flush=True)
        return 0
    _v2_run_held(review, folder)                    # approved during the call ("OK, do it"): done now
    if _v2_pref("meeting_review_panel", True) is False:
        return 0
    said = review.open_review(folder)
    print(f"  {time.strftime('%H:%M:%S')} [meeting review: {folder.name}] {said[:160]}", flush=True)
    if "review panel" not in said:
        return 0                                 # nothing to review, or a notification stood in for the panel
    started = time.time()

    def watch():
        seen = False
        while time.time() - started < REVIEW_MAX:
            time.sleep(2)
            window = sys.modules.get(next((n for n in sys.modules if n.endswith("meeting_review_window")), ""))
            showing = bool(getattr(window, "_open", None)) if window is not None else False
            closed = getattr(window, "closed_once", None) if window is not None else None
            if showing:
                seen = True
            elif seen or (closed is not None and closed.is_set()) or time.time() - started > 120:
                break                                # closed - or it never managed to open
        while time.time() - started < REVIEW_MAX and (_v2_running(folder) or _v2_receipts_pending(folder)):
            time.sleep(2)                            # closed mid-action: let a send finish and its receipt be written
        try:
            fcntl.flock(held, fcntl.LOCK_UN)         # a later review of this meeting may open now
        except OSError:
            pass
        AppHelper.callAfter(AppHelper.stopEventLoop)
        AppHelper.callAfter(AppHelper.stopEventLoop)
    threading.Thread(target=watch, daemon=True, name="meeting-review-watch").start()
    AppHelper.runEventLoop(installInterrupt=True)
    return 0
