# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""meeting_voices: recognise the same people's voices across meetings, on this Mac only.

How it works
- After a meeting whose call-audio speakers have real names (the user said so, or the invitees made it certain),
  each named person's speech is cut out of others.wav (the call track), turned into a voiceprint with the same
  CAM++ model the voice lock uses, and averaged into that person's profile in voice-profiles.json.
- Next meeting, before the notes are written, every "Others (2)" / "Speaker 3" label's voiceprint is compared with
  the profiles; a confident match renames that label's lines in transcript.md.
- Only numbers are stored (a 192-ish float voiceprint per person, counts, dates, meeting folder names). Never audio.
  "You" (the microphone track) is never learned: the voice lock already knows the user.

Where the turns come from: meetings.py does not persist the diarizer's turns, but transcript.md has them in
effect: every line is "[mm:ss] **Label:** text" and a line runs until the next line starts. turns_from_transcript()
reads that, so no hook for persisting turns is needed. Numbered labels are only the same voice across the whole
meeting when the local diarizer made them (one pass over the whole call track); with Gemini they restart in each
2-minute piece, so label_meeting() refuses unless told the engine was local.

Matching thresholds (cosine of two L2-normalised CAM++ vectors; voicelock.py measured impostors at <= 0.29 and the
user's own short clips at >= 0.39..0.62 against a stored voiceprint). A profile is a centroid over >= 8 s of speech
and the call audio is compressed and mixed, so scores run lower than for a close mic: MATCH_THRESHOLD = 0.55 is
conservative (well above the 0.29 impostor ceiling), and a label must also beat the runner-up profile by
MATCH_MARGIN = 0.06, otherwise it stays "Others (n)". A wrong name is worse than no name.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import wave
from pathlib import Path

log = logging.getLogger("mint.tools.meeting_voices")

RATE = 16000
MIN_TURN_SECONDS = 1.5       # shorter turns ("yeah", "mm-hm") make poor voiceprints
MIN_LABEL_SECONDS = 8.0      # a label needs this much usable speech in total before it is trusted
MAX_EMBED_SECONDS = 20.0     # long turns are embedded in pieces of this length (the model is meant for short clips)
MAX_LABEL_SECONDS = 240.0    # more than this per label adds nothing but time
MATCH_THRESHOLD = 0.55
MATCH_MARGIN = 0.06
MERGE_FLOOR = 0.30           # a new voiceprint this far from an existing profile is not the same person: not merged
HISTORY_CAP = 900.0          # seconds of history a profile's average can weigh; newer speech keeps mattering
MAX_MEETINGS = 40            # meeting folder names remembered per profile
MODEL_TAG = "campplus"
MAX_TURN_SPAN = 60.0         # a transcript line is never assumed to last longer than this

_TURN = re.compile(r"^\[(\d+:\d{2}(?::\d{2})?)\] \*\*(.+?):\*\* (.*)$")
_UNNAMED = re.compile(r"^(?:Others(?: \(\d+\))?|(?:Speaker|Voice)\s*\d+)$", re.IGNORECASE)
_NUMBERED = re.compile(r"^(?:Others \((\d+)\)|(?:Speaker|Voice)\s*(\d+))$", re.IGNORECASE)
_SELF = {"you", "me", "user", "i"}
# Role words / placeholders a transcriber may invent: never a person's name, so never a voiceprint's name.
_GENERIC = {"guest", "host", "speaker", "unknown", "participant", "moderator", "presenter", "attendee", "interviewer",
            "interviewee", "candidate", "caller", "organizer", "organiser", "others", "other", "user", "client",
            "customer", "voice", "person", "someone", "anonymous", "unnamed", "facilitator", "panelist", "panellist",
            "admin", "narrator", "agent", "man", "woman", "male", "female", "me", "you", "i", "unidentified"}
RELEASE_WAIT = 2.0           # seconds to wait for the voice lock's own lock before leaving its model loaded
_lock = threading.RLock()


# --- small helpers -----------------------------------------------------------------------------------------

def _pref(key: str, default):
    try:
        from mint.core import prefs
        value = prefs.get(key)
    except Exception:
        return default
    return default if value is None or value == "" else value


def support_dir() -> Path:
    """~/Library/Application Support/Mint (tests point this somewhere else)."""
    path = Path.home() / "Library" / "Application Support" / "Mint"
    path.mkdir(parents=True, exist_ok=True)
    return path


def profiles_path() -> Path:
    return support_dir() / "voice-profiles.json"


def enabled() -> bool:
    """Pref `meeting_voice_profiles` (default True): switch the whole feature off without losing profiles."""
    return _pref("meeting_voice_profiles", True) is not False


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_private(path: Path, text: str) -> None:
    """Atomic replace, file mode 0600 from the start (the voiceprints are personal)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(text)
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def _key(name: str) -> str:
    return " ".join(str(name).lower().split())


def _unit(vector) -> list[float]:
    import numpy as np
    v = np.asarray(vector, dtype=np.float64)
    norm = float(np.linalg.norm(v))
    return [float(x) for x in (v / norm if norm else v)]


def _cos(a, b) -> float:
    import numpy as np
    x, y = np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64)
    if x.shape != y.shape or not x.size:
        return -1.0
    nx, ny = float(np.linalg.norm(x)), float(np.linalg.norm(y))
    return float(x @ y / (nx * ny)) if nx and ny else -1.0


# --- the profile store -------------------------------------------------------------------------------------

def _load() -> dict:
    data = _read_json(profiles_path())
    people = data.get("profiles")
    good = []
    for p in people if isinstance(people, list) else []:
        if isinstance(p, dict) and p.get("name") and isinstance(p.get("centroid"), list) and p["centroid"] \
                and p.get("model", MODEL_TAG) == MODEL_TAG:
            good.append(p)
    return {"version": 1, "profiles": good}


def _save(data: dict) -> None:
    if not data["profiles"]:
        profiles_path().unlink(missing_ok=True)
        return
    _write_private(profiles_path(), json.dumps(data))


def list_people() -> list[dict]:
    """[{name, n_segments, seconds, updated, meetings}] - never the voiceprints."""
    with _lock:
        return [{"name": p["name"], "n_segments": int(p.get("n_segments") or 0),
                 "seconds": round(float(p.get("seconds") or 0), 1), "updated": p.get("updated") or "",
                 "meetings": len(p.get("meetings") or [])}
                for p in sorted(_load()["profiles"], key=lambda p: _key(p["name"]))]


def forget(name: str) -> bool:
    """Delete one person's profile. -> False when there was none."""
    with _lock:
        data = _load()
        kept = [p for p in data["profiles"] if _key(p["name"]) != _key(name)]
        if len(kept) == len(data["profiles"]):
            return False
        data["profiles"] = kept
        _save(data)
        return True


def forget_all() -> int:
    """Delete every profile (the file itself). -> how many people were forgotten. Raises OSError if it can't be deleted."""
    with _lock:
        count = len(_load()["profiles"])
        try:
            profiles_path().unlink()
        except FileNotFoundError:
            pass
        return count


# --- audio -> voiceprints ----------------------------------------------------------------------------------

def _embed_audio(samples):
    """float32 mono 16 kHz in [-1, 1] -> L2-normalised CAM++ vector. The one place the model is touched (tests
    replace it). The model is the voice lock's own session: loaded on first use and let go afterwards unless the
    voice lock is on (then the gate may be using it)."""
    from mint.voice import voicelock
    voicelock.ensure_model()            # meeting work, in the background: may wait for the one-time download
    return voicelock.lock.embed(samples)


def is_generic(name: str) -> bool:
    """True for placeholders and role words ("Guest", "Host", "Speaker 2", "Unknown Speaker", "Others (2)", "A")."""
    words = [w for w in re.split(r"[^\w]+", str(name or "").lower()) if w and not w.isdigit() and len(w) > 1]
    return not words or all(w in _GENERIC for w in words)


def _release_model(loaded_here: bool) -> None:
    """Let go of the speaker model we loaded, but only when nothing else can be using it: the voice lock's own
    locks (embed() runs the model under them) are taken first; if they stay busy the model is simply left loaded."""
    if not loaded_here:
        return
    held = []
    try:
        from mint.core import prefs
        from mint.voice import voicelock
        if prefs.get("voice_lock") and prefs.voice():
            return
        owner = voicelock.lock
        for v in (owner, getattr(voicelock, "plain", None)):      # the plain-mic lock embeds through owner's model
            gate = getattr(v, "_lock", None)
            if gate is None or any(gate is h for h in held):
                continue
            if not gate.acquire(timeout=RELEASE_WAIT):
                return                                            # in use right now: leave the model loaded
            held.append(gate)
        owner._session = None
    except Exception:
        log.debug("releasing the speaker model", exc_info=True)
    finally:
        for gate in reversed(held):
            gate.release()


def _model_loaded() -> bool:
    try:
        from mint.voice import voicelock
        return getattr(voicelock.lock, "_session", None) is not None
    except Exception:
        return True


def _open_wav(path: Path):
    w = wave.open(str(path))
    if w.getframerate() != RATE or w.getsampwidth() != 2:
        w.close()
        raise ValueError("not 16 kHz 16-bit audio")
    return w


def _read_span(w, a: int, b: int):
    """Frames [a, b) of an open WAV as float32 mono: only that span is ever read, never the whole call."""
    import numpy as np
    w.setpos(a)
    data = np.frombuffer(w.readframes(b - a), np.int16)
    if w.getnchannels() > 1:
        data = data.reshape(-1, w.getnchannels())[:, 0]
    return data.astype(np.float32) / 32768.0


def _voiced(audio):
    """Only the parts with speech in them (silence dilutes a voiceprint): the voice lock's own rule."""
    import numpy as np
    frames = [audio[i:i + 320] for i in range(0, audio.size - 319, 320)]
    loud = [f for f in frames if float(np.sqrt(np.mean(f ** 2))) > 0.005]
    return np.concatenate(loud) if len(loud) >= 10 else audio


def _embed_detail(wav_path, turns) -> dict[str, tuple[list[float], float, int]]:
    """{label: (centroid, seconds used, segments)} for labels with >= MIN_LABEL_SECONDS of usable speech. Reads only
    the turn spans it embeds (at most MAX_LABEL_SECONDS of audio per label), longest turns first."""
    import numpy as np
    out: dict[str, tuple[list[float], float, int]] = {}
    with contextlib.closing(_open_wav(Path(wav_path))) as w:
        frames = w.getnframes()
        by_label: dict[str, list[tuple[int, int]]] = {}
        for start, end, label in turns:
            a, b = max(0, int(float(start) * RATE)), min(frames, int(float(end) * RATE))
            if (b - a) / RATE >= MIN_TURN_SECONDS:
                by_label.setdefault(str(label), []).append((a, b))
        wanted = {label: spans for label, spans in by_label.items()
                  if sum(b - a for a, b in spans) / RATE >= MIN_LABEL_SECONDS}
        if not wanted:
            return {}
        was_loaded = _model_loaded()
        step = int(MAX_EMBED_SECONDS * RATE)
        try:
            for label, spans in wanted.items():
                vectors, weights, used, read = [], [], 0.0, 0
                for a, b in sorted(spans, key=lambda s: s[0] - s[1]):      # longest first, then cap the time
                    for i in range(a, b, step):
                        j = min(b, i + step, i + int(MAX_LABEL_SECONDS * RATE) - read)
                        if j - i <= 0:
                            break                                          # this label's audio budget is spent
                        piece = _voiced(_read_span(w, i, j))
                        read += j - i
                        seconds = piece.size / RATE
                        if seconds < MIN_TURN_SECONDS:
                            continue
                        vectors.append(np.asarray(_embed_audio(piece), dtype=np.float64))
                        weights.append(seconds)
                        used += seconds
                    if read >= MAX_LABEL_SECONDS * RATE:
                        break
                if used < MIN_LABEL_SECONDS:
                    continue
                mean = np.average(np.vstack(vectors), axis=0, weights=weights)
                out[label] = (_unit(mean), round(used, 1), len(vectors))
        finally:
            _release_model(not was_loaded)
    return out


def embed_turns(wav_path, turns) -> dict[str, list[float]]:
    """turns: [(start_s, end_s, label)] -> {label: L2-normalised centroid}. Turns under 1.5 s are ignored; a label
    with under 8 s of speech in total is left out (not trusted). Needs 16 kHz 16-bit WAV. Raises on unreadable audio."""
    return {label: v[0] for label, v in _embed_detail(wav_path, turns).items()}


# --- matching ----------------------------------------------------------------------------------------------

def match(centroids: dict[str, list[float]], threshold: float | None = None, margin: float | None = None,
          profiles: list[dict] | None = None) -> dict[str, str]:
    """{label: name}. Greedy by best score: one name per label, one label per name; nothing under `threshold`
    (MATCH_THRESHOLD) and nothing where the runner-up profile for that label is within `margin` of the best."""
    threshold = MATCH_THRESHOLD if threshold is None else threshold
    margin = MATCH_MARGIN if margin is None else margin
    profiles = _load()["profiles"] if profiles is None else profiles
    scores: dict[str, dict[str, float]] = {}
    for label, centroid in centroids.items():
        row = {p["name"]: _cos(centroid, p["centroid"]) for p in profiles}
        scores[label] = row
    pairs = sorted(((s, label, name) for label, row in scores.items() for name, s in row.items()
                    if s >= threshold), reverse=True)
    result: dict[str, str] = {}
    taken: set[str] = set()
    for s, label, name in pairs:
        if label in result or name in taken:
            continue
        others = [v for n, v in scores[label].items() if n != name]
        if others and s - max(others) < margin:
            continue                                   # too close to another person: leave it unnamed
        result[label] = name
        taken.add(name)
    return result


# --- transcript <-> turns ----------------------------------------------------------------------------------

def _seconds(stamp: str) -> float:
    parts = [int(x) for x in stamp.split(":")]
    total = 0
    for p in parts:
        total = total * 60 + p
    return float(total)


def _transcript_lines(folder: Path) -> list[tuple[int, float, str, str]]:
    try:
        text = (folder / "transcript.md").read_text()
    except OSError:
        return []
    out = []
    for i, line in enumerate(text.split("\n")):
        m = _TURN.match(line)
        if m:
            out.append((i, _seconds(m.group(1)), m.group(2), m.group(3)))
    return out


def turns_from_transcript(folder, named: bool | None = None) -> list[tuple[float, float, str]]:
    """[(start, end, speaker)] for the call-audio lines of transcript.md (every line but "You"): a line runs until
    the next line starts, at most MAX_TURN_SPAN seconds. named=False -> only unnamed labels ("Others (2)",
    "Speaker 3"; plain "Others" can't be told apart, so it is left out); named=True -> only real names."""
    lines = _transcript_lines(Path(folder))
    turns = []
    for k, (_i, start, who, _text) in enumerate(lines):
        if _key(who) in _SELF:
            continue
        unnamed = bool(_UNNAMED.match(who))
        if named is True and unnamed or named is False and not _NUMBERED.match(who):
            continue
        end = lines[k + 1][1] if k + 1 < len(lines) else start + MAX_TURN_SPAN
        end = min(max(end, start), start + MAX_TURN_SPAN)
        if end > start:
            turns.append((start, end, who))
    return turns


def _others_wav(folder: Path, scratch: Path) -> Path | None:
    wav = folder / "others.wav"
    if wav.exists():
        return wav
    for ext in (".m4a", ".mp4", ".caf"):
        src = folder / f"others{ext}"
        if src.exists():
            out = scratch / "others.16k.wav"
            try:
                subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(src), str(out)],
                               capture_output=True, timeout=600, check=True)
                return out
            except (OSError, subprocess.SubprocessError):
                return None
    return None


