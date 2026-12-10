# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Copilot v2: precision on noisy calls, the profile, the first-time setup flow, tips, card quality."""
import pytest

from mint.tools import copilot as cp
from mint.tools import copilot_profile as prof
from mint.ui import copilot_card
from mint.ui import copilot_setup as setup_ui

NAMES = cp.user_names("Alex Rivera", ["Lex"])


class FakeUI:
    def __init__(self):
        self.shown, self.updated, self.removed = [], [], []

    def show(self, c):
        self.shown.append(c)

    def update(self, c):
        self.updated.append(c)

    def remove(self, i):
        self.removed.append(i)


def make(think, lookup=None, now=lambda: 0.0, **kw):
    ui = FakeUI()
    c = cp.Copilot("Alex Rivera", NAMES, think, lookup, ui, clock=now, sync=True, **kw)
    return c, ui


def draft(**over):
    base = {"aimed_at_user": True, "asker": "Sam", "question": "What is the status of the login fix?",
            "answer": "It is in review.", "lookup": "none", "lookup_query": "", "confidence": 0.9}
    base.update(over)
    return base


@pytest.fixture(autouse=True)
def _profile_done(monkeypatch):
    """start() asks for the setup window the first time; most tests have a finished profile."""
    monkeypatch.setattr(prof, "load", lambda: prof.normalize({"name": "Alex Rivera", "done": True}))


@pytest.mark.parametrize("text", [
    "What you see here is the new dashboard.",
    "How you handle this is up to you.",
    "When you get a chance we can look at it",
    "Do you know what?",
    "You know what I mean?",
    "Guess what?",
    "What you need to know is that the build is green",
    "Have a good weekend everyone",
])
def test_noisy_statements_and_rhetorical_questions_are_not_questions(text):
    assert cp.is_question(text) is False


@pytest.mark.parametrize("text", [
    "What do you think about the deadline",
    "Where is the Q3 report?",
    "What time does it start for you",
    "Can you share the numbers with us",
    "How's the migration going for you",
    "Did you finish the login fix",
])
def test_real_questions_stay_questions(text):
    assert cp.is_question(text) is True


def test_hallucinated_text_is_dropped_but_speech_is_kept():
    assert cp.clean_heard("Thanks for watching!") == ""
    assert cp.clean_heard("[Music]") == ""
    assert cp.clean_heard("Thank you.") == ""
    assert cp.clean_heard("Okay okay okay. Okay okay okay. Okay okay okay.") == ""
    assert cp.clean_heard("Thank you, Alex. Where is the report?") == "Thank you, Alex. Where is the report?"


def test_a_sentence_cut_between_slices_is_joined():
    assert cp.join_slices("Can you walk us through the.", "numbers for Q3?") == \
        ("Can you walk us through the", "numbers for Q3?")
    assert cp.join_slices("We shipped it.", "What about Friday?") == ("We shipped it.", "What about Friday?")
    c, ui = make(lambda p: draft(question="Can you walk us through the numbers for Q3?"))
    c.hear("Them", "Alex, can you walk us through the.", 0.0)
    c.hear("Them", "numbers for Q3?", 4.0)
    assert len(ui.shown) == 1 and "numbers for Q3" in ui.shown[0]["question"]


def test_your_own_words_on_the_others_track_are_never_carded():
    calls = []
    c, ui = make(lambda p: calls.append(p) or draft())
    c.hear("You", "What is the status of the login fix?", 0.0)             # you asked it
    c.hear("Them", "What is the status of the login fix, Alex?", 1.0)      # played back on the others' track
    c.idle(10.0)
    assert ui.shown == [] and calls == []


def test_low_confidence_or_not_a_question_gives_no_card():
    c, ui = make(lambda p: draft(confidence=0.4))
    c.hear("Them", "Alex, what is the status of the login fix?", 0.0)
    assert ui.shown == []
    c, ui = make(lambda p: draft(is_question=False))
    c.hear("Them", "Alex, what is the status of the login fix?", 0.0)
    assert ui.shown == []


def test_you_without_a_name_needs_more_confidence_in_a_group_but_not_one_to_one():
    text = "What do you think about the deadline?"
    c, ui = make(lambda p: draft(confidence=0.65), meeting={"title": "Planning", "attendees": ["Sam Lee", "Jo Kim"]})
    c.hear("Them", text, 0.0)
    assert ui.shown == []
    c, ui = make(lambda p: draft(confidence=0.65, asker=""), meeting={"title": "1:1", "attendees": ["Sam Lee"]})
    c.hear("Them", text, 0.0)
    assert len(ui.shown) == 1 and ui.shown[0]["asker"] == "Sam"            # who asked, from the calendar


def test_an_ungrounded_answer_becomes_not_sure():
    c, ui = make(lambda p: draft(answer="We will ship on the 14th.", grounded=False))
    c.hear("Them", "Alex, when do we ship?", 0.0)
    assert ui.shown[0]["answer"] == ""
    answers = [r[1] for r in copilot_card.layout(ui.shown[0]) if r[0] == "answer"]
    assert answers and "Not sure" in answers[0]


def test_the_prompt_carries_profile_and_meeting():
    seen = []
    profile = {"name": "Alex Rivera", "role": "Product manager", "company": "Acme", "work": "the checkout redesign",
               "done": True}
    c, _ui = make(lambda p: seen.append(p) or draft(), profile=profile,
                  meeting={"title": "Checkout weekly", "attendees": ["Sam Lee"], "app": "Zoom"})
    c.hear("Them", "Alex, what is the status of the login fix?", 0.0)
    assert "Product manager at Acme" in seen[0] and "checkout redesign" in seen[0]
    assert '"Checkout weekly"' in seen[0] and "Sam Lee" in seen[0] and "Zoom" in seen[0]


