# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""meeting_speakers: who said what in a recorded call, from evidence.

Runs once, after the call, in the notes worker (never while recording). The call track ("Others") holds several
people; this module turns it into stable voices and puts a name on a voice only when something proves it.

1. Pieces. The diarizer's turns (Sortformer: at most four voices at a time, its numbers can drift) are only used to find
   where the speaker changes. Speech is cut there, so a piece is one voice and a line never ends with somebody
   else's reply (`speaker_runs`, `cut_windows`).
2. Voices. Every piece gets a voiceprint (the CAM++ model of the voice lock) and the pieces of the whole call are
   grouped into voices (`group_voices`): the same person is the same voice from minute 1 to minute 60, whatever
   the diarizer or the piece boundaries said. Pieces that overlap in time are never one voice.
3. Names. A voice gets a name only from evidence, each with a confidence (`name_voices`):
   the meeting's active-speaker timeline (whose tile lit up while the voice spoke: `meeting_active`), a voice Mint
   already knows (`meeting_voices`), the calendar when only one guest is left, a self-introduction ("I'm Sam"), or
   a direct question to a name that the next voice answers ("Sam, can you ...?" - the one who answers is Sam, not the
   one who asks). Below CONFIDENT a voice stays "Others (2)": never a wrong name. Action-item owners come from the
   names in the transcript, so an unnamed voice's tasks are "Someone's".
4. Echo. A laptop without headphones hears the call from its own speakers: words on the microphone track that
   the call track has at the same time are dropped (`drop_echo`, by overlap in time and word by word).
5. Corrections. `rename_voice` renames one voice everywhere (transcript, notes, tasks) and remembers it.

6. In person. When nobody was on a call (under 10 % of the words from the call track) the microphone track holds the
   whole room: `attribute_room` numbers its voices ("Person (1)"), the user's own voice staying "You".

Pure functions first (tested without audio), then the glue that reads the folder.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from pathlib import Path

log = logging.getLogger("mint.tools.meeting_speakers")

FILE = "speakers.json"
STEP = 0.1                  # seconds: the grid the diarizer's turns are resolved on
BLIP = 0.45                 # a run shorter than this is a breath, a click or a diarizer flicker: it joins a neighbour
BRIDGE = 0.8                # one voice's runs closer than this (a short pause) are one run
SHORTEST = 0.3              # a speech piece shorter than this is merged into its neighbour
PAD = 0.1                   # seconds of audio around a piece sent to the speech model
CONFIDENT = 0.7             # a name below this is not used (the voice stays "Others (n)"; its tasks are "Someone's")
LINK = 0.45                 # voiceprints of two pieces this similar (cosine) can be one voice
MIN_PIECE = 1.4             # seconds of speech a piece needs to have a trustworthy voiceprint
MAX_ROWS = 600              # at most this many pieces are grouped together (a sample spread over the recording)


# --- 1. pieces: one voice each ---------------------------------------------------------------------------------

def speaker_runs(turns, step: float = STEP) -> list[tuple[float, float, int]]:
    """The diarizer's (start, end, speaker) turns, which may overlap, -> (start, end, speaker) runs, one voice at a
    time. Where two voices talk at once the one already talking keeps the floor; flickers shorter than BLIP join
    the run before them; one voice's runs a short pause apart (BRIDGE) become one."""
    turns = [(float(a), float(b), int(s)) for a, b, s in turns if b > a]
    if not turns:
        return []
    n = int(max(b for _a, b, _s in turns) / step) + 1
    active: list[set[int]] = [set() for _ in range(n)]
    for a, b, s in turns:
        for i in range(max(0, int(a / step)), min(n, int(b / step) + 1)):
            active[i].add(s)
    frames: list[int | None] = []
    prev: int | None = None
    for now in active:
        if not now:
            frames.append(None)
            continue
        prev = prev if prev in now else min(now)
        frames.append(prev)
    runs: list[list] = []
    for i, who in enumerate(frames):
        if who is None:
            continue
        a, b = i * step, (i + 1) * step
        if runs and runs[-1][2] == who and a - runs[-1][1] < BRIDGE:
            runs[-1][1] = b
        else:
            runs.append([a, b, who])
    # flickers: a run under BLIP is given to the run before it (or the one after it, at the start)
    i = 0
    while i < len(runs):
        if runs[i][1] - runs[i][0] < BLIP and len(runs) > 1:
            j = i - 1 if i else 1
            if j < i:
                runs[j][1] = max(runs[j][1], runs[i][1])
            else:
                runs[j][0] = min(runs[j][0], runs[i][0])
            del runs[i]
            i = max(0, i - 1)
            continue
        i += 1
    merged: list[list] = []
    for r in runs:
        if merged and merged[-1][2] == r[2] and r[0] - merged[-1][1] < BRIDGE:
            merged[-1][1] = max(merged[-1][1], r[1])
        else:
            merged.append(list(r))
    return [(a, b, s) for a, b, s in merged]


def cut_windows(windows, runs) -> list[tuple[float, float, int | None]]:
    """Speech stretches (start, end), cut where the speaker changes -> (start, end, run speaker or None) pieces. A
    stretch the diarizer has nothing for stays whole with None. A piece under SHORTEST joins its neighbour."""
    out: list[tuple[float, float, int | None]] = []
    for a, b in windows:
        pieces: list[list] = []
        for ra, rb, who in runs:
            if rb <= a or ra >= b:
                continue
            lo, hi = max(a, ra), min(b, rb)
            if hi - lo <= 0:
                continue
            if pieces and pieces[-1][2] == who:
                pieces[-1][1] = hi
            else:
                pieces.append([lo, hi, who])
        if not pieces:
            out.append((a, b, None))
            continue
        pieces[0][0] = a                       # the stretch's own edges, so no speech falls between two runs
        pieces[-1][1] = b
        for k in range(len(pieces) - 1):       # (the speech between two runs goes to the earlier one)
            pieces[k + 1][0] = pieces[k][1]
        k = 0
        while k < len(pieces):
            if pieces[k][1] - pieces[k][0] < SHORTEST and len(pieces) > 1:
                j = k - 1 if k else 1
                if j < k:
                    pieces[j][1] = pieces[k][1]
                else:
                    pieces[j][0] = pieces[k][0]
                del pieces[k]
                k = max(0, k - 1)
                continue
            k += 1
        out.extend((x, y, w) for x, y, w in pieces)
    return out


# --- 2. voices: the same person all through the call -----------------------------------------------------------------

