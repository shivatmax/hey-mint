# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint's setup form refuses a look-alike value: Slack's Basic Information page shows the Client ID next to the
Client secret and Signing secret, and a secret pasted as the ID reaches Slack as "Invalid client_id parameter"."""

import pytest

try:
    from mint.core import vault
    from mint.tools import hub
    from mint.ui import hub_setup
except ImportError:
    from mint import hub, hub_setup, vault

SLACK_ID = "2652450873971.12801485503009"
HEX_SECRET = "0123456789abcdef0123456789abcdef"


@pytest.fixture
def box(tmp_path, monkeypatch):
    keys = {}
    monkeypatch.setattr(vault, "DIR", tmp_path / "connections")
    monkeypatch.setattr(vault, "FILE", tmp_path / "connections" / "vault.bin")
    monkeypatch.setattr(vault, "_keychain_get", lambda: keys.get("k", ""))
    monkeypatch.setattr(vault, "_keychain_set", lambda v: keys.__setitem__("k", v) or True)
    monkeypatch.setattr(hub, "DIR", tmp_path / "connections")
    monkeypatch.setattr(hub, "STATE", tmp_path / "connections" / "state.json")
    monkeypatch.setattr(hub, "BUILT_DIR", tmp_path / "connections" / "built")
    vault.reset_cache()
    hub.reset()
    yield
    vault.reset_cache()
    hub.reset()


def test_a_secret_pasted_as_slacks_client_id_is_refused(box):
    result = hub.save_pasted("slack", {"client_id": HEX_SECRET})
    assert result.startswith("not saved: ") and "Client secret" in result
    assert not vault.secrets("slack").get("client_id")
    assert hub.status(hub.get("slack")) == "setup"


def test_slacks_real_client_id_is_saved(box):
    assert hub.save_pasted("slack", {"client_id": f"  {SLACK_ID}\n"}) == "saved"
    assert vault.secrets("slack")["client_id"] == SLACK_ID


def test_an_earlier_wrong_id_asks_for_setup_again(box):
    vault.set_secret("slack", "client_id", HEX_SECRET)       # saved before Mint checked the shape
    assert hub.status(hub.get("slack")) == "setup"
    assert hub.connect("slack").startswith("NOT DONE: Slack needs a one-time setup")
    assert hub.save_pasted("slack", {"client_id": ""}).startswith("missing: client_id")


def test_a_refused_paste_keeps_the_earlier_right_one(box):
    assert hub.save_pasted("slack", {"client_id": SLACK_ID}) == "saved"
    assert hub.save_pasted("slack", {"client_id": HEX_SECRET}).startswith("not saved")
    assert vault.secrets("slack")["client_id"] == SLACK_ID


def test_invisible_characters_from_the_web_page_are_dropped(box):
    for pasted in (SLACK_ID + "\u200b", "\ufeff" + SLACK_ID, SLACK_ID.replace(".", "\u200d.")):
        assert hub_setup.first_wrong(hub.get("slack"), {"client_id": pasted}) is None
        assert hub.save_pasted("slack", {"client_id": pasted}) == "saved"
        assert vault.secrets("slack")["client_id"] == SLACK_ID


def test_only_ascii_digits_make_a_slack_id(box):
    assert hub.wrong_paste("slack", "client_id", "\u0661\u0662.\u0663")


def test_googles_client_id_must_end_in_its_domain(box):
    assert hub.wrong_paste("google", "client_id", "GOCSPX-abcdefghijklmnop")
    assert not hub.wrong_paste("google", "client_id", "123-abc.apps.googleusercontent.com")


def test_the_form_points_at_the_wrong_field(box):
    s = hub.get("google")
    wrong = hub_setup.first_wrong(s, {"client_id": "GOCSPX-x", "client_secret": "GOCSPX-x"})
    assert wrong and wrong[0] == "client_id" and "googleusercontent" in wrong[1]
    assert hub_setup.first_wrong(s, {"client_id": "1-a.apps.googleusercontent.com", "client_secret": "s"}) is None
    assert hub_setup.first_wrong(hub.get("slack"), {"client_id": ""}) is None


def test_fields_without_a_shape_take_anything(box):
    assert not hub.wrong_paste("github", "token", "anything at all")
    assert hub.wrong_paste("slack", "client_id", 12345)          # not text: a mismatch, not a crash