def _meta(folder: Path) -> dict:
    return _read_json(folder / "meta.json")


def _state_path(folder: Path) -> Path:
    return folder / "voices.json"


def label_meeting(folder, engine: str | None = None) -> int:
    """Rename "Others (n)" / "Speaker n" lines in transcript.md to known people where their voice matches a
    profile. `engine` is report["engine"] from meetings.transcribe (numbered labels are only consistent through
    the whole meeting when it is "local"); None -> trust meta.json's "engine" if present, else do nothing.
    Returns how many lines were renamed. Also writes <folder>/voices.json {"matched": {label: name}} so learn()
    does not feed its own guesses back into the profiles."""
    folder = Path(folder)
    if not enabled():
        return 0
    if not _stable_labels(folder, engine):
        return 0
    profiles = _load()["profiles"]
    turns = turns_from_transcript(folder, named=False)
    if not profiles or not turns:
        return 0
    scratch = Path(tempfile.mkdtemp(prefix="mintvoices"))
    try:
        wav = _others_wav(folder, scratch)
        if wav is None:
            return 0
        try:
            centroids = embed_turns(wav, turns)
        except Exception as error:
            log.info("label_meeting: %s", error)
            return 0
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    found = match(centroids, profiles=profiles) if centroids else {}
    if not found:
        return 0
    path = folder / "transcript.md"
    try:
        lines = path.read_text().split("\n")
    except OSError:
        return 0
    changed = 0
    for i, _s, who, text in _transcript_lines(folder):
        name = found.get(who)
        if name:
            m = _TURN.match(lines[i])
            lines[i] = f"[{m.group(1)}] **{name}:** {text}"
            changed += 1
    if changed:
        tmp = path.with_name(f"transcript.{os.getpid()}.tmp")
        tmp.write_text("\n".join(lines))
        tmp.replace(path)
        state = _read_json(_state_path(folder))
        state["matched"] = {**state.get("matched", {}), **found}
        try:
            _state_path(folder).write_text(json.dumps(state))
        except OSError:
            log.debug("voices.json", exc_info=True)
    return changed


