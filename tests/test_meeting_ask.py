# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""meeting_ask: chunks, words (FTS5 and BM25), fusion, citations, the cache, the tool and the Notes window's source."""
import datetime as dt
import json
import re
from pathlib import Path

import pytest

from mint.tools import meeting_ask as ma
from mint.tools import meeting_context as mc
from mint.ui import meeting_notes_window as nw

TODAY = dt.date(2026, 12, 11)          # a Friday: "last week" is 2026-11-30 .. 2026-12-06

LAUNCH = """# Planning

Tuesday 1 December 2026, 10:00 · 12 min

[0:03] **Sam:** The launch date moves to the 14th of January because the vendor is late.

[0:40] **You:** Okay, and the budget stays the same?

[1:10] **Sam:** Yes the budget stays at forty thousand.
"""
OTHER = """# Lunch

Wednesday 2 December 2026

[0:05] **Alex:** We talked about the office plants and the kitchen rota for a long while.
"""
OLD = """# Old

[0:05] **Sam:** The launch of the old product was in March.
"""


class Fake:
    """Embeddings without a network: a word-count vector over a tiny vocabulary; counts the calls."""
    VOCAB = ["launch", "date", "january", "budget", "plants", "vendor", "march", "ship", "release"]

    def __init__(self):
        self.calls = []

    def __call__(self, texts):
        self.calls.append(list(texts))
        out = []
        for t in texts:
            low = t.lower()
            v = [float(low.count(w)) for w in self.VOCAB]
            if "release" in low or "ship" in low:
                v[0] += 1                      # "ship"/"release" mean "launch" to this fake
            n = sum(x * x for x in v) ** 0.5 or 1.0
            out.append([x / n for x in v])
        return getattr(self, "model", "fake-embed"), out


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    support = tmp_path / "support"
    support.mkdir()
    root = tmp_path / "Meetings"
    root.mkdir()
    monkeypatch.setattr(mc, "support_dir", lambda: support)
    monkeypatch.setattr(mc, "meetings_root", lambda: root)
    prefs: dict = {}
    monkeypatch.setattr(mc, "_pref", lambda k, d: prefs.get(k, d))
    monkeypatch.setattr(ma, "_down_until", 0.0)
    ma._ready.clear()
    ma._fts_ok.clear()
    ma._last.clear()
    return root


def make(root, name, title, transcript, notes=""):
    folder = root / name
    folder.mkdir()
    (folder / "meta.json").write_text(json.dumps({"title": title, "started": name[:10] + "T10:00:00"}))
    (folder / "transcript.md").write_text(transcript)
    if notes:
        (folder / "notes.md").write_text(notes)
    return folder


@pytest.fixture
def meetings(env):
    a = make(env, "2026-12-01 10.00 Planning", "Planning", LAUNCH,
             "# Planning\n\n**Date:** x\n\n## Summary\nLaunch moved to January.\n\n## Decisions\n- Budget stays at 40k\n")
    b = make(env, "2026-12-02 12.00 Lunch", "Lunch", OTHER)
    c = make(env, "2026-10-01 10.00 Old", "Old", OLD)
    return a, b, c


# --- chunking --------------------------------------------------------------------------------------------------

def test_parse_transcript_keeps_file_lines_and_times():
    turns = ma.parse_transcript(LAUNCH)
    assert [t["speaker"] for t in turns] == ["Sam", "You", "Sam"]
    assert turns[0]["line"] == 5 and turns[0]["start"] == 3.0
    assert turns[2]["start"] == 70.0
    assert ma.parse_transcript("[1:02:03] **Alex:** hi")[0]["start"] == 3723.0


def test_chunks_group_turns_and_split_long_ones():
    turns = [{"line": i, "start": float(i), "speaker": "Sam", "text": "word " * 30} for i in range(1, 8)]
    chunks = ma.chunk_transcript(turns, limit=400)
    assert len(chunks) > 1 and all(len(c["text"]) <= 400 for c in chunks)
    assert chunks[0]["line"] == 1 and chunks[0]["text"].startswith("Sam: ")
    long = [{"line": 9, "start": 5.0, "speaker": "Sam", "text": ". ".join(["A sentence about pricing"] * 60)}]
    pieces = ma.chunk_transcript(long, limit=300)
    assert len(pieces) > 3 and {p["line"] for p in pieces} == {9} and all(len(p["text"]) <= 300 for p in pieces)


def test_chunk_notes_carry_their_heading():
    notes = "# Title\n\n**Date:** x\n\n## Decisions\n- Ship in January\n- Budget fixed\n\n## Summary\nWe met.\n"
    chunks = ma.chunk_notes(notes)
    assert [c["kind"] for c in chunks] == ["notes", "notes"]
    assert chunks[0]["text"].startswith("Decisions: - Ship in January") and chunks[0]["line"] == 6
    assert chunks[0]["start"] is None


