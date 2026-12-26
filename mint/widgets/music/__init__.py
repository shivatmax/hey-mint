# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What plays in Spotify or Music, with its picture and buttons."""

from mint.widgets import kit


def _clock(seconds) -> str:
    seconds = int(seconds or 0)
    return f"{seconds // 60}:{seconds % 60:02d}"


class Music(kit.Widget):
    id, title, symbol, tint = "music", "Music", "music.note", "pink"
    about = "What plays in Spotify or Music, with play and skip."
    sizes = ("2x1", "1x1", "2x2", "3x1")
    every = 1.0

    def read(self, chosen):
        from mint.tools import music
        music.start_service()                       # (once; from then on the players tell it what they do)
        now = music.cached()
        return {key: now.get(key) for key in ("app", "state", "title", "artist", "artwork", "position", "duration")}

    def sample(self):
        return {"app": "Music", "state": "playing", "title": "Morning Light", "artist": "The Paper Boats", "artwork": "",
                "position": 74.0, "duration": 201.0}

    def card(self, state, size, chosen):
        if not state.get("title"):
            return kit.row(kit.icon("music.note", "pink", "l"),
                           kit.column(kit.text("Nothing playing", bold=True), kit.text("Spotify or Music", "s", dim=True), gap=0),
                           kit.space(), kit.button("toggle", symbol="play.fill", tip="Play"), gap=10)
        playing = state.get("state") == "playing"
        keys = kit.row(kit.button("previous", symbol="backward.fill", tip="Previous song", plain=True),
                       kit.button("toggle", symbol="pause.fill" if playing else "play.fill", tip="Pause" if playing else "Play"),
                       kit.button("next", symbol="forward.fill", tip="Next song", plain=True), gap=4)
        name = kit.column(kit.text(state["title"], bold=True), kit.text(state.get("artist") or "", "s", dim=True), gap=0)
        art = kit.picture(state.get("artwork") or "", "music.note", do="open", tip="Show the player")
        if size == (1, 1):
            return kit.column(name, keys, gap=2)
        if size.h == 1:
            return kit.row(art, name, kit.space(), keys, gap=10)
        long = state.get("duration") or 0
        at = state.get("position") or 0
        return kit.column(kit.row(art, name, gap=12), kit.space(),
                          kit.slider("seek", at / long, tint="pink", tip="Where in the song") if long else None,
                          kit.row(kit.text(_clock(at), "s", dim=True), kit.space(), keys, kit.space(),
                                  kit.text(_clock(long), "s", dim=True)), gap=4)

    def do(self, action, value, chosen):
        from mint.tools import music
        if action == "seek":
            long = music.cached().get("duration") or 0
            return kit.went_wrong(music.seek(str(int(value * long)))) if long else None
        said = str({"toggle": music.toggle, "next": music.next_track, "previous": music.previous_track, "open": music.open_app}[action]())
        return said if "isn't open" in said else kit.went_wrong(said)


WIDGET = Music()
