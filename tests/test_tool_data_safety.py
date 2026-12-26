# SPDX-License-Identifier: GPL-3.0-or-later
"""The user's things survive the tools: the clipboard, merged folders, duplicates, spreadsheets, undo."""
import os
import shlex
import subprocess
import time

import AppKit
import pytest
from Foundation import NSData

from mint.tools import calc, everyday, harness, mac, macos, merge, saveto, tidy, undo, video_edit


# --- borrowing the clipboard (dictation, reading a selection, rewriting) -----------------------------------------

@pytest.fixture
def borrow(monkeypatch):
    board = AppKit.NSPasteboard.pasteboardWithUniqueName()
    timers = []

    class Timer:
        def __init__(self, _wait, fn):
            self.fn = fn

        def start(self):
            timers.append(self.fn)

    monkeypatch.setattr(everyday.threading, "Timer", Timer)

    def clip():
        c = everyday._Clipboard()
        c.board = board
        return c

    def restore():
        while timers:
            timers.pop(0)()

    yield board, clip, restore
    board.releaseGlobally()


def _paste(clip, text):
    with clip() as c:
        c.board.clearContents()
        c.board.setString_forType_(text, "public.utf8-plain-text")


def test_a_copied_picture_is_still_there_after_a_paste(borrow):
    board, clip, restore = borrow
    png = b"\x89PNG\r\n\x1a\n" + b"x" * 64
    board.clearContents()
    board.setData_forType_(NSData.dataWithBytes_length_(png, len(png)), "public.png")
    _paste(clip, "dictated words")
    restore()
    assert bytes(board.dataForType_("public.png") or b"") == png


def test_two_pastes_close_together_give_the_users_clipboard_back(borrow):
    board, clip, restore = borrow
    board.clearContents()
    board.setString_forType_("the user's own", "public.utf8-plain-text")
    _paste(clip, "first")
    _paste(clip, "second")
    restore()
    assert board.stringForType_("public.utf8-plain-text") == "the user's own"


def test_something_copied_just_after_a_paste_is_not_thrown_away(borrow):
    board, clip, restore = borrow
    board.clearContents()
    board.setString_forType_("old", "public.utf8-plain-text")
    _paste(clip, "dictated")
    board.clearContents()
    board.setString_forType_("copied by the user now", "public.utf8-plain-text")
    restore()
    assert board.stringForType_("public.utf8-plain-text") == "copied by the user now"


# --- merging folders ---------------------------------------------------------------------------------------------

@pytest.fixture
def files(tmp_path, monkeypatch):
    monkeypatch.setattr(undo, "JOURNAL", tmp_path / "support" / "undo.jsonl")
    monkeypatch.setattr(harness, "_blocked", lambda *a, **k: "")
    monkeypatch.setattr(harness, "_resolve", lambda raw, must_exist=True: (type(tmp_path)(raw), ""))
    return tmp_path


def _write(path, text="x", when=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    if when:
        os.utime(path, (when, when))
    return path


def test_merging_keeps_a_document_package_whole(files):
    _write(files / "src" / "Talk.key" / "Data" / "slide.iwa")
    _write(files / "src" / "Talk.key" / "Index.zip")
    merge.merge_folders({"folders": [str(files / "src")], "into": str(files / "all")})
    assert (files / "all" / "Talk.key" / "Data" / "slide.iwa").is_file()
    assert (files / "all" / "Talk.key" / "Index.zip").is_file()


def test_merging_a_folder_into_one_inside_it_leaves_that_ones_files_alone(files):
    _write(files / "work" / "old.txt")
    _write(files / "work" / "all" / "keep.txt")
    merge.merge_folders({"folders": [str(files / "work")], "into": str(files / "work" / "all")})
    assert (files / "work" / "all" / "keep.txt").is_file()
    assert (files / "work" / "all" / "old.txt").is_file()
    assert not (files / "work" / "all" / "older").exists()


def test_merging_a_folder_into_itself_written_in_another_case(files):
    _write(files / "Acme" / "a.txt")
    if not (files / "acme").exists():
        pytest.skip("this disk tells upper and lower case apart")
    said = merge.merge_folders({"folders": [str(files / "Acme")], "into": str(files / "acme")})
    assert said.startswith("FAILED")
    assert (files / "Acme" / "a.txt").is_file()


def test_a_free_name_is_never_one_that_is_taken(files):
    for free in (merge._free, saveto._free):
        _write(files / "a.txt")
        for n in range(2, 101):
            _write(files / f"a {n}.txt")
        assert not free(files / "a.txt").exists()


# --- duplicates ----------------------------------------------------------------------------------------------------

def test_a_link_is_not_counted_as_a_duplicate_of_the_file_it_points_to(tmp_path):
    _write(tmp_path / "report (2).txt", "the only copy")
    os.symlink("report (2).txt", tmp_path / "report.txt")
    assert not [i for i in tidy._scan(tmp_path) if i.get("duplicate_of")]


# --- undo ------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("said", ["NEEDS PERMISSION: Mint may not control Finder yet.",
                                  "PARTIAL: put 2 of 3 icons back."])
