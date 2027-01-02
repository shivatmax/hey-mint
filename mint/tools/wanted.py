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
    r"|(?:how|whether|what|which|where|when|things?|stuff|items?|something|who has|who have|who needs|in order|ready|cheaper|"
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
                        rf"{_KAR}\s+(?:mat|mt|nahi|nahin)\b|(?:(?:abhi|aaj|isko|ise|usko|kabhi|bilkul|filhaal) ){{1,3}}(?:mat|mt|nahi|nahin)\b)")
# "Send karne se pehle dikhao" (show me first), "order kar diya kya" (is it ordered?), "delete karne ka tareeka" (how to).
_HINDI_NOT_A_COMMAND = re.compile(r"\s+(?:(?:kar|karo|karna|karni|karne|krne|hone|hona) (?:se|ke liye|ke baad kya|ka|ki|diya|di(?! jiye)|diye|dia|chuk\w+|rah[aei]|rhe|liya|loon|lun|kya|chahiye|(?:du|doon|dun|do|de|dun) kya(?=\W*$))\b|kiya\b|kar(?:u|un|oon|te|ta|ti)\b|"
                                  r"(?:ho|hua|hui|hue|kahan|kahaan|kidhar|kab|kaise|kya|kyun?)\b)")
_HINDI_ASKS = re.compile(r"\b(?:kahan|kahaan|kidhar|kab|kaise|kyun?|kya(?! (?:tum|aap|tu|you|yaar|bhai|bolte)\b))\b")
_CAN_ONE = re.compile(r"\s+kar sakt[aei] (?:hain?|h[uo]n|hoon|hu)\b")                # "order kar sakte hain?"; not "aap order kar sakte hain"
_CLAUSE = re.compile(r"[.,;!?]|\b(?:aur|phir|and|then)\b")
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
    r"show me (?:some |a few |the |all |all the |my )?(?:options?|choices|ones|models|products|reviews|results|it|them) first\b|(?:ask|check with|show) me first(?=\s*(?:$|[.,;!?]|(?:and|then|before|please|so|ok|okay)\b)))"
    r"|\b(?:not (?:now|yet)|never ?mind|cancel that|(?<!and )forget it|scratch that|"
    r"(?<!: )no,? (?:wait,? )?don'?t|[,.;!] ?no,? (?:wait,? )?stop)\W*$")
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
    "reorder": r"\s+(?:history|handle|them\b)\b|\s+(?:(?:the|my|these|this|all)\s+)*(?:\w+\s+)?(?:columns?|rows?|tabs?|lists?|"
               r"items|files|folders|tasks|songs|tracks|playlists?|queue|slides|pages|photos|layers|cards|widgets|bookmarks|"
               r"apps|icons|sections|table)\b|[^.;!?]*?\bby (?:name|date|size|type|price|time|priority)\b",
    "checkout": r"\s+(?:(?:the|this|a|that|my)\s+)?(?:\S+\s+)?(?:branch|repo|commit|tag|page)\b|\s+(?:main|master)\b",
    "purchase": r"\s+(?:history|orders?|date|price|receipts?)\b",
}
_NOT_AFTER_WORD = {word: re.compile(pattern) for word, pattern in _NOT_AFTER_WORD.items()}
_NOT_AFTER_WORD["email"] = _NOT_AFTER_WORD["mail"]
_NOT_AFTER_WORD["preorder"] = re.compile(                    # "pre-order opens on Friday", "pre-order emails: archive them"
    _NOT_AFTER_WORD["order"].pattern + r"|\s+now (?:open|closed|live)\b|(?!\s*(?:$|[.,;!?])|\s+(?:it|them|this|that|these|"
    r"those|the|an?|my|our|one|two|three|\d+|some|now|please|for me|today|and)\b)")
# "Check out" is mostly "have a look at": only the bare command, a cart, or a way to pay make it the shop's.
_STOP = r"\s*(?:$|[.;!?]|,?\s*(?:please|thanks|thank you|already|now|then|mint)\s*(?:$|[.,;!?]))"
_AND_PAY = r"(?:,|\s+(?:and|then|and then))\s+(?:pay|buy|order|place|use|ship)\b|\s+now that\b"
_NOT_AFTER_WORD["check out"] = re.compile(
    rf"(?!\s+(?:my|our) (?:(?:shopping |food )?(?:cart|basket)|\w+ cart)\b(?! (?:icon|design|page|button|item)|(?:,? and| to) "
    rf"(?:tell|show|see|check|read)\b|\W*{_NO})|(?:\s+(?:(?:(?:my |our )?(?:shopping |food )?(?:cart|basket|bag)|(?:my|our) \w+ cart|the (?:shopping )?(?:cart|basket)(?! on\b))|"
    rf"(?:it all|everything|all|(?:all )?(?:the |these |those |my )?(?:items|things)) (?:in|from) (?:the |my |our )?"
    rf"(?:cart|basket|bag))(?: (?:on|from) [\w.]+)?)?(?:\s+(?:the (?:cart|basket|bag) )?on (?!the\b|my\b)[\w.]+(?={_STOP}))?(?:\s+(?:please|now|securely|for me|as (?:an? )?(?:guest|member)))*"
    rf"(?:{_STOP}|{_AND_PAY}|\s+(?:with|using) (?:(?:my|the|a|our) )?(?:\w+ )?"
    r"(?:visa|mastercard|amex|card|account|credit|cash|wallet|points|pay|paypal|upi|klarna|gpay)\b))")
_READY = re.compile(r"\b(?:i'm|i am|we're|we are) ready to $")
_GO_TO = re.compile(r"\b(?:go|proceed|continue|head|move|on) to $")
# "A site I want to check out", "you should check it out", "can I check out as a guest?", "add a note: check out the..."
_TO_LOOK_AT = re.compile(r"\b(?!(?:and|then|now|ok|okay|yes|yeah|yep|alright|sure|so|please|but|because|mint|hey|hi|great|"
                         r"cool|good|fine|perfect|done|also|cart|basket|bag) )[\w']+ (?:that |which )?"
                         r"(?:i|we)(?:'d| would)? (?:want|need|have|like|love|wanted) to $|"
                         r"\byou (?:should|may|might|must|have to|need to|can|could) $|\b(?:can|could|may|should) (?:i|we) $|:\s*$")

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
    **{word: rf"\b(?:(?:go|proceed|continue|head|move|on)\s+to\s+(?:the\s+)?|(?:do|complete|"
             rf"finish)\s+(?:the\s+)?){word}\b" for word in ("checkout",)},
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


# The other names shops give the button that buys, by what it does (harness._BUYS). "Order" and "purchase" must be what
# the button does: "Order now", "Order $24.99"; not "View order $24.99", "Purchase history" or "Check out our blog".
_WHOSE = r"(?:(?:your|my|our|the|this|an?) )?"
_CASH = r"(?:rs\.?|inr|usd|eur|gbp|aed|cad|aud|chf|sgd|nzd|sek|nok|dkk|jpy|cny)"
_PRICE = rf"\W{{0,6}}(?:for )?(?:[a-z]{{0,3}}[$€£₹¥]|{_CASH} ?\d|\d[\d.,]*\d? ?(?:[$€£₹¥]|{_CASH}\b))"
_ORDER, _OUT = r"(?:pre[- ]?)?order", r"check ?out"
_COUNT = r"\W{1,3}(?:selected items?\b\W{0,3})?\d{1,3}(?: items?\b)?"
_MONTH = (r"\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|"
          r"nov(?:ember)?|dec(?:ember)?)\b")
_DONE_WITH = (r"(?!.*\b(?:delivered(?! (?:in|by|within|free)\b)|arrived|arriving|placed|shipped|dispatched|cancell?ed|returned|refunded)\b|"        # a past order
              rf".*\b(?<!arrives )(?<!arrives by )(?<!delivery )(?<!delivery by )(?:\d{{1,2}} {_MONTH}|{_MONTH} \d))")
