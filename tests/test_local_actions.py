# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""app/local_actions.py: what a request becomes when a small model on this Mac does the thinking."""
import datetime as dt

import pytest

from mint.app import local_actions as la

NIGHT = dt.datetime(2026, 12, 27, 23, 50)       # a Sunday
MORNING = dt.datetime(2026, 12, 28, 10, 0)


@pytest.mark.parametrize("words,now,when", [
    ("call Alex tomorrow at five", NIGHT, "2026-12-28T17:00"), ("tomorrow at 9", NIGHT, "2026-12-28T09:00"),
    ("tomorrow at 5 am", NIGHT, "2026-12-28T05:00"), ("tomorrow at 05:30", NIGHT, "2026-12-28T05:30"),
    ("tomorrow morning at six", NIGHT, "2026-12-28T06:00"), ("at five", MORNING, "2026-12-28T17:00"),
    ("at 9", MORNING, "2026-12-28T21:00"), ("in twenty minutes", NIGHT, "2026-12-28T00:10"),
    ("Friday at 3:30 pm", NIGHT, "2027-01-01T15:30"), ("mañana a las 5", NIGHT, "2026-12-28T17:00"),
    ("morgen um 9 Uhr", MORNING, "2026-12-29T09:00"),
])
def test_the_time_is_read_from_the_users_words(words, now, when):
    assert la.when_in(words, now).isoformat(timespec="minutes") == when


def test_no_time_is_made_up():
    assert la.when_in("call Alex", NIGHT) is None and la.when_in("", NIGHT) is None


@pytest.mark.parametrize("words,minutes", [
    ("ten minutes", 10), ("an hour and 20 minutes", 80), ("an hour and a half", 90), ("90 seconds", 1.5),
    ("half an hour", 30), ("diez minutos", 10), ("दस मिनट", 10), ("the pasta", 0)])
def test_lengths(words, minutes):
    assert la.minutes_in(words) == pytest.approx(minutes)


def test_plain_requests_need_no_model():
    assert la.quick("What time is it?", MORNING) == "It's 10:00 AM."
    assert la.quick("What's the date?", MORNING) == "It's Monday, December 28."
    call, = la.quick("Set a timer for 10 minutes for the pasta", MORNING)
    assert (call.tool, call.args, call.done) == ("set_timer", {"minutes": 10.0, "label": "pasta"}, "10 minutes, starting now.")
    assert la.quick("tell me about the history of clocks", MORNING) is None


def test_two_things_are_never_half_done():
    """ "open Safari and play the news" made into open_app alone would do the first half and say it was done."""
    call, = la.steps({"do": "open_app", "name": "Safari"}, "open Safari and play the news")
    assert call.tool == "operate" and call.args["goal"] == "open Safari and play the news"
    call, = la.steps({"do": "open_app", "name": "Black and White"}, "open Black and White")
    assert call.tool == "open_app"


def test_the_job_is_the_users_words_not_the_models():
    call, = la.steps({"do": "operate", "goal": "email Sam"}, "message Sam on WhatsApp that I'm late")
    assert call.args["goal"] == "message Sam on WhatsApp that I'm late"


def test_an_action_without_its_field_is_a_question():
    assert la.steps({"do": "open_app", "name": ""}, "open it") == "Which app?"
    assert la.steps({"do": "nonsense"}, "blah").startswith("Sorry")
    assert la.steps({"do": "calendar", "action": "add", "title": "Dinner"}, "add dinner") == "When is it?"


def test_the_calendar_is_asked_for_the_right_days():
    ask = lambda words, now: la.steps({"do": "calendar", "action": "read"}, words, now)[0].args["days"]
    assert ask("what's on my calendar today", NIGHT) == 1 and ask("what do I have tomorrow", NIGHT) == 2
    assert ask("my calendar this week", NIGHT) == 7


def test_the_calendar_is_read_aloud_exactly():
    """A small model said "3 to 4" for 3:30."""
    week = "Sun 3:30 PM: Design review with Sam at Room 4; Mon all day: Holiday; Mon 9:00 AM: Standup; notes"
    assert la.agenda(week) == ("Sunday 3:30 PM, Design review with Sam at Room 4. Monday all day, Holiday. "
                               "Monday 9 AM, Standup; notes.")
    assert la.agenda(week, dt.date(2026, 12, 28)) == "All day, Holiday. 9 AM, Standup; notes."
    assert la.agenda(week, dt.date(2026, 12, 29)) == "Nothing on your calendar Tuesday."
    assert la.agenda("Nothing on the calendar.") == "Nothing on your calendar."
    assert la.agenda("I can't read the calendar: no permission.") == ""


def test_every_action_has_its_code_and_the_form_names_them_all():
    said = la.system("Mint", MORNING)
    for name in la.ACTIONS:
        assert callable(getattr(la, f"_do_{name}")) and f"- {name}:" in said
    assert said.endswith("Now: Monday 28 December 2026.")


def test_a_promise_is_not_an_action():
    """The small model said "I'll turn it off" and did nothing."""
    say = lambda text: {"do": "answer", "say": text}
    assert la.promises(say("I'll turn the wifi off."), "wifi off please")
    assert la.promises(say("I've set a reminder for you."), "remember the milk")
    assert not la.promises(say("It is three o'clock."), "what time is it")
    assert not la.promises(say("I won't send it."), "send it") and not la.promises(say("Okay, I'll leave it."), "no, don't")
    assert not la.promises({"do": "open_app", "name": "Notes"}, "open Notes")


