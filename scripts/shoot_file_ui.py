# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Render the File Actions windows (wheel, toast, order sheet, panel, wheel editor, settings page) offscreen to PNGs,
light and dark, for looking at. Nothing is shown on screen and no app is launched: each view is put in a borderless
window that is never ordered front, drawn with NSView.cacheDisplayInRect:toBitmapImageRep: and composited over a
soft backdrop (a behind-window blur only exists on screen, so the pictures draw the glass as plain colour).

    cd jarvis && .venv/bin/python scripts/shoot_file_ui.py [--out /tmp/mint-x/shots] [--only wheel,panel,...]

Pictures: <out>/wheel-<selection>-<mode>.png, wheel-hover-..., toast-<state>-..., order-..., panel-<state>-...,
editor-..., settings-files-... (mode = light | dark).
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import AppKit
import Quartz

AppKit.NSApplication.sharedApplication()
AppKit.NSApp.setActivationPolicy_(AppKit.NSApplicationActivationPolicyProhibited)

from mint.tools import file_ops
from mint.ui import file_style
from mint.ui import file_wheel

MODES = (("light", False), ("dark", True))
SCALE = 2


def backdrop(ctx, w: float, h: float, dark: bool) -> None:
    """A soft, colourful desktop-like gradient behind the view (so translucent edges read)."""
    space = Quartz.CGColorSpaceCreateDeviceRGB()
    colours = ([0.10, 0.12, 0.22, 1, 0.30, 0.20, 0.42, 1, 0.12, 0.30, 0.42, 1] if dark else
               [0.80, 0.86, 0.97, 1, 0.93, 0.84, 0.95, 1, 0.82, 0.93, 0.95, 1])
    gradient = Quartz.CGGradientCreateWithColorComponents(space, colours, [0.0, 0.5, 1.0], 3)
    Quartz.CGContextDrawLinearGradient(ctx, gradient, (0, h), (w, 0), 0)


def render(view, dark: bool, path: Path, pad: float = 0.0, flat: bool = False) -> Path:
    """Draw `view` (in the given mode) to a PNG, over a backdrop with `pad` points around it."""
    size = view.frame().size
    window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        AppKit.NSMakeRect(0, 0, size.width, size.height), AppKit.NSWindowStyleMaskBorderless,
        AppKit.NSBackingStoreBuffered, False)
    window.setOpaque_(False)
    window.setBackgroundColor_(AppKit.NSColor.clearColor())
    window.setAppearance_(file_style.appearance(dark))
    window.setContentView_(view)
    view.layoutSubtreeIfNeeded()
    window.displayIfNeeded()
    w, h = size.width + 2 * pad, size.height + 2 * pad
    ctx = Quartz.CGBitmapContextCreate(None, int(w * SCALE), int(h * SCALE), 8, 0, Quartz.CGColorSpaceCreateDeviceRGB(),
                                       Quartz.kCGImageAlphaPremultipliedFirst)
    Quartz.CGContextScaleCTM(ctx, SCALE, SCALE)
    if not flat:
        backdrop(ctx, w, h, dark)
    bounds = view.bounds()
    rep = view.bitmapImageRepForCachingDisplayInRect_(bounds)
    file_style.appearance(dark).performAsCurrentDrawingAppearance_(
        lambda: view.cacheDisplayInRect_toBitmapImageRep_(bounds, rep))
    Quartz.CGContextDrawImage(ctx, Quartz.CGRectMake(pad, pad, size.width, size.height), rep.CGImage())
    out = AppKit.NSBitmapImageRep.alloc().initWithCGImage_(Quartz.CGBitmapContextCreateImage(ctx))
    data = out.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {})
    path.parent.mkdir(parents=True, exist_ok=True)
    data.writeToFile_atomically_(str(path), True)
    window.setContentView_(None)
    return path


def files(box: Path, *names: str) -> list[Path]:
    out = []
    for n in names:
        p = box / n
        if n.endswith("/"):
            p.mkdir(exist_ok=True)
        else:
            p.write_bytes(b"x" * 2048)
        out.append(p)
    return out


def all_tools() -> None:
    """Pretend every optional tool is installed, so every wheel shows its full set."""
    file_ops._found.update({"ffmpeg": "/x/ffmpeg", "ffprobe": "/x/ffprobe", "gs": "/x/gs", "soffice": "/x/soffice",
                            "avconvert": "/usr/bin/avconvert"})


