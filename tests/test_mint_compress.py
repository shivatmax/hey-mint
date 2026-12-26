# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint Compress (mint-apps/compress): its worker makes and opens real archives in a temporary folder. The program is built once;
nothing shows on the screen (--job never starts the app)."""
import io
import json
import os
import random
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import time
import unicodedata
import zipfile
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "mint-apps/compress"
pytestmark = pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("xcrun"), reason="needs macOS and swiftc")


@pytest.fixture(scope="module")
def program(tmp_path_factory):
    out = tmp_path_factory.mktemp("compress") / "MintCompress"
    sources = [*sorted((ROOT / "mint-apps/kit").glob("*.swift")), *sorted((APP / "Sources").glob("*.swift"))]
    done = subprocess.run(["xcrun", "swiftc", "-swift-version", "5", "-Onone", "-target", "arm64-apple-macos14.2", *map(str, sources),
                           "-module-name", "MintCompress", "-o", str(out)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-3000:]
    return out


@pytest.fixture
def job(program, tmp_path):
    def run(files, act="pack", folder=None, **order):
        folder = Path(folder or tmp_path / "out")
        folder.mkdir(exist_ok=True)
        work = folder / ".mint-compress-test"
        work.mkdir()
        order = {"act": act, "files": [str(f) for f in files], "folder": str(folder), "work": str(work), "name": "Archive", "kind": "zip",
                 "password": "", "each": 0, "lighter": False, "clean": True, "check": False, **order}
        process = subprocess.Popen([str(program), "--job"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        process.stdin.write((json.dumps(order) + "\n").encode())
        process.stdin.flush()                                 # (left open: closing it means Cancel)
        lines = [json.loads(line) for line in process.stdout]
        assert process.wait(60) in (0, 1), process.stderr.read()[-2000:]
        process.stdin.close()
        assert not work.exists()                              # nothing half made stays
        return lines[-1]
    return run


@pytest.fixture
def folder(tmp_path):
    place = tmp_path / "Trip"
    (place / "sub/deep").mkdir(parents=True)
    (place / "empty").mkdir()
    (place / "notes.txt").write_text("hello " * 5000)
    (place / "sub/Zürich – 東京.txt").write_text("names")
    (place / "sub/deep/random.bin").write_bytes(random.Random(4).randbytes(300_000))
    (place / "zero").write_bytes(b"")
    (place / "run.sh").write_text("#!/bin/sh\n")
    (place / "run.sh").chmod(0o755)
    (place / "link").symlink_to("notes.txt")
    for junk in (".DS_Store", "._notes.txt", "sub/.DS_Store"):
        (place / junk).write_bytes(b"\x00\x05\x16\x07junk")
    os.utime(place / "notes.txt", (1_600_000_000, 1_600_000_000))
    return place


def tree(place):
    return {unicodedata.normalize("NFC", str(p.relative_to(place))): os.readlink(p) if p.is_symlink() else None if p.is_dir() else p.read_bytes()
            for p in sorted(Path(place).rglob("*"))}


def without_junk(place):
    return {name: data for name, data in tree(place).items() if Path(name).name != ".DS_Store" and not Path(name).name.startswith("._")}


@pytest.mark.parametrize("kind,password", [("zip", ""), ("7z", ""), ("tar.gz", ""), ("tar.xz", ""), ("zip", "pässword 1")])
def test_there_and_back(job, folder, kind, password):
    said = job([folder], name="Trip", kind=kind, password=password, check=True)
    made = Path(said["done"][0])
    assert made.name == f"Trip.{kind}" and said["after"] == made.stat().st_size and said["before"] > 330_000
    back = job([made], "open", password=password)
    assert Path(back["done"][0]).name == "Trip"
    opened = Path(back["done"][0])
    assert tree(opened) == without_junk(folder)
    assert opened.joinpath("run.sh").stat().st_mode & 0o777 == 0o755
    assert int(opened.joinpath("notes.txt").stat().st_mtime) == 1_600_000_000


def test_other_programs_can_open_them(job, folder, tmp_path):
    made = job([folder], name="Trip")["done"][0]
    with zipfile.ZipFile(made) as pack:
        assert pack.testzip() is None
        assert "Trip/sub/Zürich – 東京.txt" in pack.namelist() and not [n for n in pack.namelist() if ".DS_Store" in n or "._" in n]
    for kind in ("zip", "7z", "tar.gz", "tar.xz"):
        made = job([folder], name="Other", kind=kind)["done"][0]
        out = tmp_path / f"out-{kind}"
        out.mkdir()
        subprocess.run(["/usr/bin/bsdtar", "-xf", made, "-C", str(out)], check=True)
        assert tree(out / "Trip") == without_junk(folder)
    made = job([folder], name="Finder")["done"][0]                        # what Finder's own unzip is built on
    subprocess.run(["/usr/bin/ditto", "-x", "-k", made, str(tmp_path / "ditto")], check=True)
    assert tree(tmp_path / "ditto/Trip") == without_junk(folder)


def test_the_strong_one_finds_what_repeats(job, tmp_path):
    place = tmp_path / "Copies"
    place.mkdir()
    same = random.Random(1).randbytes(2_000_000)
    for n in range(4):
        (place / f"{n}.bin").write_bytes(same)
    assert job([place], kind="zip")["after"] > 7_900_000 and job([place], kind="7z")["after"] < 2_100_000


def test_keeps_everything_when_asked(job, folder):
    with zipfile.ZipFile(job([folder], clean=False)["done"][0]) as pack:
        assert "Trip/.DS_Store" in pack.namelist()


def test_nothing_is_written_over_and_names_never_clash(job, tmp_path):
    for place in ("a", "b"):
        (tmp_path / place).mkdir()
        (tmp_path / place / "same.txt").write_text(place)
    out = tmp_path / "out"
    out.mkdir()
    (out / "Archive.zip").write_text("mine")
    made = Path(job([tmp_path / "a/same.txt", tmp_path / "b/same.txt"])["done"][0])
    assert made.name == "Archive 2.zip" and (out / "Archive.zip").read_text() == "mine"
    with zipfile.ZipFile(made) as pack:
        assert {n: pack.read(n) for n in pack.namelist()} == {"same.txt": b"a", "same 2.txt": b"b"}
    (out / "same.txt").write_text("mine")
    one = job([tmp_path / "a/same.txt"], name="One")["done"][0]
    assert Path(job([one], "open")["done"][0]).name == "same 2.txt" and (out / "same.txt").read_text() == "mine"


def test_several_things_get_a_folder(job, folder):
    made = job([folder / "notes.txt", folder / "run.sh"], name="Two.of.them")["done"][0]
    opened = Path(job([made], "open")["done"][0])
    assert opened.name == "Two.of.them" and {p.name for p in opened.iterdir()} == {"notes.txt", "run.sh"}


def test_password(job, folder):
    made = job([folder], password="right")["done"][0]
    assert job([made], "open") == {"error": "It has a password", "password": True}
    assert job([made], "open", password="wrong")["password"] is True
    assert not list(Path(made).parent.glob("Trip*"))
    assert b"hello hello" not in Path(made).read_bytes()
    assert "error" in job([folder], kind="7z", password="right")          # never a file that only looks locked


def test_parts(job, folder, tmp_path):
    said = job([folder], name="Trip", each=100_000, check=True)
    files = [Path(p) for p in said["done"]]
    assert [p.name for p in files] == ["Trip.zip.001", "Trip.zip.002", "Trip.zip.003", "Trip.zip.004"][:len(files)] and len(files) >= 3
    assert all(p.stat().st_size == 100_000 for p in files[:-1]) and sum(p.stat().st_size for p in files) == said["after"]
    assert tree(job([files[0]], "open")["done"][0]) == without_junk(folder)
    files[1].unlink()
    assert "damaged" in job([files[0]], "open")["error"]
    small = job([folder / "notes.txt"], name="Small", each=100_000)["done"]
    assert [Path(p).name for p in small] == ["Small.zip"]
    seven = job([folder], name="Seven", kind="7z", each=100_000)["done"]
    assert tree(job([seven[0]], "open")["done"][0]) == without_junk(folder)


@pytest.mark.parametrize("name", ["../out-of-it.txt", "/tmp/mint-compress-out-of-it.txt", "a/../../out-of-it.txt"])
@pytest.mark.parametrize("kind", ["zip", "tar"])
def test_no_file_gets_out(job, tmp_path, name, kind):
    bad = tmp_path / f"bad.{kind}"
    if kind == "zip":
        with zipfile.ZipFile(bad, "w") as pack:
            pack.writestr(name, "x")
    else:
        with tarfile.open(bad, "w") as pack:
            info = tarfile.TarInfo(name)
            info.size = 1
            pack.addfile(info, io.BytesIO(b"x"))
    assert "outside" in job([bad], "open")["error"]
    assert not list(tmp_path.rglob("out-of-it.txt")) and not Path("/tmp/mint-compress-out-of-it.txt").exists()


@pytest.mark.parametrize("how", [tarfile.SYMTYPE, tarfile.LNKTYPE])
def test_no_file_gets_out_through_a_link(job, tmp_path, how):
    target = tmp_path / "target"
    target.mkdir()
    (target / "mine.txt").write_text("mine")
    bad = tmp_path / "bad.tar"
    with tarfile.open(bad, "w") as pack:
        link = tarfile.TarInfo("way")
        link.type, link.linkname = how, str(target if how == tarfile.SYMTYPE else target / "mine.txt")
        pack.addfile(link)
        info = tarfile.TarInfo("way/new.txt" if how == tarfile.SYMTYPE else "way")
        info.size = 3
        pack.addfile(info, io.BytesIO(b"bad"))
    said = job([bad], "open")
    assert {p.name for p in target.iterdir()} == {"mine.txt"} and (target / "mine.txt").read_text() == "mine", said


def test_a_program_in_it_never_runs_as_someone_else(job, tmp_path):
    bad = tmp_path / "suid.tar"
    with tarfile.open(bad, "w") as pack:
        info = tarfile.TarInfo("tool")
        info.mode = 0o6755
        pack.addfile(info)
    assert stat.S_IMODE(Path(job([bad], "open")["done"][0]).stat().st_mode) == 0o755


def test_the_mark_of_a_download_stays(job, tmp_path):
    with zipfile.ZipFile(tmp_path / "app.zip", "w") as pack:              # the folders themselves are not listed in it
        pack.writestr("Foo.app/Contents/MacOS/Foo", "x")
        pack.writestr("Foo.app/Contents/Info.plist", "x")
        pack.writestr("read me.txt", "x")
    subprocess.run(["/usr/bin/xattr", "-w", "com.apple.quarantine", "0083;5f5e1000;Safari;", str(tmp_path / "app.zip")], check=True)
    opened = Path(job([tmp_path / "app.zip"], "open")["done"][0])
    everything = [opened, *opened.rglob("*")]
    assert len(everything) == 7
    for file in everything:
        assert subprocess.run(["/usr/bin/xattr", "-p", "com.apple.quarantine", str(file)], capture_output=True, text=True).stdout.startswith("0083;5f5e1000"), file


def test_what_cannot_be_opened_says_so(job, folder, tmp_path):
    text = tmp_path / "plain.zip"
    text.write_text("just words\n" * 500)
    assert "isn't an archive" in job([text], "open")["error"]
    (tmp_path / "nothing.zip").write_bytes(b"")
    assert "error" in job([tmp_path / "nothing.zip"], "open")
    whole = Path(job([folder], name="Trip", kind="7z")["done"][0]).read_bytes()
    (tmp_path / "cut.7z").write_bytes(whole[:len(whole) // 2])
    assert "damaged" in job([tmp_path / "cut.7z"], "open")["error"]
    assert "isn't there" in job([tmp_path / "gone.zip.001"], "open")["error"]
    assert not [p for p in (tmp_path / "out").iterdir() if p.name != "Trip.7z"]


def test_one_packed_file_and_old_windows_names(job, tmp_path):
    import gzip
    (tmp_path / "letter.txt.gz").write_bytes(gzip.compress(b"dear Alex"))
    opened = Path(job([tmp_path / "letter.txt.gz"], "open")["done"][0])
    assert opened.name == "letter.txt" and opened.read_bytes() == b"dear Alex"
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as pack:
        pack.writestr("aXb.txt", "x")
    (tmp_path / "old.zip").write_bytes(raw.getvalue().replace(b"aXb.txt", b"a\x81b.txt"))        # CP437, and nothing says so
    said = job([tmp_path / "old.zip"], "open")
    assert "done" in said and Path(said["done"][0]).read_bytes() == b"x"


def test_a_file_that_cannot_be_read_is_not_left_out(job, folder):
    (folder / "sub/secret.txt").write_text("x")
    (folder / "sub/secret.txt").chmod(0)
    said = job([folder])
    assert "secret.txt" in said["error"] and not list((folder.parent / "out").iterdir())


def test_lighter_photos_and_the_own_ones_stay(job, tmp_path):
    from PIL import Image
    place = tmp_path / "Photos"
    place.mkdir()
    rand = random.Random(2)
    noise = Image.frombytes("RGB", (400, 300), rand.randbytes(400 * 300 * 3)).resize((4000, 3000))
    exif = Image.Exif()
    exif[0x0112], exif[0x010F], exif[0x0110] = 6, "Acme", "Acme One"      # turned, and by which camera
    exif.get_ifd(0x8769).update({0x9003: "2026:05:04 03:02:01", 0xA434: "Acme 50mm"})                   # when, and its lens
    exif.get_ifd(0x8825).update({1: "N", 2: (12.0, 30.0, 0.0), 3: "E", 4: (77.0, 15.0, 0.0)})           # and where
    noise.save(place / "big.jpg", quality=97, exif=exif)
    noise.resize((200, 150)).save(place / "small.jpg", quality=60)
    before = {p.name: p.read_bytes() for p in place.iterdir()}
    plain, light = job([place], name="plain"), job([place], name="light", lighter=True)
    assert light["lighter"] == 1 and light["after"] < plain["after"] / 3 and light["before"] == plain["before"]
    assert {p.name: p.read_bytes() for p in place.iterdir()} == before
    with zipfile.ZipFile(light["done"][0]) as pack:
        copy = Image.open(io.BytesIO(pack.read("Photos/big.jpg")))
        assert copy.format == "JPEG" and max(copy.size) == 2560
        kept = copy.getexif()
        taken, where = kept.get_ifd(0x8769), kept.get_ifd(0x8825)
        # (one comparison: a Mac that drops some of it says which)
        assert [kept.get(0x0112), kept.get(0x010F), kept.get(0x0110)] + [taken.get(n) for n in (0x9003, 0xA434, 0xA002, 0xA003)] + [
            where.get(n) for n in (1, 2, 3, 4)] == [6, "Acme", "Acme One", "2026:05:04 03:02:01", "Acme 50mm", 2560, 1920,
                                                    "N", (12.0, 30.0, 0.0), "E", (77.0, 15.0, 0.0)]
        assert pack.read("Photos/small.jpg") == before["small.jpg"]


def test_a_lighter_iphone_photo_keeps_its_details(job, tmp_path):
    from PIL import Image
    exif = Image.Exif()
    exif[0x010F], exif[0x0110], exif[0x0132] = "Acme", "Acme One", "2026:05:04 03:02:01"
    noise = Image.frombytes("RGB", (400, 300), random.Random(4).randbytes(400 * 300 * 3)).resize((4000, 3000))
    noise.save(tmp_path / "big.jpg", quality=97, exif=exif)
    made = subprocess.run(["sips", "-s", "format", "heic", "-s", "formatOptions", "95", str(tmp_path / "big.jpg"), "--out", str(tmp_path / "big.heic")],
                          capture_output=True)
    if made.returncode or not (tmp_path / "big.heic").is_file():
        pytest.skip("this Mac can't write HEIC")

    def said(photo):
        lines = subprocess.run(["sips", "-g", "make", "-g", "model", "-g", "creation", str(photo)], capture_output=True, text=True, check=True).stdout
        return [line.strip() for line in lines.splitlines()[1:]]

    assert said(tmp_path / "big.heic") == ["make: Acme", "model: Acme One", "creation: 2026:05:04 03:02:01"]
    light = job([tmp_path / "big.heic"], name="light", lighter=True)
    assert light["lighter"] == 1
    with zipfile.ZipFile(light["done"][0]) as pack:
        (tmp_path / "copy.heic").write_bytes(pack.read("big.heic"))
    assert said(tmp_path / "copy.heic") == said(tmp_path / "big.heic")


def test_cancel_leaves_nothing(program, tmp_path):
    big = tmp_path / "big.bin"
    big.write_bytes(random.Random(3).randbytes(30_000_000))
    work = tmp_path / ".mint-compress-test"
    work.mkdir()
    process = subprocess.Popen([str(program), "--job"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    process.stdin.write((json.dumps({"act": "pack", "files": [str(big)], "folder": str(tmp_path), "work": str(work), "name": "Archive", "kind": "7z",
                                     "password": "", "each": 0, "lighter": False, "clean": True, "check": False}) + "\n").encode())
    process.stdin.flush()
    assert b"part" in process.stdout.readline()
    start = time.monotonic()
    process.stdin.close()
    process.wait(10)
    assert time.monotonic() - start < 3 and sorted(p.name for p in tmp_path.iterdir()) == ["big.bin"]


def test_names_are_written_like_everywhere_else(job, tmp_path):
    for n, form in enumerate(("NFC", "NFD")):
        (tmp_path / unicodedata.normalize(form, f"Zürich {n}.txt")).write_text("x")
    for kind in ("zip", "tar.gz"):
        made = job([tmp_path / "Zürich 0.txt", tmp_path / "Zürich 1.txt"], kind=kind)["done"][0]
        names = zipfile.ZipFile(made).namelist() if kind == "zip" else tarfile.open(made).getnames()
        assert sorted(names) == ["Zürich 0.txt", "Zürich 1.txt"]
        assert sorted(p.name for p in Path(job([made], "open")["done"][0]).iterdir()) == ["Zürich 0.txt", "Zürich 1.txt"]


def test_two_names_that_are_one_on_a_mac(job, tmp_path):
    with zipfile.ZipFile(tmp_path / "linux.zip", "w") as pack:
        names = ["Note.txt", "note.txt", "NOTE.txt", "other", "straße", "strasse", "σ", "ς", "ﬁ", "fi", "same"]
        for name in names:
            pack.writestr("d/" + name, name)
        with pytest.warns(UserWarning):
            pack.writestr("d/same", "again")
    opened = Path(job([tmp_path / "linux.zip"], "open")["done"][0])
    assert sorted(p.read_text() for p in opened.iterdir()) == sorted([*names, "again"])


def test_a_hard_link_goes_to_the_file_it_means(job, tmp_path):
    with tarfile.open(tmp_path / "linux.tar", "w") as pack:
        for name in ("d/Note", "d/note"):
            info = tarfile.TarInfo(name)
            info.size = len(name)
            pack.addfile(info, io.BytesIO(name.encode()))
        link = tarfile.TarInfo("d/link")
        link.type, link.linkname = tarfile.LNKTYPE, "d/note"
        pack.addfile(link)
    opened = Path(job([tmp_path / "linux.tar"], "open")["done"][0])
    assert (opened / "link").read_text() == "d/note" and len(list(opened.iterdir())) == 3


def test_a_part_only_a_mac_has_is_told(job, tmp_path):
    (tmp_path / "font").write_text("")
    subprocess.run(["/usr/bin/xattr", "-w", "com.apple.ResourceFork", "letters", str(tmp_path / "font")], check=True)
    assert job([tmp_path / "font"], check=True)["forks"] == 1       # then the app leaves the files where they are


def crc16(data):
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = crc >> 1 ^ (0xA001 if crc & 1 else 0)
    return crc


def rar(name, data):
    def block(*parts):
        body = b"".join(parts)
        size = bytes([len(body)])
        return struct.pack("<I", zlib.crc32(size + body)) + size + body

    def number(n):
        out = b""
        while n > 127:
            out, n = out + bytes([n & 127 | 128]), n >> 7
        return out + bytes([n])

    name = name.encode()
    return (b"Rar!\x1a\x07\x01\x00" + block(b"\x01\x00\x00") + block(b"\x02\x02", number(len(data)), b"\x04", number(len(data)), number(0o100644),
            struct.pack("<I", zlib.crc32(data)), b"\x00\x01", number(len(name)), name) + data + block(b"\x05\x00\x00"))


def cab(name, data):
    name = name.encode() + b"\x00"
    files, start = 44, 44 + 16 + len(name)
    return (struct.pack("<4sIIIIIBBHHHHH", b"MSCF", 0, start + 8 + len(data), 0, files, 0, 3, 1, 1, 1, 0, 0, 0) + struct.pack("<IHH", start, 1, 0)
            + struct.pack("<IIHHHH", len(data), 0, 0, 0x5A21, 0, 0x20) + name + struct.pack("<IHH", 0, len(data), len(data)) + data)


def lha(name, data):
    name = name.encode()
    head = b"-lh0-" + struct.pack("<IIIBB", len(data), len(data), 0x5A210000, 0x20, 0) + bytes([len(name)]) + name + struct.pack("<H", crc16(data))
    return bytes([len(head), sum(head) & 0xFF]) + head + data + b"\x00"


@pytest.mark.parametrize("make", [rar, cab, lha])
def test_rar_cab_and_lha(job, tmp_path, make):
    (tmp_path / f"old.{make.__name__}").write_bytes(make("letter.txt", b"dear Alex" * 9))
    opened = Path(job([tmp_path / f"old.{make.__name__}"], "open")["done"][0])
    assert opened.name == "letter.txt" and opened.read_bytes() == b"dear Alex" * 9


def test_a_packing_that_macos_cannot_read_is_not_called_damaged(job, tmp_path):
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as pack:
        pack.writestr("a.txt", "x" * 900)
    data = raw.getvalue().replace(b"\x00\x00\x08\x00", b"\x00\x00\x09\x00")            # Deflate64, what Windows makes of a very big file
    (tmp_path / "big.zip").write_bytes(data)
    assert "can't be opened here yet" in job([tmp_path / "big.zip"], "open")["error"]


@pytest.mark.parametrize("kind", ["zip", "locked", "lha", "7z", "tar.xz", "tar.gz", "tar.gz.001", "zip.001"])
def test_wrong_contents_are_never_opened_quietly(job, tmp_path, kind):
    data = random.Random(5).randbytes(5000)
    file = tmp_path / f"x.{kind.replace('locked', 'zip')}"
    if kind.endswith(".001"):
        (tmp_path / "a.bin").write_bytes(data)
        parts = job([tmp_path / "a.bin"], kind=kind[:-4], each=2000)["done"]
        assert len(parts) == 3 and Path(job([parts[0]], "open")["done"][0]).read_bytes() == data
        whole = bytearray(Path(parts[1]).read_bytes())
        whole[700] ^= 1
        Path(parts[1]).write_bytes(whole)
        assert "damaged" in job([parts[0]], "open")["error"]
        return
    if kind == "lha":
        file.write_bytes(lha("a.bin", data))
    else:
        (tmp_path / "a.bin").write_bytes(data)
        shutil.move(job([tmp_path / "a.bin"], kind=kind.replace("locked", "zip"), password="a" * (kind == "locked"))["done"][0], file)
    whole = bytearray(file.read_bytes())
    whole[2500] ^= 1
    file.write_bytes(whole)
    assert "damaged" in job([file], "open", password="a" * (kind == "locked"))["error"]


def test_what_came_in_meanwhile_is_told(program, tmp_path):
    """Files that change while they are packed: the app then leaves the folder where it is instead of putting it in the Trash."""
    place = tmp_path / "Busy"
    place.mkdir()
    (place / "big.bin").write_bytes(random.Random(3).randbytes(20_000_000))
    work = tmp_path / ".mint-compress-test"
    work.mkdir()
    process = subprocess.Popen([str(program), "--job"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    process.stdin.write((json.dumps({"act": "pack", "files": [str(place)], "folder": str(tmp_path), "work": str(work), "name": "Archive", "kind": "zip",
                                     "password": "", "each": 0, "lighter": False, "clean": True, "check": True}) + "\n").encode())
    process.stdin.flush()
    assert b"part" in process.stdout.readline()
    (place / "new.txt").write_text("new")
    said = json.loads(process.stdout.read().splitlines()[-1])
    process.wait(30)
    process.stdin.close()
    assert said["changed"] is True


def test_an_archive_that_stops_early_is_told(job, tmp_path):
    with tarfile.open(tmp_path / "all.tar", "w", format=tarfile.USTAR_FORMAT) as pack:
        for n in range(3):
            info = tarfile.TarInfo(f"{n}.txt")
            info.size = 600
            pack.addfile(info, io.BytesIO(b"x" * 600))
    whole = (tmp_path / "all.tar").read_bytes()
    assert job([tmp_path / "all.tar"], "open")["short"] is False
    (tmp_path / "cut.tar").write_bytes(whole[:3 * 512])                   # exactly after the first file
    assert job([tmp_path / "cut.tar"], "open")["short"] is True


def test_only_a_macs_own_leftovers_are_left_out(job, tmp_path):
    place = tmp_path / "P"
    (place / "__MACOSX").mkdir(parents=True)
    (place / "__MACOSX/real.txt").write_text("real")
    (place / "._draft.txt").write_text("a real one")
    (place / "._photo.jpg").write_bytes(b"\x00\x05\x16\x07" + b"\x00" * 40)
    (place / ".DS_Store").write_bytes(b"x")
    for kind in ("tar.gz", "7z", "zip"):
        made = job([place], kind=kind, check=True)["done"][0]
        assert tree(job([made], "open")["done"][0]) == {"__MACOSX": None, "__MACOSX/real.txt": b"real", "._draft.txt": b"a real one"}
    assert {n for n in zipfile.ZipFile(made).namelist() if n[-1] != "/"} == {"P/__MACOSX/real.txt", "P/._draft.txt"}
    with zipfile.ZipFile(tmp_path / "mac.zip", "w") as pack:
        pack.writestr("Q/a.txt", "a")
        pack.writestr("Q/._draft.txt", "a real one")
        pack.writestr("Q/.DS_Store", "x")
        pack.writestr("__MACOSX/Q/._a.txt", b"\x00\x05\x16\x07" + b"\x00" * 40)
    opened = Path(job([tmp_path / "mac.zip"], "open")["done"][0])
    assert opened.name == "Q" and {p.name for p in opened.iterdir()} == {"a.txt", "._draft.txt"}


def test_too_many_parts(job, tmp_path):
    (tmp_path / "a.bin").write_bytes(random.Random(1).randbytes(200_000))
    assert "too many parts" in job([tmp_path / "a.bin"], each=200)["error"]


def test_its_own_work_folder_is_never_in_it(job, folder):
    made = job([folder / "notes.txt", folder], folder=folder / "sub")["done"][0]
    assert not [n for n in zipfile.ZipFile(made).namelist() if "mint-compress" in n]


def test_what_the_window_decides(tmp_path):
    """Any parts of a set open the set; an archive never lands in a folder that is being packed; names that every computer takes."""
    for name in ("a.zip.001", "a.zip.002", "a.zip.003", "b.7z", "c.txt", "lone.zip.002"):
        (tmp_path / name).write_text("x")
    (tmp_path / "main.swift").write_text(r"""
