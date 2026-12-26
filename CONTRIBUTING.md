# Contributing to Hey Mint

Thanks for helping! Bug reports, ideas, docs fixes and code are all welcome.

The developer handbook, [docs/development.md](docs/development.md), covers everything below
in more depth: the ways Mint runs, where new code goes, testing, building the Mac app and
releasing.

## Getting set up

```sh
git clone https://github.com/shivatmax/hey-mint.git && cd hey-mint
make setup                        # .venv with dependencies, pytest and ruff
./set-key.sh                      # your Gemini key goes into .env (never commit it)
make demo                         # the animation tour, no key needed for the UI
make run                          # Mint from the checkout, logs in the terminal
```

To test as the real app: `./install.sh && open ~/Applications/Mint.app`. It runs from a copy
in `~/Library/Application Support/Mint`, so re-run `./install.sh` after changing code.
Logs: `~/Library/Logs/Mint/mint.log`.

`.venv/bin/python -m mint --tool NAME '{...}'` runs a single tool without Gemini: the fastest
way to try a tool you are working on.

## Making a change

Everyone, maintainers included, changes Hey Mint the same way: a branch and a pull request. `main` is
protected; nothing lands there without one.

1. Open an issue first for anything big, so we can agree on the approach. Small fixes can go straight
   to a pull request. Looking for a start? Try the
   [good first issues](https://github.com/shivatmax/hey-mint/labels/good%20first%20issue).
2. Fork (or, with write access, branch) from `main`. Name the branch by its kind:
   `feat/…`, `fix/…`, `docs/…`, `perf/…`, `chore/…`.
3. Put code in the package that matches its job ([architecture](docs/architecture.md#packages));
   new tools go in `mint/tools/` ([how](docs/development.md#where-new-code-goes)). A small app of its own goes in
   `mint-apps/` ([how](mint-apps/README.md)): people install it from Settings. A widget for the notch is one small Python file
   in `mint/widgets/` ([how](mint/widgets/README.md)), and so is something to do with a file dragged to the notch, in `mint/drops/`
   ([how](mint/drops/README.md)): both are good first changes. New source files get the
   licence header: `python3 scripts/spdx_headers.py` adds it.
4. `make ci` must pass before you push: it runs the same checks as GitHub's CI (licence headers, local-only
   files, ruff, the Swift builds, the tests on Python 3.12; GitHub adds 3.11 and 3.13) on your Mac. Keep a pull request to one or
   a few tidy commits: fix locally and amend instead of pushing fix after fix.
5. Update the docs your change affects, in the same pull request (see the list below).
6. Open a pull request and fill in the template: what changed and how you tried it. Screen recordings
   are great for anything visual. Pull requests are squash-merged once CI passes and a maintainer
   has reviewed them; the branch is deleted after merging.

## Before you open a pull request

- Keep changes focused; one feature or fix per PR.
- Match the surrounding style: plain names, short docstrings that say *why*.
- If you change how Mint is built (a new module, package, process or data file), update
  `docs/architecture.md`; new commands, setup or tooling go in `docs/development.md`.
- If you change what users see, update `docs/usage.md` and the guide (`guide/src/*.html`, then
  `make guide`). New videos: `guide/make_scenes.py` records them, `guide/encode_scenes.py` cuts them; `guide/make_settings_clips.py` draws
  the ones of Settings.
- If you touch packaging or the launcher, check `make app` still builds and the app opens.
- Add a line under "Unreleased" in `CHANGELOG.md` for anything users will notice.
- Never commit keys, `.env`, `custom.json`, `settings.json`, memory, voice recordings or logs.
  They are in `.gitignore`; please keep it that way.
- Safety rules are features: no entering passwords, no sending without being asked, Trash
  instead of delete. PRs that weaken them will not be merged.

## Releases

Maintainers release through a pull request too: `scripts/release.sh 0.9.6` bumps the version, turns
"Unreleased" in `CHANGELOG.md` into the new version and opens a release pull request that merges itself
once CI passes; `scripts/release.sh --tag 0.9.6` then tags `main`, and GitHub Actions builds the DMG and
publishes it ([details](docs/development.md#releasing-a-new-version)).

## Reporting bugs

Use the bug report template. Include your macOS version, what you said or typed, what you
expected, and the relevant lines from `mint.log` (remove anything personal first).

## License and CLA

Hey Mint is released under the [GPL-3.0-or-later](LICENSE). Before your first pull request can be
merged, please sign the [Contributor License Agreement](CLA.md): the CLA bot comments on your pull
request, and you reply with the sentence it gives you. You sign once, for all future contributions.

The CLA lets the maintainer also offer Hey Mint under other terms (for example a commercial licence or a
paid edition) while the public code stays GPL. You keep the copyright in your work. If you write code as
part of a job, make sure your employer agrees before you contribute.

Please don't submit code copied from elsewhere unless its licence is compatible with the GPL. Say where
it came from in the pull request.

Every source file carries an `SPDX-License-Identifier: GPL-3.0-or-later` header; keep it, and keep the
notices of code adapted from elsewhere (`THIRD_PARTY.md`). Copying Hey Mint code into another project is
allowed only on the GPL's terms (same licence, full source, notices kept) and never with the Hey Mint
name or look ([NOTICE](NOTICE), [TRADEMARKS.md](TRADEMARKS.md)). AI coding agents: see [AGENTS.md](AGENTS.md).
