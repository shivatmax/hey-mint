# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
# ruff: noqa: RUF059, DTZ005, DTZ006, DTZ011
"""meeting_voices: profiles, matching, learning, relabelling, privacy, the tool. No real audio models."""
import json
import stat
import sys
import wave

import numpy as np

import pytest

try:
    from mint.tools import meeting_voices as mv
except ImportError:
    try:
        from mint.tools import meeting_voices as mv
    except ImportError:
        from mint import meeting_voices as mv

DIM = 8
LEVELS = {0.10: 0, 0.20: 1, 0.30: 2, 0.40: 3}      # the "voice" of a fake speaker is the level of its audio

_PACKAGED = {"meeting_review": "mint.tools.meeting_review", "meeting_items": "mint.tools.meeting_items",
             "local_speech": "mint.voice.local_speech", "voicelock": "mint.voice.voicelock",
             "powerstate": "mint.core.powerstate", "prefs": "mint.core.prefs", "meetings": "mint.tools.meetings"}


def _real(flat: str, packaged: str | None = None):
    """An existing Mint module by its packaged name (the public repo) or its flat name (the source tree)."""
    import importlib
    try:
        return importlib.import_module(packaged or _PACKAGED[flat])
    except (ImportError, KeyError):
        return importlib.import_module(f"mint.{flat}")


def _swap(monkeypatch, flat: str, fake) -> None:
    """Put `fake` (None: make it unimportable) where the code under test imports `flat` from, in either layout."""
    import importlib
    for full in (f"mint.{flat}", _PACKAGED.get(flat)):
        if not full:
            continue
        monkeypatch.setitem(sys.modules, full, fake)
        parent, _, leaf = full.rpartition(".")
        try:
            pkg = importlib.import_module(parent)
        except ImportError:
            continue
        if fake is None:
            monkeypatch.delattr(pkg, leaf, raising=False)
        else:
            monkeypatch.setattr(pkg, leaf, fake, raising=False)



def vec(i, wobble=0.0):
    v = np.zeros(DIM)
    v[i] = 1.0
    v[(i + 1) % DIM] = wobble
    return v / np.linalg.norm(v)


def fake_embed(samples):
    level = round(float(np.mean(np.abs(samples))), 2)
    return vec(LEVELS[level], wobble=0.1)


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(mv, "support_dir", lambda: tmp_path / "support")
    monkeypatch.setattr(mv, "_embed_audio", fake_embed)
    monkeypatch.setattr(mv, "_model_loaded", lambda: True)
    monkeypatch.setattr(mv, "_pref", lambda key, default: default)
    return tmp_path


def write_wav(path, segments, total=None):
    """segments: [(start, end, level)] -> 16 kHz mono wav; each speaker is a constant-level signal with a bit of noise."""
    n = int((total or max(e for _s, e, _l in segments) + 1) * 16000)
    audio = np.zeros(n, np.float32)
    for a, b, level in segments:
        audio[int(a * 16000):int(b * 16000)] = level
    pcm = (audio * 32768).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(pcm.tobytes())


def meeting(tmp_path, lines, segments, name="2026-12-05 10.00 Standup", meta=None):
    """lines: [(stamp, speaker)]; segments for others.wav."""
    folder = tmp_path / name
    folder.mkdir()
    text = "# Standup\n\n" + "\n\n".join(f"[{s}] **{who}:** words from {who}" for s, who in lines) + "\n"
    (folder / "transcript.md").write_text(text)
    (folder / "meta.json").write_text(json.dumps(meta or {"engine": "local"}))
    write_wav(folder / "others.wav", segments)
    return folder


def attend(*names, engine="local"):
    """meta.json whose invitees include these people (and the user), i.e. names the invitees made certain."""
    people = [{"name": n, "self": False} for n in names] + [{"name": "Me Myself", "self": True}]
    return {"engine": engine, "event": {"attendees": people}}


# Two speakers alternating for ~60 s: A at 0:00-0:20 and 0:40-0:50, B at 0:20-0:40 and 0:50-1:00 (lines are 10-20 s)
LINES = [("0:00", "A"), ("0:20", "B"), ("0:40", "A"), ("0:50", "B")]
SEGS = [(0, 20, 0.10), (20, 40, 0.20), (40, 50, 0.10), (50, 60, 0.20)]


def lines_as(a, b):
    return [(s, a if w == "A" else b) for s, w in LINES]


# --- embed_turns ------------------------------------------------------------------------------------------

