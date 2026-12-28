# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Text to speech on this Mac: no key, nothing sent anywhere.

Two kinds of voice, both answering with the 24 kHz sound Mint plays:

* "mac"         the voices macOS brings (39 languages here, nothing to download, about 60 MB while it speaks). The
                best one installed for the language is taken; System Settings has better ones to download.
* "supertonic"  Supertonic 3 (Supertone, OpenRAIL-M): ten natural voices, 31 languages, about 400 MB to download and
                500 MB of memory while it speaks. It reads plain text, so it needs no dictionary for each language.

The work is done in a helper process, stopped after UNLOAD_AFTER quiet seconds: its memory comes back whole. A text is
spoken sentence by sentence, so the first sound comes before the rest is ready, and stopping is immediate.

    speak(text, language)  yields pieces of sound        voices()  what to choose from      ready() download() remove()
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import threading
import time
from collections.abc import Iterator
from pathlib import Path

from mint.core import download as fetching

log = logging.getLogger("mint.voice.local_voice")

FOLDER = Path(os.environ.get("MINT_LOCAL_VOICE") or Path.home() / "Library" / "Application Support" / "Mint" / "local-voice")
RATE = 24000                     # what Mint's speaker takes (config.RECEIVE_SAMPLE_RATE)
UNLOAD_AFTER = 60.0
TIMEOUT = 30.0                   # s for one sentence
LONGEST = 220                    # characters spoken in one go
STEPS = 5                        # Supertonic's quality steps: 5 sounds clean and runs 5x faster than speech here
SPEED = 1.05                     # its own normal pace
THREADS = 2                      # more is slower on Apple's mixed cores

SUPERTONIC = {
    "repo": "Supertone/supertonic-3", "revision": "3cadd1ee6394adea1bd021217a0e650ede09a323",
    "license": "OpenRAIL-M", "license_url": "https://huggingface.co/Supertone/supertonic-3/blob/main/LICENSE",
}
FILES = [
    ("onnx/duration_predictor.onnx", 3700147,
     "c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db"),
    ("onnx/text_encoder.onnx", 36416150,
     "c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff"),
    ("onnx/tts.json", 8253,
     "42078d3aef1cd43ab43021f3c54f47d2d75ceb4e75f627f118890128b06a0d09"),
    ("onnx/unicode_indexer.json", 277676,
     "9bf7346e43883a81f8645c81224f786d43c5b57f3641f6e7671a7d6c493cb24f"),
    ("onnx/vector_estimator.onnx", 256534781,
     "883ac868ea0275ef0e991524dc64f16b3c0376efd7c320af6b53f5b780d7c61c"),
    ("onnx/vocoder.onnx", 101424195,
     "085de76dd8e8d5836d6ca66826601f615939218f90e519f70ee8a36ed2a4c4ba"),
    ("voice_styles/F1.json", 292046,
     "bbdec6ee00231c2c742ad05483df5334cab3b52fda3ba38e6a07059c4563dbc2"),
    ("voice_styles/F2.json", 292423,
     "7c722c6a72707b1a77f035d67f0d1351ba187738e06f7683e8c72b1df3477fc6"),
    ("voice_styles/F3.json", 290794,
     "12f6ef2573baa2defa1128069cb59f203e3ab67c92af77b42df8a0e3a2f7c6ab"),
    ("voice_styles/F4.json", 291808,
     "c2fa764c1225a76dfc3e2c73e8aa4f70d9ee48793860eb34c295fff01c2e032b"),
    ("voice_styles/F5.json", 291479,
     "45966e73316415626cf41a7d1c6f3b4c70dbc1ba2bee5c1978ef0ce33244fc8d"),
    ("voice_styles/M1.json", 291748,
     "e35604687f5d23694b8e91593a93eec0e4eca6c0b02bb8ed69139ab2ea6b0a5b"),
    ("voice_styles/M2.json", 292055,
     "b76cbf62bac707c710cf0ae5aba5e31eea1a6339a9734bfae33ab98499534a50"),
    ("voice_styles/M3.json", 290198,
     "ea1ac35ccb91b0d7ecad533a2fbd0eec10c91513d8951e3b25fbba99954e159b"),
    ("voice_styles/M4.json", 291522,
     "ca8eefad4fcd989c9379032ff3e50738adc547eeb5e221b82593a6d7b3bac303"),
    ("voice_styles/M5.json", 291469,
     "dd22b92740314321f8ae11c5e87f8dd60d060f15dd3a632b5adf77f471f77af2"),
]
SUPERTONIC_LANGUAGES = frozenset(("en ko ja ar bg cs da de el es et fi fr hi hr hu id it lt lv nl pl pt ro ru sk sl sv "
                                  "tr uk vi").split())