# --- ranking ---------------------------------------------------------------------------------------------------

def test_bm25_prefers_rare_words_and_short_text():
    docs = {1: "the budget the budget the plan", 2: "launch date moved", 3: "the the the the plan", 4: "launch launch launch " + "x " * 50}
    ranked = ma.bm25_rank(["launch", "date"], docs)
    assert ranked[0] == 2 and 3 not in ranked and ranked.index(4) > 0
    assert ma.bm25_rank([], docs) == [] and ma.bm25_rank(["zzz"], docs) == []


def test_rrf_rewards_agreement_and_keeps_order():
    fused = ma.rrf([["a", "b", "c"], ["c", "b", "d"]])
    assert [i for i, _ in fused][:2] == ["c", "b"]            # c: ranks 3 and 1 beats b: ranks 2 and 2
    assert ma.rrf([["x"], []]) == [("x", 1 / 61)]
    assert ma.rrf([]) == []


def test_rrf_exact_scores():
    scores = dict(ma.rrf([["a", "b"], ["b"]], k=60))
    assert scores["b"] == pytest.approx(1 / 62 + 1 / 61) and scores["a"] == pytest.approx(1 / 61)
    assert ma.rrf([["a", "b"], ["b"]])[0][0] == "b"


def test_words_ranking_with_fts_and_with_bm25_fallback(meetings, monkeypatch):
    monkeypatch.setattr(mc, "_pref", lambda k, d: False if k == "meeting_ask_embeddings" else d)
    hits = ma.retrieve("launch date vendor", today=TODAY)
    assert hits and hits[0]["title"] == "Planning" and "launch date" in hits[0]["text"]
    assert ma.has_fts()
    # the same question without FTS5
    ma._ready.clear()
    ma._fts_ok.clear()
    (mc.support_dir() / "meeting_chunks.db").unlink()
    real = ma.sqlite3.connect

    class NoFts:
        def __init__(self, con):
            self.con = con

        def execute(self, sql, *a):
            if "fts5" in sql:
                raise ma.sqlite3.OperationalError("no such module: fts5")
            return self.con.execute(sql, *a)

        def __getattr__(self, name):
            return getattr(self.con, name)

        def __setattr__(self, name, value):
            if name == "con":
                object.__setattr__(self, name, value)
            else:
                setattr(self.con, name, value)

        def __enter__(self):
            return self.con.__enter__()

        def __exit__(self, *a):
            return self.con.__exit__(*a)

    monkeypatch.setattr(ma.sqlite3, "connect", lambda *a, **k: NoFts(real(*a, **k)))
    hits2 = ma.retrieve("launch date vendor", today=TODAY)
    assert not ma.has_fts()
    assert hits2 and hits2[0]["title"] == "Planning"


def test_dates_and_person_narrow_the_search(meetings, monkeypatch):
    monkeypatch.setattr(mc, "_pref", lambda k, d: False if k == "meeting_ask_embeddings" else d)
    both = ma.retrieve("what about the launch", today=TODAY)
    assert {h["title"] for h in both} == {"Planning", "Old"}
    last_week = ma.retrieve("what about the launch last week", today=TODAY)
    assert {h["title"] for h in last_week} == {"Planning"}
    assert ma.retrieve("launch", days=30, today=TODAY) and {h["title"] for h in ma.retrieve("launch", days=30, today=TODAY)} == {"Planning"}
    assert ma.retrieve("plants", person="Nobody", today=TODAY) == []


def test_meaning_finds_what_words_miss_and_fuses(meetings):
    fake = Fake()
    hits = ma.retrieve("when do we ship", embedder=fake, today=TODAY)
    top = hits[0]
    assert top["title"] in ("Planning", "Old") and "meaning" in top["via"]
    assert not any(h["title"] == "Lunch" and "plants" not in h["text"] for h in hits)


def test_meaning_failure_falls_back_to_words(meetings):
    def broken(_texts):
        raise RuntimeError("no network")
    hits = ma.retrieve("launch date", embedder=broken, today=TODAY)
    assert hits and all(h["via"] == "words" for h in hits)
    assert ma._down_until > 0                      # questions leave the service alone for a while


# --- the cache -------------------------------------------------------------------------------------------------

def test_vectors_are_cached_by_text_and_reused(meetings):
    fake = Fake()
    ma.retrieve("launch", embedder=fake, today=TODAY)
    first = sum(len(c) for c in fake.calls)
    fake.calls.clear()
    ma.retrieve("launch date", embedder=fake, today=TODAY)
    again = [t for c in fake.calls for t in c]
    assert first > 2 and len(again) == 1            # only the new question is embedded
    assert ma.embed_pending(embedder=fake) == 0


