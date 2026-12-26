# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The meeting windows (the pill and its offer, the Copilot cards, the notes review) show on every Space, over full-screen
calls, on the display the user is on, and come back to the front when the Space changes. No real window is shown."""
import sys
import types

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's modules import macOS frameworks")

AppKit = pytest.importorskip("AppKit")

from mint.ui import copilot_card, meeting_pill, meeting_review_window, spaces  # noqa: E402

WANT = (AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
        | AppKit.NSWindowCollectionBehaviorStationary | AppKit.NSWindowCollectionBehaviorIgnoresCycle)


class FakePanel:
    def __init__(self):
        self.calls, self.visible, self.origin = [], False, None

    def setCollectionBehavior_(self, v): self.behavior = v
    def setLevel_(self, v): self.level = v
    def setHidesOnDeactivate_(self, v): self.hides = v
    def setCanHide_(self, v): self.can_hide = v
    def setReleasedWhenClosed_(self, v): self.released = v
    def orderFrontRegardless(self): self.calls.append("front"); self.visible = True
    def orderOut_(self, _): self.calls.append("out"); self.visible = False
    def frame(self): return AppKit.NSMakeRect(0, 0, 200, 34)
    def setFrameOrigin_(self, p): self.origin = p
    def isVisible(self): return self.visible


def test_configure_sets_every_space_behaviour_and_level():
    p = FakePanel()
    spaces.configure(p)
    assert p.behavior & WANT == WANT
    assert p.level == AppKit.NSStatusWindowLevel + 1 and p.level > AppKit.NSFloatingWindowLevel
    assert p.hides is False and p.can_hide is False and p.released is False


def test_pick_screen_prefers_the_call_window_then_the_mouse():
    frames = [(0, 0, 1000, 800), (1000, 0, 1000, 800)]
    assert spaces.pick_screen(frames, (1100, 100, 600, 400), (10, 10)) == 1      # call on display 2, mouse on 1
    assert spaces.pick_screen(frames, (900, 100, 300, 300), (10, 10)) == 1      # most overlap wins (200 wide vs 100)
    assert spaces.pick_screen(frames, None, (1500, 10)) == 1
    assert spaces.pick_screen(frames, None, None) == 0
    assert spaces.pick_screen([], None, None) is None


class FakeCenter:
    def __init__(self):
        self.blocks, self.removed = {}, []

    def addObserverForName_object_queue_usingBlock_(self, name, obj, queue, block):
        self.blocks[name] = block
        return ("token", name)

    def removeObserver_(self, token): self.removed.append(token)


def test_watcher_registers_only_while_started_and_fires_on_space_change():
    center, hits = FakeCenter(), []
    w = spaces.SpaceWatcher(lambda: hits.append(1), center=center, names=("space", "screens"))
    assert not w.watching
    w.start()
    w.start()
    assert w.watching and set(center.blocks) == {"space", "screens"}
    center.blocks["space"](None)
    assert hits == [1]
    w.stop()
    assert not w.watching and len(center.removed) == 2


def test_watcher_default_names_include_the_space_notification():
    assert "NSWorkspaceActiveSpaceDidChangeNotification" in spaces.SpaceWatcher.NAMES
    assert AppKit.NSWorkspaceActiveSpaceDidChangeNotification == "NSWorkspaceActiveSpaceDidChangeNotification"


def _pill_with_fake_panel(monkeypatch, state):
    center = FakeCenter()
    pill = meeting_pill.Pill(lambda: state, {})
    pill.watcher = spaces.SpaceWatcher(pill.reshow, center=center, names=("space",))
    pill.panel = FakePanel()
    monkeypatch.setattr(pill, "_build", lambda items: None)
    monkeypatch.setattr(pill, "_place", lambda: pill.panel.calls.append("place"))
    monkeypatch.setattr(pill, "_ticking", lambda on: None)
    return pill, center


def test_space_change_re_shows_the_pill_and_hiding_stops_watching(monkeypatch):
    pill, center = _pill_with_fake_panel(monkeypatch, {"mode": "recording", "title": "Standup", "elapsed": 5})
    pill.update()
    assert pill.visible and pill.watcher.watching
    pill.panel.calls.clear()
    center.blocks["space"](None)                     # the user switches desktop
    assert pill.panel.calls == ["place", "front"]
    pill.state_fn = lambda: None
    pill.update()
    assert not pill.watcher.watching and not pill.visible
    pill.panel.calls.clear()
    pill.reshow()                                    # a late notification while hidden does nothing
    assert pill.panel.calls == []


def test_offer_pill_is_watched_too(monkeypatch):
    pill, _center = _pill_with_fake_panel(monkeypatch, {"mode": "offer", "title": "Call"})
    pill.update()
    assert pill.visible and pill.watcher.watching


def test_real_pill_panel_is_an_all_spaces_window():
    pill = meeting_pill.Pill(lambda: {"mode": "offer"}, {})
    try:
        pill._build(meeting_pill.layout({"mode": "offer"}))
    except Exception as exc:                        # no window server (headless CI)
        pytest.skip(f"no window system: {exc}")
    panel = pill.panel
    assert panel.collectionBehavior() & WANT == WANT
    assert panel.level() == AppKit.NSStatusWindowLevel + 1
    assert not panel.hidesOnDeactivate() and not panel.canHide()


def test_real_copilot_card_panel_is_an_all_spaces_window():
    try:
        panel = copilot_card.CardStack._make()
    except Exception as exc:
        pytest.skip(f"no window system: {exc}")
    assert panel.collectionBehavior() & WANT == WANT
    assert panel.level() == AppKit.NSStatusWindowLevel + 1
    assert not panel.hidesOnDeactivate() and not panel.canHide()


def test_review_window_is_all_spaces_and_watches_only_when_open():
    model = types.SimpleNamespace(rows=lambda: [], title="t", date_text="", notice="", targets=[], folder="/nonexistent")
    win = meeting_review_window.ReviewWindow("/nonexistent", model=model)
    try:
        win.build()
    except Exception as exc:
        pytest.skip(f"no window system: {exc}")
    panel = win.panel
    assert panel.collectionBehavior() & WANT == WANT
    assert panel.level() == AppKit.NSStatusWindowLevel
    assert not panel.canHide()
    assert not win.watcher.watching


def test_card_stack_reshow_follows_a_space_change(monkeypatch):
    stack = copilot_card.CardStack()
    a, b = FakePanel(), FakePanel()
    stack.panels = {1: a, 2: b}
    monkeypatch.setattr(stack, "_place", lambda: None)
    stack.reshow()
    assert a.calls == ["front"] and b.calls == ["front"]
    stack.panels = {}
    stack.reshow()
