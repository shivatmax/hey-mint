# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""meeting_speakers / meeting_active: one voice per person for the whole call, names only from evidence, echo,
corrections. Synthetic transcripts and voiceprints; no audio, no models."""
import json

import numpy as np
import pytest

from mint.tools import meeting_active as active
from mint.tools import meeting_items as items
from mint.tools import meeting_speakers as sp

DIM = 8


def vec(i, wobble=0.0, seed=0):
    v = np.zeros(DIM)
    v[i] = 1.0
    v += np.random.default_rng(seed).normal(0, wobble, DIM)
    return v / np.linalg.norm(v)


def row(s, e, text, who="", label=None, piece=0, voice=None):
    r = {"s": float(s), "e": float(e), "text": text, "who": who, "piece": piece}
    if label is not None:
        r["label"] = label
    if voice is not None:
        r["voice"] = voice
    return r


# --- 1. pieces: one voice each --------------------------------------------------------------------------------------

def test_a_line_that_ends_with_somebody_elses_reply_is_cut_where_the_speaker_changes():
    """"... Yes, yes, I checked": the reply came in the same stretch of speech as the question."""
    runs = sp.speaker_runs([(0.0, 6.0, 1), (6.0, 9.0, 2)])
    pieces = sp.cut_windows([(0.0, 9.0)], runs)
    assert [(round(a), round(b), who) for a, b, who in pieces] == [(0, 6, 1), (6, 9, 2)]


def test_overlapping_turns_and_flickers_do_not_make_voices():
    turns = [(0.0, 5.0, 1), (4.0, 5.3, 2), (5.0, 5.2, 3), (5.4, 10.0, 1)]
    runs = sp.speaker_runs(turns)
    assert [r[2] for r in runs] == [1]                     # voice 2 overlapped and ran on for 0.3 s, 3 flickered
    assert runs[0][0] == 0.0 and runs[0][1] >= 10.0


def test_a_stretch_the_diarizer_has_nothing_for_stays_whole_and_tiny_pieces_join_a_neighbour():
    assert sp.cut_windows([(20.0, 25.0)], [(0.0, 5.0, 1)]) == [(20.0, 25.0, None)]
    pieces = sp.cut_windows([(0.0, 8.0)], [(0.0, 7.9, 1), (7.9, 8.0, 2)])
    assert [p[2] for p in pieces] == [1] and pieces[0][1] == 8.0


# --- 2. voices: the same person all through the call ---------------------------------------------------------------

def test_numbers_restarting_in_every_clip_are_linked_by_the_voiceprint():
    """Gemini numbers the voices of each 2-minute clip again from 1: "Speaker 1" of clip 0 and of clip 3 are
    different people here, and Alex's voice is "Speaker 2" in one clip and "Speaker 1" in another."""
    ALEX, SAM = 0, 1
    things = [  # (clip, label, person)
        (0, "s1", SAM), (0, "s2", ALEX), (1, "s1", ALEX), (1, "s2", SAM), (2, "s1", ALEX), (3, "s1", SAM)]
    pieces = [{"seconds": 10.0, "vec": vec(person, 0.05, k), "label": label, "scope": clip}
              for k, (clip, label, person) in enumerate(things)]
    voices = sp.group_voices(pieces, hard=True)
    assert voices[0] == voices[3] == voices[5]            # Sam
    assert voices[1] == voices[2] == voices[4]            # Alex
    assert voices[0] != voices[1]


def test_two_labels_in_one_clip_are_never_one_voice_even_when_the_prints_are_close():
    pieces = [{"seconds": 5.0, "vec": vec(0, 0.01, 1), "label": "a", "scope": 0},
              {"seconds": 5.0, "vec": vec(0, 0.01, 2), "label": "b", "scope": 0}]
    assert len(set(sp.group_voices(pieces, hard=True).values())) == 2
    assert len(set(sp.group_voices(pieces, hard=False).values())) == 1     # (soft: the prints decide)


def test_a_diarizer_that_merged_two_people_is_split_by_their_voiceprints():
    """Sortformer hears four voices at most: here its label 3 holds two people."""
    pieces = [{"seconds": 6.0, "vec": vec(k % 2, 0.04, k), "label": 3, "scope": 0} for k in range(8)]
    voices = sp.group_voices(pieces)
    assert len(set(voices.values())) == 2


def test_short_pieces_without_a_print_follow_the_voice_their_label_stands_for():
    pieces = [{"seconds": 6.0, "vec": vec(0), "label": 1, "scope": 0}, {"seconds": 6.0, "vec": vec(0), "label": 1, "scope": 0},
              {"seconds": 0.5, "vec": None, "label": 1, "scope": 0}, {"seconds": 0.5, "vec": None, "label": 9, "scope": 0}]
    assigned = sp.group_voices(pieces)
    rest = sp.place_rest(pieces, assigned)
    assert rest == {2: assigned[0], 3: None}


# --- 3. names: only from evidence ---------------------------------------------------------------------------------

