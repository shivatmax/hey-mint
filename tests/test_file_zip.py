# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""File worker: Keka-style zip (no macOS junk, UTF-8 names, links, permissions, stored vs deflated), unzip that
skips the same junk and never lets a link point outside what was unzipped, chain messages, and the hardening of
the tools the worker starts (a Stop can't leave one running, a timeout kills the whole group)."""
import os
import stat
import time
import zipfile
from pathlib import Path

import pytest

try:
    from mint.tools import file_ops, file_worker
except ImportError:                       # the private layout
    from mint import file_ops, file_worker

JUNK = [".DS_Store", "._x", "__MACOSX/x", ".Spotlight-V100/store", ".fseventsd/log", ".Trashes/501",
        ".TemporaryItems/t", "Icon\r", ".localized"]


def _run(op, paths, params=None, timeout=120):
    result = file_ops.run(op, [Path(p) for p in paths], params).wait(timeout)
    assert result is not None, "the worker never answered"
    return result


def _tree(root: Path) -> Path:
    """A folder with real files, junk at the top and deeper, a non-ASCII name."""
    (root / "sub" / "deep").mkdir(parents=True)
    (root / "a.txt").write_text("alpha " * 200)
    (root / "sub" / "b.txt").write_text("beta")
    (root / "sub" / "deep" / "résumé 日本.txt").write_text("c")
    for base in (root, root / "sub", root / "sub" / "deep"):
        for name in JUNK:
            target = base / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("junk")
    return root


def _names(archive) -> list[str]:
    return zipfile.ZipFile(archive).namelist()


# --- zip ---------------------------------------------------------------------------------------------------------

def test_zip_skips_macos_junk_at_every_depth(tmp_path):
    folder = _tree(tmp_path / "Project")
    r = _run("zip", [folder])
    assert r["ok"], r
    names = _names(r["outputs"][0])
    assert names, names
    for n in names:
        parts = n.rstrip("/").split("/")
        assert not any(p in file_worker.JUNK_NAMES or p.startswith("._") for p in parts), n
    assert {"Project/a.txt", "Project/sub/b.txt", "Project/sub/deep/résumé 日本.txt"} <= set(names)


def test_zip_of_several_selected_things_skips_junk_too(tmp_path):
    a = tmp_path / "one.txt"
    a.write_text("1")
    ds = tmp_path / ".DS_Store"
    ds.write_text("junk")
    folder = _tree(tmp_path / "F")
    r = _run("zip", [a, ds, folder])
    assert r["ok"], r
    names = _names(r["outputs"][0])
    assert "one.txt" in names and ".DS_Store" not in names and not [n for n in names if "__MACOSX" in n]


def test_a_single_folder_keeps_the_folder_as_the_top_entry(tmp_path):
    folder = tmp_path / "Photos"
    (folder / "x").mkdir(parents=True)
    (folder / "x" / "p.txt").write_text("p")
    (folder / "empty").mkdir()
    names = _names(_run("zip", [folder])["outputs"][0])
    assert names[0] == "Photos/" and {n.split("/")[0] for n in names} == {"Photos"}
    assert "Photos/empty/" in names                        # empty folders survive


def test_zip_names_are_utf8_and_flagged(tmp_path):
    f = tmp_path / "café 日本.txt"
    f.write_text("x")
    z = zipfile.ZipFile(_run("zip", [f])["outputs"][0])
    info = z.infolist()[0]
    assert info.filename == "café 日本.txt" and info.flag_bits & 0x800


def test_zip_keeps_permissions_and_stored_vs_deflated(tmp_path):
    folder = tmp_path / "D"
    folder.mkdir()
    script = folder / "run.sh"
    script.write_text("echo hi\n" * 500)
    script.chmod(0o755)
    (folder / "photo.jpg").write_bytes(os.urandom(2000))
    (folder / "doc.pdf").write_text("pdf " * 500)
    z = zipfile.ZipFile(_run("zip", [folder])["outputs"][0])
    info = {i.filename: i for i in z.infolist()}
    assert stat.S_IMODE(info["D/run.sh"].external_attr >> 16) == 0o755
    assert info["D/run.sh"].compress_type == zipfile.ZIP_DEFLATED
    assert info["D/photo.jpg"].compress_type == zipfile.ZIP_STORED
    assert info["D/doc.pdf"].compress_type == zipfile.ZIP_DEFLATED          # pdfs often compress
    assert z.read("D/run.sh") == script.read_bytes()


def test_zip_stores_a_link_that_stays_inside_as_a_link(tmp_path):
    folder = tmp_path / "L"
    folder.mkdir()
    (folder / "real.txt").write_text("real")
    os.symlink("real.txt", folder / "alias")
    z = zipfile.ZipFile(_run("zip", [folder])["outputs"][0])
    info = z.getinfo("L/alias")
    assert stat.S_ISLNK(info.external_attr >> 16) and z.read("L/alias") == b"real.txt"


def test_zip_never_follows_a_link_that_points_outside(tmp_path):
    secret = tmp_path / "private.txt"
    secret.write_text("the real content")
    folder = tmp_path / "L"
    folder.mkdir()
    os.symlink(secret, folder / "ext")
    os.symlink(tmp_path, folder / "home")                  # a whole folder, too
    z = zipfile.ZipFile(_run("zip", [folder])["outputs"][0])
    info = z.getinfo("L/ext")
    assert stat.S_ISLNK(info.external_attr >> 16) and z.read("L/ext") == str(secret).encode()
    assert b"the real content" not in b"".join(z.read(n) for n in z.namelist() if not n.endswith("/"))
    assert stat.S_ISLNK(z.getinfo("L/home").external_attr >> 16) and not any(n.startswith("L/home/") for n in z.namelist())


def test_zip_of_a_selected_folder_alias_zips_its_contents_under_the_links_name(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "a.txt").write_text("alpha")
    os.symlink(real, tmp_path / "Alias")
    z = zipfile.ZipFile(_run("zip", [tmp_path / "Alias"])["outputs"][0])
    assert z.read("Alias/a.txt") == b"alpha" and not stat.S_ISLNK(z.getinfo("Alias/a.txt").external_attr >> 16)


def test_zip_of_a_selected_file_alias_zips_the_file(tmp_path):
    target = tmp_path / "t.txt"
    target.write_text("x")
    os.symlink(target, tmp_path / "alias")
    z = zipfile.ZipFile(_run("zip", [tmp_path / "alias"])["outputs"][0])
    assert z.read("alias") == b"x"


def test_an_archive_of_only_a_link_says_so(tmp_path):
    folder = tmp_path / "F"
    folder.mkdir()
    os.symlink("/etc/hosts", folder / "only")
    r = _run("zip", [folder])
    assert r["ok"] and "only a link" in r["message"]


def test_zip_survives_a_link_loop(tmp_path):
    folder = tmp_path / "Loop"
    (folder / "d").mkdir(parents=True)
    (folder / "d" / "f.txt").write_text("f")
    os.symlink("..", folder / "d" / "up")                  # stays inside: stored as a link, not followed
    out = tmp_path / "o"
    out.mkdir()
    os.symlink(tmp_path, folder / "d" / "home")            # outside and an ancestor: must not recurse forever
    r = _run("zip", [folder], timeout=30)
    assert r["ok"], r
    assert len(_names(r["outputs"][0])) < 200


def test_zip_reports_an_unreadable_file_and_keeps_the_rest(tmp_path):
    folder = tmp_path / "U"
    folder.mkdir()
    (folder / "ok.txt").write_text("ok")
    locked = folder / "locked.txt"
    locked.write_text("secret")
    locked.chmod(0)
    try:
        r = _run("zip", [folder])
    finally:
        locked.chmod(0o644)
    assert r["ok"] and "locked.txt" in r["message"] and "left out" in r["message"], r
    names = _names(r["outputs"][0])
    assert "U/ok.txt" in names and "U/locked.txt" not in names


def test_zip_reports_progress_by_bytes(tmp_path):
    folder = tmp_path / "P"
    folder.mkdir()
    for i in range(3):
        (folder / f"f{i}.bin").write_bytes(os.urandom(300_000))
    steps = []
    job = file_ops.Job("zip", [folder])
    job.start(on_step=lambda text, done, total: steps.append((done, total)))
    assert job.wait(60)["ok"]
    totals = {t for _d, t in steps if t}
    assert totals == {900_000} and max(d for d, _t in steps) >= 600_000


def test_zip_of_only_junk_says_so(tmp_path):
    ds = tmp_path / ".DS_Store"
    ds.write_text("x")
    r = _run("zip", [ds])
    assert not r["ok"] and "nothing" in r["error"].lower()


# --- unzip -------------------------------------------------------------------------------------------------------

def _archive(path: Path, entries: dict, links: dict | None = None) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)
        for name, target in (links or {}).items():
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o755) << 16
            z.writestr(info, target)
    return path