def group_voices(items, link: float = LINK, bonus: float = 0.2, hard: bool = False) -> dict[int, int]:
    """Group pieces of the call into voices. `items`: [{"seconds", "vec" (unit voiceprint or None), "label" (what the
    transcriber or diarizer called this piece's voice, or None), "scope" (what that label is local to: the 2-minute
    piece for Gemini, the whole call for the on-Mac diarizer)}] -> {item index: voice number} for the pieces that
    have a voiceprint (the others are placed by `place_rest`). Voice 0 is the one with most speech.

    Average linkage on the voiceprints' cosine, weighted by seconds of speech. The diarizer's own label counts a
    little (`bonus` for the same label, a smaller minus for a different one in the same scope) because it heard the
    change; with `hard` two different labels in one scope are never one voice (Gemini names the voices of one short
    clip well, but its numbers restart in every clip). Merging stops when the closest two groups are under `link`."""
    import numpy as np
    have = [i for i, it in enumerate(items) if it.get("vec") is not None]
    n = len(have)
    if n == 0:
        return {}
    vecs = np.vstack([np.asarray(items[i]["vec"], dtype=np.float64) for i in have])
    vecs /= np.linalg.norm(vecs, axis=1, keepdims=True).clip(1e-9)
    sim = vecs @ vecs.T
    weight = np.array([max(0.1, float(items[i].get("seconds") or 0.0)) for i in have])
    for x in range(n):
        a = items[have[x]]
        for y in range(x + 1, n):
            b = items[have[y]]
            if a.get("label") is None or b.get("label") is None or a.get("scope") != b.get("scope"):
                continue
            if a["label"] == b["label"]:
                sim[x, y] += bonus
            else:
                sim[x, y] = -9.0 if hard else sim[x, y] - bonus * 0.7
            sim[y, x] = sim[x, y]
    # sums of weight_i * weight_j * sim_ij between groups; the average is that over the product of the weights
    total = (weight[:, None] * weight[None, :]) * sim
    mass = weight.copy()
    alive = np.ones(n, dtype=bool)
    members: list[list[int]] = [[x] for x in range(n)]
    while alive.sum() > 1:
        avg = total / np.outer(mass, mass)
        avg[~alive, :] = -np.inf
        avg[:, ~alive] = -np.inf
        np.fill_diagonal(avg, -np.inf)
        i, j = divmod(int(np.argmax(avg)), n)
        if not np.isfinite(avg[i, j]) or avg[i, j] < link:
            break
        total[i, :] += total[j, :]
        total[:, i] += total[:, j]
        mass[i] += mass[j]
        members[i] += members[j]
        alive[j] = False
        total[j, :] = total[:, j] = 0.0
        mass[j] = 1.0
    groups = sorted((members[g] for g in range(n) if alive[g]), key=lambda m: -float(weight[m].sum()))
    out: dict[int, int] = {}
    for number, group in enumerate(groups):
        for x in group:
            out[have[x]] = number
    return out


def place_rest(items, assigned: dict[int, int]) -> dict[int, int | None]:
    """The pieces without a voiceprint (too short, a "yes"): the voice that the diarizer's label of the piece mostly
    stands for (>= 75 % of the label's pieces that have a voiceprint, at least two); otherwise nobody (None: plain
    "Others"). {item index: voice or None} for the items not in `assigned`."""
    tally: dict[tuple, dict[int, int]] = {}
    for i, voice in assigned.items():
        label = items[i].get("label")
        if label is not None:
            row = tally.setdefault((items[i].get("scope"), label), {})
            row[voice] = row.get(voice, 0) + 1
    out: dict[int, int | None] = {}
    for i, it in enumerate(items):
        if i in assigned:
            continue
        row = tally.get((it.get("scope"), it.get("label"))) if it.get("label") is not None else None
        pick = None
        if row:
            best = max(row, key=row.get)
            if sum(row.values()) >= 2 and row[best] / sum(row.values()) >= 0.75:
                pick = best
        out[i] = pick
    return out


# --- 4. echo: the call heard again by the microphone -------------------------------------------------------------

_WORD = re.compile(r"[\w']+", re.UNICODE)


def _tokens(text: str) -> list[str]:
    return [w.lower().strip("'") for w in _WORD.findall(text or "")]


_SMALL = set("""the a an and or but so to of in on at for with is are was were be been it its this that these those i you he
she we they me my your our their there here not no yes yeah okay ok um uh like just have has had do does did can could
would will shall should may might what when where who how why if then than also very really about from into out up
down over again""".split())


def _same_word(a: str, b: str) -> bool:
    if a == b:
        return True
    if min(len(a), len(b)) < 4 or a[0] != b[0]:
        return False
    import difflib
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.75


def _garbled_copy(mine: list[str], theirs: list[str]) -> bool:
    """The microphone's muffled copy of the call, whichever words the model mis-heard: (a) at least half of a row's
    letters sit in runs of six or more that the call track's words at the same time have too, in the same order (on
    real calls the speakers' copy scores 0.5-1.0 this way and the user's own talk 0-0.2), or (b) at least 70 % of its
    content words (three or more) are, give or take a letter, words of the call at that time."""
    import difflib
    if not theirs:
        return False
    a, b = " ".join(mine), " ".join(theirs)
    if len(mine) >= 4 and len(a) >= 15:
        blocks = difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks()
        if sum(x.size for x in blocks if x.size >= 6) / len(a) >= 0.5:
            return True
    content = [w for w in mine if w not in _SMALL and len(w) >= 3]
    if len(content) < 3:
        return False
    pool: dict[str, list[str]] = {}
    for w in set(theirs):
        pool.setdefault(w[0], []).append(w)
    return sum(1 for w in content if any(_same_word(w, t) for t in pool.get(w[0], ()))) / len(content) >= 0.7


def fill_ends(rows) -> None:
    """Every row gets an end ("e"): the next row of the same track's start, or its words at ~2.5 a second."""
    for k, row in enumerate(rows):
        if row.get("e") is not None and float(row["e"]) > float(row["s"]):
            continue
        guess = float(row["s"]) + max(0.8, 0.4 * len(_tokens(row.get("text"))))
        nxt = next((float(r["s"]) for r in rows[k + 1:] if float(r["s"]) > float(row["s"])), None)
        row["e"] = min(guess, nxt) if nxt is not None else guess


def _is_content(word: str) -> bool:
    return word not in _SMALL and len(word) >= 2


SAME_MOMENT = 2.0           # seconds: the call's words and the microphone's copy of them are this close in time


def _same_moment(a: float, b: float, n: int, i: int, size: int, cs: float, ce: float, m: int, j: int) -> bool:
    """A run of `size` words at word `i` of an `n`-word microphone row (a..b seconds) and at word `j` of an `m`-word
    call row (cs..ce): with every word's time estimated by spreading the row's words evenly over its seconds, the
    run's first and last words are within SAME_MOMENT of each other. The speakers' sound arrives within the network
    delay; the same words said a few seconds apart are two sayings."""
    def mic(k):
        return a + (b - a) * (k + 0.5) / n

    def call(k):
        return cs + (ce - cs) * (k + 0.5) / m
    # Evenly spread times drift on long rows (a 30 s call turn whose words came out unevenly): allow a quarter of the
    # longer row's length, never less than SAME_MOMENT. The same words said many seconds apart still stay two sayings.
    window = max(SAME_MOMENT, 0.25 * max(ce - cs, b - a))
    return all(abs(mic(i + d) - call(j + d)) <= window for d in (0, size - 1))