NATURAL = [("F1", "Calm, warm"), ("F2", "Bright, young"), ("F3", "Clear, like a presenter"), ("F4", "Crisp"),
           ("F5", "Soft, slow"), ("M1", "Lively"), ("M2", "Deep, serious"), ("M3", "Polished"), ("M4", "Soft, neutral"),
           ("M5", "Warm, like a storyteller")]
DEFAULT_NATURAL = "F1"


class VoiceError(RuntimeError):
    pass


# --- files --------------------------------------------------------------------------------------------------------

_jobs = fetching.Jobs()


def _path(file: str) -> Path:
    return FOLDER / "supertonic-3" / file


def ready() -> bool:
    """The natural voices are downloaded (the Mac's own ones always are)."""
    return all(_path(f).is_file() and _path(f).stat().st_size == size for f, size, _ in FILES)


def size() -> int:
    return sum(size for _, size, _ in FILES)


def job() -> dict:
    return _jobs.get("supertonic")


def download(on_change=None) -> bool:
    if ready():
        return False
    base = f"https://huggingface.co/{SUPERTONIC['repo']}/resolve/{SUPERTONIC['revision']}/"
    return _jobs.start("supertonic", [(base + f, _path(f), size, sha) for f, size, sha in FILES], on_change)


def cancel() -> None:
    _jobs.cancel("supertonic")


def partial() -> int:
    """Bytes that a stopped download left."""
    from mint.core import download as files
    return files.partial(_path(""))


def remove() -> str:
    if not _jobs.settle("supertonic"):
        return "Still stopping the download - try again in a moment."
    _worker.stop()
    had = _path("").exists()
    shutil.rmtree(_path(""), ignore_errors=True)
    return "Removed." if had else "It wasn't downloaded."


# --- the choice ---------------------------------------------------------------------------------------------------

def selected() -> str:
    """"mac", "mac:<voice identifier>" or "supertonic:F1": the user's choice, else the best that is here."""
    from mint.core import prefs
    chosen = str(prefs.get("local_voice") or "")
    kind, _, name = chosen.partition(":")
    if kind == "mac" or (kind == "supertonic" and name in dict(NATURAL) and ready()):
        return chosen
    return f"supertonic:{DEFAULT_NATURAL}" if ready() else "mac"


def for_language(chosen: str, language: str) -> str:
    """The voice that says this: the chosen one, unless it can't speak the language or memory is short."""
    if chosen.startswith("supertonic"):
        from mint.core import local_brain
        if language not in SUPERTONIC_LANGUAGES or not ready():
            return "mac"
        if local_brain.pressure() >= 2 and not _worker.has(chosen):
            return "mac"                          # 60 MB instead of 500
    return chosen


def voices() -> list[dict]:
    """The Mac's own voices: id, name, language, quality (1 basic, 2 enhanced, 3 premium)."""
    try:
        return _worker.call({"op": "voices"})[0]["voices"]
    except (VoiceError, KeyError):
        return []


# --- text ---------------------------------------------------------------------------------------------------------

_SCRIPTS = (("hi", 0x0900, 0x097F), ("bn", 0x0980, 0x09FF), ("ta", 0x0B80, 0x0BFF), ("te", 0x0C00, 0x0C7F),
            ("ja", 0x3040, 0x30FF), ("ko", 0xAC00, 0xD7AF), ("ko", 0x1100, 0x11FF), ("ar", 0x0600, 0x06FF),
            ("he", 0x0590, 0x05FF), ("th", 0x0E00, 0x0E7F), ("el", 0x0370, 0x03FF))