def test_the_volume_is_not_touched_by_a_wrong_turn(monkeypatch):
    from mint.app import instant
    monkeypatch.setattr(instant, "_volume_now", lambda: 40)
    monkeypatch.setattr(instant, "_louder", (-1e9, True))
    wrong = la.steps({"do": "set_volume", "level": 0}, "do not disturb me")
    assert isinstance(wrong, str)
    assert la.steps({"do": "set_volume", "level": 20}, "make it quieter")[0].args == {"level": 28}
    assert la.steps({"do": "set_volume", "level": 60}, "turn it all the way up")[0].args == {"level": 100}
    assert la.steps({"do": "set_volume", "level": 60}, "mute the sound")[0].args == {"level": 0}
    assert la.steps({"do": "set_volume", "level": 3}, "volume 30")[0].args == {"level": 30}


@pytest.mark.parametrize("words", ["how much time is left on my 10 minute timer", "delete the 5 minute timer",
                                   "never mind the 5 minute timer", "is the 10 minute timer still running?"])
def test_asking_about_a_timer_starts_none(words):
    assert all(c.args == {} or c.args.get("cancel") for c in la.quick(words))


@pytest.mark.parametrize("words, minutes", [("twenty five minutes", 25), ("forty-five minutes", 45), ("twenty minutes", 20),
                                            ("an hour and twenty five minutes", 85), ("fifty minutes", 50)])
def test_spoken_numbers_of_two_words(words, minutes):
    assert la.minutes_in(words) == minutes


@pytest.mark.parametrize("words, action, tool", [
    ("open youtube, please", {"do": "open_site", "site": "youtube.com"}, "open_url"),
    ("okay, open youtube", {"do": "open_site", "site": "youtube.com"}, "open_url"),
    ("open youtube and play some jazz", {"do": "open_site", "site": "youtube.com"}, "operate"),
    ("in France, what is the capital", {"do": "web_search", "query": "capital of France"}, "web_answer"),
    ("on average how tall are giraffes", {"do": "web_search", "query": "giraffe height"}, "web_answer"),
    ("in Notes make a folder", {"do": "note", "text": "folder"}, "operate"),
    ("sign in to my account", {"do": "web_search", "query": "x"}, "operate")])
def test_which_requests_are_work_for_the_hands(words, action, tool):
    assert la.steps(action, words)[0].tool == tool


def test_a_sum_stays_an_answer():
    assert la.steps({"do": "answer", "say": "Two."}, "log of 100") == "Two."


@pytest.mark.parametrize("words, level", [("turn the volume up by 10", 50), ("volume down by 15", 25), ("10 percent louder", 50),
                                          ("volume to 10", 10)])
def test_volume_by_so_much(monkeypatch, words, level):
    monkeypatch.setattr(la, "_volume_now", lambda: 40)
    assert la.steps({"do": "set_volume", "level": 10}, words)[0].args == {"level": level}


@pytest.mark.parametrize("words, action", [("play the band Queen", "play"), ("play Stop by the Spice Girls", "play"),
                                           ("gaana band karo", "pause"), ("stop the music", "pause")])
def test_a_name_with_stop_in_it_is_played(words, action):
    assert la.steps({"do": "play_music", "query": "Queen"}, words)[0].args["action"] == action


def test_the_time_of_a_reminder_is_not_the_length_in_it():
    now = dt.datetime(2026, 12, 28, 14, 0)
    assert la.when_in("remind me at 5 to take a 10 minute break in the garden", now) == dt.datetime(2026, 12, 28, 17, 0)
    assert la.when_in("in twenty five minutes", now) == dt.datetime(2026, 12, 28, 14, 25)


@pytest.mark.parametrize("words", [
    "don't order anything on Amazon", "no, don't post it on Facebook", "never send messages on linkedin",
    "what do you think of the new show on Netflix?", "order of the planets?", "book recommendations please",
    "reply with a joke", "what is 2 plus 2, and add 3 to that"])
def test_a_question_or_a_dont_is_not_work_for_the_hands(words):
    assert la.steps({"do": "answer", "say": "Okay."}, words) == "Okay."


@pytest.mark.parametrize("words", ["can you order a blue mug on Amazon?", "book a table for two", "reply to Sam: yes, I got it",
                                   "search for shoes on Amazon", "play the first video", "press Save"])
def test_work_for_the_hands_still_goes_to_them(words):
    assert [c.tool for c in la.steps({"do": "answer", "say": "Okay."}, words)] == ["operate"]


@pytest.mark.parametrize("words, minutes", [("1 hour 30", 90), ("one hour thirty", 90), ("2 hours 15 for the roast", 135),
                                            ("1 hour 30 minutes", 90), ("2 hours", 120), ("1 hour 30 seconds", 60.5)])
def test_a_bare_number_after_the_hours_is_minutes(words, minutes):
    assert la.minutes_in(words) == minutes


