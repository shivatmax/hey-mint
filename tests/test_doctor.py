# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""`mint --doctor`: one line per check, the key shown only as ••••last4, a ✗ makes the exit code non-zero, and one
check that breaks never stops the rest. No network and no real key: the Google check is replaced."""
import json
import time
from pathlib import Path

import pytest

try:
    from mint.app import doctor
except ImportError:
    from mint import doctor

FAKE = "AIza" + "TEST" * 7 + "1234"   # (split, so the export's key scan doesn't flag it)
MARKS = (doctor.OK, doctor.WARN, doctor.BAD)


@pytest.fixture
def quiet(monkeypatch, tmp_path):
    """A made-up key, Google never asked, and no real support folders to measure."""
    monkeypatch.setenv("GEMINI_API_KEY", FAKE)
    monkeypatch.delenv("GEMINI_API_KEY_2", raising=False)
    monkeypatch.setattr(doctor, "_verify", lambda key, timeout=doctor.NET_TIMEOUT: ("ok", ""))
    monkeypatch.setattr(doctor, "RUNTIMES", (("Mint", tmp_path / "Mint"), ("Hey Mint", tmp_path / "Hey Mint")))
    monkeypatch.setattr(doctor, "_on_this_mac", lambda: False)          # (whatever this Mac has downloaded)
    return monkeypatch


def _lines(out: str) -> list[str]:
    return [line for line in out.splitlines() if line[:1] in MARKS]


def test_one_line_per_check_and_an_int(quiet, capsys):
    code = doctor.run()
    out = capsys.readouterr().out
    assert isinstance(code, int)
    lines = _lines(out)
    assert len(lines) == len(doctor.CHECKS)
    for (title, _check), line in zip(doctor.CHECKS, lines, strict=True):
        assert line[2:].startswith(title)
    assert FAKE not in out
    key_line = next(line for line in lines if line[2:].startswith("Gemini key"))
    assert key_line.startswith(doctor.OK) and "••••1234" in key_line


def test_a_bad_key_is_a_cross_and_a_non_zero_exit(quiet, capsys):
    quiet.setattr(doctor, "_verify", lambda key, timeout=0: ("bad", "Google says this key isn't valid."))
    assert doctor.run() != 0
    out = capsys.readouterr().out
    line = next(line for line in _lines(out) if line[2:].startswith("Gemini key"))
    assert line.startswith(doctor.BAD) and "→" in line          # what to do about it
    assert FAKE not in out


def test_no_key_is_a_cross(quiet, capsys):
    quiet.delenv("GEMINI_API_KEY", raising=False)
    assert doctor.run() == 1
    assert any(line.startswith(doctor.BAD + " Gemini key") for line in _lines(capsys.readouterr().out))


def test_offline_is_only_a_warning(quiet):
    quiet.setattr(doctor, "_verify", lambda key, timeout=0: ("offline", "no answer"))
    mark, words, hint = doctor.check_key()
    assert mark == doctor.WARN and hint and FAKE not in words


def test_the_google_check_gives_up_quickly(monkeypatch):
    try:
        from mint.ui import onboarding
    except ImportError:
        from mint import onboarding
    monkeypatch.setattr(onboarding, "_verify_key", lambda key: time.sleep(3) or ("ok", ""))
    started = time.monotonic()
    assert doctor._verify(FAKE, timeout=0.2)[0] == "offline"
    assert time.monotonic() - started < 2


def test_a_broken_check_never_stops_the_rest(quiet, capsys):
    def boom():
        raise RuntimeError("no such thing")
    quiet.setattr(doctor, "CHECKS", (("First", boom), ("Second", lambda: (doctor.BAD, "broken", "fix it")),
                                      ("Third", lambda: (doctor.OK, "fine", ""))))
    assert doctor.run() == 1
    lines = _lines(capsys.readouterr().out)
    assert [line[:1] for line in lines] == [doctor.WARN, doctor.BAD, doctor.OK]
    assert "no such thing" in lines[0] and "fix it" in lines[1]


def test_telegram_on_without_a_token_is_a_cross(monkeypatch):
    try:
        from mint.core import prefs
    except ImportError:
        from mint import prefs
    monkeypatch.setattr(prefs, "get", lambda key: key == "telegram_enabled")
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    assert doctor.check_telegram()[0] == doctor.BAD


def test_the_key_is_masked():
    assert doctor._mask(FAKE) == "••••1234"
    assert doctor._mask("short") == "••••"


def test_statusline_check_talks_about_the_context_meter(monkeypatch):
    try:
        from mint.tools import agent_hooks
    except ImportError:
        from mint import agent_hooks
    monkeypatch.setattr(agent_hooks, "statusline_installed", lambda: True)
    assert "usage limits" not in doctor.check_statusline()[1] and "context" in doctor.check_statusline()[1]
    monkeypatch.setattr(agent_hooks, "statusline_installed", lambda: False)
    assert "Its usage limits" not in doctor.check_statusline()[2] and "turn on" in doctor.check_statusline()[2]


def test_the_google_check_uses_the_function_of_the_moment_it_was_asked(monkeypatch):
    """CI (6 Dec): on a busy runner the check's thread started after the test had ended; it looked the check up
    then, got the real one back, and called Google. The check is taken when _verify is called."""
    try:
        from mint.ui import onboarding
    except ImportError:
        from mint import onboarding
    started = []

    class LateThread:                                    # a thread that only starts once the caller has moved on
        def __init__(self, target, **_):
            started.append(target)

        def start(self):
            pass

        def join(self, timeout=None):
            pass
    monkeypatch.setattr(doctor.threading, "Thread", LateThread)
    calls = []
    monkeypatch.setattr(onboarding, "_verify_key", lambda key: calls.append("fake") or ("ok", ""))
    assert doctor._verify(FAKE, timeout=0.01)[0] == "offline"
    monkeypatch.setattr(onboarding, "_verify_key", lambda key: calls.append("real") or ("ok", ""))
    started[0]()                                         # now it runs
    assert calls == ["fake"]


def _row(capsys, name):
    doctor.run(as_json=True)
    return next(c for c in json.loads(capsys.readouterr().out)["checks"] if c["name"] == name)


def test_json_has_no_key_in_googles_own_words(quiet, capsys):
    quiet.setattr(doctor, "_verify", lambda key, timeout=1: ("bad", f"Google refused it: Consumer 'api_key:{key}' has been suspended"))
    quiet.setattr(doctor, "CHECKS", (("Gemini key", doctor.check_key),))
    row = _row(capsys, "Gemini key")
    assert FAKE not in str(row) and row["detail"].endswith("; not accepted by Google") and row["status"] == "bad"
    assert FAKE not in doctor._private("Disk", f"see {FAKE}") and "AIza" not in doctor._private("Disk", "x AIza" + "b" * 35)


def test_json_names_no_connected_service_in_the_hint(quiet, capsys):
    from types import SimpleNamespace

    from mint.tools import hub
    crm = SimpleNamespace(name="Acme Private CRM")
    quiet.setattr(hub, "connected", lambda: [])
    quiet.setattr(hub, "services", lambda: [crm])
    quiet.setattr(hub, "status", lambda s: "needs_signin")
    quiet.setattr(doctor, "CHECKS", (("Connectors", doctor.check_connectors),))
    row = _row(capsys, "Connectors")
    assert "Acme" not in str(row) and row["detail"] == "sign-in expired" and "Settings" in row["hint"]


def test_a_warning_a_check_prints_is_not_in_the_json(quiet, capsys):
    quiet.setattr(doctor, "CHECKS", (("Disk", lambda: print("[settings.json is not valid JSON]") or (doctor.OK, "fine", "")),))
    assert _row(capsys, "Disk")["detail"] == "fine"


def test_json_keeps_the_rest_of_the_line():
    none = "none connected (optional: Settings ▸ Connectors)"
    assert doctor._private("Connectors", none) == none
    assert doctor._private("Gemini key", "••••1234 from .env, key 2 ••••5678; offline") == "•••• from .env, key 2 ••••; offline"


def test_json_hides_whole_account_names_and_leaves_addresses_alone(monkeypatch):
    base = Path("/" + "Users")
    monkeypatch.setattr(doctor, "HOME", base / "al")
    assert doctor._private("App", f"{base}/alice/Applications/Mint.app") == "~/Applications/Mint.app"
    assert doctor._private("App", f"'{base}/al/x' {base}/al") == "'~/x' ~"
    monkeypatch.setattr(doctor, "HOME", Path("/root"))
    assert doctor._private("Updates", "https://example.com/install.sh") == "https://example.com/install.sh"


def test_json_has_no_key_home_or_account_names(quiet, capsys):
    quiet.setattr(doctor, "CHECKS", (*doctor.CHECKS[:3],
                                     ("Connectors", lambda: (doctor.OK, "connected: Acme Mail, Alex's Drive", "")),
                                     ("Mint's folder", lambda: (doctor.WARN, f"{doctor.HOME}/x alex@example.com",
                                                                f"see {doctor.HOME.parent / 'alex'}")),
                                     ("Boom", lambda: (_ for _ in ()).throw(ValueError("secret text")))))
    doctor.run(as_json=True)
    out = capsys.readouterr().out
    data = json.loads(out)
    assert [c["name"] for c in data["checks"]][-3:] == ["Connectors", "Mint's folder", "Boom"]
    assert {c["status"] for c in data["checks"]} <= {"ok", "warn", "bad"} and isinstance(data["ok"], bool)
    for secret in (FAKE, FAKE[-4:], "Acme Mail", "alex@example.com", str(doctor.HOME.parent / "alex"), str(doctor.HOME),
                   "secret text"):
        assert secret not in out, secret


def test_without_gemini_the_saved_key_is_not_even_checked(quiet):
    """"Mint runs on": This Mac. The check sent the key to Google, and without a key it showed a cross."""
    from mint.app import local_live
    from mint.core import gemini_keys
    asked = []
    quiet.setattr(doctor, "_verify", lambda key, timeout=0: asked.append(key) or ("ok", ""))
    quiet.setattr(doctor, "_on_this_mac", lambda: True)
    quiet.setattr(gemini_keys, "off", lambda: True)
    mark, words, _hint = doctor.check_key()
    assert (mark, asked) == (doctor.OK, []) and "not used" in words
    quiet.delenv("GEMINI_API_KEY", raising=False)
    quiet.setattr(gemini_keys, "off", lambda: False)
    assert doctor.check_key()[0] == doctor.OK
    quiet.setattr(local_live, "missing", lambda: ["brain", "ears"])
    assert doctor.check_models()[0] == doctor.BAD and "the brain and the speech model" in doctor.check_models()[1]
    quiet.setattr(local_live, "missing", lambda: [])
    assert doctor.check_models()[0] == doctor.OK