def test_undo_that_did_not_happen_stays_to_be_tried_again(tmp_path, monkeypatch, said):
    monkeypatch.setattr(undo, "JOURNAL", tmp_path / "undo.jsonl")
    monkeypatch.setitem(undo._INVERSES, "stuck", lambda spec: said)
    undo.record("stuck", "moving icons", {"kind": "stuck"})
    assert undo.undo_last().startswith("Couldn't undo")
    assert not undo._load()[0]["undone"]


def test_undo_removes_a_new_folder_that_finder_has_only_looked_at(tmp_path):
    folder = tmp_path / "New"
    _write(folder / ".DS_Store")
    assert undo._folder_remove({"path": str(folder)}).startswith("removed")
    assert not folder.exists()


# --- smaller things --------------------------------------------------------------------------------------------------

def test_a_spreadsheet_is_whole_when_saving_it_fails(tmp_path, monkeypatch):
    openpyxl = pytest.importorskip("openpyxl")
    from openpyxl.workbook.workbook import Workbook

    from mint.tools import sheets
    file = tmp_path / "budget.xlsx"
    book = openpyxl.Workbook()
    book.active.append(["Rent", 10])
    book.save(file)
    os.chmod(file, 0o640)
    before = file.read_bytes()
    monkeypatch.setattr(harness, "_resolve", lambda raw, must_exist=True: (file, ""))
    monkeypatch.setattr(harness, "_blocked", lambda *a, **k: "")
    monkeypatch.setattr(harness, "BACKUPS", tmp_path / "backups")
    monkeypatch.setattr(undo, "JOURNAL", tmp_path / "undo.jsonl")

    def full(self, target):
        with open(target, "wb") as handle:
            handle.write(b"half")
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as m:
        m.setattr(Workbook, "save", full)
        assert sheets.edit_spreadsheet(str(file), add_rows=["Travel | 2"]).startswith("FAILED")
    assert file.read_bytes() == before
    assert list(tmp_path.glob("*.xlsx*")) == [file]
    assert sheets.edit_spreadsheet(str(file), add_rows=["Travel | 2"]).startswith("Edited")
    assert file.stat().st_mode & 0o777 == 0o640


@pytest.mark.parametrize("expression, answer", [("min(5,100)", "5"), ("max(250,300)", "300"),
                                                ("1,20,000 + 5", "120005"), ("1,200.50 + 1", "1201.5"),
                                                ("sum(1,200, 500)", "1700")])
def test_commas_between_numbers(expression, answer):
    assert calc.calculate({"expression": expression}) == f"{expression} = {answer}"


def test_an_app_name_cannot_add_applescript(monkeypatch):
    seen = []
    monkeypatch.setattr(macos, "_osascript", lambda script, timeout=8: (seen.append(script), (True, ""))[1])
    macos.quit_app('x" \ndo shell script "true')
    assert seen == ['tell application "x\\" \ndo shell script \\"true" to quit']


def test_quitting_an_app_that_asks_to_save_first(monkeypatch):
    def slow(script, timeout=8):
        raise subprocess.TimeoutExpired("osascript", timeout)

    monkeypatch.setattr(macos, "_osascript", slow)
    assert "save" in macos.quit_app("TextEdit")


def test_wifi_that_did_not_switch_is_not_reported_as_done(monkeypatch):
    def run(command, **kwargs):
        if command[1] == "-setairportpower":
            return subprocess.CompletedProcess(command, 1, "", "You must be an administrator")
        return subprocess.CompletedProcess(command, 0, "Wi-Fi Power (en0): On\n", "")

    monkeypatch.setattr(mac.subprocess, "run", run)
    assert mac.wifi("off").startswith("FAILED")


