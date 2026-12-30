# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Onboarding: the first thing a new user sees, and the "Welcome tour" in the menu bar.

Thirteen pages in one window, each fading and springing in:

  welcome      Mint's face (it follows your pointer), what Mint is, Get started.
  about        your name, what to call Mint (a new name gets its own wake word), where Mint lives (in the notch
               or floating), what you do - shown back in a live preview. Saved to Settings ▸ You.
  connect      the Gemini API key: where to get it (three steps, AI Studio opens in one click), paste, and a
               check with Google that it works. Saved to .env (mode 600); the session waits for it.
  jev          optional: a TypeSafe key for Jev (faster, surer clicking on sites and in apps). The console's keys
               page opens in one click; paste, a check with TypeSafe, saved to .env. Skip leaves Gemini deciding.
  subscribe    optional: "Connect a subscription" - three cards (Google AI Pro, Claude, ChatGPT). A click signs in
               through that plan's own sign_in() and makes it Mint's thinking brain (prefs "brain"); one at a time.
               Skip keeps Gemini. Google's login needs the code its page shows: a paste box appears under the cards.
  voice        six voices to tap and hear (voices.preview); the pick is Settings ▸ Voice.
  permissions  Microphone, Accessibility, Screen Recording, Input Monitoring, Calendars and
               Reminders: why each is needed, Allow (macOS's own prompt, or its Settings pane), and
               the status, checked every second.
  apps         optional: "Let me use apps by myself?" (prefs "operator_enabled", off unless chosen). Once on:
               three harmless things to say, or the missing permissions with their Allow buttons.
  hear         "Say Hey Mint": the microphone test (mictest.py) - a live level, the wake word caught or
               not, and what is in the way. No training is needed; optionally four takes of "Hey Mint"
               teach the wake word this user's voice (wake_train, about a minute and a half, in the
               background). The voice lock is not part of onboarding: Settings ▸ Voice, if wanted.
  shortcuts    the four keys, as keycaps; click one and press new keys (settings_window.record_keys).
  extras       optional: the Mint apps - the ones to add, each with its picture from Settings ▸ Mint apps and an Add
               button, and the ones every Mint has. The list is asked for when the page shows; offline it has the
               two that come with Mint.
  tour         what Mint does, each as a little live demo drawn here (no clips), one after another.
  done         you're set; three first things to try (a click sends it to Mint).

"Skip setup" and the last page end it: prefs "onboarded" then keeps it from showing again. Esc and the close
button only pause it. The page shown is saved as it changes (prefs "onboarding_step"), because macOS's
"Quit & Reopen" (Screen Recording) quits Mint without closing the window; "onboarding_open" says the window
was still open then, so the next launch brings it back - also a tour run again from the menu. The clips come from the runtime's media/tour (install.sh copies them) or the guide site.
"""

from __future__ import annotations

import logging
import math
import os
import threading
import time

import AppKit
import objc
import Quartz
from PyObjCTools import AppHelper

from mint.core import config, parts, prefs
from mint.core.permissions import PERMISSIONS
from mint.ui import gfx

log = logging.getLogger("mint.ui.onboarding")

W, H = 980, 660
PAGES = ("welcome", "about", "connect", "jev", "subscribe", "voice", "permissions", "apps", "hear", "shortcuts",
         "extras", "tour", "done")
# The pages before "subscribe" existed: a saved onboarding_page index from then names the same page as now.
LEGACY_PAGES = ("welcome", "about", "connect", "jev", "voice", "permissions", "hear", "shortcuts", "tour", "done")
STUDIO = "https://aistudio.google.com/apikey"
TYPESAFE_KEYS = "https://console.typesafe.ai/keys"          # TypeSafe's quickstart: "Get your API key" there
JEV_ENV = "TYPESAFE_API_KEY"
TOP, BOTTOM = (0.95, 0.97, 1.0), (0.80, 0.87, 1.0)       # a pale sky, lighter at the top
INK = (0.07, 0.11, 0.22)                                    # deep navy text
DIM = (0.36, 0.42, 0.56)
WHITE = (1.0, 1.0, 1.0)
SKY = (0.22, 0.49, 1.0)                                     # the buttons and highlights
DEEP = (0.12, 0.36, 0.88)                                   # blue text on glass
OK = (0.09, 0.6, 0.35)                                      # "Allowed"
GREEN = (0.3, 0.86, 0.55)
BLUE = (0.36, 0.56, 1.0)
VIOLET = (0.64, 0.47, 1.0)
ORANGE = (1.0, 0.62, 0.22)
PINK = (1.0, 0.42, 0.62)
SITE = "https://hey-mint.pages.dev/media"

ROLES = ("Developer", "Designer", "Founder", "Student", "Writer", "Marketer", "Researcher", "Manager")
VOICES = ("Zephyr", "Aoede", "Kore", "Puck", "Charon", "Sulafat")

# The permissions page's six (and how each is read and asked for) live in permissions.py, shared with Settings.

SHORTCUTS = (
    ("talk_hold", "waveform", "Talk to Mint", "Hold, talk, let go: Mint works on it. No wake word needed.", "chord"),
    ("dictate", "mic.fill", "Dictate anywhere", "Hold, talk, let go: clean text lands at your cursor. Tap twice for hands-free, once to paste.", True),
    ("toggle", "bubble.left.and.bubble.right.fill", "Open the chat", "Type to me instead of talking.", False),
    ("clipboard", "doc.on.clipboard.fill", "Open the clipboard", "Everything you copied, and every screenshot.", False),
)

# The tour: each feature with a real clip of Mint doing it (recorded for the guide by guide/make_scenes.py and
# made small for here: media/tour/NAME.mp4 + .jpg, shipped with the app; the guide site is the fallback).
TOUR = (
    ("cursorarrow.click.2", BLUE, "Talk, and it's done",
     "Ask in plain words. The notch shows what I'm doing, step by step, and I answer when it's done.",
     ("what's on my calendar today?", "reply to Sam's email"), "notch"),
    ("globe", SKY, "Web tasks in seconds",
     "Flights, forms, prices: I do it in a browser tab of my own while you keep working.",
     ("find one-way flights to London on Nov 20",), "web-goal"),
    ("paperplane.fill", (0.16, 0.62, 0.93), "Telegram, from your phone",
     "Message me on Telegram from anywhere. You see every step as I work, and files come back to the chat.",
     ("send me yesterday's sales report", "is my Mac awake?"), "telegram"),
    ("video.fill", ORANGE, "Google Meet with me",
     "Start a Meet and the link goes to your phone. Join, and talk to me in the call while I work on the Mac.",
     ("start a Google Meet",), "notch-meet"),
    ("envelope.fill", PINK, "Email, handled",
     "I read and sort the new mail and draft the replies. Nothing is sent until you say so.",
     ("anything important in my inbox?", "draft a reply to Nina"), "notch-mail"),
    ("square.grid.2x2.fill", GREEN, "Small apps you add",
     "Window previews, desktop widgets, zip files and more. Add only the ones you want, in Settings ▸ Mint apps.",
     ("install Mint Peek", "which Mint apps can I add?"), "mint-apps"),
    ("faceid", (0.23, 0.69, 0.56), "Unlock with your face",
     "Add Mint Face ID, then look at your locked Mac and blink: it unlocks. Your face never leaves this Mac.",
     ("install Mint Face ID",), "face-id"),
    ("arrow.down.circle.fill", (1.0, 0.36, 0.33), "Downloads from YouTube",
     "Ask for “download this video” on any page: YouTube and about 1,800 other sites, saved to Downloads.",
     ("download the video on this page", "save it in 4K"), "island-download"),
    ("square.stack.3d.down.right", VIOLET, "Several things at once",
     "Long jobs run in the background while we keep talking. Each one tells you when it's done.",
     ("find flights to Goa", "also tidy my Downloads"), "notch-jobs"),
    ("person.3.fill", (0.24, 0.72, 0.62), "A team of agents",
     "For bigger jobs I hand parts to helper agents. Astra researches, Sage writes, and they report back.",
     ("ask Astra to research this", "write a brief from it"), "agent"),
    ("chevron.left.forwardslash.chevron.right", INK, "Claude Code in the notch",
     "Claude Code and Codex, live: every step, the diff and the tests. Allow or Deny right from the notch.",
     ("what is Claude Code doing?", "tell Claude to push"), "notch-agents"),
    ("checkmark.shield", OK, "Asks before deleting",
     "Before anything is deleted or overwritten, I show exactly what and wait for your answer.",
     ("delete last year's invoices",), "notch-guard"),
    ("calendar", BLUE, "Your day at a glance",
     "The weather, today's meetings, reminders and the headlines, in one card.",
     ("what's on my calendar today?", "put lunch with Sam on Friday"), "island-schedule"),
    ("record.circle", (1.0, 0.36, 0.33), "Meeting notes",
     "On a call I turn into a recorder. When it ends you get the notes, the decisions and who does what.",
     ("record this meeting", "summarize the call so far"), "island-meeting"),
    ("mic.fill", PINK, "Dictate anywhere",
     "Hold the dictate key, talk, let go. Clean, punctuated text lands wherever your cursor is.",
     ("um, looks good, no wait, ship it Thursday",), "dictation"),
    ("doc.on.clipboard", VIOLET, "A clipboard that remembers",
     "Everything you copy and every screenshot, kept. Pick several and paste them in order.",
     ("paste the last 5 screenshots in the chat", "open my clipboard"), "clipboard-window"),
    ("doc.richtext", ORANGE, "Documents",
     "Copy the text off anything, turn a table into Excel, or a PDF into a Word document in another language.",
     ("make an Excel of this table", "convert this PDF to a Hindi doc"), "convert"),
    ("music.note", GREEN, "Music",
     "Say a song, an artist or a mood. I play it, and the notch becomes the player.",
     ("play something calm", "next song"), "notch-music"),
    ("photo.fill", (0.95, 0.45, 0.75), "Pictures from words",
     "Describe a picture and I make it, then change it as you ask.",
     ("a lighthouse on a cliff at sunset", "add a small sailing boat"), "image-card"),
    ("magnifyingglass", BLUE, "Find your files",
     "Ask for files in your own words. They open in the notch, ready to drag anywhere.",
     ("find my launch files",), "notch-search"),
    ("tray.and.arrow.down", (0.24, 0.72, 0.62), "Drop files on me",
     "Drag files to the notch: they wait on the Shelf, and I offer what fits.",
     ("summarize this", "send these with AirDrop"), "notch-drop"),
    ("character.bubble", SKY, "Translate in place",
     "Text in another language is translated right where it is on screen.",
     ("translate what's on my screen",), "translate"),
    ("film", ORANGE, "Edit videos by voice",
     "Trim, reframe for Reels, add captions, cut the silences. I check the result before I say it's done.",
     ("make it vertical and add captions", "cut the first 10 seconds"), "video-edit"),
    ("play.rectangle.fill", (1.0, 0.36, 0.33), "Watch a video for you",
     "Give me a video and I watch it: the key moments, what was said, and a summary.",
     ("what's this video about?", "summarize this talk"), "island-video"),
    ("graduationcap", VIOLET, "Teach me a task",
     "Show me once while I watch. Next time, just ask and I'll do it the same way.",
     ("watch how I do this", "do my expense report"), "island-teach"),
    ("bell.badge", ORANGE, "Let me know when…",
     "I keep an eye on downloads, uploads, long commands and Claude sessions, and tell you when they finish.",
     ("tell me when the download finishes",), "island-trackers"),
    ("scope", PINK, "Point at things on screen",
     "I box, highlight or point at what you asked about, with a note beside it.",
     ("where's the deadline in this PDF?",), "marks"),
)

TRY = (
    ("calendar", "What's on my calendar today?", "Your day, at the notch"),
    ("video.fill", "Start a Google Meet", "Then join from your phone"),
    ("doc.text.magnifyingglass", "Summarise what's on my screen", "Reads whatever you're looking at"),
)

# What the "use apps by itself" page offers to try once it is on: nothing here sends, deletes or buys anything.
APP_TRIES = (
    ("plus.forwardslash.minus", "Open Calculator and add 125 and 380", "I press the buttons"),
    ("note.text", "Make a new note in Notes that says milk, eggs, bread", "Just adds one new note"),
    ("cursorarrow.rays", "Show me how to change my wallpaper", "I point, you do the clicking"),
)
# What using apps needs from macOS (see screen/operator.py): without both, the page says it can't yet.
APP_NEEDS = ("accessibility", "screen")


# --- small helpers --------------------------------------------------------------------------------

def _cg(rgb, alpha=1.0):
    return Quartz.CGColorCreateGenericRGB(rgb[0], rgb[1], rgb[2], alpha)


def _ns(rgb, alpha=1.0):
    return AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(rgb[0], rgb[1], rgb[2], alpha)


def _font(size, weight=AppKit.NSFontWeightRegular, rounded=False):
    font = AppKit.NSFont.systemFontOfSize_weight_(size, weight)
    if rounded:
        descriptor = font.fontDescriptor().fontDescriptorWithDesign_(AppKit.NSFontDescriptorSystemDesignRounded)
        if descriptor is not None:
            font = AppKit.NSFont.fontWithDescriptor_size_(descriptor, size) or font
    return font


def _accent():
    """The highlight colour: sky blue (Mint's own mint stays on its face)."""
    return SKY


def _mint():
    return tuple(gfx.accent())


def _mix(a, b, t: float) -> tuple:
    """a, moved a fraction t of the way to b."""
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def _reduce_motion() -> bool:
    try:
        from mint.ui import kinetics
        return kinetics.reduce_motion()
    except Exception:
        return False


def _glass(view, radius: float, tint=None):
    """Liquid Glass (NSGlassEffectView, macOS 26+) behind a view's content; frosted white before that."""
    cls = getattr(AppKit, "NSGlassEffectView", None)
    if cls is None:
        view.setWantsLayer_(True)
        view.layer().setBackgroundColor_(_cg(WHITE, 0.6))
        view.layer().setCornerRadius_(radius)
        return None
    glass = cls.alloc().initWithFrame_(view.bounds())
    glass.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
    glass.setCornerRadius_(radius)
    if tint is not None:
        glass.setTintColor_(tint)
    view.addSubview_positioned_relativeTo_(glass, AppKit.NSWindowBelow, None)
    view.glass = glass
    return glass


def _tint(view, rgb=None, alpha=0.0) -> None:
    """Colour a glass surface (or, without glass, its layer)."""
    glass = getattr(view, "glass", None)
    color = _ns(rgb, alpha) if rgb is not None and alpha else None
    if glass is not None:
        glass.setTintColor_(color)
    else:
        view.layer().setBackgroundColor_(_cg(rgb, alpha) if color is not None else _cg(WHITE, 0.6))


def _media(name: str, ext: str):
    """A tour clip or poster: on this Mac if install.sh copied it, otherwise from the guide site."""
    for base in (config.PROJECT_ROOT / "media" / "tour", config.PROJECT_ROOT / "guide" / "media"):
        path = base / f"{name}.{ext}"
        if path.exists():
            return AppKit.NSURL.fileURLWithPath_(str(path))
    return AppKit.NSURL.URLWithString_(f"{SITE}/{name}.{ext}")


def _verify_key(key: str) -> tuple[str, str]:
    """("ok" | "bad" | "offline", words for the user): Google's own answer to listing models with this key. The key
    goes in a header, never the URL."""
    import http.client
    import json
    import urllib.error
    import urllib.request
    request = urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1",
                                     headers={"x-goog-api-key": key})
    try:
        with urllib.request.urlopen(request, timeout=10) as reply:
            json.loads(reply.read() or b"{}")
        return "ok", ""
    except urllib.error.HTTPError as error:
        try:
            detail = json.loads(error.read() or b"{}").get("error", {})
        except Exception:
            detail = {}
        reason = " ".join(str(d.get("reason", "")) for d in detail.get("details", []) if isinstance(d, dict))
        if error.code in (400, 401, 403) and ("API_KEY_INVALID" in reason or "API key not valid" in str(detail)):
            return "bad", "Google says this key isn't valid. Copy it again from AI Studio (no spaces)."
        if error.code == 403:
            return "bad", ("Google refused it: " + str(detail.get("message") or "permission denied")[:120] +
                           ". Make a new key in AI Studio.")
        if error.code == 429:
            return "ok", ""                     # valid, just busy
        return "bad", f"Google answered {error.code}: {str(detail.get('message') or '')[:120]}"
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, http.client.HTTPException):
        # no network, a Wi-Fi sign-in page instead of an answer, or the reply cut off
        return "offline", "Couldn't reach Google to check it - saved anyway. I'll connect when you're online."


def _verify_jev_key(key: str) -> tuple[str, str]:
    """("ok" | "bad" | "offline", words): one tiny Jev question with this key (in a header, never the URL)."""
    import http.client
    import json
    import urllib.error
    import urllib.request

    from mint.core import jev
    body = {"model": jev.MODEL, "state": {"check": "Mint's setup"},
            "questions": {"ok": {"type": "choice", "instructions": "Pick yes.", "criteria": {"yes": "Yes", "no": "No"}}}}
    request = urllib.request.Request(jev.URL, data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as reply:
            json.loads(reply.read() or b"{}")
        return "ok", ""
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            return "bad", "TypeSafe says this key isn't valid. Copy it again from the console (no spaces)."
        if error.code == 429:
            return "ok", ""                     # valid, just busy
        return "bad", f"TypeSafe answered {error.code}. Try the key again, or skip - Jev is optional."
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, http.client.HTTPException):
        # no network, a Wi-Fi sign-in page instead of an answer, or the reply cut off
        return "offline", "Couldn't reach TypeSafe to check it - saved anyway."


def _save_jev_key(key: str) -> None:
    """Into .env (mode 600) and this process; Jev's cached key is dropped so it's used at once."""
    from mint.agents import catalog
    from mint.core import jev
    catalog.write_key(JEV_ENV, key)
    jev._key = None


