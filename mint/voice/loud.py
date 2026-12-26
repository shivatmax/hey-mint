# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The little arithmetic a dictation needs (how loud, a gain, the microphone's format to 16 kHz mono) without numpy: Mint Lite
runs all day, and numpy is 6 MB it would keep from the first dictation on. macOS's Accelerate does it, through ctypes.
Sound is 16-bit mono PCM in bytes, a level is 0..1, as everywhere in Mint. The results are numpy's (tests/test_loud.py)."""

from __future__ import annotations

import ctypes
import functools
from array import array

_N, _P = ctypes.c_ulong, ctypes.c_void_p
_SIGNS = {
    "vDSP_vflt16": (_P, ctypes.c_long, _P, ctypes.c_long, _N),
    "vDSP_vfix16": (_P, ctypes.c_long, _P, ctypes.c_long, _N),
    "vDSP_vsmul": (_P, ctypes.c_long, _P, _P, ctypes.c_long, _N),
    "vDSP_vclip": (_P, ctypes.c_long, _P, _P, _P, ctypes.c_long, _N),
    "vDSP_rmsqv": (_P, ctypes.c_long, _P, _N),
    "vDSP_maxmgv": (_P, ctypes.c_long, _P, _N),
    "vDSP_desamp": (_P, ctypes.c_long, _P, _P, _N, _N),
    "vDSP_vlint": (_P, _P, ctypes.c_long, _P, ctypes.c_long, _N, _N),
}


@functools.lru_cache(maxsize=1)
def _dsp():
    lib = ctypes.CDLL("/System/Library/Frameworks/Accelerate.framework/Accelerate")
    for name, kinds in _SIGNS.items():
        call = getattr(lib, name)
        call.argtypes, call.restype = kinds, None
    return lib


def _of(value: float):
    return ctypes.byref(ctypes.c_float(value))


def _at(room: bytearray, offset: int = 0):
    """Where `room` is. (Not `c_float * count`: ctypes makes, and keeps for a while, a new class for every length.)"""
    return ctypes.byref(ctypes.c_char.from_buffer(room), offset)


def _floats(pcm) -> tuple[bytearray, int]:
    """-> (samples as floats -1..1, how many). Half a sample at the end is left out."""
    pcm = bytes(pcm)
    count = len(pcm) // 2
    out = bytearray(count * 4)
    if count:
        _dsp().vDSP_vflt16(pcm, 1, _at(out), 1, count)
        _dsp().vDSP_vsmul(_at(out), 1, _of(1 / 32768), _at(out), 1, count)
    return out, count


def _pcm(samples: bytearray, count: int) -> bytes:
    """Floats -> 16-bit, what is over the top cut off."""
    out = bytearray(count * 2)
    if count:
        lib = _dsp()
        lib.vDSP_vclip(_at(samples), 1, _of(-1.0), _of(1.0), _at(samples), 1, count)
        lib.vDSP_vsmul(_at(samples), 1, _of(32767.0), _at(samples), 1, count)
        lib.vDSP_vfix16(_at(samples), 1, _at(out), 1, count)
    return bytes(out)


def float_bytes(pcm) -> bytes:
    """The same sound as 32-bit floats (what the speech helper reads)."""
    return bytes(_floats(pcm)[0])


def _peak(samples: bytearray, count: int) -> float:
    out = ctypes.c_float()
    if count:
        _dsp().vDSP_maxmgv(_at(samples), 1, ctypes.byref(out), count)
    return out.value


def _levels(samples: bytearray, count: int, frame: int) -> list[float]:
    lib, out, found = _dsp(), ctypes.c_float(), []
    for at in range(0, count - frame + 1, frame):
        lib.vDSP_rmsqv(_at(samples, at * 4), 1, ctypes.byref(out), frame)
        found.append(out.value)
    return found


def level(pcm) -> float:
    """Its loudness (rms); 0 for nothing."""
    samples, count = _floats(pcm)
    return _levels(samples, count, count)[0] if count else 0.0


def peak(pcm) -> float:
    return _peak(*_floats(pcm))


def levels(pcm, frame: int) -> list[float]:
    """The loudness of every whole `frame` samples."""
    return _levels(*_floats(pcm), frame)


def percentile(values: list[float], q: float) -> float:
    """As numpy's: between two values, in proportion."""
    ranked = sorted(values)
    at = (len(ranked) - 1) * q / 100
    low = int(at)
    high = min(low + 1, len(ranked) - 1)
    return ranked[low] + (ranked[high] - ranked[low]) * (at - low)


def brought_up(pcm, target: float, most: float, frame: int = 1600) -> bytes:
    """Louder, so that its speech (the loudest tenth of the frames) is at `target`: never more than `most` times, never cut
    off at the top. As it is when it is loud enough, too short, or silent."""
    samples, count = _floats(pcm)
    if count < frame:
        return pcm
    speech, top = percentile(_levels(samples, count, frame), 90), _peak(samples, count)
    if speech <= 1e-5 or top <= 1e-5:
        return pcm
    gain = min(most, target / speech, 0.95 / top)
    if gain <= 1.0:
        return pcm
    _dsp().vDSP_vsmul(_at(samples), 1, _of(gain), _at(samples), 1, count)
    return _pcm(samples, count)


def mono(block: bytes, channels: int, rate: int, want: int) -> bytes:
    """The microphone's own format (32-bit floats, its channels, its rate) -> 16-bit mono at `want` a second: the channels
    are averaged, and so are the samples when `rate` is a multiple of `want` (else it goes in a straight line between two)."""
    lib, have = _dsp(), len(block) // 4 // channels
    step = rate // want if rate % want == 0 else 1
    count, wide = have // step, channels * step
    if not count:
        return b""
    share, out = array("f", [1 / wide]) * wide, bytearray((count + 2) * 4)
    lib.vDSP_desamp(bytes(block), wide, share.tobytes(), _at(out), count, wide)
    if rate % want == 0:
        return _pcm(out, count)
    out[count * 4:] = out[count * 4 - 4:count * 4] * 2     # (after the last one: the same)
    ratio, places = rate / want, array("f")
    while len(places) * ratio < count:
        places.append(len(places) * ratio)
    line = bytearray(len(places) * 4)
    lib.vDSP_vlint(_at(out), places.tobytes(), 1, _at(line), 1, len(places), count + 2)
    return _pcm(line, len(places))
