# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Speech to text on this Mac: open models (NVIDIA Parakeet, Whisper, Qwen3-ASR...) run by transcribe.cpp, the
engine of the Handy dictation app (github.com/cjpais/Handy), through its own Python package `transcribe_cpp`
(ggml, Metal on Apple silicon). Nothing leaves the Mac.

* CATALOG - a few curated models (from Handy's catalog: pinned Hugging Face revision, file, size, sha256, its
  benchmark numbers). Parakeet Unified English is the default (~4% word errors, 7 s of speech in ~0.07 s here).
  HELPERS - Silero voice detection and Sortformer speaker labels, for meetings.
* Files live in ~/Library/Application Support/Mint/speech-models. A model Handy (or any hf-hub app) already
  downloaded into ~/.cache/huggingface is used where it lies - never downloaded twice, never deleted by Mint. Other
  programs write there, so its sha256 is checked before it is first loaded (checked()).
* download(): Hugging Face, then Handy's mirror; resumes a partial file (Range), checks size and sha256 before the
  file counts as installed, can be cancelled. Progress via status().
* transcribe(): loads the chosen model on first use (memory-mapped: mostly page cache, not Mint's memory), keeps it
  while it's used, and frees it after UNLOAD_AFTER idle seconds (battery and memory, as Handy's model_unload).
  Long audio is cut at pauses into pieces of at most PIECE seconds.

