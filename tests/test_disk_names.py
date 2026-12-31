# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Every name on the disk is found, as `find` in Terminal finds it: on a small disk of its own, and in the notch's search."""
import os
import subprocess
import threading
import time
import types

import pytest

from mint.tools import disk_names
from mint.ui import notch_search as ns

NAMES = ["Lease 2026.pdf", ".hidden/lease.txt", "node_modules/deep/LEASE.js", "Library/Caches/a lease b", "Leasing/plan.md", "Café Übung.txt",
         "Cafe\u0301 zwei.txt", "日本語 lease.txt", "part-builds.rc", "other.txt", "100% [x] *lease*.txt",
         "Übung eins", "U\u0308bung zwei", "Résumé", "Отчёт план.txt", "Straße", "🌿 mint.txt", "a \"quoted\" 'name'"]


@pytest.fixture(scope="module")
def disk(tmp_path_factory):
    """A small disk with a few files, seen by nobody else (no icon in Finder)."""
    top = tmp_path_factory.mktemp("disk")
    place = top / "here"
    made = subprocess.run(["hdiutil", "create", "-size", "12m", "-fs", "APFS", "-volname", "MintNames", "-type", "UDIF", str(top / "a.dmg")], capture_output=True)
    if made.returncode:
        pytest.skip("no disk images here")
    subprocess.run(["hdiutil", "attach", "-nobrowse", "-noautoopen", "-mountpoint", str(place), str(top / "a.dmg")], check=True, capture_output=True)
    try:
        for name in NAMES:
            (place / name).parent.mkdir(parents=True, exist_ok=True)
            (place / name).write_text("x")
        os.symlink("other.txt", place / "lease link")
        os.link(place / "other.txt", place / "hard one.txt")
        os.link(place / "other.txt", place / "hard two.txt")
        yield place
    finally:
        subprocess.run(["hdiutil", "detach", "-force", str(place)], capture_output=True)


def _found(disk, *words):
    top = os.path.realpath(disk)
    rows = [(os.path.relpath(path, top), kind) for batch in disk_names.search(words, where=[top]) for path, kind, _ in batch]
    assert len(rows) == len(set(rows))
    return set(rows)


def _as_find_says(disk, word):
    out = subprocess.run(["find", str(disk), "-iname", f"*{word}*"], capture_output=True, text=True).stdout.splitlines()
    return {os.path.relpath(p, disk) for p in out if p != str(disk)}


def test_it_finds_what_find_finds(disk):
    for word in ("lease", "part-builds.rc", ".rc", "node_modules", "100% ", "hard", "nothing like it"):
        assert {path for path, _ in _found(disk, word)} == _as_find_says(disk, word), word
    assert len(_found(disk, "lease")) == 7
    assert ("Leasing", "folder") not in _found(disk, "lease") and ("Leasing", "folder") in _found(disk, "leasing")
    assert ("lease link", "file") in _found(disk, "link")


def test_words_in_any_order_and_in_every_script(disk):
    assert {p for p, _ in _found(disk, "2026", "lease")} == {"Lease 2026.pdf"}
    for typed in ("CAFÉ", "cafe\u0301", "é"):                                    # (written in both ways an accent can be)
        assert {p for p, _ in _found(disk, typed)} >= {"Café Übung.txt", "Cafe\u0301 zwei.txt"}, typed
    assert len(_found(disk, "übung")) == 3 and {p for p, _ in _found(disk, "résumé")} == {"Résumé"}
    assert {p for p, _ in _found(disk, "日本", "lease")} == {p for p, _ in _found(disk, "本語")} == {"日本語 lease.txt"}
    assert len(_found(disk, "ПЛАН")) == len(_found(disk, "straße")) == len(_found(disk, "🌿")) == len(_found(disk, '"quoted"', "'name'")) == 1
    assert _found(disk, "") == set() == _found(disk, "a\0b")


def test_when_a_file_was_changed_and_a_disk_that_is_gone(disk):
    os.utime(disk / "other.txt", (1_700_000_000, 1_700_000_000))
    batches = [b for b in disk_names.search(["other.txt"], where=[os.path.realpath(disk)]) if b]
    assert batches == [[(os.path.join(os.path.realpath(disk), "other.txt"), "file", 1_700_000_000.0)]]
    assert [b for b in disk_names.search(["other"], where=["/no/such/disk"]) if b] == []


