# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The meeting recorder's microphone: never the earbuds' own unless the call has it open already (their sound turns thin)."""
import shutil
import subprocess
from pathlib import Path

import pytest

from mint.core import prefs
from mint.tools import meetings

ROOT = Path(__file__).parents[1]
RECORDER = ROOT / "launcher/recorder"

CASES = """
func facts(_ change: (inout MicFacts<String>) -> Void) -> MicFacts<String> {
    var f = MicFacts<String>(fallback: "mac", builtIn: "mac")
    change(&f)
    return f
}
func buds(_ change: (inout MicFacts<String>) -> Void = { _ in }) -> MicFacts<String> {
    facts { $0.fallback = "buds"; $0.fallbackIsBluetooth = true; change(&$0) }
}
let cases: [(String, MicFacts<String>, String?)] = [
    ("nothing special", facts { _ in }, "mac"),
    ("earbuds nobody talks through", buds(), "mac"),
    ("the call has the earbuds' mic open", buds { $0.fallbackInUse = true }, "buds"),
    ("... also when another mic is chosen in Mint", buds { $0.fallbackInUse = true; $0.chosen = "usb" }, "buds"),
    ("a chosen mic", buds { $0.chosen = "usb" }, "usb"),
    ("the Mac's own chosen", buds { $0.chosen = "mac" }, "mac"),
    ("... with the lid shut it hears nothing", buds { $0.chosen = "mac"; $0.lidClosed = true }, "buds"),
    ("lid shut", buds { $0.lidClosed = true }, "buds"),
    ("allowed in Settings", buds { $0.bluetoothAllowed = true }, "buds"),
    ("a Mac without a microphone", buds { $0.builtIn = nil }, "buds"),
    ("a USB default", facts { $0.fallback = "usb" }, "usb"),
    ("a USB default in use by the call", facts { $0.fallback = "usb"; $0.fallbackInUse = true; $0.chosen = "mac" }, "mac"),
    ("no default", facts { $0.fallback = nil }, "mac"),
    ("nothing at all", facts { $0.fallback = nil; $0.builtIn = nil }, nil),
    ("the chosen one will not open", facts { $0.chosen = "usb" }.without { $0 == "usb" }, "mac"),
    ("the call's earbuds will not open", buds { $0.fallbackInUse = true }.without { $0 == "buds" }, "mac"),
    ("the Mac's own will not open", buds().without { $0 == "mac" }, "buds"),
]
var wrong = 0
for (name, facts, expected) in cases where chooseMic(facts) != expected {
    print("\\(name): \\(chooseMic(facts) ?? "none"), not \\(expected ?? "none")")
    wrong += 1
}
print("\\(cases.count) cases, \\(wrong) wrong")
"""


@pytest.mark.skipif(not shutil.which("swiftc"), reason="no Swift compiler")
def test_which_microphone_a_meeting_is_recorded_with(tmp_path):
    (tmp_path / "main.swift").write_text(CASES)
    built = subprocess.run(["swiftc", "-Onone", str(RECORDER / "MicChoice.swift"), str(tmp_path / "main.swift"),
                            "-o", str(tmp_path / "cases")], capture_output=True, text=True, timeout=300)
    assert built.returncode == 0, built.stderr[-2000:]
    said = subprocess.run([str(tmp_path / "cases")], capture_output=True, text=True, timeout=30).stdout
    assert said.strip() == "17 cases, 0 wrong", said


def _code(path: Path) -> str:
    return "\n".join(line.split("//")[0] for line in path.read_text().splitlines())


def test_the_recorder_opens_one_device_and_never_an_engine():
    """AVAudioEngine binds the default microphone (the earbuds') before another can be chosen."""
    code = "\n".join(_code(path) for path in RECORDER.glob("*.swift"))
    assert "AVAudioEngine" not in code and "PlainMic(device: wanted" in code
    for script in ("install.sh", "packaging/build_app.sh"):
        assert "launcher/recorder/*.swift launcher/ear/PlainMic.swift" in (ROOT / script).read_text(), script


