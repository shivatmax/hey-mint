# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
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


def _until(ready, seconds=20.0):
    end = time.monotonic() + seconds
    while not ready() and time.monotonic() < end:
        time.sleep(0.01)
    return bool(ready())


def _previews_ended():
    for thread in [t for t in threading.enumerate() if t.name == "dictation-preview"]:
        thread.join(20)
        assert not thread.is_alive(), "the preview loop did not end when the key went up"


def test_previews_only_with_a_local_model(monkeypatch):
    view = _setup(monkeypatch, local=False)
    monkeypatch.setattr(dictation, "prefs_get", lambda key: False if key == "dictation_live_text" else None)   # (off: no Gemini previews either)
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
    assert _until(lambda: ("update", "hello world", 0.0) in [c[:3] for c in view.calls])
    assert view.names()[0] == "show"
    _release()
    _previews_ended()
    count, updates = len(seen), len(view.calls)
    time.sleep(0.3)
    assert len(seen) == count and len(view.calls) == updates     # nothing after the key went up


def test_a_slow_preview_never_overlaps_the_next(monkeypatch):
    _setup(monkeypatch)
    running, worst, started = [0], [0], []

    def slow(pcm):
        running[0] += 1
        worst[0] = max(worst[0], running[0])
        started.append(1)
        more = _speech()                            # still talking: there is something new for the next preview
        dictation._rec.chunks.append(more)
        dictation._rec._bytes += len(more)
        time.sleep(0.3)
        running[0] -= 1
        return "x"
    monkeypatch.setattr(dictation, "_preview_text", slow)
    _hold()
    dictation._live_start()
    assert _until(lambda: len(started) >= 3)
    _release()
    _previews_ended()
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
    monkeypatch.setattr(dictation, "prefs_get", lambda key: False if key == "dictation_live_text" else None)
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
    assert "Not typed" in shown.hint.stringValue() and shown.mode == "done" and not shown.pasted
    shown._done(1, "Final text.", True)
    assert shown.hint.stringValue() == "Done" and shown.pasted


def test_status_lines_and_capsule_size_are_pure_and_bounded():
    assert dictation_live.status_text("listening", False) == "Listening"
    assert dictation_live.status_text("handsfree", True) == "Hands-free · tap fn to paste"
    assert dictation_live.status_text("writing", False) == "Writing…"
    assert dictation_live.status_text("done", False) == "Done"
    narrow, short = dictation_live.capsule_size(40, [])
    wide, tall = dictation_live.capsule_size(40, [200, 150])
    huge, _ = dictation_live.capsule_size(40, [5000, 5000])
    assert narrow == dictation_live.MIN_W and short < tall            # the capsule grows with the words, in both directions
    assert narrow < wide <= dictation_live.MAX_W and huge == dictation_live.MAX_W


def test_tail_rows_says_when_older_words_were_dropped():
    measure = lambda s: len(s) * 10   # noqa: E731
    rows, dropped = dictation_live.tail_rows("one two three four five six seven eight", 100, measure)
    assert len(rows) == 2 and dropped and rows[-1].endswith("eight")
    rows, dropped = dictation_live.tail_rows("one two", 100, measure)
    assert rows == ["one two"] and not dropped


def test_the_pill_lays_out_without_overlap_and_grows_with_the_words(monkeypatch):
    view = dictation_live._View()
    view._begin(False)
    empty = view.pill.frame().size
    view.text = "so the plan for next week is to finish the onboarding changes on Monday then send the build around"
    view._layout(animated=False)
    grown = view.pill.frame().size
    assert grown.width > empty.width and grown.height > empty.height and grown.width <= dictation_live.MAX_W
    status, row = view.hint.frame(), view.rows[0].frame()
    assert status.origin.y + status.size.height <= row.origin.y          # flipped: the status line ends before the words
    x = view.x_frame()
    assert row.origin.x + row.size.width <= grown.width - dictation_live.X_PAD - dictation_live.X_SIZE + 0.5
    assert x[0] >= (dictation_live.W - grown.width) / 2 + row.origin.x + row.size.width - 1   # the ✕ starts after the words
    view.mode = "failed"
    view.reason = "Didn't hear anything"
    view._layout(animated=False)
    assert view.rows[0].isHidden() and view.hint.stringValue() == "Didn't hear anything"