def test_profile_without_facts_or_answers_changes_the_card():
    calls = []
    c, ui = make(lambda p: draft(lookup="apps", lookup_query="login fix", reminder="Sam said it was in review"),
                 lookup=lambda k, q: calls.append(k) or "x",
                 profile={"name": "Alex", "help": ["recap"], "done": True})
    c.hear("Them", "Alex, what is the status of the login fix?", 0.0)
    card = ui.shown[0]
    assert calls == [] and card["answer"] == "" and card["answers"] is False
    assert ("note", "Earlier: Sam said it was in review") in copilot_card.layout(card)


def test_card_shows_source_chip_and_reminder():
    rows = copilot_card.layout({"question": "Status?", "answer": "In review.", "source": "Linear", "status": "ready",
                                "reminder": "Sam mentioned it earlier", "user": "Alex", "asker": "Sam"})
    assert ("note", "From Linear") in rows and ("note", "Earlier: Sam mentioned it earlier") in rows


def test_profile_normalize_names_and_text():
    p = prof.normalize({"name": " Alex  Rivera ", "nicknames": ["Lex", "A"], "role": "PM", "company": "Acme",
                        "work": "checkout", "help": ["answers", "bogus"]})
    assert p["name"] == "Alex Rivera" and p["nicknames"] == "Lex, A" and p["help"] == ["answers"] and not p["done"]
    assert prof.normalize(None)["help"] == list(prof.HELP_KEYS)
    assert prof.names(p, "Alex Rivera")[:2] == ["alex", "alex rivera"] and "lex" in prof.names(p)
    assert prof.profile_text(p) == "Alex Rivera, PM at Acme. Works on: checkout."
    assert prof.profile_text({}) == "(nothing given)"


def test_nicknames_from_the_profile_make_questions_addressed_to_you():
    names = prof.names(prof.normalize({"name": "Alexander Rivera", "nicknames": "Sasha"}), "")
    assert cp.addressed("Sasha, what is the plan?", names) == "name"


def test_tips_follow_title_people_and_profile():
    assert len(prof.tips({}, "Weekly standup", [], 3)) >= 2
    t = prof.tips({"role": "Engineer", "work": "billing"}, "Interview with Sam", ["Sam Lee"])
    assert 2 <= len(t) <= 3 and any("tell me about yourself" in x for x in t)
    t = prof.tips({}, "", [])
    assert 2 <= len(t) <= 3 and all(len(x) <= 200 for x in t)


def test_tips_card_once_per_call_and_not_a_question_card():
    c, ui = make(lambda p: draft(), profile={"name": "Alex", "role": "PM", "done": True})
    c.open_call({"title": "Sales demo", "attendees": ["Sam Lee"], "app": "Zoom"})
    c.open_call()
    assert len(ui.shown) == 1 and ui.shown[0]["kind"] == "tips" and ui.shown[0]["id"] == 0
    rows = copilot_card.layout(ui.shown[0])
    assert rows[0][0] == "heading" and rows[-1] == ("buttons", [("Dismiss", "dismiss")])
    c2, ui2 = make(lambda p: draft(), tips_on=False)
    c2.open_call({"title": "Sales demo"})
    assert ui2.shown == []
    c.hear("Them", "Alex, what is the status of the login fix?", 0.0)
    assert len(ui.shown) == 2 and c.limit.count == 1


def test_first_time_gate_opens_setup_then_starts():
    started, opened = [], []
    out = prof.gate(lambda: started.append(1) or "on", spawn=lambda start: opened.append(start) or True, profile={})
    assert started == [] and opened == [True] and "setup" in out
    out = prof.gate(lambda: started.append(1) or "on", spawn=lambda s: opened.append(s), profile={"name": "A", "done": True})
    assert out == "on" and opened == [True]
    assert "Settings" in prof.gate(lambda: "on", spawn=lambda s: False, profile={})


def test_start_asks_for_setup_before_the_first_start(monkeypatch):
    monkeypatch.setattr(prof, "load", lambda: prof.normalize({}))
    opened = []
    monkeypatch.setattr(prof, "spawn_setup", lambda start_after=False: opened.append(start_after) or True)
    monkeypatch.setattr(cp, "is_on", lambda: False)
    assert "setup" in cp.start()
    assert opened == [True]
    assert cp.tool({"action": "on"}).startswith("NOT DONE")


def test_setup_form_needs_a_name_and_saves_then_starts():
    saved, started = [], []
    assert "name" in setup_ui.submit({"name": " "}, True, save=saved.append, start=lambda: started.append(1))
    assert saved == [] and started == []
    note = setup_ui.submit({"name": "Alex"}, True, save=saved.append, start=lambda: started.append(1) or "on")
    assert saved == [{"name": "Alex"}] and started == [1] and note == "on"
    assert setup_ui.submit({"name": "Alex"}, False, save=saved.append) == "Saved."


def test_setup_form_starts_from_settings_you_and_old_nicknames():
    v = setup_ui.initial_values({}, "Alex Rivera", ["Lex"])
    assert v["name"] == "Alex Rivera" and v["nicknames"] == "Lex" and v["help"] == list(prof.HELP_KEYS)
    assert setup_ui.initial_values({"name": "Sam", "done": True}, "Alex")["name"] == "Sam"


def test_profile_save_marks_done_and_fills_settings_you(monkeypatch):
    from mint.core import prefs
    store = {}
    monkeypatch.setattr(prefs, "set", lambda k, v: store.__setitem__(k, v))
    monkeypatch.setattr(prefs, "get", lambda k: store.get(k, ""))
    out = prof.save({"name": "Alex Rivera", "role": "PM"})
    assert store["copilot_profile"]["done"] is True and store["user_name"] == "Alex Rivera" and out["role"] == "PM"
