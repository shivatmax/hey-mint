# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Honest "done": nothing is called finished while it is still running.

7 Dec, 02:26-02:30: the voice model said "Done, Boss! Everything back" and later "All done." right after starting
the screen operator, 40 s before the operator's real answer ("Finder keeps snapping the icons back..."). Both
claims were false. Three layers now:

1. a tool that only STARTS work says so (`started()`: "STARTED, not finished"), and carries no word of completion;
2. the spoken outcome comes only from the finish message the operator / job pushes to the model (`finish_message`);
3. if the model claims completion while work is still running anyway (`correction()`), Mint tells it at once, so it
   corrects itself out loud instead of leaving the false "done" standing.
"""

from __future__ import annotations

import re

STOPPED_SAY = "Stopped by you."

# A claim that something is finished/undone/put back. Questions and plans ("shall I...", "I'll tell you when it's
# done") are not claims.
_CLAIM = re.compile(
    r"\b(all done|done|it'?s done|that'?s done|finished|completed|all set|all sorted|sorted|"
    r"everything(?:'s| is)? (?:back|restored|done|in place|where it was)|(?:put|placed|moved|set) (?:it|them|everything) "
    r"back|back (?:where|as) (?:it|they) (?:was|were)|restored|i(?:'ve| have) (?:moved|put|arranged|organi[sz]ed|"
    r"tidied|cleaned|done))\b", re.I)
_FUTURE = re.compile(r"\b(when|once|as soon as|after|until|will be|i'?ll|i will|let you know|not done|not finished|"
                     r"isn'?t done|still|working on|on it|in progress|shall i|should i|want me)\b", re.I)


def claims_done(said: str) -> bool:
    """Does what Mint said claim that something is finished?"""
    text = " ".join(str(said or "").split())
    if not text:
        return False
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if _CLAIM.search(sentence) and not _FUTURE.search(sentence) and "?" not in sentence:
            return True
    return False


# --- "I did it", with nothing done ----------------------------------------------------------------------------------

# 22 Dec audit: "I've sent it.", "Sent!", "Added to your calendar." after no call, or only failed ones, were never
# challenged (claims_done above only matters while something is running).
_OPENED = r"(?:opened|closed|quit|launched|switched to|brought up|pulled up)"
_DID = (r"(?:sent|added|set|saved|deleted|removed|booked|moved|created|scheduled|renamed|copied|emailed|e-mailed|"
        r"messaged|replied|posted|shared|turned (?:on|off|up|down)|switched (?:on|off)|paused|muted|unmuted|"
        r"cancell?ed|installed|downloaded|trashed|updated|changed|started|queued|drafted|put|made(?! sure))")
_VERB = rf"(?:{_DID}|{_OPENED})"
_LEAD = r"^(?:(?:ok(?:ay)?|sure|alright|right|yes|yep|great|there)[,.!:]*\s+)?(?:all )?"
_THING = r"(?:reminder|timer|alarm|event|meeting|note|message|email|e-mail|mail|file|entry|invite)"
_PASSIVE = r"(?:set|sent|saved|booked|added|created|deleted|scheduled|moved|cancell?ed|done|turned (?:on|off))"
_SAID_DONE = [re.compile(p, re.I) for p in (
    rf"\bI(?:'ve| have)?(?: just| now| also)*(?: gone ahead and)? (?P<verb>{_VERB})\b",
    rf"{_LEAD}(?P<verb>done|sent|added|saved|deleted|removed|booked|moved|created|scheduled|renamed|copied|paused|"
    rf"muted|opened|closed|set|posted|shared|cancell?ed|trashed|turned (?:on|off|up|down))\b"
    r"(?=\s*(?:[.!,;:]|$|(?:it|that|this|them|to|in|for|on|at|as|the|your|a|an)\b))",
    rf"\b(?:your (?:[\w'-]+ ){{0,3}}?{_THING} (?:is|has been)(?: now)?|"
    rf"the (?:[\w'-]+ ){{0,3}}?{_THING} (?:has been|is now)) (?P<verb>{_PASSIVE})\b",
    rf"\b(?:it|that)(?:'s| is| has been|'s been)(?: now| all)? (?P<verb>{_PASSIVE})\b",
    rf"{_LEAD}{_THING} (?P<verb>set|sent|added|saved|booked|created|deleted)\b",
    rf"\bconsider (?:it|that|(?:the|your) (?:[\w'-]+ ){{1,5}}?)(?: \w+ly)? ?(?P<verb>done|switched (?:on|off)|{_PASSIVE})\b")]
_ONLY_DONE = re.compile(r"\W*(?:(?:ok(?:ay)?|sure|alright|right|yes|yep|great|there|all)\W+)*(?:done|set)\b", re.I)
_HOW_THINGS_ARE = _SAID_DONE[2:4]        # "your meeting is scheduled", "it has been sent"
# The request only asks to look ...
_LOOKING = re.compile(r"^\W*(?:(?:ok(?:ay)?|so|and|please|hey mint|mint)\W+)*(?:(?:can|could|will|would) you\W+)?"
                      r"(?:please\W+)?(?:check|look|see|find|show|verify|pull up|view|list|tell me (?:if|whether))\b",
                      re.I)
_QUOTED = re.compile(r'"[^"]*"|\u201c[^\u201d]*\u201d|\u2018[^\u2019]*\u2019(?!\w)')
# Words before the claim that make it a plan, a condition or somebody else's account.
_NOT_YET = re.compile(r"\b(if|when|once|as soon as|after|until|before|will|shall|should|can|could|would|may|might|"
                      r"want me|to|not|never|says?|said|wrote|writes|reads|according)\b|n't\b|'ll\b", re.I)
_EARLIER = re.compile(r"\b(already|earlier|yesterday|ago|previously|last (?:night|week|month|time)|this morning|"
                      r"you(?:'ve| have)? (?:sent|added|set|saved|deleted|moved|made|created|booked|opened)|yourself)\b",
                      re.I)
_ASKING = re.compile(r"^\W*(?:(?:hey )?mint\W+)?(?:what|when|where|who|whom|why|how|which|did|do you|does|have|has|"
                     r"is|are|was|were|am i|explain|describe|tell me (?:a|about|how|what|why)|summari[sz]e|read)\b", re.I)
_CALLED_OFF = re.compile(r"^\W*(stop|cancel|never ?mind|forget it|leave it|don'?t)\b", re.I)
# ... and not to do something after looking ("check my calendar and add a standup").
_THEN_DO = r"(?:\b(?:and|then|also)\b|[,;.])\W*(?:(?:then|please|also)\W+)*"
# The request asks for something to be done now: only this request's own calls can back a claim.
_ORDER = re.compile(r"\b(send|add|set|save|delete|remove|book|move|create|make|schedule|rename|copy|email|mail|message|"
                    r"reply|post|share|turn|switch|pause|play|mute|cancel|install|download|trash|update|change|start|"
                    r"put|open|close|quit|remind|write|draft|text|tell)\b", re.I)
# ... as a command: "and email Sam", "can you send it", not "did you just send it?", "no need to send it again",
# "message looks good" or "tell me the time".
_COMMAND = re.compile(
    r"(?:^|[,;:.!?(]|\b(?:and|then|also|so|but|(?:can|could|will|would) you|(?:want|need|like) you to|let'?s|lets|go ahead and)\b)\W*"
    r"(?:(?:and|then|also|please|now|just|so|ok(?:ay)?|mint|hey|yes|yeah|yep|no|haan|thanks|(?:can|could|will|would) you)"
    r"\b\W*)*" + _ORDER.pattern +
    r"(?! (?:me (?:the time|the date|a joke|a story|about|what|when|where|who|why|how|if|whether|more)|us about|sure)\b)"
    r"(?! it (?:quick|quickly|short|fast|brief|snappy)\b)"
    r"(?! (?:is|was|looks?|looked|sounds?|seems?|went|gone|sent|that\W*$)\b)", re.I)
_ONLY_OPENS = {"open", "close", "quit", "switch"}
_A_PAGE_DOES = {"play", "create", "make", "start", "put", "draft", "write"}        # docs.new, a video: never "send it"
# "start Spotify" only opens; "start a timer", "put milk on my list" don't.
_KEPT_THING = re.compile(r"\b(?:timer|stopwatch|alarm|record\w*|list|calendar|reminders?|notes?|event|meeting|call|download|backup)\b", re.I)
# "start Notes", "put my calendar on screen": only shown, though it names one of those.
_JUST_SHOWN = re.compile(r"\W*(?:(?:please|ok(?:ay)?|hey|mint|just|now|can you|could you)\W+)*(?:start|put)(?: up)?(?: (?:the|my|apple))* (?:notes|calendar|reminders)"
                         r"(?: app)?(?: up)?(?: on (?:the |my )?screen| in front)?(?:\W+(?:please|now|for me))*\W*", re.I)
_LOOK_THEN_DO = re.compile(_THEN_DO + _ORDER.pattern, re.I)

_TELL_OTHERS = re.compile(r"\btell (?!me\b|us\b)", re.I)


# "Check for updates and install the new version of Mint" - "I'm already up to date, Boss!", with no look at all, one minute
# after a release (22 Dec, live). Only what Mint says about itself: Slack, the Mac or a repo being up to date is not this.
_ADDRESSED = re.compile(r"^\W*(?:(?:ok(?:ay)?|so|and|please|hey|mint)\W+)+|\W+(?:(?:hey )?mint|please|now|boss)\W*$", re.I)
_OWN_UPDATE = re.compile(
    r"\bupdate (?:yourself|(?:hey )?mint)\b|\b(?:hey )?mint(?:'s)? (?:updates?|version)\b|\byour (?:own |latest |new )?(?:updates?|version)\b(?! of)|"
    r"\b(?:updates?|version|release) (?:for|to|of) (?:yourself|you|(?:hey )?mint)\b|"
    r"\b(?:are you|is (?:hey )?mint) (?:(?:up[ -]to[ -]date|updated)\b(?! (?:on|with|about|for))|(?:on |running )*the (?:latest|newest) version)", re.I)
_ANY_UPDATE = re.compile(
    r"(?:(?:can|could|would|will) you |please |go |just )*(?:check (?:for|if there(?: is|'s| are))|look for|is there|are there|install|get|"
    r"download|update to) (?:(?:the|an?|any|new|newer|newest|latest|available|most recent) )*(?:updates?|version|release)(?: available| out)?"
    r"(?: and (?:install|get|download) (?:it|them))?(?: (?:please|now|today|for me))*\W*", re.I)
# (then the end, or "now", "of Mint" ...: not "the latest version of macOS", "up to date on your emails")
_NEWEST = (r"(?:up[ -]to[ -]date|(?:the )?(?:latest|newest|most recent)(?: (?:version|release|update|one))?)\b"
           r"(?!\s+(?!(?:now|already|boss|anyway|again|available|there is|and|so|of me|of (?:hey )?mint)\b|v?\d)\w)")
_WORDS = r"(?: (?:running|(?!\w+ing\b)\w+)){0,4} "              # ("I'm downloading the latest version" is no such claim)
_I_AM_NEWEST = re.compile(rf"\b(?:i'm|i am|(?:hey )?mint is|my version is){_WORDS}{_NEWEST}", re.I)
_YOU_NEWEST = (rf"\byou(?:'re| are| have|'ve got){_WORDS}{_NEWEST}|"
               r"^\W*(?:(?:yes|yep|yeah|no|nope|already|all|still|everything(?:'s| is))\W+)*up[ -]to[ -]date\b(?! (?:on|with|about))")
_NONE_NEWER = re.compile(rf"{_YOU_NEWEST}|"
                         r"\b(?:no|not any|aren't any|isn't an?y?) (?:new(?:er)? |available )*(?:updates?|versions?|releases?)\b"
                         r"(?! (?:from|in|on|about|to|with)\b)", re.I)
_UNSURE = re.compile(r"\b(?:if|whether|not sure|let me|not certain|don't know|i'll|once|when)\b", re.I)


# "I'm not up to date, 1.3.0 is out", "I couldn't check": the honest answer
_DENIES = re.compile(r"\b(?:not|never|unable|cannot|about to|failed)\b|n't\b", re.I)


_POLITELY = r"(?:(?:can|could|would|will) you |please |go (?:ahead and )?|just |now |then |also )*"
_WHEN = r"(?: (?:please|now|right now|today|for me|boss|to the (?:latest|newest|new)(?: version)?))*"
_KIND = r"(?:(?:the|your|an?|any|own|new|newer|newest|latest|available|current) )*"
_ITSELF = r"(?:yourself|you|(?:hey )?mint)"
_UPDATE_SELF = re.compile(rf"{_POLITELY}(?:update|upgrade) (?:yourself|(?:hey )?mint){_WHEN}", re.I)
_INSTALL_ONE = re.compile(rf"{_POLITELY}(?:install|get|download|put in) {_KIND}(?:updates?|version|release)(?P<own> (?:of|for|to) {_ITSELF})?{_WHEN}",
                          re.I)
_INSTALL_IT = re.compile(rf"{_POLITELY}(?:install|get|download) (?:it|them|that|one)(?: if (?:there is|there's) one)?{_WHEN}", re.I)
_VERSION_ASKED = re.compile(
    rf"{_POLITELY}(?:check (?:for|if there(?: is|'s| are))|look for|is there|are there|do you have|what(?: is|'s)|which(?: is|'s)|what about) "
    rf"{_KIND}(?:(?:updates?|version|release)(?: (?:available|out))? (?:of|for|to) {_ITSELF}|(?:hey )?mint(?:'s)? (?:updates?|version))"
    rf"(?: (?:available|out|yet))*{_WHEN}|"
    rf"{_POLITELY}(?:check )?(?:what|which) version (?:of (?:hey )?mint )?(?:are you|is this|do i have|am i (?:on|running|using))(?: on| running)?{_WHEN}|"
    rf"(?:are you|is (?:hey )?mint) (?:already |still )?(?:up[ -]to[ -]date|updated|(?:on |running )*the (?:latest|newest) version){_WHEN}", re.I)
# The same in other languages: do it, or only tell.
_UPDATE_YOU = re.compile(r"(?:(?:aktualisiere?|update) dich|actual[ií]zate|mets[- ]toi à jour|aggiornati|atuali[zs]a?e?[- ](?:se|te)|"
                         r"(?:apne aap|apne|khud) ko update (?:karo|kar(?: do| lo)?)|(?:खुद|अपने आप|अपने) को अपडेट (?:करो|कर लो|करें))"
                         r"(?: (?:bitte|jetzt|por favor|ahora|maintenant|s'il te plaît|adesso|agora|abhi|अभी))*", re.I)
_YOUR_VERSION = re.compile(r"[¿¡]?(?:(?:welche|was für eine) version (?:hast|bist) du|bist du (?:noch |schon )?(?:aktuell|auf dem neue?sten stand)|"
                           r"qué versión (?:tienes|eres)|estás actualizad[oa]|quelle version (?:es|as)[- ]tu|(?:es[- ]tu|tu es) à jour|"
                           r"che versione (?:sei|hai)|sei aggiornato|(?:tumhara|tera|aapka|apka) version (?:kya|kaun ?sa) hai|(?:तुम्हारा|आपका) वर्जन (?:क्या|कौन सा) है|"
                           r"is (?:there )?a new(?:er)? (?:hey )?mint(?: (?:out|available|yet))*|what(?: is|'s) your (?:current )?version(?: number)?|(?:what|which) version do you have|do you have the (?:latest|newest) update|"
                           r"(?:are there |do you have )?any (?:new )?updates for (?:you|(?:hey )?mint)(?: available)?)", re.I)
_LOOK_FOR_ANY = re.compile(r"(?:(?:can|could|would|will) you |please |go |just )*(?:check|look|is there|are there)\b", re.I)
_ANY_NEWS = re.compile(r"(?:(?:do you have|have you got|got) )?any (?:new |available )*updates?(?: available| out)?(?: (?:now|today|yet))*", re.I)
# ... answered with "no updates" and no other words than these ("no updates yet, the job is still running" is about the job)
_NO_MORE_THAN = frozenset("""a all already an and any anything are aren't at available boss can't checked currently date don't everything everything's
    far fine for found good have haven't hey i i'm i've is isn't it it's just latest looks like me mint moment my new newer newest no nope not nothing
    now of ok on out release releases right see set so sorry that the there there's these this time to today up update updates
    version versions we yes yet you you're your""".split())
