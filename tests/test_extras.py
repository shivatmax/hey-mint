# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The video add-on (mint/core/extras.py): yt-dlp, Deno and ffmpeg are not in the app; the first download fetches
them once with pip, says so in plain words, and never uses a half-finished install. Offline: pip is replaced by a
small script that writes the package (or fails like pip does with no internet)."""
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

try:
    from mint.core import extras
    from mint.tools import video_download as vd
except ImportError:
    from mint import extras
    from mint import video_download as vd

REAL_ENSURE = extras.ensure          # conftest replaces extras.ensure with a no-op in every test
ROOT = Path(__file__).resolve().parent.parent

FAKE_PIP = textwrap.dedent("""
    import os, sys
    args = sys.argv[1:]
    target = args[args.index("--target") + 1]
    if os.environ.get("FAKE_PIP_FAIL"):
        sys.stderr.write("ERROR: Could not find a version that satisfies the requirement yt-dlp (from versions: none)\\n")
        sys.exit(1)
    os.makedirs(os.path.join(target, "{module}"), exist_ok=True)
    open(os.path.join(target, "{module}", "__init__.py"), "w").write("VERSION = 1\\n")
    open(os.path.join(target, "pip-args.txt"), "w").write("\\n".join(args))
""")


@pytest.fixture
def pack(tmp_path, monkeypatch):
    module = f"mint_test_addon_{os.getpid()}_{time.monotonic_ns()}"
    script = tmp_path / "fake_pip.py"
    script.write_text(FAKE_PIP.replace("{module}", module))
    monkeypatch.setattr(extras, "_pip", lambda p: ([sys.executable, str(script)], dict(os.environ)))
    before = list(sys.path)
    yield extras.Pack("testpack", "the test add-on", ("some-package>=1",), (module,), 5, 10)
    sys.path[:] = before
    sys.modules.pop(module, None)


def test_the_first_use_fetches_it_once_and_says_so(pack):
    heard = []
    assert not extras.ready(pack)
    assert REAL_ENSURE(pack, heard.append) is True
    assert heard == ["Getting the test add-on (one time, about 5 megabytes)"]
    folder = extras.folder(pack)
    assert (folder / ".complete").is_file() and not (folder.parent / ".testpack-partial").exists()
    assert folder.parent.name == f"py{sys.version_info.major}.{sys.version_info.minor}"   # libraries are per Python
    args = (folder / "pip-args.txt").read_text().split("\n")
    assert args[0] == "install" and "--only-binary=:all:" in args and args[-1] == "some-package>=1"
    assert __import__(pack.modules[0]).VERSION == 1
    assert sys.path[-1] == str(folder)                       # last: the app's own libraries come first
    heard.clear()
    assert REAL_ENSURE(pack, heard.append) is False and heard == []   # there now: nothing fetched, nothing said


def test_a_failed_fetch_says_why_and_leaves_nothing(pack, monkeypatch):
    monkeypatch.setenv("FAKE_PIP_FAIL", "1")
    with pytest.raises(extras.Unavailable) as failed:
        REAL_ENSURE(pack)
    assert "is the Mac online" in str(failed.value) and "test add-on" in str(failed.value)
    root = extras.root()
    assert not extras.folder(pack).exists() and not (root / ".testpack-partial").exists()


def test_a_half_finished_folder_is_never_used(pack):
    folder = extras.folder(pack)
    (folder / pack.modules[0]).mkdir(parents=True)
    (folder / pack.modules[0] / "__init__.py").write_text("")
    assert not extras.ready(pack)                            # no .complete: not on sys.path
    assert str(folder) not in sys.path


def test_a_download_with_no_addon_and_no_internet_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(vd, "SYNC_WAIT", 5)
    monkeypatch.setattr(vd, "FOLDER", tmp_path)
    monkeypatch.setattr(vd, "_notify", lambda text: None)

    def offline(pack, say=None):
        say("Getting the video add-on (one time, about 75 megabytes)")
        raise extras.Unavailable("couldn't download the video add-on (about 75 MB) - is the Mac online? "
                                 "Ask again once it is")
    monkeypatch.setattr(extras, "ensure", offline)
    tried = []
    monkeypatch.setattr(vd, "_ytdlp_fetch", lambda *a, **k: tried.append(a))
    monkeypatch.setattr(vd, "sniff", lambda *a, **k: tried.append(a))
    reply = vd.download_video({"url": "https://www.youtube.com/watch?v=abc"})
    assert reply.startswith("FAILED: not downloaded - couldn't download the video add-on")
    assert "is the Mac online" in reply and not tried       # no page opened, nothing half-tried


def test_the_saved_command_finds_the_addon(tmp_path, monkeypatch):
    folder = extras.folder(extras.VIDEO)
    folder.mkdir(parents=True)
    (folder / ".complete").write_text("{}")
    video = tmp_path / "Talk.mp4"
    video.write_bytes(b"x")
    text = vd.write_script(video, "https://cdn.example.com/a.m3u8", {}).read_text()
    assert f"export PYTHONPATH={folder}" in text or f"export PYTHONPATH='{folder}'" in text
    assert "-m yt_dlp" in text


def test_pythons_own_pip_wheel_runs_without_pip_installed():
    """The app's Python has no pip (packaging/build_app.sh removes it) but keeps ensurepip's wheel; pip runs
    straight from it."""
    wheel = extras.bundled_pip()
    if wheel is None:
        pytest.skip("this Python has no ensurepip wheel")
    env = dict(os.environ, PYTHONPATH=str(wheel))
    out = subprocess.run([sys.executable, "-m", "pip", "--version"], env=env, capture_output=True, text=True,
                         timeout=60)
    assert out.returncode == 0, out.stderr
    assert ".whl" in out.stdout                              # this pip, not one installed in site-packages


def test_the_app_leaves_the_heavy_libraries_out():
    """requirements.txt (what the app bundles) has no video add-on and nothing that brings scipy/scikit-learn
    except openWakeWord, which packaging/build_app.sh installs with --no-deps."""
    wanted = [line.split("#")[0].strip().lower() for line in (ROOT / "requirements.txt").read_text().splitlines()]
    wanted = [w for w in wanted if w]
    for heavy in ("yt-dlp", "imageio-ffmpeg", "deno", "scipy", "scikit-learn", "pycryptodomex", "curl-cffi"):
        assert not any(w.startswith(heavy) for w in wanted), heavy
    build = (ROOT / "packaging" / "build_app.sh").read_text()
    assert "--no-deps" in build and "openwakeword.txt" in build
    assert any(s.startswith("yt-dlp") for s in extras.VIDEO.specs)


def test_the_video_addon_installs_only_the_files_on_the_list(pack, tmp_path, monkeypatch):
    """It took whatever PyPI had that day, and kept that version for good."""
    import dataclasses
    assert extras.VIDEO.lock and extras.VIDEO.lock_file.is_file()
    listed = tmp_path / "list.txt"
    listed.write_text("some-package==1 --hash=sha256:aa\n")
    monkeypatch.setattr(extras.Pack, "lock_file", property(lambda self: listed))
    pack = dataclasses.replace(pack, lock="list.txt")
    heard = []
    assert REAL_ENSURE(pack, heard.append) is True
    args = (extras.folder(pack) / "pip-args.txt").read_text().split("\n")
    assert "--require-hashes" in args and "--no-deps" in args and args[-2:] == ["-r", str(listed)]
    assert "some-package>=1" not in args
    assert not extras.outdated(pack) and REAL_ENSURE(pack, heard.append) is False
    listed.write_text("some-package==2 --hash=sha256:bb\n")            # a new version of Mint
    assert extras.outdated(pack)
    monkeypatch.setitem(sys.modules, pack.modules[0], object())        # in use: not swapped under it
    assert not extras.outdated(pack)
    monkeypatch.delitem(sys.modules, pack.modules[0])
    assert REAL_ENSURE(pack, heard.append) is True and not extras.outdated(pack)
    assert heard == ["Getting the test add-on (one time, about 5 megabytes)", "Updating the test add-on (about 5 megabytes)"]


def test_a_video_addon_from_before_the_list_is_fetched_again():
    folder = extras.folder(extras.VIDEO)
    folder.mkdir(parents=True)
    (folder / ".complete").write_text('{"specs": ["yt-dlp[default,deno,curl-cffi]>=2026.8.19", "imageio-ffmpeg>=0.6"]}')
    assert extras.outdated(extras.VIDEO)


def test_no_list_no_install(pack, monkeypatch):
    import dataclasses
    with pytest.raises(extras.Unavailable):
        REAL_ENSURE(dataclasses.replace(pack, lock="not-there.txt"))
    assert not extras.folder(pack).exists()


def test_a_full_disk_is_said_before_anything_is_fetched(pack, monkeypatch):
    import collections
    usage = collections.namedtuple("usage", "total used free")
    monkeypatch.setattr(extras.shutil, "disk_usage", lambda p: usage(1, 1, 200_000_000))
    with pytest.raises(extras.Unavailable) as failed:
        REAL_ENSURE(pack)
    assert "enough free disk space" in str(failed.value) and not extras.folder(pack).exists()