# --- learning ----------------------------------------------------------------------------------------------

def _self_names(folder: Path) -> set[str]:
    out = set(_SELF)
    for p in (_meta(folder).get("event") or {}).get("attendees") or []:
        if isinstance(p, dict) and p.get("self") and p.get("name"):
            out.add(_key(p["name"]))
    return out


def _confirmed_names(folder: Path) -> set[str]:
    """Names the invitees make certain: each non-self attendee's full name and first name (meta.json event)."""
    out: set[str] = set()
    for p in (_meta(folder).get("event") or {}).get("attendees") or []:
        if isinstance(p, dict) and not p.get("self") and p.get("name"):
            key = _key(p["name"])
            out.add(key)
            out.add(key.split(" ")[0])
    return out


def _room_names(folder: Path) -> set[str]:
    """The labels and names of the voices heard on the microphone in an in-person meeting (speakers.json "room"): their
    audio is in you.wav, not in the call's others.wav, so they are never matched or learned from the call audio."""
    try:
        from mint.tools import meeting_speakers
        voices = meeting_speakers.load(folder).get("voices", [])
    except Exception:
        return set()
    out: set[str] = set()
    for v in voices:
        if isinstance(v, dict) and v.get("room"):
            out |= {_key(v.get("label") or ""), _key(v.get("name") or "")}
    out.discard("")
    return out