_SURE = 25                       # letters from which the system's guess of a Latin or Cyrillic language is trusted
_LATIN_GUESSES = frozenset("en es fr de it pt nl pl tr vi cs ro hu sv id".split())


def language_of(text: str, hint: str = "") -> str:
    """The language to say it in. A script of its own decides; short Latin text can't be told ("Done." is Italian to
    the system), so there the hint (what the user spoke) wins."""
    letters = [c for c in text if c.isalpha()]
    counts: dict[str, int] = {}
    for c in letters:
        for code, low, high in _SCRIPTS:
            if low <= ord(c) <= high:
                counts[code] = counts.get(code, 0) + 1
    if counts and max(counts.values()) * 3 >= len(letters):
        return "ja" if counts.get("ja") else max(counts, key=counts.get)
    han = sum(0x4E00 <= ord(c) <= 0x9FFF for c in letters)
    if han * 3 >= len(letters) > 0:
        return "ja" if hint == "ja" else "zh"
    cyrillic = sum(0x0400 <= ord(c) <= 0x04FF for c in letters) * 2 > len(letters) > 0
    if cyrillic:                     # (the system took a short Russian greeting for Bulgarian)
        own = set("".join(letters).lower())
        if own & set("ыэё"):
            return "ru"
        if own & set("іїєґ"):
            return "uk"
        guess = hint if hint in ("ru", "uk", "bg", "sr") else _guess(text) if len(letters) >= 4 * _SURE else ""
        return guess if guess in ("ru", "uk", "bg", "sr") else "ru"
    guess = _guess(text) if len(letters) >= _SURE else ""
    if guess in _LATIN_GUESSES:
        return guess
    return hint if hint in _LATIN_GUESSES else "en"


def _guess(text: str) -> str:
    try:
        from Foundation import NSLinguisticTagger
        return str(NSLinguisticTagger.dominantLanguageForString_(text) or "").split("-")[0]
    except Exception:
        return ""


_LINK = re.compile(r"https?://(?:www\.)?([^\s/)\]>]+)[^\s)\]>]*")


def sayable(text: str) -> str:
    """What is said of a written answer: no markdown signs, no emoji, a link by its site."""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = _LINK.sub(r"\1", text)
    text = re.sub(r"^\s*(?:[-*•]|#+|>)\s+", "", text, flags=re.M)
    text = re.sub(r"[*_`#~|]+", " ", text)
    text = "".join(c for c in text if not _picture(ord(c)))
    return re.sub(r" ?\n ?", "\n", re.sub(r"[ \t]+", " ", text)).strip()


def _picture(code: int) -> bool:
    return 0x1F000 <= code <= 0x1FAFF or 0x2600 <= code <= 0x27BF or code in (0xFE0F, 0x20E3) or 0x2190 <= code <= 0x21FF


def sentences(text: str) -> list[str]:
    """Pieces to say one after the other: whole sentences, long ones cut at a comma or a space, tiny ones joined."""
    out: list[str] = []
    for part in re.split(r"(?<=[.!?…])\s+|(?<=[。！？।])\s*|\n+", text):
        part = part.strip()
        while len(part) > LONGEST:
            cut = max(part.rfind(mark, 60, LONGEST) for mark in (", ", "; ", ": ", "，", "、"))
            cut = cut if cut > 0 else part.rfind(" ", 60, LONGEST)
            cut = cut if cut > 0 else LONGEST - 1
            out.append(part[:cut + 1].strip())
            part = part[cut + 1:].strip()
        if not any(c.isalnum() for c in part):
            continue
        if out and len(part) < 12 and len(out[-1]) + len(part) < LONGEST and len(out) > 1:
            out[-1] += " " + part
        else:
            out.append(part)
    return out


def speak(text: str, language: str = "", voice: str | None = None) -> Iterator[bytes]:
    """The sound of it, a sentence at a time (24 kHz, 16 bit, mono). Stop reading to stop the work."""
    text = sayable(text)
    chosen = voice or selected()
    for sentence in sentences(text):
        spoken = language_of(sentence, language)
        use = for_language(chosen, spoken)
        try:
            yield _worker.call({"op": "say", "text": sentence, "language": spoken, "voice": use})[1]
        except VoiceError as problem:
            if use == "mac":
                raise
            log.info("voice %s: %s; the Mac's own voice says it", use, problem)
            yield _worker.call({"op": "say", "text": sentence, "language": spoken, "voice": "mac"})[1]


