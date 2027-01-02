# Developing Hey Mint

Everything you need to work on Hey Mint: running it from a checkout, where new code goes,
testing, building the downloadable Mac app, and cutting a release. For how the pieces fit
together, read [architecture.md](architecture.md) first; for what users can say, [usage.md](usage.md).

- [Set up](#set-up)
- [Three ways Mint runs](#three-ways-mint-runs)
- [The everyday loop](#the-everyday-loop)
- [Where new code goes](#where-new-code-goes)
- [Tests and lint](#tests-and-lint)
- [The guide website](#the-guide-website)
- [Building the Mac app](#building-the-mac-app)
- [Releasing a new version](#releasing-a-new-version)
- [Troubleshooting](#troubleshooting)

## Set up

You need macOS 14.2 or later, Python 3.11+ as `python3`, the Xcode command line tools
(`xcode-select --install`), Homebrew's `portaudio` (`brew install portaudio`), and a free
[Gemini API key](https://aistudio.google.com/apikey).

```sh
git clone https://github.com/shivatmax/hey-mint.git
cd hey-mint
make setup        # .venv with the dependencies, plus pytest and ruff
./set-key.sh      # paste your Gemini key; it is checked and saved in .env (mode 600)
make demo         # the animation tour: a quick way to see the UI works (no key needed)
make engine       # optional: the screen-control engine for the desktop tool (needs a TypeSafe key)
```

`make help` lists every command.

## Three ways Mint runs

The same code runs in three shapes. They keep their data apart, so you can develop without
touching a copy of Mint you use every day.

| | From the checkout | Installed dev app | Downloaded app |
|---|---|---|---|
| Start it with | `make run` | `./install.sh`, then open `~/Applications/Mint.app` | the DMG from Releases, or `make app` |
| Code runs from | this folder | a copy in `~/Library/Application Support/Mint` | a copy in `~/Library/Application Support/Hey Mint` |
| Python | `.venv` in the checkout | a venv `install.sh` creates | bundled inside the app |
| Keys | `.env` in the checkout | `.env` in its data folder | asked for on first launch, `.env` in its data folder |
| Bundle id (permissions) | your terminal's | `local.jarvis` | `io.github.shivatmax.heymint` |
| Good for | fast edits, reading logs live | testing the real app, Mint Ear, login item | testing what users download |

macOS grants Microphone and Accessibility per app. From a checkout, **your terminal** is
the app that needs them; the installed and downloaded apps each ask for their own.

Only run one Mint at a time: two copies would both answer "Hey Mint".

## The everyday loop

1. Edit code in `mint/`.
2. Try it:
   - `make run` starts Mint in the terminal (hands-free, logs printed as it goes). Add
     flags with `.venv/bin/python -m mint --hands-free --verbose` to log every tool call.
   - `.venv/bin/python -m mint --text` lets you type instead of speak.
   - `.venv/bin/python -m mint --tool get_status '{}'` runs one tool directly, without
     Gemini, and prints the result. The quickest way to test a tool.
   - `.venv/bin/python -m mint --say "open Notes"` sends a request to the Mint that is
     already running, as if you had said it.
3. To try it as the real app, re-run `./install.sh` (it quits the running Mint and copies
   your code into the app's data folder), then `open ~/Applications/Mint.app`. Your memory,
   skills and settings stay.
4. Logs: `~/Library/Logs/Mint/mint.log` (`tail -f` it while you test).

Your own settings files are ignored by git: `.env` (keys), `custom.json` (accounts, Slack
workspaces, aliases; copy `custom.example.json`), `settings.json`, memory, skills you teach
Mint, and voice recordings. Keep them out of commits.

### Trying a change in the installed app

`make dev-install` copies this checkout's `mint/` over the downloaded app's runtime copy
(`~/Library/Application Support/Hey Mint/mint`, keeping `mint.backup`) and restarts Hey Mint;
`scripts/dev_install.sh --undo` puts the app's own code back (a second install keeps that backup). It refuses when the installed app is older than the checkout, because the app would not start: update the app first. The next app update replaces it again.

### Branches and pull requests

All changes, the maintainer's too, go through a pull request to the protected `main`: branch
(`feat/…`, `fix/…`, `docs/…`, `perf/…`, `chore/…`), commit, push, open the pull request, let CI pass,
squash-merge. Each pull request also updates the docs it affects (this handbook, `architecture.md`,
`usage.md`, the README, the guide and "Unreleased" in `CHANGELOG.md`).

## Where new code goes

The packages, and what belongs in each, are listed in [architecture.md](architecture.md#packages).
Import with absolute names (`from mint.ui import motion`), like the rest of the code.

**A new tool Gemini can call.** Add its declaration to `declarations()` in
`mint/tools/extra.py` and its handler to `HANDLERS` in the same file. A handler takes the
arguments dict and returns a short string: that string is what Gemini reads back, so say
plainly what happened. Bigger families of tools get their own module in `mint/tools/` and
are registered in `mint/tools/registry.py`. Then try it with `--tool NAME '{...}'`.

**A widget for the notch.** `python scripts/widget.py new coffee "Coffee"` makes `mint/widgets/coffee` with a small one that works;
[mint/widgets/README.md](../mint/widgets/README.md) explains the blocks and options. A widget says what is on it and Mint draws it, so
it needs no AppKit. `widget.py show` makes a picture of every size and `widget.py check` tries them, also in `make test`. A ready board
is a JSON file in `mint/widgets/ready/`.

**Something to do with a dragged file.** A folder in `mint/drops/` with one small class: which tiles it has for these files, and what each
does ([mint/drops/README.md](../mint/drops/README.md)). `tests/test_notch_drop.py` tries every folder there by itself. A Mint app needs none: a
line in its `app.json` is enough ([mint-apps/README.md](../mint-apps/README.md#let-people-drag-files-to-your-app), `tests/test_app_files.py`).

**One of Mint's own apps** (Clipboard, Dictation, Files, Meetings, Windows, Switches) has a version in `mint/core/own_apps.py`. When you
change what people see of it, raise that version and say what is new in `news`, in plain words: Settings shows both. `mac_app` there is what
its icon in Applications opens (`lite_apps.Service.open`).

**A Mint app people add.** A small app that not everyone needs (or that needs much of its own) goes in `mint-apps/<id>`, not in
`mint/`: an `app.json` and Swift sources, following [mint-apps/README.md](../mint-apps/README.md). `make try-app APP=<id>`
builds it and puts it in the installed Mint (which has to be new enough to know added apps); `scripts/mint_apps.py check`
says what is missing. Merging to `main` publishes it: `.github/workflows/mint-apps.yml` builds and signs the apps whose
`version` went up and puts them on the release named `mint-apps`. `mac_app` in its `app.json` says whether people can have its icon
in Applications, and what that opens. Nothing else is needed, no new Mint. Checks of
an app's own (`mint-apps/<id>/Tests`) run with `python scripts/mint_apps.py test <id>`, and in `make test` as one test per app
(`test_an_app_passes_its_own_checks[<id>]` in `tests/test_mint_apps.py`), so a failure names the app. Two apps are built and checked
at a time (with `--dist loadfile`, as `make test` has it), and one that takes longer than ten minutes is stopped.
Two apps have a second, slower check with real videos, by hand:
`tests/video_app.sh` and `tests/studio_app.sh` (both need ffmpeg).

**Something on screen.** `mint/ui/`: `hud.py` and `orb.py` for the orb, `effects.py` and
`flourishes.py` for small reactions to tool calls, `emotes.py` for expressions, `motion.py`
for paths and tricks, `critters.py` for agent creatures, `marks.py` for boxes and highlights.
All of it is Core Animation through PyObjC. `make demo` replays the tour so you can check animations without talking to Mint.

**An example skill.** Skills are Markdown how-tos Mint reads before a task. The ones shipped
with Mint live in `mint/resources/skills/<category>/<app>/<name>.md`; they are copied to a
user's `skills/` folder on first run. Follow the two examples: front matter (`title`, `when`,
`apps`), then `## Steps` naming real tools, then `## Notes`. Keep them general. Nothing that
only works on one person's setup.

**A background agent.** `mint/agents/`: `registry.py` holds the roster, `runtime.py` the tool
loop, `orchestrator.py` the tools Gemini uses to delegate.

**The launcher and Mint Ear** (Swift) are in `launcher/`. `install.sh` and `make app` both
compile them; there is no Xcode project.

**The screen-control engine** behind the `desktop` tool is a Swift package in `launcher/engine`
(adapted from jev-use; its [README](../launcher/engine/README.md) explains how Mint drives it).
`install.sh` and `make app` build it into the app as `Contents/MacOS/MintEngine`. For `make run`
from a checkout, build it once with `make engine` (it lands in `build/MintEngine`). It needs a
`TYPESAFE_API_KEY`; without one, Mint hides the `desktop` tool and uses `ui_act`. `launcher/ear/Packaged.swift` is the code that only
runs in the downloaded app (first-launch setup and the key dialog).

**The wake word model** (`models/hey_mint*`) is trained with `scripts/train_hey_mint.py`.

## Tests and lint

```sh
make lint        # ruff (syntax errors, undefined names) and the licence header in every source file
make test        # offline checks, in parallel (pytest-xdist), then the timing tests (marker "serial") alone
                 # workers = min(cores, RAM in GB / 2), at least 2 (an 8 GB Mac gets 4); `make test WORKERS=6` overrides
make test-serial # the same, one at a time: for a failure that only shows up in parallel
make test-all    # also the checks that use the network, AppleScript and ~/Documents/Mint (and real Vision text recognition)
make ci          # everything CI checks, on Python 3.12, which the app ships with (PYTHONS="3.11 3.12 3.13" for all)
```

**Before you push, run `make ci`.** It runs the same steps as GitHub's CI (licence headers, no personal or
local-only files, ruff, the Swift builds, the tests in UTC on Python 3.12) with no retries, so a pull request
goes up once and green. The tests run with an empty temporary home folder, like a fresh runner, so your own
Mint files and a running Hey Mint neither change the result nor get changed (the guard against tests
writing real files watches that home). `make test` gets an empty home too (`own_home` in `tests/conftest.py`);
its guard watches both that one and your real folders. `make test-all` keeps the real home. It lists files you have not
added to git yet (CI won't see them). Fix what it finds, fold the fixes into your commit, then push once; please don't push
fix after fix to an open pull request.

Tests that measure time, memory or wakeups are listed in `SERIAL_FILES` in `tests/conftest.py`; they
never run next to other workers. Tests must not depend on this Mac: its time zone, installed apps,
tools such as ffmpeg, fonts, or your accounts and settings (CI runs on a clean macOS runner in UTC).
Fake them in the test instead. In every test `agent_watch.installed` (Settings ▸ Your coding apps, the notch) finds
no Claude Code or Codex, and the fn key was never set in System Settings, as on a Mac just set up (`_a_mac_just_set_up` in
`tests/conftest.py`); a test that needs one says so. Not covered, fake these yourself: looking up a `claude` or `codex`
command (`claude_plan.binary`, `codex.binary`, `agent_mcp.available`), and Mint started as a process of its own. For the whole run the tests' system guard (`tests/system_guard.py`, `tests/conftest.py`)
blocks real apps and processes (osascript, `open`, the installed Hey Mint's MintRecorder...) and the meeting
detection's readings of this Mac (who holds the microphone, browser tabs, the calendar), so a thread that outlives
its test cannot reach them either; a hit names the thread that made it. A test that starts Google Chrome (headless,
local pages) gives it its own profile and `--use-mock-keychain` (`system_guard.CHROME_TEST_FLAGS`), or macOS shows
Keychain dialogs under `make ci`'s empty home. A test that starts a thread waits for it before it ends.

CI runs the lint and both test passes on macOS with Python 3.11-3.13 for every pull request and every
push to `main`, plus a quick Linux job that checks licence headers and local-only files. On CI a failed test is retried up to twice (shared runners are slow); each retry shows as a
"flaky test" warning on the run. Fix those tests: locally `make test` never retries.
GitHub is often short of Macs: a job that waits about 15 minutes for one is cancelled ("not acquired by Runner") and the
run turns red without a test having run. `.github/workflows/ci-retry.yml` starts those jobs again, up to five times
(`scripts/ci_retry_runners.py`). It leaves a run alone when a job really ran and failed, so red then means a real failure.

The status "CLA" on a pull request says whether everyone behind it has signed [CLA.md](../CLA.md). `.github/workflows/cla.yml`
sets it when CI starts and ends, and after a comment that signs or says `recheck` (`scripts/cla_check.py`, run from `main`).
Once a day it looks at every open pull request that is not green: CI does not run while a pull request has conflicts. It does not use
`pull_request_target`: GitHub blocks that event in public repositories unless a policy in the repository's settings allows it. A change to
this workflow only works once it is on `main`, so its own pull request cannot show it.

Keep tests fast: wait on an event or poll instead of sleeping a fixed time, shrink a timeout with `monkeypatch` instead of waiting it out, and stop test servers with `serve_forever(0.02)` (its default poll makes `shutdown()` take 0.5 s). `pytest -m serial` imports only the serial files (`SERIAL_FILES` in `tests/conftest.py`). The checks
are scripts in `tests/checks/` that print PASS/FAIL lines; `tests/test_checks.py` runs them
under pytest. Add a check next to the code you changed when you can.

## The guide website

The illustrated guide at [hey-mint.pages.dev](https://hey-mint.pages.dev/) is plain HTML in
`guide/`. Edit the page sources in `guide/src/*.html` (the landing page is `guide/src/index.html`; its design rules are in
[landing-design.md](landing-design.md)), then:

```sh
make guide                                  # rebuilds guide/*.html, the sitemap and the search index
python3 guide/serve.py                      # preview at http://localhost:8765
```

The pages for people who arrive from a search are in `guide/src/pages/`. Their names are in five lists in `guide/build.py`: `SEARCH_PAGES`
(in every footer), `APP_PAGES` (one per Mint app, `/mint-apps/<name>`, linked from its card on the front page), `COMPARE_PAGES`
(`/compare/<name>`, linked from `/compare`), `FEATURE_PAGES` (`/features/<name>`) and `NEWS_PAGES` (`/whats-new/<name>`: the launch and the
releases with something to show, each with a `"date"` in its comment). `/whats-new` lists the newest releases by itself, from `CHANGELOG.md`
(`{{releases 12}}`; `scripts/release.sh` rebuilds the site). A page needs something of its own to say: near-copies make all of them harder to find. A new file needs its name there; the build adds it to the sitemap. Write its links as if it
were at the top of the site, `mint-apps/peek`: the build makes them work one folder down. `{{pic peek}}`, `{{pals peek quit windows}}` and
`{{steps Mint Peek | ...}}` put in the app's drawing, the cards of related apps and how to get it. What they say about other apps comes from
those apps' own pages, with the date it was checked: look again when you edit one.

What people see when they share one of these pages is `guide/assets/share/<name>.png`. After a new page or a new headline, run
`python guide/make_share.py` (it needs Google Chrome, and makes only what changed), then `make guide`.

`brew install --cask shivatmax/tap/hey-mint` comes from [homebrew-tap](https://github.com/shivatmax/homebrew-tap). A workflow there looks for
a new release twice a day and updates the cask, so a release needs nothing extra.

The videos are recorded from the real app: `guide/make_scenes.py` plays each scene on a blank
desktop and records the whole screen at full resolution (the agent scene is a real agent run), and
`guide/encode_scenes.py` cuts sharp crops out of those recordings into `guide/media/` (needs `ffmpeg`).
Settings and the welcome window need no recording: `guide/make_settings_clips.py` and `guide/make_onboarding.py` draw the real
windows with made-up data and never show them (under a minute each). Run them after a change to either window. The two
clips `mint-apps` and `face-id` also play in the welcome tour (`TOUR` in `mint/ui/onboarding.py`), from the site.
`python3 guide/serve.py` previews the site with the same clean URLs as Cloudflare, and the same page for a wrong address
(`guide/404.html`, written by `guide/build.py`). What a search result calls each docs page is in `DOC_TITLES` there.

`make guide` also writes `guide/_headers`: the Content-Security-Policy and the other headers Cloudflare sends with every page.
Only this site's own scripts run, so no `onclick="..."` in a page, and a picture or service from another site needs its
address in `ALLOWED` in `guide/build.py` (the build stops and says so). `guide/serve.py` sends the same headers.

Changes to `guide/` on `main` are deployed to Cloudflare Pages by
`.github/workflows/cloudflare.yml` when the repository has the `CLOUDFLARE_API_TOKEN` and
`CLOUDFLARE_ACCOUNT_ID` secrets. Without them the job skips; deploy by hand with:

```sh
rsync -a --exclude '*.py' --exclude 'src/' --exclude '__pycache__/' guide/ /tmp/hey-mint-site/
npx wrangler pages deploy /tmp/hey-mint-site --project-name hey-mint --branch main
```

## Building the Mac app

```sh
make app
```

This builds `dist/Hey Mint.app` and `dist/Hey-Mint-<version>-arm64.dmg` (plus a `.sha256`)
that anyone with an Apple silicon Mac can install: no Python, Homebrew or Xcode needed on
their side. The first build takes a few minutes; later ones reuse `build/cache`.

What `packaging/build_app.sh` does:

1. Downloads a standalone Python 3.12 (checksum verified) and installs the libraries of `requirements.txt` into it: exactly
   the files listed in `packaging/locks/`, by version and sha256 (see below).
2. Copies `portaudio` into the app and relinks PyAudio to it (with `delocate`).
3. Fetches the wake word feature models (checksum verified), and checks that the voice lock model, which is not
   in the app, can still be downloaded with the checksum Mint expects.
4. Trims the runtime (tests, headers, pip, unused standard library, the `anthropic` library), strips local symbols
   and the Intel half of universal libraries, and imports every requirement with the app's Python.
5. Copies `mint/`, the wake word models and the example configs into `Contents/Resources/app`, then fetches the
   Claude add-on with the app's own Python and imports it.
6. Compiles the Swift launcher and the screen-control engine, draws the icon and writes
   `Info.plist` (with the permission prompts' wording).
7. Signs every binary, then the engine, then the app, then makes the DMG (LZMA). This part is `packaging/sign_app.sh`;
   `PHASE=app packaging/build_app.sh` stops before it.

**Size budget.** The build stops if the app or the DMG is over `MAX_APP_MB` / `MAX_DMG_MB` (at the top of the
script; the DMG's is in `sign_app.sh`), if `campplus.onnx` or `anthropic` is back in the app, or if compiled `.pyc` files land among the
libraries. Something most people never use belongs in `mint/core/extras.py`, fetched when needed. To move the
Claude add-on to a new version, change the wheel's address and sha256 there together, then run `make locks`.

**Locked libraries.** Nothing from PyPI gets into the app, or runs while it is built, unless its version and sha256 are in
`packaging/locks/*.txt`; the video add-on (`mint/core/video-addon.lock.txt`) works the same way on people's Macs. The
lists are written by `scripts/lock_deps.sh` (needs [uv](https://docs.astral.sh/uv/)), never by hand:

```sh
make locks                                  # after a change to requirements.txt or mint/core/extras.py
scripts/lock_deps.sh --video                # before a release: the newest yt-dlp (sites change, it has to keep up)
scripts/lock_deps.sh --upgrade              # the newest of everything: then build, test and try the app
```

People who have the video add-on get the new files with their first video after the update.

Build requirements: an Apple silicon Mac, `python3` 3.11+, the Xcode command line tools,
`brew install portaudio`, and `git` (the build id comes from the current commit). The version
comes from `pyproject.toml`; `VERSION=0.2.0 make app` overrides it.

**What the built app does on first launch.** It copies its code and models into
`~/Library/Application Support/Hey Mint`, points `.venv` there at the bundled Python, and
asks for the API keys (only the Gemini key is required). After an update it copies the new
code over; keys, memory, skills and settings stay. Hold <kbd>⌥</kbd> while opening it to
change the keys.

**Testing a build like a new user.** Quit Mint, move `~/Library/Application Support/Hey Mint`
aside, then open `dist/Hey Mint.app`. Put the folder back afterwards to keep your data.

### Signing and notarization

By default the app is signed ad hoc. That works, but people downloading it must click
**Open Anyway** in System Settings ▸ Privacy & Security once. To avoid that, sign with a
Developer ID (Apple Developer Program) and notarize:

```sh
xcrun notarytool store-credentials heymint --apple-id you@example.com --team-id TEAMID
SIGN_IDENTITY="Developer ID Application: Your Name (TEAMID)" NOTARY_PROFILE=heymint make app
```

With a Developer ID the hardened runtime is on, with the exceptions an embedded Python needs
(`packaging/entitlements.plist`).

Mint Face ID gives what it keeps only to versions signed with the certificate named in `mint-apps/face/Sources/Half.swift` (`static let ours`).
To publish your own, put your certificate there; `scripts/mint_apps.py` refuses to build it with another one. For a Developer ID use
`certificate leaf` instead of `certificate root`: the root is Apple's, and everybody has that one. If the certificate ever changes, faces
have to be taught again.

## Releasing a new version

Releases go through a pull request like every other change (`main` is protected). GitHub builds the app from the tag;
when its Macs are busy a maintainer builds the same tag with `packaging/build_app.sh` on their own Mac, in a neutral folder
(pip writes the folder's path into the app), and uploads the DMG, its `.sha256` and `latest.json`:

1. Make sure everything for the release is merged and "Unreleased" in `CHANGELOG.md` describes it. The video add-on
   should have the newest yt-dlp (`scripts/lock_deps.sh --video`).
2. Open the release pull request:

   ```sh
   scripts/release.sh 0.9.6
   ```

   It bumps `pyproject.toml` and `mint/__init__.py`, turns "Unreleased" into `## 0.9.6 (date)`, pushes
   `release/v0.9.6` and opens a pull request set to squash-merge itself once CI passes.
3. After it merges, tag GitHub's `main` (the script tags `origin/main` itself, never a local commit, and
   leaves your checkout alone):

   ```sh
   scripts/release.sh --tag 0.9.6
   ```

4. `.github/workflows/release.yml` builds the app on an Apple silicon runner (about five
   minutes), signs it in a second job (what runs during the build never sees the certificate) and publishes a GitHub Release with the DMG, its checksum, install steps and
   notes generated from the merged pull requests.

The **latest release** link in the README always points at the newest one. Running the
workflow by hand (Actions ▸ Release ▸ Run workflow) builds the app without publishing:
a dry run.

To have CI sign and notarize, add these repository secrets:

| Secret | What it is |
|---|---|
| `MACOS_CERT_P12` | Your Developer ID Application certificate exported as .p12, base64-encoded (`base64 -i cert.p12 \| pbcopy`) |
| `MACOS_CERT_PASSWORD` | The password you gave the .p12 |
| `MACOS_SIGN_IDENTITY` | `Developer ID Application: Your Name (TEAMID)` |
| `APPLE_ID`, `APPLE_TEAM_ID`, `APPLE_APP_PASSWORD` | For notarization; the password is an [app-specific password](https://support.apple.com/102654) |

If a release build fails, the error lines are shown as annotations on the workflow run's
summary page.

## Troubleshooting

| Problem | Fix |
|---|---|
| Mint can't click or type | Accessibility isn't granted to the app that runs it (your terminal when using `make run`). Grant it in System Settings ▸ Privacy & Security ▸ Accessibility. After rebuilding, macOS sometimes needs the switch turned off and on again. |
| Mint doesn't hear you | Microphone permission, then the input device in Mint's settings. `mint.log` says which microphone it opened. |
| `make app` stops at portaudio | `brew install portaudio` |
| `make app`: "Build on an Apple silicon Mac" | The bundled app is arm64 only; build on an M-series Mac, or use `./install.sh` on Intel. |
| The wake word check is skipped in `make test` | Its models are downloaded by `./install.sh`; run it once. |
| The downloaded app won't open | Not notarized: System Settings ▸ Privacy & Security ▸ Open Anyway. |
| Start over with a clean app | `./install.sh --remove` removes the dev app, its data and the login item. For the downloaded app, delete it and `~/Library/Application Support/Hey Mint`. |

## Memory rules for code that runs in Mint Lite

- A loop on your own thread that calls AppKit, Foundation or Quartz runs each pass inside `with pools.pool():`
  (`mint.core.pools`). The main thread's run loop drains autoreleased objects; a thread has no pool and leaks them.
  Full Mint has the same rule: `NSApp.windows()` on such a thread keeps every window it listed alive.
- Read a pasteboard picture from its bytes (`dataForType_("public.tiff")` into `NSBitmapImageRep`), never through
  `NSImage` + `TIFFRepresentation`: that kept ~50 MB per retina picture.
- A window or panel you build once is released after it has been hidden for a while (see `clipboard_window.release`
  and `dictation_live._View._release`); the next use builds it again.
- A file a child process appends to is opened with `mint.core.logs.open_capped`.
- No numpy: a dictation's loudness and formats go through `mint.voice.loud` (Accelerate, by ctypes). With ctypes, hand C a
  `bytes` or a `bytearray`, not a `c_float * n`: ctypes makes a class for every new `n`, which cost 4 MB.
- Lite replaces itself once as it starts (`lite.spare_memory`), to run with `MallocSpaceEfficient=1`: macOS's allocator then gives
  freed pages back. It reads that only before `main()`. To see a memory problem without it, start Lite with `MINT_LITE_AGAIN=1`.


## Setup and settings that need a reconnect

- `onboarding_step` holds the page shown, saved as it changes, and `onboarding_open` whether the window was open: macOS's
  "Quit & Reopen" never closes it. `onboarding.due()` decides at launch whether setup comes back.
- The voice session reads its voice, words and tool list only when it connects. A setting that changes one of them
  belongs in `RECONNECT_KEYS` (`mint/app/main.py`).

## Probing the Live models

`bench/live_sight_probe.py` measures how well a Live model sees a job's later screenshots (small print, small buttons), by the way they
are sent. `bench/live_image_probe.py` opens real Live sessions with drawn pictures (needs a Gemini key and uses its quota;
nothing is played or recorded). `pictures` compares the ways of handing a `look` picture to the model, by text or
with `--spoken`; `nonblocking` shows what a model does with a `NON_BLOCKING` tool. Run it again before changing how
tool results carry pictures, or for a new voice model.

Three more, run the same way (`--env-file`, `--trials`; requests are synthesised with `say` into files):

- `bench/turn_end_probe.py`: time from the last word to the first sound for different end-of-speech settings, and
  whether a pause cuts a request in two.
- `bench/talkover_probe.py`: talks over a running tool with Mint's real prompt and tools. Is the call lost, are both
  answered? Run it before changing `session.TALK_OVER`.
- `bench/seeing_probe.py`: a picture sent as the user begins to speak, against the `look` tool: speed, stale pictures,
  and what it costs questions that are not about the screen.

## Measuring the screen operator

`bench/operator_speed.py` measures the operator's loop offline: the real `_loop` against a pretend app, hands and
Claude session on virtual time, so it takes seconds and repeats exactly. It prints p50/p95 per stage, time to the first
action and to the finished job, and model calls and pictures per job. `--json out.json` saves a run, `--compare
old.json` sets one against another, `--no-stream` turns early steps off, and `--from-log` summarises the step times in
your own `~/Library/Logs/Mint/tools.log`. The model and app delays are settings in the file (`DELAYS`): use it to
compare two versions of the loop, not to quote real speeds. Run it before and after changing the loop.

`scripts/operator_bench.py` runs the real operator on real apps on your Mac (TextEdit, Notes, Calculator, Reminders):
each task sets itself up, checks its own result and cleans up (everything it makes is tagged `MintBench`). Besides
pass/fail it reports time, model turns, and whether Mint kept your front app and your pointer. `--only notes` runs a
subset, `--only complex` the hard ones (two requests at once, a change halfway, one request across two apps), `--brain claude|gemini` forces a brain. Results also go to `~/Library/Application Support/Mint/operator-bench.jsonl`.
It is not part of `make test` (it needs this Mac's apps and permissions).