def _stable_labels(folder: Path, engine: str | None = None) -> bool:
    """Numbered labels are one voice per label when the call's voices were made from the whole call (speakers.json,
    written by meeting_speakers) or the local diarizer made them (meta.json "engine")."""
    try:
        from mint.tools import meeting_speakers
        if meeting_speakers.load(folder):
            return True
    except Exception:
        log.debug("speakers.json", exc_info=True)
    engine = engine if engine is not None else _meta(folder).get("engine")
    return engine == "local"


def learn(folder, names: list[str] | None = None, engine: str | None = None) -> list[str]:
    """Update the profiles of the people named in transcript.md's call-audio lines. Never "You" (the user's own
    microphone), never "Others"/"Speaker n", and not a name that label_meeting itself only guessed from a voice
    (unless it is listed in `names`, i.e. the user confirmed it). Only names the invitees confirm (meta.json event
    attendees) or the user gave in `names` are learned, never a generic label ("Guest", "Host", "Unknown"...), and
    nothing is learned unless the speaker labels are stable (engine "local": see _stable_labels). Returns the
    names whose profile was updated. Needs the call audio (others.wav, or others.m4a converted on the fly)."""
    folder = Path(folder)
    if not enabled():
        return []
    if not _stable_labels(folder, engine):
        return []
    from mint.tools import meeting_speakers
    if meeting_speakers.is_room(folder):
        return []             # a room's voices are on the microphone, not in others.wav, whoever named them
    mine = _self_names(folder)
    confirmed = _confirmed_names(folder)
    guessed = {_key(n) for n in _read_json(_state_path(folder)).get("matched", {}).values()}
    room = _room_names(folder)
    asked = {_key(n) for n in names} if names else None
    turns = [t for t in turns_from_transcript(folder, named=True)
             if _key(t[2]) not in mine and _key(t[2]) not in room and not is_generic(t[2])
             and (_key(t[2]) in asked if asked is not None else _key(t[2]) in confirmed and _key(t[2]) not in guessed)]
    if not turns:
        return []
    scratch = Path(tempfile.mkdtemp(prefix="mintvoices"))
    try:
        wav = _others_wav(folder, scratch)
        if wav is None:
            return []
        try:
            detail = _embed_detail(wav, turns)
        except Exception as error:
            log.info("learn: %s", error)
            return []
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    learned = []
    stamp = dt.datetime.now().isoformat(timespec="seconds")
    with _lock:
        data = _load()
        for name, (centroid, seconds, count) in detail.items():
            old = next((p for p in data["profiles"] if _key(p["name"]) == _key(name)), None)
            if old is None:
                data["profiles"].append({"name": name, "model": MODEL_TAG, "centroid": centroid,
                                         "n_segments": count, "seconds": seconds, "updated": stamp,
                                         "meetings": [folder.name]})
                learned.append(name)
                continue
            if folder.name in (old.get("meetings") or []):
                continue                                                  # this meeting is already in
            if _cos(centroid, old["centroid"]) < MERGE_FLOOR:
                log.info("learn: %s's voice in %s is too different from the profile; not merged", name, folder.name)
                continue
            w_old = min(float(old.get("seconds") or 0.0), HISTORY_CAP)
            import numpy as np
            mix = np.asarray(old["centroid"]) * w_old + np.asarray(centroid) * seconds
            old["centroid"] = _unit(mix)
            old["n_segments"] = int(old.get("n_segments") or 0) + count
            old["seconds"] = round(float(old.get("seconds") or 0.0) + seconds, 1)
            old["updated"] = stamp
            old["meetings"] = ([*list(old.get("meetings") or []), folder.name])[-MAX_MEETINGS:]
            learned.append(name)
        if learned:
            _save(data)
    return learned


