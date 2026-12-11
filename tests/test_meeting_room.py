# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""In-person meetings: several voices on the microphone track get numbers ("Person (1)"), the user's own voice stays
"You", and a call is never numbered. Synthetic voiceprints and rows; no audio, no models."""
import copy

import numpy as np
import pytest

from mint.core import prefs
from mint.tools import meeting_items as items
from mint.tools import meeting_speakers as sp
from mint.tools import meeting_voices as voices
from mint.tools import meetings

DIM = 8


@pytest.fixture
def room_on(monkeypatch):
    """The preview switch is on (it is off by default)."""
    real = prefs.get
    monkeypatch.setattr(prefs, "get", lambda key: True if key == "meeting_room_voices" else real(key))


def vec(i, wobble=0.03, seed=0):
    v = np.zeros(DIM)
    v[i] = 1.0
    v += np.random.default_rng(seed).normal(0, wobble, DIM)
    return v / np.linalg.norm(v)


def room_rows(order, length=4.0, gap=1.0):
    """Mic rows, one per entry of `order` (a voice index each), each `length` seconds with its voiceprint in "who_vec"."""
    rows, t = [], 0.0
    for k, who in enumerate(order):
        rows.append({"s": t, "e": t + length, "text": f"line {k} from voice {who}", "who": "", "piece": 0, "_v": who})
        t += length + gap
    return rows


def embed(row):
    return vec(row["_v"], seed=int(row["s"]))


A, B, C = 0, 1, 2
TALK = [A, B, A, C, B, A, C, B, C, A, B, C]


def test_an_in_person_meeting_gets_numbered_voices_by_who_speaks_first():
    rows = room_rows(TALK)
    found = sp.attribute_room(rows, embed=embed, prints=[vec(A, 0.0)])         # the user is voice A
    assert [v["label"] for v in found] == ["Person (1)", "Person (2)"]
    expected = {A: "You", B: "Person (1)", C: "Person (2)"}
    assert [r["speaker"] for r in rows] == [expected[w] for w in TALK]
    assert all(v["room"] and v["name"] is None for v in found) and found[0]["first"] == 5.0


def test_the_users_own_voice_stays_you_wherever_it_speaks_first():
    rows = room_rows(TALK)
    found = sp.attribute_room(rows, embed=embed, prints=[vec(B, 0.0)])
    assert [v["label"] for v in found] == ["Person (1)", "Person (2)"]
    names = {A: "Person (1)", B: "You", C: "Person (2)"}
    assert [r["speaker"] for r in rows] == [names[w] for w in TALK]


def test_pick_mine_wants_a_close_and_clearly_closest_voice():
    centroids = {1: list(vec(A, 0.0)), 2: list(vec(B, 0.0))}
    assert sp.pick_mine(centroids, [vec(B, 0.0)]) == {2}
    assert sp.pick_mine(centroids, []) == set()                                 # no voiceprint of the user: nobody
    assert sp.pick_mine(centroids, [vec(C, 0.0)]) == set()                     # none of them sounds like the user
    both = {1: list(vec(A, 0.0)), 2: list(vec(B, 0.0))}
    mixed = vec(A, 0.0) + vec(B, 0.0)
    assert sp.pick_mine(both, [mixed]) is None                                  # two different people as close: unsure
    twin = {1: list(vec(A, 0.0)), 2: list(vec(A, 0.02, seed=3))}
    assert sp.pick_mine(twin, [vec(A, 0.0)]) == {1, 2}                          # one person in two pieces


def test_one_voice_alone_is_just_the_user_and_nothing_is_numbered():
    rows = room_rows([A, A, A, A])
    assert sp.attribute_room(rows, embed=embed, prints=[vec(A, 0.0)]) is None
    assert all("speaker" not in r for r in rows)


def test_a_voice_with_too_little_speech_is_not_numbered_and_unclear_lines_are_not_called_person_by_mistake():
    rows = room_rows([A, A, B, A, B, A, B, A])
    rows.append({"s": 4.3, "e": 4.7, "text": "yeah", "who": "", "piece": 0, "_v": A})   # too short for a voiceprint
    rows.append({"s": 90.0, "e": 91.0, "text": "uh-huh", "who": "", "piece": 0, "_v": C})
    found = sp.attribute_room(rows, embed=embed, prints=[vec(A, 0.0)])
    assert [v["label"] for v in found] == ["Person (1)"]
    by_text = {r["text"]: r["speaker"] for r in rows}
    assert by_text["yeah"] == "You"                        # between two lines of the user's voice
    assert by_text["uh-huh"] == "You"                      # too short to tell: main's "You", never a wrong Person


def test_a_line_with_no_voice_of_its_own_is_never_a_bare_person():
    rows = room_rows([A, A, B, A, B, A, B, A])
    rows.append({"s": 90.0, "e": 92.0, "text": "hello", "who": "", "piece": 0, "_v": C})   # a stranger's, but 2 s only
    sp.attribute_room(rows, embed=embed, prints=[vec(A, 0.0)])
    assert {r["text"]: r["speaker"] for r in rows}["hello"] == "You"          # unsure: main's "You"
    assert not any(r["speaker"] == "Person" for r in rows)


def test_the_call_track_decides_a_room_by_its_share_of_the_words():
    mic = [{"text": " ".join(["word"] * 100)}]

    def call(n):
        return [{"text": " ".join(["word"] * n)}]
    assert sp.in_room(mic, [])
    assert sp.in_room(mic, call(10))                       # 10 of 110 words: 9.1 %, a room
    assert sp.in_room(mic, call(11))                       # 11 of 111: 9.9 %
    assert not sp.in_room(mic, call(12))                   # 12 of 112: 10.7 %, a call
    assert not sp.in_room([{"text": " ".join(["word"] * 90)}], call(10))     # exactly 10 %: under 10 % is a room
    assert not sp.in_room([], [{"text": "hello there"}])                  # nobody on the mic
    assert not sp.in_room([{"text": "[0:00-0:05 could not be transcribed]"}], [])


def test_a_call_is_never_numbered_on_the_microphone(monkeypatch, tmp_path, room_on):
    monkeypatch.setattr(sp, "_RoomEmbedder", lambda wav: embed)
    mic = room_rows(TALK)
    call = [{"s": 1.0, "e": 5.0, "text": " ".join(["hello"] * 200)}]    # most of the words came from the call track
    report = {}
    meetings._attribute_room(tmp_path, mic, call, "you.wav", {}, report)
    assert "room" not in report and "voices" not in report
    assert all("speaker" not in r for r in mic)


def test_the_meeting_glue_numbers_the_room_and_keeps_the_calls_voices_apart(monkeypatch, tmp_path, room_on):
    class Fake:
        def __init__(self, wav):
            pass

        def __call__(self, row):
            return embed(row)

        def close(self):
            pass
    monkeypatch.setattr(sp, "_RoomEmbedder", Fake)
    monkeypatch.setattr(sp, "_my_prints", lambda: [vec(A, 0.0)])
    mic = room_rows(TALK)
    report = {"voices": [{"number": 1, "label": "Others (1)", "name": None, "seconds": 9.0, "first": 1.0}]}
    meetings._attribute_room(tmp_path, mic, [], "you.wav", {}, report)
    assert report["room"] is True
    assert [v["label"] for v in report["voices"]] == ["Others (1)", "Person (1)", "Person (2)"]
    assert {r["speaker"] for r in mic} == {"You", "Person (1)", "Person (2)"}


def test_the_transcript_says_what_its_labels_mean():
    rows = [{"s": 0.0, "speaker": "You", "text": "hi"}, {"s": 5.0, "speaker": "Person (1)", "text": "hello"}]
    room = meetings.transcript_markdown(rows, {"title": "Standup", "room": True})
    assert "**Person (n)** = the other people in the room" in room and "Others" not in room
    assert "**Others** = the call audio" in meetings.transcript_markdown(rows, {"title": "Standup"})


def _saved(tmp_path):
    folder = tmp_path / "2026-12-11 09.00 Standup"
    folder.mkdir()
    (folder / "transcript.md").write_text(
        "# Standup\n\n[0:05] **You:** Morning.\n\n[0:10] **Person (1):** I'll send the deck on Friday.\n\n"
        "[0:30] **Person (2):** Fine by me.\n\n[0:50] **Person (1):** And the numbers too.\n")
    (folder / "meta.json").write_text('{"title": "Standup", "room": true}')
    sp.save(folder, [{"number": 1, "label": "Person (1)", "name": None, "confidence": 0.0, "how": "", "seconds": 30.0,
                      "first": 10.0, "room": True},
                     {"number": 2, "label": "Person (2)", "name": None, "confidence": 0.0, "how": "", "seconds": 20.0,
                      "first": 30.0, "room": True},
                     {"number": 2, "label": "Others (2)", "name": None, "confidence": 0.0, "how": "", "seconds": 20.0,
                      "first": 60.0}], room=True)
    items.add(folder, {"text": "Send the deck", "owner": None, "voice": "Person (1)"})
    return folder


def test_who_is_this_works_for_a_voice_of_the_room(tmp_path):
    folder = _saved(tmp_path)
    assert [v["label"] for v in sp.unnamed(folder)][:2] == ["Person (1)", "Person (2)"]
    done = sp.rename_voice(folder, "Person (1)", "Sam")
    assert done["ok"] and done["lines"] == 2 and done["tasks"] == 1
    text = (folder / "transcript.md").read_text()
    assert "**Sam:** I'll send the deck" in text and "**Person (2):** Fine by me." in text and "**You:** Morning." in text
    assert sp.load(folder)["room"] is True                                      # the flag survives a correction
    assert next(i for i in items.load(folder)["items"])["owner"] == "Sam"
    # the number alone means the room's voice for "Person", the call's for "Others"
    assert sp.rename_voice(folder, "Person 2", "Alex")["ok"]
    assert "**Alex:** Fine by me." in (folder / "transcript.md").read_text()
    assert not sp.rename_voice(folder, "Person (3)", "Sam")["ok"]
    assert not sp.rename_voice(folder, "Person (2)", "Person 4")["ok"]          # a label is not a name


def test_a_voice_of_the_room_is_never_learned_from_the_call_audio(tmp_path, monkeypatch):
    folder = _saved(tmp_path)
    sp.rename_voice(folder, "Person (1)", "Sam")
    monkeypatch.setattr(voices, "enabled", lambda: True)

    def boom(*a, **k):
        raise AssertionError("the call audio was read for a voice that is on the microphone")
    monkeypatch.setattr(voices, "_others_wav", boom)
    assert voices.learn(folder, names=["Sam"]) == []
    assert voices.turns_from_transcript(folder, named=False) == []             # "Person (n)" is not a call voice
    assert voices.is_generic("Person (2)")


def test_action_item_claims_know_a_person_of_the_room(tmp_path):
    folder = _saved(tmp_path)
    turns = items.read_turns(folder)
    said = next(t for t in turns if t["who"] == "Others" and t["text"].startswith("I'll send"))
    assert said["voice"] == "Person (1)"


# --- audit round: the user's own words are never worse than "You" -----------------------------------------------------

def talk(parts):
    """Mic rows from [(voice, seconds, voiceprint or None)] in order: each row's voiceprint travels in "_p"."""
    rows, t = [], 0.0
    for k, (who, length, v) in enumerate(parts):
        rows.append({"s": t, "e": t + length, "text": f"line {k}", "who": "", "piece": 0, "_v": who, "_p": v})
        t += length + 1.0
    return rows


