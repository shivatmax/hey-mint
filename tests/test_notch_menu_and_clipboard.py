# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The notch's settings menu (rolls down under its button, same items as the menu it is given) and the clipboard
window's Copy (the clip goes to the top) and bigger close button; the notch's hover timings."""
import time

import AppKit

try:
    from mint.tools import clipboard as clip_tools
    from mint.ui import gfx, notch, notch_menu
except ImportError:
    from mint import clip_tools, gfx, notch, notch_menu


def _menu():
    menu = AppKit.NSMenu.alloc().init()
    menu.setAutoenablesItems_(False)

    def add(title, key="", on=None, enabled=True, hidden=False):
        item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, None, key)
        item.setEnabled_(enabled)
        item.setHidden_(hidden)
        if on is not None:
            item.setState_(AppKit.NSControlStateValueOn if on else AppKit.NSControlStateValueOff)
        menu.addItem_(item)
    menu.addItem_(AppKit.NSMenuItem.separatorItem())            # a leading separator is dropped
    add("Go to sleep")
    menu.addItem_(AppKit.NSMenuItem.separatorItem())
    menu.addItem_(AppKit.NSMenuItem.separatorItem())            # two in a row become one
    add("Microphone", on=True)
    add("Spoken replies", on=False)
    add("Secret", hidden=True)
    add("Listening", enabled=False)
    menu.addItem_(AppKit.NSMenuItem.separatorItem())
    add("Settings…", key=",")
    menu.addItem_(AppKit.NSMenuItem.separatorItem())            # a trailing one too
    return menu


def test_menu_rows_mirror_the_menu():
    rows = notch_menu.entries(_menu())
    shape = ["sep" if r.get("sep") else r["title"] for r in rows]
    assert shape == ["Go to sleep", "sep", "Microphone", "Spoken replies", "Listening", "sep", "Settings…"]
    by = {r["title"]: r for r in rows if not r.get("sep")}
    assert by["Microphone"]["on"] and not by["Spoken replies"]["on"]
    assert by["Settings…"]["key"] == "⌘,"
    assert not by["Listening"]["enabled"]
    assert notch_menu.height_of(rows) == 2 * notch_menu.PAD + 5 * notch_menu.ROW + 2 * notch_menu.SEP


def test_notch_timings(monkeypatch):
    assert notch.INNER_OPEN <= 1.0                         # the full notch opens quickly from the small row
    assert notch.AFTER_LEAVE <= 1.0                        # and folds a second after the pointer leaves
    values = {"notch_close_after": 5.0, "notch_open_after": "nonsense"}
    monkeypatch.setattr(notch.prefs, "get", lambda key: values.get(key))
    assert notch._seconds("notch_close_after", 1.0) == 5.0                   # Settings can make it longer
    assert notch._seconds("notch_open_after", 0.8) == 0.8                    # a bad value falls back
    values["notch_close_after"] = 999
    assert notch._seconds("notch_close_after", 1.0) == 30.0


def test_copy_moves_a_clip_to_the_top(monkeypatch, tmp_path):
    monkeypatch.setattr(clip_tools, "STORE", tmp_path)
    monkeypatch.setattr(clip_tools, "_store", lambda: tmp_path)
    monkeypatch.setattr(clip_tools, "_loaded", True)
    monkeypatch.setattr(clip_tools, "_pins", lambda: {})
    now = time.time()
    monkeypatch.setattr(clip_tools, "HISTORY", [{"id": "a", "kind": "text", "text": "new", "label": "new", "at": now},
                                                 {"id": "b", "kind": "text", "text": "old", "label": "old",
                                                  "at": now - 600}])
    before = clip_tools.VERSION[0]
    moved = clip_tools.to_top("b")
    assert [h["id"] for h in clip_tools.HISTORY] == ["b", "a"]
    assert moved["at"] >= now and clip_tools.VERSION[0] > before
    assert clip_tools.to_top("missing") is None


def test_close_button_sizes():
    small = gfx.close_button(None, "close:", "Close")
    big = gfx.close_button(None, "close:", "Close", size=30, rest=0.92, base=0.16)
    assert small.frame().size.width == gfx.CLOSE and big.frame().size.width == 30
    assert big.alphaValue() > small.alphaValue()           # plain to see even when the pointer isn't on the card
    assert big.layer().cornerRadius() == 15


SECRETS = ["AMf-vBykCpa3FN0nNZ0cCy50Xq8eQ0Jk1TRZ3lVb9_kP0QwX2mGkH7nC-dL4",        # an OAuth token
           "S+/BRbGNfhYlTX8FKuBXNtjnoE2q5Zr1v7Wy9Kp3Ls8=",                       # a base64 secret
           "ghp_" + "aB3dE5fG7hI9jK1lM3nO5pQ7rS9tU1vW3xY5",                     # a GitHub token (split: the
                                                                                 # export's leak check)
           "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.abc123DEF456ghi",            # a JWT
           "-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n-----END OPENSSH PRIVATE KEY-----"]
ORDINARY = ["MINUTE_WORKER_SECRET", "Meeting notes for Thursday: ship it", "https://hey-mint.pages.dev/docs#clipboard",
            "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678", "550e8400-e29b-41d4-a716-446655440000", "getUserProfileById",
            "Report_Q3-2026_Final_v2.pdf", "name@example.com", "HeyMint-0.6.4-arm64", "iPhone15ProMax256GB"]


def test_copied_keys_and_tokens_are_never_kept():
    assert all(clip_tools._secret(s) for s in SECRETS)
    assert not any(clip_tools._secret(s) for s in ORDINARY)


def test_keys_kept_before_are_dropped_from_the_saved_history(monkeypatch, tmp_path):
    import json
    (tmp_path / "images").mkdir()
    now = time.time()
    rows = [{"id": "k", "kind": "text", "text": SECRETS[1], "label": "x", "at": now},
            {"id": "n", "kind": "text", "text": "a note", "label": "a note", "at": now}]
    (tmp_path / "history.json").write_text(json.dumps(rows))
    monkeypatch.setattr(clip_tools, "STORE", tmp_path)
    monkeypatch.setattr(clip_tools, "_store", lambda: tmp_path)
    monkeypatch.setattr(clip_tools, "_loaded", False)
    monkeypatch.setattr(clip_tools, "_pins", lambda: {})
    monkeypatch.setattr(clip_tools, "HISTORY", [])
    clip_tools._load()
    assert [h["id"] for h in clip_tools.HISTORY] == ["n"]
    assert SECRETS[1] not in (tmp_path / "history.json").read_text()       # gone from the file too


def test_settings_shows_update_progress_only_while_it_is_on_its_way():
    try:
        from mint.ui import settings as settings_window
        from mint.app import updater
    except ImportError:
        from mint import settings_window, updater
    on_way = settings_window._updating
    assert on_way("downloading", False, False) and on_way("verifying", True, False) and on_way("installing", True, True)
    assert on_way("available", True, False)                     # asked for: about to download
    assert not on_way("error", True, False)                     # failed: the page shows why, with its buttons
    assert not on_way("ready", True, True) and not on_way("available", False, False)
    p = updater.progress()
    assert {"status", "progress", "version", "size", "ready", "requested"} <= set(p)


def test_install_pressed_installs_once_downloaded_even_while_mint_is_awake(monkeypatch):
    try:
        from mint.app import updater
    except ImportError:
        from mint import updater
    assert {"talking", "working on a task"} <= set(updater.SOFT_BUSY)
    assert "running a tool" not in updater.SOFT_BUSY and "speaking" not in updater.SOFT_BUSY
    monkeypatch.setitem(updater._state, "status", "installing")
    assert updater.install_now().startswith("Already installing")       # a second press: no error, no swallow


def _fresh_history(monkeypatch, tmp_path):
    (tmp_path / "images").mkdir(exist_ok=True)
    monkeypatch.setattr(clip_tools, "STORE", tmp_path)
    monkeypatch.setattr(clip_tools, "_store", lambda: tmp_path)
    monkeypatch.setattr(clip_tools, "_loaded", True)
    monkeypatch.setattr(clip_tools, "_pins", lambda: {})
    monkeypatch.setattr(clip_tools, "HISTORY", [])


def _copy_text(text, **extra):
    clip_tools._remember(dict({"kind": "text", "text": text, "label": " ".join(text.split())[:80]}, **extra))


def test_copying_the_same_thing_again_moves_it_up_without_a_second_copy(monkeypatch, tmp_path):
    _fresh_history(monkeypatch, tmp_path)
    _copy_text("hello")
    first_id = clip_tools.HISTORY[0]["id"]
    _copy_text("world")
    _copy_text("hello")
    _copy_text("hello\n")                                   # a trailing newline is the same clip
    assert [h["text"] for h in clip_tools.HISTORY] == ["hello\n", "world"]
    assert clip_tools.HISTORY[0]["id"] == first_id          # same row, moved up (its number/selection keep)


def test_two_long_texts_that_start_alike_are_both_kept(monkeypatch, tmp_path):
    _fresh_history(monkeypatch, tmp_path)
    start = "x" * 90
    _copy_text(start + " the first ending")
    _copy_text(start + " the second ending")
    assert [h["text"][-6:] for h in clip_tools.HISTORY] == ["ending", "ending"]
    assert len({h["text"] for h in clip_tools.HISTORY}) == 2


def test_the_same_text_under_another_title_is_still_one_clip(monkeypatch, tmp_path):
    _fresh_history(monkeypatch, tmp_path)
    _copy_text("/tmp/report.pdf")
    clip_tools._pending_label.update(label="the path of report.pdf")
    _copy_text("/tmp/report.pdf", source="mint")
    assert len(clip_tools.HISTORY) == 1


def test_pictures_and_files_are_matched_by_what_they_hold(monkeypatch, tmp_path):
    _fresh_history(monkeypatch, tmp_path)
    clip_tools._remember({"kind": "image", "png": b"png-one", "label": "image 10x10"})
    clip_tools._remember({"kind": "image", "png": b"png-two", "label": "image 10x10"})
    clip_tools._remember({"kind": "image", "png": b"png-one", "label": "image 10x10"})
    assert len(clip_tools.HISTORY) == 2
    a, b, c = "/x/a.txt", "/x/b.txt", "/x/c.txt"
    clip_tools._remember({"kind": "files", "files": [a, b, c], "label": "a.txt, b.txt, c.txt"})
    clip_tools._remember({"kind": "files", "files": [a, b, c, "/x/d.txt"], "label": "a.txt, b.txt, c.txt"})
    clip_tools._remember({"kind": "files", "files": [a, b, c], "label": "a.txt, b.txt, c.txt"})
    assert [len(h["files"]) for h in clip_tools.HISTORY if h["kind"] == "files"] == [3, 4]


def test_rows_saved_before_keys_existed_still_match(monkeypatch, tmp_path):
    _fresh_history(monkeypatch, tmp_path)
    clip_tools.HISTORY.append({"id": "old", "kind": "text", "text": "kept from last week", "label": "kept from last week",
                               "at": time.time() - 3600})
    _copy_text("kept from last week")
    assert [h["id"] for h in clip_tools.HISTORY] == ["old"]


def test_save_text_becomes_a_txt_named_from_its_first_words(tmp_path):
    text = "Meeting notes for Friday: ship the clipboard save, then the guide."
    paths, why = clip_tools.save_clip({"kind": "text", "text": text}, tmp_path)
    assert not why and [p.name for p in paths] == ["Meeting notes for Friday ship.txt"]
    assert paths[0].read_text(encoding="utf-8") == text                     # exactly as copied
    again, _ = clip_tools.save_clip({"kind": "text", "text": text}, tmp_path)
    assert again[0].name == "Meeting notes for Friday ship 2.txt"           # never overwrites
    odd, _ = clip_tools.save_clip({"kind": "text", "text": "../../.. / :: \n"}, tmp_path)
    assert odd[0].parent == tmp_path and odd[0].name == "Clipboard text.txt"


def test_save_picture_and_files(monkeypatch):
    import tempfile
    from pathlib import Path
    tmp_path = Path(tempfile.mkdtemp(dir="/tmp"))           # Mint copies files only from home, /tmp, /Volumes
    png = tmp_path / "kept.png"
    png.write_bytes(b"\x89PNG fake")
    out = tmp_path / "out"
    paths, why = clip_tools.save_clip({"kind": "image", "image": str(png), "source": "screenshot", "at": 0}, out)
    assert not why and paths[0].suffix == ".png" and paths[0].name.startswith("Screenshot ")
    assert paths[0].read_bytes() == b"\x89PNG fake"
    doc = tmp_path / "report.pdf"
    doc.write_bytes(b"pdf")
    paths, why = clip_tools.save_clip({"kind": "files", "files": [str(doc), str(tmp_path / "gone.txt")]}, out)
    assert [p.name for p in paths] == ["report.pdf"] and "no longer exist" in why
    assert doc.exists()                                                     # a copy, the original stays
    paths, why = clip_tools.save_clip({"kind": "image", "image": str(tmp_path / "missing.png")}, out)
    assert not paths and why


def test_save_never_writes_a_secret(tmp_path):
    paths, why = clip_tools.save_clip({"kind": "text", "text": SECRETS[2], "secret": True}, tmp_path)
    assert not paths and "never" in why and not list(tmp_path.iterdir())


def test_voice_save_goes_to_downloads_or_a_named_folder(monkeypatch, tmp_path):
    _fresh_history(monkeypatch, tmp_path)
    downloads = tmp_path / "Downloads"
    monkeypatch.setattr(clip_tools, "downloads", lambda: downloads)
    _copy_text("first thing")
    _copy_text("second thing")
    assert clip_tools._clipboard({"action": "save"}).startswith("Saved")
    assert [p.name for p in downloads.iterdir()] == ["second thing.txt"]    # 1 = the newest
    clip_tools._clipboard({"action": "save", "indexes": [2]})
    assert sorted(p.name for p in downloads.iterdir()) == ["first thing.txt", "second thing.txt"]
    assert clip_tools._clipboard({"action": "save", "index": 9}).startswith("FAILED")
    assert clip_tools._clipboard({"action": "save", "path": "/etc"}).startswith("FAILED")


def test_the_clipboard_bar_fits_its_five_buttons():
    try:
        from mint.ui import clipboard_window
    except ImportError:
        from mint import clipboard_window
    w = clipboard_window.ClipboardWindow()
    w._build()
    frames = [b.frame() for b in w.actions]
    assert str(w.actions[3].title()).endswith("Save")
    assert frames[0].origin.x >= 8 and frames[-1].origin.x + frames[-1].size.width <= clipboard_window.W - 8
    assert all(b.attributedTitle().size().width <= f.size.width - 8 for b, f in zip(w.actions, frames))
    assert w.ticker is None, "no 20 Hz timer until the card is shown (Mint Lite keeps the window built for good)"


def test_save_refuses_a_whole_disk_home_and_private_files(monkeypatch):
    import tempfile
    from pathlib import Path
    root = Path(tempfile.mkdtemp(dir="/tmp"))
    out = root / "out"
    for files in (["/"], [""], [str(Path.home())], [str(root)], [str(Path.home() / ".ssh")]):
        paths, why = clip_tools.save_clip({"kind": "files", "files": files}, out)
        assert not paths and why, files
    key = root / "id_rsa"
    key.write_text("private")
    paths, why = clip_tools.save_clip({"kind": "files", "files": [str(key)]}, out)
    assert not paths and "key" in why


def test_save_keeps_counting_past_99_and_never_overwrites(tmp_path):
    for n in range(1, 101):
        (tmp_path / ("hello.txt" if n == 1 else f"hello {n}.txt")).write_text("old")
    paths, _ = clip_tools.save_clip({"kind": "text", "text": "hello"}, tmp_path)
    assert paths[0].name == "hello 101.txt"
    assert (tmp_path / "hello 100.txt").read_text() == "old"


def test_two_saves_at_once_get_two_files(tmp_path):
    import threading
    done = []
    threads = [threading.Thread(target=lambda: done.append(clip_tools.save_clip({"kind": "text", "text": "same"}, tmp_path)))
               for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len({p for paths, _ in done for p in paths}) == 8 and len(list(tmp_path.iterdir())) == 8


def test_odd_text_and_bad_numbers_never_crash(monkeypatch, tmp_path):
    saved, problems = clip_tools.save_clips([{"kind": "text", "text": "a\ud800b"},
                                             {"kind": "text", "text": "\u200b\u200b "},
                                             {"kind": "text", "text": "after"}], tmp_path)
    assert [p.name for p in saved] == ["ab.txt", "after.txt"] and problems == ["that text is blank"]
    _fresh_history(monkeypatch, tmp_path)
    monkeypatch.setattr(clip_tools, "downloads", lambda: tmp_path / "Downloads")
    _copy_text("only one")
    for bad in ({"index": "two"}, {"index": 0}, {"indexes": ["2.0"]}, {"indexes": ["1-3"]}):
        assert clip_tools._clipboard(dict(bad, action="save")).startswith("FAILED"), bad   # never the wrong clip
    assert clip_tools._clipboard({"action": "save", "indexes": ["x", 1]}).startswith("Saved")


def _tmp_root():
    import tempfile
    from pathlib import Path
    return Path(tempfile.mkdtemp(dir="/tmp"))


def test_a_copied_folder_leaves_keys_and_passwords_out():
    root = _tmp_root()
    project = root / "proj"
    (project / "src").mkdir(parents=True)
    (project / "src" / "app.py").write_text("print(1)")
    (project / ".env").write_text("KEY=1")
    (project / "src" / "id_rsa").write_text("private")
    (project / ".ssh").mkdir()
    (project / ".ssh" / "config").write_text("x")
    paths, why = clip_tools.save_clip({"kind": "files", "files": [str(project)]}, root / "out")
    copied = sorted(str(p.relative_to(paths[0])) for p in paths[0].rglob("*"))
    assert copied == ["src", "src/app.py"]
    assert ".env" in why and "id_rsa" in why


def test_a_huge_folder_is_not_copied(monkeypatch):
    root = _tmp_root()
    big = root / "big"
    big.mkdir()
    for n in range(6):
        (big / f"{n}.txt").write_text("x")
    monkeypatch.setattr(clip_tools, "FOLDER_FILES", 5)
    paths, why = clip_tools.save_clip({"kind": "files", "files": [str(big)]}, root / "out")
    assert not paths and "too big" in why and not (root / "out").exists()


def test_one_unreadable_file_doesnt_lose_the_others():
    import os
    root = _tmp_root()
    a, b, c = root / "a.txt", root / "b.txt", root / "c.txt"
    for f in (a, b, c):
        f.write_text(f.name)
    os.chmod(b, 0)
    try:
        saved, problems = clip_tools.save_clips([{"kind": "files", "files": [str(a), str(b), str(c)]}], root / "out")
    finally:
        os.chmod(b, 0o644)
    assert sorted(p.name for p in saved) == ["a.txt", "c.txt"] and "b.txt" in problems[0]
    assert sorted(p.name for p in (root / "out").iterdir()) == ["a.txt", "c.txt"]   # no half-made b.txt


def test_save_round_three():
    root = _tmp_root()
    backup = root / "backup"
    (backup / ".config" / "gh").mkdir(parents=True)
    (backup / ".config" / "gh" / "hosts.yml").write_text("oauth_token: x")
    (backup / ".config" / "app.toml").write_text("ok")
    paths, why = clip_tools.save_clip({"kind": "files", "files": [str(backup)]}, root / "out")
    copied = sorted(str(p.relative_to(paths[0])) for p in paths[0].rglob("*"))
    assert copied == [".config", ".config/app.toml"] and "gh" in why
    assert clip_tools._name_from_text("नमस्ते दुनिया") == "नमस्ते दुनिया"
    assert clip_tools._name_from_text("สวัสดี ครับ") == "สวัสดี ครับ"
    assert clip_tools._name_from_text("Hello, world! (draft) ../x") == "Hello world draft x"


def test_voice_save_relative_folder_and_repeated_numbers(monkeypatch, tmp_path):
    _fresh_history(monkeypatch, tmp_path)
    from pathlib import Path
    try:
        from mint.tools import harness as harness_tools
    except ImportError:
        from mint import harness_tools
    monkeypatch.setattr(harness_tools, "_blocked", lambda path, write=False: "")
    _copy_text("one clip")
    seen = {}
    monkeypatch.setattr(clip_tools, "save_clips", lambda clips, folder: seen.update(folder=folder, n=len(clips)) or ([folder / "x.txt"], []))
    clip_tools._clipboard({"action": "save", "indexes": [1, 1], "path": "Documents/notes"})
    assert seen["n"] == 1 and seen["folder"] == (Path.home() / "Documents" / "notes").resolve()   # nothing written