@pytest.mark.parametrize("words, when", [
    ("tonight at 12", (29, 0, 0)), ("tonight at 12:30", (29, 0, 30)), ("tomorrow night at 12", (30, 0, 0)), ("tonight at 1", (29, 1, 0)),
    ("tonight at 9", (28, 21, 0)), ("tomorrow at noon", (29, 12, 0)), ("at 12 noon tomorrow", (29, 12, 0)), ("at midnight", (29, 0, 0))])
def test_twelve_at_night_is_midnight(monkeypatch, words, when):
    monkeypatch.setattr(la, "_system_date", lambda _words: None)     # it goes by today's date, not by the one below
    assert la.when_in(words, dt.datetime(2026, 12, 28, 15, 0)) == dt.datetime(2026, 12, when[0], when[1], when[2])


def test_a_call_is_never_work_on_the_screen():
    assert [(c.tool, c.args) for c in la.quick("start a google meet")] == [("google_meet", {"action": "start"})]


@pytest.mark.parametrize("words, level", [("volume up", 52), ("louder", 52), ("turn it down", 28), ("a bit quieter", 28)])
def test_louder_is_a_level_and_only_once(monkeypatch, words, level):
    from mint.app import instant
    now = [40]
    monkeypatch.setattr(instant, "_volume_now", lambda: now[0])
    monkeypatch.setattr(instant, "_louder", (-1e9, True))
    assert la.quick(words)[0].args == {"level": level}
    now[0] = level                            # (heard once more: these very words, read by the ears first)
    assert la.quick(words)[0].args == {"level": level}


@pytest.mark.parametrize("words, args", [
    ("cancel the 10 minute timer", {"cancel": True, "label": "10 minute"}), ("stop my timer", {"cancel": True}),
    ("can you cancel the pasta timer please", {"cancel": True, "label": "pasta"}), ("cancel all my timers", {"cancel": True, "label": "all"})])
def test_a_timer_is_cancelled_and_no_new_one_begins(words, args):
    assert [(c.tool, c.args) for c in la.quick(words)] == [("set_timer", args)]
    assert [(c.tool, c.args) for c in la.steps({"do": "timer", "minutes": 10}, words + " and tell me a joke")] == [("set_timer", args)]


def test_what_is_asked_of_a_running_timer():
    asked = la.quick("how much time is left on my timer?")[0]
    assert asked.tool == "get_status" and asked.tell("Battery 80%. Timers running: pasta (10 minutes, 4 minutes left).") \
        == "Running: pasta (10 minutes, 4 minutes left)."
    assert asked.tell("Battery 80%.") == "No timer is running."
    assert la.steps({"do": "timer", "minutes": 5}, "add 5 minutes to my timer").startswith("I can't change")
    assert la.quick("don't cancel the timer") is None
    assert la.steps({"do": "timer", "minutes": 10}, "set a timer for 10 minutes to stop the oven")[0].args == {"minutes": 10.0, "label": "stop the oven"}
    assert la.minutes_in("1 minute 30") == 1.5 and la.minutes_in("1 minute 2 times") == 1


@pytest.mark.parametrize("words", ["note that I need to call Bob and send the invoice", "write down book flights and order the cake",
                                   "make a note: talk to Jo and buy the tickets"])
def test_a_note_about_work_is_a_note(words):
    assert [c.tool for c in la.steps({"do": "note", "text": "it"}, words)] == ["create_note"]


@pytest.mark.parametrize("words, model, when", [
    ("remind me in 2 hours to stretch", "", (28, 16, 0)), ("in 3 hrs", "", (28, 17, 0)), ("in 2h", "", (28, 16, 0)),
    ("dans 2 heures", "", (28, 16, 0)), ("add a 2 hour workshop tomorrow at 10", "", (29, 10, 0)), ("demain à 9 h", "", (29, 9, 0)),
    ("demain à 9 heures", "", (29, 9, 0)), ("demain à 9h30", "", (29, 9, 30)), ("morgen um halb 9", "", (29, 8, 30)),
    ("put lunch with Jo on Wednesday at 8 in", "Wednesday 8 pm", (30, 20, 0)), ("call Jo on Wednesday at 8", "", (30, 8, 0)),
    ("call Jo on Wednesday at 8 am", "Wednesday 8 pm", (30, 8, 0)), ("dinner on Wednesday at 7", "", (30, 19, 0)),
    ("tomorrow at half past 9", "", (29, 9, 30)), ("at 6 thirty", "", (28, 18, 30)), ("at 5 30", "", (28, 17, 30)),
    ("at half past five", "", (28, 17, 30)), ("quarter to nine tomorrow", "", (29, 8, 45)), ("at ten to five", "", (28, 16, 50)),
    ("tomorrow from 10 to 12", "", (29, 10, 0)), ("tomorrow at 5 for 30 people", "", (29, 17, 0))])
def test_the_hour_they_mean(words, model, when):
    assert la.when_in(words, dt.datetime(2026, 12, 28, 14, 0), model) == dt.datetime(2026, 12, *when)


