# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Guide shots of the redesigned Settings, offscreen, with made-up demo data only (no real names, emails or keys).
Run from a fresh export: MINT_EXPORT_DEST=/tmp/mint-x/shots-src python publish/export.py, then
cd /tmp/mint-x/shots-src && PYTHONPATH=. <runtime python> <this file> OUT light|dark
(PNG at 2x; the guide's webp files are these scaled to 1400/1680 - media/fa/settings-*.webp)
Writes OUT/<name>-<theme>.png for: models, general, storage, meetings, sheet-keys, sheet-plan-claude,
sheet-plan-google. Never shows a window (rendered with cacheDisplayInRect), prefs on a temp file."""
import os, sys, tempfile, time
from pathlib import Path
OUT = Path(sys.argv[1]); THEME = sys.argv[2]; OUT.mkdir(parents=True, exist_ok=True)
for k in list(os.environ):                                   # nothing real: only the demo keys below
    if k.endswith(("_API_KEY", "_TOKEN")) or "API_KEY" in k:
        del os.environ[k]
# Fake keys, built so no line looks like a real key (the export refuses key-shaped strings).
DEMO = "demo-only-" + "0" * 10
os.environ.update({"GEMINI_API_KEY": "AIza" + DEMO + "Dk4q", "GEMINI_API_KEY_2": "AIza" + DEMO + "Lm7p",
                   "OPENAI_API_KEY": "sk-" + DEMO + "Xa3f", "TYPESAFE_API_KEY": "ts-" + DEMO + "k9Tz"})
import AppKit
from PyObjCTools import AppHelper
import importlib


def _mod(packaged: str, flat: str):
    """A module by its name in the public export (mint.ui.settings) or in the flat source tree (mint.settings_window).
    By string, so the export's import rewriting leaves this file working."""
    try:
        return importlib.import_module(packaged)
    except ImportError:
        return importlib.import_module(flat)


prefs, permissions = _mod("mint.core.prefs", "mint.core.prefs"), _mod("mint.core.permissions", "mint.core.permissions")
S, M = _mod("mint.ui.settings", "mint.ui.settings"), _mod("mint.ui.settings_models", "mint.ui.settings_models")
settings_sheets = _mod("mint.ui.settings_sheets", "mint.ui.settings_sheets")
tmp = Path(tempfile.mkdtemp()) / "settings.json"
prefs.PATH = tmp
prefs._values.clear(); prefs._mtime = None
for key, value in {"user_name": "Sam", "brain": "claude", "claude_brain_model": "claude-haiku-5-5",
                   "google_model": "gemini-4-hydrogen-low", "settings_advanced": False}.items():
    prefs.set(key, value)
app = AppKit.NSApplication.sharedApplication()
app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)
app.setAppearance_(AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameAqua if THEME == "light"
                                                         else AppKit.NSAppearanceNameDarkAqua))
S.SettingsWindow._front = lambda self: None
S.SettingsWindow._perm_watch = lambda self, gen: None
now = time.time()
PERMS = {kind: "allowed" for kind, *_ in permissions.ALL}
PERMS["calendar"] = "ask"
AGENTS = [{"name": "Astra", "color": "#8B7CFF", "role": "Research: searches the web, reads sources, and writes a "
           "sourced brief.", "models": ["gemini/gemini-3.8-flash", "gemini/gemini-3.7-flash"]},
          {"name": "Luna", "color": "#3CC9A6", "role": "Builder: plans, writes files, and revises on request.",
           "models": ["gemini/gemini-3.8-flash"]},
          {"name": "Sage", "color": "#F5A623", "role": "Writer: long documents, reports and PDFs.",
           "models": ["gemini/gemini-3.8-flash"]}]
CODY = {"name": "Cody", "color": "#10A37F", "runner": "cody", "off": False,
        "role": "Coding: builds websites, apps and scripts in a project folder, runs and checks them."}
try:
    critters = _mod("mint.ui.critters", "mint.ui.critters")
    PALS = {a["name"]: critters.pal_for(a) for a in AGENTS + [CODY]}
    PALS = {k: v for k, v in PALS.items() if v}
except Exception:
    PALS = {}
LOCAL = {"supported": True, "here": False, "ready": False, "memory": 16, "voice": "", "web": "", "brains": [],
         "setup": {"missing": ["the brain"], "state": "", "done": 0, "total": 2_700_000_000, "error": ""},
         "natural": {"ready": False, "size": 400_000_000, "job": {}, "partial": 0}}
MODELS = {"local": LOCAL, "gemini_status": {}, "gemini_keys": 2, "keys": {"openai": os.environ["OPENAI_API_KEY"], "anthropic": "",
          "openrouter": "", "groq": "", "xai": ""}, "custom": {}, "agents": AGENTS + [CODY], "pals": PALS,
          "settings": {"fallbacks": ["openrouter/deepseek/deepseek-r2"], "gemini_last_resort": True}}
GOOGLE_ON = {"available": True, "installed": True, "pending": False, "login_note": "",
             "status": {"installed": True, "signed_in": True, "plan": "Google AI Pro", "words": "Signed in"},
             "limits": {"5h": 18.0, "5h_resets": now + 2 * 3600, "week": 42.0, "week_resets": now + 3 * 86400,
                        "at": now - 120}}