def embed_p(row):
    return row["_p"] if row.get("_p") is not None else vec(row["_v"], seed=int(row["s"]))


def test_a_quiet_user_with_a_trained_voice_is_never_a_person():
    """Two 2-second lines are under the 6 seconds a voice needs to be numbered, so Mint cannot find the user's voice
    among the numbered ones: the room is left alone and every mic line stays "You"."""
    parts = [(A, 2.0, None), (B, 4.0, None), (C, 4.0, None), (B, 4.0, None), (C, 4.0, None), (B, 4.0, None),
             (C, 4.0, None), (A, 2.0, None)]
    rows = talk(parts)
    assert sp.run_room(rows, embed=embed_p, prints=[vec(A, 0.0)]) is None
    assert not any(r.get("speaker") for r in rows)


def test_one_line_that_sounds_like_the_user_does_not_switch_the_safety_off():
    """The user's voice is not among the numbered voices; one stray 2 s line scores like it. Nothing is numbered."""
    parts = [(B, 4.0, None), (C, 4.0, None), (B, 4.0, None), (C, 4.0, None), (B, 4.0, None), (C, 4.0, None),
             (A, 2.0, None)]
    rows = talk(parts)
    assert sp.run_room(rows, embed=embed_p, prints=[vec(A, 0.0)]) is None
    assert not any(r.get("speaker") for r in rows)