_NOTHING_NEW = re.compile(r"\bup[ -]to[ -]date\b|(?:\b(?:no|not)|n't)\b.*\b(?:updates?|versions?|releases?)\b|"
                          r"\b(?:latest|newest) (?:update|version|release)\b|\bnothing newer\b", re.I)
_STILL_NONE = re.compile(r"\bstill (?=no (?:new |available )*updates?\b|(?:fully )?up[ -]to[ -]date\b|(?:on|have) the )|\brunning (?=the (?:latest|newest)\b)", re.I)
_NEWEST_IS = re.compile(_YOU_NEWEST, re.I)
_OTHER_MINT = re.compile(r"\b(?:linux mint|mint mobile)\b", re.I)
# Mint saying it is the newest, or was updated.
_CLAIMS = (re.compile(rf"\b(?:i'm|i am|(?:hey )?mint is|my version is)(?: (?:already|now|still|currently|fully|all|on|running|using|at))* {_NEWEST}", re.I),
           re.compile(r"\bi(?:'ve| have)? (?:just |already |now )*updated myself\b|\b(?:latest|newest) version of (?:hey )?mint (?:is|was) ", re.I),
           re.compile(r"^\W*(?:(?:ja|oui|sí|sì|sim|yes|haan)\W+)?(?:ich bin|je suis|(?:ya )?estoy|sono|estou)(?: \w+){0,3} (?:aktuell|auf dem neue?sten stand|à jour|"
                      r"actualizad[oa]|aggiornat[oa]|atualizad[oa])\W*$", re.I))
