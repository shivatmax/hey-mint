# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The guide's clips and pictures of the Settings window, drawn without ever showing a window: the real pages with made-up data,
a drawn pointer, a soft backdrop. Settings live in a folder of their own that is thrown away, and nothing is installed.

Clips (guide/media/NAME.mp4 + .jpg):  mint-apps, settings, settings-look, usage, apple-shortcuts
Pictures (guide/media/fa/NAME-light.webp + -dark.webp):  settings-apps, settings-face, settings-files, settings-general

Run: <runtime python> guide/make_settings_clips.py [NAME ...]      (all of them, "light" and "dark" for the pictures; under a minute)
"""
import atexit
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "guide" / "media"
HOME = Path(tempfile.mkdtemp(prefix="mint-clips-"))
atexit.register(shutil.rmtree, HOME, ignore_errors=True)
APPS = HOME / "apps"
os.environ["MINT_APPS_DIR"] = str(APPS)
for name in [k for k in os.environ if "API_KEY" in k or k.endswith("_TOKEN")]:
    del os.environ[name]

import AppKit
import objc
from PIL import Image, ImageDraw, ImageFilter

from mint.core import permissions, prefs

prefs.PATH = HOME / "settings.json"
prefs._values.clear()
prefs._mtime = None
ADDED = ("compress", "drops", "face", "peek", "quit", "video", "widgets")
for key, value in {"user_name": "Alex", "mint_parts": {"windows": True, "switches": True}, "notch_mode": True, "window_keys_on": True,
                   "notch_windows": True, "mint_apps_pinned": ["speech", "meetings"], "settings_advanced": False,
                   "mint_apps": {name: {"on": True} for name in ADDED}}.items():
    prefs.set(key, value)

from mint.tools import mint_apps, shortcut_library, windows
from mint.ui import settings as S
from mint.ui import settings_apps as A

FPS, SCALE, PAD = 30, 2, 26                          # PAD: the backdrop round the window, in points
WIDE = 1440                                          # the clip, in pixels


# --- made-up facts ------------------------------------------------------------------------------------------------------

def put_app(ident: str) -> None:
    """A stand-in for an installed app: its app.json and a program that does nothing."""
    place = APPS / ident / f"{ident}.app" / "Contents"
    (place / "Resources").mkdir(parents=True, exist_ok=True)
    (place / "MacOS").mkdir(exist_ok=True)
    data = (ROOT / "mint-apps" / ident / "app.json").read_text()
    (place / "Resources" / "app.json").write_text(data)
    program = place / "MacOS" / json.loads(data)["run"]
    program.write_text("#!/bin/sh\n")
    program.chmod(0o755)


SIZES = {"compress": 164114, "drops": 151528, "face": 4514111, "peek": 129940, "quit": 72407, "video": 262144, "widgets": 434465}


def usage_facts(_self) -> dict:
    now, today = time.time(), datetime.date.today()
    rows = [("gemini-3.8-live", 214, 1_284_310, 96_420), ("gemini-3.6-flash", 87, 402_118, 31_907),
            ("gemini-3.5-flash-lite", 41, 58_230, 6_114), ("claude-haiku-5-5", 36, 612_540, 18_233),
            ("claude-sonnet-5-6", 4, 88_902, 5_410)]
    daily = [820_000, 1_140_000, 610_000, 0, 0, 930_000, 1_310_000, 1_020_000, 1_480_000, 760_000, 0, 1_190_000, 1_660_000, 2_604_000]
    return {"rows": [{"model": m, "requests": r, "input": i, "output": o, "thinking": 0} for m, r, i, o in rows],
            "daily": [((today - datetime.timedelta(days=13 - n)).isoformat(), t) for n, t in enumerate(daily)],
            "claude_limits": {"5h": 18, "5h_resets": now + 2.6 * 3600, "week": 34, "week_resets": now + 3.4 * 86400, "at": now - 240}}


def shortcut_facts(_self) -> dict:
    ours = shortcut_library.registry()
    theirs = ["Morning light", "Log water"]
    return {"have": {item["name"] for item in ours[:-1]} | set(theirs), "registry": ours, "theirs": theirs, "allowed": {t: True for t in theirs}}


W = S.SettingsWindow
W._front = lambda self: None
W._perm_watch = lambda self, gen: None
W._facts_usage = usage_facts
W._facts_apple_shortcuts = shortcut_facts
W._facts_added = lambda self, key: {"helper": True, "now": {"ready": True}, "allowed": {}}
W._facts_files = lambda self: {"installed": True}
W._facts_general = lambda self: {"login": True, "can_restart": True}
W._facts_perms_important = W._facts_perms_all = lambda self: {"perms": {kind: "allowed" for kind, *_ in permissions.ALL}}
mint_apps.look = lambda *a, **k: False               # no network
windows.rectangle_runs = lambda: False


class NSWindow(objc.Category(AppKit.NSWindow)):       # drawn as the window in front: its switches have their colour
    def hasKeyAppearance(self):
        return True

    def _hasKeyAppearance(self):
        return True

    def _hasActiveAppearance(self):
        return True

    def _hasActiveControls(self):
        return True


# --- drawing --------------------------------------------------------------------------------------------------------------

def spin(seconds: float) -> None:
    AppKit.NSRunLoop.currentRunLoop().runUntilDate_(AppKit.NSDate.dateWithTimeIntervalSinceNow_(seconds))


def walk(view):
    yield view
    for sub in view.subviews() or []:
        yield from walk(sub)


def settle(win) -> None:
    """Until what is read on threads is there."""
    end = time.time() + 6
    spin(0.15)
    while time.time() < end and any(getattr(v, "_mint_skeleton", False) for v in walk(win.window.contentView())):
        spin(0.05)
    spin(0.1)


def picture(win) -> Image.Image:
    """The whole window with its three buttons, at 2x."""
    view = win.window.contentView().superview()
    size = view.bounds().size
    rep = AppKit.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, int(size.width * SCALE), int(size.height * SCALE), 8, 4, True, False, AppKit.NSDeviceRGBColorSpace, 0, 0)
    rep.setSize_(size)
    view.cacheDisplayInRect_toBitmapImageRep_(view.bounds(), rep)
    raw = bytes(rep.bitmapData()[:rep.bytesPerRow() * rep.pixelsHigh()])
    over = Image.frombuffer("RGBa", (rep.pixelsWide(), rep.pixelsHigh()), raw, "raw", "RGBa", rep.bytesPerRow(), 1).convert("RGBA")
    under = Image.new("RGBA", over.size, (30, 30, 31, 255) if dark() else (246, 246, 247, 255))
    side = Image.new("RGBA", (S.SIDEBAR * SCALE, over.size[1]), (40, 40, 42, 255) if dark() else (232, 232, 235, 255))
    under.paste(side, (0, 0))
    under.alpha_composite(over)
    big = Image.new("RGBA", (72 * 8, 28 * 8))         # the three buttons (a window that isn't on screen has grey ones)
    pen = ImageDraw.Draw(big)
    for n, colour in enumerate(((255, 95, 87), (254, 188, 46), (84, 84, 86) if dark() else (205, 205, 208))):
        pen.ellipse([(9 + 20 * n) * 8, 7 * 8, (23 + 20 * n) * 8, 21 * 8], fill=colour)
    small = big.resize((72 * SCALE, 28 * SCALE), Image.LANCZOS)
    under.paste(small, (0, 0), small)
    return under.convert("RGB")


def dark() -> bool:
    return "Dark" in str(app.effectiveAppearance().name())


def theme(name: str) -> None:
    look = AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameDarkAqua if name == "dark" else AppKit.NSAppearanceNameAqua)
    app.setAppearance_(look)
    AppKit.NSAppearance.setCurrentAppearance_(look)


def backdrop(size: tuple) -> Image.Image:
    """The soft wash the guide's other clips have, and the window's shadow on it."""
    w, h = size
    wash = Image.new("RGB", (3, 1))
    for n, colour in enumerate(((219, 235, 242), (232, 227, 250), (247, 230, 237))):
        wash.putpixel((n, 0), colour)
    under = wash.resize(size, Image.BICUBIC).rotate(0)
    shadow = Image.new("L", size, 0)
    ImageDraw.Draw(shadow).rounded_rectangle([PAD * SCALE, (PAD + 8) * SCALE, w - PAD * SCALE, h - (PAD - 8) * SCALE], 20 * SCALE, fill=88)
    under.paste((60, 55, 90), (0, 0), shadow.filter(ImageFilter.GaussianBlur(11 * SCALE)))
    return under


def pointer() -> Image.Image:
    k = 8
    im = Image.new("RGBA", (20 * k * SCALE, 26 * k * SCALE))
    shape = [(2, 2), (2, 19), (6.2, 15.4), (9, 21.6), (12, 20.3), (9.3, 14.2), (14.8, 14)]
    pts = [(x * k * SCALE, y * k * SCALE) for x, y in shape]
    pen = ImageDraw.Draw(im)
    pen.line([*pts, pts[0]], fill=(255, 255, 255, 255), width=3 * k * SCALE, joint="curve")
    pen.polygon(pts, fill=(15, 15, 17, 255))
    return im.resize((20 * SCALE, 26 * SCALE), Image.LANCZOS)


class Film:
    """Frames of the window, written one after another."""

    def __init__(self, name: str, win, at=(620, 700)) -> None:
        self.name, self.win, self.at = name, win, at
        size = win.window.contentView().superview().bounds().size
        self.size = (int(size.width + 2 * PAD) * SCALE, int(size.height + 2 * PAD) * SCALE)
        self.base, self.arrow = backdrop(self.size), pointer()
        self.mask = Image.new("L", (int(size.width) * SCALE * 2, int(size.height) * SCALE * 2), 0)
        ImageDraw.Draw(self.mask).rounded_rectangle([0, 0, self.mask.width - 1, self.mask.height - 1], 16 * SCALE * 2, fill=255)
        self.mask = self.mask.resize((self.mask.width // 2, self.mask.height // 2), Image.LANCZOS)
        high = round(self.size[1] * WIDE / self.size[0] / 2) * 2
        self.pipe = subprocess.Popen(
            ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{WIDE}x{high}", "-r", str(FPS), "-i", "-",
             "-c:v", "libx264", "-preset", "slow", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(OUT / f"{name}.mp4")],
            stdin=subprocess.PIPE)
        self.out, self.count = (WIDE, high), 0
        self.look()

    def look(self) -> None:
        self.shown = picture(self.win)

    def frame(self, view: Image.Image | None = None, press: float = 0.0) -> None:
        im = self.base.copy()
        im.paste(view or self.shown, (PAD * SCALE, PAD * SCALE), self.mask)
        if self.at:
            x, y = (int((v + PAD) * SCALE) for v in self.at)
            if press:
                ring = Image.new("RGBA", (120, 120))
                r = 14 + 40 * press
                ImageDraw.Draw(ring).ellipse([60 - r, 60 - r, 60 + r, 60 + r], outline=(255, 255, 255, int(230 * (1 - press))), width=5)
                im.paste(ring, (x - 56, y - 56), ring)
            im.paste(self.arrow, (x - 2 * SCALE, y - 2 * SCALE), self.arrow)
        small = im.resize(self.out, Image.LANCZOS)
        self.last = small
        self.pipe.stdin.write(small.tobytes())
        self.count += 1

    def hold(self, seconds: float) -> None:
        self.frame()
        raw = self.last.tobytes()
        for _ in range(int(seconds * FPS) - 1):
            self.pipe.stdin.write(raw)
            self.count += 1

    def go(self, x: float, y: float, seconds: float = 0.7) -> None:
        x0, y0 = self.at
        for i in range(1, int(seconds * FPS) + 1):
            t = ease(i / int(seconds * FPS))
            self.at = (x0 + (x - x0) * t, y0 + (y - y0) * t)
            self.frame()

    def over(self, view, seconds: float = 0.7) -> None:
        self.go(*middle(self.win, view), seconds)

    def click(self) -> None:
        for i in range(8):
            self.frame(press=(i + 1) / 9)

    def change(self, what) -> None:
        """Something else on the page, or another page: over in a sixth of a second."""
        before = self.shown
        what()
        settle(self.win)
        self.look()
        for i in range(1, 6):
            self.frame(Image.blend(before, self.shown, i / 6))

    def scroll(self, y: float, seconds: float = 1.1) -> None:
        clip = self.win._scroll.contentView()
        start = clip.bounds().origin.y
        most = self.win._scroll.documentView().frame().size.height - clip.bounds().size.height
        y = max(0.0, min(y, most))
        for i in range(1, int(seconds * FPS) + 1):
            clip.scrollToPoint_((0, start + (y - start) * ease(i / int(seconds * FPS))))
            self.win._scroll.reflectScrolledClipView_(clip)
            self.look()
            self.frame()

    def alive(self, tile, seconds: float = 1.3) -> None:
        """The tile's picture as it moves under the pointer."""
        scene, steps = tile.scene, 13
        for i in range(1, steps + 1):
            t = ease(i / steps)
            for layer, rest, there in scene.moves:
                scene._place(layer, tuple(mix(a, b, t) for a, b in zip(rest, there, strict=True)))
            if i == 9:
                for layer, _rest, there, _after in scene.lines:
                    scene._trace(layer, there)
            for layer in scene.blinks:
                layer.setAffineTransform_((1, 0, 0, 0.12 if 5 <= i <= 7 else 1, 0, 0))
            self.look()
            self.frame()
        self.hold(seconds)

    def done(self) -> None:
        self.pipe.stdin.close()
        if self.pipe.wait():
            raise SystemExit(f"{self.name}: ffmpeg failed")
        first = OUT / f"{self.name}.jpg"
        self.poster.save(first, quality=88)
        print(f"{self.name}: {self.count / FPS:.1f} s, {(OUT / f'{self.name}.mp4').stat().st_size // 1024} KB", flush=True)

    def keep(self) -> None:
        """This frame is the poster."""
        self.poster = self.last