def warm(language: str = "") -> None:
    """Get the voice ready in the background: an answer is on its way."""
    use = for_language(selected(), language or "en")
    if not _worker.has(use):
        threading.Thread(target=_quietly, args=(use, language or "en"), daemon=True, name="voice-warm").start()


def _quietly(voice: str, language: str) -> None:
    try:
        _worker.call({"op": "warm", "voice": voice, "language": language})
    except VoiceError as problem:
        log.info("voice not ready ahead: %s", problem)


# --- the helper, Mint's side --------------------------------------------------------------------------------------

class _Worker:
    """One helper process, one request at a time. A request is a line of JSON; so is the answer, followed by the sound
    it announces ("n" bytes)."""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.proc = None
        self.used_at = 0.0
        self.timer: threading.Timer | None = None
        self.loaded: set[str] = set()

    def has(self, voice: str) -> bool:
        return self.proc is not None and self.proc.poll() is None and voice.partition(":")[0] in self.loaded

    def _start(self) -> None:
        import subprocess
        import sys
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(p for p in sys.path if p), PYTHONUNBUFFERED="1")
        self.proc = subprocess.Popen([sys.executable, "-m", __name__, "--worker"], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
        self.loaded = set()
        log.info("voice helper started (pid %s)", self.proc.pid)

    def call(self, request: dict, timeout: float = TIMEOUT) -> tuple[dict, bytes]:
        with self.lock:
            for attempt in (1, 2):
                if self.proc is None or self.proc.poll() is not None:
                    self._start()
                answer, sound = self._exchange(request, timeout)
                if answer is not None:
                    break
                self.stop()                       # died or hung: a fresh one, once
                if attempt == 2:
                    raise VoiceError("the voice helper stopped")
            self.used_at = time.monotonic()
            self._arm()
            if "error" in answer:
                raise VoiceError(answer["error"])
            if voice := request.get("voice"):
                self.loaded.add(voice.partition(":")[0])
            return answer, sound

    def _exchange(self, request: dict, timeout: float) -> tuple[dict | None, bytes]:
        import select
        try:
            self.proc.stdin.write((json.dumps(request) + "\n").encode())
            self.proc.stdin.flush()
            if not select.select([self.proc.stdout], [], [], timeout)[0]:
                return None, b""
            answer = json.loads(self.proc.stdout.readline())
            count = int(answer.get("n") or 0)
            sound = self.proc.stdout.read(count) if count else b""
            return (answer, sound) if len(sound) == count else (None, b"")
        except (OSError, ValueError, AttributeError):
            return None, b""

    def _arm(self) -> None:
        if self.timer is not None:
            self.timer.cancel()
        self.timer = threading.Timer(UNLOAD_AFTER, self._idle)
        self.timer.daemon = True
        self.timer.start()

    def _idle(self) -> None:
        with self.lock:
            if self.proc is None:
                return
            if time.monotonic() - self.used_at < UNLOAD_AFTER - 1:
                self._arm()
                return
            log.info("voice helper stopped (unused %ds)", int(UNLOAD_AFTER))
            self.stop()

    def stop(self) -> None:
        import subprocess
        with self.lock:
            if self.timer is not None:
                self.timer.cancel()
                self.timer = None
            proc, self.proc, self.loaded = self.proc, None, set()
            if proc is None:
                return
            for pipe in (proc.stdin, proc.stdout):
                try:
                    pipe.close()
                except OSError:
                    pass
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)


_worker = _Worker()


def shutdown() -> None:
    _worker.stop()


import atexit  # noqa: E402

atexit.register(shutdown)


# --- the helper, its own side -------------------------------------------------------------------------------------

