# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""core/local_brain.py: the model on this Mac is a guest in memory. The engine here is a small script."""
import io
import json
import os
import sys
import tarfile
import threading
import time

import pytest

from mint.core import local_brain as lb

ENGINE = r'''
import http.server, json, os, sys, time
args = sys.argv[1:]; port = int(args[args.index("--port") + 1])
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self): self.answer({"status": "ok"})
    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.headers.get("Authorization") != "Bearer " + os.environ["LLAMA_API_KEY"]: return self.answer({}, 401)
        last = asked["messages"][-1]["content"]
        if last == "die": os._exit(1)
        if last == "long": return self.answer({"error": "exceeds the available context size"}, 400)
        text = json.dumps({"args": args, "last": last, "pid": os.getpid()}) if last != "cut" else '{"half'
        if asked.get("logprobs"):
            words = [{"token": "A", "logprob": -0.5}, {"token": " a", "logprob": -3.0}, {"token": "B", "logprob": -1.5}]
            return self.answer({"choices": [{"logprobs": {"content": [{"top_logprobs": words if last == "who" else []}]}}]})
        if last == "slow": time.sleep(6)
        if last == "too much": return self.answer({"choices": [{"message": {"content": "half of it"}, "finish_reason": "length"}]})
        self.answer({"choices": [{"message": {"content": text}}]})
    def answer(self, body, code=200):
        self.send_response(code); self.end_headers(); self.wfile.write(json.dumps(body).encode())
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
'''


@pytest.fixture
def brain(tmp_path, monkeypatch):
    server = lb._Server()
    monkeypatch.setattr(lb, "_server", server)
    monkeypatch.setattr(lb, "FOLDER", tmp_path)
    monkeypatch.setattr(lb, "CATALOG", [
        {"id": "small", "name": "Small", "mac": 8, "gb": 1, "blurb": "", "repo": "a/b", "revision": "r",
         "text": {"file": "s.gguf", "size": 3, "sha256": ""}, "eyes": {"file": "se.gguf", "size": 2, "sha256": ""}},
        {"id": "big", "name": "Big", "mac": 16, "gb": 3, "blurb": "", "repo": "a/b", "revision": "r", "apps": True,
         "text": {"file": "b.gguf", "size": 4, "sha256": ""}}])
    monkeypatch.setattr(lb, "DEFAULT", "small")
    monkeypatch.setattr(lb, "pressure", lambda: 1)
    monkeypatch.setattr(lb, "LOOK_EVERY", 0.05)
    engine = tmp_path / f"engine-{lb.ENGINE['version']}" / "llama-server"
    engine.parent.mkdir()
    engine.write_text(f"#!{sys.executable}\n{ENGINE}")
    engine.chmod(0o755)
    (tmp_path / "small").mkdir()
    (tmp_path / "small" / "s.gguf").write_bytes(b"abc")
    yield lb
    server.stop()


def _big(tmp_path):
    (tmp_path / "big").mkdir()
    (tmp_path / "big" / "b.gguf").write_bytes(b"abcd")


FORM = {"type": "object"}


def _gone(pid):
    for _ in range(100):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


def test_one_engine_answers_and_ends_with_its_work(brain):
    first = brain.ask("rules", "hi", FORM)
    assert first["last"] == "hi" and brain.ask("rules", "again", FORM)["pid"] == first["pid"]
    args = first["args"]
    assert args[args.index("--host") + 1] == "127.0.0.1" and "--offline" in args and "--mmproj" not in args
    assert brain._server.key not in " ".join(args)              # every program can read a process's arguments
    brain.shutdown()
    assert _gone(first["pid"])


def test_an_engine_that_ends_at_once_is_noticed_at_once(brain, tmp_path):
    engine = tmp_path / f"engine-{lb.ENGINE['version']}" / "llama-server"
    engine.write_text("#!/bin/sh\nexit 1\n")
    started = time.monotonic()
    with pytest.raises(brain.BrainError, match="couldn't start"):
        brain.ask("", "hi", FORM)
    assert time.monotonic() - started < 10 and not brain._server.alive()


def test_a_crash_later_is_seen_too(brain):
    pid = brain.ask("", "hi", FORM)["pid"]
    os.kill(pid, 9)
    for _ in range(100):
        if not brain._server.alive():
            break
        time.sleep(0.05)
    assert not brain._server.alive() and brain.ask("", "again", FORM)["last"] == "again"