def test_a_microphone_that_will_not_open_never_replaces_one_that_works():
    code = _code(RECORDER / "Recorder.swift")
    capture = code[code.index("class MicCapture"):]
    opening = capture[capture.index("private func open(_ wanted"):capture.index("private func settle()")]
    settling = capture[capture.index("private func settle()"):capture.index("func check()")]
    assert "mic?.stop()" not in opening and "refuse(wanted)" in opening
    assert settling.index("heard >= new.turn") < settling.index("mic?.stop()")      # heard first, then the old one goes
    stop = _code(ROOT / "launcher/ear/PlainMic.swift").split("func stop()")[1]
    assert "latest === self" in stop            # stopping the old one leaves the new one's listener alone


@pytest.mark.parametrize("settings, mic, args", [
    ({"input_device": "", "bluetooth_mic": False}, True, []),
    ({"input_device": "USB one:1", "bluetooth_mic": False}, True, ["--mic", "USB one:1"]),
    ({"input_device": "", "bluetooth_mic": True}, True, ["--bluetooth-mic"]),
    ({"input_device": "USB one:1", "bluetooth_mic": True}, False, ["--no-mic"]),
])
def test_the_recorder_is_told_what_settings_say(monkeypatch, settings, mic, args):
    monkeypatch.setattr(prefs, "get", lambda key, *rest: settings.get(key))
    assert meetings._mic_args(mic) == args


def test_copilots_own_recording_uses_the_same_microphone(monkeypatch):
    from mint.tools import copilot
    ran = []
    monkeypatch.setattr(prefs, "get", lambda key, *rest: {"input_device": "USB one:1"}.get(key))
    monkeypatch.setattr(copilot.subprocess, "Popen", lambda args, **k: ran.append(args))
    owner = next(c for c in vars(copilot).values() if isinstance(c, type) and "_spawn" in vars(c))
    owner._spawn("recorder", Path("out"), 60)
    assert ran[0][-2:] == ["--mic", "USB one:1"]


def test_mint_sound_is_not_heard_twice_nor_taken_for_a_microphone():
    """Mint Sound plays an app once more at its new volume, and listens to it, which macOS counts as using a microphone."""
    from mint.tools import mint_apps
    from mint.voice import devices
    helpers, recorder, main = (_code(RECORDER / name) for name in ("CoreAudioUtil.swift", "Recorder.swift", "main.swift"))
    assert f'let mintApps = "{mint_apps.SIGNED_AS}"' in helpers and devices.MINT_APPS == mint_apps.SIGNED_AS
    assert recorder.count("monoGlobalTapButExcludeProcesses") == 1 and "soundObjects()" in recorder and "return leaveOut()" in recorder
    assert '$0.bundleID != mintApps + "sound"' in main


def test_mint_sound_is_never_somebody_with_the_microphone_but_an_app_that_records_is(monkeypatch):
    import importlib.util
    from mint.voice import devices as there
    spec = importlib.util.spec_from_file_location("devices_as_it_is", there.__file__)          # (conftest puts a stand-in into the other)
    devices = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(devices)
    names = {1: "com.example.calls", 2: devices.MINT_APPS + "sound", 3: devices.MINT_APPS + "studio"}
    monkeypatch.setattr(devices, "_size", lambda *a: 12)
    monkeypatch.setattr(devices, "_get", lambda which, what, kind, count=1: [1, 2, 3] if what == "prs#" else [70000 + which])
    monkeypatch.setattr(devices, "_uint", lambda which, what: 1)
    monkeypatch.setattr(devices, "_cfstring", lambda which, what: names[which])
    assert [user["bundle"] for user in devices.mic_users()] == ["com.example.calls", devices.MINT_APPS + "studio"]
