# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What a small model on this Mac may answer with, and what Mint does with it (local_live.py talks to the model).

A model of two billion weights is good at "which of these fourteen things is meant" and poor at everything around it:
given Mint's 160 tools it says "I've opened it" and opens nothing. So it fills in one short form (FORM: one action,
"answer" among them), and the rest is code: numbers, times and addresses are read from the user's own words, a request
of two parts always goes to the part of Mint that works step by step, and a job's goal is what the user said, never
the model's version of it.

    SYSTEM, FORM         what the model reads, what it must fill in
    quick(words)         an action no model is needed for, or None
    steps(action, words) the action -> [Call(tool, args)], or words to say
"""

from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass, field


@dataclass
class Call:
    tool: str
    args: dict = field(default_factory=dict)
    done: str = ""               # said when it worked; "" = the model says what the result is
    tell: object = None          # ... or a function that makes the words out of the result ("" = the model after all)


_TEXT = {"type": "string"}
ACTIONS = {          # what it is for, and its fields
    "open_app": ("open or switch to one Mac app, nothing more", {"name": _TEXT}),
    "open_site": ("open one website, nothing more. site = its address; browser only if they name one",
                  {"site": _TEXT, "browser": _TEXT}),
    "operate": ("anything to do INSIDE an app or website: search there, write, send, reply, add to cart, press, fill in, "
                "change a value; also when it starts with 'open X and ...'. goal = everything they asked", {"goal": _TEXT}),
    "web_search": ("facts that change or that you may not know: news, prices, scores, products", {"query": _TEXT}),
    "weather": ("weather or temperature; place empty = here", {"place": _TEXT, "when": _TEXT}),
    "play_music": ("play a named song, artist, album or kind of music", {"query": _TEXT}),
    "media": ("music or video playing now", {"action": {"enum": ["play", "pause", "next", "previous"]}}),
    "set_volume": ("sound level 0-100", {"level": {"type": "integer", "minimum": 0, "maximum": 100}}),
    "switch": ("a Mac setting on or off; do_not_disturb = no notifications, keep_awake = the Mac doesn't sleep", {"control": {"enum": ["dark_mode", "wifi", "bluetooth", "do_not_disturb",
                                                               "keep_awake", "night_shift"]}, "on": {"type": "boolean"}}),
    "timer": ("countdown", {"minutes": {"type": "number"}}),
    "reminder": ("remind them of something later. when = in English", {"text": _TEXT, "when": _TEXT}),
    "note": ("write something down", {"text": _TEXT}),
    "calendar": ("read their calendar or add an event. when = in English",
                 {"action": {"enum": ["read", "add"]}, "title": _TEXT, "when": _TEXT}),
    "files": ("find or open their files and folders", {"action": {"enum": ["find", "open"]}, "what": _TEXT}),
    "screen_question": ("a question about what is on the screen now: this page, this error, here", {"question": _TEXT}),
    "answer": ("small talk, general knowledge, sums, translation, when they say not to do something, or to ask for what "
               "is missing", {"say": _TEXT}),
}


def _form(names) -> dict:
    return {"anyOf": [{"type": "object", "properties": {"do": {"const": name}, **ACTIONS[name][1]},
                       "required": ["do", *ACTIONS[name][1]], "additionalProperties": False} for name in names]}


FORM = _form(ACTIONS)
SAY = _form(["answer"])
_EXAMPLES = [
    ("open Firefox", {"do": "open_app", "name": "Firefox"}),
    ("open Reddit", {"do": "open_site", "site": "reddit.com", "browser": ""}),
    ("open Reddit and find the top post about cats", {"do": "operate",
                                                      "goal": "open Reddit and find the top post about cats"}),
    ("sound at 70", {"do": "set_volume", "level": 70}),
    ("stop the music", {"do": "media", "action": "pause"}),
    ("remind me to water the plants tonight", {"do": "reminder", "text": "water the plants", "when": "tonight"}),
    ("put dinner with Jo on Saturday at 8 in", {"do": "calendar", "action": "add", "title": "Dinner with Jo",
                                                "when": "Saturday 8 pm"}),
    ("what does this message say", {"do": "screen_question", "question": "what does this message say"}),
    ("email Jo that I'm on my way", {"do": "operate", "goal": "email Jo that I'm on my way"}),
    ("don't close it", {"do": "answer", "say": "Okay, I'll leave it."}),
    ("set a timer", {"do": "answer", "say": "For how long?"}),
    ("Notes kholo", {"do": "open_app", "name": "Notes"}),
]


def system(name: str = "Mint", now: dt.datetime | None = None, language: str = "") -> str:
    """The same words every time but for the last line: what was read once is not read again."""
    now = now or dt.datetime.now()
    return (f"You are {name}, a voice assistant that runs this Mac. The words come from speech, in any language. Reply "
            "with ONE action as JSON.\n" + "\n".join(f"- {n}: {what}" for n, (what, _) in ACTIONS.items())
            + f"\nIn 'answer' speak {language or 'their language'}, one short sentence, and never claim you did something.\nExamples:\n"
            + "\n".join(f"{said} => {json.dumps(action, ensure_ascii=False)}" for said, action in _EXAMPLES)
            + f"\nNow: {now:%A %-d %B %Y}.")


# --- without the model --------------------------------------------------------------------------------------------

_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
            "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
            "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "a": 1, "an": 1,
            "half an": 0.5,
            "ek": 1, "teen": 3, "paanch": 5, "panch": 5, "das": 10, "dus": 10, "pandrah": 15, "bees": 20, "tees": 30,
            "एक": 1, "दो": 2, "पांच": 5, "दस": 10, "बीस": 20, "तीस": 30,
            "dos": 2, "tres": 3, "cinco": 5, "diez": 10, "quince": 15, "veinte": 20, "treinta": 30,
            "zwei": 2, "drei": 3, "fünf": 5, "zehn": 10, "fünfzehn": 15, "zwanzig": 20, "dreißig": 30,
            "deux": 2, "trois": 3, "cinq": 5, "dix": 10, "quinze": 15, "vingt": 20, "trente": 30}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_NUMBER = r"(\d+(?:\.\d+)?|half an|an?|" + "|".join(k for k in _NUMBERS if k not in ("a", "an", "half an")) + ")"
_UNIT = (r"(seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|segundos?|sekunden?|secondes?|minutos?|minuten?|minuti|"
         r"horas?|heures?|stunden?|ghante|मिनट|घंटे|घंटा)(?!\w)")
_LENGTH = re.compile(rf"\b{_NUMBER}[\s-]+(?:and a half )?{_UNIT}", re.I)
_TIMER = re.compile(r"^(?:please |can you |could you )?(?:set|start|put on|make)?\s*(?:me )?(?:a |an |the |another )?(?:(?!(?:and|for|with|on|in|to|up)\b)[^\W\d]+ ){0,2}(?:timers?|countdown)\b(?! (?:page|video|app|widget|note|website|document|clock)\b)"
                    r"|\btimer\s*[.!]?$", re.I)
# About a timer that runs already, or more than a timer.
_NOT_NEW = re.compile(r"\b(?:cancel|stop|delete|remove|clear|end|pause|reset|never ?mind|forget|don'?t|do not|left|remaining|remains?|how|when|"
                      r"what|which|is|my|did|was|and then|remind|add|extend|off)\b|\?$"
                      r"|^(?:please )?(?:search|google|look|find|play|open|watch|buy|type|write|download|read|show)\b", re.I)
_QUIET = re.compile(r"\bdo not disturb\b", re.I)          # (the setting, not a "don't")
_ABOUT_TIMER = re.compile(r"\b(?:timers?|countdowns?)\b", re.I)
_ENDS_IT = re.compile(r"\b(?:cancel|never ?mind|forget(?: about)?|stop|delete|remove|clear|end|kill|turn off|switch off|shut off|abbrechen|stoppe?n?|lösch\w*|cancela\w*|"
                      r"quita\w*|annule\w*|arrête\w*|annulla\w*|band|hatao?)\b|बंद|हटा", re.I)
_ENDS_A_TIMER = re.compile(rf"^(?:(?:can|could|would|will) you |i (?:want|need|would like) (?:you )?to |i'd like to |just |please )*(?:{_ENDS_IT.pattern})\s+"
                           r"(?:(?!(?:and|then|how|when)\b)[^\s,]+\s+){0,6}?(?:timers?|countdowns?)(?!\s+(?:video|app|from|file|page|in|on)\b)\b"
                           rf"|\b(?:timers?|countdowns?)\s+(?:{_ENDS_IT.pattern}|off)(?:\s+(?:karo|do|kar do|please))?$", re.I)
_CHANGES_IT = re.compile(r"\b(?:add|extend|pause|resume|reset|restart|longer|shorter|more|less)\b", re.I)
_TIME_LEFT = re.compile(r"\b(?:left|remaining|remains?|how (?:long|much|many)|when (?:does|will|is)|which timers|any timers?|status|(?:still|is|are|a|any) (?:timers? )?running|"
                        r"^(?:show|list|check) |^(?:did|has|have) |^is there|^is (?:my|the|that|a)|^are (?:my|the|there))\b", re.I)
_BATTERY = re.compile(r"^(?:(?:what|how|tell me|check|show me|is)\b.*\bbattery\b(?: (?:level|percent\w*|status|life|left|charge|do (?:i|we) have|"
                      r"is left|have (?:i|we) got|now|at|full|low|charging|on (?:my|this|the) (?:mac\w*|laptop)))*|battery(?: (?:level|percent\w*|status))?)$", re.I)
_CLOCK = re.compile(r"^(?:(?:can|could|would) you |do you know |i (?:want|need) to know )?(?:please )?(?:tell me |do you know )?(?:what(?:'s| is)?(?: the)?(?: current| exact)? time(?: is it| it is| is)?"
                    r"|(?:do you have )?the(?: current)? time)(?: now| right now| here| at the moment)?$", re.I)
_DATE = re.compile(r"^(?:what(?:'s| is) (?:the |today'?s )?(?:date|day)(?: (?:is it )?today)?|what day is (?:it|today)(?: today)?)$",
                   re.I)
_FOLDER = re.compile(r"^(?:please )?(?:open|show(?: me)?|go to) (?:my |the )?(downloads?|documents|desktop|pictures|movies|music|"
                     r"applications)(?: folder)$", re.I)


_THANKS = re.compile(r"(?:[\s,]+(?:please|thanks|thank you|mint|for me))+$", re.I)


def _tens(words: str) -> str:
    """"twenty five" -> "25", "a hundred and twenty" -> "120"."""
    words = re.sub(rf"\b(?:a |one )?hundred(?: and)? (?!an?\b){_NUMBER}(?=[\s-]{_UNIT})",
                   lambda m: str(100 + int(float(_NUMBERS.get(m[1].lower()) or m[1]))), words, flags=re.I)
    words = re.sub(rf"\b(?:a |one )hundred(?=[\s-]{_UNIT})", "100", words, flags=re.I)
    return re.sub(rf"\b({'|'.join(_TENS)})[\s-](one|two|three|four|five|six|seven|eight|nine)\b",
                  lambda m: str(_TENS[m[1].lower()] + _NUMBERS[m[2].lower()]), words, flags=re.I)


def _lengths(words: str) -> str:
    """"a quarter of an hour" -> "15 minutes", "2h" -> "2 hours"."""
    words = re.sub(r"\bthree[\s-]quarters of an hour\b", "45 minutes", words, flags=re.I)
    words = re.sub(r"\bhalf (?:a |of a )minute\b", "30 seconds", words, flags=re.I)
    words = re.sub(r"\b(?:a )?quarter (?:of an |of a )?hour\b", "15 minutes", words, flags=re.I)
    words = re.sub(r"(?<!and a )(?<!and )\bhalf (?:a |of an )?hour\b", "30 minutes", words, flags=re.I)
    words = re.sub(r"\ba couple (?:of )?(?=hours|minutes|days|weeks)", "2 ", words, flags=re.I)
    words = re.sub(r"\b(?:a few|some) (minutes|hours|days|weeks)\b", lambda m: f"{5 if m[1][0] in 'mM' else 3} {m[1]}", words, flags=re.I)
    words = re.sub(r"\b(\d+) ?hr?s? ?([1-5]?\d) ?m(?:in)?s?\b", r"\1 hours \2 minutes", words, flags=re.I)         # "1h 30m"
    return re.sub(r"\b(\d+(?:\.\d+)?) ?(h|hr|hrs|min|mins|sec|secs|m|s)\b", lambda m: f"{m[1]} " + {
        "h": "hours", "m": "minutes", "s": "seconds"}[m[2][0].lower()], words, flags=re.I)


def minutes_in(words: str) -> float:
    """"an hour and 20 minutes" -> 80; 0 when no length is said. Of several lengths, the first."""
    found = _lengths_in(_lengths(_tens(words)))
    return found[0][0] if found else 0.0


def _lengths_in(words: str) -> list[tuple[float, int, int]]:
    """The lengths these words name, each with where it starts and ends. "1 hour and 20 minutes" is one, "5 minutes and
    10 minutes" are two."""
    found: list[tuple[float, int, int]] = []
    least = 0.0                                          # the smallest unit of the last one
    for m in _LENGTH.finditer(words):
        number, unit = m[1].lower(), m[2].lower()
        amount = _NUMBERS.get(number)
        amount = float(number) if amount is None else amount
        worth = 1 / 60 if unit.startswith("s") and unit[:2] != "st" else 60 if unit.startswith(("h", "st", "g", "घ")) \
            else 1440 if unit.startswith("d") else 10080 if unit.startswith("w") else 1
        length, end = amount * worth, m.end()
        if worth in (60, 1) and (rest := re.compile(     # "1 hour 30", "1 minute 30"
                r"\s+(?:and )?([1-5]?\d|five|ten|fifteen|twenty|thirty|forty|fifty)(?=\s*(?:$|[.,!?]|(?:for|to|from|please|called|timer)\b))",
                re.I).match(words, end)):
            length += (int(rest[1]) if rest[1].isdigit() else _NUMBERS[rest[1].lower()]) * worth / 60
            end = rest.end()
        half = {"h": 30, "m": 0.5, "d": 720}.get(unit[0])
        after = re.compile(r"\s+and a half\b", re.I).match(words, end)
        if half and (after or re.search(r"and a half ", m[0], re.I)):
            length, end = length + half, after.end() if after else end
        elif worth == 60 and (quarter := re.compile(r"\s+and a quarter\b", re.I).match(words, end)):
            length, end = length + 15, quarter.end()
        if found and worth < least and re.fullmatch(r"\s*(?:,|and|y|und|et|e|aur|और)?\s*", words[found[-1][2]:m.start()], re.I):
            found[-1] = (found[-1][0] + length, found[-1][1], end)
        else:
            found.append((length, m.start(), end))
        least = worth
    return found