def test_a_user_split_into_two_voices_is_still_you():
    x = vec(0, 0.0)
    y = np.zeros(DIM)
    y[0], y[4] = 0.4, 0.92
    y = y / np.linalg.norm(y)
    mine = x + y
    mine = mine / np.linalg.norm(mine)
    parts = []
    for k in range(3):
        parts += [(A, 4.0, x), (B, 4.0, None), (A, 4.0, y), (C, 4.0, None)]
    rows = talk(parts)
    sp.run_room(rows, embed=embed_p, prints=[mine])
    assert {r["speaker"] for r in rows if r["_v"] == A} == {"You"}
    assert {r["speaker"] for r in rows if r["_v"] != A} == {"Person (1)", "Person (2)"}


def test_a_room_is_not_numbered_when_mint_does_not_know_the_users_voice():
    rows = room_rows(TALK)
    assert sp.run_room(rows, embed=embed, prints=[]) is None
    assert all("speaker" not in r for r in rows)               # every mic line stays "You"


def test_two_other_people_who_both_sound_like_the_user_do_not_get_one_called_you():
    rows = room_rows(TALK)
    close = vec(A, 0.0) + vec(B, 0.0)
    assert sp.run_room(rows, embed=embed, prints=[close / np.linalg.norm(close)]) is None
    assert all("speaker" not in r for r in rows)


