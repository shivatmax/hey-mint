# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Did the person ask for this action, or is its word in the request by chance?

"Sort my files in alphabetical order" is no yes to a "Place order" button, nor "check my mail" to Send. harness._risky
looks for the word first, then asks here, before Mint presses anything that sends, buys, deletes or closes. When the
words leave a doubt the answer is no: Mint then asks, which costs a sentence; a wrong yes costs an order."""
from __future__ import annotations

import re

# Words that are nearly always the action itself. Every other word ("order", "mail", "close"...) is also a noun or a
# description, and counts only where a command stands ("order it", "please close the tab", "...and order").
_VERBS = {"send", "submit", "publish", "delete", "remove", "erase", "wipe", "uninstall", "discard", "revert", "undo",
          "quit", "restart", "reboot", "unsubscribe", "buy", "pay", "confirm", "kill", "exit"}
# ... and those that are said whole and need no more looking at.
_WHOLE = {"get rid", "throw away", "go ahead", "yes", "sign out", "log out", "logout", "signout", "shut down",
          "shutdown", "power off"}
NEAR = 240                  # characters looked at on each side of a word
_FORMS = {"send": "sending|sent", "submit": "submitting|submitted", "pay": "paying|paid", "buy": "buying|bought",
          "quit": "quitting", "undo": "undoing|undone"}

_THE = r"(?:the|a|an|my|your|our|his|her|their|this|that|these|those)"
_IT = r"(?:it|them|this|these|those|that one|all|both|everything|the|my|an?|some)(?!['\w])"

# Before the word: not a command.
_NOT_BEFORE = re.compile(                                                   # "the post", "best buy", "my first order"
    r"\b(?:(?:the|a|an|my|your|our|his|her|their|its|any|every|each|same|last|latest|new|old|recent|previous|past|best|"
    r"of|for|with|about|called|named|titled|git|law and|play|watch|add|(?:the|my|your|his|her|their|"
    r"very) (?:first|next))"
    r"|(?:how|what|which|where|when|things?|stuff|items?|something|who has|who have|who needs|in order|ready|cheaper|"
    r"cost|costs|takes|easier|better|safer|safe|faster|quicker|harder|possible|link|place|"
    r"way|button|page|worth|worth it|where(?: \w+){1,4}?|"
    r"not sure(?: \w+){1,4}?|(?:do|does|did|would) (?:i|we|you) (?:need|have|want)|"
    r"list of(?: \w+){1,4}?) to"  # "how to…"
    r"|(?:ask|tell|want|wants|need|needs|get|invite|wait for) (?!you\b|mint\b)[\w.]+ to"     # "ask Alex to buy milk"
    r"|(?:the|which|what) (?:\w+ ){1,3}(?:i|we) (?:need|want|have) to|so (?:that )?(?:i|we) can"
    r"|(?:should|did|does|do|have|has|had|if|when|once|after|what|why|where) (?:i|you|we|he|she|they|anyone|someone)"
    r"(?: already| just| ever)?"                                                        # "did you send"
    r"|(?:i|he|she|they|anyone|someone|people) (?:should|might|may)"
    r"|(?:he|she|they|anyone|someone) (?:can|could|will|would)"
    r"|(?:can|could|will|would|does|did) (?:he|she|they|anyone|someone)"
    r"|(?:files?|things?|ones?|what|which) (?:i|we) can"
    r"|(?:where|how|when|what|which) (?:can|could|do|would|should) (?:i|we|you|someone)"
    r"|(?:i|we)(?:'ll| will)(?! be\b)(?: \w+){1,2} and"                                 # "I'll review and submit"
    r"|(?:i|we)(?:'ll| will|'m going to| am going to)|(?:ask|let|check with) me (?:to )?"
    r")\s*$")
# A reminder, or words to say or look for: the action is in it, but isn't asked of Mint now...
_QUOTED = re.compile(
    r"\b(?:remind \w+|(?:reminders?|tasks?|to-?dos?) (?:to|for|about|that)|saying|says|asking|telling|type|dictate|"
    r"search (?:\w+ )?for|look up|(?:^|(?:and|then|please|just) |[.,] ?)google"
    r"(?! (?:sheets?|pay|drive|chrome|docs?|maps?|meet|photos|calendar|slides|mail|play)\b))\s"
    r"(?P<said>(?:(?!\b(?:and|then|now)\b|[,.;!?]).)*)$")
# ... until a new command, which speech gives no comma: "search for the design doc send it to Sam".
_STILL_QUOTED = re.compile(r"(?:^|\b(?:to|please|can|could|will|should|must|you|i|we|he|she|they|not|don'?t|just|"
                           r"\w+'ll) )$")
_PRONOUN = re.compile(r"\s+(?:it|him|her|them)\b")
# Where a command stands: the start, or after one of these.
_LEAD = re.compile(
    r"(?:^|[.,;:!?…()*•-]|(?:^|[.,;:!?…-] ?|\b(?:and|then|ok|okay|now) )(?:first|next)|\b(?:please|and|then|now"
    r"|just|also|or|but|so|ok|okay|yes|yeah|yep|sure|mint|let's|lets|gonna|wanna|"
    r"hey|hi|um|uh|hmm|yo|yaar|arre|bhai|actually|simply|tomorrow|today|tonight|(?:^|[.,;] ?)(?:on|from) \w+|"
    r"(?:^|[.,;!?] ?)(?:alright|cool|good|great|fine|perfect|nice|thanks|thank you|all done|go on|oh|well)|"
    r"gotta|(?<!to )go|(?:^|[.,;!?] ?|(?:and|then) )after that|(?:open|use|launch|visit) (?:[\w.]+ ){1,4}?to|again|"
    r"for me|real quick|i'm done|finally|instead|kindly|quickly|help me|let me|i'd|we'd|"
    r"make sure you"
    r"|you can|you may|you could|you should|(?:can|could|will|would|must) (?:you|we|i)(?: please| just| also| now)?"
    r"|(?:want|wants|need|like|love|going|able|have|got|try|time|ready|sure|you|me|ahead|forget|remember) to))\s*$")

_NO = r"(?:don'?t|do not|not|never|without|no need to|avoid)\s+"
_HOW = (r"(?:(?:actually|really|yet|ever|even|go|please|you|we|i|it|is|gets|on|place|press|click|hit|tap|make|complete|"
        r"finish|the|my)\s+)*")
_NOT = re.compile(
    rf"\b(?:{_NO}(?:(?:actually|really|yet|ever|even)\s+)*(?:\w+\s+){{0,2}}"
    rf"|{_NO}(?:under any circumstances?\s+|(?:go ahead and|try to|bother to)\s+)?{_HOW}"
    rf"|{_NO}(?:want|need|like)\s+(?:\w+\s+){{0,3}}to\s+{_HOW}"                          # "I don't want you to send it"
    rf"|(?:stop|hold off|before|until|unless|instead of|rather than)\s+{_HOW}"            # "ask me before you send it"
    r"|(?:didn'?t|doesn'?t|won'?t|wouldn'?t|shouldn'?t|can'?t|cannot|couldn'?t|mustn'?t)\s+"
    r"(?:(?:want|need|like|have|to|just|actually|really|even|yet)\s+)*"
    r"|(?:mat|mt|nahi|nahin)\s+)$")                                                         # "mat send karo"
# "don't press that big send button"
_NOT_PRESS = re.compile(rf"\b{_NO}(?:click|press|hit|tap|push)\s+(?:\w+\s+){{0,5}}$")
_KAR = r"(?:kar|karo|kardo|karke|karna|karni|karein|kijiye|krdo|krna|kro|kr|maro|maar)\b"
_HINDI = re.compile(rf"\s+{_KAR}")
# "send mat karo", "send karna nahi"; but "send karo na" is "please send".
_NOT_AFTER = re.compile(rf"\s+(?:it\s+)?(?:(?:mat|mt|nahi|nahin|nako|nothing|none)\b|na\s+{_KAR}|"
                        rf"{_KAR}\s+(?:mat|mt|nahi|nahin)\b)")
_BHEJ = re.compile(r"\b(?:e?mails?|reply)\b[^.,;!?]{0,30}?\bbhej(?:o|do|na| do| dena| dijiye| de)\b"
                   r"(?!\s+(?:mat|mt|nahi|nahin)\b)")
# ... unless anything in the request waits, refuses or asks: "abhi nahi, kal mail bhej do" (not now, mail it tomorrow).
_NOT_NOW_HINDI = re.compile(r"\b(?:mat|mt|nahi|nahin|pehle|jab|baad\w*|kal(?! (?:ki|ka|ke|wali|wala|wale)\b)|"
                            r"ruko?|bina|agar|dikhao?|kab|kya|shaam|rehne)\b")
_NOT_BHEJ = re.compile(r"\b(?:(?:mat|mt|nahi|nahin|na)\s+bhej\w*|bhej\w*\s+(?:(?:do|dena)\s+)?(?:mat|mt|nahi|nahin))\b")
# A no that takes the request back ("...but don't send it"), not one about something else ("don't send the draft").
# `other`: one that names somebody else ("send it to Alex, don't send it to Sam") leaves "send it" standing.
_TAKES_BACK = re.compile(
    r"\s+(?:(?P<that>that)|it|this|them|him|her|anyone|anything(?! else)|(?:the|my|this|that) (?:message|e?mail|reply|"
    r"response|post|order|form|payment|purchase)|button)\b(?! (?:one|\w+ one)\b)"
    r"(?P<other>\s+(?:from\b|to (?!him\b|her\b|them\b|anyone\b)))?"
    r"|(?:\s+(?:yet|now|please|at all|after all|for now|karo|karna|hai|to (?:him|her|them)))*"
    r"\s*(?:$|[.,;!?]|(?:and|but|until|till|before|just|i|we|so|mat|nahi|nothing|none|okay|ok|though)\b)")
_NOT_PLACE = re.compile(rf"\b{_NO}(?:\w+\s+)?place (?:it|this|that)\b")
# "Only send it when I say so", "never mind": not now, whatever was asked, until a new sentence asks again.
_HOLD = re.compile(
    r"\b(?:(?:when|until|till|once|unless) i (?:say|tell|confirm|approve|give)\b|"
    r"(?:ask|check with|show) me first(?=\s*(?:$|[.,;!?]|(?:and|then|before|please|so|ok|okay)\b)))"
    r"|\b(?:not (?:now|yet)|never ?mind|cancel that|(?<!and )forget it|scratch that)\W*$")
_HOLD_ENDS = re.compile(r"[.!?](?=\s)|\b(?:ok|okay|looks good|go ahead)\b")
_TO_SOMEONE = re.compile(r"\b(?:saying|says|say|reply with|(?:tell|telling) \w+|"
                         r"that (?:i|we|he|she|they|it)(?:'ll|'m|'s)?)\b"
                         r"[^.;!?]*$")
_KEEP_DRAFT = re.compile(r"\b(?:keep|leave|save) (?:it|this|that) (?:as |in )?(?:a |the |my )?(?:drafts?|unsent)\b|"
                         r"\bjust (?:save|keep) (?:the|a) draft\b|\bbut (?:first )?(?:wait|hold)\b")
_NOT_A_NO = re.compile(r"\b(?:(?:don'?t|do not|never) (?:worry(?: about (?:it|that|them))? (?:just|and)|forget to|"
                       r"hesitate to)|before (?:you|i|we) (?:go|leave)(?! ahead))\b")
_KEY = r"\s+(?:key|keys)\b"

# After the word: something else is meant.
_NOT_AFTER_WORD = {
    "order": r"\s+(?:by|of|number|status|history|page|form|confirmation|details|summary|id|list|tracking|is|was|has|"
             r"matters|in(?! (?:some|an?|food|lunch|dinner|breakfast)\b)|to(?! (?:my|the|our|home|work)\b)|properly|"
             r"correctly|logically|randomly)\b"
             r"|\s+#?\d{3,}\s*(?:$|[.,;!?]|(?:is|was|from|status|and|for|in|details)\b)"
             r"|[^.;!?]*?\b(?:by (?:name|date|size|kind|type|price|time|age|priority|number|colou?r|title|author|"
             r"length|importance|last|first|when|how|most|least)|alphabetical\w*|chronological\w*|numerical\w*|"
             r"ascending|descending|from (?:the )?(?:highest|lowest|oldest|newest|smallest|largest|biggest|cheapest|"
             r"shortest|longest)|from (?:high|low|old|new|small|large|big|cheap|short|long|most|least|first|last|a|z|"
             r"\d+)(?: \w+)? to)\b"
             r"|\s+(?!(?:an?|some|one|two|three|\d+)\b)(?:(?:the|my|these|those|all|of|this|that)\s+)*(?:\w+\s+)?"
             r"(?:files?|folders?|tabs|windows|rows?|columns?|lists?|slides|songs|playlists?|names|layers"
             r"|results|desktop|paragraphs|pages|tasks|reminders|icons)\b",
    "send": r"\s+(?:\w+\s+){0,5}?(?:to (?:the )?(?:back|front)(?!\s+(?:desk|office|door|page|end|room))|backwards?)\b",
    "mail": r"\s*$|\s+(?:draft|likho?|kal|folder|inbox|settings|account|tab|app|page|window|from|in|is|was|are|and|or|"
            r"address|client|list|thread|template|status|icon|sidebar)\b",
    "post": r"\s+(?:office|code|it notes?|production|is|was|from|by|number|"
            r"\d+\s*(?:$|[.,;!?]|(?:is|was|from|on|and)\b))",
    "reply": r"\s+(?:from|is|was|button|field|box)\b",
    "share": r"\s+(?:price|prices|sheet|market|(?:my |the |your )?(?:screen|location|window|desktop))\b",
    "release": r"\s+(?:notes?|dates?|versions|version (?:of|is|was)|candidate|build|page|is|was|from)\b",
    "apply": r"(?!\s*(?:$|[.,;!?])|\s+(?:for|now|here|there|please|online|and|on|as|with|"
             r"(?:(?:the|this|that|these)\s+)?(?:jobs?|roles?|positions?))\b"
             r"|\s+to\s+(?!all\s*$|(?:all|every|each|both|the)(?: the)? (?:slides?|pages?|sheets?|rows?|"
             r"cells?|"
             r"photos?|pictures?|images?|files?|text|paragraphs?|layers?|windows?|whole|entire|rest|"
             r"selected|selection)\b))",
    "clear": r"\s+(?:sky|skies|day|night|copy|picture|explanation|answer|idea|about|enough|that up|"
             r"to|if|and|or)\b|\s*$",
    "clean": r"\s+(?:copy|version|install|code|energy|slate|design|look|and|or)\b|\s*$",
    "drop": r"\s+(?:down|zone|box|shadow)\b|[^.,;!?]*\b(?:in|into|on|onto|to|at|off|here|there)\b|\s*$",
    "close": r"\s+(?:to|by|up|enough|friends?|captions?|call|match|second|look)\b",
    "shut": r"\s+up\b",
    "trash": r"\s*$|\s+(?:is|was|folder|can|and|or|in|from)\b",
    "bin": r"\s*$|\s+(?:is|was|folder|and|or|in|from|bash|sh|file)\b",
    "empty": r"(?!\s+(?:out\s+)?(?:all\s+(?:of\s+)?)?(?:(?:the|my|that|this|your)\s+)?(?:trash|bin|recycle|it|"
             r"cart|basket|\w+ (?:trash|bin)))",
    "pay": r"\s+(?:attention|slips?|stubs?|rise|raise|day|grade|gap|scale|wall|heed|respect)\b",
    "buy": r"\s+(?:list|box)\b",
    "exit": r"\s+(?:codes?|status|strategy|poll|full ?screen|interview)\b",
    "confirm": r"\s+(?:with|whether|if|that (?:i|we|he|she|they|you|it|the|my|there))\b",
    "undo": r"\s+(?:history|stack)\b",
    "checkout": r"\s+(?:(?:the|this|a|that|my)\s+)?(?:\S+\s+)?(?:branch|repo|commit|tag|page)\b|\s+(?:main|master)\b",
    "purchase": r"\s+(?:history|orders?|date|price|receipts?)\b",
}
_NOT_AFTER_WORD = {word: re.compile(pattern) for word, pattern in _NOT_AFTER_WORD.items()}
_NOT_AFTER_WORD["email"] = _NOT_AFTER_WORD["mail"]

# Ways of asking that aren't "<word> it": "place the order", "make a purchase", "put it in the bin".
_GAP = r"(?:(?!\b(?:not|never|without|instead|rather|nor)\b)[^.;!?]){0,60}?"
_DO = r"(?:make|complete|finish|confirm|submit|do|process|finali[sz]e)"
_PHRASES = {word: re.compile(pattern) for word, pattern in {
    "order": r"\b(?:(?:place|complete|confirm|submit|finish|finali[sz]e)\s+(?:(?:the|my|this|that|an?|your|our)\s+"
             r"(?:(?!in\b|into\b|by\b|out\b|of\b|back\b)\w+\s+)?)?|(?:put in|make|do) an? |"
             r"(?:reorder|repeat|get|put in) (?:my|the|that) (?:last|usual|previous|regular) |"
             r"(?:^|[.,;!?] ?)(?:the )?same (?=order again)|"
             r"(?:go ahead|proceed) with (?:the|my|this) )order\b",
    "purchase": rf"\b{_DO}\s+(?:(?:the|my|this|that|a|your)\s+)?purchase\b(?!\s+(?:orders?|history|date|"
                r"receipts?|price)\b)",
    "pay": rf"\b(?:{_DO}|send)\s+(?:(?:the|my|this|that|a|your)\s+(?:\w+\s+){{0,2}})?payment\b"
           rf"(?!\s+(?!(?:now|please|and|for|to|with|on|of|by|using|from|then|it|today)\b)\w)|\bpayment(?=\s+{_KAR})",
    "checkout": r"\b(?:(?:go|proceed|continue|head|move|on)\s+to\s+(?:the\s+)?|(?:do|complete|"
                r"finish)\s+(?:the\s+)?)checkout\b",
    "post": r"\b(?:make|create|do|put up|put out)\s+a\s+(?:\w+\s+)?post\b",
    "tweet": r"\b(?:make|put out|send)\s+(?:a|the|this|that)\s+tweet\b",
    **{word: rf"\b(?:shoot|drop|fire off)\s+(?:\w+\s+)?an?\s+(?:quick\s+)?{word}\b"
       for word in ("email", "mail", "reply")},
    "restart": r"\b(?:do|give (?:it|the \w+|my \w+)|needs)\s+a\s+restart\b",
    "trash": rf"\b(?:(?:move|put|throw|drag|chuck|toss|send)\b{_GAP}\b(?:to|in|into)\s+(?:the\s+|my\s+)?|"
             r"empty\s+(?:out\s+)?(?:all\s+(?:of\s+)?)?(?:the\s+|my\s+)?)trash\b",
    "bin": rf"\b(?:(?:move|put|throw|drag|chuck|toss|send)\b{_GAP}\b(?:to|in|into)\s+(?:the\s+|"
           r"my\s+)?(?:recycle\s+)?|"
           r"empty\s+(?:out\s+)?(?:all\s+(?:of\s+)?)?(?:the\s+|my\s+)?(?:recycle\s+)?)bin\b",
}.items()}

# A control named by its own word: "click Post", "press the send button".
_PRESS = r"\b(?:click|press|hit|tap|push|choose|select|pick)\s+(?:on\s+)?"
_NAMES = {"mail", "email", "trash", "bin", "empty", "clear"}          # "click Mail" opens the app

# Arranging things ("Send to Back"), not sending them.
_HARMLESS = re.compile(r" send (?:to back|backwards?) (?=$|of )")


def label_words(text: str) -> str:
    """The words of a command or label, " like this ", without phrases that only sound risky."""
    return _HARMLESS.sub(" ", " " + " ".join(re.findall(r"[a-z]+", (text or "").lower())) + " ")


def plain(request: str) -> str:
    text = " ".join((request or "").lower().replace("’", "'").replace("‘", "'").split())
    text = re.sub(r"\bcleanup (?=(?:my|the|this|these|our|downloads|desktop)\b)", "clean up ", text)
    text = re.sub(r"\b(?:respond to|answer) (?=(?:this|that|the|his|her) (?:e?mail|message)\b)", "reply to ", text)
    text = re.sub(r"(?<!fast )(?<!bring )(?<!put )(?<!move )\bforward (?=(?:him|her|them)\b|"
                  r"(?:this|that|the|my) (?:e?mail|message|invite|invoice|file|doc)\b)", "send ", text)
    return _NOT_A_NO.sub(",", re.sub(r"[\"“”]", "", text))


def _around(request: str, start: int, end: int) -> tuple[str, str]:
    """The words near a place in the request (a long one would take seconds to read again for every word in it)."""
    before = request[:start] if start <= NEAR else "~" + request[start - NEAR:start]        # "~": not its beginning
    return before, request[end:end + NEAR]


def _quoted(before: str, after: str) -> bool:
    m = _QUOTED.search(before)
    return m is not None and (not _PRONOUN.match(after) or bool(_STILL_QUOTED.search(m["said"])))


# "I want it deleted", "make sure the email is sent"; not "the file Alex sent", "I don't want this sent".
_X = r"(?:it|this|that|them|these|those|everything|(?:the|my|this|that|these|those) \w+)"
_WANT_DONE = re.compile(r"\b(?:(?:i|we|the user)(?: really| just)? (?:wants?|need)|"
                        rf"(?:i|we)(?:'d| would) (?:like|love)) {_X} (?:to be |to get )?$|\b{_X} needs? to be $")
_GET_DONE = re.compile(rf"\b(?:get {_X} |make sure (?:that )?{_X} (?:is |are |gets? )|make sure (?:it|that)'s )$")
_DONE_END = re.compile(r"\s*(?:$|[.,;!?]|(?:and|please|now|to(?! (?:me|us)\b)|from|today|on|too|"
                       r"by (?:\d|noon|tonight|tomorrow|end|the end|\w+day))\b)")
_DOING = re.compile(r"\b(?:go ahead (?:with|and)|proceed with|start|begin|keep|continue|resume|mind|try|finish) $")
_HELP_DOING = re.compile(r"\b(?:help(?: me)?(?: with| in)?|(?:task|goal|job) is|(?:follow up|reply|respond) by) $")
# "Did it finish deleting?", "I'm not sure I want it paid": asked about, or not wanted.
_ASKED_ABOUT = re.compile(r"(?:^|\b(?:and|then|but) |[.,;!?])[^.,;!?]*?(?:\b(?:did|do|does|why|how|what|when|who|if|"
                          r"whether|think|not|never|nobody|no one)\b|n't\b)[^.,;!?]*$")
# A yes to something else: "yes, show me the details first".
_YES_BUT = re.compile(r"[\s.,!]*(?:please )?(?:and |but )?(?:show|read|tell|wait|let me|let's see|give me|explain|open|"
                      r"what|why(?! not\b)|how|which|who|when|where|ask|check|"
                      r"not|no(?! (?:problem|worries)\b)|don'?t(?! worry\b)|later|but)\b|[^.;!?]*\bfirst$")
_LOOSE_END = re.compile(r"\b(?:old|new|last|latest|recent|same|best|for|about|with|of)\s+$")      # "it's old delete it"
_SORTING = re.compile(r"\b(?:sort|arrange|group|rank)\b[^.,;!?]*$")                       # "sort these and order them"
_IN_ORDER = re.compile(r"\b(?:in|by|of|into)\s+(?:(?!and\b|then\b|to\b)\w+\s+){0,3}$")
_IN_THE_APP = re.compile(r"\b(?:by the way|(?:in|on) (?:the |my )?(?:\w+ )?(?:app|site|website|store|shop|"
                         r"cart|browser))\s+$")


def _places(request: str, word: str) -> tuple[list[int], list[tuple[int, bool]]]:
    """Where `word` asks for the action, and where that is taken back (and whether it names somebody else)."""
    yes, no = [], []
    other = _NOT_AFTER_WORD.get(word)
    phrases = set()
    for m in _PHRASES[word].finditer(request) if word in _PHRASES else ():
        phrases.add(m.end())
        before, after = _around(request, m.start(), m.end())
        if _NOT.search(before) or _NOT_AFTER.match(after):
            if back := _TAKES_BACK.match(after):
                no.append((m.start(), bool(back["other"] or back["that"])))
        elif not _quoted(before, after) and not _NOT_BEFORE.search(before) and \
                not (word == "order" and other.match(after)):
            yes.append(m.start())
    ing = _FORMS.get(word, "").split("|")[0] or (word[:-1] if word.endswith("e") else word) + "ing"
    done = (_FORMS.get(word, "").split("|") + [""])[1] or word + ("d" if word.endswith("e") else "ed")
    for m in re.finditer(rf"(?<![\w'-])(?:{re.escape(word)}|(?P<ing>{ing})|(?P<done>{done}))(?![\w'])", request):
        if m.end() in phrases:
            continue                                     # judged above
        before, after = _around(request, m.start(), m.end())
        if _NOT.search(before) or _NOT_AFTER.match(after) or (m["ing"] and re.search(r"\bno\s+$", before)) or \
                (_NOT_PRESS.search(before) and re.match(r"\s*(?:$|[.,;!?]|(?:button|link|icon|and|but|yet)\b)", after)):
            if back := _TAKES_BACK.match(after):
                no.append((m.start(), bool(back["other"] or back["that"])))
        elif word in _WHOLE:
            if word not in ("yes", "go ahead") or not _YES_BUT.match(after):
                yes.append(m.start())
        elif not _quoted(before, after) and not re.match(r"[^.,;!?]{0,60}\bmyself\b", after) and \
                _is_command(word, before, after, "ing" if m["ing"] else "done" if m["done"] else "", other):
            yes.append(m.start())
    if word == "send" and not _NOT_NOW_HINDI.search(request):
        yes += [m.start() for m in _BHEJ.finditer(request) if not _NOT.search(_around(request, m.start(), m.end())[0])]
    return yes, no


def _is_command(word: str, before: str, after: str, form: str, other) -> bool:
    elsewhere = other is not None and other.match(after)
    if form:                                             # "go ahead with deleting them", "I want it deleted"
        if form == "ing" and before.endswith("do you mind "):
            return True
        if elsewhere or _ASKED_ABOUT.search(before) or (form == "done" and not _DONE_END.match(after)):
            return False
        if (_HELP_DOING if form == "ing" else _WANT_DONE).search(before):
            return True
        told = (_DOING if form == "ing" else _GET_DONE).search(before)
        return bool(told and _LEAD.search(before[:told.start()]))
    if _HINDI.match(after):
        return True
    named = re.search(_PRESS + r"(?:the\s+|that\s+)?(?:\w+\s+){0,2}$", before)
    if named and re.match(r"\s+(?:\w+\s+)?(?:button|link|option|icon|command)\b", after):
        return not _NOT_BEFORE.search(before[:named.start()])
    if elsewhere:
        return False
    named = re.search(_PRESS + r"(?:place\s+|submit\s+|complete\s+)?$", before)
    if named and word not in _NAMES:
        return not re.match(_KEY + r"|\s+\d", after) and not _NOT_BEFORE.search(before[:named.start()])
    if _NOT_BEFORE.search(before) and not (_LOOSE_END.search(before) and _PRONOUN.match(after) and word != "order"):
        return False
    if word == "order" and re.match(r"\s+them\b", after) and _SORTING.search(before):
        return False
    if word in _VERBS or _LEAD.search(before):
        return True
    # In the middle of a sentence, said without commas: "that one looks good order it".
    if re.match(rf"\s+{_IT}(?!\s+(?:week|month|year|morning|time|evening))", after) or \
            (re.search(r"\bto\s+$", before) and re.match(rf"\s+{_THE}\b", after)):
        return word != "order" or not _IN_ORDER.search(before) or bool(_IN_THE_APP.search(before))
    return False


def _said_or_not(before: str) -> bool:
    return bool(_NOT.search(before) or _TO_SOMEONE.search(before))


_SPENDING = ("buy", "pay", "order", "purchase")


def wanted(request: str, risky: str, words: tuple[str, ...]) -> bool:
    """The request (plain()) asks for `risky` by one of `words`. "Reply but don't send it" doesn't ask to send: a no to
    the action itself outranks the other words said before it."""
    held, ends = -1, None
    for m in _HOLD.finditer(request):
        if m.start() > held and not _TO_SOMEONE.search(_around(request, m.start(), m.end())[0]):
            ends = [e.start() for e in _HOLD_ENDS.finditer(request)] if ends is None else ends
            held = next((at for at in ends if at >= m.end()), len(request))
    own = _SPENDING if risky in ("buy", "pay", "place order") else (risky,)
    back = [at for name in own for at in _places(request, name)[1]]
    if risky == "send":
        back += [(m.start(), False) for m in (*_NOT_BHEJ.finditer(request), *_KEEP_DRAFT.finditer(request))
                 if m.re is not _KEEP_DRAFT or not _said_or_not(_around(request, m.start(), m.end())[0])]
    if risky == "place order":
        back += [(m.start(), False) for m in _NOT_PLACE.finditer(request)]
    for word in words:
        yes, no = _places(request, word)
        if yes and max(yes) > max([held] + [at for at, other in back + no if not (other and word in own)]):
            return True
    return False