@pytest.mark.parametrize("words, level", [("turn up the volume", 72), ("it's too loud", 48), ("it's too quiet", 72), ("turn the volume down a bit", 48)])
def test_louder_starts_from_the_volume_now_not_from_the_models_guess(monkeypatch, words, level):
    from mint.app import instant
    monkeypatch.setattr(instant, "_volume_now", lambda: 60)
    monkeypatch.setattr(instant, "_louder", (-1e9, True))
    assert la.steps({"do": "set_volume", "level": 5}, words)[0].args == {"level": level}


def test_quarters_and_halves_of_an_hour():
    assert [la.minutes_in(w) for w in ("quarter of an hour", "a quarter of an hour", "three quarters of an hour", "half hour", "half an hour",
                                       "one and a half hours", "an hour and a half")] == [15, 15, 45, 30, 30, 90, 90]


@pytest.mark.parametrize("words, tool", [
    ("is there a timer running", "get_status"), ("did my timer go off", "get_status"), ("show my timers", "get_status"),
    ("how much battery do I have", "get_status"), ("timer off", "set_timer"), ("how do I set a timer", None),
    ("tell me how to cancel a timer", None), ("delete the countdown video from my downloads", None),
    ("remind me to stop the timer at 5", None), ("what is a battery made of", None)])
def test_what_the_mac_knows_is_looked_up_and_other_words_are_left_alone(words, tool):
    plan = la.quick(words)
    assert (plan and plan[0].tool) == tool


TWO_WEEKS = "Mon 28 Dec 9:00 AM: Over; Mon 28 Dec 4:30 PM: Call; Sat 2 Jan 10:00 AM: Brunch; Mon 4 Jan 3:30 PM: Review"


@pytest.mark.parametrize("words, days, listed, said", [
    ("when is my next meeting", 14, TWO_WEEKS, "Monday the 28th 4:30 PM, Call."), ("what's on next week", 14, TWO_WEEKS, "Monday 3:30 PM, Review."),
    ("what do I have this weekend", 7, "Tue 9:00 AM: Standup; Sat 10:00 AM: Brunch", "Saturday 10 AM, Brunch."),
    ("anything on Tuesday", 2, "Mon 4:30 PM: Call; Tue 9:00 AM: Standup", "9 AM, Standup.")])
def test_the_days_they_ask_about(words, days, listed, said):
    call = la.steps({"do": "calendar", "action": "read"}, words, dt.datetime(2026, 12, 28, 14, 0))[0]
    assert call.args == {"days": days} and call.tell(listed) == said


@pytest.mark.parametrize("words, tool", [("can you tell me the price of AirPods on Amazon", "web_answer"), ("I wonder what's on Netflix", "web_answer"),
                                         ("can you search on Amazon for a mug", "operate")])
def test_a_question_about_a_site_is_a_question(words, tool):
    assert la.steps({"do": "web_search", "query": "it"}, words)[0].tool == tool


AFTERNOON = dt.datetime(2026, 12, 28, 14, 30)      # a Monday


@pytest.mark.parametrize("words", ["what time is it please", "Hey Mint, what time is it?", "Mint, what time is it?", "What's the time, please?",
                                   "can you tell me what time it is", "what's the current time"])
def test_the_time_however_it_is_asked(words):
    assert la.quick(words, AFTERNOON) == "It's 2:30 PM."
    assert la.quick("what time is it in Tokyo", AFTERNOON) is None and la.quick("what time is my meeting", AFTERNOON) is None