def test_hands_free_dictation_says_how_to_finish(monkeypatch):
    view = _setup(monkeypatch)
    monkeypatch.setattr(dictation, "PILL_ALWAYS", True)
    monkeypatch.setattr(dictation, "engine", lambda: "gemini")
    monkeypatch.setattr(dictation, "prefs_get", lambda key: False if key == "dictation_live_text" else None)
    dictation._state.update(mode="recording", hands_free=True)
    dictation._live_start()
    assert view.calls[-1] == ("show", True)
    dictation._state.update(hands_free=False)
    dictation._live_start()
    assert view.calls[-1] == ("show",)
    shown = dictation_live._View()
    shown._begin(True)
    assert shown.hint.stringValue().startswith("Hands-free")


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


def test_gemini_engine_previews_through_the_lightest_model(monkeypatch):
    """No model on this Mac (Gemini writes it): the words still show live, one cheap lite-model call per preview."""
    view = _setup(monkeypatch, local=False, ready=False)
    monkeypatch.setattr(dictation, "PREVIEW_EVERY_GEMINI", 0.05)
    asked = []
    monkeypatch.setattr(dictation, "_preview_gemini", lambda pcm: asked.append(len(pcm)) or "hello from gemini")
    _hold()
    dictation._live_start()
    time.sleep(0.4)
    _release()
    assert view.names()[0] == "show" and asked
    assert ("update", "hello from gemini", 0.0) in [c[:3] for c in view.calls]


def test_gemini_preview_off_with_the_pref(monkeypatch):
    view = _setup(monkeypatch, local=False, ready=False)
    monkeypatch.setattr(dictation, "prefs_get", lambda key: False if key == "dictation_live_text" else None)
    monkeypatch.setattr(dictation, "_preview_gemini", lambda pcm: (_ for _ in ()).throw(AssertionError("sent")))
    _hold()
    dictation._live_start()
    time.sleep(0.2)
    _release()
    assert view.names() == ["skip"]


def test_gemini_preview_call_is_one_lite_model_and_a_short_window(monkeypatch):
    try:
        from mint.core import gemini_rest
    except ImportError:
        from mint import gemini_rest
    seen = {}
    monkeypatch.setattr(gemini_rest, "peek", lambda parts, model, **k: seen.update(parts=parts, models=[model]) or " hi there. ")
    monkeypatch.setattr(dictation, "prefs_get", lambda key: None)
    text = dictation._preview_gemini(_speech(12))
    assert text == "hi there."
    assert seen["models"] == [dictation._preview_model()] and seen["models"][0] != dictation.HEAR[0]
    wav = seen["parts"][0][1]
    assert len(wav) < dictation.PREVIEW_WINDOW_GEMINI * 16000 * 2 + 200     # only the newest seconds are sent


def test_preview_cadence_is_about_a_second():
    assert 0.4 <= dictation.PREVIEW_EVERY <= 1.0 and dictation.PREVIEW_EVERY_GEMINI == 1.5


def test_gemini_preview_never_touches_key_state(monkeypatch):
    """A preview error must not bench a key or rotate to the other one: the final transcription relies on them."""
    try:
        from mint.core import gemini_keys, gemini_rest
    except ImportError:
        from mint import gemini_keys, gemini_rest
    import urllib.error
    touched = []
    monkeypatch.setattr(gemini_keys, "failed", lambda *a, **k: touched.append("failed") or True)
    monkeypatch.setattr(gemini_keys, "bench", lambda *a, **k: touched.append("bench"))
    monkeypatch.setattr(gemini_keys, "pick", lambda *a, **k: ("K1", "secret"))

    def boom(request, timeout=None):
        raise urllib.error.HTTPError(request.full_url, 429, "Too Many", {}, None)
    monkeypatch.setattr(gemini_rest.urllib.request, "urlopen", boom)
    monkeypatch.setattr(dictation, "prefs_get", lambda key: None)
    try:
        dictation._preview_gemini(_speech(2))
    except Exception:
        pass
    assert touched == []