speech_text.py tidies what it hears (filler words, your own words spelled right).
"""

from __future__ import annotations

import hashlib
import logging
import os
import threading
import time
from pathlib import Path

log = logging.getLogger("mint.voice.local_speech")

FOLDER = Path.home() / "Library" / "Application Support" / "Mint" / "speech-models"
HF_CACHE = Path(os.environ.get("HF_HUB_CACHE") or Path(os.environ.get("HF_HOME") or Path.home() / ".cache" /
                                                       "huggingface") / "hub")
MIRRORS = ("https://huggingface.co/{repo}/resolve/{revision}/{file}",
           "https://blob.handy.computer/{repo}/{revision}/{file}")
DEFAULT = "parakeet-unified-en-0.6b"
UNLOAD_AFTER = 300.0          # seconds unused before the model is let go (Handy: "min5")
PIECE = 30.0                  # longest stretch of audio sent in one run (cut at a pause)
RATE = 16000
PREVIEW_TIMEOUT = 3.0         # a live-dictation preview slower than this is dropped (the helper is never killed for it)

# Benchmarks are Handy's (FLEURS test, Q8_0): word errors in %, speed = times faster than real time on a laptop GPU.
CATALOG = [
    {"id": "parakeet-unified-en-0.6b", "name": "Parakeet Unified (English)",
     "blurb": "The best for English: most accurate and fastest; Hinglish comes out in Latin letters. Handy's "
              "default.", "languages": ["en"],
     "langs_label": "English", "errors": {"en": 3.99}, "speed": 25.3,
     "repo": "handy-computer/parakeet-unified-en-0.6b-gguf", "revision": "7e948f21b7bdbac698d3318db9d350f1096f3b6c",
     "file": "parakeet-unified-en-0.6b-Q8_0.gguf", "size": 731357568,
     "sha256": "4b50b6dd862bf6e346929aaf4f5eaacec003bfa3f56462d6c874b41ef2f38795", "license": "CC-BY-4.0"},
    {"id": "nemotron-3.5-asr-streaming-0.6b", "name": "Nemotron 3.5 (32 languages)",
     "blurb": "Many languages at Parakeet speed - the most accurate here for Hindi, which it writes in "
              "Devanagari (Hinglish too: for Hinglish in Latin letters, Parakeet Unified does better).",
     "languages": ["en", "es", "fr", "it", "pt", "nl", "de", "tr", "ru", "ar", "hi", "ja", "ko", "vi", "uk", "pl",
                   "sv", "cs", "nb", "da", "bg", "fi", "hr", "sk", "zh", "hu", "ro", "et"],
     "langs_label": "32 languages incl. Hindi", "errors": {"en": 7.9, "hi": 8.61}, "speed": 17.1,
     "repo": "handy-computer/nemotron-3.5-asr-streaming-0.6b-gguf",
     "revision": "6d44e540bc31b0de1dbe174a3cea87f53a7f22fb", "file": "nemotron-3.5-asr-streaming-0.6b-Q8_0.gguf",
     "size": 751094240, "sha256": "b94545b313b3223fda7b2857a52681da813935c2127643d1e9ff0c23d988089c",
     "license": "NVIDIA Open Model License"},
    {"id": "parakeet-tdt-0.6b-v3", "name": "Parakeet V3 (25 European languages)",
     "blurb": "Fast and accurate in English and 24 European languages; detects the language itself.",
     "languages": ["bg", "hr", "cs", "da", "nl", "en", "et", "fi", "fr", "de", "el", "hu", "it", "lv", "lt", "mt",
                   "pl", "pt", "ro", "ru", "sk", "sl", "es", "sv", "uk"],
     "langs_label": "25 European languages", "errors": {"en": 4.83, "de": 5.24}, "speed": 25.1,
     "repo": "handy-computer/parakeet-tdt-0.6b-v3-gguf", "revision": "85ac09ea12fc4b1112fa76810059364bc6adc9de",
     "file": "parakeet-tdt-0.6b-v3-Q8_0.gguf", "size": 739508576,
     "sha256": "5859f77944efcd8eafa23a6350731960b2b55b2203df51f319665c807d802cc7", "license": "CC-BY-4.0"},
    {"id": "Qwen3-ASR-0.6B", "name": "Qwen3-ASR (30 languages)",
     "blurb": "Strong for Chinese, Japanese, Korean and other Asian languages, with English and Hindi.",
     "languages": ["zh", "en", "yue", "ar", "de", "fr", "es", "pt", "id", "it", "ko", "ru", "th", "vi", "ja", "tr",
                   "hi", "ms", "nl", "sv", "da", "fi", "pl", "cs", "fil", "fa", "el", "ro", "hu", "mk"],
     "langs_label": "30 languages, Asian and Hindi", "errors": {"en": 4.23, "hi": 12.68}, "speed": 9.7,
     "repo": "handy-computer/Qwen3-ASR-0.6B-gguf", "revision": "e4e16599b900eb0cb36e524514756bb92eb092b7",
     "file": "Qwen3-ASR-0.6B-Q8_0.gguf", "size": 850423456,
     "sha256": "f081b2d5e23bd669d92cc331d722a8a0681943b8e6f34b48996fd5c319b5acd8", "license": "Apache-2.0"},
    {"id": "whisper-large-v3-turbo", "name": "Whisper Large v3 Turbo (100 languages)",
     "blurb": "The widest language list; accurate, but slower than Parakeet.", "languages": ["*"],
     "langs_label": "100 languages", "errors": {"en": 4.38, "hi": 18.85}, "speed": 3.1,
     "repo": "handy-computer/whisper-large-v3-turbo-gguf", "revision": "5eaf945c7978e564bae5b28a5b1639dd93c2bfb1",
     "file": "whisper-large-v3-turbo-Q8_0.gguf", "size": 886381760,
     "sha256": "b2e30cc286bc9f3aba4db9099fc7403543497c05ce7100d0d83091ddfd25a183", "license": "Apache-2.0"},
    {"id": "whisper-small", "name": "Whisper Small (99 languages)",
     "blurb": "Small download, many languages; less accurate.", "languages": ["*"],
     "langs_label": "99 languages", "errors": {"en": 6.51}, "speed": 11.7,
     "repo": "handy-computer/whisper-small-gguf", "revision": "c0214bd34be9296695486f838e0142f900803159",
     "file": "whisper-small-Q8_0.gguf", "size": 269751136,
     "sha256": "9b9c8811bbcc82a7766f0fb0925614bdacb0923b2cc630daeac17108b655b860", "license": "Apache-2.0"},
]
HELPERS = [
    {"id": "silero-vad-v6.2", "name": "Voice detection (Silero)", "role": "vad",
     "blurb": "Finds where someone speaks, so silence is skipped.",
     "repo": "handy-computer/silero-vad-v6.2-gguf", "revision": "97bbd75179f535e4708bccdf61e9278b8b60dfc7",
     "file": "silero-vad-v6.2-F32.gguf", "size": 1241056,
     "sha256": "0d871a800c420fdd5d1b17a3aea4296d1c39608f0ff4a9295eb76457eb1c88e6", "license": "MIT"},
    {"id": "diar_streaming_sortformer_4spk-v2.1", "name": "Speaker labels (Sortformer)", "role": "diarize",
     "blurb": "Tells up to four voices apart in a meeting's call audio.",
     "repo": "handy-computer/diar_streaming_sortformer_4spk-v2.1-gguf",
     "revision": "ae4afbb5c3d33b71cf2dbf600022b655ee706dd0", "file": "diar_streaming_sortformer_4spk-v2.1-Q8_0.gguf",
     "size": 139310336, "sha256": "a5dacdc650790266c7a362e54e6bf51952015487edaa606c4e11632bc32442a9",
     "license": "NVIDIA Open Model License"},
]
LANGUAGES = [("auto", "Detect it"), ("en", "English"), ("hi", "Hindi"), ("es", "Spanish"), ("fr", "French"),
             ("de", "German"), ("it", "Italian"), ("pt", "Portuguese"), ("nl", "Dutch"), ("ru", "Russian"),
             ("uk", "Ukrainian"), ("pl", "Polish"), ("tr", "Turkish"), ("ar", "Arabic"), ("zh", "Chinese"),
             ("ja", "Japanese"), ("ko", "Korean"), ("vi", "Vietnamese")]


def entry(model_id: str) -> dict | None:
    return next((m for m in CATALOG + HELPERS if m["id"] == model_id), None)


def engine_available() -> bool:
    """The transcribe_cpp package is installed (it ships with Mint; a source install may lack it)."""
    try:
        import importlib.util
        return importlib.util.find_spec("transcribe_cpp") is not None
    except Exception:
        return False


# --- where the files are ------------------------------------------------------------------------------------------

def _own(model: dict) -> Path:
    return FOLDER / model["file"]


def _hf_cached(model: dict) -> Path | None:
    """The same file in the Hugging Face cache (Handy downloads there): its pinned revision first, else any that has it.
    Cheap: a file whose sha256 turned out wrong is passed over; one not checked yet is, by checked(), before it is loaded."""
    base = HF_CACHE / ("models--" + model["repo"].replace("/", "--")) / "snapshots"
    try:
        others = sorted((p for p in base.iterdir() if p.name != model["revision"]), reverse=True)
    except OSError:
        return None
    for snapshot in (base / model["revision"], *others):
        candidate = snapshot / model["file"]
        try:
            if candidate.is_file() and candidate.stat().st_size == model["size"] and _verdict(candidate, model) is not False:
                return candidate
        except OSError:
            continue
    return None


# A shared file's sha256, worked out once: "path|sha256" -> [mark, right?], where the mark is its size, date and inode.
_verdicts: dict[str, list] = {}


def _mark(file: Path) -> list:
    info = file.stat()
    return [info.st_size, info.st_mtime_ns, info.st_ino]


def _verdicts_file() -> Path:
    return FOLDER / "checked.json"


def _verdict(file: Path, model: dict) -> bool | None:
    """What checking this file said (True / False), None when it wasn't checked, or has changed since."""
    import json
    key, mark = f"{file}|{model['sha256']}", _mark(file)
    if (_verdicts.get(key) or [None])[0] != mark:        # (the helper process does the checking: it writes the file)
        try:
            found = json.loads(_verdicts_file().read_text())
            _verdicts.update({k: v for k, v in found.items() if isinstance(v, list) and len(v) == 2})
        except (OSError, ValueError, AttributeError):
            pass
    known = _verdicts.get(key)
    return bool(known[1]) if known and known[0] == mark else None


