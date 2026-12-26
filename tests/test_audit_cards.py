# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What an independent audit of the cards found (22 Dec): outcomes gone before anyone was back at the Mac, a card in
the way of a newer one, a typed answer thrown away in silence, "Recent" kept after "forget"."""
import time
from types import SimpleNamespace

import pytest

pytest.importorskip("AppKit")

from mint.app import outcomes, questions  # noqa: E402
from mint.core import powerstate  # noqa: E402
from mint.screen import operator as op  # noqa: E402
from mint.ui import island as isl  # noqa: E402

from test_stuck_cards import _build, _failed_run, world  # noqa: E402,F401


def _island(*scenes):
    i = isl.Island()
    i.providers = [s.provide for s in scenes]
    return i


def _locked_for(monkeypatch, module, seconds):
    """The Mac has been locked for the last `seconds`, up to now."""
    real, spent = time.time, powerstate.away_time()
    monkeypatch.setattr(module.time, "time", lambda: real() + seconds)
    monkeypatch.setattr(powerstate, "away_time", lambda: spent + seconds)


def test_a_failure_waits_for_the_user_to_be_back(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(powerstate, "away", lambda: True)
    _failed_run()
    _build(isl.FailedScene())
    _locked_for(monkeypatch, op, op.FAILED_UNSEEN + 5)
    assert op.failed_card()


def test_a_result_waits_for_the_user_to_be_back(world, monkeypatch):  # noqa: F811
    outcomes.clear()
    monkeypatch.setattr(powerstate, "away", lambda: True)
    outcomes.add("screen", "done", "book a table", "Booked.")
    _build(isl.ResultScene())
    _locked_for(monkeypatch, outcomes, 3600)
    assert outcomes.card()


def test_an_answer_card_shows_over_an_old_failure(world):  # noqa: F811
    _failed_run()
    i = _island(isl.FailedScene())
    card = isl.InfoCard({"kind": "count", "count": 12, "title": "unread emails"})
    i.pushed = [(card, time.time() + 20)]
    assert i._pick(time.time()) is card
    i.pushed = []
    assert isinstance(i._pick(time.time()), isl.FailedScene)


def test_a_dropped_file_gets_its_choices_over_a_question(world, monkeypatch):  # noqa: F811
    world.pause()
    monkeypatch.setattr(isl.island, "dragging", False, raising=False)
    drop = isl.DropScene()
    drop.mode, drop.dropped_at = "actions", time.time()
    assert _island(drop, isl.AskScene())._pick(time.time()) is drop


def test_a_typed_answer_that_comes_too_late_says_so(world, monkeypatch):  # noqa: F811
    from PyObjCTools import AppHelper

    from mint.ui import answer_window
    world.pause()
    (question,) = questions.waiting()
    window = answer_window.build(question)
    op._drop_parked()
    monkeypatch.setattr(answer_window, "_later", lambda fn: fn())
    monkeypatch.setattr(AppHelper, "callAfter", lambda fn, *a: fn(*a))
    closed = []
    window.panel = SimpleNamespace(close=lambda: closed.append(1))
    window.field.setStringValue_("use the work account")
    window.submit()
    assert "not sent" in str(window.hint.stringValue()) and not closed
    assert str(window.field.stringValue()) == "use the work account"


def test_an_answer_that_arrives_closes_the_window(world, monkeypatch):  # noqa: F811
    from PyObjCTools import AppHelper

    from mint.ui import answer_window
    world.pause()
    (question,) = questions.waiting()
    monkeypatch.setattr(answer_window, "_later", lambda fn: fn())
    monkeypatch.setattr(AppHelper, "callAfter", lambda fn, *a: fn(*a))
    monkeypatch.setattr(isl, "_notify_mint", lambda words: None)
    for source in ("", "Codex"):                 # (another app's job: "" is what a sent answer gives back too)
        closed = []
        window = answer_window.build(dict(question, source=source, approval=False,
                                          send=lambda w, p, s=source: "" if s else "(sent)"))
        window.panel = SimpleNamespace(close=lambda: closed.append(1))
        window.field.setStringValue_("use the work account")
        window.submit()
        assert closed


def test_forgetting_conversations_forgets_recent_too(monkeypatch, tmp_path):
    from mint.knowledge import conversation, history_index, learner
    from mint.screen import repeat
    monkeypatch.setattr(conversation, "HISTORY", tmp_path / "h" / "history.jsonl")
    monkeypatch.setattr(conversation, "_state_path", lambda: tmp_path / "h" / "state.json")
    monkeypatch.setattr(conversation, "forgotten_files", lambda: [])      # (the real ones are the user's logs)
    monkeypatch.setattr(conversation, "forgotten_folders", lambda: [])
    monkeypatch.setattr(type(conversation.memory), "_wipe_derived", lambda self: None)
    monkeypatch.setattr(history_index, "reset", lambda path: None)
    monkeypatch.setattr(learner.learner, "forget", lambda: None)
    monkeypatch.setattr(repeat, "forget_all", lambda: None)
    monkeypatch.setenv("MINT_LITE_DIR", str(tmp_path))
    outcomes.clear()
    outcomes.add("screen", "done", "book a table", "Booked.")
    outcomes.publish()
    conversation.memory.clear()
    assert not outcomes.recent()
    assert "book a table" not in (tmp_path / "menu-work.json").read_text()


@pytest.mark.parametrize("words", ["Say “yes” or “no” · “yes to all” for all 2", "Say “yes” or “no” · also on Telegram"])
def test_the_guard_cards_hint_shows_whole(words):
    from mint.core import guard
    card = guard._GuardCard()
    card.hint.setStringValue_(words)
    assert card.hint.cell().cellSize().width <= card.hint.frame().size.width
    x, y = card.hint.frame().origin.x, card.hint.frame().origin.y
    w, h = card.hint.frame().size.width, card.hint.frame().size.height
    for button in (card.yes, card.no, card.typed):
        b = button.frame()
        assert x + w <= b.origin.x or b.origin.x + b.size.width <= x or y + h <= b.origin.y or \
            b.origin.y + b.size.height <= y


def test_how_many_wait_is_kept_right(world):  # noqa: F811
    world.pause("one")
    world.pause("two")
    scene = isl.AskScene()
    _, _, words = _build(scene)
    assert "1 more waiting" in words
    before = scene.signature()
    op._parked_before.clear()
    scene.provide(time.time())
    scene.tick(time.time())
    assert scene.signature() == before                   # not drawn anew: that would restart Yes's wait
    assert "more waiting" not in str(scene.hint.stringValue())


# --- the second round -------------------------------------------------------------------------------------------------

class _Clock:
    """Time that a test moves; while `locked`, it also counts as time nobody could see the screen."""

    def __init__(self, monkeypatch):
        self.t, self.gone, self.locked = time.time(), 0.0, False
        monkeypatch.setattr(time, "time", lambda: self.t)
        monkeypatch.setattr(powerstate, "away", lambda: self.locked)
        monkeypatch.setattr(powerstate, "away_time", lambda: self.gone)

    def run(self, seconds):
        self.t += seconds
        self.gone += seconds if self.locked else 0


@pytest.mark.parametrize("failed", [True, False])
def test_a_card_drawn_on_a_locked_screen_counts_from_when_it_is_seen(world, monkeypatch, failed):  # noqa: F811
    clock = _Clock(monkeypatch)
    clock.locked = True
    outcomes.clear()
    if failed:
        _failed_run()
        outcomes.clear()
    else:
        outcomes.add("screen", "done", "book a table", "Booked.")
    scene, card, shows = (isl.FailedScene(), op.failed_card, op.FAILED_SHOWS) if failed else \
        (isl.ResultScene(), outcomes.card, outcomes.SHOWS["done"])
    _build(scene)
    clock.run(300)
    scene.tick(clock.t)
    clock.locked = False
    clock.run(1)
    assert scene.provide(clock.t) is scene
    scene.tick(clock.t)
    clock.run(shows - 2)
    assert card()
    clock.run(3)
    assert not card()


def test_a_failure_drawn_again_after_a_lock_keeps_its_time(world, monkeypatch):  # noqa: F811
    clock = _Clock(monkeypatch)
    _failed_run()
    scene = isl.FailedScene()
    _build(scene)
    clock.run(5)
    clock.locked = True
    clock.run(600)
    clock.locked = False
    _build(scene)
    clock.run(1)
    assert op.failed_card()
    clock.run(op.FAILED_SHOWS)
    assert not op.failed_card()


def test_only_what_was_asked_for_goes_over_a_failure(world):  # noqa: F811
    _failed_run()
    i = _island(isl.FailedScene())
    i.pushed = [(isl.NoticeCard({"kind": "list", "title": "Downloads finished", "items": []}), time.time() + 30)]
    assert isinstance(i._pick(time.time()), isl.FailedScene)
    card = isl.ScheduleCard({"day": "Monday", "date": "1 January", "events": []})
    i.pushed.append((card, time.time() + 40))
    assert i._pick(time.time()) is card


def test_why_there_is_no_yes_is_said_also_when_more_wait():
    scene = isl.AskScene()
    scene.ask = {"id": (1, 2), "title": "Codex asked: x", "question": "delete this line\n" * 60, "source": "Codex",
                 "approval": True, "send": None}
    scene.others = 1
    assert isl.TOO_LONG in scene._words()[2]


def test_forgetting_for_real_is_refused_in_a_test():
    from mint.knowledge import conversation
    with pytest.raises(AssertionError, match="tmp"):
        conversation.memory.clear()
