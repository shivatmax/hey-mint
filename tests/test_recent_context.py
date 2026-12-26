# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Short-term working context (core/recent.py) and the router that uses it: follow-ups need no model, a request
about the user's own files never goes to the web or a sub-agent, and listings carry real names and titles."""
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's tools import macOS frameworks")

from mint.core import recent  # noqa: E402
from mint.tools import diet as tool_diet  # noqa: E402
from mint.tools import harness, router  # noqa: E402
from mint.tools import registry as tools  # noqa: E402


def _label(route) -> list[str]:
    return [tool_diet.FAMILIES[g].get("label", g) for g in route.groups]


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    tool_diet.reset()
    tool_diet._on = True
    tool_diet.live_tools(tools.tools())
    router.reset()
    recent.reset()

    def no_network(*a, **k):
        raise AssertionError("the router asked a model")
    monkeypatch.setattr(router, "_by_jev", no_network)
    monkeypatch.setattr(router, "_by_gemini", no_network)
    monkeypatch.setattr(router, "mode", lambda: "gemini")
    yield
    router.reset()
    recent.reset()
    tool_diet.reset()


MOVIES = ["Hot Fuzz, 2007, 720p", "Superbad, 2007, 720p", "Kick-Ass, 2010, 720p"]


def _listed():
    recent.note_listing("~/Downloads/Media/Movies", MOVIES, "Movies", 14)
    recent.note_groups([next(f for f, i in tool_diet.FAMILIES.items() if i.get("label") == "files")])


@pytest.mark.parametrize("text", [
    "I just want to recommend from my local movies",
    "give me three in order and why",
    "open it",
    "which of those is the shortest",
])
def test_followups_decide_without_a_model_and_stay_on_files(text):
    _listed()
    recent.is_followup("recommend from my local movies")      # the step before: bare ranking asks continue it
    router.by_words("warm the guide texts")      # the first call reads them from disk
    took = []
    for _ in range(5):                           # the quickest of five: a wait in the router is in every one of them
        started = time.monotonic()
        found = router.route(text)                   # a model call would raise
        took.append(time.monotonic() - started)
    assert min(took) < 0.3
    assert _label(found)[0] == "files"
    for banned in ("sub-agents", "web, browser and websites", "chat apps"):
        assert banned not in _label(found)
    assert found.source in ("context", "words")


def test_old_bad_route_local_recommendation_does_not_reach_sub_agents():
    # Seen 9 Dec: 'Tell me the name and order, give me three recommendations' -> sub-agents + web_answer x20.
    _listed()
    assert "sub-agents" not in _label(router.route("Tell me the name. And order also. Give me three "
                                                    "recommendations in the order. And why?"))


def test_asking_for_the_web_still_gets_it():
    _listed()
    assert recent.wants_online("search the web for reviews of those")
    assert "web, browser and websites" in _label(router.route("search the web for reviews of those"))


def test_without_context_a_clear_request_needs_no_model():
    assert _label(router.route("find the PDF I downloaded yesterday"))[0] == "files"
    assert router.route("how are you").groups == []


def test_my_files_request_keeps_files_present(monkeypatch):
    _words_only(monkeypatch)
    assert "files" in _label(router.route("find where my movies are stored"))


def test_context_expires():
    recent.note_listing("~/x", ["a.txt"], "x", 1)
    recent._state["listing"]["at"] -= recent.MAX_AGE + 1
    assert recent.listing() is None and recent.snapshot() == ""


def test_snapshot_names_the_listing_and_forbids_a_web_search():
    _listed()
    recent.note_opened("~/Downloads/Media/Movies")
    text = recent.snapshot()
    assert "Hot Fuzz, 2007" in text and "14 items" in text and "Last opened: ~/Downloads/Media/Movies" in text
    assert "do not search the web" in text


def test_folder_listing_has_real_names_titles_sizes_and_notes_itself(tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "_resolve", lambda raw, must_exist=True: (tmp_path, ""))
    (tmp_path / "Hot.Fuzz.2007.720p.BluRay.mkv").write_bytes(b"x" * 10)
    (tmp_path / "notes.txt").write_text("hi")
    answer = harness.find_files({"folder": str(tmp_path)})
    assert "Hot.Fuzz.2007.720p.BluRay.mkv" in answer and "Hot Fuzz, 2007, 720p" in answer
    assert "notes.txt" in answer and "10 bytes" in answer
    assert "Hot Fuzz, 2007, 720p" in recent.snapshot()
    assert recent.listing()["total"] == 2