PLANS = {"claude": {"installed": True, "running": False, "paused": False, "problem": "",
                    "status": {"loggedIn": True, "authMethod": "claude.ai", "orgName": "Northwind",
                               "subscriptionType": "team"}},
         "chatgpt": {"installed": True, "status": {"loggedIn": False}, "paused": False, "blocked": False,
                     "problem": "", "limits": None, "limits_age": None, "login_pending": False, "login_note": ""},
         "google": GOOGLE_ON, "coder": CODY, "pals": PALS,
         "cody": {"engine": "claude", "model": "auto", "problems": {"claude": "", "codex": ""}},
         "codex_models": {"list": [("gpt-6-luna", "GPT-6 Luna"), ("gpt-6.1-sol", "GPT-6.1 Sol")], "selected": ""}}
GOOGLE_WAITING = dict(PLANS, google={"available": True, "installed": True, "pending": True, "login_note": "",
                                     "status": {"installed": True, "signed_in": False, "words": "Not signed in"},
                                     "limits": None})
state = {"plans": PLANS}
FACTS = {"general": lambda: {"login": True, "can_restart": True}, "perms_important": lambda: {"perms": dict(PERMS)},
         "perms_all": lambda: {"perms": dict(PERMS)}, "storage": lambda: {"folder": os.path.expanduser("~/Documents/Mint")},
         "models": lambda: dict(MODELS), "plans": lambda: dict(state["plans"]),
         "coding": lambda: {"here": {"claude": True, "codex": True}, "hooks": True, "statusline": False,
                            "limits": {}, "mcp": {"claude": True, "codex": False}, "mcp_meetings": {}, "mcp_use": {}},
         "meetings": lambda: {"recent": [{"title": "Product sync", "when": "Today 10:00", "name": "demo-1"},
                                         {"title": "Design review", "when": "Yesterday 15:00", "name": "demo-2"}]}}
for key, fn in FACTS.items():
    setattr(S.SettingsWindow, f"_facts_{key}", lambda self, fn=fn: fn())
M._clipboard_text = lambda: "4/0AdemoOnlyCodeXXXXXXXXXXXXXXXXXXXXXXXX"


def walk(v):
    yield v
    for s in v.subviews() or []:
        yield from walk(s)


def png(view, rect, path):
    rep = view.bitmapImageRepForCachingDisplayInRect_(rect)
    view.cacheDisplayInRect_toBitmapImageRep_(rect, rep)
    w, h = rep.pixelsWide(), rep.pixelsHigh()
    out = AppKit.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, w, h, 8, 4, True, False, AppKit.NSDeviceRGBColorSpace, 0, 0)
    ctx = AppKit.NSGraphicsContext.graphicsContextWithBitmapImageRep_(out)
    AppKit.NSGraphicsContext.saveGraphicsState()
    AppKit.NSGraphicsContext.setCurrentContext_(ctx)

    def paint():
        AppKit.NSColor.windowBackgroundColor().setFill()
        AppKit.NSRectFill(((0, 0), (w, h)))
    app.effectiveAppearance().performAsCurrentDrawingAppearance_(paint)
    rep.drawInRect_fromRect_operation_fraction_respectFlipped_hints_(((0, 0), (w, h)), AppKit.NSZeroRect,
                                                                     AppKit.NSCompositingOperationSourceOver, 1.0, False, None)
    ctx.flushGraphics()
    AppKit.NSGraphicsContext.restoreGraphicsState()
    out.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, None).writeToFile_atomically_(str(path), True)


win = S.SettingsWindow({})
STEPS = [("general", "general", 0), ("models", "models", 0), ("models-plans", "models", "plans"),
         ("models-apps", "models", "claude_code"),
         ("storage", "storage", 0), ("meetings", "meetings", 0),
         ("sheet-keys", "models", None), ("sheet-plan-claude", "models", None), ("sheet-plan-google", "models", None)]
i = [0]


def settle(then, tries=0):
    bones = any(getattr(v, "_mint_skeleton", False) for v in walk(win.window.contentView()))
    if bones and tries < 100:
        AppHelper.callLater(0.05, settle, then, tries + 1)
        return
    AppHelper.callLater(0.3, then)


def step():
    if i[0] >= len(STEPS):
        AppHelper.stopEventLoop()
        return
    name, page, anchor = STEPS[i[0]]
    i[0] += 1
    if name.startswith("sheet-"):
        if name == "sheet-plan-google":
            state["plans"] = GOOGLE_WAITING
            S._FACTS_CACHE["plans"] = (time.monotonic(), (True, dict(GOOGLE_WAITING)))
            win._jobs.pop("plans", None)
        sheet = (M.open_keys_sheet(win, present=False) if name == "sheet-keys"
                 else M.open_plan_sheet(win, name.split("-")[-1], present=False))
        view = sheet.panel.contentView()
        AppHelper.callLater(0.3, lambda: (png(view, view.bounds(), OUT / f"{name}-{THEME}.png"),
                                          AppHelper.callAfter(step)))
        return
    if win.window is None:
        win.show(page)
    else:
        win.select(page)
    def shoot():
        if anchor:
            win.select(page, anchor=anchor)              # scrolled to that part
        else:
            win.refresh()
        png(win.window.contentView(), win.window.contentView().bounds(), OUT / f"{name}-{THEME}.png")
        AppHelper.callAfter(step)
    settle(shoot)


AppHelper.callAfter(step)
AppHelper.runEventLoop()