import Foundation
let place = CommandLine.arguments[1]
func open(_ names: String...) -> String { Unpack.archives(names.map { place + "/" + $0 })?.map { ($0 as NSString).lastPathComponent }.joined(separator: " ") ?? "pack" }
print(open("a.zip.003", "a.zip.001", "a.zip.002"), open("a.zip.002", "b.7z"), open("b.7z", "c.txt"), open("lone.zip.002"), open(), separator: "|")
print(Pack.outside("/u/A/sub", ["/u/A/sub/x.txt", "/u/A"]), Pack.outside("/u/D", ["/u/D/x"]), Pack.outside("/u/D", ["/u/D", "/u"]), Pack.outside("/u/AB", ["/u/A"]), separator: "|")
print(Pack.fit("..a/b:c "), Pack.fit("..."), Pack.fit(String(repeating: "ü", count: 300)).utf8.count, separator: "|")
""")
    done = subprocess.run(["xcrun", "swiftc", "-swift-version", "5", "-Onone", "-target", "arm64-apple-macos14.2", str(tmp_path / "main.swift"),
                           *(str(APP / f"Sources/{n}.swift") for n in ("Archive", "Pack", "Unpack")), "-o", str(tmp_path / "decide")], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-3000:]
    said = subprocess.run([str(tmp_path / "decide"), str(tmp_path)], capture_output=True, text=True).stdout.splitlines()
    assert said == ["a.zip.001|a.zip.001 b.7z|pack|pack|pack", "/u|/u/D|/|/u/AB", "a-b-c|Archive|200"]


def make_tar(path, *entries):
    """(name, contents) is a file, (name, None) a folder, (name, "->goal") a hard link."""
    with tarfile.open(path, "w") as pack:
        for name, data in entries:
            info = tarfile.TarInfo(name)
            if data is None:
                info.type, info.mode = tarfile.DIRTYPE, 0o755
            elif data.startswith("->"):
                info.type, info.linkname = tarfile.LNKTYPE, data[2:]
            else:
                info.size = len(data)
            pack.addfile(info, io.BytesIO((data or "").encode()))
    return path


def test_a_folder_never_takes_the_place_of_a_file(job, tmp_path):
    made = make_tar(tmp_path / "a.tar", ("x/Data", "one"), ("x/data", None), ("x/data/inner", "two"), ("x/link", "->x/data/inner"), ("x/DATA/more", "three"))
    opened = Path(job([made], "open")["done"][0])
    assert tree(opened) == {"Data": b"one", "data 2": None, "data 2/inner": b"two", "data 2/more": b"three", "link": b"two"} \
        or sorted(p.read_text() for p in opened.rglob("*") if p.is_file()) == ["one", "three", "two", "two"]
    made = make_tar(tmp_path / "b.tar", ("x/Data", "one"), ("x/data/inner", "two"))
    assert sorted(p.read_text() for p in Path(job([made], "open")["done"][0]).rglob("*") if p.is_file()) == ["one", "two"]
    made = make_tar(tmp_path / "c.tar", ("y/Dir", None), ("y/Dir/a", "1"), ("y/dir/b", "2"))        # two folders that are one here: together
    assert set(tree(job([made], "open")["done"][0])) == {"Dir", "Dir/a", "Dir/b"}


def test_a_forgotten_part_never_joins_a_new_set(job, folder, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "archive.tar.xz.003").write_text("of another set")
    made = job([folder], kind="tar.xz", each=200_000, check=True)["done"]
    assert [Path(p).name for p in made] == ["Archive 2.tar.xz.001", "Archive 2.tar.xz.002"]
    assert tree(job([made[0]], "open")["done"][0]) == without_junk(folder)


def test_what_a_mac_cannot_keep_is_told(job, tmp_path):
    with tarfile.open(tmp_path / "odd.tar", "w") as pack:
        pipe = tarfile.TarInfo("d/pipe")
        pipe.type = tarfile.FIFOTYPE
        pack.addfile(pipe)
        pack.addfile(tarfile.TarInfo("d/file"))
    assert job([tmp_path / "odd.tar"], "open")["left"] == 1


def test_a_zip_without_its_end_is_told(job, folder, tmp_path):
    whole = Path(job([folder], name="Trip")["done"][0])
    assert job([whole], "open")["short"] is False
    (tmp_path / "cut.zip").write_bytes(whole.read_bytes()[:-60])
    said = job([tmp_path / "cut.zip"], "open")
    assert "error" in said or said["short"] is True


def test_a_small_disk(job, tmp_path):
    image, place = tmp_path / "small.dmg", tmp_path / "small"
    made = subprocess.run(["/usr/bin/hdiutil", "create", "-size", "20m", "-fs", "APFS", "-volname", "small", str(image)], capture_output=True)
    if made.returncode or subprocess.run(["/usr/bin/hdiutil", "attach", "-nobrowse", "-mountpoint", str(place), str(image)], capture_output=True).returncode:
        pytest.skip("no disk image here")
    try:
        with zipfile.ZipFile(tmp_path / "little.zip", "w", zipfile.ZIP_DEFLATED) as pack:
            pack.writestr("a.txt", "small")
        with zipfile.ZipFile(tmp_path / "bomb.zip", "w", zipfile.ZIP_DEFLATED) as pack:
            pack.writestr("bomb", b"bomb" * 10_000_000)
        assert Path(job([tmp_path / "little.zip"], "open", folder=place)["done"][0]).read_text() == "small"
        (tmp_path / "big.bin").write_bytes(random.Random(8).randbytes(40_000_000))
        assert "enough free space" in job([tmp_path / "bomb.zip"], "open", folder=place)["error"]     # (APFS itself says nothing)
        for kind in ("zip", "7z"):
            assert "full" in job([tmp_path / "big.bin"], kind=kind, folder=place)["error"]
        assert "full" in job([tmp_path / "big.bin"], each=5_000_000, folder=place)["error"]
        assert [p.name for p in place.iterdir() if p.name[0] != "."] == ["a.txt"]
    finally:
        subprocess.run(["/usr/bin/hdiutil", "detach", "-force", str(place)], capture_output=True)


def test_a_cut_zip_with_a_zip_in_it(job, tmp_path):
    """The end of the inner one must not pass for the end of the outer one."""
    place = tmp_path / "Work"
    place.mkdir()
    (place / "a.txt").write_text("first")
    with zipfile.ZipFile(place / "b.docx", "w", zipfile.ZIP_DEFLATED) as inner:
        inner.writestr("word/document.xml", random.Random(1).randbytes(3000))
    (place / "c.bin").write_bytes(random.Random(2).randbytes(40_000))
    whole = Path(job([place])["done"][0])
    assert job([whole], "open")["short"] is False
    data = whole.read_bytes()
    after = data.index(b"Work/c.bin") - 30
    for cut in (after, after + 100, after + 15_000):
        (tmp_path / "cut.zip").write_bytes(data[:cut])
        said = job([tmp_path / "cut.zip"], "open")
        assert "damaged" in said.get("error", "") or (said["short"] and (Path(said["done"][0]) / "a.txt").exists()), cut
    (tmp_path / "front.zip").write_bytes(b"#!/bin/sh\nexit\n" + data)          # one that opens itself: good
    (tmp_path / "back.zip").write_bytes(data + b"\0" * 600)                     # some room at the end: good too
    for name in ("front.zip", "back.zip"):
        said = job([tmp_path / name], "open")
        assert said.get("short") is False and tree(said["done"][0]) == tree(place), name


def test_a_folder_too_deep_for_a_mac(job, tmp_path):
    long = "/".join(["d" * 100] * 10) + "/"
    for more, fits in ((1020 - len(long), True), (1021 - len(long), False), (90, False)):
        made = make_tar(tmp_path / "deep.tar", (long + "x" * more, "x" * 9_000_000))
        said = job([made], "open")
        assert ("done" in said) if fits else ("deep" in said["error"]), more


def test_lighter_copies_need_only_their_own_room(job, tmp_path):
    from PIL import Image
    image, place, photos = tmp_path / "small.dmg", tmp_path / "small", tmp_path / "Photos"
    photos.mkdir()
    noise = Image.frombytes("RGB", (300, 300), random.Random(2).randbytes(270_000)).resize((3000, 3000))
    for n in range(8):
        noise.save(photos / f"{n}.jpg", quality=97)
    size = sum(p.stat().st_size for p in photos.iterdir())
    made = subprocess.run(["/usr/bin/hdiutil", "create", "-size", f"{int(size * 1.6 / 1e6)}m", "-fs", "APFS", "-volname", "small", str(image)], capture_output=True)
    if made.returncode or subprocess.run(["/usr/bin/hdiutil", "attach", "-nobrowse", "-mountpoint", str(place), str(image)], capture_output=True).returncode:
        pytest.skip("no disk image here")
    try:
        assert job([photos], folder=place, lighter=True)["lighter"] == 8
    finally:
        subprocess.run(["/usr/bin/hdiutil", "detach", "-force", str(place)], capture_output=True)
