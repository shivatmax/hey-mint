# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The last things you copied, to copy again."""

from mint.widgets import kit


class Clipboard(kit.Widget):
    id, title, symbol, tint = "clipboard", "Last copied", "doc.on.clipboard.fill", "blue"
    about = "The last things you copied. Click one to copy it again."
    group = "Work"
    sizes = ("2x1", "2x2", "1x2")
    every = 3.0

    def available(self):
        from mint.core import parts
        return parts.has("clipboard")

    def read(self, chosen):
        from mint.core import parts
        if not parts.on("clipboard"):
            return {"on": False}
        from mint.tools import clipboard
        clipboard._load()
        out = []
        for clip in list(clipboard.HISTORY[:20]):
            if clip.get("secret"):
                continue                                # (never a password)
            kind = clip["kind"]
            if kind == "text":
                words, symbol = " ".join(str(clip.get("text", ""))[:200].split()), "text.alignleft"
            elif kind == "files":
                names = [p.rstrip("/").rsplit("/", 1)[-1] for p in clip.get("files", [])]
                words, symbol = names[0] + (f" and {len(names) - 1} more" if len(names) > 1 else "") if names else "File", "doc.fill"
            else:
                words, symbol = "Screenshot" if clip.get("source") == "screenshot" else "Picture", "photo.fill"
            out.append({"id": clip["id"], "words": words[:120] or "Empty text", "symbol": symbol})
        return {"on": True, "clips": out[:8]}

    def sample(self):
        return {"on": True, "clips": [{"id": "1", "words": "12 Garden Street, 2nd floor", "symbol": "text.alignleft"},
                                      {"id": "2", "words": "holiday.jpg", "symbol": "doc.fill"},
                                      {"id": "3", "words": "Screenshot", "symbol": "photo.fill"}]}

    def card(self, state, size, chosen):
        if not state:
            return kit.text("Looking…", "s", dim=True)
        if not state["on"]:
            return kit.message("Mint Clipboard is off, so nothing is remembered.", "Settings", "go")
        return kit.listing(*(kit.line(c["words"], do="copy", value=c["id"], symbol=c["symbol"], tint="grey")
                             for c in state["clips"]), empty="Copy something and it shows here.")

    def do(self, action, value, chosen):
        from mint.tools import clipboard
        clip = clipboard.entry(value)
        if clip is None:
            return "That one isn’t kept any more."
        problem = kit.went_wrong(clipboard._put_back(clip))
        if problem is None:
            clipboard.to_top(value)
        return problem


WIDGET = Clipboard()