def _caps(value: str) -> list[str]:
    """'ctrl+option+space' -> ['⌃', '⌥', 'Space']; 'right_option' -> ['Right ⌥']."""
    from mint.core import hotkeys
    if not value:
        return []
    if value in hotkeys.MODIFIER_NAMES:
        return [hotkeys.MODIFIER_NAMES[value]]
    if hotkeys.is_chord(value):
        return hotkeys.display(value).split(" ")
    symbols = {"ctrl": "⌃", "control": "⌃", "option": "⌥", "alt": "⌥", "shift": "⇧", "cmd": "⌘", "command": "⌘"}
    keys = {"space": "Space", "return": "↩", "enter": "↩", "escape": "Esc", "tab": "⇥", "delete": "⌫",
            "left": "←", "right": "→", "up": "↑", "down": "↓"}
    parts = [p.strip().lower() for p in value.split("+") if p.strip()]
    *mods, key = parts
    order = {"⌃": 0, "⌥": 1, "⇧": 2, "⌘": 3}
    caps = sorted({symbols.get(m, m) for m in mods}, key=lambda s: order.get(s, 9))
    return caps + [keys.get(key, key.upper() if len(key) == 1 else key.capitalize())]


def _enter(view, delay: float, rise: float = 18.0, scale: float = 1.0) -> None:
    """Fade and spring a view in, `delay` seconds from now (its layer keeps its place)."""
    view.setWantsLayer_(True)
    layer = view.layer()
    start = Quartz.CACurrentMediaTime() + delay
    fade = Quartz.CABasicAnimation.animationWithKeyPath_("opacity")
    fade.setFromValue_(0.0)
    fade.setToValue_(1.0)
    fade.setDuration_(0.45)
    fade.setBeginTime_(start)
    fade.setFillMode_(Quartz.kCAFillModeBackwards)
    fade.setTimingFunction_(Quartz.CAMediaTimingFunction.functionWithName_(Quartz.kCAMediaTimingFunctionEaseOut))
    layer.addAnimation_forKey_(fade, "enter-fade")
    if rise:
        spring = Quartz.CASpringAnimation.animationWithKeyPath_("transform.translation.y")
        spring.setFromValue_(rise)
        spring.setToValue_(0.0)
        spring.setDamping_(18)
        spring.setStiffness_(170)
        spring.setMass_(1)
        spring.setDuration_(spring.settlingDuration())
        spring.setBeginTime_(start)
        spring.setFillMode_(Quartz.kCAFillModeBackwards)
        layer.addAnimation_forKey_(spring, "enter-rise")
    if scale != 1.0:
        grow = Quartz.CASpringAnimation.animationWithKeyPath_("transform.scale")
        grow.setFromValue_(scale)
        grow.setToValue_(1.0)
        grow.setDamping_(14)
        grow.setStiffness_(160)
        grow.setDuration_(grow.settlingDuration())
        grow.setBeginTime_(start)
        grow.setFillMode_(Quartz.kCAFillModeBackwards)
        layer.addAnimation_forKey_(grow, "enter-scale")


def _pop(view) -> None:
    view.setWantsLayer_(True)
    pop = Quartz.CAKeyframeAnimation.animationWithKeyPath_("transform.scale")
    pop.setValues_([1.0, 1.06, 0.98, 1.0])
    pop.setKeyTimes_([0.0, 0.3, 0.65, 1.0])
    pop.setDuration_(0.35)
    view.layer().addAnimation_forKey_(pop, "pop")


# --- views ------------------------------------------------------------------------------------------

# --- "Connect a subscription": what each card knows and does (no AppKit: testable) -----------------------------

SUBSCRIPTIONS = (
    # brain value, title, one line of what it is for, SF symbol, colour, where to get it, the app's name
    ("google", "Google AI Pro", "Beta. Gemini 4 Hydrogen through the Antigravity app, for thinking in text. Gemini still looks at pictures.",
     "sparkles", BLUE, "https://antigravity.google/download", "Antigravity app"),
    ("claude", "Claude", "Your Claude plan: careful reasoning, and the bigger jobs.",
     "asterisk", ORANGE, "https://claude.com/download", "Claude app"),
    ("chatgpt", "ChatGPT", "Your ChatGPT plan - uses the ChatGPT app.",
     "bubble.left.and.bubble.right.fill", GREEN, "https://openai.com/chatgpt/download/", "ChatGPT app"),
)


def sub_plan(name: str):
    """The module that runs this plan (the same one Settings uses)."""
    from mint.agents import agy_plan, claude_plan, codex_plan
    return {"google": agy_plan, "claude": claude_plan, "chatgpt": codex_plan}[name]


def sub_facts(name: str) -> dict:
    """{"installed", "signed_in"} for one card. Blocking (runs the CLI): never on the main thread."""
    try:
        plan = sub_plan(name)
        if name == "google":
            state = plan.status()
            return {"installed": bool(state.get("installed")), "signed_in": bool(state.get("signed_in"))}
        if not plan.binary():
            return {"installed": False, "signed_in": False}
        state = plan.status()
        ok = bool(state.get("loggedIn"))
        if name == "chatgpt":
            ok = ok and state.get("authMethod") in (None, "", "chatgpt")
        return {"installed": True, "signed_in": ok}
    except Exception:
        log.exception("subscription status %s", name)
        return {"installed": False, "signed_in": False}


def sub_words(facts: dict | None, chosen: bool, busy: bool = False, app: str = "app") -> tuple[str, str]:
    """-> (state, the words under the card): "checking" | "missing" | "out" | "busy" | "in" | "chosen"."""
    if busy:
        return "busy", "Waiting for you to sign in…"
    if facts is None:
        return "checking", "Checking…"
    if not facts.get("installed"):
        return "missing", f"Get the {app}"
    if not facts.get("signed_in"):
        return "out", "Sign in"
    return ("chosen", "Signed in - Mint's brain") if chosen else ("in", "Signed in - Use it")


def sub_choose(name: str) -> None:
    """Make this plan the thinking brain (one at a time: a second pick switches it)."""
    prefs.set("brain", name)


def sub_sign_in(name: str, on_url=None) -> bool:
    """Sign in to this plan through its own login and, when it worked, make it the brain. Blocking (minutes: the
    user is in the browser) - off the main thread. Google's login needs a code: `on_url(url)` is told the link
    (already opened) so the page can ask for the code (the page then calls agy_plan.submit_code). True = signed in."""
    plan = sub_plan(name)
    if name == "google":
        url = plan.sign_in()
        if not url:
            return False
        if on_url is not None:
            on_url(url)
        ok = plan.wait_login()
    else:
        proc = plan.sign_in()
        if proc is None:
            return False
        ok = plan.wait_login(proc) if name == "chatgpt" else (proc.wait() == 0 and bool(plan.status(fresh=True).get("loggedIn")))
    if ok:
        sub_choose(name)
    return bool(ok)


def sub_cancel(name: str) -> None:
    plan = sub_plan(name)
    if name in ("google", "chatgpt"):
        plan.cancel_login()
        return
    with plan._login_lock:
        pending, plan._login[0] = plan._login[0], None
    if pending is not None and pending.poll() is None:
        pending.terminate()


def resume_page(saved) -> int:
    """The page a saved onboarding position means now. A name ("onboarding_step") wins; the older index counted the
    pages as they were before "subscribe" was added."""
    if isinstance(saved, str) and saved in PAGES:
        return PAGES.index(saved)
    try:
        index = int(saved or 0)
    except (TypeError, ValueError):
        return 0
    index = max(0, min(index, len(LEGACY_PAGES) - 1))
    return PAGES.index(LEGACY_PAGES[index])



class _OnbWindow(AppKit.NSWindow):
    def canBecomeKeyWindow(self):
        return True

    def keyDown_(self, event):
        owner = getattr(self, "owner", None)
        if owner is None or not owner.key(event):
            objc.super(_OnbWindow, self).keyDown_(event)

    def cancelOperation_(self, sender):
        self.close()                                  # Esc: a pause (see Onboarding.closed), not Skip


class _OnbFlipped(AppKit.NSView):
    def isFlipped(self):
        return True


class _OnbOverlay(AppKit.NSView):
    """A layer above a glass card for lines and badges; clicks go through to the card."""

    def isFlipped(self):
        return True

    def hitTest_(self, point):
        return None


class _OnbClick(AppKit.NSView):
    """A clickable surface (buttons, cards, chips): a pointing hand, a hover tint, a click callback."""

    def isFlipped(self):
        return True

    def acceptsFirstMouse_(self, event):
        return True

    def resetCursorRects(self):
        self.addCursorRect_cursor_(self.bounds(), AppKit.NSCursor.pointingHandCursor())

    def updateTrackingAreas(self):
        for area in list(self.trackingAreas()):
            self.removeTrackingArea_(area)
        options = (AppKit.NSTrackingMouseEnteredAndExited | AppKit.NSTrackingActiveAlways
                   | AppKit.NSTrackingInVisibleRect)
        self.addTrackingArea_(AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(), options, self, None))
        objc.super(_OnbClick, self).updateTrackingAreas()

    def mouseEntered_(self, event):
        hover = getattr(self, "on_hover", None)
        if hover:
            hover(True)

    def mouseExited_(self, event):
        hover = getattr(self, "on_hover", None)
        if hover:
            hover(False)

    def mouseDown_(self, event):
        self.setWantsLayer_(True)
        self.layer().setOpacity_(0.82)

    def mouseUp_(self, event):
        self.layer().setOpacity_(1.0)
        inside = AppKit.NSPointInRect(self.convertPoint_fromView_(event.locationInWindow(), None), self.bounds())
        click = getattr(self, "on_click", None)
        if inside and click:
            click()


class _OnbPicture(_OnbClick):
    """A card whose picture moves under the pointer; only its button is for clicking."""

    def resetCursorRects(self):
        pass

    def mouseDown_(self, event):
        pass

    def mouseUp_(self, event):
        pass


class _OnbTarget(AppKit.NSObject):
    def initWithOwner_(self, owner):
        self = objc.super(_OnbTarget, self).init()
        if self is None:
            return None
        self.owner = owner
        return self

    def tick_(self, timer):
        try:
            self.owner.tick()
        except Exception:
            log.debug("onboarding tick", exc_info=True)

    def controlTextDidChange_(self, note):
        self.owner.typed(note.object())

    def controlTextDidBeginEditing_(self, note):
        self.owner.focus(note.object(), True)

    def controlTextDidEndEditing_(self, note):
        self.owner.focus(note.object(), False)
        info = note.userInfo() or {}
        if int(info.get("NSTextMovement", 0) or 0) == AppKit.NSReturnTextMovement:
            self.owner.returned(note.object())

    def windowWillClose_(self, note):
        self.owner.closed()


# --- the window ---------------------------------------------------------------------------------------