_CORRECTED = re.compile(r"\b(?:no|actually|sorry|i mean|i meant|make (?:it|that)|wait|rather)\b", re.I)
_OVER = r"(?:when|once|after|as soon as) (?:it|that|the timer|(?:the |my )?time|they)(?:'s| is| are|s)? ?(?:goes? off|ends?|over|done|up|finish\w*|rings?|runs? out)?"
_TELL = r"(?:please |just |you can )*(?:make sure (?:you |to )?)?(?:(?:can|could|will) you )?(?:tell|let|ping|notify|alert|warn|remind|call|wake|buzz) me(?: know)?(?: please)?"
# "... and tell me when it's done", "... and when it rings, call me": what a timer does anyway
_TELL_ME = re.compile(rf"(?:(?:\s*,|\s+and)(?:\s+then)?|\s+then)\s+(?:{_TELL}(?: {_OVER})?|{_OVER},? {_TELL})(?: please)?$|\s+{_TELL} {_OVER}$", re.I)
_ONCE_OVER = re.compile(rf"(?:\s*,|\s+and)\s+(?:then )?{_OVER},?\s+(?!tell me|let me|call me)(.+)$", re.I)
_WHEN_OVER = re.compile(rf"[\s,]+and (?:then )?((?!set\b|start\b).+?) {_OVER}$", re.I)
_CALLED = re.compile(r"[\s,]+(?:and )?(?:call|name|label|title) (?:it|that|this|them) (.+)$", re.I)
_MINTS = re.compile(r"(?:pause|stop|turn|switch|lock|sleep|put|shut|mute|unmute|play|open|close|quit|send|e-?mail|text|call|message|restart|start|dim|resume|set|add|make|create|search|find|"
                    r"google|look up|skip|show|write|book|order|remind (?!me to\b)|check (?:my|the (?:weather|news|calendar|mail|e-?mails?|inbox|battery))|"
                    r"(?:an?|another) .*\btimer|.*\bdo not disturb)\b", re.I)
_LATER = " When it ends I'll tell you, but I can't do the rest by myself then."
_SEVERAL = re.compile(r"\banother\b|\btimers\b|\btimer\b.*\btimer\b|\band (?:a|an|one)\b", re.I)
_TO_REMEMBER = re.compile(r"[\s,]+(?:and|to)\s+(?:then )?(?:remind|tell|ping|nudge) me (?:to|about) (.+)$", re.I)
_NO_NAME = re.compile(r"\b(?:new|quick|short|another|second|third|countdown|kitchen|one|more|a|an|the|my|me|for|of|set|start|it|please|"
                      r"minutes?|hours?|seconds?|and|on|put|make|create|now)\b", re.I)