# --- the tool ----------------------------------------------------------------------------------------------

def _label_number(speaker: str) -> str:
    m = re.search(r"(\d+)", speaker or "")
    return m.group(1) if m else ""


def rename(meeting: str, speaker: str, name: str) -> str:
    """"Speaker 2 in yesterday's standup is Sam": rename that label's lines in the transcript, then learn the
    voice from that meeting. Returns a DONE / NOT DONE / FAILED sentence."""
    name = " ".join(str(name or "").split())[:60]
    number = _label_number(speaker)
    if not name or _key(name) in _SELF or _UNNAMED.match(name) or is_generic(name):
        return "NOT DONE: I need the person's real name."
    if not number:
        return "NOT DONE: which speaker? Say the number, e.g. \"Speaker 2\"."
    try:
        from importlib import import_module
        meetings = None
        for pkg in (__package__, "mint.tools.registry", "mint"):
            if pkg:
                try:
                    meetings = import_module(f"{pkg}.meetings")
                    break
                except ImportError:
                    continue
        found = meetings.find(meeting or "last") if meetings else []
    except Exception as error:
        return f"FAILED: couldn't look up meetings ({str(error)[:80]})."
    if not found:
        return f"NOT DONE: no meeting matches \"{meeting}\"."
    folder = Path(found[0]["folder"])
    from mint.tools import meeting_speakers
    if meeting_speakers.load(folder):
        done = meeting_speakers.rename_voice(folder, speaker, name)
        if not done["ok"]:
            return "NOT DONE: " + done["message"]
        learned = []
        if enabled():
            try:
                learned = learn(folder, names=[name])
            except Exception:
                log.info("learning a renamed voice", exc_info=True)
        return f"DONE: {done['message']}" + (" I learned their voice for next time." if learned else "")
    path = folder / "transcript.md"
    try:
        lines = path.read_text().split("\n")
    except OSError:
        return f"NOT DONE: {found[0].get('title') or folder.name} has no transcript."
    changed = 0
    for i, _s, who, text in _transcript_lines(folder):
        m = _NUMBERED.match(who)
        if m and (m.group(1) or m.group(2)) == number:
            stamp = _TURN.match(lines[i]).group(1)
            lines[i] = f"[{stamp}] **{name}:** {text}"
            changed += 1
    if not changed:
        return f"NOT DONE: no \"Speaker {number}\" lines in {found[0].get('title') or folder.name}."
    tmp = path.with_name(f"transcript.{os.getpid()}.tmp")
    tmp.write_text("\n".join(lines))
    tmp.replace(path)
    title = found[0].get("title") or folder.name
    if not enabled():
        return f"DONE: renamed {changed} line(s) in {title} to {name}. Voice profiles are off, so I didn't learn the voice."
    if not _stable_labels(folder):
        return (f"DONE: renamed {changed} line(s) in {title} to {name}. I didn't learn the voice: this transcript's "
                "speaker numbers restart every couple of minutes, so a number isn't one person's voice.")
    learned = learn(folder, names=[name])
    if learned:
        return f"DONE: renamed {changed} line(s) in {title} to {name} and learned their voice for next time."
    return (f"DONE: renamed {changed} line(s) in {title} to {name}. I couldn't learn the voice from it "
            "(not enough clear speech, or the call audio is gone).")