def test_an_engine_that_does_not_listen_is_ended_anyway(brain, tmp_path):
    engine = tmp_path / f"engine-{lb.ENGINE['version']}" / "llama-server"
    engine.write_text(engine.read_text().replace("import http.server", "import signal; signal.signal(15, signal.SIG_IGN); import http.server", 1))
    pid = brain.ask("", "hi", FORM)["pid"]
    brain.shutdown()
    assert _gone(pid)


def test_the_half_that_sees_is_loaded_for_a_picture_only(brain, tmp_path):
    with pytest.raises(brain.BrainError, match="isn't downloaded"):
        brain.ask("", "what is this", FORM, picture=b"\xff\xd8jpeg")
    (tmp_path / "small" / "se.gguf").write_bytes(b"ab")
    seen = brain.ask("", "what is this", FORM, picture=b"\xff\xd8jpeg")
    assert "--mmproj" in seen["args"] and seen["last"][0]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_a_crash_is_one_more_try_then_words_for_the_user(brain):
    with pytest.raises(brain.BrainError, match="stopped"):
        brain.ask("", "die")
    assert brain.ask("", "hi", FORM)["last"] == "hi"
    with pytest.raises(brain.BrainError, match="too long"):
        brain.ask("", "long")
    with pytest.raises(brain.BrainError, match="didn't finish"):
        brain.ask("", "cut", FORM)


def test_short_memory_sends_it_away_and_keeps_it_away(brain, monkeypatch):
    pid = brain.ask("", "hi", FORM)["pid"]
    monkeypatch.setattr(brain, "pressure", lambda: 4)
    brain._server.used_at -= 2
    assert _gone(pid)
    with pytest.raises(brain.TooTight, match="short of memory"):
        brain.ask("", "hi")


def test_quiet_sends_it_away(brain, monkeypatch):
    pid = brain.ask("", "hi", FORM)["pid"]
    monkeypatch.setattr(brain, "linger", lambda: 0.2)
    assert _gone(pid) and not brain._server.alive()


def test_work_in_apps_goes_to_the_brain_that_can(brain, tmp_path):
    assert brain.for_apps() == ""
    _big(tmp_path)
    assert brain.for_apps() == "big" and brain.selected() == "small"
    pid = brain.ask("", "step", FORM, brain="big")["pid"]
    assert brain.ask("", "hi", FORM)["pid"] == pid          # at work already: no swap for one question
    (tmp_path / "small" / "se.gguf").write_bytes(b"ab")
    assert "--mmproj" in brain.ask("", "see", FORM, picture=b"\xff\xd8")["args"]      # only the small one sees


def test_the_engine_is_unpacked_flat_and_nothing_else(brain, tmp_path):
    import shutil
    shutil.rmtree(tmp_path / f"engine-{lb.ENGINE['version']}")
    with tarfile.open(brain._archive(), "w:gz") as tar:
        for name, body in (("x/llama-server", b"#!/bin/sh\n"), ("x/libggml.1.dylib", b"lib"), ("x/llama-cli", b"no"),
                           ("../../evil", b"no"), ("x/LICENSE", b"MIT")):
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
        link = tarfile.TarInfo("x/libggml.dylib")
        link.type, link.linkname = tarfile.SYMTYPE, "../../../libggml.1.dylib"
        tar.addfile(link)
    brain._unpack_engine()
    folder = brain.engine().parent
    assert sorted(p.name for p in folder.iterdir()) == ["LICENSE", "libggml.1.dylib", "libggml.dylib", "llama-server"]
    assert os.readlink(folder / "libggml.dylib") == "libggml.1.dylib" and not brain._archive().exists()


def test_removing_the_last_one_takes_the_engine_too(brain, tmp_path):
    _big(tmp_path)
    assert brain.remove("small") == "Removed." and brain.engine() is not None
    assert brain.remove("big") == "Removed." and not {"small", "big"} & {p.name for p in tmp_path.iterdir()} \
        and not list(tmp_path.glob("engine-*"))
    assert brain.remove("nobody") == "Unknown model."


def test_removing_the_brain_in_use_goes_on_with_the_other_one(brain, tmp_path):
    from mint.core import prefs
    _big(tmp_path)
    prefs.set("local_brain", "big")
    assert brain.remove("small") == "Removed." and brain.selected() == "big"
    (tmp_path / "small").mkdir()
    (tmp_path / "small" / "s.gguf").write_bytes(b"abc")
    assert brain.remove("big") == "Removed." and brain.selected() == "small" and brain.ready()