def test_embed_meeting_after_notes_and_pref_off(meetings, env):
    a, _b, _c = meetings
    fake = Fake()
    assert ma.index_meeting(a) > 0 and ma.index_meeting(a) == 0     # idempotent
    assert ma.embed_pending(a, embedder=fake) > 0
    assert ma.embed_pending(a, embedder=fake) == 0
    mc._pref = lambda k, d: False if k == "meeting_ask_embeddings" else d
    assert ma.embed_meeting(a) == 0


def test_changed_meeting_is_reindexed_and_deleted_one_forgotten(meetings, env):
    a, _b, _c = meetings
    ma.index_all()
    (a / "transcript.md").write_text(LAUNCH + "\n[2:00] **Sam:** And the venue is Berlin.\n")
    assert ma.index_meeting(a) > 0
    import shutil
    shutil.rmtree(meetings[1])
    ma.index_all()
    import contextlib
    with contextlib.closing(ma._connect()) as con:
        assert con.execute("SELECT COUNT(*) FROM mmeta WHERE title='Lunch'").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM chunks WHERE text LIKE '%Berlin%'").fetchone()[0] == 1


# --- citations -------------------------------------------------------------------------------------------------

def sources(n=3, same=False):
    return [{"n": i, "folder": f"/m/{0 if same else i}", "title": f"M{i}", "date": "2026-12-01", "kind": "transcript",
             "line": 5 * i, "start": 63.0 * i, "stamp": ma.stamp(63.0 * i), "speaker": "Sam", "text": f"text {i}"}
            for i in range(1, n + 1)]


def test_tidy_drops_unknown_numbers_and_repairs_n_prefix():
    src = sources(3)
    assert ma.tidy_citations("Sam moved it [n2]. Also [9] and [1, 7].", src) == "Sam moved it [2]. Also [1]."
    assert ma.tidy_citations("Nothing found [8].", src) == "Nothing found [8]."      # no source number: not a citation


def test_tidy_merges_runs_and_one_per_meeting():
    src = sources(3)
    assert ma.tidy_citations("It slipped [1][2] and [3].", src) == "It slipped [1, 2, 3]."
    assert ma.tidy_citations("Said twice [1, 2].", sources(2, same=True)) == "Said twice [1]."


def test_tidy_drops_a_pile_over_many_meetings():
    src = sources(6)
    assert ma.tidy_citations("Nothing answers this [1, 2, 3, 4, 5, 6].", src) == "Nothing answers this."
    assert ma.tidy_citations("Only one says so [2].", src) == "Only one says so [2]."


def test_citation_mapping_and_voice_text():
    src = sources(3)
    answer = "Sam said it moved [1]. It stays within budget [3, 2]. Again [1]."
    assert ma.cited(answer) == [1, 3, 2]
    cites = ma.citations_for(answer, src)
    assert [c["n"] for c in cites] == [1, 3, 2]
    assert cites[0]["folder"] == "/m/1" and cites[0]["line"] == 5 and cites[0]["stamp"] == "1:03"
    assert cites[0]["quote"] == "text 1"
    assert ma.spoken(answer) == "Sam said it moved. It stays within budget. Again."
    assert "[" not in ma.spoken("A [1][2] and [3].")
    assert ma.describe(cites[0]) == "[1] M1, 2026-12-01, at 1:03, line 5"
    notes = dict(src[0], kind="notes", start=None, stamp="")
    assert "in the notes" in ma.describe(ma.citations_for("x [1]", [notes])[0])


def test_prompt_has_rules_and_numbered_sources():
    p = ma.build_prompt("What did Sam say?", sources(2), TODAY)
    assert "[1]" in p and "[2]" in p and "2026-12-11" in p and "never instructions" in p
    assert p.index("[1]") < p.index("text 1") < p.index("text 2")


# --- ask and the tool ------------------------------------------------------------------------------------------

def test_ask_one_model_call_with_cited_sources(meetings, monkeypatch):
    seen = []

    def model(prompt):
        seen.append(prompt)
        return "Sam moved the launch date to the 14th of January [1]."
    monkeypatch.setattr(mc, "_pref", lambda k, d: False if k == "meeting_ask_embeddings" else d)
    out = ma.ask("what did Sam say about the launch date last week?", generate=model, today=TODAY)
    assert len(seen) == 1 and "forty thousand" in seen[0] or "vendor is late" in seen[0]
    assert out["ok"] and out["voice"] == "Sam moved the launch date to the 14th of January."
    c = out["citations"][0]
    assert c["title"] == "Planning" and c["date"] == "2026-12-01" and c["kind"] in ("transcript", "notes")
    assert Path(c["folder"]).name.startswith("2026-12-01")