def ease(t: float) -> float:
    return t * t * (3 - 2 * t)


def mix(a, b, t: float):
    return tuple(mix(x, y, t) for x, y in zip(a, b, strict=True)) if isinstance(a, tuple) else a + (b - a) * t


def middle(win, view) -> tuple:
    """Where a view is in the picture, in points from its top left."""
    whole = win.window.contentView().superview()
    spot = view.convertRect_toView_(view.bounds(), whole)
    y = spot.origin.y + spot.size.height / 2
    return spot.origin.x + spot.size.width / 2, y if whole.isFlipped() else whole.bounds().size.height - y


def named(win, words: str):
    """The control or tile a screen reader calls that."""
    return next(v for v in walk(win.window.contentView()) if not v.isHidden() and str(v.accessibilityLabel() or "").startswith(words)
                and (v.isAccessibilityElement() or hasattr(v, "action")))


def window(page: str, **settings):
    for key, value in settings.items():
        prefs.set(key, value)
    win = W({"audio_status": lambda: "Built-in microphone"})
    win.show(page)
    settle(win)
    return win


# --- the clips --------------------------------------------------------------------------------------------------------------

def clip_mint_apps() -> None:
    """Get Mint Face ID from the list, open its page, pin it: it is in the sidebar."""
    shutil.rmtree(APPS / "face")
    face = json.loads((ROOT / "mint-apps" / "face" / "app.json").read_text())
    (APPS / "index.json").write_text(json.dumps({"apps": [{**face, "file": "face.zip", "size": SIZES["face"], "sha256": "0" * 64}]}))
    win = window("mint_apps")
    film = Film("mint-apps", win, at=(560, 420))
    film.hold(1.6)
    film.keep()
    film.scroll(9999, 1.6)
    film.hold(0.6)
    chip = next(v for v in walk(win.window.contentView()) if str(v.accessibilityLabel() or "") == "Install Mint Face ID")
    film.over(chip)
    film.click()
    def fetching():
        mint_apps.working["face"] = "Installing…"
        win.refresh(keep_scroll=True)
    film.change(fetching)
    film.hold(1.0)

    def there():
        mint_apps.working.clear()
        put_app("face")
        win.refresh(keep_scroll=True)
    film.change(there)
    film.hold(0.4)
    tile = named(win, "Mint Face ID, ")
    film.over(tile)
    film.alive(tile)
    film.click()
    film.change(lambda: win.select("app:face"))
    film.hold(1.2)
    film.over(named(win, "Pin to the sidebar"))
    film.click()
    film.change(lambda: A._pin_click(win, "app:face"))
    film.hold(0.4)
    film.go(150, 372, 0.8)
    film.hold(2.2)
    film.done()


