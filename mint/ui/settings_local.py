# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings ▸ AI models & agents ▸ Without Gemini: where Mint runs, one button for everything that needs, and the
choices - which brain, which voice (the ears are Mint Dictation's speech model).

`facts` is read on Settings' reader thread; downloads tell the page about themselves (_moved, once a second at most).
"""

from __future__ import annotations

import logging
import threading
import time

import AppKit
from PyObjCTools import AppHelper

from mint.core import prefs

log = logging.getLogger("mint.settings")

WHERE = [("", "Gemini, or this Mac without a key"), ("gemini", "Gemini"), ("mac", "This Mac - free, private")]
HELLO = "Hi, this is how I sound. What shall we do first?"
_told = [0.0]


def gb(size: float) -> str:
    return f"{size / 1e9:.1f} GB" if size >= 1e9 else f"{size / 1e6:.0f} MB"


def facts() -> dict:
    from mint.app import local_live
    from mint.core import local_brain
    from mint.voice import local_voice
    return {"supported": local_brain.supported(), "here": local_live.chosen(), "ready": local_live.ready(),
            "setup": local_live.setup(), "brains": local_brain.status(), "voice": local_voice.selected(),
            "natural": {"ready": local_voice.ready(), "size": local_voice.size(), "job": local_voice.job(),
                                                              "partial": local_voice.partial()},
            "memory": local_brain.mac_gb(), "web": local_brain.for_web()}


def section(win, page, facts: dict) -> None:
    win._anchor(page, "local")
    page.section("Without Gemini", icon=("laptopcomputer", (0.2, 0.72, 0.6)))
    if not facts["supported"]:
        page.text("Running without Gemini needs a Mac with Apple silicon (M1 or later).", size=12)
        page.end()
        return
    win._row_popup(page, "runs_on", "Mint runs on", WHERE,
                   "On this Mac: no key and no account. It listens, thinks and speaks here; only a web search or the "
                   "weather goes out, and what you give to an agent, your own plan or your own models. It opens apps and sites, answers, sets timers and reminders. Long jobs go better with Gemini.", w=250)
    _setup_row(win, page, facts)
    if facts["here"] or prefs.get("runs_on") == "mac" or any(b["installed"] or b.get("partial") for b in facts["brains"]):
        for row in facts["brains"]:
            _brain_row(win, page, row, facts)
        _voice_rows(win, page, facts)
    page.end("The models are open ones, loaded while you talk to Mint and let go after. When memory gets short, they go first.")


def _setup_row(win, page, facts: dict) -> None:
    setup = facts["setup"]
    if setup["state"] in ("downloading", "verifying"):
        done = int(100 * setup["done"] / max(1, setup["total"]))
        words = "Checking the download…" if setup["state"] == "verifying" else f"{done}% of {gb(setup['total'])}"
        win._row_buttons(page, "Getting what it needs", [("Cancel", 80, lambda: _then(win, _cancel))], words)
    elif setup["missing"]:
        failed = f"Download failed: {setup['error']}. " if setup["error"] else ""
        win._row_buttons(page, "Get what it needs", [("Try again" if failed else "Download", 110, lambda: _then(win, _get(win)), True)],
                         f"{failed}{' and '.join(setup['missing'])}: {gb(setup['total'])}, once.")
    elif facts["here"]:
        win._row_badge(page, "Ready", "On this Mac", "ok")


def _get(win):
    def go() -> None:
        from mint.app import local_live
        local_live.get(lambda: _moved(win))
    return go


def _cancel() -> None:
    from mint.app import local_live
    local_live.cancel()


def _brain_row(win, page, row: dict, facts: dict) -> None:
    from mint.core import local_brain
    job, ident = row["job"], row["id"]
    bits = [row["blurb"], f"{gb(row['size'])} to download, about {row['gb']:g} GB of memory while it thinks"]
    if not row["suits"]:
        bits.append(f"Made for Macs with {row['mac']} GB or more; this one has {facts['memory']}")
    buttons = []
    if job.get("state") in ("downloading", "verifying"):
        bits = [f"Downloading… {int(100 * job['done'] / max(1, job['total']))}%"]
        buttons.append(("Cancel", 80, lambda: _then(win, lambda: local_brain.cancel(ident))))
    elif not row["installed"]:
        buttons.append(("Resume" if row.get("partial") else "Download", 100, lambda: _then(win, lambda: _fetch(win, ident))))
        if row.get("partial"):
            bits.append(f"{gb(row['partial'])} of it is here already")
            buttons.append(("Delete", 80, lambda: _then(win, lambda: local_brain.remove(ident))))
    else:
        if not row["selected"] and not row.get("web"):
            buttons.append(("Talk with it", 104, lambda: _then(win, lambda: prefs.set("local_brain", ident)), True))
        buttons.append(("Remove", 80, lambda: _remove(win, row["name"], row["size"], lambda: local_brain.remove(ident))))
    used = "  ✓ in use" if row["selected"] or ident == facts.get("web") else "  ✓ for work in apps" if row.get("apps") else ""
    win._row_buttons(page, f"{'For websites' if row.get('web') else 'Brain'}: {row['name']}" + (used if row["installed"] else ""), buttons,
                     " ".join(bit if bit.endswith((".", "%")) else f"{bit}." for bit in bits))


def _fetch(win, ident: str) -> None:
    """Get a brain. The first one is the one Mint thinks with, whichever it is."""
    from mint.core import local_brain
    if local_brain.talks(ident) and not local_brain.ready() and not local_brain.downloading(local_brain.selected()):
        prefs.set("local_brain", ident)
    local_brain.download(ident, lambda: _moved(win))


def voices(natural: bool) -> list[tuple[str, str]]:
    from mint.voice import local_voice
    own = [("", "The most natural one here"), ("mac", "Your Mac's own voice")]
    return own + ([(f"supertonic:{name}", f"{'Woman' if name[0] == 'F' else 'Man'} {name[1]} - {tone}")
                   for name, tone in local_voice.NATURAL] if natural else [])


def speaking(win, page, facts: dict) -> None:
    """Voice ▸ Speaking when Mint runs here."""
    page.section("Voice", icon=("laptopcomputer", (0.2, 0.72, 0.6)))
    _voice_rows(win, page, facts)
    page.end("Mint runs on this Mac, so it speaks with a voice from here. Gemini's voices come back with Gemini: "
             "AI models & agents ▸ Without Gemini.")


def _voice_rows(win, page, facts: dict) -> None:
    from mint.voice import local_voice
    natural, job = facts["natural"], facts["natural"]["job"]
    if natural["ready"]:
        win._row_popup(page, "local_voice", "Voice", voices(True),
                       "The natural voices speak 31 languages; your Mac's own voice takes over for the others, and when "
                       "memory is short.", w=250)
    if job.get("state") in ("downloading", "verifying"):
        win._row_buttons(page, "Natural voices", [("Cancel", 80, lambda: _then(win, local_voice.cancel))],
                         f"Downloading… {int(100 * job['done'] / max(1, job['total']))}%.")
    elif not natural["ready"]:
        begun = [("Delete", 80, lambda: _then(win, local_voice.remove))] if natural.get("partial") else []
        win._row_buttons(page, "Natural voices",
                         [("Resume" if begun else "Download", 100, lambda: _then(win, lambda: local_voice.download(lambda: _moved(win)))), *begun],
                         f"Ten natural voices in 31 languages ({gb(natural['size'])}). Without them Mint uses your Mac's own "
                         "voice, the lightest choice.")
    else:
        win._row_buttons(page, "Natural voices", [("Remove", 80, lambda: _remove(win, "the natural voices", natural["size"], local_voice.remove))],
                         "Supertonic 3 by Supertone, under the OpenRAIL-M licence: tell people when a recording you share is "
                         "a made voice.")
    win._row_buttons(page, "How it sounds", [("▶ Listen", 90, lambda: listen(HELLO))])


def listen(text: str, voice: str | None = None, done=None) -> None:
    """Say it with the chosen voice, off the main thread. done(error or None) on the main thread."""
    def work() -> None:
        import tempfile
        import wave

        from mint.voice import local_voice, voices
        problem = None
        try:
            sound = b"".join(local_voice.speak(text, "en", voice))
            path = tempfile.NamedTemporaryFile(prefix="mint-voice-", suffix=".wav", delete=False).name
            with wave.open(path, "wb") as out:
                out.setnchannels(1)
                out.setsampwidth(2)
                out.setframerate(local_voice.RATE)
                out.writeframes(sound)
            AppHelper.callAfter(voices.play, path, prefs.get("output_device") or "")
        except Exception as error:
            log.warning("voice sample: %s", error)
            problem = str(error)
        if done is not None:
            AppHelper.callAfter(done, problem)
    threading.Thread(target=work, daemon=True, name="local-voice-sample").start()


def _remove(win, label: str, size: int, work) -> None:
    alert = AppKit.NSAlert.alloc().init()
    alert.setMessageText_(f"Remove {label}?")
    alert.setInformativeText_(f"Frees {gb(size)}. You can download it again any time.")
    alert.addButtonWithTitle_("Remove")
    alert.addButtonWithTitle_("Cancel")
    if alert.runModal() == AppKit.NSAlertFirstButtonReturn:
        _then(win, work)


def _then(win, work) -> None:
    """Do it off the main thread, then draw the page again."""
    def run() -> None:
        try:
            work()
        except Exception:
            log.exception("settings: without Gemini")
        AppHelper.callAfter(_redraw, win)
    threading.Thread(target=run, daemon=True, name="settings-local").start()


def _moved(win) -> None:
    """A download moved on (its own thread)."""
    from mint.app import local_live
    if local_live.setup()["state"] in ("downloading", "verifying") and time.monotonic() - _told[0] < 1.0:
        return
    _told[0] = time.monotonic()
    AppHelper.callAfter(_redraw, win)


def _redraw(win) -> None:
    if win.window is not None and win.page_key in ("models", "speaking"):
        win.refresh(keep_scroll=True)