def test_it_stops_when_told(disk):
    assert list(disk_names.search(["lease"], stop=lambda: True, where=[os.path.realpath(disk)])) == []


def test_an_older_disk_that_is_written_to_meanwhile(tmp_path):
    """HFS+ begins anew then: all are found all the same, and none twice."""
    place = tmp_path / "here"
    if subprocess.run(["hdiutil", "create", "-size", "60m", "-fs", "HFS+", "-volname", "MintOld", "-type", "UDIF", str(tmp_path / "a.dmg")], capture_output=True).returncode:
        pytest.skip("no disk images here")
    subprocess.run(["hdiutil", "attach", "-nobrowse", "-noautoopen", "-mountpoint", str(place), str(tmp_path / "a.dmg")], check=True, capture_output=True)
    try:
        for n in range(9000):
            open(place / f"wanted {n}", "w").close()
        found = []
        for n, batch in enumerate(disk_names.search(["wanted"], where=[os.path.realpath(place)])):
            found += [path for path, _, _ in batch]
            (place / f"other {n}").write_text("x")
            os.remove(place / f"other {n}")
        assert len(found) == len(set(found)) == 9000
    finally:
        subprocess.run(["hdiutil", "detach", "-force", str(place)], capture_output=True)


def test_only_what_macos_shows_at_the_top_gets_a_short_path(monkeypatch):
    paths = {1: "/System/Volumes/Data/private/tmp/b", 2: "/System/Volumes/Data/MobileSoftwareUpdate", 3: "/usr/bin/zsh", 4: "/System/Volumes/Data/privateer"}

    class Fake:
        @staticmethod
        def fsgetpath(room, size, volume, number):
            room.value = os.fsencode(paths[number.value])
            return len(room.value)
    monkeypatch.setattr(disk_names, "_libc", Fake)
    room = disk_names.ctypes.create_string_buffer(4096)
    assert [disk_names._path(b"", n, 0, room) for n in paths] == ["/private/tmp/b", paths[2], paths[3], paths[4]]


# --- in the notch

@pytest.fixture
def look(monkeypatch):
    """look(words): the search until it is over. look.spotlight, look.disk: what they say. look.asked: what the disk was asked."""
    class Look:
        spotlight, disk, asked, scope = [], [], [], "all"

        def __call__(self, words, **more):
            ns.search(words, more.pop("scope", "all"), now=True, **more)
            end = time.monotonic() + 5
            while (ns.searching() or ns._state["everywhere"]) and time.monotonic() < end:
                time.sleep(0.005)
            assert not ns.searching() and not ns._state["everywhere"]
            return [e["path"] for e in ns.items()]
    one = Look()

    def names(words, stop=lambda: False, where=None):
        one.asked.append(list(words))
        for batch in one.disk:
            if stop():
                return
            yield batch
    monkeypatch.setattr(ns, "_attach", lambda: None)
    monkeypatch.setattr(ns, "_on_main", lambda fn: None)
    monkeypatch.setattr(ns, "installed_apps", lambda: {})
    monkeypatch.setattr(ns, "EVERYWHERE_AFTER", 0.02)
    monkeypatch.setattr(ns, "_mdfind", lambda gen, args, limit: [str(p) for p in one.spotlight] if "kMDItemFSName" in args[-1] else [])
    monkeypatch.setattr(disk_names, "search", names)
    ns.clear()
    yield one
    ns.clear()


def test_what_spotlight_does_not_know_is_found(look):
    path = ns.HOME + "/Library/Containers/some.app/Data/part-builds.rc"          # (another app's folder: it isn't even looked at)
    look.disk = [[], [(path, "file", 1_700_000_000.0)]]
    assert look("part-builds.rc") == [path] and look.asked == [["part-builds.rc"]]
    entry = ns.items()[0]
    assert entry["unseen"] and entry["type"] == "Document" and entry["date"] and entry["where"].startswith("~/Library/Containers")


def test_no_file_from_the_disk_list_is_touched(look, monkeypatch):
    look.disk = [[("/elsewhere/a report.pdf", "file", 1.0), ("/elsewhere/report", "folder", 1.0), ("/elsewhere/Report.app", "folder", 1.0)]]
    touched = []
    monkeypatch.setattr(ns, "_stat", lambda p: touched.append(p))
    assert set(look("report")) == {"/elsewhere/a report.pdf", "/elsewhere/report", "/elsewhere/Report.app"} and not touched
    kinds = {e["path"]: (e["kind"], e["name"], e["type"]) for e in ns.items()}
    assert kinds["/elsewhere/Report.app"] == ("app", "Report", "Application") and kinds["/elsewhere/report"][0] == "folder"
    assert "PDF" in kinds["/elsewhere/a report.pdf"][2]


