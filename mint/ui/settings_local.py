# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings ▸ AI models & agents ▸ What Mint runs on ▸ This Mac: one button for everything that needs, one for the models
that work in apps and on websites, and a sheet to choose every model by hand (the ears are Mint Dictation's speech model).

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

HELLO = "Hi, this is how I sound. What shall we do first?"
_told = [0.0]
_move_here: list = [None]    # not None: Mint moves to this Mac as soon as the download is done (the look-out that waits for it)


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


def rows(win, page, facts: dict) -> None:
    """Under the This Mac card: only what is still to do or to choose, in the card that is open."""
    if not setup_row(win, page, facts):
        if facts["setup"]["state"] not in ("downloading", "verifying"):
            kept_row(win, page, facts)                         # (another model may be here: talk with that one instead)
        return
    _hands_row(win, page, facts)
    win._row_buttons(page, "Models", [("Choose", 90, lambda: open_models(win))], hint=_models_words(facts))
    if facts["here"] and prefs.assistant() and prefs.voice():
        win._row_buttons(page, "Voice", [("▶ Listen", 90, lambda: listen(HELLO)),
                                         ("Choose", 90, lambda: win.select("speaking"))],
                         hint=dict(voices(True)).get(prefs.get("local_voice") or "", "The most natural one here") + ".")


def kept_row(win, page, facts: dict) -> None:
    """Models that take up room here while Mint doesn't run on them: to pick or remove. No row when there are none."""
    here = [b for b in facts["brains"] if b["installed"]]
    natural = facts["natural"]
    begun = natural.get("partial") or any(b.get("partial") for b in facts["brains"] if not b["installed"])
    if here or natural["ready"] or begun:
        words = ", ".join([b["name"] for b in here] + (["natural voices"] if natural["ready"] else []))
        win._row_buttons(page, "Models on this Mac", [("Choose", 90, lambda: open_models(win))],
                         hint=f"{words[:1].upper()}{words[1:]}." if words else "A download that was begun.")


def setup_row(win, page, facts: dict) -> bool:
    """The one download that running here needs, and how far it is. -> False while something is missing."""
    setup = facts["setup"]
    if setup["state"] in ("downloading", "verifying"):
        done = int(100 * setup["done"] / max(1, setup["total"]))
        words = "Checking the download…" if setup["state"] == "verifying" else f"{done}% of {gb(setup['total'])}."
        if _move_here[0]:
            words += " Mint moves to this Mac by itself when it is done."
        win._row_buttons(page, "Getting what it needs", [("Cancel", 80, lambda: _then(win, _cancel))], words)
        return False
    if setup["missing"]:
        failed = f"The download stopped: {setup['error']}. " if setup["error"] else ""
        win._row_buttons(page, "One download first", [("Try again" if failed else "Download", 110,
                                                       lambda: _then(win, _get(win)), True)],
                         f"{failed}{' and '.join(setup['missing'])}, {gb(setup['total'])}, once."
                         + ("" if facts["here"] else " Mint moves to this Mac when it is done."))
        return False
    return True


def _hands(facts: dict) -> list[dict]:
    """The models that do jobs in apps and on websites, the best ones for this Mac: [the one for apps, the one for
    websites] (a Mac with 8 GB has only the second)."""
    suits = [b for b in facts["brains"] if b["suits"]]
    return [kind[-1] for kind in ([b for b in suits if b.get("apps")], [b for b in suits if b.get("web")]) if kind]


def _hands_row(win, page, facts: dict) -> None:
    """Jobs in apps and on websites need models of their own: one button gets those this Mac can run. No row once they
    are here."""
    from mint.core import local_brain
    wanted = _hands(facts)
    left = [b for b in wanted if not b["installed"]]
    if not left:
        return
    title = "Jobs in your apps and on websites" if any(b.get("apps") for b in wanted) else "Short jobs on websites"
    going = [b for b in left if b["job"].get("state") in ("downloading", "verifying")]
    if going:
        done, total = (sum(b["job"].get(key) or 0 for b in going) for key in ("done", "total"))
        win._row_buttons(page, title, [("Cancel", 80, lambda: _then(win, lambda: [local_brain.cancel(b["id"]) for b in going]))],
                         f"Downloading… {int(100 * done / max(1, total))}% of {gb(total)}.")
        return
    error = next((str(b["job"].get("error")) for b in left if b["job"].get("state") == "failed"), "")
    win._row_buttons(page, title, [("Try again" if error else "Add", 90,
                                    lambda: _then(win, lambda: [_fetch(win, b["id"]) for b in left]))],
                     (f"The download stopped: {error}. " if error else "") + ("Mint finds the button and fills in the form by itself. "
                                                                      if any(b.get("apps") for b in wanted) else "A few clicks at a time. ") +
                     f"{gb(sum(b['size'] for b in left))} more, once.")


def _models_words(facts: dict) -> str:
    """Which model does what now."""
    here = {b["id"]: b["name"] for b in facts["brains"] if b["installed"]}
    words = [f"{b['name']} thinks" for b in facts["brains"] if b["selected"] and b["id"] in here]
    apps = next((b["name"] for b in facts["brains"] if b.get("apps") and b["id"] in here), "")
    if apps and f"{apps} thinks" not in words:
        words.append(f"{apps} works in apps")
    if facts.get("web") in here:
        words.append(f"{here[facts['web']]} works on websites")
    return (", ".join(words) + "." if words else "Which one thinks and which one works on websites.")


def open_models(win, present: bool = True):
    """Every model for this Mac: which one thinks, the ones for websites, the voices."""
    from mint.ui import settings_sheets

    def build(sheet, page) -> None:
        got = sheet._facts("models")
        if not got or not got[0]:
            page.section()
            page.text("One moment…" if got is None else got[1])
            page.end()
            return
        facts = got[1]["local"]
        page.section("Thinks and talks", icon=("brain.head.profile.fill", (0.2, 0.72, 0.6)))
        for row in (b for b in facts["brains"] if not b.get("web")):
            _brain_row(sheet, page, row, facts)
        page.end()
        page.section("Works on websites", icon=("globe", (0.2, 0.72, 0.6)))
        for row in (b for b in facts["brains"] if b.get("web")):
            _brain_row(sheet, page, row, facts)
        page.end()
        page.section("Voice", icon=("speaker.wave.2.fill", (0.2, 0.72, 0.6)))
        _voice_rows(sheet, page, facts)
        page.end("The models are open ones, loaded while you talk to Mint and let go after. When memory gets short, they go "
                 "first.")
    return settings_sheets.open_sheet(win, "Models on this Mac", build, width=640, present=present)


def _get(win):
    def go() -> None:
        from mint.app import local_live
        local_live.get(lambda: _moved(win))
        coming(win)
    return go


def _cancel() -> None:
    from mint.app import local_live
    stay()
    local_live.cancel()


def stay() -> None:
    """The user picked Gemini meanwhile: a download that is under way goes on, and Mint doesn't move when it is done."""
    _move_here[0] = None


def coming(win) -> None:
    """This Mac was picked, and what it needs is on its way (from this page, its sheet, the welcome window or Dictation):
    Mint moves when it is here."""
    me = _move_here[0] = object()
    threading.Thread(target=_arrive, args=(win, me), daemon=True, name="settings-move-here").start()


def _arrive(win, me) -> None:
    """Wait for the download that `me` looks out for; then Mint moves, unless it was cancelled, it failed, or the user
    picked again."""
    from mint.app import local_live
    quiet = 0
    while _move_here[0] is me and quiet < 2 and not local_live.ready():      # (2: one part is done, the next one begins)
        time.sleep(1.0)
        quiet = 0 if local_live.setup()["state"] in ("downloading", "verifying") else quiet + 1
    if _move_here[0] is not me:
        return
    if local_live.ready():
        prefs.set("runs_on", "mac")
    _move_here[0] = None
    AppHelper.callAfter(_redraw, win)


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
    win._row_buttons(page, row["name"] + (used if row["installed"] else ""), buttons,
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
             "AI models & agents ▸ What Mint runs on.")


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
            log.exception("settings: the models on this Mac")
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
    win = getattr(win, "parent", None) or win              # (a button in the sheet: the page, and the sheet with it)
    if win.window is not None and win.page_key in ("models", "speaking"):
        win.refresh(keep_scroll=True)