def drop_echo(you, others, slack: float = 1.5) -> list[dict]:
    """The microphone's rows without what the call's speakers played into it, by one rule. For each microphone row,
    the call rows that overlap it in time (within `slack` seconds) are lined up with it word by word (difflib). A shared
    run of words is the call's when it is
    - 4 or more words (6 or more always; a run of 4-5 words at the very start of the row only when that call row
      began no later than a second after the microphone row: people say "I think we need to" too), or
    - 3 words and at least 60 % of the row, or
    - the whole row, when the row is 4 words or fewer and sits contiguously inside one overlapping call row.
    Every run must also be at the same moment: the words' times (spread evenly over each row) within `SAME_MOMENT`.
    The marked words are removed. What is left is kept when at least two content words remain (as separate rows when it
    is not contiguous), otherwise the row goes. Separately, a row of 6 or more words that is a muffled, mis-heard copy
    of the call as a whole (`_garbled_copy`) goes. Failed pieces ("[... could not be transcribed]") are never echo."""
    import difflib
    fill_ends(you)
    heard = [r for r in others if not str(r.get("text", "")).startswith("[")]
    fill_ends(heard)
    kept: list[dict] = []
    for row in you:
        text = str(row.get("text", ""))
        a, b = float(row["s"]), float(row["e"])
        words = text.split()
        mine, owner = [], []
        for k, w in enumerate(words):
            for token in _tokens(w):
                mine.append(token)
                owner.append(k)
        near = [o for o in heard if float(o["s"]) - slack < b and float(o["e"]) + slack > a]
        if not mine or text.startswith("[") or not near:
            kept.append(row)
            continue
        marked = [False] * len(mine)
        for o in near:
            theirs = _tokens(o.get("text"))
            for block in difflib.SequenceMatcher(None, mine, theirs, autojunk=False).get_matching_blocks():
                size, n = block.size, len(mine)
                if size < 1:
                    continue
                if not _same_moment(a, b, n, block.a, size, float(o["s"]), float(o["e"]), len(theirs), block.b):
                    continue                              # the call said these words at another moment
                whole = n <= 4 and size == n
                counts = size >= 4 or (size >= 3 and size / n >= 0.6) or whole
                if counts and block.a == 0 and size < 6 and float(o["s"]) > a + 1.0:
                    counts = False                       # the call said it after the user began: not what they heard
                if counts:
                    for i in range(block.a, block.a + size):
                        marked[i] = True
        theirs_all = [t for o in near for t in _tokens(o.get("text"))]
        if not any(marked):
            if len(mine) >= 6 and _garbled_copy(mine, theirs_all):
                continue
            kept.append(row)
            continue
        pieces, run = [], []
        for i, gone in enumerate(marked + [True]):
            if not gone:
                run.append(i)
            elif run:
                pieces.append(run)
                run = []
        if sum(1 for run in pieces for i in run if _is_content(mine[i])) < 2:
            continue
        span = max(b - a, 0.1)
        for run in pieces:
            if not any(_is_content(mine[i]) for i in run):
                continue
            if len(run) >= 6 and _garbled_copy([mine[i] for i in run], theirs_all):
                continue
            ks = sorted({owner[i] for i in run})
            kept.append(dict(row, text=" ".join(words[k] for k in ks), s=a + span * run[0] / len(mine),
                             e=a + span * (run[-1] + 1) / len(mine)))
    return kept


# --- 3. names: only from evidence --------------------------------------------------------------------------------

_NOT_NAMES = set("""a about actually after again all alright also and another any anyway anyways are as at back basically
because before better but by call can cool could day definitely do does done else even every everyone everybody exactly
fine folks for friday from get go good great guys hello hey hi how i if in is it its just let like look maybe me
monday more most my no nope not now of oh ok okay on one only or other our please perfect probably quick right saturday
see she should so some something sorry sounds sunday sure thank thanks that the their then there these they thing this
those thursday today tomorrow tuesday up us very wait we wednesday well what when where which while who why will with
would yeah yep yes yesterday you your hmm mm uh um team everyone he be an am to ah as at by hi""".split())

_LEAD = r"(?:(?:ok|okay|so|hey|hi|hello|and|now|alright|right|yes|yeah|well|sorry|thanks|thank you|cool|great)[,.!]?\s+){0,2}"
_NAME = r"([A-Z][a-z]{1,14})"
_CALL_START = re.compile(r"(?:^|[.?!]\s+)" + _LEAD + _NAME + r"\s*[,?!:]")
_CALL_END = re.compile(r",\s*" + _NAME + r"\s*[?.!]?\s*$")
_INTRO_STRONG = re.compile(r"\b(?:my name is|this is|name'?s)\s+" + _NAME + r"(?=[\s,.!?]|$)")
_INTRO_I_AM = re.compile(r"(?:^|[.?!]\s+)" + _LEAD + r"(?:i am|i'm|i’m)\s+" + _NAME + r"\s*(?:[,.!?]|$|here\b|from\b)",
                         re.IGNORECASE)
_ANSWER_WINDOW = 10.0       # seconds: the voice that answers a call by name speaks within this long of it


def _first(name: str) -> str:
    return " ".join(str(name or "").split()).split(" ")[0].casefold() if name else ""


def _calls(text: str) -> list[str]:
    """Names a turn calls ("Sam, can you ...?", "... right, Sam?"), in the order they appear. Only a capitalised word
    followed by a comma at the start of a sentence, or a name ending the turn after a comma."""
    out = []
    for m in _CALL_START.finditer(text or ""):
        out.append(m.group(1))
    m = _CALL_END.search(text or "")
    if m and m.group(1) not in out:
        out.append(m.group(1))
    return [n for n in out if n.casefold() not in _NOT_NAMES]


def _intros(text: str) -> list[tuple[str, float]]:
    """"My name is Sam", "this is Sam ...", "I'm Sam": only near the start of a turn."""
    out = [(m.group(1), 0.8) for m in _INTRO_STRONG.finditer(text or "")
           if m.group(1)[0].isupper() and m.start() <= 40]
    for m in _INTRO_I_AM.finditer(text or ""):
        name = m.group(1)
        if name[0].isupper() and name.casefold() not in _NOT_NAMES and len(text.split()) <= 14 and m.start() <= 40:
            out.append((name, 0.7))
    return [(n, c) for n, c in out if n.casefold() not in _NOT_NAMES]


def turns_of(you, others, gap: float = 2.0) -> list[dict]:
    """Rows of both tracks as turns in time order: {"who": "You" | voice number | None, "s", "e", "text"}; a speaker's
    rows less than `gap` apart are one turn."""
    rows = [("You", r) for r in you] + [(r.get("voice"), r) for r in others]
    rows.sort(key=lambda x: float(x[1]["s"]))
    out: list[dict] = []
    for who, r in rows:
        s, e = float(r["s"]), float(r.get("e") or r["s"])
        if out and out[-1]["who"] == who and who is not None and s - out[-1]["e"] <= gap:
            out[-1]["e"] = max(out[-1]["e"], e)
            out[-1]["text"] += " " + str(r.get("text", ""))
        else:
            out.append({"who": who, "s": s, "e": e, "text": str(r.get("text", ""))})
    return out


def talk_evidence(turns, attendees=(), me: str = "") -> dict[tuple[int, str], list[tuple[float, str]]]:
    """{(voice, name): [(confidence, how)]} from what people say: introductions, and a name called followed by another
    voice answering. The voice that ANSWERS a call by name is that name - never the one who asked. Names that are
    ordinary words or the user's own are ignored; a name must be called as a name more often than it opens an
    ordinary sentence."""
    mine = _first(me)
    guests = {_first(a): a for a in attendees if _first(a)}
    calls: dict[str, int] = {}
    plain: dict[str, int] = {}
    for t in turns:
        for n in _calls(t["text"]):
            calls[n.casefold()] = calls.get(n.casefold(), 0) + 1
        for m in re.finditer(r"(?:^|[.?!]\s+)([A-Z][a-z]{1,14})\s+(?![,?!:])\w", t["text"]):
            plain[m.group(1).casefold()] = plain.get(m.group(1).casefold(), 0) + 1

    def real(name: str) -> bool:
        low = name.casefold()
        if low in _NOT_NAMES or low == mine or low == "mint":
            return False
        return low in guests or calls.get(low, 0) > plain.get(low, 0)

    votes: dict[tuple[int, str], int] = {}
    out: dict[tuple[int, str], list[tuple[float, str]]] = {}
    seen: dict[int, int] = {}
    for k, t in enumerate(turns):
        who = t["who"]
        if isinstance(who, int):
            seen[who] = seen.get(who, 0) + 1
            for name, conf in (_intros(t["text"]) if seen[who] <= 3 else []):      # people introduce themselves early
                if real(name) or name.casefold() in guests:
                    out.setdefault((who, name.casefold()), []).append((conf, "said who they are"))
        for name in _calls(t["text"]):
            if not real(name):
                continue
            for nxt in turns[k + 1:k + 3]:
                if nxt["s"] - t["e"] > _ANSWER_WINDOW:
                    break
                if nxt["who"] == who or nxt["who"] is None:
                    continue
                if nxt["who"] == "You":
                    break                                    # the user answered: that is the user, not a voice
                votes[(nxt["who"], name.casefold())] = votes.get((nxt["who"], name.casefold()), 0) + 1
                break
    by_name: dict[str, int] = {}
    by_voice: dict[int, int] = {}
    for (v, n), c in votes.items():
        by_name[n] = by_name.get(n, 0) + c
        by_voice[v] = by_voice.get(v, 0) + c
    for (v, n), c in votes.items():
        base = {1: 0.4, 2: 0.65, 3: 0.8}.get(c, 0.9)
        if n in guests:
            base = min(0.95, base + 0.2)
        share = (c / by_name[n]) * (c / by_voice[v])         # the answers all come from one voice, one name each
        out.setdefault((v, n), []).append((round(base * share, 3), f"answered when called ({c}x)"))
    return out