def _turn(who, s, text):
    return {"who": who, "s": float(s), "e": float(s) + 3.0, "text": text}


def test_the_voice_that_answers_a_call_by_name_is_that_name_not_the_one_who_asks():
    """The shift bug: "Sam, can you send it?" must not name the asker, nor the voice that happens to come next."""
    turns = []
    for k in range(3):
        base = k * 30
        turns += [_turn(1, base, "Sam, can you send the report today?"), _turn(2, base + 4, "Yes, I will send it."),
                  _turn(3, base + 9, "Thanks everyone.")]
    ev = sp.talk_evidence(turns, attendees=["Sam Lee", "Jo Park"])
    named = sp.decide(ev)
    assert named[2]["name"] == "sam" and named[2]["confidence"] >= sp.CONFIDENT
    assert 1 not in named and 3 not in named
    assert sp.display_name("sam", ["Sam Lee", "Jo Park"]) == "Sam Lee"


def test_one_call_by_name_without_an_invite_proves_nothing():
    turns = [_turn(1, 0, "Riley, can you take this one?"), _turn(2, 4, "Sure.")]
    assert sp.decide(sp.talk_evidence(turns)) == {}


def test_the_user_answering_is_not_a_voice_and_a_long_silence_is_not_an_answer():
    turns = [_turn(1, 0, "Sam, are you there?"), _turn("You", 4, "He dropped off."), _turn(2, 8, "Right.")]
    assert sp.talk_evidence(turns, attendees=["Sam Lee"]) == {}
    turns = [_turn(1, 0, "Sam, are you there?"), _turn(2, 60, "Hello, sorry.")]
    assert sp.talk_evidence(turns, attendees=["Sam Lee"]) == {}


def test_ordinary_words_and_the_users_own_name_are_not_names():
    turns = [_turn(1, 0, "Okay, let's start."), _turn(2, 4, "Today we ship."), _turn(1, 8, "Alex, thoughts?"),
             _turn(3, 12, "Fine by me.")]
    assert sp.talk_evidence(turns, attendees=["Jo Park"], me="Alex Doe") == {}
    assert sp._calls("Okay, let's start.") == [] and sp._calls("Monday, we ship") == []


def test_a_self_introduction_names_the_voice_that_says_it():
    turns = [_turn(2, 0, "Hi everyone, this is Jo from the platform team."), _turn(1, 6, "Welcome Jo.")]
    named = sp.decide(sp.talk_evidence(turns, attendees=["Jo Park"]))
    assert named[2]["name"] == "jo"


def test_a_name_two_voices_claim_goes_to_neither_unless_one_is_clear():
    evidence = {(1, "sam"): [(0.8, "a")], (2, "sam"): [(0.78, "b")]}
    assert sp.decide(evidence) == {}
    evidence = {(1, "sam"): [(0.9, "a")], (2, "sam"): [(0.3, "b")]}
    assert list(sp.decide(evidence)) == [1]
    # one voice with two names that are close: nothing
    assert sp.decide({(1, "sam"): [(0.8, "a")], (1, "jo"): [(0.7, "b")]}) == {}


def test_a_call_of_two_names_the_one_guest():
    ev = sp.calendar_evidence({1: 120.0, 2: 3.0}, ["Jo Park"], me="Alex Doe")
    assert sp.decide(ev)[1]["name"] == "jo park"
    assert sp.calendar_evidence({1: 100.0, 2: 90.0}, ["Jo Park"]) == {}
    assert sp.calendar_evidence({1: 100.0}, ["Jo Park", "Sam Lee"]) == {}


# --- 3b. names from the call window's speaking indicator -----------------------------------------------------------

def test_a_voice_gets_the_name_of_the_tile_that_lit_up_while_it_spoke_even_with_a_clock_offset():
    spans = {1: [(10.0, 30.0), (60.0, 80.0)], 2: [(35.0, 55.0), (85.0, 100.0)]}
    lag = 1.0                                              # the indicator is a second behind the audio
    timeline = [(a + lag, b + lag, frozenset({"Jo Park"})) for a, b in spans[1]] + \
               [(a + lag, b + lag, frozenset({"Sam Lee"})) for a, b in spans[2]]
    found, shift = sp.active_evidence(spans, sorted(timeline, key=lambda x: x[0]))
    named = sp.decide(found)
    assert named[1]["name"].casefold() == "jo park" and named[2]["name"].casefold() == "sam lee"
    assert shift == pytest.approx(lag, abs=0.5)


def test_an_indicator_that_does_not_line_up_proves_nothing():
    spans = {1: [(0.0, 40.0)], 2: [(40.0, 80.0)]}
    # both tiles "speak" the whole call (a stuck animation): no name fits one voice better than the other
    timeline = [(0.0, 80.0, frozenset({"Jo Park", "Sam Lee"}))]
    assert sp.decide(sp.active_evidence(spans, timeline)[0]) == {}
    # the tile of somebody who barely spoke
    assert sp.active_evidence(spans, [(0.0, 3.0, frozenset({"Jo Park"}))])[0] == {}
    assert sp.active_evidence(spans, []) == ({}, 0.0)


