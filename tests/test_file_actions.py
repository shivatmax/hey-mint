# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""File Actions (file_ops.py, file_worker.py, file_panel.py): words -> an action, the actions that fit which files,
the worker process doing real work on scratch files, never overwriting, stopping cleanly, the Finder Quick Action,
and the requests it leaves."""
import json
import os
import plistlib
import shutil
import subprocess
import time
from pathlib import Path

import pytest

try:
    from mint.tools import file_ops
except ImportError:                       # the private layout
    from mint import file_ops

FFMPEG = file_ops.tool("ffmpeg")


@pytest.fixture
def with_ffmpeg(monkeypatch):
    """GIF, trim and mute need ffmpeg; parsing is tested as on a Mac that has it (CI runners don't)."""
    monkeypatch.setitem(file_ops._found, "ffmpeg", "/usr/local/bin/ffmpeg")


# --- fixtures: real files made here ----------------------------------------------------------------------------

def _pdf(path: Path, pages: int = 5) -> Path:
    import Quartz
    from Foundation import NSURL
    context = Quartz.CGPDFContextCreateWithURL(NSURL.fileURLWithPath_(str(path)), ((0, 0), (612, 792)), None)
    for n in range(pages):
        Quartz.CGContextBeginPage(context, ((0, 0), (612, 792)))
        Quartz.CGContextSetRGBFillColor(context, n / pages, 0.3, 0.6, 1)
        Quartz.CGContextFillRect(context, ((50, 50), (500, 300 + n * 40)))
        Quartz.CGContextEndPage(context)
    Quartz.CGPDFContextClose(context)
    return path


def _photo(path: Path, size=(1600, 1200), gps: bool = False) -> Path:
    from PIL import Image
    image = Image.new("RGB", size)
    pixels = image.load()
    for x in range(0, size[0], 4):
        for y in range(0, size[1], 4):
            pixels[x, y] = ((x * 7) % 256, (y * 3) % 256, (x * y) % 256)
    exif = Image.Exif()
    exif[0x010F] = "TestCam"
    if gps:
        exif[0x8825] = {1: "N", 2: (37.0, 46.0, 30.0), 3: "W", 4: (122.0, 25.0, 0.0)}
    image.save(path, quality=95, exif=exif)
    return path


def _pages(path: Path) -> int:
    import Quartz
    from Foundation import NSURL
    return Quartz.PDFDocument.alloc().initWithURL_(NSURL.fileURLWithPath_(str(path))).pageCount()


def _run(op, paths, params=None, timeout=120):
    result = file_ops.run(op, [Path(p) for p in paths], params).wait(timeout)
    assert result is not None, "the worker never answered"
    return result


@pytest.fixture
def box(tmp_path):
    return tmp_path


# --- words ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("spec,count,want", [
    ("1-3", 9, [0, 1, 2]), ("first 3", 9, [0, 1, 2]), ("first three pages", 9, [0, 1, 2]),
    ("last 2", 9, [7, 8]), ("last page", 9, [8]), ("odd", 5, [0, 2, 4]), ("even", 5, [1, 3]),
    ("2,5,7-8", 9, [1, 4, 6, 7]), ("pages 2 to 4", 9, [1, 2, 3]), ("from 7", 9, [6, 7, 8]), ("7-", 9, [6, 7, 8]),
    ("all", 3, [0, 1, 2]), ("3", 3, [2]), ("first 10", 3, [0, 1, 2]), ("page 2 and 4", 5, [1, 3]),
    ("3, 1", 5, [2, 0])])
def test_page_list(spec, count, want):
    assert file_ops.page_list(spec, count) == want


@pytest.mark.parametrize("spec", ["7", "0", "4-2", "banana", "", "2-12"])
def test_page_list_refuses(spec):
    with pytest.raises(ValueError):
        file_ops.page_list(spec, 5)


def test_sizes_and_times():
    assert file_ops.size_bytes("under 1 MB") == 1024 ** 2
    assert file_ops.size_bytes("500kb") == 500 * 1024
    assert file_ops.size_bytes("2.5 megabytes") == int(2.5 * 1024 ** 2)
    assert file_ops.size_bytes("small") is None
    assert file_ops.seconds("1:30") == 90 and file_ops.seconds("2 min") == 120 and file_ops.seconds("45s") == 45
    assert file_ops.time_range("first 30s") == (0.0, 30.0)
    assert file_ops.time_range("last 1 min", 200) == (140.0, None)
    assert file_ops.time_range("0:10-0:45") == (10.0, 45.0)
    with pytest.raises(ValueError):
        file_ops.time_range("0:45-0:10")


@pytest.mark.parametrize("text,kind,want", [
    ("Okay, just give me 3 pages quickly", "pdf", ("pages", {"pages": "first 3"})),
    ("give me first 3 pages", "pdf", ("pages", None)),
    ("remove page 2", "pdf", ("remove_pages", None)),
    ("split every 2 pages", "pdf", ("split", {"every": 2})),
    ("compress it", "pdf", ("compress", {"level": "medium"})),
    ("make it under 2 MB", "pdf", ("compress", {"target": 2 * 1024 ** 2})),
    ("much smaller please", "jpg", ("compress", {"level": "strong"})),
    ("convert to word", "pdf", ("convert", {"format": "docx"})),
    ("to png", "jpg", ("convert", {"format": "png"})),
    ("turn it into a gif", "mov", ("convert", {"format": "gif"})),
    ("trim 0:10 to 0:45", "mov", ("trim", {"range": "0:10 - 0:45"})),
    ("remove the background", "jpg", ("remove_background", {})),
    ("resize to 50%", "jpg", ("resize", {"size": "50%"})),
    ("rotate left", "pdf", ("rotate", {"degrees": 270})),
    ("translate to hindi", "pdf", ("translate", {"language": "hindi"})),
    ("summarize this", "pdf", ("summarize", {})),
    ("zip it", "pdf", ("zip", {})),
    ("strip the location", "jpg", ("strip", {}))])
def test_parse(tmp_path, with_ffmpeg, text, kind, want):
    path = tmp_path / f"file.{kind}"
    path.write_bytes(b"x")
    op, params = file_ops.parse(text, [path])
    assert op == want[0]
    if want[1] is not None:
        assert params == want[1]
    if op == "pages":                                   # the spec it made is one the page parser takes
        assert file_ops.page_list(params["pages"], 9)


def test_unclear_words_go_to_a_model(tmp_path, monkeypatch):
    path = tmp_path / "a.pdf"
    path.write_bytes(b"x")
    asked = []

    def fake(prompt, models=None):
        asked.append(prompt)
        return {"op": "pages", "params": {"pages": "1-2"}}
    from importlib import import_module
    llm = import_module(file_ops.__name__.rsplit(".", 2)[0] + (".core.llm" if ".tools." in file_ops.__name__
                                                              else ".llm"))
    monkeypatch.setattr(llm, "ask_json", fake)
    assert file_ops.plan("just the bit with the intro", [path]) == ("pages", {"pages": "1-2"}, "")
    assert asked and "a.pdf" in asked[0]                # a model was asked, with the file named
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {"op": "format_disk", "params": {}})
    op, _, why = file_ops.plan("wipe it", [path])
    assert op == "" and why                             # never an action that isn't on the list
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {"op": "convert", "params": {"format": "exe"}})
    assert file_ops.plan("make it an app", [path])[0] == ""


def test_normalize():
    assert file_ops.normalize("compress", {"target": "1 MB"}) == {"target": 1024 ** 2}
    assert file_ops.normalize("compress", {"target": 5000}) == {"target": 5000}
    assert file_ops.normalize("compress", {"target": "huge"}) == {"bad_target": "huge"}
    assert file_ops.normalize("rotate", {"degrees": "-90"})["degrees"] == 270
    assert file_ops.normalize("rotate", {"degrees": "x"})["degrees"] == 90