def active_evidence(spans: dict[int, list[tuple[float, float]]], timeline, offsets=None) \
        -> tuple[dict[tuple[int, str], list[tuple[float, str]]], float]:
    """{(voice, name): [(confidence, "the call showed them speaking")]} and the clock offset used. `timeline`:
    [(start, end, names speaking)] from meeting_active (the call window's own speaking indicator). A name fits a
    voice when most of the voice's talk lines up with that name speaking AND most of the name's speaking time
    lines up with that voice (so a broken or mixed-up indicator proves nothing). The offset (seconds the
    indicator lags or leads the audio) is the one under which the best matches add up to the most."""
    if not timeline or not spans:
        return {}, 0.0
    names: dict[str, list[tuple[float, float]]] = {}
    for a, b, who in timeline:
        for n in who:
            names.setdefault(n, []).append((float(a), float(b)))
    if not names:
        return {}, 0.0
    cover = (min(float(a) for a, _b, _w in timeline), max(float(b) for _a, b, _w in timeline))
    offsets = offsets if offsets is not None else [x / 2 for x in range(-6, 7)]

    def overlap(xs, ys, shift):
        total, j = 0.0, 0
        for a, b in xs:
            a, b = a + shift, b + shift
            while j < len(ys) and ys[j][1] <= a:
                j += 1
            k = j
            while k < len(ys) and ys[k][0] < b:
                total += min(b, ys[k][1]) - max(a, ys[k][0])
                k += 1
        return total

    ordered = {n: sorted(v) for n, v in names.items()}
    best_score, best = -1.0, ({}, 0.0)
    for shift in offsets:
        table: dict[tuple[int, str], float] = {}
        for v, vs in spans.items():
            inside = sorted((max(a, cover[0] - shift), min(b, cover[1] - shift)) for a, b in vs
                            if b > cover[0] - shift and a < cover[1] - shift)
            for n, ts in ordered.items():
                table[(v, n)] = overlap(inside, ts, shift)
        score = sum(max([table[(v, n)] for n in ordered] or [0.0]) for v in spans)
        if score > best_score + 1e-9:
            best_score, best = score, (table, shift)
    table, shift = best
    spoke = {v: sum(min(b, cover[1] - shift) - max(a, cover[0] - shift) for a, b in vs
                    if b > cover[0] - shift and a < cover[1] - shift) for v, vs in spans.items()}
    active = {n: sum(b - a for a, b in ts) for n, ts in ordered.items()}
    out: dict[tuple[int, str], list[tuple[float, str]]] = {}
    for (v, n), seconds in table.items():
        if seconds < 5.0 or spoke.get(v, 0) < 8.0 or active.get(n, 0) < 5.0:
            continue
        strength = min(seconds / spoke[v], seconds / active[n])
        conf = min(0.95, strength * 1.25)
        if conf >= 0.3:
            out.setdefault((v, n), []).append((round(conf, 3), "the call showed them speaking"))
    return out, shift


def calendar_evidence(voice_seconds: dict[int, float], attendees=(), me: str = "") -> \
        dict[tuple[int, str], list[tuple[float, str]]]:
    """A call of two (the calendar lists one guest besides the user) with one voice on the call track that has real
    speech: that voice is the guest."""
    guests = [a for a in attendees if _first(a) and _first(a) != _first(me)]
    real = [v for v, s in voice_seconds.items() if s >= 10.0]
    if len(guests) == 1 and len(real) == 1:
        return {(real[0], guests[0].casefold()): [(0.85, "the only guest on the calendar")]}
    return {}


def decide(evidence, margin: float = 0.25, floor: float = CONFIDENT) -> dict[int, dict]:
    """{voice: {"name", "confidence", "how"}} for the voices a name is proven for. Sources of evidence add up (1 - the
    product of what each leaves in doubt); a voice keeps its best name only when it beats the next by `margin`, and
    a name goes to one voice only (two voices with it, no clear winner: neither)."""
    combined: dict[int, dict[str, tuple[float, str]]] = {}
    for (voice, name), items in evidence.items():
        doubt = 1.0
        for conf, _how in items:
            doubt *= 1.0 - max(0.0, min(0.99, conf))
        how = max(items, key=lambda x: x[0])[1]
        combined.setdefault(voice, {})[name] = (round(1.0 - doubt, 3), how)
    chosen: dict[int, tuple[str, float, str]] = {}
    for voice, names in combined.items():
        ranked = sorted(names.items(), key=lambda kv: -kv[1][0])
        top = ranked[0]
        second = ranked[1][1][0] if len(ranked) > 1 else 0.0
        if top[1][0] >= floor and top[1][0] - second >= margin:
            chosen[voice] = (top[0], top[1][0], top[1][1])
    owners: dict[str, list[int]] = {}
    for voice, (name, _c, _h) in chosen.items():
        owners.setdefault(name, []).append(voice)
    out: dict[int, dict] = {}
    for name, voices in owners.items():
        voices.sort(key=lambda v: -chosen[v][1])
        if len(voices) > 1 and chosen[voices[0]][1] - chosen[voices[1]][1] < margin:
            continue
        v = voices[0]
        out[v] = {"name": name, "confidence": chosen[v][1], "how": chosen[v][2]}
    return out


def display_name(name: str, attendees=()) -> str:
    """The evidence's lower-case name as it is written: the invitee's own spelling (full name when only one
    invitee has that first name), else capitalised."""
    low = " ".join(str(name).split()).casefold()
    for a in attendees:
        if " ".join(a.split()).casefold() == low:
            return " ".join(a.split())
    hits = [a for a in attendees if _first(a) == low.split(" ")[0]]
    if len(hits) == 1:
        return " ".join(hits[0].split())
    return " ".join(w.capitalize() for w in low.split())


# --- putting it together -------------------------------------------------------------------------------------------

MIN_VOICE = 6.0             # seconds: a voice with less speech than this is not numbered (its lines stay "Others")


def voice_label(number: int) -> str:
    return f"Others ({number})"