def _folder(tmp_path):
    folder = tmp_path / "2026-12-11 09.00 Standup"
    folder.mkdir(exist_ok=True)
    (folder / "meta.json").write_text("{}")
    return folder


def test_a_call_that_the_meta_shows_is_never_a_room(tmp_path, monkeypatch, room_on):
    class Fake:
        def __init__(self, wav):
            pass

        def __call__(self, row):
            return embed(row)

        def close(self):
            pass
    monkeypatch.setattr(sp, "_RoomEmbedder", Fake)
    monkeypatch.setattr(sp, "_my_prints", lambda: [vec(A, 0.0)])
    for meta, others in [({"app": "zoom"}, []), ({"event": {"url": "https://meet.example.com/abc"}}, []),
                         ({}, [{"s": 0.0, "e": 5.0, "text": "[0:00-0:05 could not be transcribed]", "failed": True}])]:
        mic = room_rows(TALK)
        report = {}
        meetings._attribute_room(_folder(tmp_path), mic, others, "you.wav", meta, report)
        assert "room" not in report and all("speaker" not in r for r in mic), meta


def test_a_meeting_that_is_no_longer_a_room_forgets_the_old_room_voices(tmp_path, monkeypatch, room_on):
    folder = _saved(tmp_path)
    assert sp.load(folder)["room"] is True
    mic = [{"s": 0.0, "e": 5.0, "text": "just me talking on my own for a while here", "who": ""}]
    meetings._attribute_room(folder, mic, [], "you.wav", {}, {})
    assert not sp.path(folder).exists()
    (tmp_path / "again").mkdir()
    folder = _saved(tmp_path / "again")                                       # ... or is now a call
    meetings._attribute_room(folder, mic, [{"s": 0.0, "e": 5.0, "text": "word " * 50}], "you.wav", {}, {})
    assert not sp.path(folder).exists()


# --- audit round 2: bounded work ---------------------------------------------------------------------------------

def _long_call(n, late_from):
    rng = np.random.default_rng(1)
    rows = [{"s": i * 3.0, "e": i * 3.0 + 2.0, "text": f"line {i}", "who": "", "piece": 0,
             "_v": 0 if i < late_from else 1, "_seed": int(rng.integers(1_000_000))} for i in range(n)]
    return rows


def _embed_long(row):
    return vec(row["_v"], 0.05, seed=row["_seed"])


def test_a_huge_room_is_grouped_in_bounded_time_and_every_row_still_gets_a_voice():
    import time
    rows = _long_call(3000, 3000)
    started = time.monotonic()
    sp._group_rows(rows, _embed_long, False, sp.LINK)
    assert time.monotonic() - started < 10
    assert {r["voice"] for r in rows} == {1}


def test_a_person_who_joins_a_long_meeting_late_still_gets_a_voice():
    rows = _long_call(1000, 700)                                 # 700 lines of one person, then a second one
    sp._group_rows(rows, _embed_long, False, sp.LINK)
    assert {r["voice"] for r in rows[:700]} == {1}
    assert {r["voice"] for r in rows[700:]} == {2}


def _embedder(monkeypatch, outcomes, cls=None):
    from mint.tools import meeting_voices as V

    class Wav:
        def getnframes(self):
            return 16000 * 100

        def close(self):
            pass
    tries = []

    def embed_audio(audio):
        tries.append(1)
        out = outcomes[min(len(tries), len(outcomes)) - 1]
        if isinstance(out, Exception):
            raise out
        return out
    monkeypatch.setattr(V, "_open_wav", lambda path: Wav())
    monkeypatch.setattr(V, "_model_loaded", lambda: False)
    monkeypatch.setattr(V, "_release_model", lambda loaded_here: None)
    monkeypatch.setattr(V, "_read_span", lambda w, a, b: np.ones(b - a))
    monkeypatch.setattr(V, "_voiced", lambda audio: audio)
    monkeypatch.setattr(V, "_embed_audio", embed_audio)
    return (cls or sp._RoomEmbedder)("you.wav"), tries


ROWS6 = [{"s": float(i * 5), "e": float(i * 5 + 4)} for i in range(6)]