# --- what is offered -----------------------------------------------------------------------------------------

def _ids(paths):
    return {op.id for op in file_ops.ops_for(paths)}


def test_offers_fit_the_files(tmp_path):
    pdf, jpg, png = tmp_path / "a.pdf", tmp_path / "b.jpg", tmp_path / "c.png"
    for p in (pdf, jpg, png):
        p.write_bytes(b"x")
    assert {"pages", "remove_pages", "split", "compress", "rotate", "summarize"} <= _ids([pdf])
    assert "merge" not in _ids([pdf]) and "resize" not in _ids([pdf])
    assert {"resize", "compress", "strip"} <= _ids([jpg]) and "pages" not in _ids([jpg])
    assert "merge" in _ids([pdf, jpg]) and "zip" in _ids([pdf, jpg])
    assert "png" not in [f for f, _ in file_ops.formats_for({"image"}, [png])]      # not "PNG" for a PNG
    assert "png" in [f for f, _ in file_ops.formats_for({"image"}, [jpg])]
    assert file_ops.formats_for({"image", "pdf"}, [jpg, pdf]) == []                  # mixed: no one format


def test_tool_needs_hide_actions(tmp_path, monkeypatch):
    mov = tmp_path / "a.mov"
    mov.write_bytes(b"x")
    monkeypatch.setattr(file_ops, "_found", {"ffmpeg": None, "ffprobe": None, "soffice": None, "gs": None})
    assert "mute" not in _ids([mov])                           # needs ffmpeg: not offered without it
    assert "gif" not in [f for f, _ in file_ops.formats_for({"video"}, [mov])]
    assert "mp4" in [f for f, _ in file_ops.formats_for({"video"}, [mov])]          # avconvert can


def test_libreoffice_counts_only_when_the_app_is_there(monkeypatch, tmp_path):
    monkeypatch.setattr(file_ops, "_found", {})
    monkeypatch.setattr(file_ops, "_OFFICE", [tmp_path / "missing" / "soffice"])
    assert file_ops.tool("soffice") is None


# --- the worker: real work -----------------------------------------------------------------------------------

def test_pages_remove_split_rotate_merge(box):
    src = _pdf(box / "report.pdf", 5)
    r = _run("pages", [src], {"pages": "first 3"})
    assert r["ok"], r
    out = Path(r["outputs"][0])
    assert out.name == "report (pages 1-3).pdf" and _pages(out) == 3

    r = _run("remove_pages", [src], {"pages": "2, last"})
    assert r["ok"] and _pages(Path(r["outputs"][0])) == 3

    r = _run("split", [src], {"every": 2})
    folder = Path(r["outputs"][0])
    assert r["ok"] and folder.is_dir() and sorted(p.name for p in folder.iterdir()) == [
        "report p1-2.pdf", "report p3-4.pdf", "report p5.pdf"]

    r = _run("rotate", [src], {"degrees": 90})
    import Quartz
    from Foundation import NSURL
    doc = Quartz.PDFDocument.alloc().initWithURL_(NSURL.fileURLWithPath_(r["outputs"][0]))
    assert doc.pageAtIndex_(0).rotation() == 90

    photo = _photo(box / "scan.jpg")
    r = _run("merge", [src, photo])
    assert r["ok"] and _pages(Path(r["outputs"][0])) == 6

    assert _pages(src) == 5                                    # the original is never changed


def test_bad_pages_say_why(box):
    src = _pdf(box / "short.pdf", 2)
    r = _run("pages", [src], {"pages": "7"})
    assert not r["ok"] and "2 pages" in r["error"]
    r = _run("remove_pages", [src], {"pages": "all"})
    assert not r["ok"] and "every page" in r["error"]
    assert sorted(p.name for p in box.iterdir()) == ["short.pdf"]       # nothing left behind


def test_never_overwrites(box):
    src = _pdf(box / "a.pdf", 3)
    (box / "a (pages 1-2).pdf").write_bytes(b"mine")
    r = _run("pages", [src], {"pages": "1-2"})
    assert r["ok"] and Path(r["outputs"][0]).name == "a (pages 1-2) 2.pdf"
    assert (box / "a (pages 1-2).pdf").read_bytes() == b"mine"


def test_compress_pdf_and_target(box):
    from PIL import Image
    photo = box / "big.png"
    Image.effect_noise((1800, 1800), 60).convert("RGB").save(photo)
    src = box / "heavy.pdf"
    r = _run("merge", [photo, photo])                       # two picture pages
    shutil.move(r["outputs"][0], src)
    before = src.stat().st_size
    r = _run("compress", [src], {"level": "medium"})
    assert r["ok"], r
    assert Path(r["outputs"][0]).stat().st_size < before and "→" in r["message"]
    r = _run("compress", [src], {"target": "150 KB"})
    assert r["ok"] and Path(r["outputs"][0]).stat().st_size < before


def test_already_small_makes_nothing(box):
    src = _pdf(box / "tiny.pdf", 1)
    r = _run("compress", [src], {"level": "medium"})
    assert not r["ok"] and "already as small" in r["error"]
    assert [p.name for p in box.iterdir()] == ["tiny.pdf"]


def test_images(box):
    src = _photo(box / "photo.jpg", gps=True)
    for fmt in ("png", "webp", "heic", "pdf"):
        r = _run("convert", [src], {"format": fmt})
        assert r["ok"] and Path(r["outputs"][0]).suffix == f".{fmt}", r
    r = _run("resize", [src], {"size": "50%"})
    from PIL import Image
    with Image.open(r["outputs"][0]) as im:
        assert im.size == (800, 600)
    r = _run("resize", [src], {"size": "400"})
    with Image.open(r["outputs"][0]) as im:
        assert max(im.size) == 400
    r = _run("strip", [src])
    with Image.open(r["outputs"][0]) as im:
        assert 0x8825 not in im.getexif() and 0x010F not in im.getexif()
    r = _run("compress", [src], {"target": "60 KB"})
    assert r["ok"] and Path(r["outputs"][0]).stat().st_size <= 60 * 1024
    r = _run("resize", [src], {"size": "banana"})
    assert not r["ok"] and "size" in r["error"]


def test_sheets_and_zip(box):
    csv = box / "data.csv"
    csv.write_text("name,amount\nA,10\nB,20\n")
    r = _run("convert", [csv], {"format": "xlsx"})
    assert r["ok"]
    import openpyxl
    book = openpyxl.load_workbook(r["outputs"][0])
    assert book.active["B2"].value == 10                    # a number, not text
    r = _run("convert", [Path(r["outputs"][0])], {"format": "csv"})
    assert r["ok"] and "A,10" in Path(r["outputs"][0]).read_text(encoding="utf-8-sig")

    a, b = _pdf(box / "one.pdf", 1), _photo(box / "two.jpg")
    r = _run("zip", [a, b])
    archive = Path(r["outputs"][0])
    assert r["ok"] and archive.name == "Archive.zip"
    import zipfile
    assert sorted(zipfile.ZipFile(archive).namelist()) == ["one.pdf", "two.jpg"]
    unzip = box / "out"
    unzip.mkdir()
    moved = unzip / archive.name
    shutil.move(archive, moved)
    r = _run("unzip", [moved])
    assert r["ok"] and sorted(p.name for p in Path(r["outputs"][0]).iterdir()) == ["one.pdf", "two.jpg"]


@pytest.mark.skipif(not FFMPEG, reason="needs ffmpeg")
def test_video(box):
    clip = box / "clip.mov"
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30", "-f", "lavfi",
                    "-i", "sine=f=440", "-t", "4", "-c:v", "libx264", "-crf", "16", "-c:a", "aac", "-shortest",
                    str(clip)], check=True)
    for fmt in ("mp4", "gif", "mp3"):
        r = _run("convert", [clip], {"format": fmt})
        assert r["ok"] and Path(r["outputs"][0]).suffix == f".{fmt}", r
    r = _run("trim", [clip], {"range": "first 2s"})
    assert r["ok"] and Path(r["outputs"][0]).name == "clip (0s-2s).mov"
    r = _run("compress", [clip], {"level": "strong"})
    assert r["ok"] and Path(r["outputs"][0]).stat().st_size < clip.stat().st_size