def test_embed_turns_filters_short_turns_and_thin_labels(tmp_path):
    wav = tmp_path / "x.wav"
    write_wav(wav, [(0, 12, 0.10), (12, 14, 0.20), (14, 15.0, 0.30), (20, 25, 0.30)])
    turns = [(0, 12, "A"), (12, 14, "B"), (14, 15, "C"), (20, 25, "C")]
    got = mv.embed_turns(wav, turns)
    assert set(got) == {"A"}                       # B has 2 s, C has one 1 s turn (ignored) + 5 s: under 8 s
    assert abs(np.linalg.norm(got["A"]) - 1) < 1e-6


def test_embed_turns_trusts_label_with_8s_across_turns(tmp_path):
    wav = tmp_path / "x.wav"
    write_wav(wav, [(0, 4, 0.30), (10, 14.5, 0.30)])
    assert set(mv.embed_turns(wav, [(0, 4, "C"), (10, 14.5, "C")])) == {"C"}


def test_embed_turns_unreadable_audio_raises(tmp_path):
    bad = tmp_path / "bad.wav"
    bad.write_bytes(b"nope")
    with pytest.raises(Exception):  # noqa: B017, PT011
        mv.embed_turns(bad, [(0, 10, "A")])


# --- match ------------------------------------------------------------------------------------------------

def profiles(*pairs):
    return [{"name": n, "centroid": list(v)} for n, v in pairs]


def test_match_threshold_and_one_to_one():
    profs = profiles(("Alex", vec(0)), ("Sam", vec(1)))
    got = mv.match({"L1": vec(0, 0.05), "L2": vec(1, 0.05), "L3": vec(5)}, profiles=profs)
    assert got == {"L1": "Alex", "L2": "Sam"}      # L3 is nobody
    # two labels that both look like Alex: the better one gets the name, the other none
    got = mv.match({"L1": vec(0, 0.02), "L2": vec(0, 0.3)}, profiles=profs)
    assert got == {"L1": "Alex"}


def test_match_below_threshold_is_unnamed():
    mixed = (vec(0) + vec(3) * 2.0)
    mixed = mixed / np.linalg.norm(mixed)
    assert mv.match({"L": mixed}, profiles=profiles(("Alex", vec(0)))) == {}


def test_match_ambiguous_between_two_people_is_unnamed():
    near = (vec(0) + vec(1) * 0.05)
    near = near / np.linalg.norm(near)
    profs = profiles(("Alex", vec(0)), ("Alexa", near))
    assert mv.match({"L": vec(0, 0.02)}, profiles=profs) == {}


def test_match_without_profiles():
    assert mv.match({"L": vec(0)}, profiles=[]) == {}


# --- learn ------------------------------------------------------------------------------------------------

def test_learn_creates_profiles_for_named_others_only(tmp_path):
    lines = [("0:00", "You"), ("0:10", "Alex"), ("0:30", "Others (2)"), ("0:50", "Sam")]
    folder = meeting(tmp_path, lines, [(0, 10, 0.30), (10, 30, 0.10), (30, 50, 0.40), (50, 80, 0.20)],
                     meta=attend("Alex", "Sam"))
    assert sorted(mv.learn(folder)) == ["Alex", "Sam"]
    names = [p["name"] for p in mv.list_people()]
    assert names == ["Alex", "Sam"]                # not You, not "Others (2)"
    stored = json.loads(mv.profiles_path().read_text())["profiles"][0]
    assert abs(np.linalg.norm(stored["centroid"]) - 1) < 1e-6
    assert stored["meetings"] == [folder.name] and stored["seconds"] >= 8


def test_learn_never_learns_you_or_speaker_n_or_self_attendee(tmp_path):
    lines = [("0:00", "You"), ("0:20", "Speaker 1"), ("0:40", "Others"), ("1:00", "Voice 2"), ("1:20", "Rahul")]
    meta = {"engine": "local", "event": {"attendees": [{"name": "Rahul", "self": True}]}}
    folder = meeting(tmp_path, lines, [(0, 100, 0.10)], meta=meta)
    assert mv.learn(folder) == []
    assert not mv.profiles_path().exists()