def test_a_model_that_cannot_load_is_not_tried_for_every_row(monkeypatch):
    embedder, tries = _embedder(monkeypatch, [FileNotFoundError("no model")])
    assert [embedder(r) for r in ROWS6] == [None] * 6
    assert len(tries) == 1                                       # a missing model: once
    embedder, tries = _embedder(monkeypatch, [RuntimeError("bad")])
    assert [embedder(r) for r in ROWS6] == [None] * 6
    assert len(tries) == 3                                       # something else that keeps failing: three in a row


def test_one_bad_row_does_not_switch_voiceprints_off_for_the_rest_of_the_call(monkeypatch):
    good = vec(A, 0.0)
    embedder, tries = _embedder(monkeypatch, [good, RuntimeError("one bad piece"), good, good, good, good])
    got = [embedder(r) for r in ROWS6]
    assert got[1] is None and all(g is not None for i, g in enumerate(got) if i != 1)
    assert len(tries) == 6


def test_a_mic_track_with_one_voice_costs_only_a_small_probe(monkeypatch):
    seen = []

    class Fake:
        def __init__(self, wav):
            pass

        def __call__(self, row):
            seen.append(row["s"])
            return vec(A, 0.02, seed=int(row["s"]))

        def close(self):
            pass
    monkeypatch.setattr(sp, "_RoomEmbedder", Fake)
    rows = room_rows([A] * 60)                                      # a voice memo: one person, a long time
    assert sp.run_room(rows, "you.wav", prints=[vec(A, 0.0)]) is None
    assert len(seen) <= sp.PROBE_ROWS and all("speaker" not in r for r in rows)


def test_a_short_mic_track_does_not_even_load_the_model(monkeypatch):
    loaded = []
    monkeypatch.setattr(sp, "_RoomEmbedder", lambda wav: loaded.append(wav))
    assert sp.run_room(room_rows([A, B, A]), "you.wav", prints=[vec(A, 0.0)]) is None
    assert not loaded                                               # (the voice model was never loaded)


def test_the_user_far_from_the_microphone_is_never_numbered_as_a_person():
    """Voice 2 is the user far from the mic: 0.40 to the print (not clear enough to be "You", not clearly someone else)."""
    far = np.zeros(DIM)
    far[0], far[5] = 0.4, np.sqrt(1 - 0.16)
    parts = [(w, 4.0, far if w == 2 else None) for w in [0, 1, 0, 0, 2, 0, 2, 1, 0, 2, 2, 1]]
    rows = talk(parts)
    assert sp.run_room(rows, embed=embed_p, prints=[vec(0, 0.0)]) is None
    assert not any(r.get("speaker") for r in rows)


# --- audit round 5 -----------------------------------------------------------------------------------------------

def test_a_short_line_between_two_lines_of_another_person_is_still_the_users():
    rows = room_rows([A, B, B, A, A, C, C, A])
    rows.append({"s": 9.2, "e": 9.6, "text": "right", "who": "", "piece": 0, "_v": A})   # between two lines of B
    sp.attribute_room(rows, embed=embed, prints=[vec(A, 0.0)])
    by = {r["text"]: r["speaker"] for r in rows}
    assert by["right"] == "You" and by["line 1 from voice 1"] == "Person (1)"


def test_a_noisy_or_far_voice_with_no_clear_gap_from_the_user_is_never_numbered():
    far = np.zeros(DIM)
    far[0], far[5] = 0.2, np.sqrt(1 - 0.04)                      # 0.2 to the user's print: not clearly someone else
    parts = [(w, 4.0, far if w == 2 else None) for w in [0, 1, 0, 0, 2, 0, 2, 1, 0, 2, 2, 1]]
    rows = talk(parts)
    assert sp.run_room(rows, embed=embed_p, prints=[vec(0, 0.0)]) is None
    assert not any(r.get("speaker") for r in rows)


def test_a_voice_that_talks_over_the_user_is_another_person_even_when_it_is_close():
    near = np.zeros(DIM)
    near[0], near[5] = 0.3, np.sqrt(1 - 0.09)
    rows = [{"s": float(k * 5), "e": float(k * 5 + 4), "text": f"user {k}", "who": "", "piece": 0, "_v": 0, "_p": None}
            for k in range(6)]
    rows += [{"s": float(k * 5) + 0.5, "e": float(k * 5 + 4.5), "text": f"other {k}", "who": "", "piece": 0, "_v": 1,
              "_p": near} for k in range(6)]
    found = sp.run_room(rows, embed=embed_p, prints=[vec(0, 0.0)])
    assert [v["label"] for v in found] == ["Person (1)"]


