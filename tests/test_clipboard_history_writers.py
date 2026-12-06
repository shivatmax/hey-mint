# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The clipboard history file has two writers since Mint Lite (Lite's watcher, the full Mint's tools): neither may drop
the other's change, publish a half-written file or delete a picture the other just saved."""
import json
import os
import time
from pathlib import Path

import pytest

try:
    from mint.tools import clipboard as clip_tools
except ImportError:
    from mint import clip_tools


@pytest.fixture(autouse=True)
def store(monkeypatch, tmp_path):
    monkeypatch.setattr(clip_tools, "STORE", tmp_path / "clipboard")
    monkeypatch.setattr(clip_tools, "_loaded", False)
    monkeypatch.setattr(clip_tools, "_hist_stamp", [None])
    monkeypatch.setattr(clip_tools, "HISTORY", [])
    if hasattr(clip_tools, "_known_ids"):
        monkeypatch.setattr(clip_tools, "_known_ids", set())
    return tmp_path / "clipboard"


def _other_process_adds(path: Path, text: str, at: float) -> None:
    rows = json.loads(path.read_text())
    rows.insert(0, {"id": "other-" + text, "at": at, "kind": "text", "text": text, "label": text, "key": text})
    time.sleep(0.01)
    path.write_text(json.dumps(rows))


def test_a_save_keeps_a_row_the_other_process_added_after_this_one_last_read(store):
    clip_tools._load()
    clip_tools._remember({"kind": "text", "text": "one", "label": "one"})
    clip_tools._remember({"kind": "text", "text": "two", "label": "two"})
    path = store / "history.json"
    _other_process_adds(path, "from lite", time.time() + 1)
    # no _load() in between: the delete works from the list it had
    gone = [h["id"] for h in clip_tools.HISTORY if h["text"] == "one"]
    clip_tools.HISTORY[:] = [h for h in clip_tools.HISTORY if h["id"] not in gone]
    clip_tools._save()
    texts = [r["text"] for r in json.loads(path.read_text())]
    assert "from lite" in texts, "the other process's new clip was written over"
    assert "one" not in texts, "this process's delete stands"
    assert texts == sorted(texts, key=lambda t: -next(r["at"] for r in json.loads(path.read_text()) if r["text"] == t))


def test_a_row_the_other_process_deleted_is_not_written_back(store):
    clip_tools._load()
    clip_tools._remember({"kind": "text", "text": "keep", "label": "keep"})
    clip_tools._remember({"kind": "text", "text": "drop", "label": "drop"})
    path = store / "history.json"
    rows = [r for r in json.loads(path.read_text()) if r["text"] != "drop"]
    time.sleep(0.01)
    path.write_text(json.dumps(rows))                                    # the other process deleted "drop"
    clip_tools._remember({"kind": "text", "text": "new", "label": "new"})
    texts = [r["text"] for r in json.loads(path.read_text())]
    assert texts == ["new", "keep"]


def test_each_process_writes_its_own_temp_file(store, monkeypatch):
    clip_tools._load()
    written = []
    real = Path.write_text

    def spy(self, *a, **k):
        written.append(self.name)
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "write_text", spy)
    clip_tools._remember({"kind": "text", "text": "x", "label": "x"})
    temps = [n for n in written if n != "history.json"]
    assert temps and all(str(os.getpid()) in n for n in temps), temps


def test_a_picture_saved_a_moment_ago_is_not_cleaned_up_before_its_row_lands(store):
    clip_tools._load()
    fresh = store / "images" / "just-saved.png"
    fresh.write_bytes(b"png")
    old = store / "images" / "orphan.png"
    old.write_bytes(b"png")
    past = time.time() - 3600
    os.utime(old, (past, past))
    clip_tools._remember({"kind": "text", "text": "x", "label": "x"})
    assert fresh.exists(), "the other process's picture, whose row it has not written yet"
    assert not old.exists(), "a picture nothing points to for long is still cleaned up"