def checked(model_id: str) -> Path | None:
    """path(), for loading it now: a file from another app's cache is read through once (a second or two) and compared with
    the sha256 the catalog has. Only the helper process calls this, never the main thread."""
    import json
    model = entry(model_id)
    while (found := path(model_id)) is not None:
        if model is None or found == _own(model) or _verdict(found, model):
            return found
        mark, digest = _mark(found), hashlib.sha256()
        with open(found, "rb") as handle:
            for block in iter(lambda: handle.read(1 << 22), b""):
                digest.update(block)
        right = digest.hexdigest() == model["sha256"]
        _verdicts[f"{found}|{model['sha256']}"] = [mark, right]
        if not right:
            log.warning("speech model %s: %s is not the file it should be (sha256); it is not used", model_id, found)
        try:
            FOLDER.mkdir(parents=True, exist_ok=True)
            part = _verdicts_file().with_suffix(f".{os.getpid()}")
            part.write_text(json.dumps(_verdicts))
            os.replace(part, _verdicts_file())
        except OSError:
            log.debug("couldn't note the checked speech model", exc_info=True)
        if right:
            return found
        if _verdict(found, model) is not False:          # it is being written to: not now
            return None
    return None


def path(model_id: str) -> Path | None:
    """The installed file for a model, or None."""
    model = entry(model_id)
    if model is None:
        return None
    own = _own(model)
    if own.is_file() and own.stat().st_size == model["size"]:
        return own
    return _hf_cached(model)


def shared(model_id: str) -> bool:
    """Installed from another app's Hugging Face cache (Handy): used, never deleted by Mint."""
    model = entry(model_id)
    found = path(model_id)
    return bool(model and found and found != _own(model))


def selected() -> str:
    from mint.core import prefs
    chosen = str(prefs.get("speech_model") or DEFAULT)
    return chosen if entry(chosen) else DEFAULT


def speaks(language: str | None, model_id: str | None = None) -> bool:
    """The chosen model understands this language ("auto" or none: yes; an English-only model and "hi": no)."""
    if not language or language == "auto":
        return True
    model = entry(model_id or selected()) or {}
    languages = model.get("languages") or ["*"]
    return "*" in languages or language.split("-")[0] in languages


def ready(model_id: str | None = None) -> bool:
    """Local speech can run now: the engine is there and the model is downloaded."""
    return engine_available() and path(model_id or selected()) is not None


# --- downloading --------------------------------------------------------------------------------------------------

_jobs: dict[str, dict] = {}       # id -> {"done", "total", "state": downloading|verifying|failed|cancelled, "error"}
_jobs_lock = threading.Lock()


def status() -> list[dict]:
    """Every model and helper, for Settings: installed, shared, selected, and any download in progress."""
    chosen = selected()
    rows = []
    for model in CATALOG + HELPERS:
        with _jobs_lock:
            job = dict(_jobs.get(model["id"]) or {})
        found = path(model["id"])
        rows.append(dict(model, installed=found is not None, shared=shared(model["id"]),
                         selected=model["id"] == chosen, job=job))
    return rows


def downloading(model_id: str) -> bool:
    with _jobs_lock:
        return (_jobs.get(model_id) or {}).get("state") in ("downloading", "verifying")