@pytest.mark.skipif(not FFMPEG, reason="needs ffmpeg")
def test_stop_leaves_nothing(box):
    clip = box / "long.mov"
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30", "-t", "40",
                    "-c:v", "libx264", "-preset", "ultrafast", str(clip)], check=True)
    job = file_ops.run("convert", [clip], {"format": "gif"})
    time.sleep(1.0)
    job.cancel()
    result = job.wait(30)
    assert result and result.get("cancelled")
    assert sorted(p.name for p in box.iterdir()) == ["long.mov"]


def test_worker_runs_in_its_own_process(box, monkeypatch):
    """The heavy libraries load in the worker, never in Mint: the module path is the package's own."""
    assert file_ops._worker_module().endswith(".file_worker")
    assert file_ops._worker_module().rsplit(".", 1)[0] == file_ops.__name__.rsplit(".", 1)[0]
    src = _pdf(box / "x.pdf", 2)
    job = file_ops.run("pages", [src], {"pages": "1"})
    job.wait(60)
    assert job.proc is not None and job.proc.pid != os.getpid() and job.proc.returncode == 0
    assert job not in file_ops.running()


def test_missing_file_and_unknown_op(box):
    gone = box / "gone.pdf"
    r = file_ops.Job("pages", [gone], {"pages": "1"}).start().wait(30)
    assert not r["ok"] and "isn't there" in r["error"]
    src = _pdf(box / "x.pdf", 1)
    r = file_ops.Job("format_disk", [src], {}).start().wait(30)
    assert not r["ok"] and "isn't a file action" in r["error"]


# --- the Quick Action and its requests -----------------------------------------------------------------------

def test_quick_action(tmp_path, monkeypatch):
    target = tmp_path / "Services" / "Mint File Actions.workflow"
    monkeypatch.setattr(file_ops, "QUICK_ACTION", target)
    refreshed = []
    monkeypatch.setattr(file_ops, "_refresh_services", lambda: refreshed.append(1))
    assert not file_ops.quick_action_installed()
    assert file_ops.install_quick_action() and file_ops.quick_action_installed()
    info = plistlib.loads((target / "Contents" / "Info.plist").read_bytes())
    service = info["NSServices"][0]
    assert service["NSMenuItem"]["default"] == "Mint File Actions"
    assert service["NSRequiredContext"]["NSApplicationIdentifier"] == "com.apple.finder"
    doc = plistlib.loads((target / "Contents" / "document.wflow").read_bytes())
    meta = doc["workflowMetaData"]
    assert meta["workflowTypeIdentifier"] == "com.apple.Automator.servicesMenu"
    assert meta["serviceInputTypeIdentifier"] == "com.apple.Automator.fileSystemObject"
    script = doc["actions"][0]["action"]["ActionParameters"]["source"]
    assert file_ops.BUNDLE_ID in script and file_ops.NOTIFICATION in script and "file-requests" in script
    compiled = subprocess.run(["osacompile", "-o", str(tmp_path / "check.scpt"), "-e", script],
                              capture_output=True, text=True)
    assert compiled.returncode == 0, compiled.stderr
    assert file_ops.install_quick_action() and len(refreshed) == 1        # unchanged: not rewritten
    assert file_ops.remove_quick_action() and not target.exists()


def test_requests(tmp_path, monkeypatch):
    requests = tmp_path / "file-requests"
    requests.mkdir()
    monkeypatch.setattr(file_ops, "REQUESTS", requests)
    a = _pdf(tmp_path / "a.pdf", 1)
    (requests / "1.json").write_text(json.dumps([str(a), str(tmp_path / "gone.pdf")]))
    old = requests / "0.json"
    old.write_text(json.dumps([str(a)]))
    os.utime(old, (time.time() - 3600, time.time() - 3600))                # Mint was off an hour ago: dropped
    (requests / "2.json").write_text("not json")
    assert file_ops.take_requests() == [[a]]
    assert list(requests.iterdir()) == []


def test_tool_entry(tmp_path, monkeypatch):
    src = _pdf(tmp_path / "deck.pdf", 4)
    harness = __import__(file_ops.__name__.rsplit(".", 1)[0] + (".harness" if ".tools." in file_ops.__name__
                                                                else ".harness_tools"), fromlist=["_resolve"])
    assert "home folder" in file_ops._tool_entry({"path": str(src), "action": "zip"})   # Mint's own path guard
    monkeypatch.setattr(harness, "_resolve", lambda raw, must_exist=True: (Path(raw), ""))
    out = file_ops._tool_entry({"path": str(src), "action": "just give me 2 pages"})
    assert "Kept pages 1-2" in out and (tmp_path / "deck (pages 1-2).pdf").exists()
    shown = []
    monkeypatch.setattr(file_ops, "open_panel", lambda paths, text="": shown.append(paths))
    assert "Showing" in file_ops._tool_entry({"path": str(src), "show": True}) and shown == [[src]]
    monkeypatch.setattr(file_ops, "finder_selection", lambda: [])
    convert = __import__(file_ops.__name__.rsplit(".", 1)[0] + ".convert", fromlist=["_file"])
    monkeypatch.setattr(convert, "_file", lambda raw: (None, "Which file? Say its name, or select it in Finder first."))
    assert "Which file" in file_ops._tool_entry({"path": "this", "action": "zip"})


def test_declaration():
    decl = file_ops.declarations()[0]
    assert decl.name == "transform_file" and set(decl.parameters.properties) == {"path", "paths", "action", "show"}
    assert "transform_file" in file_ops.HANDLERS


# --- audit round 1 regressions ---------------------------------------------------------------------------------

def _rotated_photo(path: Path) -> Path:
    """A 400x200 picture whose EXIF says 'rotate 90° to show' (orientation 6), like an iPhone portrait shot."""
    from PIL import Image
    image = Image.new("RGB", (400, 200), (200, 30, 30))
    exif = Image.Exif()
    exif[0x0112] = 6
    exif[0x8825] = {1: "N", 2: (37.0, 46.0, 30.0)}
    image.save(path, quality=90, exif=exif)
    return path


def _shown_size(path: str) -> tuple[int, int]:
    from PIL import Image, ImageOps
    with Image.open(path) as im:
        return ImageOps.exif_transpose(im).size


def test_strip_keeps_orientation(box):
    src = _rotated_photo(box / "portrait.jpg")
    r = _run("strip", [src])
    assert r["ok"] and _shown_size(r["outputs"][0]) == (200, 400)
    from PIL import Image
    with Image.open(r["outputs"][0]) as im:
        assert 0x8825 not in im.getexif()                   # the location is still gone


def test_webp_keeps_orientation(box):
    src = _rotated_photo(box / "portrait.jpg")
    r = _run("convert", [src], {"format": "webp"})
    assert r["ok"] and _shown_size(r["outputs"][0]) == (200, 400)


def test_compound_times():
    assert file_ops.seconds("1h2m") == 3720
    assert file_ops.seconds("1m30s") == 90
    assert file_ops.seconds("2 min banana") is None
    assert file_ops.time_range("to 2:00") == (0.0, 120.0)


def test_zero_pages_says_why():
    with pytest.raises(ValueError):
        file_ops.page_list("first 0", 5)


def test_animated_gif_stays_animated(box):
    from PIL import Image
    frames = [Image.effect_noise((300, 300), 40 + i * 10).convert("RGB") for i in range(5)]
    src = box / "loop.gif"
    frames[0].save(src, save_all=True, append_images=frames[1:], duration=100, loop=0)
    r = _run("compress", [src], {"level": "strong"})
    if r["ok"]:
        out = Path(r["outputs"][0])
        assert out.suffix == ".gif"
        with Image.open(out) as im:
            assert getattr(im, "n_frames", 1) == 5
    else:
        assert "already" in r["error"]