_A_VERSION = re.compile(r"\b(?:updat\w*|upgrad\w*|version\w*|versión|versione|versão|latest|newest|newer|up[ -]to[ -]date|outdated|current|"
                        r"neue?ste\w*|aktuell\w*|aktualisier\w*|actuali[sz]\w*|actualíz\w*|à jour|aggiorn\w*|atuali[sz]\w*)\b|अपडेट|वर्जन|वर्ज़न", re.I)
# "how do you say I'm up to date in French", "what do I reply": the words are for someone else
_WORDS_WANTED = re.compile(r"\b(?:translat\w*|say|spell|mean|means|repl(?:y|ies)|respond|write|text|tell (?!me\b|us\b)|email|message|draft|sentence|"
                           r"übersetz\w*|heißt|traduc\w*|tradui\w*|dit[- ]on|traduz\w*|anuvad)\b|अनुवाद", re.I)
_UPDATE_HELD_BACK = re.compile(r"\b(?:do not|don't|not|no|nope|never|stop|cancel|wait|later|when|once|after|before|until|should|tonight|tomorrow)\b", re.I)
_ONLY_POLITE = re.compile(r"(?:(?:please|thanks|thank you|thx|a lot|very much|boss|mint|now|right now|ok(?:ay)?|"
                          r"bitte|jetzt|por favor|ahora|s'il (?:te|vous) plaît|maintenant|per favore|adesso|agora|kripya|abhi|कृपया|अभी) ?)+", re.I)