def _group_bounded(items, link: float, hard: bool) -> dict[int, int]:
    """`group_voices` for every piece with a voiceprint, in bounded time: grouping is cubic in the pieces, so a recording
    with more than MAX_ROWS of them is grouped on MAX_ROWS pieces spread evenly over the whole recording (a person who
    joins late is in the sample), and every other piece joins the group whose centre it is closest to, when it is
    at least `link` close (otherwise it is left for `place_rest`). Up to MAX_ROWS pieces: exactly `group_voices`."""
    have = [i for i, it in enumerate(items) if it.get("vec") is not None]
    if len(have) <= MAX_ROWS:
        return group_voices(items, link=link, hard=hard) if have else {}
    import numpy as np
    pick = sorted({have[round(k * (len(have) - 1) / (MAX_ROWS - 1))] for k in range(MAX_ROWS)})
    grouped = group_voices([items[i] for i in pick], link=link, hard=hard)
    assigned = {pick[k]: g for k, g in grouped.items()}
    sums: dict[int, "np.ndarray"] = {}
    for i, g in assigned.items():
        v = np.asarray(items[i]["vec"], dtype=np.float64)
        v = v / (np.linalg.norm(v) or 1.0)
        sums[g] = sums.get(g, 0) + v * max(0.1, items[i]["seconds"])
    groups = sorted(sums)
    centres = np.vstack([sums[g] / (np.linalg.norm(sums[g]) or 1.0) for g in groups])
    rest = [i for i in have if i not in assigned]
    if rest:
        vecs = np.vstack([np.asarray(items[i]["vec"], dtype=np.float64) for i in rest])
        vecs /= np.linalg.norm(vecs, axis=1, keepdims=True).clip(1e-9)
        sim = vecs @ centres.T
        for row, i in enumerate(rest):
            k = int(np.argmax(sim[row]))
            if sim[row, k] >= link:
                assigned[i] = groups[k]
    return assigned


def _group_rows(rows, embed, hard: bool, link: float):
    """In-person meetings only (a call is grouped inside `attribute`, exactly as before). Sort rows by time and
    group them into voices by voiceprint. Sets row["voice"] (1, 2, ... by first appearance, or None for a piece that is
    nobody's). -> (items, voice_of {row index: group}, number {group: voice number})."""
    rows.sort(key=lambda r: float(r["s"]))
    fill_ends(rows)
    items = []
    for row in rows:
        seconds = max(0.0, float(row["e"]) - float(row["s"]))
        usable = not str(row.get("text", "")).startswith("[") and not row.get("failed")
        label = row.get("label")
        if label is None and row.get("who") and not str(row["who"]).startswith("Others"):
            label = str(row["who"]).casefold()
        vec = embed(row) if (embed is not None and usable and seconds >= MIN_PIECE) else None
        items.append({"seconds": seconds, "vec": vec, "label": label, "scope": row.get("piece", 0) if hard else 0})
    assigned = _group_bounded(items, link, hard)
    voice_of: dict[int, int | None] = dict(assigned)
    voice_of.update(place_rest(items, assigned))
    # numbered by first appearance; a voice with too little speech is nobody
    seconds_of: dict[int, float] = {}
    for i, v in voice_of.items():
        if v is not None:
            seconds_of[v] = seconds_of.get(v, 0.0) + items[i]["seconds"]
    order: list[int] = []
    for i in range(len(rows)):
        v = voice_of.get(i)
        if v is not None and seconds_of.get(v, 0.0) >= MIN_VOICE and v not in order:
            order.append(v)
    number = {v: n + 1 for n, v in enumerate(order)}
    for i, row in enumerate(rows):
        v = voice_of.get(i)
        row["voice"] = number.get(v) if v is not None else None
    return items, voice_of, number


def attribute(you, others, embed=None, timeline=None, attendees=(), me: str = "", known=None, hard: bool = False,
              link: float = LINK) -> list[dict]:
    """Give every call-track row (`others`, each {"s", "e"?, "text", "who", "label"?, "piece"?}) its "voice" (1, 2, ...
    by who speaks first, or None) and its "speaker" ("Others (2)", or a proven name, or "Others"). Rows are changed
    in place. -> the voices: [{"number", "label", "name", "confidence", "how", "seconds", "first"}].
    `embed(row)` -> the row's unit voiceprint or None; `known(centroids)` -> {voice: (name, confidence)} for voices
    Mint has heard before; `timeline` is the call's speaking indicator."""
    others.sort(key=lambda r: float(r["s"]))
    fill_ends(others)
    items = []
    for row in others:
        seconds = max(0.0, float(row["e"]) - float(row["s"]))
        usable = not str(row.get("text", "")).startswith("[") and not row.get("failed")
        label = row.get("label")
        if label is None and row.get("who") and not str(row["who"]).startswith("Others"):
            label = str(row["who"]).casefold()
        vec = embed(row) if (embed is not None and usable and seconds >= MIN_PIECE) else None
        items.append({"seconds": seconds, "vec": vec, "label": label, "scope": row.get("piece", 0) if hard else 0})
    assigned = group_voices(items, link=link, hard=hard) if any(i["vec"] is not None for i in items) else {}
    voice_of: dict[int, int | None] = dict(assigned)
    voice_of.update(place_rest(items, assigned))
    # numbered by first appearance; a voice with too little speech is nobody
    seconds_of: dict[int, float] = {}
    for i, v in voice_of.items():
        if v is not None:
            seconds_of[v] = seconds_of.get(v, 0.0) + items[i]["seconds"]
    order: list[int] = []
    for i in range(len(others)):
        v = voice_of.get(i)
        if v is not None and seconds_of.get(v, 0.0) >= MIN_VOICE and v not in order:
            order.append(v)
    number = {v: n + 1 for n, v in enumerate(order)}
    for i, row in enumerate(others):
        v = voice_of.get(i)
        row["voice"] = number.get(v) if v is not None else None
    spans: dict[int, list[tuple[float, float]]] = {}
    for row in others:
        if row["voice"] is not None:
            spans.setdefault(row["voice"], []).append((float(row["s"]), float(row["e"])))
    seconds = {n: sum(b - a for a, b in s) for n, s in spans.items()}
    guests = [a for a in attendees if _first(a)]
    evidence: dict[tuple[int, str], list[tuple[float, str]]] = {}

    def add(found):
        for key, rows in found.items():
            evidence.setdefault(key, []).extend(rows)
    add(talk_evidence(turns_of(you, others), guests, me))
    if timeline:
        found, _shift = active_evidence(spans, timeline)
        add({(v, _first(n) if _first(n) in {_first(g) for g in guests} else n.casefold()): c
             for (v, n), c in found.items()})
    add(calendar_evidence(seconds, guests, me))
    if known is not None and order:
        centroids = _centroids(items, voice_of, number)
        try:
            for v, (name, conf) in (known(centroids) or {}).items():
                evidence.setdefault((v, name.casefold()), []).append((conf, "a voice Mint knows"))
        except Exception:
            log.info("known voices", exc_info=True)
    for row in others:                                        # a name the transcriber heard in the clip: a hint only
        who = str(row.get("who") or "")
        if row["voice"] is not None and who and not re.fullmatch(r"(?:Speaker|Voice|Others)\s*\(?\d*\)?", who, re.I) \
                and who.casefold() not in ("you", "user"):
            evidence.setdefault((row["voice"], who.casefold()), []).append((0.12, "heard in the clip"))
    # names that are the user's: never a voice of the call
    mine = _first(me)
    evidence = {k: v for k, v in evidence.items() if not (mine and _first(k[1]) == mine)}
    decided = decide(evidence)
    voices = []
    for v, n in sorted(number.items(), key=lambda kv: kv[1]):
        pick = decided.get(n)
        entry = {"number": n, "label": voice_label(n), "name": display_name(pick["name"], guests) if pick else None,
                 "confidence": pick["confidence"] if pick else 0.0, "how": pick["how"] if pick else "",
                 "seconds": round(seconds.get(n, 0.0), 1),
                 "first": round(min((a for a, _b in spans.get(n, [(0.0, 0.0)])), default=0.0), 1)}
        voices.append(entry)
    by_number = {e["number"]: e for e in voices}
    for row in others:
        e = by_number.get(row["voice"]) if row["voice"] is not None else None
        row["speaker"] = (e["name"] or e["label"]) if e else "Others"
    return voices


