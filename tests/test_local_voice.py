# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""voice/local_voice.py: which voice says what. No sound is made and no helper is started."""
import json

import numpy as np
import pytest

from mint.core import local_brain, prefs
from mint.voice import local_voice as lv


@pytest.fixture
def helper(monkeypatch):
    said = []

    class Worker:
        broken, warm = False, False

        def has(self, voice):
            return self.warm

        def call(self, request, timeout=0):
            said.append((request["voice"], request["language"], request["text"]))
            if self.broken and request["voice"] != "mac":
                raise lv.VoiceError("no")
            return {"n": 2}, b"\0\0"
    worker = Worker()
    monkeypatch.setattr(lv, "_worker", worker)
    monkeypatch.setattr(lv, "ready", lambda: True)
    monkeypatch.setattr(local_brain, "pressure", lambda: 1)
    return worker, said


@pytest.mark.parametrize("wish,ready,voice", [
    ("", True, "supertonic:F1"), ("", False, "mac"), ("mac", True, "mac"), ("supertonic:M5", True, "supertonic:M5"),
    ("supertonic:M5", False, "mac"), ("supertonic:Q9", True, "supertonic:F1"), ("mac:com.example.voice", True, "mac:com.example.voice")])
def test_the_choice(monkeypatch, wish, ready, voice):
    monkeypatch.setattr(prefs, "get", lambda k, *a: wish)
    monkeypatch.setattr(lv, "ready", lambda: ready)
    assert lv.selected() == voice


def test_each_sentence_gets_a_voice_that_speaks_its_language(helper):
    _, said = helper
    assert len(list(lv.speak("Bonjour, je suis content de vous voir aujourd'hui. 你好，很高兴见到你。", "fr", "supertonic:F1"))) == 2
    assert [(v, lang) for v, lang, _ in said] == [("supertonic:F1", "fr"), ("mac", "zh")]


def test_short_memory_uses_the_small_voice_unless_the_big_one_is_loaded(helper, monkeypatch):
    worker, _ = helper
    monkeypatch.setattr(local_brain, "pressure", lambda: 2)
    assert lv.for_language("supertonic:F1", "en") == "mac"
    worker.warm = True
    assert lv.for_language("supertonic:F1", "en") == "supertonic:F1"


def test_a_natural_voice_that_fails_is_replaced_not_silent(helper):
    worker, said = helper
    worker.broken = True
    assert list(lv.speak("Hello there.", "en", "supertonic:F1")) == [b"\0\0"]
    assert [v for v, _, _ in said] == ["supertonic:F1", "mac"]


@pytest.mark.parametrize("text,hint,language", [
    ("Done.", "en", "en"), ("Done.", "", "en"), ("Listo.", "es", "es"), ("नमस्ते, कैसे हैं आप?", "en", "hi"), ("今日はいい天気です", "", "ja"),
    ("今天天气很好", "", "zh"), ("Привет, как дела у тебя сегодня?", "", "ru"), ("مرحبا كيف حالك", "", "ar"), ("", "de", "de")])
def test_language(text, hint, language):
    assert lv.language_of(text, hint) == language


def test_what_is_said_of_a_written_answer():
    text = lv.sayable("## Result\n- **Two** files 🎉, see [the page](https://example.com/a/b?c=1) or https://www.example.org/x/y")
    assert text == "Result\nTwo files , see the page or example.org"
    assert "`" not in lv.sayable("run `make test`") and "secret" not in lv.sayable("so:\n```\nsecret = 1\n```\ndone")


def test_long_text_is_cut_into_pieces_and_loses_nothing():
    text = "One. " + "word " * 200 + "end. " + "Yes, " * 60 + "ok. !!! 好的。再见。"
    pieces = lv.sentences(text)
    assert all(0 < len(p) <= lv.LONGEST for p in pieces)
    keep = lambda s: "".join(c for c in s if c.isalnum())
    assert keep("".join(pieces)) == keep(text)


def test_a_sentence_keeps_its_tone_at_another_rate():
    rate = 44100
    tone = np.sin(2 * np.pi * 440 * np.arange(rate) / rate).astype(np.float32)
    out = lv.resample(tone, rate)
    assert abs(len(out) - lv.RATE) <= 1
    assert abs(int(np.argmax(np.abs(np.fft.rfft(out)))) - 440) <= 1 and 0.9 < np.abs(out).max() < 1.1
    loud = lv._pcm(np.full(100, 3.0, dtype=np.float32), lv.RATE)
    assert np.frombuffer(loud, dtype="<i2").max() == 32767


def test_the_files_are_pinned():
    assert len(lv.FILES) == 16 and all(len(sha) == 64 and size > 0 for _f, size, sha in lv.FILES)
    assert len(lv.SUPERTONIC["revision"]) == 40 and {f"voice_styles/{n}.json" for n, _ in lv.NATURAL} <= {f for f, *_ in lv.FILES}
    json.dumps(lv.job())
