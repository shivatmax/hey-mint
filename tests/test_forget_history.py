# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Forget conversation history forgets everything drawn from it: the log, its archive, the summary, the search
index, the memory bank (facts, embeddings, backups, the first flat file) and helpers' notes. Skills stay."""
try:
    from mint.knowledge import conversation as memory_module
    from mint.knowledge import history_index
    from mint.knowledge import memory as membank
except ImportError:
    from mint import history_index, membank, memory as memory_module


def test_forget_clears_every_copy_of_the_conversation(monkeypatch, tmp_path):
    root = tmp_path / "Mint"
    (root / "memory" / "backups").mkdir(parents=True)
    history = root / "history.jsonl"
    monkeypatch.setattr(memory_module, "HISTORY", history)
    monkeypatch.setattr(memory_module, "SUMMARY", root / "summary.md")
    monkeypatch.setattr(memory_module, "_state_path", lambda: root / "memory" / "state.json")
    logs = tmp_path / "Logs"
    (logs / "results").mkdir(parents=True)
    monkeypatch.setattr(memory_module, "forgotten_files",
                        lambda: [root / "agents-experience.jsonl", logs / "tools.log"])
    monkeypatch.setattr(memory_module, "forgotten_folders",
                        lambda: [memory_module.archive_dir(), logs / "results"])
    monkeypatch.setattr(membank, "BANK", root / "memory" / "bank.json")
    monkeypatch.setattr(membank, "LEGACY", root / "memories.md")
    monkeypatch.setattr(history_index, "reset", lambda history=None: None)

    said = '{"t": "2026-12-04 10:00", "role": "user", "text": "my sister lives in Pune"}\n'
    history.write_text(said)
    (root / "summary.md").write_text("sister in Pune")
    (root / "memory" / "state.json").write_text("{}")
    (root / "history-archive").mkdir()
    (root / "history-archive" / "history-20261101.jsonl").write_text(said)
    (root / "memory" / "history.db").write_text("index")
    (root / "memory" / "history.db-wal").write_text("index")
    for name in ("bank.json", "MEMORY.md", "vectors.json", "changes.jsonl", "tidied.json"):
        (root / "memory" / name).write_text("sister in Pune")
    (root / "memory" / "backups" / "bank-20261010.json").write_text("sister in Pune")
    (root / "memories.md").write_text("- sister in Pune")
    (root / "agents-experience.jsonl").write_text("sister in Pune")
    (logs / "tools.log").write_text("sister in Pune")
    (logs / "results" / "big.txt").write_text("sister in Pune")
    skill = root / "skills" / "mail" / "send.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("how to send mail")

    memory_module.Memory.clear(memory_module.memory)

    left = sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*") if p.is_file())
    assert left == ["Mint/skills/mail/send.md"], left
    assert membank._load() == []                       # the first flat file can't bring the facts back


def test_a_summary_running_when_forget_is_pressed_writes_nothing(monkeypatch, tmp_path):
    import threading
    try:
        from mint.core import llm
    except ImportError:
        from mint import llm
    monkeypatch.setattr(memory_module, "SUMMARY", tmp_path / "summary.md")
    monkeypatch.setattr(memory_module, "HISTORY", tmp_path / "history.jsonl")
    monkeypatch.setattr(memory_module, "_state_path", lambda: tmp_path / "state.json")
    monkeypatch.setattr(memory_module, "forgotten_files", lambda: [])
    monkeypatch.setattr(memory_module, "forgotten_folders", lambda: [])
    monkeypatch.setattr(history_index, "reset", lambda history=None: None)
    saved = []
    monkeypatch.setattr(membank, "add", lambda *a, **k: saved.append(a))
    monkeypatch.setattr(membank, "extract", lambda *a, **k: saved.append(a))
    monkeypatch.setattr(membank, "clear", lambda: None)
    release = threading.Event()

    def slow_model(*a, **k):
        release.wait(5)
        return '{"notes": "sister lives in Pune", "episodes": ["talked about Pune"]}', "test-model"
    monkeypatch.setattr(llm, "generate", slow_model)
    mem = memory_module.Memory()
    batch = [{"t": "2026-12-04 10:00", "role": "user", "text": "my sister lives in Pune"}]
    with mem._lock:
        mem._working = True
    worker = threading.Thread(target=mem._summarize, args=(batch,))
    worker.start()
    forgetting = threading.Thread(target=mem.clear)
    forgetting.start()
    release.set()
    worker.join(5)
    forgetting.join(10)
    assert not (tmp_path / "summary.md").exists() and saved == []
    assert mem._pending == []                                           # not kept for a retry either