def test_gemini_preview_stops_after_two_errors_in_a_row(monkeypatch):
    view = _setup(monkeypatch, local=False, ready=False)
    monkeypatch.setattr(dictation, "PREVIEW_EVERY_GEMINI", 0.02)
    monkeypatch.setattr(dictation, "PREVIEW_MAX", 0.02)
    calls = []
    def quota(pcm):
        calls.append(1)
        dictation._rec.chunks.append(_speech(0.5))
        dictation._rec._bytes += 16000
        raise RuntimeError("quota")
    monkeypatch.setattr(dictation, "_preview_gemini", quota)
    _hold()
    dictation._rec.chunks = [_speech(2.0)]
    dictation._live_start()
    time.sleep(0.6)
    assert len(calls) == 2                       # then silent for the rest of this dictation
    assert not any(c[0] == "update" and c[1] for c in view.calls)
    _release()


def test_a_success_resets_the_error_count(monkeypatch):
    _setup(monkeypatch, local=False, ready=False)
    monkeypatch.setattr(dictation, "PREVIEW_EVERY_GEMINI", 0.02)
    monkeypatch.setattr(dictation, "PREVIEW_MAX", 0.02)
    seq = iter([RuntimeError("x"), "ok words", RuntimeError("y"), "more words", "even more"])
    calls = []

    def fake(pcm):
        calls.append(1)
        dictation._rec.chunks.append(_speech(0.5))
        dictation._rec._bytes += 16000
        value = next(seq, "tail")
        if isinstance(value, Exception):
            raise value
        return value + str(len(calls))
    monkeypatch.setattr(dictation, "_preview_gemini", fake)
    _hold()
    dictation._live_start()
    deadline = time.monotonic() + 5            # a slow CI runner needs longer than a Mac for 5 previews
    while len(calls) < 5 and time.monotonic() < deadline:
        time.sleep(0.05)
    _release()
    assert len(calls) >= 5


def test_gemini_preview_uses_another_model_than_the_final_run(monkeypatch):
    try:
        from mint.core import gemini_rest
    except ImportError:
        from mint import gemini_rest
    seen = {}
    monkeypatch.setattr(gemini_rest, "peek", lambda parts, model, **k: seen.update(model=model) or "x")
    dictation._preview_gemini(_speech(2))
    assert seen["model"] != dictation.HEAR[0] and seen["model"]
    monkeypatch.setattr(dictation, "HEAR", ["only-one"])
    dictation._preview_gemini(_speech(2))
    assert seen["model"] != "only-one"


def test_gemini_previews_are_capped_per_dictation(monkeypatch):
    _setup(monkeypatch, local=False, ready=False)
    monkeypatch.setattr(dictation, "PREVIEW_EVERY_GEMINI", 0.01)
    monkeypatch.setattr(dictation, "PREVIEW_MAX", 0.01)
    monkeypatch.setattr(dictation, "PREVIEW_CAP_GEMINI", 3)
    calls = []

    def fake(pcm):
        calls.append(1)
        dictation._rec.chunks.append(_speech(0.5))
        dictation._rec._bytes += 16000
        return "words %d" % len(calls)
    monkeypatch.setattr(dictation, "_preview_gemini", fake)
    _hold()
    dictation._live_start()
    time.sleep(0.8)
    _release()
    assert len(calls) == 3
    assert dictation.PREVIEW_CAP_GEMINI_DEFAULT == 20


def test_gemini_preview_stops_at_the_first_429(monkeypatch):
    try:
        from mint.core import gemini_rest
    except ImportError:
        from mint import gemini_rest
    _setup(monkeypatch, local=False, ready=False)
    monkeypatch.setattr(dictation, "PREVIEW_EVERY_GEMINI", 0.01)
    monkeypatch.setattr(dictation, "PREVIEW_MAX", 0.01)
    calls = []

    def busy(pcm):
        calls.append(1)
        dictation._rec.chunks.append(_speech(0.5))
        dictation._rec._bytes += 16000
        raise gemini_rest.GeminiError("busy", "429")
    monkeypatch.setattr(dictation, "_preview_gemini", busy)
    _hold()
    dictation._live_start()
    time.sleep(0.5)
    _release()
    assert len(calls) == 1


