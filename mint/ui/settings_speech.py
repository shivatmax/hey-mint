"""Settings ▸ Dictation: speech to text on this Mac (local_speech.py - Handy's engine and models) or Gemini.

- How you dictate (first): the dictate key, who writes it down (on this Mac / Gemini / automatic), the language,
  filler words, the live words, the AI clean-up.
- Words to spell exactly: names and jargon (used by both engines).
- More (rows that open in a sheet, or show inline with All settings):
  - Models on this Mac: the curated models with Handy's benchmark numbers - Download (and use), Use, Remove, Cancel,
    progress while downloading. A model another app (Handy) already downloaded shows "From Handy" and is used as is.
  - Meetings and helpers: who writes meeting transcripts; voice detection and speaker labels.
  - History: the latest dictations - copy, transcribe again, delete; how many to keep, keep the recordings or not,
    open the folder, clear it all.
"""

from __future__ import annotations

import subprocess
import threading
import time

import AppKit
from PyObjCTools import AppHelper

from mint.core import prefs

ENGINES = [("auto", "Automatic", ("sparkles", (0.55, 0.45, 0.95)), "On this Mac once a model is downloaded"),
           ("local", "On this Mac", ("laptopcomputer", (0.2, 0.75, 0.55)), "Private and instant, works offline"),
           ("gemini", "Gemini", ("cloud", (0.2, 0.6, 1.0)), "Sent to Google; tidied as you meant it")]
MEETINGS = [("auto", "Automatic", ("sparkles", (0.55, 0.45, 0.95)), "On this Mac once a model is downloaded"),
            ("local", "On this Mac", ("laptopcomputer", (0.2, 0.75, 0.55))),
            ("gemini", "Gemini", ("cloud", (0.2, 0.6, 1.0)))]
KEEP = [(0, "Keep none"), (5, "The last 5"), (20, "The last 20"), (50, "The last 50"), (200, "The last 200")]
_told = [0.0]


def facts() -> dict:
    """Settings' reader thread: model files, downloads, the engine, the history."""
    from mint.voice import dictation
    from mint.voice import local_speech
    return {"models": local_speech.status(), "engine_ok": local_speech.engine_available(),
            "engine_now": dictation.engine(), "history": dictation.history(12),
            "loaded": local_speech._engine.model_id, "handy_words": handy_words(), "local_ready": local_speech.ready()}


HANDY_SETTINGS = "~/Library/Application Support/com.pais.handy/settings_store.json"


def handy_words() -> list[str]:
    """The custom words in Handy's settings (if Handy is installed), to bring over."""
    import json
    import os
    try:
        with open(os.path.expanduser(HANDY_SETTINGS)) as handle:
            data = json.load(handle)
        words = (data.get("settings") or data).get("custom_words") or []
        return [str(w) for w in words if str(w).strip()][:200]
    except (OSError, ValueError, AttributeError):
        return []


def _add_words(win, words: list[str]) -> None:
    from mint.voice import speech_text
    current = speech_text.words_from(prefs.get("dictation_words"))
    prefs.set("dictation_words", ", ".join(speech_text.words_from(current + list(words))))
    win.refresh(keep_scroll=True)


def _size(n: int) -> str:
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.0f} MB"


_fn = {"state": ""}                # "" | "working" | "fixed" | "relogin" | "failed": the fn / Emoji row, after its button was clicked


def _fix_fn(win) -> None:
    """The one-click fix (only ever from the button): both commands run off the main thread, then the row updates."""
    from mint.voice import fn_key
    _fn["state"] = "working"

    def done(state: str) -> None:
        _fn["state"] = state                                     # fixed | relogin | failed
        AppHelper.callAfter(lambda: win.refresh(keep_scroll=True))
    fn_key.fix(done)
    win.refresh(keep_scroll=True)


def _fn_wanted() -> bool:
    from mint.voice import fn_key
    key = (prefs.get("shortcuts") or {}).get("dictate")
    return key == "fn" and (_fn["state"] in ("fixed", "relogin", "working", "failed") or fn_key.needs_fix(key))


def _fn_row(win, page) -> None:
    """fn is the dictation key but macOS also opens Emoji & Symbols on it: say so, with a Fix it button."""
    state = _fn["state"]
    if state == "fixed":
        win._row_badge(page, "fn is only for dictation", "Fixed ✓", "ok", "macOS no longer opens Emoji & Symbols on fn.", w=120)
        return
    if state == "relogin":
        win._row_badge(page, "fn is only for dictation", "Fixed", "ok",
                       "Fixed - takes effect after you log out and in.", w=120)
        return
    hint = ("Use fn only for dictation (macOS also opens emoji on fn): a tap of fn can open the emoji picker and the "
            "text goes in there instead.")
    if state == "failed":
        hint = "That didn't work: set System Settings ▸ Keyboard ▸ “Press 🌐 key to” to Do Nothing."
    working = state == "working"
    win._row_buttons(page, "fn also opens Emoji & Symbols",
                     [("Fixing…" if working else "Fix it", 100, (lambda: None) if working else (lambda: _fix_fn(win)), True)], hint)