@pytest.mark.parametrize("words, timers", [
    ("set a 5 minute timer and a 10 minute timer", [(5, None), (10, None)]),
    ("set a timer for 10 minutes and another one for 3 minutes", [(10, None), (3, None)]),
    ("set a timer for 10 minutes and another for 3", [(10, None), (3, None)]), ("set timers for 5 and 10 minutes", [(5, None), (10, None)]),
    ("set a timer for an hour and 20 minutes", [(80, None)]), ("set a timer for 10 minutes, no, 15 minutes", [(15, None)]),
    ("set a timer for 10 minutes, no, make it 5 minutes", [(5, None)]), ("set a timer for 10 minutes, I mean 15", [(15, None)]),
    ("set a timer for 10 minutes, no, 15", [(15, None)]), ("set a timer for 10 minutes and set it for the pasta", [(10, None)]),
    ("set a timer for 10 minutes, start it now", [(10, None)]), ("set a timer for 10 minutes and make it loud", [(10, None)]),
    ("set a timer for 10 minutes and lock the screen when it goes off", [(10, None)]),
    ("set a timer for an hour and a quarter", [(75, None)]), ("set a timer for half a minute", [(.5, None)]),
    ("set a timer for 5 and 10 minutes", [(5, None), (10, None)]), ("set a pasta timer for 9 minutes and an egg timer for 6", [(9, "pasta"), (6, "egg")]),
    ("set a timer for 5", [(5, None)]), ("set a timer for 10 minutes for mac and cheese", [(10, "mac and cheese")]),
    ("set a timer for 10 minutes and check the oven", [(10, None)]), ("set a timer for 10 minutes and call me", [(10, None)]),
    ("set a timer for 10 minutes and check the oven when it goes off", [(10, "check the oven")]), ("set a timer for 10 minutes to boil eggs", [(10, "boil eggs")]),
    *[(f"set a timer for 10 minutes {end}", [(10, None)]) for end in ("from now", "starting now", "instead", "and tell me when it's done",
                                                                     "and let me know when it's up", "for me", "again", "and wake me")],
    *[(f"set a timer for 10 minutes and {verb} it tea", [(10, "tea")]) for verb in ("call", "name", "label")],
    ("set a timer, call it eggs, 6 minutes", [(6, "eggs")]), ("set a timer and name it laundry for 40 minutes", [(40, "laundry")]),
    ("set a timer for 10 minutes and call it check in", [(10, "check in")]), ("set a timer for 10 minutes, name it 20 minute nap", [(10, "20 minute nap")]),
    ("set a timer for 2m 30s", [(2.5, None)]), ("set a 5m pasta timer", [(5, "pasta")]), ("set a timer for 10m starting now", [(10, None)]),
    ("set a timer for an hour and remind me to rest for 30 minutes", [(60, "rest for 30 minutes")]),
    ("set 10 minutes on your timer", [(10, None)]), ("set a timer, name it laundry, for 45 minutes", [(45, "laundry")]),
    *[(f"set a 20 minute timer and {end}", [(20, None)]) for end in ("when it goes off call me", "when the time is up tell me", "make sure you tell me",
                                                                     "when it's done please tell me", "tell me", "when it's done just tell me")],
    ("set a timer for 10 minutes then tell me", [(10, None)]), ("set a run timer for 20 minutes", [(20, "run")]),
    ("set a timer for 10 minutes and when it's done remind me to call Alex", [(10, "call Alex")]),
    ("set timers for 5, 10 and 15 minutes", [(5, None), (10, None), (15, None)]), ("set a timer for a hundred and twenty minutes", [(120, None)]),
    ("set a timer for 6 minutes for the eggs and 9 for the pasta", [(6, "eggs"), (9, "pasta")]), ("set a timer for 1h 30m", [(90, None)]),
    ("set a timer for 10 minutes and another one for twenty", [(10, None), (20, None)]),
    ("set a second timer for 5 minutes", [(5, None)]), ("start a quick timer for 5 minutes", [(5, None)]),
    ("set a pasta timer for 10 minutes", [(10, "pasta")]), ("set a timer for 5 minutes called eggs", [(5, "eggs")]),
    ("set a timer for 10 minutes and remind me to check the oven", [(10, "check the oven")])])
def test_which_timers_are_set(words, timers):
    assert [(c.args["minutes"], c.args.get("label")) for c in la.quick(words)] == timers


@pytest.mark.parametrize("words", ["can you cancel the timer for me", "cancel the timer thanks", "cancel the timer I set", "stop the last timer"])
def test_words_around_a_timer_are_not_its_name(words):
    assert la.quick(words)[0].args == {"cancel": True}
    assert la.quick("cancel the pasta timer")[0].args == {"cancel": True, "label": "pasta"}


@pytest.mark.parametrize("words, minutes, rest", [
    ("set a timer for 10 minutes and play some music", 10, "play some music"), ("set a timer for 5 minutes and open Slack", 5, "open Slack"),
    ("open the Clock app and set a timer for 10 minutes", 10, "open the Clock app"),
    ("set a timer for 25 minutes and turn on do not disturb", 25, "turn on do not disturb"),
    ("timer for 10 minutes and pause the music", 10, "pause the music"),
    ("set a timer for 25 minutes to study and put on some music", 25, "put on some music"),
    ("set a timer for 20 minutes to do the dishes and start the music", 20, "start the music"),
    ("set a timer for 10 minutes to rest and check my email", 10, "check my email"),
    ("set a timer for 25 minutes to study and put on do not disturb", 25, "put on do not disturb"),
    ("set a timer for 10 minutes and open Slack and let me know when it's done", 10, "open Slack"),
    ("open Slack and set a timer for 10 minutes and ping me", 10, "open Slack"),
    ("set a 10 minute timer and call it tea and open Slack", 10, "open Slack"),
    ("set a timer for 10 minutes and send Sarah a message asking her to call me", 10, "send Sarah a message asking her to call me"),
    ("set a timer for 10 minutes and play call me", 10, "play call me"), ("set a timer for 10 minutes and dark mode on", 10, "dark mode on"),
    ("set a timer for 10 minutes and volume 30", 10, "volume 30"), ("set a timer for 10 minutes and call Bob", 10, "call Bob"),
    ("set a timer for 10 minutes and remind me to call Bob at 5", 10, "remind me to call Bob at 5")])
def test_a_timer_and_something_else(words, minutes, rest):
    calls, left = la.apart(words)
    assert [c.args["minutes"] for c in calls] == [minutes] and left == [rest] and la.quick(words) is None


def test_one_timer_ends_and_another_starts():
    assert [c.args for c in la.quick("cancel the timer and set one for 10 minutes")] == [{"cancel": True}, {"minutes": 10}] \
        == [c.args for c in la.quick("cancel it and set a timer for 10 minutes")]
    for words in ("don't set a timer for 10 minutes and play music", "write down buy milk and set a timer for 5 minutes",
                  "set a timer for an hour and 20 minutes", "open Slack and play some music"):
        assert la.apart(words) is None


