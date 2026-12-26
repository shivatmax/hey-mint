# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The one-line installer and the DMG's layout files: cheap checks that catch the mistakes that only show up on
someone else's Mac (a `$NAME…` read as one variable name in a C locale broke the script in Terminal once)."""
import os
import pathlib
import re
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "packaging" / "install.sh"


def test_installer_parses():
    subprocess.run(["bash", "-n", str(SCRIPT)], check=True)


def test_installer_has_no_variable_glued_to_a_non_ascii_character():
    # bash in a C locale reads the UTF-8 bytes of "…" as part of the name: "$DEST…" is an unbound variable.
    bad = re.findall(r"\$[A-Za-z_][A-Za-z_0-9]*[^\x00-\x7f]", SCRIPT.read_text())
    assert not bad, bad


def test_installer_is_executable_and_named_in_the_guide():
    assert SCRIPT.stat().st_mode & 0o111
    assert "hey-mint.pages.dev/install.sh" in (ROOT / "README.md").read_text()


def test_the_terminal_line_comes_before_the_download():
    # A downloaded copy needs "Open Anyway" in System Settings; the line does not, so people should meet it first.
    line = re.compile(r"curl -fsSL https://\S+?install\.sh \| bash")
    pages = ["README.md", ".github/workflows/release.yml"]
    pages += [f"guide/{p}.html" for p in ("index", "skydive-alternative", "wispr-flow-alternative", "granola-alternative",
                                          "notch-app", "mint-apps", "docs", "docs/start")]
    for page in pages:
        text = (ROOT / page).read_text()
        if page.endswith(".html"):
            text = re.sub(r"</?(?:wbr|span)\b[^>]*>", "", text[text.index("</header>"):])
        found = line.search(text)
        assert found, page
        download = re.search(r"releases/latest|Download \*\*Hey-Mint", text)
        assert download, page
        assert found.start() < download.start(), page


def test_dmg_files_are_there():
    assert (ROOT / "packaging" / "dmg" / "background.png").exists()
    assert (ROOT / "packaging" / "dmg" / "background@2x.png").exists()
    settings = (ROOT / "packaging" / "dmg_settings.py").read_text()
    assert "Applications" in settings and "icon_locations" in settings


def test_edit_menu_source_is_part_of_the_launcher():
    # The first-run key prompt must accept a paste: its Edit menu and pasteable fields (launcher/ear/EditMenu.swift).
    swift = ROOT / "launcher" / "ear"
    assert (swift / "EditMenu.swift").exists()
    assert "PasteableSecureTextField" in (swift / "Packaged.swift").read_text()
    assert "EditMenu.install()" in (swift / "main.swift").read_text()


def _set_key(folder: pathlib.Path, key: str) -> subprocess.CompletedProcess:
    for name in ("set-key.sh", ".env.example"):
        shutil.copy(ROOT / name, folder / name)
    return subprocess.run(["bash", str(folder / "set-key.sh"), key], capture_output=True, text=True,
                          env={"PATH": os.environ["PATH"], "HOME": str(folder / "home")})


@pytest.mark.parametrize("half_built", [False, True])
def test_saving_the_key_works_before_anything_is_installed(tmp_path, half_built):
    """The README's source build runs it right after git clone, when there is nothing to check the key with."""
    if half_built:                                      # a .venv whose dependencies never arrived
        python = tmp_path / ".venv/bin/python"
        python.parent.mkdir(parents=True)
        python.write_text("#!/bin/sh\nexit 1\n")
        python.chmod(0o755)
    key = "AIza" + "0" * 35
    done = _set_key(tmp_path, key)
    assert done.returncode == 0, done.stderr
    assert f"export GEMINI_API_KEY={key}" in (tmp_path / ".env").read_text()
    assert "not checked yet" in done.stdout


def test_saving_the_key_keeps_the_other_keys_of_the_installed_app(tmp_path):
    installed = tmp_path / "home/Library/Application Support/Mint/.env"
    installed.parent.mkdir(parents=True)
    installed.write_bytes(b"GEMINI_API_KEY = old\nexport GEMINI_API_KEY_2=second\nNOTE=caf\xe9\nTELEGRAM_BOT_TOKEN=bot\n")
    key = "AIza" + "1" * 35
    done = _set_key(tmp_path, key)
    assert done.returncode == 0, done.stderr
    assert installed.read_bytes() == (f"export GEMINI_API_KEY={key}\nexport GEMINI_API_KEY_2=second\n".encode()
                                      + b"NOTE=caf\xe9\nTELEGRAM_BOT_TOKEN=bot\n")
    assert [file.name for file in installed.parent.iterdir()] == [".env"]
    assert installed.stat().st_mode & 0o777 == 0o600