def test_tables_reports_the_real_file(box, monkeypatch):
    """data_to_sheet may add a note after the path; the worker must report the file it really made."""
    worker = __import__(file_ops.__name__.rsplit(".", 1)[0] + ".file_worker", fromlist=["op_tables"])
    convert = __import__(file_ops.__name__.rsplit(".", 1)[0] + ".convert", fromlist=["data_to_sheet"])
    src = _pdf(box / "scores.pdf", 1)

    def fake(source, path, what, name, open_after, job, save_to, data=""):
        Path(save_to).write_bytes(b"xlsx")
        return f"Made a spreadsheet in 1 s: 3 rows. Saved: {save_to}. (Used scores.csv)"
    monkeypatch.setattr(convert, "data_to_sheet", fake)
    result = worker.op_tables([src], {})
    assert all(Path(p).is_file() for p in result["outputs"])


def test_batch_failure_keeps_what_was_saved(box):
    good = _pdf(box / "a.pdf", 3)
    short = _pdf(box / "b.pdf", 1)
    r = _run("pages", [good, short], {"pages": "1-2"})
    assert not r["ok"] and "b.pdf" in r["error"]
    assert [Path(p).name for p in r.get("outputs", [])] == ["a (pages 1-2).pdf"]


def test_zip_names_that_look_like_options(box):
    a = box / "-x weird.pdf"
    a.write_bytes(b"%PDF-1.4 x")
    b = _photo(box / "b.jpg")
    r = _run("zip", [a, b])
    import zipfile
    assert r["ok"] and sorted(zipfile.ZipFile(r["outputs"][0]).namelist()) == ["-x weird.pdf", "b.jpg"]


@pytest.mark.parametrize("text", ["give me pages 2-4 of a PDF", "last 2 pages as a PDF",
                                  "extract pages 2 to 4 from a pdf", "just give me a page, the first one"])
def test_page_sentences_with_articles(tmp_path, text):
    path = tmp_path / "a.pdf"
    path.write_bytes(b"x")
    hit = file_ops.parse(text, [path])
    assert hit is None or (hit[0] == "pages" and file_ops.page_list(hit[1]["pages"], 9))


@pytest.mark.parametrize("text,kind,want", [
    ("convert to small gif", "mov", ("convert", {"format": "gif"})),
    ("convert to pdf under 1 MB", "docx", ("convert", {"format": "pdf"})),
    ("make a pdf of this archive", "docx", ("convert", {"format": "pdf"}))])
def test_explicit_format_wins_and_fits(tmp_path, with_ffmpeg, text, kind, want):
    path = tmp_path / f"file.{kind}"
    path.write_bytes(b"x")
    hit = file_ops.parse(text, [path])
    assert hit == want or (hit is None and len(file_ops._families(text, [path])) > 1)   # two asks: model chains


def test_rules_never_pick_an_action_the_files_cant_take(tmp_path):
    doc = tmp_path / "notes.docx"
    doc.write_bytes(b"x")
    hit = file_ops.parse("compress it", [doc])               # a document can't be compressed (only zipped)
    assert hit is None or hit[0] in {op.id for op in file_ops.ops_for([doc])}


def test_normalize_survives_odd_model_values():
    for bad in ("inf", float("inf"), float("nan"), 1e999, "1e999"):
        assert file_ops.normalize("rotate", {"degrees": bad})["degrees"] in (90, 180, 270)
        assert "target" not in file_ops.normalize("compress", {"target": bad})


def test_new_files_drop_a_plan_in_flight(tmp_path):
    panel_module = __import__(file_ops.__name__.rsplit(".", 2)[0] + (".ui.file_panel" if ".tools." in
                                                                    file_ops.__name__ else ".file_panel"),
                              fromlist=["Panel"])
    panel = panel_module.Panel()
    a, b = tmp_path / "a.pdf", tmp_path / "b.png"
    for p in (a, b):
        p.write_bytes(b"x")
    panel.set_paths([a], redraw=False)
    panel.thinking, gen = True, panel.gen
    panel.set_paths([b], redraw=False)
    assert panel.gen != gen and not panel.thinking
    started = []
    panel._start = lambda op, params: started.append(op)
    panel._planned(gen, "pages", {"pages": "1"}, "")
    assert started == []


def test_stop_always_reads_as_stopped(tmp_path):
    job = file_ops.Job("pages", [tmp_path / "x.pdf"], {})
    job.cancelled = True
    job._finish_from({"ok": False, "error": "ffmpeg failed: Exiting normally, received signal 15"}, None)
    assert job.result.get("cancelled")


# --- audit round 2 regressions ---------------------------------------------------------------------------------

@pytest.mark.parametrize("text,want", [
    ("compress this 20 pages pdf", "compress"), ("make this 40 pages pdf smaller", "compress"),
    ("summarise these 5 pages", "summarize"), ("translate the 3 pages to hindi", "translate"),
    ("convert this 3 pages pdf to word", "convert"), ("rotate the 2 pages", "rotate"),
    ("split this into 2 pages", "split")])
def test_page_count_words_dont_hijack(tmp_path, text, want):
    path = tmp_path / "a.pdf"
    path.write_bytes(b"x")
    hit = file_ops.parse(text, [path])
    assert hit is None or hit[0] == want                    # None: the model decides (never "keep the first N")


@pytest.mark.parametrize("text", ["make these images smaller", "make these pictures smaller",
                                  "save these images under 1 MB"])
def test_images_word_isnt_a_format(tmp_path, text):
    a, b = tmp_path / "a.png", tmp_path / "b.jpg"
    for p in (a, b):
        p.write_bytes(b"x")
    assert file_ops.parse(text, [a, b])[0] == "compress"


def test_one_pdf_means_merge(tmp_path):
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    for p in (a, b):
        p.write_bytes(b"x")
    assert file_ops.parse("turn these into one PDF", [a, b]) == ("merge", {})


def test_resize_percent_word(tmp_path):
    a = tmp_path / "a.jpg"
    a.write_bytes(b"x")
    assert file_ops.parse("resize to 50 percent", [a]) == ("resize", {"size": "50%"})


def test_unzip_names_without_extension(box):
    import zipfile
    z = box / "one.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("Makefile", "all:\n")
    r = _run("unzip", [z])
    assert r["ok"] and Path(r["outputs"][0]).name == "Makefile"


def test_zip_says_when_a_file_was_left_out(box):
    ok = box / "ok.txt"
    ok.write_text("ok")
    locked = box / "locked.txt"
    locked.write_text("secret")
    locked.chmod(0)
    try:
        r = _run("zip", [ok, locked])
    finally:
        locked.chmod(0o644)
    assert not r["ok"] or "locked.txt" in r["message"]


def _transparent_gif(path: Path, loop: bool = True) -> Path:
    from PIL import Image
    frames = []
    for i in range(4):
        im = Image.effect_noise((200, 200), 40 + i * 10).convert("RGBA")
        for x in range(0, 60):
            for y in range(0, 60):
                im.putpixel((x, y), (0, 0, 0, 0))
        frames.append(im)
    extra = {"loop": 0} if loop else {}
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=100, disposal=2, **extra)
    return path


def test_gif_keeps_transparency_and_loop(box):
    from PIL import Image
    src = _transparent_gif(box / "once.gif", loop=False)
    r = _run("compress", [src], {"level": "strong"})
    if not r["ok"]:
        assert "already" in r["error"]
        return
    with Image.open(r["outputs"][0]) as im:
        assert "loop" not in im.info                         # played once before: still once
        assert im.convert("RGBA").getpixel((10, 10))[3] == 0