def test_a_copied_note_reaches_the_pill(monkeypatch):
    view = _setup(monkeypatch)
    monkeypatch.setattr(dictation, "transcribe_local", lambda pcm, app="": ("Final text.", {"engine": "local"}))

    monkeypatch.setattr(dictation, "_paste", lambda text: dictation.COPIED)
    monkeypatch.setattr(dictation, "_remember", lambda *a, **k: None)
    dictation._state.update(mode="writing", started=time.time())
    dictation._write(_speech())
    assert view.calls[-1] == ("done", "Final text.", False, "copied")
    assert "note" not in dictation._state
    shown = dictation_live._View()
    shown._begin(False)
    shown.visible, shown.generation = True, 1
    monkeypatch.setattr(dictation_live.threading, "Timer", lambda *a, **k: types.SimpleNamespace(start=lambda: None))
    shown._done(1, "Final text.", False, "copied")
    assert shown.hint.stringValue() == "Copied - paste with ⌘V"


def test_a_late_call_is_tied_to_its_own_dictation_not_the_newest(monkeypatch):
    posted = []
    monkeypatch.setattr(dictation_live.AppHelper, "callAfter", lambda fn, *a: posted.append(fn))
    ran = []
    monkeypatch.setattr(dictation_live._view, "_done", lambda g, f, p=True, n="": ran.append(g))
    monkeypatch.setattr(dictation_live._view, "_show", lambda g, h=False: None)
    dictation_live.show()
    first = dictation_live.generation()
    dictation_live.show()                                   # a newer dictation
    with dictation_live.bound(first):
        dictation_live.done("late")                        # from the first dictation's thread
    posted[-1]()
    assert ran == [first] and first != dictation_live.generation()    # the view drops it (generation mismatch)


def test_the_dictation_binds_its_own_view_generation(monkeypatch):
    got = []
    monkeypatch.setattr(dictation_live, "done", lambda *a: got.append(dictation_live._bound_generation()))
    dictation._state.clear()
    dictation._state.update(mode="writing", view_gen=5)
    dictation._live_view("done", "x", True)
    assert got == [5]
    dictation._state.clear()


def _count_level_updates(view):
    return sum(1 for c in view.calls if c[0] == "update" and c[1] is None)


def test_the_cap_stops_only_the_gemini_calls_not_the_level_updates(monkeypatch):
    view = _setup(monkeypatch, local=False, ready=False)
    monkeypatch.setattr(dictation, "PREVIEW_EVERY_GEMINI", 0.01)
    monkeypatch.setattr(dictation, "PREVIEW_MAX", 0.01)
    monkeypatch.setattr(dictation, "PREVIEW_CAP_GEMINI", 1)
    calls = []

    def fake(pcm):
        calls.append(1)
        dictation._rec.chunks.append(_speech(0.5))
        dictation._rec._bytes += 16000
        return "words"
    monkeypatch.setattr(dictation, "_preview_gemini", fake)
    _hold()
    dictation._live_start()
    time.sleep(0.4)
    mid = _count_level_updates(view)
    time.sleep(0.5)
    _release()
    assert len(calls) == 1 and _count_level_updates(view) > mid     # the loop is still alive after the cap


def test_a_429_stops_only_the_gemini_calls(monkeypatch):
    try:
        from mint.core import gemini_rest
    except ImportError:
        from mint import gemini_rest
    view = _setup(monkeypatch, local=False, ready=False)
    monkeypatch.setattr(dictation, "PREVIEW_EVERY_GEMINI", 0.01)
    monkeypatch.setattr(dictation, "PREVIEW_MAX", 0.01)

    def busy(pcm):
        dictation._rec.chunks.append(_speech(0.5))
        dictation._rec._bytes += 16000
        raise gemini_rest.GeminiError("busy", "429")
    monkeypatch.setattr(dictation, "_preview_gemini", busy)
    _hold()
    dictation._live_start()
    time.sleep(0.3)
    mid = _count_level_updates(view)
    time.sleep(0.4)
    _release()
    assert _count_level_updates(view) > mid


def test_the_preview_model_is_outside_the_final_chain_when_one_exists(monkeypatch):
    chain = set(dictation.HEAR) | set(dictation.TIDY)
    assert dictation._preview_model() not in chain and dictation._gemini_every() == dictation.PREVIEW_EVERY_GEMINI
    monkeypatch.setattr(dictation, "PREVIEW_ALT_MODELS", tuple(chain))           # none outside: keep HEAR[1], slower
    assert dictation._preview_model() == dictation.HEAR[1]
    assert dictation._gemini_every() >= 2.0