def _redraw(win, later: bool = False) -> None:
    """Draw the Dictation page again - or, from a More… sheet, the sheet (and the page behind it, once it closes)."""
    parent = getattr(win, "parent", None)
    if parent is None:
        if win.page_key == "speech":
            win.refresh(keep_scroll=True)
        return
    if win.panel is not None:
        win.refresh(keep_scroll=True)
        if later:                                  # the sheet's facts come a moment after the change
            AppHelper.callLater(1.5, lambda: win.panel is not None and win.refresh(keep_scroll=True))


def _facts_for(p, facts: dict) -> dict:
    """A More… sheet shows the page's newest facts (a download that has just moved on), not the ones it opened with."""
    if getattr(p.owner, "parent", None) is None:
        return facts
    got = p.owner._facts("speech")
    return got[1] if got and got[0] else facts


def _key_name() -> str:
    key = (prefs.get("shortcuts") or {}).get("dictate") or "fn"
    return str(key).replace("_", " ").replace("+", " + ")


def _open_folder() -> None:
    from mint.voice import dictation
    subprocess.Popen(["open", str(dictation.RECORDINGS if dictation.RECORDINGS.exists() else dictation.HISTORY.parent)])


def _model_in_use(facts: dict) -> str:
    models = [m for m in facts.get("models", []) if not m.get("role")]
    using = [m["name"] for m in models if m.get("selected") and m.get("installed")]
    have = sum(1 for m in models if m.get("installed"))
    return (f"In use: {using[0]}. " if using else "None downloaded yet. ") + f"{have} of {len(models)} on this Mac."


def page(win, page, facts: dict) -> None:
    from mint.voice import local_speech
    from mint.voice import speech_text
    name = prefs.name()

    def changed():
        win.refresh(keep_scroll=True)

    if _fn_wanted():
        page.section("The fn key")
        _fn_row(win, page)
        page.end()

    # --- what most people change first: the key, who writes it down, the language, the words ---
    page.section("How you dictate")
    key = _key_name()
    win._row_buttons(page, "Dictate key", [("Change…", 90, lambda: win.select("shortcuts"))],
                     f"Hold {key} and talk; let go and it's typed where your cursor is.")
    now = facts.get("engine_now")
    if now == "local" and not facts.get("local_ready"):
        page.text("Set to this Mac, but no model is downloaded yet: open Models on this Mac below and download one "
                  "(your voice is never sent to Gemini instead).", size=12, alpha=0.85)
    else:
        page.text(("Dictation is written down on this Mac: nothing you say leaves it." if now == "local" else
                   "Dictation is written down by Gemini (Google)." + (" Download a model below to keep it on this "
                                                                      "Mac." if facts.get("engine_ok") else "")),
                  size=12, alpha=0.7)
    win._row_popup(page, "dictation_engine", "Written down by", ENGINES, w=220, on_change=changed)
    win._row_popup(page, "speech_language", "Language you speak", local_speech.LANGUAGES,
                   "Detect it: the model works it out. Pick one when it guesses wrong (English-only models ignore "
                   "this).", w=200)
    win._row_switch(page, "speech_fillers", "Skip “um” and “uh”",
                    "Filler words are dropped, and a word said three times in a row becomes one.")
    win._row_switch(page, "dictation_live_text", "Show the words as you speak",
                    "A small panel under the notch shows what's heard while you talk. With Gemini as the writer, a "
                    "short clip goes to Gemini about once a second for it. ✕ or Esc throws it away.")
    win._row_switch(page, "dictation_ai_tidy", "Also clean it up with AI",
                    "On this Mac's text: Gemini fixes punctuation and your corrections (“Friday - no, Thursday”). "
                    "Sends the text, not your voice.")
    page.end()

    page.section("Words to spell exactly")
    win._row_text(page, "dictation_words", "Names, product words, jargon", "Brightlane, Ishaan, Rohan",
                  "Comma-separated. Near-misses are corrected (“Bright Lane” → “Brightlane”), in both engines.",
                  w=280)
    handy = facts.get("handy_words") or []
    mine = {w.lower() for w in speech_text.words_from(prefs.get("dictation_words"))}
    missing = [w for w in handy if w.lower() not in mine]
    if missing:
        win._row_buttons(page, f"Handy has {len(missing)} more", [("Add them", 100, lambda: _add_words(win, missing))],
                         ", ".join(missing[:12]) + ("…" if len(missing) > 12 else ""))
    page.end()

    # --- the rest: opens in a sheet (or shows here with All settings) ---
    page.section("More")
    win._more(page, "Models on this Mac", lambda p: _models_rows(p, facts), _model_in_use(facts) +
              " Download, switch or remove the speech models.", "Show…")
    win._more(page, "Meetings and helpers", lambda p: _meetings_rows(p, facts, name),
              "Who writes meeting transcripts, plus voice detection and speaker labels.", "Show…")
    rows = facts.get("history") or []
    win._more(page, "History", lambda p: _history_rows(p, facts),
              f"{len(rows)} recent dictations. Copy, transcribe again, delete, or choose how many to keep."
              if rows else "No dictations yet. How many to keep, and the recordings.", "Show…")
    page.end()


