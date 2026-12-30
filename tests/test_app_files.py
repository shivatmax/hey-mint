# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Files that are dragged to the notch and let go on a Mint app: what app.json says, the tiles, the way through Mint Lite, the kit."""
import json
import re
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import AppKit
import pytest

from mint import drops
from mint.app import lite as lite_module
from mint.app import lite_apps, lite_client
from mint.core import prefs
from mint.tools import file_ops, mint_apps
from mint.ui import settings_apps
from test_mint_apps import ROOT, heard, lite, own, place, said  # noqa: F401
from test_settings_redesign import _built, _window, agy, fresh_prefs  # noqa: F401

FILES = [{"key": "open", "title": "Tally", "types": ["video", "picture", ".mkv"], "most": 3}]
KEEPS = """#!/bin/sh
echo '{"type": "ready"}'
exec cat > "$(dirname "$0")/heard"
"""


def app_with(files, **changes):
    app = place(said(files=files, **changes), KEEPS)
    mint_apps.turn(app.id, True)
    return app


def tiles(*names) -> list:
    return drops.get("mint_apps").choices([f"/nowhere/{name}" for name in names])


# --- app.json --------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("files", [
    [{"title": "A", "types": ["any"]}], [{"key": "a", "types": ["any"]}], [{"key": "a", "title": "A"}], [{"key": "a", "title": "A", "types": []}],
    [{"key": "a", "title": "A", "types": ["movie"]}], [{"key": "a", "title": "A", "types": [".MKV"]}], [{"key": "a", "title": "A", "types": "any"}],
    [{"key": "a", "title": "A", "types": [3]}], [{"key": "a", "title": "A", "types": [["any"]]}], ["any"], "any",
    [{"key": "a", "title": "A", "types": ["any"], "most": 0}], [{"key": "a", "title": "A", "types": ["any"], "most": 501}],
    [{"key": "a", "title": "A", "types": ["any"], "most": True}], [{"key": "a", "title": "x" * 15, "types": ["any"]}],
    [{"key": "a", "title": "A", "types": ["any"]}] * 2])
def test_what_files_may_not_say(files):
    with pytest.raises(ValueError, match="files|title|types"):
        mint_apps.parse(said(files=files))


def test_a_newer_app_that_takes_something_new_still_shows():
    app = mint_apps._meant_for_later(said(files=[{"key": "a", "title": "A", "types": ["hologram"]}], mint="99.0.0"))
    assert app.name == "Mint Tally" and app.files == ()


def test_which_files_fit(tmp_path):
    app = mint_apps.parse(said(files=[
        {"key": "clip", "title": "Clip", "types": ["video", ".mkv"], "most": 2}, {"key": "unpack", "title": "Unpack", "types": ["archive"]},
        {"key": "rest", "title": "Rest", "types": ["picture", "folder"]}]))

    def key(*paths):
        one = mint_apps.takes_files(app, list(map(str, paths)))
        return one and one.key
    (tmp_path / "Trip 1.2").mkdir()
    (tmp_path / "odd.mp4").mkdir()
    (tmp_path / "Some.app").mkdir()
    (tmp_path / "plain").write_text("x")
    assert key("/a/b.MP4") == key("/a/b.mov", "/a/c.mkv") == "clip" and key("/a.mp4", "/b.mp4", "/c.mp4") is None         # one too many
    assert key("/a.zip") == "unpack" and key("/a.zip", "/b.mp4") is None                          # all of them, or no tile
    assert key("/a.heic", tmp_path / "Trip 1.2") == "rest"
    assert key(tmp_path / "Some.app") is None and key(tmp_path / "plain") is None and key("/a.pdf") is None and key() is None
    assert key(tmp_path / "odd.mp4") == "rest"                                                    # a folder is no video