def test_an_edited_video_does_not_write_over_captions_already_there(tmp_path):
    source = _write(tmp_path / "talk.mp4")
    _write(tmp_path / "final.srt", "the user's own captions")
    edit = {"gif": False, "audio_format": "", "captions": True}
    out = video_edit._output_path({"path": str(source)}, edit, "final")
    video_edit._reserved.discard(str(out))
    assert not out.with_suffix(".srt").exists()


def test_audio_pieces_are_read_one_at_a_time_and_are_the_same(tmp_path):
    import io
    import tracemalloc
    import wave

    import numpy as np

    from mint.tools import video

    path = tmp_path / "a.wav"
    loud = (np.random.default_rng(1).integers(-3000, 3000, 16000 * 250)).astype(np.int16)
    samples = np.concatenate([loud, np.zeros(16000 * 130, np.int16), loud[:777]])     # a silent part, an odd end
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(samples.tobytes())

    old = []                                            # as it was: the whole list, built at once
    with wave.open(str(path)) as w:
        start, total = 0, w.getnframes()
        while start < total:
            frames = w.readframes(min(16000 * 120, total - start))
            part = np.frombuffer(frames, np.int16)
            buf = io.BytesIO()
            with wave.open(buf, "wb") as piece:
                piece.setnchannels(1)
                piece.setsampwidth(2)
                piece.setframerate(16000)
                piece.writeframes(frames)
            old.append((start / 16000, buf.getvalue(),
                        float(np.sqrt(np.mean(part.astype(np.float32) ** 2))) > 60))
            start += 16000 * 120

    assert [read() for read in video._chunks(path)] == old
    tracemalloc.start()
    held = video._chunks(path)
    size = tracemalloc.get_traced_memory()[0]
    tracemalloc.stop()
    assert len(held) == len(old) == 4
    assert size < 100_000


def test_an_app_that_draws_its_copy_slowly_does_not_hold_up_a_paste():
    asked = []

    class Item:
        def types(self):
            return ["com.adobe.pdf", "public.tiff", "public.rtf", "public.utf8-plain-text"]

        def dataForType_(self, kind):
            asked.append(kind)
            if kind != "public.utf8-plain-text":
                time.sleep(0.3)
            return kind.encode()

    board = type("Board", (), {"pasteboardItems": lambda self: [Item()]})()
    assert list(everyday._board_items(board)[0]) == ["public.utf8-plain-text", "com.adobe.pdf"]
    assert len(asked) == 2


# --- Downloads folder, the same title twice, a tidy-up cut short, capitals -------------------------------------

@pytest.mark.parametrize("arrives, moved", [(["Bank statement.pdf"], False),
                                            (["Bank statement.pdf", "Q3 Plan draft (1).pdf"], True)])