SELECTIONS = {
    "pdf": ("report.pdf",), "pdf+": ("contract.pdf", "terms.pdf", "annex.pdf"), "image": ("photo.png",),
    "image+": ("shot 1.png", "shot 2.png", "shot 3.png"), "video": ("clip.mov",), "audio": ("song.wav",),
    "document": ("memo.docx",), "archive": ("backup.zip",), "mixed": ("Projects/",), "none": (),
}


def shoot_wheel(out: Path, box: Path) -> list[Path]:
    made = []
    for name, names in SELECTIONS.items():
        paths = files(box, *names)
        for mode, dark in MODES:
            view = file_wheel.make_view(paths, solid=True, dark=dark)
            made.append(render(view, dark, out / f"wheel-{name}-{mode}.png"))
    paths = files(box, "report.pdf")
    for mode, dark in MODES:
        view = file_wheel.make_view(paths, solid=True, dark=dark)
        view.set_hover(1, animated=False)
        made.append(render(view, dark, out / f"wheel-hover-{mode}.png"))
        view = file_wheel.make_view(paths, solid=True, dark=dark)
        view.set_hover("centre", animated=False)
        made.append(render(view, dark, out / f"wheel-hover-centre-{mode}.png"))
        view = file_wheel.make_view(files(box, "a.pdf"), solid=True, dark=dark, blocked=True, items=[])
        made.append(render(view, dark, out / f"wheel-blocked-{mode}.png"))
    return made


def shoot_toast(out: Path, box: Path) -> list[Path]:
    from mint.ui import file_toast
    made = []
    states = {
        "running": dict(state="running", title="Making report.pdf smaller…", detail="compressing page 3 of 9",
                        fraction=0.33, group="Make smaller"),
        "done": dict(state="done", title="Converted to DOCX", detail="Saved report.docx in Downloads",
                     fraction=1.0, group="Convert to"),
        "failed": dict(state="failed", title="The file worker stopped unexpectedly.", group="Convert to"),
    }
    for name, kw in states.items():
        for mode, dark in MODES:
            view = file_toast.ToastView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, file_toast.W, 64))
            view.animate_in = False
            view.configure(solid=True, dark=dark, on_stop=(lambda: None) if name == "running" else None,
                           on_open=(lambda: None) if name == "done" else None,
                           on_reveal=(lambda: None) if name == "done" else None, **kw)
            made.append(render(view, dark, out / f"toast-{name}-{mode}.png", pad=24))
    return made


def shoot_order(out: Path, box: Path) -> list[Path]:
    from mint.ui import file_order
    made = []
    for name, names in (("pdfs", ("contract.pdf", "terms final.pdf", "annex 2.pdf", "scan.jpg")),
                        ("images", ("IMG_0412.png", "IMG_0413.png", "IMG_0414.png"))):
        paths = files(box, *names)
        for mode, dark in MODES:
            sheet = file_order.OrderSheet()
            view = sheet.build(paths, None, solid=True)
            made.append(render(view, dark, out / f"order-{name}-{mode}.png", pad=24))
    return made


_real_blocked = file_ops.wheel_blocked


def shoot_panel(out: Path, box: Path) -> list[Path]:
    from types import SimpleNamespace

    from mint.ui import file_panel
    made = []
    pdf = files(box, "Quarterly report.pdf")
    pdfs = files(box, "contract.pdf", "terms.pdf", "annex.pdf")
    cases = {
        "empty": dict(paths=[]),
        "pdf": dict(paths=pdf),
        "pdfs": dict(paths=pdfs),
        "asking": dict(paths=pdf, asking="Keep pages…"),
        "running": dict(paths=pdf, job=SimpleNamespace(title="Making Quarterly report.pdf smaller"),
                        status="Making Quarterly report.pdf smaller - compressing page 3 of 9", fraction=0.33),
        "waiting": dict(paths=pdf, job=SimpleNamespace(title="Summarising"), status="Summarising - asking the model"),
        "done": dict(paths=pdf, result={"ok": True, "message": "Kept pages 1-3. Saved Quarterly report (pages 1-3).pdf in "
                                        "Downloads.", "outputs": [str(pdf[0])]}),
        "failed": dict(paths=pdf, result={"ok": False, "error": "it has 9 pages - there is no page 12"}),
        "blocked": dict(paths=pdf, blocked=True),
    }
    for name, state in cases.items():
        for mode, dark in MODES:
            panel = file_panel.Panel()
            panel.solid, panel.dark = True, dark
            file_ops.wheel_blocked = (lambda p, c=None: True) if state.get("blocked") else _real_blocked
            panel.paths = state["paths"]
            panel.job = state.get("job")
            panel.status = state.get("status", "")
            panel.fraction = state.get("fraction")
            panel.result = state.get("result")
            if "asking" in state:
                panel.asking = next(o for o in file_ops.ops_for(panel.paths) if o.label == state["asking"])
            view, height = panel.build_view()
            view.setFrame_(AppKit.NSMakeRect(0, 0, file_panel.W, height))
            made.append(render(view, dark, out / f"panel-{name}-{mode}.png", pad=24))
    return made