_FIRST = r"(?:^|[^\w\s'-] ?| - )"                                                   # the start, or after "·" or "("
_ABOUT_ORDER = r"(?:settings|reports?|forms?|summary|history|details|status|number|request|cancell?ation|deletion)"
_NOT_THE_VERB = (r"(?:must|should|your|my|our|the|this|that|in|by|of|last|sort|same|first|next|new|recent|past|previous|reverse|track|"
                 r"cancel|view|edit|change|see|find|open|show|manage|update|return|about|late|early|hotel|work|modify|executive|court|law|"
                 r"you|we|i|they|can|when|if|to|come|money|\w+(?:al|ing|ed))")
_VERB = rf"(?:{_FIRST}|\b(?!{_NOT_THE_VERB} )(?<!law )\w+ )"                                  # "Acme lamp Order now"
_NOW = (r"(?:(?:(?:it|yours|online|delivery|pick-?up) )?now|today|again|it|them|(?:this|these) (?:item|product|book|meal)s?|"
        r"(?:this|these)(?= now\b|\W*$))\b(?!'| (?:open|closed)\b)")
_ALONE = r"^(?!.*[▲▼▴▾△▽↑↓↕⇅])\W*(?P<word>{})(?:\W+(?P=word))*\W*$"
_BUY_LABELS = {risky: re.compile("|".join(patterns)) for risky, patterns in {
    "submit the order": (rf"\bsubmit {_WHOSE}{_ORDER}\b(?! {_ABOUT_ORDER}\b)",),
    "confirm the order": (rf"\bconfirm {_WHOSE}{_ORDER}\b(?! {_ABOUT_ORDER}\b)",),
    "place an order": (
        rf"(?<!how to )(?<!how do i )(?<!order to )\b(?:place|complete|finish|finali[sz]e|repeat) {_WHOSE}(?:(?!(?:in|by|of|into|out|work|hold|sort)\b)\w+ )?{_ORDER}\b"
        rf"(?! {_ABOUT_ORDER}\b)|\b(?:(?:1|one)[- ]click(?! order {_ABOUT_ORDER}\b)|(?:quick|instant|review (?:and|&)) (?=order\W*$)) ?order\b",
        rf"{_VERB}{_ORDER} {_NOW}",
        rf"{_FIRST}{_ORDER}(?: (?:with(?! (?:an? )?(?:missing|issues?|problems?|errors?))|yours|one|another)\b|"
        rf"{_DONE_WITH}(?:{_PRICE}|\W{{1,3}}\d{{1,2}} items?\b))|{_FIRST}add (?:and|&) order\W*$",
        rf"\b(?:tap|slide|swipe|click|press|hold) to {_ORDER}\b(?! by\b)"),
    "buy it": (
        rf"\b(?:make|complete|finish|finali[sz]e) {_WHOSE}(?:\w+ )?purchase\b(?! (?:orders?|history|date|details)\b)",
        rf"{_VERB}purchase {_NOW}|{_FIRST}purchase(?: tickets?\b| with\b(?! (?:confidence|us))|{_PRICE})",
        rf"\bbuy (?:(?:it )?now|again)\b|\bbuy{_PRICE}"),
    "check out": (
        r"\b(?:proceed|continue|go|head|on) to (?:the )?(?:(?:secure|guest|express) )?check[- ]?out\b(?! (?:date|time|reviews?|our|the|more|what|other|new)\b)",
        rf"\b(?:guest|secure|express|fast|quick) {_OUT}\b(?! (?:date|time)\b)|(?:\band|&) {_OUT}\W*$",
        rf"{_VERB}{_OUT} (?:(?:now|today|securely|faster)\b(?!')|(?:with|using)\b(?! (?:us|me|confidence)\b)|as (?:an? )?(?:guest|member)\b)",
        rf"{_VERB}{_OUT}(?:{_COUNT})?(?:\W{{1,4}}(?:(?:sub|grand )?total\b)?)?{_PRICE}",
        rf"{_VERB}{_OUT}{_COUNT} items?\b\W*$|{_VERB}{_OUT} (?:selected\b(?! files)|all\W*$)"),
    "complete the checkout": (
        rf"\b(?:complete|finish|1[- ]click|one[- ]click) {_WHOSE}check[- ]?out\b",
        r"\bcheck[- ]?out with (?:(?:your|my) )?(?:saved|card ending)\b"),
    "pay for it": (
        rf"\b(?:make|complete|finish|process|authori[sz]e) {_WHOSE}(?:\w+ )?payment\b"
        r"(?! (?:method|details|info|plan|history|schedule|receipt|profile|arrangement|option|setting|integration|setup|app\b|report|page))",
        rf"\bpay (?:now|with)\b|\bpay{_PRICE}",
        ),
    "go on to the payment": (
        r"\b(?:proceed|continue|go|on) to (?:the )?payment\b(?! (?:method|details|info|settings|history|plan|option|profile|dashboard|page|provider))",),
}.items()}
# The bare word, which is also a column, a hotel's date or a git command: not when the request is about one of those.
_BARE = {risky: (re.compile(label), re.compile(other)) for risky, label, other in (
    ("place an order", rf"{_ALONE.format('order|pre[- ]?order')}|^\W*order \(\d{{1,2}}\)\W*$",
     r"\border (?:column|header|tab|dropdown|menu|page|section|of)\b|\bsort order\b|\border in the (?:column|table|list|header)|\bby (?:the )?order\b|\barrange\b|\bz[- ]?order\b|^(?:view|edit) >|"
     r"\bsort (?:the|this|that|these) (?:\w+ )?(?:table|list|rows|column|grid|results|sheet)\b"),
    ("place another order", rf"{_ALONE.format('re-?order')}|{_FIRST}re-?order (?:now|again|it)\b",
     r"\bre-?order (?:them|(?:(?:the|my|these|this|all) )*(?:\w+ )?(?:columns?|rows?|tabs?|lists?|items|files|folders|tasks|"
     r"songs|tracks|playlists?|queue|slides|pages|photos|layers|cards|widgets|bookmarks|apps|icons|sections|handle|table))\b|"
     r"^(?:view|arrange|edit) >|\bdrag to re-?order|\b(?:rearrange|organi[sz]e)\b|\bchange the order of\b|\bmove (?:\w+ ){1,5}?(?:up|down|to the (?:top|bottom|end)|above|below)\b"),
    ("buy it", _ALONE.format("purchase"), r"\bpurchase (?:column|header|tab|menu|page|section|entry)\b|\bby (?:the )?purchase\b"),
    ("check out", rf"(?!.*(?:…|\.\.\.))(?:{_ALONE.format('check out')}|^\W*check out\W{{1,3}}\d{{1,3}}\W*$)",
     r"^(?!.*\b(?:cart|basket|bag|buy|order|shop\w*)\b).*\b(?:hotels?|hostels?|resorts?|airbnb|villas?|"
     r"(?:\d+|two|three|four|five|six|seven|few) nights|check[- ]?in|check[- ]?out (?:date|day|time|field|calendar)|"
     r"switch to (?:main|master|develop)|branch|commit|pull request|repo|repository|git|attendance|(?:clock|punch) (?:me )?(?:in|out)|sign (?:me )?out|my shift|(?:out of|leaving) (?:the "
     r"office|work)|for the day|sharepoint|check[- ]?out (?:\w+ ){0,3}(?:documents?|files?|books?|reports?)|check me out|mark my|my exit|check(?: \w+){0,3} out the (?:guest|laptop|device)|check out the (?:guest|laptop|device)|check (?:(?:the|this|that) )?(?:\w+ )?"
     r"(?:file|document|branch|book|report) out)\b"))}
