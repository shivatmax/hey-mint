# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Who is who in the action items: the user is "You", invited people get their full name, an invented name is
dropped, speaker turns say who took a task. Realistic transcripts; the model is mocked."""
import json
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's modules import macOS frameworks")

from mint.core import llm  # noqa: E402
from mint.tools import meeting_items as items_store  # noqa: E402
from mint.tools import meetings  # noqa: E402

NOTES = """# Launch sync
**Date:** Monday 7 December 2026, 10:00 · **Length:** 30 min

## Action items
- [ ] **Unassigned** - Send the deck to the board [12:34]
- [ ] **Unassigned** - Book the offsite venue [14:00]
- [ ] **Unassigned** - Share the churn numbers [15:20]
- [ ] **Unassigned** - Fix the billing bug [16:10]
- [ ] **Unassigned** - Look at pricing
"""

TRANSCRIPT = """# Launch sync

[12:20] **Sam Rivera:** The board wants the deck before the weekend.
[12:34] **You:** I'll send the deck to the board by Friday.
[13:50] **You:** Alex, can you book the offsite venue?
[14:00] **Alex Chen:** Sure, will do.
[15:10] **Others:** Can you share the churn numbers with us?
[15:20] **You:** Yes, will do.
[16:05] **Others (2):** I'll fix the billing bug this week.
"""


@pytest.fixture
def folder(tmp_path, monkeypatch):
    f = tmp_path / "Meetings" / "2026-12-07 10.00 Launch sync"
    f.mkdir(parents=True)
    (f / "notes.md").write_text(NOTES)
    (f / "transcript.md").write_text(TRANSCRIPT)
    event = {"attendees": [{"name": "Jordan Lee", "self": True}, {"name": "Sam Rivera"}, {"name": "Alex Chen"},
                           {"name": "Sam Okafor"}]}
    (f / "meta.json").write_text(json.dumps({"title": "Launch sync", "started": "2026-12-07T10:00:00",
                                             "status": "done", "event": event}))
    monkeypatch.setattr(meetings, "meetings_root", lambda: tmp_path / "Meetings")
    monkeypatch.setattr(items_store, "connected_targets", lambda: [])
    monkeypatch.setattr(items_store, "user_name", lambda: "Jordan")
    monkeypatch.setattr(llm, "think", lambda *a, **k: None)
    return f


def by_text(folder):
    return {i["text"]: i for i in items_store.extract(folder)}


def test_speaker_turns_name_the_owner_without_a_model(folder):
    got = by_text(folder)
    assert got["Send the deck to the board"]["owner"] == "You"                   # "I'll send ..." said by You
    assert got["Book the offsite venue"]["owner"] == "Alex Chen"                  # "Alex, can you ..." -> invited
    assert got["Share the churn numbers"]["owner"] is None                        # "Can you" in a group call: unclear
    assert got["Fix the billing bug"]["owner"] is None                            # an unnamed voice: never a name
    assert got["Look at pricing"]["owner"] is None


def test_each_item_gets_a_line_of_what_was_said(folder):
    got = by_text(folder)
    assert got["Send the deck to the board"]["quote"].startswith("You: I'll send the deck")
    assert "Alex" in got["Book the offsite venue"]["quote"]


def test_model_owners_are_checked_against_the_meeting(folder, monkeypatch):
    def rows(**k):
        return {"items": [
            {"text": "Send the deck to the board", "owner": "Jordan", "due": "2026-12-11", "target": "reminders"},
            {"text": "Book the offsite venue", "owner": "Alex", "due": None, "target": "note"},
            {"text": "Share the churn numbers", "owner": "Taylor", "due": None, "target": "note"},   # invented
            {"text": "Fix the billing bug", "owner": "Others (2)", "due": None, "target": "note"},
            {"text": "Look at pricing", "owner": "Sam", "due": None, "target": "note"}]}      # two Sams invited
    monkeypatch.setattr(llm, "think", lambda *a, **k: rows())
    got = by_text(folder)
    assert got["Send the deck to the board"]["owner"] == "You"        # the user's own first name
    assert got["Book the offsite venue"]["owner"] == "Alex Chen"       # first name -> the invited person
    assert got["Share the churn numbers"]["owner"] is None             # an invented name: nobody
    assert got["Fix the billing bug"]["owner"] is None
    assert got["Look at pricing"]["owner"] is None                    # ambiguous first name: no guess


def test_the_prompt_says_who_is_who(folder, monkeypatch):
    seen = []
    monkeypatch.setattr(llm, "think", lambda prompt, *a, **k: seen.append(prompt))
    items_store.extract(folder)
    assert seen and "The user is Jordan" in seen[0] and "Sam Rivera" in seen[0] and "Alex Chen" in seen[0]


def test_people_owner_rules():
    p = items_store.People("Jordan Lee", ["Sam Rivera", "Alex Chen"], ["You", "Others", "Casey Ng"],
                           "Casey Ng said hi")
    assert p.owner("me") == "You" and p.owner("Jordan Lee") == "You" and p.owner("jordan") == "You"
    assert p.owner("sam") == "Sam Rivera" and p.owner("Casey") == "Casey Ng"
    assert p.owner("Unassigned") is None and p.owner("Someone") is None and p.owner("Others") is None
    assert p.owner("Morgan") is None                                  # not in the meeting


def test_notes_writer_prompt_names_people(folder, monkeypatch):
    seen = []
    monkeypatch.setattr(llm, "think", lambda prompt, *a, **k: seen.append(prompt) or ("# T\n", "m"))
    meta = json.loads((folder / "meta.json").read_text())
    meetings.write_notes(folder, "[0:01] **You:** hi", meta)
    assert "The user is Jordan" in seen[0] and "Sam Rivera" in seen[0]


# --- audit round: wrong names must never appear ----------------------------------------------------------------

def _turns(*pairs):
    return [{"t": t, "who": who, "text": text} for t, who, text in pairs]


def test_opener_words_are_not_addressees():
    p = items_store.People("Jordan Lee", ["Sam Rivera"], ["You", "Others"], "okay sure thanks so also")
    for opener in ("Okay", "Sure", "Thanks", "So", "Also"):
        turns = _turns((100, "Others", f"{opener}, can you send the deck?"))
        assert items_store.infer_owner(102, turns, p, "Send the deck")[0] is None, opener


def test_ordinary_transcript_words_are_not_people():
    p = items_store.People("Jordan Lee", ["Sam Rivera"], ["You", "Others"],
                           "the marketing team will ship by friday on monday")
    assert p.owner("Marketing") is None and p.owner("Friday") is None and p.owner("Monday") is None
    assert p.owner("Sam") == "Sam Rivera"


def test_a_speaker_label_may_be_an_owner_without_an_invite():
    p = items_store.People("Jordan Lee", [], ["You", "Casey Ng"], "casey ng spoke")
    assert p.owner("Casey") == "Casey Ng"


def test_a_first_name_shared_by_you_and_an_invitee_is_nobody():
    p = items_store.People("Sam Lee", ["Sam Chen"], ["You"], "sam")
    assert p.owner("Sam") is None                         # could be either: never guess
    assert p.owner("Sam Chen") == "Sam Chen" and p.owner("Sam Lee") == "You" and p.owner("me") == "You"
    assert items_store.infer_owner(
        102, _turns((100, "Others", "Sam, can you send the deck?")), p, "Send the deck")[0] is None


def test_a_later_item_is_not_credited_to_an_earlier_commitment():
    p = items_store.People("Jordan Lee", ["Sam Rivera"], ["You", "Others"], "")
    turns = _turns((100, "You", "I'll send the deck to the board."), (130, "Others", "Anyone for the billing bug?"),
                   (150, "Others", "We should look at pricing."))
    assert items_store.infer_owner(100, turns, p, "Send the deck to the board")[0] == "You"
    assert items_store.infer_owner(150, turns, p, "Look at pricing")[0] is None          # no word in common
    assert items_store.infer_owner(150, turns, p, "Fix the billing bug")[0] is None      # not the closest commit


# --- audit round 3 ------------------------------------------------------------------------------------------------

def test_user_first_name_only_shared_with_an_invitee_is_nobody():
    p = items_store.People("Sam", ["Sam Rivera"], ["You"], "")
    assert p.owner("Sam") is None
    assert p.owner("Sam Rivera") == "Sam Rivera" and p.owner("me") == "You"
    turns = _turns((100, "Others", "Sam, can you send the deck?"))
    assert items_store.infer_owner(102, turns, p, "Send the deck")[0] is None


@pytest.mark.parametrize("said", [
    "I can't send the deck, sorry.", "I will not send the deck.", "Let me know about the deck.",
    "I'll be out Friday, the deck is Sam's.", "I'll ask Sam to send the deck."])
def test_refusals_and_unrelated_phrases_do_not_credit_the_speaker(said):
    p = items_store.People("Jordan Lee", ["Sam Rivera"], ["You", "Casey Ng"], "")
    owner, _line = items_store.infer_owner(100, _turns((100, "Casey Ng", said)), p, "Send the deck")
    assert owner is None                                               # delegation is not simple: nobody


def test_a_delegation_to_an_unknown_person_is_nobody():
    p = items_store.People("Jordan Lee", ["Sam Rivera"], ["You", "Casey Ng"], "")
    turns = _turns((100, "Casey Ng", "I'll ask Morgan to send the deck."))
    assert items_store.infer_owner(100, turns, p, "Send the deck")[0] is None


def test_a_hedged_or_unrelated_answer_is_not_a_yes():
    p = items_store.People("Jordan Lee", ["Sam Rivera"], ["You", "Others"], "")
    turns = _turns((100, "Others", "Can you send the deck?"), (104, "You", "Yeah, I don't think I can, I'm out."))
    assert items_store.infer_owner(104, turns, p, "Send the deck")[0] is None
    turns = _turns((100, "Others", "Can you see the deck okay?"), (104, "You", "Yes I see it."))
    assert items_store.infer_owner(104, turns, p, "Send the deck")[0] is None
    turns = _turns((100, "Others", "Can you send the deck?"), (104, "You", "Yes, will do."))
    assert items_store.infer_owner(104, turns, p, "Send the deck")[0] == "You"


@pytest.mark.parametrize("head", ["Reminder", "Note", "Priority", "Update", "Action", "Follow-up", "Deadline",
                                  "Next Steps", "Marketing Team", "Q4 Planning", "Budget", "Todo", "Decision",
                                  "Blocker", "Owner", "Both", "Anyone", "Everyone Else", "Review", "Send", "Call",
                                  "Pricing", "December", "March Launch"])
def test_labels_are_not_owners_in_notes_only_items(head):
    base = items_store.dt.date(2026, 12, 7)
    colon = items_store.parse_notes(f"## Action items\n- [ ] {head}: send the deck\n", base,
                                    items_store.People("", [], [], ""))
    bold = items_store.parse_notes(f"## Action items\n- [ ] **{head}** - send the deck\n", base,
                                   items_store.People("", [], [], ""))
    assert colon[0]["owner"] is None and bold[0]["owner"] is None


def test_notes_only_bold_names_and_known_colon_names_still_work():
    base = items_store.dt.date(2026, 12, 7)
    none = items_store.People("", [], [], "")
    assert items_store.parse_notes("## Action items\n- [ ] **Alex Chen** - book it\n", base, none)[0]["owner"] \
        == "Alex Chen"
    assert items_store.parse_notes("## Action items\n- [ ] Alex: book it\n", base, none)[0]["owner"] is None
    known = items_store.People("", ["Alex Chen"], [], "")
    assert items_store.parse_notes("## Action items\n- [ ] Alex: book it\n", base, known)[0]["owner"] == "Alex Chen"


# --- round 4: a few conservative rules; everything else is Someone -------------------------------------------------

def _p():
    return items_store.People("Jordan Lee", ["Sam Rivera", "Alex Chen"], ["You", "Casey Ng", "Others"], "")


@pytest.mark.parametrize("who,said,item", [
    ("Casey Ng", "I'll send the weekly update.", "Send the monthly update"),
    ("You", "Casey will send the report and I'll review it.", "Send the report"),
    ("You", "I'll tell Casey about the venue, and I'll book the venue.", "Book the venue"),
    ("Casey Ng", "I'll send the deck if you want.", "Send the deck"),
    ("Casey Ng", "I'll send the deck and Sam will book the venue.", "Send the deck"),
    ("Casey Ng", "Maybe I'll send the deck.", "Send the deck"),
    ("Casey Ng", "We should send the deck.", "Send the deck")])
def test_multi_clause_conditional_and_mismatched_turns_are_nobody(who, said, item):
    assert items_store.infer_owner(100, _turns((100, who, said)), _p(), item)[0] is None


def test_a_clean_single_clause_commitment_is_the_speaker():
    turns = _turns((100, "Casey Ng", "I'll send the weekly update."))
    assert items_store.infer_owner(100, turns, _p(), "Send the weekly update")[0] == "Casey Ng"
    turns = _turns((100, "You", "Okay, I'll book the venue."))
    assert items_store.infer_owner(100, turns, _p(), "Book the venue")[0] == "You"
    turns = _turns((100, "Others", "I'll book the venue."))
    assert items_store.infer_owner(100, turns, _p(), "Book the venue")[0] is None


def test_a_yes_from_the_wrong_person_does_not_count():
    turns = _turns((100, "You", "Alex, can you book the venue?"), (104, "Sam Rivera", "Sure."))
    assert items_store.infer_owner(104, turns, _p(), "Book the venue")[0] is None
    turns = _turns((100, "Others", "Sam, can you book the venue?"), (104, "You", "Sure."))
    assert items_store.infer_owner(104, turns, _p(), "Book the venue")[0] is None
    turns = _turns((100, "Others", "Alex, can you book the venue?"), (104, "Alex Chen", "I can't, sorry."))
    assert items_store.infer_owner(104, turns, _p(), "Book the venue")[0] is None


def test_a_named_ask_with_a_plain_yes_is_that_person_and_an_imperative_from_you_alone_too():
    turns = _turns((100, "You", "Alex, can you book the venue?"), (104, "Alex Chen", "Will do."))
    assert items_store.infer_owner(104, turns, _p(), "Book the venue")[0] == "Alex Chen"
    turns = _turns((100, "Sam Rivera", "Jordan, can you book the venue?"), (104, "You", "On it."))
    assert items_store.infer_owner(104, turns, _p(), "Book the venue")[0] == "You"
    turns = _turns((100, "Alex Chen", "Jordan: book the venue."))                  # said to you, not by you
    assert items_store.infer_owner(100, turns, _p(), "Book the venue")[0] is None


def test_an_unnamed_can_you_counts_only_in_a_call_of_two():
    two = _turns((100, "Others", "Can you send the deck?"), (104, "You", "Yes."))
    assert items_store.infer_owner(104, two, _p(), "Send the deck")[0] == "You"
    group = two + _turns((110, "Casey Ng", "Hello."))
    assert items_store.infer_owner(104, group, _p(), "Send the deck")[0] is None


# --- round 5 ------------------------------------------------------------------------------------------------------

_BAD_YES = ["Yeah, no, I'm out.", "Okay, I'm out of town that week.", "Yes, Dana will.", "Sure, Dana handles it.",
            "Yeah, the deck is with legal, they send it.", "Okay so which deck do you mean, the old one?",
            "Yeah I already sent the deck yesterday.", "Okay, let me think."]
_GOOD_YES = ["Yes.", "Sure thing.", "Okay, I'll do it.", "Consider it done.", "Yeah, I can do that.", "No problem.",
             "Will do.", "On it.", "Sure, I'll handle it."]


@pytest.mark.parametrize("reply", _BAD_YES)
def test_a_yes_with_any_other_tail_is_not_a_yes(reply):
    turns = _turns((100, "Others", "Can you send the deck?"), (104, "You", reply))
    assert items_store.infer_owner(104, turns, _p(), "Send the deck")[0] is None
    turns = _turns((100, "You", "Alex, can you send the deck?"), (104, "Alex Chen", reply))
    assert items_store.infer_owner(104, turns, _p(), "Send the deck")[0] is None


@pytest.mark.parametrize("reply", _GOOD_YES)
def test_known_affirmations_are_a_yes(reply):
    turns = _turns((100, "Others", "Can you send the deck?"), (104, "You", reply))
    assert items_store.infer_owner(104, turns, _p(), "Send the deck")[0] == "You"
    turns = _turns((100, "You", "Alex, can you send the deck?"), (104, "Alex Chen", reply))
    assert items_store.infer_owner(104, turns, _p(), "Send the deck")[0] == "Alex Chen"


def test_an_imperative_is_only_assigned_when_nobody_else_answers():
    turns = _turns((100, "You", "Alex, send the deck."), (104, "Sam Rivera", "Yes, I'll do it."))
    assert items_store.infer_owner(104, turns, _p(), "Send the deck")[0] is None
    turns = _turns((100, "You", "Alex, send the deck."), (104, "Alex Chen", "Hmm, which deck?"))
    assert items_store.infer_owner(104, turns, _p(), "Send the deck")[0] is None
    turns = _turns((100, "You", "Alex, send the deck."), (104, "You", "Thanks."))
    assert items_store.infer_owner(104, turns, _p(), "Send the deck")[0] is None       # no reply: never assumed


def test_a_rival_commitment_makes_it_nobody():
    turns = _turns((100, "Casey Ng", "I'll send the deck."), (104, "You", "Actually no, I'll send the deck."))
    assert items_store.infer_owner(104, turns, _p(), "Send the deck")[0] is None
    turns = _turns((100, "You", "Alex, send the deck."), (104, "Casey Ng", "No, I'll send the deck."))
    assert items_store.infer_owner(104, turns, _p(), "Send the deck")[0] is None


@pytest.mark.parametrize("said,item,expected", [
    ("I'll send the deck to legal.", "Send the deck to the board", None),
    ("I'll send the deck to the board.", "Send the deck to the board", "Casey Ng"),
    ("I'll send the deck design to the agency.", "Send the deck", None),
    ("I'll send the deck today.", "Send the deck", "Casey Ng"),
    ("I'll send the deck to Dana.", "Send the deck", None),
    ("I'll send the deck or the memo.", "Send the deck", None),
    ("I'll send the deck once legal signs off.", "Send the deck", None),
    ("I'll send the deck whenever it is ready.", "Send the deck", None),
    ("I'll send the deck as long as it is final.", "Send the deck", None),
    ("I'll send the deck after the review.", "Send the deck", None),
    ("I'll send the deck?", "Send the deck", None),
    ("I could send the deck.", "Send the deck", None)])
def test_rule_a_needs_the_whole_item_and_nothing_extra(said, item, expected):
    assert items_store.infer_owner(100, _turns((100, "Casey Ng", said)), _p(), item)[0] == expected


def test_can_you_all_is_never_one_person():
    for ask in ("Can you all send the deck?", "Can you guys send the deck?", "Can you both send the deck?"):
        turns = _turns((100, "Others", ask), (104, "You", "Yes."))
        assert items_store.infer_owner(104, turns, _p(), "Send the deck")[0] is None, ask
    turns = _turns((100, "Others", "Everyone, can you send the deck?"), (104, "You", "Yes."))
    assert items_store.infer_owner(104, turns, _p(), "Send the deck")[0] is None


# --- round 6: B and C are strict ---------------------------------------------------------------------------------

@pytest.mark.parametrize("ask,reply", [
    ("Alex, did you send the deck?", "Yes."), ("Alex, can I send the deck?", "Sure."),
    ("Alex, can we send the deck?", "Sure."), ("Alex, how do you send the deck?", "Sure."),
    ("Alex, nobody will send the deck.", "Sure."), ("Alex: send the deck.", "Will do."),
    ("Alex, send the deck.", "On it."), ("Alex, can you send the deck? Actually, hold off.", "Sure."),
    ("Alex, can you send the deck? Forget it.", "Sure."), ("Alex, can you send the deck? Never mind.", "Sure.")])
def test_b_is_strict_about_the_ask_and_retractions(ask, reply):
    turns = _turns((100, "You", ask), (104, "Alex Chen", reply))
    assert items_store.infer_owner(104, turns, _p(), "Send the deck")[0] is None


def test_b_accepts_only_can_you_and_please_forms():
    for ask in ("Alex, can you send the deck?", "Alex, could you please send the deck?", "Alex, would you send the deck?",
                "Alex, please send the deck.", "Alex, can you please send the deck?"):
        turns = _turns((100, "You", ask), (104, "Alex Chen", "Sure thing."))
        assert items_store.infer_owner(104, turns, _p(), "Send the deck")[0] == "Alex Chen", ask


def test_b_compares_the_tail_and_adds_nothing():
    turns = _turns((100, "You", "Alex, can you send the deck to legal?"), (104, "Alex Chen", "Sure."))
    assert items_store.infer_owner(104, turns, _p(), "Send the deck to the board")[0] is None
    turns = _turns((100, "You", "Alex, can you send the deck to the board?"), (104, "Alex Chen", "Sure."))
    assert items_store.infer_owner(104, turns, _p(), "Send the deck to the board")[0] == "Alex Chen"
    turns = _turns((100, "You", "Alex, can you send the deck design to the agency?"), (104, "Alex Chen", "Sure."))
    assert items_store.infer_owner(104, turns, _p(), "Send the deck")[0] is None


def test_the_yes_must_be_the_very_next_turn_and_answer_one_ask():
    p = _p()
    stacked = _turns((100, "You", "Alex, can you send the deck? Alex, can you book the venue?"),
                     (104, "Alex Chen", "Sure."))
    assert items_store.infer_owner(104, stacked, p, "Send the deck")[0] is None
    assert items_store.infer_owner(104, stacked, p, "Book the venue")[0] == "Alex Chen"     # the last ask is answered
    across = _turns((100, "You", "Alex, can you send the deck?"), (102, "Sam Rivera", "Alex, can you book the venue?"),
                    (104, "Alex Chen", "Sure."))
    assert items_store.infer_owner(104, across, p, "Send the deck")[0] is None
    late = _turns((100, "You", "Alex, can you send the deck?"), (102, "Casey Ng", "Hmm."), (104, "Alex Chen", "Sure."))
    assert items_store.infer_owner(104, late, p, "Send the deck")[0] is None


def test_a_retraction_in_the_askers_next_turn_cancels_it():
    turns = _turns((100, "You", "Alex, can you send the deck?"), (102, "Alex Chen", "Sure."),
                   (104, "You", "Actually, wait, I'll do it myself."))
    assert items_store.infer_owner(102, turns, _p(), "Send the deck")[0] is None


def test_name_comma_ill_is_the_speaker_never_the_addressee():
    turns = _turns((100, "Casey Ng", "Alex, I'll send the deck."))
    assert items_store.infer_owner(100, turns, _p(), "Send the deck")[0] == "Casey Ng"
    turns = _turns((100, "Casey Ng", "Alex, I'll send the deck to legal."))
    assert items_store.infer_owner(100, turns, _p(), "Send the deck to the board")[0] is None


def test_c_is_strict_too():
    p = _p()
    stacked = _turns((100, "Others", "Can you send the deck? Can you book the venue?"), (104, "You", "Yes."))
    assert items_store.infer_owner(104, stacked, p, "Send the deck")[0] is None
    late = _turns((100, "Others", "Can you send the deck?"), (102, "Others", "Hello?"), (104, "You", "Yes."))
    assert items_store.infer_owner(104, late, p, "Send the deck")[0] is None
    tail = _turns((100, "Others", "Can you send the deck to legal?"), (104, "You", "Yes."))
    assert items_store.infer_owner(104, tail, p, "Send the deck to the board")[0] is None
    retract = _turns((100, "Others", "Can you send the deck? Actually, hold off."), (104, "You", "Yes."))
    assert items_store.infer_owner(104, retract, p, "Send the deck")[0] is None
    ok = _turns((100, "Others", "Can you send the deck to the board?"), (104, "You", "Yes."))
    assert items_store.infer_owner(104, ok, p, "Send the deck to the board")[0] == "You"


# --- round 7: anything after the decision that cancels it -----------------------------------------------------------

@pytest.mark.parametrize("after", [
    (104, "You", "No, I'll do it."), (104, "Sam Rivera", "Let me take that one."),
    (104, "Sam Rivera", "I'll handle it."), (104, "Casey Ng", "Actually never mind, I can't."),
    (104, "Casey Ng", "Actually, Sam will send the deck."), (104, "Alex Chen", "Sam can do that."),
    (110, "Casey Ng", "Sorry, I won't be able to."), (120, "You", "Oh, Sam already has it."),
    (130, "Others", "We said instead the board would.")])
def test_a_commitment_taken_back_or_taken_over_is_nobody(after):
    turns = _turns((100, "Casey Ng", "I'll send the deck."), after)
    assert items_store.infer_owner(100, turns, _p(), "Send the deck")[0] is None


def test_a_commitment_stands_when_nothing_follows_within_the_window():
    turns = _turns((100, "Casey Ng", "I'll send the deck."), (104, "You", "Great, thanks."),
                   (230, "Sam Rivera", "Actually I'll handle the venue."))
    assert items_store.infer_owner(100, turns, _p(), "Send the deck")[0] == "Casey Ng"


@pytest.mark.parametrize("after", [
    (106, "Alex Chen", "Sorry, actually Sam should take it."), (106, "You", "No, I meant Sam."),
    (106, "You", "Oh, Sam already has it."), (106, "Casey Ng", "I'll take it."),
    (106, "Alex Chen", "Never mind, I can't."), (106, "Sam Rivera", "Let me do it.")])
def test_b_after_the_yes_anything_that_cancels_it_gives_nobody(after):
    turns = _turns((100, "You", "Alex, can you send the deck?"), (104, "Alex Chen", "Sure."), after)
    assert items_store.infer_owner(104, turns, _p(), "Send the deck")[0] is None


def test_c_after_the_yes_anything_that_cancels_it_gives_nobody():
    turns = _turns((100, "Others", "Can you send the deck?"), (104, "You", "Yes."),
                   (108, "Others", "Oh no, Sam already has it."))
    assert items_store.infer_owner(104, turns, _p(), "Send the deck")[0] is None


@pytest.mark.parametrize("ask", ["Alex, can you send the deck? Sam, too.", "Alex, can you send the deck? And book "
                                 "the venue.", "Alex, can you send the deck? But only if legal agrees."])
def test_b_a_trailing_sentence_with_a_name_or_a_clause_marker_rejects_it(ask):
    turns = _turns((100, "You", ask), (104, "Alex Chen", "Sure."))
    assert items_store.infer_owner(104, turns, _p(), "Send the deck")[0] is None


@pytest.mark.parametrize("said", ["I'll send the deck to me.", "I'll send the deck to us.", "I'll send it to him.",
                                  "I'll send the deck to them."])
def test_a_short_pronoun_object_is_an_extra_recipient(said):
    assert items_store.infer_owner(100, _turns((100, "Casey Ng", said)), _p(), "Send the deck")[0] is None
