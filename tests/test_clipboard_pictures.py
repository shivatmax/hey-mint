# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Perf guardian (Dec 2026): the clipboard window listed every picture at full size. Live 0.9.3: 71 retina screenshots
(31 MB of PNG) became ~410 MB of decoded bitmaps kept in Mint Lite (582 MB footprint, budget 100). A 32 pt thumbnail
must never cost more than a 32 pt thumbnail.

No sound, no microphone, no real pasteboard: the pictures and the history are in a scratch folder, in a child process.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

try:
    from mint.ui import gfx
except ImportError:
    from mint import gfx

ROOT = Path(gfx.__file__).resolve().parents[2 if Path(gfx.__file__).parent.name == "ui" else 1]


def make_png(path: Path, w: int = 3456, h: int = 2234, dpi: int = 144) -> Path:
    import numpy as np
    from PIL import Image
    ramp = np.linspace(0, 255, w * h, dtype=np.uint8).reshape(h, w)
    pixels = np.stack([ramp, np.roll(ramp, 5, 0), np.roll(ramp, 9, 1)], -1)
    pixels[::8] = np.random.default_rng(w).integers(0, 255, pixels[::8].shape, dtype=np.uint8)   # (a real screenshot is not a ramp)
    Image.fromarray(pixels).save(path, dpi=(dpi, dpi))
    return path


def test_picture_is_small_but_keeps_the_size_in_points_of_the_original(tmp_path):
    big = make_png(tmp_path / "shot.png")
    image = gfx.picture(str(big), 96)
    assert image is not None
    assert (round(image.size().width), round(image.size().height)) == (1728, 1117)     # 3456x2234 px at 144 dpi
    import Quartz
    cg = image.CGImageForProposedRect_context_hints_(None, None, None)[0]
    assert max(Quartz.CGImageGetWidth(cg), Quartz.CGImageGetHeight(cg)) <= 96, (Quartz.CGImageGetWidth(cg),)


def test_picture_gives_none_or_a_fallback_for_a_missing_or_broken_file(tmp_path):
    assert gfx.picture(str(tmp_path / "nope.png"), 96) is None
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"not a png")
    assert gfx.picture(str(broken), 96) is None


def test_a_thumbnail_is_decoded_once_and_the_kept_ones_are_bounded(tmp_path, monkeypatch):
    """Every history change rebuilds the list: 70 PNG decodes (~50 ms each) each time without the cache."""
    shot = make_png(tmp_path / "a.png", 800, 500)
    first = gfx.picture(str(shot), 96)
    assert gfx.picture(str(shot), 96) is first
    assert gfx.picture(str(shot), 64) is not first            # (another size: another thumbnail)
    shot.write_bytes(shot.read_bytes())                        # same bytes, new mtime: read again
    os.utime(shot, (1, 1))
    assert gfx.picture(str(shot), 96) is not first
    monkeypatch.setattr(gfx, "PICTURE_BYTES", 3 * 96 * 96 * 4)
    gfx._PICTURES.clear()
    for i in range(10):
        gfx.picture(str(make_png(tmp_path / f"b{i}.png", 400, 300)), 96)
    assert len(gfx._PICTURES) <= 3


SCRIPT = """
import ctypes, json, os, sys, time, gc
from pathlib import Path
store = Path(sys.argv[2]); os.environ["MINT_LITE_DIR"] = sys.argv[3]
import AppKit, objc
try:
    from mint.tools import clipboard as clip
    from mint.ui import clipboard_window as cw
except ImportError:
    from mint import clip_tools as clip, clipboard_window as cw
def fp():
    buf = (ctypes.c_uint64 * 40)(); ctypes.CDLL("/usr/lib/libproc.dylib").proc_pid_rusage(os.getpid(), 2, buf)
    return buf[9] / 1048576
clip.STORE = store; clip.HISTORY[:] = []; clip._loaded = False
win = cw.ClipboardWindow(); win._build()
with objc.autorelease_pool():
    win.tick(force=True)
gc.collect()
before = fp()
for i in range(int(sys.argv[4])):
    with objc.autorelease_pool():
        win.version = -1; win.tick(force=True)
    with objc.autorelease_pool():
        win.show_preview(win.shown_ids[0]) if win.shown_ids else None
gc.collect()
print(json.dumps({"rows": len(win.shown_ids), "start": before, "end": fp()}))
"""


@pytest.fixture
def shots(tmp_path):
    store = tmp_path / "clip"
    (store / "images").mkdir(parents=True)
    import time
    rows = []
    for i in range(40):
        path = make_png(store / "images" / f"{i:016x}.png")
        rows.append({"id": f"id{i}", "kind": "image", "image": str(path), "at": time.time() - i, "source": "screenshot",
                     "key": f"k{i}"})
    (store / "history.json").write_text(json.dumps(rows))
    return store


