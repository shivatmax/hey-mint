# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint apps that are added: what app.json may say, the list, installing (what is refused, and that nothing is lost then),
Mint Lite running them, their tiles and pages. No network: the "download" is a file; the programs are small scripts."""
import contextlib
import copy
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import textwrap
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

from mint.app import lite_apps, lite_client, updater
from mint.core import extras, prefs
from mint.tools import mint_apps, windows
from mint.ui import settings, settings_apps, settings_apps_store
from test_settings_redesign import _built, _window, agy, fresh_prefs  # noqa: F401

FETCH = extras.fetch                                    # (conftest puts one that refuses in its place)
ROOT = Path(__file__).resolve().parents[1]
TALLY = {
    "id": "tally", "name": "Mint Tally", "version": "1.0.0", "api": 1, "mint": "1.0.0", "macos": "14.2",
    "about": "Counts words", "text": "It counts.", "symbol": "number", "tint": "#E8833A", "author": "Alex", "run": "Tally",
    "words": "tally count words", "features": ["Counts"], "needs": ["accessibility"],
    "commands": [{"key": "open", "title": "Show the count"}, {"key": "reset", "title": "Start over"}],
    "settings": [{"title": "Counting", "note": "A note.", "rows": [
        {"key": "live", "type": "switch", "title": "While you type", "default": True},
        {"key": "unit", "type": "choice", "title": "Count", "default": "words", "options": [["words", "Words"], ["lines", "Lines"]]},
        {"key": "open_keys", "type": "shortcut", "title": "Show it", "command": "open", "default": "ctrl+option+t"},
        {"key": "reset_keys", "type": "shortcut", "title": "Start over", "command": "reset", "default": ""}]}]}


@pytest.fixture(autouse=True)
def own(monkeypatch, tmp_path, fresh_prefs):  # noqa: F811
    monkeypatch.setenv("MINT_APPS_DIR", str(tmp_path / "apps"))
    monkeypatch.setattr(mint_apps, "_looked", [-1e9])
    monkeypatch.setattr(mint_apps, "_failed", [-1e9])
    monkeypatch.setattr(mint_apps, "errors", {})
    monkeypatch.setattr(mint_apps, "working", {})
    monkeypatch.setattr(updater, "_get", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    monkeypatch.setattr(lite_client, "request", lambda *a, **k: {"ok": False, "error": "no Lite"})
    return tmp_path


def said(**changes) -> dict:
    return {**copy.deepcopy(TALLY), **changes}


def place(data=None, program: str = "#!/bin/sh\ncat >/dev/null\n") -> mint_apps.App:
    """An app as it is once installed; its program is a script."""
    data = data or said()
    bundle = mint_apps.folder() / data["id"] / f"{data['run']}.app"
    for part in ("MacOS", "Resources"):
        (bundle / "Contents" / part).mkdir(parents=True, exist_ok=True)
    (bundle / "Contents/Resources/app.json").write_text(json.dumps(data))
    run = bundle / "Contents/MacOS" / data["run"]
    run.write_text(program)
    run.chmod(0o755)
    return mint_apps.get(data["id"])


# --- app.json ---------------------------------------------------------------------------------------------------------------

def test_every_app_of_the_repository_is_as_the_guide_says():
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import mint_apps as tool
    finally:
        sys.path.pop(0)
    assert {"peek", "quit"} <= set(tool.every())
    assert {ident: tool.problems(ident) for ident in tool.every() if tool.problems(ident)} == {}


@pytest.fixture
def tool():
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import mint_apps as made
        yield made
    finally:
        sys.path.pop(0)


@pytest.mark.parametrize("extra,wrong", [
    ({}, None), ({"uses": ["microphone"]}, None), ({"asks": {"camera": "Your face, in your videos."}}, None),
    ({"uses": "microphone"}, "uses"), ({"uses": ["contacts"]}, "uses"), ({"asks": {"photos": "x"}}, "asks"), ({"asks": []}, "asks"),
    ({"asks": {"camera": ""}}, "asks"), ({"asks": {"camera": "x" * 121}}, "asks"), ({"asks": {"camera": 3}}, "asks")])
def test_what_an_app_says_it_uses_and_asks(tool, monkeypatch, extra, wrong):
    real = tool.manifest
    monkeypatch.setattr(tool, "manifest", lambda ident: {**{k: v for k, v in real(ident).items() if k not in ("uses", "asks")}, **extra})
    found = [problem for problem in tool.problems("studio") if "uses is" in problem or "asks can" in problem]
    assert bool(found) == bool(wrong) and all(wrong in problem for problem in found)


def test_the_words_for_the_camera_and_the_right_to_the_microphone_go_into_the_app(tool, monkeypatch, tmp_path):
    """Built without the compiler: what macOS will read."""
    import plistlib
    rights, ran = [], []

    def run(command, **_kw):
        ran.append(command)
        if "--entitlements" in command:
            rights.append(plistlib.loads(Path(command[command.index("--entitlements") + 1]).read_bytes()))
        if "-o" in command:
            Path(command[command.index("-o") + 1]).write_bytes(b"")
        return SimpleNamespace(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(tool.subprocess, "run", run)
    monkeypatch.setattr(tool, "BUILD", tmp_path)
    monkeypatch.setenv("SIGN_IDENTITY", "Test")
    monkeypatch.delenv("SIGN_KEYCHAIN", raising=False)
    for ident in ("studio", "face"):
        bundle = tool.build(ident)
        info = plistlib.loads((bundle / "Contents/Info.plist").read_bytes())
        assert ("Your face" in info["NSCameraUsageDescription"]) == (ident == "studio")
    asked = [command for command in ran if any(str(word).startswith("-R=") for word in command)]
    assert len(asked) == 1 and 'certificate root = H"' in asked[0][2] and asked[0][-1].endswith("MintFace.app")
    studio, face = rights
    assert studio["com.apple.security.device.audio-input"] and studio["com.apple.security.device.camera"]
    assert "com.apple.security.device.audio-input" not in face


def test_face_id_is_not_built_with_a_certificate_it_does_not_know(tool, monkeypatch, tmp_path):
    """It would take a face and a password, and then have nowhere safe to keep them."""
    def run(command, **_kw):
        if "-o" in command:
            Path(command[command.index("-o") + 1]).write_bytes(b"")
        return SimpleNamespace(returncode=3 if any(str(word).startswith("-R=") for word in command) else 0, stdout="", stderr="")
    monkeypatch.setattr(tool.subprocess, "run", run)
    monkeypatch.setattr(tool, "BUILD", tmp_path)
    monkeypatch.setenv("SIGN_IDENTITY", "Somebody else")
    with pytest.raises(SystemExit, match="another certificate"):
        tool.build("face")
    monkeypatch.delenv("SIGN_IDENTITY")
    assert tool.build("face")


LIMIT, AT_ONCE = 600, 2                  # seconds for one app (the longest needs about 80 on a quiet Mac), and how many apps at the same time
WITH_CHECKS = sorted(p.parent.name for p in ROOT.glob("mint-apps/*/Tests") if p.is_dir() and p.parent.name != "kit")


@contextlib.contextmanager
def side_by_side():
    """start(ident) -> the future of (code, words): what the app's own checks said. AT_ONCE at a time; none outlives this."""
    pool, at_work = ThreadPoolExecutor(AT_ONCE), set()

    def end(work):
        """With what it started. Asked first: swiftc has its compiler in a group of its own and only then ends it."""
        for how in (signal.SIGINT, signal.SIGKILL):           # (both: what it started may not listen, though it does itself)
            with contextlib.suppress(ProcessLookupError, PermissionError, subprocess.TimeoutExpired):
                os.killpg(work.pid, how)
                work.wait(5)

    def end_all():
        pool.shutdown(wait=False, cancel_futures=True)
        for work in list(at_work):
            end(work)

    def told_to_go(number, _frame):                           # the terminal was closed: they are in groups of their own and don't hear it
        end_all()
        signal.signal(number, signal.SIG_DFL)
        os.kill(os.getpid(), number)

    def run(ident, env):
        work = subprocess.Popen([sys.executable, "scripts/mint_apps.py", "test", ident], cwd=ROOT, env=env, text=True, errors="replace",
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        at_work.add(work)
        try:
            words, _ = work.communicate(timeout=LIMIT)
            return work.returncode, words
        except subprocess.TimeoutExpired:
            end(work)
            try:
                words, _ = work.communicate(timeout=10)
            except subprocess.TimeoutExpired as late:         # (something in another group still has it open)
                words = (late.output or b"").decode(errors="replace")
            return None, f"{words}\nstopped after {LIMIT} s"
        finally:
            at_work.discard(work)

    heard = [number for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT)
             if threading.current_thread() is threading.main_thread() and signal.getsignal(number) is signal.SIG_DFL]
    for number in heard:
        signal.signal(number, told_to_go)
    try:
        yield lambda ident: pool.submit(run, ident, dict(os.environ))
    finally:                                                  # (stopped half-way, Ctrl-C or -x: nothing goes on)
        end_all()
        for number in heard:
            signal.signal(number, signal.SIG_DFL)


@pytest.fixture(scope="module")
def own_checks(request):
    """own_checks("clean") -> (code, words). The first app asked for starts all that this run wants, AT_ONCE at a time (with --dist
    loadfile, as in `make test`), so that an 8 GB Mac hasn't a Swift compiler per test worker."""
    jobs, begun = {}, []

    def ask(ident):
        if ident in WITH_CHECKS and not begun:
            begun.append(ident)
            worker = getattr(request.config, "workerinput", None)
            if worker is None or any("loadfile" in word for word in worker["mainargv"]):      # (else other workers have the other apps)
                names = [item.callspec.params["ident"] for item in request.session.items if item.function is test_an_app_passes_its_own_checks]
                jobs.update((name, start(name)) for name in names)
        return (jobs.pop(ident, None) or start(ident)).result()                     # (tried again after a failure: it runs again)
    with side_by_side() as start:
        yield ask


@pytest.mark.skipif(not shutil.which("xcrun") or subprocess.run(["xcrun", "--find", "swiftc"], capture_output=True).returncode != 0,
                    reason="no Swift compiler here")
@pytest.mark.parametrize("ident", WITH_CHECKS)
def test_an_app_passes_its_own_checks(own_checks, ident):
    code, words = own_checks(ident)
    assert code == 0, f"{ident}: {words[-6000:]}"


def hangs(place: Path) -> Path:
    """A folder with an app's checks that never end, started by a script that listens while they don't."""
    (place / "scripts").mkdir()
    (place / "scripts/mint_apps.py").write_text(
        "import os, subprocess\nchild = subprocess.Popen(['sh', '-c', 'trap \"\" INT; echo at it; sleep 90'])\n"
        "open('new', 'w').write(str(child.pid))\nos.replace('new', 'pid')\nchild.wait()\n")
    return place


