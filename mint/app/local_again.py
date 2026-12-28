# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint without Gemini: words said while the request before them has not been answered yet. A pause makes two of one
sentence, people mumble "okay" while they wait, change their mind, correct a name, or ask for a second thing. Small
rules, no model: what is unsure is a second request, and then nothing of either is lost."""
from __future__ import annotations

import re

from mint.app.local_actions import _ASKS, _NUMBERS, _TENS, _UNIT

_WAITING = re.compile(r"^\W*(?:(?:okay|ok|thanks?|thank you|hmm+|mm+|uh+|um+|mhm|ah+|oh|yeah|yes|yep|right|good|great|please|alright|cool|sure|"
                      r"so|well|and|very much|a lot|danke|gracias|merci|ja|s[ií]|oui|haan|theek hai|accha)\W*)+$", re.I)
_MUMBLE = re.compile(r"^\W*(?:(?:hmm*|mm+|mhm|uh+|um+|er+m?|ah+)\b\W*)+$", re.I)
_LEAD = r"^\W*(?:(?:and|but|or|oh|ah+|nah|hmm+|okay|ok|please|hey|mint|no|nope|actually|wait|sorry|you know what|uh+|um+|well)\b\W*)*"
_VERBS = (r"(?:stop|cancel|never ?mind|forget|scratch|scrap|skip|drop|quiet|hush|shut up|leave|hold on|stopp|halt|warte|abbrechen|vergiss|cancela|"
          r"olvida(?:lo)?|olv[ií]dalo|espera|arr[eê]te|annule|laisse|attends|basta|aspetta|ruko|rehne do)")
_IT = r"(?:\W+(?:it|that|this|everything|about|all|please|mint|now|stop|no|never ?mind|es|das|lo|tout))*"
_DROPPED = re.compile(rf"{_LEAD}(?:{_VERBS}{_IT}|(?:don'?t|do not)(?!\W+(?:disturb|forget)\b)(?!\W+worry\W*$)(?:\W+\w+)?"
                      r"(?:\W+(?:it|that|this|them|anything|bother|now|yet|about))*)\W*$|"
                      r"^\W*(?:(?:no|nope|wait|nein|non|nahi|oh)\W*)+$", re.I)
# ... and with a remark after it: "forget it, I'll do it later". Not "forget to", "cancel that order".
_NOT_THAT = re.compile(rf"{_LEAD}(?:never ?mind|(?:forget|scratch|scrap|skip|drop|cancel|leave)\W+(?:about\W+)?(?:it|that|this)(?=\W*$|\s*[^\w\s']|"
                       r"\s+(?:i|i'll|i'm|we|we'll|for|please|and|then|because|thanks?|you|now|actually)\b)|forget (?:what )?i (?:asked|said)|"
                       r"i(?:'ve| have)? changed my mind|let'?s not(?!\W+forget)|no,? (?:thanks?|thank you|need(?!\W+to))|not now|don'?t bother)\b", re.I)
_INSTEAD = re.compile(rf"{_LEAD}{_VERBS}{_IT}(?:\W*[^\w\s']\W*|\s+)(?:(?:and|then|but|just)\s+)*(.+)$", re.I)
_CORRECTED = re.compile(r"^\W*(?:(?:oh|ah+|uh+|um+|and|but)\W+)*(?:no|nope|actually|sorry|wait|i mean|i meant|make (?:it|that)|rather|not|"
                        r"(?:don'?t|do not)(?!\W+(?:disturb|worry)\b)|nein|nicht|non|pas)\b", re.I)
# What was said so far can't be all of it: "send a message to". (A question may end so: "who is that from?")
_HANGING = re.compile(r"(?:^|\s)(?:to|the|an?|for|and|or|with|from|of|saying|called|named|my|if|because|und|oder|mit|für|eine?n?|que|con|"
                      r"para|una?|et|ou|avec|pour|une)[\s.,\u2026-]*$", re.I)
_QUESTION = re.compile(r"^\W*(?:who|whose|what|which|where|when|how|why|is|are|was|were|do|does|did)\b|\?\s*$|\b(?:i|you|we|they|he|she) (?:was|were|am|are|is)\b.*\w+ing\b", re.I)
# What comes now goes on from it: "that I will be late", "and scroll down", "on Friday at nine".
_GOES_ON = re.compile(r"^\W*(?:that(?!'?s\b|\W+(?:is|was|will do|one|works)\b)|and|or|but|saying|to|because|und|oder|dass|que|et|ou)\s+\w|"
                      r"^\W*(?:at|in|on|for|with|from|by|about|when|if|until|before|after|tomorrow|tonight|today|mit|um|für|para|con|avec|pour)\b"
                      r"(?:\s+[^\s,]+){0,4}\s*$", re.I)
_ALSO = re.compile(r"^\W*(?:(?:oh|and|then|also|okay|ok|please|so)\b\W*)+", re.I)
_THERE = re.compile(r"^(?:scroll|click|press|type|go (?:to|back|down|up)|select|tick|fill|search|find|play|write|add|put|reply)\b", re.I)


_SORRY = re.compile(r"^\W*(?:(?:oh|uh+|um+|and|but|no|nope|actually|sorry|wait|i mean|i meant|make (?:it|that)|rather|nein|non)\b\W*)+", re.I)
_SOME = "|".join(sorted((k for k in _NUMBERS if k not in ("a", "an", "half an")), key=len, reverse=True))
_TWO = rf"(?:{'|'.join(_TENS)})[\s-](?:one|two|three|four|five|six|seven|eight|nine)"
_NUMBER = re.compile(rf"\b(?:{_TWO}|\d+(?:[:.]\d+)?|{_SOME})(?:\s?(?:am|pm|a\.m\.|p\.m\.|%|percent|o'clock|{_UNIT}))?(?!\w)", re.I)
_OPEN = re.compile(r"^(\W*(?:please |can you |could you )*(?:open|launch|start|switch to|abre|ouvre|öffne))\s+(?:the |la |el |le )?\S+(?:\s+\S+)?\W*$", re.I)


def _kind(number: str, before: str) -> str:
    """"at 5", "5 pm": a time. "5 minutes": a length. "5": an amount."""
    if re.search(r"(?:\b(?:at|by|around|until|till|um)|\bà|a las)\s+$", before, re.I) or re.search(r"[ap]\.?m|o'clock|\d:\d", number, re.I):
        return "time"
    return "length" if re.search(rf"\s{_UNIT}$", number, re.I) else "amount"


def _put_right(before: str, words: str) -> str:
    """"set the volume to 30" + "no, forty" -> "set the volume to forty"; "open Safari" + "no, Chrome" -> "open Chrome".
    "" when it isn't as plain as that: the model reads both sentences."""
    now = re.sub(r"\W*(?:please|instead)?\W*$", "", _SORRY.sub("", words), flags=re.I)
    new, old = _NUMBER.search(now), list(_NUMBER.finditer(before))
    if new and len(old) == 1 and re.fullmatch(r"(?:(?:at|to|for|um|auf|a las|à)\s+)?", now[:new.start()], re.I) and new.end() == len(now):
        kind, was = _kind(new[0], now[:new.start()]), _kind(old[0][0], before[:old[0].start()])
        if kind not in ("amount", was):
            return ""                                            # ("buy 2 tickets" + "no, at 5" is no five tickets)
        tail = re.search(rf"(?:am|pm|a\.m\.|p\.m\.|%|percent|o'clock|{_UNIT})$", old[0][0], re.I)      # ("at 5 pm" + "six": still pm)
        plain = kind == "amount" or re.fullmatch(rf"\d+(?:[:.]\d+)?|{_TWO}|{_SOME}", new[0], re.I)
        return before[:old[0].start()] + new[0] + (f" {tail[0]}" if tail and plain else "") + before[old[0].end():]
    if (m := _OPEN.match(before)) and now and len(now.split()) <= 3 and not _ASKS.search(now) and not re.match(r"(?:not|don'?t|in|on|with|the other)\b", now, re.I):
        return f"{m[1]} {now}"
    return ""