def test_learn_running_average_weighted_by_seconds_and_idempotent(tmp_path):
    f1 = meeting(tmp_path, [("0:00", "Alex"), ("0:20", "You")], [(0, 20, 0.10)], name="2026-12-01 10.00 A",
                 meta=attend("Alex"))
    mv.learn(f1)
    first = np.array(mv.profiles_path() and json.loads(mv.profiles_path().read_text())["profiles"][0]["centroid"])
    # a second meeting where "Alex" sounds a bit different (level 0.20 -> vec(1)): cosine 0.01 < floor, not merged
    f2 = meeting(tmp_path, [("0:00", "Alex"), ("0:20", "You")], [(0, 20, 0.20)], name="2026-12-02 10.00 B",
                 meta=attend("Alex"))
    assert mv.learn(f2) == []
    # a similar one: same level -> merged, seconds add up
    f3 = meeting(tmp_path, [("0:00", "Alex"), ("0:10", "You")], [(0, 10, 0.10)], name="2026-12-03 10.00 C",
                 meta=attend("Alex"))
    assert mv.learn(f3) == ["Alex"]
    assert mv.learn(f3) == []                      # same meeting twice is not counted twice
    p = json.loads(mv.profiles_path().read_text())["profiles"][0]
    assert p["seconds"] == 30.0 and p["meetings"] == [f1.name, f3.name]
    assert np.allclose(p["centroid"], first, atol=1e-6)


def test_learn_weights_history_with_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(mv, "HISTORY_CAP", 10.0)
    f1 = meeting(tmp_path, [("0:00", "Alex"), ("0:20", "You")], [(0, 20, 0.10)], name="2026-12-01 10.00 A",
                 meta=attend("Alex"))
    mv.learn(f1)
    data = json.loads(mv.profiles_path().read_text())
    old = np.array(vec(0, 0.1))
    drift = np.array(vec(0, 0.1) + vec(2) * 0.6)
    drift = drift / np.linalg.norm(drift)
    data["profiles"][0]["centroid"] = list(old)
    mv.profiles_path().write_text(json.dumps(data))
    monkeypatch.setattr(mv, "_embed_audio", lambda s: drift)
    f2 = meeting(tmp_path, [("0:00", "Alex"), ("0:10", "You")], [(0, 10, 0.10)], name="2026-12-02 10.00 B",
                 meta=attend("Alex"))
    mv.learn(f2)
    new = np.array(json.loads(mv.profiles_path().read_text())["profiles"][0]["centroid"])
    # old weighs min(20, cap 10) = 10 s, new 10 s: halfway between old and drift
    want = old * 10 + drift * 10
    want = want / np.linalg.norm(want)
    assert np.allclose(new, want, atol=1e-6)


def test_learn_skips_names_that_were_only_voice_matched(tmp_path):
    folder = meeting(tmp_path, [("0:00", "Alex"), ("0:20", "You")], [(0, 20, 0.10)], meta=attend("Alex"))
    (folder / "voices.json").write_text(json.dumps({"matched": {"Others (1)": "Alex"}}))
    assert mv.learn(folder) == []
    assert mv.learn(folder, names=["Alex"]) == ["Alex"]      # unless the user confirmed that name


def test_learn_without_audio_does_nothing(tmp_path):
    folder = meeting(tmp_path, [("0:00", "Alex")], [(0, 20, 0.10)], meta=attend("Alex"))
    (folder / "others.wav").unlink()
    assert mv.learn(folder) == []


def test_profile_file_is_private_and_holds_no_audio(tmp_path):
    folder = meeting(tmp_path, lines_as("Alex", "Sam"), SEGS, meta=attend("Alex", "Sam"))
    mv.learn(folder)
    path = mv.profiles_path()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    keys = set(json.loads(path.read_text())["profiles"][0])
    assert keys == {"name", "model", "centroid", "n_segments", "seconds", "updated", "meetings"}
    # updating keeps the mode
    mv.learn(meeting(tmp_path, lines_as("Alex", "Sam"), SEGS, name="2026-12-06 10.00 More", meta=attend("Alex", "Sam")))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


# --- label_meeting ----------------------------------------------------------------------------------------

def train(tmp_path):
    mv.learn(meeting(tmp_path, lines_as("Alex", "Sam"), SEGS, name="2026-12-01 10.00 Old", meta=attend("Alex", "Sam")))
    assert len(mv.list_people()) == 2