@pytest.mark.parametrize("name,title", [
    ("Hot Fuzz (2007) Dual Audio {Hindi-English} 720p (10bit) Bluray ESub [BollyFlix].mkv", "Hot Fuzz, 2007, 720p"),
    ("21.Jump.Street.2012.720p.BluRay.x264.mkv", "21 Jump Street, 2012, 720p"),
    ("video.mp4", ""),
])
def test_media_title_from_release_names(name, title):
    assert harness._media_title(Path(name)) == title


# --- audit round: context only ever ADDS; words decide alone only when clearly ahead ----------------------------

def _words_only(monkeypatch):
    """The model is unreachable (raises): whatever comes back is the word match plus the recent context."""
    def down(*a, **k):
        raise RuntimeError("offline")
    monkeypatch.setattr(router, "_by_gemini", down)
    monkeypatch.setattr(router, "_by_jev", down)


JOBS = [
    ("send it to Sam on WhatsApp", "chat apps"),
    ("post that on Slack", "chat apps"),
    ("message my team that I'm late", "chat apps"),
    ("ask ChatGPT about it", "ChatGPT and Claude apps"),
    ("send those files to my mom on telegram", "chat apps"),
    ("find the best laptop on amazon", "web, browser and websites"),
    ("what is the weather there", "web, browser and websites"),
    ("upload my resume to the website", "web, browser and websites"),
    ("open my Chrome", "web, browser and websites"),
    ("go to my gmail inbox in the browser", "web, browser and websites"),
    ("text my mom that I am coming", "chat apps"),
    ("browse to nytimes.com and read the top story", "web, browser and websites"),
    ("open chrome and go to youtube", "web, browser and websites"),
]


@pytest.mark.parametrize("text,label", JOBS)
@pytest.mark.parametrize("with_listing", [True, False])
def test_the_group_that_does_the_job_is_never_dropped(monkeypatch, text, label, with_listing):
    _words_only(monkeypatch)
    if with_listing:
        _listed()
    assert label in _label(router.route(text))


def test_context_only_adds_files_and_keeps_every_other_group():
    _listed()
    found = _label(router.route("send it to Sam on WhatsApp"))
    assert "chat apps" in found and "files" in found


def test_an_unclear_request_asks_the_model_and_uses_its_answer(monkeypatch):
    asked = []
    web = next(f for f, i in tool_diet.FAMILIES.items() if i.get("label") == "web, browser and websites")
    monkeypatch.setattr(router, "_by_gemini", lambda request: asked.append(request) or [web])
    found = router.route("open chrome and go to youtube")
    assert asked and found.groups == [web] and found.source == "gemini"


@pytest.mark.parametrize("text", ["set a timer for five minutes", "remind me in one hour", "set an alarm for seven",
                                  "turn the volume up more", "send an email to Sam"])
def test_unrelated_requests_are_not_followups(text):
    _listed()
    assert not recent.is_followup(text)
    assert "files" not in _label(router.route(text))


def test_snapshot_only_reaches_a_context_pack_for_a_followup_or_the_files_group():
    from mint.tools import extra
    _listed()
    assert "Recent context" not in extra._gather_context("set a timer for five minutes", False)[0]
    assert "Recent context" in extra._gather_context("open the first one", False)[0]
    web = tool_diet.find_for_request("browser", request="go to the website and read the top story")
    assert "Recent context" not in web


# --- the user's own phrasings, right after opening the movies folder --------------------------------------------

def _movies_folder():
    recent.note_listing("~/Downloads/Media/Movies", MOVIES, "Movies", 14, kind="video")
    recent.note_groups([next(f for f, i in tool_diet.FAMILIES.items() if i.get("label") == "files")])