def _files(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*"))


def test_unzip_skips_macos_junk(tmp_path):
    box = tmp_path / "dl"
    box.mkdir()
    z = _archive(box / "pack.zip", {"keep.txt": "k", "__MACOSX/._keep.txt": "junk", "._other": "junk",
                                   "d/._z": "junk", "d/z.txt": "z", "d/.DS_Store": "junk",
                                   "__MACOSX/d/._z.txt": "junk"})
    r = _run("unzip", [z])
    assert r["ok"], r
    out = Path(r["outputs"][0])
    assert _files(out) == ["d", "d/z.txt", "keep.txt"], _files(out)


def test_unzip_a_single_folder_without_junk_beside_it(tmp_path):
    box = tmp_path / "dl"
    box.mkdir()
    z = _archive(box / "one.zip", {"Top/a.txt": "a", "Top/._a.txt": "j", "__MACOSX/Top/._a.txt": "j"})
    r = _run("unzip", [z])
    out = Path(r["outputs"][0])
    assert out.name == "Top" and _files(out) == ["a.txt"]


def test_unzip_does_not_let_a_link_climb_out_of_the_unwrapped_folder(tmp_path):
    box = tmp_path / "dl"
    box.mkdir()
    z = _archive(box / "pkg.zip", {"pkg/f.txt": "f"}, {"pkg/up": ".."})
    r = _run("unzip", [z])
    assert r["ok"], r
    pkg = Path(r["outputs"][0])
    assert pkg.name == "pkg" and not os.path.lexists(pkg / "up"), _files(pkg)
    assert "link" in r["message"]


def test_unzip_drops_a_top_level_link(tmp_path):
    box = tmp_path / "dl"
    box.mkdir()
    z = _archive(box / "a.zip", {}, {"a": "."})
    r = _run("unzip", [z])
    for p in box.iterdir():
        assert not p.is_symlink(), p
    assert r["ok"] is False or not r["outputs"] or not Path(r["outputs"][0]).is_symlink()


def test_unzip_keeps_a_link_that_stays_inside(tmp_path):
    box = tmp_path / "dl"
    box.mkdir()
    z = _archive(box / "ok.zip", {"p/real.txt": "r", "p/sub/x.txt": "x"}, {"p/alias": "real.txt", "p/sub/back": "../real.txt"})
    out = Path(_run("unzip", [z])["outputs"][0])
    assert (out / "alias").is_symlink() and (out / "sub" / "back").is_symlink()


# --- chains ------------------------------------------------------------------------------------------------------

def _photo(path: Path, size=(1600, 1200)) -> Path:
    from PIL import Image
    image = Image.new("RGB", size)
    pixels = image.load()
    for x in range(0, size[0], 2):
        for y in range(0, size[1], 2):
            pixels[x, y] = ((x * 7) % 256, (y * 3) % 256, (x * y) % 256)
    image.save(path, quality=95)
    return path


def test_a_chain_that_makes_no_files_says_what_happened(tmp_path):
    small = tmp_path / "small.jpg"
    from PIL import Image
    Image.new("RGB", (20, 20)).save(small)
    steps = [{"op": "compress", "params": {"target": 5 * 1024 * 1024}}]
    r = _run("chain", [small], {"steps": steps})
    assert r["ok"] and r["outputs"] == []
    assert "Saved 0" not in r["message"] and "already under" in r["message"].lower(), r["message"]


def test_a_chain_over_several_folders_with_no_files_joins_the_messages(tmp_path):
    paths = []
    from PIL import Image
    for name in ("x", "y"):
        (tmp_path / name).mkdir()
        p = tmp_path / name / f"{name}.jpg"
        Image.new("RGB", (20, 20)).save(p)
        paths.append(p)
    steps = [{"op": "compress", "params": {"target": 5 * 1024 * 1024}}]
    r = _run("chain", paths, {"steps": steps})
    assert r["ok"] and r["outputs"] == [] and "Saved 0" not in r["message"], r["message"]


def test_a_chain_over_several_folders_says_one_file_in_the_singular(tmp_path):
    from PIL import Image
    (tmp_path / "x").mkdir()
    (tmp_path / "y").mkdir()
    small = tmp_path / "x" / "small.jpg"
    Image.new("RGB", (20, 20)).save(small)
    big = _photo(tmp_path / "y" / "big.jpg")
    steps = [{"op": "compress", "params": {"target": 200 * 1024}}]
    r = _run("chain", [small, big], {"steps": steps})
    assert r["ok"] and len(r["outputs"]) == 1, r
    assert "1 file," in r["message"] and "1 files" not in r["message"], r["message"]


# --- the tools the worker starts ---------------------------------------------------------------------------------

def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def _gone(pid: int, wait: float = 3.0) -> bool:
    end = time.time() + wait
    while time.time() < end:
        if not _alive(pid):
            return True
        time.sleep(0.05)
    return not _alive(pid)


def test_watched_kills_the_tool_when_the_line_handler_raises(tmp_path):
    pidfile = tmp_path / "pid"

    def boom(_line):
        raise RuntimeError("handler broke")
    with pytest.raises(RuntimeError):
        file_worker._watched(["sh", "-c", f"echo $$ > {pidfile}; echo a; sleep 30"], boom, "tool")
    assert _gone(int(pidfile.read_text())), "the tool kept running"
    assert not file_worker._CHILDREN


def test_watched_started_after_a_stop_does_not_run(tmp_path):
    file_worker._STOPPING.set()
    try:
        started = time.time()
        with pytest.raises(file_worker.Problem):
            file_worker._watched(["sleep", "30"], lambda _l: None, "tool")
        assert time.time() - started < 10
    finally:
        file_worker._STOPPING.clear()
    assert not file_worker._CHILDREN


def test_run_timeout_kills_the_whole_group(tmp_path):
    pidfile = tmp_path / "pid"
    with pytest.raises(file_worker.Problem):
        file_worker.run(["sh", "-c", f"sleep 30 & echo $! > {pidfile}; wait"], "tool", timeout=1)
    assert _gone(int(pidfile.read_text())), "the child of the tool kept running"
    assert not file_worker._CHILDREN


def test_run_still_returns_output_and_errors(tmp_path):
    done = file_worker.run(["sh", "-c", "echo hi"], "tool")
    assert done.stdout.strip() == "hi"
    with pytest.raises(file_worker.Problem, match="failed: nope"):
        file_worker.run(["sh", "-c", "echo nope >&2; exit 3"], "tool")


@pytest.mark.parametrize("stream", ["1", "2"])
def test_output_on_either_stream_counts_as_life(monkeypatch, stream):
    monkeypatch.setattr(file_worker, "STALL", 1.5)
    code, _errors = file_worker._watched(
        ["sh", "-c", f"for i in 1 2 3 4 5 6 7; do echo tick >&{stream}; sleep 0.4; done"], lambda _l: None, "tool")
    assert code == 0


# --- unzip bombs --------------------------------------------------------------------------------------------------

def test_unzip_refuses_too_many_entries(tmp_path, monkeypatch):
    archive = _archive(tmp_path / "many.zip", {f"f{i}.txt": "x" for i in range(6)})
    monkeypatch.setattr(file_worker, "MAX_ENTRIES", 5)
    with pytest.raises(file_worker.Problem, match="entries"):
        file_worker.op_unzip([archive], {})
    assert not [p for p in tmp_path.iterdir() if p.name != "many.zip"]


def test_unzip_refuses_what_could_never_fit(tmp_path, monkeypatch):
    archive = _archive(tmp_path / "big.zip", {"a.bin": "x" * 5000})
    monkeypatch.setattr(file_worker, "BIG_UNZIP", 1000)
    monkeypatch.setattr(file_worker.shutil, "disk_usage", lambda p: __import__("types").SimpleNamespace(free=100))      # free: 100 bytes
    with pytest.raises(file_worker.Problem, match="too big"):
        file_worker.op_unzip([archive], {})


def test_unzip_of_a_big_archive_that_fits_goes_ahead(tmp_path, monkeypatch):
    archive = _archive(tmp_path / "ok.zip", {"a.bin": "x" * 5000})
    monkeypatch.setattr(file_worker, "BIG_UNZIP", 1000)                                  # big, but lots of room
    result = file_worker.op_unzip([archive], {})
    assert result["ok"]


def test_extraction_survives_a_chatty_stderr(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    file_worker._extract_watched(["sh", "-c", "head -c 300000 /dev/zero | tr '\\0' x >&2"], out, 10**9)


def test_extraction_has_an_overall_timeout(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(file_worker.Problem, match="too long"):
        file_worker._extract_watched(["sleep", "30"], out, 10**9, timeout=1)
    assert not file_worker._CHILDREN


def test_the_entry_cap_allows_big_trees():
    assert file_worker.MAX_ENTRIES >= 1_000_000


def test_extraction_stops_when_it_grows_past_what_the_header_said(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(file_worker.Problem, match="more than"):
        file_worker._extract_watched(["sh", "-c", f"head -c 4000000 /dev/zero > {out}/f; sleep 5"], out, 1000)
    assert not file_worker._CHILDREN


# --- AI ops and private files ---------------------------------------------------------------------------------------

def _safe():
    try:
        from mint.core import safe_paths
    except ImportError:
        from mint import safe_paths
    return safe_paths


@pytest.mark.parametrize("op", ["op_summarize", "op_translate", "op_tables"])
def test_ai_ops_refuse_private_files(tmp_path, monkeypatch, op):
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    notes = home / ".ssh" / "notes.txt"
    notes.write_text("a long enough text " * 10)
    monkeypatch.setattr(_safe(), "HOME", home)
    monkeypatch.setattr(_safe(), "_ROOTS", (home, tmp_path))
    plain_env = tmp_path / ".env"
    plain_env.write_text("API_KEY=abc " * 10)
    for path in (notes, plain_env):
        with pytest.raises(file_worker.Problem, match="looks private"):
            getattr(file_worker, op)([path], {"language": "French"})


def test_local_ops_still_work_on_private_looking_files(tmp_path):
    secret = tmp_path / ".env"
    secret.write_text("A=1")
    r = _run("zip", [secret])
    assert r["ok"]


@pytest.mark.parametrize("name", ["Scan 2024-01-15 12-30-45.pdf", "1733400000000.pdf", "Invoice 20241205123456.pdf",
                                  "bypass=1.txt", "token=2.txt", "password: notes.txt"])
def test_ordinary_names_are_not_private(tmp_path, name):
    folder = tmp_path / "2024-01-15 12-30-45"
    folder.mkdir()
    file_worker._not_private([folder / name, tmp_path / name])


@pytest.mark.parametrize("name", [".env", ".env.local", "id_rsa", "id_ed25519.pub", "server.pem", "my.key", "cert.p12",
                                  "credentials.json", "Login.keychain-db", "secrets.yaml"])
def test_secret_file_names_are_private(tmp_path, name):
    with pytest.raises(file_worker.Problem, match="looks private"):
        file_worker._not_private([tmp_path / name])


# --- round 4: aliases, caps, throttle ------------------------------------------------------------------------------------

@pytest.mark.parametrize("target", ["/", "ANCESTOR", "HOME", "/Volumes/Backup"])
def test_an_alias_to_a_huge_place_is_refused(tmp_path, monkeypatch, target):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(file_worker.Path, "home", classmethod(lambda cls: home))
    path = Path(str(home) if target == "HOME" else str(home.resolve().parent) if target == "ANCESTOR" else target)
    why = file_worker._alias_refusal(path)
    assert why and "zip the folder itself instead" in why
    if target == "HOME":
        os.symlink(home, tmp_path / "Alias")
        with pytest.raises(file_worker.Problem, match="That alias points at"):
            file_worker.op_zip([tmp_path / "Alias"], {})


def test_an_alias_to_the_secret_folders_is_refused(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    (home / ".ssh" / "id_rsa").write_text("key")
    monkeypatch.setattr(file_worker.Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(_safe(), "HOME", home)
    monkeypatch.setattr(_safe(), "_ROOTS", (home, tmp_path))
    os.symlink(home / ".ssh", tmp_path / "keys")
    with pytest.raises(file_worker.Problem, match="That alias points at"):
        file_worker.op_zip([tmp_path / "keys"], {})
    assert file_worker._alias_refusal(tmp_path / "plain") == ""


def test_zip_refuses_too_many_entries_and_too_many_bytes(tmp_path, monkeypatch):
    folder = tmp_path / "F"
    folder.mkdir()
    for i in range(5):
        (folder / f"{i}.txt").write_text("x" * 200)
    monkeypatch.setattr(file_worker, "MAX_ZIP_ENTRIES", 3)
    with pytest.raises(file_worker.Problem, match="entries"):
        file_worker.op_zip([folder], {})
    monkeypatch.setattr(file_worker, "MAX_ZIP_ENTRIES", 1_000_000)
    monkeypatch.setattr(file_worker.shutil, "disk_usage", lambda p: __import__("types").SimpleNamespace(free=10))
    with pytest.raises(file_worker.Problem, match="too big"):
        file_worker.op_zip([folder], {})


def test_the_size_count_stops_early_and_is_throttled(tmp_path):
    for i in range(50):
        (tmp_path / f"{i}.bin").write_bytes(b"x" * 1000)
    assert file_worker._size_capped(tmp_path, 3000) > 3000
    assert file_worker._size_capped(tmp_path, 10**9) == 50_000
    assert file_worker.SIZE_EVERY >= 2


def test_a_fast_extraction_past_its_size_is_still_caught(tmp_path):
    """The size is looked at while it runs and once more when it ends: an archive that lies about its size and
    unpacks in under a look's interval is not let through."""
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(file_worker.Problem):
        file_worker._extract_watched(["sh", "-c", f"head -c 4000000 /dev/zero > {out}/f"], out, 1000)


@pytest.mark.parametrize("target", ["/etc", "/usr", "/System", "/Library", "/Applications", "/private"])
def test_an_alias_to_a_system_folder_is_refused(target):
    assert file_worker._alias_refusal(Path(target))
