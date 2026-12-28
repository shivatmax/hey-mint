# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""app/local_again.py: words said before the request in front of them was answered."""
import pytest

from mint.app import local_again as again

ALEX = "send a message to Alex"


@pytest.mark.parametrize("before, words, how, then", [
    *[(ALEX, w, "wait", "") for w in ("okay", "Thank you.", "Hmm.", "please", "Yeah, okay.")],
    *[(ALEX, w, "instead", w) for w in ("never mind", "No, stop it.", "don't send it", "scratch that", "actually never mind",
                                        "and don't send it", "stop stop", "No.", "forget about it", "forget it, I'll do it later", "ah forget it", "forget about it for now",
                                        "scrap that", "skip it", "forget I asked", "I changed my mind", "let's not", "no thanks", "never mind, I'll call",
                                        "you know what, forget it")],
    (ALEX, "stop, open Slack instead", "instead", "open Slack"),
    (ALEX, "No, stop. Open Slack instead.", "instead", "Open Slack"),
    (ALEX, "never mind, what's the weather", "instead", "what's the weather"),
    (ALEX, "cancel that and remind me at five to call Sam", "instead", "remind me at five to call Sam"),
    (ALEX, "do not disturb", "both", "do not disturb"),
    ("send a message to", "um", "wait", ""),
    (ALEX, "let's not forget the invoice", "both", "let's not forget the invoice"),
    ("send it tomorrow", "forget that I said tomorrow, say Friday", "together", "send it tomorrow. forget that I said tomorrow, say Friday"),
    ("wake me at five pm", "no, six", "together", "wake me at six pm"),
    ("wake me at five pm", "no, six am", "together", "wake me at six am"),
    (ALEX, "don't worry", "both", "don't worry"),
    (ALEX, "cancel that order", "both", "cancel that order"),
    (ALEX, "and don't forget the photo", "together", f"{ALEX}. and don't forget the photo"),
    ("send a message to Sam saying", "thanks", "together", "send a message to Sam saying thanks"),
    ("reply to Alex with", "No.", "together", "reply to Alex with No."),
    ("send a message to", "never mind", "instead", "never mind"),
    ("remind me to buy 2 tickets tomorrow", "no, at 5", "together", "remind me to buy 2 tickets tomorrow. no, at 5"),
    ("remind me to buy 2 tickets tomorrow", "no, 5", "together", "remind me to buy 5 tickets tomorrow"),
    ("remind me to call flat 12 tomorrow", "no, at 6", "together", "remind me to call flat 12 tomorrow. no, at 6"),
    ("lower the lights in 10 minutes", "no, 5", "together", "lower the lights in 5 minutes"),
    ("open Safari", "no thanks", "instead", "no thanks"),
    (ALEX, "No, to Bob.", "together", f"{ALEX}. No, to Bob."),
    (ALEX, "don't send it to Alex, send it to Bob", "together", f"{ALEX}. don't send it to Alex, send it to Bob"),
    ("open Safari", "No, Chrome", "together", "open Chrome"),
    ("open Safari", "no, not that one", "together", "open Safari. no, not that one"),
    ("set the volume to 30", "no, forty", "together", "set the volume to forty"),
    ("set the volume to 30", "make it twenty five please", "together", "set the volume to twenty five"),
    ("remind me to call Sam tomorrow at 5", "no, at six", "together", "remind me to call Sam tomorrow at six"),
    ("remind me to call Sam at 5 pm", "sorry, 6", "together", "remind me to call Sam at 6 pm"),
    ("remind me to call Sam at 5 pm", "sorry, 6 am", "together", "remind me to call Sam at 6 am"),
    ("move the 3 files into folder 2", "no, 4", "together", "move the 3 files into folder 2. no, 4"),
    (ALEX, "actually, what's the time in Tokyo", "instead", "what's the time in Tokyo"),
    (ALEX, "that I will be late", "together", f"{ALEX} that I will be late"),
    (ALEX, "on Friday at nine", "together", f"{ALEX} on Friday at nine"),
    ("what's the weather", "In London.", "together", "what's the weather In London."),
    ("open the website", "and scroll down", "together", "open the website and scroll down"),
    ("Send a message to.", "Alex Doe saying hello", "together", "Send a message to Alex Doe saying hello"),
    (ALEX, "and then tell me what is on my calendar", "both", "tell me what is on my calendar"),
    (ALEX, "also what is on my calendar", "both", "what is on my calendar"),
    (ALEX, "did you feed the cat", "both", "did you feed the cat"),
    (ALEX, "stop the music", "both", "stop the music"),
    (ALEX, "that's wrong", "both", "that's wrong"),
    ("what is the capital of Peru", "In Notes, make a folder called trips", "both", "In Notes, make a folder called trips"),
    ("who is that email from?", "tell me a joke", "both", "tell me a joke"),
    ("find the file I was working with", "how tall is Everest", "both", "how tall is Everest"),
])
def test_what_the_next_words_are(before, words, how, then):
    assert again.said_again(before, words) == (how, then)


def test_a_curly_apostrophe_is_one_too():
    assert again.said_again(ALEX, "Don\u2019t send it.")[0] == "instead"


@pytest.mark.parametrize("words, then", [("stop", ""), ("Stop.", ""), ("stop the music", ""), ("never mind", ""), ("stop, thanks", ""),
                                         ("Mint, stop. Open Slack instead.", "Open Slack"), ("cancel that, what's the time", "what's the time"),
                                         ("cancel that order", ""), ("stop open Slack", "open Slack")])
def test_what_else_was_asked_with_stop(words, then):
    assert again.after_stop(words) == then