def test_the_apps_of_the_repository_say_what_they_take():
    apps = {path.parent.name: mint_apps.parse(json.loads(path.read_text())) for path in (ROOT / "mint-apps").glob("*/app.json")}

    def names(*files):
        return {f"{ident} {one.key}" for ident, app in apps.items() if (one := mint_apps.takes_files(app, list(files)))}
    assert names("/a.mov") == {"studio open", "sketch open", "video convert", "compress pack"}
    assert names("/a.mkv") == {"video convert", "compress pack"}
    assert names("/a.png") == {"studio open", "sketch open", "shots markup", "compress pack"}
    assert names("/a.m4a") == {"studio open", "compress pack"}
    assert names("/a.png", "/b.mov") == {"studio open", "sketch open", "compress pack"}
    assert names("/a.7z.001") == names(*[f"/{n}.zip" for n in range(500)]) == {"compress unpack"} and names("/a.dat.001") == {"compress pack"}
    assert names("/a.7z.001", "/a.7z.002", "/a.7z.003") == names("/a.tar.gz.002") == names("/a.part.rar.001") == {"compress unpack"}
    assert names("/a.7z.0021") == names("/a.mov.002") == {"compress pack"}
    assert names("/a.zip") == {"compress unpack"} and names("/a.pdf") == {"compress pack"}
    assert names("/Applications/A.app") == {"clean uninstall", "compress pack"}
    for app in apps.values():
        for one in app.files:
            assert AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(one.symbol or app.symbol, None) is not None
            source = "\n".join(p.read_text() for p in (ROOT / "mint-apps" / app.id / "Sources").glob("*.swift"))
            assert "func open(_ files: [URL], as key: String)" in source


def test_what_the_apps_know_of_kinds_is_what_mint_says():
    """The words of app.json mean the same files as the apps' own lists."""
    def listed(path: str, after: str) -> set:
        text = (ROOT / "mint-apps" / path).read_text()
        return set(re.findall(r'"([\w-]+)"', text[text.index(after):].split("[", 1)[1].split("]", 1)[0]))
    assert listed("sketch/Sources/Found.swift", "static let pictures: Set<String> =") == set(mint_apps.FILE_KINDS["picture"])
    assert listed("sketch/Sources/Found.swift", "videos: Set<String> =") == set(mint_apps.FILE_KINDS["video"])
    video = mint_apps.parse(json.loads((ROOT / "mint-apps/video/app.json").read_text())).files[0]
    takes = {t[1:] for t in video.types if t.startswith(".")} | set(mint_apps.FILE_KINDS["video"])
    assert takes <= listed("video/Sources/Film.swift", "static let endings: Set<String> =")
    unpack = mint_apps.parse(json.loads((ROOT / "mint-apps/compress/app.json").read_text())).files[0]
    opens = {t[1:] for t in unpack.types if t.startswith(".")} | set(mint_apps.FILE_KINDS["archive"])
    assert {end.removesuffix(".001") for end in opens} <= listed("compress/Sources/Unpack.swift", "static let kinds: Set<String> =")


# --- the tiles --------------------------------------------------------------------------------------------------------------------

def test_a_tile_for_each_app_that_is_on_and_takes_all_of_them(monkeypatch):
    app_with(FILES)
    app_with([{"key": "pack", "title": "Pack", "types": ["any"], "symbol": "shippingbox"}], id="aaa", name="Mint Aaa", run="Aaa", tint="#000001")
    app_with(FILES, id="off", name="Mint Off", run="Off")
    mint_apps.turn("off", False)
    app_with(FILES, id="newer", name="Mint Newer", run="Newer", mint="99.0.0")
    app_with(None, id="none", name="Mint None", run="None1")
    got = tiles("a.png", "b.mkv")
    assert [(c.key, c.label, c.symbol, c.tint, c.app) for c in got] == [
        ("tally open", "Tally", "number", "#e8833a", True), ("aaa pack", "Pack", "shippingbox", "#000001", True)]          # the one for this kind first
    assert [c.key for c in tiles("a.pdf")] == ["aaa pack"] and tiles() == []
    rows = drops.switches()
    assert [r for r in rows if r[0].startswith("app:")] == [
        ("app:aaa", "Aaa", "Open files in Mint Aaa."), ("app:newer", "Newer", "Open files in Mint Newer."),
        ("app:off", "Off", "Open files in Mint Off."), ("app:tally", "Tally", "Open files in Mint Tally.")]
    assert "mint_apps" not in [r[0] for r in rows]
    drops.turn("app:tally", False)
    assert [c.key for c in tiles("a.png")] == ["aaa pack"]
    drops.turn("app:tally", True)
    assert len(tiles("a.png")) == 2