_THE_UPDATE = re.compile(rf"{_POLITELY}(?:install|get|download|put in) (?:the|your) (?:(?:new|newest|latest|available) )*update{_WHEN}", re.I)
_LEAD_IN = re.compile(r"^(?:(?:ok(?:ay)?|so|hey|hi|mint|boss|yes|if so|bitte|por favor|per favore|s'il (?:te|vous) plaît|kripya|कृपया)(?:\W+|$))+", re.I)


def _clauses(request: str) -> list[str]:
    asked = " ".join(str(request or "").replace("\u2019", "'").split())
    if not asked or len(asked) > 200:
        return []
    parts = (_LEAD_IN.sub("", p.strip(" .!?।") + " ").strip() for p in re.split(r"[,;.!?।]+\s*|\band\b|\bthen\b", asked))
    return [p for p in parts if p and not _ONLY_POLITE.fullmatch(p)]


def about_own_version(request: str) -> bool:
    """One of the things asked is Hey Mint's own version or update, and nothing else is meant by it ("the mint version of the
    phone case", "update yourself on the weather")."""
    return any(_own_clause(c) for c in _clauses(request))


def _own_clause(clause: str) -> bool:
    return bool(any(kind.fullmatch(clause) for kind in (_UPDATE_SELF, _VERSION_ASKED, _UPDATE_YOU, _YOUR_VERSION))
                or (m := _INSTALL_ONE.fullmatch(clause)) and m["own"])


