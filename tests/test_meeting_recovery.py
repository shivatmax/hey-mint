# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Notes that failed are written later, never from audio nobody could transcribe; two calls stay two meetings; a full
disk does not leave Mint busy; a long track is measured in blocks; the review panel follows light and dark."""
import datetime as dt
import json
import os
import sys
import time
import tracemalloc

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's modules import macOS frameworks")

from mint.tools import meeting_items, meetings


@pytest.fixture
def root(monkeypatch, tmp_path):
    monkeypatch.setattr(meetings, "meetings_root", lambda: tmp_path)
    monkeypatch.setattr(meetings, "_recorder_folders", lambda: set())
    monkeypatch.setattr(meetings, "sweep_audio", lambda *a, **k: [])
    monkeypatch.setattr(meetings, "lite_owns", lambda: False)
    meetings._processing.clear()
    yield tmp_path
    meetings._processing.clear()


def _meeting(root, name, age=600, **meta):
    folder = root / name
    folder.mkdir()
    (folder / "meta.json").write_text(json.dumps({"title": "Sync", **meta}))
    (folder / "you.wav").write_bytes(b"\0" * 100_000)
    for p in folder.iterdir():
        os.utime(p, (time.time() - age, time.time() - age))
    return folder


def test_failed_notes_are_picked_up_again_a_few_times(monkeypatch, root):
    taken = []
    monkeypatch.setattr(meetings, "_resume", lambda todo: taken.extend(f.name for f in todo))
    folder = _meeting(root, "2026-12-07 10.00 Sync", status="failed", error="offline")
    _meeting(root, "2026-12-07 11.00 Silent", status="failed", no_audio=True)
    _meeting(root, "2026-11-01 11.00 Old", status="failed", age=30 * 86400)
    for _ in range(meetings.AUTO_RETRIES):
        assert meetings.resume_pending() == [folder.name]
        meetings._processing.clear()
        os.utime(folder / "meta.json", (time.time() - 600,) * 2)
    assert meetings.resume_pending() == []


def test_nothing_transcribed_writes_no_notes_and_keeps_the_old_transcript(monkeypatch, root):
    folder = _meeting(root, "2026-12-07 10.00 Sync", status="partial")
    (folder / "transcript.md").write_text("earlier words")

    def transcribe(f, progress=None, report=None):
        report.update(failed_pieces=2, nothing_heard=True)
        return [{"s": 0.0, "speaker": "You", "text": "[0:00-2:00 could not be transcribed]"}]
    monkeypatch.setattr(meetings, "transcribe", transcribe)
    monkeypatch.setattr(meetings, "write_notes", lambda *a: pytest.fail("notes written from nothing"))
    assert meetings.process(folder)["status"] == "failed"
    assert (folder / "transcript.md").read_text() == "earlier words"
    assert not (folder / "notes.md").exists()


@pytest.mark.parametrize("ok_rows, nothing", [([], True), ([{"s": 9.0, "who": "", "piece": 1, "text": "hello"}], False)])
def test_transcribe_says_when_no_piece_worked(monkeypatch, tmp_path, ok_rows, nothing):
    from mint.core import llm
    (tmp_path / "you.wav").write_bytes(b"\0" * 100_000)
    monkeypatch.setattr(llm, "client", lambda: None)
    monkeypatch.setattr(meetings, "local_transcriber", lambda: False)
    monkeypatch.setattr(meetings, "_transcribe_track", lambda *a: [
        {"s": 0.0, "who": "", "piece": 0, "failed": True, "text": "[could not be transcribed]"}] + ok_rows)
    monkeypatch.setattr(meetings, "_attribute_call", lambda *a: None)
    monkeypatch.setattr(meetings, "_attribute_room", lambda *a: None)
    report = {}
    meetings.transcribe(tmp_path, report=report)
    assert report["nothing_heard"] is nothing


@pytest.mark.parametrize("title, reason, joined", [
    ("Zoom call", "the call ended", False), ("Meeting", "the call ended", False),
    ("Zoom call", "", True), ("Design sync", "the call ended", True), ("Sales call", "the call ended", True)])
def test_two_untitled_calls_in_a_row_are_two_meetings(root, title, reason, joined):
    now = dt.datetime(2026, 12, 7, 10, 31)
    earlier = _meeting(root, f"2026-12-07 10.00 {title}", status="recorded", stopped_because=reason,
                       ended="2026-12-07T10:30:00")
    (earlier / "meta.json").write_text(json.dumps(dict(meetings._read_meta(earlier), title=title)))
    assert meetings._earlier_part(title, now) == (earlier if joined else None)


def _full_disk(folder, meta):
    raise OSError(28, "No space left on device")


def test_a_full_disk_still_starts_the_notes_and_ends(monkeypatch, root):
    folder = _meeting(root, "2026-12-07 10.00 Sync", status="recording")
    started = []
    monkeypatch.setattr(meetings, "_write_meta", _full_disk)
    monkeypatch.setattr(meetings, "_process_and_tell", started.append)
    monkeypatch.setattr(meetings, "LITE", False)
    meetings._finish_recording({"folder": folder, "title": "Sync", "started": time.time()})
    for _ in range(100):
        if started:
            break
        time.sleep(0.01)
    assert started == [folder]
    assert meetings.process(folder)["status"] == "failed"      # (it raised, and nobody was told)


def test_a_long_track_is_not_turned_into_floats_all_at_once():
    import numpy as np
    samples = np.zeros(16000 * 1800, np.int16)                  # half an hour
    samples[16000 * 100: 16000 * 105] = 4000
    samples[16000 * 1700: 16000 * 1702] = 4000
    tracemalloc.start()
    found = meetings.speech_segments(samples)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert found == [(100.0, 105.0), (1700.0, 1702.0)]
    assert peak < 20_000_000, peak


@pytest.mark.parametrize("dark", [False, True])
def test_the_review_panel_builds_offscreen_and_follows_the_appearance(monkeypatch, tmp_path, dark):
    AppKit = pytest.importorskip("AppKit")
    from mint.ui import look, meeting_review_window as window
    monkeypatch.setattr(meeting_items, "connected_targets", lambda: [])
    (tmp_path / "meta.json").write_text(json.dumps({"title": "Acme sync", "started": "2026-12-07T10:00:00"}))
    meeting_items.add(tmp_path, {"text": "Send Sam the deck", "owner": "You"})
    app = AppKit.NSApplication.sharedApplication()
    before = app.appearance()
    names = [AppKit.NSAppearanceNameAqua, AppKit.NSAppearanceNameDarkAqua]
    try:
        app.setAppearance_(AppKit.NSAppearance.appearanceNamed_(names[dark]))
        panel = window.ReviewWindow(tmp_path).build()
        assert panel.appearance() is None
        assert look.dark(panel.contentView()) is dark
        app.setAppearance_(AppKit.NSAppearance.appearanceNamed_(names[not dark]))     # changed while it is open
        assert look.dark(panel.contentView()) is not dark
    finally:
        app.setAppearance_(before)


def test_notes_so_far_says_it_could_not_transcribe(monkeypatch, root):
    folder = _meeting(root, "2026-12-07 10.00 Sync", status="recording")
    monkeypatch.setattr(meetings, "_snapshot", lambda f, scratch: 600.0)
    monkeypatch.setattr(meetings, "transcribe", lambda f, progress=None, report=None: report.update(nothing_heard=True)
                        or [{"s": 0.0, "speaker": "You", "text": "[could not be transcribed]"}])
    monkeypatch.setattr(meetings, "write_notes", lambda *a: pytest.fail("notes written from nothing"))
    assert "couldn't transcribe" in meetings.notes_so_far(folder)


def test_a_call_that_follows_another_without_a_gap_is_shown_by_its_own_name(monkeypatch):
    monkeypatch.setattr(meetings, "_call", {})
    monkeypatch.setattr(meetings, "_rec", {"proc": object(), "in_call": True, "call_over_at": 5.0})
    monkeypatch.setattr(meetings, "guess_title", lambda: "")
    monkeypatch.setattr(meetings, "changed", lambda: None)
    meetings.call_started("zoom.us")
    assert "call_over_at" not in meetings._rec
    meetings._rec["call_over_at"] = 7.0
    meetings.call_started("Google Meet")
    assert meetings._call["app"] == "Google Meet"
    assert meetings._rec["call_over_at"] == 7.0          # the recording was the first call's: the second doesn't keep it going


def test_retry_without_a_name_skips_the_meeting_being_recorded(monkeypatch, tmp_path):
    rows = [{"title": t, "name": f"2026-12-2{n} 10.00 {t}", "status": s, "state": s, "folder": str(tmp_path / t)}
            for n, t, s in ((2, "Now", "recording"), (1, "Older", "failed"))]
    monkeypatch.setattr(meetings, "list_meetings", lambda n: rows)
    monkeypatch.setattr(meetings, "_has_audio", lambda folder: True)
    monkeypatch.setattr(meetings, "_queue", lambda folders: [f for f in folders if f.name != "Now"])
    monkeypatch.setattr(meetings, "_process_and_tell", lambda folder: None)
    assert "'Older'" in meetings.retry()


def test_every_call_app_the_recorder_names_gives_an_untitled_call():
    from pathlib import Path
    swift = (Path(__file__).parents[1] / "launcher/recorder/main.swift").read_text()
    table = swift.split("let meetingApps: [String: String] = [")[1].split("\n]")[0]
    names = set(__import__("re").findall(r': "([^"]+)"', table))
    assert len(names) > 8 and all(meetings._untitled(f"{name} call") for name in names)
    assert not meetings._untitled("Sales call") and not meetings._untitled("Call with Sam")


def test_a_piece_that_cannot_be_read_does_not_lose_the_others(monkeypatch):
    from mint.core import llm
    from mint.tools import video

    def unreadable():
        raise OSError("disk")
    speech = b"\0" * 44 + b"\1\2" * 16000 * 3
    monkeypatch.setattr(video, "_chunks", lambda wav: [unreadable, lambda: (video.CHUNK_SECONDS, speech, True)])
    monkeypatch.setattr(meetings, "speech_segments", lambda samples: [(0.0, 2.0)])
    monkeypatch.setattr(llm, "generate", lambda *a, **k: ('[{"i": 0, "s": 0, "text": "hello"}]', "m"))
    rows = meetings._transcribe_track(None, "{segments}")
    assert [bool(r.get("failed")) for r in rows] == [True, False] and rows[1]["text"] == "hello"