class Onboarding:
    def __init__(self) -> None:
        self.window = None
        self.page = 0
        self.view = None                 # the current page's view
        self.local_words, self._local_at = None, 0.0      # the "run on this Mac" card, when it was last told of a download
        self.orbs: list = []             # (Orb, host view)
        self.fields: dict = {}
        self.boxes: dict = {}
        self.roles: set[str] = set()
        self.voice = ""
        self.perm_rows: dict = {}
        self.asked: set[str] = set()
        self.player = None
        self.player_end = None
        self.tour_index = 0
        self.tour_auto = True
        self.tour_only = False           # just "What I can do" (Settings, the menu): no setup around it
        self.recording = None
        self.extras_adding: set[str] = set()     # Mint Windows or Switches, being switched on now
        self.extras_failed: dict[str, str] = {}  # and why that didn't work
        self.extras_looks = 0                    # how many times the list of apps is being asked for now
        self._ticks = 0

    # --- building -------------------------------------------------------------------------------

    def _build(self) -> None:
        style = (AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable
                 | AppKit.NSWindowStyleMaskFullSizeContentView)
        window = _OnbWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            AppKit.NSMakeRect(0, 0, W, H), style, AppKit.NSBackingStoreBuffered, False)
        window.owner = self
        window.setTitle_(f"Welcome to {prefs.name()}")
        window.setTitlebarAppearsTransparent_(True)
        window.setTitleVisibility_(AppKit.NSWindowTitleHidden)
        window.setMovableByWindowBackground_(True)
        window.setReleasedWhenClosed_(False)
        window.setAppearance_(AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameAqua))
        window.setBackgroundColor_(_ns(BOTTOM))
        for button in (AppKit.NSWindowMiniaturizeButton, AppKit.NSWindowZoomButton):
            control = window.standardWindowButton_(button)
            if control is not None:
                control.setHidden_(True)
        try:
            from mint.ui.effects import SHARING
            window.setSharingType_(SHARING)
        except Exception:
            pass
        self.target = _OnbTarget.alloc().initWithOwner_(self)
        window.setDelegate_(self.target)
        root = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, H))
        root.setWantsLayer_(True)
        window.setContentView_(root)
        self.window, self.root = window, root
        self._background(root.layer())
        self.stage = _OnbFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, H))
        root.addSubview_(self.stage)
        self.chrome = _OnbFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, H))
        self._chrome()
        self.timer = AppKit.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            1 / 30, self.target, "tick:", None, True)

    def _background(self, layer) -> None:
        base = Quartz.CAGradientLayer.layer()
        base.setFrame_(Quartz.CGRectMake(0, 0, W, H))
        base.setColors_([_cg(BOTTOM), _cg(TOP)])
        layer.addSublayer_(base)
        # Three soft lights drifting slowly; each page moves them somewhere new.
        self.lights = []
        for rgb, size, period in (((0.3, 0.6, 1.0), 780, 13.0), ((0.45, 0.86, 1.0), 700, 17.0),
                                  ((0.72, 0.64, 1.0), 640, 21.0)):
            light = Quartz.CAGradientLayer.layer()
            light.setType_(Quartz.kCAGradientLayerRadial)
            light.setBounds_(Quartz.CGRectMake(0, 0, size, size))
            light.setColors_([_cg(rgb, 0.5), _cg(rgb, 0.18), _cg(rgb, 0.0)])
            light.setLocations_([0.0, 0.45, 1.0])
            light.setStartPoint_(Quartz.CGPointMake(0.5, 0.5))
            light.setEndPoint_(Quartz.CGPointMake(1.0, 1.0))
            wander = Quartz.CABasicAnimation.animationWithKeyPath_("transform.translation")
            wander.setFromValue_(AppKit.NSValue.valueWithSize_((-40, -30)))
            wander.setToValue_(AppKit.NSValue.valueWithSize_((50, 40)))
            wander.setDuration_(period)
            wander.setAutoreverses_(True)
            wander.setRepeatCount_(1e9)
            wander.setTimingFunction_(Quartz.CAMediaTimingFunction.functionWithName_(
                Quartz.kCAMediaTimingFunctionEaseInEaseOut))
            light.addAnimation_forKey_(wander, "wander")
            layer.addSublayer_(light)
            self.lights.append(light)
        # A hairline of light along the top edge, like glass.
        edge = Quartz.CAGradientLayer.layer()
        edge.setFrame_(Quartz.CGRectMake(0, H - 1, W, 1))
        edge.setStartPoint_(Quartz.CGPointMake(0, 0.5))
        edge.setEndPoint_(Quartz.CGPointMake(1, 0.5))
        edge.setColors_([_cg(WHITE, 0.0), _cg(WHITE, 0.9), _cg(WHITE, 0.0)])
        layer.addSublayer_(edge)
        self._drift(0, animated=False)

    def _drift(self, page: int, animated: bool = True) -> None:
        spots = (((490, 380), (200, 150), (820, 560)), ((850, 420), (120, 120), (620, 620)),
                 ((140, 480), (860, 160), (520, 40)), ((820, 560), (160, 260), (480, 120)),
                 ((180, 560), (820, 200), (600, 640)), ((880, 520), (320, 80), (80, 600)),
                 ((490, 400), (160, 560), (840, 160)))
        Quartz.CATransaction.begin()
        Quartz.CATransaction.setAnimationDuration_(1.6 if animated else 0.0)
        Quartz.CATransaction.setDisableActions_(not animated)
        for light, (x, y) in zip(self.lights, spots[page % len(spots)]):
            light.setPosition_(Quartz.CGPointMake(x, y))
        Quartz.CATransaction.commit()

    def _chrome(self) -> None:
        """The progress bar, Skip, Back and Continue: over every page."""
        chrome = self.chrome
        self.root.addSubview_(chrome)
        chrome.setWantsLayer_(True)
        self.segments = []
        for _ in PAGES[1:]:
            segment = Quartz.CALayer.layer()
            segment.setCornerRadius_(2)
            chrome.layer().addSublayer_(segment)
            self.segments.append(segment)
        self.skip_button = self._text_button(chrome, "Skip setup", W - 128, 16, 104, self.skip, align="right")
        self.back_button = self._text_button(chrome, "‹  Back", 36, H - 70, 90, self.back, align="left")
        self.next_button = self._pill(chrome, "Continue", W - 36 - 168, H - 78, 168, 46, self.next)

    def _paint_chrome(self, animated: bool = True) -> None:
        page = self.page
        mint = _accent()
        widths = [34 if i + 1 == page else 16 for i in range(len(self.segments))]
        total = sum(widths) + 6 * (len(widths) - 1)
        x = (W - total) / 2
        Quartz.CATransaction.begin()
        Quartz.CATransaction.setAnimationDuration_(0.45 if animated else 0.0)
        Quartz.CATransaction.setDisableActions_(not animated)
        for i, (segment, width) in enumerate(zip(self.segments, widths)):
            segment.setFrame_(Quartz.CGRectMake(x, H - 30, width, 4))
            done = i + 1 < page
            segment.setBackgroundColor_(_cg(mint) if i + 1 == page else _cg(INK, 0.32 if done else 0.1))
            segment.setOpacity_(0.0 if page == 0 else 1.0)
            x += width + 6
        Quartz.CATransaction.commit()
        name = PAGES[page]
        self.skip_button.setHidden_(name == "done" or self.tour_only)
        self.back_button.setHidden_(page <= 1 or self.tour_only)
        self.next_button.setHidden_(name in ("welcome", "done")
                                    or (name == "apps" and not prefs.get("operator_enabled")))
        if self.tour_only:
            for segment in self.segments:
                segment.setOpacity_(0.0)
        label = {"permissions": "Continue", "tour": "Done" if self.tour_only else "Finish tour"}.get(name, "Continue")
        if name == "connect" and not self._has_brain():
            label = "Skip for now"
        if name == "jev" and not os.environ.get(JEV_ENV):
            label = "Skip"
        if name == "subscribe" and prefs.get("brain") == "gemini":
            label = "Skip"
        self.next_button.label.setStringValue_(label)
        self._center(self.next_button)

    # --- reusable pieces ----------------------------------------------------------------------------

    def _label(self, view, text, x, y, w, size=14, weight=AppKit.NSFontWeightRegular, rgb=INK, alpha=1.0,
               rounded=False, lines=1, align=AppKit.NSTextAlignmentLeft, h=None):
        field = AppKit.NSTextField.wrappingLabelWithString_(text) if lines > 1 else AppKit.NSTextField.labelWithString_(text)
        font = _font(size, weight, rounded)
        field.setFont_(font)
        field.setTextColor_(_ns(rgb, alpha))
        field.setAlignment_(align)
        field.setMaximumNumberOfLines_(lines)
        if lines == 1:
            field.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
        line = math.ceil(font.ascender() - font.descender() + font.leading()) + 2
        field.setFrame_(AppKit.NSMakeRect(x, y, w, h or line * lines + (4 if lines > 1 else 0)))
        view.addSubview_(field)
        return field

    def _center(self, button) -> None:
        """Centre a pill's label (and icon) in it."""
        label = button.label
        label.sizeToFit()
        size = label.frame().size
        icon = getattr(button, "icon", None)
        icon_w = 22 if icon is not None else 0
        frame = button.frame()
        x = (frame.size.width - size.width - icon_w) / 2
        y = (frame.size.height - size.height) / 2
        if icon is not None and getattr(button, "trailing", False):
            label.setFrameOrigin_(AppKit.NSMakePoint(x, y))
            icon.setFrame_(AppKit.NSMakeRect(x + size.width + 6, (frame.size.height - 16) / 2, 16, 16))
            return
        if icon is not None:
            icon.setFrame_(AppKit.NSMakeRect(x, (frame.size.height - 16) / 2, 16, 16))
        label.setFrameOrigin_(AppKit.NSMakePoint(x + icon_w, y))

    def _pill(self, view, text, x, y, w, h, action, primary=True, symbol=None, size=15, trailing=False):
        """A rounded button: solid sky blue with a glassy sheen (primary), or Liquid Glass (secondary)."""
        button = _OnbClick.alloc().initWithFrame_(AppKit.NSMakeRect(x, y, w, h))
        button.setWantsLayer_(True)
        layer = button.layer()
        layer.setCornerRadius_(h / 2)
        if primary:
            rest, over = _cg(SKY), _cg((0.36, 0.6, 1.0))
            layer.setBackgroundColor_(rest)
            layer.setShadowColor_(_cg(SKY))
            layer.setShadowOpacity_(0.4)
            layer.setShadowRadius_(14)
            layer.setShadowOffset_(Quartz.CGSizeMake(0, -3))
            sheen = Quartz.CAGradientLayer.layer()
            sheen.setFrame_(Quartz.CGRectMake(0, 0, w, h))
            sheen.setCornerRadius_(h / 2)
            sheen.setColors_([_cg(WHITE, 0.32), _cg(WHITE, 0.0), _cg(WHITE, 0.0)])
            sheen.setLocations_([0.0, 0.55, 1.0])
            sheen.setStartPoint_(Quartz.CGPointMake(0.5, 0.0))
            sheen.setEndPoint_(Quartz.CGPointMake(0.5, 1.0))
            layer.addSublayer_(sheen)
            layer.setBorderColor_(_cg(WHITE, 0.35))
            layer.setBorderWidth_(0.5)
            button.on_hover = lambda on: layer.setBackgroundColor_(over if on else rest)
        else:
            _glass(button, h / 2)
            button.on_hover = lambda on: _tint(button, WHITE, 0.55 if on else 0.0)
        ink = WHITE if primary else INK
        button.label = self._label(button, text, 0, 0, w, size=size, weight=AppKit.NSFontWeightSemibold, rgb=ink,
                                   rounded=True)
        button.icon = None
        if symbol:
            icon = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 16, 16))
            icon.setImage_(gfx.symbol(symbol, 13))
            icon.setContentTintColor_(_ns(ink))
            button.addSubview_(icon)
            button.icon = icon
        button.trailing = trailing
        button.on_click = action
        view.addSubview_(button)
        self._center(button)
        return button

    def _text_button(self, view, text, x, y, w, action, align="left"):
        button = _OnbClick.alloc().initWithFrame_(AppKit.NSMakeRect(x, y, w, 28))
        label = self._label(button, text, 0, 5, w, size=13, weight=AppKit.NSFontWeightMedium, rgb=DIM,
                            align=AppKit.NSTextAlignmentRight if align == "right" else AppKit.NSTextAlignmentLeft)
        button.on_click = action
        button.on_hover = lambda on: label.setTextColor_(_ns(INK if on else DIM))
        view.addSubview_(button)
        return button

    def _card(self, view, x, y, w, h, radius=18, action=None, fill=0.0, kind=None):
        """A Liquid Glass card; clickable ones brighten under the pointer."""
        card = (kind or (_OnbClick if action else _OnbFlipped)).alloc().initWithFrame_(AppKit.NSMakeRect(x, y, w, h))
        card.setWantsLayer_(True)
        layer = card.layer()
        layer.setCornerRadius_(radius)
        layer.setShadowColor_(_cg((0.1, 0.2, 0.5)))
        layer.setShadowOpacity_(0.1)
        layer.setShadowRadius_(18)
        layer.setShadowOffset_(Quartz.CGSizeMake(0, -6))
        _glass(card, radius)
        card.top = _OnbOverlay.alloc().initWithFrame_(card.bounds())
        card.top.setWantsLayer_(True)
        card.addSubview_(card.top)
        if fill:
            _tint(card, WHITE, fill)
        if action:
            card.on_click = action
            card.on_hover = lambda on: getattr(card, "chosen", False) or _tint(card, WHITE, 0.5 if on else fill)
        view.addSubview_(card)
        return card

    def _tile(self, view, symbol, rgb, x, y, size=36):
        tile = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(x, y, size, size))
        tile.setWantsLayer_(True)
        grad = Quartz.CAGradientLayer.layer()
        grad.setFrame_(Quartz.CGRectMake(0, 0, size, size))
        grad.setCornerRadius_(size * 0.28)
        grad.setColors_([_cg(rgb, 0.95), _cg(tuple(c * 0.72 for c in rgb), 0.95)])
        tile.layer().addSublayer_(grad)
        image = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, size, size))
        image.setImage_(gfx.symbol(symbol, size * 0.42))
        image.setContentTintColor_(AppKit.NSColor.whiteColor())
        image.setImageScaling_(AppKit.NSImageScaleNone)
        tile.addSubview_(image)
        view.addSubview_(tile)
        return tile

    def _orb(self, view, cx, cy, diameter, halo=False):
        """Mint's face (orb.Orb) at (cx, cy) in the flipped page; it looks at the pointer."""
        from mint.ui.orb import Orb
        size = diameter * 2.2
        host = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(cx - size / 2, cy - size / 2, size, size))
        host.setWantsLayer_(True)
        if halo:
            glow = Quartz.CAGradientLayer.layer()
            glow.setType_(Quartz.kCAGradientLayerRadial)
            glow.setFrame_(Quartz.CGRectMake(0, 0, size, size))
            glow.setColors_([_cg(_mint(), 0.45), _cg(WHITE, 0.25), _cg(WHITE, 0.0)])
            glow.setLocations_([0.0, 0.45, 1.0])
            glow.setStartPoint_(Quartz.CGPointMake(0.5, 0.5))
            glow.setEndPoint_(Quartz.CGPointMake(1.0, 1.0))
            breathe = Quartz.CABasicAnimation.animationWithKeyPath_("transform.scale")
            breathe.setFromValue_(0.86)
            breathe.setToValue_(1.08)
            breathe.setDuration_(2.6)
            breathe.setAutoreverses_(True)
            breathe.setRepeatCount_(1e9)
            breathe.setTimingFunction_(Quartz.CAMediaTimingFunction.functionWithName_(
                Quartz.kCAMediaTimingFunctionEaseInEaseOut))
            glow.addAnimation_forKey_(breathe, "breathe")
            host.layer().addSublayer_(glow)
        face = Quartz.CALayer.layer()
        face.setFrame_(Quartz.CGRectMake(0, 0, size, size))
        host.layer().addSublayer_(face)
        orb = Orb(face, (size / 2, size / 2), diameter)
        orb.apply_state("awake", True)
        for ring in (orb.ring, orb.spinner):
            ring.removeAllAnimations()
            ring.setOpacity_(0.0)
        view.addSubview_(host)
        self.orbs.append((orb, host))
        return orb, host

    def _field(self, view, key, x, y, w, placeholder, value):
        box = _OnbFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(x, y, w, 46))
        box.setWantsLayer_(True)
        box.layer().setCornerRadius_(14)
        box.layer().setBorderColor_(_cg(WHITE, 0.0))
        box.layer().setBorderWidth_(1.5)
        _glass(box, 14)
        field = AppKit.NSTextField.alloc().initWithFrame_(AppKit.NSMakeRect(14, 12, w - 28, 24))
        field.setBezeled_(False)
        field.setDrawsBackground_(False)
        field.setFocusRingType_(AppKit.NSFocusRingTypeNone)
        field.setFont_(_font(16, AppKit.NSFontWeightMedium))
        field.setTextColor_(_ns(INK))
        field.setStringValue_(value or "")
        field.setPlaceholderAttributedString_(AppKit.NSAttributedString.alloc().initWithString_attributes_(
            placeholder, {AppKit.NSForegroundColorAttributeName: _ns(DIM, 0.75),
                          AppKit.NSFontAttributeName: _font(16, AppKit.NSFontWeightMedium)}))
        field.cell().setUsesSingleLineMode_(True)
        field.cell().setScrollable_(True)
        field.setDelegate_(self.target)
        box.addSubview_(field)
        view.addSubview_(box)
        self.fields[key] = field
        self.boxes[objc.pyobjc_id(field)] = box
        return box

    # --- pages ----------------------------------------------------------------------------------------

    def _page_welcome(self, page) -> list:
        name = prefs.name()
        orb, host = self._orb(page, W / 2, 214, 128, halo=True)
        AppHelper.callLater(0.7, orb.hop)
        AppHelper.callLater(1.2, lambda: orb.burst(_accent(), stars=True, amount=0.8))
        title = self._label(page, f"Hi, I'm {name}.", 0, 318, W, size=50, weight=AppKit.NSFontWeightBold,
                            rounded=True, align=AppKit.NSTextAlignmentCenter)
        sub = self._label(page, ("Your Mac, by voice. I listen, see" if prefs.voice() else "Your Mac, from a chat. I see") +
                                " what's on your screen and get things done: "
                                "email, calendar, documents, videos and meetings.", (W - 600) / 2, 390, 600,
                          size=17, rgb=DIM, lines=2, align=AppKit.NSTextAlignmentCenter)
        start = self._pill(page, "Get started", (W - 210) / 2, 476, 210, 50, self.next, symbol="arrow.right", size=16,
                           trailing=True)
        hint = self._label(page, "About two minutes  ·  Esc to finish later", 0, 542, W, size=12, rgb=DIM, alpha=0.8,
                           align=AppKit.NSTextAlignmentCenter)
        if prefs.get("onboarded"):                # the tour, looked at again: not a place to switch Mint off with one click
            return [(host, 0.0, 0.6), title, sub, start, hint]
        words = "I only want the small apps"
        only = self._text_button(page, words, (W - 178) / 2, 572, 178, self.apps_only)
        only.setAccessibilityLabel_(words)
        return [(host, 0.0, 0.6), title, sub, start, hint, only]

    def apps_only(self) -> None:
        """No voice and no tour: Notch and chat is switched off, and Settings opens on General, which asks for the permissions
        and the voice model that dictation needs. Switched on later, this setup comes then."""
        self.finish()
        prefs.set("onboarded", False)
        prefs.set("assistant_on", False)              # (main.setting_changed ends this process; the launcher opens Settings)

    def _heading(self, page, eyebrow, title, sub, x=80, w=560):
        mint = _accent()
        brow = self._label(page, eyebrow.upper(), x, 76, w, size=12, weight=AppKit.NSFontWeightBold, rgb=mint)
        brow.setAttributedStringValue_(AppKit.NSAttributedString.alloc().initWithString_attributes_(
            eyebrow.upper(), {AppKit.NSKernAttributeName: 1.6, AppKit.NSForegroundColorAttributeName: _ns(DEEP),
                              AppKit.NSFontAttributeName: _font(12, AppKit.NSFontWeightBold)}))
        head = self._label(page, title, x, 98, w + 200, size=34, weight=AppKit.NSFontWeightBold, rounded=True)
        text = self._label(page, sub, x, 146, w + 160, size=15, rgb=DIM, lines=2)
        return [brow, head, text]

    def _page_about(self, page) -> list:
        items = self._heading(page, "About you", "Let's get acquainted.",
                              "So I know what to call you, and what you'd like to call me.")
        about = str(prefs.get("about_me") or "")
        extra = about
        if about.startswith("Role: "):
            first, _, extra = about.partition("\n")
            self.roles = {r.strip() for r in first[6:].rstrip(".").split(",") if r.strip() in ROLES}
        y = 200
        items.append(self._label(page, "Your name", 80, y, 300, size=12, weight=AppKit.NSFontWeightSemibold, rgb=DIM))
        items.append(self._field(page, "user_name", 80, y + 20, 420, "What should I call you?",
                                 str(prefs.get("user_name") or "")))
        y += 82
        items.append(self._label(page, "Call me", 80, y, 300, size=12, weight=AppKit.NSFontWeightSemibold, rgb=DIM))
        name = str(prefs.get("assistant_name") or "")
        items.append(self._field(page, "assistant_name", 80, y + 20, 420, "Mint", "" if name == "Mint" else name))
        self.wake_note = self._label(page, "", 80, y + 70, 420, size=12, rgb=DIM, alpha=0.85)
        items.append(self.wake_note)
        y += 100
        # Where Mint lives: in the camera notch (like a Dynamic Island) or as a little floating face.
        items.append(self._label(page, "Where I live", 80, y, 300, size=12, weight=AppKit.NSFontWeightSemibold,
                                 rgb=DIM))
        self.home_chips = {}
        for i, (home, title, symbol) in enumerate((("notch", "In the notch", "rectangle.topthird.inset.filled"),
                                                     ("float", "Floating on screen", "circle.fill"))):
            chip = self._pill(page, title, 80 + i * 214, y + 22, 206, 40, lambda h=home: self._home(h),
                              primary=False, symbol=symbol, size=14)
            self.home_chips[home] = chip
            items.append(chip)
        self._paint_home()
        y += 84
        items.append(self._label(page, "What do you do?", 80, y, 300, size=12, weight=AppKit.NSFontWeightSemibold,
                                 rgb=DIM))
        x, row_y = 80, y + 22
        self.role_chips = {}
        for role in ROLES:
            width = int(AppKit.NSAttributedString.alloc().initWithString_attributes_(
                role, {AppKit.NSFontAttributeName: _font(13, AppKit.NSFontWeightMedium)}).size().width) + 30
            if x + width > 500:
                x, row_y = 80, row_y + 40
            chip = self._pill(page, role, x, row_y, width, 32, lambda r=role: self._role(r), primary=False, size=13)
            self.role_chips[role] = chip
            self._paint_role(role)
            items.append(chip)
            x += width + 8
        self._about_extra = extra.strip()        # (more about you: Settings ▸ You - kept as it is)
        # The preview: Mint meets you.
        card = self._card(page, 560, 196, 340, 330, radius=24)
        self._orb(card, 170, 92, 64, halo=True)
        bubble = _OnbFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(28, 160, 284, 112))
        bubble.setWantsLayer_(True)
        bubble.layer().setCornerRadius_(18)
        bubble.layer().setBackgroundColor_(_cg(WHITE, 0.6))
        bubble.layer().setBorderColor_(_cg(WHITE, 0.9))
        bubble.layer().setBorderWidth_(1)
        card.addSubview_(bubble)
        self.greeting = self._label(bubble, "", 16, 16, 252, size=15, weight=AppKit.NSFontWeightMedium, lines=4,
                                    align=AppKit.NSTextAlignmentCenter, h=80)
        self.bubble = bubble
        self._label(card, "Stays on this Mac", 0, 292, 340, size=12, rgb=DIM, alpha=0.8,
                    align=AppKit.NSTextAlignmentCenter)
        items.append((card, 0.18, 0.94))
        self._greet(pop=False)
        return items

    def _home(self, home: str) -> None:
        prefs.set("notch_mode", home == "notch")   # applies at once: the face flies into the notch, or out
        self._paint_home()
        _pop(self.home_chips[home])

    def _paint_home(self) -> None:
        current = "notch" if prefs.get("notch_mode") else "float"
        mint = _accent()
        for home, chip in self.home_chips.items():
            on = home == current
            chip.chosen = on
            _tint(chip, mint, 0.22) if on else _tint(chip)
            chip.layer().setBorderColor_(_cg(mint, 0.85) if on else _cg(WHITE, 0.0))
            chip.layer().setBorderWidth_(1.2 if on else 0)
            chip.label.setTextColor_(_ns(DEEP if on else INK))
            if getattr(chip, "icon", None) is not None:
                chip.icon.setContentTintColor_(_ns(DEEP if on else DIM))
            chip.on_hover = None if on else (lambda over, c=chip: getattr(c, "chosen", False) or _tint(
                c, WHITE, 0.55 if over else 0.0))

    def _role(self, role: str) -> None:
        self.roles ^= {role}
        self._paint_role(role)
        _pop(self.role_chips[role])
        self._greet()

    def _paint_role(self, role: str) -> None:
        chip = self.role_chips[role]
        on = role in self.roles
        mint = _accent()
        chip.chosen = on
        _tint(chip, mint, 0.22) if on else _tint(chip)
        chip.layer().setBorderColor_(_cg(mint, 0.85) if on else _cg(WHITE, 0.0))
        chip.layer().setBorderWidth_(1.2 if on else 0)
        chip.label.setTextColor_(_ns(DEEP if on else INK))
        chip.on_hover = None if on else (lambda over, c=chip: getattr(c, "chosen", False) or _tint(
            c, WHITE, 0.55 if over else 0.0))

    def _greet(self, pop: bool = True) -> None:
        you = str(self.fields["user_name"].stringValue()).strip() if "user_name" in self.fields else ""
        me = str(self.fields["assistant_name"].stringValue()).strip() if "assistant_name" in self.fields else ""
        me = me or "Mint"
        hello = f"Nice to meet you, {you.split()[0]}!" if you else "Nice to meet you!"
        roles = sorted(self.roles, key=ROLES.index)
        what = ""
        if roles:
            joined = roles[0].lower() if len(roles) == 1 else ", ".join(r.lower() for r in roles[:-1]) + \
                f" and {roles[-1].lower()}"
            what = f" I'll keep in mind you're a {joined}." if len(roles) == 1 else f" A {joined}, nice."
        voice = prefs.voice()
        self.greeting.setStringValue_(f"{hello} I'm {me}.{what} " + (f"Say “Hey {me}” whenever you need me." if voice else
                                                                     "I'm in the notch whenever you need me."))
        self.wake_note.setStringValue_(f"A new name gets its own wake word, “Hey {me}”." if me != prefs.name()
                                       else f"Wake me with “Hey {me}”.")
        self.wake_note.setHidden_(not voice)
        if pop:
            _pop(self.bubble)

    # connect: the Gemini API key

    def _page_connect(self, page) -> list:
        items = self._heading(page, "Connect", "Connect me to Gemini.",
                              "I think and speak with Google's Gemini, on your own API key. It's free, takes a "
                              "minute, and stays on this Mac.")
        steps = (("Open Google AI Studio", "Sign in with any Google account."),
                 ("Click “Create API key”", "The free tier is enough to start. Copy the key it shows."),
                 ("Paste it here", "I'll check it with Google and connect."))
        y = 206
        for n, (title, text) in enumerate(steps, 1):
            badge = gfx.number_badge(str(n), 26, _cg(SKY), _cg(WHITE), 13)
            holder = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(80, y + 2, 26, 26))
            holder.setWantsLayer_(True)
            badge.setPosition_(Quartz.CGPointMake(13, 13))
            holder.layer().addSublayer_(badge)
            page.addSubview_(holder)
            items.append(holder)
            items.append(self._label(page, title, 120, y, 300, size=16, weight=AppKit.NSFontWeightSemibold))
            items.append(self._label(page, text, 120, y + 24, 400, size=13, rgb=DIM))
            if n == 1:
                items.append(self._pill(page, "aistudio.google.com", 364, y - 2, 210, 36, self._open_studio,
                                        primary=False, symbol="arrow.up.right", size=13, trailing=True))
            y += 64
        box = self._secret_field(page, "gemini_key", 80, y + 4, 380,
                                 "Saved ✓ - paste a new key to replace it" if self._has_key()
                                 else "Paste your Gemini API key")
        items.append(box)
        items.append(self._pill(page, "Connect", 470, y + 4, 104, 46, self._submit_key, primary=True,
                                symbol="arrow.right", size=14, trailing=True))
        self.key_status = self._label(page, "", 80, y + 60, 494, size=13, weight=AppKit.NSFontWeightMedium,
                                      lines=2)
        items.append(self.key_status)
        if self._has_key():
            self._key_said("ok", "Connected. Your Gemini key is set.")
        # Beside it: the way without a key, or what to know, briefly.
        from mint.core import local_brain
        if local_brain.supported() and (not self._has_key() or prefs.get("runs_on") == "mac"):
            items.append((self._local_card(page), 0.18, 0.94))
            return items
        card = self._card(page, 620, 196, 280, 300, radius=22)
        self._tile(card, "lock.fill", (0.22, 0.49, 1.0), 24, 24, size=38)
        self._label(card, "Good to know", 24, 76, 232, size=15, weight=AppKit.NSFontWeightSemibold)
        notes = ("The key stays on this Mac, in a file only you can read.",
                 "Gemini's free tier covers everyday use; a second key in Settings doubles it.",
                 "Change it any time in Settings ▸ Models & agents.")
        ny = 104
        for note in notes:
            dot = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(24, ny + 3, 12, 12))
            dot.setImage_(gfx.symbol("checkmark", 10, weight="bold"))
            dot.setContentTintColor_(_ns(OK))
            card.addSubview_(dot)
            label = self._label(card, note, 44, ny, 214, size=13, rgb=DIM, lines=3, h=54)
            used = label.cell().cellSizeForBounds_(AppKit.NSMakeRect(0, 0, 214, 200)).height
            ny += used + 14
        items.append((card, 0.18, 0.94))
        return items

    def _local_card(self, page):
        """No key: Mint runs on this Mac instead, with one button."""
        card = self._card(page, 620, 196, 280, 330, radius=22)
        self._tile(card, "laptopcomputer", (0.2, 0.72, 0.6), 24, 24, size=38)
        self._label(card, "No key? Run on this Mac", 24, 76, 232, size=15, weight=AppKit.NSFontWeightSemibold)
        self._label(card, "Free and private: I listen, think and speak right here. I open apps and sites, answer, and set "
                          "timers and reminders.", 24, 102, 232, size=13, rgb=DIM, lines=4, h=72)
        self._label(card, "With Gemini I know more, and do longer jobs.", 24, 178, 232, size=13, rgb=DIM, lines=2, h=36)
        self.local_words = self._label(card, "", 24, 224, 232, size=12, rgb=DIM, lines=2, h=32)
        self.local_button = self._pill(card, "", 24, 268, 232, 42, self._run_here, primary=False, size=14)
        self._local_paint()
        return card

    def _run_here(self) -> None:
        """The card's one button: use this Mac and fetch what that needs, or stop fetching."""
        from mint.app import local_live
        if local_live.setup()["state"] in ("downloading", "verifying"):
            threading.Thread(target=self._local_do, args=(local_live.cancel, ""), name="onboarding-local", daemon=True).start()
        elif local_live.ready() and prefs.get("runs_on") == "mac":
            if self._has_key():               # "Use Gemini": back to the key that is here
                threading.Thread(target=self._local_do, args=(lambda: None, ""), name="onboarding-local", daemon=True).start()
        else:
            threading.Thread(target=self._local_do, args=(lambda: local_live.get(self._local_told), "mac"),
                             name="onboarding-local", daemon=True).start()

    def _local_do(self, work, runs_on: str) -> None:
        try:
            prefs.set("runs_on", runs_on)
            work()
        except Exception:
            log.exception("onboarding: running on this Mac")
        AppHelper.callAfter(self._local_moved)

    def _local_told(self) -> None:
        """A download moved on (its own thread; many times a second)."""
        from mint.app import local_live
        if local_live.setup()["state"] in ("downloading", "verifying") and time.monotonic() - self._local_at < 0.5:
            return
        self._local_at = time.monotonic()
        AppHelper.callAfter(self._local_moved)

    def _local_moved(self) -> None:
        if self.view is None or PAGES[self.page] != "connect" or getattr(self, "local_words", None) is None:
            return
        self._local_paint()
        self._paint_chrome(animated=False)

    def _local_paint(self) -> None:
        from mint.app import local_live
        from mint.ui.settings_local import gb
        setup, chosen = local_live.setup(), prefs.get("runs_on") == "mac"
        if setup["state"] == "verifying":
            words, button = "Checking the download…", "Cancel"
        elif setup["state"] == "downloading":
            words = f"Downloading… {int(100 * setup['done'] / max(1, setup['total']))}%. You can go on meanwhile."
            button = "Cancel"
        elif setup["missing"]:
            words = f"The download stopped: {setup['error']}" if setup["error"] else f"One download, {gb(setup['total'])}."
            button = "Try again" if setup["error"] else "Run on this Mac"
        else:
            words, button = ("✓  Ready. No key needed.", "Use Gemini" if self._has_key() else "Using this Mac") if chosen else ("Everything it needs is here.", "Run on this Mac")
        self.local_words.setStringValue_(words)
        self.local_words.setTextColor_(_ns(OK if words.startswith("✓") else DIM))
        self.local_button.label.setStringValue_(button)
        self._center(self.local_button)

    # jev: the optional TypeSafe key

    def _page_jev(self, page) -> list:
        items = self._heading(page, "Optional", "Make me quicker with Jev.",
                              "Jev picks the right button, link or field in a fraction of a second, so I click "
                              "around websites and apps faster and more surely. You can skip this - then Gemini "
                              "makes those choices.")
        steps = (("Open TypeSafe's console", "Sign in, then go to API keys."),
                 ("Create a key", "Copy the key it shows."),
                 ("Paste it here", "I'll check it with TypeSafe and save it."))
        y = 206
        for n, (title, text) in enumerate(steps, 1):
            badge = gfx.number_badge(str(n), 26, _cg(SKY), _cg(WHITE), 13)
            holder = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(80, y + 2, 26, 26))
            holder.setWantsLayer_(True)
            badge.setPosition_(Quartz.CGPointMake(13, 13))
            holder.layer().addSublayer_(badge)
            page.addSubview_(holder)
            items.append(holder)
            items.append(self._label(page, title, 120, y, 300, size=16, weight=AppKit.NSFontWeightSemibold))
            items.append(self._label(page, text, 120, y + 24, 400, size=13, rgb=DIM))
            if n == 1:
                items.append(self._pill(page, "console.typesafe.ai", 364, y - 2, 210, 36, self._open_typesafe,
                                        primary=False, symbol="arrow.up.right", size=13, trailing=True))
            y += 64
        has = bool(os.environ.get(JEV_ENV))
        box = self._secret_field(page, "jev_key", 80, y + 4, 380,
                                 "Saved ✓ - paste a new key to replace it" if has else "Paste your TypeSafe API key")
        items.append(box)
        items.append(self._pill(page, "Save", 470, y + 4, 104, 46, self._submit_jev, primary=True,
                                symbol="arrow.right", size=14, trailing=True))
        self.jev_status = self._label(page, "", 80, y + 60, 494, size=13, weight=AppKit.NSFontWeightMedium, lines=2)
        items.append(self.jev_status)
        if has:
            self._jev_said("ok", "Jev is set up.")
        card = self._card(page, 620, 196, 280, 300, radius=22)
        self._tile(card, "bolt.fill", (0.64, 0.47, 1.0), 24, 24, size=38)
        self._label(card, "Good to know", 24, 76, 232, size=15, weight=AppKit.NSFontWeightSemibold)
        notes = ("Optional: everything works without it.",
                 "The key stays on this Mac, in a file only you can read.",
                 "Add or change it any time in Settings ▸ Models & agents.")
        ny = 104
        for note in notes:
            dot = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(24, ny + 3, 12, 12))
            dot.setImage_(gfx.symbol("checkmark", 10, weight="bold"))
            dot.setContentTintColor_(_ns(OK))
            card.addSubview_(dot)
            label = self._label(card, note, 44, ny, 214, size=13, rgb=DIM, lines=3, h=54)
            used = label.cell().cellSizeForBounds_(AppKit.NSMakeRect(0, 0, 214, 200)).height
            ny += used + 14
        items.append((card, 0.18, 0.94))
        return items

    def _open_typesafe(self) -> None:
        AppKit.NSWorkspace.sharedWorkspace().openURL_(AppKit.NSURL.URLWithString_(TYPESAFE_KEYS))
        self._jev_said("info", "TypeSafe's console is open in your browser. Create a key, copy it, then press Paste.")

    def _submit_jev(self) -> None:
        """The button by the field: check the key typed or pasted in it; an empty field takes the clipboard."""
        field = self.fields.get("jev_key")
        text = "".join(str(field.stringValue() if field is not None else "").split())
        if text:
            self._check_jev(text)
        else:
            self._paste_jev()

    def _paste_jev(self) -> None:
        text = AppKit.NSPasteboard.generalPasteboard().stringForType_(AppKit.NSPasteboardTypeString) or ""
        text = "".join(str(text).split())
        if not text:
            self._jev_said("bad", "The clipboard is empty. Copy the key in TypeSafe's console first.")
            return
        field = self.fields.get("jev_key")
        if field is not None:
            field.setStringValue_(text)
        self._check_jev(text)

    def _jev_said(self, kind: str, words: str) -> None:
        if getattr(self, "jev_status", None) is None:
            return
        rgb = {"ok": OK, "bad": (0.85, 0.22, 0.2), "info": DIM, "busy": DEEP}.get(kind, DIM)
        mark = {"ok": "✓  ", "bad": "✕  ", "busy": "…  "}.get(kind, "")
        self.jev_status.setStringValue_(mark + words)
        self.jev_status.setTextColor_(_ns(rgb))
        _enter(self.jev_status, 0.0, rise=6)
        if kind == "ok":
            self._paint_chrome(animated=False)

    def _check_jev(self, key: str) -> None:
        """Ask TypeSafe whether the key works, then save it. Off the main thread."""
        key = "".join(str(key or "").split())
        if len(key) < 16:
            self._jev_said("bad", "That doesn't look like a whole key. Copy it again from the console.")
            return
        self._jev_said("busy", "Checking the key with TypeSafe…")

        def run():
            verdict, words = _verify_jev_key(key)
            if verdict in ("ok", "offline"):
                try:
                    _save_jev_key(key)
                except Exception as error:
                    verdict, words = "bad", f"Couldn't save it: {error}"
            AppHelper.callAfter(self._jev_checked, verdict, words)
        threading.Thread(target=run, name="onboarding-jev-key", daemon=True).start()

    def _jev_checked(self, verdict: str, words: str) -> None:
        if self.view is None or PAGES[self.page] != "jev":
            return
        if verdict == "ok":
            self._jev_said("ok", "Jev is set up. Clicking just got quicker.")
            for orb, _host in self.orbs:
                orb.celebrate()
        elif verdict == "offline":
            self._jev_said("info", words)
        else:
            field = self.fields.get("jev_key")
            self._bad_jev = "".join(str(field.stringValue()).split()) if field is not None else None
            self._jev_said("bad", words)

    def _secret_field(self, view, key, x, y, w, placeholder):
        box = _OnbFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(x, y, w, 46))
        box.setWantsLayer_(True)
        box.layer().setCornerRadius_(14)
        box.layer().setBorderColor_(_cg(WHITE, 0.0))
        box.layer().setBorderWidth_(1.5)
        _glass(box, 14)
        field = AppKit.NSSecureTextField.alloc().initWithFrame_(AppKit.NSMakeRect(14, 12, w - 28, 24))
        field.setBezeled_(False)
        field.setDrawsBackground_(False)
        field.setFocusRingType_(AppKit.NSFocusRingTypeNone)
        field.setFont_(_font(15, AppKit.NSFontWeightMedium))
        field.setTextColor_(_ns(INK))
        field.setPlaceholderAttributedString_(AppKit.NSAttributedString.alloc().initWithString_attributes_(
            placeholder, {AppKit.NSForegroundColorAttributeName: _ns(DIM, 0.75),
                          AppKit.NSFontAttributeName: _font(15, AppKit.NSFontWeightMedium)}))
        field.cell().setUsesSingleLineMode_(True)
        field.cell().setScrollable_(True)
        field.setDelegate_(self.target)
        box.addSubview_(field)
        view.addSubview_(box)
        self.fields[key] = field
        self.boxes[objc.pyobjc_id(field)] = box
        return box

    @staticmethod
    def _has_key() -> bool:
        return bool(os.environ.get(config.API_KEY_ENV))

    def _has_brain(self) -> bool:
        """Something to think with: a Gemini key, or this Mac, with its models here or on their way."""
        from mint.app import local_live
        if prefs.get("runs_on") == "mac" or not self._has_key():
            return local_live.chosen() and (local_live.ready() or bool(local_live.setup()["state"]))
        return True

    def _open_studio(self) -> None:
        AppKit.NSWorkspace.sharedWorkspace().openURL_(AppKit.NSURL.URLWithString_(STUDIO))
        self._key_said("info", "AI Studio is open in your browser. Create a key, copy it, then press Paste.")

    def _submit_key(self) -> None:
        """The button by the field: check the key typed or pasted in it; an empty field takes the clipboard."""
        field = self.fields.get("gemini_key")
        text = "".join(str(field.stringValue() if field is not None else "").split())
        if text:
            self._check_key(text)
        else:
            self._paste_key()

    def _paste_key(self) -> None:
        text = AppKit.NSPasteboard.generalPasteboard().stringForType_(AppKit.NSPasteboardTypeString) or ""
        text = "".join(str(text).split())
        if not text:
            self._key_said("bad", "The clipboard is empty. Copy the key in AI Studio first.")
            return
        field = self.fields.get("gemini_key")
        if field is not None:
            field.setStringValue_(text)
        self._check_key(text)

    def _key_said(self, kind: str, words: str) -> None:
        if getattr(self, "key_status", None) is None:
            return
        rgb = {"ok": OK, "bad": (0.85, 0.22, 0.2), "info": DIM, "busy": DEEP}.get(kind, DIM)
        mark = {"ok": "✓  ", "bad": "✕  ", "busy": "…  "}.get(kind, "")
        self.key_status.setStringValue_(mark + words)
        self.key_status.setTextColor_(_ns(rgb))
        _enter(self.key_status, 0.0, rise=6)
        if kind == "ok":
            self._paint_chrome(animated=False)

    def _check_key(self, key: str) -> None:
        """Ask Google whether the key works (a list of models), then save it. Off the main thread."""
        key = "".join(str(key or "").split())
        if len(key) < 20:
            self._key_said("bad", "That doesn't look like a whole key. Copy it again from AI Studio.")
            return
        self._key_said("busy", "Checking the key with Google…")

        def run():
            verdict, words = _verify_key(key)
            if verdict in ("ok", "offline"):
                try:
                    from mint.agents import catalog
                    catalog.write_key(config.API_KEY_ENV, key)
                    from mint.core import gemini_keys, llm
                    gemini_keys._bench.clear()
                    llm._client_cache = None
                    if prefs.get("runs_on") == "mac":       # (they first took this Mac, and now connect Gemini)
                        prefs.set("runs_on", "")
                except Exception as error:
                    verdict, words = "bad", f"Couldn't save it: {error}"
            AppHelper.callAfter(self._key_checked, verdict, words)
        threading.Thread(target=run, name="onboarding-key", daemon=True).start()

    def _key_checked(self, verdict: str, words: str) -> None:
        if self.view is None or PAGES[self.page] != "connect":
            return
        if verdict == "ok":
            self._key_said("ok", "Connected. I can hear and talk now.")
            self._local_moved()
            for orb, _host in self.orbs:
                orb.celebrate()
        elif verdict == "offline":
            self._key_said("info", words)
        else:
            field = self.fields.get("gemini_key")
            self._bad_key = "".join(str(field.stringValue()).split()) if field is not None else None
            self._key_said("bad", words)

    # --- connect a subscription ----------------------------------------------------------------------

    def _page_subscribe(self, page) -> list:
        items = self._heading(page, "Optional", "Connect a subscription.",
                              "Optional - lets Mint reason and do bigger things with a plan you already pay for. "
                              "Pick one; Gemini keeps the voice and answers whenever a plan can't.")
        self.sub_cards, self.sub_facts, self.sub_busy, self.sub_url = {}, {}, "", ""
        cw, gap, x = 262, 20, 80
        for name, title, line, symbol, rgb, _get, _app in SUBSCRIPTIONS:
            card = self._card(page, x, 206, cw, 214, radius=22, action=lambda n=name: self._sub_pick(n))
            self._tile(card, symbol, rgb, 22, 22, size=44)
            self._label(card, title, 22, 80, cw - 44, size=18, weight=AppKit.NSFontWeightBold, rounded=True)
            self._label(card, line, 22, 110, cw - 44, size=13, rgb=DIM, lines=3, h=58)
            mark = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(22, 180, 16, 16))
            card.addSubview_(mark)
            words = self._label(card, "Checking…", 44, 178, cw - 66, size=13, weight=AppKit.NSFontWeightSemibold,
                                rgb=DIM)
            self.sub_cards[name] = {"card": card, "words": words, "mark": mark}
            items.append((card, 0.1 + 0.06 * len(self.sub_cards), 0.94))
            x += cw + gap
        # Google's login ends with a code the user pastes: this row shows only while one is waiting.
        self.sub_code_label = self._label(page, "Paste the code Google shows you after you sign in", 80, 446, 560,
                                          size=14, weight=AppKit.NSFontWeightSemibold)
        self.sub_code_box = self._field(page, "google_code", 80, 474, 420, "Code, or the address of the page you land on", "")
        self.sub_code_go = self._pill(page, "Done", 512, 474, 110, 46, self._sub_submit_code, primary=True,
                                      symbol="checkmark", size=14, trailing=True)
        self.sub_code_cancel = self._text_button(page, "Cancel", 636, 483, 80, self._sub_cancel)
        self.sub_status = self._label(page, "", 80, 534, 800, size=13, weight=AppKit.NSFontWeightMedium, lines=2)
        self._sub_code_row(False)
        self._paint_subs()
        self._sub_load()
        return items

    def _sub_code_row(self, show: bool) -> None:
        for view in (self.sub_code_label, self.sub_code_box, self.sub_code_go, self.sub_code_cancel):
            view.setHidden_(not show)

    def _paint_subs(self) -> None:
        if self.view is None or PAGES[self.page] != "subscribe":
            return
        brain = prefs.get("brain")
        for name, entry in self.sub_cards.items():
            chosen = brain == name and bool((self.sub_facts.get(name) or {}).get("signed_in"))
            app = next(i[6] for i in SUBSCRIPTIONS if i[0] == name)
            state, words = sub_words(self.sub_facts.get(name), chosen, busy=self.sub_busy == name, app=app)
            entry["words"].setStringValue_(words)
            rgb = {"chosen": OK, "in": OK, "missing": DIM, "busy": DEEP}.get(state, DEEP if state == "out" else DIM)
            entry["words"].setTextColor_(_ns(rgb))
            symbol = {"chosen": "checkmark.circle.fill", "in": "checkmark.circle", "missing": "arrow.down.circle",
                      "busy": "ellipsis.circle"}.get(state, "person.crop.circle.badge.plus")
            entry["mark"].setImage_(gfx.symbol(symbol, 14))
            entry["mark"].setContentTintColor_(_ns(rgb))
            card = entry["card"]
            card.chosen = chosen
            _tint(card, SKY, 0.22 if chosen else 0.0)
            card.layer().setBorderWidth_(2.0 if chosen else 0.0)
            card.layer().setBorderColor_(_cg(SKY, 0.9))
        self._paint_chrome(animated=False)

    def _sub_load(self) -> None:
        """Ask each plan's CLI who is signed in (off the main thread), then paint."""
        token = self.sub_token = getattr(self, "sub_token", 0) + 1

        def run():
            for name, *_ in SUBSCRIPTIONS:
                facts = sub_facts(name)
                AppHelper.callAfter(self._sub_known, token, name, facts)
        threading.Thread(target=run, name="onboarding-subs", daemon=True).start()

    def _sub_known(self, token: int, name: str, facts: dict) -> None:
        if token == getattr(self, "sub_token", None) and self.view is not None and PAGES[self.page] == "subscribe":
            self.sub_facts[name] = facts
            self._paint_subs()

    def _sub_say(self, kind: str, words: str) -> None:
        rgb = {"ok": OK, "bad": (0.85, 0.22, 0.2), "info": DIM, "busy": DEEP}.get(kind, DIM)
        mark = {"ok": "✓  ", "bad": "✕  ", "busy": "…  "}.get(kind, "")
        self.sub_status.setStringValue_(mark + words)
        self.sub_status.setTextColor_(_ns(rgb))
        _enter(self.sub_status, 0.0, rise=6)

    def _sub_pick(self, name: str) -> None:
        """A click on a card: Get it (not installed), use it (signed in), or sign in."""
        if self.sub_busy:
            return
        facts = self.sub_facts.get(name)
        if facts is None:
            return
        info = next(i for i in SUBSCRIPTIONS if i[0] == name)
        if not facts.get("installed"):
            AppKit.NSWorkspace.sharedWorkspace().openURL_(AppKit.NSURL.URLWithString_(info[5]))
            self._sub_say("info", f"The {info[6]} download page is open. Install it, then click the card again.")
            return
        if facts.get("signed_in"):
            sub_choose(name)
            self._paint_subs()
            self._sub_say("ok", f"{info[1]} now does Mint's thinking. Change it any time in Settings.")
            return
        self.sub_busy = name
        self._paint_subs()
        self._sub_say("busy", "Sign in in the browser that just opened." if name != "google" else
                      "Sign in with Google in the browser, then copy the code it shows.")

        def run():
            def url(_link):
                AppHelper.callAfter(self._sub_ask_code)
            ok = sub_sign_in(name, url)
            note = ""
            if not ok:
                try:
                    note = sub_plan(name).login_note()
                except Exception:
                    note = ""
            facts_now = sub_facts(name) if ok else self.sub_facts.get(name) or {}
            AppHelper.callAfter(self._sub_signed_in, name, ok, note, facts_now)
        threading.Thread(target=run, name="onboarding-subscribe", daemon=True).start()

    def _sub_ask_code(self) -> None:
        if self.view is None or PAGES[self.page] != "subscribe":
            return
        self._sub_code_row(True)
        field = self.fields.get("google_code")
        if field is not None:
            try:                                             # a code (or its page's address) already copied: prefilled,
                from mint.agents import agy_plan  # never sent until the user presses Done
                text = AppKit.NSPasteboard.generalPasteboard().stringForType_(AppKit.NSPasteboardTypeString) or ""
                if agy_plan.looks_like_code(str(text)):
                    field.setStringValue_(str(text).strip())
            except Exception:
                pass
            self.window.makeFirstResponder_(field)

    def _sub_submit_code(self) -> None:
        from mint.agents import agy_plan
        field = self.fields.get("google_code")
        text = str(field.stringValue() if field is not None else "").strip()
        if not text:
            text = str(AppKit.NSPasteboard.generalPasteboard().stringForType_(AppKit.NSPasteboardTypeString) or "")
        if agy_plan.submit_code(text):
            self._sub_say("busy", "Checking with Google…")
        else:
            self._sub_say("bad", "That doesn't look like Google's code. Copy it again from the page.")

    def _sub_cancel(self) -> None:
        name, self.sub_busy = self.sub_busy, ""
        if name:
            try:
                sub_cancel(name)
            except Exception:
                log.exception("cancel sign-in")
        self._sub_code_row(False)
        self._sub_say("info", "")
        self._paint_subs()

    def _sub_signed_in(self, name: str, ok: bool, note: str, facts: dict) -> None:
        if self.sub_busy != name:                           # cancelled meanwhile
            return
        self.sub_busy = ""
        if self.view is None or PAGES[self.page] != "subscribe":
            return
        self._sub_code_row(False)
        info = next(i for i in SUBSCRIPTIONS if i[0] == name)
        if ok:
            self.sub_facts[name] = {"installed": True, "signed_in": True}
            self._paint_subs()
            self._sub_say("ok", f"Signed in. {info[1]} now does Mint's thinking.")
            for orb, _host in self.orbs:
                orb.celebrate()
        else:
            self._paint_subs()
            self._sub_say("bad", note or f"{info[1]} didn't sign in. Click the card to try again.")

    def _page_voice(self, page) -> list:
        items = self._heading(page, "Voice", "Pick my voice.",
                              "Tap a voice to hear it. You can change it any time in Settings ▸ Voice.")
        from mint.tools.extra import VOICES as TONES
        from mint.voice.voices import GENDER
        self.voice = str(prefs.get("voice_name") or config.VOICE)
        self.voice_cards = {}
        for i, name in enumerate(VOICES):
            col, row = i % 3, i // 3
            card = self._card(page, 80 + col * 282, 208 + row * 122, 266, 106, action=lambda n=name: self._pick_voice(n))
            avatar = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(20, 27, 52, 52))
            avatar.setWantsLayer_(True)
            grad = Quartz.CAGradientLayer.layer()
            grad.setFrame_(Quartz.CGRectMake(0, 0, 52, 52))
            grad.setCornerRadius_(26)
            hue = (_mint(), BLUE, VIOLET, ORANGE, PINK, GREEN)[i]
            grad.setColors_([_cg(hue, 0.95), _cg(tuple(c * 0.6 for c in hue), 0.95)])
            grad.setStartPoint_(Quartz.CGPointMake(0, 1))
            grad.setEndPoint_(Quartz.CGPointMake(1, 0))
            avatar.layer().addSublayer_(grad)
            bars = []
            for b in range(4):
                bar = Quartz.CALayer.layer()
                bar.setFrame_(Quartz.CGRectMake(15 + b * 6.5, 16, 3.5, 20))
                bar.setCornerRadius_(1.75)
                bar.setBackgroundColor_(_cg(WHITE, 0.95))
                bar.setAffineTransform_(Quartz.CGAffineTransformMakeScale(1, (0.35, 0.8, 0.55, 0.3)[b]))
                avatar.layer().addSublayer_(bar)
                bars.append(bar)
            card.addSubview_(avatar)
            self._label(card, name, 88, 28, 150, size=18, weight=AppKit.NSFontWeightSemibold, rounded=True)
            self._label(card, f"{GENDER.get(name, '').capitalize()} · {TONES.get(name, '')}", 88, 54, 150, size=13,
                        rgb=DIM)
            state = self._label(card, "", 88, 74, 160, size=11, weight=AppKit.NSFontWeightMedium, rgb=_accent())
            check = gfx.number_badge("", 22, _cg(SKY), _cg(WHITE), 11)
            check.setPosition_(Quartz.CGPointMake(266 - 22, 22))
            mark = Quartz.CALayer.layer()
            mark.setFrame_(Quartz.CGRectMake(5, 5, 12, 12))
            mark.setContents_(gfx.cg_image(gfx.symbol("checkmark", 9, weight="bold", white=True)))
            mark.setContentsGravity_(Quartz.kCAGravityResizeAspect)
            check.addSublayer_(mark)
            card.top.layer().addSublayer_(check)
            card.bars, card.state, card.check = bars, state, check
            self.voice_cards[name] = card
            self._paint_voice(name)
            items.append((card, 0.0, 0.94))
        items.append(self._label(page, "30 voices in all, and a speaking style of your own, in Settings ▸ Voice.",
                                 80, 468, 600, size=12, rgb=DIM, alpha=0.85))
        return items

    def _paint_voice(self, name: str) -> None:
        card = self.voice_cards[name]
        mint = _accent()
        on = name == self.voice
        card.chosen = on
        _tint(card, mint, 0.16) if on else _tint(card)
        card.layer().setBorderColor_(_cg(mint, 0.9) if on else _cg(WHITE, 0.0))
        card.layer().setBorderWidth_(1.5 if on else 0)
        card.check.setOpacity_(1.0 if on else 0.0)

    def _pick_voice(self, name: str) -> None:
        old, self.voice = self.voice, name
        for n in (old, name):
            if n in self.voice_cards:
                self._paint_voice(n)
        card = self.voice_cards[name]
        _pop(card)
        card.state.setStringValue_("Getting ready…")
        from mint.voice import voices

        def started(error):
            if error:
                card.state.setStringValue_("Couldn't play it just now")
                return
            card.state.setStringValue_("Playing")
            self._dance(card, 4.5)
            AppHelper.callLater(4.5, lambda: card.state.setStringValue_(""))
        voices.preview(name, "", started)

    @staticmethod
    def _dance(card, seconds: float) -> None:
        for i, bar in enumerate(card.bars):
            dance = Quartz.CAKeyframeAnimation.animationWithKeyPath_("transform.scale.y")
            dance.setValues_([0.3, 1.0, 0.45, 0.85, 0.3])
            dance.setDuration_(0.7 + i * 0.13)
            dance.setRepeatCount_(seconds / (0.7 + i * 0.13))
            bar.addAnimation_forKey_(dance, "dance")

    # hear: "Say Hey Mint"

    def _page_hear(self, page) -> list:
        me = prefs.name()
        phrase = f"Hey {me}"
        voice = prefs.voice()
        items = self._heading(page, "Microphone", f"Say “{phrase}”." if voice else "Voice is off.",
                              "You type and I answer in the chat, so you can go on to the next page. Rather talk to me? Turn it on "
                              "here, and I check that I can hear you." if not voice else
                              "Let's check I can hear you. Press Listen, then say it - no training needed. "
                              "If something is in the way, I'll tell you what.")
        box = self._card(page, 80, 204, W - 160, 236, radius=18, fill=0.2)
        items.append((box, 0.1, 0.97))
        self._tile(box, "mic.fill", _mint(), 24, 24, size=40)
        self.hear_state = self._label(box, "Ready when you are." if voice else "Nothing is listening.", 80, 30, W - 160 - 300, size=17,
                                      weight=AppKit.NSFontWeightSemibold)
        track = Quartz.CALayer.layer()
        track.setFrame_(Quartz.CGRectMake(80, 64, W - 160 - 300, 10))
        track.setCornerRadius_(5)
        track.setBackgroundColor_(_cg(INK, 0.08))
        fill = Quartz.CALayer.layer()
        fill.setFrame_(Quartz.CGRectMake(0, 0, 0, 10))
        fill.setCornerRadius_(5)
        fill.setBackgroundColor_(_cg(_mint()))
        track.addSublayer_(fill)
        box.top.layer().addSublayer_(track)
        self.hear_track, self.hear_fill = track, fill
        self.hear_result = self._label(box, "", 80, 90, W - 160 - 110, size=14, rgb=INK, lines=5, h=120)
        listen = self._pill(box, "Listen" if voice else "Turn voice on", W - 160 - 200, 22, 176, 44, self._hear_listen, symbol="waveform")
        self.hear_button = listen
        items.append(listen)
        teach_y = 452
        self.hear_teach = self._pill(page, "Teach it my voice · 15 s", 80, teach_y, 250, 40, self._hear_teach,
                                     primary=False, symbol="person.wave.2", size=14)
        self.hear_teach.setHidden_(not voice)
        items.append(self.hear_teach)
        custom = me.lower() != "mint"
        self.hear_teach_state = self._label(page, (f"Recommended for a new name: “{phrase}” was learned from the Mac's "
                                                   "own voices - four takes of yours make it sure of you. "
                                                   if custom else f"Optional: four takes of “{phrase}” so it is surer "
                                                   "of your voice and accent. ") + "Learns in the background.",
                                            346, teach_y + 2, W - 160 - 270, size=13, rgb=DIM, lines=2)
        self.hear_teach_state.setHidden_(not voice)
        items.append(self.hear_teach_state)
        lock = self._label(page, "Only your voice (the voice lock) is optional too - Settings ▸ Voice & "
                                       "wake word, any time.", 80, 512, W - 160, size=12, rgb=DIM, alpha=0.85)
        lock.setHidden_(not voice)
        items.append(lock)
        self.mic_test = None
        return items

    def _hear_level(self, level: float, score: float, need: float) -> None:
        def paint():
            if self.view is None or PAGES[self.page] != "hear":
                return
            width = self.hear_track.frame().size.width
            Quartz.CATransaction.begin()
            Quartz.CATransaction.setAnimationDuration_(0.08)
            self.hear_fill.setFrame_(Quartz.CGRectMake(0, 0, width * max(0.02, min(1.0, level)), 10))
            Quartz.CATransaction.commit()
        AppHelper.callAfter(paint)

    def _hear_listen(self) -> None:
        from mint.agents.runtime import hub
        from mint.voice import mictest
        session = getattr(hub, "mint", None)
        if getattr(self, "mic_test", None) is not None:
            return
        if not prefs.voice():
            prefs.hear_again()
            self._go(self.page)                       # the page as it is with voice on: Listen, and the teaching
            return
        if session is None:
            self.hear_state.setStringValue_("I'm still starting - try again in a moment.")
            return
        if not prefs.hears():
            prefs.hear_again()                        # the test is the user asking to be heard
        self.hear_state.setStringValue_(f"Listening… say “Hey {prefs.name()}”")
        self.hear_result.setStringValue_("")

        def done(findings, facts):
            def show():
                self.mic_test = None
                if self.view is None or PAGES[self.page] != "hear":
                    return
                self.hear_fill.setFrame_(Quartz.CGRectMake(0, 0, 0, 10))
                good = any(kind == "ok" for kind, _ in findings) and not any(k == "problem" for k, _ in findings)
                self.hear_state.setStringValue_("I can hear you. ✓" if good else "Not quite yet.")
                marks = {"ok": "✓", "problem": "✗", "tip": "•"}
                self.hear_result.setStringValue_("\n".join(f"{marks.get(k, '•')} {w}" for k, w in findings))
                self.hear_button.label.setStringValue_("Listen again")
                self._center(self.hear_button)
                if good:
                    _pop(self.hear_button)
            AppHelper.callAfter(show)
        self.mic_test = mictest.run(session, self._hear_level, done)

    def _hear_teach(self) -> None:
        from mint.voice import wake_train
        if getattr(self, "_teaching", False):
            return
        self._teaching = True
        phrase = f"Hey {prefs.name()}"
        if not prefs.hears():
            prefs.hear_again()

        def say(text):
            AppHelper.callAfter(lambda: self.hear_teach_state.setStringValue_(text))

        def run():
            try:
                takes = wake_train.record_samples(4, 2.5, lambda i, n, stage: say(
                    f"Say “{phrase}” now ({i + 1} of {n})…" if stage == "say" else f"Got {i + 1} of {n}."))
                if sum(1 for t in takes if t.size > 16000 * 0.3) < 3:
                    say("I didn't catch enough of that - try again, a little closer.")
                    self._teaching = False
                    return
                say("Learning your voice in the background (about a minute and a half) - carry on.")

                def done(path, problem):
                    self._teaching = False
                    say(problem or f"Done - “{phrase}” now knows your voice. ✓")
                    if path is not None:
                        from mint.agents.runtime import hub
                        if getattr(hub, "mint", None) is not None:
                            hub.mint.refresh_voice_lock()      # reloads the wake word model
                wake_train.start(phrase, takes, None, done)
            except Exception as error:
                log.exception("teaching the wake word")
                self._teaching = False
                say(f"Couldn't record just now ({error}). It works without this.")
        threading.Thread(target=run, daemon=True, name="onboarding-takes").start()

    # permissions

    def _page_permissions(self, page) -> list:
        items = self._heading(page, "Permissions", "Let me help properly.",
                              "macOS asks you to allow each of these. " + (
                                  "I can't work without the microphone; the rest unlock more of what I can do." if prefs.voice() else
                                  "Each one unlocks more of what I can do."))
        self.summary = self._pill(page, "", W - 80 - 150, 104, 150, 32, lambda: None, primary=False, size=13)
        self.summary.on_click = None
        items.append(self.summary)
        box = self._card(page, 80, 204, W - 160, 6 * 58 + 8, radius=18, fill=0.2)
        items.append((box, 0.1, 0.97))
        self.perm_rows = {}
        for i, (kind, symbol, rgb, title, why, required) in enumerate(PERMISSIONS):
            y = 4 + i * 58
            if i:
                line = Quartz.CALayer.layer()
                line.setFrame_(Quartz.CGRectMake(70, y, W - 160 - 90, 0.5))
                line.setBackgroundColor_(_cg(INK, 0.08))
                box.top.layer().addSublayer_(line)
            self._tile(box, symbol, rgb, 20, y + 11)
            label = self._label(box, title, 70, y + 10, 300, size=15, weight=AppKit.NSFontWeightSemibold)
            if required and (kind != "microphone" or prefs.voice()):
                label.sizeToFit()
                self._label(box, "REQUIRED", 70 + label.frame().size.width + 8, y + 13, 70, size=9,
                            weight=AppKit.NSFontWeightBold, rgb=(0.86, 0.18, 0.4))
            self._label(box, why, 70, y + 31, 520, size=13, rgb=DIM)
            button = self._pill(box, "Allow", W - 160 - 20 - 132, y + 13, 132, 32, lambda k=kind: self._allow(k),
                                primary=False, size=13)
            button.label.setTextColor_(_ns(DEEP))
            _tint(button, WHITE, 0.6)
            button.on_hover = lambda on, b=button: _tint(b, WHITE, 0.9 if on else 0.6)
            done = self._label(box, "Allowed", W - 160 - 20 - 132, y + 19, 132, size=13,
                               weight=AppKit.NSFontWeightSemibold, rgb=OK, align=AppKit.NSTextAlignmentRight)
            self.perm_rows[kind] = (button, done, None)
        self._check_permissions(first=True)
        items.append(self._label(page, "If macOS asks to quit and reopen, say yes. I'll come back to this page.",
                                 80, 566, W - 160, size=12, rgb=DIM, align=AppKit.NSTextAlignmentCenter))
        return items

    def _status(self, kind: str) -> str:
        """'allowed', 'denied' (only System Settings can change it) or 'ask' (permissions.status)."""
        from mint.core import permissions
        return permissions.status(kind, self.asked, wait=0.0)      # main thread, every second

    def _allow(self, kind: str) -> None:
        from mint.core import permissions
        permissions.ask(kind, self.asked)

    def _check_permissions(self, first: bool = False) -> None:
        allowed = 0
        for kind, (button, done, last) in list(self.perm_rows.items()):
            status = self._status(kind)
            allowed += status == "allowed"
            if status == last:
                continue
            button.setHidden_(status == "allowed")
            done.setHidden_(status != "allowed")
            text = "Open Settings" if status == "denied" else "Allow"
            if button.label.stringValue() != text:
                button.label.setStringValue_(text)
                self._center(button)
            if status == "allowed":
                done.setStringValue_("✓  Allowed")
                if not first:
                    _pop(done)
            self.perm_rows[kind] = (button, done, status)
        text = f"{allowed} of {len(PERMISSIONS)} allowed"
        if self.summary.label.stringValue() != text:
            self.summary.label.setStringValue_(text)
            self.summary.label.setTextColor_(_ns(OK if allowed == len(PERMISSIONS) else INK))
            self._center(self.summary)
            if not first:
                _pop(self.summary)

    # use apps by itself (optional)

    def _page_apps(self, page) -> list:
        on = bool(prefs.get("operator_enabled"))
        self.apps_yes = self.apps_no = self.apps_off = None
        self.apps_state = self._apps_state()
        items = self._heading(page, "Optional", "I can use apps by myself." if on else "Let me use apps by myself?",
                              "Ask for something in an app and I click and type there myself, usually behind your "
                              "windows, so you can carry on.")
        if not on:
            return items + self._apps_offer(page)
        missing = self.apps_state
        items += self._apps_missing(page, missing) if missing else self._apps_tries(page)
        items.append(self._label(page, "I ask before sending, deleting or paying. Press Esc twice to stop me.",
                                 80, 494, W - 160, size=13, rgb=DIM))
        self.apps_off = self._text_button(page, "Turn it off", 80, 522, 90, lambda: self._use_apps(False))
        items.append(self.apps_off)
        return items

    def _apps_offer(self, page) -> list:
        facts = (("checkmark.shield", OK, "I ask before sending, deleting or paying",
                  "I tell you what I'm about to do, and wait for your yes."),
                 ("escape", ORANGE, "Press Esc twice to stop me", f"From any app. {'Saying' if prefs.voice() else 'Typing'} “stop” works too."),
                 ("eye", VIOLET, "I look at the app while I work",
                  "Pictures of its window go to the AI that does my thinking."))
        box = self._card(page, 80, 204, W - 160, len(facts) * 66 + 16, radius=18, fill=0.2)
        for i, (symbol, rgb, title, text) in enumerate(facts):
            y = 8 + i * 66
            self._tile(box, symbol, rgb, 20, y + 15)
            self._label(box, title, 70, y + 13, W - 260, size=15, weight=AppKit.NSFontWeightSemibold)
            self._label(box, text, 70, y + 35, W - 260, size=13, rgb=DIM)
        # Yes and no: the same size, side by side.
        self.apps_yes = self._pill(page, "Turn it on", W / 2 - 230, 446, 220, 48, lambda: self._use_apps(True))
        self.apps_no = self._pill(page, "Not now", W / 2 + 10, 446, 220, 48, self.next, primary=False)
        later = self._label(page, "You can change this any time in Settings ▸ General.", 0, 510, W, size=12, rgb=DIM,
                            align=AppKit.NSTextAlignmentCenter)
        return [(box, 0.1, 0.97), self.apps_yes, self.apps_no, later]

    def _apps_tries(self, page) -> list:
        words = f"✓  It's on. Try {'saying' if prefs.voice() else 'typing'} one of these to me:"
        if not self._has_brain():
            words = "It's on. Add your Gemini key first (the Connect page), then " + prefs.ask_word() + " one of these:"
        items = [self._label(page, words, 80, 214, W - 160, size=16, weight=AppKit.NSFontWeightSemibold, rgb=OK
                             if self._has_brain() else INK)]
        for i, (symbol, say, hint) in enumerate(APP_TRIES):
            card = self._card(page, 80 + i * 278, 256, 264, 190, radius=20)
            self._tile(card, symbol, (BLUE, ORANGE, VIOLET)[i], 20, 20, size=38)
            self._label(card, f"“{say}”", 20, 74, 228, size=15, weight=AppKit.NSFontWeightSemibold, lines=3, h=64)
            self._label(card, hint, 20, 148, 228, size=12, rgb=DIM, lines=2)
            items.append((card, 0.05 * i, 0.94))
        return items

    def _apps_missing(self, page, missing) -> list:
        items = [self._label(page, "It's on, but I can't use apps yet. macOS still has to allow:", 80, 214, W - 160,
                             size=16, weight=AppKit.NSFontWeightSemibold, rgb=(0.85, 0.22, 0.2))]
        rows = [p for p in PERMISSIONS if p[0] in missing]
        box = self._card(page, 80, 252, W - 160, len(rows) * 66 + 16, radius=18, fill=0.2)
        for i, (kind, symbol, rgb, title, why, _required) in enumerate(rows):
            y = 8 + i * 66
            self._tile(box, symbol, rgb, 20, y + 15)
            self._label(box, title, 70, y + 13, 400, size=15, weight=AppKit.NSFontWeightSemibold)
            self._label(box, why, 70, y + 35, 520, size=13, rgb=DIM)
            text = "Open Settings" if self._status(kind) == "denied" else "Allow"
            button = self._pill(box, text, W - 160 - 20 - 132, y + 17, 132, 32, lambda k=kind: self._allow(k),
                                primary=False, size=13)
            button.label.setTextColor_(_ns(DEEP))
        items.append((box, 0.1, 0.97))
        items.append(self._label(page, "If macOS asks to quit and reopen, say yes. I'll come back to this page.",
                                 80, 252 + len(rows) * 66 + 30, W - 160, size=12, rgb=DIM))
        return items

    def _apps_state(self) -> tuple:
        """The permissions using apps still lacks (only looked at once it is on)."""
        if not prefs.get("operator_enabled"):
            return ()
        return tuple(kind for kind in APP_NEEDS if self._status(kind) != "allowed")

    def _use_apps(self, on: bool) -> None:
        prefs.set("operator_enabled", on)       # the voice session reconnects for it (app/main.py)
        self._go(PAGES.index("apps"))

    # shortcuts

    def _page_shortcuts(self, page) -> list:
        items = self._heading(page, "Shortcuts", "Your keys to me.",
                              "They work in any app. Click a shortcut to change it; Esc cancels.")
        self.key_cards = {}
        off = {key for key, part in (("dictate", "speech"), ("clipboard", "clipboard")) if not parts.on(part)}
        if not prefs.voice():
            off.add("talk_hold")
        for i, (key, symbol, title, text, modifier_ok) in enumerate(s for s in SHORTCUTS if s[0] not in off):
            col, row = i % 2, i // 2
            card = self._card(page, 80 + col * 418, 204 + row * 168, 402, 152,
                              action=lambda k=key, m=modifier_ok: self._record(k, m))
            self._tile(card, symbol, (_accent(), BLUE, VIOLET, ORANGE)[i], 22, 22, size=38)
            self._label(card, title, 74, 22, 300, size=17, weight=AppKit.NSFontWeightSemibold, rounded=True)
            self._label(card, text, 74, 46, 306, size=13, rgb=DIM, lines=2)
            keys = _OnbFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(22, 98, 358, 36))
            card.addSubview_(keys)
            card.keys = keys
            change = self._label(card, "Change", 300, 106, 80, size=12, weight=AppKit.NSFontWeightMedium, rgb=DIM,
                                 align=AppKit.NSTextAlignmentRight)
            card.change = change
            card.on_hover = (lambda over, c=card: _tint(c, WHITE, 0.5 if over else 0.0)
                             or c.change.setTextColor_(_ns(DEEP if over else DIM)))
            self.key_cards[key] = card
            self._paint_keys(key)
            items.append((card, 0.0, 0.95))
        items += self._fn_offer(page)
        return items

    def _fn_offer(self, page) -> list:
        """fn is the dictation key but macOS gives it another job (emoji picker, input source, its own dictation): ask in
        plain words, once, below the cards ("Not now" is remembered: fn_key.should_offer). Never changed without the click."""
        from mint.voice import fn_key
        if not parts.on("speech") or not fn_key.should_offer((prefs.get("shortcuts") or {}).get("dictate"), "auto"):
            return []
        globe, shortcut = fn_key.problems("fn")
        note = self._label(page, "Let Mint set the 🌐 key for dictation? (macOS also uses it for emoji)", 80, 548, 480, size=13, rgb=DIM)
        yes = self._pill(page, "Yes, set it", 560, 542, 120, 32, lambda: None, primary=False, size=13)
        later = self._pill(page, "Not now", 690, 542, 90, 32, lambda: None, primary=False, size=13)

        def answer(accepted):
            if not accepted:
                fn_key.record("declined")
                note.setStringValue_("OK. You can set it any time in Settings ▸ Mint apps ▸ Dictation.")
                yes.setHidden_(True)
                later.setHidden_(True)
                return
            yes.label.setStringValue_("Setting…")

            def done(state):
                def show():
                    ok = state in ("fixed", "relogin")
                    fn_key.record("done" if ok else "declined", relogin=state == "relogin")
                    note.setStringValue_("The 🌐 key now only dictates." if state == "fixed" else
                                         "Done - takes effect after you log out and in." if ok else
                                         "Couldn't change it: System Settings ▸ Keyboard ▸ “Press 🌐 key to” ▸ Do Nothing.")
                    yes.setHidden_(True)
                    later.setHidden_(True)
                AppHelper.callAfter(show)
            fn_key.fix(done, globe=globe, shortcut=shortcut)
        yes.on_click = lambda: answer(True)
        later.on_click = lambda: answer(False)
        return [note, yes, later]

    # --- the Mint apps ------------------------------------------------------------------------------------------

    def _page_extras(self, page) -> list:
        self.extras_box = _OnbFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 196, W, 376))
        page.addSubview_(self.extras_box)
        items = self._heading(page, "Optional", "Pick your Mint apps.", "Small apps that each do one job, all free. "
                              "Add what you like now, or any time in Settings ▸ Mint apps.")
        self._extras_look()
        return items + [(card, 0.04 * n, 0.95) for n, card in enumerate(self._extras_fill())]

    def _extras_look(self) -> None:
        """Ask for the list, behind the page."""
        from mint.tools import mint_apps

        def look() -> None:
            try:
                mint_apps.look()
            finally:
                AppHelper.callAfter(self._extras_again, True)
        self.extras_looks += 1
        threading.Thread(target=look, daemon=True, name="mint-apps-list").start()

    def _extras_again(self, looked: bool = False) -> None:
        """Main thread: the cards anew if the page still shows and they would say something else now."""
        self.extras_looks -= looked
        if self.view is not None and PAGES[self.page] == "extras" and self._extras_now() != self.extras_drawn:
            self._extras_fill()

    def _extras_now(self) -> tuple:
        """All that the cards say: (every app with its state, the words of the empty card)."""
        extras = self._extras()
        room = 6 if len(extras) <= 6 else 5
        words = f"{len(extras) - room} more in Settings ▸ Mint apps" if len(extras) > room else \
            "" if any(extra[5] for extra in extras) else \
            "Looking for more…" if self.extras_looks else "No more apps right now. Is the Mac online?"
        return [(extra, self._extra_state(extra[0], extra[5])) for extra in extras[:room]], words

    @staticmethod
    def _extras() -> list:
        """What can be added, here already or not: [(page key, name, symbol, colour, one line, the app of the list)]."""
        from mint.core import parts
        from mint.tools import mint_apps
        from mint.ui import settings, settings_apps
        every = {**mint_apps.catalogue(), **mint_apps.installed()}
        titles = {key: (title, symbol) for key, title, symbol in settings.PAGES}
        first = {ident: n for n, ident in enumerate(mint_apps.featured())}        # (there is room for six: the featured ones)
        return [(settings.ADDED + a.id, a.name, a.symbol, a.tint, a.about, a)
                for a in sorted(every.values(), key=lambda a: (first.get(a.id, len(first)), a.name))] + \
            [(key, *titles[key], settings.PAGE_TINTS[key], words, None) for key, words in settings_apps.APPS
             if key in parts.OPTIONAL or not parts.has(key)]

    def _extras_fill(self) -> list:
        """-> the cards: three beside each other, two rows at most, and what every Mint has below them."""
        from mint.core import parts
        from mint.ui import settings, settings_apps
        for view in list(self.extras_box.subviews()):
            view.removeFromSuperview()
        self.extra_buttons = {}
        self.extras_drawn = extras, words = self._extras_now()
        cards = [self._extra_card(80 + n % 3 * 278, 8 + n // 3 * 164, *extra, *state)
                 for n, (extra, state) in enumerate(extras)]
        if words:
            n = len(cards)
            card = self._card(self.extras_box, 80 + n % 3 * 278, 8 + n // 3 * 164, 264, 150, radius=16)
            self._label(card, words, 24, 56, 216, size=13, rgb=DIM, lines=2, align=AppKit.NSTextAlignmentCenter)
            cards.append(card)
        titles = {key: (title, symbol) for key, title, symbol in settings.PAGES}
        own = [key for key, _ in settings_apps.APPS if key not in parts.OPTIONAL and parts.has(key)]
        if not own:                                           # (someone removed them all)
            return cards
        if len(cards) > 3:                                    # two rows: a line of small ones
            x = 80.0
            for key in own:
                self._tile(self.extras_box, titles[key][1], settings.PAGE_TINTS[key], x, 340, size=24)
                name = self._label(self.extras_box, titles[key][0], x + 32, 343, 120, size=13)
                name.sizeToFit()
                x += 32 + name.frame().size.width + 22
            self._label(self.extras_box, "come with Mint.", x - 8, 343, 160, size=13, rgb=DIM)
            return cards
        self._label(self.extras_box, "Comes with Mint", 80, 180, 400, size=13, weight=AppKit.NSFontWeightSemibold, rgb=DIM)
        w = (W - 160 - 14 * (len(own) - 1)) / len(own)
        for n, key in enumerate(own):
            card = self._picture(80 + n * (w + 14), 206, w, 130, key, *titles[key], settings.PAGE_TINTS[key])
            self._label(card, titles[key][0], 14, 100, w - 28, size=14, weight=AppKit.NSFontWeightSemibold, rounded=True)
            cards.append(card)
        return cards

    def _picture(self, x, y, w, h, key, name, symbol, rgb):
        """A card with the app's little scene from Settings ▸ Mint apps on top. -> the card."""
        from mint.ui import settings_apps
        card = self._card(self.extras_box, x, y, w, h, radius=16, fill=0.2, kind=_OnbPicture)
        top = _OnbFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, w, h))        # (as big as the card: its corners cut)
        top.setWantsLayer_(True)
        top.layer().setCornerRadius_(16)
        top.layer().setMasksToBounds_(True)
        card.addSubview_(top)
        scene = settings_apps._band(top, key, symbol, rgb, w)
        card.on_hover = lambda over: scene is not None and scene.play(over)
        return card

    def _extra_card(self, x, y, key, name, symbol, rgb, words, app, button, note, tone):
        card = self._picture(x, y, 264, 150, key, name, symbol, rgb)
        self._label(card, name, 14, 97, 150, size=15, weight=AppKit.NSFontWeightSemibold, rounded=True)
        line = self._label(card, note or words, 14, 122, 236, size=12, rgb=tone if note else DIM)
        line.setToolTip_(note or words)
        if button == "Added":
            self._label(card, "✓ Added", 150, 98, 100, size=13, weight=AppKit.NSFontWeightSemibold, rgb=OK,
                        align=AppKit.NSTextAlignmentRight)
        elif button.endswith("…"):
            self._label(card, button, 150, 98, 100, size=13, rgb=DIM, align=AppKit.NSTextAlignmentRight)
        elif button:
            w = 60 if button == "Add" else 84
            pill = self._pill(card, button, 250 - w, 94, w, 26, lambda: self._extra_add(key, app), size=13)
            pill.setAccessibilityElement_(True)
            pill.setAccessibilityRole_(AppKit.NSAccessibilityButtonRole)
            pill.setAccessibilityLabel_(f"{button} {name}")
            self.extra_buttons[key] = pill
        return card

    def _extra_state(self, key: str, app) -> tuple:
        """-> (Add, Try again, Adding…, Removing…, Added or nothing; what to say instead of what it does; its colour)."""
        from mint.core import parts, permissions
        from mint.tools import mint_apps
        red = (0.8, 0.2, 0.18)
        if app is None:
            failed = self.extras_failed.get(key, "")
            return "Added" if parts.has(key) else "Adding…" if key in self.extras_adding else "Try again" if failed else "Add", \
                "" if parts.has(key) or key in self.extras_adding else failed, red
        if app.id in mint_apps.working:
            return "Adding…", "", DIM
        if mint_apps.going(app.id):
            return "Removing…", "", DIM
        if mint_apps.get(app.id) is not None:
            # (what only a part of an app uses is asked for there, once it is used)
            missing = [permissions.title(kind) for kind in app.needs if kind not in mint_apps.ONCE_USED + mint_apps.ITS_OWN and self._status(kind) != "allowed"]
            return "Added", f"Still needs {' and '.join(missing)}" if missing else "", (0.72, 0.38, 0.02)
        why, failed = mint_apps.why_not(app), mint_apps.errors.get(app.id)
        if why:
            return "", why, DIM
        return ("Try again", f"{failed[:1].upper()}{failed[1:]}".split(". ")[0], red) if failed else ("Add", "", DIM)

    def _extra_add(self, key: str, app) -> None:
        from mint.core import parts
        from mint.tools import mint_apps
        if app is None:
            if key in self.extras_adding:
                return
            self.extras_failed.pop(key, None)
            self.extras_adding.add(key)
        else:
            if app.id in mint_apps.working:
                return
            mint_apps.errors.pop(app.id, None)
            mint_apps.working[app.id] = "Installing…"

        def work() -> None:
            try:
                parts.add(key) if app is None else mint_apps.install(app.id)
            except mint_apps.Refused:
                pass                                         # (kept in errors: the card says it)
            except Exception:
                log.warning("adding %s", key, exc_info=True)
                (self.extras_failed if app is None else mint_apps.errors)[key if app is None else app.id] = "Something went wrong"
            finally:
                self.extras_adding.discard(key)
                if app is not None:
                    mint_apps.working.pop(app.id, None)
                AppHelper.callAfter(self._extras_again)
        threading.Thread(target=work, daemon=True, name="mint-app-add").start()
        self._extras_fill()

    def _paint_keys(self, key: str, prompt: str = "") -> None:
        card = self.key_cards[key]
        for view in list(card.keys.subviews()):
            view.removeFromSuperview()
        mint = _accent()
        if prompt:
            self._label(card.keys, prompt, 0, 8, 300, size=15, weight=AppKit.NSFontWeightSemibold, rgb=mint)
            card.layer().setBorderColor_(_cg(mint, 0.9))
            card.layer().setBorderWidth_(1.5)
            pulse = Quartz.CABasicAnimation.animationWithKeyPath_("borderColor")
            pulse.setFromValue_(_cg(mint, 0.9))
            pulse.setToValue_(_cg(mint, 0.25))
            pulse.setDuration_(0.8)
            pulse.setAutoreverses_(True)
            pulse.setRepeatCount_(1e9)
            card.layer().addAnimation_forKey_(pulse, "listening")
            return
        card.layer().removeAnimationForKey_("listening")
        card.layer().setBorderColor_(_cg(WHITE, 0.0))
        card.layer().setBorderWidth_(0)
        value = prefs.get("shortcuts").get(key, "")
        caps = _caps(value)
        x = 0
        if key in ("dictate", "talk_hold") and caps:
            word = self._label(card.keys, "Hold", 0, 9, 40, size=13, weight=AppKit.NSFontWeightMedium, rgb=DIM)
            word.sizeToFit()
            x = word.frame().size.width + 10
        if not caps:
            self._label(card.keys, "Not set", 0, 9, 200, size=14, weight=AppKit.NSFontWeightMedium, rgb=DIM)
        for cap in caps:
            font = _font(15 if len(cap) == 1 else 13, AppKit.NSFontWeightSemibold, rounded=True)
            width = max(36, int(AppKit.NSAttributedString.alloc().initWithString_attributes_(
                cap, {AppKit.NSFontAttributeName: font}).size().width) + 22)
            cap_view = _OnbFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(x, 0, width, 34))
            cap_view.setWantsLayer_(True)
            layer = cap_view.layer()
            layer.setCornerRadius_(8)
            layer.setBackgroundColor_(_cg(WHITE, 0.92))
            layer.setBorderColor_(_cg(INK, 0.1))
            layer.setBorderWidth_(0.5)
            layer.setShadowColor_(_cg((0.1, 0.2, 0.45)))
            layer.setShadowOpacity_(0.22)
            layer.setShadowRadius_(1)
            layer.setShadowOffset_(Quartz.CGSizeMake(0, -2))
            label = self._label(cap_view, cap, 0, 0, width, size=15 if len(cap) == 1 else 13,
                                weight=AppKit.NSFontWeightSemibold, rounded=True, align=AppKit.NSTextAlignmentCenter)
            label.sizeToFit()
            label.setFrame_(AppKit.NSMakeRect(0, (34 - label.frame().size.height) / 2, width,
                                              label.frame().size.height))
            card.keys.addSubview_(cap_view)
            x += width + 6

    def _record(self, key: str, modifier_ok: bool) -> None:
        from mint.ui.settings import record_keys

        def done(value):
            self.recording = None
            if value is not None:
                keys = dict(prefs.get("shortcuts"))
                keys[key] = value
                prefs.set("shortcuts", keys)
            self._paint_keys(key)
            _pop(self.key_cards[key].keys)
        record_keys(modifier_ok, lambda text: self._paint_keys(key, text), done)     # (ends the one before: its done)
        self.recording = key

    # tour

    def _page_tour(self, page) -> list:
        items = []
        head = self._label(page, "What I can do", 40, 70, 250, size=13, weight=AppKit.NSFontWeightBold, rgb=_accent())
        head.setAttributedStringValue_(AppKit.NSAttributedString.alloc().initWithString_attributes_(
            "WHAT I CAN DO", {AppKit.NSKernAttributeName: 1.6, AppKit.NSForegroundColorAttributeName: _ns(DEEP),
                              AppKit.NSFontAttributeName: _font(12, AppKit.NSFontWeightBold)}))
        items.append(head)
        # The features, in a list that scrolls (there are more than fit).
        top, bottom = 96, H - 96
        scroll = AppKit.NSScrollView.alloc().initWithFrame_(AppKit.NSMakeRect(22, top, 272, bottom - top))
        scroll.setDrawsBackground_(False)
        scroll.setHasVerticalScroller_(True)
        scroll.setAutohidesScrollers_(True)
        scroll.setScrollerStyle_(AppKit.NSScrollerStyleOverlay)
        step, tall = 36, 32
        doc = _OnbFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 262, len(TOUR) * step + 6))
        scroll.setDocumentView_(doc)
        page.addSubview_(scroll)
        self.tour_scroll = scroll
        self.tour_items = []
        for i, (symbol, _rgb, title, _text, _say, _clip) in enumerate(TOUR):
            row = _OnbClick.alloc().initWithFrame_(AppKit.NSMakeRect(6, 2 + i * step, 250, tall))
            row.setWantsLayer_(True)
            row.layer().setCornerRadius_(10)
            icon = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(12, (tall - 16) / 2, 16, 16))
            icon.setImage_(gfx.symbol(symbol, 12))
            row.addSubview_(icon)
            label = self._label(row, title, 38, (tall - 18) / 2, 206, size=13, weight=AppKit.NSFontWeightMedium)
            row.icon, row.text = icon, label
            row.on_click = lambda n=i: self._show_feature(n, by_hand=True)
            row.on_hover = lambda over, r=row: getattr(r, "chosen", False) or r.layer().setBackgroundColor_(
                _cg(WHITE, 0.45 if over else 0.0))
            doc.addSubview_(row)
            self.tour_items.append(row)
        items.append((scroll, 0.0, 1.0))
        # The stage: the feature's clip (its poster first, so there is never an empty frame).
        frame = _OnbFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(316, 70, 624, 366))
        frame.setWantsLayer_(True)
        frame.layer().setCornerRadius_(18)
        frame.layer().setMasksToBounds_(True)
        frame.layer().setBackgroundColor_(_cg((0.93, 0.92, 0.98)))      # the clips' own backdrop
        frame.layer().setBorderColor_(_cg(WHITE, 0.95))
        frame.layer().setBorderWidth_(3)
        page.addSubview_(frame)
        self.poster = AppKit.NSImageView.alloc().initWithFrame_(frame.bounds())
        self.poster.setImageScaling_(AppKit.NSImageScaleProportionallyUpOrDown)
        frame.addSubview_(self.poster)
        video = AppKit.NSView.alloc().initWithFrame_(frame.bounds())
        video.setWantsLayer_(True)
        frame.addSubview_(video)
        import AVFoundation
        self.player = AVFoundation.AVPlayer.alloc().init()
        self.player.setMuted_(True)
        self.player_layer = AVFoundation.AVPlayerLayer.playerLayerWithPlayer_(self.player)
        self.player_layer.setFrame_(video.bounds())
        self.player_layer.setVideoGravity_(AVFoundation.AVLayerVideoGravityResizeAspect)
        video.layer().addSublayer_(self.player_layer)
        self.player_end = None
        self.video_frame = frame
        self.counter = self._pill(frame, "", 624 - 78, 14, 64, 26, lambda: None, primary=False, size=11)
        if getattr(self.counter, "glass", None) is not None:      # (before macOS 26 there is none)
            self.counter.glass.removeFromSuperview()
        self.counter.glass = None
        self.counter.layer().setBackgroundColor_(_cg(INK, 0.62))
        self.counter.label.setTextColor_(_ns(WHITE))
        self.counter.on_click, self.counter.on_hover = None, None
        items.append((frame, 0.08, 0.97))
        self.feature_title = self._label(page, "", 316, 452, 624, size=24, weight=AppKit.NSFontWeightBold, rounded=True)
        self.feature_text = self._label(page, "", 316, 486, 624, size=14, rgb=DIM, lines=2)
        self.feature_say = _OnbFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(316, 532, 624, 32))
        page.addSubview_(self.feature_say)
        items += [self.feature_title, self.feature_text, self.feature_say]
        self.tour_auto = True
        self.tour_token = 0
        self._show_feature(0)
        return items

    def _show_feature(self, index: int, by_hand: bool = False) -> None:
        import AVFoundation
        if by_hand:
            self.tour_auto = False
        index %= len(TOUR)
        self.tour_index = index
        self.tour_token = getattr(self, "tour_token", 0) + 1
        symbol, rgb, title, text, say, clip = TOUR[index]
        for i, row in enumerate(self.tour_items):
            on = i == index
            row.chosen = on
            row.layer().setBackgroundColor_(_cg(WHITE, 0.7) if on else _cg(WHITE, 0.0))
            row.text.setTextColor_(_ns(INK if on else DIM))
            row.text.setFont_(_font(13, AppKit.NSFontWeightSemibold if on else AppKit.NSFontWeightMedium))
            row.icon.setContentTintColor_(_ns(rgb if on else DIM))
        current = self.tour_items[index]
        current.scrollRectToVisible_(AppKit.NSInsetRect(current.bounds(), 0, -40))
        fade = Quartz.CATransition.animation()
        fade.setType_(Quartz.kCATransitionFade)
        fade.setDuration_(0.3)
        self.video_frame.layer().addAnimation_forKey_(fade, "swap")
        poster = _media(clip, "jpg")
        self.poster.setImage_(None)
        if poster.isFileURL():
            self.poster.setImage_(AppKit.NSImage.alloc().initWithContentsOfURL_(poster))
        else:
            def fetch(url=poster, want=self.tour_token):
                image = AppKit.NSImage.alloc().initWithContentsOfURL_(url)
                if image is not None:
                    AppHelper.callAfter(lambda: self.tour_token == want and self.poster.setImage_(image))
            threading.Thread(target=fetch, daemon=True, name="tour-poster").start()
        item = AVFoundation.AVPlayerItem.playerItemWithURL_(_media(clip, "mp4"))
        center = AppKit.NSNotificationCenter.defaultCenter()
        if self.player_end is not None:
            center.removeObserver_(self.player_end)
        token = self.tour_token
        self.player_end = center.addObserverForName_object_queue_usingBlock_(
            AVFoundation.AVPlayerItemDidPlayToEndTimeNotification, item, AppKit.NSOperationQueue.mainQueue(),
            lambda note: self._clip_ended(token))
        self.player.replaceCurrentItemWithPlayerItem_(item)
        self.player.play()
        # Long clips: the tour moves on after 18 s even if the clip runs longer.
        AppHelper.callLater(18.0, lambda: self._clip_ended(token, cut=True))
        self.counter.label.setStringValue_(f"{index + 1} of {len(TOUR)}")
        self._center(self.counter)
        self.feature_title.setStringValue_(title)
        self.feature_text.setStringValue_(text)
        for view in list(self.feature_say.subviews()):
            view.removeFromSuperview()
        x = 0
        for phrase in say:
            words = f"“{phrase}”"
            width = int(AppKit.NSAttributedString.alloc().initWithString_attributes_(
                words, {AppKit.NSFontAttributeName: _font(13, AppKit.NSFontWeightMedium)}).size().width) + 28
            if x + width > 624:
                break
            chip = self._pill(self.feature_say, words, x, 0, width, 30, lambda: None, primary=False, size=13)
            chip.on_click, chip.on_hover = None, None
            chip.label.setTextColor_(_ns(DEEP))
            _enter(chip, 0.12 + x / 3000, rise=8)
            x += width + 8
        for view in (self.feature_title, self.feature_text):
            _enter(view, 0.0, rise=8)

    def _clip_ended(self, token: int, cut: bool = False) -> None:
        """The clip has played: on to the next feature while the tour runs by itself, else play it again."""
        if self.view is None or PAGES[self.page] != "tour" or token != getattr(self, "tour_token", None):
            return
        if self.tour_auto and self.tour_index < len(TOUR) - 1:
            self._show_feature(self.tour_index + 1)
        elif not cut:
            self.player.seekToTime_(_zero())
            self.player.play()

    # done

    def _page_done(self, page) -> list:
        you = str(prefs.get("user_name") or "").split()
        me = prefs.name()
        orb, host = self._orb(page, W / 2, 172, 112, halo=True)
        AppHelper.callLater(0.5, orb.celebrate)
        AppHelper.callLater(0.4, self._confetti)
        off, blocked = self._still_off()
        head = "Almost ready" if blocked else "You're all set"
        title = self._label(page, f"{head}{', ' + you[0] if you else ''}.", 0, 262, W, size=44,
                            weight=AppKit.NSFontWeightBold, rounded=True, align=AppKit.NSTextAlignmentCenter)
        talk = " ".join(_caps(prefs.get("shortcuts").get("talk_hold", "")))
        words = (f"Say “Hey {me}”" + (f" or hold {talk} and talk" if talk else "") + " whenever you need me. "
                 "Try one of these:")
        if not prefs.voice():
            words = "Point at the notch and press the chat button whenever you need me. Try one of these:"
        if blocked:
            words = "I can't do what you ask until this is on:"
        sub = self._label(page, words, (W - 700) / 2, 326, 700, size=16, rgb=DIM, lines=2,
                          align=AppKit.NSTextAlignmentCenter)
        items = [(host, 0.0, 0.6), title, sub]
        if blocked:
            return items + self._done_missing(page, off, me)
        if off:                                    # it works, but not all of it: say what is still off
            items.append(self._pill(page, f"Still off: {', '.join(name for name, _why, _page in off)}",
                                    (W - 620) / 2, 594, 620, 28,
                                    lambda: self._go(PAGES.index("permissions")), primary=False, size=12))
        x = (W - (3 * 264 + 2 * 14)) / 2
        for i, (symbol, words, hint) in enumerate(TRY):
            card = self._card(page, x + i * 278, 384, 264, 118, action=lambda w=words: self._try(w))
            self._tile(card, symbol, (BLUE, ORANGE, VIOLET)[i], 20, 18, size=34)
            self._label(card, f"“{words}”", 20, 64, 230, size=14, weight=AppKit.NSFontWeightSemibold)
            self._label(card, hint, 20, 86, 230, size=12, rgb=DIM)
            arrow = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(264 - 36, 22, 16, 16))
            arrow.setImage_(gfx.symbol("arrow.up.right", 11))
            arrow.setContentTintColor_(_ns(DIM))
            card.addSubview_(arrow)
            items.append((card, 0.0, 0.94))
        items.append(self._pill(page, f"Start using {me}", (W - 240) / 2, 534, 240, 50, self.finish,
                                symbol="sparkles", size=16))
        return items

    def _still_off(self) -> tuple[list, bool]:
        """What is not ready: [(name, what that means, the page that fixes it)], and whether Mint can't work at all."""
        off, blocked = [], False
        if not self._has_brain():
            off.append(("Gemini key", "I can't think or speak without it, or without a download that runs on this Mac.", "connect"))
            blocked = True
        from mint.core import permissions
        for kind, _symbol, _rgb, title, why, required in PERMISSIONS:
            if kind == "microphone" and not prefs.voice():
                if not permissions.mic_needed():
                    continue
                why, required = permissions.loses(kind, prefs.name()), False
            if self._status(kind) != "allowed":
                off.append((title, why, "permissions"))
                blocked = blocked or required
        return off, blocked

    def _done_missing(self, page, off, me) -> list:
        items, shown = [], off[:3]
        box = self._card(page, (W - 620) / 2, 364, 620, len(shown) * 46 + 12, radius=18, fill=0.2)
        for i, (name, why, target) in enumerate(shown):
            y = 8 + i * 46
            self._label(box, name, 20, y + 4, 200, size=14, weight=AppKit.NSFontWeightSemibold)
            self._label(box, why, 20, y + 23, 460, size=12, rgb=DIM)
            button = self._pill(box, "Fix", 620 - 20 - 76, y + 7, 76, 30, lambda t=target: self._go(PAGES.index(t)),
                                primary=False, size=13)
            button.label.setTextColor_(_ns(DEEP))
        items.append((box, 0.1, 0.97))
        if len(off) > len(shown):
            items.append(self._label(page, f"And {len(off) - len(shown)} more on the Permissions page.",
                                     0, 364 + len(shown) * 46 + 18, W, size=12, rgb=DIM,
                                     align=AppKit.NSTextAlignmentCenter))
        items.append(self._pill(page, f"Start using {me} anyway", (W - 260) / 2, 548, 260, 40, self.finish,
                                primary=False, size=14))
        return items

    def _confetti(self) -> None:
        from mint.ui import kinetics
        if self.view is None or kinetics.reduce_motion() or self._still_off()[1]:     # nothing to celebrate yet
            return
        emitter = Quartz.CAEmitterLayer.layer()
        emitter.setEmitterPosition_(Quartz.CGPointMake(W / 2, H + 10))
        emitter.setEmitterSize_(Quartz.CGSizeMake(W * 0.8, 1))
        emitter.setEmitterShape_(Quartz.kCAEmitterLayerLine)
        cells = []
        for rgb in (_mint(), BLUE, VIOLET, ORANGE, PINK, (1.0, 0.8, 0.2)):
            for shape in ("circle.fill", "star.fill", "rectangle.fill"):
                cell = Quartz.CAEmitterCell.emitterCell()
                cell.setContents_(gfx.cg_image(gfx.symbol(shape, 9, white=True)))
                cell.setColor_(_cg(rgb))
                cell.setBirthRate_(5)
                cell.setLifetime_(4.5)
                cell.setVelocity_(300)
                cell.setVelocityRange_(120)
                cell.setEmissionLongitude_(-math.pi / 2)
                cell.setEmissionRange_(0.6)
                cell.setYAcceleration_(-260)
                cell.setSpin_(2.5)
                cell.setSpinRange_(5)
                cell.setScale_(0.9)
                cell.setScaleRange_(0.5)
                cell.setAlphaSpeed_(-0.2)
                cells.append(cell)
        emitter.setEmitterCells_(cells)
        emitter.setBeginTime_(Quartz.CACurrentMediaTime())
        self.root.layer().addSublayer_(emitter)
        AppHelper.callLater(0.45, lambda: emitter.setBirthRate_(0))
        AppHelper.callLater(6.0, emitter.removeFromSuperlayer)

    def _try(self, words: str) -> None:
        self.finish()
        try:
            from mint.ui.island import island
            if island.hud is not None:
                AppHelper.callLater(0.6, lambda: island.hud._fire("submit", words))
        except Exception:
            log.debug("try it", exc_info=True)

    # --- moving between pages -----------------------------------------------------------------------------

    def _go(self, page: int) -> None:
        page = max(0, min(page, len(PAGES) - 1))
        self._leave()
        # The old page goes at once; the new one springs in piece by piece. (A crossfade showed both pages
        # on top of each other: building a page with its glass cards holds the main thread, so the old
        # page's fade and its delayed removal ran late - seconds late while Mint was busy.)
        self._clear_stage()
        self.page = page
        self.fields = {}
        view = _OnbFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, H))
        view.setWantsLayer_(True)
        self.stage.addSubview_(view)
        self.view = view
        items = getattr(self, f"_page_{PAGES[page]}")(view)
        for n, item in enumerate(items):
            target, extra, scale = item if isinstance(item, tuple) else (item, 0.0, 1.0)
            _enter(target, 0.12 + n * 0.045 + extra, scale=scale)
        self._paint_chrome()
        self._drift(page)
        if not self.tour_only:                  # now, not on close: "Quit & Reopen" never closes the window
            prefs.set("onboarding_step", PAGES[page])
            prefs.set("onboarding_open", True)
        first = next((f for f in self.fields.values()), None)
        self.window.makeFirstResponder_(first if first is not None else self.window.contentView())

    def _clear_stage(self) -> None:
        """Every page view goes, not only the current one: closing setup, finishing it or closing "What I can do"
        let go of its page without taking it off the stage, so opening the walkthrough again stacked the new page
        on the old ones (the welcome, About you and the tour all at once)."""
        for sub in list(self.stage.subviews()):
            sub.removeFromSuperview()
        self.orbs = []
        self.view = None

    def _leave(self) -> None:
        """Keep what this page asked for."""
        name = PAGES[self.page] if self.view is not None else ""
        if name == "about" and self.fields:
            you = str(self.fields["user_name"].stringValue()).strip()
            me = str(self.fields["assistant_name"].stringValue()).strip() or "Mint"
            extra = getattr(self, "_about_extra", "")
            roles = sorted(self.roles, key=ROLES.index)
            about = (f"Role: {', '.join(roles)}.\n" if roles else "") + extra
            if you != str(prefs.get("user_name") or ""):
                prefs.set("user_name", you)
            if about.strip() != str(prefs.get("about_me") or "").strip():
                prefs.set("about_me", about.strip())
            if me != prefs.name():
                prefs.set("assistant_name", me)
        elif name == "connect" and self.fields.get("gemini_key") is not None:
            typed = "".join(str(self.fields["gemini_key"].stringValue()).split())
            if len(typed) >= 20 and typed != (os.environ.get(config.API_KEY_ENV) or "") \
                    and typed != getattr(self, "_bad_key", None):        # (Google already said no to this one)
                try:
                    from mint.agents import catalog
                    catalog.write_key(config.API_KEY_ENV, typed)
                    if prefs.get("runs_on") == "mac":
                        prefs.set("runs_on", "")
                except Exception:
                    log.exception("saving the Gemini key")
        elif name == "jev" and self.fields.get("jev_key") is not None:
            typed = "".join(str(self.fields["jev_key"].stringValue()).split())
            if len(typed) >= 16 and typed != (os.environ.get(JEV_ENV) or "") and typed != getattr(self, "_bad_jev", None):
                try:
                    _save_jev_key(typed)
                except Exception:
                    log.exception("saving the TypeSafe key")
        elif name == "subscribe" and getattr(self, "sub_busy", ""):
            self._sub_cancel()
        elif name == "voice" and self.voice and self.voice != str(prefs.get("voice_name") or config.VOICE):
            prefs.set("voice_name", self.voice)
        elif name == "hear" and getattr(self, "mic_test", None) is not None:
            self.mic_test.stop()
            self.mic_test = None
        elif name == "shortcuts":
            from mint.ui.settings import cancel_recording
            cancel_recording(show=True)          # (also a button of Settings that waits: it shows its keys again)
            self.recording = None
        elif name == "tour" and self.player is not None:
            self.player.pause()
            if self.player_end is not None:
                AppKit.NSNotificationCenter.defaultCenter().removeObserver_(self.player_end)
                self.player_end = None

    def next(self) -> None:
        if self.tour_only:
            self._close_tour()
            return
        if self.page < len(PAGES) - 1:
            self._go(self.page + 1)

    def back(self) -> None:
        if self.page > 1 and not self.tour_only:
            self._go(self.page - 1)

    def skip(self) -> None:
        if self.tour_only:
            self._close_tour()
            return
        self.finish()

    def _close_tour(self) -> None:
        """Done with "What I can do" on its own: just fades out - setup's own state is left as it was."""
        if self.window is None or not self.window.isVisible():
            return
        self._leave()
        self.view = None
        AppKit.NSAnimationContext.beginGrouping()
        AppKit.NSAnimationContext.currentContext().setDuration_(0.3)
        self.window.animator().setAlphaValue_(0.0)
        AppKit.NSAnimationContext.endGrouping()
        AppHelper.callLater(0.32, self.window.orderOut_, None)

    def finish(self) -> None:
        if self.window is None or not self.window.isVisible():
            return
        self._leave()
        self.view = None
        prefs.set("onboarded", True)
        prefs.set("onboarding_step", "")
        prefs.set("onboarding_open", False)
        AppKit.NSAnimationContext.beginGrouping()
        AppKit.NSAnimationContext.currentContext().setDuration_(0.3)
        self.window.animator().setAlphaValue_(0.0)
        AppKit.NSAnimationContext.endGrouping()
        AppHelper.callLater(0.32, self.window.orderOut_, None)
        try:
            from mint.ui.island import island
            if island.hud is not None:
                AppHelper.callLater(0.5, lambda: island.hud.orb.celebrate())
        except Exception:
            pass

    def closed(self) -> None:
        """The window's close button (or ⌘W): a pause, not an end. Setup opens again where it was left - at the
        next launch, or when the app icon is clicked. (8 Oct: closing it mid-way marked setup done and clicking
        Hey Mint afterwards did nothing.) Only "Skip setup" and the last page end it."""
        if self.view is not None:
            self._leave()
            if not self.tour_only:
                prefs.set("onboarding_step", PAGES[self.page])
                if prefs.get("onboarding_open"):
                    prefs.set("onboarding_open", False)        # closed by the user: not brought back for them
            self.view = None

    # --- events -------------------------------------------------------------------------------------------

    def key(self, event) -> bool:
        code = int(event.keyCode())
        name = PAGES[self.page]
        if code in (36, 76):                                      # Return
            if name == "connect" and self.fields.get("gemini_key") is not None and \
                    str(self.fields["gemini_key"].stringValue()).strip():
                self._check_key(str(self.fields["gemini_key"].stringValue()))
                return True
            if name == "done":
                self.finish()
            else:
                self.next()
            return True
        if name == "tour" and code in (123, 124, 125, 126):      # arrows
            self._show_feature(self.tour_index + (1 if code in (124, 125) else -1), by_hand=True)
            return True
        if code == 53:                                            # Esc: later, not never (closed); Skip is a button
            if self.tour_only or name == "done":
                self.skip()
            else:
                self.window.close()
            return True
        return False

    def typed(self, field) -> None:
        if PAGES[self.page] == "about":
            self._greet(pop=False)

    def returned(self, field) -> None:
        """Return in a text field (the field takes the key, so the window never sees it)."""
        if PAGES[self.page] == "connect" and field is self.fields.get("gemini_key"):
            if str(field.stringValue()).strip():
                self._check_key(str(field.stringValue()))
        elif PAGES[self.page] == "subscribe" and field is self.fields.get("google_code"):
            self._sub_submit_code()

    def focus(self, field, on: bool) -> None:
        box = self.boxes.get(objc.pyobjc_id(field))
        if box is None:
            return
        mint = _accent()
        box.layer().setBorderColor_(_cg(mint, 0.8) if on else _cg(WHITE, 0.0))
        _tint(box, WHITE, 0.45 if on else 0.0)

    def tick(self) -> None:
        if self.window is None or not self.window.isVisible():
            return
        now = time.monotonic()
        mouse = AppKit.NSEvent.mouseLocation()
        for orb, host in self.orbs:
            frame = self.window.convertRectToScreen_(host.convertRect_toView_(host.bounds(), None))
            cx, cy = frame.origin.x + frame.size.width / 2, frame.origin.y + frame.size.height / 2
            orb.tick(now, 0.0, (mouse.x - cx, mouse.y - cy), False, False)
        self._ticks += 1
        if self._ticks % 30 == 0 and self.view is not None:
            if PAGES[self.page] == "permissions":
                self._check_permissions()
            elif PAGES[self.page] == "apps" and self._apps_state() != self.apps_state:
                self._go(self.page)                 # allowed meanwhile: the page says so
            elif PAGES[self.page] == "extras":
                self._extras_again()                # added in Settings, or a permission given: the card says so
                if self._ticks % 900 == 0 and not self.extras_looks and "online" in self.extras_drawn[1]:
                    self._extras_look()             # (every half minute until the list is there)

    # --- showing --------------------------------------------------------------------------------------------

    def show(self, page: int = 0, tour_only: bool = False) -> None:
        """Main thread. tour_only: only the "What I can do" page, whenever the user wants it again."""
        if self.window is None:
            self._build()
        if self.window.isVisible() and self.view is not None and not self.tour_only and tour_only:
            self._go(PAGES.index("tour"))       # setup is open: just go to its tour page
            self.window.makeKeyAndOrderFront_(None)
            return
        self.tour_only = tour_only
        self.window.setTitle_(f"What {prefs.name()} can do" if tour_only else f"Welcome to {prefs.name()}")
        self._clear_stage()
        self.page = page
        self.window.setAlphaValue_(1.0)
        self.window.center()
        AppKit.NSApp().activateIgnoringOtherApps_(True)
        self.window.makeKeyAndOrderFront_(None)
        self._go(page)
        self._paint_chrome(animated=False)


