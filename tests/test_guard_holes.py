# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Ways a change could get past the guard's question."""
import pytest

from mint.core import config, guard


@pytest.mark.parametrize("words,answer", [
    ("yes", True), ("Yes, go ahead.", True), ("yeah do it", True), ("okay, sure", True), ("haan kar do", True),
    ("yes, no problem", True), ("no", False), ("okay don't", False), ("ok, don’t do that", False), ("ok no", False),
    ("yes... no wait", False), ("sure, wait", False), ("haan mat karo", False), ("sure, but not that one", None),
    ("ok what's the weather", None), ("okay is that the old one?", None), ("the weather", None)])
def test_only_a_plain_yes_approves(words, answer):
    assert guard.verdict(words) is answer


def test_a_named_file_is_found_the_way_write_file_finds_it(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    saved = config.storage("Documents") / "guard-plan.md"
    saved.write_text("keep me\n")
    try:
        for name in ("guard-plan.md", "mint/Documents/guard-plan.md", f'"{saved}"'):
            found = guard.assess("write_file", {"path": name, "mode": "overwrite", "content": ""})
            assert found is not None and "guard-plan.md" in found.lines[0], name
        assert guard.assess("write_file", {"path": "guard-new.md", "mode": "overwrite"}) is None
    finally:
        saved.unlink()


@pytest.mark.parametrize("words,answer", [
    ("ok, remind me to buy milk", None), ("sure, play some music", None), ("ok delete them", True),
    ("okay that's fine", True), ("yes, delete the old one", True), ("हाँ", True), ("हाँ, कर दो", True),
    ("Okay… open Spotify", None), ("ok; open Safari", None), ("sure—play a song", None), ("ok: send it to Bob", None),
    ("जी, आज मौसम कैसा है", None), ("जी, मेरे लिए दूध का रिमाइंडर लगाओ", None), ("जी बाद में", None), ("हा हा", None),
    ("ठीक है, दूध का रिमाइंडर लगाओ", None), ("theek hai, gaana bajao", None), ("do it later", None),
    ("yes, leave them alone", None), ("yes, remind me tomorrow", None), ("haan baad mein", None),
    ("जी, कर दो", True), ("जी कर दीजिए", True), ("ठीक है, हटा दो", True), ("theek hai, kar do", True), ("कर दो", True),
    ("जी हाँ", True), ("ठीक है", True), ("नहीं", False), ("जी नहीं", False), ("हाँ... नहीं रुको", False),
    ("मौसम कैसा है", None)])
def test_a_new_request_is_not_a_yes_and_hindi_is_understood(words, answer):
    assert guard.verdict(words) is answer


def _open(monkeypatch):
    p = guard.Pending("q1", guard.Danger("delete", "delete a file"), "Mint", False)
    monkeypatch.setattr(guard, "_pending", {"q1": p})
    monkeypatch.setattr(guard, "SETTLE", 0.3)
    return p


def test_a_spoken_yes_that_goes_on_as_a_no_is_a_no(monkeypatch):
    p = _open(monkeypatch)
    assert guard.heard("ok", spoken=True) and p.answer is None
    guard.heard("ok no wait", spoken=True)
    p.event.wait(1)
    assert p.answer is False


def test_a_spoken_yes_that_goes_on_as_something_else_leaves_it_open(monkeypatch):
    p = _open(monkeypatch)
    guard.heard("ok", spoken=True)
    assert not guard.heard("ok what's the weather", spoken=True)
    assert not p.event.wait(0.8) and p.answer is None


def test_a_spoken_yes_counts_after_a_moment_and_a_typed_one_at_once(monkeypatch):
    p = _open(monkeypatch)
    guard.heard("yes, go ahead", spoken=True)
    assert p.event.wait(5) and p.answer is True
    p = _open(monkeypatch)
    assert guard.heard("yes") and p.answer is True


@pytest.mark.parametrize("words,answer", [("OK don't", False), ("Yes", True), ("ok what is this?", None), ("", None)])
def test_an_email_reply_is_read_the_same_way(monkeypatch, words, answer):
    import types

    from mint.app import email_remote
    given, asked = [], []
    monkeypatch.setattr(guard, "answer", lambda ident, yes, how="": given.append(yes) or True)
    bridge = types.SimpleNamespace(_question_of=lambda msg: "m", questions={"m": ("q1", None)}, audit=lambda *a: None,
                                   reply=lambda *a: asked.append(a))
    email_remote.Channel._guard_reply(bridge, None, types.SimpleNamespace(text=words, author="alex@example.com"))
    assert given == ([] if answer is None else [answer]) and bool(asked) == (answer is None)