def only_own_version(request: str) -> bool:
    """... and nothing else is asked with it ("add milk to my list and update Mint"). "Check for updates" alone is Mint's too."""
    parts = _clauses(request)
    return bool(about_own_version(request) or parts and _LOOK_FOR_ANY.match(parts[0]) and _ANY_UPDATE.fullmatch(parts[0])) and all(_own_clause(p) or any(k.fullmatch(p) for k in (_INSTALL_ONE, _INSTALL_IT, _ANY_UPDATE)) for p in parts)


def says_newest(said: str, asked: str) -> bool:
    """Asked about a version or an update: does Mint claim to be the newest, or to have been updated? (For a model that can't
    have looked.) Not where the words were wanted for someone else ("translate: I am up to date"), nor in a quote."""
    if not _A_VERSION.search(str(asked or "")) or _WORDS_WANTED.search(str(asked)) or _OTHER_MINT.search(str(asked)):
        return False
    parts = _clauses(asked)
    whole = only_own_version(asked) or any(_ANY_UPDATE.fullmatch(p) for p in parts)
    text = " ".join(str(said or "").split()).replace("\u2019", "'")
    no_more = set(re.findall(r"[^\W_]+(?:'\w+)?", _STILL_NONE.sub("", text).lower())) <= _NO_MORE_THAN
    text = re.sub(r'"[^"]*"|“[^”]*”|«[^»]*»', " ", text)
    kinds = (*_CLAIMS, *((_NONE_NEWER,) if whole else ()))
    if len(parts) == 1 and _ANY_NEWS.fullmatch(parts[0]):
        kinds = (*_CLAIMS, _NEWEST_IS, *((_NOTHING_NEW,) if no_more else ()))
    return any(m and "?" not in sentence and not _UNSURE.search(sentence[:m.start()]) for sentence in re.split(r"(?<=[.!?])\s+|;\s+", text)
               for m in (kind.search(sentence) for kind in kinds))


def asked_to_update(request: str, any_is_mint: bool = False) -> bool:
    """The user's own words say to put Mint's update in, now, and nothing else: "update yourself", "check for a new version of
    Mint and install it" (`any_is_mint`: "check for updates and install them" too). In a longer request ("add to my list: buy
    milk, update mint") the words may be what is to be written."""
    parts = _clauses(request)
    if not parts or _UPDATE_HELD_BACK.search(str(request).replace("\u2019", "'")):
        return False
    if len(parts) == 1 and _THE_UPDATE.fullmatch(parts[0]):
        return True
    kinds = (_UPDATE_SELF, _UPDATE_YOU, _INSTALL_ONE, _INSTALL_IT, _VERSION_ASKED, _ANY_UPDATE)
    if not all(any(k.fullmatch(p) for k in kinds) for p in parts):
        return False
    ours = about_own_version(request) or any_is_mint and only_own_version(request)
    return ours and any(k.fullmatch(p) for p in parts for k in kinds[:4])


# "Update yourself now" was answered with the time and the battery; "check for a new version of Mint and install it" with a web
# search that knew a version from last week (27 Dec, live).
_ELSEWHERE = {"get_status", "web_answer", "web_search"}
_sent_on: tuple = ()             # the request that was sent on to the update tool: once, whatever comes of it (offline, say)