# a call is grouped exactly as it was in Hey Mint 1.2.0: this is that version's `attribute`, verbatim
MAIN_ATTRIBUTE = """def attribute(you, others, embed=None, timeline=None, attendees=(), me: str = "", known=None, hard: bool = False,
              link: float = LINK) -> list[dict]:
    \"\"\"Give every call-track row (`others`, each {"s", "e"?, "text", "who", "label"?, "piece"?}) its "voice" (1, 2, ...
    by who speaks first, or None) and its "speaker" ("Others (2)", or a proven name, or "Others"). Rows are changed
    in place. -> the voices: [{"number", "label", "name", "confidence", "how", "seconds", "first"}].
    `embed(row)` -> the row's unit voiceprint or None; `known(centroids)` -> {voice: (name, confidence)} for voices
    Mint has heard before; `timeline` is the call's speaking indicator.\"\"\"
    others.sort(key=lambda r: float(r["s"]))
    fill_ends(others)
    items = []
    for row in others:
        seconds = max(0.0, float(row["e"]) - float(row["s"]))
        usable = not str(row.get("text", "")).startswith("[") and not row.get("failed")
        label = row.get("label")
        if label is None and row.get("who") and not str(row["who"]).startswith("Others"):
            label = str(row["who"]).casefold()
        vec = embed(row) if (embed is not None and usable and seconds >= MIN_PIECE) else None
        items.append({"seconds": seconds, "vec": vec, "label": label, "scope": row.get("piece", 0) if hard else 0})
    assigned = group_voices(items, link=link, hard=hard) if any(i["vec"] is not None for i in items) else {}
    voice_of: dict[int, int | None] = dict(assigned)
    voice_of.update(place_rest(items, assigned))
    # numbered by first appearance; a voice with too little speech is nobody
    seconds_of: dict[int, float] = {}
    for i, v in voice_of.items():
        if v is not None:
            seconds_of[v] = seconds_of.get(v, 0.0) + items[i]["seconds"]
    order: list[int] = []
    for i in range(len(others)):
        v = voice_of.get(i)
        if v is not None and seconds_of.get(v, 0.0) >= MIN_VOICE and v not in order:
            order.append(v)
    number = {v: n + 1 for n, v in enumerate(order)}
    for i, row in enumerate(others):
        v = voice_of.get(i)
        row["voice"] = number.get(v) if v is not None else None
    spans: dict[int, list[tuple[float, float]]] = {}
    for row in others:
        if row["voice"] is not None:
            spans.setdefault(row["voice"], []).append((float(row["s"]), float(row["e"])))
    seconds = {n: sum(b - a for a, b in s) for n, s in spans.items()}
    guests = [a for a in attendees if _first(a)]
    evidence: dict[tuple[int, str], list[tuple[float, str]]] = {}

    def add(found):
        for key, rows in found.items():
            evidence.setdefault(key, []).extend(rows)
    add(talk_evidence(turns_of(you, others), guests, me))
    if timeline:
        found, _shift = active_evidence(spans, timeline)
        add({(v, _first(n) if _first(n) in {_first(g) for g in guests} else n.casefold()): c
             for (v, n), c in found.items()})
    add(calendar_evidence(seconds, guests, me))
    if known is not None and order:
        centroids = _centroids(items, voice_of, number)
        try:
            for v, (name, conf) in (known(centroids) or {}).items():
                evidence.setdefault((v, name.casefold()), []).append((conf, "a voice Mint knows"))
        except Exception:
            log.info("known voices", exc_info=True)
    for row in others:                                        # a name the transcriber heard in the clip: a hint only
        who = str(row.get("who") or "")
        if row["voice"] is not None and who and not re.fullmatch(r"(?:Speaker|Voice|Others)\\s*\\(?\\d*\\)?", who, re.I) \
                and who.casefold() not in ("you", "user"):
            evidence.setdefault((row["voice"], who.casefold()), []).append((0.12, "heard in the clip"))
    # names that are the user's: never a voice of the call
    mine = _first(me)
    evidence = {k: v for k, v in evidence.items() if not (mine and _first(k[1]) == mine)}
    decided = decide(evidence)
    voices = []
    for v, n in sorted(number.items(), key=lambda kv: kv[1]):
        pick = decided.get(n)
        entry = {"number": n, "label": voice_label(n), "name": display_name(pick["name"], guests) if pick else None,
                 "confidence": pick["confidence"] if pick else 0.0, "how": pick["how"] if pick else "",
                 "seconds": round(seconds.get(n, 0.0), 1),
                 "first": round(min((a for a, _b in spans.get(n, [(0.0, 0.0)])), default=0.0), 1)}
        voices.append(entry)
    by_number = {e["number"]: e for e in voices}
    for row in others:
        e = by_number.get(row["voice"]) if row["voice"] is not None else None
        row["speaker"] = (e["name"] or e["label"]) if e else "Others"
    return voices
"""


