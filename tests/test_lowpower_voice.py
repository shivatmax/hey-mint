# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Low-power listening (Dec 2026): with the voice lock on, Mint waited for "Hey Mint" through voice processing (echo
cancellation) all day - ~33% of a core plus ~8% in coreaudiod - because the voiceprint was recorded through it. A
second voiceprint, recorded on the plain microphone, lets it wait on the plain mic; the usual one stays for
conversations (which run through voice processing)."""
import json
import types

try:
    from mint.app import session as session_mod
    from mint.voice import voicelock
except ImportError:
    from mint import session as session_mod
    from mint import voicelock


def _profile(path, capture):
    path.write_text(json.dumps({"centroid": [0.1] * 192, "thresholds": {"0.8": 0.33}, "features": voicelock.FEATURES,
                                "level": 0.02, "enrolled_at": "2026-12-04 03:00", "capture": capture}))
    return path


def test_each_voiceprint_lives_in_its_own_file(tmp_path):
    usual = voicelock.VoiceLock(_profile(tmp_path / "voiceprint.json", "processed"))
    plain = voicelock.VoiceLock(_profile(tmp_path / "voiceprint-plain.json", "plain"), capture="plain")
    assert usual.enrolled and plain.enrolled and plain.path.name == "voiceprint-plain.json"
    plain.forget()
    assert not plain.enrolled and not (tmp_path / "voiceprint-plain.json").exists()
    assert (tmp_path / "voiceprint.json").exists()                  # forgetting one leaves the other


def test_the_voiceprint_follows_the_microphone(monkeypatch, tmp_path):
    usual = voicelock.VoiceLock(_profile(tmp_path / "a.json", "processed"))
    plain = voicelock.VoiceLock(_profile(tmp_path / "b.json", "plain"), capture="plain")
    monkeypatch.setattr(voicelock, "lock", usual)
    monkeypatch.setattr(voicelock, "plain", plain)
    gate = voicelock.Gate(usual)
    monkeypatch.setattr(voicelock, "listening_plain", True)
    assert voicelock.current() is plain and gate.lock is plain      # waiting on the plain mic
    monkeypatch.setattr(voicelock, "listening_plain", False)
    assert voicelock.current() is usual and gate.lock is usual      # in a conversation: echo cancellation
    plain.centroid = None                                           # not trained for the plain mic
    monkeypatch.setattr(voicelock, "listening_plain", True)
    assert voicelock.current() is usual
    other = voicelock.VoiceLock(tmp_path / "none.json")
    assert voicelock.Gate(other).lock is other                      # a lock given on purpose stays that lock


def test_the_plain_mic_allowance_only_without_a_plain_voiceprint(monkeypatch, tmp_path):
    plain = voicelock.VoiceLock(_profile(tmp_path / "b.json", "plain"), capture="plain")
    monkeypatch.setattr(voicelock, "plain", plain)
    monkeypatch.setattr(voicelock, "listening_plain", False)        # (restored after the test)
    monkeypatch.setattr(voicelock, "capture_shift", 0.0)
    audio = types.SimpleNamespace(echo_cancelled=False, plain_on_speakers=True)
    session_mod.Mint._voice_allowance(audio)
    assert voicelock.listening_plain and voicelock.capture_shift == 0.0      # its own voiceprint: no allowance
    plain.centroid = None
    session_mod.Mint._voice_allowance(audio)
    assert voicelock.capture_shift == voicelock.PLAIN_MIC                    # the usual one heard plain: allowance
    session_mod.Mint._voice_allowance(types.SimpleNamespace(echo_cancelled=True, plain_on_speakers=False))
    assert not voicelock.listening_plain and voicelock.capture_shift == 0.0


def test_with_a_plain_voiceprint_the_lock_waits_on_the_plain_mic(monkeypatch, tmp_path):
    try:
        from mint.core import prefs
    except ImportError:
        from mint import prefs
    values = {"quiet_while_waiting": True, "voice_lock": True}
    monkeypatch.setattr(prefs, "get", lambda key: values.get(key))
    plain = voicelock.VoiceLock(_profile(tmp_path / "b.json", "plain"), capture="plain")
    monkeypatch.setattr(voicelock, "plain", plain)
    assert session_mod.Mint._quiet_asleep_wanted(True)              # lock on + plain voiceprint: the plain mic
    plain.centroid = None
    assert not session_mod.Mint._quiet_asleep_wanted(True)          # only the usual voiceprint: echo cancellation
    assert session_mod.Mint._quiet_asleep_wanted(False)             # no lock: the plain mic, as before


def test_both_voiceprints_share_one_speaker_model(monkeypatch, tmp_path):
    usual = voicelock.VoiceLock(tmp_path / "a.json")
    plain = voicelock.VoiceLock(tmp_path / "b.json", capture="plain")
    monkeypatch.setattr(voicelock, "lock", usual)
    usual._session = object()                                       # (as if loaded)
    assert plain._model() is usual._session