def wrong_place(name: str, look: bool = False) -> str:
    """What a tool that can't know Mint's own version answers when that is what the user just asked, else "". `look`: only asked
    whether it would."""
    global _sent_on
    if name not in _ELSEWHERE:
        return ""
    from mint.app import autopilot, background, live
    if background.current() is not None:            # (a job has no update tool)
        return ""
    request = live.program_words() or live.current_request()
    this = (live.turn(), request)
    if not about_own_version(request) or this == _sent_on or autopilot.called("update"):
        return ""
    if not look:
        _sent_on = this
    action = "install" if asked_to_update(request) else "check"
    return (f"NOT RUN: this is about Hey Mint's own version, and only the update tool knows it. Call "
            f"use_tool(name=\"update\", args={{\"action\": \"{action}\"}}) now and say what it returns.")


def unchecked_version(said: str, request: str) -> str:
    """A note for the model when it says Mint is the newest version and hasn't asked GitHub for this request, else ""."""
    from mint.app import autopilot
    if len(request) > 300 or autopilot.called("update", within=300):
        return ""
    asked = _ADDRESSED.sub("", _ADDRESSED.sub("", request.replace("\u2019", "'")))
    own = bool(_OWN_UPDATE.search(asked))
    whole = bool(_ANY_UPDATE.fullmatch(asked))
    if not (own or whole or any(_ANY_UPDATE.fullmatch(part.strip()) for part in re.split(r",|;|\band\b|\bthen\b", asked))):
        return ""
    if not own and autopilot.looked():          # ("is there an update?" - on what a job or a mail said)
        return ""
    for sentence in re.split(r"(?<=[.!?])\s+|;\s+", " ".join(str(said or "").split()).replace("\u2019", "'")):
        match = _I_AM_NEWEST.search(sentence) or ((own or whole) and _NONE_NEWER.search(sentence))
        if match and "?" not in sentence and not _UNSURE.search(sentence[:match.end()]) and \
                not _DENIES.search(re.sub(r"\b(?:not|aren't|isn't) an?y?\b", "", sentence[:match.end()], flags=re.I)):
            return ("(Mint note - not the user: you just said there is nothing newer, but no check for this request shows that. If "
                    "it is your own updates they asked about, call the update tool (action=check; install only if they asked "
                    "to install) and say what it returns. If it could not check, say that.)")
    return ""


def claimed(said: str, deeds_only: bool = False) -> str:
    """What Mint says it has just done: "open" (only opened something), "act" (anything else), or "".
    `deeds_only` leaves out how things are ("your meeting is scheduled for 10"), which looking can show."""
    found = ""
    text = _QUOTED.sub(" ", " ".join(str(said or "").split())).replace("\u2019", "'")
    for sentence in re.split(r"(?<=[.!?])\s+|;\s+", text):
        if not sentence or "?" in sentence or _EARLIER.search(sentence):
            continue
        for pattern in _SAID_DONE:
            match = pattern.search(sentence)
            if match and deeds_only and pattern in _HOW_THINGS_ARE and match.group("verb").lower() != "done":
                continue
            if match and not _NOT_YET.search(sentence[:match.start("verb")]):
                if not re.fullmatch(_OPENED, match.group("verb"), re.I):
                    return "act"
                found = "open"
    return found


# "Keep the Mac awake" - "Got it, keeping it awake for you.", "On it! Consider keep awake officially switched on.", with no call
# (27 Dec, live, four times in a row): how it is said has no end, but whether it is on can be looked up.
_THE_MAC = r"(?:(?:the|my|this) )?(?:mac|macbook|computer|laptop|screen|display|it|system|yourself)"
_KEEP_AWAKE = re.compile(
    r"(?:^|[,;.!]|\b(?:and|then|also)\b)\W*(?:(?:hey|mint|please|ok(?:ay)?|now|just|(?:can|could|will|would) you|i (?:want|need) you to|make sure(?: to| you)?)\b\W*)*"
    rf"(?:(?:keep|leave) {_THE_MAC} (?:\w+ )?awake\b|(?:(?:turn|switch) on|enable|activate|start) (?:the )?keep[ -]?awake\b|"
    rf"(?:turn|switch) (?:the )?keep[ -]?awake (?:mode )?on\b|keep[ -]?awake(?: mode)?(?: on)?\W*$|stay awake(?: until\b.*| for\b.*)?\W*$|"
    rf"(?:don'?t|do not|never) let {_THE_MAC} (?:go to |fall a)?sleep\b|(?:keep|stop|prevent) {_THE_MAC} from (?:sleeping|(?:going to|falling a)\W*sleep)\b|"
    rf"(?:(?:i want|make) )?{_THE_MAC} (?:to stay|stays?|must stay|should stay) awake\b|keep (?:the|my) (?:screen|display) on(?=\W*(?:$|,|(?:until|till|for|while|when|during|tonight|today|overnight|all|the whole|at all|so|as|and|then|please|now|mint)\b)))", re.I)
_IS_AWAKE = re.compile(r"\bawake\b|\b(?:switched|turned) on\b|\b(?:did|done)\b|\b(?:won't|will not|not going to) (?:go to |fall )?(?:a)?sleep",
                       re.I)