def test_exporting_a_google_doc_takes_only_that_doc(tmp_path, monkeypatch, arrives, moved):
    from mint.tools import documents, workspace
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    out = tmp_path / "out"
    out.mkdir()
    monkeypatch.setattr(documents.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(documents, "_output", lambda: out)
    monkeypatch.setattr(documents, "_doc_title", lambda: "Q3: Plan / draft", raising=False)
    monkeypatch.setattr(workspace, "front_tab_url", lambda: "https://docs.google.com/document/d/abc123/edit")
    clock = iter(range(1000))
    monkeypatch.setattr(documents.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(documents.time, "sleep", lambda s: None)

    def run(command, **kwargs):
        if command[0] == "open":
            for name in arrives:
                _write(downloads / name)
        return subprocess.CompletedProcess(command, 1, "", "")

    monkeypatch.setattr(documents.subprocess, "run", run)
    said = documents.export_doc_pdf(open_after=False)
    assert (downloads / "Bank statement.pdf").exists()
    assert said.startswith("Exported" if moved else "FAILED")
    assert [p.name for p in out.iterdir()] == (["Q3 Plan draft (1).pdf"] if moved else [])


def test_a_second_video_called_the_same_is_not_the_first_one_again(tmp_path, monkeypatch):
    from mint.tools import video_download as v
    monkeypatch.setattr(v, "RECORD", tmp_path / "downloads.json", raising=False)
    monkeypatch.setattr(v, "_ffmpeg", lambda: None)

    class YDL:                                  # as yt-dlp does it: a file already there is "already downloaded"
        def __init__(self, opts):
            self.params = {"outtmpl": {"default": opts["outtmpl"]}}

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def extract_info(self, url, download=False):
            return {"webpage_url": url, "title": "clip", "ext": "mp4"}

        def prepare_filename(self, info):
            return self.params["outtmpl"]["default"].replace("%(ext)s", "mp4").replace("%%", "%")

        def process_ie_result(self, info, download=True):
            if download:
                path = v.Path(self.prepare_filename(info))
                if not path.exists():
                    path.write_text(info["webpage_url"])
                info["filepath"] = str(path)
            return info

    class Module:
        YoutubeDL = YDL

    def get(url):
        return v._fetch_with(Module, {"outtmpl": str(tmp_path / "clip.%(ext)s")}, url, tmp_path, "best", {}, "")["path"]

    first = get("https://example.com/a")
    second = get("https://example.com/b")
    assert v.Path(second).read_text() == "https://example.com/b"
    assert get("https://example.com/a") == first and get("https://example.com/b") == second


def test_a_tidy_up_ended_midway_can_still_be_undone(tmp_path, monkeypatch):
    folder = tmp_path / "Downloads"
    for name in ("a.txt", "b.txt", "c.txt"):
        _write(folder / name)
    monkeypatch.setattr(tidy, "JOURNALS", tmp_path / "journals")
    monkeypatch.setattr(undo, "JOURNAL", tmp_path / "support" / "undo.jsonl")
    tidy._plan.update(folder=str(folder), made=tidy.time.time(), how="", moves=[
        {"from": str(folder / n), "to": "Docs", "rename": None, "mtime": (folder / n).stat().st_mtime}
        for n in ("a.txt", "b.txt", "c.txt")])
    real = os.rename
    done = []

    class Ended(BaseException):
        pass

    def rename(source, target):
        if done:
            raise Ended                          # Mint is force-quit here: nothing after this runs
        done.append(source)
        real(source, target)

    saved = {}

    def snapshot(source, target):
        saved["journal"] = [p.read_text() for p in (tmp_path / "journals").glob("*.json")]
        saved["undo"] = undo.JOURNAL.read_text() if undo.JOURNAL.exists() else ""
        rename(source, target)

    with monkeypatch.context() as m:
        m.setattr(tidy.os, "rename", snapshot)
        with pytest.raises(Ended):
            tidy.apply()
    # What was on disk at the moment it was ended: the journal naming the move, and the undo entry.
    assert saved["journal"] and str(folder / "a.txt") in saved["journal"][0]
    assert '"tidy"' in saved["undo"]
    assert undo.undo_last().startswith("Undid")
    assert sorted(p.name for p in folder.iterdir() if p.is_file()) == ["a.txt", "b.txt", "c.txt"]


def test_renaming_only_the_capitals_and_undoing_it(files):
    _write(files / "report.txt", "r")
    if not (files / "REPORT.TXT").exists():
        pytest.skip("this disk tells upper and lower case apart")
    said = harness.file_action({"action": "rename", "path": str(files / "report.txt"), "to": "Report.txt"})
    assert said.startswith("Renamed"), said
    assert os.listdir(files).count("Report.txt") == 1
    assert undo.undo_last().startswith("Undid")
    assert "report.txt" in os.listdir(files)


@pytest.mark.parametrize("typed, kept", [("2,5", "2,5"), ("1,2,3", "1,2,3"), ("12,34", "12,34"), ("007", "007"),
                                         ("1,200", 1200), ("12,00,000", 1200000), ("0.5", 0.5), ("-4,000.25", -4000.25)])
def test_a_spreadsheet_cell_is_a_number_only_when_it_is_one(typed, kept):
    from mint.tools import convert, sheets
    assert convert._value(typed)[0] == kept and sheets._cell(typed) == kept


def test_csv_from_a_spreadsheet_keeps_a_total_nothing_has_worked_out_yet(tmp_path, monkeypatch):
    openpyxl = pytest.importorskip("openpyxl")
    from mint.tools import file_worker
    book = openpyxl.Workbook()
    for row in (["Item", "Cost"], ["Rent", 10], ["Total", "=SUM(B2:B2)"]):
        book.active.append(row)
    source = tmp_path / "budget.xlsx"
    book.save(source)
    monkeypatch.setattr(file_worker, "PUBLISHED", [])
    out = file_worker._sheet_to(source, "csv")[0]
    assert out.read_text(encoding="utf-8-sig").splitlines()[-1] == "Total,=SUM(B2:B2)"


class _Keychain:
    """`security` as it behaves: its password prompt is getpass(3), which keeps 128 characters."""

    def __init__(self):
        self.items = {}

    def run(self, command, input="", **_kwargs):
        def done(code, out=""):
            return subprocess.CompletedProcess(command, code, out, "")
        if command[1] == "-i":
            words = shlex.split(input)
            self.items[words[words.index("-a") + 1]] = bytes.fromhex(words[words.index("-X") + 1]).decode()
            return done(0)
        account = command[command.index("-a") + 1]
        if command[1] == "add-generic-password":
            self.items[account] = input.split("\n")[0][:128]
            return done(0)
        if command[1] == "delete-generic-password":
            return done(0 if self.items.pop(account, None) is not None else 44)
        return done(0, self.items[account] + "\n") if account in self.items else done(44)


@pytest.fixture
def secrets(monkeypatch, tmp_path):
    from mint.tools import clipboard
    board = AppKit.NSPasteboard.pasteboardWithUniqueName()
    keychain = _Keychain()
    monkeypatch.setattr(clipboard, "_board", lambda: board)
    monkeypatch.setattr(clipboard, "STORE", tmp_path / "clipboard")
    monkeypatch.setattr(clipboard, "HISTORY", [])
    monkeypatch.setattr(clipboard.subprocess, "run", keychain.run)

    def copy(text):
        board.clearContents()
        board.setString_forType_(text, "public.utf8-plain-text")

    yield clipboard, board, keychain, copy
    board.releaseGlobally()


def test_a_long_key_is_saved_whole(secrets):
    clipboard, board, keychain, copy = secrets
    value = "sk-test-" + "a1B2" * 45
    copy(value + "\n")
    assert clipboard._secret_action("save_secret", 'Sam\'s "work" key').startswith("Saved")
    assert keychain.items['Sam\'s "work" key'] == value


def test_a_secret_the_keychain_would_change_stays_on_the_clipboard(secrets):
    clipboard, board, keychain, copy = secrets
    copy("line one\nline two")
    assert clipboard._secret_action("save_secret", "note").startswith("FAILED")
    assert str(board.stringForType_("public.utf8-plain-text")) == "line one\nline two" and not keychain.items


def test_forgetting_a_vague_name_forgets_nothing(secrets):
    clipboard, board, keychain, copy = secrets
    for name in ("Acme key", "Sam key"):
        copy("value-" + name[0])
        clipboard._secret_action("save_secret", name)
    assert clipboard._secret_action("forget_secret", "key").startswith("FAILED")
    assert set(keychain.items) == {"Acme key", "Sam key"}
    assert clipboard._secret_action("forget_secret", "acme").startswith("Forgot")
    assert set(keychain.items) == {"Sam key"}


def test_pasting_several_leaves_the_users_clipboard_as_it_was(secrets, monkeypatch):
    clipboard, board, _keychain, _copy = secrets
    from mint.tools import fastinput, harness
    monkeypatch.setattr(fastinput, "press_key", lambda *a, **k: None)
    monkeypatch.setattr(harness, "_password_field", lambda: False)
    monkeypatch.setattr(clipboard, "_front_app", lambda: None)
    monkeypatch.setattr(clipboard, "_load", lambda: None)
    clipboard.HISTORY[:] = [{"kind": "text", "text": t, "label": t, "at": 0} for t in ("two", "one")]
    blob = bytes(range(8))
    board.clearContents()
    board.setData_forType_(NSData.dataWithBytes_length_(blob, len(blob)), "public.png")
    assert clipboard._paste_many({"count": 2}).startswith("Pasted 2")
    assert bytes(board.dataForType_("public.png")) == blob


def test_putting_back_a_file_that_is_gone_says_so(secrets, tmp_path):
    clipboard, board, _keychain, copy = secrets
    copy("mine")
    problem = clipboard._put_back({"kind": "files", "files": [str(tmp_path / "gone.txt")], "label": "gone.txt"})
    assert problem.startswith("FAILED")
    assert str(board.stringForType_("public.utf8-plain-text")) == "mine"


def test_a_new_time_keeps_the_reminder_at_a_place():
    from mint.tools import apple_apps

    class Alarm:
        def __init__(self, place):
            self.place = place

        def structuredLocation(self):
            return self.place

    class Item:
        def __init__(self):
            self.kept = [Alarm("Home"), Alarm(None)]

        def alarms(self):
            return list(self.kept)

        def removeAlarm_(self, alarm):
            self.kept.remove(alarm)

        def setDueDateComponents_(self, _value):
            pass

    item = Item()
    apple_apps._set_due(item, None)
    assert [a.place for a in item.kept] == ["Home"]


def test_csv_keeps_an_empty_answer_empty_and_writes_an_array_formula_as_text(tmp_path, monkeypatch):
    openpyxl = pytest.importorskip("openpyxl")
    import zipfile

    from openpyxl.worksheet.formula import ArrayFormula

    from mint.tools import file_worker
    monkeypatch.setattr(file_worker, "PUBLISHED", [])
    book = openpyxl.Workbook()
    book.active.append(["Cost", '=IF(A2>0,A2,"")'])
    book.save(tmp_path / "plain.xlsx")
    with zipfile.ZipFile(tmp_path / "plain.xlsx") as old, zipfile.ZipFile(tmp_path / "done.xlsx", "w") as new:
        for name in old.namelist():                 # as Excel saves it: the answer is an empty text
            data = old.read(name)
            if name.endswith("sheet1.xml"):
                data = data.replace(b'<c r="B1"', b'<c r="B1" t="str"')
                assert b't="str"' in data
            new.writestr(name, data)
    assert file_worker._sheet_to(tmp_path / "done.xlsx", "csv")[0].read_text(encoding="utf-8-sig").strip() == "Cost,"
    book = openpyxl.Workbook()                      # a text cell some libraries write as t="str": no answer saved
    book.active.append(["Cost", "=1+1"])
    book.save(tmp_path / "plain2.xlsx")
    with zipfile.ZipFile(tmp_path / "plain2.xlsx") as old, zipfile.ZipFile(tmp_path / "text.xlsx", "w") as new:
        for name in old.namelist():
            data = old.read(name)
            if name.endswith("sheet1.xml"):
                data = __import__("re").sub(rb'<c r="A1"[^>]*>.*?</c>', b'<c r="A1" t="str"><v>Cost</v></c>', data)
                assert b't="str"' in data
            new.writestr(name, data)
    assert file_worker._sheet_to(tmp_path / "text.xlsx", "csv")[0].read_text(
        encoding="utf-8-sig").strip() == "Cost,=1+1"
    book = openpyxl.Workbook()
    book.active["A1"] = ArrayFormula("A1:A2", "=B1:B2*2")
    book.save(tmp_path / "array.xlsx")
    assert file_worker._sheet_to(tmp_path / "array.xlsx", "csv")[0].read_text(
        encoding="utf-8-sig").strip() == "=B1:B2*2"


def test_a_tidy_up_that_moved_nothing_leaves_nothing_to_undo(tmp_path, monkeypatch):
    folder = tmp_path / "Downloads"
    _write(folder / "a.txt")
    monkeypatch.setattr(tidy, "JOURNALS", tmp_path / "journals")
    monkeypatch.setattr(undo, "JOURNAL", tmp_path / "support" / "undo.jsonl")
    undo.record("file", "the action before", {"kind": "file_trash", "path": str(tmp_path / "x")})
    tidy._plan.update(folder=str(folder), made=tidy.time.time(), how="", moves=[
        {"from": str(folder / "a.txt"), "to": "Docs", "rename": None, "mtime": (folder / "a.txt").stat().st_mtime}])

    def refuse(source, target):
        raise PermissionError(1, "not permitted")
    with monkeypatch.context() as m:
        m.setattr(tidy.os, "rename", refuse)
        assert "could not move" in tidy.apply()
    assert [r["summary"] for r in undo._load()] == ["the action before"]
    assert not list((tmp_path / "journals").glob("*.json"))


@pytest.mark.parametrize("window, title", [
    ("Plan - Google Docs - Google Chrome – Alex", "Plan"), ("Plan - Google ドキュメント - Google Chrome", "Plan"),
    ("Plan - Google Tài liệu - Google Chrome", "Plan"),
    ("Plan - Google Docs - Audio playing - Google Chrome – Alex", "Plan"),
    ("Plan - Google Docs - High memory usage - 1.2 GB - Google Chrome", "Plan"),
    ("Q3 - Google Ads plan - Documentos de Google - Google Chrome", ""), ("Inbox - Google Chrome", ""),
    ("Q3 - Google Ads plan - Google Docs - Google Chrome", "Q3 - Google Ads plan")])
def test_the_name_of_the_open_google_doc(window, title):
    from mint.tools import documents
    assert documents._title_of(window) == title