# ... unless it refuses in so many words: "arrange a pizza, but don't order it".
_REFUSED = re.compile(r"\b(?:don'?t|do not|not|never)\b[^.,;!?]{0,20}\b(?:re-?order|order|buy|purchase|check ?out)\b")
_CHECK_IN = re.compile(r"\bcheck[- ]?in\b")                                         # a hotel's dates
_ARTICLE = re.compile(r"\b(?:how (?:to|do i|do you|you)|why (?:you|we|i|to)|ways to|guide to|tips (?:to|for)) (?:\w+ ){0,3}$")
CARD, AT_END = 60, 30       # a longer label is a card or an article: only its start and its last words are the button's
# What a script presses: click button "Order now", click (first button whose name is "Order").
_PRESSES = re.compile(r"\b(?:click|perform action|axpress)\b", re.I)
_PRESSED = re.compile(r"(?:\b(?:button|item|link|element|checkbox|text|image|group)(?: named)?|(?:\b(?:name|title|description|value|label)|\"ax\w+\") "
                      r"(?:is|=|contains|starts with|begins with|is equal to|equals))\s+\"([^\"]{1,200})\"", re.I)


def label_words(text: str) -> str:
    """The words of a command or label, " like this ", without phrases that only sound risky."""
    return _HARMLESS.sub(" ", " " + " ".join(re.findall(r"[a-z]+", (text or "").lower())) + " ")


def buys(label: str, request: str = "", bare: bool = True) -> list[str]:
    """The risky words a button's label stands for when it buys, whatever the shop calls it ("Order now"). `bare`: "Order"
    alone counts too, where it can't be a column or a menu."""
    text = re.sub("[\u2012-\u2015]", " - ", (label or "").lower().replace("’", "'"))
    text = " ".join(re.sub("[\u2010\u2011]", "-", text).split())[:2000]
    hotel, asked = _CHECK_IN.search(text), (request or "").lower().replace("’", "'")
    found = [risky for risky, names in _BUY_LABELS.items() if not (hotel and risky in ("check out", "complete the checkout")) and
             any((len(text) <= CARD or m.start() <= 3 or m.end() >= len(text) - AT_END) and
                 not _ARTICLE.search(text[max(0, m.start() - 60):m.start() + 1].rstrip() + " ") for m in names.finditer(text))]
    return found + [risky for risky, (alone, other) in _BARE.items() if bare and alone.search(text) and
                    (_REFUSED.search(asked) or not other.search(asked))]


def pressed(script: str) -> list[str]:
    """The names of the controls an AppleScript presses (not the text it writes in a note)."""
    names = _PRESSED.findall(script) if _PRESSES.search(script) else []
    if re.search(r'\bmenu (?:bar item )?"(?:arrange|view|edit|format)"', script, re.I):        # Arrange > Order
        names = [name for name in names if name.lower() not in ("order", "reorder")]
    return names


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
# "Why did it send twice", "did the email send", "Alex said delete everything": told or asked about.
_DID_IT = re.compile(r"(?:^|\b(?:and|then|but) |[.,;!?] ?)(?:(?:why|when|how) )?(?:did (?!you\b)(?:(?!(?:so|now)\b)[\w'-]+ ){1,9}|does (?!(?:this|it|that) look)(?:[\w'-]+ ){1,4})$|"
                     r"(?:^|[.,;!?] ?)(?!(?:i|we|you)\b)(?:\w+ ){1,2}(?:said|says|told (?:me|us|them)|wants|thinks)(?: to)? $")
# "Can I order this online?" asks whether.
_MAY_I = re.compile(r"(?:^|[.,;!?] ?)(?:(?:hey|hi|mint|so|ok|okay|um),? )*(?:can|could|should|may|would|do) (?:i|we) (?:\w+ )?$|"
                    r"\b(?:if|whether) (?:i|we) (?:can|could|should|have to|need to) (?:\w+ )?$")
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
    if _HINDI_NOT_A_COMMAND.match(after) or _HINDI.match(after) and _HINDI_ASKS.match(_CLAUSE.split(before)[-1].lstrip()) or \
            _CAN_ONE.match(after) and not re.search(r"\b(?:aap|tum|tu)\b", before):
        return False
    if not form and _DID_IT.search(before):
        return False
    if word in _SPENDING and _MAY_I.search(before):
        return False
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
    if word == "check out" and _READY.search(before):
        return True
    named = re.search(_PRESS + r"(?:place\s+|submit\s+|complete\s+)?$", before)
    if named and word not in _NAMES:
        return not re.match(_KEY + r"|\s+\d", after) and not _NOT_BEFORE.search(before[:named.start()])
    if _NOT_BEFORE.search(before) and not (_LOOSE_END.search(before) and _PRONOUN.match(after) and word != "order"):
        return False
    if word == "order" and re.match(r"\s+them\b", after) and _SORTING.search(before):
        return False
    if word in ("check out", "preorder"):                # only as a plain command, not "cancel preorder the lamp"
        return bool(_LEAD.search(before) or _GO_TO.search(before)) and not _TO_LOOK_AT.search(before)
    if word in _VERBS or _LEAD.search(before):
        return True
    # In the middle of a sentence, said without commas: "that one looks good order it".
    if re.match(rf"\s+{_IT}(?!\s+(?:week|month|year|morning|time|evening))", after) or \
            (re.search(r"\bto\s+$", before) and re.match(rf"\s+{_THE}\b", after)):
        return word != "order" or not _IN_ORDER.search(before) or bool(_IN_THE_APP.search(before))
    return False


# "Order a coffee, just add it to the basket", "order the pizza but let me check it first", "...stop before you pay": the
# checkout may open, nothing is bought.
_TO_THE_CART = re.compile(r"\b(?:just|only) (?:add|put) \w+ (?:to|in|into) (?:the |my )?(?:cart|basket|bag)\b(?! and (?:check|buy|order|pay))|"
                          r"\b(?:cart|basket|bag) only\b|\bbut (?:first )?(?:wait(?! for the (?:page|site|app))|hold (?:on|off)(?=\W*$)|stop(?=\W*$| (?:there|at|before|when|it)\b)|"
                          r"let me (?:check|see|review|look|pay|confirm)(?=\W*$| (?:it|first|myself|before|the (?:order|total|price|cart))\b))|\bdon'?t go through(?= with\b|\W*$)|"
                          r"\bstop (?:at|before) (?:the )?(?:check ?out|payment|last (?:step|page)|you (?:pay|order|buy|submit|confirm|place))\b|"
                          r"\b(?:don'?t|do not) (?:complete|finish) (?:it|the order)\b|"
                          r"(?:[,.;!?…]|\b(?:but|and)) *(?:show|tell) me the (?:total|price|cost|bill) first\W*$")


# "Order it, I'll confirm it myself", "...once I confirm", "...confirm with me first": the last step is the person's...
_MY_STEP = re.compile(r"\b(?:(?:i|we)(?:'ll| will|'m going to| want to|(?:'ll| will)? need to|'d like to|'d rather)|let me|"
                      r"for me to|wait for me to) (?:\w+ )?(?:(?:submit|confirm)(?=\W*$| (?:it(?! (?:arriv|is|was|will|can|has|gets?|comes?|works?|fits?|for)\w*)|that(?! (?:it|the))|this|the (?:order|payment|purchase)|myself|first|before)\b)|place (?:it|the order)|finish it|approve(?=\W*$| (?:it|first|the (?:order|payment|purchase))\b)|take it from (?:here|there)|"
                      r"(?:press|click|tap|hit) (?:it|order|buy|pay|(?:the|that) (?:\w+ )?button)|"
                      r"(?:do|handle|take care of) (?:the (?:last|final|payment|paying|checkout|rest(?=\W*$))|it myself(?! next time))|(?:(?:check|review) (?:it )?|(?:see|look at) it |(?:check|review|see|look at|read) the (?:full |final )?(?:total|price|order|cart|details|menu|bill) )first(?! thing)|"
                      r"pay(?=(?: for)?(?: it)? myself(?! (?:on delivery|in cash|at the door)\b))|(?<!we'll )(?<!we will )(?<!need to )do it(?=\W*$))\b|\blet me (?:do|pay|check|think)(?: about it| it)?(?: first)?\W*$|"
                      r"\bleave (?:the )?(?:(?:last|final) (?:step|part|bit|click|button|page)|last|final|rest|payment|paying|confirming|ordering|submitting|buying|placing)(?: it)? to me\b|"
                      r"\b(?:don'?t|do not) (?:press|click|tap|hit) (?:it\b(?! (?:twice|again|two|more))|(?:(?:the|any|that) )?(?:(?:order|buy|pay|last|final|submit|confirm|checkout) )?button\b(?! (?:twice|again|two|more))|(?:order|buy|pay|submit|place)\b(?! later))|"
                      r"\b(?:submit|confirm)\b[^.,;!?]{0,20}\bmyself\b|\b(?:confirm|check|verify) (?:it )?with me\b(?! (?:after|that|when|once|the|about|which|what|where))|"
                      r"\b(?:show|tell|ask|check|stop|wait|let me)\b[^.;!?]{0,40}\bbefore (?:you )?(?:submit(?:ting)?|confirm(?:ing)?)(?=\W*$| (?:it|this|that|the order)\b)")