def _models_rows(p, facts: dict) -> None:
    """Rows for the open card: the speech models (Download / Use / Remove / Cancel, progress)."""
    win = p.owner
    facts = _facts_for(p, facts)

    def changed():
        _redraw(win, later=True)
    if not facts.get("engine_ok"):
        p.text("The speech engine (transcribe-cpp) isn't installed in this copy of Mint - the app from the "
               "download has it; a source install: pip install transcribe-cpp.", size=12, alpha=0.7)
    for row in [m for m in facts.get("models", []) if not m.get("role")]:
        _model_row(win, p, row, facts, changed)
    p.text("From Handy's catalog (github.com/cjpais/Handy). Errors: words wrong per 100 (FLEURS test). Speed: times "
           "faster than you talk, on a laptop GPU. Downloads come from Hugging Face.", size=11, alpha=0.6)


def _meetings_rows(p, facts: dict, name: str) -> None:
    win = p.owner
    facts = _facts_for(p, facts)

    def changed():
        _redraw(win, later=True)
    win._row_popup(p, "meeting_transcriber", "Meeting transcripts", MEETINGS,
                   f"Recorded meetings are written down here, or by Gemini. {name}'s notes are written on your "
                   "Claude plan with Think with Claude on (Settings ▸ AI models & agents), else by Gemini.", w=220)
    helpers = [m for m in facts.get("models", []) if m.get("role")]
    if helpers:
        p.text("Helpers for meetings: voice detection and speaker labels.", size=12, alpha=0.7)
    for row in helpers:
        _model_row(win, p, row, facts, changed)


def _history_rows(p, facts: dict) -> None:
    win = p.owner
    facts = _facts_for(p, facts)

    def changed():
        _redraw(win, later=True)
    win._row_popup(p, "dictation_history_keep", "Keep", KEEP, w=160, on_change=changed)
    win._row_switch(p, "dictation_keep_audio", "Keep the recordings",
                    "So a dictation can be transcribed again with another model. On this Mac only; recordings are "
                    "deleted after 30 days (the text stays).")
    rows = facts.get("history") or []
    if not rows:
        p.text("No dictations yet. Hold fn and talk - let go and it's typed where your cursor is.", size=12,
               alpha=0.6)
    for row in rows:
        _history_row(win, p, row, facts, changed)
    win._row_buttons(p, "All of it", [("Open folder", 100, _open_folder), ("Clear history", 110, lambda: _clear(win))])


