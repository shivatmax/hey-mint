# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""live.jsonl: the writer (append, bounds, crash-safe partial lines), the reader and the page text."""
import json

import pytest

from mint.tools import meeting_live_log as ll


def raw(folder):
    return (folder / ll.NAME).read_bytes()


def test_append_and_read_back_in_time_order(tmp_path):
    assert ll.append(tmp_path, "Them", 60.0, "Hello Sam. Shall we start?", 10) >= 1
    assert ll.append(tmp_path, "You", 12.0, "Yes please.", 5) == 1
    lines = ll.read(tmp_path)
    assert [(r["who"], r["t"]) for r in lines][0] == ("You", 12.0)
    assert lines[1]["who"] == "Them" and lines[1]["t"] == 60.0
    assert all({"t", "who", "text"} <= set(r) for r in lines)
    assert raw(tmp_path).endswith(b"\n") and (tmp_path / ll.NAME).stat().st_mode & 0o777 == 0o600


def test_nothing_to_write_writes_nothing(tmp_path):
    assert ll.append(tmp_path, "Them", 0, "   ") == 0
    assert ll.append(tmp_path, "Nobody", 0, "hi") == 0
    assert not (tmp_path / ll.NAME).exists() and ll.read(tmp_path) == [] and not ll.exists(tmp_path)


def test_missing_folder_never_raises(tmp_path):
    assert ll.append(tmp_path / "gone", "You", 0, "hi") == 0
    assert ll.read(tmp_path / "gone") == []


def test_long_text_is_cut_into_short_lines_with_spread_times():
    text = " ".join(f"Sentence number {i} goes on for a little while." for i in range(40))
    parts = ll.split_lines(text, 100.0, 40.0)
    assert len(parts) > 3 and all(len(t) <= ll.MAX_LINE_CHARS for _a, t in parts)
    times = [a for a, _t in parts]
    assert times == sorted(times) and times[0] == 100.0 and times[-1] < 140.0
    assert " ".join(t for _a, t in parts).split() == text.split()


def test_short_neighbours_join_and_unbroken_words_are_cut():
    assert [t for _a, t in ll.split_lines("Yes. Okay. Right.", 0)] == ["Yes. Okay. Right."]
    parts = ll.split_lines("x" * 1000, 0)
    assert all(len(t) <= ll.MAX_LINE_CHARS for _a, t in parts) and len(parts) >= 4


def test_a_runaway_chunk_is_capped():
    parts = ll.split_lines("word " * 100_000, 0)
    assert sum(len(t) for _a, t in parts) <= ll.MAX_CHUNK_CHARS + len(parts)


def test_crash_left_a_cut_off_line_next_append_starts_on_a_new_line(tmp_path):
    ll.append(tmp_path, "Them", 1, "First line here.")
    with open(tmp_path / ll.NAME, "ab") as f:
        f.write(b'{"t":5.0,"who":"Th')                      # the process died mid-write
    assert [r["text"] for r in ll.read(tmp_path)] == ["First line here."]     # a reader skips the stump
    ll.append(tmp_path, "You", 9, "Second line here.")
    assert [r["text"] for r in ll.read(tmp_path)] == ["First line here.", "Second line here."]


def test_readers_skip_garbage_and_odd_records(tmp_path):
    good = {"t": 3, "who": "You", "text": "ok"}
    rows = [json.dumps(good), "not json", '{"t":"x","who":"You","text":"a"}', '{"t":1,"who":"Bob","text":"a"}',
            '{"t":1,"who":"You","text":""}', '{"t":-1,"who":"You","text":"neg"}', '{"t":NaN,"who":"You","text":"n"}',
            "[1,2]", '{"t":4,"who":"Them","text":5}', "\xff\xfe"]
    (tmp_path / ll.NAME).write_bytes(("\n".join(rows) + "\n").encode("latin-1", "replace"))
    assert ll.read(tmp_path) == [{"t": 3.0, "who": "You", "text": "ok"}]


def test_the_file_is_bounded_and_keeps_the_newest_lines(tmp_path, monkeypatch):
    monkeypatch.setattr(ll, "MAX_BYTES", 6000)
    for i in range(200):
        ll.append(tmp_path, "Them", float(i), f"line number {i} with some words in it")
    size = (tmp_path / ll.NAME).stat().st_size
    assert size <= 6000 + 200
    lines = ll.read(tmp_path)
    assert lines[-1]["text"].startswith("line number 199") and lines[0]["t"] > 100
    assert all(r["text"].startswith("line number") for r in lines)          # no cut-in-half record survived
    assert not list(tmp_path.glob(".live.jsonl.*"))


def test_read_limit_returns_the_newest(tmp_path):
    for i in range(30):
        ll.append(tmp_path, "You", float(i), f"line {i}")
    assert [r["text"] for r in ll.read(tmp_path, limit=3)] == ["line 27", "line 28", "line 29"]


def test_stamp():
    assert [ll.stamp(s) for s in (0, 5, 65, 3600, 3725, -3)] == ["0:00", "0:05", "1:05", "1:00:00", "1:02:05", "0:00"]


def test_markdown_keeps_the_words_as_said_and_the_page_keeps_markup_inert():
    from mint.ui import data_view
    lines = [{"t": 65, "who": "Them", "text": "Use C# and snake_case, not <script>alert(1)</script> [x](http://evil.test)"}]
    text = ll.markdown(lines, recording=True)
    assert text.startswith("> Live, rough - the full transcript comes after the call.")
    assert "**Them** `1:05`" in text and "C# and snake_case" in text
    page = data_view.markdown_html(text, ())
    assert "<script" not in page and "&lt;script&gt;" in page and "<a " not in page and "snake_case" in page
    after = ll.markdown(lines, recording=False)
    assert "being written" in after and "comes after the call" not in after


def test_markdown_with_no_lines_says_what_to_expect():
    assert "Words appear here" in ll.markdown([], True) and "No live text was kept" in ll.markdown([], False)


@pytest.mark.parametrize("who", ["You", "Them"])
def test_append_returns_the_number_of_lines(tmp_path, who):
    assert ll.append(tmp_path, who, 0, "One. " + "Two words here. " * 40) == len(ll.read(tmp_path))


def test_a_failed_trim_leaves_no_temp_file(tmp_path, monkeypatch):
    monkeypatch.setattr(ll, "MAX_BYTES", 100)
    monkeypatch.setattr(type(tmp_path), "replace", lambda self, target: (_ for _ in ()).throw(OSError("no")))
    assert ll.append(tmp_path, "Them", 1.0, "a line that is longer than the tiny limit of one hundred bytes " * 2) >= 1
    assert (tmp_path / ll.NAME).exists() and not list(tmp_path.glob(".live.jsonl.*"))


def test_chunk_ends_are_kept_for_a_restart(tmp_path):
    ll.append(tmp_path, "Them", 10.0, "Hello there. How are you doing today my friend?", 45.0)
    ll.append(tmp_path, "You", 20.0, "Fine.", 30.0)
    assert ll.last_ends(tmp_path) == {"Them": 55.0, "You": 50.0}
    assert ll.last_ends(tmp_path / "none") == {}