def download(model_id: str, on_change=None) -> bool:
    """Start downloading in the background (False if unknown, installed or already going). on_change() is called
    (on the download thread) as it progresses, about twice a second, and when it ends."""
    model = entry(model_id)
    if model is None or path(model_id) is not None:
        return False
    with _jobs_lock:
        if (_jobs.get(model_id) or {}).get("state") in ("downloading", "verifying"):
            return False
        job = _jobs[model_id] = {"state": "downloading", "done": 0, "total": model["size"], "cancel": False}
    # The thread owns its job: a removed or restarted download can't be confused with it (audit, Dec 2026).
    threading.Thread(target=_download, args=(model, on_change, job), daemon=True,
                     name=f"speech-dl-{model_id}").start()
    return True


def cancel(model_id: str) -> None:
    with _jobs_lock:
        job = _jobs.get(model_id)
        if job and job.get("state") in ("downloading", "verifying"):
            job["cancel"] = True


def _set(job: dict, **change) -> None:
    with _jobs_lock:
        job.update(change)


def _download(model: dict, on_change, job: dict) -> None:
    """The download thread: whatever goes wrong ends as "failed" (a job left "downloading" or "verifying" blocked
    every later try until Mint restarted - audit, Dec 2026)."""
    try:
        _download_steps(model, on_change, job)
    except _Cancelled:
        _set(job, state="cancelled")
        _tell(on_change)
    except Exception as error:
        log.info("speech model %s: %s", model["id"], error, exc_info=True)
        _set(job, state="failed", error=str(error)[:200])
        _tell(on_change)


def _download_steps(model: dict, on_change, job: dict) -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    part = FOLDER / (model["file"] + ".part")
    error = ""
    for template in MIRRORS:
        url = template.format(**model)
        try:
            _fetch(url, part, model, on_change, job)
            error = ""
            break
        except _Cancelled:
            raise
        except Exception as problem:          # the next mirror; the partial file is kept for it
            error = str(problem)[:200]
            log.info("speech model %s from %s: %s", model["id"], url.split("/")[2], error)
    if error:
        _set(job, state="failed", error=error)
        _tell(on_change)
        return
    _set(job, state="verifying")
    _tell(on_change)
    digest = hashlib.sha256()
    with open(part, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 22), b""):
            if job.get("cancel"):
                raise _Cancelled()
            digest.update(block)
    if digest.hexdigest() != model["sha256"]:
        part.unlink(missing_ok=True)          # a damaged file never counts as installed
        _set(job, state="failed", error="the download was damaged (checksum) - try again")
        _tell(on_change)
        return
    os.replace(part, _own(model))
    _set(job, state="done")
    log.info("speech model %s installed", model["id"])
    _tell(on_change)


class _Cancelled(Exception):
    pass


def _fetch(url: str, part: Path, model: dict, on_change, job: dict) -> None:
    import urllib.request  # (the download is the only network call; Lite at rest never loads it: ~2 MB)

    have = part.stat().st_size if part.exists() else 0
    if have > model["size"]:
        part.unlink()
        have = 0
    if have == model["size"]:
        return
    request = urllib.request.Request(url, headers={"User-Agent": "HeyMint", **({"Range": f"bytes={have}-"}
                                                                               if have else {})})
    with urllib.request.urlopen(request, timeout=30) as response:
        if have and response.status != 206:
            have = 0                          # the server ignored the Range: start over
        mode = "ab" if have else "wb"
        told = 0.0
        with open(part, mode) as out:
            while True:
                if job.get("cancel"):
                    raise _Cancelled()
                block = response.read(1 << 20)
                if not block:
                    break
                out.write(block)
                have += len(block)
                _set(job, done=have)
                if time.monotonic() - told > 0.5:
                    told = time.monotonic()
                    _tell(on_change)
    if have != model["size"]:
        raise OSError(f"got {have} of {model['size']} bytes")


def _tell(on_change) -> None:
    if on_change is not None:
        try:
            on_change()
        except Exception:
            log.debug("download progress listener failed", exc_info=True)


def kept(model_id: str) -> bool:
    """Is a copy of Mint's own on this Mac, or on its way?"""
    own = _own(entry(model_id))
    return downloading(model_id) or own.exists() or own.with_name(own.name + ".part").exists()


def remove(model_id: str) -> str:
    """Delete Mint's own copy (a file in another app's cache is left alone). -> what happened, in words."""
    model = entry(model_id)
    if model is None:
        return "Unknown model."
    cancel(model_id)
    for _ in range(50):                       # a download under way stops first (it keeps writing the file)
        if not downloading(model_id):
            break
        time.sleep(0.1)
    if downloading(model_id):
        return "Still stopping the download - try again in a moment."
    if _engine.model_id == model_id:
        _engine.unload()
    own = _own(model)
    had_own = own.exists()
    removed = False
    for file in (own, own.with_name(own.name + ".part")):
        if file.exists():
            file.unlink()
            removed = True
    with _jobs_lock:
        _jobs.pop(model_id, None)
    if _hf_cached(model) is not None:
        return ("Mint's copy is gone; the one Handy downloaded stays (Mint never deletes another app's files)."
                if had_own else "That's Handy's copy - Mint never deletes another app's files.")
    return "Removed." if removed else "It wasn't downloaded."


# --- running ------------------------------------------------------------------------------------------------------

