# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""meeting_ax: who is speaking in Zoom, Teams and Webex, from fake Accessibility trees (no real apps)."""

import time

from mint.tools import meeting_active, meeting_ax as ax


def node(r, k=None, **kw):
    n = {"r": r, **kw}
    if k:
        n["k"] = k
    return n


def win(*kids):
    return [{"tree": node("AXWindow", list(kids))}]


def tile(desc):
    return node("AXTabGroup", d=desc)


def test_zoom_tile_names_state_and_speaker():
    assert ax.zoom_tile("Alex Ruiz, Computer audio unmuted, Video off, Active speaker") == ("Alex Ruiz", True)
    assert ax.zoom_tile("Sam (Host), Computer audio muted, Video on") == ("Sam", False)
    assert ax.zoom_tile("Sam, Park, No audio connected, Video off") == ("Sam, Park", False)
    assert ax.zoom_tile("Gallery view") is None
    assert ax.zoom_tile("Sam, Reaction: Raise hand") is None
    assert ax.zoom_tile("Alex, Aktiver Sprecher") == ("Alex", True)
    assert ax.zoom_tile("Alex, Audio de la computadora silenciado, Orador activo") == ("Alex", True)


def test_zoom_reading_speaking_participants_and_me():
    w = win(
        tile("Alex Ruiz, Computer audio unmuted, Video on, Active speaker"),
        tile("Sam Lee (Host), Computer audio muted, Video on"),
        tile("Jo Park (me), Computer audio unmuted, Video on, Active speaker"),
        node("AXStaticText", v="Talking: Kim Wu"),
        node("AXStaticText", v="Talking: Captioned Person", i="caption-line"),
        node("AXOutline", d="Participants list", k=[
            node("AXRow", k=[node("AXStaticText", v="Jo Park (Host, me)")]),
            node("AXRow", k=[node("AXStaticText", v="Waiting Room (1)", i="WAITINGLIST_x")]),
        ]))
    r = ax.read_zoom(w)
    assert r.speaking == ["Alex Ruiz", "Jo Park", "Kim Wu"]
    assert r.me == "Jo Park"
    assert "Sam Lee" in r.participants and "Waiting Room (1)" not in r.participants
    # the user's own name never goes into the timeline
    assert ax.parse("zoom", w).speaking == ["Alex Ruiz", "Kim Wu"]
    assert ax.parse("zoom", w, my_names=["kim wu"]).speaking == ["Alex Ruiz"]


def test_zoom_reads_nothing_when_the_app_shows_something_else():
    assert ax.read_zoom(win(node("AXButton", d="Mute"), node("AXStaticText", v="Hello: world"))).speaking == []
    assert ax.read_zoom([]).speaking == []
    assert ax.parse("skype", win(tile("A B, Computer audio muted"))).speaking == []


def teams_menu(label, name, last_class=None):
    kids = [node("AXStaticText", t=name)]
    if last_class:
        kids.append(node("AXGroup", c=[last_class]))
    return node("AXMenuItem", k=kids, t=label)


def test_teams_tiles_talking_class_words_and_me():
    w = win(
        node("AXButton", i="hangup-button"),
        teams_menu("Alex Ruiz, Unmuted, Context menu is available", "Alex Ruiz", "vdi-frame-occlusion"),
        teams_menu("Sam Lee, Muted, Context menu is available", "Sam Lee", "other"),
        teams_menu("Myself video, Jo Park, Unmuted, Context menu is available", "Jo Park", "vdi-frame-occlusion"),
        teams_menu("Kim Wu, speaking, Context menu is available", "Kim Wu"),
    )
    r = ax.read_teams(w)
    assert r.speaking == ["Alex Ruiz", "Kim Wu"]
    assert r.me == "Jo Park" and "Sam Lee" in r.participants


def test_teams_roster_rows_and_speaking_labels_but_not_a_chat_line():
    w = win(
        node("AXOutline", d="Participants", k=[node("AXRow", d="Dana Smith, Organizer, Unmuted"),
                                               node("AXRow", d="Sam Lee, Attendee, Muted, speaking")]),
        node("AXStaticText", v="Active speaker: Alex Ruiz"),
        node("AXStaticText", v="Pat, Muted, in the chat"),
    )
    r = ax.read_teams(w)
    assert r.speaking == ["Sam Lee", "Alex Ruiz"]
    assert "Dana Smith" in r.participants and "Pat" not in r.participants
    # a popup layer is never read
    popup = win(node("AXGroup", i="fluent-default-layer-host", k=[node("AXStaticText", v="Alex Ruiz is speaking")]))
    assert ax.read_teams(popup).speaking == []


def test_teams_own_tile_by_name_is_not_a_speaker():
    w = win(node("AXButton", i="hangup-button"),
            teams_menu("Jo Park, Unmuted, speaking, Context menu is available", "Jo Park"))
    assert ax.read_teams(w, my_names=["Jo Park"]).speaking == []
    assert ax.read_teams(w).speaking == ["Jo Park"]


def test_webex_roster_and_floating_tile():
    w = win(
        node("AXGroup", t="Alex Ruiz, , , speaking, Video on"),
        node("AXGroup", t="Not a tile, speaking"),
        node("AXOutline", d="Participants (3)", k=[
            node("AXRow", d="Sam Lee, Host, speaking"),
            node("AXRow", d="Jo Park, me, speaking"),
            node("AXRow", d="Kim Wu, muted"),
            node("AXRow", d="muted")]))
    r = ax.read_webex(w)
    assert r.speaking == ["Alex Ruiz", "Sam Lee"]          # the user's own row is not a speaker
    assert r.me == "Jo Park" and "Kim Wu" in r.participants


def test_kind_for():
    assert ax.kind_for({"app": "zoom.us"}) == "zoom"
    assert ax.kind_for({"app": "Microsoft Teams"}) == "teams"
    assert ax.kind_for({"app": "Webex"}) == "webex"
    assert ax.kind_for({"app": "com.google.chrome:meet.google.com"}) == ""
    assert ax.kind_for({}) == ""


def zoom_win(*speakers):
    return win(*[tile(f"{n}, Computer audio unmuted, Video on" + (", Active speaker" if n in speakers else ""))
                 for n in ("Alex", "Sam", "Kim", "Jo Park")])


def test_sampler_writes_changes_in_the_meet_format_and_the_naming_code_reads_it(tmp_path):
    seq = iter([zoom_win(), zoom_win("Alex"), zoom_win("Alex"), zoom_win("Alex", "Sam"), zoom_win(), zoom_win()])
    clock = iter(range(1000, 1100))
    s = ax.Sampler(tmp_path, 990.0, "zoom", my_names=["Jo Park"], read=lambda kind: next(seq), clock=lambda: next(clock), ask=lambda k: None, restore=lambda t: None)
    for _ in range(6):
        assert s.tick()
    s._finish()
    lines = [__import__("json").loads(x) for x in (tmp_path / "active.jsonl").read_text().splitlines()]
    assert [x["names"] for x in lines] == [["Alex"], ["Alex", "Sam"], [], []]
    assert lines[-1].get("end") is True
    spans = meeting_active.read(tmp_path)
    assert [set(w) for _a, _b, w in spans] == [{"Alex"}, {"Alex", "Sam"}]