def test_the_timeline_file_round_trips(tmp_path):
    folder = tmp_path
    active._append(folder, [{"t": 1.0, "names": ["Jo"]}, {"t": 4.0, "names": []}, {"t": 6.0, "names": ["Sam", "Jo"]},
                            {"t": 9.0, "names": [], "end": True}])
    assert active.read(folder) == [(1.0, 4.0, frozenset({"Jo"})), (6.0, 9.0, frozenset({"Sam", "Jo"}))]
    assert active.read(tmp_path / "nothing") == []
    assert active.wanted({"app": "com.google.Chrome:meet.google.com"}) and not active.wanted({"app": "us.zoom.xos"})


def test_the_sampler_writes_what_the_page_noted_and_stops_cleanly(tmp_path):
    class FakeTab:
        session = "s"

        def __init__(self):
            self.calls = []
            self.queue = [json.dumps([[1_000_500, ["Jo"]], [1_003_500, []]])]

        def call(self, method, params=None, timeout=15):
            self.calls.append(params["expression"])
            if params["expression"] == active.DRAIN:
                return {"result": {"value": self.queue.pop(0) if self.queue else json.dumps([])}}
            return {"result": {"value": 1}}

    class FakeBrowser:
        def call(self, method, params=None):
            return {}
    tab = FakeTab()
    sampler = active.Sampler(tmp_path, started=1000.0, attach=lambda *_: (FakeBrowser(), tab))
    sampler._connect()
    assert sampler.poll() is True
    sampler.stop(0)
    sampler._finish()
    assert tab.calls[0] == active.SCRIPT and tab.calls[-1] == active.REMOVE
    assert active.read(tmp_path)[0][:3] == (0.5, 3.5, frozenset({"Jo"}))


def test_no_chrome_connection_means_no_timeline_and_no_prompt(tmp_path, monkeypatch):
    from mint.tools import cdp
    monkeypatch.setattr(cdp, "needs_allow", lambda: True)
    monkeypatch.setattr(cdp, "get", lambda kind: pytest.fail("must not connect to Chrome without consent"))
    assert active._attach() is None


# --- 4. echo: the call heard again by the microphone -------------------------------------------------------------

def test_a_long_mic_line_that_opens_with_the_calls_words_is_cut_not_kept_or_dropped():
    you = [row(0, 10, "we shipped the banner on friday and moved it to qa so the sanity can start now I will review "
                      "it tonight")]
    others = [row(0.2, 9, "we shipped the banner on friday and moved it to qa so the sanity can start", "Speaker 1")]
    kept = sp.drop_echo(you, others)
    assert len(kept) == 1 and kept[0]["text"] == "now I will review it tonight"
    assert kept[0]["s"] > 0


def test_the_same_words_much_later_in_the_call_are_not_echo_and_overlap_decides_not_the_start():
    you = [row(0, 12, "can you hear the thing about the migration plan from yesterday")]
    far = [row(100, 106, "can you hear the thing about the migration plan from yesterday", "Speaker 1")]
    assert sp.drop_echo(you, far) == you
    near_but_starts_apart = [row(8, 14, "can you hear the thing about the migration plan from yesterday", "Speaker 1")]
    assert sp.drop_echo(you, near_but_starts_apart) == []      # starting 8 s apart, but sharing 4 s of time: echo
    inside = [row(3, 12, "can you hear the thing about the migration plan from yesterday", "Speaker 1")]
    assert sp.drop_echo(you, inside) == []                # overlapping in time, nearly the same words: the echo


def test_the_muffled_copy_of_the_call_on_the_microphone_is_dropped_even_when_mis_heard():
    """The microphone hears the speakers muffled: the same words, a few of them wrong."""
    others = [row(60, 70, "This is the button stop now. I think I also address this issue and the feature video.",
                  "Speaker 2")]
    you = [row(62, 68, "Button is stabna, issues, address the feature video also")]
    assert sp.drop_echo(you, others) == []
    # ... but a different sentence about the same thing, said by the user, stays
    mine = [row(62, 68, "Which ticket moves to review before the demo tomorrow")]
    assert sp.drop_echo(mine, others) == mine


def test_the_users_own_words_during_the_calls_talk_stay():
    you = [row(5, 8, "I will take the deployment ticket")]
    others = [row(4, 10, "who can look at the failing deployment pipeline this week", "Speaker 2")]
    assert sp.drop_echo(you, others) == you
    assert sp.drop_echo([row(0, 2, "[0:00-0:02 could not be transcribed]")], others)[0]["text"].startswith("[")


# --- the whole thing: voices, names, labels --------------------------------------------------------------------------