@pytest.mark.parametrize("text", [
    "Tell me brief about which movie I can watch, I want a fun comedy action movie",
    "Recommend a fun comedy action movie I can watch",
    "which film should I put on tonight",
    "which videos in there are good for a rainy evening that is long enough to fill the whole afternoon",
])
def test_a_request_about_what_the_folder_holds_is_about_the_listing(monkeypatch, text):
    _words_only(monkeypatch)
    _movies_folder()
    assert recent.is_followup(text)
    assert "files" in _label(router.route(text))
    from mint.tools import extra
    assert "Hot Fuzz" in extra._gather_context(text, False)[0]


@pytest.mark.parametrize("kind,word", [("audio", "Play me a song"), ("image", "show the best photo"),
                                       ("video", "pick a film")])
def test_folder_kind_and_plural_stems_match(kind, word):
    recent.note_listing("~/x", ["a"], "Stuff", 3, kind=kind)
    assert recent.is_followup(word)


def test_plural_titles_match_singular_requests():
    recent.note_listing("~/Music", ["a"], "Songs", 3)
    assert recent.is_followup("which song is the shortest")


def test_a_timer_is_still_not_about_the_movies():
    _movies_folder()
    assert not recent.is_followup("set a timer for five minutes")
    assert not recent.is_followup("remind me to call the dentist tomorrow morning and then book a table for two")


def test_text_my_mom_falls_back_to_chat_apps_alone(monkeypatch):
    _words_only(monkeypatch)
    assert _label(router.route("text my mom that I am coming")) == ["chat apps"]


# --- round 3: context never displaces a chosen group, and the topic match is tight -----------------------------

NEVER_DISPLACED = [("video", "show me my emails"), ("video", "show me my calendar for today"),
                   ("video", "show me my reminders"), ("video", "show me what is on my screen"),
                   ("video", "send an email to Sam about the movie night"),
                   ("doc", "summarize the meeting"), ("doc", "what meetings do I have today")]


@pytest.mark.parametrize("kind,text", NEVER_DISPLACED)
def test_context_never_displaces_a_chosen_group(monkeypatch, kind, text):
    _words_only(monkeypatch)
    plain = set(router.route(text).groups)
    router.reset()
    recent.reset()
    recent.note_listing("~/Downloads/Media/Movies", MOVIES, "Movies", 14, kind=kind)
    recent.note_groups([next(f for f, i in tool_diet.FAMILIES.items() if i.get("label") == "files")])
    assert plain <= set(router.route(text).groups)


def test_a_model_answer_is_not_displaced_either(monkeypatch):
    names = list(tool_diet.FAMILIES)
    chosen = names[:3]
    monkeypatch.setattr(router, "_by_gemini", lambda request: list(chosen))
    recent.note_listing("~/x", ["a"], "Movies", 3, kind="video")
    recent.note_groups([next(f for f, i in tool_diet.FAMILIES.items() if i.get("label") == "files")])
    found = router.route("do the blorp with the zorb please")
    assert set(chosen) <= set(found.groups)


@pytest.mark.parametrize("text", [
    "show me the weather", "show me the latest news about Apple", "what time is it",
    "schedule a meeting with Anna", "tell codex to watch the build", "set a timer for the movie",
    "text Sam about the movie", "text mom the list", "send Sam the report on the movie night",
])
def test_generic_words_do_not_make_a_followup(text):
    recent.note_listing("~/Documents", ["Meeting notes", "Report 2026", "Paper draft"], "Documents", 5, kind="doc")
    assert not recent.is_followup(text)
    recent.reset()
    _movies_folder()
    assert not recent.is_followup(text)


@pytest.mark.parametrize("text", [
    "Tell me brief about which movie I can watch, I want a fun comedy action movie",
    "Recommend a fun comedy action movie I can watch",
])
def test_the_users_phrasings_stay_followups(text):
    _movies_folder()
    assert recent.is_followup(text)


# --- round 4: titles from real file names, and choosing asks without a kind noun --------------------------------

NAMES = ["The Dark Knight.mkv", "Hot Fuzz Dual Audio 720p BollyFlix.mkv", "Heat.mkv", "Alien.mkv", "Up.mkv",
         "Invoice March.pdf", "Hot Fuzz, 2007, 720p"]