def _list_text() -> str:
    people = list_people()
    if not people:
        return "No voices are remembered yet. After a meeting where the other people are named, Mint learns them."
    return "Remembered voices (on this Mac only): " + "; ".join(
        f"{p['name']} ({p['meetings']} meeting{'s' if p['meetings'] != 1 else ''}, {int(p['seconds'])}s)"
        for p in people)


def tool(args: dict) -> str:
    action = str(args.get("action") or "list").lower().strip()
    if action == "list":
        return "DONE: " + _list_text()
    if action == "forget":
        name = str(args.get("name") or "").strip()
        if not name:
            return "NOT DONE: whose voice should I forget?"
        try:
            return (f"DONE: forgot {name}'s voice." if forget(name)
                    else f"NOT DONE: I don't have a voice remembered for {name}.")
        except OSError as error:
            return f"FAILED: couldn't update the voice file ({str(error)[:80]})."
    if action == "forget_all":
        if args.get("confirm") is not True:
            return "NOT DONE: this deletes every remembered voice. Ask the user, then call again with confirm=true."
        try:
            count = forget_all()
        except OSError as error:
            return f"FAILED: couldn't delete the voice file ({str(error)[:80]})."
        return f"DONE: forgot {count} remembered voice{'s' if count != 1 else ''}."
    if action == "rename":
        return rename(str(args.get("meeting") or ""), str(args.get("speaker") or ""), str(args.get("name") or ""))
    return f"NOT DONE: unknown action {action}."


