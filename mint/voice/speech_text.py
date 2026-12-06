# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Tidying what the local speech models hear, the way Handy does (github.com/cjpais/Handy, audio_toolkit/text.rs):

* your words spelled right - a word list ("Brightlane, Ishaan, Rohan") corrects near-misses: each run of 1-3 heard
  words, joined, is compared with each of your words by edit distance (normalised by length) and, when both sound
  alike (Soundex), the distance counts a third as much. Below THRESHOLD it becomes your word, in the casing the
  sentence needs. "Charge B" -> "ChargeBee", "Bright Lane" -> "Brightlane", "Rohen" -> "Rohan".
* filler words - "uh", "hmm"... always; "um", "ah", "eh" only in English (they are words elsewhere). A capital
  that opened a sentence moves to the next word ("Um, so I think" -> "So I think").
* stutters - three or more of the same word in a row become one ("the the the" -> "the"; two are kept).
* spacing, and nothing but punctuation becomes nothing.
* echoes - a model given the word list that just reads it back ("Brightlane Ishaan Rohan") is dropped.
"""

from __future__ import annotations

import re

THRESHOLD = 0.18
# Short words a multi-word match may not end on: matching "Isha at" as "Ishaan" swallowed the "at".
_JOINERS = {"a", "an", "the", "at", "to", "of", "in", "on", "and", "or", "for", "is", "it", "be", "by", "as", "with"}
LONGEST = 50
UNIVERSAL_FILLERS = ("uh", "uhm", "umm", "uhh", "uhhh", "ehh", "ehm", "ahm", "hmm", "hm", "mmm", "хм", "ммм")
LANGUAGE_FILLERS = {"en": ("um", "ah", "eh"), "de": ("äh", "ähm"), "fr": ("euh",)}


def words_from(setting) -> list[str]:
    """The word list setting (comma or newline separated, or a list) -> clean, unique words (Handy's rules: no <>"
    characters, spaces collapsed, at most 50 characters)."""
    raw = setting if isinstance(setting, (list, tuple)) else re.split(r"[,\n]", str(setting or ""))
    out, seen = [], set()
    for item in raw:
        word = " ".join(re.sub(r"[<>\"]", "", str(item)).split())[:LONGEST]       # (O'Brien keeps its ')
        if word and word.lower() not in seen:
            seen.add(word.lower())
            out.append(word)
    return out


def _key(text: str) -> str:
    return "".join(ch for ch in text if ch.isalnum()).lower()


def _fuzzy_ok(key: str) -> bool:
    return bool(key) and key.isascii() and key.isalnum()


def levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


_SOUNDEX = {**dict.fromkeys("bfpv", "1"), **dict.fromkeys("cgjkqsxz", "2"), **dict.fromkeys("dt", "3"),
            "l": "4", **dict.fromkeys("mn", "5"), "r": "6"}


def soundex(word: str) -> str:
    word = word.lower()
    if not word:
        return ""
    code, last = word[0].upper(), _SOUNDEX.get(word[0], "")
    for ch in word[1:]:
        digit = _SOUNDEX.get(ch, "")
        if digit and digit != last:
            code += digit
        if ch not in "hw":
            last = digit
    return (code + "000")[:4]


def _score(candidate: str, key: str) -> float | None:
    longest = max(len(candidate), len(key))
    if not longest or longest > LONGEST:
        return None
    if abs(len(candidate) - len(key)) > max(0.25 * longest, 2.0):
        return None
    score = levenshtein(candidate, key) / longest
    if candidate.isalpha() and key.isalpha() and soundex(candidate) == soundex(key):
        score *= 0.3
    return score


def _case_like(template: str, word: str) -> str:
    letters = [ch for ch in template if ch.isalpha()]
    if letters and all(ch.isupper() for ch in letters) and len(letters) > 1:
        return word.upper()
    if letters and letters[0].isupper():
        return word[:1].upper() + word[1:]
    return word


def _split(token: str) -> tuple[str, str, str]:
    """'"Hello,' -> ('"', 'Hello', ',')"""
    match = re.match(r"^(\W*)(.*?)(\W*)$", token, re.S)
    return (match.group(1), match.group(2), match.group(3)) if match else ("", token, "")


def apply_words(text: str, words: list[str], threshold: float = THRESHOLD) -> str:
    """Near-misses of your words replaced by them (see the module doc). Line by line: the breaks stay."""
    if "\n" in text:
        return "\n".join(apply_words(line, words, threshold) for line in text.split("\n"))
    keyed = []
    for word in words:
        for key in {_key(word), _key(word.replace("&", " and "))}:
            if _fuzzy_ok(key):
                keyed.append((key, word))
    if not keyed or not text.strip():
        return text
    tokens = text.split()
    out, i = [], 0
    while i < len(tokens):
        best = None                                      # (score, -n, word)
        for n in (3, 2, 1):
            group = tokens[i:i + n]
            if len(group) < n:
                continue
            if any(_split(t)[2] for t in group[:-1]):
                continue                                 # never across "B, che"
            candidate = _key("".join(group))
            if not _fuzzy_ok(candidate):
                continue
            # Mint's own rules on top of Handy's: a short word, or a run that starts or ends on a joining word
            # ("at", "the"...), only becomes your word when it is spelled exactly like it - "at" was turning into
            # "AT&T", "Isha at" into "Ishaan" (swallowing the "at"), "at Bright Lane" into "Brightlane".
            exact_only = (len(candidate) <= 3 or (n > 1 and (_key(group[0]) in _JOINERS
                                                              or _key(group[-1]) in _JOINERS)))
            for key, word in keyed:
                score = 0.0 if candidate == key else (None if exact_only else _score(candidate, key))
                if score is None or score >= threshold:
                    continue
                if best is None or (score, -n) < (best[0], best[1]):
                    best = (score, -n, word)
        if best is None:
            out.append(tokens[i])
            i += 1
            continue
        n = -best[1]
        group = tokens[i:i + n]
        prefix, first, _ = _split(group[0])
        suffix = _split(group[-1])[2]
        replacement = best[2]
        if replacement.lower() != replacement or replacement.upper() == replacement:
            styled = replacement                         # your own casing ("Brightlane", "AT&T") wins
            if first.isupper() and len(first) > 1:
                styled = replacement.upper()
        else:
            styled = _case_like(first, replacement)
        out.append(prefix + styled + suffix)
        i += n
    return " ".join(out)


def remove_fillers(text: str, language: str | None = None, extra: list[str] | None = None) -> str:
    fillers = list(UNIVERSAL_FILLERS) + list(LANGUAGE_FILLERS.get((language or "").split("-")[0].lower(), ()))
    fillers += [w for w in (extra or []) if w.strip()]
    for filler in fillers:
        # Whole words only - never inside "uh-huh" or "um-brella" (audit, Dec 2026) - with the comma after it.
        pattern = re.compile(r"(?i)(?<![\w-])" + re.escape(filler) + r"(?![\w-]),?[ \t]*")
        while True:
            match = pattern.search(text)
            if not match:
                break
            prefix, rest = text[: match.start()], text[match.end():]
            stripped = prefix.rstrip(" \t")
            opened = (not stripped or stripped[-1] in ".!?…\n") and match.group(0)[:1].isupper()
            own_comma = match.group(0).rstrip(" \t").endswith(",")
            if (rest[:1] in (".", "!", "?") or not rest.strip(" \t") or (rest[:1] == "\n" and not own_comma)) \
                    and stripped.endswith(","):
                prefix = stripped[:-1]                   # "I think so, um." -> "I think so." ("..., uh" too)
            elif rest[:1] == "\n" and (not stripped or stripped.endswith("\n")):
                rest = rest[1:]                          # a filler on a line of its own: no empty line left
            elif rest[:1] == "." and (not stripped or stripped[-1] in ".!?…\n"):
                rest = rest[1:].lstrip(" \t")           # "Um. Okay" -> "Okay"
            if opened:
                rest = re.sub(r"[A-Za-zÀ-ÿ]", lambda m: m.group(0).upper(), rest, count=1)
            text = prefix + rest
    return text


def collapse_stutters(text: str) -> str:
    """Three or more of the same word in a row -> one (line breaks kept)."""
    lines = []
    for line in text.split("\n"):
        tokens = line.split()
        out = []
        i = 0
        while i < len(tokens):
            j = i
            while j + 1 < len(tokens) and tokens[j + 1].isalpha() and tokens[i].isalpha() \
                    and tokens[j + 1].lower() == tokens[i].lower():
                j += 1
            out.extend([tokens[i]] if j - i + 1 >= 3 else tokens[i:j + 1])
            i = j + 1
        lines.append(" ".join(out))
    return "\n".join(lines)


def echoes(text: str, words: list[str]) -> bool:
    """The model read the word list back instead of hearing speech: 3+ of the words, in list order, making up 75%+
    of what it said."""
    said = [_key(t) for t in text.split() if _key(t)]
    keys = [_key(w) for w in words if _key(w)]
    if len(keys) < 3 or not said:
        return False
    found, position = 0, 0
    covered = 0
    for key in keys:
        for index in range(position, len(said)):
            if said[index] == key:
                found += 1
                covered += 1
                position = index + 1
                break
    return found >= 3 and covered / len(said) >= 0.75


def clean(text: str, words: list[str] | None = None, language: str | None = None, fillers: bool = True,
          extra_fillers: list[str] | None = None) -> str:
    """Handy's order: your words, fillers, stutters, spacing; nothing alphanumeric left -> ""."""
    if not text:
        return ""
    words = words or []
    if words and echoes(text, words):
        return ""
    try:
        if words:
            text = apply_words(text, words)
        if fillers:
            text = remove_fillers(text, language, extra_fillers)
        text = collapse_stutters(text)
    except Exception:
        pass                                             # never lose the words to a tidy-up bug
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = "\n".join(line.strip() for line in text.split("\n")).strip()
    text = re.sub(r"[ \t]+([,.!?;:])", r"\1", text)
    return text if any(ch.isalnum() for ch in text) else ""
