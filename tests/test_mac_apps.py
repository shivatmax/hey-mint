# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint apps as Mac apps: which offer an icon, making and removing it in Applications (here a folder of the test's), what its
picture is, what a click opens, and the switches in Settings. The program in the icon is a script here; the real one
(launcher/opener) is compiled once and asks a stand-in for Mint Lite."""
import json
import os
import plistlib
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from mint.app import lite_apps
from mint.core import own_apps, parts, prefs
from mint.tools import file_ops, mac_apps, mint_apps
from mint.ui import mac_icons, settings, settings_apps
from test_mint_apps import ROOT, _all, _words, heard, lite, own, place, said, tool  # noqa: F401
from test_settings_redesign import _built, _window, agy, fresh_prefs  # noqa: F401

LISTENS = "#!/bin/sh\nexec cat > \"$(dirname \"$0\")/heard\"\n"


def _here(win):
    """Settings ▸ Mint apps ▸ On your Mac."""
    settings_apps.find.shown(win).view = "here"
    return _built(win, "mint_apps")


@pytest.fixture(autouse=True)
def opener(monkeypatch, tmp_path):
    path = tmp_path / "MintOpener"
    path.write_text("#!/bin/sh\n")
    monkeypatch.setattr(mac_apps, "program", lambda: path)
    monkeypatch.setattr(mac_apps, "errors", {})
    monkeypatch.setattr(mac_apps, "_over", {}, raising=False)
    return path


@pytest.fixture
def signs(monkeypatch):
    """macOS signs it (that is tried once for real, below)."""
    real, seen = subprocess.run, []

    def run(args, *rest, **more):
        if args[0] == "codesign":
            seen.append(args)
            return subprocess.CompletedProcess(args, 0, "", "")
        return real(args, *rest, **more)
    monkeypatch.setattr(mac_apps.subprocess, "run", run)
    return seen


# --- which ones, and what they say -------------------------------------------------------------------------------------------------

def test_every_app_of_the_repository_has_one_and_the_clipboard_does_not():
    for path in (ROOT / "mint-apps").glob("*/app.json"):
        app = mint_apps.parse(json.loads(path.read_text(encoding="utf-8")))
        assert app.mac_app in {*dict(app.commands), "settings"}, app.id
    assert {key for key, app in own_apps.APPS.items() if not app.mac_app} == {"clipboard"}


@pytest.mark.parametrize("value,means", [("open", "open"), ("settings", "settings"), (False, ""), (None, None), (True, None), ("", None),
                                         ("nothing", None), (["open"], None), ("count", None)])
def test_what_an_app_may_say(value, means):
    data = said(mac_app=value)
    data["commands"].append({"key": "count", "title": "Count to", "takes": "a number"})
    if means is None:
        with pytest.raises(ValueError, match="mac_app"):
            mint_apps.parse(data)
    else:
        assert mint_apps.parse(data).mac_app == means
    assert mint_apps.parse(said()).mac_app is None                       # (it says nothing: the list may)


def test_a_maker_has_to_decide(tool, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(tool, "ROOT", tmp_path)
    monkeypatch.setattr(tool, "APPS", tmp_path)
    folder = tmp_path / "tally"
    (folder / "Sources").mkdir(parents=True)
    (folder / "Sources" / "main.swift").write_text("// SPDX-License-Identifier: GPL-3.0-or-later\n")
    for data, wrong in ((said(kind="mac"), True), (said(kind="mac", mac_app=False), False), (said(kind="mac", mac_app="open"), False)):
        (folder / "app.json").write_text(json.dumps(data))
        assert any("mac_app" in line for line in tool.problems("tally")) is wrong


def test_the_list_says_it_for_an_app_that_was_installed_before(tool, monkeypatch, tmp_path):  # noqa: F811
    app = place()
    assert not mint_apps.mac_app(app) and "tally" not in mac_apps.offered()
    monkeypatch.setattr(mint_apps, "catalogue", lambda: {"tally": mint_apps.parse(said(mac_app="open"))})
    assert mint_apps.mac_app(app) == "open" and mac_apps.offered()["tally"] == "Mint Tally"
    newer = said(mac_app="show")
    newer["commands"].append({"key": "show", "title": "Show"})
    monkeypatch.setattr(mint_apps, "catalogue", lambda: {"tally": mint_apps.parse(newer)})
    assert mint_apps.mac_app(app) == "settings"                          # a command the one on this Mac hasn't got
    # the list may say it anew for a version that is out (its zip keeps the old words), not for one that isn't here yet
    app = place(said(mac_app="open"))
    for listed, means in ((said(mac_app="settings"), "settings"), (said(mac_app=False), ""), (said(), "open"),
                          (said(mac_app="settings", version="2.0.0"), "open")):
        monkeypatch.setattr(mint_apps, "catalogue", lambda listed=listed: {"tally": mint_apps.parse(listed)})
        assert mint_apps.mac_app(app) == means, listed
    monkeypatch.setattr(mint_apps, "catalogue", lambda: {"tally": mint_apps.parse(said(mac_app=False))})
    prefs.set("mint_apps", {"tally": {"on": True, "trying": True}})      # its maker's own build, with the number that is published
    assert mint_apps.mac_app(app) == "open"
    prefs.set("mint_apps", {})
    # and publishing puts it into the list without a new version
    monkeypatch.setattr(tool, "every", lambda: ["tally"])
    monkeypatch.setattr(tool, "manifest", lambda _ident: said(kind="mac", mac_app="open"))
    monkeypatch.setattr(tool, "DIST", tmp_path / "dist")
    monkeypatch.setattr(tool, "shelf", lambda: {"featured": [], "added": {}})
    before = {**said(), "file": "tally-1.0.0.zip", "size": 9, "sha256": "a" * 64}
    row = json.loads(tool.publish({"apps": [before]}).read_text())["apps"][0]
    assert (row["mac_app"], row["kind"], row["sha256"]) == ("open", "mac", "a" * 64)
    # but not one whose command came after that version (its row would be no app that Mint can read)
    monkeypatch.setattr(tool, "manifest", lambda _ident: {**newer, "kind": "mac"})
    row = json.loads(tool.publish({"apps": [before]}).read_text())["apps"][0]
    assert "mac_app" not in row and row["kind"] == "mac"
    row = json.loads(tool.publish({"apps": [{**before, "mac_app": "open"}]}).read_text())["apps"][0]
    assert row["mac_app"] == "open"


# --- on the disk ----------------------------------------------------------------------------------------------------------------------

def test_one_is_made_found_and_removed(signs):
    place()
    assert mac_apps.where("tally", "Mint Tally") is None
    icon = mac_apps.add("tally", "Mint Tally", b"icns....")
    assert icon.name == "Mint Tally.app" and mac_apps.where("tally", "Mint Tally") == icon and signs
    info = plistlib.loads((icon / "Contents" / "Info.plist").read_bytes())
    assert info["MintApp"] == "tally" and info["LSUIElement"] is True and info["CFBundleName"] == "Mint Tally"
    assert os.access(icon / "Contents" / "MacOS" / info["CFBundleExecutable"], os.X_OK)
    assert mac_apps.add("tally", "Mint Tally", b"") == icon                # again: the same one
    assert os.listdir(icon.parent) == ["Mint Tally.app"]                   # nothing is left beside it
    mac_apps.remove("tally", "Mint Tally")
    assert os.listdir(icon.parent) == [] and mac_apps.where("tally", "Mint Tally") is None
    mac_apps.remove("tally", "Mint Tally")                                 # (it was gone already)


def test_somebody_elses_app_is_never_replaced_or_removed(signs):
    place()
    other = mac_apps.folders()[0] / "Mint Tally.app"
    (other / "Contents").mkdir(parents=True)
    (other / "Contents" / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "com.example.tally", "MintApp": "tally"}))
    with pytest.raises(mac_apps.Refused, match="another Mint Tally"):
        mac_apps.add("tally", "Mint Tally", b"")
    assert "another" in mac_apps.errors["tally"]
    mac_apps.remove("tally", "Mint Tally")
    assert other.is_dir() and mac_apps.where("tally", "Mint Tally") is None


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write everywhere")
def test_a_folder_that_macos_keeps_closed(signs):
    place()
    icon = mac_apps.add("tally", "Mint Tally", b"")
    os.chmod(icon.parent, 0o555)
    try:
        with pytest.raises(mac_apps.Refused, match="Trash"):
            mac_apps.remove("tally", "Mint Tally")
        assert mac_apps.where("tally", "Mint Tally") == icon and "Trash" in mac_apps.errors["tally"]
        with pytest.raises(mac_apps.Refused, match="didn't let Mint"):
            mac_apps.add("files", "Mint Files", b"")
        mac_apps.forget("tally", "Mint Tally")                             # (the app is going: no error, and nothing to tell)
        assert "tally" not in mac_apps.errors
    finally:
        os.chmod(icon.parent, 0o755)


def test_a_signature_that_fails_leaves_nothing(monkeypatch):
    place()
    monkeypatch.setattr(mac_apps.subprocess, "run", lambda args, **_k: subprocess.CompletedProcess(args, 1, "", "no"))
    with pytest.raises(mac_apps.Refused, match="Try again"):
        mac_apps.add("tally", "Mint Tally", b"")
    assert os.listdir(mac_apps.folders()[0]) == []


def test_names_that_are_no_file_names():
    assert mac_apps._file("Mint A/B: C") == "Mint A B  C.app" and mac_apps._file("../..") == "Mint app.app"


def test_without_the_program_there_is_nothing_to_offer(monkeypatch, agy):  # noqa: F811
    place()
    monkeypatch.setattr(mac_apps, "program", lambda: None)
    with pytest.raises(mac_apps.Refused, match="Update"):
        mac_apps.add("tally", "Mint Tally", b"")
    assert "Show as a Mac app" not in _words(_built(_window(), "meetings"))


def test_it_goes_with_its_mint_app(signs, monkeypatch):
    place(said(mac_app="open"))
    prefs.set("mint_apps", {"tally": {"on": True}})
    icon = mac_apps.add("tally", "Mint Tally", b"")
    mint_apps.remove("tally")
    assert not icon.exists()
    place(said(mac_app="open"))                                               # a damaged one: the list still knows its name
    icon = mac_apps.add("tally", "Mint Tally Two", b"")
    monkeypatch.setattr(mint_apps, "catalogue", lambda: {"tally": mint_apps.parse(said(name="Mint Tally Two"))})
    next((mint_apps.folder() / "tally").glob("*.app/Contents/Resources/app.json")).write_text("{")
    assert mint_apps.get("tally") is None
    mint_apps.remove("tally")
    assert not icon.exists()
    parts.add("switches")
    icon = mac_apps.add("switches", "Mint Switches", b"")
    assert parts.remove("switches") and not icon.exists()
    icon = mac_apps.add("meetings", "Mint Meetings", b"")
    assert parts.remove("meetings") and not icon.exists() and "meetings" not in mac_apps.offered()


def test_none_is_made_for_an_app_that_is_going_or_gone(signs, monkeypatch):
    """"Add all" was at work while somebody removed one: its icon would open nothing, and no page would show it."""
    place()
    monkeypatch.setattr(mint_apps, "_going", {"tally"})
    with pytest.raises(mac_apps.Refused):
        mac_apps.add("tally", "Mint Tally", b"")
    monkeypatch.setattr(mint_apps, "_going", set())
    with pytest.raises(mac_apps.Refused):
        mac_apps.add("gone", "Mint Gone", b"")
    parts.remove("files")
    with pytest.raises(mac_apps.Refused):
        mac_apps.add("files", "Mint Files", b"")
    assert not list(mac_apps.folders()[0].glob("*")) and not mac_apps.errors


def test_an_app_with_a_broken_description_is_nobodys(signs):
    place()
    other = mac_apps.folders()[0] / "Mint Tally.app"
    (other / "Contents").mkdir(parents=True)
    whole = plistlib.dumps({"CFBundleIdentifier": mac_apps.BUNDLE + "tally", "MintApp": "tally"})
    for broken in (whole[:-40], b"", b"bplist00nonsense", whole.replace(b"UTF-8", b"nope"), plistlib.dumps(["tally"])):
        (other / "Contents" / "Info.plist").write_bytes(broken)
        assert mac_apps.opens(other) == "" and mac_apps.where("tally", "Mint Tally") is None
        mac_apps.remove("tally", "Mint Tally")
        with pytest.raises(mac_apps.Refused, match="another"):
            mac_apps.add("tally", "Mint Tally", b"")
    assert other.is_dir()


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write everywhere")
def test_one_that_was_moved_counts_where_mint_may_remove_it(signs, monkeypatch, tmp_path):
    """macOS also knows copies on a disk image or in a backup, in the Trash, and half made ones."""
    place()
    icon = mac_apps.add("tally", "Mint Tally", b"")
    known = []
    monkeypatch.setattr(mac_apps, "_known", lambda _ident: known[0])
    for folder in ("image", ".Trash", ".Trashes/501", ".mint-abc", "Tools"):
        known[:] = [tmp_path / folder / "My Tally.app"]
        shutil.copytree(icon, known[0])
    known[:] = [tmp_path / "image" / "My Tally.app"]
    os.chmod(tmp_path / "image", 0o555)
    try:
        mac_apps.remove("tally", "Mint Tally")
        assert not icon.exists() and mac_apps.where("tally", "Mint Tally") is None and not mac_apps.errors
        for folder in (".Trash", ".Trashes/501", ".mint-abc"):
            known[:] = [tmp_path / folder / "My Tally.app"]
            assert mac_apps.where("tally", "Mint Tally") is None
        known[:] = [tmp_path / "Tools" / "My Tally.app"]                 # moved and renamed by its owner: still theirs to switch off
        assert mac_apps.where("tally", "Mint Tally") == known[0]
        mac_apps.remove("tally", "Mint Tally")
        assert not known[0].exists()
    finally:
        os.chmod(tmp_path / "image", 0o755)


# --- the picture ------------------------------------------------------------------------------------------------------------------------

def test_the_picture_is_whole_and_from_any_thread():
    place(said(mac_app="open"))
    made = {}
    worker = threading.Thread(target=lambda: made.update({ident: mac_icons.icns(ident) for ident in ("tally", "meetings")}))
    worker.start()
    worker.join(20)
    import AppKit
    for raw in made.values():
        assert raw[:4] == b"icns" and int.from_bytes(raw[4:8], "big") == len(raw) < 1_000_000
        sizes = {int(rep.pixelsWide()) for rep in AppKit.NSImage.alloc().initWithData_(AppKit.NSData.dataWithBytes_length_(raw, len(raw))).representations()}
        assert {32, 128, 256, 512} <= sizes
    assert set(made) == {"tally", "meetings"} and made["tally"] != made["meetings"]


def test_a_scene_is_drawn_as_it_is_under_the_pointer_also_with_reduce_motion(monkeypatch):
    from mint.ui import kinetics
    monkeypatch.setattr(kinetics, "reduce_motion", lambda: False)
    moving = mac_icons.icns("switches")
    monkeypatch.setattr(kinetics, "reduce_motion", lambda: True)
    assert mac_icons.icns("switches") == moving


# --- what a click opens --------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def pages(monkeypatch):
    seen = []
    monkeypatch.setattr(file_ops, "open_settings", seen.append)
    return seen


def test_a_click_gives_the_command_or_shows_the_page(monkeypatch, lite, pages):  # noqa: F811
    app = place(said(mac_app="open"), LISTENS)
    prefs.set("mint_apps", {"tally": {"on": True}})
    service, loop = lite()
    assert service.open("tally") == ""
    assert loop.until(lambda: {"type": "do", "command": "open", "keys": ""} in heard(app)) and pages == []
    mint_apps.turn("tally", False)
    service.sync()
    assert service.open("tally") == "" and pages == ["app:tally"]            # off: its page has the switch
    assert service.open("gone") == "" and pages[-1] == "app:gone"


def test_one_that_keeps_stopping_shows_its_page(lite, pages):  # noqa: F811
    """Its page says so and has "Start again"; a command to a program that ends at once would open nothing."""
    app = place(said(mac_app="open"), LISTENS)
    prefs.set("mint_apps", {"tally": {"on": True}})
    service, loop = lite()
    service._end("tally")
    service.given_up.add("tally")
    service.crashes["tally"], service.broke["tally"] = [time.monotonic()], app.version
    assert _asked(service, loop, "tally")["ok"] and pages == ["app:tally"] and "tally" not in service.running


def test_one_without_a_window_shows_its_page(lite, pages):  # noqa: F811
    place(said(mac_app="settings"), LISTENS)
    prefs.set("mint_apps", {"tally": {"on": True}})
    service, _loop = lite()
    assert service.open("tally") == "" and pages == ["app:tally"]


def test_mints_own(monkeypatch, lite, pages):  # noqa: F811
    from mint.ui import meeting_notes_window
    opened = []
    monkeypatch.setattr(meeting_notes_window, "open_notes", lambda: opened.append("notes"))
    monkeypatch.setattr(file_ops, "hotkey_all", lambda: opened.append("files"))
    service, _loop = lite()
    for key in ("meetings", "files", "speech", "windows"):
        assert service.open(key) == ""
    assert opened == ["notes", "files"] and pages == ["speech", "windows"]
    prefs.set("meetings_on", False)
    assert service.open("meetings") == "" and pages[-1] == "meetings" and opened == ["notes", "files"]


def _asked(service, loop, ident: str, seconds: float = 8.0) -> dict:
    got = {}
    worker = threading.Thread(target=lambda: got.update(service.handlers()["open_app"]({"id": ident})), daemon=True)
    worker.start()
    loop.until(lambda: not worker.is_alive(), seconds)
    return got


def test_mint_that_is_just_starting_opens_it_once(monkeypatch, lite, pages):  # noqa: F811
    app = place(said(mac_app="open"), LISTENS)
    prefs.set("mint_apps", {"tally": {"on": True}})
    service, loop = lite()
    now = service.running.pop("tally")                                       # its program isn't there yet
    timer = threading.Timer(0.6, lambda: service.running.update(tally=now))
    timer.start()
    assert _asked(service, loop, "tally") == {"ok": True, "error": ""} and pages == []
    assert loop.until(lambda: any(line.get("type") == "do" for line in heard(app)))
    assert [line for line in heard(app) if line["type"] == "do"] == [{"type": "do", "command": "open", "keys": ""}]


def test_one_that_never_starts_shows_its_page(monkeypatch, lite, pages):  # noqa: F811
    monkeypatch.setattr(lite_apps, "OPEN_WAIT", 0.3)
    place(said(mac_app="open"), LISTENS)
    prefs.set("mint_apps", {"tally": {"on": True}})
    service, loop = lite()
    now = service.running.pop("tally")
    assert _asked(service, loop, "tally") == {"ok": True}
    loop.until(lambda: pages)
    service.running["tally"] = now
    assert pages == ["app:tally"]


def test_a_mint_that_is_too_busy_does_not_open_it_later(monkeypatch, lite, pages):  # noqa: F811
    monkeypatch.setattr(lite_apps, "OPEN_WAIT", 0.2)
    app = place(said(mac_app="open"), LISTENS)
    prefs.set("mint_apps", {"tally": {"on": True}})
    service, loop = lite()
    assert service.handlers()["open_app"]({"id": "tally"})["ok"] is False    # (nobody runs the main thread's jobs)
    loop.until(lambda: False, 0.3)
    assert not any(line.get("type") == "do" for line in heard(app)) and pages == []


def test_an_error_on_the_way_is_no_success(monkeypatch, lite):  # noqa: F811
    monkeypatch.setattr(file_ops, "open_settings", lambda _page: 1 / 0)
    service, loop = lite()
    service._main = lambda job: loop.main(lambda: service._safely(job))      # (as AppHelper runs them)
    assert _asked(service, loop, "speech")["ok"] is False


# --- Settings ------------------------------------------------------------------------------------------------------------------------------

def _switch(page, title: str):
    import AppKit
    return next((v for v in _all(page.doc, AppKit.NSSwitch) if str(v.accessibilityLabel()) == title), None)


def _buttons(page) -> list:
    import AppKit
    return [str(b.title()) for b in _all(page.doc, AppKit.NSButton)]


def _until(check, seconds: float = 20.0) -> bool:
    end = time.monotonic() + seconds
    while not check() and time.monotonic() < end:
        time.sleep(0.02)
    return check()


@pytest.mark.parametrize("key,ident,name", [("app:tally", "tally", "Mint Tally"), ("meetings", "meetings", "Mint Meetings")])
def test_the_switch_on_its_page(monkeypatch, signs, agy, key, ident, name):  # noqa: F811
    monkeypatch.setattr(settings_apps, "_look", lambda owner: None)
    monkeypatch.setattr(settings_apps, "app_facts", lambda _key: {})
    monkeypatch.setattr(settings_apps._sw.AppHelper, "callAfter", lambda *_a: None)
    place(said(mac_app="open"))
    win = _window()
    page = _built(win, key)
    assert not _switch(page, "Show as a Mac app").state() and "Show in Finder" not in _buttons(page)
    _switch(page, "Show as a Mac app").performClick_(None)
    assert _until(lambda: mac_apps.where(ident, name) is not None)
    page = _built(win, key)
    assert _switch(page, "Show as a Mac app").state() and "Show in Finder" in _buttons(page) and f"{name} is in Applications" in _words(page)
    _switch(page, "Show as a Mac app").performClick_(None)
    assert _until(lambda: mac_apps.where(ident, name) is None)
    mac_apps.errors[ident] = "There is another one"
    assert "There is another one." in _words(_built(win, key))


def test_no_switch_for_the_clipboard_or_an_app_that_did_not_ask_for_one(monkeypatch, agy):  # noqa: F811
    monkeypatch.setattr(settings_apps, "app_facts", lambda _key: {})
    monkeypatch.setattr(settings_apps, "_look", lambda owner: None)
    place()
    for key in ("clipboard", "app:tally"):
        assert _switch(_built(_window(), key), "Show as a Mac app") is None


def test_all_at_once(monkeypatch, signs, agy):  # noqa: F811
    monkeypatch.setattr(settings_apps, "_look", lambda owner: None)
    monkeypatch.setattr(settings_apps._sw.AppHelper, "callAfter", lambda *_a: None)
    place(said(mac_app="open"))
    win = _window()

    def button(words: str):
        import AppKit
        found = [b for b in _all(_here(win).doc, AppKit.NSButton) if str(b.accessibilityLabel()) == f"{words}: Show as Mac apps"]
        return found[0] if found else None
    names = mac_apps.offered()
    assert set(names) == {"speech", "files", "meetings", "tally"} and button("Take all away") is None
    button("Add all").performClick_(None)
    assert _until(lambda: all(mac_apps.where(*row) for row in names.items()))
    assert button("Add all") is None and "4 of 4 have one" in _words(_here(win))
    button("Take all away").performClick_(None)
    assert _until(lambda: not any(mac_apps.where(*row) for row in names.items()))


def test_one_that_fails_does_not_stop_the_others(monkeypatch, signs):
    again, real = [], mac_icons.icns
    monkeypatch.setattr(settings_apps._sw.AppHelper, "callAfter", lambda *args: again.append(args) if args[1] is None else None)
    monkeypatch.setattr(mac_icons, "icns", lambda ident: real(ident) if ident != "speech" else None.tint)
    settings_apps._icons(None, {"speech": True, "files": True}, "mint_apps")
    assert _until(lambda: again) and mac_apps.where("files", own_apps.APPS["files"].name) is not None
    assert "speech" in mac_apps.errors and "files" not in mac_apps.errors


def test_an_icon_can_go_when_its_app_no_longer_offers_one(monkeypatch, signs, agy):  # noqa: F811
    monkeypatch.setattr(settings_apps, "_look", lambda owner: None)
    monkeypatch.setattr(settings_apps, "app_facts", lambda _key: {})
    monkeypatch.setattr(settings_apps._sw.AppHelper, "callAfter", lambda *_a: None)
    place(said(mac_app="open"))
    icon = mac_apps.add("tally", "Mint Tally", b"")
    place(said(mac_app=False))
    win = _window()
    assert "tally" not in mac_apps.offered() and "1 of 4 have one" in _words(_here(win))
    _switch(_built(win, "app:tally"), "Show as a Mac app").performClick_(None)
    assert _until(lambda: not icon.exists())
    assert _switch(_built(win, "app:tally"), "Show as a Mac app") is None


def test_the_list_may_say_more_than_this_mint_knows():
    row = {**said(mac_app="page:x", mint="99.0.0"), "file": "tally-1.0.0.zip", "size": 9, "sha256": "a" * 64}
    listed = mint_apps._parse_index(json.dumps({"apps": [row]}).encode())
    assert set(listed) == {"tally"} and listed["tally"].mac_app is None      # (not "it has none": what an installed one offers stays)
    assert mint_apps._parse_index(json.dumps({"apps": [{**row, "mint": "0.0"}]}).encode()) == {}


def test_the_last_choice_counts(monkeypatch, signs):
    """On, and off again while the icon is still being drawn."""
    again, real, drawing, go_on = [], mac_icons.icns, threading.Event(), threading.Event()
    monkeypatch.setattr(settings_apps._sw.AppHelper, "callAfter", lambda *args: again.append(args) if args[1] is None else None)

    def slow(ident):
        drawing.set()
        go_on.wait(10)
        return real(ident)
    monkeypatch.setattr(mac_icons, "icns", slow)
    name = own_apps.APPS["files"].name
    settings_apps._icons(None, {"files": True}, "files")
    assert drawing.wait(10)
    settings_apps._icons(None, {"files": False}, "files")
    time.sleep(0.2)
    go_on.set()
    assert _until(lambda: len(again) == 2) and mac_apps.where("files", name) is None
    settings_apps._icons(None, {"files": False}, "files")
    settings_apps._icons(None, {"files": True}, "files")
    assert _until(lambda: len(again) == 4) and mac_apps.where("files", name) is not None


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write everywhere")
def test_what_did_not_work_is_said_as_long_as_it_is_true(monkeypatch, signs, agy):  # noqa: F811
    monkeypatch.setattr(settings_apps, "_look", lambda owner: None)
    monkeypatch.setattr(settings_apps, "app_facts", lambda _key: {})
    monkeypatch.setattr(settings_apps._sw.AppHelper, "callAfter", lambda *_a: None)
    place(said(mac_app="open"))
    win, home = _window(), mac_apps.folders()[0]
    (home / "Mint Tally.app").mkdir(parents=True)
    with pytest.raises(mac_apps.Refused):
        mac_apps.add("tally", "Mint Tally", b"")
    assert "Mint Tally: There is another Mint Tally in Applications." in _words(_here(win))
    (home / "Mint Tally.app").rmdir()                                    # the other one is gone: nothing to tell any more
    assert "There is another" not in _words(_here(win))
    icon = mac_apps.add("tally", "Mint Tally", b"")
    assert "There is another" not in _words(_here(win))
    os.chmod(home, 0o555)
    try:
        with pytest.raises(mac_apps.Refused):
            mac_apps.remove("tally", "Mint Tally")
        for key in ("mint_apps", "app:tally"):
            assert "Drag it to the Trash" in _words(_built(win, key))
    finally:
        os.chmod(home, 0o755)
    shutil.rmtree(icon)                                                  # they did
    monkeypatch.setattr(mac_icons, "icns", lambda _ident: None.tint)
    settings_apps._icons(None, {"tally": True}, "mint_apps")             # and what goes wrong next is told
    assert _until(lambda: "draw" in mac_apps.errors.get("tally", ""))
    for key in ("mint_apps", "app:tally"):
        words = _words(_built(win, key))
        assert "Drag it to the Trash" not in words and "Mint couldn't draw its icon" in words


def test_a_page_drawn_while_a_removal_fails(monkeypatch, signs):
    """The error is asked for the moment it is there: who removes still hears the reason."""
    place()
    mac_apps.add("tally", "Mint Tally", b"")

    class Watched(dict):
        def __setitem__(self, key, value):
            super().__setitem__(key, value)
            assert mac_apps.trouble(key, True) == value
    monkeypatch.setattr(mac_apps, "errors", Watched())
    monkeypatch.setattr(mac_apps.os, "rename", lambda *_a: (_ for _ in ()).throw(PermissionError()))
    with pytest.raises(mac_apps.Refused, match="Trash"):
        mac_apps.remove("tally", "Mint Tally")


def test_all_away_while_all_are_being_made(monkeypatch, signs, agy):  # noqa: F811
    monkeypatch.setattr(settings_apps, "_look", lambda owner: None)
    real, drawing, go_on, asked = mac_icons.icns, threading.Event(), threading.Event(), []
    monkeypatch.setattr(settings_apps._sw.AppHelper, "callAfter", lambda *args: asked.append(args))
    win = _window()

    def slow(ident):
        if mac_apps.where("speech", "Mint Dictation") is not None:
            drawing.set()
            go_on.wait(10)
        return real(ident)
    monkeypatch.setattr(mac_icons, "icns", slow)

    def press(words: str) -> None:
        import AppKit
        next(b for b in _all(_here(win).doc, AppKit.NSButton)
             if str(b.accessibilityLabel()) == f"{words}: Show as Mac apps").performClick_(None)
    press("Add all")
    assert drawing.wait(20)                                              # one is there, the others are on their way
    press("Take all away")
    go_on.set()
    assert _until(lambda: len([a for a in asked if a[0] is settings_apps._again and a[1] is win]) >= 2)
    assert not any(mac_apps.where(*row) for row in mac_apps.offered().items())


def test_settings_finds_it():
    assert any(row[:2] == ("mint_apps", "mac_apps") for row in settings.SEARCH)


def test_mints_lists_of_apps_leave_the_icons_out(monkeypatch, signs, tmp_path):
    """"Never offer to quit these", the apps Mint learns: an icon is not one of them."""
    from mint.tools import connectors
    assert mac_apps.BUNDLE == connectors.MINT_ICONS
    place()
    mac_apps.add("tally", "Mint Tally", b"")
    other = mac_apps.folders()[0] / "Tally.app" / "Contents"
    other.mkdir(parents=True)
    (other / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "com.example.tally", "CFBundleName": "Tally"}))
    monkeypatch.setattr(connectors, "APP_DIRS", mac_apps.folders())
    monkeypatch.setattr(connectors, "_apps", {"at": 0.0, "by_id": {}, "scriptable": None})
    assert set(connectors.installed_apps(fresh=True)) == {"com.example.tally"}


# --- the real program ------------------------------------------------------------------------------------------------------------------------

@pytest.mark.skipif(sys.platform != "darwin", reason="macOS")
def test_the_real_one_is_signed_and_asks_mint_lite(monkeypatch, tmp_path, opener):
    built = tmp_path / "built" / "MintOpener"
    built.parent.mkdir()
    subprocess.run(["xcrun", "swiftc", str(ROOT / "launcher" / "opener" / "main.swift"), "-o", str(built)], check=True, timeout=300)
    monkeypatch.setattr(mac_apps, "program", lambda: built)
    icon = mac_apps.add("meetings", "Mint Meetings", mac_icons.icns("meetings"))
    subprocess.run(["codesign", "--verify", "--strict", str(icon)], check=True, timeout=60)
    import tempfile
    with tempfile.TemporaryDirectory(dir="/private/tmp") as home:           # (a socket's path is short)
        root = Path(home) / "Library" / "Application Support" / "Hey Mint"
        root.mkdir(parents=True)
        (root / "lite.pid").write_text(json.dumps({"sock": f"{home}/s"}))
        asked = []
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as door:
            door.bind(f"{home}/s")
            door.listen(1)
            door.settimeout(30)

            def answer() -> None:
                conn, _ = door.accept()
                with conn:
                    asked.append(json.loads(conn.recv(4096)))
                    conn.sendall(b'{"ok": true, "error": ""}\n')
            worker = threading.Thread(target=answer, daemon=True)
            worker.start()
            done = subprocess.run([str(icon / "Contents" / "MacOS" / "MintOpener")], env={**os.environ, "CFFIXED_USER_HOME": home}, timeout=60)
            worker.join(5)
        assert done.returncode == 0 and asked == [{"cmd": "open_app", "id": "meetings"}]