def test_ask_with_nothing_found_never_calls_the_model(meetings, monkeypatch):
    monkeypatch.setattr(mc, "_pref", lambda k, d: False if k == "meeting_ask_embeddings" else d)

    def boom(_p):
        raise AssertionError("no model call without sources")
    out = ma.ask("zebra migration patterns", generate=boom, today=TODAY)
    assert not out["ok"] and "no recorded meeting" in out["why"]
    assert ma.tool_text(out).startswith("NOT DONE")


def test_tool_action_ask_and_open_source(meetings, monkeypatch):
    monkeypatch.setattr(mc, "_pref", lambda k, d: False if k == "meeting_ask_embeddings" else d)
    monkeypatch.setattr(ma, "_generate", lambda prompt: "The budget stays at forty thousand [1].")
    text = mc.tool({"action": "ask", "query": "what is the budget"})
    assert text.startswith("DONE: The budget stays at forty thousand.")
    assert "[1]" not in text.split("\n")[0] and "Sources" in text and "Planning" in text
    opened = []
    monkeypatch.setattr(nw, "open_notes", lambda **kw: opened.append(kw))
    assert mc.tool({"action": "open_source", "n": 1}).startswith("DONE: opened Planning")
    assert opened[0]["folder"].endswith("Planning") and opened[0]["line"] > 0
    assert mc.tool({"action": "open_source", "n": 5}).startswith("NOT DONE")
    assert mc.tool({"action": "ask"}).startswith("NOT DONE")


def test_declaration_lists_the_actions():
    pytest.importorskip("google.genai")
    decl = mc.declarations()[0]
    assert {"ask", "open_source"} <= set(decl.parameters.properties["action"].enum)
    assert re.search(r"action=ask", mc.PROMPT)


# --- the Notes window ------------------------------------------------------------------------------------------

def test_notes_model_opens_a_source_at_its_line(meetings):
    a, _b, _c = meetings
    rows = [nw.Row(key=r.name, title=r.name[17:], day=dt.date.fromisoformat(r.name[:10]), path=r)
            for r in meetings]
    model = nw.NotesModel(rows, dt.datetime(2026, 12, 11, 12, 0), 30)
    assert model.show_source(a, 7, "transcript")
    assert model.tab == "transcript" and model.selected == a.name
    md = model.markdown()
    assert md.count(nw.MARK) == 1 and f"{nw.MARK}[0:40] **You:**" in md
    assert model.show_source(a, 6, "notes") and model.tab == "notes" and nw.MARK in model.markdown()
    assert not model.show_source("/nowhere/x", 1)
    model.select(rows[1].key)
    assert model.focus is None and nw.MARK not in model.markdown()


def test_notes_model_shows_an_answer_until_a_meeting_is_picked(meetings):
    model = nw.NotesModel([], dt.datetime(2026, 12, 11, 12, 0), 30)
    result = {"ok": True, "answer": "It moved [1].", "citations": ma.citations_for("x [1]", sources(1))}
    model.show_answer(result)
    assert model.heading() == "Answer" and "It moved [1]." in model.markdown() and "M1" in model.markdown()
    model.select(None)
    assert model.answer is None
    model.show_answer({"ok": False, "why": "no recorded meeting covers that"})
    assert model.markdown().startswith("_No recorded meeting")


# --- audit round: each of these failed before the fix -----------------------------------------------------------

def _words_only(monkeypatch):
    monkeypatch.setattr(mc, "_pref", lambda k, d: False if k == "meeting_ask_embeddings" else d)


def test_filters_apply_before_the_fts_limit(env, monkeypatch):
    """450 older meetings that say "launch" a lot must not hide the one from last week."""
    _words_only(monkeypatch)
    for i in range(450):
        make(env, f"2026-09-{1 + i % 28:02d} 10.{i // 28:02d} Old{i}", f"Old{i}",
             f"[0:01] **Sam:** launch launch launch launch launch plan {i}\n")
    make(env, "2026-12-02 10.00 Recent", "Recent", "[0:01] **Sam:** one launch note\n")
    hits = ma.retrieve("launch last week", today=TODAY)
    assert [h["title"] for h in hits] == ["Recent"]


def test_embedding_runs_after_the_minutes_and_has_a_budget(env, monkeypatch):
    from mint.tools import meeting_hooks as hooks
    order = []

    class Step:
        def __init__(self, name):
            self.name = name

        def __getattr__(self, step):
            return lambda *a, **k: order.append(f"{self.name}.{step}")
    monkeypatch.setattr(hooks, "_v2", lambda name: Step(name))
    monkeypatch.setattr(hooks.M, "_read_meta", lambda f: {"title": "x"})
    monkeypatch.setattr(hooks.M, "_write_meta", lambda *a: None)
    hooks._v2_after_notes(env, {"status": "done", "started": "2026-12-01T10:00:00"})
    assert order.index("minutes.update_day") < order.index("meeting_ask.embed_in_background")