def test_what_is_shown_stays_and_nothing_comes_twice(look, tmp_path):
    first, second = tmp_path / "my notes.txt", tmp_path / "notes old.txt"
    for p in (first, second):
        p.write_text("x")
    look.spotlight = [first, second]
    shown = look("notes")
    look.disk = [[(str(first), "file", 1.0), ("/x/.git/some notes here", "file", 1.0), ("/x/.git/notes", "file", 1.0)]]
    found = look("notes")
    assert found[:2] == shown and found[2] == "/x/.git/notes" and found[3] == "/x/.git/some notes here" and len(found) == 4


def test_a_name_comes_before_a_file_that_only_mentions_it(look, monkeypatch, tmp_path):
    inside = tmp_path / "build.sh"
    inside.write_text("part-builds.rc")
    monkeypatch.setattr(ns, "_mdfind", lambda gen, args, limit: [] if "kMDItemFSName" in args[-1] else [str(inside)])
    seen = []

    def names(words, stop=lambda: False, where=None):
        seen.append([e["path"] for e in ns.items()])                                # (shown already, while the disk is gone through)
        yield [("/x/.ci/part-builds.rc", "file", 1.0), ("/x/.ci/old part-builds.rc", "file", 1.0)]
    monkeypatch.setattr(disk_names, "search", names)
    assert look("part-builds.rc") == ["/x/.ci/part-builds.rc", "/x/.ci/old part-builds.rc", str(inside)] and seen == [[str(inside)]]


def test_only_the_kind_that_was_asked_for(look):
    look.disk = [[("/x/plan", "folder", 1.0), ("/x/plan.txt", "file", 1.0), ("/x/plan link", "file", 1.0)]]
    assert look("plan", scope="folders") == ["/x/plan"]
    assert set(look("plan", scope="files")) == {"/x/plan.txt", "/x/plan link"}
    look.asked.clear()
    assert look("plan", scope="apps") == [] and look("pl") == [] and not look.asked            # (two letters are in every other name)
    look("plan", mints=True)
    assert not look.asked                                                                       # (Mint's own searches stay quick)


def test_thousands_are_counted_and_the_best_are_shown(look):
    look.disk = [[(f"/x/{n}/log {n}.txt", "file", 1.0) for n in range(k, k + 500)] for k in range(0, 6000, 500)] + [[("/x/y/log", "file", 1.0)]]
    found = look("log")
    assert len(found) == ns.LIMIT and found[0] == "/x/y/log" and ns._state["total"] == 6001


def test_another_letter_stops_it(look, monkeypatch):
    begun, over = threading.Event(), threading.Event()

    def slow(words, stop=lambda: False, where=None):
        begun.set()
        try:
            while not stop():
                time.sleep(0.002)
                yield []
        finally:
            over.set()
    monkeypatch.setattr(disk_names, "search", slow)
    ns.search("lease", now=True)
    assert begun.wait(5)
    ns.clear()
    assert over.wait(5) and not ns.items() and not ns._state["everywhere"]


def test_the_first_ones_to_come_do_not_fill_the_list(look, monkeypatch):
    monkeypatch.setattr(ns.time, "monotonic", lambda clock=[time.monotonic()]: clock.__setitem__(0, clock[0] + 0.05) or clock[0])
    good, plenty = ns.HOME + "/Desktop/report 2026.pdf", [(f"/x/plain/old-report-{n}.js", "file", 1.0) for n in range(200)]
    seen = []

    def names(words, stop=lambda: False, where=None):
        for batch in ([("/x/node_modules/a report.js", "file", 1.0)], *([[]] * 12), plenty, *([[]] * 12)):
            seen.append(len(ns.items()))
            yield batch
        yield [(good, "file", time.time())]
    monkeypatch.setattr(disk_names, "search", names)
    ns.search("report", now=True)
    for _ in range(4000):
        if not ns._state["everywhere"] and ns.items():
            break
        threading.Event().wait(0.002)
    found = [e["path"] for e in ns.items()]
    assert seen[13] == 0 and seen[-1] == ns.SO_FAR                              # (a program's own files wait; and not all places are taken)
    assert found[ns.SO_FAR] == good and len(found) == ns.LIMIT and ns._state["total"] == 202