def test_sampler_unreadable_app_is_quiet_then_says_nobody(tmp_path):
    reads = [zoom_win("Alex")] + [[]] * 5
    it = iter(reads)
    s = ax.Sampler(tmp_path, 0.0, "zoom", my_names=["Jo Park"], read=lambda k: next(it), clock=lambda: 5.0, ask=lambda k: None, restore=lambda t: None)
    s.tick()
    for _ in range(ax.FAILS_BEFORE_QUIET - 1):
        s.tick()
    assert s.last == ("Alex",)                       # a few failed readings change nothing
    s.tick()
    assert s.last == ()


def test_sampler_stops_when_the_app_is_gone_and_a_failing_reader_never_raises(tmp_path, monkeypatch):
    s = ax.Sampler(tmp_path, 0.0, "zoom", read=lambda k: None, ask=lambda k: None, restore=lambda t: None)
    assert s.tick() is True
    monkeypatch.setattr(ax, "GONE_AFTER", -1.0)
    assert s.tick() is False

    def boom(kind):
        raise RuntimeError("AX timeout")
    s2 = ax.Sampler(tmp_path, 0.0, "zoom", read=boom, ask=lambda k: None, restore=lambda t: None)
    assert s2.tick() is True and not (tmp_path / "active.jsonl").exists()


def test_poll_loop_starts_and_stops_with_the_thread(tmp_path):
    calls = []
    resets = []

    def read(kind):
        calls.append(kind)
        return zoom_win("Alex")
    s = ax.Sampler(tmp_path, time.time(), "zoom", read=read, every=0.01, my_names=["Jo Park"],
                   ask=lambda k: "tok", restore=resets.append)
    s.start()
    deadline = time.time() + 3
    while len(calls) < 3 and time.time() < deadline:
        time.sleep(0.01)
    s.stop()
    n = len(calls)
    time.sleep(0.1)
    assert n >= 3 and len(calls) == n and not s._thread.is_alive() and resets == ["tok"]
    assert (tmp_path / "active.jsonl").read_text().count('"end"') == 1


def test_walker_stops_at_its_element_budget_and_deadline():
    class Fake:
        calls = 0

        def AXUIElementCopyMultipleAttributeValues(self, el, keys, opts, out):
            Fake.calls += 1
            return 0, ["AXGroup", None, None, None, None, None, None, [el + 1] * 5, None]
    w = ax._Walker(Fake(), 50, 40, 5.0, False)
    tree = w.copy(0)
    assert tree["r"] == "AXGroup" and Fake.calls <= 51
    Fake.calls = 0
    late = ax._Walker(Fake(), 10_000, 40, -1.0, False)       # the deadline has already passed
    late.copy(0)
    assert Fake.calls == 1


