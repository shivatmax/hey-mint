# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The system guard: what no test may run for real (see conftest.py). Also loaded by the check scripts
test_checks.py starts as child processes, which report their hits through MINT_GUARD_LOG."""
import os
import re
import subprocess

# ---------------------------------------------------------------------------------------------------------------
# System guard (session-wide). A test that really ran `open -b io.github.shivatmax.heymint` relaunched the user's
# installed Mint from an old build (5 Dec). Commands below never run from a test: the call raises AssertionError
# naming the test AND is recorded, so a test that swallows the error still fails the session in the end.
# A test that legitimately needs one mocks it itself (monkeypatch subprocess.run / Popen ...), which replaces
# the guarded function before it is reached.
# ---------------------------------------------------------------------------------------------------------------
FORBIDDEN = {"open", "osascript", "killall", "pkill", "kill", "launchctl", "lsregister", "tccutil", "say",
             "afplay", "screencapture", "pmset", "shortcuts", "defaults", "caffeinate", "sudo", "networksetup",
             "shutdown", "reboot"}
_ONLY_WITH = {"defaults": {"write", "delete", "import", "rename"}, "shortcuts": {"run"}}
# `say -o FILE` writes speech to a file and plays nothing (test_wake_quiet makes its "Hey Mint" samples that way);
# without -o / --output-file it speaks aloud, which no test may do.
_SILENT = {"say": {"-o", "--output-file"}}
_SHELL_WORD = re.compile(r"(?:^|[;&|(`]|\$\()\s*(?:\S*/)?(" + "|".join(sorted(FORBIDDEN)) + r")\b(?:\s+(\S+))?")
SYSTEM_HITS: list[tuple[str, str]] = []
_installed: list = []
_real: dict = {}


def _current_test() -> str:
    return os.environ.get("PYTEST_CURRENT_TEST", "(outside a test)")


def _forbidden_argv(args, shell=False):
    """The forbidden command in a subprocess call's `args`, or ''."""
    if isinstance(args, (bytes, str, os.PathLike)):
        text = os.fsdecode(args)
        if shell:
            m = _SHELL_WORD.search(text)
            if m and (m.group(1) not in _ONLY_WITH or m.group(2) in _ONLY_WITH[m.group(1)]):
                return text[:160]
            return ""
        argv = text.split()
    else:
        try:
            argv = [os.fsdecode(a) for a in args]
        except TypeError:
            return ""
    if not argv:
        return ""
    if any(a.endswith("local_speech") for a in argv) and "--worker" in argv \
            and os.environ.get("MINT_TESTS_SPEECH_WORKER") != "1":
        # The speech helper loads a ~270 MB model when asked to: tests fake the engine. The one test of the helper
        # process itself (no model: "echo" and a missing model) sets MINT_TESTS_SPEECH_WORKER=1.
        return " ".join(argv)[:160]
    # `env X=1 cmd`, `arch -arm64 cmd`, `/usr/bin/open`
    i = 0
    while i < len(argv) and (argv[i].rsplit("/", 1)[-1] in ("env", "arch", "command", "exec", "nice", "time")
                             or re.match(r"^\w+=", argv[i]) or (i and argv[i].startswith("-"))):
        i += 1
    if i >= len(argv):
        return ""
    name = argv[i].rsplit("/", 1)[-1]
    chrome = _chrome_without_test_flags(argv[i:])
    if chrome:
        return chrome
    if any(argv[i].startswith(app) for app in INSTALLED_APPS):
        # The installed Hey Mint's helpers act for real: MintRecorder `record` opens the microphone, `meeting-status`
        # reads who holds it. Tests use fakes (or MINT_RECORDER pointing at one).
        return " ".join(argv)[:160]
    if name in ("sh", "bash", "zsh") and "-c" in argv[i + 1:]:
        j = argv.index("-c", i + 1)
        if j + 1 < len(argv) and argv[j + 1] == _brain_keeper():
            return _forbidden_argv(argv[j + 3:]) if len(argv) > j + 3 else ""
        return _forbidden_argv(argv[j + 1], shell=True) if j + 1 < len(argv) else ""
    if name in FORBIDDEN:
        if name in _ONLY_WITH and not (set(argv[i + 1:]) & _ONLY_WITH[name]):
            return ""
        if name in _SILENT and (set(argv[i + 1:]) & _SILENT[name]):
            return ""
        return " ".join(argv)[:160]
    return ""


def _brain_keeper() -> str:
    """The shell that ends the brain's engine with Mint (core/local_brain.py): this exact text, whose "kill $p" is the
    one process it started itself. test_local_brain.py runs it for real, around a small script."""
    import sys
    return getattr(sys.modules.get("mint.core.local_brain"), "_KEEPER", "") or "\0"


# Google Chrome started by a test (a headless one on local pages: test_webgoal, test_meet_call) runs with a profile of
# its own AND --use-mock-keychain. Without the flag Chrome reads (or creates) its "Chrome Safe Storage" Keychain item:
# with make ci's empty home folder there is no login keychain, and macOS put up "Keychain Not Found - A keychain cannot
# be found to store 'Chrome'" on the user's screen, nine times in one run (11 Dec). No profile = the user's own.
CHROME_NAMES = ("Google Chrome", "Google Chrome Canary", "Google Chrome for Testing", "Chromium")
CHROME_TEST_FLAGS = ("--use-mock-keychain",)
_REAL_HOME = os.environ.get("MINT_TEST_REAL_HOME") or os.path.expanduser("~")      # (HOME is a scratch one: conftest)
INSTALLED_APPS = ("/Applications/Hey Mint.app/", os.path.join(_REAL_HOME, "Applications", "Hey Mint.app") + "/")