_ISNT_AWAKE = re.compile(r"\b(?:couldn't|can't|cannot|could not|isn't|is not|wasn't|unable|failed|not (?:on|done|awake|being|keeping)|didn't|if|shall|"
                         r"should|want me|off|no longer|any ?more|can sleep)\b", re.I)


def _not_awake(said: str, request: str) -> str:
    """A note when it says the Mac is being kept awake, as asked, and keep-awake is off."""
    if len(request) > 300 or request.startswith(("(", "[")) or not _KEEP_AWAKE.search(request.replace("\u2019", "'")):
        return ""
    if not any(_IS_AWAKE.search(s) and "?" not in s and not _ISNT_AWAKE.search(s)
               for s in re.split(r"(?<=[.!?])\s+|;\s+", " ".join(str(said or "").split()).replace("\u2019", "'"))):
        return ""
    from mint.tools import mac
    if mac.awake_left() is not None:
        return ""
    return ("(Mint note - not the user: keep awake is OFF right now, whatever was said or done before: the Mac can go to sleep. "
            "Call the mac tool now with control=keep_awake, value=on (and minutes, if they gave a time), then say in a few "
            "words what it returns.)")


def unbacked(said: str, request: str | None = None, ordered: bool = False) -> str:
    """A note for the model when it says something was done, or that Mint is up to date, and no call shows it, else ""."""
    from mint.app import live
    request = " ".join(str(live.request() if request is None else request).split())
    if note := _not_awake(said, request):
        return note
    return "\n".join(n for n in (_undone(said, request, ordered), unchecked_version(said, request)) if n)


def _undone(said: str, request: str, ordered: bool = False) -> str:
    """A note for the model when it says it did something and no successful call shows it, else "". Reports about
    earlier work (the user asked "did you...?"), Mint's own messages and called-off requests are left alone.
    `ordered`: the request is a yes to what Mint offered."""
    from mint.app import autopilot, seeing
    kind = claimed(said)
    if not kind:
        return ""
    if not request or request.startswith(("(", "[")) or _ASKING.match(request) or _CALLED_OFF.match(request):
        return ""
    if (_LOOKING.match(request) and not _LOOK_THEN_DO.search(request) and not claimed(said, deeds_only=True)
            and (autopilot.looked() or seeing.seen_lately())):
        return ""
    commands = {m[1].lower() for m in _COMMAND.finditer(request)}
    order = ordered or bool(commands)
    if ordered:                                          # (a yes: what Mint offered is what was ordered)
        commands |= {v.lower() for v in _ORDER.findall(request)}
    if commands <= _ONLY_OPENS | _A_PAGE_DOES and autopilot.page_did_it():
        return ""
    if not ordered and commands <= {"tell"} and not _TELL_OTHERS.search(request) and autopilot.waited() \
            and not claimed(re.sub(r"\bdone\b", "", said, flags=re.I)):
        return ""                        # "tell me when the download is done" - "It's done."
    kept = _KEPT_THING.search(request) and not _JUST_SHOWN.fullmatch(request)
    if commands <= (_ONLY_OPENS if kept else _ONLY_OPENS | {"start", "put"}):
        # It asks for nothing but opening, going or scrolling somewhere.
        if _ONLY_DONE.match(" ".join(said.split())) and autopilot.backed(True, True):       # "launch Slack" - "Done."
            return ""
        if kind == "act" and commands <= _ONLY_OPENS and not ordered and autopilot.backed(False, False):       # "and open Slack" - "I sent it and opened Slack"
            return ""
    if autopilot.backed(kind == "open", order):
        return ""
    if autopilot.backed(kind == "open", False):  # something did succeed just before: whatever this is, never do that twice
        return ("(Mint note - not the user: if you meant what an earlier call did, that is right: do NOT do it again, and "
                "say nothing more. Only if the user's newest words "
                f"(\"{request[:120]}\") asked for something no call has done: do that one thing, or say in one short "
                "sentence that it is not done.)")
    return ("(Mint note - not the user: you just said it was done, but no tool call for this request shows that. "
            "Either do it now with a tool, or say in one short sentence that it is not done. Never say it happened "
            "unless a result shows it.)")


class Report(str):
    """A message to the model that says for itself whether work was done: ok True or False, None when its sender
    cannot say (then runtime.succeeded reads the words)."""

    def __new__(cls, text: str, ok: bool | None = None) -> "Report":
        message = super().__new__(cls, text)
        message.ok = ok
        return message


class Typed(str):
    """What the user typed, which is theirs whatever it begins with ("(12+30)*2 is what?"). A note of Mint's own that
    begins with a bracket is not."""


def report(text: str, result=None) -> Report:
    """`text` to tell the model, flagged: `result` is True / False, or the result string to judge."""
    if isinstance(result, str):
        from mint.app import autopilot
        result = autopilot._worked(result)
    return Report(text, result)


