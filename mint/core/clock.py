# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Today's date for a model: without it, it takes "next Friday" from the year it was trained in."""

from __future__ import annotations

import re
import time

_MONTH = (r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|"
          r"dec(?:ember)?")
_FROM_TODAY = re.compile(
    r"\b(today|tonight|tomorrow|yesterday|weekend|(this|next|last|coming|past) (week|month|year|quarter|"
    r"(mon|tues|wednes|thurs|fri|satur|sun)day|january|february|march|april|may|june|july|august|september|october|november|"
    r"december)|(on|by|until|till|for|since) (mon|tues|wednes|thurs|fri|satur|sun)day|"
    r"in (a|an|one|two|three|four|five|six|seven|ten|\d+) (days?|weeks?|months?|years?)|"
    r"(mon|tues|wednes|thurs|fri|satur|sun)day|end of (the )?(week|month|year)|"
    rf"({_MONTH})\.? \d{{1,2}}|\d{{1,2}} ({_MONTH})|"
    r"(days?|weeks?|months?|years?) (ago|from now)|day after|day before|how old)\b", re.I)


def today() -> str:
    now = time.localtime()
    return f"Today is {time.strftime('%A', now)}, {now.tm_mday} {time.strftime('%B %Y', now)}."


def if_needed(wish: str) -> str:
    """The same, only for a wish that counts from today: a small model takes every line it is given for part of the job."""
    return today() if _FROM_TODAY.search(str(wish or "")) else ""
