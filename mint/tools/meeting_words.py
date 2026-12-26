# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The names and terms a meeting's transcript is likely to get wrong, for the speech model and the notes prompt.

The words come from, in this order (the surest first): "Words to spell exactly" (Settings > Mint apps > Dictation), the people
invited to the call (from the calendar event), their companies (from their work e-mail addresses), the meeting's
title when it came from the calendar, and then Mint's own vocabulary (mint.voice.vocab: names, channels, jargon the
user has taught it). At most LIMIT, no duplicates.

The company-from-address rule is adapted from yogurt's vocab.ts (MIT, see THIRD_PARTY.md).
"""

from __future__ import annotations

import logging

log = logging.getLogger("mint.meeting_words")

LIMIT = 100
# Mail providers: the address says nothing about anyone's company.
PROVIDERS = frozenset((
    "gmail googlemail outlook hotmail live msn yahoo ymail icloud me mac aol proton protonmail pm gmx yandex mail "
    "fastmail hey zoho qq 163 126 comcast att verizon").split())
SECOND_LEVEL = frozenset("co com org net ac gov edu ne or go gob nom".split())    # co.uk, com.au ...


def company_of(email: str) -> str:
    """The company in a work address ("sam@acme-tools.example" -> "Acme-Tools"); "" for a mail provider or a name
    too short to be sure of."""
    host = str(email or "").partition("@")[2].lower().strip()
    labels = [x for x in host.split(".") if x]
    if len(labels) < 2:
        return ""
    tld = labels.pop()
    if len(tld) == 2 and len(labels) > 1 and labels[-1] in SECOND_LEVEL:
        labels.pop()
    name = labels[-1]
    parts = name.split("-")
    if name in PROVIDERS or len(name) < 3 or any(not (p[:1].isalpha() and p.isalnum() and p.isascii()) for p in parts):
        return ""
    return "-".join(p[0].upper() + p[1:] for p in parts)


def _clean(word) -> str:
    return " ".join(str(word or "").replace("{", "").replace("}", "").replace("<", "").replace(">", "")
                    .replace('"', "").split())[:50]


def meeting_terms(meta: dict | None = None, limit: int = LIMIT) -> list[str]:
    """Up to `limit` names and terms for this meeting (`meta` is its meta.json). Never raises."""
    meta = meta or {}
    event = meta.get("event") or {}
    found: list[str] = []
    seen: set[str] = set()

    def add(word) -> None:
        word = _clean(word)
        if len(word) >= 2 and "@" not in word and word.lower() not in seen:
            seen.add(word.lower())
            found.append(word)

    try:
        from mint.core import prefs
        from mint.voice import speech_text
        for word in speech_text.words_from(prefs.get("dictation_words")):
            add(word)
    except Exception:
        log.info("dictation words", exc_info=True)
    people = [p for p in event.get("attendees") or [] if isinstance(p, dict)]
    for person in people:
        add(person.get("name"))
    for person in people:
        add(company_of(person.get("email") or ""))
    if event.get("title"):
        add(event.get("title"))
    try:
        from mint.voice import vocab
        for word in vocab.terms():
            add(word)
    except Exception:
        log.info("vocabulary", exc_info=True)
    return found[:limit]


def spelling_line(terms: list[str]) -> str:
    """One sentence for a prompt, "" when there are no terms."""
    if not terms:
        return ""
    return ("Names and terms that may come up - spell them exactly like this when you hear or read something close "
            "to one (never output this list itself): " + ", ".join(terms) + ".")