def _main_attribute():
    scope = dict(vars(sp))
    exec(MAIN_ATTRIBUTE, scope)
    return scope["attribute"]


@pytest.mark.parametrize("count", [40, 590, 1000])
def test_a_call_comes_out_exactly_as_in_the_last_release(count):
    rng = np.random.default_rng(7)
    calls = [{"s": i * 3.0, "e": i * 3.0 + (2.0 if i % 7 else 1.0), "text": f"line {i} said about the plan",
              "who": "", "piece": i // 40, "_v": (0 if i < count * 0.6 else (1 + i % 2))} for i in range(count)]
    seeds = {id(r): int(rng.integers(10**6)) for r in calls}

    def run(function):
        rows = copy.deepcopy(calls)
        mine = [{"s": 1.0, "e": 2.0, "text": "okay Alex, can you send it?"}]
        vecs = {}
        for r in rows:
            vecs[r["s"]] = vec(r["_v"], 0.05, seed=seeds[id(calls[rows.index(r)])])
        voices = function(mine, rows, embed=lambda row: vecs[row["s"]], hard=True)
        return [(r["s"], r.get("voice"), r["speaker"]) for r in rows], voices
    assert run(sp.attribute) == run(_main_attribute())


def test_a_calls_embedder_is_the_one_of_the_last_release(monkeypatch):
    embedder, tries = _embedder(monkeypatch, [RuntimeError("bad")], sp._Embedder)
    assert [embedder(r) for r in ROWS6] == [None] * 6
    assert len(tries) == 6                                       # as before: every piece is tried
    assert not hasattr(embedder, "broken")


def test_with_the_preview_off_nothing_runs_and_nothing_changes(tmp_path, monkeypatch):
    assert prefs.get("meeting_room_voices") is False             # the default
    started = []
    monkeypatch.setattr(sp, "_RoomEmbedder", lambda wav: started.append(wav))
    monkeypatch.setattr(sp, "run_room", lambda *a, **k: started.append("run"))
    monkeypatch.setattr(sp, "_my_prints", lambda: started.append("prints") or [])
    mic = room_rows(TALK)
    report = {}
    meetings._attribute_room(_folder(tmp_path), mic, [], "you.wav", {}, report)
    assert not started and report == {} and all("speaker" not in r for r in mic)


def test_a_failed_try_keeps_the_old_room_voices_and_their_names(tmp_path, monkeypatch, room_on):
    folder = _saved(tmp_path)
    sp.rename_voice(folder, "Person (1)", "Sam")
    monkeypatch.setattr(sp, "_my_prints", lambda: [vec(A, 0.0)])

    def broken(wav):
        raise OSError("the recording cannot be read")
    monkeypatch.setattr(sp, "_RoomEmbedder", broken)
    mic = room_rows(TALK)
    meetings._attribute_room(folder, mic, [], "you.wav", {}, {})
    assert sp.path(folder).exists() and any(v.get("name") == "Sam" for v in sp.load(folder)["voices"])
    assert all("speaker" not in r for r in mic)
    monkeypatch.setattr(prefs, "get", lambda key: False)          # switched off: the file and its names are left alone
    meetings._attribute_room(folder, mic, [], "you.wav", {}, {})
    assert sp.path(folder).exists() and any(v.get("name") == "Sam" for v in sp.load(folder)["voices"])


# --- audit round 6 -----------------------------------------------------------------------------------------------

def test_one_overlapping_pair_of_lines_does_not_make_a_doubtful_voice_another_person():
    far = np.zeros(DIM)
    far[0], far[5] = 0.4, np.sqrt(1 - 0.16)
    parts = [(w, 4.0, far if w == 2 else None) for w in [0, 1, 0, 0, 2, 0, 2, 1, 0, 2, 2, 1]]
    rows = talk(parts)
    rows[4]["s"] -= 1.2                                        # one far line starts before the user's line ends
    assert sp.run_room(rows, embed=embed_p, prints=[vec(0, 0.0)]) is None
    assert not any(r.get("speaker") for r in rows)


def test_a_person_called_person_is_a_real_name_outside_a_room(tmp_path):
    folder = tmp_path / "2026-12-11 09.00 Sync"
    folder.mkdir()
    (folder / "transcript.md").write_text("# Sync\n\n[0:05] **Person:** Hello.\n\n[0:20] **Others (1):** Hi.\n")
    sp.save(folder, [{"number": 1, "label": "Others (1)", "name": None, "confidence": 0.0, "how": "", "seconds": 30.0,
                      "first": 20.0}])
    turns = items.read_turns(folder)
    assert turns[0]["who"] == "Person" and turns[0]["voice"] == "" and turns[1]["who"] == "Others"
    assert not voices._UNNAMED.match("Person")
    assert sp.rename_voice(folder, "Others (1)", "Person")["ok"]               # a name, not a label, in a call


def test_the_person_labels_count_as_unnamed_in_a_room_only(tmp_path):
    folder = _saved(tmp_path)
    turns = items.read_turns(folder)
    assert next(t for t in turns if t["text"].startswith("I'll send"))["who"] == "Others"
    from mint.tools import meeting_context as mc
    assert mc._unnamed(folder).match("Person (2)") and not mc._unnamed(tmp_path).match("Person (2)")


# --- audit round 7 -----------------------------------------------------------------------------------------------

def test_a_line_of_a_room_renamed_from_the_calendar_is_never_learned_from_the_call_audio(tmp_path, monkeypatch):
    folder = _saved(tmp_path)
    text = (folder / "transcript.md").read_text().replace("**Person (2):**", "**Sam Lee:**")
    (folder / "transcript.md").write_text(text)                  # name_speakers named a Person from the calendar
    (folder / "meta.json").write_text('{"title": "Standup", "room": true, "event": {"attendees": '
                                      '[{"name": "Sam Lee"}, {"name": "Alex Kim", "self": true}]}}')
    monkeypatch.setattr(voices, "enabled", lambda: True)

    def boom(*a, **k):
        raise AssertionError("others.wav was read for a meeting held in a room")
    monkeypatch.setattr(voices, "_others_wav", boom)
    assert voices.learn(folder) == []


def test_a_recording_without_a_call_track_is_still_a_room_when_nothing_shows_a_call(tmp_path, monkeypatch, room_on):
    """The recorder writes others.wav only when the system-audio tap starts (no permission, an old macOS: no file)."""
    class Fake:
        def __init__(self, wav):
            pass

        def __call__(self, row):
            return embed(row)

        def close(self):
            pass
    monkeypatch.setattr(sp, "_RoomEmbedder", Fake)
    monkeypatch.setattr(sp, "_my_prints", lambda: [vec(A, 0.0)])
    mic = room_rows(TALK)
    report = {}
    meetings._attribute_room(_folder(tmp_path), mic, [], "you.wav", {}, report)
    assert report["room"] is True
    mic = room_rows(TALK)
    meetings._attribute_room(_folder(tmp_path), mic, [], "you.wav", {"app": "zoom"}, {})      # a call app: never
    assert all("speaker" not in r for r in mic)


# --- audit round 8 -----------------------------------------------------------------------------------------------

def test_signs_of_a_call_in_the_meta_that_are_not_an_app_at_the_start():
    assert meetings._a_call({"call_seen": True}, [])                                    # a call began after recording did
    assert meetings._a_call({"tracks": {"others": False, "you": True}}, [])             # the system-audio tap failed
    assert meetings._a_call({"warnings": ["no system audio: permission is denied"]}, [])
    assert not meetings._a_call({"tracks": {"others": True, "you": True}, "warnings": ["no microphone"]}, [])
    assert not meetings._a_call({}, [])                                                  # an older meta says nothing


def test_a_call_that_began_during_the_recording_is_written_to_the_meta(tmp_path, monkeypatch):
    import time
    for name in ("_stop_video", "_v2_live_stop", "_v2_active_stop", "mark_recording_here", "changed"):
        monkeypatch.setattr(meetings, name, lambda *a, **k: None)
    monkeypatch.setattr(meetings, "_process_and_tell", lambda folder: None)
    monkeypatch.setattr(meetings, "LITE", False)
    # _finish_recording marks the folder "queued" in the module-wide _processing; a fresh one for this test, or every
    # later test in the worker sees a meeting in progress (meetings.busy(): test_visible_state failed on main, 11 Dec).
    monkeypatch.setattr(meetings, "_processing", type(meetings._processing)())
    for in_call in (True, False):
        folder = tmp_path / f"call {in_call}"
        folder.mkdir()
        (folder / "meta.json").write_text("{}")
        rec = {"folder": folder, "title": "Sync", "started": time.time() - 30, "seconds": 30.0, "in_call": in_call,
               "tracks": {"others": True, "you": True}}
        meetings._finish_recording(rec)
        assert meetings._read_meta(folder).get("call_seen", False) is in_call


def test_a_room_label_is_only_a_label_while_the_meeting_is_marked_as_a_room(tmp_path):
    """The switch was on once (speakers.json says room) and is off now (meta.json no longer does)."""
    folder = _saved(tmp_path)
    (folder / "meta.json").write_text('{"title": "Standup"}')
    assert not sp.is_room(folder)
    assert sp.rename_voice(folder, "Person (1)", "Person")["ok"] is True       # a real name now, not a label