def _call():
    """Three people on the call track over 3 minutes; Gemini-style labels that restart every 60 s and are wrong in
    one clip; the first person is addressed by name three times and answers."""
    rows, k = [], 0
    people = {"Jo": 0, "Sam": 1, "Riley": 2}
    script = [("Jo", "Sam, can you send the report today?"), ("Sam", "Yes, I will send it."),
              ("Riley", "I can review it after lunch."), ("Jo", "Thanks, that works for me.")]
    for clip in range(3):
        for j, (who, text) in enumerate(script):
            start = clip * 60 + j * 14
            # in clip 1 the labels are swapped: "Speaker 1" is Sam there
            label = {"Jo": "Speaker 1", "Sam": "Speaker 2", "Riley": "Speaker 3"}[who]
            if clip == 1:
                label = {"Jo": "Speaker 2", "Sam": "Speaker 1", "Riley": "Speaker 3"}[who]
            rows.append(row(start, start + 6 + 0.5 * (k % 3), text, who=label, piece=clip))
            rows[-1]["_person"] = people[who]
            k += 1
    return rows


def test_attribution_keeps_each_person_one_voice_across_clips_and_names_only_the_proven_one():
    others = _call()
    prints = {id(r): vec(r["_person"], 0.03, i) for i, r in enumerate(others)}
    you = [row(100, 103, "Sounds good to me.")]
    voices = sp.attribute(you, others, embed=lambda r: prints[id(r)], attendees=["Sam Lee", "Jo Park"], hard=True)
    by_person = {}
    for r in others:
        by_person.setdefault(r["_person"], set()).add(r["voice"])
    assert all(len(v) == 1 for v in by_person.values())                  # one voice per person, in every clip
    assert len({next(iter(v)) for v in by_person.values()}) == 3
    sam_voice = next(iter(by_person[1]))
    entry = next(v for v in voices if v["number"] == sam_voice)
    assert entry["name"] == "Sam Lee" and entry["confidence"] >= sp.CONFIDENT
    # the asker (Jo) and the third person are NOT named: nothing proves it
    others_named = [v["name"] for v in voices if v["number"] != sam_voice]
    assert others_named == [None, None]
    assert {r["speaker"] for r in others if r["_person"] == 1} == {"Sam Lee"}
    assert {r["speaker"] for r in others if r["_person"] == 0} <= {"Others (1)", "Others (2)", "Others (3)"}


def test_without_any_embedding_every_row_is_plainly_others_never_a_guess():
    others = [row(0, 5, "Sam, can you send it?"), row(6, 9, "Yes.")]
    voices = sp.attribute([], others, embed=None, attendees=["Sam Lee"])
    assert voices == [] and [r["speaker"] for r in others] == ["Others", "Others"]


def test_the_user_is_never_a_voice_of_the_call():
    others = [row(0, 8, "Alex, how are you?", voice=None)]
    prints = {0: vec(0)}
    sp.attribute([], others, embed=lambda r: prints[0], me="Alex Doe")
    ev = sp.talk_evidence([_turn(1, 0, "Alex, are you there?"), _turn(2, 4, "Yes I am here.")], me="Alex Doe")
    assert ev == {}


# --- 5. corrections ---------------------------------------------------------------------------------------------------

def _meeting(tmp_path):
    folder = tmp_path / "2026-12-10 10.00 Sync"
    folder.mkdir()
    (folder / "transcript.md").write_text(
        "# Sync\n\n[0:05] **Others (1):** Hello all.\n\n[0:20] **Others (2):** I'll send the deck on Friday.\n\n"
        "[0:40] **You:** Great.\n\n[1:00] **Others (2):** And the numbers too.\n")
    (folder / "notes.md").write_text("# Sync\n\n## Action items\n- [ ] **Someone** - send the deck (Others (2) offered)\n")
    sp.save(folder, [{"number": 1, "label": "Others (1)", "name": None, "confidence": 0.0, "how": "", "seconds": 40.0,
                      "first": 5.0},
                     {"number": 2, "label": "Others (2)", "name": None, "confidence": 0.0, "how": "", "seconds": 30.0,
                      "first": 20.0}])
    items.add(folder, {"text": "Send the deck", "owner": None, "voice": "Others (2)"})
    items.add(folder, {"text": "Book the room", "owner": None, "voice": "Others (1)"})
    return folder


def test_naming_a_voice_once_renames_its_lines_notes_and_tasks(tmp_path):
    folder = _meeting(tmp_path)
    done = sp.rename_voice(folder, "Speaker 2", "Sam")
    assert done["ok"] and done["lines"] == 2 and done["tasks"] == 1
    text = (folder / "transcript.md").read_text()
    assert "**Sam:** I'll send the deck" in text and "**Sam:** And the numbers" in text and "**Others (1):**" in text
    assert "Others (2)" not in (folder / "notes.md").read_text()
    data = {i["id"]: i for i in items.load(folder)["items"]}
    assert data["i1"]["owner"] == "Sam" and data["i2"]["owner"] is None
    voices = {v["label"]: v for v in sp.load(folder)["voices"]}
    assert voices["Others (2)"]["name"] == "Sam" and voices["Others (2)"]["confidence"] == 1.0
    assert [v["label"] for v in sp.unnamed(folder)] == ["Others (1)"]
    assert sp.unnamed(folder)[0]["sample"] == "Hello all."