def _bare(said: str) -> str:
    """Without what is to happen when it ends."""
    for after in (_TELL_ME, _CALLED, _TO_REMEMBER, _ONCE_OVER, _WHEN_OVER):
        said = after.sub("", said)
    return said


def _new_timers(said: str) -> list[Call]:
    """The timers these words start, with their names: "a 5 minute timer and a 10 minute timer" are two."""
    said, name, later = _TELL_ME.sub("", said.strip(" .!?")), "", ""
    if m := _CALLED.search(said) or _TO_REMEMBER.search(said):
        named = _lengths(_tens(m[1]))
        long = re.search(rf"(?:,\s*|\s(?:for|of) )(?={_LENGTH.pattern})", named, re.I) if not minutes_in(said[:m.start()]) else None          # "a timer, call it eggs, 6 minutes"
        said, name = f"{said[:m.start()]} {named[long.end():] if long else ''}".strip(), named[:long.start()] if long else m[1]
    elif m := _ONCE_OVER.search(said) or _WHEN_OVER.search(said):                   # "... and pause the music when it ends"
        said, name, later = said[:m.start()], *(("", _LATER) if _MINTS.match(m[1]) else (re.sub(r"^remind me to ", "", m[1], flags=re.I), ""))
    said = _lengths(_tens(said))
    said = re.sub(r"\ba second (?=(?:[^\W\d]+ )?timer\b)", "another ", said, flags=re.I)         # (no timer of one second)
    said = re.sub(rf"\b(for|of) (?!an?\b){_NUMBER}$", lambda m: f"{m[1]} {_NUMBERS.get(m[2].lower(), m[2])}", said, flags=re.I)
    said = re.sub(rf"\b({_CORRECTED.pattern},? (?:for )?)(?!one\b){_NUMBER}(?=[^\w]*$)",        # "no wait ten"
                  lambda m: f"{m[1]}{_NUMBERS.get(m[2].lower(), m[2])}", said, flags=re.I)
    first = _LENGTH.search(said)
    if not first:
        said = re.sub(r"(\btimer(?: for| of)? \d+)$", r"\1 minutes", said, flags=re.I)
    several = rf"\b(\d+)(?=(?:(?:,? and|,) \d+)+[\s-]{_UNIT})"                       # "timers for 5, 10 and 15 minutes"
    many = bool(_SEVERAL.search(said) or re.search(several, said, re.I))
    said = re.sub(several, lambda m: f"{m[1]} {m[2]}", said, flags=re.I)
    if first:                                            # "... and another for 3", "..., I mean 15"
        said = re.sub(rf"\b((?:another(?: one)?(?: timer)?|timer|{_CORRECTED.pattern}),?(?: for| of)? \d+)$", rf"\1 {first[2]}", said, flags=re.I)
        said = re.sub(r"\b(and \d+)(?= for (?:the|my)\b)", rf"\1 {first[2]}", said, flags=re.I)
        many = many or bool(re.search(r"\band \d+ [^\W\d]+ for (?:the|my)\b", said, re.I))
    found = [one for one in _lengths_in(said) if one[0] > 0]
    if not found:
        return []
    if len(found) > 1 and _CORRECTED.search(said[found[0][2]:found[-1][1]]):
        found = [(found[-1][0], found[0][1], found[-1][2])]        # "10 minutes, no, 15 minutes"
    elif not many:
        found = found[:1]
    done = f"{' and '.join(_span(one[0]) for one in found)}, starting now.{later}"
    new, begin = [], 0
    for n, (length, start, end) in enumerate(found):     # each with its own name: "a pasta timer for 9 minutes and an egg timer for 6"
        cut = max(end, said.rfind(" and ", end, found[n + 1][1]), said.rfind(",", end, found[n + 1][1])) if n + 1 < len(found) else len(said)
        label = name.strip(" ,") if len(found) == 1 and name else _timer_name(said[begin:start], said[end:cut])
        new.append(Call("set_timer", {"minutes": length, **({"label": label} if label else {})}, done))
        begin = cut
    return new


def _timer_name(before: str, after: str) -> str:
    """What the user calls it, from the words on both sides of its length: "set a pasta timer for", "... for the eggs",
    "... to stretch". Unsure: no name, which is never wrong."""
    after = _THANKS.sub("", after.strip(" ,.!?"))
    m = re.match(r"(?:timer )?(?:for|to) (?:(?:the|my|a|an|some) )?(.+)$", after, re.I) or re.match(r"(?:timer )?(?:called|named|labell?ed) (.+)$", after, re.I) \
        or re.search(r"\b(?:a|an|the|my) ((?:[^\W\d]+ ){1,3})(?:timer|countdown)\b", before, re.I) \
        or re.match(r"((?:[^\W\d]+ ){1,3})(?:timer|countdown)\b", after, re.I) \
        or re.search(r"\btimer (?:called|named|labell?ed) (.+?)(?: for| of)?\s*$", before, re.I) \
        or re.search(r"\btimer for (?:the|my) (.+?)(?: for| of)?\s*$", before, re.I)
    name = re.split(r",|\b(?:then|start\w*|no|now|sorry|actually|i mean|instead|from|again|please)\b", m[1], flags=re.I)[0] if m else ""
    name = next((name[:one.start()] for one in re.finditer(r"\s+and\s+", name) if _ASKS.search(name[one.end():])
                 and not (after[:3].lower() == "to " and _THEIRS.match(name[one.end():]))), name)
    name = " ".join(name.split()[:6]).strip(" ,")
    if re.match(r"(?:on|in|with|and|at|your|for|by)\b", name, re.I):
        return ""
    return name if _NO_NAME.sub(" ", name).strip() else ""


# What the user does, not Mint: "a timer for 10 minutes to stretch and take my pills".
_SOUNDS = r"(?:music|songs?|lo-?fi|beats|jazz|playlists?|albums?|radio|podcasts?|videos?|movies?|timer|volume|not disturb)\b"
_THEIRS = re.compile(r"(?:take|go|read|write|clean|order|buy|cook|eat|drink|call|make (?!(?:a|me a|another) (?:note|reminder|event|meeting)\b))\b"
                     rf"|(?:put|start|stop)\b(?!(?: [^\W\d]+){{0,4}} {_SOUNDS})"
                     r"|(?:add|check)\b(?!(?: [^\W\d]+){0,4} (?:e-?mails?|inbox|calendar|agenda|meetings?|events?|notes?|lists?|reminders?|weather|news|messages?)\b)", re.I)


# What starts a request of its own.
_ASKS = re.compile(r"^(?:please |also |then |can you |could you )*(?:open|play|pause|resume|stop|turn|switch|set|start|cancel|make|mute|unmute|lower|raise|send|write|"
                   r"text|email|message|call|search|find|look|tell me|what|when|who|how|show|remind|note|add|close|put|create|read|check|dim|lock|"
                   r"take|go to|go|start|launch|book|order|reply|translate|schedule|delete|increase|decrease|reduce|skip|keep (?:the|my|this) (?:mac|screen|computer)|"
                   r"(?:dark|light) mode|volume|sound|next|previous|do not disturb|wi-?fi|bluetooth|click|press|scroll|type)\b"
                   r"(?<!\bcall)(?!(?<=check) (?:the (?!weather|news|time|calendar|battery|score)|on|it|if))|^(?:please |also |then )*call (?!me\b)", re.I)