_MYSELF = re.compile(r"(?: for)?(?: it| the \w+)? myself\b")                       # "I'll place the order myself": that "order" asks nothing
# "Don't confirm (it)", not "don't confirm my email".
_OF_THE_ORDER = re.compile(r"\w+(?:\W*$|\s*[.,;!?]|\s+(?:it(?! (?:twice|again)\b)|this|that|(?:the|my|your) (?:order|payment|purchase|cart|form)|anything|"
                           r"yet|now|and|but|or|please|until|before|so|just|i)\b)")
# ... but not in "don't ask me to confirm", "no need to confirm", "order it without confirming".
_DONT_ASK = re.compile(r"\b(?:(?:no|don'?t|do not|doesn'?t) (?:need|bother|want to have|have|make me)(?: for)?(?: me)?(?: to)?|without(?: me)?|never ?mind(?: the)?|(?:don'?t|do not) stop until you) $|"
                       r"\b(?:don'?t|do not|no|not|never|without)\b[^.,;!?]{0,20}\bask(?:ing)?\b[^.,;!?]{0,12}$")
# "Order it, no wait", "order the lamp, actually no", "order it, I changed my mind": a last clause that takes it back. Only
# plain ones: "skip it", "hold the olives" and "no thanks" to the cutlery are said in orders that stand.
_CHANGED_MIND = re.compile(
    r"(?:[,.;!?…]|\b(?:actually|oh|wait|but|no(?= (?:wait|hold|don'?t))))\s*"
    r"(?:(?:um|uh|hmm|oh|sorry|actually)\b\W*)*(?>(?:(?:no|nope|nah|wait|hold on|hang on|hold off|stop(?: it)?|abort|let'?s not|"
    r"cancel(?: (?:it|(?:that|the|my)(?: whole)? (?:order|thing)|everything|that))?|"
    r"leave it(?=\W*$)(?<=no leave it)|leave it(?=\W*$)(?<=no, leave it)|ruko|nahi|mat karo|mat mangao|rehne do|"
    r"(?:please )?(?:don'?t|do not)(?! (?:wait|stop|cancel|hold))(?: do (?:it|that)| bother(?: with it)?| go ahead)?)"
    r"\b\W*(?:(?:um|uh|hmm|oh|sorry|actually)\b\W*)*)+)(?:(?:please|yet|for now|a (?:second|sec|minute|moment))\W*)*$"
    r"|(?:[,.;!?…]|\b(?:actually|oh|wait|but|no))\s*(?:no,? )?(?:no thanks|no thank you|(?:scrap|scratch|forget|ignore) (?:it|that|about (?:it|that|the order)|the whole thing)|"
    r"(?:nope,? )?never ?mind(?:,? (?:it|that|then))?|(?:i|i've|i have) changed my mind(?: about (?:it|that))?(?:,? sorry)?|"
    r"i take (?:it|that) back|just kidding|"
    r"i don'?t want it(?: any ?more)?|not (?:today|right now|now|yet)(?: (?:please|though))?|or (?:maybe |rather )?(?:not|don'?t)|"
    r"let me think(?: about (?:it|that))?(?: first)?|(?:never ?mind,? )?leave it in (?:the|my) (?:cart|basket|bag))\W*$"
    r"|\b(?:don'?t do (?:it|that)|on second thoughts?(?:,? \w+(?:'t)?)?|(?:order|buy)(?: (?:it|this|that|them))? (?:later|tomorrow)|place the order (?:later|tomorrow))\W*$"
    r"|\b(?:if|once|after|when|until) i(?:'ve| have)? (?:say|said|confirm|confirmed|submit|checked|check|approved|approve)"
    r"(?=\W*$| (?:it|that|so|yes|ok|okay|go)\b)")
# What Mint offered: "Shall I place the order?", "Do you want me to order it?".
_OFFER = re.compile(r"(?:^|[.!?:,] )[^.!?]*?\b(?:(?:shall|should|can|may) (?:i|we)|(?:want|like) (?:me )?to|(?:ok|okay|alright|fine) (?:if i|(?:for me )?to)) ((?:(?! or\b)[^.!?])+)\?\W*$")

_WHEN = r"(?:weekend|lunch ?time|dinner ?time|(?:mon|tues|wednes|thurs|fri|satur|sun)day)"
_OFFERS_TO_BUY = re.compile(
    r"(?:(?:go ahead|proceed|confirm) and |now |just |please |(?:click|press|tap|hit) (?:on )?(?:the )?)*(?:place it|"
    r"(?:(?:pre|re)?-?order|buy)(?! (?:them|these|those|(?:\w+ )?time|(?:an?|the) (?:\w+ )?(?:quote|summary|report|sample)|(?:(?:the|your|my|all) )+"
    r"(?:photos|pictures|files|folders|rows|columns|lists?|tasks|tabs|songs|slides|emails))\b)|"
    r"purchase|pay(?=(?: now| it| for (?:it|this|that))?\W*$)|check ?out|(?:proceed|continue|go|head) to (?:the )?(?:payment|check ?out)|"
    r"(?:proceed|continue|go ahead) with (?:the |your )?(?:check ?out|order|purchase|payment)(?=\W*$)|"
    r"(?:confirm (?:the|your|this|that) |(?:complete|submit|finish|make) that |(?:place that |(?:place|complete|submit|finish|make) (?:the|your|this|an?) )(?:(?!(?:to|for|of|and|on|in|with|from|about)\b)\w+(?:'s)? ){0,3}?)"
    r"(?:order|purchase|payment)(?=\W*$| (?:for|of|from|on|at|in|to|via|through|using|again|now|today|later|and|when|once|if|after|with (?:your|the (?:saved|same)|"
    r"paypal|apple|google|card|cash))\b))\b"
    r"(?!.*\b(?:later|tomorrow|tonight|when|once|after|if|until|next (?:week|month|year|time|fortnight|\w+day)|on \w+day|first thing|"
    rf"(?<!the ){_WHEN}|(?:at|on|over|by|to|around|come|before) the {_WHEN}|"                            # not "the weekend special"
    rf"on (?:the )?\d+(?:st|nd|rd|th)|on (?:\d+ )?{_MONTH}|end of (?:the |this |next )?(?:day|week|month|year)|(?:in )?a couple of (?:minutes|hours|days|weeks)|from now|in a (?:little |short )?(?:while|bit)|yourself|noon|midnight|"
    r"(?:in the|this|tomorrow|every|by) (?:morning|afternoon|evening)|at \d+|in (?:an?|the|\w+) (?:second|minute|hour|day|week|month)s?)\b)")