def _install(tmp_path, *, ditto="", mv="", rm="", old=True):
    """Runs the installer against a stand-in disk image; `ditto`, `mv` and `rm` replace those commands. -> (result, app)."""
    bin_dir, dest = tmp_path / "bin", tmp_path / "Applications"
    bin_dir.mkdir()
    dest.mkdir(exist_ok=True)
    app = dest / "Hey Mint.app"
    if old:
        (app / "Contents").mkdir(parents=True)
        (app / "Contents" / "old").write_text("old")
    stubs = {
        "uname": 'case "$1" in -m) echo arm64;; *) echo Darwin;; esac',
        "sw_vers": "echo 15.0",
        "hdiutil": 'if [ "$1" = attach ]; then while [ "$1" != -mountpoint ]; do shift; done; '
                   'mkdir -p "$2/Hey Mint.app/Contents"; echo new > "$2/Hey Mint.app/Contents/new"; fi',
        "ditto": ditto or 'cp -R "$1" "$2"',
        "codesign": '[ ! -e "${@: -1}/Contents/damaged" ]',
        "xattr": "exit 0",
        "plutil": "echo 9.9.9",
    }
    if mv:
        stubs["mv"] = mv
    if rm:
        stubs["rm"] = rm
    for name, body in stubs.items():
        (bin_dir / name).write_text(f"#!/bin/bash\n{body}\n")
        (bin_dir / name).chmod(0o755)
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path), "TMPDIR": str(tmp_path), "HEYMINT_DEST": str(dest),
           "HEYMINT_NO_OPEN": "1", "HEYMINT_DMG": str(tmp_path / "any.dmg")}
    done = subprocess.run(["bash", str(SCRIPT), "--yes"], env=env, capture_output=True, text=True, timeout=60)
    return done, app


def _nothing_left_behind(app):
    assert [p.name for p in app.parent.iterdir()] == ["Hey Mint.app"]


def test_an_install_replaces_the_old_app(tmp_path):
    done, app = _install(tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (app / "Contents" / "new").exists() and not (app / "Contents" / "old").exists()
    _nothing_left_behind(app)


def test_a_first_install_works_without_an_old_app(tmp_path):
    done, app = _install(tmp_path, old=False)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (app / "Contents" / "new").exists()
    _nothing_left_behind(app)


def test_a_copy_that_fails_keeps_the_old_app(tmp_path):
    done, app = _install(tmp_path, ditto='mkdir -p "$2/Contents"; exit 1')
    assert done.returncode == 1
    assert (app / "Contents" / "old").exists()
    _nothing_left_behind(app)


def test_a_damaged_copy_keeps_the_old_app(tmp_path):
    done, app = _install(tmp_path, ditto='cp -R "$1" "$2"; touch "$2/Contents/damaged"')
    assert done.returncode == 1
    assert (app / "Contents" / "old").exists()
    _nothing_left_behind(app)


def test_a_swap_that_fails_puts_the_old_app_back(tmp_path):
    # Moving the new app into place fails; moving the old one out and back works.
    done, app = _install(tmp_path, mv='case "$1" in */.hey-mint-install.*/"Hey Mint.app") exit 1;; esac\nexec /bin/mv "$@"')
    assert done.returncode == 1
    assert (app / "Contents" / "old").exists()
    _nothing_left_behind(app)


def test_an_old_app_that_cannot_be_put_back_is_never_deleted(tmp_path):
    done, app = _install(tmp_path, mv='[ "$2" = "$HOME/Applications/Hey Mint.app" ] && exit 1\nexec /bin/mv "$@"')
    assert done.returncode == 1
    kept = list(app.parent.glob(".hey-mint-install.*/old.app/Contents/old"))
    assert len(kept) == 1 and str(kept[0].parent.parent) in done.stdout


def test_a_link_to_an_app_that_is_gone_is_replaced(tmp_path):
    (tmp_path / "Applications").mkdir()
    (tmp_path / "Applications" / "Hey Mint.app").symlink_to(tmp_path / "unplugged" / "Hey Mint.app")
    done, app = _install(tmp_path, old=False)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (app / "Contents" / "new").exists() and not app.is_symlink()
    _nothing_left_behind(app)


def test_a_leftover_that_cannot_be_deleted_is_named(tmp_path):
    done, app = _install(tmp_path, rm='case "$*" in *.hey-mint-install.*) exit 1;; esac\nexec /bin/rm "$@"')
    assert done.returncode == 0, done.stdout + done.stderr
    assert (app / "Contents" / "new").exists()
    assert "You can delete this folder" in done.stdout and ".hey-mint-install." in done.stdout


def test_closing_the_window_during_the_clean_up_does_not_stop_it(tmp_path):
    done, app = _install(tmp_path, rm='echo "$*" >> "$HOME/removed"; case "$*" in *.hey-mint-install.*) kill -HUP $PPID; '
                                      'sleep 0.2;; esac\nexec /bin/rm "$@"')
    assert done.returncode == 0, done.stdout + done.stderr
    _nothing_left_behind(app)
    assert len((tmp_path / "removed").read_text().splitlines()) == 2      # the hidden copy, then the download