def apart(words: str) -> tuple[list[Call], list[str]] | None:
    """A timer and something else in one sentence: the timer's calls, and the requests that are left. "Cancel the timer
    and set one for 10 minutes", "set a timer for 10 minutes and play some music"."""
    said = _POLITE.sub("", " ".join(words.split())).strip(" .!?")
    said = _TELL_ME.sub("", said)
    if not re.search(r"\btimer|\bcountdown", said, re.I) or _WRITES.search(said) or _WHEN_OVER.search(said) or _ONCE_OVER.search(said) or \
            re.search(r"\b(?:don'?t|do not|never(?! ?mind))\b", _QUIET.sub("", said), re.I):
        return None

    def timers(part: str) -> list[Call]:
        if _TIMER.search(_bare(part)) and not _NOT_NEW.search(_bare(part)):
            return _new_timers(part)
        about = _running_timer(part) if _ABOUT_TIMER.search(part) else None
        return about if isinstance(about, list) and about[0].args.get("cancel") else []
    for m in re.finditer(r"\s*,?\s+(?:and then|and also|and|then|aur|phir|und|et|y)\s+|\s*,\s+", said, re.I):
        head, tail = said[:m.start()], said[m.end():]
        if _CORRECTED.search(f"{head[-12:]} , {tail}"):      # "10 minutes, no, make it 5"
            continue
        if _CALLED.match(f" {tail}") or _THEIRS.match(tail) and re.search(rf"{_UNIT}(?: timer)? to [^\W\d]", head, re.I):
            continue
        if re.match(r"(?:then |also )?(?:set|start|make|put|let) (?:it|that)\b", tail, re.I) and not _LENGTH.search(tail):
            continue                                     # "... and make it loud": the same one
        tail = re.sub(r"^((?:then |also )?(?:set|start|make))(?: me)? (?:it|one|(?:a )?new one|another(?: one)?)\b", r"\1 a timer", tail, flags=re.I)
        if re.fullmatch(r"(?:cancel|stop) (?:it|that|this)", head, re.I) and timers(tail):
            head = "cancel the timer"
        if not _ASKS.search(tail) or not (_ASKS.search(head) or timers(head)) or (_TO_REMEMBER.search(said[m.start():]) and when_in(tail) is None):
            continue
        first, more = timers(head), apart(tail)          # (three in one sentence)
        second, rest = more or (timers(tail), [])
        if first and second:
            return first + second, rest
        if second:
            return second, [head, *rest]
        if first:
            return first, [tail]
    return None


def quick(words: str, now: dt.datetime | None = None) -> list[Call] | str | None:
    """What is plain without a model: Mint's instant commands, a timer with its length, the time and the date."""
    from mint.app import instant
    said = " ".join(words.split()).strip(" .!?")
    now = now or dt.datetime.now()
    if _CLOCK.match(_THANKS.sub("", _POLITE.sub("", said))):
        return f"It's {now:%-I:%M %p}."
    if _DATE.match(said):
        return f"It's {now:%A, %B %-d}."
    if (two := apart(said)) is not None:
        return None if two[1] else two[0]                # (what is left is a request of its own: local_live)
    if _TIMER.search(_bare(said)) and not _NOT_NEW.search(_bare(said)) and (new := _new_timers(said)):
        return new
    if _ABOUT_TIMER.search(said) and not _MORE.search(said) and (about := _running_timer(said)):
        return about
    if re.fullmatch(r"how (?:much time|long)(?: is|'s| have i got| do i have)? left", said, re.I):
        return _timers_left()
    if own := _own_update(words):
        return own
    if _BATTERY.search(said):
        return [Call("get_status", {})]
    if folder := _FOLDER.match(said):
        return [Call("open_folder", {"name": folder.group(1).capitalize()}, f"Opening {folder.group(1).capitalize()}.")]
    if re.fullmatch(r"(?:please )?remind me|(?:set|make|create|add) a reminder", said, re.I):
        return "What should I remind you about, and when?"
    found = instant.match(words)
    if found is not None:                                # (a call: the session starts or ends it, _do_instant)
        tool, args, label = found
        if tool == "set_volume" and "delta" in args:     # "louder": from where it is now, once
            args = {"level": _volume_now() or 0} if instant.just_did(tool, args) else instant.resolve(tool, args)
        return [Call(tool, dict(args), label.rstrip(".") + ".")]
    return None


_LOOK = {"action": "check"}


def _own_update(words: str) -> list[Call] | None:
    """"Update yourself", "are you up to date?", and nothing else: Mint's updater knows. The model said "I am already the newest
    version" without a look, a minute after a release (28 Dec, live). It is no action of the model's: with one more to choose
    from, it also took "is Chrome up to date" for this."""
    from mint.app import pending_work
    if pending_work.asked_to_update(words, any_is_mint=True):
        return [Call("update", {"action": "install"}, tell=_update_said)]
    return [Call("update", dict(_LOOK), tell=_update_said)] if pending_work.only_own_version(words) else None


def _update_said(result: str) -> str:
    """The updater's own words, without what is for a big model."""
    if re.match(r"couldn't check\b", result, re.I):
        return "I couldn't check for updates. Is this Mac online?" + (" I'll keep trying, and install it when I can." if "keep trying" in result else "")
    return re.split(r"\s*(?:Tell the user\b|\(Mint note\b|\[)", result, maxsplit=1)[0].strip()


def _timers_left() -> list[Call]:
    return [Call("get_status", {}, tell=lambda result: f"Running: {m[1]}." if (
        m := re.search(r"Timers running: (.*)\.\s*$", result, re.S)) else "No timer is running.")]


def _running_timer(said: str) -> list[Call] | str | None:
    """Cancel a timer, or how long is left: never a new one."""
    if re.search(r"\b(?:don'?t|do not|never(?! ?mind)|how (?:do|to|can|does)|remind)\b", said, re.I) or re.match(
            r"\W*(?:(?:can|could) you )?(?:set|start|put|make|create|begin|give|timer for|countdown from|another|new|stell\w*|pon)\b",
            _POLITE.sub("", said), re.I):     # ("set a timer for 10 minutes to stop the oven")
        return None
    if _TIME_LEFT.search(said):
        return _timers_left()
    if _ENDS_A_TIMER.search(_MORE.split(_POLITE.sub("", said))[0].strip(" .!?")):
        label = _ENDS_IT.sub(" ", _ABOUT_TIMER.sub(" ", _MORE.split(_POLITE.sub("", said))[0]))
        label = re.sub(r"\b(?:please|can|could|would|you|i|want|to|the|my|that|this|a|an|now|for|of|running|current|off|mint|it|den|die|el|le|il|"
                       r"karo|do|me|us|thanks?|thank|set|started|start|made|just|last|latest|right|away|again|which|we|have|had|was|is|already|one|"
                       r"hey|ok|okay|anymore|any|more|need|don'?t)\b", " ", label, flags=re.I)
        label = " ".join(re.sub(r"\b(?:all|both|every|alle|todos|tous)\b.*", "all", label, flags=re.I).split())
        return [Call("set_timer", {"cancel": True, **({"label": label} if label else {})}, "Timer cancelled.")]
    if _CHANGES_IT.search(said) and re.search(r"\b(?:my|the|that|this|running)\b", said, re.I):
        return "I can't change a timer that is running. Cancel it and set a new one."
    return None