def waiting(words: str) -> bool:
    """"okay", "hmm", "thanks": nothing new is asked."""
    return bool(_WAITING.match(words))


def unfinished(before: str) -> bool:
    return bool(_HANGING.search(before)) and not _QUESTION.search(before)


def half_said(words: str) -> bool:
    """"I want to", "can you", "what about the": the rest is still to come. Not "turn the lights on"."""
    return unfinished(words) or bool(re.search(r"\b(?:the|an?|my|and|or|because|(?:can|could|would|will) you)[\s.,\u2026-]*$", words, re.I))


def corrects(words: str) -> bool:
    """"no, make it ten": of what was asked last, whatever has become of it."""
    return bool(_CORRECTED.match(words.replace("\u2019", "'")))


def said_again(before: str, words: str) -> tuple[str, str]:
    """`words` came while `before` had not been answered -> what to do, and the words for it:
    "wait" (nothing new: go on), "instead" (only these now), "together" (one request), "both" (one after the other)."""
    words = words.replace("\u2019", "'").strip()
    half = unfinished(before)
    if _MUMBLE.match(words):
        return "wait", ""
    if half and (waiting(words) or re.fullmatch(r"\W*no\W*", words, re.I)):
        return "together", f"{before.rstrip(' .,')} {words}"     # "reply to Sam saying" ... "thanks"
    if waiting(words):
        return "wait", ""
    if _DROPPED.match(words):
        return "instead", words
    if (rest := after_stop(words)):
        return "instead", rest
    if re.match(r"\W*forget (?:that |what )?i said\b.+\b(?:say|make it|put|use|it'?s)\b", words, re.I):
        return "together", f"{before.rstrip(' .,')}. {words}"
    if _NOT_THAT.match(words):
        return "instead", words
    if _CORRECTED.match(words):
        if _QUESTION.match(_SORRY.sub("", words)):
            return "instead", _SORRY.sub("", words)              # "actually, what's the time in Tokyo"
        if (right := _put_right(before, words)):
            return "together", right
        return "together", f"{before.rstrip(' .,')}. {words}"
    if half:
        return "together", f"{before.rstrip(' .,')} {words}"
    own = _ALSO.sub("", words)
    if own != words and _ASKS.search(own) and not _THERE.match(own):
        return "both", own                                       # "and then tell me what is on my calendar"
    if _GOES_ON.match(words):
        return "together", f"{before.rstrip(' .,')} {words}"
    return "both", words


