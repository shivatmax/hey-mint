# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The contributor scripts: scripts/dev_install.sh keeps the app's own code safe, scripts/release.sh refuses a
version that is not newer. Run in a sandbox HOME / folder with pgrep, open and gh stubbed (nothing real restarts)."""
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _stubs(tmp: Path) -> dict:
    bin_dir = tmp / "bin"
    bin_dir.mkdir()
    for name in ("pgrep", "open", "gh", "sleep"):
        (bin_dir / name).write_text("#!/bin/sh\nexit 0\n")
        (bin_dir / name).chmod(0o755)
    return {**os.environ, "HOME": str(tmp / "home"), "MINT_APP": str(tmp / "Hey Mint.app"), "PATH": f"{bin_dir}:{os.environ['PATH']}"}


def test_dev_install_twice_then_undo_gives_back_the_apps_own_code(tmp_path):
    """Audit (6 Dec): the second run replaced the only backup with the first dev copy."""
    env = _stubs(tmp_path)
    runtime = tmp_path / "home/Library/Application Support/Hey Mint/mint"
    runtime.mkdir(parents=True)
    (runtime / "shipped.py").write_text("the app's own code")
    script = ROOT / "scripts/dev_install.sh"
    for _ in range(2):
        subprocess.run([str(script)], env=env, check=True, capture_output=True)
        assert (runtime / "__init__.py").exists() and (runtime / ".dev-install").exists()                     # the checkout's code is in
        assert not (runtime / "shipped.py").exists() and not (runtime / "widgets/other").exists()             # and nothing else
        (runtime / "widgets/other").mkdir()                       # (what another checkout has and this one doesn't)
        (runtime / "widgets/other/__init__.py").write_text("half a feature")
    subprocess.run([str(script), "--undo"], env=env, check=True, capture_output=True)
    assert (runtime / "shipped.py").read_text() == "the app's own code"
    assert not (runtime / "__init__.py").exists()


def test_dev_install_opens_the_app_without_the_shells_keys(tmp_path):
    """Live (24 Dec): run by an agent, its session token and PYTHONDONTWRITEBYTECODE (10 MB more) ended up in Mint."""
    env = {**_stubs(tmp_path), "SOME_AGENT_TOKEN": "secret", "PYTHONDONTWRITEBYTECODE": "1"}
    (tmp_path / "bin/open").write_text(f"#!/bin/sh\nenv > '{tmp_path}/env.txt'\n")
    (tmp_path / "home/Library/Application Support/Hey Mint/mint").mkdir(parents=True)
    subprocess.run([str(ROOT / "scripts/dev_install.sh")], env=env, check=True, capture_output=True)
    given = dict(line.split("=", 1) for line in (tmp_path / "env.txt").read_text().splitlines() if "=" in line)
    assert given["HOME"] == env["HOME"] and given["USER"] and given["TMPDIR"]
    assert "SOME_AGENT_TOKEN" not in given and "PYTHONDONTWRITEBYTECODE" not in given


def test_dev_install_refuses_an_app_older_than_the_checkout(tmp_path):
    """Live (22 Dec): 1.2.2 code copied into the 1.2.1 app, which then refused to start."""
    from mint import __version__
    env = _stubs(tmp_path)
    runtime = tmp_path / "home/Library/Application Support/Hey Mint/mint"
    runtime.mkdir(parents=True)
    build = tmp_path / "Hey Mint.app/Contents/Resources/app/BUILD_ID"
    build.parent.mkdir(parents=True)
    script = str(ROOT / "scripts/dev_install.sh")
    major, minor, patch = (int(n) for n in __version__.split("."))
    build.write_text("0.9.10-abc1234\n")
    run = subprocess.run([script], env=env, capture_output=True, text=True)
    assert run.returncode == 1 and "refuse to start" in run.stderr and not any(runtime.iterdir())
    for fine in (__version__, f"{major}.{minor}.{patch + 10}", f"{major + 1}.0.0"):
        build.write_text(f"{fine}-abc1234\n")
        subprocess.run([script], env=env, check=True, capture_output=True)
    assert (runtime / "__init__.py").exists()


def _release_repo(tmp_path, local="0.9.5", remote="0.9.5") -> Path:
    """A clone whose origin/main is at `remote` while its own files say `local`."""
    origin, repo = tmp_path / "origin.git", tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(repo)], check=True, capture_output=True)
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    (repo / "scripts").mkdir()
    (repo / "mint").mkdir()
    shutil.copy(ROOT / "scripts/release.sh", repo / "scripts/release.sh")
    for version in (remote, local):
        (repo / "pyproject.toml").write_text(f'[project]\nversion = "{version}"\n')
        (repo / "mint/__init__.py").write_text(f'__version__ = "{version}"\n')
        (repo / "CHANGELOG.md").write_text("# Changelog\n\n## Unreleased\n\n- A fix.\n")
        subprocess.run(git + ["add", "-A"], check=True)
        subprocess.run(git + ["commit", "-q", "-m", version, "--allow-empty"], check=True)
        if version == remote:
            subprocess.run(git + ["push", "-q", "origin", "main"], check=True)
    return repo


def _release(repo, env, *args):
    return subprocess.run(["bash", "scripts/release.sh", *args], cwd=repo, env=env, capture_output=True, text=True)


def test_release_refuses_a_version_that_is_not_newer(tmp_path):
    env = _stubs(tmp_path)
    repo = _release_repo(tmp_path)
    for version in ("0.9.5", "0.9.4", "0.8.10"):
        run = _release(repo, env, version)
        assert run.returncode == 1 and "not newer" in run.stderr, (version, run.stderr)


def test_release_compares_with_githubs_main_not_the_local_files(tmp_path):
    """Re-audit (6 Dec): a clone still at 0.9.5 could open a second "Release 0.9.6" after 0.9.6 was released."""
    env = _stubs(tmp_path)
    repo = _release_repo(tmp_path, local="0.9.5", remote="0.9.6")
    run = _release(repo, env, "0.9.6")
    assert run.returncode == 1 and "not newer than 0.9.6" in run.stderr, run.stderr


def test_a_failed_release_goes_back_to_the_branch_it_started_on(tmp_path):
    env = _stubs(tmp_path)
    (tmp_path / "bin" / "gh").write_text("#!/bin/sh\nexit 1\n")     # GitHub refuses the pull request
    repo = _release_repo(tmp_path)
    run = _release(repo, env, "0.9.7")
    assert run.returncode != 0
    branch = subprocess.run(["git", "-C", str(repo), "branch", "--show-current"], capture_output=True, text=True)
    assert branch.stdout.strip() == "main"
    # Round-4 audit: the branch was already pushed when GitHub refused the pull request; it must go again (here
    # and on GitHub), or the retry's push is rejected.
    left = subprocess.run(["git", "-C", str(repo), "ls-remote", "--heads", "origin", "release/*"],
                          capture_output=True, text=True).stdout
    local = subprocess.run(["git", "-C", str(repo), "branch", "--list", "release/*"], capture_output=True, text=True)
    assert left == "" and local.stdout == ""
    (tmp_path / "bin" / "gh").write_text("#!/bin/sh\nexit 0\n")      # GitHub works again: the retry goes through
    assert _release(repo, env, "0.9.7").returncode == 0


def test_undo_after_an_app_update_keeps_the_update(tmp_path):
    """Re-audit (6 Dec): the app's updater replaces mint/ (and the marker); --undo then put old code back."""
    env = _stubs(tmp_path)
    runtime = tmp_path / "home/Library/Application Support/Hey Mint/mint"
    runtime.mkdir(parents=True)
    (runtime / "shipped.py").write_text("v1")
    script = ROOT / "scripts/dev_install.sh"
    subprocess.run([str(script)], env=env, check=True, capture_output=True)
    shutil.rmtree(runtime)                                           # the app updates itself to v2
    runtime.mkdir()
    (runtime / "shipped.py").write_text("v2")
    run = subprocess.run([str(script), "--undo"], env=env, capture_output=True, text=True)
    assert run.returncode == 1 and (runtime / "shipped.py").read_text() == "v2"


