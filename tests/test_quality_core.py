# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A Mint left running for months: broken files on disk, a model that stops answering, and old files of its own."""

from __future__ import annotations

import json
import os
import sys
import time

import pytest


# --- the memory bank ------------------------------------------------------------------------------------------

@pytest.fixture
def bank(tmp_path, monkeypatch):
    from mint.knowledge import memory
    monkeypatch.setattr(memory, "ROOT", tmp_path)
    monkeypatch.setattr(memory, "BANK", tmp_path / "bank.json")
    monkeypatch.setattr(memory, "LEGACY", tmp_path / "memories.md")
    monkeypatch.setattr(memory, "AUTO_EMBED", False)
    return memory


def test_a_damaged_bank_is_set_aside_not_written_over(bank):
    bank.add_exact("Alex works at Acme")
    bank.BANK.write_text(bank.BANK.read_text()[:-20])              # cut short
    damaged = bank.BANK.read_text()
    bank.add_exact("Sam likes tea")
    kept = [p for p in bank.BANK.parent.glob("bank.json.broken-*")]
    assert [p.read_text() for p in kept] == [damaged]
    assert "Sam likes tea" in bank.BANK.read_text()


def test_a_damaged_bank_comes_back_from_the_last_backup(bank):
    bank.add_exact("Alex works at Acme")
    bank._backup_bank()
    bank.BANK.write_bytes(b"\x00\xff" * 40)
    assert [b["text"] for b in bank.all_blocks()] == ["Alex works at Acme"]


def test_a_bank_that_cannot_be_read_is_not_written_over(bank):
    bank.add_exact("Alex works at Acme")
    before = bank.BANK.read_bytes()
    os.chmod(bank.BANK, 0o000)
    try:
        with pytest.raises(OSError):
            bank.add_exact("Sam likes tea")
    finally:
        os.chmod(bank.BANK, 0o600)
    assert bank.BANK.read_bytes() == before


# --- the summary when no model answers ------------------------------------------------------------------------

def test_a_failing_summary_is_not_retried_at_every_turn(tmp_path, monkeypatch):
    from mint.core import llm
    from mint.knowledge import conversation
    from mint.knowledge.learner import learner
    monkeypatch.setattr(conversation, "HISTORY", tmp_path / "history.jsonl")
    monkeypatch.setattr(conversation, "SUMMARY", tmp_path / "summary.md")
    monkeypatch.setattr(learner, "observe", lambda *a: None)
    asked: list[int] = []

    def no_answer(prompt, *a, **k):
        asked.append(len(prompt))
        raise RuntimeError("no Gemini model answered: 429 PerDay")
    monkeypatch.setattr(llm, "generate", no_answer)
    memory = conversation.Memory()

    def turn():
        memory.add("user", "word " * 400)
        deadline = time.monotonic() + 5
        while memory._working and time.monotonic() < deadline:
            time.sleep(0.01)

    for _ in range(60):
        turn()
    assert len(asked) == 1
    assert memory._pending_chars <= conversation.CATCH_UP_CHARS + 2000       # kept, but not without end
    memory._retry_at = 0.0                                                   # later: tried again
    turn()
    assert len(asked) == 2


# --- databases that are damaged -------------------------------------------------------------------------------

def test_screen_memory_starts_over_from_a_damaged_database(tmp_path):
    from mint.knowledge import screen_memory
    (tmp_path / "memory.db").write_bytes(b"this is not a database " * 300)
    store = screen_memory.Store(tmp_path)
    try:
        store.add({"t": time.time(), "title": "Acme pricing", "text": "plans"})
        assert store.count() == 1
        assert (tmp_path / "memory.db").stat().st_mode & 0o777 == 0o600
    finally:
        store.close()