def after_stop(words: str) -> str:
    """"stop, open Slack instead" -> "open Slack"; "" when nothing else is asked for ("stop", "stop the music")."""
    m = _INSTEAD.match(words.replace("\u2019", "'").strip())
    rest = re.sub(r"[\s,]+instead\W*$", "", m[1], flags=re.I).strip() if m else ""
    if re.search(r"\b(?:that|this)\s+$", words[:m.start(1)], re.I) if m else False:
        return ""                                                # ("cancel that order")
    return rest if _ASKS.search(rest) else ""


def drops(words: str) -> bool:
    """"stop", "never mind", "stop, open Slack instead": it ends what was asked before."""
    words = words.replace("\u2019", "'").strip()
    return bool(_DROPPED.match(words) or after_stop(words))


def gives_up(words: str) -> bool:
    """"never mind": of everything said until now. (A "no" or "wait" may be to somebody else.)"""
    return bool(re.match(r"\W*(?:(?:oh|no|okay|ok|mint)\W+)*(?:never ?mind|(?:forget|cancel) (?:it|that|everything))\W*$", words, re.I))


def plainly_of(before: str, words: str) -> bool:
    """Can `words` only be about `before`, the request that has no answer yet? The rest of it, a corrected number."""
    words = words.replace("\u2019", "'").strip()
    if waiting(words) or drops(words) or (_NOT_THAT.match(words) and not re.match(r"\W*not now\W+\w", words, re.I)):
        return True
    return bool(before) and (unfinished(before) or bool(_CORRECTED.match(words) and _put_right(before, words)) or
                             bool(_GOES_ON.match(words)) and not re.match(r"\W*(?:and|or|but|because|und|oder|et|ou)\b", words, re.I))