def test_the_learner_forgets_its_held_turns():
    try:
        from mint.knowledge.learner import Learner
    except ImportError:
        from mint.learner import Learner
    learner = Learner()
    learner.observe("user", "my sister lives in Pune")
    learner.forget()
    assert learner._episode == [] and learner.last_request() == "" and learner._timer is None


def test_forget_during_a_review_stops_the_next_ones_in_the_same_pass(monkeypatch):
    try:
        from mint.knowledge.learner import Learner
    except ImportError:
        from mint.learner import Learner
    learner = Learner()
    reviewed = []

    def review(episode, used, why, cancel):
        reviewed.append(episode[0]["text"])
        learner.forget()                                   # pressed while the first review runs
        return "done", set()
    monkeypatch.setattr(learner, "review", review)
    monkeypatch.setattr(learner, "worth_learning", lambda episode: "a correction")
    monkeypatch.setattr(learner, "_score", lambda *a, **k: None)
    learner._deferred = [([{"role": "user", "text": "OLD deferred", "t": 0}], [])]
    learner._episode = [{"role": "user", "text": "CURRENT convo", "t": 0}]
    learner._close()
    assert reviewed == ["OLD deferred"]


def test_facts_found_after_forget_are_not_saved(monkeypatch):
    added = []
    monkeypatch.setattr(membank, "add", lambda text, **k: added.append(text) or "Saved")
    try:
        from mint.core import llm
    except ImportError:
        from mint import llm
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {"facts": [{"text": "Sister lives in Pune", "section": "people"},
                                                                    {"text": "Likes tea", "section": "preferences"}]})
    membank.extract("user: my sister lives in Pune and I like tea", still=lambda: False)
    assert added == []


def test_a_background_job_queued_before_forget_is_not_reviewed(monkeypatch):
    try:
        from mint.knowledge import learner as learner_module
    except ImportError:
        from mint import learner as learner_module
    learner = learner_module.Learner()
    reviewed = []
    monkeypatch.setattr(learner, "review", lambda *a, **k: reviewed.append(a) or ("done", set()))
    monkeypatch.setattr(learner, "worth_learning", lambda episode: "a correction")
    monkeypatch.setattr(learner, "_score", lambda *a, **k: None)
    started = []
    monkeypatch.setattr(learner_module.threading, "Thread",
                        lambda target, **k: type("T", (), {"start": lambda self: started.append(target)})())
    monkeypatch.setattr(learner_module, "job_episode", lambda run, status, result: [{"role": "user", "text": "job"}])
    monkeypatch.setattr(learner, "idle_for", lambda: 10_000)
    learner.review_job(type("Run", (), {"task": "job"})(), "done", "ok")
    learner.forget()
    started[0]()                                               # the queued review runs after the forget
    assert reviewed == []


def test_vectors_embedded_while_forgetting_are_not_written_back(monkeypatch, tmp_path):
    monkeypatch.setattr(membank, "BANK", tmp_path / "bank.json")
    monkeypatch.setattr(membank, "LEGACY", tmp_path / "memories.md")      # clear() deletes it: never the real one
    membank._save([membank._block(1, "Sister lives in Pune", "people", False)])

    def embed_while_forgetting(texts):
        membank.clear()                                        # Forget pressed mid-embed
        return "test-embed", [[0.1, 0.2] for _ in texts]
    monkeypatch.setattr(membank, "_embed", embed_while_forgetting)
    membank.refresh_vectors()
    assert not (tmp_path / "vectors.json").exists()


def test_forgetting_covers_the_requests_kept_as_screen_hints():
    """operator-what-worked.json holds what was asked for, word for word."""
    assert "operator-what-worked.json" in [p.name for p in memory_module.forgotten_files()]