def test_a_hundred_apps_leave_room_for_the_rest(monkeypatch, tmp_path):
    for n in range(20):
        app_with(FILES, id=f"app{chr(97 + n)}", name=f"Mint {chr(97 + n)}", run="Tally")
    monkeypatch.setattr(file_ops, "enabled", lambda: True)
    monkeypatch.setattr(drops.get("airdrop"), "choices", lambda paths: [drops.Choice("send", "AirDrop", "star")])
    picture = tmp_path / "a.png"
    picture.write_bytes(b"x")
    got = drops.offers([str(picture)])
    ids = [drop.id for drop, _ in got]
    assert len(got) == drops.MOST and ids.count("mint_apps") >= 4 and ids.count("airdrop") == ids.count("copy_path") == 1 and ids.count("file_actions") >= 4
    assert got[-1][1].key == "all" and ids == sorted(ids, key=["airdrop", "copy_path", "mint_apps", "file_actions"].index)


def test_letting_go_asks_lite_and_says_when_it_did_not_work(monkeypatch):
    from mint.ui import notch
    app_with(FILES)
    asked, shown, answer = [], [], {"ok": True}
    monkeypatch.setattr(lite_client, "request", lambda command, timeout, **what: asked.append((command, timeout, what)) or answer)
    monkeypatch.setattr("PyObjCTools.AppHelper.callAfter", lambda fn, *a: fn(*a))
    monkeypatch.setattr(notch.notch, "show_error", lambda *words: shown.append(words))

    def drop():
        drops.get("mint_apps").do("tally open", ["/a b.png"], None)
        for thread in threading.enumerate():
            if thread.name == "notch-app-files":
                thread.join(5)
    drop()
    assert asked == [("mint_app_files", 12.0, {"id": "tally", "do": "open", "files": ["/a b.png"]})] and shown == []
    assert asked[0][1] > lite_apps.OPEN_WAIT                                     # (Lite waits for a program that is starting)
    answer = {"ok": False, "error": "x"}
    drop()
    assert shown == [("Mint Tally didn't open", "Your files are as they were. Try again in a moment.")]
    answer = {"ok": False, "error": lite_apps.STOPS}
    drop()
    assert shown[1][1] == "It keeps stopping. Settings ▸ Mint apps ▸ Mint Tally has Start again."


# --- through Mint Lite ---------------------------------------------------------------------------------------------------------------

def ask(service, loop, **request) -> dict:
    got = []
    threading.Thread(target=lambda: got.append(service.handlers()["mint_app_files"](request)), daemon=True).start()
    assert loop.until(lambda: got, 15)
    return got[0]


def test_lite_gives_the_files_to_the_app(lite, monkeypatch):  # noqa: F811
    app = app_with(FILES)
    service, loop = lite()
    for bad in ([], None, "x", [3], ["relative"], ["/x"] * (mint_apps.FILES_MOST + 1)):
        assert not ask(service, loop, id="tally", do="open", files=bad)["ok"]
    assert ask(service, loop, id="tally", do="other", files=["/x"]) == {"ok": False, "error": "it can't do that"}
    assert ask(service, loop, id="nope", do="open", files=["/x"]) == {"ok": False, "error": "it isn't installed"}
    assert ask(service, loop, id="tally", do="open", files=["/Fotos/Zoë “1”.png"])["ok"]
    assert loop.until(lambda: any(m["type"] == "files" for m in heard(app)))
    assert heard(app)[-1] == {"type": "files", "do": "open", "files": ["/Fotos/Zoë “1”.png"]}
    mint_apps.turn("tally", False)
    assert ask(service, loop, id="tally", do="open", files=["/x"]) == {"ok": False, "error": "it is switched off"}