def shoot_editor(out: Path, box: Path) -> list[Path]:
    from mint.ui import file_wheel_editor
    made = []
    for mode, dark in MODES:
        for name, sel, extra in (("pdf", "pdf", {}), ("images", "image+", {}), ("pdf-drag", "pdf", {"file_wheel_slots": 8})):
            editor = file_wheel_editor.Editor()
            editor.solid, editor.dark, editor.persist, editor.sel = True, dark, False, sel
            editor.cfg = dict(extra)
            view = editor.build()
            if name.endswith("drag"):                       # a chip being dragged onto a free slot
                origin = editor.wheel.frame().origin
                mid = file_wheel.wedge_mids(8)[6]
                import math
                r = (file_wheel.R_IN + file_wheel.R_OUT) / 2
                lx = file_wheel.C + r * math.cos(math.radians(mid))
                ly = file_wheel.C + r * math.sin(math.radians(mid))
                editor.drag_to("tables", (origin.x + lx + 6, origin.y + file_wheel.SIZE - ly - 10))
                editor.wheel.apply_state(animated=False)
                editor.wheel.tilt(-0.4, 0.2)
            made.append(render(view, dark, out / f"editor-{name}-{mode}.png", pad=24))
    return made


def shoot_settings(out: Path, box: Path) -> list[Path]:
    from mint.core import prefs
    from mint.ui import settings as sw
    prefs.PATH = box / "settings.json"
    prefs._values.clear()
    prefs._mtime = None
    made = []
    for mode, dark in MODES:
        win = sw.SettingsWindow({"audio_status": lambda: "ok"})
        win.target = sw._SettingsTarget.alloc().initWithOwner_(win)
        win.force_dark = dark
        column = sw._SettingsFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 600, 10))
        page = sw._Page(win, column, 560)
        file_style.appearance(dark).performAsCurrentDrawingAppearance_(lambda: win._page_files(page, {}))
        column.setFrame_(AppKit.NSMakeRect(0, 0, 600, page.y + 20))
        holder = sw._SettingsFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 640, page.y + 76))
        holder.setWantsLayer_(True)
        holder.layer().setBackgroundColor_(file_style.cg_rgba((0.12, 0.12, 0.13) if dark else (0.95, 0.95, 0.96), 1.0))
        column.setFrameOrigin_((20, 56))
        title = AppKit.NSTextField.labelWithString_("File actions")
        title.setFont_(AppKit.NSFont.systemFontOfSize_weight_(22, AppKit.NSFontWeightBold))
        title.setFrame_(AppKit.NSMakeRect(24, 16, 400, 30))
        holder.addSubview_(title)
        holder.addSubview_(column)
        made.append(render(holder, dark, out / f"settings-files-{mode}.png", flat=True))
    return made


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="/tmp/mint-x/shots")
    parser.add_argument("--only", default="")
    args = parser.parse_args()
    out = Path(args.out)
    wanted = {s for s in args.only.split(",") if s}
    all_tools()
    steps = {"wheel": shoot_wheel, "toast": shoot_toast, "order": shoot_order, "panel": shoot_panel, "editor": shoot_editor, "settings": shoot_settings}
    box = Path(tempfile.mkdtemp(prefix="mint-shots-"))
    for name, fn in {**steps, **EXTRA}.items():
        if wanted and name not in wanted:
            continue
        for path in fn(out, box):
            print(path)
    os.system(f"rm -rf {box}")


EXTRA: dict = {}

if __name__ == "__main__":
    main()