@pytest.mark.parametrize("text", [
    "open the dark knight", "play hot fuzz", "play Heat", "open alien", "open invoice march", "how long is hot fuzz",
    "which one should I watch tonight", "what should I watch", "I want something funny to watch",
    "what's the best one", "pick one for me",
])
def test_titles_from_file_names_and_choosing_asks_are_followups(text):
    recent.note_listing("~/Downloads/Media/Stuff", NAMES, "Stuff", 14, kind="")
    recent.note_groups([next(f for f, i in tool_diet.FAMILIES.items() if i.get("label") == "files")])
    assert recent.is_followup(text)


@pytest.mark.parametrize("text", [
    "set up the printer", "set up a timer for five minutes", "what time is it", "show me the weather",
    "text mom the list", "schedule a meeting with Anna", "tell codex to watch the build",
    "tell Sam to watch the kids", "pick up milk on the way home", "is the alien movie on tv tonight online",
])
def test_short_titles_and_asks_do_not_overreach(text):
    recent.note_listing("~/Downloads/Media/Stuff", NAMES, "Stuff", 14, kind="")
    assert not recent.is_followup(text)


# --- round 5: release-name prefixes and two-letter titles --------------------------------------------------------

PREFIXED = ["[YTS.MX] Heat (1995) 1080p.mkv", "[YTS.MX] The Dark Knight (2008) 1080p.mkv",
            "www.TamilBlasters.cc - Hot Fuzz (2007) 720p.mkv", "Up (2009).mp4"]


def _prefixed_listing(monkeypatch=None, tmp_path=None):
    names = [harness._listed(Path(n)) for n in PREFIXED]
    recent.note_listing("~/Downloads/Media/Stuff", names, "Stuff", 4, kind="")


@pytest.mark.parametrize("text", ["play heat", "play the dark knight", "play hot fuzz", "play up", "watch up",
                                  "open the dark knight"])
def test_release_prefixes_and_two_letter_titles_match(text):
    _prefixed_listing()
    assert recent.is_followup(text)


@pytest.mark.parametrize("text", ["set up the printer", "pick up milk", "look up the weather in Paris",
                                  "give up on that", "speak up please", "show up at nine", "wake up at seven"])
def test_phrasal_up_is_not_the_movie(text):
    _prefixed_listing()
    assert not recent.is_followup(text)


def test_media_title_drops_prefixes():
    assert harness._media_title(Path("[YTS.MX] Heat (1995) 1080p.mkv")) == "Heat, 1995, 1080p"
    assert harness._media_title(Path("www.TamilBlasters.cc - Hot Fuzz (2007) 720p.mkv")) == "Hot Fuzz, 2007, 720p"


# --- round 6: bracket titles, dotted titles, pronoun-like short titles -----------------------------------------------

@pytest.mark.parametrize("name,title", [
    ("[REC] (2007).mkv", "rec"), ("[Se7en] (1995).mkv", "se7en"), ("[REC] 2 (2009).mkv", "rec 2"),
    ("[YTS.MX] Heat (1995) 1080p.mkv", "heat"), ("Mad.Max - Fury.Road.2015.mkv", "mad max - fury road"),
    ("Star.Wars - A New Hope (1977).mkv", "star wars - a new hope"), ("Mr.Bean - Holiday.mkv", "mr bean - holiday"),
    ("Spider.Man - Homecoming.mkv", "spider man - homecoming"), ("Dr.No - 1962.mkv", "dr no"),
    ("www.TamilBlasters.cc - Hot Fuzz (2007) 720p.mkv", "hot fuzz"), ("Site.com - 1917 (2019).mkv", "1917"),
])
def test_title_reading_keeps_bracket_and_dotted_titles(name, title):
    assert recent._title(name) == title


def test_media_title_keeps_bracket_and_dotted_titles():
    assert harness._media_title(Path("[Se7en] (1995).mkv")) == "Se7en, 1995"
    assert harness._media_title(Path("Mad.Max - Fury.Road.2015.mkv")).startswith("Mad Max - Fury Road, 2015")


@pytest.mark.parametrize("text", ["play us a song", "read about us on the website", "watch us", "send me a note",
                                  "open it", "watch me dance", "play it again"])
