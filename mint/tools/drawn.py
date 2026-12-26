# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Drawn cards: Mint explains with a hand-drawn sketch, drawn stroke by stroke while it speaks.

    "where do I click to share?"          a sketched window, the Share button ringed, an arrow pointing at it
    "how does sign-up work?"              Sign up -> Verify -> Welcome, boxes and arrows
    "what's left on the release?"         a checklist with ticks and a progress bar
    "explain distance, speed and time"    Distance = Speed x Time, and the formula triangle
    "how does HTTPS work?"                Browser and Server with the handshake's messages one under another
    "explain a frog's life cycle"         Egg -> Tadpole -> Froglet -> Frog -> back to Egg, round in a circle

Anything that a sketch explains, any subject: the cards are Mint's whiteboard, not only for apps. The voice model calls
draw_card with a title and steps (or `cards`: a short series for a bigger topic); each step is the short line it will
say and the pieces drawn while it says it. Everything is checked here first (validate): unknown pieces and broken references are
dropped, text is cut, counts are capped, so whatever the model sends draws as a tidy card or not at all.
mint.ui.sketch lays it out and paces it to the speech; mint.ui.drawn_card draws it with Core Animation.
"""

from __future__ import annotations

import logging
import re
import unicodedata

log = logging.getLogger("mint.tools.drawn")

TYPES = ("box", "arrow", "ring", "underline", "note", "button", "check", "window", "formula", "triangle", "numbered",
         "group")
ALIASES = {"circle": "ring", "highlight": "ring", "oval": "ring", "sticky": "note", "card": "note", "text": "note",
           "fact": "note", "checkbox": "check", "todo": "check", "task": "check", "item": "check", "frame": "window",
           "app": "window", "dialog": "window", "screen": "window", "node": "box", "step": "box", "pointer": "arrow",
           "equation": "formula", "math": "formula", "maths": "formula", "rule": "formula",
           "formula_triangle": "triangle", "number": "numbered", "numbered_step": "numbered", "bullet": "numbered",
           "point": "numbered", "region": "group", "area": "group", "zone": "group", "cluster": "group"}
COLORS = ("ink", "blue", "red", "green", "orange")
PLACES = ("top-left", "top", "top-right", "left", "center", "right", "bottom-left", "bottom", "bottom-right")
LAYOUTS = ("flow", "cycle", "tree", "sequence")             # how boxes and arrows sit; leave out: worked out

MAX_CARDS = 4              # a series: a bigger topic as a few cards, drawn one after another
MAX_STEPS = 6
MAX_STEP_PIECES = 12        # a tree or a cycle is often drawn in one line
MAX_PIECES = 24
CAPS = {"window": 1, "box": 6, "button": 6, "check": 6, "note": 2, "arrow": 8, "ring": 3, "underline": 3,
        "formula": 2, "triangle": 1, "numbered": 6, "group": 2}
TITLE_MAX = 40
SAY_MAX = 400              # a spoken line is kept whole (11 Dec live: 230-char lines were cut)
LABEL_MAX = {"box": 24, "button": 20, "window": 32, "check": 40, "note": 90, "arrow": 48, "formula": 40,
             "triangle": 32, "numbered": 46, "group": 22}
ITEM_MAX = 12              # a word in a formula triangle
PLACED = ("box", "button", "window", "check", "note", "formula", "triangle", "numbered")   # ids to point at
LABEL_OPTIONAL = ("triangle",)

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_JOINERS = "\u200c\u200d"                       # zero-width (non-)joiners: part of Indic words and emoji, kept
_KEEP = _JOINERS + "\u200e\u200f"                 # ... and left-to-right / right-to-left marks (mixed-script labels)
# Tag characters are invisible: kept only in the three real flags made of them (England, Scotland, Wales), never as
# hidden text anywhere else.
_FLAGS = ["\U0001F3F4" + "".join(chr(0xE0000 + ord(c)) for c in code) + "\U000E007F"
          for code in ("gbeng", "gbsct", "gbwls")]
_TAGS = re.compile("(" + "|".join(_FLAGS) + ")|[\U000E0000-\U000E007F]")
_HALF_FLAG = re.compile("\U0001F3F4[\U000E0020-\U000E007E]+$")


def clip(value, limit: int) -> str:
    """Plain one-line text, at most `limit` characters (an ellipsis when cut). Lists and objects are not text;
    invisible format characters are dropped, so text with nothing visible in it is empty."""
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return ""
    text = _TAGS.sub(lambda m: m.group(1) or "", _CONTROL.sub(" ", str(value)))
    text = "".join(c for c in text if c in _KEEP or "\U000e0020" <= c <= "\U000e007f"
                   or unicodedata.category(c) != "Cf")
    text = " ".join(text.split())
    if not text.strip(_KEEP + " "):
        return ""
    if len(text) <= limit:
        return text
    cut = _HALF_FLAG.sub("\U0001F3F4", text[:limit - 1])                  # never half a flag's tags ...
    return cut.rstrip(_JOINERS + " ") + "…"                                 # ... nor a joiner joining nothing


def _slug(value, limit: int = 24) -> str:
    """An id in any language: letters, marks (vowel signs, accents) and digits, - and _; NFC first, so an id and a
    reference to it written with combining accents still match."""
    text = unicodedata.normalize("NFC", clip(value, max(40, limit)).lower())
    kept = "".join(c if c in "-_" + _JOINERS or unicodedata.category(c)[0] in "LMN" else "-"
                   for c in text if c in _JOINERS or unicodedata.category(c) != "Cf")
    slug = re.sub(r"-{2,}", "-", kept).strip("-_")[:limit].rstrip("-_" + _JOINERS)
    return slug if any(unicodedata.category(c)[0] in "LN" for c in slug) else ""


def _place(value) -> str:
    text = re.sub(r"[\s_]+", "-", clip(value, 20).lower()).replace("middle", "center")
    text = {"top-center": "top", "bottom-center": "bottom", "center-left": "left", "center-right": "right",
            "center-center": "center", "toolbar": "top-right"}.get(text, text)
    return text if text in PLACES else ""


def _truthy(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("true", "yes", "done", "1", "y", "x")
    return bool(value)


def validate(args) -> tuple[dict | None, list[str]]:
    """-> (card, dropped): the card as the layout takes it ({"title", "steps": [{"say", "pieces"}]}), or None when
    nothing is left to draw; `dropped` says in plain words what was left out and why."""
    dropped: list[str] = []
    if not isinstance(args, dict):
        return None, ["the card was not an object"]
    args = _shape(args)
    raw_steps = args.get("steps")
    if not isinstance(raw_steps, list):
        raw_steps = []
    if len(raw_steps) > MAX_STEPS:
        dropped.append(f"{len(raw_steps) - MAX_STEPS} steps past {MAX_STEPS}")
        raw_steps = raw_steps[:MAX_STEPS]
    kinds: dict[str, str] = {}                  # id -> type, of the pieces placed so far
    names: dict[str, set] = {}                  # a placed piece's name (_key of its whole label) -> its ids
    counts: dict[str, int] = {}
    total = 0
    steps = []
    for raw in raw_steps:
        if not isinstance(raw, dict):
            continue
        say = clip(raw.get("say") or raw.get("line") or raw.get("text"), SAY_MAX)
        pieces = []
        raw_pieces = raw.get("pieces") if isinstance(raw.get("pieces"), list) else []
        if len(raw_pieces) > MAX_STEP_PIECES:
            dropped.append(f"{len(raw_pieces) - MAX_STEP_PIECES} pieces past {MAX_STEP_PIECES} in one step")
            raw_pieces = raw_pieces[:MAX_STEP_PIECES]
        declared = {_slug(p.get("id")) for p in (_typed(r) for r in raw_pieces if isinstance(r, dict))
                    if ALIASES.get(str(p.get("type")).lower(), str(p.get("type")).lower()) in PLACED} - {""}
        queue, waited = list(raw_pieces), set()
        while queue:
            item = queue.pop(0)
            if id(item) not in waited and _waits(item, declared, kinds):
                waited.add(id(item))                       # an id the model gives a later piece: after it
                queue.append(item)
                continue
            more = _expand(item, kinds, names, counts, declared)   # at its turn: the pieces before it are placed
            item, queue[:0] = more[0], more[1:]
            piece, why = _piece(item, kinds, counts, names)
            if piece is None:
                if why:
                    dropped.append(why)
                continue
            if total >= MAX_PIECES:
                dropped.append(f"pieces past {MAX_PIECES}")
                break
            total += 1
            counts[piece["type"]] = counts.get(piece["type"], 0) + 1
            if piece["type"] in PLACED:
                kinds[piece["id"]] = piece["type"]
                for key in {_key(_label_of(item)), _key(piece["id"])} - {""}:
                    names.setdefault(key, set()).add(piece["id"])
            pieces.append(piece)
        if say or pieces:
            steps.append({"say": say, "pieces": pieces})
    if not any(step["pieces"] for step in steps):
        return None, dropped
    card = {"title": clip(args.get("title"), TITLE_MAX), "steps": steps}
    shape = clip(args.get("layout"), 12).lower()
    if shape in LAYOUTS:
        card["layout"] = shape
    return card, dropped


def validate_all(args) -> tuple[list[dict], list[str]]:
    """-> (cards, dropped) for a draw_card call: one card, or `cards` - a series of up to MAX_CARDS, each checked
    on its own (ids are a card's own). Cards with nothing to draw are left out and said."""
    if isinstance(args, dict):
        args = _shape(args)
    if not isinstance(args, dict) or not isinstance(args.get("cards"), list):
        card, dropped = validate(args)
        return ([card] if card else []), dropped
    raw = args["cards"]
    dropped: list[str] = []
    if len(raw) > MAX_CARDS:
        dropped.append(f"{len(raw) - MAX_CARDS} cards past {MAX_CARDS}")
        raw = raw[:MAX_CARDS]
    cards = []
    for n, one in enumerate(raw, 1):
        card, why = validate(one)
        dropped += [f"card {n}: {w}" for w in why]
        if card is None:
            dropped.append(f"card {n}: nothing to draw")
            continue
        cards.append(card)
    return cards, dropped


def _piece(item, kinds: dict, counts: dict, names: dict | None = None) -> tuple[dict | None, str]:
    if not isinstance(item, dict):
        return None, "a piece that was not an object"
    names = names if names is not None else {}
    item = _typed(item)
    kind = clip(item.get("type") or item.get("kind"), 20).lower()
    kind = ALIASES.get(kind, kind)
    if kind not in TYPES:
        return None, f"unknown piece '{kind or '?'}'"
    if counts.get(kind, 0) >= CAPS[kind]:
        return None, f"more than {CAPS[kind]} {kind}{'' if CAPS[kind] == 1 else 's'}"
    color = clip(item.get("color"), 12).lower()
    piece: dict = {"type": kind}
    if color in COLORS:
        piece["color"] = color
    if kind == "group":
        return _group(item, piece, kinds)
    if kind in PLACED:
        label = clip(item.get("label") or item.get("text") or item.get("title"), LABEL_MAX[kind])
        if kind == "triangle":
            items = _items(item)
            if len(items) != 3:
                return None, "a triangle needs 3 items: top, bottom-left, bottom-right"
            piece["items"] = items
            label = label or ""
        elif not label:
            return None, f"a {kind} without a label"
        own = _slug(item.get("id")) or _slug(label or kind) or f"{kind}{counts.get(kind, 0) + 1}"
        if kind == "triangle" and not _slug(item.get("id")):
            own = "triangle"
        if own in kinds:
            if _slug(item.get("id")):
                return None, f"id '{own}' used twice"
            own = next(f"{own}-{n}" for n in range(2, MAX_PIECES + 3) if f"{own}-{n}" not in kinds)
        piece.update(id=own, label=label)
        if kind == "check":
            piece["done"] = _truthy(item.get("done"))
        if kind == "button":
            place = _place(item.get("place"))
            if place:
                piece["place"] = place
            inside = _slug(item.get("in") or item.get("window"))
            windows = [k for k, t in kinds.items() if t == "window"]
            if inside and kinds.get(inside) != "window":
                inside = ""
            if not inside and len(windows) == 1 and "in" not in item:
                inside = windows[0]                    # one window on the card: its buttons are in it
            if inside:
                piece["in"] = inside
        return piece, ""
    if kind == "arrow":
        if item.get("_ids"):                               # _expand chose these ids itself: as they are
            to = item["to"] if item.get("to") in kinds else ""
            start = item["from"] if item.get("from") in kinds else ""
        else:
            to = _ref(item.get("to") or item.get("target"), kinds, names)
            start = _ref(item.get("from"), kinds, names)
        if not to:
            return None, f"an arrow to '{clip(item.get('to') or item.get('target'), 24) or '?'}', which is not drawn before it"
        if item.get("from") and (not start or start == to):
            return None, f"an arrow from '{clip(item.get('from'), 24)}', which is not drawn before it"
        piece.update(id="", to=to)
        if start:
            piece["from"] = start
        label = clip(item.get("label") or item.get("text"), LABEL_MAX["arrow"])
        if label:
            piece["label"] = label
        return piece, ""
    target = _ref(item.get("target") or item.get("to") or item.get("on"), kinds, names)
    if not target:
        named = clip(item.get("target") or item.get("to") or item.get("on"), 24)
        return None, f"a {kind} on '{named or '?'}', which is not drawn before it"
    piece.update(id="", target=target)
    return piece, ""


LIST_KEYS = ("visuals", "slides", "panels", "frames", "scenes", "parts", "sections", "stages", "pages", "drawings",
             "sketches", "diagrams")
SHAPE_KEYS = ("steps", "cards", "pieces") + LIST_KEYS


def _shape(args: dict) -> dict:
    """The call as the validator reads it, from the shapes models send (11 Dec live): `visuals` / `slides` / ... for
    `steps` (or for `cards`, when their items have steps), and `pieces` at the top for one step."""
    if isinstance(args.get("steps"), list) or isinstance(args.get("cards"), list):
        return args
    for key in LIST_KEYS:
        items = [i for i in args.get(key) or [] if isinstance(i, dict)] if isinstance(args.get(key), list) else []
        if items:
            if all(isinstance(i.get("steps"), list) for i in items):
                return {**args, "cards": items}
            return {**args, "steps": items}
    if isinstance(args.get("pieces"), list):
        return {**args, "steps": [{"say": args.get("say") or args.get("line") or "", "pieces": args["pieces"]}]}
    return args


def _typed(item: dict) -> dict:
    """A piece written with its type as a key - {"formula": "E = mc²"}, {"arrow": "from client to server"} - as
    {"type": ..., "label": ...} (or the arrow's from / to)."""
    kind = clip(item.get("type") or item.get("kind"), 20).lower()
    keyed = kind if isinstance(item.get(kind), str) else ""
    if not kind:
        keyed = next((str(k) for k in item if str(k).lower() in TYPES or str(k).lower() in ALIASES), "")
        kind = keyed.lower()
    text = item.get(keyed) if keyed else None
    if not isinstance(text, str):
        return item if not keyed else {**item, "type": kind}
    out = {**item, "type": kind}
    if ALIASES.get(kind, kind) == "arrow":
        ends = _ends(text)
        if ends and not (item.get("from") or item.get("to")):
            out["from"], out["to"] = ends
    elif not (item.get("label") or item.get("text") or item.get("title")):
        out["label"] = text
    return out


_ARROW_TEXT = re.compile(r"^\s*(?:from\s+)?(.+?)\s*(?:->|→|=>|-->|\bto\b)\s*(.+?)\s*$", re.I)


def _ends(text: str) -> tuple[str, str] | None:
    """("client", "server") from "from client to server", "client -> server", "Client → Server"."""
    found = _ARROW_TEXT.match(clip(text, 240))
    return (found.group(1).strip(" .,"), found.group(2).strip(" .,")) if found else None


def _ref(value, kinds: dict, names: dict) -> str:
    """The id a reference means, or '': an id exactly, or the one piece whose whole label (or id) is the same name
    (_key: "the servers" is Server, "cafe" is Café). Never a guess beyond that - a wrong arrow is worse than a missing
    one ("user" is not Username, "data" is not Database); two pieces with that name: none."""
    exact = _slug(value, 200)
    ids = names.get(_key(value)) or set()
    if exact and exact in kinds:
        return exact if ids <= {exact} else ""             # its id on one piece, its name on another: no guess
    return next(iter(ids)) if len(ids) == 1 else ""


def _key(text) -> str:
    """A name as people mean it - and no further: case, width, accents on Latin letters, a leading the / a / an, other
    punctuation and an English plural "s" aside. Symbols (+ # . -) and every other mark count: C++ is not C# nor C,
    A+ is not A, .NET is not NET, कि is not की. When unsure, two names are different."""
    if text is None or isinstance(text, (dict, list, tuple, set)):
        return ""
    plain = []
    for ch in unicodedata.normalize("NFKC", str(text)).casefold():
        parts = unicodedata.normalize("NFD", ch)
        latin = parts[0].isascii() and parts[0].isalpha()
        plain.append(parts[0] if latin and all(unicodedata.combining(c) for c in parts[1:]) else ch)
    words, word = [], ""
    for ch in "".join(plain) + " ":
        if unicodedata.category(ch)[0] in "LMN" or ch in "+#.-":
            word += ch
        elif word:
            words.append(word)
            word = ""
    words = [w[:-1] if len(w) > 1 and w.endswith(".") and w[-2].isalnum() else w for w in words]
    if len(words) > 1 and words[0] in ("the", "a", "an"):
        words = words[1:]
    return " ".join(_singular(w) for w in words)


def _singular(word: str) -> str:
    """servers -> server; never bus, news, analysis, status (a plural it is not sure of stays as it is)."""
    if (len(word) >= 4 and word.isascii() and word.isalpha() and word.endswith("s")
            and not word.endswith(("ss", "us", "is", "ws"))):
        return word[:-1]
    return word


def _label_of(item) -> str:
    if not isinstance(item, dict):
        return ""
    item = _typed(item)
    for field in ("label", "text", "title"):
        if isinstance(item.get(field), str):
            return item[field]
    return ""


def _waits(item, declared: set, kinds: dict) -> bool:
    """Does this arrow / ring name an id given to a piece later in its step (not placed yet)?"""
    if not isinstance(item, dict):
        return False
    typed = _typed(item)
    if ALIASES.get(str(typed.get("type")).lower(), str(typed.get("type")).lower()) not in DECORATIONS:
        return False
    ends = [typed.get(k) for k in ("from", "to", "target", "on")]
    return any((slug := _slug(end, 200)) in declared and slug not in kinds for end in ends if end)


DECORATIONS = ("arrow", "ring", "underline")


def _expand(item, kinds: dict, names: dict, counts: dict, declared: set = frozenset()) -> list:
    """An arrow written as text between things not drawn yet ("from client to server" on a card with no Client):
    the boxes it names first (each with an id of its own), then the arrow. Only while boxes are left (CAPS)."""
    if not isinstance(item, dict):
        return [item]
    typed = _typed(item)
    if ALIASES.get(str(typed.get("type")).lower(), str(typed.get("type")).lower()) != "arrow" or \
            not isinstance(item.get(next((k for k in item if str(k).lower() == "arrow"), ""), None), str):
        return [item]
    boxes, ends = [], []
    for end in (typed.get("from"), typed.get("to")):
        found = _ref(end, kinds, names)
        if found:
            ends.append(found)
            continue
        text = " ".join(str(end or "").split())
        if not clip(text, LABEL_MAX["box"]):
            return [typed]                                 # nothing to name a box with: the arrow is left out
        key = _key(text) or text
        made = next((b for b in boxes if b["_key"] == key), None)
        if made is None:
            if counts.get("box", 0) + len(boxes) >= CAPS["box"]:
                return [typed]
            own = _new_id(_slug(text, 20), set(kinds) | set(declared) | {b["id"] for b in boxes})
            made = {"type": "box", "id": own, "label": text[:1].upper() + text[1:], "_key": key}
            boxes.append(made)
        ends.append(made["id"])
    written = next((k for k in typed if str(k).lower() == "arrow" and k != "type"), None)
    arrow = {k: v for k, v in typed.items() if k != written}   # expanded once: never again (no loop)
    return boxes + [{**arrow, "type": "arrow", "from": ends[0], "to": ends[1], "_ids": True}]


def _new_id(base: str, taken: set) -> str:
    """An id of its own, within _slug's 24 characters: the name's, else box1, box2..."""
    if base and base not in taken:
        return base
    return next(f"{base}-{n}" if base else f"box{n}" for n in range(1 if not base else 2, 999)
                if (f"{base}-{n}" if base else f"box{n}") not in taken)


def _items(item) -> list[str]:
    """A formula triangle's three words: `items`, or top / left / right."""
    raw = item.get("items")
    if not isinstance(raw, list):
        raw = [item.get("top"), item.get("left") or item.get("bottom_left"), item.get("right")
               or item.get("bottom_right")]
    words = [clip(word, ITEM_MAX) for word in raw if not isinstance(word, (dict, list))]
    return [w for w in words if w]


def _group(item, piece: dict, kinds: dict) -> tuple[dict | None, str]:
    """A region drawn round boxes already drawn (a label on its edge)."""
    raw = item.get("items") or item.get("targets") or item.get("ids")
    raw = raw if isinstance(raw, list) else []
    ids = list(dict.fromkeys(_slug(i) for i in raw[:6]))
    if not ids or any(kinds.get(i) != "box" for i in ids):
        return None, f"a group of '{', '.join(ids) or '?'}': it only goes round boxes drawn before it"
    own = _slug(item.get("id"))
    piece.update(id=own if own and own not in kinds else "", items=ids)      # never a placed piece's id
    label = clip(item.get("label") or item.get("text"), LABEL_MAX["group"])
    if label:
        piece["label"] = label
    return piece, ""


# --- the tool --------------------------------------------------------------------------------------------------

def plan(args) -> tuple[list[dict], list[str]]:
    """-> (the cards to draw, in order, dropped): validated, and each split where it is too full for one sheet."""
    cards, dropped = validate_all(args)
    from mint.ui import sketch
    pages: list[dict] = []
    lost = 0
    for card in cards:
        own = sketch.paginate(card)
        lost += len(card["steps"]) - sum(len(page["steps"]) for page in own)
        pages += own
    if len(pages) > sketch.MAX_PAGES:
        lost += sum(len(page["steps"]) for page in pages[sketch.MAX_PAGES:])
        pages = pages[:sketch.MAX_PAGES]
    if lost:
        dropped.append(f"{lost} steps past {sketch.MAX_PAGES} cards")
    for page in pages:
        dropped += [d for d in sketch.layout(page).dropped if d not in dropped]
    return pages, dropped


CALL = ('{"title":"HTTPS","steps":[{"say":"The browser says hello.","pieces":[{"type":"box","id":"b","label":'
        '"Browser"},{"type":"box","id":"s","label":"Server"},{"type":"arrow","from":"b","to":"s","label":"hello"}]}]}')
EXAMPLE = ('{"title":"Speed","steps":[{"say":"Distance is speed times time.","pieces":[{"type":"formula","id":"f",'
           '"label":"Distance = Speed × Time"}]},{"say":"Cover the one you want.","pieces":[{"type":"triangle",'
           '"id":"t","items":["Distance","Speed","Time"]}]}]}')

def tool(args: dict) -> str:
    cards, dropped = plan(args)
    if not cards:
        got = [k for k in args if k not in ("title", "layout", "say", "draft")] if isinstance(args, dict) else []
        if isinstance(args, dict) and not any(k in args for k in SHAPE_KEYS):
            dropped = [f"got {', '.join(f'`{k}`' for k in got) or 'no pieces'}: use `steps` (or `cards`)"] + dropped
        why = f" ({'; '.join(dropped[:4])})" if dropped else ""
        return ("Nothing to draw: call draw_card again now with a title and steps, each with 'say' and 'pieces' "
                f"(box, arrow, formula, triangle, numbered, check, note, window, button, ring, underline, group){why}. "
                f"Like this: {EXAMPLE} - or `cards`: [card, card] for a series.")
    try:
        from mint.ui.drawn_card import card as drawn
        drawn.show(cards)
    except Exception as error:
        log.info("drawn card: %s", error)
        return f"FAILED: could not draw the card: {error}"
    lines = [step["say"] for card in cards for step in card["steps"] if step["say"]]
    many = f"{len(cards)} cards, one after another" if len(cards) > 1 else "it"
    result = f"Drawing {many} now, stroke by stroke. "
    if lines:
        result += "Say these lines in order, as written - the drawing follows them: " + " / ".join(lines)
    else:
        result += "Say in one short sentence what it shows."
    result += (" (You can't see the card: don't say where it is on the screen. The user can drag it anywhere; it "
               "stays while the pointer is on it.)")
    if dropped:
        result += f" (Left out: {'; '.join(dropped[:5])}.)"
    return result


PROMPT = """Drawn cards: draw_card is Mint's whiteboard - it EXPLAINS ANYTHING visually while you talk: science \
(life cycles, cell division, the body, reproduction, forces, circuits - textbook level, never refuse a normal school \
or work topic), maths and physics (formulas), how tech works, history, processes, where to click in an app, what is \
left on a job. (Not a plain count or list: show_card; not marking the real screen: show_on_screen.)
A card = title + 1-6 steps; each step = `say` (the line you will speak) + `pieces` drawn while you say it. Pieces: \
box (label); arrow (from + to ids, optional short label like "sends key"; only `to` = pointing at it); formula \
(label, e.g. "Distance = Speed × Time"); triangle (items [top, bottom-left, bottom-right]: a formula triangle like \
["Distance","Speed","Time"]); numbered (label: one numbered step); check (label, done); note (label: a short fact); \
window (label = app title) + button (label, in = window id, place like top-right); ring / underline (target id); \
group (items = box ids, label: a region round them). Give pieces ids; arrows, rings and groups only use pieces drawn \
before them.
Boxes lay themselves out from their arrows: a chain reads left to right; arrows going round (A->B->C->A) make a \
cycle; one box branching makes a tree; 2-3 boxes with messages back and forth (Browser/Server) make a sequence, one \
message under another. Optional `layout`: flow, cycle, tree or sequence.
A bigger topic: `cards` = 2-4 cards in a row, one idea each, drawn one after another as you speak; what doesn't fit \
moves to the next card. Example: {"cards":[{"title":"Speed","steps":[{"say":"Distance is speed times time.", \
"pieces":[{"type":"formula","id":"f","label":"Distance = Speed × Time"}]},{"say":"Cover the one you want.", \
"pieces":[{"type":"triangle","id":"t","items":["Distance","Speed","Time"]}]}]},{"title":"Frog life cycle", \
"steps":[{"say":"Eggs hatch into tadpoles, then froglets, then frogs, which lay eggs.","pieces":[{"type":"box", \
"id":"e","label":"Eggs"},{"type":"box","id":"t","label":"Tadpole"},{"type":"box","id":"f","label":"Frog"}, \
{"type":"arrow","from":"e","to":"t"},{"type":"arrow","from":"t","to":"f"},{"type":"arrow","from":"f","to":"e"}]}]}]}
Then say every step's line in order, as written. You can't see the card: never say where it is on the screen (the \
user can drag it anywhere)."""


def declarations():
    from google.genai import types
    S = types.Type.STRING
    piece = types.Schema(type=types.Type.OBJECT, properties={
        "type": types.Schema(type=S, enum=list(TYPES)),
        "id": types.Schema(type=S, description="a short name, for arrows, rings, groups and buttons to refer to"),
        "label": types.Schema(type=S, description="its words: a box's, a formula, a step, a note, an arrow's"),
        "items": types.Schema(type=types.Type.ARRAY, items=types.Schema(type=S),
                              description="triangle: [top, bottom-left, bottom-right]; group: the box ids"),
        "from": types.Schema(type=S, description="arrow: the id it starts at (leave out to point at `to`)"),
        "to": types.Schema(type=S, description="arrow: the id it points at"),
        "target": types.Schema(type=S, description="ring / underline: the id it marks"),
        "in": types.Schema(type=S, description="button: the window id it is in"),
        "place": types.Schema(type=S, enum=list(PLACES), description="button: where in its window"),
        "done": types.Schema(type=types.Type.BOOLEAN, description="check: ticked"),
        "color": types.Schema(type=S, enum=list(COLORS))})
    step = types.Schema(type=types.Type.OBJECT, properties={
        "say": types.Schema(type=S, description="the line you speak while this step is drawn"),
        "pieces": types.Schema(type=types.Type.ARRAY, items=piece)}, required=["say", "pieces"])
    card = {
        "title": types.Schema(type=S, description="what the card explains, a few words"),
        "layout": types.Schema(type=S, enum=list(LAYOUTS), description="leave out: worked out from the arrows"),
        "steps": types.Schema(type=types.Type.ARRAY, items=step)}
    return [types.FunctionDeclaration(
        name="draw_card",
        description=("Explain anything with a hand-drawn card, drawn while you speak (science, maths, how things "
                     "work, where to click). A call: " + CALL + " - or `cards`: [card, ...] for a series."),
        parameters=types.Schema(type=types.Type.OBJECT, properties={
            **card,
            "cards": types.Schema(type=types.Type.ARRAY, description="a series: 2-4 cards drawn one after another",
                                  items=types.Schema(type=types.Type.OBJECT, properties=card,
                                                     required=["title", "steps"]))}))]


HANDLERS = {"draw_card": tool}