def test_a_locked_screen_memory_is_not_thrown_away(tmp_path):
    import sqlite3
    from mint.knowledge import screen_memory
    store = screen_memory.Store(tmp_path)
    store.add({"t": time.time(), "title": "Acme pricing", "text": "plans"})
    store.close()
    holder = sqlite3.connect(tmp_path / "memory.db", isolation_level=None)
    holder.execute("PRAGMA locking_mode=EXCLUSIVE")
    holder.execute("BEGIN EXCLUSIVE")
    try:
        with pytest.raises(sqlite3.OperationalError):
            screen_memory.Store(tmp_path, timeout=0.1)
    finally:
        holder.close()
    store = screen_memory.Store(tmp_path)
    assert store.count() == 1
    store.close()


def test_a_damaged_history_index_is_built_again_after_a_restart(tmp_path):
    from mint.knowledge import history_index
    history = tmp_path / "history.jsonl"
    history.write_text(json.dumps({"t": "2026-10-01 10:00", "role": "user", "text": "blue kayak"}) + "\n")
    db = tmp_path / "memory" / "history.db"
    db.parent.mkdir()
    db.write_bytes(b"this is not a database " * 300)
    index = history_index.get(history)
    assert index is not None
    assert index.ingest() == 1


# --- the activity timeline ------------------------------------------------------------------------------------

def test_the_timeline_reads_past_a_damaged_line(tmp_path, monkeypatch):
    from mint.knowledge import timeline
    monkeypatch.setattr(timeline, "PATH", tmp_path / "timeline.jsonl")
    now = round(time.time()) - 600
    good = json.dumps({"t": now, "app": "Notes", "title": "हिन्दी"}, ensure_ascii=False).encode()
    timeline.PATH.write_bytes(good[:-4] + b"\n" + b"[1]\n" + good + b"\n")   # cut inside a letter
    timeline.prune()
    assert [s["app"] for s in timeline.sessions(now - 60, time.time())] == ["Notes"]


def test_the_timeline_survives_a_write_that_fails(monkeypatch):
    from mint.knowledge import timeline

    class Done(BaseException):
        pass
    looks = []

    def pause():
        looks.append(1)
        if len(looks) > 2:
            raise Done

    def full(entry):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(timeline, "_pause", pause)
    monkeypatch.setattr(timeline, "prune", lambda: None)
    monkeypatch.setattr(timeline, "enabled", lambda: True)
    monkeypatch.setattr(timeline, "sample", lambda: {"app": "Notes", "title": "x"})
    monkeypatch.setattr(timeline, "_write", full)
    monkeypatch.setattr(timeline, "_last", {"key": "", "at": 0.0, "url": "", "title": ""})
    with pytest.raises(Done):
        timeline._loop()


# --- old files of Mint's own ----------------------------------------------------------------------------------

def _pyc(prefix, source, tag=None):
    tag = tag or sys.implementation.cache_tag
    path = prefix / str(source.parent).lstrip("/") / f"{source.stem}.{tag}.pyc"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * 10)
    return path


def test_only_bytecode_nothing_uses_is_removed(tmp_path):
    from mint.core import housekeeping
    prefix, code = tmp_path / "pycache", tmp_path / "code dir"
    code.mkdir()
    (code / "here.py").write_text("")
    (code / "a.b.py").write_text("")
    kept = [_pyc(prefix, code / "here.py"), _pyc(prefix, code / "a.b.py")]
    gone = [_pyc(prefix, code / "removed.py"), _pyc(prefix, tmp_path / "old copy" / "here.py"),
            _pyc(prefix, code / "here.py", "cpython-39")]
    stranger = prefix / "notes.txt"
    stranger.write_text("not Mint's")
    outside = tmp_path / "outside"
    linked = _pyc(outside, tmp_path / "removed" / "far.py")
    (prefix / "link").symlink_to(outside)
    assert housekeeping.sweep_bytecode(prefix) == 3
    assert all(p.exists() for p in kept) and not any(p.exists() for p in gone)
    assert stranger.exists() and linked.exists()
    assert not (prefix / str(tmp_path / "old copy").lstrip("/")).exists()     # the emptied folder went too


