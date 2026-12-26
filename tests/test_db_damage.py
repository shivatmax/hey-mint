# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A database that opens fine and turns out to be damaged in the middle of a query."""
import json
import sqlite3
import time

from mint.knowledge import history_index, screen_memory


def _spoil(path):
    """The first page (the header and the schema) stays; everything after it is rubbish."""
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    size = path.stat().st_size
    with open(path, "r+b") as f:
        f.seek(4096)
        f.write(b"\x5a" * (size - 4096))


def _row(i):
    return {"t": time.time() - i, "app": "Notes", "title": f"page {i}", "text": f"kayak {i} " * 60, "hash": str(i)}


def test_screen_memory_starts_again_when_a_query_finds_damage(tmp_path):
    store = screen_memory.Store(tmp_path)
    for i in range(200):
        store.add(_row(i))
    store.close()
    _spoil(store.path)
    store = screen_memory.Store(tmp_path)          # opens: the damage is further in
    assert store.search("kayak") == []
    store.add(_row(1))
    assert store.count() == 1
    store.close()


def test_the_watchers_connection_follows_the_new_database(tmp_path):
    watcher = screen_memory.Store(tmp_path)
    for i in range(200):
        watcher.add(_row(i))
    watcher.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    watcher.close()
    watcher = screen_memory.Store(tmp_path)
    watcher.count()
    _spoil(watcher.path)
    tool = screen_memory.Store(tmp_path)
    assert tool.search("kayak") == []              # the tool call replaces the file
    watcher.add(_row(2))
    assert tool.count() == 1                       # and the watcher writes into the new one
    watcher.close()
    tool.close()


def test_history_index_is_built_again_when_a_query_finds_damage(tmp_path):
    history = tmp_path / "history.jsonl"
    stamp = time.strftime("%Y-%m-%d %H:%M")
    history.write_text("".join(json.dumps({"t": stamp, "role": "user", "text": f"the blue kayak number {i} " * 8})
                               + "\n" for i in range(300)))
    index = history_index.HistoryIndex(tmp_path / "history.db", history, tmp_path / "archive")
    assert index.ingest() == 300
    _spoil(index.db)
    assert index.search("kayak")[0]
    assert index.size()[0] == 300
    _spoil(index.db)
    assert len(index.between()) == 300


def test_a_new_screen_memory_opens_while_another_is_making_it(tmp_path, monkeypatch):
    """Two connections turning WAL on at the same moment: SQLite answers "locked" at once, whatever the timeout."""
    busy = [2]

    class Connection(sqlite3.Connection):
        def execute(self, sql, *args):
            if "journal_mode" in sql and busy[0]:
                busy[0] -= 1
                raise sqlite3.OperationalError("database is locked")
            return super().execute(sql, *args)
    connect = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: connect(*a, factory=Connection, **k))
    store = screen_memory.Store(tmp_path)
    store.add(_row(1))
    assert store.count() == 1 and busy == [0]
    store.close()