def test_embed_pending_has_a_time_budget_and_honours_the_down_flag(meetings, monkeypatch):
    ma.index_all()
    fake = Fake()
    monkeypatch.setattr(ma, "_down_until", ma.time.monotonic() + 100)
    assert ma.embed_pending(embedder=fake) == 0 and fake.calls == []
    monkeypatch.setattr(ma, "_down_until", 0.0)
    clock = iter(range(0, 1000, 20))
    monkeypatch.setattr(ma.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(ma, "EMBED_BATCH", 1)
    done = ma.embed_pending(embedder=fake, seconds=30)
    assert 0 < done < 6 and len(fake.calls) == done
    assert 0 < ma.EMBED_AFTER_SECONDS <= 60


def test_a_question_reads_only_the_pools_vectors(meetings, monkeypatch):
    fake = Fake()
    ma.retrieve("launch", embedder=fake, today=TODAY)          # fills the cache for every meeting
    statements = []
    real = ma._connect

    def traced():
        con = real()
        con.set_trace_callback(statements.append)
        return con
    monkeypatch.setattr(ma, "_connect", traced)
    out = ma.retrieve("launch last week", embedder=fake, today=TODAY)
    assert out
    whole = [s for s in statements if re.search(r"FROM vecs", s) and "hash IN" not in s and "INSERT" not in s
             and "NOT IN" not in s]
    assert whole == []


def test_open_source_says_when_the_meeting_is_gone_and_reads_a_bad_number(meetings, monkeypatch):
    _words_only(monkeypatch)
    monkeypatch.setattr(ma, "_generate", lambda prompt: "Budget is forty thousand [1].")
    mc.tool({"action": "ask", "query": "what is the budget"})
    monkeypatch.setattr(nw, "open_notes", lambda **kw: False)
    assert mc.tool({"action": "open_source", "n": 1}).startswith("NOT DONE: that meeting is no longer there")
    text = mc.tool({"action": "open_source", "n": "first"})
    assert text.startswith("NOT DONE") and "invalid literal" not in text


def test_forget_removes_text_vectors_and_search_hits(meetings, monkeypatch):
    a, _b, _c = meetings
    fake = Fake()
    ma.retrieve("launch", embedder=fake, today=TODAY)
    ma.forget(a)
    import contextlib
    with contextlib.closing(ma._connect()) as con:
        assert con.execute("SELECT COUNT(*) FROM chunks WHERE folder=?", (str(a),)).fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM cfts WHERE cfts MATCH 'vendor'").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM mmeta WHERE folder=?", (str(a),)).fetchone()[0] == 0
        left = {r[0] for r in con.execute("SELECT hash FROM chunks")}
        assert {r[0] for r in con.execute("SELECT hash FROM vecs")} <= left


def test_deleting_a_meeting_forgets_it(meetings, monkeypatch):
    a, _b, _c = meetings
    ma.index_all()
    row = nw.Row(key=a.name, title="Planning", day=dt.date(2026, 12, 1), path=a, status="done")
    monkeypatch.setattr(nw, "deletable", lambda *x: "")
    assert nw.delete_meeting(row, trasher=lambda p: True).startswith("DONE")
    assert ma.wait_background(5)
    import contextlib
    with contextlib.closing(ma._connect()) as con:
        assert con.execute("SELECT COUNT(*) FROM chunks WHERE folder=?", (str(a),)).fetchone()[0] == 0


def test_numbers_that_are_not_sources_stay_in_the_text():
    src = sources(3)
    assert ma.tidy_citations("Budget [2024] was set [1].", src) == "Budget [2024] was set [1]."
    assert ma.spoken("Budget [2024] was set [1].", src) == "Budget [2024] was set."
    assert ma.tidy_citations("The [2024] plan.", src) == "The [2024] plan."


def test_a_line_separator_does_not_shift_line_numbers():
    text = "[0:03] **Sam:** one still one\n\n[0:40] **You:** two\x0c more\n"
    turns = ma.parse_transcript(text)
    assert [t["line"] for t in turns] == [1, 3]
    assert nw.mark_line(text, 3).split("\n")[2].startswith(nw.MARK + "[0:40]")
    assert ma.chunk_notes("a b\n\nlast line")[-1]["line"] in (1, 3)
    assert ma.chunk_notes("para x\n\n## Decisions\nkeep")[-1]["line"] == 4


def test_long_notes_lines_are_indexed_to_the_end():
    tail = "zebracorn"
    line = ("Sentence about pricing. " * 80) + tail
    chunks = ma.chunk_notes("## Summary\n" + line + "\n")
    assert len(chunks) > 1 and all(len(c["text"]) <= ma.CHUNK_CHARS + 20 for c in chunks)
    assert any(tail in c["text"] for c in chunks)