@pytest.mark.parametrize("words, when", [
    ("in 2 days at 9am", "2026-12-30T09:00"), ("in 3 days at 4", "2026-12-31T16:00"), ("in 2 days in the morning", "2026-12-30T09:00"),
    ("in 2 days", "2026-12-30T14:30"), ("in 20 minutes to take a 10 minute break", "2026-12-28T14:50"), ("in a few minutes", "2026-12-28T14:35"),
    ("on the 5th to pay rent", "2027-01-05T09:00"), ("on the 29th at 3pm", "2026-12-29T15:00"),
    ("in 30s", "2026-12-28T14:30"), ("in 5m to stretch", "2026-12-28T14:35"), ("in 10m about the oven", "2026-12-28T14:40"), ("in 30m to leave by 5", "2026-12-28T15:00"),
    ("in 1h 30m to leave by 5", "2026-12-28T16:00"), ("buy a dress in 80s style on Friday", "2027-01-01T09:00"),
    ("on the 21st March", "2027-03-21T09:00"), ("on the 14th February at 3pm", "2027-02-14T15:00"), ("on March the 21st", "2027-03-21T09:00"),
    ("on the 2nd of June", "2027-06-02T09:00")])
def test_days_from_now_and_days_of_the_month(words, when):
    assert la.when_in(words, AFTERNOON).isoformat(timespec="minutes") == when
    assert la.when_in("on the 3rd floor", AFTERNOON) is None
    assert la.when_in("on the 31st", dt.datetime(2026, 11, 28, 9)).date() == dt.date(2026, 12, 31)


def test_a_reminder_says_what_it_could_not_do():
    remind = lambda words: la.steps({"do": "reminder", "text": "clean", "when": ""}, words, AFTERNOON)        # noqa: E731
    assert remind("remind me this weekend to clean") == remind("remind me later to clean") == "When exactly?"
    assert remind("remind me to clean")[0].args == {"title": "Clean"}
    assert remind("remind me every day at 9 to clean")[0].done.startswith("I can't repeat a reminder")
    report = lambda words: la.steps({"do": "reminder", "text": "Send weekly report", "when": ""}, words, AFTERNOON)        # noqa: E731
    assert report("remind me to send my weekly report")[0].done == "Added to your reminders."
    assert report("remind me to send my weekly report at 5")[0].done == "I'll remind you at 5 PM."
    assert remind("remind me on the 10th floor to clean")[0].args == {"title": "Clean"}


def test_the_days_they_ask_about_are_the_days_they_hear():
    def read(words, result):
        plan = la.steps({"do": "calendar", "action": "read", "title": "", "when": ""}, words, AFTERNOON)
        return plan if isinstance(plan, str) else plan[0].tell(result)
    today = "9:30 AM: Dentist; 4:00 PM: Call"
    assert read("do I have any meetings this morning", today) == "9:30 AM, Dentist."
    assert read("am I free this afternoon", today) == "4 PM, Call." and "Nothing" in read("anything this evening", today)
    assert read("good morning, what's on my calendar today", today) == read("good morning, what's on my calendar", today) \
        == "9:30 AM, Dentist. 4 PM, Call."
    assert read("read my agenda for the evening", today) == "Nothing on your calendar in the evening."
    week = "Mon 9:30 AM: Dentist; Tue 10:00 AM: Gym; Tue 4:00 PM: Call"
    assert read("do I have anything on the 29th", week) == "10 AM, Gym. 4 PM, Call." and read("what's on tomorrow morning", week) == "10 AM, Gym."
    assert "Tuesday 10 AM, Gym" in read("what do I have in the next few days", week)
    assert "from today on" in read("what did I have yesterday", today)
    assert "two weeks" in read("what's on my calendar this month", today) and "two weeks" in read("and next month", today)


def test_the_volume_in_words(monkeypatch):
    from mint.app import instant
    monkeypatch.setattr(la, "_volume_now", lambda: 40)
    monkeypatch.setattr(instant, "_volume_now", lambda: 40)
    monkeypatch.setattr(instant, "just_did", lambda *_a: False)
    level = lambda words: la.steps({"do": "set_volume", "level": 2}, words)         # noqa: E731
    assert level("increase the volume by ten")[0].args == {"level": 50} and level("turn the volume up 2 notches")[0].args == {"level": 52}
    assert level("volume to thirty")[0].args == {"level": 30} and level("turn it up to eighty")[0].args == {"level": 80}
    assert level("turn the volume up 10")[0].args == {"level": 50} and level("volume down 10")[0].args == {"level": 30}
    assert level("turn it up 80")[0].args == {"level": 80} and level("turn it up to 20")[0].args == {"level": 20}
    assert level("sube el volumen")[0].args["level"] > 40 > level("baisse le son")[0].args["level"]
    assert level("what is this noise, turn it down")[0].args["level"] < 40 and level("don't mute, just lower it")[0].args["level"] in range(1, 40)
    assert isinstance(level("can you hear me"), str)
    assert level("I can barely hear it")[0].args["level"] > 40 and level("reduce the volume by half")[0].args == {"level": 20}
    assert level("I can't hear it")[0].args["level"] > 40
    assert level("what's the volume") == "The volume is 40." and level("don't turn the volume up") == "Okay, I'll leave it."