def test_an_app_that_is_only_starting_gets_them_when_it_runs(lite):  # noqa: F811
    app = place(said(files=FILES), KEEPS)
    service, loop = lite()
    mint_apps.turn("tally", True)                                                # (Lite hears of it a moment later)
    got = []
    threading.Thread(target=lambda: got.append(service._files({"id": "tally", "do": "open", "files": ["/x"]})), daemon=True).start()
    assert not loop.until(lambda: got, 0.5)
    service.prefs_changed()
    assert loop.until(lambda: got) and got == [{"ok": True, "error": ""}]
    assert loop.until(lambda: heard(app) and heard(app)[-1]["type"] == "files")


def test_files_that_did_not_arrive_are_never_said_to_have(lite, monkeypatch):  # noqa: F811
    app_with(FILES, mac_app="open")
    service, loop = lite()
    service.given_up.add("tally")
    assert ask(service, loop, id="tally", do="open", files=["/x"]) == {"ok": False, "error": lite_apps.STOPS}
    service.given_up.clear()
    monkeypatch.setattr(lite_apps, "OPEN_WAIT", 0.3)
    service.running.pop("tally").process.kill()                                  # (its new start is due later)
    assert ask(service, loop, id="tally", do="open", files=["/x"]) == {"ok": False, "error": lite_apps.WAIT}
    opened, got = [], []
    monkeypatch.setattr(file_ops, "open_settings", opened.append)                # its icon in Applications: its page says why
    threading.Thread(target=lambda: got.append(service._open({"id": "tally"})), daemon=True).start()
    assert loop.until(lambda: got) and loop.until(lambda: opened) and got == [{"ok": True}] and opened == ["app:tally"]


def test_an_app_that_is_slow_to_start_is_not_ended_for_it(lite, monkeypatch):  # noqa: F811
    monkeypatch.setattr(lite_apps, "READ_WAIT", 0.2)
    app = place(said(files=[{**FILES[0], "most": 500}]), KEEPS.replace("echo", "sleep 1\necho", 1))
    mint_apps.turn("tally", True)
    service, loop = lite()
    process = service.running["tally"].process
    assert ask(service, loop, id="tally", do="open", files=LONG)["ok"]
    assert loop.until(lambda: len(heard_whole(app)) == 2) and process.poll() is None and not service.crashes


LONG = [f"/Volumes/Alex/{'Ferien in Österreich ' * 20}/{n:03}.png" for n in range(mint_apps.FILES_MOST)]


def test_many_long_names_come_whole(lite):  # noqa: F811
    """Far more than a pipe holds at once: nothing is cut, and what comes after it is still read."""
    app = app_with([{**FILES[0], "most": 500}])
    service, loop = lite()
    assert len(json.dumps(LONG)) > 4 * 65536
    assert ask(service, loop, id="tally", do="open", files=LONG)["ok"] and service.do("tally", "open") == ""
    assert loop.until(lambda: len(heard_whole(app)) == 3)
    assert heard_whole(app)[1]["files"] == LONG and heard_whole(app)[2]["type"] == "do"


def heard_whole(app) -> list:
    try:
        return heard(app)
    except ValueError:                       # (it is still writing)
        return []


def test_an_app_that_stops_reading_in_the_middle_is_ended(lite, monkeypatch):  # noqa: F811
    place(said(files=[{**FILES[0], "most": 500}]), "#!/bin/sh\necho '{\"type\": \"ready\"}'\nexec sleep 60\n")
    mint_apps.turn("tally", True)
    monkeypatch.setattr(lite_apps, "READ_WAIT", 0.3)
    service, loop = lite()
    assert loop.until(lambda: service.running["tally"].ready)
    now, began = service.running["tally"], time.monotonic()
    assert service.give("tally", "open", LONG) == "it doesn't answer" and time.monotonic() - began < 2
    assert loop.until(lambda: now.process.poll() is not None)