class _Engine:
    """One loaded model at a time, freed after UNLOAD_AFTER idle seconds."""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.model = None
        self.session = None
        self.model_id = ""
        self.used_at = 0.0
        self.timer: threading.Timer | None = None

    def get(self, model_id: str):
        with self.lock:
            if self.model is not None and self.model_id == model_id:
                self.used_at = time.monotonic()
                return self.model, self.session
            self.unload()
            found = checked(model_id)
            if found is None:
                raise FileNotFoundError(f"{model_id} is not downloaded")
            import transcribe_cpp
            _quiet(transcribe_cpp)
            started = time.monotonic()
            self.model = transcribe_cpp.Model(str(found))
            self.session = self.model.session()
            self.model_id = model_id
            self.used_at = time.monotonic()
            log.info("speech model %s loaded in %.2fs (%s)", model_id, time.monotonic() - started,
                     getattr(self.model, "backend", "?"))
            self._arm()
            return self.model, self.session

    def _arm(self) -> None:
        if self.timer is not None:
            self.timer.cancel()
        self.timer = threading.Timer(UNLOAD_AFTER, self._idle)
        self.timer.daemon = True
        self.timer.start()

    def _idle(self) -> None:
        with self.lock:
            if self.model is None:
                return
            if time.monotonic() - self.used_at < UNLOAD_AFTER - 1:
                self._arm()
                return
            log.info("speech model %s unloaded (unused %ds)", self.model_id, int(UNLOAD_AFTER))
            self.unload()

    def unload(self) -> None:
        with self.lock:
            if self.timer is not None:
                self.timer.cancel()
                self.timer = None
            for thing in (self.session, self.model):
                try:
                    if thing is not None:
                        thing.close()
                except Exception:
                    log.debug("closing the speech model", exc_info=True)
            self.model = self.session = None
            self.model_id = ""


_local = _Engine()             # the engine itself - only ever used inside the helper process (_serve)


def shutdown() -> None:
    """Free the native speech model and stop the helper process - called on every way out, BEFORE the process exits.

    NSApplication's terminate: ends in the C exit(), which never runs Python's atexit hooks; a model still loaded
    then aborts the process in ggml's Metal teardown (GGML_ASSERT rsets->data count == 0 - a crash report on every
    quit). So the will-terminate notification (main.py) and the restart paths call this; atexit stays as a net for
    the plain Python exit. Never blocks for long: a call in flight (up to minutes) is killed, not waited for."""
    try:
        _local.unload()
    except Exception:
        log.debug("unloading the speech model", exc_info=True)
    worker = _engine
    got = worker.lock.acquire(timeout=1.0)
    try:
        if got:
            worker.stop()
        else:
            proc, worker.proc = worker.proc, None      # busy in a call: do not wait for it
            worker.kills = getattr(worker, "kills", 0) + 1
            if proc is not None:
                try:
                    proc.kill()
                except Exception:
                    pass
    except Exception:
        log.debug("stopping the speech helper", exc_info=True)
    finally:
        if got:
            worker.lock.release()


def _at_exit() -> None:
    shutdown()


import atexit  # noqa: E402

atexit.register(_at_exit)
_quieted = [False]


def _quiet(module) -> None:
    """transcribe.cpp logs every kernel compile and decode step to stderr (Mint's log): warnings and errors only."""
    if _quieted[0]:
        return
    _quieted[0] = True
    try:
        def handler(level, message):          # 1 info, 2 warn, 3 error, 4 debug
            if level in (2, 3):
                log.info("transcribe.cpp: %s", str(message).strip()[:300])
        module.set_log_callback(handler)
    except Exception:
        log.debug("transcribe.cpp log callback", exc_info=True)


def _floats(pcm) -> bytes:
    """What the helper reads: 32-bit floats. (Bytes, a dictation, without numpy: Mint Lite keeps no 6 MB for it.)"""
    if isinstance(pcm, (bytes, bytearray, memoryview)):
        from mint.voice import loud
        return loud.float_bytes(bytes(pcm))
    import numpy as np
    array = np.asarray(pcm)
    return (array.astype(np.float32) / 32768 if array.dtype == np.int16 else array.astype(np.float32)).tobytes()


def pieces(samples, longest: float = PIECE) -> list[tuple[int, int]]:
    """[start, end) sample ranges of at most `longest` seconds, cut at the quietest 0.1 s near each limit."""
    import numpy as np
    total = len(samples)
    step = int(longest * RATE)
    if total <= step:
        return [(0, total)]
    out, start = [], 0
    hop = RATE // 10
    while total - start > step:
        window_from = start + step // 2
        window = samples[window_from:start + step]
        frames = len(window) // hop
        if frames:
            energy = (window[: frames * hop].reshape(frames, hop) ** 2).mean(axis=1)
            cut = window_from + int(np.argmin(energy)) * hop + hop // 2
        else:
            cut = start + step
        out.append((start, cut))
        start = cut
    out.append((start, total))
    return out


def transcribe(pcm, language: str | None = None, vocabulary: list[str] | None = None,
               model_id: str | None = None, timestamps: bool = False) -> dict:
    """16 kHz mono speech (int16 bytes or a float array) -> {"text", "language", "model", "seconds" (compute),
    "segments" [(start, end, text)] when timestamps}. Raises if the engine or the model is missing."""
    model_id = model_id or selected()
    samples = _floats(pcm)
    return _engine.call("transcribe", samples, language=language, vocabulary=list(vocabulary or []),
                        model_id=model_id, timestamps=bool(timestamps))