def started(what: str, how: str = "") -> str:
    """The tool result for work that has begun and is NOT finished. It carries no word of completion."""
    return (f"STARTED, not finished: {what}. Say in a few words that you're on it - nothing more. Do NOT say it is "
            "done, finished or put back: you will be told the real outcome when it ends, and that message is the "
            "only thing to say as the result. What you read before this is old and not the answer." + (f" {how}" if how else ""))


def finish_message(goal: str, outcome: str, state: str, extra: str = "") -> str:
    """What the operator / a job pushes to the model when it ends: the one place the outcome is worded."""
    label = {"done": "FINISHED", "failed": "FAILED", "needs_user": "NEEDS THE USER", "stopped": "STOPPED"}.get(
        state, "ENDED")
    return Report(f"({label}: Mint's screen operator, about the user's request \"{goal[:120]}\".) {outcome}{extra} "
                  "Tell the user this outcome briefly, as it is; if it says it could not do something, say that.",
                  state == "done" and not re.match(r"\W*NOT [A-Z]{2,}", outcome))


def running(jobs: bool = True) -> list[str]:
    """What is running right now and has not reported: the screen operator, and (jobs=True) background jobs and
    detached calls."""
    out: list[str] = []
    try:
        from mint.screen import operator
        snap = operator.snapshot()
        run = getattr(operator, "_run", None)
        stopping = run is not None and run.stop_flag.is_set()          # the user said stop: not "still running"
        if snap and not stopping:
            title = f"a job {snap['source']} asked for" if snap.get("source") else snap.get("title", "")
            out.append(f"the screen operator (\"{title}\")")
    except Exception:
        pass
    try:
        if not jobs:
            return out
        from mint.agents.runtime import hub
        for run in list(hub.runs.values()):
            if run.active and run.agent.get("runner") in ("mint", "detached"):
                out.append(f"{run.id} ({str(run.title or run.task)[:50]})")
    except Exception:
        pass
    return out


# "The answer is 92.", read off the Calculator before the job had begun (27 Dec, live: it was 736).
_ANSWER = re.compile(r"^(?:(?:so|sure|yes|yep|ok(?:ay)?|well|right|alright|got it|boss)\b[,!. ]*)*(?:(?:the|your|that) (?:\w+ )?"
                     r"(?:answer|result|total|sum|price|balance|score|temperature)(?: to (?:it|that|this))?"
                     r"(?:'s| is| was| comes (?:out )?(?:to|at))|(?:it|that)(?:'s| is| comes (?:out )?to| gives| equals| makes)|"
                     r"\d[\d\s.,+*/\u00d7\u00f7x-]*(?:(?:times|plus|minus|over|divided by|multiplied by|percent of)[\d\s.,]+)*(?: is| equals| makes| gives|=)) "
                     r"?(?:now |exactly |about )?[$\u20ac\u00a3\u20b9]?\d", re.I)


def _gives_the_answer(said: str) -> bool:
    """Does it answer what the screen operator was just asked to find out? (Not another question, asked meanwhile, nor the first
    of two jobs, which has reported.)"""
    from mint.app import autopilot
    text = " ".join(str(said or "").split()).replace("\u2019", "'")
    if not any(_ANSWER.match(s) and "?" not in s for s in re.split(r"(?<=[.!?])\s+", text)):
        return False
    run = autopilot.at_work()
    return hasattr(run, "goal") and run.state == "running" and autopilot.times("operate") <= 1


def correction(said: str, work: list[str] | None = None, jobs: bool = False) -> str:
    """A note for the model when it claimed completion while `work` is not finished, else "". The screen operator
    always counts; other jobs only when this turn started one (jobs=True): a true "done" for a quick file move must
    not be retracted just because an unrelated research job runs."""
    work = running(jobs) if work is None else work
    if not work or not (claims_done(said) or _gives_the_answer(said)):
        return ""
    return ("(Mint note - not the user: you just spoke as if it was done, but " + ", ".join(work[:3]) + " is still "
            "running and has NOT finished, so that was not true. Say right away, in one short sentence, that you "
            "got ahead of yourself and it is still in progress. Say the real result only when you are told it.)")


# A read that takes a while: the model is told at once to say one line, instead of sitting silent for 20 s.
SLOW = {"ask_apps": 20, "web_answer": 15}


def slow_line(name: str, args: dict) -> str:
    """The short line to say while a long read runs ("Reading Slack, about 20 seconds"), or ""."""
    seconds = SLOW.get(name)
    if not seconds or str(args.get("action") or "ask").lower() in ("show_again", "relearn"):
        return ""
    apps = " and ".join(a.strip() for a in str(args.get("apps") or "").split(",") if a.strip()) or "your apps"
    what = "the web" if name == "web_answer" else apps
    return f"Reading {what}, about {seconds} seconds"


def slow_note(line: str) -> str:
    return (f"(Mint note - not the user: a read has started. Say exactly one short line now, like \"{line}.\" It "
            "is NOT finished: do not say what it found, or that it is done, until its result arrives.)")