def test_old_profiles_go_new_and_other_files_stay(tmp_path):
    from mint.core import housekeeping
    old = time.time() - 30 * 86400
    names = ["profile-20261012-174244.txt", "profile-20261208-223203.txt", "profile-notes.txt", "history.jsonl"]
    for name in names:
        (tmp_path / name).write_text("x")
    for name in (names[0], names[2], names[3]):
        os.utime(tmp_path / name, (old, old))
    assert housekeeping.sweep_profiles(tmp_path) == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(names[1:])


def test_bytecode_is_swept_only_in_mints_own_cache_and_once_a_day(tmp_path, monkeypatch):
    from mint.core import config, housekeeping
    swept = []
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(housekeeping, "sweep_bytecode", lambda p: swept.append(p) or 0)
    monkeypatch.setattr(sys, "pycache_prefix", str(tmp_path / "someone-elses"))
    housekeeping.run()
    assert swept == []
    mine = housekeeping.bytecode_folder()
    mine.mkdir(parents=True)
    monkeypatch.setattr(sys, "pycache_prefix", str(mine))
    housekeeping.run()
    housekeeping.run()
    assert swept == [mine]


# --- files the user edits by hand -----------------------------------------------------------------------------

def test_one_skill_file_in_another_encoding_does_not_hide_the_others(tmp_path, monkeypatch):
    from mint.knowledge import skills
    monkeypatch.setattr(skills, "ROOT", tmp_path)
    monkeypatch.setattr(skills, "_seed", lambda: None)
    (tmp_path / "good.md").write_text("---\ntitle: Good\ncreated_by: user\n---\nsteps\n")
    (tmp_path / "old.md").write_bytes("café steps".encode("latin-1"))
    assert [s["name"] for s in skills.all_skills()] == ["good"]
    assert (tmp_path / "old.md").read_bytes() == "café steps".encode("latin-1")


def test_an_odd_byte_in_env_does_not_stop_mint_from_starting(tmp_path, monkeypatch):
    from mint.core import config
    monkeypatch.setattr(config, "__file__", str(tmp_path / "mint" / "core" / "config.py"))
    (tmp_path / ".env").write_bytes(b"# cl\xe9\nMINT_QUALITY_TEST=yes\n")
    monkeypatch.delenv("MINT_QUALITY_TEST", raising=False)
    config._load_dotenv()
    assert os.environ.pop("MINT_QUALITY_TEST") == "yes"


def test_forget_everything_takes_the_copies_of_the_bank_too(bank):
    bank.add_exact("Alex works at Acme")
    for name in ("bank.json.pre-v2-20260101-000000", "bank.json.broken-20260101-000000"):
        (bank.BANK.parent / name).write_text(bank.BANK.read_text())
    bank.clear()
    assert [p.name for p in bank.BANK.parent.glob("bank.*")] == []


def test_records_of_what_was_done_are_private_and_never_grow_for_ever(monkeypatch, tmp_path):
    from mint.core import guard, logs
    monkeypatch.setattr(guard.Path, "home", lambda: tmp_path)
    path = tmp_path / "Library/Application Support/Mint/guard.log"
    path.parent.mkdir(parents=True)
    path.write_text("made by an older version\n")
    path.chmod(0o644)
    guard._audit("asked", "delete 3 files")
    assert "older version" in path.read_text() and "asked: delete 3 files" in path.read_text()
    assert path.stat().st_mode & 0o777 == 0o600
    with path.open("ab") as f:
        f.write(b"x" * logs.LIMIT)
    guard._audit("asked", "again")
    assert path.stat().st_size < 200 and path.with_name("guard.log.1").exists()


def test_the_doctor_reads_an_env_file_with_an_odd_byte(tmp_path, monkeypatch):
    from mint.app import doctor
    env = tmp_path / ".env"
    env.write_bytes(b"# caf\xe9\nGEMINI_API_KEY=abc\n")
    monkeypatch.setattr(doctor, "_env_file", lambda: env)
    assert doctor._in_env_file("GEMINI_API_KEY")