def test_half_an_answer_in_plain_words_is_none(brain):
    with pytest.raises(brain.BrainError):
        brain.ask("", "too much")


def test_which_of_two_it_leans_to(brain):
    assert brain.leaning("", "who", "A", "B") == pytest.approx(1.0) and brain.leaning("", "who", "B", "A") == pytest.approx(-1.0)
    assert brain.leaning("", "nothing", "A", "B") == 0


def test_quitting_does_not_wait_for_an_answer(brain):
    import threading

    def ask():
        try:
            brain.ask("", "slow")
        except brain.BrainError:
            pass
    brain.ask("", "hello")
    pid = json.loads(brain.ask("", "hello"))["pid"]
    asking = threading.Thread(target=ask, daemon=True)
    asking.start()
    time.sleep(0.4)
    began = time.monotonic()
    brain.shutdown()
    assert time.monotonic() - began < 2 and _gone(pid)
    asking.join(10)


def test_the_real_list_is_pinned():
    for model in lb.CATALOG:
        assert len(model["revision"]) == 40 and model["license"] == "Apache-2.0"
        for part in ("text", "eyes"):
            assert len(model[part]["sha256"]) == 64 and model[part]["size"] > 1e8
    assert lb.entry(lb.DEFAULT)["mac"] == 8 and any(m.get("apps") for m in lb.CATALOG)


def test_a_website_model_is_never_the_one_mint_talks_with(monkeypatch):
    here = {"molmoweb2-2b", "molmoweb2-4b"}
    monkeypatch.setattr(lb, "ready", lambda brain=None, eyes=False: (brain or lb.selected()) in here)
    monkeypatch.setattr(lb, "mac_gb", lambda: 8)
    monkeypatch.setattr("mint.core.prefs.get", lambda key, *a: "molmoweb2-4b" if key == "local_brain" else None)
    assert lb.selected() == lb.DEFAULT and lb._for(None, True) == lb.DEFAULT and lb.for_apps() == ""
    assert lb.for_web() == "molmoweb2-2b"                    # (the 4B one is made for bigger Macs)
    monkeypatch.setattr(lb, "mac_gb", lambda: 24)
    assert lb.for_web() == "molmoweb2-4b"
    here.discard("molmoweb2-4b")
    here.discard("molmoweb2-2b")
    assert lb.for_web() == ""


def test_the_step_of_a_website_model_is_read_from_the_text_or_from_the_call(monkeypatch):
    call = {"function": {"name": "computer_use", "arguments": '{"action": "wait"}'}}
    seen = []
    monkeypatch.setattr(lb, "_post", lambda body, *a: seen.append(body) or {"message": {"content": "Loading.", "tool_calls": [call]}})
    said = lb.next_step([{"role": "system", "content": "s"}, {"role": "user", "content": "\nnow"}], b"\x89PNG", "molmoweb2-2b")
    assert said.startswith("Loading.\n<tool_call>") and '"action": "wait"' in said
    assert [part["type"] for part in seen[0]["messages"][-1]["content"]] == ["image_url", "text"]


def test_half_a_website_model_can_be_fetched_to_the_end(monkeypatch, tmp_path):
    model = dict(lb.entry("molmoweb2-2b"), text={"file": "a.gguf", "size": 4, "sha256": ""}, eyes={"file": "b.gguf", "size": 2, "sha256": ""})
    monkeypatch.setattr(lb, "FOLDER", tmp_path)
    monkeypatch.setattr(lb, "CATALOG", [model])
    monkeypatch.setattr(lb, "engine", lambda: tmp_path)
    (tmp_path / model["id"]).mkdir()
    (tmp_path / model["id"] / "a.gguf").write_bytes(b"1234")
    row = lb.status()[0]
    assert not row["installed"] and row["partial"] == 4
    (tmp_path / model["id"] / "b.gguf.part").write_bytes(b"1")
    assert lb.status()[0]["partial"] == 5
    (tmp_path / model["id"] / "b.gguf.part").unlink()
    (tmp_path / model["id"] / "b.gguf").write_bytes(b"12")
    row = lb.status()[0]
    assert row["installed"] and row["partial"] == 0