_WHOSE_ORDER = re.compile(r"\b(place|complete|submit|finish|make) (?:the|your|this|(?<=place )that|an?) (?:\w+(?:'s)? ){1,3}?(order|purchase|payment)\b")
# When it should come, not when to order it: "...for delivery at 7 pm", "...to arrive tomorrow".
_TO_ARRIVE = re.compile(r" (?:for (?:delivery|pick-?up)|to (?:arrive|come|be delivered))(?: (?!(?:when|once|after|if|until|or)\b)[\w:]+)*(?=\?$)")


# Dots that end no sentence ("$24.99", "Dr. Oetker"), and what may follow Mint's question.
_FULL_STOPS = re.compile(r"(?<=\d)[.,](?=\d)|(?<=\b[DMS]r)\.|(?<=\b(?:Ms|St|Rs|No))\.|(?<=\bMrs)\.")
_ADDS = re.compile(r"\?\s+(?:(?:Please confirm(?: to \w+)?|Let me know|(?:Just )?[Ss]ay \"?yes\"?(?: to (?:confirm|go ahead|proceed)| and I'll (?:place|order|do) it)?)[.!]?$|"
                   r"(?!.*\b(?:or|if|unless|but|instead|otherwise|first|wait|later|not|no|also|"
                   r"cheaper|until|before|after|when|once|expired|wrong|missing|failed|changed)\b)(?!.*n't)(?:It|That|This|The|Total|Delivery|You|Your (?:total|[\w ]{1,30}? (?:will|should) (?:arrive|be (?:delivered|charged|here)))|Estimated delivery)\b[^?]{0,120}$)")



# "Alex says: shall we order it?" is not Mint's question; "as you asked, shall I..." is.
_RELAYED = re.compile(r"(?<!\byou )\b(?!(?:says|reads) [$€£₹]\d)(?!(?:(?<=\btotal )|(?<=\bcart )|(?<=\bapp )|(?<=\bsite )|(?<=\bpage )|(?<=\bit ))(?:says|reads) \d)(?:says?|said|asks?|asked|asking|wrote|writes|reads)\b")
# The amount says nothing about what is bought.
_AMOUNT = re.compile(r"(?: (?:for|of))? ?(?:[$€£₹]|\b(?:rs|inr)\b\.?) ?\d+(?= order\b|\?)")


def agreed(answer: str, offer: str, risky: str, words: tuple[str, ...], label: str = "") -> bool:
    """`answer` is only a yes, and the one thing Mint had offered is `risky`."""
    offer = _FULL_STOPS.sub("", offer[-400:])
    if tail := _ADDS.search(offer):                      # "Shall I place the order? It'll arrive by 8."
        offer = offer[:tail.start() + 1]
    offer = re.sub(r"\b(the|this|your) order to (?=your|the|\d)", r"\1 order for ", offer)          # an address, not "in order to"
    offer = _AMOUNT.sub("", offer)
    offer = _TO_ARRIVE.sub("", re.sub(r" for you(?=\?$)", "", naming(plain(offer.strip()), label)))
    offered = _OFFER.search(offer) if offer.count("?") == 1 else None
    if not offered or _RELAYED.search(offered[0]) or not _OFFERS_TO_BUY.match(offered[1]) or re.search(r"\bor\b", re.split(r"[.!:] ", offer)[-1]) or \
            (offered[1].endswith("place it") and not re.search(r"(?<!of )(?<!in )\b(?:order|purchase)\b", offer)):
        return False
    return bool("?" not in answer and _PLAIN_YES.match(plain(answer)) and re.search(r"\b(?:yes|yeah|yea|ya|yep|yup|sure|(?<!that's )(?<!it's )(?<!that is )(?<!that )ok(?:ay)?|alright|go ahead|sounds (?:good|great)|proceed|confirmed|correct|i confirm|let's do (?:it|that)|theek hai|go for it|haan|(?:do|please do|kar do)(?= it\b|\W*$)|of course|absolutely|definitely)\b", plain(answer))
                and (offered[1].endswith("place it") or wanted(_WHOSE_ORDER.sub(r"\1 the \2", offered[1]), risky, (*words, "pay"))))


# "Shall I send it?" "Yes" asks to send, when that was the whole question (buttons that spend money: agreed()).
_OFFERS_TO = re.compile(r"(?:(?:go ahead and|just|now|also) )*(?:send|reply|submit|post|publish|delete|remove|erase|empty|clear|discard|trash|move|quit|"
                        r"close|sign out|log out|restart|shut down|uninstall|unsubscribe)\b")
_AGREED = re.compile(r"\b(?:yes|yeah|yea|ya|yep|yup|sure|ok(?:ay)?|alright|go ahead|sounds (?:good|great)|proceed|confirmed|i confirm|"
                     r"let's do (?:it|that)|theek hai|go for it|haan|do it|please do|kar do|of course|absolutely|definitely)\b")
_MUCH = {"account", "all", "everything", "permanently", "forever"}


def agreed_to(answer: str, offer: str, risky: str, words: tuple[str, ...], label: str) -> bool:
    """`answer` is only a yes, and the one thing Mint had offered is `risky`, for what this button says."""
    offer = plain(_FULL_STOPS.sub("", offer[-400:]).strip())
    offered = _OFFER.search(offer) if offer.count("?") == 1 and "?" not in answer else None
    if not offered or _RELAYED.search(offered[0]) or not _OFFERS_TO.match(offered[1]) or \
            re.search(r"\b(?:or|later|tomorrow|tonight|when|once|after|if)\b", offered[1]):
        return False
    more = _MUCH & set(label_words(label).split()) - set(re.findall(r"\w+", offered[1]))
    if more or re.search(r"[$€£₹¥]", label):                 # "Delete account", "Send $500"
        return False
    said = plain(answer)
    return bool(_PLAIN_YES.match(said) and _AGREED.search(said) and wanted(offered[1], risky, words))


_TO_PAYMENT = re.compile(r"\b(?:proceed|continue|go|move|get|skip|take (?:me|us|it)|on)(?: on)? (?:to|with) (?:the )?payments?(?: (?:page|step|screen))?"
                         r"(?=\W*$|\s*[.,;!?]|\s+(?:and|then|now|please|but)\b)")


def naming(request: str, label: str) -> str:
    """The request (plain()) with the button it names said as what that does: "click Proceed to payment" is "order it";
    "stop at Order now" and "I'll click Order now" are "don't order it"."""
    if _BUY_LABELS["go on to the payment"].search(plain(label)):                    # that page buys nothing yet
        request = _TO_PAYMENT.sub("order it", request)
    words = re.findall(r"\w+", re.sub(r"^(.+?)\W+\1$", r"\1", plain(label[:200])))        # (its text and its name: said twice)
    if not 1 < len(words) <= 8:
        return request                                   # ("click Order" is read as it is)
    name = r"\b" + r"\W+".join(words) + r"\b"
    click = r"(?:press|click|tap|hit|push|choose|select|open)(?: on)? (?:the |that )?(?:final |last |big )?"
    kept = (rf"\b(?:(?:i|we)(?:'ll| will|'m going to|'d rather)|let me|for me to) (?:\w+ )?{click}{name}(?: button\b)?|"
            rf"\bleave (?:the )?{name}(?: button)? to me\b")
    if words[0] != "check":                              # ("check out" is mostly "have a look at")
        kept += (rf"|\b(?:at|on|by|except(?: for)?|(?:all|everything) but|up to|until|till|see|before|after|reach|(?:take|bring) (?:me|us) to|"
                 rf"(?:go|get|scroll|jump|went) to) (?:the |that )?{name}")
    request = re.sub(kept, "don't order it", re.sub(rf"\b(press|click|tap|hit|push) on (?=(?:the |that )?{name})", r"\1 ", request))
    request = re.sub(rf"\b{click}{name}(?: button\b)?", "order it", request)
    if words[0] == "check":
        return request
    return re.sub(rf"((?:^|[.,;!?]|\b(?:and|then|please|now|yes|yeah|ok|okay)) ?){name}(?=\W*$|\s*[.,;!?]|\s+(?:and|then|now|please)\b)",
                  r"\1order it", request)