def _centroids(items, voice_of, number) -> dict[int, list[float]]:
    import numpy as np
    sums: dict[int, "np.ndarray"] = {}
    for i, it in enumerate(items):
        v = voice_of.get(i)
        if v is None or it["vec"] is None or v not in number:
            continue
        vec = np.asarray(it["vec"], dtype=np.float64) * max(0.1, it["seconds"])
        sums[number[v]] = sums.get(number[v], 0) + vec
    return {n: [float(x) for x in s / (np.linalg.norm(s) or 1.0)] for n, s in sums.items()}


# --- in-person meetings: several voices on the microphone track ---------------------------------------------------
# Adapted from the policy of yogurt (MIT, frigadehq/yogurt, app/src/shared/micVoice.ts and app/src/main/voices/index.ts):
# voices are numbered on the microphone only for a room heard on one microphone, never during a call.

ROOM_SHARE = 0.10           # under this share of the words from the call track, nobody was on a call: a room
YOU_MATCH = 0.45            # a voice this close to the user's voiceprint (cosine) can be the user ...
YOU_MARGIN = 0.10           # ... when it is this much closer than every different voice
SAME_PERSON = 0.30          # two voices this alike (cosine), both close to the user's print, are the user in two pieces
OVERLAP_SHARE = 0.30        # ... or when this share of its speech is at the same time as the user's own lines
CLEAR_GAP = 0.10            # a voice is numbered as another person only when it scores under this against the user's print
PROBE_ROWS = 8              # lines spread over the meeting embedded first: all one voice means nothing to number
MIN_ROOM_ROWS = 4           # fewer lines (of MIN_PIECE seconds or more) than this are never told apart


def is_room(folder) -> bool:
    """Was this meeting told apart as an in-person meeting (meta.json "room", which the notes worker sets and clears
    on every run)? Only then are the "Person (n)" labels Mint's own and not somebody's name: with the switch off,
    an old speakers.json from an earlier run does not make them labels."""
    try:
        meta = json.loads((Path(folder) / "meta.json").read_text())
        return bool(isinstance(meta, dict) and meta.get("room"))
    except (OSError, ValueError):
        return False


def person_label(number: int) -> str:
    return f"Person ({number})"


def _word_count(rows) -> int:
    return sum(len(str(r.get("text", "")).split()) for r in rows if not r.get("failed")
               and not str(r.get("text", "")).startswith("["))


def in_room(you, others) -> bool:
    """True when the meeting was in person: the microphone track has words and under ROOM_SHARE of all the words came
    from the call track. A call is never numbered on the microphone: there the mic is the user and the call app's
    track holds the others."""
    mine, theirs = _word_count(you), _word_count(others)
    return mine > 0 and theirs < (mine + theirs) * ROOM_SHARE


def _unit(v):
    import numpy as np
    v = np.asarray(v, dtype=np.float64)
    return v / (np.linalg.norm(v) or 1.0)


def pick_mine(centroids: dict[int, list[float]], prints) -> set[int] | None:
    """Which voices (numbers) are the user's, from the voiceprints Mint has of them (`prints`: the voice lock's). The
    closest voice, when it is close enough (YOU_MATCH), plus every other voice that is also close to the print and
    sounds like that one (SAME_PERSON): one person split into two voices is still one person. -> the set (empty when no
    voice sounds like the user, or Mint has no voiceprint), or None when another, different voice is just as close:
    two people sound like the user and nobody can be called "You"."""
    prints = [_unit(p) for p in prints if p is not None]
    if not prints or not centroids:
        return set()
    units = {n: _unit(c) for n, c in centroids.items()}
    scored = sorted(((max(float(u @ p) for p in prints), n) for n, u in units.items()), reverse=True)
    best, first = scored[0]
    if best < YOU_MATCH:
        return set()
    mine = {first}
    for score, n in scored[1:]:
        if float(units[n] @ units[first]) >= SAME_PERSON and score >= YOU_MATCH:
            mine.add(n)
        elif score > best - YOU_MARGIN:
            return None                                     # a different voice just as close
    return mine


def attribute_room(you, embed=None, prints=(), link: float = LINK) -> list[dict] | None:
    """Tell the voices on the microphone track apart (the same voiceprints and grouping as the call's). `you`: the
    microphone's rows; `prints`: the user's voiceprints. Main labels every mic line "You", and this is never worse
    for the user's own words: without a voiceprint of the user, when it is unsure who the user is, or with fewer than
    two voices, nothing changes (None).
    Otherwise every row gets its "speaker": "You" for the user's voice (a person split into two voices counts once)
    and for any line that may be theirs (too short or too quiet to tell: it scores against the user's voiceprint
    directly), "Person (1)", "Person (2)" ... (by who speaks first) for the other voices (and only when each clearly is not the user), never a bare
    "Person". -> the numbered voices [{"number", "label", "name", "confidence", "how", "seconds", "first", "room"}], rows changed in place."""
    prints = [_unit(p) for p in prints if p is not None]
    if not prints:
        return None
    you.sort(key=lambda r: float(r["s"]))
    view = [dict(r, who="", label=None) for r in you]      # (no diarizer on this track: only voiceprints group)
    items, voice_of, number = _group_rows(view, embed, False, link)
    cents = {n: _unit(c) for n, c in _centroids(items, voice_of, number).items()}
    mine = pick_mine(cents, prints)
    if mine is None:
        return None
    score = [None if it["vec"] is None else max(float(_unit(it["vec"]) @ p) for p in prints) for it in items]
    if not mine:
        return None                                        # the user's voice is not among the voices: never guess
    # another person only with a clear gap: a voice that scores 0.10 or more against the user's print might be the user
    # (far from the mic, a noisy channel) unless it talks at the same time as the user's own lines (two people)
    mine_spans = [(float(view[i]["s"]), float(view[i]["e"])) for i, r in enumerate(view) if r["voice"] in mine]
    for n, c in cents.items():
        if n in mine or max(float(c @ p) for p in prints) < CLEAR_GAP:
            continue
        spans_n = [(float(r["s"]), float(r["e"])) for r in view if r["voice"] == n]
        together = sum(max(0.0, min(b, d) - max(a, c_)) for a, b in spans_n for c_, d in mine_spans)
        if together < OVERLAP_SHARE * sum(b - a for a, b in spans_n):
            return None                                    # (one overlapping pair of lines proves nothing)
    voice = [row["voice"] for row in view]
    me = [False] * len(view)
    for i, v in enumerate(voice):
        if v in mine:
            me[i] = True
        elif score[i] is not None and score[i] >= YOU_MATCH and \
                (v is None or score[i] > float(_unit(items[i]["vec"]) @ cents[v])):
            me[i], voice[i] = True, None                   # (this line sounds more like the user than like its voice)
    order = []
    for i, v in enumerate(voice):
        if v is not None and not me[i] and v not in order:
            order.append(v)
    if not order:
        return None                                        # nobody but the user
    person = {v: n + 1 for n, v in enumerate(order)}
    speaker: list[str] = []
    for i, v in enumerate(voice):
        if me[i]:
            speaker.append("You")
        elif v is not None:
            speaker.append(person_label(person[v]))
        else:
            speaker.append("You")                          # no voice of its own: main's "You", never a bare "Person"
    spans: dict[int, list[tuple[float, float]]] = {}
    for row, seen, v, who, mine_ in zip(you, view, voice, speaker, me):
        row["voice"], row["speaker"] = (None if mine_ else v), who
        if v is not None and not mine_:
            spans.setdefault(person[v], []).append((float(seen["s"]), float(seen["e"])))
    return [{"number": n, "label": person_label(n), "name": None, "confidence": 0.0, "how": "",
             "seconds": round(sum(b - a for a, b in sp), 1), "first": round(min(a for a, _b in sp), 1), "room": True}
            for n, sp in sorted(spans.items())]