def _model_row(win, page, row: dict, facts: dict, changed) -> None:
    from mint.voice import local_speech
    job = row.get("job") or {}
    state = job.get("state", "")
    bits = [row["blurb"]]
    if not row.get("role"):
        errors = ", ".join(f"{code} {value:g}%" for code, value in row.get("errors", {}).items())
        bits.append(f"{row['langs_label']} · {_size(row['size'])} · errors {errors} · {row['speed']:g}× speed")
    else:
        bits.append(_size(row["size"]))
    if state == "downloading":
        done, total = job.get("done", 0), job.get("total") or row["size"]
        bits.append(f"Downloading… {int(100 * done / max(1, total))}% of {_size(total)}")
    elif state == "verifying":
        bits.append("Checking the download…")
    elif state == "failed":
        bits.append(f"Download failed: {job.get('error', '')}")
    elif row.get("shared"):
        bits.append("Using the copy Handy downloaded")
    title = row["name"] + ("  ✓ in use" if row.get("selected") and row.get("installed") and not row.get("role")
                           else "")
    buttons = []

    def go(model_id=row["id"], use=not row.get("role")):
        local_speech.download(model_id, on_change=lambda: _tick(win, model_id, use))
        changed()

    def use(model_id=row["id"]):
        prefs.set("speech_model", model_id)
        if local_speech._engine.model_id and local_speech._engine.model_id != model_id:
            local_speech._engine.unload()
        changed()

    def remove(model_id=row["id"], label=row["name"]):
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_(f"Remove {label}?")
        alert.setInformativeText_(f"Frees {_size(row['size'])}. You can download it again any time.")
        alert.addButtonWithTitle_("Remove")
        alert.addButtonWithTitle_("Cancel")
        if alert.runModal() == AppKit.NSAlertFirstButtonReturn:
            def run():                          # (it may wait for a download to stop: never on the main thread)
                said = local_speech.remove(model_id)
                print(f"  [speech model: {said}]", flush=True)

                def after():
                    if said.startswith("Still"):
                        note = AppKit.NSAlert.alloc().init()
                        note.setMessageText_(said)
                        note.runModal()
                    _redraw(win)
                AppHelper.callAfter(after)
            threading.Thread(target=run, daemon=True, name="speech-remove").start()

    if state in ("downloading", "verifying"):
        buttons.append(("Cancel", 80, lambda m=row["id"]: (local_speech.cancel(m), changed())))
    elif not row.get("installed"):
        buttons.append(("Try again" if state == "failed" else "Download", 100, go, True))
    else:
        if not row.get("role") and not row.get("selected"):
            buttons.append(("Use", 64, use, True))
        if not row.get("shared"):
            buttons.append(("Remove", 80, remove))
    if not facts.get("engine_ok") and not row.get("installed"):
        buttons = []
    win._row_buttons(page, title, buttons, ". ".join(b.rstrip(".") for b in bits if b) + ".")


def _tick(win, model_id: str, use: bool) -> None:
    """A download's progress (its thread): the page again, at most once a second; done and wanted -> in use."""
    from mint.voice import local_speech
    finished = not local_speech.downloading(model_id)
    if finished and use and local_speech.path(model_id) is not None:
        prefs.set("speech_model", model_id)
    if not finished and time.monotonic() - _told[0] < 1.0:
        return
    _told[0] = time.monotonic()
    AppHelper.callAfter(lambda: _redraw(win, later=True))


def _history_row(win, page, row: dict, facts: dict, changed) -> None:
    from mint.voice import dictation
    from mint.voice import local_speech
    when = time.strftime("%-d %b, %H:%M", time.localtime(row.get("at", 0)))
    how = (f"{(local_speech.entry(row.get('model', '')) or {}).get('name', row.get('model', ''))}, "
           f"{row.get('ms', 0)} ms" if row.get("engine") == "local" else "Gemini")
    text = row.get("text") or (f"Failed: {row['error']}" if row.get("error") else "(nothing recognised)")
    hint = (text if len(text) <= 220 else text[:217] + "…") + f"   - {row.get('seconds', 0):g} s, {how}"
    buttons = []
    if row.get("text"):
        buttons.append(("Copy", 60, lambda t=row["text"]: _copy(t)))
    if row.get("audio") and local_speech.ready():
        buttons.append(("Again", 64, lambda at=row["at"]: _again(win, at)))
    buttons.append(("Delete", 64, lambda at=row["at"]: (dictation.forget(at), changed())))
    win._row_buttons(page, ("★ " if row.get("starred") else "") + when, buttons, hint)


def _copy(text: str) -> None:
    board = AppKit.NSPasteboard.generalPasteboard()
    board.clearContents()
    board.setString_forType_(text, AppKit.NSPasteboardTypeString)


def _again(win, at: float) -> None:
    from mint.voice import dictation

    def run():
        try:
            dictation.again(at)
        except Exception as error:
            print(f"  [dictation: transcribing again failed: {str(error)[:120]}]", flush=True)
        AppHelper.callAfter(lambda: _redraw(win, later=True))
    threading.Thread(target=run, daemon=True, name="dictation-again").start()


def _clear(win) -> None:
    from mint.voice import dictation
    alert = AppKit.NSAlert.alloc().init()
    alert.setMessageText_("Clear the dictation history?")
    alert.setInformativeText_("Every dictation's text and recording on this Mac is deleted. This can't be undone.")
    alert.addButtonWithTitle_("Clear")
    alert.addButtonWithTitle_("Cancel")
    if alert.runModal() == AppKit.NSAlertFirstButtonReturn:
        dictation.forget(None)
        _redraw(win, later=True)