@pytest.mark.parametrize("words, does", [
    ("what timers do I have", "get_status"), ("how much time is left", "get_status"), ("how's my timer doing", "get_status"),
    ("I don't need the timer anymore", "cancel"), ("set a timer", "For how long?"), ("set a timer until 5", 150)])
def test_only_a_length_starts_a_timer(words, does):
    """The small model answers "timer, 10 minutes" to all of these."""
    plan = la.steps({"do": "timer", "minutes": 10}, words, AFTERNOON)
    assert plan == does if isinstance(plan, str) else does in (plan[0].tool, plan[0].args.get("minutes"), *plan[0].args)


def test_a_search_for_a_timer_is_a_search():
    assert la.quick("how much time is left")[0].tool == "get_status"
    assert la.quick("search youtube for 10 minute timer") is None and la.quick("google 5 minute timer") is None
    assert la.steps({"do": "reminder", "text": "call Bob", "when": ""}, "remind me to call Bob after lunch", AFTERNOON) == "When exactly?"


def test_a_timer_does_not_promise_what_it_cannot_do():
    """It rings, and that is all: "pause the music" was its name, and nothing was paused."""
    for then in ("when it's done set a 5 minute break timer", "when it's done check my email", "after that a 5 minute break timer",
                 "pause the music when it ends", "when it ends pause the music", "email Sam when it's done"):
        call, = la.quick(f"set a timer for 30 minutes and {then}")
        assert call.args == {"minutes": 30} and "can't do the rest" in call.done
    pills, = la.steps({"do": "timer", "minutes": 3}, "set a timer for 10 minutes to stretch and take my pills")
    assert pills.args == {"minutes": 10, "label": "stretch and take my pills"}


@pytest.mark.parametrize("todo", ["study and take notes", "focus and write emails", "relax and take a 5 minute walk", "revise and read 2 chapters",
                                  "rest and order dinner", "study and make notes", "journal and make a list", "focus and stop checking email"])
def test_what_the_user_will_do_is_not_done_by_mint(todo):
    assert la.apart(f"set a timer for 20 minutes to {todo}") is None
    assert la.steps({"do": "timer", "minutes": 3}, f"set a timer for 20 minutes to {todo}")[0].args["minutes"] == 20


def test_three_requests_in_one_sentence():
    calls, left = la.apart("cancel the timer and set a new one for 10 minutes and open Slack")
    assert [c.args for c in calls] == [{"cancel": True}, {"minutes": 10}] and left == ["open Slack"]
    calls, left = la.apart("stop the music, set a timer for 5 minutes and open Slack")
    assert [c.args for c in calls] == [{"minutes": 5}] and left == ["stop the music", "open Slack"]


@pytest.mark.parametrize("words, minutes", [("set a timer for five minutes no wait ten", 10), ("set a timer for 5 minutes, make it ten", 10),
                                            ("set a timer for ten minutes, sorry, fifteen", 15), ("set a timer for 5 minutes, no rush", 5), ("set a timer for twelve minutes", 12),
                                            ("timer for eighteen minutes", 18),
                                            ("set a timer for 5 minutes and one more", 5)])
def test_a_corrected_length_in_words(words, minutes):
    assert [call.args for call in la._new_timers(words)] == [{"minutes": float(minutes)}]


# --- Mint's own version: the updater knows, the model doesn't (28 Dec) ----------------------------------------------

@pytest.mark.parametrize("words, action", [
    ("Update yourself to the newest version now", "install"), ("check for a new version of Mint and install it", "install"),
    ("are you up to date?", "check"), ("what version are you", "check"), ("Mint, any updates for you?", "check"),
    ("is a newer Mint out", "check"), ("aktualisiere dich bitte", "install"), ("mets-toi à jour", "install"),
    ("Hey Mint, aktualisiere dich", "install"), ("Hey Mint, bist du aktuell?", "check"), ("Hey Mint, any updates for you?", "check"),
    ("¿qué versión tienes?", "check"), ("khud ko update karo", "install"), ("खुद को अपडेट करो", "install"),
    ("Aktualisiere dich, bitte.", "install"), ("Actualízate, por favor.", "install"), ("Mets-toi à jour, s'il te plaît.", "install"),
    ("Aggiornati, per favore.", "install"), ("खुद को अपडेट करो।", "install"), ("आपका वर्जन क्या है।", "check"),
    ("check for updates", "check"), ("is there an update?", "check"), ("Mint, are there any new updates", "check"), ("what's your version", "check"),
    ("which version do you have?", "check"), ("check for updates and install it", "install"), ("is there an update? install it", "install"),
    ("bitte aktualisiere dich", "install"), ("por favor actualízate", "install"), ("kripya khud ko update karo", "install")])
def test_its_own_version_is_looked_up(words, action):
    call, = la.quick(words)
    assert (call.tool, call.args) == ("update", {"action": action})


@pytest.mark.parametrize("words", [
    "update my shopping list with milk", "update me on the news", "what version of macOS do I have", "is Chrome up to date",
    "update all my apps", "is my Mac up to date", "any updates on the match", "get the latest version of Firefox", "what's new",
    "don't update yourself", "write a note: buy milk and update Mint", "add milk to my list and update Mint",
    "remind me to call Sam, then update yourself", "open Safari and what version are you", "what's the weather, and is Mint up to date",
    "do you have any updates for Mint Mobile", "any updates?", "check for updates to my order", "check for updates and add milk to my list",
    "what's the latest version of Linux Mint"])