def transcribe_preview(pcm, language: str | None = None, vocabulary: list[str] | None = None,
                       model_id: str | None = None) -> str | None:
    """Live-dictation preview: the text of audio still being recorded, display only. Never loads a model and never
    waits for the helper: None when the model is not already loaded or the helper is busy (the final run, another
    preview) - the next preview simply tries again. Local only; nothing leaves this Mac."""
    model_id = model_id or selected()
    if _engine.proc is None or _engine.model_id != model_id:
        return None
    if not _engine.lock.acquire(blocking=False):
        return None
    try:
        result = _engine.call("transcribe", _floats(pcm), timeout=PREVIEW_TIMEOUT, preview=True,
                              language=language, vocabulary=list(vocabulary or []), model_id=model_id,
                              timestamps=False)
    except TimeoutError:
        return None
    finally:
        _engine.lock.release()
    return str((result or {}).get("text") or "").strip()


def _transcribe_here(engine, samples, language, vocabulary, model_id, timestamps) -> dict:
    """Inside the helper: one model held from loading to the last run (another can't be swapped in between)."""
    with engine.lock:
        return _transcribe_locked(engine, samples, language, vocabulary, model_id, timestamps)


def _transcribe_locked(engine, samples, language, vocabulary, model_id, timestamps) -> dict:
    model, session = engine.get(model_id)
    caps = model.capabilities
    lang = None
    if language and language != "auto":
        known = tuple(getattr(caps, "languages", ()) or ())
        if not known or any(code.split("-")[0] == language for code in known):
            lang = next((code for code in known if code.split("-")[0] == language), language) if known else language
    words = [w for w in (vocabulary or []) if w.strip()][:100]
    started = time.monotonic()
    texts, segments, heard = [], [], ""
    with engine.lock:
        for begin, end in pieces(samples):
            chunk = samples[begin:end]
            if len(chunk) < RATE // 4:
                continue
            kwargs = {"language": lang}
            if words:
                kwargs["vocabulary"] = words
            if timestamps:
                kwargs["timestamps"] = "segment"
            try:
                result = session.run(chunk, **kwargs)
            except Exception as error:
                if "vocabulary" in kwargs and "vocab" in str(error).lower():
                    kwargs.pop("vocabulary")          # a model that takes no word list
                    result = session.run(chunk, **kwargs)
                elif timestamps and "timestamp" in str(error).lower():
                    kwargs.pop("timestamps")
                    result = session.run(chunk, **kwargs)
                else:
                    raise
            text = (result.text or "").strip()
            if text:
                texts.append(text)
            heard = heard or getattr(result, "language", "") or ""
            if timestamps:
                offset = begin / RATE
                found = [(offset + s.t0_ms / 1000, offset + s.t1_ms / 1000, (s.text or "").strip())
                         for s in getattr(result, "segments", ()) or ()]
                segments.extend(f for f in found if f[2])
                if not found and text:
                    segments.append((offset, end / RATE, text))
        engine.used_at = time.monotonic()
    out = {"text": " ".join(texts).strip(), "language": heard, "model": model_id,
           "seconds": round(time.monotonic() - started, 3)}
    if timestamps:
        out["segments"] = segments
    return out


_warming = threading.Lock()


def warm(model_id: str | None = None) -> None:
    """Load the model in the background (the dictation key went down): the first words aren't kept waiting."""
    model_id = model_id or selected()
    # (One at a time, and not right after the helper failed twice: previews ask for this again and again.)
    if not ready(model_id) or time.monotonic() - getattr(_engine, "failed_at", -RETRY_REST) < RETRY_REST \
            or not _warming.acquire(blocking=False):
        return

    def load():
        try:
            _engine.call("load", None, model_id=model_id)
        except Exception:
            log.info("warming the speech model failed", exc_info=True)
        finally:
            _warming.release()
    threading.Thread(target=load, daemon=True, name="speech-warm").start()


def diarize(pcm) -> list[tuple[float, float, int]]:
    """Who spoke when, with the Sortformer helper (up to 4 voices): [(start, end, speaker)] sorted by start, or []
    when the helper isn't downloaded or fails. Loaded for the call and freed after (it is only for meetings)."""
    helper = next(h for h in HELPERS if h["role"] == "diarize")
    if path(helper["id"]) is None or not engine_available():
        return []
    try:
        return [tuple(t) for t in _engine.call("diarize", _floats(pcm))]
    except Exception:
        log.info("speaker labels failed", exc_info=True)
        return []


def _diarize_here(samples) -> list[tuple[float, float, int]]:
    """Inside the helper: Sortformer loaded for the call and freed after (it is only for meetings)."""
    helper = next(h for h in HELPERS if h["role"] == "diarize")
    found = checked(helper["id"])
    if found is None:
        return []
    try:
        import transcribe_cpp
        _quiet(transcribe_cpp)
        with transcribe_cpp.Model(str(found)) as model:
            session = model.diarize_session()
            try:
                turns = session.run(samples)
            finally:
                session.close()
        return sorted(((t.t0_ms / 1000, t.t1_ms / 1000, int(t.speaker_id)) for t in turns if t.t1_ms > t.t0_ms),
                      key=lambda t: t[0])
    except Exception:
        log.info("speaker labels failed", exc_info=True)
        return []