def test_label_meeting_renames_only_matched_labels(tmp_path):
    train(tmp_path)
    lines = [("0:00", "You"), ("0:05", "Others (1)"), ("0:30", "Others (2)"), ("0:50", "Others (3)"),
             ("1:10", "Others"), ("1:20", "Taylor")]
    segs = [(5, 30, 0.10), (30, 50, 0.20), (50, 70, 0.30), (70, 80, 0.40), (80, 90, 0.40)]
    folder = meeting(tmp_path, lines, segs, name="2026-12-07 10.00 New")
    assert mv.label_meeting(folder) == 2
    text = (folder / "transcript.md").read_text()
    assert "**Alex:** words from Others (1)" in text and "**Sam:** words from Others (2)" in text
    assert "**Others (3):**" in text and "**Others:**" in text and "**Taylor:**" in text and "**You:**" in text
    assert json.loads((folder / "voices.json").read_text())["matched"] == {"Others (1)": "Alex", "Others (2)": "Sam"}


def test_label_meeting_needs_local_engine(tmp_path):
    train(tmp_path)
    folder = meeting(tmp_path, [("0:00", "Others (1)")], [(0, 30, 0.10)], meta={"engine": "gemini"})
    assert mv.label_meeting(folder) == 0
    assert mv.label_meeting(folder, engine="local") == 1
    folder2 = meeting(tmp_path, [("0:00", "Others (1)")], [(0, 30, 0.10)], name="2026-12-08 10.00 X", meta={"x": 1})
    assert mv.label_meeting(folder2) == 0           # engine unknown: leave it


def test_label_meeting_no_profiles_or_off(tmp_path, monkeypatch):
    folder = meeting(tmp_path, [("0:00", "Others (1)")], [(0, 30, 0.10)])
    assert mv.label_meeting(folder) == 0
    train(tmp_path)
    monkeypatch.setattr(mv, "enabled", lambda: False)
    assert mv.label_meeting(folder) == 0


def test_label_meeting_embedder_failure_is_harmless(tmp_path, monkeypatch):
    train(tmp_path)
    folder = meeting(tmp_path, [("0:00", "Others (1)")], [(0, 30, 0.10)], name="2026-12-09 10.00 Y")
    before = (folder / "transcript.md").read_text()
    monkeypatch.setattr(mv, "_embed_audio", lambda s: (_ for _ in ()).throw(RuntimeError("model gone")))
    assert mv.label_meeting(folder) == 0
    assert (folder / "transcript.md").read_text() == before


def test_turns_from_transcript(tmp_path):
    folder = meeting(tmp_path, [("0:00", "You"), ("0:10", "Others (2)"), ("1:30", "Sam")], [(0, 5, 0.1)])
    assert mv.turns_from_transcript(folder) == [(10.0, 90.0 if False else 70.0, "Others (2)"), (90.0, 150.0, "Sam")]
    assert mv.turns_from_transcript(folder, named=True) == [(90.0, 150.0, "Sam")]
    assert mv.turns_from_transcript(folder, named=False) == [(10.0, 70.0, "Others (2)")]


# --- forget + list + tool ---------------------------------------------------------------------------------

def test_forget_and_forget_all(tmp_path):
    train(tmp_path)
    assert mv.forget("alex") is True and mv.forget("Alex") is False
    assert [p["name"] for p in mv.list_people()] == ["Sam"]
    assert mv.forget_all() == 1
    assert not mv.profiles_path().exists() and mv.list_people() == []
    assert mv.forget_all() == 0


def test_tool_texts(tmp_path):
    assert mv.tool({"action": "list"}).startswith("DONE: No voices")
    train(tmp_path)
    assert "Alex" in mv.tool({"action": "list"}) and "Sam" in mv.tool({"action": "list"})
    assert mv.tool({"action": "forget"}).startswith("NOT DONE")
    assert mv.tool({"action": "forget", "name": "Nobody"}).startswith("NOT DONE")
    assert mv.tool({"action": "forget", "name": "Sam"}) == "DONE: forgot Sam's voice."
    assert mv.tool({"action": "forget_all"}).startswith("NOT DONE")
    assert len(mv.list_people()) == 1
    assert mv.tool({"action": "forget_all", "confirm": True}) == "DONE: forgot 1 remembered voice."
    assert mv.tool({"action": "bogus"}).startswith("NOT DONE")
    assert "meeting_voices" in mv.HANDLERS and "meeting_voices" in mv.PROMPT


def test_declarations_build():
    pytest.importorskip("google.genai")
    assert mv.declarations()[0].name == "meeting_voices"