def test_a_website_model_that_is_done_is_in_nobodys_way(monkeypatch):
    started = []
    monkeypatch.setattr(lb._server, "alive", lambda: True)
    monkeypatch.setattr(lb, "pressure", lambda: 1)
    monkeypatch.setattr(lb, "mac_gb", lambda: 16)
    monkeypatch.setattr(lb, "ready", lambda *a, **k: True)
    monkeypatch.setattr(lb, "_quietly", lambda brain, eyes: started.append(brain))
    for loaded, quiet, may, warms in (("molmoweb2-4b", 3, False, False), ("molmoweb2-4b", 60, True, True), ("qwen3.5-2b", 60, True, False)):
        monkeypatch.setattr(lb._server, "brain", loaded)
        monkeypatch.setattr(lb._server, "used_at", time.monotonic() - quiet)
        started.clear()
        lb.warm("qwen3.5-2b")
        for thread in threading.enumerate():
            if thread.name == "brain-warm":
                thread.join(5)
        assert lb.may_think() is may and bool(started) is warms, (loaded, quiet)
    monkeypatch.setattr(lb._server, "brain", "molmoweb2-4b")
    held, done = threading.Event(), threading.Event()

    def long_step():
        with lb._server.lock:
            held.set()
            done.wait(5)
    step = threading.Thread(target=long_step)
    step.start()
    assert held.wait(5) and lb.may_think() is False            # (its step takes longer than that)
    done.set()
    step.join(5)
    assert lb.may_think() is True


def test_very_short_memory_loads_no_other_model_either(brain, tmp_path, monkeypatch):
    pid = brain.ask("", "hi", FORM)["pid"]
    (tmp_path / "small" / "se.gguf").write_bytes(b"ab")
    monkeypatch.setattr(brain, "pressure", lambda: 4)
    with pytest.raises(brain.TooTight):
        brain.ask("", "what is this", FORM, picture=b"\xff\xd8jpeg")
    assert _gone(pid)


def _other_process(brain, tmp_path, *more):
    """Another Mint process that has the model: it answers one question, then does what a Mint process does."""
    code = "\n".join((
        "import sys, time, pathlib", "from mint.core import local_brain as lb",
        f"lb.FOLDER = pathlib.Path({str(tmp_path)!r}); lb.CATALOG = {brain.CATALOG!r}; lb.DEFAULT = 'small'",
        "lb.pressure = lambda: 1; lb.LOOK_EVERY = 0.05", *more,
        "print(lb.ask('', 'hi', {'type': 'object'}, brain='small')['pid'], flush=True)", "time.sleep(60)"))
    import subprocess
    other = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True,
                             env=dict(os.environ, PYTHONPATH=os.pathsep.join(p for p in sys.path if p)))
    return other, int(other.stdout.readline())


@pytest.mark.parametrize("gb", [8, 24])
def test_another_mint_process_lets_go_of_its_model(brain, tmp_path, monkeypatch, gb):
    monkeypatch.setattr(brain, "mac_gb", lambda: gb)
    other, theirs = _other_process(brain, tmp_path)
    try:
        started = time.monotonic()
        mine = brain.ask("", "hello", FORM, brain="small")
        assert mine["last"] == "hello" and mine["pid"] != theirs
        if gb == 8:                              # (never two at a time there)
            with pytest.raises(ProcessLookupError):
                os.kill(theirs, 0)
        assert time.monotonic() - started < 9 and _gone(theirs)
        assert brain.ask("", "still here", FORM)["pid"] == mine["pid"]
    finally:
        other.kill()
        other.wait()


def test_a_model_loaded_since_is_let_go_as_well(brain, tmp_path, monkeypatch):
    """The other process loads its picture half after it was asked to let go."""
    monkeypatch.setattr(brain, "mac_gb", lambda: 8)
    (tmp_path / "small" / "se.gguf").write_bytes(b"ab")
    other, _ = _other_process(brain, tmp_path, "import threading", "threading.Timer(0.6, lambda: lb.ask('', 'x', {'type': 'object'}, "
                              "picture=b'jpeg', brain='small')).start()", "lb._Server._wanted_really = lb._Server._wanted",
                              "lb._Server._wanted = lambda self: self.eyes and self._wanted_really()")
    try:
        assert brain.ask("", "hello", FORM)["last"] == "hello"
    finally:
        other.kill()
        other.wait()