def test_a_local_env_blanks_secrets_but_keeps_settings(tmp_path):
    """Re-audit (6 Dec): blanking every .env name turned MINT_DESKTOP_TIMEOUT into "" (a crash at import)."""
    import conftest
    env_file = tmp_path / ".env"
    env_file.write_text("GEMINI_API_KEY=abc\nexport OPENAI_API_KEY=def\nTELEGRAM_TOKEN=x\n"
                        "MINT_DESKTOP_TIMEOUT=60\n# PATH=/x\nPATH=/x\n")
    environ = {"PATH": "/usr/bin"}
    conftest.ignore_env_secrets(str(env_file), environ)
    assert environ == {"PATH": "/usr/bin", "GEMINI_API_KEY": "", "OPENAI_API_KEY": "", "TELEGRAM_TOKEN": ""}


def test_a_release_that_fails_midway_leaves_a_clean_checkout(tmp_path):
    """Re-audit (6 Dec): with the changelog step failing, the bump edits followed the user back to main and the
    local release branch blocked the next try."""
    env = _stubs(tmp_path)
    repo = _release_repo(tmp_path)
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(git + ["rm", "-q", "CHANGELOG.md"], check=True)
    subprocess.run(git + ["commit", "-q", "-m", "no changelog"], check=True)
    subprocess.run(git + ["push", "-q", "origin", "main"], check=True)
    for start in ("main", "detached"):
        if start == "detached":
            subprocess.run(git + ["checkout", "-q", "--detach"], check=True)
        run = _release(repo, env, "0.9.7")
        assert run.returncode != 0
        status = subprocess.run(git + ["status", "--porcelain"], capture_output=True, text=True).stdout
        branches = subprocess.run(git + ["branch", "--list", "release/*"], capture_output=True, text=True).stdout
        head = subprocess.run(git + ["rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True).stdout
        assert status == "" and branches == "", (start, status, branches)
        assert head.strip() == ("main" if start == "main" else "HEAD")


def test_a_release_never_deletes_a_release_branch_it_did_not_push(tmp_path):
    """Round-5 audit (6 Dec): with the release pull request already open (its branch on GitHub, the local one
    deleted), a second run's push was rejected and its cleanup deleted the open pull request's branch."""
    env = _stubs(tmp_path)
    repo = _release_repo(tmp_path)
    git = ["git", "-C", str(repo)]
    assert _release(repo, env, "0.9.7").returncode == 0
    subprocess.run(git + ["branch", "-q", "-D", "release/v0.9.7"], check=True)
    before = subprocess.run(git + ["ls-remote", "--heads", "origin", "release/v0.9.7"], capture_output=True,
                            text=True).stdout
    run = _release(repo, env, "0.9.7")
    assert run.returncode == 1 and "already on GitHub" in run.stderr, run.stderr
    after = subprocess.run(git + ["ls-remote", "--heads", "origin", "release/v0.9.7"], capture_output=True,
                           text=True).stdout
    assert after == before != ""


def _merged_release(tmp_path, env, version="0.9.7"):
    """A repo whose GitHub main is already at `version` (the release pull request merged)."""
    repo = _release_repo(tmp_path, local="0.9.5", remote=version)
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(git + ["reset", "-q", "--hard", "origin/main"], check=True)
    subprocess.run(git + ["commit", "-q", "--amend", "-m", f"Release {version} (#11)"], check=True)
    subprocess.run(git + ["push", "-q", "-f", "origin", "main"], check=True)
    return repo


def test_tag_marks_githubs_main_never_a_local_commit(tmp_path):
    """Round-6 audit (6 Dec): --tag tagged local main, which can hold a commit that never went through review."""
    env = _stubs(tmp_path)
    repo = _merged_release(tmp_path, env)
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(git + ["commit", "-q", "--allow-empty", "-m", "unreviewed"], check=True)
    subprocess.run(git + ["checkout", "-q", "-b", "feature"], check=True)
    assert _release(repo, env, "--tag", "0.9.7").returncode == 0
    tagged = subprocess.run(git + ["rev-parse", "v0.9.7^{commit}"], capture_output=True, text=True).stdout
    origin = subprocess.run(git + ["rev-parse", "origin/main"], capture_output=True, text=True).stdout
    assert tagged == origin
    branch = subprocess.run(git + ["branch", "--show-current"], capture_output=True, text=True).stdout
    assert branch.strip() == "feature"                             # the checkout was not touched


def test_a_tag_github_refuses_is_not_left_behind(tmp_path):
    env = _stubs(tmp_path)
    repo = _merged_release(tmp_path, env)
    hook = tmp_path / "origin.git" / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    run = _release(repo, env, "--tag", "0.9.7")
    assert run.returncode != 0
    assert subprocess.run(["git", "-C", str(repo), "tag", "-l", "v0.9.7"], capture_output=True, text=True).stdout == ""


def test_auto_merge_refused_still_reports_the_open_pull_request(tmp_path):
    env = _stubs(tmp_path)
    (tmp_path / "bin" / "gh").write_text('#!/bin/sh\n[ "$1 $2" = "pr merge" ] && exit 1\nexit 0\n')
    repo = _release_repo(tmp_path)
    run = _release(repo, env, "0.9.7")
    assert run.returncode == 0 and "merge it on GitHub" in run.stdout, run.stdout + run.stderr
    left = subprocess.run(["git", "-C", str(repo), "ls-remote", "--heads", "origin", "release/v0.9.7"],
                          capture_output=True, text=True).stdout
    assert left != ""                                              # the open pull request keeps its branch


def test_tag_marks_the_release_commit_even_after_later_merges(tmp_path):
    """Round-7 audit (6 Dec): a pull request merged after the release one got the tag (and its code the DMG)."""
    env = _stubs(tmp_path)
    repo = _merged_release(tmp_path, env)
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(git + ["commit", "-q", "--amend", "-m", "Release 0.9.7 (#12)"], check=True)
    release = subprocess.run(git + ["rev-parse", "HEAD"], capture_output=True, text=True).stdout
    subprocess.run(git + ["commit", "-q", "--allow-empty", "-m", "Later feature (#13)"], check=True)
    subprocess.run(git + ["push", "-q", "-f", "origin", "main"], check=True)
    assert _release(repo, env, "--tag", "0.9.7").returncode == 0
    tagged = subprocess.run(git + ["rev-parse", "v0.9.7^{commit}"], capture_output=True, text=True).stdout
    assert tagged == release


def test_a_changelog_the_script_cannot_update_stops_the_release(tmp_path):
    env = _stubs(tmp_path)
    repo = _release_repo(tmp_path)
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    (repo / "CHANGELOG.md").write_text("Notes\n")
    subprocess.run(git + ["commit", "-q", "-am", "odd changelog"], check=True)
    subprocess.run(git + ["push", "-q", "origin", "main"], check=True)
    run = _release(repo, env, "0.9.7")
    assert run.returncode == 1 and "CHANGELOG" in run.stderr, run.stderr


def test_tag_only_looks_at_mains_own_line(tmp_path):
    """Round-8 audit (6 Dec): with the release branch merged by a merge commit, --tag found the branch-side
    "Release" commit (without a feature merged to main meanwhile). Only main's own commits count."""
    env = _stubs(tmp_path)
    repo = _release_repo(tmp_path, local="0.9.5", remote="0.9.5")
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(git + ["checkout", "-q", "-b", "release/v0.9.7"], check=True)
    (repo / "pyproject.toml").write_text('[project]\nversion = "0.9.7"\n')
    subprocess.run(git + ["commit", "-q", "-am", "Release 0.9.7"], check=True)
    subprocess.run(git + ["checkout", "-q", "main"], check=True)
    (repo / "feature.txt").write_text("x")
    subprocess.run(git + ["add", "feature.txt"], check=True)
    subprocess.run(git + ["commit", "-q", "-m", "Feature (#20)"], check=True)
    subprocess.run(git + ["merge", "-q", "--no-ff", "-m", "Merge pull request #21", "release/v0.9.7"], check=True)
    subprocess.run(git + ["push", "-q", "origin", "main"], check=True)
    run = _release(repo, env, "--tag", "0.9.7")
    tags = subprocess.run(git + ["tag", "-l", "v0.9.7"], capture_output=True, text=True).stdout
    assert run.returncode == 1 and tags == "", run.stdout + run.stderr      # refused: no release commit on main


def test_an_unreleased_heading_with_trailing_spaces_still_gets_the_version(tmp_path):
    env = _stubs(tmp_path)
    repo = _release_repo(tmp_path)
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    (repo / "CHANGELOG.md").write_text("# Changelog\n\n## Unreleased  \n\n- A real note.\n")
    subprocess.run(git + ["commit", "-q", "-am", "spaces"], check=True)
    subprocess.run(git + ["push", "-q", "origin", "main"], check=True)
    assert _release(repo, env, "0.9.7").returncode == 0
    text = subprocess.run(git + ["show", "origin/release/v0.9.7:CHANGELOG.md"], capture_output=True, text=True).stdout
    assert text.count("Unreleased") == 1 and "Updates and fixes" not in text
    assert text.index("## 0.9.7 (") < text.index("- A real note.")


def test_ci_annotations_name_each_failure_once_and_only_real_flakes():
    """Audit (6 Dec): every RERUN line was called "passed on retry", even for tests that failed all attempts, and
    each failure was annotated twice."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("ci_annotations", ROOT / "scripts/ci_annotations.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    log = "\n".join(["RERUN tests/test_a.py::test_flaky", "RERUN tests/test_a.py::test_broken",
                     "RERUN tests/test_a.py::test_broken", "FAILED tests/test_a.py::test_broken",
                     "FAILED tests/test_a.py::test_broken - assert 0 :: 100%"])
    out = module.annotations(log)
    assert out == ["::error title=pytest::FAILED tests/test_a.py::test_broken - assert 0 :: 100%25",
                   "::warning title=flaky test (passed on retry)::tests/test_a.py::test_flaky"]


def test_ci_annotations_keep_parametrized_ids_with_spaces_whole():
    """Audit (6 Dec): `test_p[x y]` was cut at the space: its failure vanished and it was called flaky."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("ci_annotations", ROOT / "scripts/ci_annotations.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    log = "\n".join(["RERUN t.py::test_p[x y]", "FAILED t.py::test_p[x y] - assert [1] == []",
                     "RERUN t.py::test_q[a - b]", "PASSED t.py::test_q[a - b]"])
    out = module.annotations(log)
    assert out == ["::error title=pytest::FAILED t.py::test_p[x y] - assert [1] == []",
                   "::warning title=flaky test (passed on retry)::t.py::test_q[a - b]"]


def test_ci_annotations_nested_brackets_are_not_called_flaky():
    """Re-audit (6 Dec): `RERUN t.py::test_p[n[1]]` was read as `test_p[n[1]`, so a test failing every retry was
    also called flaky. And more than 20 failures say how many were left out."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("ci_annotations", ROOT / "scripts/ci_annotations.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    out = module.annotations("RERUN t.py::test_p[n[1]]\nFAILED t.py::test_p[n[1]]")
    assert out == ["::error title=pytest::FAILED t.py::test_p[n[1]]"]
    many = module.annotations("\n".join(f"FAILED t.py::test_{i} - x" for i in range(25)))
    assert len(many) == 21 and "5 more" in many[-1]


def test_ci_annotations_never_drop_a_failure_or_call_it_flaky():
    """Re-audit (6 Dec): a call failure and a teardown error of one test, ids with "] - " and paths with spaces."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("ci_annotations", ROOT / "scripts/ci_annotations.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    log = "\n".join(["RERUN t.py::test_td", "FAILED t.py::test_td - assert 0", "ERROR t.py::test_td - RuntimeError: td",
                     "RERUN t.py::test_p[a] - b]", "FAILED t.py::test_p[a] - b]",
                     "FAILED t.py::test_p[] - ]", "FAILED t.py::test_p[]",
                     "RERUN my dir/t.py::test_x", "FAILED my dir/t.py::test_x", "FAILED my dir/t.py::test_x - boom"])
    out = module.annotations(log)
    assert [o for o in out if o.startswith("::warning")] == []
    errors = [o.split("::", 2)[2] for o in out]
    assert errors == ["FAILED t.py::test_td - assert 0", "ERROR t.py::test_td - RuntimeError: td",
                      "FAILED t.py::test_p[a] - b]", "FAILED t.py::test_p[] - ]",      # (reads as test_p[] too)
                      "FAILED my dir/t.py::test_x - boom"]


def test_ci_annotations_read_only_the_summaries():
    """Re-audit (6 Dec): a failing test's own output ("FAILED fake", "ERROR    root:...") became annotations."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("ci_annotations", ROOT / "scripts/ci_annotations.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    log = "\n".join(["----- Captured stdout call -----", "FAILED fake::id", "RERUN real::flaky",
                     "ERROR    root:test_e.py:7 hi",
                     "========== rerun test summary info ==========", "RERUN t.py::test_cap",
                     "========== short test summary info ==========", "FAILED t.py::test_cap - assert 0",
                     "========== 1 failed in 1.0s =========="])
    assert module.annotations(log) == ["::error title=pytest::FAILED t.py::test_cap - assert 0"]


def test_ci_annotations_a_run_that_fails_without_results_still_says_so():
    """Re-audit (6 Dec): a pytest run that crashed (conftest ImportError, os._exit) left no annotation at all."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("ci_annotations", ROOT / "scripts/ci_annotations.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    out = module.annotations("ImportError while loading conftest\nE   ImportError: boom\n", status=4)
    assert out == ["::error title=pytest::pytest exited 4 with no failed test listed; last line: E   ImportError: boom"]
    assert module.annotations("all good\n", status=0) == []


def test_dev_install_opens_the_app_only_after_the_old_one_has_quit(tmp_path):
    """Live (11 Dec): `open` while the old app was still quitting went to the dying app, and Mint never came back."""
    env = _stubs(tmp_path)
    runtime = tmp_path / "home/Library/Application Support/Hey Mint/mint"
    runtime.mkdir(parents=True)
    log = tmp_path / "calls.log"
    # The old app answers pgrep for its first 5 checks (still quitting), then is gone; after `open`, the new one runs.
    (tmp_path / "bin/pgrep").write_text(f"""#!/bin/sh
echo pgrep >> "{log}"
if grep -q open "{log}"; then echo 999; exit 0; fi
n=$(grep -c pgrep "{log}")
if [ "$n" -le 5 ]; then echo 111; exit 0; fi
exit 1
""")
    (tmp_path / "bin/open").write_text(f'#!/bin/sh\necho open >> "{log}"\n')
    (tmp_path / "bin/kill").write_text("#!/bin/sh\nexit 0\n")
    for name in ("pgrep", "open", "kill"):
        (tmp_path / "bin" / name).chmod(0o755)
    done = subprocess.run([str(ROOT / "scripts/dev_install.sh")], env=env, capture_output=True, text=True)
    calls = log.read_text().split()
    assert done.returncode == 0 and "Restarted Hey Mint." in done.stdout
    first_open = calls.index("open")
    assert calls[:first_open].count("pgrep") > 5            # it waited for the old app to be gone first


def test_dev_install_says_so_when_the_app_does_not_come_back(tmp_path):
    env = _stubs(tmp_path)
    (tmp_path / "home/Library/Application Support/Hey Mint/mint").mkdir(parents=True)
    (tmp_path / "bin/pgrep").write_text("#!/bin/sh\nexit 1\n")       # nothing running, and nothing ever starts
    done = subprocess.run([str(ROOT / "scripts/dev_install.sh")], env=env, capture_output=True, text=True)
    assert done.returncode != 0 and "did not start" in done.stderr