def test_rename_tool_renames_and_learns(tmp_path, monkeypatch):
    lines = [("0:00", "You"), ("0:10", "Others (2)"), ("0:40", "Others (1)")]
    folder = meeting(tmp_path, lines, [(10, 40, 0.30), (40, 70, 0.10)], name="2026-12-05 10.00 Standup")

    class Meetings:
        @staticmethod
        def find(q):
            return [{"folder": str(folder), "title": "Standup"}]
    import importlib
    real = importlib.import_module
    monkeypatch.setattr(importlib, "import_module",
                        lambda n, *a: Meetings if n.endswith(".meetings") else real(n, *a))
    out = mv.tool({"action": "rename", "meeting": "yesterday's standup", "speaker": "Speaker 2", "name": "Sam"})
    assert out.startswith("DONE: renamed 1 line(s)") and "learned" in out
    text = (folder / "transcript.md").read_text()
    assert "**Sam:** words from Others (2)" in text and "**Others (1):**" in text
    assert [p["name"] for p in mv.list_people()] == ["Sam"]
    assert mv.tool({"action": "rename", "meeting": "x", "speaker": "Speaker 9", "name": "Sam"}).startswith("NOT DONE")
    assert mv.tool({"action": "rename", "meeting": "x", "speaker": "Speaker 2", "name": "Speaker 3"}).startswith("NOT DONE")
    assert mv.tool({"action": "rename", "meeting": "x", "speaker": "", "name": "Sam"}).startswith("NOT DONE")


def test_corrupt_or_foreign_profile_file_is_ignored(tmp_path):
    mv.profiles_path().parent.mkdir(parents=True, exist_ok=True)
    mv.profiles_path().write_text("{not json")
    assert mv.list_people() == []
    mv.profiles_path().write_text(json.dumps({"profiles": [{"name": "Z", "centroid": [1], "model": "other"}]}))
    assert mv.list_people() == []


# --- audit round: bounded reads, engine guard, generic names, model release ------------------------------------

def _fake_meetings(monkeypatch, folder):
    class Meetings:
        @staticmethod
        def find(q):
            return [{"folder": str(folder), "title": "Standup"}]
    import importlib
    real = importlib.import_module
    monkeypatch.setattr(importlib, "import_module",
                        lambda n, *a: Meetings if n.endswith(".meetings") else real(n, *a))