def test_gif_target_missed_is_said(box):
    src = _transparent_gif(box / "big.gif")
    r = _run("compress", [src], {"target": "2 KB"})
    assert not r["ok"] or "not under" in r["message"]


def test_transparent_webp_stays_transparent(box):
    from PIL import Image
    im = Image.effect_noise((400, 400), 60).convert("RGBA")
    for x in range(200):
        for y in range(400):
            im.putpixel((x, y), (0, 0, 0, 0))
    src = box / "cut.webp"
    im.save(src, "WEBP", lossless=True)
    r = _run("compress", [src], {"level": "medium"})
    assert not r["ok"] or Path(r["outputs"][0]).suffix in (".png", ".webp")


def test_sizes_with_commas_and_tiny_targets():
    assert file_ops.size_bytes("1,5 MB") in (None, int(1.5 * 1024 ** 2))
    assert file_ops.size_bytes("1,000 kb") in (None, 1000 * 1024)
    assert "target" not in file_ops.normalize("compress", {"target": "1.5"})


def test_text_names_what_had_no_text(box, monkeypatch):
    """In this process with the recogniser answering "nothing" (the real Vision cold-starts in 25-30 s, and a
    worker process would load it): the words of the refusal are what is checked."""
    worker = __import__(file_ops.__name__.rsplit(".", 1)[0] + ".file_worker", fromlist=["op_text"])
    convert = __import__(file_ops.__name__.rsplit(".", 1)[0] + ".convert", fromlist=["_recognise"])
    monkeypatch.setattr(convert, "_recognise", lambda image: [])
    blank = _pdf(box / "blank.pdf", 1)
    with pytest.raises(worker.Problem) as error:
        worker.op_text([blank], {})
    assert "blank.pdf" in str(error.value)


@pytest.mark.skipif(not os.environ.get("MINT_INTEGRATION"), reason="real Vision in a worker process: MINT_INTEGRATION=1")
def test_text_names_what_had_no_text_in_a_real_worker(box):
    r = _run("text", [_pdf(box / "blank.pdf", 1)])
    assert not r["ok"] and "blank.pdf" in r["error"]


def test_too_many_files_is_said(tmp_path):
    files = []
    for i in range(file_ops.MAX_FILES + 5):
        p = tmp_path / f"{i}.txt"
        p.write_text("x")
        files.append(p)
    kept, note = file_ops.clean_paths(files)
    assert len(kept) == file_ops.MAX_FILES and str(file_ops.MAX_FILES) in note


# --- audit round 3 regressions ---------------------------------------------------------------------------------

def _files(tmp_path, *names):
    out = []
    for n in names:
        p = tmp_path / n
        p.write_bytes(b"x")
        out.append(p)
    return out


@pytest.mark.parametrize("text,want", [("resize 100 images to 50%", "50%"), ("resize ten images to 50%", "50%"),
                                       ("scale it to 1,920", "1920")])
def test_resize_reads_the_size_not_a_count(tmp_path, text, want):
    assert file_ops.parse(text, _files(tmp_path, "a.jpg")) == ("resize", {"size": want})


@pytest.mark.parametrize("text,want", [("shrink this to 1 mb", 1024 ** 2), ("compress to 500kb", 500 * 1024)])
def test_size_without_under(tmp_path, text, want):
    assert file_ops.parse(text, _files(tmp_path, "a.pdf")) == ("compress", {"target": want})


def test_one_pdf_in_passing_isnt_merge(tmp_path):
    files = _files(tmp_path, "a.png", "b.png")
    assert file_ops.parse("make this one pdf smaller", files)[0] == "compress"
    assert file_ops.parse("put these into one pdf", files) == ("merge", {})


def test_pages_per_sheet_isnt_keep_pages(tmp_path):
    hit = file_ops.parse("2 pages per sheet", _files(tmp_path, "a.pdf"))
    assert hit is None or hit[0] != "pages"


def test_huge_int_target():
    assert "target" not in file_ops.normalize("compress", {"target": 10 ** 400})


def test_audio_target(box):
    import wave
    src = box / "tone.wav"
    with wave.open(str(src), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(44100)
        import math as m
        w.writeframes(b"".join(int(8000 * m.sin(i / 10)).to_bytes(2, "little", signed=True) for i in range(441000)))
    r = _run("compress", [src], {"target": "20 KB"})
    assert not r["ok"] or "not under" in r["message"] or Path(r["outputs"][0]).stat().st_size <= 20 * 1024


def test_already_under_the_target(box):
    src = _photo(box / "small.jpg", size=(200, 150))
    r = _run("compress", [src], {"target": "5 MB"})
    assert r["ok"] and "already under" in r["message"] and r["outputs"] == []
    assert sorted(p.name for p in box.iterdir()) == ["small.jpg"]


def test_zip_unicode_names_not_left_out(box):
    names = ["résumé.txt", "日本語.txt", "café.txt"]
    files = []
    for n in names:
        p = box / n
        p.write_text("x")
        files.append(p)
    r = _run("zip", files)
    assert r["ok"] and "left out" not in r["message"]


def test_single_zip_keeps_the_full_name(box):
    a = box / "a.b.pdf"
    a.write_bytes(b"x")
    folder = box / "Project 2.0"
    folder.mkdir()
    (folder / "x.txt").write_text("x")
    assert Path(_run("zip", [a])["outputs"][0]).name == "a.b.zip"
    assert Path(_run("zip", [folder])["outputs"][0]).name == "Project 2.0.zip"


def test_requests_ignore_odd_shapes(tmp_path, monkeypatch):
    requests = tmp_path / "file-requests"
    requests.mkdir()
    monkeypatch.setattr(file_ops, "REQUESTS", requests)
    (requests / "a.json").write_text(json.dumps({"paths": "/"}))
    (requests / "b.json").write_text(json.dumps([".", "relative/thing"]))
    assert file_ops.take_requests() == []


# --- peer audit regressions ------------------------------------------------------------------------------------

def test_publish_never_replaces_a_file_that_appears_late(tmp_path, monkeypatch):
    worker = __import__(file_ops.__name__.rsplit(".", 1)[0] + ".file_worker", fromlist=["publish"])
    tmp = tmp_path / "work.pdf"
    tmp.write_bytes(b"new")
    final = tmp_path / "out" / "report (pages 1-2).pdf"
    final.parent.mkdir()
    final.write_bytes(b"theirs")                            # appears after the name was picked
    real_exists = Path.exists
    monkeypatch.setattr(Path, "exists", lambda self: False if self == final else real_exists(self))
    placed = worker.publish(tmp, final)
    monkeypatch.undo()
    assert final.read_bytes() == b"theirs" and placed != final and placed.read_bytes() == b"new"


def test_old_job_result_doesnt_land_on_new_files(tmp_path):
    panel_module = __import__(file_ops.__name__.rsplit(".", 2)[0] + (".ui.file_panel" if ".tools." in
                                                                    file_ops.__name__ else ".file_panel"),
                              fromlist=["Panel"])
    panel = panel_module.Panel()
    a, b = tmp_path / "a.pdf", tmp_path / "b.png"
    for p in (a, b):
        p.write_bytes(b"x")
    panel.set_paths([a], redraw=False)
    job = file_ops.Job("pages", [a], {"pages": "1"})
    panel.job = job
    panel.set_paths([b], redraw=False)
    panel.window = object()                                 # "open", but nothing to draw on
    panel._draw = lambda: None
    notes = []
    panel_module._notify = lambda title, text: notes.append(text)
    panel._finished(job, {"ok": True, "outputs": [str(a)], "message": "Kept page 1."})
    assert panel.result is None and panel.job is None and notes


def test_publish_across_disks(tmp_path, monkeypatch):
    """Scratch and the target on different disks: copied in under a hidden name, then claimed; nothing replaced."""
    import errno
    worker = __import__(file_ops.__name__.rsplit(".", 1)[0] + ".file_worker", fromlist=["publish"])
    real_link = os.link
    scratch_dir = tmp_path / "scratch"
    scratch_dir.mkdir()

    def link(src, dst, **kw):
        if Path(src).parent == scratch_dir:
            raise OSError(errno.EXDEV, "cross-device link")
        return real_link(src, dst, **kw)
    monkeypatch.setattr(os, "link", link)
    out = tmp_path / "out"
    out.mkdir()
    (out / "a.pdf").write_bytes(b"theirs")
    tmp = scratch_dir / "x.pdf"
    tmp.write_bytes(b"new")
    placed = worker.publish(tmp, out / "a.pdf")
    assert placed.name == "a 2.pdf" and placed.read_bytes() == b"new" and (out / "a.pdf").read_bytes() == b"theirs"
    assert sorted(p.name for p in out.iterdir()) == ["a 2.pdf", "a.pdf"]          # no hidden copy left behind


# --- audit round 4 regressions ---------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["resize to under 500kb", "resize this under 1 MB", "width 800 and under 1 mb"])
def test_size_limit_isnt_a_pixel_resize(tmp_path, text):
    hit = file_ops.parse(text, _files(tmp_path, "a.jpg"))
    assert hit is None or hit[0] == "compress"


@pytest.mark.parametrize("text", ["5 pages 2 to 4", "give me 3 pages, 10 to 12", "give me 2 pages starting at 4",
                                  "keep the 2 pages in the middle"])
def test_page_count_shortcut_only_when_nothing_else(tmp_path, text):
    hit = file_ops.parse(text, _files(tmp_path, "a.pdf"))
    assert hit is None or hit[1].get("pages", "").split()[:1] != ["first"]


@pytest.mark.parametrize("text", ["combine these into a zip", "merge into a zip", "zip into one pdf",
                                  "combine and compress to 1 MB"])
def test_joining_respects_zip_and_size(tmp_path, text):
    hit = file_ops.parse(text, _files(tmp_path, "a.pdf", "b.pdf"))
    assert hit is None or hit[0] != "merge"


@pytest.mark.parametrize("text,want", [("give me pages 1,234", [0, 233]), ("keep pages 2,100", [1, 99])])
def test_page_lists_keep_their_commas(tmp_path, text, want):
    hit = file_ops.parse(text, _files(tmp_path, "a.pdf"))
    assert hit is None or file_ops.page_list(hit[1]["pages"], 300) == want


def test_mixed_batch_isnt_nothing_to_do(box):
    small = _photo(box / "small.jpg", size=(100, 80))
    tiny = _pdf(box / "tiny.pdf", 1)
    big = box / "big.png"
    from PIL import Image
    Image.effect_noise((1500, 1500), 60).convert("RGB").save(big)
    r = _run("compress", [small, big], {"target": "10 KB"})
    assert r["ok"] and r["outputs"]                       # the big one still made smaller (said if not under)
    r = _run("compress", [small, tiny], {"target": "1 KB"})
    assert "Nothing to do" not in (r.get("message") or "")


# --- audit round 5 regressions ---------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["remove 2 pages", "delete 3 pages", "drop 2 pages", "make this 5 pages shorter",
                                  "3 pages shorter", "cut 3 pages", "rotate page 3", "pages 3,4,5 rotate",
                                  "width 1200 height 800", "resize to 5 mb", "scale 2x", "resize to 5"])