def test_it_rests_while_the_notch_is_closed(look, monkeypatch):
    at, go = [0], threading.Event()

    def names(words, stop=lambda: False, where=None):
        for at[0] in range(1, 2000):
            go.wait(0.002)
            if stop():
                return
            yield []
    monkeypatch.setattr(disk_names, "search", names)
    ns._seen.set()
    try:
        ns.search("lease", now=True)
        end = time.monotonic() + 5
        while at[0] < 3 and time.monotonic() < end:
            time.sleep(0.002)
        ns._seen.clear()
        time.sleep(0.05)
        rested = at[0]
        time.sleep(0.1)
        assert 3 <= rested == at[0] and ns._state["everywhere"]
        ns._seen.set()
        go.set()
        while ns._state["everywhere"] and time.monotonic() < end:
            time.sleep(0.005)
        assert at[0] == 1999 and not ns.searching()
    finally:
        ns._seen.set()


def _row(path, score, match="name"):
    return {"path": path, "score": score, "match": match, "kind": "file"}


def _paths(rows):
    return [e["path"] for e in rows]


def test_what_goes_where():
    shown = [_row("a", 1000), _row("b", 800)] + [_row(f"in{n}", 150, "content") for n in range(10)]
    more = [_row("exact", 1000)] + [_row(f"m{n}", 700) for n in range(300)]
    held, free = _paths(ns._blend(shown, more, True)), _paths(ns._blend(shown, more, False))
    assert held[:13] == [*_paths(shown), "exact"] and len(held) == ns.LIMIT              # (nothing moves under the pointer)
    assert free[:4] == ["a", "exact", "b", "m0"] and len(free) == ns.LIMIT
    full = [_row(f"f{n}", 700) for n in range(ns.LIMIT)]                                 # (a full list still gets what was asked for)
    assert _paths(ns._blend(full, more, False))[:2] == ["exact", "f0"] and "exact" in _paths(ns._blend(full, more, True))[ns.LIMIT:]


def test_what_programs_keep_does_not_push_down_what_is_there():
    shown, junk = [_row(f"index of clients {n}.pdf", 700) for n in range(ns.LIMIT)], [_row(f"/x/node_modules/{n}/index.js", 1000) for n in range(500)]
    assert _paths(ns._blend(shown, junk, False)) == _paths(shown)[:-ns.GOOD] + _paths(junk)[:ns.GOOD]
    good = [_row(f"/x/{n}/index.js", 1000) for n in range(500)]
    rows = _paths(ns._blend(shown, good, False))
    assert len(rows) == ns.LIMIT and rows[:ns.GOOD + 1] == [*_paths(good)[:ns.GOOD], "index of clients 0.pdf"]
    rows = _paths(ns._blend([], ns._keep([dict(e, kind="file") for e in good + [_row("my index", 700)]]), False))
    assert "my index" in rows and len(rows) == ns.LIMIT


def test_files_that_only_mention_it_make_room_for_names():
    inside = [_row(f"in{n}", 150, "content") for n in range(ns.LIMIT)]
    names = [_row("/x/.ci/old part-builds.rc", 700), _row("part-builds.rc.bak", 1000)]
    rows = _paths(ns._blend(inside, names, False))
    assert rows[:3] == ["part-builds.rc.bak", "/x/.ci/old part-builds.rc", "in0"] and len(rows) == ns.LIMIT
    assert _paths(ns._blend(inside, names, True)) == [*_paths(inside), "part-builds.rc.bak", "/x/.ci/old part-builds.rc"]


def test_a_name_the_disk_says_twice_is_there_once(look):
    look.disk = [[("/x/notes.txt", "file", 1.0)], [("/x/notes.txt", "file", 1.0), ("/y/notes.txt", "file", 1.0)]]
    assert sorted(look("notes")) == ["/x/notes.txt", "/y/notes.txt"] and ns._state["total"] == 2


def test_which_words_are_looked_for_on_the_whole_disk(look):
    look.disk = [[("/x/\u732b.txt", "file", 1.0)]]
    assert look("\u732b") == ["/x/\u732b.txt"] == look("\u732b", scope="files")              # (one Chinese character is a word)
    look.asked.clear()
    assert look("a") == look("a b c") == look("ab cd") == [] and not look.asked            # (these are in every other name)
    look("lease 2")
    assert look.asked == [["lease", "2"]]