def test_a_model_in_the_middle_of_a_job_is_not_given_away(brain, tmp_path, monkeypatch):
    monkeypatch.setattr(brain, "BETWEEN_STEPS", 3.0)
    brain.on_a_job()
    pid = brain.ask("", "step", FORM)["pid"]
    (tmp_path / "engine.wanted").touch()
    time.sleep(1.6)
    assert brain._server.alive() and brain.ask("", "next step", FORM)["pid"] == pid
    brain.job_over()
    started = time.monotonic()
    assert _gone(pid) and time.monotonic() - started < 2.5
    brain.on_a_job()                             # nobody says when this one ends
    pid = brain.ask("", "step", FORM)["pid"]
    (tmp_path / "engine.wanted").touch()
    assert _gone(pid)


def test_the_operator_says_when_a_job_is_over(brain, monkeypatch):
    from mint.screen import operator
    monkeypatch.setattr(operator, "_report_folder", lambda run: None)
    brain.on_a_job()
    operator._write_report(operator.Run(goal="x"))
    assert not brain._server.job


def test_nothing_is_asked_of_others_with_nothing_loaded(brain, tmp_path, monkeypatch):
    """The watch outlives the model by a look, or for as long as the voice has to go."""
    monkeypatch.setattr(brain, "LOOK_EVERY", 0.3)
    brain.ask("", "hi", FORM)
    brain._server.stop()
    monkeypatch.setattr(brain._server, "_claimed", lambda: False)
    for _ in range(100):
        if not brain._server.watching:
            break
        time.sleep(0.02)
    assert not brain._server.watching and not (tmp_path / "engine.wanted").exists()


def test_a_change_of_model_lets_nobody_in_between(brain, tmp_path, monkeypatch):
    _big(tmp_path)
    brain.ask("", "hi", FORM)
    other, taken = brain._Server(), []
    monkeypatch.setattr(brain, "pressure", lambda: taken.append(other._claimed()) or 1)
    brain.ask("", "hi", FORM, brain="big")
    assert taken and not any(taken)


def test_loading_ahead_does_not_wait_for_another_process(brain, tmp_path, monkeypatch):
    monkeypatch.setattr(brain, "mac_gb", lambda: 8)
    other = brain._Server()
    assert other._claimed()
    try:
        started = time.monotonic()
        with pytest.raises(brain.TooTight):
            brain._server.need("small", False, wait=False)
        assert time.monotonic() - started < 1 and (tmp_path / "engine.wanted").exists()
    finally:
        other.stop()


def test_an_engine_that_cannot_start_leaves_the_lock(brain, tmp_path, monkeypatch):
    def none(*a, **k):
        raise OSError(12, "Cannot allocate memory")
    with monkeypatch.context() as m:
        m.setattr(brain.subprocess, "Popen", none)
        with pytest.raises(brain.BrainError, match="couldn't start"):
            brain.ask("", "hi", FORM)
    assert brain._server.claim is None and brain.ask("", "hi", FORM)["last"] == "hi"


def test_a_small_mac_waits_no_longer_than_that_for_a_busy_one(brain, tmp_path, monkeypatch):
    monkeypatch.setattr(brain, "mac_gb", lambda: 8)
    monkeypatch.setattr(brain, "OTHER_LETS_GO", 0.5)
    other, theirs = _other_process(brain, tmp_path, "lb._Server._wanted = lambda self: False")
    try:
        with pytest.raises(brain.TooTight, match="something else"):
            brain.ask("", "hello", FORM)
        os.kill(theirs, 0)
        assert not brain._server.alive()
        other.kill()                             # however it ends, the model can be had again
        other.wait()
        assert brain.ask("", "hello", FORM)["last"] == "hello"
    finally:
        other.kill()
        other.wait()


def test_short_memory_lets_the_hearing_and_the_voice_go_too(brain, monkeypatch):
    from mint.voice import local_speech, local_voice

    class Helper:
        def __init__(self, quiet):
            self.lock, self.proc, self.used_at = threading.RLock(), object(), time.monotonic() - quiet

        def stop(self):
            self.proc = None
    ears, voice = Helper(60), Helper(0)
    monkeypatch.setattr(local_speech, "_engine", ears)
    monkeypatch.setattr(local_voice, "_worker", voice)
    pid = brain.ask("", "hi", FORM)["pid"]
    monkeypatch.setattr(brain, "pressure", lambda: 2)
    brain._server.used_at -= 2
    assert _gone(pid)
    for _ in range(100):
        if ears.proc is None:
            break
        time.sleep(0.02)
    assert ears.proc is None and voice.proc is not None          # (it was speaking a moment ago)
    voice.used_at -= 60
    for _ in range(100):
        if not brain._server.watching:
            break
        time.sleep(0.05)
    assert voice.proc is None and not brain._server.watching