def _chrome_without_test_flags(argv) -> str:
    if not argv or os.fsdecode(argv[0]).rsplit("/", 1)[-1] not in CHROME_NAMES:
        return ""
    words = [os.fsdecode(a) for a in argv]
    if all(flag in words for flag in CHROME_TEST_FLAGS) and any(w.startswith("--user-data-dir=") for w in words):
        return ""
    return "Chrome without --use-mock-keychain and its own --user-data-dir: " + " ".join(words)[:120]


def check_spawn(args) -> None:
    """For launchers that bypass subprocess (meet_call.spawn: posix_spawn through ctypes)."""
    bad = _forbidden_argv(list(args))
    if bad:
        _blocked("posix_spawn", bad)


def _where() -> str:
    """Who really ran it: the thread (a background thread outlives its test, and the hit is then put on whichever test
    runs at that moment) and the innermost frames of Mint's code and the tests."""
    import threading
    import traceback
    frames = [f for f in traceback.extract_stack() if ("/mint/" in f.filename or "/tests/" in f.filename)
              and not f.filename.endswith("system_guard.py")]
    path = " < ".join(f"{f.filename.rsplit('/', 1)[-1]}:{f.lineno} {f.name}" for f in reversed(frames[-4:]))
    thread = threading.current_thread()
    return f" [thread {thread.name}{'' if thread is threading.main_thread() else ' (not the test)'}: {path}]"


def _blocked(what: str, cmd: str):
    cmd = " ".join(cmd.split()) + _where()             # one line: the report reads one hit per line
    SYSTEM_HITS.append((_current_test(), f"{what}: {cmd}"))
    log = os.environ.get("MINT_GUARD_LOG")
    if log:
        try:
            with open(log, "a") as f:
                f.write(f"{_current_test()} [pid {os.getpid()}] {what}: {cmd}\n")
        except OSError:
            pass
    raise AssertionError(f"SYSTEM GUARD: {_current_test()} tried to run {what}({cmd!r}) for real. Tests must "
                         "mock it (monkeypatch subprocess.run / Popen / os.system) - it would act on the real Mac.")


def _loopback(address) -> bool:
    host = address[0] if isinstance(address, tuple) and address else address
    return str(host) in ("127.0.0.1", "::1", "localhost", "0.0.0.0", "") or str(host).startswith("127.")


def _guard_network():
    """No test may reach the internet: a file's text once went to Gemini from a test whose fake was not in place yet.
    UNIX sockets and loopback stay open (lite.sock, local test servers). MINT_TESTS_ALLOW_NET=1 opens it for a
    deliberate live run."""
    import socket
    if os.environ.get("MINT_TESTS_ALLOW_NET") == "1":
        return
    for name in ("connect", "connect_ex"):
        real = getattr(socket.socket, name)
        _real[f"socket_{name}"] = real

        def guarded(self, address, _real_fn=real, _name=name):
            if self.family in (socket.AF_INET, socket.AF_INET6) and not _loopback(address):
                _blocked("network", f"{_name} {address!r}")
            return _real_fn(self, address)
        setattr(socket.socket, name, guarded)


def install():
    if _installed:
        return
    _installed.append(True)
    real_init = subprocess.Popen.__init__
    _real["popen_init"] = real_init

    def guarded_init(self, args, *a, **k):
        bad = _forbidden_argv(args, shell=bool(k.get("shell")) or (len(a) > 7 and a[7]))
        if bad:
            _blocked("subprocess", bad)
        return real_init(self, args, *a, **k)

    subprocess.Popen.__init__ = guarded_init
    _guard_network()
    for name in ("system",):
        real = getattr(os, name)
        _real[name] = real

        def guarded(cmd, _real_fn=real, _name=name):
            bad = _forbidden_argv(cmd, shell=True)
            if bad:
                _blocked("os." + _name, bad)
            return _real_fn(cmd)

        setattr(os, name, guarded)
    for name in ("spawnl", "spawnle", "spawnlp", "spawnlpe", "spawnv", "spawnve", "spawnvp", "spawnvpe",
                 "execv", "execve", "execvp", "execvpe", "posix_spawn", "posix_spawnp"):
        real = getattr(os, name, None)
        if real is None:
            continue
        _real[name] = real

        def guarded2(*args, _real_fn=real, _name=name, **k):
            # spawnv(mode, path, args) / execv(path, args) / posix_spawn(path, argv, env)
            cands = [a for a in args if isinstance(a, (str, bytes, os.PathLike, list, tuple))]
            for c in cands:
                bad = _forbidden_argv(c if isinstance(c, (list, tuple)) else [c])
                if bad:
                    _blocked("os." + _name, bad)
            return _real_fn(*args, **k)

        setattr(os, name, guarded2)
    try:
        import Foundation
        for sel in ("executeAndReturnError_",):             # an AppleScript run in this process = osascript
            def deny_script(self, *a, _sel=sel, **k):
                _blocked("NSAppleScript", _sel)
            setattr(Foundation.NSAppleScript, sel, deny_script)
    except (ImportError, AttributeError):
        pass
    try:
        import AppKit
    except ImportError:
        return
    for sel in ("openURL_", "openURLs_withApplicationAtURL_configuration_completionHandler_",
                "openApplicationAtURL_configuration_completionHandler_", "launchApplication_",
                "launchApplication_showIcon_autolaunch_", "openFile_", "openFile_withApplication_",
                "openURL_configuration_completionHandler_", "openTempFile_", "hideOtherApplications",
                "activateFileViewerSelectingURLs_", "selectFile_inFileViewerRootedAtPath_"):
        if hasattr(AppKit.NSWorkspace, sel):
            _real["ws:" + sel] = None

            def deny(self, *a, _sel=sel, **k):
                _blocked("NSWorkspace", _sel)

            setattr(AppKit.NSWorkspace, sel, deny)