def test_embed_reads_only_needed_spans_not_the_whole_call(tmp_path, monkeypatch):
    total = 20 * 60                                   # 20 min call = 19.2 M frames; a 2 h one would be 700 MB as float32
    path = tmp_path / "big.wav"
    chunk = np.zeros(16000 * 60, np.int16).tobytes()
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        for _ in range(total // 60):
            w.writeframes(chunk)
    # label A talks for 600 s (long turns), label B for 10 s, all spread over the call
    turns = [(i * 60.0, i * 60.0 + 30.0, "A") for i in range(20)] + [(1000.0, 1010.0, "B")]
    monkeypatch.setattr(mv, "_embed_audio", lambda samples: vec(0))
    read = []
    real = wave.Wave_read.readframes
    monkeypatch.setattr(wave.Wave_read, "readframes", lambda self, n: read.append(n) or real(self, n))
    mv.embed_turns(path, turns)
    assert max(read) <= mv.MAX_EMBED_SECONDS * 16000 * 2             # never the whole file in one read
    assert sum(read) <= (2 * mv.MAX_LABEL_SECONDS) * 16000            # per label cap (2 labels), not 20 minutes


def test_embed_reads_stay_correct_for_the_voices(tmp_path):
    wav = tmp_path / "x.wav"
    write_wav(wav, [(0, 12, 0.10), (20, 40, 0.20)], total=60)
    got = mv.embed_turns(wav, [(0, 12, "A"), (20, 40, "B")])
    assert np.allclose(got["A"], vec(0, 0.1)) and np.allclose(got["B"], vec(1, 0.1))


def test_rename_with_cloud_transcript_renames_but_does_not_learn(tmp_path, monkeypatch):
    lines = [("0:00", "You"), ("0:10", "Others (2)"), ("0:40", "Others (1)")]
    folder = meeting(tmp_path, lines, [(10, 40, 0.30), (40, 70, 0.10)], meta={"engine": "gemini"})
    _fake_meetings(monkeypatch, folder)
    out = mv.tool({"action": "rename", "meeting": "x", "speaker": "Speaker 2", "name": "Sam"})
    assert out.startswith("DONE: renamed 1 line(s)") and "didn't learn" in out and "learned their voice" not in out
    assert "**Sam:** words from Others (2)" in (folder / "transcript.md").read_text()
    assert mv.list_people() == [] and not mv.profiles_path().exists()


def test_learn_refuses_unstable_labels(tmp_path):
    for meta in (attend("Alex", engine="gemini"), {"event": {"attendees": [{"name": "Alex"}]}}):
        folder = meeting(tmp_path, [("0:00", "Alex"), ("0:20", "You")], [(0, 20, 0.10)], meta=meta,
                         name=f"2026-12-01 10.00 {len(meta)}")
        assert mv.learn(folder) == [] and mv.learn(folder, names=["Alex"]) == []
    assert not mv.profiles_path().exists()
    folder = meeting(tmp_path, [("0:00", "Alex"), ("0:20", "You")], [(0, 20, 0.10)], meta={"engine": "gemini"},
                     name="2026-12-02 10.00 override")
    assert mv.learn(folder, names=["Alex"], engine="local") == ["Alex"]      # caller knows better


@pytest.mark.parametrize("generic", ["Guest", "Host", "Speaker", "Unknown", "Participant", "Moderator", "Presenter",
                                     "Interviewer", "Attendee", "Speaker A", "Unknown Speaker", "Guest 2", "Other"])
def test_learn_never_learns_generic_labels(tmp_path, generic):
    folder = meeting(tmp_path, [("0:00", generic), ("0:20", "You")], [(0, 20, 0.10)], meta=attend(generic))
    assert mv.learn(folder) == [] and mv.learn(folder, names=[generic]) == []
    assert not mv.profiles_path().exists()


def test_learn_needs_attendee_or_explicit_name(tmp_path):
    lines = [("0:00", "Alex"), ("0:20", "Dana"), ("0:50", "Sam"), ("1:10", "You")]
    segs = [(0, 20, 0.10), (20, 50, 0.20), (50, 70, 0.30)]
    folder = meeting(tmp_path, lines, segs, meta=attend("Alex Johnson", "Dana"))
    assert sorted(mv.learn(folder)) == ["Alex", "Dana"]        # invitee full name or exact; "Sam" is nobody invited
    assert mv.learn(folder, names=["Sam"]) == ["Sam"]            # the user said so
    no_meta = meeting(tmp_path, lines, segs, meta={"engine": "local"}, name="2026-12-02 10.00 NoEvent")
    assert mv.learn(no_meta) == []
    assert mv.learn(no_meta, names=["Dana"]) == ["Dana"]


def test_rename_to_generic_name_is_refused(tmp_path, monkeypatch):
    folder = meeting(tmp_path, [("0:00", "Others (2)")], [(0, 30, 0.30)])
    _fake_meetings(monkeypatch, folder)
    for bad in ("Guest", "Host", "Unknown", "Participant"):
        assert mv.tool({"action": "rename", "meeting": "x", "speaker": "Speaker 2", "name": bad}).startswith("NOT DONE")
    assert "**Others (2):**" in (folder / "transcript.md").read_text()


class _FakeLock:
    def __init__(self, observed):
        import threading
        self._lock = threading.Lock()
        self.observed = observed
        self._sess = object()

    @property
    def _session(self):
        return self._sess

    @_session.setter
    def _session(self, value):
        self.observed.append(self._lock.locked())
        self._sess = value


def _patch_voicelock(monkeypatch, observed):
    prefs, voicelock = _real("prefs"), _real("voicelock")
    fake, plain = _FakeLock(observed), _FakeLock(observed)
    monkeypatch.setattr(voicelock, "lock", fake)
    monkeypatch.setattr(voicelock, "plain", plain, raising=False)
    monkeypatch.setattr(prefs, "get", lambda key, *a: False)
    return fake, plain


def test_release_model_takes_the_voicelock_lock(monkeypatch):
    observed = []
    fake, plain = _patch_voicelock(monkeypatch, observed)
    mv._release_model(True)
    assert fake._sess is None and observed == [True]               # dropped while holding voicelock's own lock
    assert not fake._lock.locked() and not plain._lock.locked()    # and let go of it afterwards


def test_release_model_leaves_a_model_another_thread_is_using(monkeypatch):
    import threading
    observed = []
    fake, _plain = _patch_voicelock(monkeypatch, observed)
    monkeypatch.setattr(mv, "RELEASE_WAIT", 0.05, raising=False)
    held, done = threading.Event(), threading.Event()

    def user():
        with fake._lock:                                           # e.g. the voice gate mid-embed
            held.set()
            done.wait(5)
    t = threading.Thread(target=user)
    t.start()
    held.wait(5)
    try:
        mv._release_model(True)
        assert fake._sess is not None and observed == []
    finally:
        done.set()
        t.join()