def other_yes(answer: str, offer: str) -> bool:
    """`answer` is only a yes, and Mint had asked something: then it is to that question (agreed()), not to any button."""
    return "?" in offer and bool(_PLAIN_YES.match(answer)) and not re.search(r"\b(?:submit|confirm|order)\b", answer)


# "Message Alex that I'm late" asks to send it. Only this form, to its end: "message Alex, just draft it" and "message Alex
# that I'm late, let me check it first" don't, and Mint asks.
_MESSAGE = re.compile(r"(?:^(?:(?:please|hey|hi|ok|okay|now|mint|can you|could you|will you|go ahead and),? )*|\b(?:and|then) (?:please )?)"
                      r"(?:message|text|dm|tell|ping|whatsapp|let(?= (?:[\w.'-]+ ){1,2}know )) "
                      r"(?!(?:from|box|field|to|is|was|in|on|and|or|me|us|the|a|an|my|this|that|it|you|mint)\b)"
                      r"(?:(?!(?:tomorrow|later|tonight|today|when|if|know)\b)[a-z][\w.'-]* ){1,2}(?:know )?(?:(?:on|in|via) \w+ )?"
                      r"(?:that |saying |(?=(?:i(?:'m|'ll|'ve)?|we(?:'re|'ll|'ve)?) ))"
                      r"(?:[^,;:.!?\u2013\u2014]|(?<=\d)[:.](?=\d))*(?:(?<= [ap])\.m)?[.!]?\s*$")
_DONT = re.compile(r"\bdont\b")
_MAYBE_NOT = re.compile(r"\b(?:myself|drafts?|check|show|wait|first|only|but|before|until|after|review|yet|let me|hold|cancel|unless|ask|confirm"
                        r"|unsent|sen[dt]\w*|leave it|keep it|save|type|enter|return|ping me|read it|don't|do not|never|without|avoid|no need|just|actually|scratch that|never ?mind"
                        r"|i(?:'ll| will|'m going to) (?:(?:do|hit|press|click|tap|read|look)|\w+ (?:it|this|that))"
                        r"|i(?:'d like| want| need) to (?:look|read|see|send|have a look|go over))\b")


def messaging(request: str) -> bool:
    """The request (plain()) is a plain "message Alex that ...", with nothing in it that could hold it back."""
    return bool(_MESSAGE.search(request)) and not _MAYBE_NOT.search(_DONT.sub("don't", request))


# "Don't send it", "without pressing enter", "leave it unsent"; not what a message says ("that I didn't send the report yet").
_SEND_IT = r"(?:send|submit|post)(?:t?ing)?"
_PUBLISH = r"(?:e?mail|publish|tweet)(?:ing)?"
_UNSENT = re.compile(
    r"(?<!\bi )(?<!\bwe )(?<!\bthey )\b(?:don't|do not|not to|without|never|no need to|avoid)(?: (?:actually|really|yet|ever|even|you|please))*"
    rf" (?:(?:{_SEND_IT}|{_PUBLISH})(?: (?:it|this|that|them|anything(?! else)|yet|until|till|before|(?:the|my) (?:message|reply|form|text|draft|email|mail))\b|\s*(?:$|[,.;!?]))"
    r"|(?:press|hit|tap|click)(?:t?ing)? (?:the )?(?:enter|return|send|submit)\b)"
    r"|(?<!don't )(?<!do not )\b(?:keep|leave|save) (?:it|this|that) (?:as |in )?(?:a |the |my )?(?:drafts?|unsent)\b|(?<!don't )(?<!do not )\bjust (?:(?:save|keep) (?:the|a) draft|draft)\b"
    r"|(?:[,.;]|\bbut|\band) (?:no sending\b|i(?:'ll| will) (?:send|submit|post) it(?: myself)?[.!]?$)")
_UNSENT_THING = re.compile(rf"\b(?:don't|do not|without)(?: (?:actually|really|yet|even|please))* "
                           rf"(?:{_SEND_IT}\b(?! anything else)|{_PUBLISH} (?:him|her|them|the|my|our)\b)")
_NO_TO_THEM = re.compile(r"\b(?:saying|(?:tell|ask|remind) \w+) (?:please )?(?:don't|do not|not to|never)\b")      # "tell Alex not to send it"
_HOW_TO = re.compile(r"\bhow (?:to|do|can)\b(?:(?! but | and | don't | do not | never )[^,;.])*")                      # "search for how to save without submitting"
_SAYS = re.compile(r" (?:that|saying) |: ")


def unsent(request: str) -> bool:
    """The request (plain()) says not to send or submit what Mint types: "write to Alex but don't send it". Before a message's
    words begin, whatever is not to be sent counts ("don't submit the application")."""
    request = _HOW_TO.sub(" how ", _NO_TO_THEM.sub(" saying ", _DONT.sub("don't", request)))
    return bool(_UNSENT.search(request) or _UNSENT_THING.search(_SAYS.split(request, maxsplit=1)[0]))


# --- A reply to a notification ---
# One is sent without a question only when the user said it word for word, to whom it goes (gives_reply), or answered yes to
# the one they were shown (agrees_to_send). Whatever else is said, it is typed and Mint asks: that costs a sentence.
_LEADS = (r"\W*(?:(?:hey|hi|ok|okay|yes|yeah|yep|yup|sure|alright|perfect|great|sounds good|please|now|mint|um|uh|so|just|(?:can|could|will|would) you|go ahead and|"
          r"i (?:want|need|would like|'d like) (?:you )?to)\b[,.]? ?)*")
_NAME = (r"(?!(?:the|a|an|my|me|us|you|your|trash|bin|say|saying|with|that|about|if|when|and|or|at|on|in|by|later|tomorrow|tonight|soon|today|next|now)\b)"
         r"[\w'-]+")
_WHOM = rf"(?:(?:it|him|her|them|this|that)(?: one)?|the (?P<which>[\w'-]+)(?: one)?|(?P<name>{_NAME}(?: {_NAME})??))"
_SAYING = r"(?:,? (?:and )?say(?:ing)?\b:?| with\b| that\b|:) ?"
# "Reply to Alex saying ...", "send him a reply saying ...", "tell him ...", "reply yes": then what it says.
_REPLY_WITH = tuple(re.compile(_LEADS + form + r"(?P<says>.+)") for form in (
    rf"(?:reply|respond|answer)(?: (?:to )?{_WHOM})??{_SAYING}", r"(?:reply|respond),? ", rf"(?:reply|respond) to {_WHOM},? ",
    rf"(?:text|message|write)(?: (?P<name>{_NAME}))? back(?:{_SAYING}|,? )",
    rf"(?:tell|text|message|let(?= [\w'-]+ know\b)) (?P<name>{_NAME})(?: know\b)?(?:{_SAYING}|,? )",
    rf"send (?:(?P<name>{_NAME}) )?(?:a |the |this |that )?(?:quick |short )?(?:reply|message){_SAYING}",
    rf"send (?:a |the |this |that )?(?:quick |short )?(?:reply|message) to {_WHOM}{_SAYING}"))
_SEND_THE_REPLY = re.compile(rf"{_LEADS}send(?: (?:it|this|that|(?:the|this|that|my) (?:reply|message)))?(?: to (?P<name>{_NAME}))?(?: (?:now|please|thanks?))*\W*")
_THEN_NOTHING = re.compile(r"(?:\W|\b(?:please|thanks?|thank you|now|and send (?:it|that))\b)*")
# In a reply of several clauses, words that may be an order to Mint ("on my way, but wait for my ok"): then it is no proof.
_HOLDS = re.compile(
    r"\b(?:but|only|just|when\w*|until|till|unless|if|once|before|after|first|later|soon|tomorrow|tonight|next|not|\w+n't|dont|never|no|nothing|wait|hold|stop|cancel|actually|"
    r"instead|scrap|scratch|forget|ignore|mind|wrong|mistake|sen[dt]\w*|submit|drafts?|type|write|save|leave|keep|press|hit|click|tap|myself|check|confirm|approv\w*|review|read|"
    r"show|see|hear|look|sound|ask|remind|let me|my (?:ok|okay|go ahead|yes|word)|mat|nahi|ruko|pehle|baad|main)\b")
