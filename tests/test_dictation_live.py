"""Live dictation text (Dec 2026): words appear while the key is held, from the LOCAL model only, display only.
No microphone and no model here: audio is a fake buffer, the engine and the view are faked."""
import threading
import types
import time

import numpy as np

try:
    from mint.voice import dictation, dictation_live, local_speech
except ImportError:
    from mint import dictation, dictation_live, local_speech


def _speech(seconds=2.0):
    t = np.arange(int(seconds * 16000)) / 16000
    loud = np.sin(2 * np.pi * 220 * t) * 0.3
    loud[: len(t) // 3] *= 0.01                 # a quiet room first, then speech: what _spoken() looks for
    return (loud * 32767).astype(np.int16).tobytes()


class View:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def call(*args):
            self.calls.append((name,) + args)
        return call

    def names(self):
        return [c[0] for c in self.calls]


def _setup(monkeypatch, local=True, ready=True):
    view = View()
    monkeypatch.setattr(dictation, "_live_view", lambda call, *a: view.__getattr__(call)(*a))
    monkeypatch.setattr(dictation, "engine", lambda: "local" if local else "gemini")
    monkeypatch.setattr(dictation, "local_speech_ready", lambda: ready)
    monkeypatch.setattr(dictation, "prefs_get", lambda key: None)
    monkeypatch.setattr(dictation, "PREVIEW_EVERY", 0.05)
    monkeypatch.setattr(dictation, "_front_app", lambda: "")
    dictation._state.clear()
    dictation._state.update(mode="idle")
    dictation._rec.end()
    return view


def _hold(seconds=2.0):
    dictation._rec.on = True
    dictation._rec.chunks = [_speech(seconds)]
    dictation._rec._bytes = len(dictation._rec.chunks[0])


def _release():
    dictation._rec.on = False
    dictation._live_stop()


def test_previews_only_with_a_local_model(monkeypatch):
    view = _setup(monkeypatch, local=False)
    monkeypatch.setattr(dictation, "_preview_text", lambda pcm: (_ for _ in ()).throw(AssertionError("preview")))
    _hold()
    dictation._live_start()
    time.sleep(0.3)
    _release()
    assert view.names() == ["skip"]             # the plain timer stays: no view at all
    view = _setup(monkeypatch, local=True, ready=False)
    _hold()
    dictation._live_start()
    time.sleep(0.2)
    _release()
    assert view.names() == ["skip"]


def test_previews_flow_to_the_view_and_stop_on_release(monkeypatch):
    view = _setup(monkeypatch)
    seen = []
    monkeypatch.setattr(dictation, "_preview_text", lambda pcm: seen.append(len(pcm)) or "hello world")
    _hold()
    dictation._live_start()
    time.sleep(0.35)
    assert view.names()[0] == "show"
    assert ("update", "hello world", 0.0) in [c[:3] for c in view.calls]
    _release()
    time.sleep(0.2)
    count, updates = len(seen), len(view.calls)
    time.sleep(0.3)
    assert len(seen) == count and len(view.calls) == updates     # nothing after the key went up


def test_a_slow_preview_never_overlaps_the_next(monkeypatch):
    _setup(monkeypatch)
    running, worst = [0], [0]

    def slow(pcm):
        running[0] += 1
        worst[0] = max(worst[0], running[0])
        time.sleep(0.3)
        running[0] -= 1
        return "x"
    monkeypatch.setattr(dictation, "_preview_text", slow)
    _hold()
    dictation._live_start()
    time.sleep(0.8)
    _release()
    time.sleep(0.4)
    assert worst[0] == 1


def test_a_preview_finished_after_release_is_dropped(monkeypatch):
    view = _setup(monkeypatch)

    def late(pcm):
        time.sleep(0.25)
        return "too late"
    monkeypatch.setattr(dictation, "_preview_text", late)
    _hold()
    dictation._live_start()
    time.sleep(0.2)
    _release()
    time.sleep(0.4)
    assert not any(c[0] == "update" and c[1] == "too late" for c in view.calls)


def test_engine_preview_never_loads_or_waits(monkeypatch):
    monkeypatch.setattr(local_speech._engine, "proc", None)
    assert local_speech.transcribe_preview(_speech(1)) is None            # no helper running: no model load
    monkeypatch.setattr(local_speech._engine, "proc", object())
    monkeypatch.setattr(local_speech._engine, "model_id", "m")
    monkeypatch.setattr(local_speech, "selected", lambda: "m")
    calls = []
    monkeypatch.setattr(local_speech._engine, "call", lambda op, *a, **k: calls.append(op) or {"text": " hi "})
    assert local_speech.transcribe_preview(_speech(1)) == "hi"
    held = threading.Event()
    done = threading.Event()

    def hold():
        with local_speech._engine.lock:
            held.set()
            done.wait(2)
    thread = threading.Thread(target=hold)
    thread.start()
    held.wait(2)
    assert local_speech.transcribe_preview(_speech(1)) is None            # the final run has the helper: skipped
    done.set()
    thread.join()


def test_nothing_goes_to_gemini_for_previews(monkeypatch):
    _setup(monkeypatch)
    from_ai = []
    monkeypatch.setattr(dictation, "transcribe", lambda *a: from_ai.append(a) or "gemini")
    try:
        from mint.core import llm
    except ImportError:
        from mint import llm
    monkeypatch.setattr(llm, "generate", lambda *a, **k: from_ai.append(a) or ("x", None))
    monkeypatch.setattr(local_speech, "transcribe_preview", lambda *a, **k: "some words")
    monkeypatch.setattr(dictation, "prefs_get", lambda key: None)
    assert dictation._preview_text(_speech()) == "some words"
    assert from_ai == []


def test_final_text_path_is_unchanged(monkeypatch):
    view = _setup(monkeypatch)
    pasted = []
    monkeypatch.setattr(dictation, "transcribe_local", lambda pcm, app="": ("Final text.", {"engine": "local"}))
    monkeypatch.setattr(dictation, "_paste", lambda text: pasted.append(text) or True)
    monkeypatch.setattr(dictation, "_remember", lambda *a, **k: None)
    monkeypatch.setattr(dictation, "_preview_text", lambda pcm: "preview words")
    dictation._state.update(mode="writing", started=time.time())
    dictation._write(_speech())
    assert pasted == ["Final text."]                        # exactly the final run's text, never a preview
    assert view.calls[-1] == ("done", "Final text.", True)


def test_failure_says_why_and_cancel_folds_the_view_away(monkeypatch):
    view = _setup(monkeypatch)
    dictation._state.update(mode="writing", started=time.time())
    dictation._write(b"")
    assert view.calls[-1] == ("failed", "Didn't hear anything")      # the reason shows for a few seconds (Lite's pill)
    dictation._state.clear()
    dictation._state.update(mode="recording", started=time.time())
    dictation.cancel()
    assert view.calls[-1][0] == "cancel"


def test_finish_stops_previews_and_shows_working(monkeypatch):
    view = _setup(monkeypatch)
    monkeypatch.setattr(dictation, "_write", lambda pcm: None)
    dictation._state.update(mode="recording", started=time.time())
    _hold()
    gen = dictation._live_gen[0]
    dictation.finish()
    assert dictation._live_gen[0] != gen and "working" in view.names()


def test_view_calls_hop_to_the_main_thread(monkeypatch):
    posted = []
    monkeypatch.setattr(dictation_live.AppHelper, "callAfter", lambda fn, *a: posted.append(fn))
    ran = []
    monkeypatch.setattr(dictation_live._view, "_show", lambda g: ran.append("show"))
    monkeypatch.setattr(dictation_live._view, "_update", lambda g, t, lv: ran.append("update"))
    monkeypatch.setattr(dictation_live._view, "_done", lambda g, t, p=True: ran.append("done"))
    monkeypatch.setattr(dictation_live._view, "_cancel", lambda g: ran.append("cancel"))
    thread = threading.Thread(target=lambda: (dictation_live.show(), dictation_live.update("a", 0.5),
                                              dictation_live.done("a"), dictation_live.cancel()))
    thread.start()
    thread.join()
    assert ran == [] and len(posted) == 4          # nothing touched a window on the calling thread
    for fn in posted:
        fn()
    assert ran == ["show", "update", "done", "cancel"]


def test_a_late_call_from_an_earlier_show_is_ignored(monkeypatch):
    posted = []
    monkeypatch.setattr(dictation_live.AppHelper, "callAfter", lambda fn, *a: posted.append(fn))
    ran = []
    monkeypatch.setattr(dictation_live._view, "_cancel", lambda g: ran.append(g))
    dictation_live.cancel()
    old = posted[0]
    monkeypatch.setattr(dictation_live._view, "_show", lambda g: None)
    dictation_live.show()
    old()
    assert ran == [dictation_live._view.generation - 1]


def test_tail_keeps_the_last_two_lines():
    measure = lambda s: len(s) * 10   # noqa: E731
    text = "one two three four five six seven eight nine ten"
    out = dictation_live.tail_lines(text, 100, measure)
    assert out.endswith("ten") and len(out.split()) <= 6
    assert dictation_live.tail_lines("", 100, measure) == ""


def test_island_scene_stays_out_while_the_live_pill_has_it(monkeypatch):
    """The island's own timer / "Pasted" would show twice; a failure ("Didn't catch that") is still the island's."""
    try:
        from mint.ui import island
    except ImportError:
        from mint import island
    scene = island.DictationScene.__new__(island.DictationScene)
    for mode, handled, shows in [("recording", True, False), ("writing", True, False), ("done", True, False),
                                 ("failed", True, True), ("recording", False, True), ("done", False, True)]:
        monkeypatch.setattr(dictation, "snapshot", lambda m=mode: {"mode": m})
        monkeypatch.setattr(dictation_live._view, "handled", handled)
        assert (scene.provide(time.time()) is scene) is shows, (mode, handled)


def test_skip_hands_the_dictation_back_to_the_island(monkeypatch):
    monkeypatch.setattr(dictation_live.AppHelper, "callAfter", lambda fn, *a: None)
    dictation_live.show()
    assert dictation_live.handled()
    dictation_live.skip()
    assert not dictation_live.handled()
    view = _setup(monkeypatch, local=False)
    dictation._live_start()
    assert view.calls == [("skip",)]


def test_esc_and_the_x_cancel_a_dictation(monkeypatch):
    cancelled = []
    monkeypatch.setattr(dictation, "cancel", lambda: cancelled.append(1))
    handlers = {}
    removed = []

    class NSEvent:                                      # (the real class refuses to be patched)
        addGlobalMonitorForEventsMatchingMask_handler_ = staticmethod(lambda mask, fn: handlers.setdefault("global", fn) and "g")
        addLocalMonitorForEventsMatchingMask_handler_ = staticmethod(lambda mask, fn: handlers.setdefault("local", fn) and "l")
        removeMonitor_ = staticmethod(lambda m: removed.append(m))
    monkeypatch.setattr(dictation_live.AppKit, "NSEvent", NSEvent)
    view = dictation_live._View()
    key = lambda code: types.SimpleNamespace(keyCode=lambda: code)    # noqa: E731
    view._watch_esc()
    view._watch_esc()                                   # (twice: still one pair)
    view.visible = False
    handlers["global"](key(53))
    assert cancelled == []                              # not showing: Esc is nobody's business
    view.visible = True
    handlers["global"](key(36))
    assert cancelled == []                              # only Esc
    handlers["global"](key(53))
    assert handlers["local"](key(53)) is not None       # the local monitor hands the event on (never swallows)
    assert len(cancelled) == 2
    view._unwatch_esc()
    assert removed == ["g", "l"]
    view.target = dictation_live.MintDictLiveTarget.alloc().init()
    view.target.cancel_(None)                           # the ✕ button's action
    assert len(cancelled) == 3


def test_the_x_window_is_a_small_non_key_window_of_its_own():
    view = dictation_live._View()
    view._build()
    assert view.panel.ignoresMouseEvents()               # the pill window takes no clicks anywhere
    assert not view.xpanel.ignoresMouseEvents()          # only the ✕'s own 24 pt window does
    assert view.xpanel.frame().size.width <= 24 and not view.xpanel.canBecomeKeyWindow()
    assert view.xpanel.styleMask() & dictation_live.AppKit.NSWindowStyleMaskNonactivatingPanel


def _speech_and_silence(speech=1.0, silence=0.0):
    t = np.arange(int(speech * 16000)) / 16000
    loud = np.sin(2 * np.pi * 220 * t) * 0.3
    loud[: len(t) // 3] *= 0.01
    return (loud * 32767).astype(np.int16).tobytes() + bytes(int(silence * 16000) * 2)


def test_silence_after_the_words_is_not_transcribed_again(monkeypatch):
    """Audit: a silent hold re-ran the model on the same audio every step (time passed, nothing new was said)."""
    _setup(monkeypatch)
    runs = []

    def run(pcm):
        runs.append(1)
        dictation._rec.chunks.append(bytes(16000 * 2 // 2))      # 0.5 s of room tone since: nothing said
        dictation._rec._bytes += 16000
        return "hello"
    monkeypatch.setattr(dictation, "_preview_text", run)
    dictation._rec.on = True
    dictation._rec.chunks = [_speech_and_silence(1.5)]
    dictation._rec._bytes = len(dictation._rec.chunks[0])
    dictation._live_start()
    time.sleep(1.2)
    _release()
    assert len(runs) <= 2, len(runs)


def test_previews_slow_down_while_they_say_the_same(monkeypatch):
    _setup(monkeypatch)
    monkeypatch.setattr(dictation, "PREVIEW_MAX", 0.4)
    runs = []

    def run(pcm):
        runs.append(time.monotonic())
        dictation._rec.chunks.append(_speech_and_silence(0.5))   # still talking, the same words come back
        dictation._rec._bytes += 16000
        return "same words"
    monkeypatch.setattr(dictation, "_preview_text", run)
    dictation._rec.on = True
    dictation._rec.chunks = [_speech_and_silence(1.5)]
    dictation._rec._bytes = len(dictation._rec.chunks[0])
    dictation._live_start()
    time.sleep(1.6)
    _release()
    gaps = [b - a for a, b in zip(runs, runs[1:])]
    assert gaps and gaps[-1] >= 0.3 and len(runs) <= 8, (len(runs), gaps)


def test_a_timed_out_preview_never_kills_the_helper(monkeypatch):
    """Audit: a preview timeout stopped the helper (model unloaded): the final dictation then loaded it cold, and it
    waited behind the preview for 20 s."""
    import os
    import json
    out_r, out_w = os.pipe()
    sink = open(os.devnull, "wb")
    proc = types.SimpleNamespace(stdin=sink, stdout=os.fdopen(out_r, "rb", buffering=0), poll=lambda: None)
    worker = local_speech._engine
    monkeypatch.setattr(worker, "proc", proc)
    monkeypatch.setattr(worker, "model_id", "m")
    monkeypatch.setattr(worker, "stale", 0)
    monkeypatch.setattr(local_speech, "selected", lambda: "m")
    monkeypatch.setattr(local_speech, "PREVIEW_TIMEOUT", 0.2)
    stopped = []
    monkeypatch.setattr(worker, "stop", lambda: stopped.append(1))
    monkeypatch.setattr(worker, "_arm", lambda: None)
    assert local_speech.transcribe_preview(_speech(1)) is None        # the helper is slow
    assert stopped == [] and worker.proc is proc and worker.stale == 1
    os.write(out_w, (json.dumps({"result": {"text": "late preview"}}) + "\n").encode())
    os.write(out_w, (json.dumps({"result": {"text": "the final text"}}) + "\n").encode())
    answer = worker.call("transcribe", np.zeros(16000, np.float32), model_id="m")
    assert answer == {"text": "the final text"}                       # the stale answer was dropped, not mistaken
    assert stopped == [] and worker.stale == 0


def test_pill_is_honest_when_nothing_was_pasted(monkeypatch):
    view = _setup(monkeypatch)
    monkeypatch.setattr(dictation, "transcribe_local", lambda pcm, app="": ("Final text.", {"engine": "local"}))
    monkeypatch.setattr(dictation, "_paste", lambda text: False)
    monkeypatch.setattr(dictation, "_remember", lambda *a, **k: None)
    dictation._state.update(mode="writing", started=time.time())
    dictation._write(_speech())
    assert view.calls[-1] == ("done", "Final text.", False)
    posted = []
    monkeypatch.setattr(dictation_live.AppHelper, "callAfter", lambda fn, *a: posted.append(fn))
    monkeypatch.setattr(threading, "Timer", lambda *a, **k: types.SimpleNamespace(start=lambda: None))
    shown = dictation_live._View()
    shown._build()
    shown.generation, shown.visible = 1, True
    shown._done(1, "Final text.", False)
    assert "Not typed" in shown.hint.stringValue() and "✓" not in shown.hint.stringValue()
    shown._done(1, "Final text.", True)
    assert shown.hint.stringValue() == "Typed ✓"


def _helper(monkeypatch, stdin):
    import os
    out_r, out_w = os.pipe()
    proc = types.SimpleNamespace(stdin=stdin, stdout=os.fdopen(out_r, "rb", buffering=0), poll=lambda: None, pid=1)
    worker = local_speech._engine
    monkeypatch.setattr(worker, "proc", proc)
    monkeypatch.setattr(worker, "model_id", "m")
    monkeypatch.setattr(worker, "stale", 0)
    monkeypatch.setattr(local_speech, "selected", lambda: "m")
    log = []
    monkeypatch.setattr(worker, "stop", lambda: log.append("stop"))
    monkeypatch.setattr(worker, "_start", lambda: log.append("start"))
    monkeypatch.setattr(worker, "_arm", lambda: None)
    return worker, proc, out_w, log


def test_a_new_helper_owes_no_stale_answers(monkeypatch):
    """Audit: stale survived a restart, so the next real run waited 30 s for answers a fresh helper never owed."""
    import subprocess
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: types.SimpleNamespace(pid=7))
    worker = local_speech._engine
    monkeypatch.setattr(worker, "stale", 2)
    worker._start()
    assert worker.stale == 0


def test_a_preview_that_could_not_be_sent_owes_nothing_and_touches_no_helper(monkeypatch):
    class Broken:
        def write(self, data):
            raise BrokenPipeError

        def flush(self):
            pass
    worker, proc, _, log = _helper(monkeypatch, Broken())
    assert local_speech.transcribe_preview(_speech(1)) is None
    assert worker.stale == 0 and log == []                 # no stale answer counted, nothing stopped or started


def test_a_preview_hitting_eof_gives_up_without_restarting(monkeypatch):
    import os
    worker, proc, out_w, log = _helper(monkeypatch, open(os.devnull, "wb"))
    os.close(out_w)                                         # the helper's end closed: readline() -> b""
    assert local_speech.transcribe_preview(_speech(1)) is None
    assert log == [] and worker.stale == 0
    monkeypatch.setattr(worker, "proc", None)
    assert local_speech.transcribe_preview(_speech(1)) is None
    assert log == []                                        # no helper: never started for a preview
