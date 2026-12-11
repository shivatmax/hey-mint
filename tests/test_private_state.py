# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Tests never write the user's real Telegram pairing file. On a clean Mac (CI, 6 Dec) a Settings test asked for the
pairing code; with no ~/Library/Application Support/Mint/telegram.json yet, the bridge made a code and saved it there."""
try:
    from mint.app import telegram
except ImportError:
    from mint import telegram


def test_the_telegram_bridge_saves_to_the_tests_own_folder(tmp_path):
    assert telegram.bridge.state_path != telegram.STATE
    assert telegram.bridge.audit_path != telegram.AUDIT
    telegram.bridge.unpair()                       # saves, and makes a new pairing code (saved again)
    assert telegram.bridge.state_path.exists()
    assert telegram.bridge.state_path.parent == tmp_path


def test_after_a_test_the_bridge_still_saves_outside_the_real_folder(monkeypatch, tmp_path):
    """make ci (6 Dec): a background thread saved after its test had ended - when the per-test redirect was already
    undone - and wrote the real telegram.json. Once a test's own redirect is gone, the session's folder remains."""
    import conftest
    assert telegram.bridge.state_path.parent == tmp_path        # this test's own folder...
    monkeypatch.undo()                                          # ...undone, as after the test
    assert telegram.bridge.state_path == conftest.SESSION_TELEGRAM["state_path"] != telegram.STATE
    assert telegram.bridge.audit_path == conftest.SESSION_TELEGRAM["audit_path"] != telegram.AUDIT


def test_a_connector_guide_is_never_made_in_the_background_by_a_test():
    """make ci (11 Dec): a connect flow in tests/test_connector_audit_fixes.py started connector_guide.ensure_later's
    background thread ("guide-tasky"); it outlived the test and called Gemini inside a later test (the network guard
    caught it). Tests never start that thread; a test of ensure_later itself patches it in explicitly."""
    import threading
    from mint.tools import connector_guide
    connector_guide.ensure_later("tasky-test")
    assert not any(t.name == "guide-tasky-test" for t in threading.enumerate())