def test_no_permission_starts_nothing_and_never_asks(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(ax, "read_windows", lambda kind: asked.append(kind))
    assert ax.sampler_for({"app": "zoom.us"}, tmp_path, 0.0, trusted_fn=lambda: False) is None
    assert ax.sampler_for({"app": "Notes"}, tmp_path, 0.0, trusted_fn=lambda: True) is None
    got = ax.sampler_for({"app": "zoom.us"}, tmp_path, 0.0, trusted_fn=lambda: True)
    assert got is not None and got.kind == "zoom" and asked == []
    assert not (tmp_path / "active.jsonl").exists()


def test_trusted_is_a_plain_check_and_failure_means_no(monkeypatch):
    import sys
    import types
    monkeypatch.setattr(ax, "trusted", ax._real_trusted)         # the real function, not the suite's "never allowed"
    for answer, want in ((True, True), (False, False)):
        fake = types.SimpleNamespace(AXIsProcessTrusted=lambda answer=answer: answer)
        monkeypatch.setitem(sys.modules, "ApplicationServices", fake)
        assert ax.trusted() is want
    monkeypatch.setitem(sys.modules, "ApplicationServices", types.SimpleNamespace())          # no such function
    assert ax.trusted() is False

    def boom():
        raise RuntimeError("no accessibility")
    monkeypatch.setitem(sys.modules, "ApplicationServices", types.SimpleNamespace(AXIsProcessTrusted=boom))
    assert ax.trusted() is False


# ---- audit round: wrong names, own name, tree asks, late rows ----

def test_teams_chat_captions_and_sentences_never_become_speakers():
    w = win(
        node("AXButton", i="hangup-button"),
        node("AXStaticText", v="Maria is talking about the budget"),
        node("AXStaticText", v="Ana Ruiz, speaking about it"),
        node("AXStaticText", v="He is speaking"),
        node("AXStaticText", v="Everyone is speaking"),
        node("AXGroup", d="Chat", k=[node("AXStaticText", v="Alex Ruiz is speaking")]),
        node("AXGroup", i="closed-captions-renderer", k=[node("AXStaticText", v="Sam Lee, speaking")]),
        node("AXTextArea", v="Kim Wu is speaking"),
    )
    assert ax.read_teams(w).speaking == []


def test_teams_a_label_that_is_exactly_name_speaking_still_counts():
    w = win(node("AXGroup", d="Sam Lee, speaking"), node("AXStaticText", v="Alex Ruiz is speaking"),
            node("AXStaticText", v="Active speaker: Kim Wu"))
    assert ax.read_teams(w).speaking == ["Sam Lee", "Alex Ruiz", "Kim Wu"]


def test_webex_own_name_is_not_a_speaker_with_the_roster_closed():
    w = win(node("AXGroup", t="Me Myself, , , speaking, Video on"), node("AXGroup", t="Sam Lee, , , speaking, Video on"))
    assert ax.parse("webex", w, my_names=["Me Myself"]).speaking == ["Sam Lee"]


def test_own_tile_without_a_known_name_is_never_written(tmp_path):
    w = zoom_win("Alex")
    s = ax.Sampler(tmp_path, 0.0, "zoom", read=lambda k: w, ask=lambda k: None, restore=lambda t: None)
    s.tick()
    s.tick()
    assert not (tmp_path / "active.jsonl").exists()          # nobody to tell the user from: write nothing


def test_own_name_from_the_account_or_a_first_name_is_filtered(tmp_path):
    w = win(tile("Alex Morgan, Computer audio unmuted, Video on, Active speaker"),
            tile("Sam Lee, Computer audio unmuted, Video on"), tile("Kim Wu, Computer audio unmuted, Video on"))
    s = ax.Sampler(tmp_path, 0.0, "zoom", read=lambda k: w, my_names=["Alex"], ask=lambda k: None,
                   restore=lambda t: None)
    s.tick()
    assert not (tmp_path / "active.jsonl").exists()
    names = ax.own_names(prefs_name="", account=lambda: "Alex Morgan", meta={})
    assert names == ["Alex Morgan"]
    assert ax.own_names(prefs_name="Jo", account=lambda: "Alex Morgan", meta={}) == ["Jo", "Alex Morgan"]


def test_the_naming_never_gives_the_users_voice_a_remote_name():
    from mint.tools import meeting_speakers as sp
    # one voice that talks all the time while the timeline only ever names the user's own first name
    others = [{"s": float(i * 6), "e": float(i * 6 + 6), "text": "hello there everyone", "who": "Others", "label": "a"}
              for i in range(5)]
    timeline = [(0.0, 30.0, frozenset({"Alex"}))]
    voices = sp.attribute([], others, embed=lambda row: [1.0, 0.0], timeline=timeline, me="Alex Morgan")
    assert voices and voices[0]["name"] is None
    # the same evidence for someone else is accepted, which proves the test can see a name
    others2 = [dict(r) for r in others]
    voices = sp.attribute([], others2, embed=lambda row: [1.0, 0.0], timeline=[(0.0, 30.0, frozenset({"Sam"}))],
                          me="Alex Morgan")
    assert voices[0]["name"] == "Sam"


class FakeAX:
    """ApplicationServices with one app whose two accessibility switches have values and may refuse."""

    def __init__(self, old, refuse=()):
        self.vals, self.sets, self.refuse = dict(old), [], set(refuse)

    def AXUIElementCreateApplication(self, pid):
        return "app"

    def AXUIElementSetMessagingTimeout(self, app, t):
        return 0

    def AXUIElementCopyAttributeValue(self, el, attr, out):
        return (0, self.vals[attr]) if attr in self.vals else (-25205, None)

    def AXUIElementSetAttributeValue(self, el, attr, value):
        self.sets.append((attr, value))
        if attr in self.refuse:
            return -25205
        self.vals[attr] = value
        return 0


def test_tree_is_asked_once_and_the_old_values_are_restored_exactly(monkeypatch):
    import sys
    fake = FakeAX({"AXManualAccessibility": False, "AXEnhancedUserInterface": True})
    monkeypatch.setitem(sys.modules, "ApplicationServices", fake)
    monkeypatch.setattr(ax, "_running", lambda kind: (42, "com.microsoft.teams2"))
    token = ax.ask_tree("teams")
    assert fake.sets == [("AXManualAccessibility", True)]          # already on: left alone, and not turned off later
    ax.restore_tree(token)
    assert fake.vals == {"AXManualAccessibility": False, "AXEnhancedUserInterface": True}


def test_a_refused_ask_is_not_undone_and_reading_never_sets_anything(monkeypatch):
    import sys
    fake = FakeAX({"AXManualAccessibility": False, "AXEnhancedUserInterface": False}, refuse={"AXManualAccessibility"})
    monkeypatch.setitem(sys.modules, "ApplicationServices", fake)
    monkeypatch.setattr(ax, "_running", lambda kind: (42, "com.microsoft.teams2"))
    token = ax.ask_tree("teams")
    n = len(fake.sets)
    monkeypatch.setattr(ax, "AXUIElementCopyAttributeValue", None, raising=False)
    ax.read_windows("teams")
    assert len(fake.sets) == n                                      # reading is read-only now
    ax.restore_tree(token)
    assert ("AXManualAccessibility", False) not in fake.sets
    assert fake.vals["AXEnhancedUserInterface"] is False and fake.sets[-1] == ("AXEnhancedUserInterface", False)


def test_sampler_asks_once_per_run_and_restores_at_the_end(tmp_path):
    asked, restored = [], []
    s = ax.Sampler(tmp_path, 0.0, "teams", read=lambda k: win(), my_names=["Jo"],
                   ask=lambda k: asked.append(k) or "tok", restore=restored.append)
    for _ in range(3):
        s.tick()
    s._finish()
    assert asked == ["teams"] and restored == ["tok"]


def test_a_slow_read_that_finishes_after_stop_writes_nothing(tmp_path):
    holder = {}

    def slow(kind):
        holder["s"].stop(0)                  # stop() arrives while the app is still being read
        return zoom_win("Alex")
    s = ax.Sampler(tmp_path, 0.0, "zoom", read=slow, my_names=["Jo Park"], ask=lambda k: None, restore=lambda t: None)
    holder["s"] = s
    s.tick()
    assert not (tmp_path / "active.jsonl").exists()


# ---- second audit round ----

def _own(tmp_path, kind, w, mine, **kw):
    s = ax.Sampler(tmp_path, 0.0, kind, read=lambda k: w, my_names=mine, ask=lambda k: None, restore=lambda t: None, **kw)
    s.tick()
    f = tmp_path / "active.jsonl"
    return [__import__("json").loads(x)["names"] for x in f.read_text().splitlines()] if f.exists() else []


def test_zoom_with_an_unknown_own_tile_writes_nothing(tmp_path):
    # the user (account "Alex Morgan") joined as "Boss": their own tile is lit, and nothing says which tile is theirs
    w = win(tile("Boss, Computer audio unmuted, Video on, Active speaker"),
            tile("Sam Lee, Computer audio unmuted, Video on"), tile("Kim Wu, Computer audio unmuted, Video on"))
    assert _own(tmp_path, "zoom", w, ["Alex Morgan"]) == []


def test_zoom_writes_once_the_own_tile_is_known_by_the_panel_or_the_full_name(tmp_path):
    panel = win(tile("Boss, Computer audio unmuted, Video on, Active speaker"),
                tile("Sam Lee, Computer audio unmuted, Video on, Active speaker"),
                node("AXOutline", d="Participants list", k=[node("AXRow", k=[node("AXStaticText", v="Boss (Host, me)")])]))
    assert _own(tmp_path, "zoom", panel, ["Alex Morgan"]) == [["Sam Lee"]]
    named = win(tile("Alex Morgan, Computer audio unmuted, Video on"),
                tile("Sam Lee, Computer audio unmuted, Video on, Active speaker"))
    d = tmp_path / "b"
    d.mkdir()
    assert _own(d, "zoom", named, ["Alex Morgan"]) == [["Sam Lee"]]


def test_webex_with_an_unknown_own_tile_writes_nothing(tmp_path):
    w = win(node("AXGroup", t="Boss, , , speaking, Video on"))
    assert _own(tmp_path, "webex", w, ["Alex Morgan"]) == []


def test_same_person_matches_a_first_name_only_for_short_forms():
    assert ax.same_person("Alex", ["Alex Morgan"]) and ax.same_person("Alex M.", ["Alex Morgan"])
    assert ax.same_person("Alex Morgan", ["alex morgan"])
    assert not ax.same_person("Alex Chen", ["Alex Morgan"])
    assert not ax.same_person("Alex C.", ["Alex Morgan"])
    assert not ax.same_person("Boss", ["Alex Morgan"])


def test_another_person_with_the_users_first_name_is_still_written(tmp_path):
    w = win(tile("Alex Morgan, Computer audio unmuted, Video on"),
            tile("Alex Chen, Computer audio unmuted, Video on, Active speaker"))
    assert _own(tmp_path, "zoom", w, ["Alex Morgan"]) == [["Alex Chen"]]


def test_a_cut_short_reading_with_no_speaker_is_not_a_gap(tmp_path):
    talking = zoom_win("Alex")
    cut = zoom_win()
    cut[0]["truncated"] = True
    seq = iter([talking, cut, zoom_win("Alex")])
    s = ax.Sampler(tmp_path, 0.0, "zoom", my_names=["Jo Park"], read=lambda k: next(seq), ask=lambda k: None,
                   restore=lambda t: None)
    for _ in range(3):
        s.tick()
    rows = [__import__("json").loads(x)["names"] for x in (tmp_path / "active.jsonl").read_text().splitlines()]
    assert rows == [["Alex"]]                          # the cut reading made no false gap


def test_read_windows_reports_a_budget_cut(monkeypatch):
    import sys
    import types

    class Fake:
        def AXUIElementCreateApplication(self, pid):
            return "app"

        def AXUIElementSetMessagingTimeout(self, a, t):
            return 0

        def AXUIElementCopyAttributeValue(self, el, attr, out):
            return (0, ["w"]) if attr == "AXWindows" else (0, "T")

        def AXUIElementCopyMultipleAttributeValues(self, el, keys, opts, out):
            return 0, ["AXGroup", None, None, None, None, None, None, [1, 2, 3], None]
    monkeypatch.setitem(sys.modules, "ApplicationServices", Fake())
    monkeypatch.setattr(ax, "_running", lambda kind: (1, "us.zoom.xos"))
    monkeypatch.setitem(ax.MAX_NODES, "zoom", 2)
    assert ax.read_windows("zoom")[0].get("truncated") is True
    monkeypatch.setitem(ax.MAX_NODES, "zoom", 100)
    monkeypatch.setitem(ax.MAX_DEPTH, "zoom", 0)
    assert not ax.read_windows("zoom")[0].get("truncated")


def test_zoom_talking_label_only_in_the_indicator_not_in_chat_or_lists():
    w = win(node("AXGroup", d="Chat", k=[node("AXStaticText", v="Talking: Bob")]),
            node("AXTable", k=[node("AXRow", k=[node("AXStaticText", v="Talking: Eve")])]),
            node("AXTextArea", v="Talking: Mal"),
            node("AXGroup", k=[node("AXStaticText", v="Talking: Kim Wu")]))
    assert ax.read_zoom(w).speaking == ["Kim Wu"]


def test_tree_switches_are_restored_after_a_crash(tmp_path, monkeypatch):
    import sys
    fake = FakeAX({"AXManualAccessibility": False, "AXEnhancedUserInterface": False})
    monkeypatch.setitem(sys.modules, "ApplicationServices", fake)
    monkeypatch.setattr(ax, "STATE_FILE", tmp_path / "teams-tree.json")
    monkeypatch.setattr(ax, "_running", lambda kind: (42, "com.microsoft.teams2"))
    monkeypatch.setattr(ax, "trusted", lambda: True)
    ax.ask_tree("teams")                                  # ... and Mint is killed here: restore_tree never runs
    assert (tmp_path / "teams-tree.json").exists() and fake.vals["AXManualAccessibility"] is True
    ax.recover_tree()                                     # the next start
    assert fake.vals == {"AXManualAccessibility": False, "AXEnhancedUserInterface": False}
    assert not (tmp_path / "teams-tree.json").exists()


def test_recovery_leaves_a_restarted_teams_alone_and_a_clean_stop_forgets(tmp_path, monkeypatch):
    import sys
    fake = FakeAX({"AXManualAccessibility": False, "AXEnhancedUserInterface": False})
    monkeypatch.setitem(sys.modules, "ApplicationServices", fake)
    monkeypatch.setattr(ax, "STATE_FILE", tmp_path / "t.json")
    monkeypatch.setattr(ax, "_running", lambda kind: (42, "com.microsoft.teams2"))
    token = ax.ask_tree("teams")
    ax.restore_tree(token)
    assert not (tmp_path / "t.json").exists()             # a clean stop leaves nothing behind
    ax.ask_tree("teams")
    monkeypatch.setattr(ax, "trusted", lambda: True)
    monkeypatch.setattr(ax, "_running", lambda kind: (99, "com.microsoft.teams2"))   # Teams was restarted: new pid
    n = len(fake.sets)
    ax.recover_tree()
    assert len(fake.sets) == n and not (tmp_path / "t.json").exists()


# ---- third audit round: the saved Teams switches ----

def _crashed_teams(tmp_path, monkeypatch, refuse=()):
    import sys
    fake = FakeAX({"AXManualAccessibility": False, "AXEnhancedUserInterface": False}, refuse=refuse)
    fake.timeouts = []
    fake.AXUIElementSetMessagingTimeout = lambda app, t: fake.timeouts.append(t) or 0
    monkeypatch.setitem(sys.modules, "ApplicationServices", fake)
    monkeypatch.setattr(ax, "STATE_FILE", tmp_path / "t.json")
    monkeypatch.setattr(ax, "_running", lambda kind: (42, "com.microsoft.teams2"))
    monkeypatch.setattr(ax, "trusted", lambda: True)
    ax.ask_tree("teams")
    return fake


def test_a_refused_restore_keeps_the_note_for_the_next_try(tmp_path, monkeypatch):
    fake = _crashed_teams(tmp_path, monkeypatch)
    fake.refuse = {"AXManualAccessibility", "AXEnhancedUserInterface"}
    ax.recover_tree()
    assert (tmp_path / "t.json").exists() and fake.vals["AXManualAccessibility"] is True
    fake.refuse = set()
    ax.recover_tree()
    assert fake.vals["AXManualAccessibility"] is False and not (tmp_path / "t.json").exists()


def test_restore_tree_forgets_only_after_every_set_worked(tmp_path, monkeypatch):
    fake = _crashed_teams(tmp_path, monkeypatch)
    token = {"pid": 42, "changed": {"AXManualAccessibility": False, "AXEnhancedUserInterface": False}}
    fake.refuse = {"AXEnhancedUserInterface"}
    assert ax.restore_tree(token) is False and (tmp_path / "t.json").exists()
    fake.refuse = set()
    assert ax.restore_tree(token) is True and not (tmp_path / "t.json").exists()


def test_no_recovery_without_the_permission_and_none_for_a_gone_teams(tmp_path, monkeypatch):
    fake = _crashed_teams(tmp_path, monkeypatch)
    n = len(fake.sets)
    monkeypatch.setattr(ax, "trusted", lambda: False)
    ax.recover_tree()
    assert len(fake.sets) == n and (tmp_path / "t.json").exists()        # asked nothing, forgot nothing
    monkeypatch.setattr(ax, "trusted", lambda: True)
    monkeypatch.setattr(ax, "_running", lambda kind: None)
    ax.recover_tree()
    assert len(fake.sets) == n and not (tmp_path / "t.json").exists()    # Teams is gone: nothing to put back


def test_restoring_uses_the_short_messaging_timeout(tmp_path, monkeypatch):
    fake = _crashed_teams(tmp_path, monkeypatch)
    fake.timeouts.clear()
    ax.recover_tree()
    assert fake.timeouts and all(t <= 0.5 for t in fake.timeouts)
    fake.timeouts.clear()
    ax.restore_tree({"pid": 42, "changed": {"AXManualAccessibility": False}})
    assert fake.timeouts and all(t <= 0.5 for t in fake.timeouts)


def test_recovery_runs_in_the_sampler_thread_not_at_the_start(tmp_path):
    calls = []
    s = ax.Sampler(tmp_path, 0.0, "zoom", read=lambda k: None, every=0.01, ask=lambda k: None,
                   restore=lambda t: None, recover=lambda: calls.append(1))
    assert calls == []
    s.start()
    deadline = time.time() + 3
    while not calls and time.time() < deadline:
        time.sleep(0.01)
    s.stop()
    assert calls == [1]


def test_the_note_is_written_whole_and_a_corrupt_one_is_removed(tmp_path, monkeypatch):
    monkeypatch.setattr(ax, "STATE_FILE", tmp_path / "t.json")
    ax._save_state({"pid": 1, "changed": {}})
    assert [p.name for p in tmp_path.iterdir()] == ["t.json"]            # no half-written temp file left
    (tmp_path / "t.json").write_text("{not json")
    monkeypatch.setattr(ax, "trusted", lambda: True)
    ax.recover_tree()
    assert not (tmp_path / "t.json").exists()


# ---- fourth audit round: one self rule for every app ----

def test_same_person_ignores_order_punctuation_accents_suffixes_and_middle_names():
    me = ["Alex Morgan"]
    for other in ("Morgan, Alex", "Alex J Morgan", "Alex Morgan Jr.", "alex  MORGAN", "Alex J. Morgan III"):
        assert ax.same_person(other, me), other
    assert ax.same_person("Jose Garcia", ["José García"]) and ax.same_person("José García", ["Jose Garcia"])
    assert ax.same_person("山田太郎", ["山田 太郎"]) and ax.same_person("山田 太郎", ["山田太郎"])
    for other in ("Alex Chen", "Sam Morgan Lee", "Alexander Morgan", "Boss", "Alex C."):
        assert not ax.same_person(other, me), other


def _teams_w(label, name):
    return win(node("AXButton", i="hangup-button"), teams_menu(label, name))


def test_teams_own_tile_without_a_you_marker_is_not_written(tmp_path):
    # "Morgan, Alex, speaking": no "(You)", no "Myself video"; the user's account name is Alex Morgan
    w = win(node("AXButton", i="hangup-button"),
            teams_menu("Morgan, Alex, speaking, Context menu is available", "Morgan, Alex"),
            teams_menu("Sam Lee, Muted, Context menu is available", "Sam Lee"))
    assert _own(tmp_path, "teams", w, ["Alex Morgan"]) == []


def test_teams_writes_only_when_the_own_tile_is_in_the_reading(tmp_path):
    w = win(node("AXButton", i="hangup-button"),
            teams_menu("Alex J Morgan, Unmuted, Context menu is available", "Alex J Morgan"),
            teams_menu("Sam Lee, speaking, Context menu is available", "Sam Lee"))
    assert _own(tmp_path, "teams", w, ["Alex Morgan"]) == [["Sam Lee"]]
    lonely = win(node("AXButton", i="hangup-button"),
                 teams_menu("Sam Lee, speaking, Context menu is available", "Sam Lee"))
    d = tmp_path / "b"
    d.mkdir()
    assert _own(d, "teams", lonely, ["Alex Morgan"]) == []


def test_webex_writes_only_when_the_own_row_is_known(tmp_path):
    w = win(node("AXOutline", d="Participants (2)", k=[node("AXRow", d="Morgan, Alex, Host, muted"),
                                                       node("AXRow", d="Sam Lee, speaking")]))
    assert _own(tmp_path, "webex", w, ["Alex Morgan"]) == [["Sam Lee"]]
    nobody = win(node("AXGroup", t="Sam Lee, , , speaking, Video on"))
    d = tmp_path / "c"
    d.mkdir()
    assert _own(d, "webex", nobody, ["Alex Morgan"]) == []


def test_a_stop_during_the_start_does_not_leave_a_sampler_running(monkeypatch, tmp_path):
    from mint.tools import meeting_hooks as H
    events = []

    class Fake:
        def __init__(self, rec):
            self.rec = rec

        def start(self):
            self.rec["stopping"] = True              # stop() ran between the check and the start

        def stop(self, wait=3.0):
            events.append("stopped")
    rec = {"started": 1.0}
    from mint.core import prefs
    monkeypatch.setattr(prefs, "get", lambda key: True if key == "meeting_speaker_timeline_apps" else None)
    monkeypatch.setattr(ax, "sampler_for", lambda *a, **k: Fake(rec))
    monkeypatch.setattr(H.M, "_read_meta", lambda folder: {})
    H._v2_ax_start(rec, tmp_path)
    assert events == ["stopped"] and "active" not in rec


def test_a_stop_during_the_meet_start_does_not_leave_a_sampler_running(monkeypatch, tmp_path):
    from mint.tools import meeting_hooks as H
    events = []
    rec = {"started": 1.0}

    class Fake:
        def __init__(self, *a, **k):
            pass

        def start(self):
            rec["stopping"] = True

        def stop(self, wait=3.0):
            events.append("stopped")
    monkeypatch.setattr(meeting_active, "Sampler", Fake)
    monkeypatch.setattr(meeting_active, "wanted", lambda call: True)
    monkeypatch.setattr(H.M, "_read_tabs", lambda app: [])
    monkeypatch.setattr(H.M, "_read_meta", lambda folder: {})
    monkeypatch.setattr(H.M, "on_call", lambda: {"app": "com.google.chrome:meet.google.com"})
    H._v2_active_start(rec, tmp_path)
    assert events == ["stopped"] and "active" not in rec


def test_ask_tree_after_a_failed_recovery_keeps_the_noted_switches_as_ours(tmp_path, monkeypatch):
    fake = _crashed_teams(tmp_path, monkeypatch)
    fake.refuse = {"AXManualAccessibility", "AXEnhancedUserInterface"}
    ax.recover_tree()                                   # refused: the switches are still on, the note stays
    fake.refuse = set()
    token = ax.ask_tree("teams")                        # the next call
    assert set(token["changed"]) == {"AXManualAccessibility", "AXEnhancedUserInterface"}
    assert ax.restore_tree(token) is True
    assert fake.vals == {"AXManualAccessibility": False, "AXEnhancedUserInterface": False}


# ---- fifth audit round + the preview switch ----

def test_a_skipped_reading_clears_the_last_speaker_after_a_few_in_a_row(tmp_path):
    good = win(tile("Alex Morgan, Computer audio unmuted, Video on"),
               tile("Bob Ray, Computer audio unmuted, Video on, Active speaker"))
    lost = win(tile("Bob Ray, Computer audio unmuted, Video on, Active speaker"))      # the user's tile is not in it
    cut = win(tile("Alex Morgan, Computer audio unmuted, Video on"))
    cut[0]["truncated"] = True
    seq = iter([good] + [lost] * ax.FAILS_BEFORE_QUIET + [good])
    s = ax.Sampler(tmp_path, 0.0, "zoom", my_names=["Alex Morgan"], read=lambda k: next(seq), ask=lambda k: None,
                   restore=lambda t: None, recover=lambda: None)
    s.tick()
    assert s.last == ("Bob Ray",)
    for _ in range(ax.FAILS_BEFORE_QUIET - 1):
        s.tick()
        assert s.last == ("Bob Ray",)                   # a few lost readings keep it, and never write a name
    s.tick()
    assert s.last == ()
    s.tick()
    assert s.last == ("Bob Ray",)
    names = [__import__("json").loads(x)["names"] for x in (tmp_path / "active.jsonl").read_text().splitlines()]
    assert names == [["Bob Ray"], [], ["Bob Ray"]]


def test_a_participant_with_the_users_first_name_does_not_open_the_gate(tmp_path):
    w = win(tile("Alex, Computer audio unmuted, Video on"),
            tile("Al, Computer audio unmuted, Video on, Active speaker"))        # the user's own tile, a nickname
    assert _own(tmp_path, "zoom", w, ["Alex Morgan"]) == []
    full = win(tile("Alex Morgan, Computer audio unmuted, Video on"),
               tile("Sam Lee, Computer audio unmuted, Video on, Active speaker"))
    d = tmp_path / "f"
    d.mkdir()
    assert _own(d, "zoom", full, ["Alex Morgan"]) == [["Sam Lee"]]
    # the loose match still keeps the user out of the speakers
    both = win(tile("Alex Morgan, Computer audio unmuted, Video on"),
               tile("Alex, Computer audio unmuted, Video on, Active speaker"),
               tile("Sam Lee, Computer audio unmuted, Video on, Active speaker"))
    e = tmp_path / "e"
    e.mkdir()
    assert _own(e, "zoom", both, ["Alex Morgan"]) == [["Sam Lee"]]


def test_accents_are_dropped_only_in_latin_names():
    assert ax.same_person("José García", ["Jose Garcia"])
    assert not ax.same_person("ガ ミ", ["カ ミ"]) and not ax.same_person("カ ミ", ["ガ ミ"])
    assert ax.same_person("ガ ミ", ["ガ ミ"])


def test_the_native_timeline_is_off_by_default_and_does_nothing(tmp_path, monkeypatch):
    from mint.core import prefs
    from mint.tools import meeting_hooks as H
    assert prefs.DEFAULTS["meeting_speaker_timeline_apps"] is False
    touched = []
    monkeypatch.setattr(ax, "sampler_for", lambda *a, **k: touched.append("sampler"))
    monkeypatch.setattr(ax, "recover_tree", lambda: touched.append("recover"))
    monkeypatch.setattr(ax, "trusted", lambda: touched.append("trusted") or True)
    monkeypatch.setattr(ax, "STATE_FILE", tmp_path / "t.json")
    (tmp_path / "t.json").unlink(missing_ok=True)
    rec = {}
    H._v2_ax_start(rec, tmp_path)
    assert ax.start_recovery() is None                       # no note, nothing to undo
    assert touched == [] and "active" not in rec


def test_with_the_preview_on_the_start_runs_recovery_in_a_thread_once_a_note_exists(tmp_path, monkeypatch):
    from mint.core import prefs
    calls = []
    monkeypatch.setattr(ax, "recover_tree", lambda: calls.append(1))
    monkeypatch.setattr(ax, "STATE_FILE", tmp_path / "t.json")
    assert ax.start_recovery() is None and calls == []              # no note: nothing to do, no thread
    (tmp_path / "t.json").write_text("{}")
    thread = ax.start_recovery()
    thread.join(3)
    assert calls == [1]


def test_with_the_preview_on_the_hook_starts_the_sampler(tmp_path, monkeypatch):
    from mint.core import prefs
    from mint.tools import meeting_hooks as H
    monkeypatch.setattr(prefs, "get", lambda key: True if key == "meeting_speaker_timeline_apps" else None)
    started = []

    class Fake:
        def start(self):
            started.append(1)
    monkeypatch.setattr(ax, "sampler_for", lambda *a, **k: Fake())
    monkeypatch.setattr(H.M, "_read_meta", lambda folder: {})
    rec = {}
    H._v2_ax_start(rec, tmp_path)
    assert started == [1] and "active" in rec


# ---- sixth audit round ----

def _note_with(tmp_path, monkeypatch, owner=None):
    import json
    import sys
    fake = FakeAX({"AXManualAccessibility": True, "AXEnhancedUserInterface": True})
    monkeypatch.setitem(sys.modules, "ApplicationServices", fake)
    monkeypatch.setattr(ax, "STATE_FILE", tmp_path / "t.json")
    monkeypatch.setattr(ax, "_running", lambda kind: (42, "com.microsoft.teams2"))
    monkeypatch.setattr(ax, "trusted", lambda: True)
    note = {"pid": 42, "changed": {"AXManualAccessibility": False, "AXEnhancedUserInterface": False}}
    if owner is not None:
        note["owner"] = owner
    (tmp_path / "t.json").write_text(json.dumps(note))
    return fake


def test_recovery_never_touches_the_switches_of_a_live_call(tmp_path, monkeypatch):
    fake = _note_with(tmp_path, monkeypatch)
    s = ax.Sampler(tmp_path, 0.0, "teams", read=lambda k: None, every=0.01, ask=lambda k: None,
                   restore=lambda t: None, recover=lambda: None)
    s.start()
    try:
        ax.recover_tree()
        assert fake.sets == [] and (tmp_path / "t.json").exists()        # a sampler of this process is alive
    finally:
        s.stop()
    ax.recover_tree()                                                    # the call is over: now it may
    assert fake.vals == {"AXManualAccessibility": False, "AXEnhancedUserInterface": False}


def test_recovery_skips_a_note_whose_owner_process_is_alive_and_takes_a_dead_ones(tmp_path, monkeypatch):
    fake = _note_with(tmp_path, monkeypatch, owner=4242)
    monkeypatch.setattr(ax, "_alive", lambda pid: True)                  # Lite, recording a Teams call
    ax.recover_tree()
    assert fake.sets == [] and (tmp_path / "t.json").exists()
    monkeypatch.setattr(ax, "_alive", lambda pid: False)                 # the owner died
    ax.recover_tree()
    assert fake.vals == {"AXManualAccessibility": False, "AXEnhancedUserInterface": False}


def test_recovery_waits_while_a_recording_is_in_progress(tmp_path, monkeypatch):
    from mint.tools import meetings
    fake = _note_with(tmp_path, monkeypatch)
    monkeypatch.setattr(meetings, "is_recording", lambda: True)
    ax.recover_tree()
    assert fake.sets == [] and (tmp_path / "t.json").exists()


def test_the_note_names_its_owner(tmp_path, monkeypatch):
    import json
    import os
    import sys
    fake = FakeAX({"AXManualAccessibility": False, "AXEnhancedUserInterface": False})
    monkeypatch.setitem(sys.modules, "ApplicationServices", fake)
    monkeypatch.setattr(ax, "STATE_FILE", tmp_path / "t.json")
    monkeypatch.setattr(ax, "_running", lambda kind: (42, "com.microsoft.teams2"))
    ax.ask_tree("teams")
    assert json.loads((tmp_path / "t.json").read_text())["owner"] == os.getpid()


def test_the_native_recovery_checks_for_a_note_before_importing_anything(tmp_path, monkeypatch):
    import sys
    import mint.tools as tools
    from mint.tools import meetings
    monkeypatch.setattr(meetings, "NATIVE_NOTE", tmp_path / "none.json")           # no note: nothing is imported
    monkeypatch.delitem(sys.modules, "mint.tools.meeting_ax", raising=False)
    monkeypatch.delattr(tools, "meeting_ax", raising=False)
    meetings._native_recovery()
    assert "mint.tools.meeting_ax" not in sys.modules


def test_a_gone_app_clears_the_last_speaker_after_a_few_readings(tmp_path):
    good = win(tile("Jo Park, Computer audio unmuted, Video on"),
               tile("Bob Ray, Computer audio unmuted, Video on, Active speaker"))
    seq = iter([good] + [None] * ax.FAILS_BEFORE_QUIET)
    s = ax.Sampler(tmp_path, 0.0, "zoom", my_names=["Jo Park"], read=lambda k: next(seq), ask=lambda k: None,
                   restore=lambda t: None, recover=lambda: None)
    s.tick()
    for _ in range(ax.FAILS_BEFORE_QUIET - 1):
        assert s.tick() is True and s.last == ("Bob Ray",)
    s.tick()
    assert s.last == ()


def test_a_failed_ask_is_retried_slowly_not_every_second(tmp_path):
    asked = []
    now = [100.0]
    s = ax.Sampler(tmp_path, 0.0, "teams", read=lambda k: win(), my_names=["Jo Park"],
                   ask=lambda k: asked.append(1) or None, restore=lambda t: None, recover=lambda: None)
    s._now = lambda: now[0]
    for _ in range(5):
        s.tick()
        now[0] += 1
    assert asked == [1]
    now[0] += ax.ASK_RETRY
    s.tick()
    assert asked == [1, 1]


# ---- seventh audit round ----

def test_the_readers_own_recovery_is_not_blocked_by_itself(tmp_path, monkeypatch):
    fake = _note_with(tmp_path, monkeypatch, owner=4242)
    monkeypatch.setattr(ax, "_alive", lambda pid: False)                  # the owner of the note died
    s = ax.Sampler(tmp_path, 0.0, "teams", read=lambda k: None, every=0.01, ask=lambda k: None, restore=lambda t: None)
    s.start()
    deadline = time.time() + 3
    while (tmp_path / "t.json").exists() and time.time() < deadline:
        time.sleep(0.01)
    s.stop()
    assert fake.vals == {"AXManualAccessibility": False, "AXEnhancedUserInterface": False}


def test_zoom_tile_me_tag_marks_the_user_even_with_the_panel_closed():
    w = win(tile("Sam (me), Computer audio unmuted, Video on, Active speaker"),
            tile("Kim Wu, Computer audio unmuted, Video on, Active speaker"))
    r = ax.read_zoom(w)
    assert r.me == "Sam"
    assert ax.parse("zoom", w).speaking == ["Kim Wu"]


def test_zoom_me_tag_opens_the_gate_in_the_sampler(tmp_path):
    w = win(tile("Boss (Host, me), Computer audio unmuted, Video on, Active speaker"),
            tile("Kim Wu, Computer audio unmuted, Video on, Active speaker"))
    assert _own(tmp_path, "zoom", w, ["Alex Morgan"]) == [["Kim Wu"]]


def test_each_timeline_pref_works_on_its_own(tmp_path, monkeypatch):
    from mint.core import prefs
    from mint.tools import meeting_hooks as H
    started = []

    class Fake:
        def start(self):
            started.append(1)
    monkeypatch.setattr(prefs, "get", lambda key: {"meeting_speaker_timeline": False,
                                                   "meeting_speaker_timeline_apps": True}.get(key))
    monkeypatch.setattr(ax, "sampler_for", lambda *a, **k: Fake())
    monkeypatch.setattr(H.M, "_read_meta", lambda folder: {})
    monkeypatch.setattr(H.M, "on_call", lambda: {"app": "zoom.us"})
    rec = {}
    H._v2_active_start(rec, tmp_path)                         # Meet is off, the apps preview is on
    assert started == [1] and "active" in rec


def test_recovery_waits_for_the_lock_and_reads_the_note_again(tmp_path, monkeypatch):
    import json
    import threading
    fake = _note_with(tmp_path, monkeypatch)
    done = threading.Event()
    with ax._LOCK:                                            # a call is starting: it holds the lock
        t = threading.Thread(target=lambda: (ax.recover_tree(), done.set()))
        t.start()
        assert not done.wait(0.3)                             # recovery waits
        (tmp_path / "t.json").write_text(json.dumps({"pid": 42, "owner": 4242, "changed": {"AXManualAccessibility": False}}))
        monkeypatch.setattr(ax, "_alive", lambda pid: True)   # the new note belongs to a live call
    t.join(3)
    assert done.is_set() and fake.sets == [] and (tmp_path / "t.json").exists()


def test_a_note_is_restored_even_with_the_preview_turned_off(tmp_path, monkeypatch):
    from mint.core import prefs
    from mint.tools import meetings
    fake = _note_with(tmp_path, monkeypatch, owner=4242)
    monkeypatch.setattr(ax, "_alive", lambda pid: False)
    monkeypatch.setattr(prefs, "get", lambda key: None)                    # the preview is off
    monkeypatch.setattr(meetings, "NATIVE_NOTE", tmp_path / "t.json")
    ax.start_recovery().join(3)
    assert fake.vals == {"AXManualAccessibility": False, "AXEnhancedUserInterface": False}


def test_the_note_path_is_the_same_in_both_modules():
    from mint.tools import meetings
    assert meetings.NATIVE_NOTE == ax.STATE_FILE


# ---- eighth audit round ----

def test_the_gate_needs_the_same_name_not_a_longer_one():
    assert not ax.same_person("Sam Lee-Park", ["Sam Lee"], loose=False)
    assert not ax.same_person("Sam Lee Park", ["Sam Lee"], loose=False)
    assert ax.same_person("Sam Lee", ["Sam Lee"], loose=False)
    assert ax.same_person("Lee, Sam", ["Sam Lee"], loose=False)
    assert ax.same_person("Ludwig van Beethoven", ["Ludwig van Beethoven"], loose=False)
    # the loose match still drops a longer name from the speakers
    assert ax.same_person("Sam Lee-Park", ["Sam Lee"])


def test_another_sam_lee_park_does_not_open_the_gate(tmp_path):
    w = win(tile("Sam Lee-Park, Computer audio unmuted, Video on"),
            tile("Boss, Computer audio unmuted, Video on, Active speaker"))
    assert _own(tmp_path, "zoom", w, ["Sam Lee"]) == []


def test_the_tests_never_see_the_real_teams_note():
    from mint.tools import meetings
    assert "Application Support/Mint/teams-tree-ask.json" not in str(ax.STATE_FILE)
    assert "Application Support/Mint/teams-tree-ask.json" not in str(meetings.NATIVE_NOTE)


# ---- ninth audit round ----

def test_the_gate_keeps_names_made_of_particles_and_tells_suffixes_apart():
    assert ax.same_person("Anh Le", ["Anh Le"], loose=False)
    assert ax.same_person("Nguyen Van", ["Van Nguyen"], loose=False)
    assert not ax.same_person("Van Nguyen", ["Van Tran"], loose=False)
    assert not ax.same_person("Alex Morgan Sr", ["Alex Morgan Jr"], loose=False)
    assert not ax.same_person("Alex Morgan II", ["Alex Morgan III"], loose=False)
    assert ax.same_person("Alex Morgan Jr", ["Alex Morgan Jr."], loose=False)
    assert ax.same_person("Alex Morgan Jr", ["Alex Morgan"])                        # the loose match is unchanged


def test_the_account_name_lookup_is_never_the_real_one():
    assert ax.own_names(prefs_name="", meta={}) == []


# ---- tenth audit round ----

def test_a_one_word_name_never_makes_a_teams_tile_me(tmp_path):
    w = win(node("AXButton", i="hangup-button"),
            teams_menu("Alex Morgan, Unmuted, speaking, Context menu is available", "Alex Morgan"),
            teams_menu("Alex, Muted, Context menu is available", "Alex"))
    assert ax.read_teams(w, my_names=["Alex"]).me is None
    assert _own(tmp_path, "teams", w, ["Alex"]) == []          # nobody positively the user: nothing written


def test_a_full_name_still_makes_a_teams_tile_me(tmp_path):
    w = win(node("AXButton", i="hangup-button"),
            teams_menu("Alex Morgan, Unmuted, Context menu is available", "Alex Morgan"),
            teams_menu("Sam Lee, speaking, Context menu is available", "Sam Lee"))
    assert ax.read_teams(w, my_names=["Alex Morgan"]).me == "Alex Morgan"
    d = tmp_path / "d"
    d.mkdir()
    assert _own(d, "teams", w, ["Alex Morgan"]) == [["Sam Lee"]]


def test_the_strict_gate_tells_particles_and_suffixes_apart():
    def strict(a, b):
        return ax.same_person(a, [b], loose=False)
    assert not strict("Jan van Dijk", "Jan de Dijk")
    assert not strict("Van Anh Nguyen", "Anh Nguyen")
    assert not strict("Sam Lee Jr", "Sam Lee")
    assert strict("Jan van Dijk", "Dijk, Jan van")
    assert strict("Van Nguyen", "Nguyen Van") and strict("Anh Le", "Anh Le")


def test_a_name_with_a_suffix_word_inside_still_matches():
    assert ax.same_person("Md Rahim", ["Md Rahim"], loose=False)
    assert ax.same_person("Alex Morgan Jr", ["Alex Morgan Jr."], loose=False)
    assert not ax.same_person("Alex Morgan Sr", ["Alex Morgan Jr"], loose=False)


# ---- eleventh audit round ----

def test_two_different_self_tags_in_one_reading_mean_nobody_is_known(tmp_path):
    w = win(tile("Alex Morgan (me), Computer audio unmuted, Video on, Active speaker"),
            tile("Bob (me), Computer audio unmuted, Video on"),            # a remote name that contains the tag
            tile("Kim Wu, Computer audio unmuted, Video on, Active speaker"))
    r = ax.read_zoom(w)
    assert r.me is None and r.ambiguous
    assert _own(tmp_path, "zoom", w, ["Alex Morgan"]) == []


def test_the_same_name_tagged_twice_is_still_the_user():
    w = win(tile("Alex Morgan (me), Computer audio unmuted, Video on"),
            node("AXOutline", d="Participants list", k=[node("AXRow", k=[node("AXStaticText", v="Alex Morgan (Host, me)")])]))
    r = ax.read_zoom(w)
    assert r.me == "Alex Morgan" and not r.ambiguous


def test_two_self_marks_in_teams_and_webex_are_ambiguous():
    t = win(node("AXOutline", d="Participants", k=[node("AXRow", d="Alex Morgan (You), Unmuted"),
                                                   node("AXRow", d="Bob (You), Muted")]))
    r = ax.read_teams(t)
    assert r.me is None and r.ambiguous
    w = win(node("AXOutline", d="Participants (2)", k=[node("AXRow", d="Alex Morgan, me, speaking"),
                                                       node("AXRow", d="Bob, me, muted")]))
    r = ax.read_webex(w)
    assert r.me is None and r.ambiguous


def test_there_is_one_particle_list_that_both_users_agree_on():
    assert ax._proper_name("Maria dos Santos") and ax._proper_name("Ludwig van Beethoven")
    assert ax.same_person("Maria dos Santos", ["Maria dos Santos"], loose=False)
    assert not ax.same_person("Maria dos Santos", ["Maria das Santos"], loose=False)
    assert open(ax.__file__).read().count("\n_PARTICLES = ") == 1


def test_a_one_character_cjk_name_never_opens_the_gate():
    assert not ax.same_person("李", ["李"], loose=False)
    assert ax.same_person("李明", ["李 明"], loose=False)
    assert ax.same_person("山田太郎", ["山田 太郎"], loose=False)


# ---- twelfth audit round ----

def test_marks_inside_names_are_kept_so_different_thai_and_hindi_names_differ():
    for strict in (True, False):
        loose = not strict
        assert not ax.same_person("สมชาย ใจดี", ["สมชาย ใจดู"], loose=loose)
        assert not ax.same_person("अनिल मेहता", ["अनीता मेहता"], loose=loose)
        assert ax.same_person("สมชาย ใจดี", ["สมชาย ใจดี"], loose=loose)
        assert ax.same_person("मेहता, अनिल", ["अनिल मेहता"], loose=loose)
    assert ax._name_tokens("अनिल मेहता") == ["अनिल", "मेहता"]            # the marks stay inside the words
    assert ax._name_tokens("José García") == ["jose", "garcia"]            # Latin accents still go


def test_the_tests_never_ask_this_mac_for_accessibility():
    assert ax.trusted() is False


def test_a_ui_word_after_active_speaker_is_not_a_person():
    w = win(node("AXButton", i="hangup-button"),
            node("AXStaticText", v="Active speaker View"),
            node("AXStaticText", v="Speaking now Settings"),
            node("AXStaticText", v="Active speaker: Chat"),
            node("AXStaticText", v="Active speaker: Kim Wu"))
    assert ax.read_teams(w).speaking == ["Kim Wu"]


# ---- thirteenth audit round ----

def test_a_label_with_any_ui_word_is_not_a_person():
    for label in ("Share Screen", "Gallery View", "Raise Hand", "Mute All", "Active Speaker", "Speaker View",
                  "Live Captions", "Meeting Chat", "Computer Audio", "Turn Off Camera"):
        assert not ax._proper_name(label), label
    assert ax._proper_name("Kim Wu") and ax._proper_name("Maria dos Santos")
    w = win(node("AXButton", i="hangup-button"), node("AXGroup", d="Gallery View, speaking"),
            node("AXGroup", d="Share Screen is speaking"), node("AXStaticText", v="Active speaker: Raise Hand"),
            node("AXGroup", d="Kim Wu, speaking"))
    assert ax.read_teams(w).speaking == ["Kim Wu"]