def clip_settings() -> None:
    """The sidebar: the pages under the card, the blocks at the bottom."""
    win = window("general")
    film = Film("settings", win, at=(420, 330))
    film.hold(1.5)
    film.keep()
    for key, words, rest in (("looks", "Appearance & Sound", 1.5), ("usage", "Usage", 1.7), ("mint_apps", "Mint apps, ", 1.9),
                             ("general", "General", 0.8)):
        film.over(named(win, words))
        film.click()
        film.change(lambda key=key: win.select(key))
        film.hold(rest)
    film.done()


def clip_settings_look() -> None:
    film = Film("settings-look", window("looks"), at=(740, 560))
    film.hold(2.2)
    film.keep()
    film.scroll(330, 1.2)
    film.hold(2.2)
    film.scroll(9999, 1.4)
    film.hold(2.8)
    film.done()


def clip_usage() -> None:
    film = Film("usage", window("usage"), at=(740, 560))
    film.hold(2.4)
    film.keep()
    film.scroll(400, 1.2)
    film.hold(2.4)
    film.scroll(9999, 1.2)
    film.hold(3.0)
    film.done()


def clip_apple_shortcuts() -> None:
    win = window("shortcuts", settings_advanced=True)
    film = Film("apple-shortcuts", win, at=(740, 560))
    film.hold(1.2)
    film.scroll(500, 1.2)
    film.keep()
    film.hold(2.0)
    film.scroll(9999, 1.0)
    film.hold(0.8)
    film.done()
    prefs.set("settings_advanced", False)