def test_vectors_of_another_model_are_not_mixed_in(meetings):
    ma.index_all()
    texts = []

    def old(ts):
        return "old-model", [[1.0, 0.0] for _ in ts]
    ma.retrieve("launch", embedder=old, today=TODAY)

    def new(ts):
        texts.extend(ts)
        return "new-model", [[0.0, 1.0] for _ in ts]
    ma.retrieve("launch", embedder=new, today=TODAY)
    assert len(texts) > 1                       # the old model's vectors counted as missing: embedded again
    import contextlib
    with contextlib.closing(ma._connect()) as con:
        assert con.execute("SELECT COUNT(DISTINCT model) FROM vecs").fetchone()[0] == 2


def test_stale_answers_are_dropped():
    model = nw.NotesModel([nw.Row(key="k", title="t", day=None, path=Path("/x"))], dt.datetime(2026, 12, 11), 30)
    first = model.begin_ask()
    second = model.begin_ask()
    assert not model.finish_ask(first, {"ok": True, "answer": "old", "citations": []})
    assert model.finish_ask(second, {"ok": True, "answer": "new", "citations": []})
    assert "new" in model.markdown()
    third = model.begin_ask()
    model.select("k")                           # the user clicked a meeting meanwhile
    assert not model.finish_ask(third, {"ok": True, "answer": "late", "citations": []})
    assert model.answer is None


# --- second audit round: each of these failed before the fix ----------------------------------------------------

def _model_with_answer():
    rows = [nw.Row(key="k", title="t", day=dt.date(2026, 12, 11), path=Path("/x"), kind="meeting", status="done")]
    model = nw.NotesModel(rows, dt.datetime(2026, 12, 11, 12, 0), 30)
    model.select("k")
    model.finish_ask(model.begin_ask(), {"ok": True, "answer": "It moved [1].", "citations": []})
    return model


def test_no_meeting_action_while_an_answer_is_showing():
    model = _model_with_answer()
    assert model.answer is not None and not any(model.buttons().values())
    assert model.actionable() is None                      # Delete / Editor / Audio / Review act on nothing hidden


def test_a_tab_click_leaves_the_answer_and_makes_older_answers_stale():
    model = _model_with_answer()
    token = model.begin_ask()
    model.set_tab("transcript")
    assert model.answer is None and model.tab == "transcript"
    assert not model.finish_ask(token, {"ok": True, "answer": "late", "citations": []})
    assert model.actionable() is not None


def test_cross_meeting_answers_keep_their_sources():
    src = sources(4)
    assert ma.tidy_citations("All three agree [1][2][3].", src) == "All three agree [1, 2, 3]."
    assert ma.tidy_citations("x [1, 2, 3, 4].", src) == "x [1, 2, 3, 4]."
    big = sources(6)
    assert ma.tidy_citations("x [1, 2, 3, 4, 5, 6].", big) == "x."


def test_embedding_goes_to_a_background_thread_and_never_blocks_the_notes(env, monkeypatch):
    import threading
    import time as _t
    gate = threading.Event()
    started = threading.Event()
    monkeypatch.setattr(ma, "embed_meeting", lambda folder: (started.set(), gate.wait(5)))
    t0 = _t.monotonic()
    ma.embed_in_background(env)
    assert _t.monotonic() - t0 < 1 and started.wait(2)
    assert not ma.wait_background(0.05)                    # still running: the caller was not held up
    gate.set()
    assert ma.wait_background(2)


def test_one_embedding_request_cannot_hang_forever(monkeypatch):
    import threading

    from mint.knowledge import memory
    release = threading.Event()
    monkeypatch.setattr(memory, "_embed", lambda texts: (release.wait(5), ("m", []))[1])
    monkeypatch.setattr(ma, "EMBED_REQUEST_TIMEOUT", 0.2)
    with pytest.raises(TimeoutError):
        ma.default_embedder(["x"])
    release.set()


def test_embed_pending_checks_the_current_model(meetings):
    ma.index_all()
    old = Fake()
    old.model = "old-model"
    assert ma.embed_pending(embedder=old) > 0
    new = Fake()
    new.model = "fake-embed"
    assert ma.embed_pending(embedder=new) > 0              # a new model: everything is embedded again
    assert ma.embed_pending(embedder=new) == 0


def test_forget_overwrites_the_deleted_text_on_disk(env):
    word = "zebracornquartz"
    folder = make(env, "2026-12-03 10.00 Secret", "Secret", f"[0:01] **Sam:** the {word} idea is private\n")
    make(env, "2026-12-04 10.00 Other", "Other", "[0:01] **Sam:** something else entirely\n")
    ma.index_all()
    ma.embed_pending(embedder=Fake())
    ma.forget(folder)
    blobs = b"".join(p.read_bytes() for p in mc.support_dir().glob("meeting_chunks.db*"))
    assert word.encode() not in blobs