def test_unsure_sentences_go_to_the_model(tmp_path, text):
    kind = "jpg" if any(w in text for w in ("width", "resize", "scale")) else "pdf"
    assert file_ops.parse(text, _files(tmp_path, f"a.{kind}")) is None


def test_more_wording_still_works(tmp_path):
    imgs = _files(tmp_path, "p.png", "q.jpg")
    assert file_ops.parse("make these a single pdf", imgs) == ("merge", {})
    one = _files(tmp_path, "r.jpg")
    assert file_ops.parse("resize to 1920 x 1080", one) == ("resize", {"size": "1920x1080"})
    assert file_ops.parse("resize to 800px", one) == ("resize", {"size": "800"})
    pdf = _files(tmp_path, "s.pdf")
    assert file_ops.parse("Okay, just give me 3 pages quickly", pdf) == ("pages", {"pages": "first 3"})


def test_claim_on_disks_without_hard_links(tmp_path, monkeypatch):
    import errno
    worker = __import__(file_ops.__name__.rsplit(".", 1)[0] + ".file_worker", fromlist=["publish"])
    monkeypatch.setattr(os, "link", lambda a, b, **kw: (_ for _ in ()).throw(OSError(errno.ENOTSUP, "no links")))
    (tmp_path / "a.pdf").write_bytes(b"theirs")
    src = tmp_path / "work" / "x.pdf"
    src.parent.mkdir()
    src.write_bytes(b"new")
    placed = worker.publish(src, tmp_path / "a.pdf")
    assert placed.name == "a 2.pdf" and placed.read_bytes() == b"new" and (tmp_path / "a.pdf").read_bytes() == b"theirs"


def test_folder_across_disks_leaves_no_empty_twin(tmp_path, monkeypatch):
    import errno
    worker = __import__(file_ops.__name__.rsplit(".", 1)[0] + ".file_worker", fromlist=["publish"])
    scratch_dir = tmp_path / "scratch"
    src = scratch_dir / "Result"
    src.mkdir(parents=True)
    (src / "a.txt").write_text("x")
    real_rename = os.rename

    def rename(a, b):
        if Path(a).parent == scratch_dir:
            raise OSError(errno.EXDEV, "cross-device")
        return real_rename(a, b)
    monkeypatch.setattr(os, "rename", rename)
    out = tmp_path / "out"
    out.mkdir()
    placed = worker.publish(src, out / "Result")
    assert placed == out / "Result" and (placed / "a.txt").exists()
    assert sorted(p.name for p in out.iterdir()) == ["Result"]


def test_stopped_still_says_what_was_saved(tmp_path):
    job = file_ops.Job("pages", [tmp_path / "x.pdf"], {})
    job.cancelled = True
    job._finish_from({"ok": False, "error": "stopped (1 file was saved before that)", "outputs": ["/x/a.pdf"]}, None)
    assert job.result["cancelled"] and "1 file was saved" in file_ops.result_text(job.result)


# --- audit round 6 regressions: page words on rotate, two actions in one sentence (chains) ------------------------

@pytest.mark.parametrize("text", ["rotate the first page", "rotate last page", "rotate the last 2 pages", "rotate 3 pages",
                                  "rotate odd pages", "rotate first page left"])
def test_rotate_some_pages_goes_to_the_model(tmp_path, text):
    assert file_ops.parse(text, _files(tmp_path, "a.pdf")) is None


@pytest.mark.parametrize("text,kind", [("keep pages 1-3 remove page 2", "pdf"), ("first 3 pages and rotate", "pdf"),
                                       ("trim first 30 seconds and mute", "mov"), ("resize to 50% and rotate", "jpg"),
                                       ("pages 1-3 to word", "pdf"), ("first 3 pages to word", "pdf"),
                                       ("extract pages 1 to 3 as images", "pdf"), ("first 3 pages under 1 mb", "pdf")])
def test_two_actions_go_to_the_model(tmp_path, text, kind):
    assert file_ops.parse(text, _files(tmp_path, f"a.{kind}")) is None


def test_one_pdf_each_isnt_merge(tmp_path):
    hit = file_ops.parse("one pdf each", _files(tmp_path, "a.png", "b.png"))
    assert hit is None or hit[0] != "merge"