@pytest.fixture
def view(look, monkeypatch):
    made, _ = ns.view(616, 150)
    one = ns._owner(made)
    yield one
    ns._views.remove(one)


def test_what_is_picked_stays_picked_while_more_comes(look, view, tmp_path, monkeypatch):
    a, b, c = (tmp_path / f"notes {x}.txt" for x in "abc")
    for p in (a, b, c):
        p.write_text("x")
    look.spotlight = [a, b, c]
    go = threading.Event()

    def names(words, stop=lambda: False, where=None):
        go.wait(5)
        yield [("/x/notes", "file", 1.0), ("/y/notes", "file", 1.0)] + [(f"/z/{n} notes", "file", 1.0) for n in range(400)]
    monkeypatch.setattr(disk_names, "search", names)
    ns.search("notes", now=True)
    end = time.monotonic() + 5
    while not ns._state["everywhere"] and time.monotonic() < end:
        time.sleep(0.005)
    view.reload()
    before = list(view.order)
    view.selected, view.cursor = {before[1]}, 1
    go.set()
    while ns._state["everywhere"] and time.monotonic() < end:
        time.sleep(0.005)
    view.reload()
    assert view.order[:3] == before and view.selected == {before[1]} and view.order[view.cursor] == before[1] and "/x/notes" in view.order[3:5]
    ns._state.update(items=ns._state["items"][5:6] + ns._state["items"][:5], version=ns._state["version"] + 1)     # (and if it does move, the arrows go on from it)
    view.reload()
    assert view.order[view.cursor] == before[1] and view.cursor == 2


def test_the_clock_of_the_view_says_whether_it_is_seen(look, monkeypatch):
    window = types.SimpleNamespace()
    monkeypatch.setattr(ns, "_timer", [])
    seen = [True]
    fake = types.SimpleNamespace(view=types.SimpleNamespace(window=lambda: window), in_window=True, _visible=lambda: seen[0], tick=lambda visible: None)
    monkeypatch.setattr(ns, "_views", [fake])
    try:
        for seen[0] in (True, False, True):
            ns._tick()
            assert ns._seen.is_set() is seen[0]
    finally:
        ns._seen.set()


def test_a_search_goes_on_as_soon_as_its_tab_is_shown_or_typed_in(look, view, monkeypatch):
    kicked = []
    monkeypatch.setattr(ns.gfx, "kick", lambda: kicked.append(1))
    try:
        for do in (view.update, view.typed):
            ns._seen.clear()
            do()
            assert not ns._seen.is_set()                                                    # (not on screen: it goes on resting)
        monkeypatch.setattr(view, "_visible", lambda: True)
        for do in (view.update, view.typed):
            ns._seen.clear()
            do()
            assert ns._seen.is_set()
        assert len(kicked) == 2
    finally:
        ns._seen.set()


def test_return_opens_what_was_on_top_when_another_only_just_came(look, view, monkeypatch, tmp_path):
    opened, clock, there = [], [100.0], tmp_path / "notes old.txt"
    there.write_text("x")
    monkeypatch.setattr(ns, "open_paths", opened.append)
    look.spotlight, look.disk = [there], [[("/b/notes", "file", 1.0)]]
    found = look("notes")
    assert found == ["/b/notes", str(there)]
    monkeypatch.setattr(ns.time, "monotonic", lambda: clock[0])
    ns._state["was"] = (*ns._state["was"][:2], 100.0)                       # (it came right now)
    view.reload()
    view.field_command("insertNewline:")
    clock[0] += 1.5
    view.field_command("insertNewline:")
    ns._state["was"] = (*ns._state["was"][:2], clock[0])
    ns._state["gen"] += 1                                                   # (another search)
    view.update()
    view.field_command("insertNewline:")
    assert opened == [[str(there)], ["/b/notes"], ["/b/notes"]]


def test_a_space_more_does_not_begin_anew(look, view):
    look.disk = [[("/x/notes", "file", 1.0)]]
    look("notes")
    gen = ns._state["gen"]
    view.field.setStringValue_("notes ")
    view.typed()
    assert ns._state["gen"] == gen and len(ns.items()) == 1
    view.field.setStringValue_("notes b")
    view.typed()
    assert ns._state["gen"] == gen + 1