def test_a_wrong_name_can_be_corrected_and_two_numbers_for_one_person_can_be_joined(tmp_path):
    folder = _meeting(tmp_path)
    sp.rename_voice(folder, "Others (2)", "Sam")
    again = sp.rename_voice(folder, "Sam", "Samir")
    assert again["ok"] and "**Samir:** And the numbers" in (folder / "transcript.md").read_text()
    assert {i["id"]: i["owner"] for i in items.load(folder)["items"]}["i1"] == "Samir"
    joined = sp.rename_voice(folder, "Others (1)", "Samir")
    assert joined["ok"] and "Others (1)" not in (folder / "transcript.md").read_text()


def test_a_correction_needs_a_real_name_and_a_voice_that_exists(tmp_path):
    folder = _meeting(tmp_path)
    assert not sp.rename_voice(folder, "Others (2)", "Others (1)")["ok"]
    assert not sp.rename_voice(folder, "Others (2)", "  ")["ok"]
    assert not sp.rename_voice(folder, "Speaker 9", "Sam")["ok"]


def test_tasks_of_an_unnamed_voice_are_marked_with_it_and_nobody_else_is_blamed():
    turns = [{"t": 20, "who": "Others", "voice": "Others (2)", "text": "I'll send the deck on Friday."},
             {"t": 40, "who": "You", "voice": "", "text": "Great."}]
    claims: dict = {}
    who, _line = items.infer_owner(21, turns, items.People(), "Send the deck on Friday", claims)
    assert who is None and claims == {"Others (2)": "Others: I'll send the deck on Friday."}
    assert items._clean({"text": "x", "voice": "Others (2)"})["voice"] == "Others (2)"
    assert items._clean({"text": "x", "voice": "Others (2)", "owner": "Sam"})["voice"] is None
    assert items.read_turns.__doc__


def test_numbered_voices_stay_someone_and_a_proven_name_becomes_the_owner(tmp_path):
    folder = _meeting(tmp_path)
    turns = items.read_turns(folder)
    assert [t["voice"] for t in turns] == ["Others (1)", "Others (2)", "", "Others (2)"]
    people = items.People(speakers=["Sam"])
    assert people.owner("Others (2)") is None and people.owner("Sam") == "Sam"


def test_the_review_panel_names_a_voice_once_for_every_line_and_task(tmp_path):
    from mint.ui import meeting_review_window as win
    folder = _meeting(tmp_path)
    model = win.ReviewModel(folder)
    assert [v["label"] for v in model.unnamed_voices()] == ["Others (1)", "Others (2)"]
    ok, message = model.name_voice("Others (2)", "Sam")
    assert ok and "Sam" in message and message == model.notice
    assert [v["label"] for v in model.unnamed_voices()] == ["Others (1)"]
    assert {r["id"]: r["owner"] for r in model.rows()}["i1"] == "Sam"
    assert not model.name_voice("Others (1)", "Speaker 3")[0]