def resample(samples, rate: int):
    """One whole sentence to RATE. By its spectrum: a sentence starts and ends in silence, so nothing wraps around, and
    what 24 kHz can't hold is left out instead of folding back as noise."""
    import numpy as np
    samples = np.asarray(samples, dtype=np.float32)
    if rate == RATE or samples.size == 0:
        return samples
    n = int(round(samples.size * RATE / rate))
    spectrum = np.fft.rfft(samples)
    keep = min(spectrum.size, n // 2 + 1)
    fitted = np.zeros(n // 2 + 1, dtype=spectrum.dtype)
    fitted[:keep] = spectrum[:keep]
    return (np.fft.irfft(fitted, n) * (n / samples.size)).astype(np.float32)


def _pcm(samples, rate: int) -> bytes:
    import numpy as np
    return (np.clip(resample(samples, rate), -1.0, 1.0) * 32767.0).astype("<i2").tobytes()


class _MacVoice:
    def __init__(self) -> None:
        import AVFoundation
        self.av = AVFoundation
        self.synth = AVFoundation.AVSpeechSynthesizer.alloc().init()
        self.found: dict[str, object] = {}

    def all(self) -> list[dict]:
        rows = []
        for voice in self.av.AVSpeechSynthesisVoice.speechVoices():
            known = str(voice.identifier())
            traits = int(voice.voiceTraits()) if hasattr(voice, "voiceTraits") else 0
            if traits & 1 or ".eloquence." in known or ".speech.synthesis." in known:
                continue                          # joke voices, and the old robot ones
            rows.append({"id": known, "name": str(voice.name()), "language": str(voice.language()),
                         "quality": int(voice.quality())})
        return rows

    def _voice(self, language: str, wanted: str):
        key = wanted or language
        if key not in self.found:
            voice = self.av.AVSpeechSynthesisVoice.voiceWithIdentifier_(wanted) if wanted else None
            if voice is None or str(voice.language()).split("-")[0] != language:
                rows = [r for r in self.all() if r["language"].split("-")[0] == language]
                if not rows:
                    raise ValueError(f"this Mac has no voice for {language}")
                usual = {"en": "en-US", "es": "es-ES", "fr": "fr-FR", "pt": "pt-BR", "zh": "zh-CN"}.get(language)
                best = max(rows, key=lambda r: (r["quality"], r["language"] == usual))
                voice = self.av.AVSpeechSynthesisVoice.voiceWithIdentifier_(best["id"])
            self.found[key] = voice
        return self.found[key]

    def say(self, text: str, language: str, wanted: str) -> bytes:
        import numpy as np
        from Foundation import NSDate, NSRunLoop
        speech = self.av.AVSpeechUtterance.speechUtteranceWithString_(text)
        speech.setVoice_(self._voice(language, wanted))
        pieces, state = [], {"rate": 22050, "done": False}

        def heard(buffer) -> None:
            count = int(buffer.frameLength())
            if count == 0:
                state["done"] = True
                return
            state["rate"] = int(buffer.format().sampleRate())
            channels = buffer.floatChannelData()
            if channels is not None:
                pieces.append(np.array(channels[0][:count], dtype=np.float32))
            else:
                pieces.append(np.array(buffer.int16ChannelData()[0][:count], dtype=np.float32) / 32768.0)

        self.synth.writeUtterance_toBufferCallback_(speech, heard)
        until = time.monotonic() + TIMEOUT - 5
        while not state["done"] and time.monotonic() < until:
            NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.01))
        if not pieces:
            raise ValueError("the Mac's voice said nothing")
        return _pcm(np.concatenate(pieces), state["rate"])


_SAME = {"–": "-", "—": "-", "‑": "-", "“": '"', "”": '"', "‘": "'", "’": "'", "´": "'", "`": "'", "_": " ", "|": " ",
         "/": " ", "#": " ", "[": " ", "]": " ", "@": " at "}