def test_model_plans_a_chain(tmp_path, monkeypatch):
    path = _pdf(tmp_path / "deck.pdf", 5)
    from importlib import import_module
    llm = import_module(file_ops.__name__.rsplit(".", 2)[0] + (".core.llm" if ".tools." in file_ops.__name__
                                                              else ".llm"))
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {"steps": [{"op": "pages", "params": {"pages": "1-3"}},
                                                                    {"op": "compress", "params": {"level": "medium"}}]})
    op, params, why = file_ops.plan("first 3 pages under 1 mb", [path])
    assert op == "chain" and [s["op"] for s in params["steps"]] == ["pages", "compress"] and not why
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {"steps": [{"op": "pages", "params": {"pages": "1"}},
                                                                    {"op": "format_disk", "params": {}}]})
    assert file_ops.plan("x y z", [path])[0] == ""                          # every step must be a real action


def test_chain_runs_in_order_and_only_the_end_is_saved(box):
    src = _pdf(box / "deck.pdf", 5)
    r = _run("chain", [src], {"steps": [{"op": "pages", "params": {"pages": "1-3"}},
                                        {"op": "rotate", "params": {"degrees": 90}}]})
    assert r["ok"], r
    out = Path(r["outputs"][0])
    assert out.parent == box and _pages(out) == 3
    assert sorted(p.name for p in box.iterdir()) == ["deck (pages 1-3) (rotated).pdf", "deck.pdf"]


def test_chain_failure_keeps_nothing_half_done(box):
    src = _pdf(box / "deck.pdf", 2)
    r = _run("chain", [src], {"steps": [{"op": "pages", "params": {"pages": "1"}},
                                        {"op": "pages", "params": {"pages": "5"}}]})
    assert not r["ok"] and sorted(p.name for p in box.iterdir()) == ["deck.pdf"]


def test_stopped_with_outputs_says_so():
    text = file_ops.result_text({"ok": False, "cancelled": True, "error": "stopped", "outputs": ["/a", "/b"]})
    assert "2 files" in text


def test_claim_unlink_failure_doesnt_spray_copies(tmp_path, monkeypatch):
    import errno
    worker = __import__(file_ops.__name__.rsplit(".", 1)[0] + ".file_worker", fromlist=["publish"])
    src = tmp_path / "work" / "y.pdf"
    src.parent.mkdir()
    src.write_bytes(b"new")
    real_unlink = os.unlink
    monkeypatch.setattr(os, "unlink", lambda p, *a, **k: (_ for _ in ()).throw(OSError(errno.EPERM, "no"))
                        if Path(p) == src else real_unlink(p, *a, **k))
    out = tmp_path / "out"
    out.mkdir()
    placed = worker.publish(src, out / "y.pdf")
    assert placed == out / "y.pdf" and sorted(p.name for p in out.iterdir()) == ["y.pdf"]


def test_rotate_words_from_a_model():
    assert file_ops.normalize("rotate", {"degrees": "left"})["degrees"] == 270
    assert file_ops.normalize("rotate", {"degrees": "anticlockwise"})["degrees"] == 270
    assert file_ops.normalize("rotate", {"degrees": "upside down"})["degrees"] == 180


def _docx(path: Path) -> Path:
    html = path.with_suffix(".html")
    html.write_text("<h1>Report</h1><p>Revenue grew 12% in Q3. Costs fell.</p><p>Next: hire a designer.</p>")
    subprocess.run(["textutil", "-convert", "docx", str(html), "-output", str(path)], check=True)
    html.unlink()
    return path


def test_chain_ending_in_a_document_conversion_lands_next_to_the_original(box):
    src = _docx(box / "report.docx")
    r = _run("chain", [src], {"steps": [{"op": "convert", "params": {"format": "md"}},
                                        {"op": "convert", "params": {"format": "txt"}}]})
    assert r["ok"], r
    assert sorted(p.name for p in box.iterdir()) == ["report.docx", "report.txt"]
    assert "Revenue" in (box / "report.txt").read_text()


def test_chain_starting_with_a_document_conversion_leaves_nothing_in_between(box):
    src = _docx(box / "report.docx")
    r = _run("chain", [src], {"steps": [{"op": "convert", "params": {"format": "md"}},
                                        {"op": "zip", "params": {}}]})
    assert r["ok"], r
    assert sorted(p.name for p in box.iterdir()) == ["report.docx", "report.zip"]


# --- audit round 7 regressions ---------------------------------------------------------------------------------

def test_chain_of_several_files_ending_in_zip(box):
    a, b = _pdf(box / "a.pdf", 3), _pdf(box / "b.pdf", 3)
    r = _run("chain", [a, b], {"steps": [{"op": "pages", "params": {"pages": "1-2"}}, {"op": "zip", "params": {}}]})
    assert r["ok"], r
    assert Path(r["outputs"][0]).parent == box
    assert sorted(p.name for p in box.iterdir()) == ["Archive.zip", "a.pdf", "b.pdf"]


def test_tables_are_written_in_scratch_then_placed(box, monkeypatch):
    worker = __import__(file_ops.__name__.rsplit(".", 1)[0] + ".file_worker", fromlist=["op_tables"])
    convert = __import__(file_ops.__name__.rsplit(".", 1)[0] + ".convert", fromlist=["data_to_sheet"])
    src = _pdf(box / "scores.pdf", 1)
    seen = []

    def fake(source, path, what, name, open_after, job, save_to, data=""):
        seen.append(Path(save_to).parent)
        Path(save_to).write_bytes(b"xlsx")
        return f"Made a spreadsheet. Saved: {save_to}."
    monkeypatch.setattr(convert, "data_to_sheet", fake)
    worker.PUBLISHED.clear()
    result = worker.op_tables([src], {})
    assert seen[0] != box                                    # never written straight next to the original
    assert [Path(p).name for p in result["outputs"]] == ["scores (tables).xlsx"]
    assert worker.PUBLISHED == [box / "scores (tables).xlsx"]


def test_merge_after_split_says_why(box):
    src = _pdf(box / "d.pdf", 3)
    r = _run("chain", [src], {"steps": [{"op": "split", "params": {}}, {"op": "merge", "params": {}}]})
    assert not r["ok"] and "PDF" in r["error"] and sorted(p.name for p in box.iterdir()) == ["d.pdf"]


# --- audit round 8 regressions ---------------------------------------------------------------------------------

def test_unzipped_symlink_never_links_its_target(box):
    secret = box / "private.txt"
    secret.write_text("mine")
    staging = box / "staging"
    staging.mkdir()
    (staging / "report.txt").symlink_to(secret)
    archive = box / "bundle.zip"
    subprocess.run(["zip", "-q", "-y", str(archive), "report.txt"], cwd=staging, check=True)
    out = box / "out"
    out.mkdir()
    shutil.move(str(archive), out / "bundle.zip")
    _run("unzip", [out / "bundle.zip"])
    assert secret.stat().st_nlink == 1                       # no second name for the user's own file


def test_chain_over_two_folders_keeps_each_result_home(tmp_path):
    x, y = tmp_path / "x", tmp_path / "y"
    x.mkdir()
    y.mkdir()
    a, b = _pdf(x / "a.pdf", 3), _pdf(y / "b.pdf", 3)
    r = _run("chain", [a, b], {"steps": [{"op": "pages", "params": {"pages": "1-2"}},
                                         {"op": "rotate", "params": {"degrees": 90}}]})
    assert r["ok"], r
    assert sorted(p.name for p in x.iterdir()) == ["a (pages 1-2) (rotated).pdf", "a.pdf"]
    assert sorted(p.name for p in y.iterdir()) == ["b (pages 1-2) (rotated).pdf", "b.pdf"]


def test_translated_label_with_brackets(box, monkeypatch):
    worker = __import__(file_ops.__name__.rsplit(".", 1)[0] + ".file_worker", fromlist=["_convert_doc"])
    convert = __import__(file_ops.__name__.rsplit(".", 1)[0] + ".convert", fromlist=["convert_document"])
    src = box / "a.txt"
    src.write_text("hello")

    def fake(path, language, fmt, open_after, job):
        out = Path(str(path)).with_name(f"a ({language}).{fmt}")
        out.write_text("x")
        return f"Converted. Saved: {out}."
    monkeypatch.setattr(convert, "convert_document", fake)
    placed = worker._convert_doc(src, "docx", "Chinese (Traditional)")
    assert placed.name == "a (Chinese (Traditional)).docx"


