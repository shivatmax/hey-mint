# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The checkout's .env holds a contributor's real keys: no test may write it
(conftest redirects catalog.ENV_FILE to tmp_path for every test)."""
from mint.agents import catalog
from mint.core import config


def test_env_file_is_redirected_away_from_the_checkout(tmp_path):
    assert catalog.ENV_FILE == tmp_path / ".env"
    assert catalog.ENV_FILE != config.PROJECT_ROOT / ".env"


def test_writing_a_key_lands_in_tmp(tmp_path):
    assert catalog.ENV_FILE == tmp_path / ".env"         # never write the real file if the fixture is gone
    catalog._write_env("MINT_TEST_KEY", "not-a-real-key")
    assert (tmp_path / ".env").read_text() == "MINT_TEST_KEY=not-a-real-key\n"