def test_pronoun_like_titles_need_a_kind_noun(text):
    recent.note_listing("~/Stuff", ["Us (2019).mkv", "Me (2020).mkv", "It (2017).mkv"], "Stuff", 3)
    assert recent.is_followup(text) == (text in ("open it", "play it again"))   # "it" as an object is a reference


@pytest.mark.parametrize("text", ["play the movie us", "watch the film me"])
def test_pronoun_like_titles_match_with_a_kind_noun(text):
    recent.note_listing("~/Stuff", ["Us (2019).mkv", "Me (2020).mkv"], "Stuff", 2)
    assert recent.is_followup(text)


def test_two_letter_titles_must_end_the_request():
    recent.note_listing("~/Stuff", ["Up (2009).mkv"], "Stuff", 1)
    assert recent.is_followup("play up") and recent.is_followup("watch up the movie")
    assert not recent.is_followup("play up the volume please")


# --- round 7: numeric titles ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("name,title", [
    ("[YTS.MX] 300 (2006).mkv", "300"), ("[YTS.MX] 21 (2008).mkv", "21"), ("[YTS.MX] 1917 (2019).mkv", "1917"),
    ("www.1TamilMV.cc - 1917 (2019).mkv", "1917"), ("www.site.in - 2012 (2009).mkv", "2012"),
    ("[REC] (2007).mkv", "rec"), ("[YTS.MX] 1917 1080p.mkv", "1917"),
])
def test_numeric_titles_lose_their_release_prefix(name, title):
    assert recent._title(name) == title


@pytest.mark.parametrize("name,shown", [
    ("[YTS.MX] 300 (2006).mkv", "300, 2006"), ("[YTS.MX] 1917 (2019).mkv", "1917, 2019"),
    ("www.1TamilMV.cc - 1917 (2019).mkv", "1917, 2019"), ("www.site.in - 2012 (2009).mkv", "2012, 2009"),
])
def test_media_title_for_numeric_titles(name, shown):
    assert harness._media_title(Path(name)) == shown


@pytest.mark.parametrize("text", ["play 300", "open 21", "play 1917", "watch 2012"])
def test_numeric_titles_are_followups(text):
    names = [harness._listed(Path(n)) for n in ("[YTS.MX] 300 (2006).mkv", "[YTS.MX] 21 (2008).mkv",
                                                "[YTS.MX] 1917 (2019).mkv", "www.site.in - 2012 (2009).mkv")]
    recent.note_listing("~/Stuff", names, "Stuff", 4)
    assert recent.is_followup(text)
    assert not recent.is_followup("play yts mx")


# --- round 8: the user's real folder ----------------------------------------------------------------------------------

REAL = ["Hot Fuzz (2007) Dual Audio {Hindi-English} 720p (10bit) Bluray ESub [BollyFlix].mkv",
        "21.Jump.Street.2012.720p.BluRay.x264.(English With Subtitles).Vegamovies.NL.mkv",
        "Kick-Ass (2010) English 720p BluRay 1GB ESub [BollYFlix].mkv",
        "Scott Pilgrim Vs The World (2010) Dual Audio {Hindi-English} 720p BluRay ESubs [BollyFlix].mkv",
        ".DS_Store", "video.mp4"]


def _real_folder():
    paths = [Path(n) for n in REAL]
    recent.note_listing("~/Downloads/Media/Movies", [harness._listed(p) for p in paths], "Movies", len(paths),
                        harness._folder_kind(paths))
    recent.note_groups([next(f for f, i in tool_diet.FAMILIES.items() if i.get("label") == "files")])


@pytest.mark.parametrize("text", [
    "Tell me. The name. And order also. Like give me three recommendation in the order. And why?",
    "give me three recommendations", "rank them for me", "top 3 please", "give me the top five and why",
])
def test_ranking_asks_after_a_followup_are_followups(text):
    _real_folder()
    assert recent.is_followup("I just want to recommend from my local movies")      # the step before
    assert recent.is_followup(text)