CLIPS = {"mint-apps": clip_mint_apps, "settings": clip_settings, "settings-look": clip_settings_look, "usage": clip_usage,
         "apple-shortcuts": clip_apple_shortcuts}


# --- the pictures -----------------------------------------------------------------------------------------------------------

def pictures(name: str) -> None:
    asks = {"perms": {kind: "ask" if kind == "calendar" else "allowed" for kind, *_ in permissions.ALL}}
    for shot, page in (("settings-apps", "mint_apps"), ("settings-face", "app:face"), ("settings-files", "files"),
                       ("settings-general", "general")):
        if page == "general":                            # one permission still to allow: that is what sits on top
            W._facts_perms_important = lambda self: asks
        im = picture(window(page, mint_apps_pinned=["speech", "meetings", "app:face"]))
        im.resize((1400, round(im.height * 1400 / im.width)), Image.LANCZOS).save(OUT / "fa" / f"{shot}-{name}.webp", quality=86, method=6)


app = AppKit.NSApplication.sharedApplication()
app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyProhibited)

if __name__ == "__main__":
    wanted = sys.argv[1:]
    if unknown := [name for name in wanted if name not in (*CLIPS, "light", "dark")]:
        sys.exit(f"No clip called {', '.join(unknown)}. There are: {', '.join(CLIPS)}, light, dark")
    if len(wanted) != 1:                                 # each in a process of its own (colours are kept from the first look), side by side
        runs = [subprocess.Popen([sys.executable, __file__, name]) for name in wanted or [*CLIPS, "light", "dark"]]
        sys.exit(any([run.wait() for run in runs]))
    theme("light" if wanted == ["light"] else "dark")
    for ident in ADDED:
        put_app(ident)
    CLIPS.get(wanted[0], lambda: pictures(wanted[0]))()