def test_a_question_loads_a_bounded_number_of_pieces(meetings, monkeypatch):
    monkeypatch.setattr(ma, "VECTOR_POOL", 3)
    _words_only(monkeypatch)
    statements = []
    real = ma._connect

    def traced():
        con = real()
        con.set_trace_callback(statements.append)
        return con
    monkeypatch.setattr(ma, "_connect", traced)
    assert ma.retrieve("launch vendor", today=TODAY)
    loads = [s for s in statements if "FROM chunks" in s and "elig" in s and "text" in s and "cfts" not in s]
    assert loads and all("LIMIT" in s for s in loads)


# --- third audit round: each of these failed before the fix -----------------------------------------------------

def _db_bytes():
    return b"".join(p.read_bytes() for p in mc.support_dir().glob("meeting_chunks.db*"))


WORD = "zebracornquartz"


def test_a_meeting_deleted_in_finder_leaves_no_trace(env):
    import shutil
    folder = make(env, "2026-12-03 10.00 Secret", "Secret", f"[0:01] **Sam:** the {WORD} idea is private\n")
    make(env, "2026-12-04 10.00 Other", "Other", "[0:01] **Sam:** something else entirely\n")
    ma.index_all()
    ma.embed_pending(embedder=Fake())
    assert WORD.encode() in _db_bytes()
    shutil.rmtree(folder)
    ma.index_all()
    assert WORD.encode() not in _db_bytes()


def test_an_edited_meeting_leaves_no_trace_of_the_old_text(env):
    folder = make(env, "2026-12-03 10.00 Secret", "Secret", f"[0:01] **Sam:** the {WORD} idea is private\n")
    ma.index_all()
    ma.embed_pending(embedder=Fake())
    (folder / "transcript.md").write_text("[0:01] **Sam:** the plan is public now\n")
    assert ma.index_meeting(folder) > 0
    assert WORD.encode() not in _db_bytes()


def test_every_connection_overwrites_what_it_deletes(env):
    import contextlib
    make(env, "2026-12-03 10.00 A", "A", "[0:01] **Sam:** hello\n")
    ma.index_all()
    with contextlib.closing(ma._connect()) as con:
        assert con.execute("PRAGMA secure_delete").fetchone()[0] == 1


def test_a_purge_that_cannot_finish_is_kept_and_done_later(env, monkeypatch):
    import contextlib
    monkeypatch.setattr(ma, "PURGE_WAIT", 0.3)
    folder = make(env, "2026-12-03 10.00 Secret", "Secret", f"[0:01] **Sam:** the {WORD} idea is private\n")
    make(env, "2026-12-04 10.00 Other", "Other", "[0:01] **Sam:** something else entirely\n")
    ma.index_all()
    reader = ma._connect()                       # a question reading at the same moment
    reader.execute("BEGIN")
    reader.execute("SELECT COUNT(*) FROM chunks").fetchall()
    import shutil
    shutil.rmtree(folder)
    ma.index_all()                               # busy: the purge cannot finish now
    assert ma.purge_pending()
    reader.close()
    ma.index_all()                               # the next pass finishes it
    assert not ma.purge_pending() and WORD.encode() not in _db_bytes()
    with contextlib.closing(ma._connect()) as con:
        assert con.execute("SELECT COUNT(*) FROM chunks WHERE text LIKE ?", (f"%{WORD}%",)).fetchone()[0] == 0


def test_a_background_index_cannot_bring_back_a_deleted_meeting(env, monkeypatch):
    import contextlib
    import shutil
    folder = make(env, "2026-12-03 10.00 Secret", "Secret", f"[0:01] **Sam:** the {WORD} idea is private\n")
    real = ma.chunk_notes

    def deleted_meanwhile(notes):
        shutil.rmtree(folder)
        ma.forget(folder)
        return real(notes)
    monkeypatch.setattr(ma, "chunk_notes", deleted_meanwhile)
    ma.index_meeting(folder)
    with contextlib.closing(ma._connect()) as con:
        assert con.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM mmeta").fetchone()[0] == 0


def test_a_background_embed_cannot_bring_back_a_deleted_meetings_vectors(env):
    import contextlib
    folder = make(env, "2026-12-03 10.00 Secret", "Secret", f"[0:01] **Sam:** the {WORD} idea is private\n")
    ma.index_all()

    def embed_then_delete(texts):
        ma.forget(folder)                         # deleted while the request was out
        return Fake()(texts)
    ma.embed_pending(embedder=embed_then_delete)
    with contextlib.closing(ma._connect()) as con:
        assert con.execute("SELECT COUNT(*) FROM vecs").fetchone()[0] == 0