def test_other_updates_are_not_mints_own(words):
    got = la.quick(words)
    assert got is None or isinstance(got, str) or got[0].tool != "update"


@pytest.mark.parametrize("say, looks", [
    ("I am already the newest version.", True), ("I have updated myself.", True), ("Je suis à jour.", True), ("Ja, ich bin aktuell.", True),
    ("The latest version of Mint is 1.2.0.", True), ("Chrome is up to date.", False), ("I'm fine, thanks!", False),
    ("I'm up to date, Boss!", True), ("I am already on the latest version, 1.15.", True), ("I'm running the latest version 1.15.", True),
    ("I'm sure Chrome is the latest version.", False), ("I am not sure Safari is up to date.", False), ("I'm happy your phone is up to date.", False),
    ("The latest version of Mint Mobile costs $15.", False), ("In French you say: je suis à jour.", False), ("I'm not up to date.", False),
    ("I'm up to date on your emails.", False), ("I have updated your list.", False), ("The latest version of macOS is 27.", False)])
def test_a_model_that_says_mint_is_the_newest_is_not_believed(say, looks):
    got = la.steps({"do": "answer", "say": say}, "so you have the newest version, right")
    assert (got[0].tool, got[0].args) == ("update", {"action": "check"}) if looks else got == say


@pytest.mark.parametrize("words, say", [
    ("How do you say 'I'm up to date' in French?", "Je suis à jour."), ("translate i am up to date into German", "Ich bin aktuell."),
    ("how do I reply that I have the newest version of my app", "I'm on the latest version."),
    ("what should I text my boss, I finished all my emails", "Text him: I am all up to date."), ("how are you with the news today", "I'm up to date."),
    ("what's the latest version of Linux Mint", "The latest version of Mint is 22.1."), ("any updates on the match", "No new updates, it's still 1-1."),
    ("any updates?", "No updates yet, the job is still running."), ("any updates?", "No updates so far; Sam hasn't replied."),
    ("do you have any updates", "Still downloading your video, no new updates."), ("any updates?", "No new updates. The job is still running."),
    ("any updates?", "No updates from Sam."), ("any updates?", "There are no updates on your order."), ("any updates?", "I haven't checked yet."),
    *(("any updates?", say) for say in (
        "Not yet, it's still running.", "No, not yet.", "No updates yet, it's still running.", "Nothing yet, I'm still on it.", "No, still running, Boss.",
        "No, you have nothing on today.", "Nothing new, you're all set for today.", "I have not checked yet.", "The latest is that it's still running.",
        'No, "Build the deck" is still running.', "No, it isn't done yet.", "Still no updates, it's still running.", "It's running the latest report.", "Nothing new.", "Not right now.")),
    ("what does the update window show", 'It shows "Mint is up to date".')])
def test_words_wanted_for_something_else_stay(words, say):
    assert la.steps({"do": "answer", "say": say}, words) == say


@pytest.mark.parametrize("words, say", [
    *(("any updates?", say) for say in (
        "I'm on the latest version.", "I am up to date.", "You're on the latest version.", "No, I'm already on the newest version.",
        "Hey Mint is up to date.", "Nope, I'm up to date!", "No updates. You're up to date.", "No new updates, I'm on the latest version.",
        "No updates are available.", "There aren't any new updates.", "No, there isn't a new update.", "No updates.", "No updates found.", "I don't see any updates.", "I haven't found any updates.", "You're on the latest.", "You have the latest, Boss.", "Currently running the latest version.",
        "Still no updates.", "There are still no updates.", "There's nothing newer.", "No updates yet.", "No new versions.", "There are no updates available for Hey Mint.",
        "No, there are no updates. Everything is fine.", "No updates are available at this moment.", "I checked and there are no updates.",
        "No, there's no newer version.", "No updates, Boss. You're all set.")),
    ("any updates?", "Everything is up to date."), ("any new updates", "No, there are no updates available."),
                                        ("get the latest version", "You are on the latest version."), ("so what version are you now, tell me", "I'm up to date.")])
def test_no_updates_without_a_look_is_not_believed(words, say):
    got, = la.steps({"do": "answer", "say": say}, words)
    assert (got.tool, got.args) == ("update", {"action": "check"})


def test_only_what_the_updater_says_is_told():
    call, = la.quick("update yourself")
    assert call.tell('Downloading Hey Mint 9.9.9; it installs itself as soon as Mint is idle. Tell the user in one short line - e.g. "x".') \
        == "Downloading Hey Mint 9.9.9; it installs itself as soon as Mint is idle."
    assert call.tell("Couldn't check for updates: <urlopen error [Errno 8] nodename>") == "I couldn't check for updates. Is this Mac online?"
    assert call.tell("Couldn't check for updates: <urlopen error> I'll keep trying; it installs itself once it's downloaded and Mint is idle.") \
        == "I couldn't check for updates. Is this Mac online? I'll keep trying, and install it when I can."
    assert call.tell("Hey Mint 9.9.9 is the newest version.") == "Hey Mint 9.9.9 is the newest version."