def speaker_at(turns: list[tuple[float, float, int]], start: float, end: float) -> int | None:
    """The speaker talking most between start and end (None if nobody)."""
    overlap: dict[int, float] = {}
    for a, b, who in turns:
        shared_time = min(b, end) - max(a, start)
        if shared_time > 0:
            overlap[who] = overlap.get(who, 0.0) + shared_time
    return max(overlap, key=overlap.get) if overlap else None



# How long one request may take before its helper counts as stuck. Generous: a busy 8 GB Mac loading a model the
# first time is slow, not stuck.
LOAD_WAIT = 180.0       # s: starting the helper and loading the model
RUN_WAIT = 60.0         # s: the model is already there
PER_SECOND = 4.0        # s of waiting for each second of sound
LONG_SOUND = 60.0       # s: past this (a meeting's file) never under LONG_WAIT
LONG_WAIT = 600.0
RETRY_REST = 300.0      # s after a request failed twice: one try each, no restarting again and again, no warming


def request_limit(op: str, seconds: float, loaded: bool) -> float:
    limit = (RUN_WAIT if loaded and op == "transcribe" else LOAD_WAIT) + PER_SECOND * seconds
    return max(limit, LONG_WAIT) if seconds > LONG_SOUND else limit


# --- the helper process -------------------------------------------------------------------------------------------
#
# The engine runs in a child process, as Handy runs its own (engine_supervisor): importing transcribe.cpp alone costs
# ~83 MB (Metal), a loaded model ~185 MB more, and ~50 MB of it stayed in Mint for good after an unload (measured
# Dec 2026). A helper that exits after UNLOAD_AFTER idle seconds gives all of it back - and a crash in the engine
# can't take Mint down. Requests are one JSON line, then the float32 audio; the answer is one JSON line.