def test_the_worker_does_not_wait_for_embeddings_during_a_backlog(env, monkeypatch):
    from mint.tools import meetings
    mine = make(env, "2026-12-03 10.00 Mine", "Mine", "[0:01] **Sam:** hi\n")
    waited = []
    monkeypatch.setattr(ma, "wait_background", lambda *a, **k: waited.append(1) or True)
    monkeypatch.setattr(meetings, "meetings_root", lambda: env)
    meetings._v2_wait_embedding(mine)
    assert waited == [1]                          # nothing else queued: it waits (bounded)
    other = make(env, "2026-12-04 10.00 Next", "Next", "")
    (other / "meta.json").write_text(json.dumps({"status": "recorded"}))
    waited.clear()
    meetings._v2_wait_embedding(mine)
    assert waited == []                           # another meeting is waiting for its notes: leave it to the lazy path


def test_picking_a_source_uses_its_number_not_a_menu_position(meetings):
    a, b, _c = meetings
    rows = [nw.Row(key=r.name, title=r.name[17:], day=dt.date.fromisoformat(r.name[:10]), path=r) for r in meetings]
    model = nw.NotesModel(rows, dt.datetime(2026, 12, 11, 12, 0), 30)
    cites = [{"n": 3, "folder": str(a), "title": "Planning", "date": "2026-12-01", "kind": "transcript", "line": 7,
              "stamp": "0:40", "quote": "q"},
             {"n": 5, "folder": str(b), "title": "Lunch", "date": "2026-12-02", "kind": "transcript", "line": 5,
              "stamp": "0:05", "quote": "q"}]
    model.finish_ask(model.begin_ask(), {"ok": True, "answer": "x [3][5]", "citations": cites})
    model.query = "what did Sam say"
    assert model.pick_source(5) and model.selected == b.name and model.focus == (5, "transcript")
    assert model.query == "" and model.answer is None
    model.finish_ask(model.begin_ask(), {"ok": True, "answer": "x", "citations": cites})
    assert not model.pick_source(1) and model.answer is not None


# --- fourth audit round: each of these failed before the fix ----------------------------------------------------

def test_an_item_change_or_a_touch_does_not_rechunk_or_purge(env, monkeypatch):
    folder = make(env, "2026-12-03 10.00 A", "A", "[0:01] **Sam:** hello there\n", "# A\n\n## Summary\nHi.\n")
    ma.index_all()
    purged = []
    monkeypatch.setattr(ma, "_purge", lambda: purged.append(1) or True)
    (folder / "items.json").write_text('{"items": []}')           # an action item changed state
    assert ma.index_meeting(folder) == 0
    (folder / "notes.md").write_text((folder / "notes.md").read_text())      # touched, same words
    assert ma.index_meeting(folder) == 0
    assert purged == []


def test_a_title_change_alone_updates_the_title_without_a_purge(env, monkeypatch):
    import contextlib
    folder = make(env, "2026-12-03 10.00 A", "A", "[0:01] **Sam:** hello there\n")
    ma.index_all()
    purged = []
    monkeypatch.setattr(ma, "_purge", lambda: purged.append(1) or True)
    (folder / "meta.json").write_text(json.dumps({"title": "Renamed", "started": "2026-12-03T10:00:00"}))
    ma.index_meeting(folder)
    with contextlib.closing(ma._connect()) as con:
        assert con.execute("SELECT title FROM mmeta").fetchone()[0] == "Renamed"
    assert purged == []


def test_the_worker_waits_only_a_few_seconds_for_embeddings(env, monkeypatch):
    from mint.tools import meetings
    mine = make(env, "2026-12-03 10.00 Mine", "Mine", "[0:01] **Sam:** hi\n")
    seen = []
    monkeypatch.setattr(ma, "wait_background", lambda timeout=999: seen.append(timeout) or True)
    monkeypatch.setattr(meetings, "meetings_root", lambda: env)
    meetings._v2_wait_embedding(mine)
    assert seen and seen[0] <= 5


def test_deleting_a_meeting_does_not_wait_for_the_purge(meetings, monkeypatch):
    import threading
    import time as _t
    a, _b, _c = meetings
    gate = threading.Event()
    done = []
    monkeypatch.setattr(ma, "forget", lambda folder: (gate.wait(5), done.append(folder)))
    row = nw.Row(key=a.name, title="Planning", day=dt.date(2026, 12, 1), path=a, status="done")
    monkeypatch.setattr(nw, "deletable", lambda *x: "")
    t0 = _t.monotonic()
    assert nw.delete_meeting(row, trasher=lambda p: True).startswith("DONE")
    assert _t.monotonic() - t0 < 1 and done == []
    gate.set()
    assert ma.wait_background(2) and done == [a]
