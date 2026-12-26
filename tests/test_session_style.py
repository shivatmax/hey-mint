# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A speaking style asked for by voice ends with its session, unless the user asked to keep it."""
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's tools import macOS frameworks")

from mint.app import live  # noqa: E402
from mint.core import prefs  # noqa: E402
from mint.tools import extra  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(extra, "_live_mint", lambda: None)
    extra.end_session_style()
    yield
    extra.end_session_style()


def test_a_style_lasts_for_the_session_only():
    live.typed("talk like a rude pirate")
    extra._set_voice({"style": "a rude pirate"})
    assert extra.speaking_style() == "a rude pirate" and not prefs.get("speaking_style")


def test_it_ends_after_a_long_quiet(monkeypatch):
    live.typed("be rude to me")
    extra._set_voice({"style": "rude"})
    monkeypatch.setattr(extra, "_style_used", extra._style_used - extra.STYLE_QUIET - 1)
    assert extra.speaking_style() == ""


def test_a_new_conversation_ends_it_and_the_saved_one_returns():
    prefs.set("speaking_style", "calm")
    live.typed("be rude to me")
    extra._set_voice({"style": "rude"})
    assert extra.speaking_style() == "rude"
    extra.end_session_style()
    assert extra.speaking_style() == "calm"


@pytest.mark.parametrize("asked", ["always talk slowly", "from now on speak like a pirate",
                                   "keep talking like that", "remember to speak softly"])
def test_asked_to_keep_it_is_saved(asked):
    live.typed(asked)
    extra._set_voice({"style": "slow"})
    assert prefs.get("speaking_style") == "slow" and extra.speaking_style() == "slow"


def test_normal_clears_both():
    prefs.set("speaking_style", "calm")
    live.typed("talk normally")
    extra._set_voice({"style": "normal"})
    assert extra.speaking_style() == "" and not prefs.get("speaking_style")