@pytest.mark.parametrize("text", [
    "rank the cities by population", "give me three ideas for dinner", "top 5 songs this week",
    "give me 3 reasons to learn python", "what are the top five restaurants near me", "give me two options for a gift",
    "in order to fix this, restart the router", "give me three recommendations for a laptop",
    "rank the best pizza places", "give me 5 names for my dog", "put the meeting in order", "top 3 stocks today",
    "give me the top 3 headlines", "the biggest city in Europe",
])
def test_bare_ranking_phrases_are_not_followups_without_continuity(text):
    _real_folder()
    assert not recent.is_followup(text)


def test_the_users_two_step_sequence_and_the_same_ask_later():
    _real_folder()
    storm = "Tell me. The name. And order also. Like give me three recommendation in the order. And why?"
    assert not recent.is_followup(storm)
    assert recent.is_followup("I just want to recommend from my local movies")
    assert recent.is_followup(storm)
    recent._state["followup_at"] -= 300                     # five minutes later
    assert not recent.is_followup(storm)


def test_ranking_that_names_the_listing_needs_no_continuity():
    _real_folder()
    assert recent.is_followup("rank those by year") and recent.is_followup("which of those is the shortest")


@pytest.mark.parametrize("text", ["play kick ass", "play Kick-Ass", "play scott pilgrim", "play 21 jump street",
                                  "open hot fuzz"])
def test_hyphens_and_title_prefixes_match(text):
    _real_folder()
    assert recent.is_followup(text)


def test_dotfiles_are_not_listed_or_titles():
    _real_folder()
    assert "ds store" not in " ".join(recent.listing()["names"]).lower()
    assert recent.listing()["kind"] == "video"
    assert harness._folder_kind([Path(".DS_Store"), Path(".a.txt"), Path("x.mkv")]) == "video"
    assert not recent.is_followup("play ds store")


def test_dotfiles_are_left_out_of_a_listing(tmp_path):
    (tmp_path / ".DS_Store").write_bytes(b"x")
    (tmp_path / "Heat (1995).mkv").write_bytes(b"x")
    assert ".DS_Store" not in harness._listing([tmp_path / ".DS_Store", tmp_path / "Heat (1995).mkv"], 10)


@pytest.mark.parametrize("text", ["what time is it", "show me the weather", "set a timer for five minutes",
                                  "text mom the list", "give me three minutes", "play the dark ages"])
def test_real_folder_negatives(text):
    _real_folder()
    assert not recent.is_followup(text)


def test_continuity_is_one_hop_and_not_for_another_topic():
    _real_folder()
    assert recent.is_followup("I just want to recommend from my local movies")
    assert recent.is_followup("give me three recommendations in the order")           # continues it: one hop
    recent._state["followup_at"] -= 120
    assert not recent.is_followup("give me three ideas for dinner")                   # for another topic
    # the chain does not extend itself: the continuity-only answer above did not re-stamp the window
    recent._state["followup_at"] = None
    assert recent.is_followup("I just want to recommend from my local movies")
    assert recent.is_followup("give me 3 recommendations")
    recent._state["followup_at"] -= 100                                               # 100 s since the real follow-up
    assert recent.is_followup("rank them")                                            # named: re-stamps
    recent._state["followup_at"] -= 100
    assert recent.is_followup("give me three picks")
    recent._state["followup_at"] -= 100                                               # 200 s: the window is over
    assert not recent.is_followup("give me three picks")


def test_a_real_followup_does_not_make_an_unrelated_ask_one():
    _real_folder()
    assert recent.is_followup("which is the longest movie ever")
    assert not recent.is_followup("give me 3 ideas for a gift")
    assert not recent.is_followup("give me three ideas for my dog")


def test_continuity_only_asks_never_chain():
    _real_folder()
    assert recent.is_followup("I just want to recommend from my local movies")
    stamp = recent._state["followup_at"]
    assert recent.is_followup("give me three recommendations in the order")
    assert recent._state["followup_at"] == stamp                                       # not re-stamped


def test_ordering_something_to_buy_is_not_a_reference_to_the_listing():
    from mint.core import recent
    recent.reset()
    recent.note_listing("~/Movies", ["Hot Fuzz, 2007", "Superbad, 2007"], title="Movies", kind="video")
    assert not recent.is_followup("order it on amazon")
    assert not recent.is_followup("order it from uber eats")
    assert recent.is_followup("rank them for me")