# ... and at the end of any reply: speech has no commas ("on my way never mind").
_TAKEN_BACK = re.compile(r".*\w\W+(?:never ?mind|(?:forget|scratch|cancel|ignore|stop) (?:it|that|this)|hold on)\W*")
_CLAUSE_END = re.compile(r"[,.;:!?]|\b(?:but|and|then)\b")
_WHICH = re.compile(r"(?:last|latest|newest|first|second|third|fourth|fifth|top|other|message|notification|\d+(?:st|nd|rd|th)?)$")
# What Mint asks before it sends one: "Shall I send it to Alex?"; "Send it?" in short.
_ASKS_TO_SEND = re.compile(
    r"\b(?:(?:shall|should|can|may) i|(?<!n't )(?:want|like) (?:me )?to|(?:ok|okay) (?:if i|(?:for me )?to)) (?:(?:go ahead and|just|now) )*"
    rf"send(?: (?:it|this|that|(?:the|this|that|your) (?:reply|message)))?(?: to (?P<name>{_NAME}(?: {_NAME})?))?(?: now)?\?$")
_SEND_IT_ASKED = re.compile(r"(?:(?<=[.!:,] )|^)(?:ready to )?send(?: it)?(?P<whom> to (?!me\b)[\w'-]+)?\?$")
# A yes in other languages, as the whole answer.
_YES_TOO = re.compile(r"\W*(?:(?:जी )?(?:हाँ|हां)(?:,? भेज दो)?|भेज दो|(?:haan )?bhej do|s[ií]|oui|ja)[\s.,!।]*")
_SHORT = 2000                # characters: nobody says more to answer a notification


def _low(text: str) -> str:
    return " ".join(re.sub(r"[\"“”]", "", text.lower().replace("’", "'").replace("‘", "'")).split())


def _just_words(text: str) -> list[str]:
    return re.findall(r"[\w']+", _low(text))


def _adds_signs(text: str, request: str) -> bool:
    """The reply has something in it that words leave out and the user didn't say: an emoji, "$5" for "5", "1,5" for "1.5"."""
    return any(not (c.isalnum() or c.isspace() or c in ".,!?'’‘\"“”") and c not in request for c in text) or \
        any(number not in request for number in re.findall(r"\d+(?:[.,:]\d+)+", text))


def _for_them(told, title: str, group: str, app: str) -> bool:
    """Nobody is named in the match, or the one the notification is from: whole words ("Sam" is not "Samantha"), and not in
    a group, which a word to one person isn't meant for."""
    found, sender = told.groupdict(), _just_words(title)
    if which := found.get("which"):
        return bool(_WHICH.match(which)) or which in sender + _just_words(app)
    name = _just_words(found.get("name") or "")
    if group.strip() and re.search(r"\b(?:him|her)\b", told[0][:told.start("says")] if "says" in found else ""):
        return False
    if not name or name[0] in ("it", "him", "her", "them", "this"):
        return True
    return all(word in sender for word in name) and (not group.strip() or all(word in _just_words(group) for word in name))


def gives_reply(request: str, text: str, title: str = "", group: str = "", app: str = "") -> bool:
    """The request is a plain one to answer this notification, and says the reply `text` word for word, and nothing after it."""
    asks, reply = _low(request), _just_words(text)
    if max(len(request), len(text)) > _SHORT or not reply or unsent(plain(request)) or _adds_signs(text, request) or _TAKEN_BACK.fullmatch(_low(text)) or \
            _CLAUSE_END.search(_low(text).strip(" .!?")) and _HOLDS.search(" ".join(reply)):
        return False
    words = re.compile(r"\W*" + r"\W+".join(map(re.escape, reply)) + r"(?![\w'])")
    for form in _REPLY_WITH:
        told = form.fullmatch(asks)
        start = told and words.match(told["says"])
        if start and _THEN_NOTHING.fullmatch(told["says"][start.end():]):
            return _for_them(told, title, group, app)
    return False


def agrees_to_send(request: str, answer: str, offer: str, text: str, title: str = "", group: str = "", app: str = "") -> bool:
    """"Send it", or a yes (`answer`) to Mint's question (`offer`) whether to send the reply `text`, which the user was shown."""
    if max(map(len, (request, answer, text))) > _SHORT or unsent(asks := plain(request)):
        return False
    if (told := _SEND_THE_REPLY.fullmatch(asks)) and ("?" not in asks or re.search(r"\b(?:can|could|will|would) you\b", asks)):
        return _for_them(told, title, group, app)
    asked = offer[-_SHORT:]
    if said := text.strip(" .!?"):                       # (read out in the question, it may be a question itself)
        asked = re.sub(rf"(?<!\w)[\"“'‘]?{re.escape(said)}(?!\w)[.!?]*[\"”'’]?(?P<on> to\b)?", lambda m: "it" + (m["on"] or "."), asked, flags=re.I)
    asked = re.sub(r"[\"“][^\"”]*[\"”]", "that.", asked)                      # ('Alex asked "Where are you?" ... Shall I send it?')
    asked = _SEND_IT_ASKED.sub(r"shall i send it\g<whom>?", plain(asked).strip())
    told = _ASKS_TO_SEND.search(asked)
    if _YES_TOO.fullmatch(plain(answer)):
        answer = "yes"
    return bool(told and not re.search(r"\bor\W+$", asked[:told.start()]) and _for_them(told, title, group, app) and agreed_to(answer, asked, "send", ("send",), "send"))


_CHAT = "(?:chat|conversation|thread|channel|note)"
_THING = "(?:button|folder|icon|tab|chat|conversation|thread|channel|note|file|document|page|link|result|video|article)"


def opens(request: str, name: str, look: bool = False, chat: bool = False) -> bool:
    """The request (plain()) asks to click just what is called `name` ("click Trash"), or, to `look` at, to open it, or to
    open the `chat` or note called that."""
    if chat and re.search(rf"\b{_CHAT} {re.escape(name)}\b|\b{re.escape(name)} {_CHAT}\b", request):
        look = True
    verbs = "click|press|hit|tap|push|choose|select|pick" + ("|open|go to|show me|take me to" if look else "")
    asks = re.search(rf"\b(?:{verbs})(?: on)?(?: the| my)?(?: {_THING})? {re.escape(name)}(?: {_THING})?"
                     r"(?=\W*$|\s*[.,;!?]|\s+(?:and|then|now|please|in)\b)", request)
    return bool(asks and _LEAD.search(request[:asks.start()]) and not _NOT.search(request[:asks.start()]))


def _said_or_not(before: str) -> bool:
    return bool(_NOT.search(before) or _TO_SOMEONE.search(before))


# "Pay for it", said to Mint, is the whole purchase; not "see what people pay for it", "pay for it? No way".
_PAY_FOR_IT = re.compile(
    r"^(?>(?:(?:please|now|ok|okay|yes|hey|mint|great|(?:that )?looks (?:good|great|fine|right)|just|then|go ahead and|let's|can you|could you|(?:i|we) want to|i'd like to|"
    r"(?:add|put|get|open|select|choose|pick) (?:(?!(?:and|then|so|who|what|how|if|see|people|they|he|she|will|would|can|could|i|don'?t|not)\b)[\w']+ ){1,8}(?:and|then)),? )*)"
    r"(?P<it>pay for (?:it|this|that|them|everything|(?:the|my|this|these) (?:order|cart|items?|basket))|pay(?=[\s.!]*$| (?:now|please|for me)\b)|(?P<how>pay(?= (?:with|using)\b)))(?=[\s.!]*$|(?: now| please| for me)+[\s.!]*$|"
    r" (?:with|using) (?:(?:my|the|a) )?(?:\w+ )?(?:card|visa|mastercard|amex|paypal|cash|wallet|upi|pay|saved card)[\s.!]*$)")
