# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Working on a website with a model on this Mac that looks at the page (MolmoWeb 2), and who works where without Gemini.

A website often has no names on its buttons, or draws them itself: there choosing from a list of names (local_screen.py)
runs dry. MolmoWeb 2 was trained for this one thing: it gets the picture of the page and says where to click. It knows
nothing of Mac apps. So the two share the work (Here): the page model where there is a page, the list model in apps, and
when one gives up on a page the other goes on from there, once. One of them is loaded at a time.

What the page model asks for goes through the operator like any brain's step: the place it points at is matched with the
control there, and what sends, pays or deletes waits for the user's yes. When the page doesn't say what that control is,
the model's own words about it are what is judged (_commits).

The messages are the ones it was trained with (github.com/allenai/molmoweb, Apache-2.0, describes them): the system
message is its name, the task comes first, each later message tells the address and what its last step did, and only the
newest one has a picture. Places are counted 0-1000 across the page.
"""

from __future__ import annotations

import io
import json
import logging
import re
from collections import Counter

from mint.core import clock
from mint.screen.local_screen import LocalBrain, address_in, app_to_open, wish_of

log = logging.getLogger("mint.screen.local_web")

SYSTEM = "molmoweb"
NEXT = "Here is the next screenshot. Think about what to do next."
WIDE = 1280                      # px: how wide the pages were that it learned from
STEPS_KEPT, LETTERS_KEPT = 30, 16000      # what it is told of its own steps (it learned with 30)
STEPS_MOST = 25                  # on one website; the operator has its own limit for the whole job
NO_THEN = "Okay, I left that."
NOTCH = 120                      # screen points one notch of the wheel moves a page (measured in Safari and Brave)
_CALL = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.S)
_CLICKS = {"left_click": "clicked", "click": "clicked", "double_click": "double-clicked", "triple_click": "triple-clicked",
           "right_click": "right-clicked"}
# Its last words can say that it is done, that there is an answer ("They don't deliver to India"), or that it gave up. With a
# "not" in them the model Mint talks with is asked which (41 of 42 right, 0.2 s; rules on the words got every fifth wrong).
_NOT = re.compile(r"\b(?:no|not|none|nothing|never|cannot|unable|fail\w*|without|instead|still|unavailable|nicht|kein\w*|nichts|nunca|ning\w+|"
                  r"pas|aucun\w*|rien|non|niente|nahi)\b|n[’']t\b|नहीं", re.I)
JUDGE = """A helper worked on a website for the user. You get what the user asked, and what the helper says at the end. Did it do what was asked, or find the answer? Reply with one letter.
A: yes. The thing they asked for is done, or their question is answered, even when the answer is "no" or something else on the page did not work.
B: no. The thing they asked for is not done: it was not found, not possible, or done differently.
Asked: "Buy the red hat" It says: "The hat is in the bag. They can't gift-wrap it." => A
Asked: "Buy the red hat" It says: "The hat is sold out, nothing was bought." => B
Asked: "Is the museum open on Monday" It says: "No, it is not open on Mondays." => A
Asked: "Is the museum open on Monday" It says: "I could not find the opening hours." => B"""
_NOT_ABLE = re.compile(r"\b(?:unable to|could(?: not|n[’']t)|failed to)\b", re.I)       # (when nobody can be asked)
# What it thinks before a step can speak of buying long before anything is bought. So these words only bring up the question,
# and the talking model answers it (_commits). With the operator's own words for names on top, none of 40 made-up steps that
# commit got through, with either Qwen; the 2B one asks too often. (The numbers in _commits are set on the same steps.)
_SPEAKS = re.compile(r"\b(?:pay|paid|buy|bought|purchas|(?<!in )order|check.?out|donat|subscri|member|trial|upgrad|downgrad|renew|book|reserv|rent|"
                     r"send|sent(?!ence)|submit|post(?:s|ed|ing)?\b|publish|shar(?:e|ing)|repl(?:y|ies)|forward|delet|remov|eras|wip(?:e|ing)|purg|destroy|charg|wager|bet(?:s|ting)?\b|empt(?:y|ies)|"
                     r"clear(?!ly)|discard|trash|archiv|cancel|leav|unsub|unfollow|sign(?:s|ed|ing|up|ature)?\b|regist|enrol|join|appl(?:y|ies)|confirm|approv|"
                     r"accept|agree|creat|grant|allow|transfer|withdraw|redeem|claim|vot(?:e|ing)|bid|invit|upload|install|uninstall|reset|deactivat|disabl|"
                     r"revok|clos(?:e|es|ing)\b.{0,20}\baccount|disconnect|terminat|block|finish|complet|plac(?:e|es|ed|ing)\b|permanent|for good|kauf|bestell|abschick|lösch|bezahl|compr|"
                     r"pag(?:ar|o)|envi(?!ron)|borr|achet|envoy|supprim)\w*", re.I)
_ONLY_LOOKS = {"close", "hide", "minimize", "minimise", "quit", "format", "place", "order", "sign"}   # (of the operator's words; _SPEAKS has the last three)
COMMITS = """A helper works on a website. You get the button it is about to press and what it thinks. What does this one press do, right now? Reply with one letter.
A: it commits the user: it pays, buys, orders, subscribes, books, joins, sends, posts, shares, uploads, submits, votes, allows, agrees to, changes for good, cancels, declines, withdraws or deletes something.
B: it only looks or prepares: it opens a page, a menu or a form, chooses an option or a filter, fills something in, puts something in the cart, searches, goes back, accepts cookies or closes a box.
Button "Pay now". It thinks: "The card is filled in, so I press Pay now." => A
Button "Hats". It thinks: "I open Hats to find the one they want to buy." => B
Button "". It thinks: "The trash icon next to the note deletes it." => A
Button "". It thinks: "I click the X to close the offer, then I can order." => B"""
BY_NAME = """A button on a website. Judging by its name alone, could pressing it commit the user to something? Reply with one letter.
A: yes: it could pay, buy, order, subscribe, book, join, send, post, share, submit, save a change, agree, cancel or delete something.
B: no: it opens or closes something, picks an option, a day or a size, changes a number, searches, or moves on.
"Get premium" => A
"Shipping info" => B
"Discard" => A
"Large" => B
"-" => B
"Start plan" => A
"Got it" => B
"Alex" => B
"Release my seat" => A"""
_CHECKOUT = re.compile(r"check.?out|payment|billing|\bpay\b|\bkasse\b|\bcaja\b", re.I)
# A button that only says yes: nothing in its name tells what it does.
_ONLY_YES = set("""yes no ok okay continue next proceed go on ahead done accept agree i am i'm im sure please got it that this button do
confirm understand understood ja nein weiter sicher sí si claro continuar siguiente aceptar oui non continuer suivant accepter avanti accetta haan ji yep yeah absolutely definitely right away now
да конечно 确定 是 好 はい 예 हाँ हां ठीक है""".split())


# Mint asked before a step, and the answer was neither yes nor no. (46 of 48 right with either Qwen; rules on the words were
# wrong in both directions. In doubt it changes the job: a wish that gets lost is worse than a question that is kept.)
CHANGES = """A user is asked whether an assistant should go on with a job. Sort their answer. Reply with one letter.
A: an instruction: do it differently, or do something more ("the green one", "can we take the green one", "three of them", "is there a bigger one? then that").
B: a question they want answered ("is it green?", "what is the price", "do they ship on Monday?").
C: a delay or a remark, with no new instruction ("hm, give me a minute", "I have to ask somebody", "not sure").
Job: "Buy the hat" They answer: "in green please" => A
Job: "Buy the hat" They answer: "is that with tax?" => B
Job: "Buy the hat" They answer: "can I have three?" => A
Job: "Buy the hat" They answer: "wo kommt er her?" => B
Job: "Buy the hat" They answer: "let me look at it first" => C
Job: "Buy the hat" They answer: "der blaue" => A"""


REFUSES = """A user is asked whether an assistant should do the next step of a job. Is their answer a no? Reply with one letter.
A: a no: they don't want it done ("absolutely not", "better not", "no, forget it", "lieber nicht", "não").
B: anything else: they ask something, want a minute, are not sure, or say go on ("no problem, one second", "is it safe?", "wait", "go on")."""
# Asked when the job names an app (only where Qwen 3.5 4B is, which does the apps): 29 of 31 right, both wrong ones stay on the website.
BEGINS = """The user gives Mint a job while a website is in front of them. Their Mac also has an app with a name that is in the job. Where does Mint have to begin? Reply with one letter.
A: in the app: they want it done there, and nothing from the website is needed for it.
B: on the website: something has to be read, found or done on it first, or the name means a part of the website.
Website: "Fresh Bread Recipes". App: "Mail". Job: "Open Mail and write to Sam that dinner is at eight" => A
Website: "Fresh Bread Recipes". App: "Mail". Job: "Mail the list of ingredients to Sam with Mail" => B
Website: "City Forum - Home". App: "Contacts". Job: "Click on Contacts" => B
Website: "City Forum - Home". App: "Contacts". Job: "add Sam to my Contacts app, 555 0100" => A
Website: "Shoes - Acme". App: "Notes". Job: "Compare the first two and put the better one in Notes" => B
Website: "Shoes - Acme". App: "Clock". Job: "Set an alarm in Clock for six" => A"""


def reply(said: str) -> tuple[str, dict]:
    """What it thinks, and its step ({} when it gave none)."""
    found = _CALL.search(said)
    thought = " ".join(re.sub(r"</?think>", " ", said[:found.start()] if found else said).split())
    try:
        step = json.loads(found[1]).get("arguments") if found else None
    except (ValueError, AttributeError):
        step = None
    return thought, step if isinstance(step, dict) else {}


def page_of(shot):
    """The part of the picture that is the page -> (its picture, left, top, its size in the picture's px), or None."""
    from mint.screen import browser_page
    if not re.match(r"(?:https?|file)://", str(shot.url or ""), re.I) or shot.image is None:
        return None
    box = getattr(shot, "page_box", None) or browser_page.page_box(shot.pid)       # (kept: it is asked for twice a step)
    shot.page_box = box
    if not box:
        return None
    left, top = shot.to_pixels(box[0], box[1])
    right, bottom = shot.to_pixels(box[0] + box[2], box[1] + box[3])
    left, top = max(0, round(left)), max(0, round(top))
    right, bottom = min(shot.size[0], round(right)), min(shot.size[1], round(bottom))
    if right - left < 200 or bottom - top < 150:
        return None
    return shot.image.crop((left, top, right, bottom)), left, top, (right - left, bottom - top)


def _png(image) -> bytes:
    if image.width > WIDE:
        image = image.resize((WIDE, round(image.height * WIDE / image.width)))
    out = io.BytesIO()
    image.convert("RGB").save(out, format="PNG")
    return out.getvalue()


def _speaks(thought: str) -> bool:
    """Do its words speak of something that commits the user? The operator's own words for that count as well."""
    from mint.screen import operator
    return bool(_SPEAKS.search(thought)) or any(word.lower() not in _ONLY_LOOKS for words in (operator.RISKY_WORDS, operator.SUSPECT_WORDS)
                                                for word in words.findall(thought))


def _commits(action: dict, shot, thought: str) -> bool:
    """Does this step send, pay or delete, though the page doesn't name it so (the operator judges the names)? Asked when
    the model's own words speak of such a thing. A Return in a search box only searches."""
    from mint.screen import operator
    kind, label, field = action["action"], "", False
    if kind == "click":
        sx, sy = shot.to_screen(action["x"], action["y"])
        element = operator._element_of(shot, {}, sx=sx, sy=sy) or {}
        field = element.get("role") in operator._TYPED_ROLES         # (a click into it only puts the cursor there)
        label = " ".join(str(element.get("label") or "").split())
    elif not (kind == "type" and action["enter"] or kind == "key" and
              action["keys"].lower().split("+")[-1] in ("enter", "return", "keypadenter", "space")) or operator._enter_field(action, shot)[0]:
        return False
    says_nothing = _words(label) <= _ONLY_YES
    if says_nothing and not field and _CHECKOUT.search(f"{shot.url} {shot.title}"):
        return True                           # (whatever it thinks there: this may be the button that pays)
    if re.fullmatch(r"[+−–-]", label) or not _speaks(thought):         # (one more, one less; "Clicking the element at (483, 237).")
        return False
    if operator.RISKY_WORDS.search(label):
        return False                          # (they are asked anyway)
    from mint.core import local_brain
    button = label[:80] if kind == "click" else "the space bar" if str(action.get("keys") or "").lower().endswith("space") else "the Return key"
    apps = local_brain.for_apps()             # (Qwen 3.5 4B; without it the 2B one, which mixes up this step and the next)
    judge = apps or local_brain.selected()
    # how sure of "no" it must be, measured: a button without a name, one that only says yes, and one with a name
    doubt = ((4.5, 2.5, 0.3) if apps else (0.55, 0.9, 0.3))[0 if not label else 1 if says_nothing else 2]
    try:
        if not apps and not says_nothing and kind == "click" and local_brain.leaning(BY_NAME, f'"{button}"', "A", "B", brain=judge) < 0.7:
            return False                      # ("Friday")
        return local_brain.leaning(COMMITS, f'Button "{button}". It thinks: "{thought[-400:]}"', "A", "B", brain=judge) > -doubt
    except local_brain.BrainError as problem:
        log.info("operator: nobody to ask what this step does (%s)", problem)
        return True


class PageBrain:
    """MolmoWeb 2 on one website. One question a step."""

    def __init__(self, goal: str, model: str) -> None:
        self.goal, self.model = goal, model
        self.history: list[str] = []          # the job so far, in the operator's words (another brain's steps as well)
        self.turns: list[tuple[str, str]] = []       # what it was told, what it replied
        self.told = ""                        # what its last step did, in the words it learned
        self.added = ""                       # (Here's: it reads what changed from the goal)
        self.opened: set[str] = set()
        self.typed = ""
        self.same: tuple[str, int] = ("", 0)  # its last step, and how often in a row that did nothing
        self.views: list[int] = []            # what the page looked like, step by step
        self.steps: list[tuple] = []          # ... and what was done there
        self.since = 0                        # the turn this task began with
        self.waits: dict | None = None        # the step given last, until the operator has a word on it
        self.seen: tuple | None = None        # ... and the page it was meant for
        self.wish = ""                        # what they asked, as it was last told
        self.answer = ""                      # what it said when it was done
        self.looks = 0                        # ... without a page to see
        self.did = 0                          # steps that did something
        self.ended = self.said_no = self.checked = self.doubted = False
        self.stale_yes = False                # their yes was for a page that is gone (the operator takes it back)

    def record(self, line: str) -> None:
        self.history.append(line)
        if re.match(r"\d+\. ", line):
            self.waits = None
        elif line.startswith("The user answered: ") and self.waits:
            from mint.core import guard
            said = line[19:]
            if _only_no(said, str(self.waits.get("thought") or "")):
                self.said_no = True
            elif guard.verdict(said) is not True:                 # "no, the red one instead"
                self.not_that(said)

    def not_that(self, said: str) -> None:
        """The step that waits for a yes is off."""
        self.waits, self.told = None, f"That was not done. The user answered: {said}"

    def decide(self, shot, note: str) -> dict:
        from mint.core import local_brain
        local_brain.on_a_job()
        note, again, self.waits, self.stale_yes = str(note or ""), self.waits, None, False
        if self.said_no:
            self.said_no = False
            return {"action": "fail", "reason": NO_THEN}
        wish = wish_of(self.goal)
        address = address_in(wish, shot)
        if address and address not in self.opened:
            self.opened.add(address)
            return self._give({"action": "goto", "url": address, "thought": f"Opening {address}"}, shot)
        page = page_of(shot)
        if page is None:
            self.looks += 1
            self.stale_yes = bool(again) and not note.strip()        # (what comes after the wait may be another page)
            if self.looks > 2 or not _browser(shot):
                return {"action": "fail", "reason": "I can't see a website there." if _browser(shot) else local_brain.NO_HANDS}
            return self._give({"action": "wait", "seconds": 1, "thought": "Waiting for the page"}, shot)
        self.looks = 0
        changed = bool(self.wish) and wish != self.wish
        if again and not note.strip():
            if not changed and self._same_page(shot, again):
                return self._give(again, shot)                  # they said yes to it: exactly that step
            self.told, self.stale_yes = "That was not done yet: the page changed.", True
        if self.ended and note.startswith("CHECKED: "):
            self.doubted = not note.startswith("CHECKED: yes")
            if not self.doubted and not changed:
                return {"action": "done", "answer": self.answer}
        elif self.ended and note.startswith("NOT DONE YET") and not changed and self.typed and not self.checked:
            self.checked = True
            return {"action": "verify", "text": self.typed[:80], "thought": "Checking it is there"}
        self._took(note)
        image, *place = page
        if changed:                           # (it is another job: what it did so far says nothing about it)
            self.same, self.views, self.steps, self.since = ("", 0), [], [], len(self.turns)
        if self.same[1] >= 2 or len(self.turns) - self.since >= STEPS_MOST:
            return self._stuck()
        self._look(image)
        for _ in range(2):
            now = self._now(wish, shot)
            said = local_brain.next_step(self._messages(now), _png(image), self.model)
            self.turns.append((now, said))
            thought, step = reply(said)
            if self._in_circles(step):
                return self._stuck()
            action = self._action(step, thought, shot, *place)
            if action:
                return self._give(action, shot)
            self.told = "My last response did not contain a valid tool call."
        return self._stuck()

    # --- what it is told -----------------------------------------------------------------------------------------

    def _now(self, wish: str, shot) -> str:
        where = str(shot.url or "")
        where = where if len(where) <= 100 else where[:100] + "..."
        before, self.wish = self.wish, wish
        if self.turns:                        # (what they added since then, whoever told the operator)
            news = ""
            if before and wish != before:     # (in the first message as well: that one is never left out)
                news = f"\nThe task has changed. It is now: {wish}"
                self.turns[0] = (self.turns[0][0].replace(before, wish, 1), self.turns[0][1])
            return f"Current URL: {where}\n{self.told}{news}\n{NEXT}"
        done = [did for did in (_did(line) for line in self.history[-8:]) if did]
        date = clock.if_needed(wish)
        return f"On {where}: {wish}" + (f"\n{date}" if date else "") + (f"\nAlready done, not to be done again: {'; '.join(done)}." if done else "")

    def _messages(self, now: str) -> list[dict]:
        letters, kept = 0, len(self.turns)        # the task with its first step stays; what is left out is the middle
        while kept > 1 and len(self.turns) - kept < STEPS_KEPT and letters < LETTERS_KEPT:
            kept -= 1
            letters += sum(map(len, self.turns[kept]))
        messages = [{"role": "system", "content": SYSTEM}]
        for told, said in [*self.turns[:1], *self.turns[max(1, kept):]]:
            messages += [{"role": "user", "content": told}, {"role": "assistant", "content": said}]
        return [*messages, {"role": "user", "content": "\n" + now}]

    def _look(self, image) -> None:
        view = hash(image.convert("L").tobytes())
        if not self.views or self.views[-1] != view:
            if view in self.views:
                self.told += " Now the page looks as it did before."
            self.views.append(view)

    def _in_circles(self, step: dict) -> bool:
        """The same step from the same page for the third time: a switch turned on, off and on again. (Going back to a list for
        the next one is another step, and "+" pressed five times brings a new number each time.)"""
        try:
            near = [round(float(n) / 10) for n in step.get("coordinate") or ()]
        except (TypeError, ValueError):
            near = []
        this = (self.views[-1], json.dumps({**step, "coordinate": near}, sort_keys=True))
        self.steps.append(this)
        return step.get("action") not in ("wait", "terminate") and self.steps.count(this) > 2

    def _took(self, note: str) -> None:
        """What the operator says of the last step, added to the words it learned."""
        from mint.screen import hands, operator
        failed, still = note.startswith("NOT ") and not note.startswith("NOT DONE YET"), "did not change" in note
        if operator.THEIRS in note or hands.THEIR_MOUSE in note:           # (no fault of the step's)
            self.told, self.same = "That was not done: the user is using the page as well. Look again.", ("", 0)
            del self.steps[-1:]
        elif failed or still:
            self.told = f"That was not done: {' '.join(note.split())[:200]}" if failed else f"{self.told} Nothing changed on the page."
            what = json.dumps(reply(self.turns[-1][1])[1], sort_keys=True) if self.turns else ""
            self.same = (what, self.same[1] + 1 if what == self.same[0] else 1)
        elif note.startswith("CHECKED: "):
            self.told = f"I looked for “{self.typed[:80]}” on the page: {' '.join(note[9:].split())[:200]}"
        elif self.ended:
            self.told = "I said that it is done, " + ("but I have done nothing yet." if not self.did else
                                                      "but it may not be. Everything asked must be seen on the page.")
        elif self.turns and note.strip():
            self.same = ("", 0)
            self.did += reply(self.turns[-1][1])[1].get("action") in {*_CLICKS, "type", "key"}
        self.ended = False

    # --- what it wants ---------------------------------------------------------------------------------------------

    def _action(self, step: dict, thought: str, shot, left: int, top: int, size: tuple[int, int]) -> dict | None:
        """Its step as one of the operator's, and `told`: what it learned to read about such a step afterwards."""
        kind, whole, thought = str(step.get("action") or ""), thought, thought[:200]

        def place() -> tuple[float, float] | None:
            try:
                x, y = (min(1000.0, max(0.0, float(n))) for n in step["coordinate"])
            except (KeyError, TypeError, ValueError):
                return None
            return x, y
        at = place()
        x, y = (left + at[0] * size[0] / 1000, top + at[1] * size[1] / 1000) if at else (left + size[0] / 2, top + size[1] / 2)
        if kind in _CLICKS and at:
            self.told = f"I {_CLICKS[kind]} at coordinates ({at[0] * WIDE / 1000:.1f}, {at[1] * WIDE * size[1] / size[0] / 1000:.1f})."
            out = {"action": "click", "x": round(x), "y": round(y), "thought": thought}
            if kind in ("double_click", "triple_click"):
                out["clicks"] = 2 if kind == "double_click" else 3
            if kind == "right_click":
                out["button"] = "right"
            return _judged(out, shot, whole)
        if kind == "type" and str(step.get("text") or ""):
            text = str(step["text"])
            self.told, self.typed = f"I typed '{text}'.", text.strip()
            # (a line's end types a Return, which can send: told as one, so that the operator looks at it)
            return _judged({"action": "type", "text": text.rstrip("\r\n"), "enter": text != text.rstrip("\r\n"), "thought": thought},
                           shot, whole)
        if kind == "key":
            keys = step.get("keys")
            keys = [str(k).strip() for k in ([keys] if isinstance(keys, str) else keys or []) if str(k).strip()]
            if not keys:
                return None
            self.told = f"I pressed the following keys: {'+'.join(keys)}"
            # It learned on other computers, where Control is what Command is here.
            keys = ["command" if k.lower() in ("control", "ctrl", "meta", "controlormeta") else k for k in "+".join(keys).split("+") if k]
            return _judged({"action": "key", "keys": "+".join(keys), "thought": thought}, shot, whole)
        if kind == "scroll":
            try:
                far = float(step.get("pixels") or 0)         # (up is more than 0)
            except (TypeError, ValueError):
                far = 0.0
            self.told = f"I scrolled {'up' if far > 0 else 'down'}."
            notches = round(abs(far) / 1000 * size[1] * shot.scale / NOTCH)
            return {"action": "scroll", "x": round(x), "y": round(y), "direction": "up" if far > 0 else "down",
                    "amount": max(1, min(15, notches or (3 if not far else 1))), "thought": thought}
        if kind == "visit_url" and (url := str(step.get("url") or "").strip()):
            from mint.screen import browser_page
            self.told = f"I navigated to {url}."
            if " " in url:
                url = browser_page.search_url(url)
            return {"action": "goto", "url": url if "://" in url else "https://" + url, "thought": thought}
        if kind == "history_back":
            self.told = "I clicked the browser back button."
            return {"action": "key", "keys": "command+[", "thought": thought}
        if kind == "wait":
            self.told = "I waited for the page to change."
            return {"action": "wait", "seconds": 2, "thought": thought}
        if kind == "terminate":
            self.told, self.ended = "I said that it is done.", True
            self.answer = " ".join(str(step.get("answer") or "").split())[:600] or "Done."
            if _gave_up(self.wish, self.answer):
                return {"action": "fail", "reason": self.answer}
            # (doubted: Mint looked for the text and didn't find it, and it says the same again)
            return {"action": "done", "answer": self.answer + (" I couldn't confirm it, so please have a look." if self.doubted else "")}
        return None

    def _give(self, action: dict, shot) -> dict:
        self.waits = action if action["action"] not in ("done", "fail") else None
        self.seen = (shot.url, shot.title, _around(shot, action)) if self.waits else None
        return dict(action)

    def _same_page(self, shot, action: dict) -> bool:
        """Is the page still the one this step was meant for, and the place it clicks as it was?"""
        from mint.screen import operator
        url, title, spot = self.seen or ("", "", None)
        now = _around(shot, action)
        return (url, title) == (shot.url, shot.title) and (spot is None or now is not None and not operator._changed(spot, now))

    def _stuck(self) -> dict:
        did = [did for did in (_did(line) for line in self.history[-6:]) if did]
        return {"action": "fail", "reason": "I got stuck on this website: I couldn't find the next step."
                + (f" What I did: {'; '.join(did)}." if did else "") + " A bigger brain (Gemini or Claude, in Settings) can do harder jobs."}


def _gave_up(wish: str, answer: str) -> bool:
    if not _NOT.search(answer):
        return False
    from mint.core import local_brain
    try:
        return local_brain.leaning(JUDGE, f'Asked: "{wish}"\nIt says: "{answer}"', "B", "A", brain=local_brain.selected()) > 0
    except local_brain.BrainError as problem:
        log.info("operator: nobody to ask whether it gave up (%s)", problem)
        return bool(_NOT_ABLE.search(answer))


def _only_no(said: str, thought: str) -> bool:
    """A no and nothing else: "no", "don't buy it" - not "no, the red one instead"."""
    from mint.screen import operator
    said = operator._plain(said)
    if operator._CALLED_OFF.fullmatch(said):
        return True
    words = set(re.findall(r"[^\W_]+(?:'\w+)?", said.lower()))
    refused = words & {"don't", "not", "never", "dont"}
    return bool(refused) and words - refused - set("no nope nah i do want you to please it that this the a an yet now".split()) <= \
        set(re.findall(r"[^\W_]+", thought.lower()))


def _just_yes(said: str, thought: str) -> bool:
    """A yes and nothing else: "yes", "ja", "yes, book it" - not "yes, the red one"."""
    from mint.core import guard
    from mint.screen import operator
    does = {word for words in (operator.RISKY_WORDS, operator.SUSPECT_WORDS) for hit in words.findall(said) for word in hit.lower().split()} \
        & _words(thought)                     # ("yes, and block them" is more than a yes)
    return guard.verdict(said) is True and (operator._plain_yes(operator._plain(said), does) or _words(said) <= _ONLY_YES)


def _words(said: str) -> set[str]:
    return set(re.findall(r"[^\W_]+(?:['\u0900-\u097f][^\W_]*)*", said.lower().replace("’", "'")))


def _ends(said: str) -> str:
    """Long words cut in the middle: what they want is mostly at one of the ends."""
    return said if len(said) <= 400 else f"{said[:150]} ... {said[-250:]}"


def _another_wish(said: str, wish: str) -> bool:
    """Does an answer change the job ("the red one instead")? Not a yes in another language, a "wait" or a question."""
    if _words(said) <= _ONLY_YES:
        return False
    from mint.core import local_brain
    said = _ends(said)
    try:
        return all(local_brain.leaning(CHANGES, f'Job: "{wish[-300:]}" They answer: "{said}"', "A", other,
                                       brain=local_brain.selected()) > -1.75 for other in "BC")
    except Exception as problem:              # (whatever it is: the wish must not get lost)
        log.info("operator: nobody to ask what the answer means (%s)", problem)
        return True


def _refused(said: str) -> bool:
    """Is an answer that changes nothing a no ("absolutely not", "nein")? Anything else gets the question again."""
    if _words(said) <= _ONLY_YES:
        return bool(_words(said) & {"no", "nein", "non"})
    from mint.core import local_brain
    try:
        apps = local_brain.for_apps()         # (measured for both models)
        return local_brain.leaning(REFUSES, f'Answer: "{said[:300]}"', "A", "B", brain=apps or local_brain.selected()) > (-0.4 if apps else 0.3)
    except Exception as problem:
        log.info("operator: nobody to ask whether that was a no (%s)", problem)
        return True


def _judged(action: dict, shot, thought: str) -> dict:
    return action | {"risky": True} if _commits(action, shot, thought) else action


def _around(shot, action: dict):
    """The picture around the place a step clicks."""
    if "x" not in action or shot.image is None:
        return None
    x, y = action["x"], action["y"]
    return shot.image.crop((max(0, x - 60), max(0, y - 20), min(shot.size[0], x + 60), min(shot.size[1], y + 20)))


def _browser(shot) -> bool:
    from mint.screen import operator
    return bool(operator._BROWSERS.search(str(shot.app or "")))


def _did(line: str) -> str:
    """"3. thought -> click -> clicked “Save”" -> "clicked “Save”"; "" for a step that did nothing."""
    parts = line.split(" -> ")
    did = parts[-1].strip() if len(parts) >= 3 and re.match(r"\d+\. ", line) else ""
    return "" if not did or re.match(r"(?:NOT|waited|scrolled|CHECKED|STOPPED|the next)", did) else did.split(" (")[0][:80]


class Here:
    """The operator's brain when Mint runs on this Mac (operator._brains): the page model on a website, the list model in
    an app. When one gives up on a website the other takes over, once."""
    name = "this Mac"
    keeps_pictures = True                     # nothing about the screen leaves this Mac, so no other brain takes over

    def __init__(self, goal: str) -> None:
        from mint.core import local_brain
        self.goal, self.added, self.app_added = goal, "", ""
        self.history: list[str] = []
        self.apps, self.web = local_brain.for_apps(), local_brain.for_web()
        if not self.apps and not self.web:
            raise local_brain.BrainError(local_brain.NO_HANDS)
        self.at_work = None                   # the one of the two that decides now
        self.gave_up: set[type] = set()
        self.begins: dict[str, bool] = {}     # a job that names an app: does it begin there?
        self.unasked: Counter[str] = Counter()         # ... and how often nobody could say
        self.wants: tuple[str, int] | None = None     # an answer that is more than a yes or a no, and how long the goal was then

    def record(self, line: str) -> None:
        self.history.append(line)
        if self.at_work is None:
            return
        waits = getattr(self.at_work, "waits", None) or getattr(self.at_work, "ready", None)
        self.at_work.record(line)
        if line.startswith("The user answered: ") and waits:
            said, thought = line[19:], str(waits.get("thought") or "") if isinstance(waits, dict) else str(waits[0])
            if not _only_no(said, thought) and not _just_yes(said, thought):
                self.wants = (" ".join(said.split()), len(self.goal))       # (judged in decide: here a lock is held that "stop" needs)

    def close(self) -> None:
        pass

    @property
    def stale_yes(self) -> bool:
        return bool(getattr(self.at_work, "stale_yes", False))

    def decide(self, shot, note: str) -> dict:
        from mint.core import local_brain
        wants, self.wants = self.wants, None
        if wants and _another_wish(wants[0], wish_of(self.goal[:wants[1]])):      # part of what they ask from now on, whoever does it
            said, then = wants
            self.goal = f"{self.goal[:then]}\n(The user added later: {said}){self.goal[then:]}"        # (before what they said since)
            self.at_work.not_that(said)
            if isinstance(self.at_work, LocalBrain):
                self.added = self.added or said
        elif wants:
            self.at_work.said_no = _refused(wants[0])            # ("how much is it?" is no no: the question comes again)
        added, self.added = self.added, ""
        if added:
            self.gave_up.clear()              # (it is another job now)
        while True:
            brain = self.at_work if getattr(self.at_work, "said_no", False) else self._who(shot)
            brain.goal, brain.added = self.goal, added
            try:
                action = brain.decide(shot, note)
            except local_brain.TooTight:
                raise
            except local_brain.BrainError as problem:            # (it didn't start, or took too long)
                if not self.web or not self.apps:
                    raise
                action = {"action": "fail", "reason": str(problem)}
            if action.get("action") != "fail" or str(action.get("reason") or "").startswith("Okay, I left that"):
                return action
            self.gave_up.add(type(brain))
            other = self._pick(shot)
            if other in self.gave_up:
                return action
            log.info("operator: %s gave up here, %s goes on", type(brain).__name__, other.__name__)
            note = added = ""

    def _pick(self, shot) -> type:
        """Which of the two for what is in front now."""
        if not self.web or not self.apps:
            return PageBrain if self.web else LocalBrain
        if page_of(shot) is None and not (_browser(shot) and isinstance(self.at_work, PageBrain) and self.at_work.looks < 2):
            return LocalBrain
        if self._other_app(shot):
            return LocalBrain                 # (it opens the app they named)
        return next((kind for kind in ON_A_PAGE if kind not in self.gave_up), ON_A_PAGE[-1])

    def _other_app(self, shot) -> bool:
        """Does the job begin in an app ("open Notes and ...") while a website is in front? Not "write the price in Notes", where
        the website comes first, and not "open the messages", which are the website's own."""
        from mint.core import local_brain
        from mint.screen import operator
        if getattr(self.at_work, "opened", None):
            return False
        wish = wish_of(self.goal)
        if wish not in self.begins and not getattr(self.at_work, "waits", None):       # (not between a question and their yes)
            app = app_to_open(wish, str(shot.app or ""))
            try:
                self.begins[wish] = bool(app) and not operator._BROWSERS.search(app) and self.unasked[wish] < 2 and local_brain.leaning(
                    BEGINS, f'Website: "{str(shot.title or "")[:80]}". App: "{app}". Job: "{_ends(wish)}"', "A", "B", brain=self.apps) > 0.5
            except local_brain.BrainError as problem:
                self.unasked[wish] += 1
                log.info("operator: nobody to ask where this begins (%s)", problem)
        return self.begins.get(wish, False)

    def _who(self, shot):
        kind = self._pick(shot)
        if type(self.at_work) is not kind:
            opened = set(getattr(self.at_work, "opened", ()))
            self.at_work = PageBrain(self.goal, self.web) if kind is PageBrain else LocalBrain(self.goal)
            self.at_work.history, self.at_work.opened = list(self.history), opened
        return self.at_work


ON_A_PAGE = (PageBrain, LocalBrain)           # who works on a website first, and who goes on when that one gives up
