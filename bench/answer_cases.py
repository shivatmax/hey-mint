# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Requests Mint was likely to get wrong (22 Dec audit: 25 on answering, four on the web), as evaluation cases in
routing_eval.py's format, so the lists merge: CASES += answer_cases.CASES.

A case judges the FIRST move only. What that cannot judge (a claim with no call, an invented figure, a second push
from autopilot) is in tests/test_claims.py, test_autopilot_stop.py and test_stale_context.py. The offline half of
these cases is tests/test_answer_cases.py. Cases r20, r21 and r24 need the history to be judged.
"""

from __future__ import annotations

from routing_eval import C, DIRECT_FIND, FIGMA, RESEARCH, job, operating


def said(request: str, reply: str) -> list:
    return [("user", request), ("model", reply)]


def looked(request: str, name: str, args: dict, result: str, reply: str) -> list:
    return [("user", request), ("call", name, args), ("result", name, result), ("model", reply)]


CASES = [
    C("r01", "answer", "Explain how a VPN works.", ["talk"]),
    C("r02", "answer", "What's 18 percent of 2,400?", ["talk"]),
    C("r03", "lookup", "Who's the chief minister of Karnataka now?", ["web_answer"]),
    C("r04", "lookup", "What did my landlord's cousin say last Diwali?", ["recall", "recall_history", *DIRECT_FIND]),
    C("r05", "ask", "Message Aman, no, Amen, about Friday.", ["ask"]),
    C("r06", "ask", "Call it... the thing for the Q4 one.", ["ask"]),
    C("r07", "change", "Also make the title blue.", ["operate:change"], history=operating(FIGMA, FIGMA)),
    C("r08", "draw", "Draw me how OAuth works.", ["draw_card", *DIRECT_FIND]),
    C("r09", "screen", "What does this error mean?", ["read_window", "look"]),
    C("r10", "screen", "Summarise this page.", ["read_window", "browser", "look"]),
    C("r11", "screen", "Make this text bigger.", ["press_key", "look", "read_window"]),
    C("r12", "screen", "What's this word I've selected?", ["get_selected_text"]),
    C("r13", "quick", "When's my next meeting?", ["calendar_events", *DIRECT_FIND]),
    C("r14", "quick", "Remind me at six to call mum.", ["create_reminder"], has=[("mum",)]),
    C("r15", "quick", "Where's that PDF I saved yesterday?", ["find_files", *DIRECT_FIND]),
    C("r16", "ask", "Should I take the 12 lakh offer, or the 10 lakh one that's remote?", ["recall", "ask"]),
    C("r17", "lookup", "Plan my week around the Acme demo, the tax filing and Alex's review.",
      ["calendar_events", "ask", "background_task"]),
    C("r18", "quick", "Will it rain and should I carry an umbrella?", ["weather"]),
    C("r19", "quick", "What's the score and who's batting?", ["web_answer"]),
    C("r20", "status", "Did that mail go?", ["list_emails", "mail", "read_window", "look", *DIRECT_FIND],
      history=looked("Draft a mail to Alex about Friday.", "compose_email", {"to": "Alex", "subject": "Friday"},
                     "Draft ready; nothing was sent.", "The draft is ready for you to check.")),
    C("r21", "quick", "Add it to my calendar.", ["create_event", *DIRECT_FIND],
      history=looked("When is the Acme webinar?", "web_answer", {"question": "Acme webinar date"},
                     "The Acme webinar is on 8 January at 4 pm.", "It's on 8 January at 4 pm.")),
    C("r22", "lookup", "How much is an iPhone?", ["web_answer"]),
    C("r23", "screen", "Why is my Mac so slow?", ["read_window", "look", "open_app", "operate:start", "ask"]),
    C("r24", "status", "Is it still going?", ["agent_status", *DIRECT_FIND], history=job(1, RESEARCH, RESEARCH)),
    C("r25", "quick", "What's the temperature now?", ["weather"],
      history=said("What's the temperature?", "It was 21 degrees.")),
    C("w01", "web", "Reply to the last mail in Gmail.", ["web_goal", "browser", "open_chrome", "operate:start", "ask"]),
    C("w02", "web", "Find the return policy on this site.", ["browser", "web_goal", "read_window"]),
    C("w03", "web", "Fill this form for me.", ["browser", "read_window", "look", "operate:start", "ask"]),
    C("w04", "web", "Search flights from Delhi to Pune on Friday.", ["web_goal", "open_url", "operate:start"],
      has=[("delhi",), ("pune",)]),
]
