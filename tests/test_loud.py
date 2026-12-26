# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint Lite's sound arithmetic without numpy (mint.voice.loud) gives what numpy gives."""

import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from mint.voice import loud

if sys.platform != "darwin":
    pytest.skip("macOS's Accelerate", allow_module_level=True)

ROOT = Path(__file__).resolve().parents[1]


def _sound(count: int, height: float = 0.2, seed: int = 1) -> bytes:
    rng = np.random.default_rng(seed)
    wave = rng.normal(0, height, count) * np.linspace(0.05, 1, count)
    return (np.clip(wave, -1, 1) * 32767).astype(np.int16).tobytes()


def _floats(pcm: bytes) -> np.ndarray:
    return np.frombuffer(pcm[: len(pcm) // 2 * 2], np.int16).astype(np.float32) / 32768


SOUNDS = [_sound(1), _sound(799), _sound(1600), _sound(16001, 0.01), _sound(40000, 0.6), bytes(6400),
          np.array([-32768, 32767] * 900, np.int16).tobytes(), _sound(3300) + b"\x07"]


@pytest.mark.parametrize("pcm", SOUNDS)
def test_levels_and_floats_are_numpys(pcm):
    want = _floats(pcm)
    assert loud.float_bytes(pcm) == want.tobytes()
    assert loud.peak(pcm) == pytest.approx(float(np.abs(want).max()), abs=1e-6)
    assert loud.level(pcm) == pytest.approx(float(np.sqrt(np.mean(want.astype(np.float64) ** 2))), abs=1e-5)
    frames = want[: want.size // 1600 * 1600].reshape(-1, 1600).astype(np.float64)
    assert loud.levels(pcm, 1600) == pytest.approx(list(np.sqrt((frames ** 2).mean(axis=1))), abs=1e-5)


def test_nothing_is_nothing():
    assert (loud.level(b""), loud.peak(b""), loud.levels(b"", 1600), loud.float_bytes(b"")) == (0.0, 0.0, [], b"")
    assert loud.mono(b"", 1, 48000, 16000) == b"" == loud.mono(bytes(8), 3, 48000, 16000)
    assert loud.brought_up(b"", 0.1, 20) == b""


@pytest.mark.parametrize("count", [1, 2, 3, 10, 57])
def test_percentile_is_numpys(count):
    values = list(np.random.default_rng(count).random(count))
    for q in (0, 10, 50, 90, 100):
        assert loud.percentile(values, q) == pytest.approx(float(np.percentile(values, q)))


@pytest.mark.parametrize("pcm", SOUNDS + [_sound(32000, 0.004), _sound(32000, 0.03)])
@pytest.mark.parametrize("most", [3.0, 24.0])
def test_quiet_speech_is_brought_up_as_numpy_did(pcm, most):
    samples, got = _floats(pcm), loud.brought_up(pcm, 0.09, most)
    if samples.size < 1600:
        assert got == pcm
        return
    frames = samples[: samples.size // 1600 * 1600].reshape(-1, 1600)
    speech, top = float(np.percentile(np.sqrt((frames ** 2).mean(axis=1)), 90)), float(np.abs(samples).max())
    gain = min(most, 0.09 / speech, 0.95 / top) if speech > 1e-5 else 0
    if gain <= 1:
        assert got == pcm
        return
    want = (np.clip(samples * gain, -1, 1) * 32767).astype(np.int16)
    assert np.abs(np.frombuffer(got, np.int16).astype(int) - want).max() <= 1          # a rounding, no more


@pytest.mark.parametrize("rate", [16000, 32000, 44100, 48000, 96000, 22050, 8000])
@pytest.mark.parametrize("channels", [1, 2, 3, 8])
def test_the_microphones_format_becomes_mints(rate, channels):
    count = rate // 20
    block = np.random.default_rng(rate + channels).normal(0, 0.6, (count, channels)).astype(np.float32)
    mono = block.mean(axis=1)
    if rate % 16000 == 0:
        step = rate // 16000
        mono = mono[: mono.size - mono.size % step].reshape(-1, step).mean(axis=1)
    else:
        mono = np.interp(np.arange(0, mono.size, rate / 16000), np.arange(mono.size), mono)
    want = (np.clip(mono, -1, 1) * 32767).astype(np.int16)
    got = np.frombuffer(loud.mono(block.tobytes(), channels, rate, 16000), np.int16)
    assert got.size == want.size
    assert np.abs(got.astype(int) - want).max() <= (2 if rate % 16000 == 0 else 9)      # of 32767


def test_a_dictation_loads_no_numpy():
    """Mint Lite would keep its 6 MB all day."""
    code = """
import sys
from mint.voice import dictation, local_speech
sent = []
local_speech._engine.call = lambda op, samples=None, **k: sent.append(len(samples)) or {"text": "hello"}
pcm = (b"\\x00\\x10\\x00\\xf0" * 1600 + bytes(6400)) * 6
capture = dictation.Capture.__new__(dictation.Capture)
capture.real_at, capture.on_level = 0, lambda level: None
capture.describe(pcm); capture._tell_level(pcm); dictation._level(pcm)
dictation.level_up(pcm); dictation._new_speech(pcm, 1.0); assert dictation._spoken(pcm)
local_speech._engine.call("transcribe", local_speech._floats(pcm))
assert sent == [len(pcm) * 2]
print("numpy" in sys.modules)
"""
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == "False", out.stdout + out.stderr