# --- the folder: speakers.json, a correction ---------------------------------------------------------------------------

def path(folder) -> Path:
    return Path(folder) / FILE


def load(folder) -> dict:
    try:
        data = json.loads(path(folder).read_text())
        return data if isinstance(data, dict) and isinstance(data.get("voices"), list) and data["voices"] else {}
    except (OSError, ValueError):
        return {}


def save(folder, voices: list[dict], **extra) -> None:
    """speakers.json (private, atomic): the voices of this call and how each name was proven."""
    data = {"version": 1, "stable": True, "voices": voices, **extra}
    target = path(folder)
    tmp = target.with_name(f"{FILE}.{os.getpid()}.{threading.get_ident()}.tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(json.dumps(data, indent=1))
    tmp.replace(target)


def unnamed(folder) -> list[dict]:
    """The voices of a meeting that have no name yet (for the "who is this?" question), with a line each said."""
    data = load(folder)
    out = []
    lines = _transcript_lines(folder)
    for v in data.get("voices", []):
        if v.get("name") or float(v.get("seconds") or 0) < MIN_VOICE:
            continue
        sample = next((t for _s, who, t in lines if who == v["label"]), "")
        out.append({"label": v["label"], "seconds": v.get("seconds"), "first": v.get("first"),
                    "sample": " ".join(sample.split()[:14])})
    return out


_TURN = re.compile(r"^\[(\d+:\d{2}(?::\d{2})?)\] \*\*(.+?):\*\* (.*)$")


def _transcript_lines(folder) -> list[tuple[int, str, str]]:
    try:
        text = (Path(folder) / "transcript.md").read_text()
    except OSError:
        return []
    out = []
    for i, line in enumerate(text.split("\n")):
        m = _TURN.match(line)
        if m:
            out.append((i, m.group(2), m.group(3)))
    return out


def _replace_atomic(target: Path, text: str) -> None:
    tmp = target.with_name(f"{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text)
    tmp.replace(target)


def _write_all(writes: list[tuple[Path, str]]) -> None:
    """Write every file next to its place first, then move them all in: when anything fails none is changed."""
    tmps: list[tuple[Path, Path]] = []
    try:
        for target, text in writes:
            tmp = target.with_name(f"{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
            tmp.write_text(text)
            tmps.append((tmp, target))
        done: list[tuple[Path, str]] = []
        try:
            for tmp, target in tmps:
                previous = target.read_text() if target.exists() else None
                tmp.replace(target)
                done.append((target, previous))
        except OSError:
            for target, previous in done:                  # put back what was already moved in
                if previous is not None:
                    target.write_text(previous)
            raise
    finally:
        for tmp, _target in tmps:
            tmp.unlink(missing_ok=True)


def rename_voice(folder, speaker: str, name: str) -> dict:
    """The user says who a voice is ("Others (2)" is Sam): every line of that voice in transcript.md, the notes'
    mentions of the label, the tasks that were that voice's, and speakers.json (confidence 1, "you said so").
    `speaker` is the label ("Others (2)", "Speaker 2") or a name given before (correcting one). -> {"ok", "lines",
    "tasks", "message"}."""
    folder = Path(folder)
    name = " ".join(str(name or "").split())[:40]
    room = is_room(folder)                              # ("Person (n)" is a label only in an in-person meeting)
    if not name or re.fullmatch(r"(?:others|speaker|voice|you|me|unknown|someone" + ("|person" if room else "")
                                + r")(?:\s*\(?\d+\)?)?", name, re.I):
        return {"ok": False, "lines": 0, "tasks": 0, "message": "I need the person's real name."}
    data = load(folder)
    voices = data.get("voices", [])
    want = " ".join(str(speaker or "").split()).casefold()
    digits = re.search(r"(\d+)", want)
    voice = next((v for v in voices if want in (str(v.get("label", "")).casefold(), str(v.get("name") or "").casefold())),
                 None)
    if voice is None and digits and re.match(r"(?:others|speaker|voice" + ("|person" if room else "") + ")", want):
        room = want.startswith("person")                    # ("Person 2" is a voice of the room, "Speaker 2" a call's)
        voice = next((v for v in voices if v.get("number") == int(digits.group(1)) and bool(v.get("room")) == room), None)
    if voice is None:
        return {"ok": False, "lines": 0, "tasks": 0, "message": f"No voice called \"{speaker}\" in this meeting."}
    old = voice.get("name") or voice["label"]
    taken = next((v for v in voices if v is not voice and str(v.get("name") or "").casefold() == name.casefold()), None)
    path_ = folder / "transcript.md"
    try:
        text = path_.read_text()
    except OSError:
        return {"ok": False, "lines": 0, "tasks": 0, "message": "This meeting has no transcript."}
    lines, count = text.split("\n"), 0
    olds = {voice["label"].casefold(), old.casefold()}
    if taken is not None:                                   # the same person under two numbers: one voice now
        olds.add(taken["label"].casefold())
        olds.add(str(taken.get("name") or "").casefold())
    for i, line in enumerate(lines):
        m = _TURN.match(line)
        if m and m.group(2).casefold() in olds:
            lines[i] = f"[{m.group(1)}] **{name}:** {m.group(3)}"
            count += 1
    # every substitution first, every write after: a failure leaves no file half changed
    notes = folder / "notes.md"
    try:
        body = notes.read_text()
    except OSError:
        body = None
    if body is not None:
        old_names = {x for x in (voice.get("name"), taken.get("name") if taken else None) if x and x != name}
        for label in {voice["label"], taken["label"] if taken else voice["label"]}:
            body = re.sub(re.escape(label) + r"(?!\w)", lambda _m: name, body)       # a label is nobody's word
        for old_name in old_names:       # a name given before: only where it speaks ("**Sam:**", "Sam:" at a line start)
            body = re.sub(r"(?m)^(\s*(?:[-*>]\s*)?(?:\*\*)?)" + re.escape(old_name) + r"((?:\*\*)?\s*:)",
                          lambda m: m.group(1) + name + m.group(2), body)
    writes = [(path_, "\n".join(lines))] + ([(notes, body)] if body is not None else [])
    _write_all(writes)
    tasks = _retarget_tasks(folder, voice["label"], olds, name)
    voice.update(name=name, confidence=1.0, how="you said so")
    if taken is not None:
        taken.update(name=name, confidence=1.0, how="you said so")
    data["voices"] = voices
    try:
        save(folder, voices, **{k: v for k, v in data.items() if k not in ("voices", "version", "stable")})
    except OSError:
        log.info("speakers.json", exc_info=True)
    message = f"{voice['label']} is now {name}: {count} line{'s' if count != 1 else ''}" + \
              (f" and {tasks} task{'s' if tasks != 1 else ''}" if tasks else "") + "."
    return {"ok": True, "lines": count, "tasks": tasks, "message": message}


def _retarget_tasks(folder, label: str, olds: set[str], name: str) -> int:
    """items.json: the tasks that were this voice's ("voice" set when the task was found) get the name; a task
    whose owner was the voice's old name does too."""
    try:
        from mint.tools import meeting_items as items
    except Exception:
        return 0
    changed = 0
    try:
        with items._locked(folder):
            data = items.load(folder)
            for item in data["items"]:
                same_voice = str(item.get("voice") or "").casefold() in olds
                was = str(item.get("owner") or "").casefold()
                if (same_voice and not item.get("owner")) or (was and was in olds):
                    item["owner"] = name
                    changed += 1
            if changed:
                items.save(folder, data)
    except Exception:
        log.info("tasks of a renamed voice", exc_info=True)
        return 0
    return changed


# --- the glue the notes worker uses --------------------------------------------------------------------------------

def _people(meta: dict) -> tuple[list[str], str]:
    """(the calendar's guests without the user, the user's name) from a meeting's meta.json and the settings."""
    guests, me = [], ""
    for p in (meta.get("event") or {}).get("attendees") or []:
        name = " ".join(str(p.get("name") or "").split()) if isinstance(p, dict) else ""
        if not name or "@" in name:
            continue
        if p.get("self"):
            me = me or name
        else:
            guests.append(name)
    if not me:
        try:
            from mint.core import prefs
            me = " ".join(str(prefs.get("user_name") or "").split())
        except Exception:
            me = ""
    return guests, me


class _Embedder:
    """embed(row): the voiceprint (CAM++, the voice lock's model) of the speech in a row's span of the call track."""

    def __init__(self, wav) -> None:
        from mint.tools import meeting_voices as V
        self.V = V
        self.wav = V._open_wav(Path(wav))
        self.frames = self.wav.getnframes()
        self.was_loaded = V._model_loaded()
        self.broken = False                               # no model to be had: not asked for again for every line

    def __call__(self, row):
        V = self.V
        if self.broken:
            return None
        a, b = max(0, int(float(row["s"]) * V.RATE)), min(self.frames, int(float(row["e"]) * V.RATE))
        if b - a < V.RATE * MIN_PIECE:
            return None
        b = min(b, a + int(V.MAX_EMBED_SECONDS * V.RATE))
        audio = V._voiced(V._read_span(self.wav, a, b))
        if audio.size < V.RATE * MIN_PIECE:
            return None
        try:
            return V._embed_audio(audio)
        except Exception as error:
            log.info("voiceprint", exc_info=True)
            from mint.core import extras
            self.broken = isinstance(error, extras.Unavailable)
            return None

    def close(self) -> None:
        try:
            self.wav.close()
        finally:
            self.V._release_model(not self.was_loaded)


class _RoomEmbedder(_Embedder):
    """`_Embedder` for an in-person meeting: it gives up when the model cannot load, or after three pieces in a row fail
    (one bad piece is just that piece), so a broken model is not tried on every line."""

    def __init__(self, wav) -> None:
        super().__init__(wav)
        self.failed = 0                                   # failures in a row

    def __call__(self, row):
        V = self.V
        if self.broken:
            return None
        a, b = max(0, int(float(row["s"]) * V.RATE)), min(self.frames, int(float(row["e"]) * V.RATE))
        if b - a < V.RATE * MIN_PIECE:
            return None
        b = min(b, a + int(V.MAX_EMBED_SECONDS * V.RATE))
        audio = V._voiced(V._read_span(self.wav, a, b))
        if audio.size < V.RATE * MIN_PIECE:
            return None
        try:
            vector = V._embed_audio(audio)
            self.failed = 0
            return vector
        except Exception as error:
            log.info("voiceprint", exc_info=True)
            from mint.core import extras
            self.failed += 1
            if isinstance(error, (ImportError, FileNotFoundError, extras.Unavailable)) or self.failed >= 3:
                self.broken = True
            return None


def _known(centroids):
    """Voices Mint has heard in earlier meetings (meeting_voices' profiles): {voice: (name, confidence)}."""
    from mint.tools import meeting_voices as V
    if not V.enabled():
        return {}
    found = V.match({str(n): c for n, c in centroids.items()})
    return {int(label): (name, 0.85) for label, name in found.items()}


def run(folder, you, others, wav=None, meta: dict | None = None, embed=None) -> list[dict]:
    """Attribute the call-track rows to voices and names (see `attribute`) with everything the meeting folder has:
    the call audio (`wav`), the calendar guests, the speaking timeline, known voices. Failures degrade to fewer
    names, never to wrong ones: the voices are numbered and the rows say "Others (n)"."""
    meta = meta or {}
    guests, me = _people(meta)
    timeline = []
    try:
        from mint.tools import meeting_active
        timeline = meeting_active.read(folder)
    except Exception:
        log.info("speaking timeline", exc_info=True)
    closer = None
    if embed is None and wav is not None:
        try:
            closer = embed = _Embedder(wav)
        except Exception:
            log.info("voiceprints are not available", exc_info=True)
    hard = not any(r.get("label") is not None for r in others)
    try:
        voices = attribute(you, others, embed=embed, timeline=timeline, attendees=guests, me=me, known=_known,
                           hard=hard)
    finally:
        if closer is not None:
            closer.close()
    matched = {v["label"]: v["name"] for v in voices if v.get("name") and v.get("how") == "a voice Mint knows"}
    if matched:                                     # so meeting_voices.learn does not learn its own matches back
        try:
            from mint.tools import meeting_voices
            meeting_voices._state_path(Path(folder)).write_text(json.dumps({"matched": matched}))
        except Exception:
            log.debug("voices.json", exc_info=True)
    return voices


def _my_prints() -> list:
    """The user's voiceprints (the voice lock's two: through voice processing and the plain mic), when trained."""
    out = []
    try:
        from mint.voice import voicelock
        for lock in (voicelock.lock, getattr(voicelock, "plain", None)):
            if lock is not None and getattr(lock, "centroid", None) is not None and not getattr(lock, "broken", ""):
                out.append(lock.centroid)
    except Exception:
        log.info("the user's voiceprint", exc_info=True)
    return out


def _worth_telling_apart(you) -> bool:
    """A few lines, or one person talking, are not a room: checked before the voice model is loaded."""
    fill_ends(you)
    return sum(1 for r in you if float(r["e"]) - float(r["s"]) >= MIN_PIECE and not r.get("failed")) >= MIN_ROOM_ROWS


def run_room(you, wav=None, embed=None, prints=None) -> list[dict] | None:
    """The microphone rows of an in-person meeting get their voices (see `attribute_room`); `wav` is the microphone
    track. Runs once, after the meeting, and only when Mint has a voiceprint of the user, there are enough lines, and a
    small probe spread over the meeting finds more than one voice. -> the voices, or None when it is decided that
    nothing is numbered (every row stays "You"). Raises when something fails (the rows are put back first), so the
    caller can tell "not a room" from "could not tell"."""
    have = _my_prints() if prints is None else prints
    if not have or not _worth_telling_apart(you):
        return None
    closer = None
    if embed is None and wav is not None:
        closer = embed = _RoomEmbedder(wav)
    if embed is None:
        return None
    cache: dict = {}

    def once(row):                                         # (a line embedded by the probe is not embedded again)
        key = (float(row["s"]), str(row.get("text", "")))
        if key not in cache:
            cache[key] = embed(row)
        return cache[key]
    try:
        long = sorted((r for r in you if float(r["e"]) - float(r["s"]) >= MIN_PIECE and not r.get("failed")),
                      key=lambda r: float(r["s"]))
        probe = [long[round(k * (len(long) - 1) / max(1, PROBE_ROWS - 1))] for k in range(min(PROBE_ROWS, len(long)))]
        vecs = [v for v in (once(r) for r in probe) if v is not None]
        if getattr(embed, "broken", False):
            raise RuntimeError("the voice model could not be used")
        if len(vecs) < 2 or min(float(_unit(vecs[0]) @ _unit(v)) for v in vecs[1:]) >= LINK:
            return None                                    # one voice (or nothing to compare): nobody to number
        found = attribute_room(you, embed=once, prints=have)
        if getattr(embed, "broken", False):
            raise RuntimeError("the voice model stopped working")
        return found
    except Exception:
        for r in you:
            r.pop("speaker", None)
            r.pop("voice", None)
        raise
    finally:
        if closer is not None:
            closer.close()