def declarations():
    from google.genai import types
    S = types.Type.STRING
    return [types.FunctionDeclaration(
        name="meeting_voices",
        description=("Voices Mint recognises across meetings (kept on this Mac only). list: who is remembered. "
                     "forget: delete one person's voice. forget_all: delete every remembered voice (confirm=true "
                     "after asking). rename: name a numbered speaker in a past meeting and learn that voice - "
                     "\"Speaker 2 in yesterday's standup is Sam\"."),
        parameters=types.Schema(type=types.Type.OBJECT, properties={
            "action": types.Schema(type=S, enum=["list", "forget", "forget_all", "rename"]),
            "name": types.Schema(type=S, description="forget / rename: the person's name"),
            "meeting": types.Schema(type=S, description="rename: which meeting (\"yesterday's standup\", \"last\")"),
            "speaker": types.Schema(type=S, description="rename: the label, e.g. \"Speaker 2\" or \"Others (2)\""),
            "confirm": types.Schema(type=types.Type.BOOLEAN, description="forget_all: the user said yes")},
            required=["action"]))]


PROMPT = """Voices across meetings: Mint learns the other people's voices from meetings where they were named \
and then labels them automatically next time (stored only on this Mac, never audio). "Whose voices do you know / \
remember?" -> meeting_voices action=list. "Speaker 2 in yesterday's standup is Sam" -> meeting_voices action=rename \
(meeting="yesterday's standup", speaker="Speaker 2", name="Sam"). "Forget Sam's voice" -> action=forget name=Sam. \
"Forget everyone's voices" -> ASK first, then action=forget_all confirm=true. Never claim a voice was learned unless \
the result says so."""

HANDLERS = {"meeting_voices": tool}