class _Supertonic:
    """Text ids -> how long it takes -> noise shaped into speech in STEPS steps -> sound."""

    def __init__(self) -> None:
        import onnxruntime as ort
        options = ort.SessionOptions()
        options.intra_op_num_threads, options.inter_op_num_threads = THREADS, 1
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")     # no busy waiting between steps
        self.nets = {name: ort.InferenceSession(str(_path(f"onnx/{name}.onnx")), options,
                                                providers=["CPUExecutionProvider"])
                     for name in ("duration_predictor", "text_encoder", "vector_estimator", "vocoder")}
        shape = json.loads(_path("onnx/tts.json").read_text())
        self.rate = int(shape["ae"]["sample_rate"])
        self.squeeze = int(shape["ttl"]["chunk_compress_factor"])
        self.frame = int(shape["ae"]["base_chunk_size"]) * self.squeeze
        self.depth = int(shape["ttl"]["latent_dim"]) * self.squeeze
        self.ids = json.loads(_path("onnx/unicode_indexer.json").read_text())
        self.styles: dict[str, tuple] = {}

    def _style(self, name: str) -> tuple:
        import numpy as np
        if name not in self.styles:
            stored = json.loads(_path(f"voice_styles/{name}.json").read_text())
            self.styles[name] = tuple(np.array(stored[part]["data"], dtype=np.float32).reshape(stored[part]["dims"])
                                      for part in ("style_ttl", "style_dp"))
        return self.styles[name]

    def _ids(self, text: str, language: str):
        import unicodedata

        import numpy as np
        for old, new in _SAME.items():
            text = text.replace(old, new)
        text = re.sub(r"\s+", " ", re.sub(r" +([,.!?;:])", r"\1", text)).strip()
        if text[-1] not in ".!?;:,…。！？।":
            text += "."
        text = f"<{language}>{unicodedata.normalize('NFKD', text)}</{language}>"
        known = [self.ids[ord(c)] for c in text if ord(c) < len(self.ids) and self.ids[ord(c)] >= 0]
        return np.array([known], dtype=np.int64)

    def say(self, text: str, language: str, name: str) -> bytes:
        import numpy as np
        ttl, dp = self._style(name if name in dict(NATURAL) else DEFAULT_NATURAL)
        ids = self._ids(text, language)
        mask = np.ones((1, 1, ids.shape[1]), dtype=np.float32)
        nets = self.nets
        seconds = nets["duration_predictor"].run(None, {"text_ids": ids, "style_dp": dp, "text_mask": mask})[0]
        seconds = float(np.ravel(seconds)[0]) / SPEED
        meaning = nets["text_encoder"].run(None, {"text_ids": ids, "style_ttl": ttl, "text_mask": mask})[0]
        frames = max(1, -(-int(seconds * self.rate) // self.frame))
        shape = np.random.default_rng(7).standard_normal((1, self.depth, frames)).astype(np.float32)
        whole = np.ones((1, 1, frames), dtype=np.float32)
        for step in range(STEPS):
            shape = nets["vector_estimator"].run(None, {
                "noisy_latent": shape, "text_emb": meaning, "style_ttl": ttl, "text_mask": mask, "latent_mask": whole,
                "current_step": np.array([step], dtype=np.float32), "total_step": np.array([STEPS], dtype=np.float32)})[0]
        sound = np.ravel(nets["vocoder"].run(None, {"latent": shape})[0])[:int(seconds * self.rate)]
        return _pcm(sound, self.rate)


def _serve() -> None:
    """Answer requests on stdin until it closes."""
    import sys
    stdin = sys.stdin.buffer
    stdout = os.fdopen(os.dup(1), "wb")           # (nothing a library prints may land in the middle of an answer)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    loaded: dict[str, object] = {}

    def engine(kind: str):
        if kind not in loaded:
            loaded[kind] = _MacVoice() if kind == "mac" else _Supertonic()
        return loaded[kind]

    while line := stdin.readline():
        sound = b""
        try:
            request = json.loads(line)
            op = request.get("op")
            kind, _, name = str(request.get("voice") or "mac").partition(":")
            answer: dict = {}
            if op == "voices":
                answer["voices"] = engine("mac").all()
            elif op == "say":
                sound = engine(kind).say(request["text"], request["language"], name)
            elif op == "warm":                    # a word said to nobody: the first real one comes sooner
                engine(kind).say("Ok.", request["language"], name)
            else:
                raise ValueError(f"unknown request {op!r}")
            answer["n"] = len(sound)
        except Exception as error:
            answer, sound = {"error": str(error)[:300] or type(error).__name__}, b""
        stdout.write((json.dumps(answer) + "\n").encode() + sound)
        stdout.flush()


if __name__ == "__main__":
    import sys as _sys
    if _sys.argv[1:] == ["--worker"]:
        _serve()