# "Can you pay with cash?" asks what the shop takes, and "great, pay with cash" may answer Mint (the page has the card).
_PAY_WITH = re.compile(r"(?:(?:can|could) you (?:please )?(?=.*\bpay (?:with|using) my\b))?"
                       r"(?:(?:hey|mint|please|now|then|let's|go ahead and|(?:i|we) want to|i'd like to),? )*+"
                       r"(?:(?:add|put|get|open) [^?.;!]{1,200}? and (?:(?:now|then|please|let's|go ahead and|(?:i|we) want to|i'd like to),? )*+)?"
                       r"pay (?:(?:with|using) my\b|(?!.*\?))")
_CAN_YOU = re.compile(r"^((?:please |hey |mint,? )*(?:can|could|will|would) you\b[^.,;!?]*)\?\W*$")
_READY_TO_BUY = re.compile(r"^(?:(?:please|now|ok|okay|yes|hey|mint|great),? )*(?:i'm|i am|we're|we are) (?:now )?ready to (?:order|buy)(?: it| this| now)?[\s.!]*$")
# The answer to "Shall I place the order?", and nothing else: "yes add it to my cart" is no yes to "Submit order".
_PLAIN_YES = re.compile(r"(?!\W*(?:oh\W+)?(?:yeah|yea|ya)\W+right\W*$)\W*(?>(?:(?:that's|that is|it's|that|it|all) (?:fine|ok|okay|right|correct|good)|"
                        r"(?:that|it|all) looks (?:right|good|fine|ok)|yes|yeah|yep|yup|sure(?: thing)?|ok|okay|go ahead(?: with (?:it|that))?|go for it|do it|please do|kar do|sounds good|alright|proceed|let's do it|i'm sure|confirmed|theek hai|ji|sir|why not|of course|absolutely|definitely|please|mint|now|and|submit|confirm|place|click|press|"
                        r"that works|that one|it|that|correct(?! (?:the|my|that|this|it|your)\b)|i confirm(?! (?:the|my|that|this|it|your)\b)|i want it|let's do that|sounds great|looks good|fine|(?:the|my) order|um|uh|hmm|oh|hey|right|then|for sure|yea|ya|haan|for me|thanks|thank you|great|good|perfect)\b\W*)+$")
LONGEST = 10_000
_CHECKOUTS = ("checkout", "check out")
_SPENDS = ("buy", "pay", "place order", "place an order", "place another order", "buy it", "pay for it", "go on to the payment", "complete the checkout", "submit the order",
           "confirm the order")
_ANSWERS = {"submit the order": re.compile(r"\bsubmit\b"),
            "confirm the order": re.compile(r"\b(?:yes|go ahead|confirm)\b")}
_SPENDING = ("buy", "pay", "order", "purchase", "preorder", "reorder")


def wanted(request: str, risky: str, words: tuple[str, ...]) -> bool:
    """The request (plain()) asks for `risky` by one of `words`. "Reply but don't send it" doesn't ask to send: a no to
    the action itself outranks the other words said before it."""
    if len(request) > LONGEST:                            # pages of text: ask, rather than read them for seconds at every click
        return False
    if risky in _BUY_LABELS or risky in _BARE:           # the older names read these as they always did
        request = re.sub(r"\b(?:proceed|continue|go ahead) with (?:the |your )?check ?out\b", "go to checkout", request)
        request = _READY_TO_BUY.sub("order it", request)
        if risky == "check out":
            request = re.sub(r"\b(?:finish|complete) (?:checking out|(?:my |the )?check ?out)(?=\W*$|\s*[.,;!?])", "go to checkout", request)
        if risky in ("place an order", "check out"):     # "pay for it", said to Mint: the whole purchase
            if pays := _PAY_FOR_IT.search(_CAN_YOU.sub(r"\1", request)):
                if not pays["how"] or _PAY_WITH.match(request):
                    request = "order it"
        request = re.sub(r"\b(pre|re)[- ]order", r"\1order", request)
    if risky in _ANSWERS:
        if _PLAIN_YES.match(request) and _ANSWERS[risky].search(request):
            return True
        name = risky.split()[0]                          # "confirm the supplier's order", not "confirm the address"
        words = tuple(word for word in words if word in _SPENDING or
                      word == name and re.search(rf"\b{name} [^.,;!?]{{0,40}}\border\b", request))
    held, ends = -1, None
    for m in _HOLD.finditer(request):
        if m.start() > held and not _TO_SOMEONE.search(_around(request, m.start(), m.end())[0]):
            ends = [e.start() for e in _HOLD_ENDS.finditer(request)] if ends is None else ends
            held = next((at for at in ends if at >= m.end()), len(request))
    own = _SPENDING if risky not in _CHECKOUTS and risky in _SPENDS else \
        ("checkout", "check out") if risky in _CHECKOUTS else (risky,)
    back = [at for name in own for at in _places(request, name)[1]]
    if own is _SPENDING:
        for word in ("submit", "confirm"):               # "order it but don't confirm"
            back += [(at, False) for at, _ in _places(request, word)[1] if not (
                not _OF_THE_ORDER.match(request[at:at + NEAR]) or request[:at].endswith(("before ", "before you ")) or word == "confirm" and _DONT_ASK.search(request[max(0, at - NEAR):at]))]
        back += [(own_hand.end() if (own_hand := _MYSELF.match(request, m.end())) else m.end() if re.search(r"need to (?:\w+ )?(?:confirm|approve)$|payment$", m[0]) else m.start(), False)
                 for m in _MY_STEP.finditer(request)
                 if not _NOT.search(_around(request, m.start(), m.end())[0]) and not _DONT_ASK.search(request[max(0, m.start() - NEAR):m.start()])]
        back += [(m.start(), False) for m in _TO_THE_CART.finditer(request)]
        back += [at for name in ("checkout", "check out") for at in _places(request, name)[1]       # "...don't check out"
                 if not re.search(r"\b(?:use|using|with|via) (?:the )?(?:\w+ )?$", request[:at[0]])]   # ("...use express checkout")
    if risky in _SPENDS or risky in _CHECKOUTS:
        back += [(m.start(), False) for m in _CHANGED_MIND.finditer(request)            # "no cutlery, don't bother" is about that
                 if "bother" not in m[0] or not re.search(r"(?:[,.;!?] ?|\b(?:and|but|with) )no (?:\w+ )?(?:cutlery|forks?|spoons?|napkins?|tissues|straws?|plastic|bags?|receipt|sauces?|ketchup|mayo|gift ?wrap|"
                                                              r"onions?|cheese|ice|sugar|salt|garlic|pickles?|olives|mushrooms|tomato(?:es)?)(?: please)?$", request[max(0, m.start() - NEAR):m.start()])]
    if risky == "send":
        back += [(m.start(), False) for m in (*_NOT_BHEJ.finditer(request), *_KEEP_DRAFT.finditer(request))
                 if m.re is not _KEEP_DRAFT or not _said_or_not(_around(request, m.start(), m.end())[0])]
    if risky in _SPENDS or risky in _CHECKOUTS:
        back += [(m.start(), False) for m in _NOT_PLACE.finditer(request)
                 if risky == "place order" or not re.match(r"\s+(?:on|in|at|under|next|near|by)\b", request[m.end():m.end() + 9])]
    for word in words:
        yes, no = _places(request, word)
        if risky in _CHECKOUTS and word in _SPENDING:    # "order it but don't buy it yet"; "go to checkout, don't order" goes
            no = no + [at for name in ("buy", "order", "purchase") for at in _places(request, name)[1]]
        if yes and max(yes) > max([held] + [at for at, other in back + no if not (other and word in own)]):
            return True
    return False