def _span(minutes: float) -> str:
    seconds = round(minutes * 60)
    parts = [(seconds // 3600, "hour"), (seconds % 3600 // 60, "minute"), (seconds % 60, "second")]
    said = [f"{n} {unit}{'s' if n != 1 else ''}" for n, unit in parts if n]
    return " and ".join(said) or "0 seconds"


# --- the model's action, checked ----------------------------------------------------------------------------------

# "open X and play Y": two things, whatever the model made of it.
_MORE = re.compile(r"(?:\b(?:and|then|aur|phir|y|und|et|e)\b|और|फिर|,)\s+(?:then |also )?(?!(?:please|thanks?|thank you|mint|now|for me|"
                   r"bitte|danke|por favor|gracias|merci)\b)\w+", re.I)
_POLITE = re.compile(r"^(?:\W*(?:okay|ok|hey|hi|yes|so|now|well|please|mint|and|also)\b[\s,]*)+", re.I)
# Work for the hands, though a small model takes it for a question: "fill in this form", "search for shoes on Amazon",
# "in Notes make a folder".
_HANDS = re.compile(r"^(?:please |can you |could you |now )*(?:(?:click|press|tap|fill|submit|select|choose|scroll|tick|untick|play|close|"
                    r"log (?:in|out|on)|sign (?:in|out|up)|buy|order|book|send|reply|post|upload|attach)\b"
                    r"|(?:in|on) (?:the |my )?(?-i:[A-Z])\w+,? (?:open|make|create|add|write|type|click|press|find|search|play|send|delete|turn|"
                    r"set|change|move|rename|select|choose|fill|start|go|put|mark|reply|archive)\b)"
                    r"|\bon (?:amazon|ebay|youtube|reddit|google maps|netflix|spotify|twitter|x|linkedin|github|etsy|walmart|flipkart|"
                    r"instagram|facebook|airbnb|booking)\b"
                    r"|\band (?:then )?(?:open|click|play|buy|add|send|save|download|pick|select|choose|order|book)\b", re.I)
# ... and what only looks like it: a question, a "don't", "book recommendations".
_TALK = re.compile(r"^\W*(?:no\b\W*)?(?:i (?:do not|don'?t|never) |please )*(?:don'?t|do not|never|stop|not|avoid|"
                   r"what|who|whose|why|how|which|when|where|is|are|was|were|does|did|do (?:you|i|we|they)|should|would (?:it|that)|has|have (?:you|they|we)|"
                   r"(?:(?:can|could|would) you (?:please )?)?(?:tell me|explain)|i wonder)\b"
                   r"|^\W*(?:(?:order|play) (?:of|with|a (?:game|trick|part|role))|order\W*$|book (?:recommend|sugges|idea|club|title|review|about|by|for me to read)\w*|"
                   r"reply with (?:a|an|one|just|only)|send me|(?:choose|select) (?:a (?:name|number|word|colou?r)|between|or)|"
                   r"close (?:to|by)|press (?:conference|release|freedom)|post office|tap water|buy or)\b", re.I)
# "Note that I need to call Bob and send the invoice": to be written down, not done.
_WRITES = re.compile(r"^\W*(?:(?:can|could) you )?(?:note\b|(?:write|put|jot|note) (?:this |that |it )?down|jot\b|remember\b|"
                     r"(?:make|take|create|add|write|save|leave) (?:me )?(?:a |an |another )?(?:quick |new |short )?(?:note|memo)\b)", re.I)
_SITE = re.compile(r"^(?:https?://)?(?:[\w-]+\.)+[a-z]{2,}(?:[/:?#]\S*)?$", re.I)
_SETTINGS = {"bluetooth": "bluetooth"}


def steps(action: dict, words: str, now: dt.datetime | None = None) -> list[Call] | str:
    """The calls that do it, or what to say instead."""
    do = str(action.get("do") or "")
    now = now or dt.datetime.now()
    text = {k: " ".join(str(v).split()) for k, v in action.items() if isinstance(v, str)}
    asked = _POLITE.sub("", words.strip())
    if do in ("open_app", "open_site") and _MORE.search(_without(asked, text.get("name") or text.get("site") or "")):
        do = "operate"
    elif do in ("web_search", "answer", "screen_question", "note") and _HANDS.search(asked) \
            and not _TALK.search(asked) and not _WRITES.search(asked):
        do = "operate"
    handler = globals().get(f"_do_{do}")
    if handler is None:
        return text.get("say") or "Sorry, I didn't get that. Say it another way?"
    return handler(action, text, words, now)


AGAIN = ("\n(Saying it does nothing. If they want something done, reply with the action that does it. Otherwise answer, "
         "without saying that you do or did something.)")
_PROMISE = re.compile(r"\bI(?:'ll|'ve| will|'m going to| have (?:turned|set|opened|sent|added)| turned| set| opened)\b", re.I)
_REFUSED = re.compile(r"\b(?:don'?t|do not|never|stop|cancel|leave|no,|nah|not)\b", re.I)


def promises(action: dict, words: str) -> bool:
    """An answer that says something is or will be done, when nothing is: asked again, with AGAIN."""
    return action.get("do") == "answer" and bool(_PROMISE.search(str(action.get("say") or ""))) and not _REFUSED.search(words)


def _without(words: str, name: str) -> str:
    """The request without the name ("Black and White" is one app)."""
    return re.sub(re.escape(name), " ", words, flags=re.I) if name else words


def _do_answer(_a, text, words, _now):
    from mint.app import pending_work
    if pending_work.says_newest(text.get("say") or "", words):
        return [Call("update", dict(_LOOK), tell=_update_said)]
    return text.get("say") or "Sorry, I didn't get that. Say it another way?"


def _do_open_app(_a, text, words, now):
    name = text.get("name", "")
    if not name:
        return "Which app?"
    if _SITE.match(name.replace(" ", "")):
        return _do_open_site({}, {"site": name}, words, now)
    return [Call("open_app", {"name": name}, f"Opening {name}.")]


def _do_open_site(_a, text, words, _now):
    from urllib.parse import quote_plus
    site = re.sub(r"\s+(?:dot|punto|punkt|point)\s+", ".", text.get("site", ""), flags=re.I).strip(" /")
    if not site:
        return "Which website?"
    args = {"url": site} if _SITE.match(site) else {"url": "https://www.google.com/search?q=" + quote_plus(site)}
    browser = text.get("browser", "")
    if browser and browser.lower() in words.lower():         # (a small model likes to fill every field in)
        args["browser"] = browser
    return [Call("open_url", args, f"Opening {re.sub(r'^https?://(?:www[.])?', '', site).split('/')[0]}.")]


def _do_operate(_a, _text, words, _now):
    return [Call("operate", {"goal": words}, "On it.")]


def _do_web_search(_a, text, words, _now):
    return [Call("web_answer", {"question": text.get("query") or words})]


def _do_weather(_a, text, _words, _now):
    return [Call("weather", {k: v for k in ("place", "when") if (v := text.get(k)) and v.lower() not in ("here", "now", "today")})]


def _do_play_music(_a, text, words, _now):
    if _halts(words):
        return _do_media({"action": "pause"}, text, words, _now)
    if re.search(r"\b(?:youtube|netflix|video|movie|film|episode|website|page|browser|chrome|safari|brave)\b", words, re.I):
        return _do_operate(_a, text, words, _now)
    return [Call("music", {"action": "play", "query": text["query"]}, f"Playing {text['query']}.")] if text.get("query") \
        else [Call("media_key", {"action": "play"}, "Playing.")]


_HALT = re.compile(r"\b(?:stop|pause|halt|quiet|band(?: kar\w*| do)|bandh|roko?|aus|stopp?e?|para|pausa|arr[êe]te|ferma)\b|बंद|रोक", re.I)


def _halts(words: str) -> bool:
    """Do they want it quiet? Not when they name what to play ("play Stop by the Spice Girls")."""
    return bool(_HALT.search(words)) and not re.match(r"\W*(?:please |can you |could you )?(?:play|put on|spiel\w*|pon|joue\w*)\s+\w", words, re.I)


def _do_media(a, _text, words, _now):
    action = a.get("action") if a.get("action") in ("play", "pause", "next", "previous") else "pause"
    if action == "play" and _halts(words):           # ("gaana band karo": the small model hears "song", says play)
        action = "pause"
    return [Call("media_key", {"action": action}, {"play": "Playing.", "pause": "Paused.", "next": "Next one.",
                                                   "previous": "Going back."}[action])]


def _volume_now() -> int | None:
    from mint.app import instant
    try:
        return int(instant._volume_now())
    except (OSError, ValueError):
        return None


_LOUD = re.compile(r"volum|(?:can'?t|can not|cannot|hardly|barely) hear\b|sound|audio|loud|quiet|lower\b|mute|silen|noise|up\b|down\b|half|full|max|laut|leise|ton\b|fort|bajo|alto|"
                   r"sonido|son\b|awaa?z|आवाज", re.I)


_SOFTER = re.compile(r"\b(?:down|less|lower|quieter|softer|reduce|decrease|too loud|leiser|bajo|menos|moins|kam|dheere|dhire|baj(?:a|ar|e)|baisse\w*|dimin\w*|abbass\w*|runter|senk\w*)\b|कम|धीरे", re.I)
_RELATIVE = re.compile(rf"{_SOFTER.pattern}|\b(?:up|louder|raise|increase|higher|more|too (?:quiet|low|soft)|(?:can'?t|can not|cannot|hardly|barely) hear|lauter|"
                       r"más|plus|sub(?:e|ir|a)|aument\w*|augment\w*|mont(?:e|er|ez)|alza|erhöh\w*|hoch|badha\w*|zyada)\b|बढ़ा|ज़्यादा|ज्यादा", re.I)
_TO_THE_END = re.compile(r"\b(?:full|max\w*|half|mute|unmute|all the way|silent|silence|zero|minimum|off)\b", re.I)


_AMOUNT = re.compile(rf"(?<=\bby )(?:about )?(?!an?\b){_NUMBER}\b|(?<=\bto )(?!an?\b){_NUMBER}\b|(?<=\bat )(?!an?\b){_NUMBER}\b", re.I)


def _do_set_volume(a, _text, words, _now):
    if re.search(r"\b(?:don'?t(?! you\b)|do not|never)\b", words, re.I) and not re.search(r"\b(?:just|but|instead)\b", words, re.I):
        return "Okay, I'll leave it."
    if re.match(r"\W*(?:what(?:'s| is)|how (?:loud|high)|tell me)\b", _POLITE.sub("", words), re.I) and not re.search(r"\d", words) \
            and not _RELATIVE.search(words) and not _TO_THE_END.search(words):
        level = _volume_now()
        return f"The volume is {level}." if level is not None else "I can't read the volume right now."
    words = re.sub(r"\b(?:don'?t|do not|never) \w+", " ", words, flags=re.I)              # "don't mute, just lower it"
    words = _AMOUNT.sub(lambda m: f"{_NUMBERS.get(next(g for g in m.groups() if g).lower(), next(g for g in m.groups() if g)):g}"
                        if not next(g for g in m.groups() if g)[0].isdigit() else m[0], _tens(words))
    words = re.sub(rf"\b(?:by )?{_NUMBER} (?:notch(?:es)?|steps?|ticks?|clicks?|bars?)\b",
                   lambda m: f"by {round(6 * (_NUMBERS.get(m[1].lower()) or float(m[1])))}", words, flags=re.I)
    said = re.search(r"\d{1,3}", words)
    if not said and not _LOUD.search(words):               # (nothing about sound: a small model's wrong turn)
        return "Sorry, I didn't get that. Say it another way?"
    # ("up 10": ten more; "up 80": to eighty)
    words = re.sub(r"\b(up|down|louder|quieter|higher|lower)\s+(?=(?:[12]?\d|30)\b(?!\d))", r"\1 by ", words, flags=re.I)
    by = re.search(r"\bby (?:about )?(\d{1,3})|(\d{1,3})\s*(?:%|percent|points?)?\s*(?:more|less|louder|quieter|higher|lower)\b", words, re.I)
    if not said and _RELATIVE.search(words) and not _TO_THE_END.search(words):          # ("make it louder": the model can't know from where)
        from mint.app import instant
        if _volume_now() is not None:
            down = bool(_SOFTER.search(words)) and not re.search(r"too (?:quiet|low|soft)", words, re.I)
            args = {"delta": -12 if down else 12}
            args = {"level": _volume_now()} if instant.just_did("set_volume", args) else instant.resolve("set_volume", args)
            return [Call("set_volume", args, f"Volume {args['level']}.")]
    if not said and re.search(r"\bby (?:a )?half\b", words, re.I) and (now := _volume_now()) is not None:
        level = now // 2 if _SOFTER.search(words) else now + now // 2
    elif not said and (end := _TO_THE_END.search(words)) and not re.search(r"\bunmute\b", words, re.I):
        level = 50 if end[0].lower() == "half" else 100 if re.search(r"\b(?:full|max\w*|up)\b", words, re.I) else 0
    elif by:                                                  # ("up by 10": from where it is now)
        now = _volume_now()
        if now is None:
            return "What level, from 0 to 100?"
        step = int(by[1] or by[2])
        down = re.search(r"\b(?:down|less|lower|quieter|reduce|decrease|softer)\b", words, re.I)
        level = now - step if down else now + step
    else:
        level = int(said.group()) if said else int(a.get("level") or 0)
    level = max(0, min(100, level))
    return [Call("set_volume", {"level": level}, f"Volume {level}.")]


def _do_switch(a, _text, _words, _now):
    control, on = str(a.get("control") or ""), bool(a.get("on"))
    state = "on" if on else "off"
    if control == "dark_mode":
        return [Call("system_action", {"action": f"dark_mode_{state}"}, f"Dark mode {state}.")]
    if control in _SETTINGS:
        return [Call("mac", {"control": "settings", "value": _SETTINGS[control]},
                     f"I can't switch {control} myself, so I opened its settings.")]
    control = {"do_not_disturb": "focus"}.get(control, control)
    label = {"focus": "Do Not Disturb", "wifi": "Wi-Fi", "keep_awake": "Keep awake", "night_shift": "Night Shift"}
    return [Call("mac", {"control": control, "value": state}, f"{label.get(control, control)} {state}.")]


def _do_timer(a, _text, words, now):
    if _ABOUT_TIMER.search(words) and (about := _running_timer(words)):
        return about
    asked = _POLITE.sub("", words.strip())
    if re.search(r"\b(?:don'?t|do not|no longer) (?:need|want)\b.*\btimers?\b", asked, re.I):
        return [Call("set_timer", {"cancel": True}, "Timer cancelled.")]
    if re.search(r"\b(?:left|remaining)\b", asked, re.I) or re.match(r"(?:what|which|how|when|is|are|do i|did)\b", asked, re.I):
        return _timers_left()                            # (a question never starts one)
    if new := _new_timers(words):
        return new
    if re.search(r"\b(?:until|till|by|at) \d|\b\d{1,2}(?::\d\d)?\s*[ap]\.?m\b", _in_english(words), re.I) and (when := when_in(words, now)):       # "a timer until 5"
        length = max(1, round((when - now).total_seconds() / 60))
        return [Call("set_timer", {"minutes": length}, f"Until {when:%-I:%M %p}, starting now.")]
    if re.fullmatch(r"(?:(?:can|could) you )?(?:set|start|make)(?: me)?(?: an?| the| another)? timer", _THANKS.sub("", asked.strip(" .!?")), re.I):
        return "For how long?"                           # (a small model likes to say ten)
    length = float(a.get("minutes") or 0)
    return [Call("set_timer", {"minutes": length}, f"{_span(length)}, starting now.")] if length > 0 else "For how long?"


_OFTEN = (r"\b(?:every|each) (?!time\b)\w+"
          r"|(?<!my )(?<!the )(?<!our )(?<!a )(?<!his )(?<!her )\b(?:daily|weekly|monthly|hourly)\b(?=\s*(?:$|[,.!?]|(?:at|on|to|from)\b))")          # (but "my weekly report")
# A time is said, and not one a reminder can be set for.
_VAGUE = re.compile(r"\b(?:(?:this|next|coming) (?:week ?end|week|month|year)|(?:the|at) week ?end)\b(?!'s)|\blater\b|\bsoon\b|\b(?:before|after) (?:breakfast|lunch|dinner|work|school|bed)\b|\bend of (?:the |my )?(?:day|week|month)\b|\bon the \d+(?:st|nd|rd|th)\b(?! (?:floor|street|avenue|time|page|line|row)\b)|\b(?:in|after|within) (?:a|an|some|\d+)\b|"
                    rf"{_OFTEN}", re.I)
_REPEATS = re.compile(_OFTEN, re.I)


def _do_reminder(_a, text, words, now):
    title = text.get("text", "")
    if len(title) < 2 or title.lower() in ("remind me", "reminder", "something", "nothing", "none"):
        return "What should I remind you about?"
    when = when_in(words, now, text.get("when", "")) or when_in(text.get("when", ""), now)
    args = {"title": title[:1].upper() + title[1:]}
    if when is None and _VAGUE.search(_without(words, title)):
        return "When exactly?"
    if when and _REPEATS.search(_without(words, title)):
        return [Call("create_reminder", {**args, "when": when.isoformat(timespec="minutes")},
                     f"I can't repeat a reminder, so I'll remind you once, {spoken_time(when, now)}.")]
    if when:
        args["when"] = when.isoformat(timespec="minutes")
    return [Call("create_reminder", args, f"I'll remind you {spoken_time(when, now)}." if when else "Added to your reminders.")]


def _do_note(_a, text, _words, _now):
    body = text.get("text", "")
    if not body:
        return "What should I write down?"
    return [Call("create_note", {"title": body[:60], "body": body}, "Noted.")]


_GREETING = re.compile(r"^\W*(?:(?:hey|hi|hello|ok|okay|mint)\W+)*good (?:morning|afternoon|evening)\b\W*", re.I)
_HOURS_OF = {"morning": (0, 12), "afternoon": (12, 18), "evening": (17, 24), "tonight": (17, 24), "night": (17, 24)}


def _look_up(words: str, when: dt.datetime | None, now: dt.datetime) -> list[Call] | str:
    """Which days of the calendar they ask about."""
    today = now.date()
    monday = today + dt.timedelta(days=7 - today.weekday())
    said = lambda pattern: re.search(pattern, words, re.I)               # noqa: E731
    first = last = today
    part = next((name for name in _HOURS_OF if said(rf"\b{name}\b")), "")
    if part and when and _day_said(words, today) is None and when.date() == today + dt.timedelta(days=1) and now.hour < _HOURS_OF[part][1]:
        when = now                                       # "my agenda for the morning", at ten: this morning
    if said(r"\byesterday\b|\blast (?:night|week|month|year|" + "|".join(_WEEKDAYS) + r")\b|\bago\b"):
        return "I can only see your calendar from today on."
    if said(r"\b(?:today|tonight)\b|\bthis (?:morning|afternoon|evening)\b"):
        pass
    elif said(r"\bmonths?\b|\byear\b") and when is None:
        return "I can only see the next two weeks of your calendar. Ask me about a day or a week."
    elif m := said(rf"\b(?:next|coming|following) (few|couple of|{_NUMBER[1:-1]}) days\b"):
        many = {"few": 3, "couple of": 2}.get(m[1].lower()) or _NUMBERS.get(m[1].lower()) or float(m[1])
        last = today + dt.timedelta(days=max(1, int(many)) - 1)
    elif said(r"\bweek ?end\b"):
        last = monday + dt.timedelta(days=6 if said(r"\bnext week ?end\b") else -1)
        first = max(today, last - dt.timedelta(days=1))
    elif said(r"\bnext week\b"):
        first, last = monday, monday + dt.timedelta(days=6)
    elif said(r"\bweek\b"):
        last = today + dt.timedelta(days=6)
    elif when is not None:
        first = last = when.date()
    elif said(r"\bnext\b|\bcoming up\b"):
        return [Call("calendar_events", {"days": 14}, tell=lambda result: agenda(result, most=1, after=now))]
    elif said(r"^\W*when\b"):                 # "when is my dentist appointment?": looked for, the model says it
        return [Call("calendar_events", {"days": 14})]
    days = (last - today).days + 1
    if days > 14:
        return "I can only see the next two weeks of your calendar."
    if first == last:
        return [Call("calendar_events", {"days": days}, tell=lambda result: agenda(result, first if days > 1 else None, part=part))]
    if first == today:
        return [Call("calendar_events", {"days": days}, tell=agenda)]
    return [Call("calendar_events", {"days": days}, tell=lambda result: agenda(result, span=(first, last)))]


def _do_calendar(a, text, words, now):
    words = _GREETING.sub("", words)
    when = when_in(words, now, text.get("when", "")) or when_in(text.get("when", ""), now)
    if a.get("action") != "add":
        return _look_up(_in_english(words), when, now)
    if not text.get("title"):
        return "What is the event called?"
    if when is None:
        return "When is it?"
    title = text["title"]
    return [Call("create_event", {"title": title[:1].upper() + title[1:], "start": when.isoformat(timespec="minutes")})]


_EVENT = re.compile(r"(?:(Mon|Tue|Wed|Thu|Fri|Sat|Sun) (?:(\d{1,2}) (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) )?)?(all day|\d{1,2}:\d{2} [AP]M): (.+)", re.S)


def agenda(result: str, day: dt.date | None = None, span: tuple[dt.date, dt.date] | None = None, most: int = 6,
           after: dt.datetime | None = None, part: str = "") -> str:
    """calendar_events' list, to be read aloud (a small model says 3:00 for 3:30). `day`, `span`: only those days;
    `after`: not what is over today. `part`: only that part of the day ("morning")."""
    if day:
        span = (day, day)
    nothing = f"Nothing on your calendar {day:%A}." if day else "Nothing on your calendar then."
    if result.startswith("Nothing on the calendar"):
        return nothing if span else result.replace("the calendar", "your calendar")
    found = [m.groups() for part in re.split(r"; (?=(?:(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun) (?:\d{1,2} \w{3} )?)?(?:all day|\d{1,2}:\d{2} [AP]M): )", result)
             if (m := _EVENT.fullmatch(part.strip()))]
    if not found:
        return ""
    if span:
        days = [span[0] + dt.timedelta(days=n) for n in range((span[1] - span[0]).days + 1)]
        found = [e for e in found if any(e[0] == f"{d:%a}" and e[1] in (None, str(d.day)) for d in days)]
        if not found:
            return nothing
    if after:
        found = [e for e in found if e[1] != str(after.day) or (
            e[2] != "all day" and dt.datetime.strptime(e[2], "%I:%M %p").time() > after.time())]
        if not found:
            return "Nothing in the next two weeks."
    if day:
        found = [(None, None, *e[2:]) for e in found]
    if part:
        begins, ends = _HOURS_OF[part]
        found = [e for e in found if e[2] == "all day" or begins <= dt.datetime.strptime(e[2], "%I:%M %p").hour < ends]
        if not found:
            called = "tonight" if part in ("tonight", "night") else f"in the {part}"
            return f"Nothing on your calendar {f'{day:%A} ' if day else ''}{called}."
    names = dict(zip("Mon Tue Wed Thu Fri Sat Sun".split(), "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()))
    said = [(f"{names[named]}{f' the {_nth(int(number))}' if number and not span else ''} " if named else "")
            + f"{at.replace(':00 ', ' ')}, {title}" for named, number, at, title in found[:most]]
    more = f" And {len(found) - most} more." if len(found) > most > 1 else ""
    return ". ".join(one[:1].upper() + one[1:] for one in said) + "." + more


def _nth(n: int) -> str:
    return f"{n}{'th' if 10 < n < 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _do_files(a, text, words, _now):
    what = text.get("what", "")
    if not what:
        return "Which file?"
    return [Call("find_files", {"query": what, "limit": 5}, "open" if a.get("action") == "open" else "")]


def _do_screen_question(_a, _text, words, _now):
    return [Call("read_window" if not _VISUAL.search(words) else "look", {})]


# Asked about how it looks: the words of the window don't answer it.
_VISUAL = re.compile(r"\b(?:colou?rs?|pictures?|photos?|images?|charts?|graphs?|look(?:s|ing)? like|icons?|logo|drawing|design|layout|"
                     r"face|wearing|see)\b", re.I)


# --- times --------------------------------------------------------------------------------------------------------

_WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
_HOUR_SAID = re.compile(r"\b(?:(?:at|by|around|till|until|from)\s+)(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|a\.m|p\.m)?(?![\d%])"
                        r"|\b(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|a\.m|p\.m)\b|\b(\d{1,2}):(\d{2})\b", re.I)
_PART = {"morning": 9, "noon": 12, "afternoon": 15, "evening": 18, "tonight": 20, "night": 21, "midnight": 0}


_EVENING = re.compile(r"\b(?:dinner|supper|party|movies?|film|cinema|concert|theat(?:er|re)|drinks|date night|gig)\b", re.I)


def when_in(words: str, now: dt.datetime | None = None, model: str = "") -> dt.datetime | None:
    """The moment these words name, never one that is over: "in 20 minutes", "tomorrow at 9", "Friday 3:30 pm". The day
    and the hour are read here; a full date ("3 January") by the system, whose reader goes by the Mac's own clock. `model`: what the
    small model made of it, asked only whether a bare "at 8" is the morning or the evening."""
    now = now or dt.datetime.now()
    if not words:
        return None
    # "in 20 minutes", not "at 5 to take a 10 minute break in the garden". (Before the hours: "in 2 hours" is no "at 2".)
    words = _tens(words)
    if _day_said(words, now.date()) or _HOUR_SAID.search(words):
        words = re.sub(r"\b(\d+) ?(s)\b|(?<!in )(?<!after )(?<!h )\b(\d+) ?(m)\b", lambda m: f"{m[1] or m[3]}_{m[2] or m[4]}", words)     # "in 80s style on Friday"
    long, ahead = _lengths(words), None
    for m in re.finditer(r"\b(?:in|after|dans|en|dentro de|tra|fra|nach)\s+(?:about |another )?", long, re.I):
        if _LENGTH.match(long, m.end()) and (length := (said := _lengths_in(long[m.end():])[0])[0]):
            ahead = now + dt.timedelta(minutes=length)
            words = f"{long[:m.start()]} {long[m.end() + said[2]:]}"
            if length % 1440 or not (_HOUR_SAID.search(_in_english(words)) or re.search(rf"\b(?:{'|'.join(_PART)})\b", words, re.I)):
                return ahead
            break                                        # "in 2 days at 9": that day, at nine
    words = _in_english(re.sub(rf"\b{_NUMBER}[\s-]+(?:and a half )?(?:seconds?|minutes?|mins?|hours?|hrs?|days?|weeks?)\b", " ", words, flags=re.I))
    day, clock, plain = ahead.date() if ahead else _day_said(words, now.date()), None, False
    part = next((name for name in _PART if re.search(rf"\b{name}\b", words, re.I)), "")
    if m := _HOUR_SAID.search(words):
        raw = m[1] or m[4] or m[7]
        hour, minute = int(raw), int(m[2] or m[5] or m[8] or 0)
        half = (m[3] or m[6] or "").lower()
        if not half and not part and 0 < hour <= 12 and (theirs := _HOUR_SAID.search(model)) \
                and int(theirs[1] or theirs[4] or theirs[7]) == hour:
            half = (theirs[3] or theirs[6] or "").lower()
        if not half and not part and 4 < hour < 12 and _EVENING.search(words):
            half = "p"
        if hour > 23 or minute > 59:
            return None
        if half.startswith("p") or (not half and (
                part in ("noon", "afternoon", "evening") and 0 < hour < 12 or part in ("tonight", "night") and 4 < hour < 12)):
            hour = hour % 12 + 12
        elif half.startswith("a"):
            hour %= 12
        if part in ("tonight", "night", "midnight") and not half and (hour in (0, 12) or hour < 5):
            # "tonight at 12", "tomorrow night at 1": after midnight, the day after the one they name.
            hour %= 12
            after = dt.datetime.combine(day or now.date(), dt.time(hour, minute))
            if part != "midnight" and not (now.hour < 5 and after > now and after.date() == now.date()):
                day = (day or now.date()) + dt.timedelta(days=1)
        plain = not half and not part and 0 < hour <= 12 and not raw.startswith("0")
        clock = dt.time(hour, minute)
    elif part:
        clock = dt.time(_PART[part])
    if day is None and not re.fullmatch(r"\W*(?:at )?midnight\W*", words, re.I):      # (that is the next one after `now`)
        found = _system_date(re.sub(r"\bthe (?=\d{1,2}(?:st|nd|rd|th)\b)", "", words, flags=re.I))
        if found is not None and found.date() != dt.date.today():
            day = found.date()
    if day is None and clock is None:
        return None
    found = dt.datetime.combine(day or now.date(), clock or dt.time(9))
    if clock is None and found <= now:
        return None                                      # "today", with the day half over: nobody said when
    if found.date() == now.date() and found <= now:
        later = found + dt.timedelta(hours=12)
        found = later if plain and later > now and later.date() == now.date() else found + dt.timedelta(days=1)
    if plain and 0 < found.hour < 7 and found.date() > now.date():
        found += dt.timedelta(hours=12)                  # nobody is reminded of a call at five in the morning
    return found if found > now else None


_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_WITH_MONTH = re.compile(rf"\b{_MONTH}\.? (?:the )?\d{{1,2}}(?:st|nd|rd|th)?\b|\b\d{{1,2}}(?:st|nd|rd|th)? (?:of )?{_MONTH}\b", re.I)
_THE_NTH = re.compile(r"\bon the (\d{1,2})(?:st|nd|rd|th)\b(?! (?:floor|street|avenue|time|page|of|line|try|row|day|week|anniversary)\b)"
                      r"|\bthe (\d{1,2})(?:st|nd|rd|th)(?=\s*(?:$|[.,!?]|(?:at|in the|by|around|morning|afternoon|evening)\b))", re.I)


def _day_said(words: str, today: dt.date) -> dt.date | None:
    if re.search(r"\bday after tomorrow\b", words, re.I):
        return today + dt.timedelta(days=2)
    if re.search(r"\btomorrow\b", words, re.I):
        return today + dt.timedelta(days=1)
    if re.search(r"\b(?:today|tonight)\b", words, re.I):
        return today
    for n, name in enumerate(_WEEKDAYS):
        if re.search(rf"\b{name}\b", words, re.I):
            return today + dt.timedelta(days=(n - today.weekday()) % 7 or 7)
    if not _WITH_MONTH.search(words) and (m := _THE_NTH.search(words)):          # "on the 5th": the next one there is
        for months in range(13):
            year, month = divmod(today.year * 12 + today.month - 1 + months, 12)
            try:
                found = dt.date(year, month + 1, int(m[1] or m[2]))
            except ValueError:                           # (no 31st in this one)
                continue
            if found >= today:
                return found
    return None


# The day words of the languages Mint speaks most: the system reads dates in the Mac's own language only, and a small
# model does not always put them in English.
_DAYS = {"Monday": "lundi lunes montag lunedì segunda-feira somvar सोमवार", "Tuesday": "mardi martes dienstag martedì terça-feira mangalvar मंगलवार",
         "Wednesday": "mercredi miércoles mittwoch mercoledì quarta-feira budhvar बुधवार",
         "Thursday": "jeudi jueves donnerstag giovedì quinta-feira guruvar गुरुवार",
         "Friday": "vendredi viernes freitag venerdì sexta-feira shukravar शुक्रवार",
         "Saturday": "samedi sábado samstag sonnabend sabato shanivar शनिवार", "Sunday": "dimanche domingo sonntag domenica ravivar रविवार",
         "tomorrow": "demain mañana domani amanhã morgen kal कल", "tonight": "ce-soir esta-noche stasera heute-abend आज-रात",
         "today": "aujourd'hui hoy heute oggi hoje aaj आज"}
_DAY_WORDS = {word.replace("-", " ") if word.endswith(("soir", "noche", "abend", "रात")) else word: day
              for day, words in _DAYS.items() for word in words.split()}
_HOUR = re.compile(r"(?:\b(?:à|um|alle|às|a las|a la)\s+)(\d{1,2})(?:\s*(?:h(?=\d|\b)|uhr\b|heures?\b|horas?\b))?(?:[:.]?(\d{2}))?|\b(\d{1,2})\s*(?:h(?![a-z])|uhr|heures?|baje|बजे)(\d{2})?",
                   re.I)


_HOURS = {word: n for n, word in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}


_SOME_HOUR = rf"(\d{{1,2}}|{'|'.join(_HOURS)})"
_SOME_MINUTES = {"five": 5, "ten": 10, "a quarter": 15, "quarter": 15, "fifteen": 15, "twenty": 20, "half": 30, "thirty": 30, "forty": 40, "fifty": 50}


def _clock(words: str) -> str:
    """"half past nine" -> "at 9:30", "at 6 thirty" -> "at 6:30"."""
    hour = lambda said: _HOURS.get(said.lower()) or int(said)            # noqa: E731
    minutes = lambda said: _SOME_MINUTES.get(said.lower()) or int(said)  # noqa: E731

    def past(m) -> str:
        return f"at {hour(m[2])}:{minutes(m[1]) % 60:02}"

    def before(m) -> str:
        return f"at {(hour(m[2]) - 2) % 12 + 1}:{60 - minutes(m[1]):02}"
    some = "|".join(sorted(_SOME_MINUTES, key=len, reverse=True))
    words = re.sub(rf"\b(?:at |by |around )?(?:um )?\bhalb {_SOME_HOUR}\b", lambda m: f"at {(hour(m[1]) - 2) % 12 + 1}:30", words, flags=re.I)
    words = re.sub(rf"\b(?:(?:at|by|around) )?({some}|[1-5]?\d)(?: minutes?)? past {_SOME_HOUR}\b", past, words, flags=re.I)
    words = re.sub(rf"\b(?:(?:at|by|around) )?(a quarter|quarter) (?:to|till|before) {_SOME_HOUR}\b", before, words, flags=re.I)
    words = re.sub(rf"\b(?:at|by|around) ({some}|[1-5]?\d)(?: minutes?)? to {_SOME_HOUR}\b(?!:)", before, words, flags=re.I)
    return re.sub(rf"\b(at|by|around|till|until|from) {_SOME_HOUR} (ten|fifteen|twenty|thirty|forty|fifty|[1-5]\d)\b(?!\s*(?:%|{_UNIT}|percent|people|dollars|euros))",
                  lambda m: f"{m[1]} {hour(m[2])}:{minutes(m[3]):02}", words, flags=re.I)


def _in_english(words: str) -> str:
    words = _clock(words)
    for word, day in sorted(_DAY_WORDS.items(), key=lambda pair: -len(pair[0])):
        words = re.sub(rf"(?<!\w){re.escape(word)}(?!\w)", day, words, flags=re.I)
    words = re.sub(rf"\b(at|by|around|till|until) ({'|'.join(_HOURS)})\b(?! (?:minutes?|hours?|seconds?|days?|weeks?)\b)",
                   lambda m: f"{m[1]} {_HOURS[m[2].lower()]}", words, flags=re.I)
    words = re.sub(r"\b(at|by) (\d{1,2})(?![\d:.]|\s*(?:[ap]\.?m|o'clock))\b", r"\1 \2:00", words, flags=re.I)
    return _HOUR.sub(lambda m: f" at {m.group(1) or m.group(3)}:{m.group(2) or m.group(4) or '00'}", words)


def _system_date(words: str) -> dt.datetime | None:
    try:
        import Foundation
        detector, _ = Foundation.NSDataDetector.dataDetectorWithTypes_error_(Foundation.NSTextCheckingTypeDate, None)
        for match in detector.matchesInString_options_range_(words, 0, (0, len(words.encode("utf-16-le")) // 2)):
            if match.date() is not None:
                return dt.datetime.fromtimestamp(match.date().timeIntervalSince1970())
    except Exception:
        return None
    return None


def spoken_time(when: dt.datetime, now: dt.datetime) -> str:
    clock = f"{when:%-I:%M %p}".replace(":00", "")
    days = (when.date() - now.date()).days
    day = "" if days == 0 else "tomorrow " if days == 1 else f"on {when:%A} " if days < 7 else f"on {when:%B %-d} "
    return f"{day}at {clock}"