def test_the_on_mac_transcriber_cuts_a_stretch_where_the_voice_changes(monkeypatch, tmp_path):
    """One stretch of speech, two voices in it (a question, then the reply): two rows, each with one voice."""
    import wave

    from mint.core import prefs
    from mint.tools import meetings
    from mint.voice import local_speech
    rate = 16000
    t = np.arange(rate * 8) / rate
    with wave.open(str(tmp_path / "others.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.concatenate([np.zeros(rate * 2, np.int16), (np.sin(2 * np.pi * 200 * t) * 6000).astype(np.int16), np.zeros(rate * 2, np.int16)]).tobytes())
    monkeypatch.setattr(local_speech, "ready", lambda model_id=None: True)
    monkeypatch.setattr(local_speech, "diarize", lambda pcm: [(2.0, 7.0, 0), (7.0, 10.0, 1)])
    said = iter(["Did you check it?", "Yes, I checked."])
    monkeypatch.setattr(local_speech, "transcribe",
                        lambda pcm, **k: {"text": next(said), "language": "en", "model": "m", "seconds": 0.0})
    monkeypatch.setattr(prefs, "get", lambda key: {"speech_fillers": True}.get(key))
    rows = meetings._transcribe_track_local(tmp_path / "others.wav", diarized=True)
    assert [(r["who"], r["text"]) for r in rows] == [("Speaker 1", "Did you check it?"),
                                                     ("Speaker 2", "Yes, I checked.")]
    assert rows[0]["e"] <= rows[1]["s"] + 0.01 and rows[1]["label"] == 1


def test_the_transcript_says_a_numbered_voice_is_one_person_for_the_whole_call():
    from mint.tools import meetings
    md = meetings.transcript_markdown([{"s": 1.0, "speaker": "Others (2)", "text": "hi"}],
                                      {"title": "T", "seconds": 60})
    assert "same person all through the call" in md and "per 2-minute piece" not in md


# --- audit round: tab choice, page script, names, echo, rename, failures ---------------------------------------------

def _pages(*specs):
    return [{"targetId": f"t{i}", "type": "page", "url": url, "title": title} for i, (url, title) in enumerate(specs)]


def test_the_sampler_reads_the_tab_of_this_call_and_none_when_it_cannot_tell():
    a = "https://meet.google.com/abc-defg-hij"
    b = "https://meet.google.com/klm-nopq-rst"
    pages = _pages((a, "Meet - abc-defg-hij"), (b, "Meet - klm-nopq-rst"))
    assert active.pick_page(pages, hint_title="Meet - klm-nopq-rst")["targetId"] == "t1"
    assert active.pick_page(pages, hint_url=a + "?authuser=1")["targetId"] == "t0"
    assert active.pick_page(pages) is None                                  # two calls open, nothing says which
    assert active.pick_page(pages, hint_title="Something else") is None
    assert active.pick_page(pages[:1])["targetId"] == "t0"                  # only one Meet tab: that one
    assert active.pick_page(_pages(("https://example.com", "x"))) is None


def test_the_sampler_drops_a_tab_that_is_no_longer_the_call(tmp_path):
    a = "https://meet.google.com/abc-defg-hij"
    b = "https://meet.google.com/klm-nopq-rst"
    state = {"pages": _pages((a, "Meet - abc-defg-hij"))}

    class T:
        session = "s"

        def call(self, method, params=None, timeout=15):
            return {"result": {"value": json.dumps([])}}

    class B:
        def call(self, method, params=None):
            return {"targetInfos": state["pages"]}
    sampler = active.Sampler(tmp_path, started=0.0, hint_title="Meet - abc-defg-hij", attach=lambda *_: (B(), T()))
    sampler._connect()
    sampler.target = "t0"
    assert sampler.still_the_call() is True
    state["pages"] = _pages((b, "Meet - klm-nopq-rst"), (a, "Meet - abc-defg-hij"))
    assert sampler.still_the_call() is False                                # t0 is now the other call
    state["pages"] = []
    assert sampler.still_the_call() is False                                # the call ended


def test_the_page_script_stops_itself_when_mint_is_gone_and_reads_the_visible_name():
    assert "__mintSpkDrain" in active.SCRIPT and "30000" in active.SCRIPT and "clearInterval" in active.SCRIPT
    assert "__mintSpkDrain" in active.DRAIN


def test_state_words_in_a_tile_name_are_not_part_of_the_name(tmp_path):
    for raw in ("Jo Park (muted)", "Jo Park, muted", "Jo Park - Presenting", "Jo Park is muted", "Jo Park (Host)",
                "Jo Park, pinned"):
        assert active.clean_name(raw) == "Jo Park", raw
    assert active.clean_name("Mute Mia") == "Mute Mia"
    active._append(tmp_path, [{"t": 1.0, "names": ["Jo Park (muted)"]}, {"t": 3.0, "names": [], "end": True}])
    assert active.read(tmp_path) == [(1.0, 3.0, frozenset({"Jo Park"}))]


def test_a_rename_that_cannot_finish_changes_no_file(tmp_path, monkeypatch):
    folder = _meeting(tmp_path)
    before = {n: (folder / n).read_text() for n in ("transcript.md", "notes.md", "speakers.json")}
    real = sp.re.sub

    def boom(*a, **k):
        raise sp.re.error("bad")
    monkeypatch.setattr(sp.re, "sub", boom)
    with pytest.raises(sp.re.error):
        sp.rename_voice(folder, "Others (2)", "Sam")
    monkeypatch.setattr(sp.re, "sub", real)
    assert {n: (folder / n).read_text() for n in before} == before


def test_it_is_sam_said_by_anyone_or_late_in_the_call_does_not_name_a_voice():
    attendees = ["Sam Lee"]
    turns = [_turn(2, 0, "It's Sam."), _turn(1, 5, "Okay.")]
    assert sp.talk_evidence(turns, attendees=attendees) == {}
    turns = [_turn(2, 0, "Hello."), _turn(2, 20, "Right."), _turn(2, 40, "Sure."), _turn(2, 60, "Fine."),
             _turn(2, 90, "By the way this is Sam, the one from finance.")]
    assert sp.talk_evidence(turns, attendees=attendees) == {}
    turns = [_turn(2, 0, "Hi all, this is Sam from finance.")]
    assert sp.decide(sp.talk_evidence(turns, attendees=attendees))[2]["name"] == "sam"


def test_a_task_an_unnamed_voice_took_back_is_not_theirs():
    turns = [{"t": 20, "who": "Others", "voice": "Others (2)", "text": "I'll send the deck on Friday."},
             {"t": 25, "who": "Others", "voice": "Others (2)", "text": "Actually, never mind, I can't do it."}]
    claims: dict = {}
    items.infer_owner(21, turns, items.People(), "Send the deck on Friday", claims)
    assert claims == {}




# --- second audit round: one alignment rule for the echo, the tab hint, the notes, a stale file ---------------------

def test_one_alignment_rule_cuts_the_calls_words_wherever_they_are_and_keeps_the_users():
    # a call row's words at the front of a mixed row: the user's words after them stay
    you = [row(0, 14, "thanks everyone for joining today then I will share the plan")]
    call = [row(0, 5, "thanks everyone for joining today", "Speaker 1")]
    assert [r["text"] for r in sp.drop_echo(you, call)] == ["then I will share the plan"]
    # a seven-word bleed prefix is under half of a long row and still goes
    you = [row(0, 12, "we are going to ship the new build on friday and then I will write the release notes tonight")]
    call = [row(0, 6, "we are going to ship the new build", "Speaker 1")]
    assert sp.drop_echo(you, call)[0]["text"] == "on friday and then I will write the release notes tonight"
    # a run in the middle: what is left on both sides is kept as separate rows when it is not contiguous
    you = [row(0, 12, "quarterly numbers look strong review the budget plan carefully before friday")]
    call = [row(0, 12, "so please review the budget plan today", "Speaker 1")]
    out = sp.drop_echo(you, call)
    assert [r["text"] for r in out] == ["quarterly numbers look strong", "carefully before friday"]
    assert out[0]["s"] < out[1]["s"]


def test_short_pieces_of_the_calls_sound_go_and_the_same_words_elsewhere_stay():
    call = [row(28, 36, "that was a lot better than expected for everyone and it dropped again", "Speaker 1")]
    for text, start in (("than expected", 30), ("dropped again", 34.5)):      # the moment the call row said them
        assert sp.drop_echo([row(start, start + 2, text)], call) == []
    # "thank you" said by the user while the call says something else, or not in one piece, or before the call row
    assert sp.drop_echo([row(30, 32, "than a lot")], call) != []
    assert sp.drop_echo([row(60, 62, "than expected")], call) != []                     # not at the same time
    assert sp.drop_echo([row(30, 32, "expected than")], call) != []                     # not contiguous in the call row
    assert sp.drop_echo([row(30, 32, "better everyone")], call) != []


def test_the_users_stock_phrase_stays_unless_the_call_said_it_first():
    you = [row(10, 16, "I think we need to ship it on friday after the review")]
    later = [row(12.5, 16, "I think we need to talk about the budget", "Speaker 1")]
    assert sp.drop_echo(you, later) == you                 # the call's row began 2.5 s after: not echo of it
    first = [row(9.0, 14, "I think we need to talk about the budget", "Speaker 1")]
    assert sp.drop_echo(you, first)[0]["text"] == "ship it on friday after the review"
    four = [row(10.5, 14, "we need to ship it", "Speaker 1")]
    assert sp.drop_echo([row(10, 16, "we need to ship it somewhere else entirely today")], four)[0]["text"] \
        == "somewhere else entirely today"                 # (starts within a second of the user's row)
    assert sp.drop_echo([row(10, 16, "we need to ship something else entirely today")],
                        [row(12.0, 16, "we need to ship it", "Speaker 1")])[0]["text"].startswith("we need to")


def test_a_row_with_too_little_of_its_own_left_goes_and_a_fuzzy_copy_needs_six_words():
    you = [row(0, 8, "thanks everyone for joining today ok")]
    call = [row(0, 5, "thanks everyone for joining today", "Speaker 1")]
    assert sp.drop_echo(you, call) == []                                          # one content word is not a line
    you = [row(0, 6, "Button stabna issues address feature")]                      # 5 words: never a fuzzy copy
    call = [row(0, 6, "This is the button stop now I also address this issue and the feature video", "Speaker 1")]
    assert sp.drop_echo(you, call) == you


def test_the_tab_hint_is_only_given_when_it_is_certain():
    a, b = "https://meet.google.com/abc-defg-hij", "https://meet.google.com/klm-nopq-rst"
    assert active.hint_for([(a, "Meet - abc-defg-hij")], []) == (a, "Meet - abc-defg-hij")
    assert active.hint_for([(a, "A"), (b, "B")], []) == ("", "")                    # two calls, nothing known
    assert active.hint_for([(a, "A"), (b, "B")], [b + "?x=1"]) == (b, "B")          # the recording's own code
    assert active.hint_for([(a, "A"), (b, "B")], ["https://meet.google.com/zzz-zzzz-zzz"]) == ("", "")
    assert active.hint_for([("https://example.com/x", "X")], []) == ("", "")


def test_a_correction_changes_speaker_prefixes_and_labels_in_the_notes_not_free_text(tmp_path):
    folder = _meeting(tmp_path)
    sp.rename_voice(folder, "Others (2)", "Samir")
    (folder / "notes.md").write_text(
        "# Sync\n\nSamir will send the deck. Samira agreed. Others (1) objected.\n- **Samir:** hello\nSamir: hi\n")
    done = sp.rename_voice(folder, "Samir", "Sam\\1 Lee")
    assert done["ok"]
    notes = (folder / "notes.md").read_text()
    assert "Samir will send the deck. Samira agreed." in notes                       # free text is left alone
    assert "- **Sam\\1 Lee:** hello" in notes and "\nSam\\1 Lee: hi" in notes
    assert "**Sam\\1 Lee:**" in (folder / "transcript.md").read_text()


def test_a_correction_writes_the_transcript_and_the_notes_together_or_not_at_all(tmp_path, monkeypatch):
    folder = _meeting(tmp_path)
    before = {n: (folder / n).read_text() for n in ("transcript.md", "notes.md")}
    real = sp.Path.replace
    calls = []

    def flaky(self, target):
        calls.append(str(target))
        if str(target).endswith("notes.md"):
            raise OSError("disk")
        return real(self, target)
    monkeypatch.setattr(sp.Path, "replace", flaky)
    with pytest.raises(OSError):
        sp.rename_voice(folder, "Others (2)", "Sam")
    monkeypatch.setattr(sp.Path, "replace", real)
    assert {n: (folder / n).read_text() for n in before} == before
    assert not list(folder.glob("*.tmp"))


def test_a_failed_attribution_writes_no_speakers_file_and_removes_an_old_one(tmp_path, monkeypatch):
    from mint.tools import meetings
    assert sp.load(tmp_path) == {}
    sp.save(tmp_path, [])
    assert sp.load(tmp_path) == {}                                          # no voices: not "stable", not truthy
    sp.save(tmp_path, [{"number": 1, "label": "Others (1)", "name": None, "seconds": 30.0}])
    assert sp.load(tmp_path)
    monkeypatch.setattr(sp, "run", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no model")))
    report = {}
    assert meetings._attribute_call(tmp_path, [], [{"s": 0.0, "text": "hi"}], None, {}, report) is None
    assert report["voices"] is None and sp.load(tmp_path) == {} and not sp.path(tmp_path).exists()


# --- third audit round: a shared run is echo only when it happened at about the same time -------------------------

def test_the_same_words_at_another_moment_of_the_call_row_are_not_echo():
    # "sounds good" said by the user at 14-16 s; the call row (8-20 s) said it near its start (~10 s)
    call = [row(8, 20, "ok so sounds good to everyone here and now we move on to the next item please", "Speaker 1")]
    assert sp.drop_echo([row(14, 16, "sounds good")], call) != []
    # a closing "thank you" at 18 s against the call's opening "thank you" at ~0 s
    call = [row(0, 20, "thank you everyone for coming today we have a lot to cover in this meeting", "Speaker 1")]
    assert sp.drop_echo([row(17, 19, "thank you")], call) != []
    # the stock phrase in the middle of a long mic row (~27 s) against the call's phrase at ~15 s
    mine = [row(10, 30, "so about the migration plan that we talked about last week and yesterday I think we need to "
                        "finish it before friday")]
    call = [row(12, 20, "so I think we need to talk about the budget", "Speaker 1")]
    assert sp.drop_echo(mine, call) == mine
    # ... and the same words at the same moment are still the call's
    call = [row(8, 20, "ok so sounds good to everyone here and now we move on", "Speaker 1")]
    assert sp.drop_echo([row(9, 11, "sounds good")], call) == []


def test_short_user_lines_are_not_dropped_for_sharing_words_with_the_call():
    for text in ("thank you", "sounds good", "ship Friday", "works for me"):
        call = [row(8, 20, f"so we need to wrap this up and the last thing is {text}", "Speaker 1")]
        assert sp.drop_echo([row(9, 11, text)], call) != [], text            # the call said it at the other end
    assert sp.drop_echo([row(10, 12, "thank you")], [row(40, 43, "thank you", "Speaker 1")]) != []


def test_a_lone_tab_that_is_not_the_recordings_call_gets_no_hint():
    a = "https://meet.google.com/abc-defg-hij"
    assert active.hint_for([(a, "A")], ["https://meet.google.com/zzz-zzzz-zzz"]) == ("", "")
    assert active.hint_for([(a, "A")], [a]) == (a, "A")
    assert active.hint_for([(a, "A")], [""]) == (a, "A")


def test_a_short_echo_of_a_long_call_turn_is_still_echo():
    from mint.tools import meeting_speakers as ms
    words = "we should review the budget and then look at hiring plans for next quarter with the whole team before friday ends".split()
    call = [{"s": 0.0, "e": 30.0, "text": " ".join(words[:20]), "who": "Others (1)"}]
    start = [{"s": 0.3, "e": 2.5, "text": "we should review the budget", "who": "You"}]
    middle = [{"s": 14.3, "e": 16.5, "text": " ".join(words[8:13]), "who": "You"}]
    assert ms.drop_echo(start, [dict(r) for r in call]) == []
    assert ms.drop_echo(middle, [dict(r) for r in call]) == []


def test_the_same_words_much_later_in_a_long_turn_stay_the_users():
    from mint.tools import meeting_speakers as ms
    call = [{"s": 0.0, "e": 20.0, "text": "thank you all for coming today and then more words follow here for a while", "who": "Others (1)"}]
    mine = [{"s": 18.0, "e": 20.0, "text": "thank you", "who": "You"}]
    assert [r["text"] for r in ms.drop_echo(mine, call)] == ["thank you"]