def is_over(place: Path) -> bool:
    for _ in range(200):
        try:
            os.kill(int((place / "pid").read_text()), 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


def test_an_app_that_hangs_is_stopped_with_all_it_started(monkeypatch, tmp_path):
    """Also what doesn't listen to being asked, and would keep the words open for as long as it lives."""
    monkeypatch.setattr(sys.modules[__name__], "ROOT", hangs(tmp_path))
    monkeypatch.setattr(sys.modules[__name__], "LIMIT", 8)
    began = time.monotonic()
    with side_by_side() as start:
        code, words = start("hangs").result()
    assert code is None and "at it" in words and words.endswith("stopped after 8 s") and time.monotonic() - began < 60
    assert is_over(tmp_path)


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT])
def test_the_checks_end_with_the_run(tmp_path, number):
    """The terminal is closed, or something ends pytest: what it started doesn't go on without it. (Under nohup the run doesn't listen: this one does.)"""
    code = (f"import signal, sys; signal.signal({int(number)}, signal.SIG_DFL); sys.path[:0] = [{str(ROOT)!r}, {str(ROOT / 'tests')!r}]; import test_mint_apps as t; from pathlib import Path\n"
            f"t.ROOT = Path({str(hangs(tmp_path))!r})\nwith t.side_by_side() as start: start('hangs').result()")
    run = subprocess.Popen([sys.executable, "-c", code], cwd=ROOT)
    try:
        for _ in range(1200):
            if (tmp_path / "pid").exists() or run.poll() is not None:
                break
            time.sleep(0.05)
        run.send_signal(number)
        assert run.wait(30) == -number and is_over(tmp_path)
    finally:
        run.kill()


@pytest.mark.parametrize("change,word", [
    ({"id": "windows"}, "id"), ({"id": "../x"}, "id"), ({"id": "Tally"}, "id"), ({"id": 3}, "id"), ({"version": "1"}, "version"),
    ({"version": "1.0-beta"}, "version"), ({"api": True}, "api"), ({"api": "1"}, "api"), ({"tint": "red"}, "tint"),
    ({"needs": ["microphone"]}, "needs"), ({"needs": "screen"}, "needs"), ({"run": "../sh"}, "run"), ({"run": ""}, "run"),
    ({"name": ""}, "name"), ({"name": "x" * 40}, "name"), ({"about": "two\nlines"}, "about"), ({"commands": [{"title": "x"}]}, "commands"),
    ({"settings": [{"title": "A", "rows": [{"key": "a", "type": "switch", "title": "A", "default": 1}]}]}, "switch"),
    ({"settings": [{"title": "A", "rows": [{"key": "a", "type": "choice", "title": "A", "default": "z",
                                            "options": [["x", "X"], ["y", "Y"]]}]}]}, "choice"),
    ({"settings": [{"title": "A", "rows": [{"key": "a", "type": "shortcut", "title": "A", "command": "none", "default": ""}]}]}, "command"),
    ({"settings": [{"title": "A", "rows": [{"key": "a", "type": "shortcut", "title": "A", "command": "open", "default": "t"}]}]}, "keys"),
    ({"settings": [{"title": "A", "rows": [{"key": "a", "type": "text", "title": "A", "default": ""}]}]}, "type"),
    ({"settings": [{"title": "A", "rows": [{"key": "a", "type": "button", "title": "A", "label": "Go", "command": "none"}]}]}, "command"),
    ({"settings": [{"title": "A", "rows": [{"key": "a", "type": "button", "title": "A", "command": "open"}]}]}, "label"),
    ({"settings": [{"title": "A", "rows": [{"key": "a", "type": "apps", "title": "A", "default": "com.apple.TextEdit"}]}]}, "default"),
    ({"settings": [{"title": "A", "rows": [{"key": "a", "type": "apps", "title": "A", "default": ["Text Edit"]}]}]}, "bundle"),
    ({"settings": [{"title": "A", "rows": [{"key": "a", "type": "switch", "title": "A", "default": True}] * 2}]}, "same key")])
def test_what_app_json_may_not_say(change, word):
    mint_apps.parse(said())
    with pytest.raises(ValueError, match=word):
        mint_apps.parse(said(**change))


def test_an_app_for_a_newer_mint_or_macos_waits(monkeypatch):
    assert mint_apps.why_not(mint_apps.parse(said())) == ""
    assert mint_apps.why_not(mint_apps.parse(said(mint="99.0"))) == "Update Mint first"
    assert mint_apps.why_not(mint_apps.parse(said(api=2))) == "Update Mint first"
    assert mint_apps.why_not(mint_apps.parse(said(macos="99.0"))) == "Needs macOS 99.0"
    mint_apps._change("tally", trying=True)                       # its maker tries it before the Mint it needs is out
    assert mint_apps.why_not(place(said(mint="99.0"))) == ""
    assert mint_apps.why_not(mint_apps.parse(said(mint="99.0"))) == "Update Mint first"      # (the one in the list isn't its maker's)


# --- its options --------------------------------------------------------------------------------------------------------------

def test_options_have_defaults_and_keep_only_what_was_changed():
    app = place()
    assert mint_apps.values(app) == {"live": True, "unit": "words"} and mint_apps.shortcuts(app) == {"open_keys": ("open", "ctrl+option+t")}
    mint_apps.set_value(app, "unit", "lines")
    mint_apps.set_value(app, "live", False)
    mint_apps.set_value(app, "live", True)
    assert prefs.get("mint_apps")["tally"]["set"] == {"unit": "lines"}
    mint_apps.set_value(app, "reset_keys", "ctrl+option+t")       # a shortcut has one job
    assert mint_apps.shortcuts(app) == {"reset_keys": ("reset", "ctrl+option+t")}
    prefs.set("mint_apps", {"tally": {"on": 1, "set": {"unit": "pages", "live": "yes", "open_keys": None}}})
    assert mint_apps.values(app) == {"live": True, "unit": "words"} and not mint_apps.is_on("tally")
    prefs.set("mint_apps", ["broken"])
    assert mint_apps.values(app) == {"live": True, "unit": "words"}


STAY = {"title": "Stay", "rows": [{"key": "stay", "type": "apps", "title": "Stay open", "default": ["com.apple.TextEdit"]}]}


def test_a_list_of_apps_keeps_what_was_chosen():
    app = place(said(settings=[STAY]))
    assert mint_apps.values(app) == {"stay": ["com.apple.TextEdit"]}
    mint_apps.set_value(app, "stay", ["com.apple.TextEdit", "com.example.notes"])
    assert mint_apps.values(app)["stay"] == ["com.apple.TextEdit", "com.example.notes"]
    mint_apps.set_value(app, "stay", [])                          # none at all is a choice too
    assert mint_apps.values(app)["stay"] == [] and prefs.get("mint_apps")["tally"]["set"] == {"stay": []}
    mint_apps.set_value(app, "stay", ["com.apple.TextEdit"])
    assert prefs.get("mint_apps")["tally"]["set"] == {}
    two = place(said(settings=[{**STAY, "rows": [{**STAY["rows"][0], "default": ["a.one", "b.two"]}]}]))
    mint_apps.set_value(two, "stay", ["b.two"])
    mint_apps.set_value(two, "stay", ["b.two", "a.one"])          # taken out and added again: the same list, in another order
    assert prefs.get("mint_apps")["tally"]["set"] == {}
    prefs.set("mint_apps", {"tally": {"on": True, "set": {"stay": ["a b", 3, None, "x.y", "x.y"]}}})
    assert mint_apps.values(app)["stay"] == ["x.y"]
    prefs.set("mint_apps", {"tally": {"on": True, "set": {"stay": "com.apple.TextEdit"}}})
    assert mint_apps.values(app)["stay"] == ["com.apple.TextEdit"]


@pytest.mark.skipif(not shutil.which("swiftc"), reason="no Swift compiler")
def test_the_rules_of_mint_quit(tmp_path):
    built = subprocess.run(["swiftc", "-Onone", str(ROOT / "mint-apps/quit/Sources/Rules.swift"), str(ROOT / "tests/fixtures/quit_rules.swift"),
                            "-o", str(tmp_path / "rules")], capture_output=True, text=True, timeout=300)
    assert built.returncode == 0, built.stderr[-2000:]
    done = subprocess.run([str(tmp_path / "rules")], capture_output=True, text=True, timeout=30)
    assert done.stdout.strip() == "ok" and done.returncode == 0, done.stdout


# --- the list and installing -------------------------------------------------------------------------------------------------------

def bundle_of(tmp_path, data, name="Tally.app") -> Path:
    """A .app with a real (ad hoc) signature."""
    bundle = tmp_path / "made" / name
    shutil.rmtree(bundle, ignore_errors=True)
    for part in ("MacOS", "Resources"):
        (bundle / "Contents" / part).mkdir(parents=True)
    shutil.copy("/usr/bin/true", bundle / "Contents/MacOS" / data["run"])
    (bundle / "Contents/Resources/app.json").write_text(json.dumps(data))
    import plistlib
    (bundle / "Contents/Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": mint_apps.SIGNED_AS + data["id"], "CFBundleExecutable": data["run"], "CFBundlePackageType": "APPL"}))
    subprocess.run(["codesign", "--force", "--sign", "-", str(bundle)], check=True, capture_output=True)
    return bundle


def offer(monkeypatch, tmp_path, data=None, inside=None, archive=None, **changes) -> Path:
    """The list on the "release", with one app in it. `inside`: what the download says it is instead."""
    data = data or said()
    zipped = tmp_path / f"{data['id']}-{data['version']}.zip"
    if archive is not None:
        archive(zipped)
    else:
        zipped.unlink(missing_ok=True)
        subprocess.run(["ditto", "-c", "-k", "--keepParent", "--norsrc", "--noextattr", str(bundle_of(tmp_path, inside or data)),
                        str(zipped)], check=True)
    raw = zipped.read_bytes()
    row = {**data, "file": zipped.name, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest(), **changes}
    monkeypatch.setattr(updater, "_get", lambda url, limit=0: json.dumps({"apps": [row]}).encode())
    monkeypatch.setattr(extras, "fetch", FETCH)
    monkeypatch.setattr(extras, "_stream", lambda url, part, size: shutil.copy(tmp_path / url.rsplit("/", 1)[1], part))
    monkeypatch.setattr(mint_apps, "_looked", [-1e9])
    assert mint_apps.look() or changes
    return zipped


def test_the_list_leaves_out_what_it_cannot_read(monkeypatch):
    good = {**said(), "file": "tally-1.0.0.zip", "size": 10, "sha256": "a" * 64}
    rows = [good, said(id="other"), {**good, "id": "big", "size": 10**9}, {**good, "id": "path", "file": "../x.zip"}, 7,
            {**good, "id": "newer", "needs": [{"kind": "screen"}]}, {**good, "id": "odd", "needs": [["x"]]},
            {**good, "id": "later", "settings": [{"title": "A", "rows": [{"key": "a", "type": "dial", "title": "A"}]}]}]
    monkeypatch.setattr(updater, "_get", lambda *a, **k: json.dumps({"apps": rows}).encode())
    assert mint_apps.look() and list(mint_apps.catalogue()) == ["tally"]
    assert not mint_apps.look()                                                  # not again so soon
    monkeypatch.setattr(updater, "_get", lambda *a, **k: b"<html>")
    assert not mint_apps.look(0) and list(mint_apps.catalogue()) == ["tally"]    # a bad answer doesn't take the list away