def test_the_socket_takes_them_too(monkeypatch):
    got = []
    server = lite_module.Server.__new__(lite_module.Server) if hasattr(lite_module, "Server") else None
    if server is None:
        pytest.fail("the socket server has another name now")
    server.handlers = {"mint_app_files": lambda request: got.append(request["files"]) or {"ok": True}}
    ours, theirs = socket.socketpair()
    worker = threading.Thread(target=server.handle, args=(theirs,), daemon=True)
    worker.start()
    with ours:
        ours.sendall((json.dumps({"cmd": "mint_app_files", "files": LONG}) + "\n").encode())
        assert json.loads(ours.recv(4096)) == {"ok": True}
    worker.join(5)
    assert got == [LONG]


# --- Settings -----------------------------------------------------------------------------------------------------------------------

def test_its_page_has_a_switch_for_the_notch(monkeypatch, agy):  # noqa: F811
    from mint.ui import settings
    monkeypatch.setattr(settings_apps, "_look", lambda owner: None)
    monkeypatch.setattr(settings_apps, "app_facts", lambda key: {"helper": True, "allowed": {}, "now": {"ready": True}})
    words = "Show it when I drag a file it can open"

    def shows() -> bool:
        settings._FACTS_CACHE.clear()
        page = _built(_window(), "app:tally")
        return words in [str(v.stringValue()) for v in _all(page.doc) if isinstance(v, AppKit.NSTextField)]
    app_with(FILES)
    prefs.set("notch_mode", True)
    assert shows()
    prefs.set("notch_drag_files", False)
    assert not shows()                                                           # (nothing is offered there at all)
    prefs.set("notch_drag_files", True)
    prefs.set("notch_mode", False)
    assert not shows()
    prefs.set("notch_mode", True)
    app_with(None)
    assert not shows()


def _all(view) -> list:
    return [view, *(v for sub in view.subviews() for v in _all(sub))]


# --- the kit ------------------------------------------------------------------------------------------------------------------------

TAKER = """
import AppKit
@MainActor final class Taker: MintApp {
    private var mint: Mint?
    func start(_ mint: Mint) { self.mint = mint }
    func open(_ files: [URL], as key: String) { mint?.status("\\(key) \\(files.count) \\(files.last?.path.count ?? 0) \\(files[0].lastPathComponent)") }
    func run(_ command: String, keys: String) { mint?.status("ran \\(command)") }
}
Mint.run { Taker() }
"""


@pytest.mark.skipif(not shutil.which("xcrun") or subprocess.run(["xcrun", "--find", "swiftc"], capture_output=True).returncode != 0,
                    reason="no Swift compiler here")
def test_an_app_made_with_the_kit_gets_the_files(tmp_path, lite):  # noqa: F811
    app = app_with([{**FILES[0], "most": 500}])
    main = tmp_path / "main.swift"
    main.write_text(TAKER)
    subprocess.run(["xcrun", "swiftc", "-Onone", "-swift-version", "5", *map(str, sorted((ROOT / "mint-apps/kit").glob("*.swift"))), str(main),
                    "-o", str(app.program)], check=True, capture_output=True, timeout=300)
    service, loop = lite()
    assert loop.until(lambda: service.running["tally"].ready, 30)
    assert ask(service, loop, id="tally", do="open", files=LONG)["ok"]
    assert loop.until(lambda: service.running["tally"].words.startswith("open"), 20)
    assert service.running["tally"].words == f"open 500 {len(LONG[-1])} 000.png"
    assert service.do("tally", "reset") == "" and loop.until(lambda: service.running["tally"].words == "ran reset")
    assert Path(app.program).is_file()