class _Worker:
    """Mint's side: starts the helper on demand, one request at a time, stops it when idle."""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.proc = None
        self.model_id = ""
        self.used_at = 0.0
        self.timer: threading.Timer | None = None
        self.stale = 0                      # answers of timed-out previews still to come
        self.failed_at = -RETRY_REST        # when a request last failed with both helpers
        self.kills = 0                      # quitting killed a helper mid-call: that call starts no new one

    def _start(self):
        import subprocess
        import sys
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(p for p in sys.path if p), PYTHONUNBUFFERED="1")
        # The engine keeps the model wired for the graphics chip with a thread that looks 200 times a second while the
        # helper waits. Without it: 163 wake-ups a second -> under 1, and the same 40 ms for a 4 s clip (the first one
        # after a pause ~100 ms instead of ~70; 22 Dec 2026).
        env.setdefault("GGML_METAL_NO_RESIDENCY", "1")
        self.proc = subprocess.Popen([sys.executable, "-m", __name__, "--worker"], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
        self.model_id = ""
        self.stale = 0                      # a new helper owes nothing
        log.info("speech helper started (pid %s)", self.proc.pid)

    def _preview_call(self, samples, timeout: float, **args):
        """A preview: never starts, restarts or stops the helper - on any trouble it gives up (TimeoutError)."""
        import json
        import select
        if self.proc is None or self.proc.poll() is not None:
            raise TimeoutError("no helper running")
        if self.stale and not self._drain(0.5):
            raise TimeoutError("the helper is still busy with an earlier preview")
        data = bytes(samples)
        try:
            self.proc.stdin.write((json.dumps({"op": "transcribe", "args": args, "n": len(data)}) + "\n").encode())
            self.proc.stdin.write(data)
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            raise TimeoutError("could not send the preview")            # nothing was sent: nothing is owed
        ready, _, _ = select.select([self.proc.stdout], [], [], timeout)
        if not ready:
            self.stale += 1                                              # sent, slow: its answer is dropped later
            raise TimeoutError("the preview took too long")
        line = self.proc.stdout.readline()
        if not line:
            raise TimeoutError("the helper closed")                      # (the next real run restarts it)
        try:
            answer = json.loads(line)
        except ValueError:                                               # a garbled line: no preview, not a crash
            raise TimeoutError("the helper's answer was unreadable")
        if not isinstance(answer, dict):
            raise TimeoutError("the helper's answer was unreadable")
        if "error" in answer:
            raise TimeoutError(str(answer["error"]))
        self.used_at = time.monotonic()
        return answer.get("result")

    def _drain(self, wait: float = 30.0) -> bool:
        """Read and drop the answers of previews that timed out (the helper was left running them): True when the
        stream is in step again. A real run waits here only for what is left of such a preview."""
        import select
        while self.stale:
            ready, _, _ = select.select([self.proc.stdout], [], [], wait)
            if not ready or not self.proc.stdout.readline():
                return False
            self.stale -= 1
        return True

    def call(self, op: str, samples=None, timeout: float | None = None, preview: bool = False, **args):
        with self.lock:
            if preview:
                return self._preview_call(samples, timeout, **args)
            data = b"" if samples is None else bytes(samples)
            kills = self.kills
            # A stuck or garbled helper is replaced once; soon after that failed too, not at all.
            tries = 1 if time.monotonic() - self.failed_at < RETRY_REST else 2
            answer, why = None, "stopped"
            for _attempt in range(tries):
                if self.kills != kills:
                    raise RuntimeError("the speech engine stopped")
                if self.proc is None or self.proc.poll() is not None:
                    self._start()
                if self.stale and not self._drain():
                    self.stop()
                    self._start()
                loaded = bool(self.model_id) and self.model_id == args.get("model_id")
                limit = timeout or request_limit(op, len(data) / 4 / RATE, loaded)
                answer, why = self._ask(op, data, args, limit)
                if answer is not None:
                    break
                log.info("speech helper: %s (%s, %.0f s allowed)", why, op, limit)
                try:
                    if self.proc is not None:
                        self.proc.kill()        # (not waited for: it isn't reading)
                except Exception:
                    log.debug("killing the speech helper", exc_info=True)
                self.stop()
            if answer is None:
                if self.kills == kills:
                    self.failed_at = time.monotonic()
                raise RuntimeError("the speech engine took too long" if why == "slow" else "the speech engine stopped")
            self.failed_at = -RETRY_REST
            self.used_at = time.monotonic()
            self._arm()
            if "error" in answer:
                kind = {"FileNotFoundError": FileNotFoundError, "ValueError": ValueError}.get(answer.get("kind"),
                                                                                           RuntimeError)
                raise kind(answer["error"])
            if op in ("transcribe", "load"):
                self.model_id = args.get("model_id") or self.model_id
            return answer.get("result")

    def _ask(self, op: str, data: bytes, args: dict, limit: float) -> tuple[dict | None, str]:
        """One request to the running helper -> (its answer, "") or (None, "slow" / "stopped" / "unreadable")."""
        import json
        import select
        proc = self.proc
        if proc is None:
            return None, "stopped"
        late = threading.Event()

        def give_up():                  # also ends a write or a half-sent answer that would block for ever
            late.set()
            try:
                proc.kill()
            except Exception:
                log.debug("killing a late speech helper", exc_info=True)
        watch = threading.Timer(limit, give_up)
        watch.daemon = True
        watch.start()
        line = b""
        try:
            proc.stdin.write((json.dumps({"op": op, "args": args, "n": len(data)}) + "\n").encode())
            proc.stdin.write(data)
            proc.stdin.flush()
            if select.select([proc.stdout], [], [], limit)[0]:
                line = proc.stdout.readline()
            else:
                late.set()
        except (BrokenPipeError, OSError, ValueError):
            pass
        finally:
            watch.cancel()
        try:
            answer = json.loads(line) if line else None
        except ValueError:
            return None, "slow" if late.is_set() else "unreadable"
        if isinstance(answer, dict) and ("result" in answer or "error" in answer):
            return answer, ""
        return None, "slow" if late.is_set() else "unreadable" if line else "stopped"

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
            log.info("speech helper stopped (unused %ds): its memory is given back", int(UNLOAD_AFTER))
            self.stop()

    def unload(self) -> None:
        """(The model goes with the helper.)"""
        self.stop()

    def stop(self) -> None:
        with self.lock:
            if self.timer is not None:
                self.timer.cancel()
                self.timer = None
            proc, self.proc = self.proc, None
            self.model_id = ""
            self.stale = 0
            if proc is None:
                return
            try:
                proc.stdin.close()              # EOF: the helper frees the model and exits by itself
                proc.wait(timeout=3)
            except Exception:
                proc.kill()


_engine = _Worker()


def _serve() -> None:
    """The helper: answer requests on stdin until it closes."""
    import json
    import sys

    import numpy as np
    stdin = sys.stdin.buffer
    # Answers go to a private copy of stdout; fd 1 itself now points at stderr, so nothing the native engine (or
    # anything else) prints can land in the middle of an answer.
    stdout = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    while True:
        line = stdin.readline()
        if not line:
            break
        try:
            request = json.loads(line)
            n = int(request.get("n") or 0)
            data = stdin.read(n) if n else b""
            samples = np.frombuffer(data, dtype=np.float32) if n else None
            op, args = request.get("op"), request.get("args") or {}
            if op == "transcribe":
                result = _transcribe_here(_local, samples, args.get("language"), args.get("vocabulary"),
                                          args.get("model_id") or selected(), args.get("timestamps"))
            elif op == "load":
                _local.get(args.get("model_id") or selected())
                result = True
            elif op == "diarize":
                result = _diarize_here(samples)
            elif op == "echo":
                result = {"samples": 0 if samples is None else int(samples.size)}
            else:
                raise ValueError(f"unknown request {op!r}")
            answer = {"result": result}
        except Exception as error:
            answer = {"error": str(error)[:500], "kind": type(error).__name__}
        stdout.write((json.dumps(answer) + "\n").encode())
        stdout.flush()
    _local.unload()


if __name__ == "__main__":
    import sys as _sys
    if _sys.argv[1:] == ["--worker"]:
        _local.used_at = time.monotonic()
        UNLOAD_AFTER = 10 ** 9                  # the helper itself never unloads: Mint stops the helper
        _serve()
