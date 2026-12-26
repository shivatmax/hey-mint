# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What Claude Code and Codex are doing."""

from mint.widgets import kit

STATES = {"thinking": ("Thinking", "blue"), "working": ("Working", "blue"), "waiting": ("Needs you", "amber"),
          "asking": ("Asks you", "amber"), "done": ("Done", "green"), "failed": ("Stopped", "red"), "idle": ("Quiet", "grey")}


class Agents(kit.Widget):
    id, title, symbol, tint = "agents", "Coding agents", "chevron.left.forwardslash.chevron.right", "purple"
    about = "What Claude Code and Codex are doing, and which one needs you."
    group = "Work"
    sizes = ("2x1", "2x2", "1x2")
    every = 2.0

    def available(self):
        from mint.tools import agent_watch
        return any(agent_watch.installed().values())

    def read(self, chosen):
        from mint.tools import agent_watch
        return {"jobs": [{"id": s.key, "name": s.project, "title": s.title or s.app_name, "state": s.state}
                         for s in agent_watch.sessions()[:8]]}

    def sample(self):
        return {"jobs": [{"id": "1", "name": "recipes", "title": "Add a search box", "state": "working"},
                         {"id": "2", "name": "website", "title": "Fix the menu on phones", "state": "asking"},
                         {"id": "3", "name": "notes", "title": "Tidy the tests", "state": "done"}]}

    def card(self, state, size, chosen):
        return kit.listing(*(kit.line(j["name"], j["title"] if size.h > 1 or len(state["jobs"]) == 1 else "", "go", "tab:agents",
                                      symbol="circle.fill", tint=STATES.get(j["state"], STATES["idle"])[1],
                                      side=STATES.get(j["state"], STATES["idle"])[0]) for j in state.get("jobs", [])),
                           empty="No agent is at work." if state else "Looking…")


WIDGET = Agents()