def test_offline_it_asks_again_soon(monkeypatch):
    """A first look without a network must not hide the apps for long."""
    now, asked = [1000.0], []

    def get(*_args, **_kw):
        asked.append(now[0])
        if len(asked) == 1:
            raise OSError("offline")
        return json.dumps({"apps": [{**said(), "file": "tally-1.0.0.zip", "size": 10, "sha256": "a" * 64}]}).encode()
    monkeypatch.setattr(mint_apps.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(updater, "_get", get)
    assert not mint_apps.look() and not mint_apps.look(60.0) and len(asked) == 1        # not at once
    now[0] += mint_apps.LOOK_AGAIN + 1
    assert mint_apps.look() and len(asked) == 2
    now[0] += mint_apps.LOOK_AGAIN + 1
    assert not mint_apps.look() and len(asked) == 2                                      # it is there: once a minute
    now[0] += 61
    mint_apps.look()
    assert len(asked) == 3                                                               # (a new app shows when the page opens again)


def test_one_that_is_going_counts_no_more(monkeypatch):
    """Whoever hears of the setting (Settings' card, its page) looks while the folder is still there."""
    place()
    seen = []
    monkeypatch.setattr(prefs, "_listeners", [])

    def work() -> None:                      # (as in the app: from a thread, so the listeners are told at once)
        mint_apps._change("tally", on=True)
        prefs.on_change(lambda key, value: seen.append(
            (key, list(mint_apps.installed()), (mint_apps.folder() / "tally").is_dir())))
        mint_apps.remove("tally")
    thread = threading.Thread(target=work)
    thread.start()
    thread.join(20)
    assert seen == [("mint_apps", [], True)] and not (mint_apps.folder() / "tally").exists() and mint_apps._going == set()


def test_install_update_and_remove(monkeypatch, tmp_path):
    offer(monkeypatch, tmp_path)
    assert [a.id for a in mint_apps.more()] == ["tally"] and mint_apps.installed() == {}
    done = mint_apps.install("tally")
    assert done.version == "1.0.0" and done.program.is_file() and mint_apps.is_on("tally") and mint_apps.more() == []
    assert sorted(p.name for p in mint_apps.folder().iterdir()) == ["index.json", "tally"]       # nothing left over
    mint_apps.set_value(done, "unit", "lines")
    mint_apps.turn("tally", False)
    (mint_apps.data_folder("tally") / "counts").write_text("7")
    offer(monkeypatch, tmp_path, said(version="1.1.0"))
    assert mint_apps.update_for(mint_apps.get("tally")).version == "1.1.0"
    done = mint_apps.install("tally")
    assert done.version == "1.1.0" and mint_apps.update_for(done) is None
    assert not mint_apps.is_on("tally") and mint_apps.value(done, "unit") == "lines"             # as it was left
    assert (mint_apps.data_folder("tally") / "counts").read_text() == "7"
    mint_apps.remove("tally")
    assert mint_apps.installed() == {} and prefs.get("mint_apps") == {} and not (mint_apps.folder() / "tally").exists()


@pytest.fixture
def keep(monkeypatch, tmp_path):
    """Mint Tally 1.0.0 is here and on, 1.1.0 is in the list, somebody is or isn't at the Mac."""
    monkeypatch.setattr(mint_apps, "_again_at", {})
    monkeypatch.setattr(mint_apps, "_swept", [True])
    offer(monkeypatch, tmp_path)
    mint_apps.install("tally")
    offer(monkeypatch, tmp_path, said(version="1.1.0"))
    return lambda away=True: mint_apps.keep_up(lambda: away)


def _version() -> str:
    return mint_apps.get("tally").version


def test_a_new_version_goes_in_by_itself_when_nobody_is_there(monkeypatch, keep):
    mint_apps.set_value(mint_apps.get("tally"), "unit", "lines")
    assert keep(away=False) == [] and _version() == "1.0.0"
    assert keep() == ["tally"] and _version() == "1.1.0" and keep() == []
    assert mint_apps.is_on("tally") and mint_apps.value(mint_apps.get("tally"), "unit") == "lines"
    assert prefs.get("mint_apps")["tally"]["version"] == "1.1.0"                  # (this is what makes Mint Lite start the new one)


def test_an_app_that_is_off_is_updated_and_stays_off(monkeypatch, keep):
    mint_apps.turn("tally", False)
    assert keep() == ["tally"] and _version() == "1.1.0" and not mint_apps.is_on("tally")


def test_updates_can_be_switched_off_for_all_or_for_one(monkeypatch, keep):
    prefs.set(mint_apps.AUTO, False)
    assert keep() == [] and not mint_apps.auto("tally")
    prefs.set(mint_apps.AUTO, True)
    mint_apps.set_auto("tally", False)
    assert keep() == [] and _version() == "1.0.0" and mint_apps.auto() and not mint_apps.auto("tally")
    assert mint_apps.install("tally").version == "1.1.0" and not mint_apps.auto("tally")      # by hand it does, and the choice stays
    mint_apps.set_auto("tally", True)
    assert mint_apps.auto("tally")


def test_a_version_that_wants_more_waits_for_a_click(monkeypatch, tmp_path, keep):
    offer(monkeypatch, tmp_path, said(version="1.2.0", needs=["accessibility", "screen"]))
    assert keep() == [] and _version() == "1.0.0"
    assert mint_apps.install("tally").version == "1.2.0"


def test_an_app_at_work_is_left_alone(monkeypatch, keep):
    worker = subprocess.Popen(["/bin/sh", "-c", "cat; true"], stdin=subprocess.PIPE)      # a program that started one of its own
    try:
        deadline = time.monotonic() + 10
        while subprocess.run(["pgrep", "-P", str(worker.pid)], capture_output=True).returncode and time.monotonic() < deadline:
            time.sleep(0.05)
        answer = {"ok": True, "apps": {"tally": {"pid": worker.pid}}}
        monkeypatch.setattr(lite_client, "request", lambda *a, **k: answer)
        assert keep() == [] and _version() == "1.0.0"
        answer["apps"]["tally"]["pid"] = 0
        monkeypatch.setattr(lite_client, "request", lambda *a, **k: {"ok": False})
        monkeypatch.setattr(lite_client, "read_owner", lambda *a: {"pid": 1})     # Mint Lite is there and doesn't answer
        assert keep() == [] and _version() == "1.0.0"
        monkeypatch.setattr(lite_client, "read_owner", lambda *a: None)
        assert keep() == ["tally"]
    finally:
        worker.stdin.close()
        worker.wait(10)


def test_the_list_is_asked_for_twice_a_day_and_only_with_an_app(monkeypatch, keep):
    asked = []
    monkeypatch.setattr(mint_apps, "look", lambda every: asked.append(every))
    keep(away=False)
    assert asked == []                                                            # fetched just now
    old = time.time() - mint_apps.KEEP_UP_EVERY - 5
    os.utime(mint_apps._index_file(), (old, old))
    keep(away=False)
    keep(away=False)
    assert asked == [0.0]                                                         # offline: not again a minute later
    mint_apps._again_at.clear()
    prefs.set(mint_apps.AUTO, False)
    keep()
    prefs.set(mint_apps.AUTO, True)
    mint_apps.remove("tally")
    keep()
    assert asked == [0.0]


def test_a_download_that_fails_by_itself_is_tried_again_later_and_later(monkeypatch, tmp_path, keep):
    tries = []

    def update(ident, fresh, still):
        tries.append(still())
        raise mint_apps.Refused("the download didn't work")
    monkeypatch.setattr(mint_apps, "_update", update)
    now = [1000.0]
    monkeypatch.setattr(mint_apps.time, "monotonic", lambda: now[0])
    for hours, so_far in ((0, 1), (0.5, 1), (1.1, 2), (3, 2), (5.2, 3), (16, 3), (17.3, 4), (29, 4), (29.4, 5)):
        now[0] = 1000.0 + hours * 3600
        keep()
        assert len(tries) == so_far, hours
    offer(monkeypatch, tmp_path, said(version="1.2.0"))                           # another version: at once
    keep()
    assert len(tries) == 6 and all(tries)


def test_an_app_that_was_removed_meanwhile_does_not_come_back(monkeypatch, keep):
    fresh = mint_apps.catalogue()["tally"]
    mint_apps.remove("tally")
    with pytest.raises(mint_apps.NotNow):
        mint_apps._update("tally", fresh, lambda: True)
    assert mint_apps.installed() == {} and not mint_apps.is_on("tally")


@pytest.mark.parametrize("change", ["back", "off", "job"])
def test_what_changes_during_the_download_counts(monkeypatch, keep, change):
    """The user is back, switched updates off, or the app got something to do: not now, and it isn't a failure."""
    fetch, away = extras.fetch, [True]

    def slow(item):
        fetch(item)
        assert "tally" not in mint_apps.working                                   # no page says "Updating…" for ever
        if change == "back":
            away[0] = False
        elif change == "off":
            mint_apps.set_auto("tally", False)
        else:
            monkeypatch.setattr(mint_apps, "_at_work", lambda ident: True)
    with monkeypatch.context() as patch:
        patch.setattr(extras, "fetch", slow)
        done = mint_apps.keep_up(lambda: away[0])
    assert done == [] and _version() == "1.0.0"
    assert mint_apps.errors == mint_apps._again_at == mint_apps.working == {}
    assert sorted(p.name for p in mint_apps.folder().iterdir()) == ["index.json", "tally"]
    assert mint_apps.install("tally").version == "1.1.0"                          # the Update button doesn't ask


def test_an_update_by_itself_never_switches_an_app_on(monkeypatch, tmp_path, keep):
    """Left half-removed (Mint ended meanwhile), or the list changed under it."""
    prefs.set("mint_apps", {"other": {"on": True}})
    assert keep() == [] and _version() == "1.0.0" and prefs.get("mint_apps") == {"other": {"on": True}}
    mint_apps.turn("tally", False)
    for odd in ({"mint": "99.0"}, {"needs": ["accessibility", "screen"]}, {"version": "0.9.0"}):
        with monkeypatch.context() as patch:
            offer(patch, tmp_path, said(**{"version": "1.3.0", **odd}))
            with pytest.raises(mint_apps.NotNow):
                mint_apps._update("tally", mint_apps.catalogue()["tally"], lambda: True)
        assert not mint_apps.is_on("tally") and _version() == "1.0.0" and mint_apps.errors == {}


def _meanwhile(monkeypatch, act) -> list:
    """keep_up, with `act` done while the new version downloads (its own downloads work as usual). -> what was updated."""
    fetch = extras.fetch

    def slow(item):
        monkeypatch.setattr(extras, "fetch", fetch)
        act()
        return fetch(item)
    monkeypatch.setattr(extras, "fetch", slow)
    return mint_apps.keep_up(lambda: True)


def test_update_pressed_while_it_downloads_by_itself_leaves_it_off(monkeypatch, keep):
    mint_apps.turn("tally", False)
    assert _meanwhile(monkeypatch, lambda: mint_apps.install("tally")) == []      # (the click did it)
    assert _version() == "1.1.0" and not mint_apps.is_on("tally") and mint_apps.errors == {}


def test_update_pressed_at_the_moment_it_goes_in_leaves_it_off(monkeypatch, keep):
    mint_apps.turn("tally", False)
    put, clicks, versions = mint_apps.put, [], []

    def putting(bundle, app):
        clicks.append(threading.Thread(target=lambda: versions.append(mint_apps.install("tally").version)))
        seen = threading.Event()
        with monkeypatch.context() as patch:
            get = mint_apps.get
            patch.setattr(mint_apps, "get", lambda ident: (get(ident), seen.set())[0])
            clicks[0].start()
            assert seen.wait(5)                                                   # it saw the old one, and waits for its turn
        return put(bundle, app)
    monkeypatch.setattr(mint_apps, "put", putting)
    assert keep() == ["tally"]
    clicks[0].join(10)
    assert versions == ["1.1.0"] and not mint_apps.is_on("tally")


def test_remove_and_install_do_not_wait_for_a_download_nobody_asked_for(monkeypatch, keep):
    def act():
        mint_apps.remove("tally")
        assert prefs.get("mint_apps") == {} and not (mint_apps.folder() / "tally").exists()        # at once, and for good
    assert _meanwhile(monkeypatch, act) == []
    assert mint_apps.installed() == {} and prefs.get("mint_apps") == {} and mint_apps.errors == {}
    assert [p.name for p in mint_apps.folder().iterdir()] == ["index.json"]
    mint_apps.install("tally")
    assert _version() == "1.1.0" and mint_apps.is_on("tally")


def test_a_download_that_fails_after_the_app_was_removed_says_nothing(monkeypatch, keep):
    def slow(item):
        mint_apps.remove("tally")
        raise extras.Unavailable("offline")
    monkeypatch.setattr(extras, "fetch", slow)
    assert keep() == [] and mint_apps.errors == {} and mint_apps.installed() == {}


def test_what_an_ended_mint_left_behind_goes(monkeypatch, keep):
    monkeypatch.setattr(mint_apps, "_swept", [False])
    for left in (".tally-next", ".tally-new"):
        (mint_apps.folder() / left / "app").mkdir(parents=True)
    long_ago = time.time() - mint_apps.LEFT - 60           # (a fresh one is being installed by another process right now)
    os.utime(mint_apps.folder() / ".tally-next", (long_ago, long_ago))
    keep(away=False)
    assert not (mint_apps.folder() / ".tally-next").exists()
    mint_apps.remove("tally")
    assert [p.name for p in mint_apps.folder().iterdir()] == ["index.json"]


def test_the_new_one_takes_its_place_in_one_step(monkeypatch, keep):
    """Mint ending at any moment leaves an app that works. (A volume that can't: two steps, as before.)"""
    renames = []
    monkeypatch.setattr(mint_apps.os, "rename", lambda *a: renames.append(a))
    assert keep() == ["tally"] and renames == [] and _version() == "1.1.0"
    assert sorted(p.name for p in (mint_apps.folder() / "tally").iterdir()) == ["Tally.app"]


def test_where_two_folders_cannot_trade_places_it_goes_in_two_steps(monkeypatch, keep):
    monkeypatch.setattr(updater, "exchange", lambda one, other: 45)
    assert keep() == ["tally"] and _version() == "1.1.0"
    assert sorted(p.name for p in (mint_apps.folder() / "tally").iterdir()) == ["Tally.app"]


def test_a_list_that_cannot_be_kept_is_not_asked_for_every_minute(monkeypatch, keep):
    asked = []
    old = time.time() - mint_apps.KEEP_UP_EVERY - 5
    os.utime(mint_apps._index_file(), (old, old))
    monkeypatch.setattr(mint_apps, "look", lambda every: asked.append(every) or (_ for _ in ()).throw(OSError("disk full")))
    assert keep() == ["tally"] and keep() == [] and asked == [0.0]                # and what is known already goes in


def test_somebody_is_at_the_mac_or_something_is_recorded(monkeypatch):
    monkeypatch.setattr(updater, "_busy", lambda: False)
    monkeypatch.setattr(updater, "_idle_seconds", lambda: updater.APP_IDLE - 1)
    assert not updater.away()
    monkeypatch.setattr(updater, "_idle_seconds", lambda: updater.APP_IDLE)
    assert updater.away()
    monkeypatch.setattr(updater, "_busy", lambda: True)
    assert not updater.away()


@pytest.mark.parametrize("own", [True, False])
def test_the_loop_that_updates_mint_updates_the_apps(monkeypatch, own, tmp_path):
    """Also in a Mint that can't replace itself, and when looking after Mint's own update goes wrong."""
    class Over(BaseException):
        pass
    rounds, loops = [], []
    monkeypatch.setattr(updater, "_started", False)
    monkeypatch.setattr(updater, "_state", {**updater._state, "status": ""})
    monkeypatch.setattr(updater, "STATE_FILE", tmp_path / "update.json")
    monkeypatch.setattr(updater, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(updater, "packaged", lambda app: (own, ""))
    monkeypatch.setattr(updater, "check", lambda **k: (_ for _ in ()).throw(RuntimeError("no")))
    monkeypatch.setattr(updater, "_idle_seconds", lambda: updater.APP_IDLE)
    monkeypatch.setattr(updater, "_busy", lambda: False)
    monkeypatch.setattr(mint_apps, "keep_up", lambda away: rounds.append(away()) or 1 / 0)

    def nap(seconds):
        if len(rounds) == 2:
            raise Over
    monkeypatch.setattr(updater.time, "sleep", nap)
    monkeypatch.setattr(updater.threading, "Thread", lambda target, **k: loops.append(target) or type("T", (), {"start": lambda self: None})())
    updater.start()
    with pytest.raises(Over):
        loops[0]()
    assert rounds == [True, True]
    assert (updater._state["status"] == "error") is own


def test_an_app_that_is_here_is_never_replaced_by_an_older_one(monkeypatch, tmp_path):
    place(said(version="2.0.0"))
    offer(monkeypatch, tmp_path)
    assert mint_apps.install("tally").version == "2.0.0" and mint_apps.is_on("tally")
    mint_apps.turn("tally", False)
    offer(monkeypatch, tmp_path, said(version="3.0.0", mint="99.0"))             # the new one is for a newer Mint: this one still works
    assert mint_apps.install("tally").version == "2.0.0" and mint_apps.is_on("tally")
    mint_apps.turn("tally", False)
    monkeypatch.setattr(mint_apps, "catalogue", lambda: {})                      # no longer in the list
    assert mint_apps.install("tally").version == "2.0.0" and mint_apps.is_on("tally")


def test_a_download_that_fails_promises_nothing(monkeypatch, tmp_path):
    offer(monkeypatch, tmp_path)
    monkeypatch.setattr(extras, "_stream", lambda *a: (_ for _ in ()).throw(OSError("offline")))
    with pytest.raises(mint_apps.Refused) as said_:
        mint_apps.install("tally")
    assert "online" in str(said_.value) and "by itself" not in str(said_.value) and "0 MB" not in str(said_.value)


def test_removing_waits_until_its_program_has_ended(monkeypatch):
    place()
    answers = [{"tally": {"pid": 7}}, {"tally": {"ending": 7}}, {"tally": {"ending": 7}}, {}]
    left = []
    monkeypatch.setattr(lite_client, "request", lambda *a, **k: {"ok": True, "apps": answers[0] if len(answers) == 1 else answers.pop(0)})
    monkeypatch.setattr(shutil, "rmtree", lambda path, **k: left.append(len(answers)))
    mint_apps.remove("tally")
    assert left == [1]


def evil(name: str, link: bool = False):
    def make(path: Path) -> None:
        with zipfile.ZipFile(path, "w") as pack:
            pack.writestr("Tally.app/Contents/Resources/app.json", json.dumps(said()))
            item = zipfile.ZipInfo(name)
            item.external_attr = (0o120777 if link else 0o100644) << 16
            pack.writestr(item, "/etc")
    return make


@pytest.mark.parametrize("how,why", [
    ({"sha256": "b" * 64}, "download"), ({"inside": said(id="other")}, "asked for"), ({"inside": said(version="0.9.0")}, "asked for"),
    ({"inside": said(needs=["accessibility", "screen"])}, "permissions"), ({"archive": evil("Tally.app/../../x")}, "Mint app"),
    ({"archive": evil("/tmp/x")}, "Mint app"), ({"archive": evil("Other.app/x")}, "Mint app"),
    ({"archive": evil("Tally.app/Contents/link", True)}, "Mint app"), ({"archive": lambda p: p.write_bytes(b"PK no")}, "wrong"),
    ({"archive": evil("Tally.app/Contents/x")}, "signature")])
def test_what_is_refused_and_the_one_that_works_stays(monkeypatch, tmp_path, how, why):
    offer(monkeypatch, tmp_path)
    mint_apps.install("tally")
    data = said(version="1.1.0")
    how = dict(how)
    if "inside" in how and how["inside"]["version"] == "1.0.0":
        how["inside"] = {**how["inside"], "version": "1.1.0"}
    offer(monkeypatch, tmp_path, data, **how)
    with pytest.raises(mint_apps.Refused, match=why):
        mint_apps.install("tally")
    assert why in mint_apps.errors["tally"] and mint_apps.get("tally").version == "1.0.0" and mint_apps.is_on("tally")
    assert sorted(p.name for p in mint_apps.folder().iterdir()) == ["index.json", "tally"] and not mint_apps.working


def test_only_what_the_maker_of_this_mint_signed(monkeypatch, tmp_path):
    offer(monkeypatch, tmp_path)
    mine = tmp_path / "Hey Mint.app"
    signers = {"mine": {"adhoc": False, "leaf": "aa"}, "theirs": {"adhoc": True, "leaf": ""}}
    monkeypatch.setattr(updater, "running_app", lambda: mine)
    monkeypatch.setattr(updater, "signer", lambda app: signers["mine" if app == mine else "theirs"])
    for theirs in ({"adhoc": True, "leaf": ""}, {"adhoc": False, "leaf": ""}, {"adhoc": False, "leaf": "bb"}):
        signers["theirs"] = theirs
        with pytest.raises(mint_apps.Refused, match="signed"):
            mint_apps.install("tally")
    assert mint_apps.installed() == {}
    signers["theirs"] = {"adhoc": True, "leaf": ""}
    signers["mine"] = {"adhoc": True, "known": False, "leaf": ""}                 # (moved or being replaced: it can't be read)
    with pytest.raises(mint_apps.Refused, match="signature"):
        mint_apps.install("tally")
    signers["mine"], signers["theirs"] = {"adhoc": False, "leaf": "aa"}, {"adhoc": False, "leaf": "aa"}
    assert mint_apps.install("tally").version == "1.0.0"


# --- Mint Lite runs them --------------------------------------------------------------------------------------------------------------

TALKS = textwrap.dedent(f"""\
    #!{sys.executable}
    import json, os, sys
    def say(**message): print(json.dumps(message), flush=True)
    out = open(os.path.join(os.path.dirname(__file__), "heard"), "a")
    print("not json", flush=True)
    for line in sys.stdin:
        out.write(line); out.flush()
        message = json.loads(line)
        if message["type"] == "hello":
            out.write(json.dumps({{"env": sorted(os.environ)}}) + "\\n"); out.flush()
            say(type="ready"); say(type="status", text="Counting", needs=["accessibility", "camera"])
        if message.get("command") == "reset": sys.exit(3)
        if message["type"] == "quit": break
    out.write('{{"type": "gone"}}\\n')
    """)


class Hot:
    """hotkeys.HotKeys without the Mac."""
    def __init__(self, refuse=()):
        self.keys, self.refuse = {}, refuse

    def register(self, keys, callback, group=""):
        if keys in self.refuse:
            return False
        self.keys[keys] = (callback, group)
        return True

    def clear(self, group=None):
        self.keys = {k: v for k, v in self.keys.items() if v[1] != group}


class Loop:
    """The main thread, and its timers: run when the test says so."""
    def __init__(self):
        self.jobs, self.timers, self.lock = [], [], threading.Lock()

    def main(self, job):
        with self.lock:
            self.jobs.append(job)

    def later(self, seconds, job):
        self.timers.append((seconds, job))

    def until(self, check, seconds=8.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            with self.lock:
                jobs, self.jobs = self.jobs, []
            for job in jobs:
                job()
            if check():
                return True
            time.sleep(0.01)
        return False


@pytest.fixture
def lite():
    loop = Loop()
    made = []

    def make(hot=None):
        service = lite_apps.Service(hot, main=loop.main, later=loop.later)
        made.append(service)
        service.start()
        return service, loop
    yield make
    for service in made:
        service.stop()


def heard(app) -> list:
    path = app.program.parent / "heard"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def test_lite_knows_that_an_app_has_a_program_at_work(lite):
    service, _loop = lite(Hot())
    assert not service.at_work(), "no app runs"
    rests = subprocess.Popen(["/bin/sh", "-c", "read x"], stdin=subprocess.PIPE)
    works = subprocess.Popen(["/bin/sh", "-c", "cat; true"], stdin=subprocess.PIPE)            # one that started a program of its own
    try:
        service.running = {"tally": SimpleNamespace(process=rests)}
        assert not service.at_work(), "it runs and does nothing"
        service.running["other"] = SimpleNamespace(process=works)
        deadline = time.monotonic() + 10
        while not service.at_work() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert service.at_work()
    finally:
        service.running = {}
        for worker in (rests, works):
            worker.stdin.close()
            worker.wait(10)


def test_lite_runs_what_is_on_and_tells_it_what_changes(monkeypatch, lite):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setenv("SOME_TOKEN", "x")
    app = place(program=TALKS)
    hot = Hot()
    service, loop = lite(hot)
    assert service.running == {} and hot.keys == {}                              # installed, but off
    mint_apps.turn("tally", True)
    service.prefs_changed()
    assert loop.until(lambda: service.running["tally"].words)
    now = service._status({})["apps"]["tally"]
    assert now["ready"] and now["text"] == "Counting" and now["needs"] == ["accessibility"] and now["taken"] == []
    first, env = heard(app)[:2]
    assert first["type"] == "hello" and first["api"] == 1 and first["settings"] == {"live": True, "unit": "words"}
    assert Path(first["data"]).is_dir() and "GEMINI_API_KEY" not in env["env"] and "SOME_TOKEN" not in env["env"] and "PATH" in env["env"]
    mint_apps.set_value(app, "unit", "lines")
    service.prefs_changed()
    service.prefs_changed()                                                      # (nothing new: nothing said)
    hot.keys["ctrl+option+t"][0]()
    assert service.do("tally", "nothing") and service.do("other", "open")
    asked = []
    threading.Thread(target=lambda: asked.append(service._do({"id": "tally", "do": "none"}))).start()        # as the socket asks
    assert loop.until(lambda: asked) and asked == [{"ok": False, "error": "it can't do that"}]
    assert loop.until(lambda: len(heard(app)) >= 4)
    assert heard(app)[2:] == [{"type": "settings", "settings": {"live": True, "unit": "lines"}},
                              {"type": "do", "command": "open", "keys": "ctrl+option+t"}]
    process = service.running["tally"].process
    mint_apps.turn("tally", False)
    service.prefs_changed()
    assert loop.until(lambda: process.poll() is not None) and process.returncode == 0
    assert heard(app)[-1] == {"type": "gone"} and service.running == {} and hot.keys == {} and loop.timers == []


def test_one_that_crashes_comes_back_a_few_times_then_stays_off(lite):
    place(program="#!/bin/sh\nexit 1\n")
    mint_apps.turn("tally", True)
    service, loop = lite()
    for n, wait in enumerate(lite_apps.RESTARTS):
        assert loop.until(lambda n=n: len(loop.timers) == n + 1)
        assert loop.timers[n][0] == wait and "tally" not in service.running
        service.prefs_changed()                                                  # another setting changes: it isn't started early
        assert "tally" not in service.running
        loop.timers[n][1]()
    assert loop.until(lambda: service.given_up) and service._status({})["apps"] == {"tally": {"stopped": True}}
    service.prefs_changed()
    assert service.running == {} and len(loop.timers) == len(lite_apps.RESTARTS)
    app = place(program=TALKS)
    service.again("tally")
    assert loop.until(lambda: service.running["tally"].ready)
    service.do("tally", "reset")                                                 # and a crash later on counts from one again
    assert loop.until(lambda: len(loop.timers) == len(lite_apps.RESTARTS) + 1) and loop.timers[-1][0] == lite_apps.RESTARTS[0]
    assert app.id not in service.given_up


def test_a_new_version_is_given_a_chance_after_the_old_one_was_left_off(lite):
    place(program="#!/bin/sh\nexit 1\n")
    mint_apps.turn("tally", True)
    service, loop = lite()
    for n in range(len(lite_apps.RESTARTS)):
        assert loop.until(lambda n=n: len(loop.timers) == n + 1)
        loop.timers[n][1]()
    assert loop.until(lambda: service.given_up)
    place(said(version="1.0.1"), program=TALKS)
    service.prefs_changed()
    assert loop.until(lambda: "tally" in service.running and service.running["tally"].ready) and not service.crashes


def test_lite_says_which_program_is_still_ending(lite):
    place(program="#!/bin/sh\ntrap '' TERM\ncat >/dev/null\nsleep 0.6\n")
    mint_apps.turn("tally", True)
    service, loop = lite()
    pid = service.running["tally"].process.pid
    mint_apps.turn("tally", False)
    service.prefs_changed()
    assert service._status({})["apps"] == {"tally": {"ending": pid}}
    assert loop.until(lambda: service._status({})["apps"] == {})


def test_an_app_that_does_not_listen_never_holds_mint_up(lite):
    place(program="#!/bin/sh\nexec sleep 60\n")
    mint_apps.turn("tally", True)
    service, loop = lite()
    now = service.running["tally"]
    began = time.monotonic()
    for _ in range(3000):
        service.do("tally", "open")
        if "tally" not in service.running or now.process.poll() is not None:
            break
    assert time.monotonic() - began < 3 and loop.until(lambda: now.process.poll() is not None)


def test_lite_tells_how_loud_mint_speaks_and_hears_it_back(lite):
    talks = TALKS.replace('if message.get("command") == "reset"', """if message["type"] == "do": say(type="voice", voice={"level": 0.25, "silent": True})
    if message.get("command") == "reset\"""")
    app = place(said(voice=True), talks)
    prefs.set("voice_loudness", 0.8)
    service, loop = lite(Hot())
    mint_apps.turn("tally", True)
    service.prefs_changed()
    assert loop.until(lambda: service.running["tally"].words)
    assert heard(app)[0]["voice"] == {"level": 0.8, "silent": False}
    prefs.set("voice_loudness", 0.6)                                             # (the slider in Settings)
    service.voice_changed()
    prefs.set("voice_on", False)
    service.voice_changed()
    service._heard(service.running["tally"], "voice", {"voice": {"level": 0.1}})       # (on its way when the voice went off)
    assert prefs.get("voice_loudness") == 0.6
    prefs.set("voice_on", True)
    service.voice_changed()
    assert loop.until(lambda: len(heard(app)) >= 5)
    assert [line["voice"] for line in heard(app)[2:]] == [{"level": 0.6, "silent": False}, None, {"level": 0.6, "silent": False}]
    service.do("tally", "open")
    assert loop.until(lambda: prefs.get("voice_loudness") == 0.25)
    assert prefs.get("voice") is False                                           # ("Spoken replies" went off with it)
    service.voice_changed()
    service.do("tally", "open")
    assert loop.until(lambda: len(heard(app)) >= 7)
    assert [line["type"] for line in heard(app)[5:]] == ["do", "do"]             # (what it said itself isn't told back)


def test_a_changed_setting_of_the_voice_reaches_the_apps_and_nothing_more(monkeypatch):
    from PyObjCTools import AppHelper

    from mint.app import lite as lite_app
    monkeypatch.setattr(AppHelper, "callAfter", lambda fn, *a: fn())
    monkeypatch.setattr(lite_app, "AppHelper", AppHelper, raising=False)
    told = []
    me = SimpleNamespace(apps=SimpleNamespace(voice_changed=lambda: told.append("voice"), prefs_changed=lambda: told.append("all")),
                         windows=None, sync_menubar=lambda: None, follow_talk=lambda: None, menubar=None)
    for key in ("voice", "voice_loudness", "voice_on", "assistant_on"):
        lite_app.Lite._prefs_changed(me, key, True)
    assert told == ["voice"] * 4
    lite_app.Lite._prefs_changed(me, "mint_apps", {})
    assert told[4:] == ["all"]


def test_an_app_that_did_not_say_so_has_nothing_to_do_with_the_voice(lite):
    talks = TALKS.replace('say(type="ready")', 'say(type="voice", voice={"level": 0.25}); say(type="ready")')
    app = place(program=talks)
    service, loop = lite(Hot())
    mint_apps.turn("tally", True)
    service.prefs_changed()
    assert loop.until(lambda: service.running["tally"].words)
    assert "voice" not in heard(app)[0] and prefs.get("voice_loudness") == 1.0


def test_lite_that_ends_takes_them_along(lite):
    app = place(program=TALKS)
    mint_apps.turn("tally", True)
    service, loop = lite()
    assert loop.until(lambda: service.running["tally"].ready)
    process = service.running["tally"].process
    service.stop()
    assert process.poll() == 0 and heard(app)[-1] == {"type": "gone"}
    service.prefs_changed()
    assert service.running == {} and loop.timers == []


def test_mints_own_shortcuts_win_and_all_wait_while_one_is_recorded(monkeypatch, lite):
    app = place(program=TALKS)
    mint_apps.turn("tally", True)
    mint_apps.set_value(app, "reset_keys", "ctrl+option+r")
    monkeypatch.setattr(windows, "clashes", lambda keys: "files" if keys == "ctrl+option+t" else "")
    hot = Hot(refuse=("ctrl+option+r",))
    service, _ = lite(hot)
    assert hot.keys == {} and sorted(service.taken["tally"]) == ["open_keys", "reset_keys"]
    hot.refuse = ()
    service.register()
    assert list(hot.keys) == ["ctrl+option+r"]
    from mint.app import lite_windows
    monkeypatch.setattr("PyObjCTools.AppHelper.callLater", lambda *a: None)
    layouts = lite_windows.Service(None)
    layouts.added = service
    layouts.pause(True)
    assert hot.keys == {}
    layouts.pause(False)
    assert list(hot.keys) == ["ctrl+option+r"]


def test_a_layout_takes_its_keys_from_an_app_and_gives_them_back(monkeypatch, lite):
    from mint.app import lite_windows
    app = place(program=TALKS)
    mint_apps.turn("tally", True)
    mint_apps.set_value(app, "open_keys", windows.shortcut("left_half"))

    class One(Hot):                                          # a key belongs to who asked first, as in the real one
        def register(self, keys, callback, group=""):
            return keys not in self.keys and super().register(keys, callback, group)
    hot = One()
    monkeypatch.setattr(windows, "clashes", lambda keys: "")
    service, _ = lite(hot)
    layouts = lite_windows.Service(hot)
    layouts.added = service
    assert hot.keys[windows.shortcut("left_half")][1] == lite_apps.GROUP
    prefs.set("mint_parts", {"windows": True})
    prefs.set("window_keys_on", True)
    layouts.register()
    assert hot.keys[windows.shortcut("left_half")][1] == lite_windows.GROUP and "left_half" not in layouts.taken
    assert service.taken == {"tally": ["open_keys"]}
    prefs.set("window_keys_on", False)
    layouts.register()
    assert hot.keys[windows.shortcut("left_half")][1] == lite_apps.GROUP and service.taken == {}


# --- by voice, and in Settings ---------------------------------------------------------------------------------------------------------------

def test_by_voice(monkeypatch, tmp_path):
    from mint.tools import mac
    offer(monkeypatch, tmp_path)
    ask = lambda value, app="": mac.tool({"control": "mint_app", "value": value, "app": app})  # noqa: E731
    assert "can be installed" in ask("list") and ask("install", "the Peek app").startswith("FAILED")
    assert ask("open", "Mint Tally").startswith("FAILED") and "isn't installed" in ask("open", "Mint Tally")
    assert ask("install", "Mint Tally").startswith("Mint Tally is installed") and "already" in ask("install", "tally")
    assert ask("off", "tally") == "Mint Tally is off." and not mint_apps.is_on("tally")
    assert "open (Show the count)" in ask("dance", "tally")
    asked = []
    monkeypatch.setattr(lite_client, "request", lambda command, *a, **k: asked.append((command, k)) or {"ok": True})
    assert ask("Show the count", "word tally") == "Show the count: done." and asked == [("mint_app", {"id": "tally", "do": "open"})]
    monkeypatch.setattr(lite_client, "request", lambda *a, **k: {"ok": True, "apps": {}})
    assert ask("remove", "tally").startswith("Mint Tally is off this Mac") and mint_apps.installed() == {}


SOUND = {"id": "sound", "name": "Mint Tally Sound", "words": "volume", "commands": [
    {"key": "open", "title": "Show it"}, {"key": "set", "title": "Set a volume", "takes": "an app and a number"}]}


def test_a_command_that_takes_words(monkeypatch, tmp_path):
    from mint.tools import mac
    place(said(**SOUND, settings=[]))
    ask = lambda value: mac.tool({"control": "mint_app", "value": value, "app": "tally sound"})  # noqa: E731
    asked = []
    monkeypatch.setattr(lite_client, "request", lambda command, *a, **k: asked.append(k) or {"ok": True, "text": "Player is at 30 % now."})
    assert ask("set Player 30") == "Player is at 30 % now." and ask("Mute Player") == "Player is at 30 % now."
    assert asked == [{"id": "sound", "do": "set", "words": "Player 30"}, {"id": "sound", "do": "set", "words": "Mute Player"}]
    assert "set (Set a volume: an app and a number)" in mint_apps.control("list")
    assert ask("set") == "FAILED: set needs an app and a number." and ask("dance").startswith("FAILED") and len(asked) == 2
    monkeypatch.setattr(lite_client, "request", lambda *a, **k: {"ok": False, "error": "it isn't running"})
    assert ask("set Player 30") == "FAILED: Mint Tally Sound: it isn't running."
    with pytest.raises(ValueError):
        mint_apps.parse(said(commands=[{"key": "set", "title": "Set", "takes": 3}], settings=[]))


ANSWERS = textwrap.dedent(f"""\
    #!{sys.executable}
    import json, sys
    for line in sys.stdin:
        message = json.loads(line)
        if message["type"] == "do" and message["words"] != "nothing":
            print(json.dumps({{"type": "answer", "ask": 99, "text": "another's"}}), flush=True)
            print(json.dumps({{"type": "answer", "ask": message["ask"], "text": message["words"] + " is done"}}), flush=True)
    """)


def test_lite_waits_for_what_an_app_says_it_did(monkeypatch, lite):
    place(said(**SOUND, settings=[]), ANSWERS)
    mint_apps.turn("sound", True)
    service, loop = lite()

    def ask(**request) -> dict:
        got = []
        threading.Thread(target=lambda: got.append(service._do({"id": "sound", "do": "set", **request}))).start()
        assert loop.until(lambda: got)
        return got[0]
    monkeypatch.setattr(lite_apps, "ANSWER_WAIT", 8.0)                 # (a Python that starts takes a moment)
    assert ask(words="Player 30") == {"ok": True, "text": "Player 30 is done"}
    assert ask(words="x", do="open") == {"ok": False, "error": "it can't do that"}
    assert ask(words="x", id="other") == {"ok": False, "error": "it isn't running"}
    monkeypatch.setattr(lite_apps, "ANSWER_WAIT", 0.3)
    assert ask(words="nothing") == {"ok": False, "error": "no answer"} and service.running["sound"].asked == {}
    monkeypatch.setattr(lite_apps, "ANSWER_WAIT", 0.05)
    waiting, sent = [], []
    monkeypatch.setattr(service, "_main", waiting.append)              # (Lite's main thread is busy)
    with monkeypatch.context() as patch:
        patch.setattr(service.running["sound"], "send", lambda message: sent.append(message) or True)
        assert service.ask("sound", "set", "Player 30") == {"ok": False, "error": "no answer"}
        waiting[0]()
    assert sent == [] and service.running["sound"].asked == {}         # "it failed" was said: it isn't done after all


def test_a_word_for_mints_own_app_never_touches_an_added_one(monkeypatch, tmp_path):
    place(said(words="count window windows clipboard words"))
    mint_apps.turn("tally", True)
    for words in ("Mint Windows", "windows", "the windows app", "clipboard", "Mint Files"):
        for action in ("off", "remove", "open"):
            mint_apps.control(action, words)
            assert mint_apps.is_on("tally") and mint_apps.get("tally") is not None, (action, words)
    assert mint_apps.control("remove", "count words").startswith("FAILED") and mint_apps.is_on("tally")      # by its name only
    assert mint_apps.find("count words").id == "tally"


def test_voice_says_on_only_when_it_is(monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(lite_client, "request", lambda command, *a, **k: asked.append((command, k)) or {"ok": True})
    offer(monkeypatch, tmp_path)
    mint_apps.install("tally")
    mint_apps.turn("tally", False)
    offer(monkeypatch, tmp_path, said(version="1.1.0"))
    assert "installed and on" in mint_apps.control("install", "tally") and mint_apps.is_on("tally")
    assert mint_apps.get("tally").version == "1.1.0"
    assert mint_apps.control("on", "tally") == "Mint Tally is on." and ("mint_app_again", {"id": "tally"}) in asked
    place(said(mint="99.0"))
    shutil.rmtree(mint_apps.folder() / "tally")
    place(said(mint="99.0"))
    assert mint_apps.control("on", "tally").startswith("FAILED") and "Update Mint" in mint_apps.control("on", "tally")


def _all(view, kind) -> list:
    return ([view] if isinstance(view, kind) else []) + [v for sub in view.subviews() for v in _all(sub, kind)]


def _words(page) -> str:
    import AppKit
    return "\n".join(str(v.stringValue()) for v in _all(page.doc, AppKit.NSTextField))


def test_the_store_and_a_page_before_and_after(monkeypatch, tmp_path, agy):  # noqa: F811
    monkeypatch.setattr(settings_apps, "_look", lambda owner: None)
    prefs.set("mint_parts", {"windows": True, "switches": True})
    win = _window()
    page = _built(win, "mint_apps")                                              # nothing to get, as far as it knows
    assert "Categories" in _words(page) and settings_apps.LOOKING in _words(page) and "get_more" in win._anchors
    offer(monkeypatch, tmp_path)
    page = _built(win, "mint_apps")
    tiles = {str(t.accessibilityLabel()): t for t in _all(page.doc, settings_apps_store.MintAppCell)}
    assert settings_apps.LOOKING not in _words(page) and list(tiles)[-1] == "Mint Tally, Counts words, Install" and len(tiles) == 7
    opened = []
    monkeypatch.setattr(win, "select", lambda key, anchor="": opened.append(key))
    list(tiles.values())[-1].on_click(None)
    assert opened == ["app:tally"]
    before = _words(_built(win, "app:tally"))
    assert "What it does" in before and "Accessibility" in before and "Install" in [
        str(b.title()) for b in _all(_built(win, "app:tally").doc, __import__("AppKit").NSButton)]
    app = mint_apps.install("tally")
    page = _built(win, "mint_apps")
    assert str(_all(page.doc, settings_apps_store.MintAppCell)[-1].accessibilityLabel()) == "Mint Tally, Counts words, On your Mac"
    settings_apps.find.shown(win).view = "here"
    page = _built(win, "mint_apps")
    assert str(_all(page.doc, settings_apps_store.MintAppRow)[-1].accessibilityLabel()) == "Mint Tally, Counts words, ⌃⌥T"
    monkeypatch.setattr(settings_apps, "app_facts", lambda key: {"helper": True, "allowed": {"accessibility": "ask"},
                                                                 "now": {"ready": True, "text": "", "taken": ["open_keys"]}})
    settings._FACTS_CACHE.clear()
    after = _words(_built(win, "app:tally"))
    for words in ("On.", "Needs your OK", "Counting", "While you type", "A note.", "Something else on this Mac uses these keys.",
                  "Remove it from this Mac", "By Alex."):
        assert words in after, words
    assert settings.page_title("app:tally") == "Mint Tally" and settings.page_tint("app:tally") == app.tint


@pytest.mark.parametrize("key", ["app:tally", "mint_apps", "windows"])
@pytest.mark.parametrize("changed", [False, True])
def test_a_page_opened_first_is_not_drawn_over_and_over(key, changed, monkeypatch, tmp_path, agy):  # noqa: F811
    """Straight to an app's page (a pin, a search, the voice), without the Mint apps page before it: each draw looks for the list."""
    place()
    monkeypatch.setattr(settings_apps, "app_facts", lambda _key: {})
    monkeypatch.setattr(settings.SettingsWindow, "_front", lambda self: None)
    monkeypatch.setattr(settings.SettingsWindow, "_perm_watch", lambda self, gen: None)
    looks, waiting, drawn = [], [], []
    monkeypatch.setattr(mint_apps, "look", lambda: looks.append(1) or (changed and len(looks) == 1))
    monkeypatch.setattr(settings_apps._sw.AppHelper, "callAfter", lambda act, *args: waiting.append((act, args)))
    monkeypatch.setattr(settings_apps, "threading",
                        type("Now", (), {"Thread": lambda target, **_kw: type("T", (), {"start": staticmethod(target)})}))
    win = settings.SettingsWindow({"audio_status": lambda: "ok"})
    fill = win._fill
    monkeypatch.setattr(win, "_fill", lambda: drawn.append(1) or fill())
    again = settings_apps._again
    win.show(key)
    try:
        drawn.clear()
        for _ in range(12):
            turn, waiting[:] = list(waiting), []
            for act, args in turn:
                if act is again:
                    act(*args)
        assert len(drawn) == (changed and key != "windows")
    finally:
        win.window.close()


@pytest.mark.parametrize("manifest", sorted((ROOT / "mint-apps").glob("*/app.json")), ids=lambda path: path.parent.name)
def test_its_line_is_never_cut_off_and_it_has_a_scene(manifest, monkeypatch):
    monkeypatch.setattr(settings_apps, "_look", lambda owner: None)
    app = place(json.loads(manifest.read_text(encoding="utf-8")) | {"mint": "1.0.0"})
    monkeypatch.setattr(mint_apps, "catalogue", lambda: {app.id: app})           # (with others beside it, so that it is a tile once, then the large one)
    win, seen = _window(), 0
    for featured in ((app.id, "windows", "files"), ("windows", app.id, "files")):
        monkeypatch.setattr(mint_apps, "featured", lambda featured=featured: featured)
        for view in ("get", "here"):
            settings_apps.find.shown(win).view = view
            doc = _built(win, "mint_apps").doc
            for line in [v for v in _all(doc, __import__("AppKit").NSTextField) if str(v.stringValue()) == app.about]:
                seen, room = seen + 1, line.frame().size
                assert line.cell().cellSizeForBounds_(((0, 0), (room.width, 999))).height <= room.height + 1, (app.about, view)
    assert seen >= 4 and settings.ADDED + app.id in settings_apps.ADDED_SCENES


def test_settings_has_a_switch_for_the_updates_of_all_and_of_each(monkeypatch, tmp_path, agy):  # noqa: F811
    monkeypatch.setattr(settings_apps, "_look", lambda owner: None)
    monkeypatch.setattr(settings_apps, "app_facts", lambda key: {})
    offer(monkeypatch, tmp_path)
    mint_apps.install("tally")
    win = _window()

    def switch(key, title):
        settings_apps.find.shown(win).view = "here"
        found = [v for v in _all(_built(win, key).doc, __import__("AppKit").NSView)
                 if v.isAccessibilityElement() and str(v.accessibilityLabel()) == title and hasattr(v, "performClick_")]
        return found[0] if found else None
    one, every = ("app:tally", "Update automatically"), ("mint_apps", "Update apps automatically")
    assert switch(*one).state() and switch(*every).state()                       # on unless it was switched off
    switch(*one).performClick_(None)
    assert not mint_apps.auto("tally") and mint_apps.auto() and not switch(*one).state()
    switch(*every).performClick_(None)
    assert not mint_apps.auto() and not switch(*every).state() and switch(*one) is None
    switch(*every).performClick_(None)
    assert mint_apps.auto() and not mint_apps.auto("tally")                      # what was chosen for one is kept


def test_an_app_for_a_newer_mint_shows_even_if_it_says_things_this_one_cannot_read():
    good = {**said(), "file": "tally-1.0.0.zip", "size": 5, "sha256": "a" * 64}
    odd = {**good, "needs": ["telepathy"], "settings": [{"title": "A", "rows": [{"key": "a", "type": "slider", "title": "A"}]}]}
    listed = lambda item: mint_apps._parse_index(json.dumps({"apps": [item]}).encode())  # noqa: E731
    assert listed(odd) == {} and mint_apps.why_not(listed({**odd, "mint": "99.0"})["tally"]) == "Update Mint first"
    assert listed({**odd, "mint": "99.0", "sha256": "x"}) == {} and listed({**good, "mint": None}) == {}


def test_hide_the_widgets_means_mints_own_when_they_are_there(monkeypatch):
    from mint.tools import mac, switches
    turned, asked = [], []
    monkeypatch.setattr(switches, "control", lambda key, value: turned.append((key, value)) or "macOS")
    monkeypatch.setattr(lite_client, "request", lambda op, *a, **k: asked.append(k.get("do")) or {"ok": True})
    ask = lambda value, **more: mac.tool({"control": "widgets", "value": value, **more})  # noqa: E731
    assert ask("off") == "macOS" and turned == [("widgets", "off")]                    # not installed
    place(json.loads((ROOT / "mint-apps" / "widgets" / "app.json").read_text(encoding="utf-8")) | {"mint": "1.0.0"})
    assert ask("off") == "macOS"                                                         # installed, but off
    mint_apps.turn("widgets", True)
    assert [ask(v).endswith("done.") for v in ("off", "hide", "show", "on", "toggle")] == [True] * 5
    assert asked == ["hide", "hide", "show", "show", "toggle"]
    turned.clear()
    assert ask("off", app="macOS") == ask("status") == ask("sideways") == "macOS" and len(turned) == 3


def test_a_button_on_the_page_gives_its_command_and_the_calendar_waits_until_it_is_used(monkeypatch, agy):  # noqa: F811
    import AppKit
    monkeypatch.setattr(settings_apps, "_look", lambda owner: None)
    data = said(needs=["calendar"])
    data["settings"][0]["rows"].append({"key": "go", "type": "button", "title": "See it now", "label": "Show…", "command": "open"})
    app = place(data)
    assert mint_apps.values(app) == {"live": True, "unit": "words"}                  # a button is no setting
    asked, came = [], threading.Event()
    monkeypatch.setattr(lite_client, "request", lambda op, *a, **k: (asked.append((op, k)), came.set()) and {"ok": True})
    facts = {"helper": True, "allowed": {"calendar": "ask"}, "now": {"ready": True, "text": "", "needs": []}}
    monkeypatch.setattr(settings_apps, "app_facts", lambda key: facts)
    win = _window()

    def built():
        settings._FACTS_CACHE.clear()
        return _built(win, "app:tally")
    assert "Switch Mint Tally on first." in _words(built())
    mint_apps.turn("tally", True)
    page = built()
    assert "Needs your OK" not in _words(page) and "Switch Mint Tally on first." not in _words(page)
    asked.clear(), came.clear()
    next(b for b in _all(page.doc, AppKit.NSButton) if str(b.title()).startswith("Show")).performClick_(None)
    assert came.wait(3) and asked == [("mint_app", {"id": "tally", "do": "open"})]
    facts["now"]["needs"] = ["calendar"]
    assert "Needs your OK" in _words(built()) and "Show your events and birthdays." in _words(built())


def test_apps_are_added_to_a_list_and_taken_out(monkeypatch, tmp_path, agy):  # noqa: F811
    import AppKit
    monkeypatch.setattr(settings_apps, "_look", lambda owner: None)
    monkeypatch.setattr(settings_apps, "_again", lambda owner, *keys: None)
    monkeypatch.setattr(settings_apps._sw.AppHelper, "callAfter", lambda *a: None)
    monkeypatch.setattr(settings_apps, "app_facts", lambda key: {"helper": True, "allowed": {}, "now": {}})
    text = "/System/Applications/TextEdit.app"
    where = {"com.apple.TextEdit": text, "com.example.notes": "/System/Applications/Notes.app"}
    monkeypatch.setattr(settings_apps, "_app_at", lambda bundle: where.get(bundle, ""))
    monkeypatch.setattr("mint.tools.connectors.installed_apps", lambda: {b: {"path": p} for b, p in where.items()})
    app = place(said(settings=[STAY]))
    mint_apps.turn("tally", True)
    mint_apps.set_value(app, "stay", ["com.apple.TextEdit", "com.gone.app"])
    assert "com.example.notes" in {b for _n, b, _p in settings_apps._to_add(["com.apple.TextEdit"])}
    assert not {"com.apple.TextEdit", "com.apple.finder"} & {b for _n, b, _p in settings_apps._to_add(["com.apple.TextEdit"])}
    win = _window()

    def button(label):
        return next(b for b in _all(_built(win, "app:tally").doc, AppKit.NSButton) if str(b.accessibilityLabel()) == label)
    assert "TextEdit" in _words(_built(win, "app:tally")) and "gone" not in _words(_built(win, "app:tally"))
    chosen = []
    monkeypatch.setattr(settings_apps, "_pop", lambda menu, button: chosen.append(menu))
    add = button("Add to Stay open")
    add.target().changed_(add)
    item = next(i for i in chosen[0].itemArray() if str(i.title()) == "Notes")
    item.target().changed_(item)
    assert mint_apps.values(app)["stay"] == ["com.apple.TextEdit", "com.gone.app", "com.example.notes"]
    out = button("Remove TextEdit")
    out.target().changed_(out)
    assert mint_apps.values(app)["stay"] == ["com.gone.app", "com.example.notes"]


def test_a_button_gives_its_command_and_the_camera_is_asked_for_by_the_app_itself(monkeypatch, agy):  # noqa: F811
    import AppKit
    from mint.core import permissions
    monkeypatch.setattr(settings_apps, "_look", lambda owner: None)
    data = said(needs=["accessibility", "camera"])
    data["settings"][0]["rows"].append({"key": "go", "type": "button", "title": "Faces", "label": "Show…", "command": "open"})
    app = place(data)
    assert mint_apps.values(app) == {"live": True, "unit": "words"}                  # a button is no setting
    kinds = []
    monkeypatch.setattr(permissions, "snapshot", lambda kinds_=None, **k: kinds.append(k["kinds"]) or {"accessibility": "allowed"})
    assert settings_apps.app_facts("app:tally")["allowed"] == {"accessibility": "allowed"}
    assert kinds == [["accessibility"]]                                              # Mint never looks at its own camera permission
    asked, came = [], threading.Event()
    monkeypatch.setattr(lite_client, "request", lambda op, *a, **k: (asked.append((op, k)), came.set()) and {"ok": True})
    facts = {"helper": True, "allowed": {"accessibility": "allowed"}, "now": {"ready": True, "text": "", "needs": []}}
    monkeypatch.setattr(settings_apps, "app_facts", lambda key: facts)
    win = _window()

    def built():
        settings._FACTS_CACHE.clear()
        return _built(win, "app:tally")
    assert "Switch Mint Tally on first." in _words(built())
    mint_apps.turn("tally", True)
    page = built()
    assert "Needs your OK" not in _words(page) and "Switch Mint Tally on first." not in _words(page)
    asked.clear(), came.clear()
    next(b for b in _all(page.doc, AppKit.NSButton) if str(b.title()).startswith("Show")).performClick_(None)
    assert came.wait(3) and asked == [("mint_app", {"id": "tally", "do": "open"})]

    facts["now"]["needs"] = ["camera"]                                               # the app says that it was refused
    page, opened = built(), []
    assert "Needs your OK" in _words(page) and "switch on Mint Tally in the list" in _words(page)
    monkeypatch.setattr(permissions, "open_pane", opened.append)
    assert "its apps use the same permissions" not in _words(page)
    next(b for b in _all(page.doc, AppKit.NSButton) if str(b.title()).startswith("Open Settings")).performClick_(None)
    assert opened == ["camera"] and permissions.PANES["camera"] == "Privacy_Camera"
    assert "camera" not in [kind for kind, *_ in permissions.ALL]                      # and it is not in Mint's own list
    facts["allowed"] = {"accessibility": "ask"}                                      # both: each with its own name
    assert "its apps use the same permissions" in _words(built()) and "switch on Mint Tally in the list" in _words(built())


def test_networks_need_a_readme_and_become_part_of_the_app(monkeypatch, tmp_path):
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import mint_apps as tool
    finally:
        sys.path.pop(0)
    folder = tmp_path / "mint-apps" / "tally"
    (folder / "Sources").mkdir(parents=True)
    (folder / "Sources" / "main.swift").write_text("// SPDX-License-Identifier: GPL-3.0-or-later\n")
    (folder / "app.json").write_text(json.dumps(said(kind="mac", mac_app=False)))
    monkeypatch.setattr(tool, "ROOT", tmp_path)
    monkeypatch.setattr(tool, "APPS", tmp_path / "mint-apps")
    assert tool.problems("tally") == []
    (folder / "Models" / "who.mlpackage").mkdir(parents=True)
    assert any("README" in line for line in tool.problems("tally"))
    (folder / "Models" / "README.md").write_text("From there.")
    assert tool.problems("tally") == []
    (folder / "Models" / "who.net").write_text("{}")
    assert tool.problems("tally") == []
    (folder / "Models" / "weights.bin").write_text("x")
    assert any("weights.bin" in line for line in tool.problems("tally"))
    # a plain network goes into the app as it is, and where it is from and its licences with it
    (folder / "Models" / "LICENSES.txt").write_text("Free.")
    (folder / "Models" / "who.mlpackage").rmdir()
    into, bare = tmp_path / "into", tmp_path / "bare"
    into.mkdir()
    bare.mkdir()
    tool.models("tally", into)
    assert {path.name: path.read_text() for path in into.iterdir()} == {"who.net": "{}", "MODELS.md": "From there.", "LICENSES.txt": "Free."}
    (tmp_path / "mint-apps" / "plain" / "Models").mkdir(parents=True)
    (tmp_path / "mint-apps" / "plain" / "Models" / "README.md").write_text("No network is here yet.")
    tool.models("plain", bare)
    assert not list(bare.iterdir())


def test_face_id_works_its_networks_out_itself_and_takes_no_others():
    face = Path(__file__).resolve().parent.parent / "mint-apps" / "face"
    code = {path.name: path.read_text(encoding="utf-8") for path in sorted((face / "Sources").glob("*.swift"))}
    assert not [name for name, text in code.items() if re.search(r"CoreML|MLModel|VNCoreML|\.mlmodelc|MPSGraph|BNNSGraph", text)]
    assert not list((face / "Models").glob("*.mlpackage"))
    sums = dict(re.findall(r'"(\w+)": "([0-9a-f]{64})"', code["Who.swift"]))
    assert sums == {path.stem: hashlib.sha256(path.read_bytes()).hexdigest() for path in (face / "Models").glob("*.net")} and len(sums) == 3


def test_settings_finds_an_added_app_and_never_opens_one_that_is_gone(monkeypatch, tmp_path):
    offer(monkeypatch, tmp_path)
    assert settings.search("tally")[0] == ("app:tally", "", "Mint apps ▸ Mint Tally")
    assert settings.page_for("tally") == settings.page_for("app:tally") == "app:tally" and settings.side_key("app:tally") == "mint_apps"
    assert settings.page_for("app:gone") == "mint_apps" and settings.page_for("gone") == "general" and settings.page_for("windows") == "windows"


def test_the_tile_installs_and_says_why_it_could_not(monkeypatch, tmp_path):
    offer(monkeypatch, tmp_path)
    drawn = threading.Event()
    monkeypatch.setattr(settings_apps, "_again", lambda owner, *keys: None)
    monkeypatch.setattr(settings._AppHelper if hasattr(settings, "_AppHelper") else settings.AppHelper, "callAfter", lambda *a: drawn.set())
    settings_apps.get(None, "tally")
    assert drawn.wait(15) and mint_apps.is_on("tally") and not mint_apps.working
    drawn.clear()
    offer(monkeypatch, tmp_path, said(version="1.1.0"), sha256="b" * 64)
    settings_apps.get(None, "tally")
    assert drawn.wait(15) and mint_apps.errors["tally"] and not mint_apps.working and mint_apps.get("tally").version == "1.0.0"


def test_no_app_comes_with_keys_that_something_else_has():
    from mint.core import hotkeys
    taken = {hotkeys.parse(layout.short): layout.title for layout in windows.LAYOUTS if layout.short}
    taken.update({hotkeys.parse(keys): name for name, keys in prefs.DEFAULTS["shortcuts"].items() if keys})
    for file in sorted((ROOT / "mint-apps").glob("*/app.json")):
        about = json.loads(file.read_text())
        for row in (row for part in about.get("settings", []) for row in part["rows"] if row["type"] == "shortcut" and row.get("default")):
            keys = hotkeys.parse(row["default"])
            assert keys and keys not in taken, f"{about['name']}: {row['title']} has the keys of {taken.get(keys)}"
            taken[keys] = about["name"]


def test_nothing_of_the_apps_is_in_the_repository():
    done = subprocess.run(["git", "ls-files", "installed-apps", "mint-apps"], capture_output=True, text=True, cwd=ROOT)
    assert not [f for f in done.stdout.split() if f.startswith("installed-apps") or f.endswith((".zip", ".o", ".dylib"))]
    assert os.path.isdir(ROOT / "mint-apps" / "kit")


def test_the_page_of_an_app_follows_what_its_button_changed(monkeypatch):
    """"Allow the camera" was pressed: the page must not go on asking for it."""
    said = [{"status": "Press Allow"}, {"status": "Press Allow"}, {"status": "Knows Alex"}, {"status": "Knows Alex"}]
    asked, drawn = [], []
    owner = SimpleNamespace(window=object(), page_key="app:face")

    def request(command, timeout=2.0, **args):
        asked.append((command, args))
        if command == "mint_app":
            return {"ok": True}
        if len(said) == 1:
            owner.page_key = "general"                      # the page was left: nothing to follow any more
        return {"ok": True, "apps": {"face": said.pop(0)}}
    monkeypatch.setattr(lite_client, "request", request)
    monkeypatch.setattr(settings.AppHelper, "callAfter", lambda work, *args: drawn.append((work, args)))
    settings_apps._follow(owner, "app:face", "face", {"status": "Press Allow"}, pause=0.0)
    assert drawn == [(settings_apps._again, (owner, "app:face"))]                    # once: when it says something else
    assert said == [] and "face" not in settings_apps._followed

    said[:] = [{"status": "Knows Alex"}] * 3                # a shortcut is being recorded: drawn as soon as that is over
    owner.page_key, drawn[:] = "app:face", []
    recording = [object(), object(), None, None]
    monkeypatch.setattr(settings, "_recorder", type("Recorder", (), {"__getitem__": lambda self, n: recording.pop(0)})())
    left = []                                               # how many answers were still to come when it was drawn
    monkeypatch.setattr(settings.AppHelper, "callAfter", lambda work, *args: left.append(len(said)))
    settings_apps._follow(owner, "app:face", "face", {"status": "Press Allow"}, pause=0.0)
    assert left == [0] and said == []
    monkeypatch.setattr(settings.AppHelper, "callAfter", lambda work, *args: drawn.append((work, args)))
    monkeypatch.setattr(settings, "_recorder", [None])

    monkeypatch.setattr(lite_client, "request", lambda *a, **k: {"ok": False, "error": "gone"})
    drawn.clear()
    settings_apps._followed.pop("face", None)
    owner.page_key = "app:face"
    settings_apps._follow(owner, "app:face", "face", {"status": "x"}, pause=0.01, most=0.05)
    assert drawn == []                                      # no answer is no news


def test_a_button_of_an_app_starts_following(fresh_prefs, monkeypatch, agy):  # noqa: F811
    pressed, followed = [], threading.Event()
    monkeypatch.setattr(lite_client, "request", lambda command, *a, **k: pressed.append((command, k)) or {"ok": True})
    monkeypatch.setattr(settings_apps, "_follow", lambda owner, key, ident, said: (pressed.append((key, ident, said)), followed.set()))
    monkeypatch.setattr(mint_apps, "is_on", lambda ident: True)
    win = _window()
    buttons = []
    monkeypatch.setattr(win, "_row_buttons", lambda page, title, rows, hint="": buttons.extend(rows), raising=False)
    row = SimpleNamespace(kind="button", key="camera", title="Camera", label="Allow", command="camera", hint="")
    settings_apps._option(win, None, SimpleNamespace(id="face", name="Mint Face ID"), row, {"now": {"status": "Press Allow"}})
    buttons[0][2]()
    assert followed.wait(5)
    assert pressed == [("mint_app", {"id": "face", "do": "camera"}), ("app:face", "face", {"status": "Press Allow"})]


def test_a_volume_past_the_macs_own_names_the_boost(monkeypatch):
    from types import SimpleNamespace
    from mint.tools import fastinput
    ran = []
    monkeypatch.setattr(fastinput.subprocess, "run", lambda args, **_: ran.append(args) or SimpleNamespace(stdout="", returncode=0))
    assert "boost 200" in fastinput.set_volume(200) and ran[-1][-1].endswith("volume 100")
    assert fastinput.set_volume(100) == "Volume set to 100" and fastinput.set_volume(0) == "Volume set to 0"
