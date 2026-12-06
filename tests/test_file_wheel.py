# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The file wheel: which wedges each kind of selection gets (file_ops.wheel_ops), the user's own wheel (prefs),
the kinds and AI switches, the combined "Copy all text", the order sheet's order, the wheel's keys, the editor's
model operations, and that the wheel, the order sheet, the editor and the panel build offscreen in light and dark."""
import json
from pathlib import Path

import pytest

try:
    from mint.tools import file_ops, file_worker
    from mint.core import prefs
except ImportError:                       # the private layout
    from mint import file_ops, file_worker, prefs


@pytest.fixture(autouse=True)
def _tools(monkeypatch, tmp_path):
    """Every optional tool "installed", and the settings file private to the test."""
    monkeypatch.setattr(file_ops, "_found", {"ffmpeg": "/x/ffmpeg", "ffprobe": "/x/ffprobe", "gs": "/x/gs",
                                            "soffice": "/x/soffice", "avconvert": "/usr/bin/avconvert"})
    monkeypatch.setattr(prefs, "PATH", tmp_path / "settings.json")
    monkeypatch.setattr(prefs, "_values", {})
    monkeypatch.setattr(prefs, "_mtime", None)


def _files(box: Path, *names: str) -> list[Path]:
    out = []
    for n in names:
        p = box / n
        if n.endswith("/"):
            p.mkdir(exist_ok=True)
        else:
            p.write_bytes(b"x")
        out.append(p)
    return out


def _keys(paths, settings=None) -> list[str]:
    return [w.key for w in file_ops.wheel_ops(paths, settings or {})]


# --- the wedge table ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("names,want", [
    (["a.pdf"], ["convert:docx", "text", "compress:medium", "split", "summarize", "zip"]),
    (["a.pdf", "b.pdf"], ["merge", "text", "compress:medium", "zip"]),
    (["a.png"], ["compress:target", "convert:jpg", "remove_background", "text", "zip"]),
    (["a.jpg"], ["compress:target", "convert:png", "remove_background", "text", "zip"]),     # already a JPG: PNG
    (["a.png", "b.png"], ["merge", "compress:medium", "convert:jpg", "zip"]),
    (["a.mov"], ["compress:medium", "convert:mp4", "mute", "zip"]),
    (["a.mp4"], ["compress:medium", "convert:gif", "mute", "zip"]),                          # already MP4: GIF
    (["a.wav"], ["convert:mp3", "compress:medium", "zip"]),
    (["a.mp3"], ["convert:m4a", "compress:medium", "zip"]),                                  # already MP3: M4A
    (["a.docx"], ["convert:pdf", "summarize", "zip"]),
    (["a.zip"], ["unzip"]),
    (["Folder/"], ["zip"]),
    (["a.pdf", "b.png"], ["zip"]),                                                           # mixed
    (["a.bin"], ["zip"]),
])
def test_wedges_by_selection(tmp_path, names, want):
    assert _keys(_files(tmp_path, *names)) == want


def test_labels_for_the_two_merge_wedges_and_the_ask(tmp_path):
    pdfs = {w.key: w for w in file_ops.wheel_ops(_files(tmp_path, "a.pdf", "b.pdf"), {})}
    assert pdfs["merge"].label == "Merge…" and pdfs["text"].full == "Copy all text"
    images = {w.key: w for w in file_ops.wheel_ops(_files(tmp_path, "a.png", "b.png"), {})}
    assert images["merge"].label == "Make one PDF…"
    one = {w.key: w for w in file_ops.wheel_ops(_files(tmp_path, "c.png"), {})}
    assert one["compress:target"].ask and one["compress:target"].ask_key == "target"
    assert one["compress:target"].label == "Under a size…"


def test_no_selection_offers_choose_files():
    items = file_ops.wheel_ops([], {})
    assert [w.key for w in items] == ["choose"] and items[0].label == "Choose files…"


def test_a_wedge_runs_an_action_the_panel_would_run(tmp_path):
    pdf = _files(tmp_path, "a.pdf")
    by = {w.key: w for w in file_ops.wheel_ops(pdf, {})}
    assert (by["convert:docx"].op, by["convert:docx"].params) == ("convert", {"format": "docx"})
    assert (by["compress:medium"].op, by["compress:medium"].params) == ("compress", {"level": "medium"})
    assert by["split"].op == "split" and by["zip"].op == "zip"
    assert by["summarize"].ai and not by["text"].ai


def test_missing_tools_skip_wedges(tmp_path, monkeypatch):
    monkeypatch.setattr(file_ops, "_found", {"ffmpeg": None, "ffprobe": None, "gs": None, "soffice": None,
                                            "avconvert": "/usr/bin/avconvert"})
    assert _keys(_files(tmp_path, "a.mp4")) == ["compress:medium", "zip"]          # no gif, no mute without ffmpeg
    assert "convert:pdf" not in _keys(_files(tmp_path, "s.xlsx"))                    # sheet to PDF needs LibreOffice


# --- the user's own wheel ----------------------------------------------------------------------------------------

def test_the_selection_key():
    f = file_ops.selection_key
    assert [f([Path(n)]) for n in ("a.pdf", "a.png", "a.mp4", "a.mp3", "a.docx", "a.xlsx", "a.pptx", "a.zip")] == [
        "pdf", "image", "video", "audio", "document", "document", "document", "archive"]
    assert f([Path("a.pdf"), Path("b.pdf")]) == "pdf+" and f([Path("a.png"), Path("b.jpg")]) == "image+"
    assert f([Path("a.pdf"), Path("b.png")]) == "mixed" and f([Path("/tmp")]) == "mixed"


def test_the_users_wheel_replaces_the_default_and_unknown_keys_are_skipped(tmp_path):
    pdf = _files(tmp_path, "a.pdf")
    mine = {"file_wheel": {"pdf": ["zip", "nonsense", "rotate", "zip", "unzip", "tables"]}}
    assert _keys(pdf, mine) == ["zip", "rotate", "tables"]            # dupes, unknown and unfit ones (unzip) dropped
    other = _files(tmp_path, "a.png")
    assert _keys(other, mine)[0] == "compress:target"                   # another type keeps its default


def test_a_wheel_with_nothing_usable_falls_back_to_the_default(tmp_path):
    assert _keys(_files(tmp_path, "a.pdf"), {"file_wheel": {"pdf": ["unzip", "x"]}})[0] == "convert:docx"
    assert _keys(_files(tmp_path, "b.pdf"), {"file_wheel": {"pdf": "not a list"}})[0] == "convert:docx"


@pytest.mark.parametrize("slots,count", [(4, 4), (3, 4), (6, 6), (8, 8), (99, 8), ("x", 6), (None, 6)])
def test_slots_cap_the_wheel(tmp_path, slots, count):
    mine = {"file_wheel": {"pdf": ["convert:docx", "convert:md", "convert:txt", "convert:html", "text", "split",
                                   "rotate", "zip", "summarize", "tables"]}, "file_wheel_slots": slots}
    assert len(file_ops.wheel_ops(_files(tmp_path, "a.pdf"), mine)) == count


def test_a_disabled_kind_blocks_the_wheel(tmp_path):
    off = {"file_actions_kinds": ["image"]}
    pdf = _files(tmp_path, "a.pdf")
    assert file_ops.wheel_blocked(pdf, off) and file_ops.wheel_ops(pdf, off) == []
    assert not file_ops.wheel_blocked(_files(tmp_path, "a.png"), off)
    assert file_ops.wheel_blocked(_files(tmp_path, "b.png", "c.pdf"), off)         # one disabled kind is enough
    assert not file_ops.wheel_blocked([], off)


def test_ai_off_hides_the_ai_wedges_and_buttons(tmp_path):
    pdf = _files(tmp_path, "a.pdf")
    off = {"file_actions_ai": False}
    assert "summarize" not in _keys(pdf, off) and "summarize" in _keys(pdf)
    assert not any(op.ai for op in file_ops.ops_for(pdf, off))
    assert any(op.ai for op in file_ops.ops_for(pdf, {}))


def test_the_default_wheels_fit_the_default_slots():
    assert all(1 <= len(v) <= 6 for v in file_ops.WHEEL_DEFAULTS.values())
    assert set(file_ops.WHEEL_DEFAULTS) == set(file_ops.SELECTIONS)


# --- prefs -------------------------------------------------------------------------------------------------------

def test_prefs_defaults_and_merge_for_upgraders(tmp_path):
    assert prefs.get("file_actions_on") is True and prefs.get("file_actions_ai") is True
    assert prefs.get("file_wheel") == {} and prefs.get("file_wheel_slots") == 6
    assert set(prefs.get("file_actions_kinds")) >= {"pdf", "image", "video", "audio", "document", "sheet", "slides",
                                                    "archive", "folder", "other"}
    assert prefs.get("shortcuts")["files_all"] == "ctrl+option+shift+f"
    assert prefs.get("shortcuts")["files"] == "ctrl+option+f"
    # a settings file from before: it has shortcuts without files_all
    (tmp_path / "settings.json").write_text(json.dumps({"shortcuts": {"files": "ctrl+option+g"}}))
    prefs._values.clear()
    prefs._mtime = None
    assert prefs.get("shortcuts")["files"] == "ctrl+option+g"
    assert prefs.get("shortcuts")["files_all"] == "ctrl+option+shift+f"
    assert prefs.get("file_wheel_slots") == 6


def test_settings_come_from_prefs(tmp_path):
    prefs.set("file_wheel", {"pdf": ["zip"]})
    prefs.set("file_wheel_slots", 4)
    prefs.set("file_actions_ai", False)
    s = file_ops.settings()
    assert s["file_wheel"] == {"pdf": ["zip"]} and s["file_wheel_slots"] == 4 and s["file_actions_ai"] is False
    assert _keys(_files(tmp_path, "a.pdf"), s) == ["zip"] or _keys(_files(tmp_path, "a.pdf")) == ["zip"]


# --- the hotkeys -------------------------------------------------------------------------------------------------

def test_hotkey_opens_the_wheel_not_the_panel(monkeypatch, tmp_path):
    shown = []
    pdf = _files(tmp_path, "a.pdf")
    monkeypatch.setattr(file_ops, "finder_selection", lambda: pdf)
    monkeypatch.setattr(file_ops, "open_wheel", lambda paths, point=None: shown.append(("wheel", paths)))
    monkeypatch.setattr(file_ops, "open_panel", lambda paths=None, text="": shown.append(("panel", paths)))
    for fn in (file_ops.hotkey, file_ops.hotkey_all):
        fn()
    import time
    end = time.time() + 5
    while len(shown) < 2 and time.time() < end:
        time.sleep(0.02)
    assert sorted(k for k, _ in shown) == ["panel", "wheel"]
    assert dict(shown)["wheel"] == pdf


def test_off_means_the_hotkeys_do_nothing(monkeypatch, tmp_path):
    prefs.set("file_actions_on", False)
    assert file_ops.enabled() is False
    shown = []
    monkeypatch.setattr(file_ops, "_off_notice", lambda: None)
    monkeypatch.setattr(file_ops, "finder_selection", lambda: shown.append("read") or [])
    monkeypatch.setattr(file_ops, "open_wheel", lambda *a, **k: shown.append("wheel"))
    monkeypatch.setattr(file_ops, "open_panel", lambda *a, **k: shown.append("panel"))
    file_ops.hotkey()
    file_ops.hotkey_all()
    import time
    time.sleep(0.3)
    assert shown == []


# --- copy all text -----------------------------------------------------------------------------------------------

def _convert():
    import importlib
    return importlib.import_module(file_ops.__name__.rsplit(".", 1)[0] + ".convert")


def test_copy_all_text_joins_files_in_order_with_name_lines(tmp_path, monkeypatch):
    names = ["b.txt", "a.txt", "c.txt"]
    for n in names:
        (tmp_path / n).write_text(f"words of {n}")
    copied = []
    monkeypatch.setattr(_convert(), "_copy", lambda text: copied.append(text))
    result = file_worker.op_text([tmp_path / n for n in names], {})
    assert result["ok"]
    combined = tmp_path / "Combined text.txt"
    text = combined.read_text()
    assert text.index("── b.txt ──") < text.index("── a.txt ──") < text.index("── c.txt ──")
    assert "words of b.txt" in text and "Copied text from 3 files" in result["message"]
    assert result["outputs"] == [str(combined)] and not (tmp_path / "b (text).txt").exists()
    assert copied and copied[0].strip() == text.strip()


def test_copy_all_text_names_the_files_without_text(tmp_path, monkeypatch):
    (tmp_path / "a.txt").write_text("hello there")
    (tmp_path / "b.txt").write_text("   ")
    monkeypatch.setattr(_convert(), "_copy", lambda text: None)
    result = file_worker.op_text([tmp_path / "a.txt", tmp_path / "b.txt"], {})
    assert "Copied text from 1 file" in result["message"] and "b.txt" in result["message"]
    assert "── b.txt ──" not in Path(result["outputs"][0]).read_text()


def test_one_file_still_gets_its_own_text_file(tmp_path, monkeypatch):
    (tmp_path / "a.txt").write_text("hello there")
    monkeypatch.setattr(_convert(), "_copy", lambda text: None)
    result = file_worker.op_text([tmp_path / "a.txt"], {})
    assert Path(result["outputs"][0]).name == "a (text).txt"


# --- ordered merge, the order sheet, keys, the editor, building offscreen -----------------------------------------------

def _ui(name):
    import importlib
    base = file_ops.__name__.rsplit(".", 1)[0]
    base = base.replace(".tools", ".ui") if ".tools" in base else base
    for prefix in (base, base.replace(".ui", ".tools")):
        try:
            return importlib.import_module(f"{prefix}.{name}")
        except ImportError:
            continue
    raise ImportError(name)


def _pdf_sized(path: Path, width: int) -> Path:
    import Quartz
    from Foundation import NSURL
    ctx = Quartz.CGPDFContextCreateWithURL(NSURL.fileURLWithPath_(str(path)), ((0, 0), (width, 400)), None)
    Quartz.CGContextBeginPage(ctx, ((0, 0), (width, 400)))
    Quartz.CGContextEndPage(ctx)
    Quartz.CGPDFContextClose(ctx)
    return path


def _first_width(path: Path) -> float:
    import Quartz
    from Foundation import NSURL
    doc = Quartz.PDFDocument.alloc().initWithURL_(NSURL.fileURLWithPath_(str(path)))
    return doc.pageAtIndex_(0).boundsForBox_(Quartz.kPDFDisplayBoxMediaBox).size.width


def test_merge_keeps_the_order_it_is_given(tmp_path):
    a, b = _pdf_sized(tmp_path / "a.pdf", 300), _pdf_sized(tmp_path / "b.pdf", 500)
    kept = file_ops.run("merge", [b, a], {"ordered": True}).wait(60)
    assert kept["ok"] and _first_width(Path(kept["outputs"][0])) == 500
    sorted_ = file_ops.run("merge", [b, a]).wait(60)                  # without it: by name, as before
    assert sorted_["ok"] and _first_width(Path(sorted_["outputs"][0])) == 300


def test_the_order_sheet_changes_the_list():
    order = _ui("file_order")
    items = [Path(n) for n in ("c.pdf", "a.pdf", "b.pdf", "10.pdf", "2.pdf")]
    assert order.reorder(items, 0, 3)[:3] == [Path("a.pdf"), Path("b.pdf"), Path("c.pdf")]
    assert order.reorder(items, 4, 0)[0] == Path("2.pdf") and order.reorder(items, 1, 5)[-1] == Path("a.pdf")
    assert order.reorder(items, 9, 0) == items
    assert order.remove(items, 0)[0] == Path("a.pdf")
    assert [p.name for p in order.sort_name(items)] == ["2.pdf", "10.pdf", "a.pdf", "b.pdf", "c.pdf"]
    assert order.labels([Path("a.png"), Path("b.jpg")])[1] == "Make PDF"
    assert order.labels([Path("a.pdf"), Path("b.pdf")]) == ("Merge 2 PDFs", "Merge")


def test_the_order_sheet_sorts_by_date(tmp_path):
    import os
    order = _ui("file_order")
    old, new = tmp_path / "z.pdf", tmp_path / "a.pdf"
    old.write_bytes(b"x")
    new.write_bytes(b"x")
    os.utime(old, (1000, 1000))
    os.utime(new, (2000, 2000))
    assert order.sort_date([new, old]) == [old, new]


def test_confirming_the_sheet_passes_the_order_on(tmp_path):
    order = _ui("file_order")
    paths = _files(tmp_path, "a.pdf", "b.pdf", "c.pdf")
    got = []
    sheet = order.OrderSheet()
    sheet.build(paths, got.append)
    sheet.move(2, 0)
    sheet.remove_row(1)
    sheet.confirm()
    assert got == [[paths[2], paths[1]]]


def test_wheel_keys_and_hit_testing():
    wheel = _ui("file_wheel")
    import AppKit
    key = wheel.key_action
    assert key("1", None, 4) == ("run", 0) and key("4", None, 4) == ("run", 3) and key("5", None, 4) is None
    assert key("\x1b", None, 4) == ("close",) and key("\r", None, 4) == ("all",) and key("\r", 2, 4) == ("run", 2)
    assert key(AppKit.NSRightArrowFunctionKey, None, 4) == ("focus", 0)
    assert key(AppKit.NSRightArrowFunctionKey, 3, 4) == ("focus", 0)
    assert key(AppKit.NSLeftArrowFunctionKey, 0, 4) == ("focus", 3)
    assert key("x", None, 4) is None and key("", None, 4) is None
    assert wheel.hit_test(0, 105, 6) == ("wedge", 0) and wheel.hit_test(105, 0, 6)[0] == "wedge"
    assert wheel.hit_test(0, 0, 6) == ("centre",) and wheel.hit_test(0, 300, 6) is None
    assert wheel.hit_test(0, 80, 1) == ("wedge", 0) and wheel.hit_test(0, -80, 1) == ("wedge", 0)


def test_editor_model_operations():
    ed = _ui("file_wheel_editor")
    assert ed.place(["a", "b", "c"], "x", 1, 6) == ["a", "x", "c"]               # replace
    assert ed.place(["a", "b"], "x", 5, 6) == ["a", "b", "x"]                    # a free slot: add
    assert ed.place(["a", "b", "c"], "c", 0, 6) == ["c", "b", "a"]               # already there: swap
    assert ed.place(["a", "b", "c", "d"], "z", 3, 4) == ["a", "b", "c", "z"]
    assert ed.remove(["a", "b", "c"], "b") == ["a", "c"] and ed.remove(["a", "b", "c"], 0) == ["b", "c"]
    assert ed.move(["a", "b", "c", "d"], 0, 2, 6) == ["b", "c", "a", "d"]
    assert ed.padded(["a"], 4) == ["a", None, None, None] and len(ed.padded(["a"] * 9, 99)) == 8
    assert ed.clamp_slots(2) == 4 and ed.clamp_slots(20) == 8 and ed.clamp_slots("x") == 6
    assert ed.place(["a", "b", "c", "d", "e"], "z", 0, 4) == ["z", "b", "c", "d", "e"]      # a hidden one is kept
    assert ed.reset({"pdf": ["zip"], "image": ["zip"]}, "pdf") == {"image": ["zip"]}
    assert ed.with_keys({}, "pdf", ["zip"]) == {"pdf": ["zip"]}


def test_editor_saves_to_prefs_and_the_wheel_follows(tmp_path):
    ed = _ui("file_wheel_editor")
    ed.save("pdf", ["zip", "split"])
    ed.save_slots(5)
    assert prefs.get("file_wheel") == {"pdf": ["zip", "split"]} and prefs.get("file_wheel_slots") == 5
    assert _keys(_files(tmp_path, "a.pdf"), file_ops.settings()) == ["zip", "split"]
    assert ed.current("pdf") == ["zip", "split"]
    ed.save_reset("pdf")
    assert ed.current("pdf")[0] == "convert:docx"
    assert any(i.ai for i in ed.tray("pdf", {})) and not any(i.ai for i in ed.tray("pdf", {"file_actions_ai": False}))


def test_the_editor_drag_changes_the_model():
    ed_mod = _ui("file_wheel_editor")
    editor = ed_mod.Editor()
    editor.solid, editor.persist, editor.sel, editor.cfg = True, False, "pdf", {"file_wheel_slots": 8}
    editor.build()
    origin = editor.wheel.frame().origin
    wheel = _ui("file_wheel")
    import math
    mid = wheel.wedge_mids(8)[6]
    r = (wheel.R_IN + wheel.R_OUT) / 2
    point = (origin.x + wheel.C + r * math.cos(math.radians(mid)),
             origin.y + wheel.SIZE - (wheel.C + r * math.sin(math.radians(mid))))
    assert editor.slot_at(point) == 6
    editor.drag_to("tables", point)
    editor.finish_drag(editor.dragging, point)
    assert editor.keys[-1] == "tables" and len(editor.keys) == 7
    out = (origin.x - 200, origin.y - 200)                                      # dragged right off the wheel
    editor.dragging = None
    editor.drag_to("tables", out, source=6)
    editor.finish_drag(editor.dragging, out)
    assert "tables" not in editor.keys


@pytest.mark.parametrize("dark", [False, True])
def test_everything_builds_offscreen(tmp_path, dark):
    import AppKit
    pdf = _files(tmp_path, "a.pdf")
    wheel, order, panel_mod = _ui("file_wheel"), _ui("file_order"), _ui("file_panel")
    toast, editor_mod, style = _ui("file_toast"), _ui("file_wheel_editor"), _ui("file_style")
    window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        AppKit.NSMakeRect(0, 0, 800, 800), 0, AppKit.NSBackingStoreBuffered, False)
    window.setAppearance_(style.appearance(dark))
    for selection in ([], pdf, _files(tmp_path, "b.png", "c.png"), _files(tmp_path, "d.zip"), _files(tmp_path, "F/")):
        view = wheel.make_view(selection, solid=True, dark=dark)
        window.setContentView_(view)
        view.set_hover(0 if view.items else None, animated=False)
        view.apply_state(animated=False)
    sheet = order.OrderSheet()
    window.setContentView_(sheet.build(_files(tmp_path, "x.pdf", "y.pdf"), None, solid=True))
    panel = panel_mod.Panel()
    panel.solid, panel.dark, panel.paths = True, dark, pdf
    window.setContentView_(panel.build_view()[0])
    panel.result = {"ok": False, "error": "no"}
    assert panel.build_view()[1] > 300
    card = toast.ToastView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 330, 64))
    window.setContentView_(card.configure("done", "Done", "Saved x", 1.0, "Files", solid=True, dark=dark))
    editor = editor_mod.Editor()
    editor.solid, editor.dark, editor.persist, editor.cfg = True, dark, False, {}
    window.setContentView_(editor.build())


def test_the_settings_page_builds_and_is_found_by_its_aliases(tmp_path):
    import AppKit
    try:
        from mint.ui import settings as sw
    except ImportError:
        from mint import settings_window as sw
    assert sw.page_for("files") == "files" and sw.page_for("wheel") == "files" and sw.page_for("file actions") == "files"
    assert ("files", "File actions", "doc.badge.gearshape") in sw.PAGES
    win = sw.SettingsWindow({"audio_status": lambda: "ok"})
    win.target = sw._SettingsTarget.alloc().initWithOwner_(win)
    column = sw._SettingsFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 600, 10))
    page = sw._Page(win, column, 560)
    win._page_files(page, {})
    texts = " ".join(str(v.stringValue()) for v in _walk(column) if isinstance(v, AppKit.NSTextField))
    assert "Kinds of file" in texts and "Full card" in texts and "Summarise, Translate" in texts


def _walk(view):
    yield view
    for sub in view.subviews():
        yield from _walk(sub)


def test_the_wheel_holds_no_window_or_layers_after_it_closes(tmp_path, monkeypatch):
    import AppKit
    mod = _ui("file_wheel")
    pdf = _files(tmp_path, "a.pdf")
    monkeypatch.setattr(file_ops, "wheel_ops", file_ops.wheel_ops)
    wheel = mod.Wheel()
    view = mod.make_view(pdf, solid=True)
    wheel.view, wheel.paths = view, pdf
    wheel.window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        AppKit.NSMakeRect(0, 0, 360, 360), 0, AppKit.NSBackingStoreBuffered, False)
    wheel.window.setReleasedWhenClosed_(False)
    wheel.window.setContentView_(view)
    view.owner = wheel
    wheel.close()
    assert wheel.window is None and wheel.view is None and wheel.delegate is None and wheel.monitor is None
    assert view.wedges == [] and view.items == [] and view.owner is None and view.stage is None
    assert not view.subviews()


# --- audit round 2 ------------------------------------------------------------------------------------------------------

def _settings_mod():
    try:
        from mint.ui import settings as sw
    except ImportError:
        from mint import settings_window as sw
    return sw


def _page(sw, dark=False):
    import AppKit
    win = sw.SettingsWindow({"audio_status": lambda: "ok"})
    win.target = sw._SettingsTarget.alloc().initWithOwner_(win)
    win.force_dark = dark
    column = sw._SettingsFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 600, 10))
    page = sw._Page(win, column, 560)
    win._page_files(page, {})
    return win, column


def test_no_kinds_stays_no_kinds_in_the_settings_page():
    import AppKit
    sw = _settings_mod()
    prefs.set("file_actions_kinds", [])
    prefs.set("settings_advanced", True)          # (since the Settings round 2 the kinds are a More… row: inline here)
    win, column = _page(sw)
    boxes = [v for v in _walk(column) if isinstance(v, AppKit.NSButton) and v.title() in
             ("PDFs", "Pictures", "Videos", "Audio", "Documents", "Sheets", "Slides", "Zip files", "Folders", "Anything else")]
    assert len(boxes) == 10 and all(b.state() == AppKit.NSControlStateValueOff for b in boxes)
    boxes[0].performClick_(None)
    assert prefs.get("file_actions_kinds") == ["pdf"]
    assert file_ops.wheel_blocked([Path("a.png")], {"file_actions_kinds": []})


def test_a_blocked_selection_shows_the_notice_with_a_settings_button_in_the_card(tmp_path):
    import AppKit
    prefs.set("file_actions_kinds", ["image"])
    panel_mod = _ui("file_panel")
    panel = panel_mod.Panel()
    panel.solid, panel.paths = True, _files(tmp_path, "a.pdf")
    view, _h = panel.build_view()
    texts = " ".join(str(v.stringValue()) for v in _walk(view) if isinstance(v, AppKit.NSTextField))
    chips = [getattr(v, "title", "") for v in _walk(view)]
    assert "Not on for these files" in texts and "Settings…" in chips
    assert "Convert to".upper() not in texts.upper()                # none of the action groups


def test_the_blocked_wheels_centre_opens_settings_and_the_helper_posts(tmp_path, monkeypatch):
    mod = _ui("file_wheel")
    prefs.set("file_actions_kinds", ["image"])
    opened = []
    monkeypatch.setattr(file_ops, "open_settings", lambda page="files": opened.append(page))
    monkeypatch.setattr(file_ops, "open_panel", lambda *a, **k: opened.append("panel"))
    wheel = mod.Wheel()
    wheel.view = mod.make_view(_files(tmp_path, "a.pdf"), solid=True)
    wheel.paths = _files(tmp_path, "a.pdf")
    wheel.show_all()
    assert opened == ["files"]
    posted = []
    monkeypatch.undo()
    monkeypatch.setattr(file_ops, "_post_open", lambda reason: posted.append(reason))
    file_ops.open_settings("files")
    assert posted == ["settings"] and prefs.get("settings_goto") == "files"


def test_the_hotkeys_say_so_when_file_actions_are_off(monkeypatch):
    import time
    prefs.set("file_actions_on", False)
    told = []
    monkeypatch.setattr(file_ops, "_off_notice", lambda: told.append(1))
    file_ops.hotkey()
    file_ops.hotkey_all()
    time.sleep(0.1)
    assert len(told) == 2


def test_the_last_wedge_cannot_be_removed_and_an_empty_list_is_never_saved(tmp_path):
    ed_mod = _ui("file_wheel_editor")
    ed_mod.save("pdf", [])
    assert prefs.get("file_wheel") == {}
    editor = ed_mod.Editor()
    editor.solid, editor.persist, editor.sel, editor.cfg = True, False, "pdf", {"file_wheel": {"pdf": ["zip"]}}
    editor.build()
    assert editor.keys == ["zip"]
    far = (-300.0, -300.0)
    editor.drag_to("zip", far, source=0)
    editor.finish_drag(editor.dragging, far)
    assert editor.keys == ["zip"]
    assert _keys(_files(tmp_path, "a.pdf"), {"file_wheel": {"pdf": []}})[0] == "convert:docx"   # [] reads as "absent"


def test_the_settings_preview_follows_the_slots_and_the_pages_appearance():
    import AppKit
    sw = _settings_mod()
    win, column = _page(sw, dark=False)
    host = win.preview_host
    assert host.preview_dark is False and host.preview_slots == 6
    slider = next(v for v in _walk(column) if isinstance(v, AppKit.NSSlider))
    slider.setDoubleValue_(4)
    slider.sendAction_to_(slider.action(), slider.target())
    assert win.preview_host.preview_slots == 4
    win.force_dark = True
    win._refresh_preview()
    assert win.preview_host.preview_dark is True


def test_key_action_with_no_wedges_does_nothing():
    wheel = _ui("file_wheel")
    import AppKit
    for ch in ("1", "\r", AppKit.NSRightArrowFunctionKey, AppKit.NSLeftArrowFunctionKey):
        assert wheel.key_action(ch, None, 0) in (None, ("all",))
    assert wheel.key_action(AppKit.NSRightArrowFunctionKey, None, 0) is None
    assert wheel.key_action("\x1b", None, 0) == ("close",)


def test_the_order_sheet_needs_two_files_and_says_so(tmp_path):
    order = _ui("file_order")
    sheet = order.OrderSheet()
    sheet.build(_files(tmp_path, "a.pdf", "b.pdf"), None, solid=True)
    assert sheet.merge_button.enabled and "Add at least" not in str(sheet.hint_label.stringValue())
    sheet.remove_row(0)
    assert not sheet.merge_button.enabled and str(sheet.hint_label.stringValue()) == "Add at least 2 files"
    got = []
    sheet.on_confirm = got.append
    sheet.confirm()
    assert got == []
    assert sheet.keyboard_confirm(b"\r".decode()) is False


def test_light_wheels_have_contrast():
    wheel = _ui("file_wheel")
    view = wheel.make_view([], items=[], solid=True, dark=False)
    assert view._fill_alpha(False) >= 0.09 and view._fill_alpha(True) > view._fill_alpha(False)
    assert view.gear.opacity() == 1.0


def test_a_result_is_not_lost_when_a_newer_job_replaces_the_toast(monkeypatch):
    mod = _ui("file_toast")
    told = []
    monkeypatch.setattr(mod, "_notify", lambda title, text: told.append(text))
    toast = mod.Toast()
    old, new = object(), object()
    toast.job = new
    toast._finished(old, {"ok": True, "message": "Zipped (1 KB). Saved a.zip in Downloads.", "outputs": []})
    toast._finished(old, {"ok": False, "cancelled": True, "error": "stopped"})
    assert told == ["Zipped (1 KB). Saved a.zip in Downloads."]


def test_null_kinds_mean_all_kinds_everywhere(tmp_path):
    import AppKit
    assert file_ops.kinds_on(None) == list(file_ops.KIND_KEYS) and file_ops.kinds_on([]) == []
    assert not file_ops.wheel_blocked(_files(tmp_path, "a.pdf"), {"file_actions_kinds": None})
    sw = _settings_mod()
    prefs._values["file_actions_kinds"] = None
    prefs.set("settings_advanced", True)          # (the kinds are a More… row: inline with All settings)
    win, column = _page(sw)
    boxes = [v for v in _walk(column) if isinstance(v, AppKit.NSButton) and v.title() == "PDFs"]
    assert boxes and boxes[0].state() == AppKit.NSControlStateValueOn


def test_settings_show_reads_the_file_again_before_choosing_the_page(tmp_path):
    import json
    import os
    sw = _settings_mod()
    prefs.set("theme", "mint")                                   # the cache is loaded
    win = sw.SettingsWindow({})
    win.window, win.refresh, win._front = object(), (lambda: None), (lambda: None)
    data = json.loads(prefs.PATH.read_text())
    data["settings_goto"] = "files"
    prefs.PATH.write_text(json.dumps(data))
    st = prefs.PATH.stat()
    os.utime(prefs.PATH, (st.st_atime, st.st_mtime + 5))
    win.show(None)
    assert win.page_key == "files"


def test_the_blocked_wheel_opens_settings_on_return(tmp_path):
    mod = _ui("file_wheel")
    opened = []
    view = mod.make_view(_files(tmp_path, "a.pdf"), items=[], solid=True, blocked=True)
    view.owner = type("O", (), {"show_all": lambda self: opened.append("settings"), "close": lambda self: None,
                                "pick": lambda self, i: None})()

    class Key:
        def characters(self):
            return "\r"
    view.keyDown_(Key())
    assert opened == ["settings"]


def test_kinds_on_never_raises_and_keeps_known_kinds():
    f = file_ops.kinds_on
    assert f(None) == list(file_ops.KIND_KEYS) and f("all") == list(file_ops.KIND_KEYS)
    assert f(["pdf", "from-a-newer-version"]) == ["pdf", "from-a-newer-version"], "a newer version's kind is kept"
    assert f(("image",)) == ["image"] and f({"video"}) == ["video"]
    assert f({"image": True, "video": False}) == ["image"]
    assert f(False) == [] and f(0) == [] and f("pdf") == [] and f(7) == []
    assert f([["x"], 3, None]) == []


def test_a_press_on_a_chip_or_a_wedge_never_moves_the_window():
    """User, 5 Dec: dragging "Under a size…" in the editor moved the whole window. Chips and the wheel keep the press;
    the editor, the card and the order sheet move only by their title bar."""
    import inspect
    try:
        from mint.ui import file_order, file_panel, file_style, file_wheel, file_wheel_editor
    except ImportError:
        from mint import file_order, file_panel, file_style, file_wheel, file_wheel_editor
    chip = file_style.Chip.alloc().initWithFrame_(((0, 0), (80, 28)))
    assert chip.mouseDownCanMoveWindow() is False
    wheel = file_wheel.WheelView.alloc().initWithFrame_(((0, 0), (300, 300)))
    assert wheel.mouseDownCanMoveWindow() is False
    for module in (file_wheel_editor, file_order, file_panel):
        assert "setMovableByWindowBackground_(True)" not in inspect.getsource(module), module.__name__


def test_the_card_does_not_rebuild_itself_while_it_is_open(tmp_path):
    """User, 5 Dec: the card's close button sometimes did nothing. The card rebuilt itself ~15 times a second (each new
    view joining the window fired an appearance change, which rebuilt the view): a click could land between two
    rebuilds, and it cost CPU the whole time it was open. Opened and left alone, it draws once."""
    import time

    import Foundation
    try:
        from mint.ui import file_panel
    except ImportError:
        from mint import file_panel
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    panel = file_panel.Panel()
    panel._front = lambda: None                   # never shown or activated
    panel._place = lambda: None
    calls = [0]
    real = panel._draw

    def counted(*a, **k):
        calls[0] += 1
        return real(*a, **k)
    panel._draw = counted
    try:
        panel.open([pdf])
        end = time.time() + 1.0
        while time.time() < end:
            Foundation.NSRunLoop.currentRunLoop().runUntilDate_(Foundation.NSDate.dateWithTimeIntervalSinceNow_(0.05))
        assert calls[0] <= 2, f"{calls[0]} rebuilds in a second with nothing happening"
    finally:
        panel.close()