def test_chain_error_doesnt_name_scratch_files(box):
    src = _pdf(box / "a.pdf", 2)
    r = _run("chain", [src], {"steps": [{"op": "pages", "params": {"pages": "1"}},
                                        {"op": "compress", "params": {"level": "medium"}}]})
    assert not r["ok"] and "(page 1)" not in r["error"]


def test_worker_scratch_is_writable_for_convert(tmp_path):
    worker = __import__(file_ops.__name__.rsplit(".", 1)[0] + ".file_worker", fromlist=["WORK"])
    assert str(worker.WORK).startswith(("/tmp", "/private/tmp"))   # Mint's own write guard allows it


# --- peer audit: ffmpeg/avconvert pipes and stalls -------------------------------------------------------------

def _fake_tool(tmp_path: Path, body: str) -> Path:
    tool = tmp_path / "fake-ffmpeg"
    tool.write_text("#!/bin/sh\n" + body)
    tool.chmod(0o755)
    return tool


def _in_time(fn, seconds: float):
    import threading
    box_ = {}

    def run():
        try:
            box_["value"] = fn()
        except BaseException as error:                        # noqa: BLE001 - reported to the test
            box_["error"] = error
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(seconds)
    assert not t.is_alive(), "hung"
    return box_


def test_ffmpeg_flooding_stderr_doesnt_hang(tmp_path, monkeypatch):
    worker = __import__(file_ops.__name__.rsplit(".", 1)[0] + ".file_worker", fromlist=["_ffmpeg"])
    fake = _fake_tool(tmp_path, 'i=0; while [ $i -lt 4000 ]; do echo "corrupt frame $i xxxxxxxxxxxxxxxxxxxxxxxxxxxx" >&2;'
                                ' i=$((i+1)); done; exit 1\n')
    monkeypatch.setattr(file_ops, "_found", {"ffmpeg": str(fake), "ffprobe": None})
    src = tmp_path / "bad.mov"
    src.write_bytes(b"x")
    got = _in_time(lambda: worker._ffmpeg(["-i", str(src), str(tmp_path / "o.mp4")], src, "converting", 10), 20)
    assert isinstance(got.get("error"), worker.Problem) and "corrupt frame 3999" in str(got["error"])


def test_ffmpeg_that_stops_answering_is_stopped(tmp_path, monkeypatch):
    worker = __import__(file_ops.__name__.rsplit(".", 1)[0] + ".file_worker", fromlist=["_ffmpeg"])
    fake = _fake_tool(tmp_path, "sleep 600\n")
    monkeypatch.setattr(file_ops, "_found", {"ffmpeg": str(fake), "ffprobe": None})
    monkeypatch.setattr(worker, "STALL", 1.5)
    src = tmp_path / "a.mov"
    src.write_bytes(b"x")
    got = _in_time(lambda: worker._ffmpeg(["-i", str(src), str(tmp_path / "o.mp4")], src, "converting", 10), 20)
    assert isinstance(got.get("error"), worker.Problem) and "stopped" in str(got["error"]).lower()


def test_avconvert_that_stops_answering_is_stopped(tmp_path, monkeypatch):
    worker = __import__(file_ops.__name__.rsplit(".", 1)[0] + ".file_worker", fromlist=["_avconvert"])
    fake = _fake_tool(tmp_path, "sleep 600\n")
    monkeypatch.setattr(worker, "AVCONVERT", str(fake))
    monkeypatch.setattr(worker, "STALL", 1.5)
    src = tmp_path / "a.mov"
    src.write_bytes(b"x")
    got = _in_time(lambda: worker._avconvert(src, "Preset1280x720", tmp_path / "o.mp4"), 20)
    assert isinstance(got.get("error"), worker.Problem)


# --- audit round 9 regressions ---------------------------------------------------------------------------------

def test_cross_disk_copy_keeps_links_as_links(tmp_path, monkeypatch):
    import errno
    worker = __import__(file_ops.__name__.rsplit(".", 1)[0] + ".file_worker", fromlist=["publish"])
    secret = tmp_path / "secret.txt"
    secret.write_text("mine")
    scratch_dir = tmp_path / "scratch"
    src = scratch_dir / "Result"
    src.mkdir(parents=True)
    (src / "link.txt").symlink_to(secret)
    real_rename = os.rename
    monkeypatch.setattr(os, "rename", lambda a, b: (_ for _ in ()).throw(OSError(errno.EXDEV, "x"))
                        if Path(a).parent == scratch_dir else real_rename(a, b))
    out = tmp_path / "out"
    out.mkdir()
    placed = worker.publish(src, out / "Result")
    assert (placed / "link.txt").is_symlink()


def test_unzip_drops_links_that_point_outside(box):
    staging = box / "staging"
    (staging / "inner").mkdir(parents=True)
    (staging / "inner" / "real.txt").write_text("ok")
    (staging / "inner" / "inside.txt").symlink_to("real.txt")
    (staging / "inner" / "hosts.txt").symlink_to("/etc/hosts")
    archive = box / "l.zip"
    subprocess.run(["zip", "-q", "-r", "-y", str(archive), "inner"], cwd=staging, check=True)
    shutil.rmtree(staging)
    r = _run("unzip", [archive])
    folder = Path(r["outputs"][0])
    assert r["ok"] and (folder / "real.txt").exists() and (folder / "inside.txt").is_symlink()
    assert not (folder / "hosts.txt").exists() and not (folder / "hosts.txt").is_symlink()
    assert "1 link" in r["message"]


def test_chain_over_two_folders_message(tmp_path):
    x, y = tmp_path / "x", tmp_path / "y"
    x.mkdir()
    y.mkdir()
    r = _run("chain", [_pdf(x / "a.pdf", 2), _pdf(y / "b.pdf", 2)],
             {"steps": [{"op": "pages", "params": {"pages": "1"}}, {"op": "rotate", "params": {"degrees": 90}}]})
    assert r["ok"] and "next to each original" in r["message"]


def test_names_for_a_folder_with_a_dot():
    worker = __import__(file_ops.__name__.rsplit(".", 1)[0] + ".file_worker", fromlist=["_names"])
    names = worker._names(Path("/tmp/nowhere/Project v1.2"), is_dir=True)
    next(names)
    assert next(names).name == "Project v1.2 2"


def test_a_file_can_be_renamed_to_another_case(tmp_path, monkeypatch):
    from mint.tools import harness
    monkeypatch.setattr(harness, "_blocked", lambda path, write=False: "")
    folder = tmp_path / "work"
    folder.mkdir()
    (folder / "notes.txt").write_text("x")
    said = harness.file_action({"action": "rename", "path": str(folder / "notes.txt"), "to": "Notes.txt"})
    assert said.startswith("Renamed"), said
    assert [p.name for p in folder.iterdir()] == ["Notes.txt"]


def test_two_backups_in_one_second_are_both_kept(tmp_path, monkeypatch):
    from mint.tools import harness
    monkeypatch.setattr(harness, "_blocked", lambda path, write=False: "")
    monkeypatch.setattr(harness, "BACKUPS", tmp_path / "backups")
    monkeypatch.setattr(harness, "_would_lose", lambda *a: "")
    monkeypatch.setattr(harness, "_remember_made", lambda p: None)
    from mint.tools import undo
    monkeypatch.setattr(undo, "record", lambda *a, **k: None)
    for folder, words in (("a", "first"), ("b", "second")):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "config.txt").write_text(words)
        harness.write_file({"path": str(tmp_path / folder / "config.txt"), "content": "new", "mode": "overwrite"})
    assert sorted(p.read_text() for p in (tmp_path / "backups").iterdir()) == ["first", "second"]