def test_listing_forty_retina_screenshots_stays_small_and_does_not_grow(shots):
    """Before: 40 rows cost ~3 MB each in decoded bitmaps (live 0.9.3: 71 clips, 410 MB). Now each is a ~96 px thumbnail."""
    base = subprocess.run([sys.executable, "-c", "import AppKit, Quartz, os, ctypes\nb=(ctypes.c_uint64*40)()\n"
                           "ctypes.CDLL('/usr/lib/libproc.dylib').proc_pid_rusage(os.getpid(),2,b)\nprint(b[9]/1048576)"],
                          capture_output=True, text=True, timeout=60)
    floor = float(base.stdout.strip().splitlines()[-1])
    scratch = tempfile.mkdtemp(prefix="cw", dir="/tmp")
    done = subprocess.run([sys.executable, "-c", SCRIPT, "-", str(shots), scratch, "10"], cwd=ROOT, capture_output=True,
                          text=True, timeout=180, env=dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT)] + sys.path)))
    assert done.returncode == 0, done.stderr[-800:]
    report = json.loads(done.stdout.strip().splitlines()[-1])
    assert report["rows"] == 40, report
    # Imports + window + 40 thumbnails land ~40-45 MB over the bare AppKit floor (more when .pyc must be compiled);
    # forty full-size decodes were +243 MB.
    assert report["end"] - floor < 70, (report, floor)
    assert report["end"] - report["start"] < 15, report         # and ten rebuilds + previews add (almost) nothing


REBUILD = """
import ctypes, gc, json, os, sys, time
from pathlib import Path
os.environ["MINT_LITE_DIR"] = sys.argv[2]
import AppKit, Quartz, objc
try:
    from mint.tools import clipboard as clip
    from mint.ui import clipboard_window as cw
except ImportError:
    from mint import clip_tools as clip, clipboard_window as cw
def fp():
    buf = (ctypes.c_uint64 * 40)(); ctypes.CDLL("/usr/lib/libproc.dylib").proc_pid_rusage(os.getpid(), 2, buf)
    return buf[9] / 1048576
clip.STORE = Path(sys.argv[1]); clip.HISTORY[:] = []; clip._loaded = False
win = cw.ClipboardWindow(); win._build()
def rebuild():
    with objc.autorelease_pool():
        win.version = -1; win.tick(force=True)
rebuild(); first = list(win.list.subviews())
for _ in range(3): rebuild()
gc.collect(); start = fp()
for _ in range(50): rebuild()
gc.collect()
same = all(a is b for a, b in zip(first, win.list.subviews()))
# one new clip on top: only that row is new, the others stay (moved down)
rows = json.loads((Path(sys.argv[1]) / "history.json").read_text())
rows.insert(0, dict(rows[0], id="fresh", key="fresh", text="fresh one", at=time.time()))
(Path(sys.argv[1]) / "history.json").write_text(json.dumps(rows))
clip._hist_stamp[0] = None
rebuild()
now = list(win.list.subviews())
print(json.dumps({"rows": len(win.shown_ids), "growth": fp() - start, "same": same,
                  "reused": sum(1 for v in now if any(v is f for f in first)), "total": len(now)}))
"""


def test_a_rebuild_keeps_the_rows_that_look_the_same_and_50_rebuilds_cost_under_2_mb(tmp_path):
    """Live: each rebuild of 100 rows left ~0.35 MB of AppKit memory behind (+17 MB per 50). Unchanged rows are reused."""
    import time
    store = tmp_path / "clip"
    (store / "images").mkdir(parents=True)
    rows = [{"id": f"t{i}", "kind": "text", "text": f"clip number {i}", "at": time.time() - i * 5, "source": "you",
             "key": f"k{i}"} for i in range(100)]
    (store / "history.json").write_text(json.dumps(rows))
    done = subprocess.run([sys.executable, "-c", REBUILD, str(store), tempfile.mkdtemp(prefix="cw", dir="/tmp")], cwd=ROOT,
                          capture_output=True, text=True, timeout=180,
                          env=dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT)] + sys.path)))
    assert done.returncode == 0, done.stderr[-800:]
    report = json.loads(done.stdout.strip().splitlines()[-1])
    assert report["rows"] == 101 and report["same"] is True, report
    assert report["growth"] <= 2.0, report
    assert report["total"] < 25, report                        # (only the rows in sight are built: there may be thousands)
    assert report["reused"] >= report["total"] - 3, report     # (a minute-old "ago" label may change one or two)
