# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The one-line installer and the DMG's layout files: cheap checks that catch the mistakes that only show up on
someone else's Mac (a `$NAME…` read as one variable name in a C locale broke the script in Terminal once)."""
import hashlib
import json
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
    pages += [f"guide/{p}.html" for p in ("index", "docs", "docs/start")]
    found = [p.relative_to(ROOT / "guide/src/pages") for p in (ROOT / "guide/src/pages").rglob("*.html")]
    assert len(found) >= 31
    pages += [f"guide/{p.as_posix()}" for p in found]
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


def _install(tmp_path, *, ditto="", mv="", rm="", old=True, release=True, download=None, asks=None):
    """Runs the installer against a stand-in disk image; `ditto`, `mv` and `rm` replace those commands. `release`: the app has
    the release signature. `download`: from a stand-in GitHub with this latest.json (and GitHub's API saying `api`), not from
    a given image. `asks`: what a person types, or None for --yes. -> (result, app)."""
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
        "codesign": f'[[ "$*" == *-R=* ]] && exit {0 if release else 3}\n[ ! -e "${{@: -1}}/Contents/damaged" ]',
        "xattr": "exit 0",
        "plutil": "echo 9.9.9",
    }
    if download is not None:
        (tmp_path / "latest.json").write_text(json.dumps(download))
        stubs["plutil"] = 'case "$*" in *Info.plist) echo 9.9.9;; *) exec /usr/bin/plutil "$@";; esac'
        stubs["curl"] = ('out=""; url=""; while [ $# -gt 0 ]; do case "$1" in -o) out="$2"; shift;; https:*) url="$1";; esac; shift; done\n'
                         f'case "$url" in */latest.json) cp "{tmp_path}/latest.json" "$out";; *.dmg) printf dmg > "$out";; *) exit 22;; esac')
    if mv:
        stubs["mv"] = mv
    if rm:
        stubs["rm"] = rm
    for name, body in stubs.items():
        (bin_dir / name).write_text(f"#!/bin/bash\n{body}\n")
        (bin_dir / name).chmod(0o755)
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path), "TMPDIR": str(tmp_path), "HEYMINT_DEST": str(dest),
           "HEYMINT_NO_OPEN": "1"}
    if download is None:
        env["HEYMINT_DMG"] = str(tmp_path / "any.dmg")
    if asks is not None:
        env["MINT_ASK"] = "1"
    done = subprocess.run(["bash", str(SCRIPT), *([] if asks is not None else ["--yes"])], env=env, input=asks or "",
                          capture_output=True, text=True, timeout=60)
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


LATEST = {"version": "9.9.9", "dmg": "Hey-Mint-9.9.9-arm64.dmg", "sha256": hashlib.sha256(b"dmg").hexdigest()}


def test_a_download_with_the_right_checksum_and_signature_is_installed(tmp_path):
    done, app = _install(tmp_path, download=LATEST)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (app / "Contents" / "new").exists() and "Careful" not in done.stdout
    _nothing_left_behind(app)


@pytest.mark.parametrize("sha256", ["", "0" * 64, "not a checksum"])
def test_a_download_that_cannot_be_checked_is_not_installed(tmp_path, sha256):
    """Without a checksum in latest.json the download was installed unchecked."""
    done, app = _install(tmp_path, download={**LATEST, "sha256": sha256})
    assert done.returncode == 1 and "checksum" in done.stderr
    assert (app / "Contents" / "old").exists()
    _nothing_left_behind(app)


def test_a_download_someone_else_signed_is_not_installed(tmp_path):
    """The checksum is from the same place as the file: whoever can replace one can replace both. Any valid signature did."""
    done, app = _install(tmp_path, download=LATEST, release=False)
    assert done.returncode == 1 and "signed" in done.stderr
    assert (app / "Contents" / "old").exists()
    _nothing_left_behind(app)


def test_your_own_build_still_installs_and_says_it_is_not_a_release(tmp_path):
    done, app = _install(tmp_path, release=False)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "not signed as an official Hey Mint release" in done.stdout and (app / "Contents" / "new").exists()


@pytest.mark.parametrize("answer, installed", [("y\n\n\n", True), ("\n", False), ("n\n", False)])
def test_a_person_is_asked_about_a_copy_that_is_no_release(tmp_path, answer, installed):
    done, app = _install(tmp_path, release=False, asks=answer)
    assert "Install it anyway?" in done.stdout
    assert (app / "Contents" / ("new" if installed else "old")).exists() and (done.returncode == 0) is installed
    _nothing_left_behind(app)


def test_the_installer_and_the_updater_expect_the_same_signature():
    text = SCRIPT.read_text()
    want = re.search(r"^SIGNED='(.+)'$", text, re.M)[1]
    assert re.fullmatch(r'identifier "io\.github\.shivatmax\.heymint" and certificate root = H"[0-9a-f]{40}"', want)
    # It is one codesign understands (3: understood, not met; 1 or 2: it isn't a requirement at all).
    done = subprocess.run(["codesign", "--verify", f"-R={want}", "/bin/ls"], capture_output=True, text=True)
    assert done.returncode == 3, done.stderr


def test_the_installers_python_reads_nothing_from_the_folder_it_is_run_in():
    text = SCRIPT.read_text()
    assert text.count("/usr/bin/python3 -I -c") == 3 == text.count("/usr/bin/python3 ")