def _zero():
    import CoreMedia
    return CoreMedia.CMTimeMake(0, 1)


onboarding = Onboarding()


def show(page: int = 0) -> None:
    """From any thread."""
    AppHelper.callAfter(onboarding.show, page)


def show_tour() -> None:
    """From any thread: "What I can do" on its own - the feature clips from setup, without the setup."""
    AppHelper.callAfter(onboarding.show, PAGES.index("tour"), True)


def needed() -> bool:
    return not prefs.get("onboarded")


def due() -> bool:
    """At launch: setup isn't finished, or Mint quit with its window open (a tour run again from the menu, then
    macOS's "Quit & Reopen")."""
    return needed() or bool(prefs.get("onboarding_open"))


def resume_if_unfinished() -> bool:
    """A click on Mint (the orb, the notch) while setup isn't finished and its window is closed: setup again,
    where it was left. True if it opened (the click then does nothing else)."""
    if not needed():
        return False
    window = getattr(onboarding, "window", None)
    if window is not None and window.isVisible():
        window.makeKeyAndOrderFront_(None)
        AppKit.NSApp.activateIgnoringOtherApps_(True)
        return True
    resume()
    return True


def resume() -> None:
    """From any thread: setup again, at the page it was closed on."""
    saved = prefs.get("onboarding_step") or prefs.get("onboarding_page")
    show(resume_page(saved))
