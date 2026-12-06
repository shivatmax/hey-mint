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
    assert str(telegram.bridge.state_path).startswith(str(tmp_path.parent.parent))
