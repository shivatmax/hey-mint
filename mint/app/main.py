# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Entry point: `python -m mint`."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from mint.core import config

# Settings the voice session only reads when it connects: its voice and words, and which tools it has.
RECONNECT_KEYS = ("voice_name", "speaking_style", "reply_language", "personality", "operator_enabled",
                  "see_while_talking", "runs_on")
LOG_DIR = Path.home() / "Library" / "Logs" / "Mint"


def _will_terminate(mint) -> None:
    """Every way of quitting (menu, terminate:, SIGTERM, logout, restart) ends here: the conversation is saved, then
    the native speech model is freed and its helper stopped - exit() would otherwise run ggml's Metal teardown with the
    model still loaded and abort (SIGABRT in ggml_abort on every quit)."""
    try:
        from mint.app import lite_client
        lite_client.clear_mint_pid()
    except Exception:
        pass
    try:
        mint.close()
    finally:
        try:
            from mint.voice import local_speech
            local_speech.shutdown()
        except Exception:
            logging.getLogger("mint").debug("speech shutdown", exc_info=True)


def _parse() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="mint",
        description="Voice control for your Mac: Gemini Live reasons and talks, Jev drives the screen.",
    )
    parser.add_argument("--hands-free", "-w", action="store_true",
                        help="Wait for the wake word instead of streaming constantly. "
                             "Nothing is sent anywhere while asleep.")
    parser.add_argument("--wake-word", default=config.WAKE_WORD, choices=config.WAKE_WORDS,
                        help="Which wake word to listen for.")
    parser.add_argument("--wake-threshold", type=float, default=config.WAKE_THRESHOLD,
                        help="0-1. Lower triggers more easily. Default 0.5.")
    parser.add_argument("--sleep-after", type=float, default=config.SLEEP_AFTER,
                        help="Seconds of quiet before going back to sleep. Default 12.")
    parser.add_argument("--half-duplex", action="store_true",
                        help="Close the mic while Mint speaks (no interrupting). Default is automatic: "
                             "open when echo cancellation is available.")
    parser.add_argument("--no-ui", "--no-menu-bar", dest="no_ui", action="store_true",
                        help="No menu bar item and no HUD; terminal only.")
    parser.add_argument("--no-hud", action="store_true", help="Menu bar item only, no floating HUD.")
    parser.add_argument("--text", action="store_true",
                        help="Type instead of speaking. Mint still replies with audio.")
    parser.add_argument("--say", metavar="TEXT",
                        help="Send a request to the Mint that is already running, then exit.")
    parser.add_argument("--voice", default=None, help="Prebuilt voice, e.g. Zephyr, Puck, Charon, Kore.")
    parser.add_argument("--model", default=None, help="Override the Live model id.")
    parser.add_argument("--allow-shell", action="store_true", help="Enable the run_shell tool.")
    parser.add_argument("--allow-search", action="store_true",
                        help="Enable Google Search grounding. Needs a billed key.")
    parser.add_argument("--grant", action="store_true",
                        help="Ask macOS for Accessibility permission and show what to do next.")
    parser.add_argument("--verbose", action="store_true", help="Log every tool call and reconnect.")
    parser.add_argument("--keys", nargs="+", help=argparse.SUPPRESS)   # test aid: post key presses
    parser.add_argument("--ax", metavar="APP", help=argparse.SUPPRESS)  # test aid: accessibility census
    parser.add_argument("--script", metavar="JSON", help=argparse.SUPPRESS)  # test aid: [[tool, args], ...]
    parser.add_argument("--demo", action="store_true",
                        help="Play a tour of the HUD animations and effects, without Gemini, then quit.")
    parser.add_argument("--tool", nargs=2, metavar=("NAME", "JSON"),
                        help="Run one tool directly, without Gemini, print its result and exit. "
                             "Run through the app to use its permissions: "
                             "open -n ~/Applications/Mint.app --args --tool NAME '{...}'")
    parser.add_argument("--doctor", action="store_true",
                        help="Check the key, permissions, runtime and setup; print a checklist and exit.")
    parser.add_argument("--json", action="store_true",
                        help="With --doctor: print the checks as JSON (no keys, names or home paths).")
    return parser.parse_args()


# --- helper commands -------------------------------------------------------------

def _say(text: str) -> int:
    """Hand a request to the running Mint (or to the Ear, which starts it)."""
    from mint.core import say_box
    if say_box.put(text):
        if say_box.taken():
            return 0
        print("Mint hasn't picked that up. Is it open? If it is, it may be an older Hey Mint than this one: restart it, or update "
              "the app. (It is still done if Mint opens within three minutes.)", file=sys.stderr)
        return 1
    print("Nothing was sent: the text is empty or too long, or its folder can't be written.", file=sys.stderr)
    return 1


def _host_app() -> str:
    """Name of the .app that ultimately launched this process.

    The immediate parent is the shell, so walk up the tree until a bundle
    appears. That bundle is what owns the Accessibility grant.
    """
    pid = os.getppid()
    for _ in range(12):
        probe = subprocess.run(["ps", "-o", "ppid=,comm=", "-p", str(pid)],
                               capture_output=True, text=True, check=False)
        parts = probe.stdout.strip().split(None, 1)
        if len(parts) != 2:
            break
        parent, command = parts
        bundles = [name for name in re.findall(r"/([^/]+)\.app/", command) if name != "Python"]
        if bundles:
            return bundles[0]
        try:
            pid = int(parent)
        except ValueError:
            break
        if pid <= 1:
            break
    return "your terminal app"


def _grant() -> int:
    from mint.tools import fastinput

    host = _host_app()
    if fastinput.has_accessibility():
        print(f"Accessibility is already granted to {host}. Nothing to do.")
        return 0
    print(f"Asking macOS for Accessibility on behalf of: {host}\n")
    fastinput.request_accessibility()
    print(
        "A system dialog should have appeared.\n"
        "  1. Click 'Open System Settings'.\n"
        f"  2. Find {host} in the list - it is there now, because it just asked - and turn it ON.\n"
        f"  3. Quit {host} completely (Cmd-Q) and reopen it.\n"
        "  4. Check:  ./run.sh --grant\n")
    return 0


def _run_tool(name: str, raw: str) -> int:
    """Test harness: one tool, no model. Deterministic, and it runs with the
    permissions of whatever launched it - through Mint.app, Mint's own."""
    import json

    if not (sys.stdin and sys.stdin.isatty()):
        _log_to_file()
    os.environ["MINT_DEBUG"] = "1"   # show each internal step
    from mint.tools import registry as tools

    started = time.monotonic()
    result, image = asyncio.run(tools.dispatch(name, json.loads(raw or "{}")))
    print(f"==== tool {name} ({time.monotonic() - started:.2f}s): {result}"
          + (" [+ image]" if image else ""), flush=True)
    return 0


def _run_script(path: str) -> int:
    """Test aid: run several tools in order in ONE process, e.g.
    [["open_app", {"name": "ChatGPT"}], ["sleep", 2], ["type_text", {"text": "hi"}]].
    One process matters: each separate Mint.app launch hands activation to
    another app when it quits, which moved focus mid-test."""
    import json

    if not (sys.stdin and sys.stdin.isatty()):
        _log_to_file()
    os.environ["MINT_DEBUG"] = "1"
    from mint.tools import registry as tools

    for name, arguments in json.loads(Path(path).read_text()):
        if name == "sleep":
            time.sleep(float(arguments))
            continue
        if name == "request":           # what the user "said", for tools that check the request
            from mint.app import live
            live.typed(str(arguments))
            continue
        started = time.monotonic()
        result, image = asyncio.run(tools.dispatch(name, arguments or {}))
        print(f"==== script {name} ({time.monotonic() - started:.2f}s): {result}"
              + (" [+ image]" if image else ""), flush=True)
    return 0


def _post_keys(specs: list[str]) -> int:
    """Test aid: press keys in order, e.g. `cmd+j t i m e return`, with a
    short pause between. Run through Mint.app so it has Accessibility."""
    from mint.tools import fastinput

    if not (sys.stdin and sys.stdin.isatty()):
        _log_to_file()
    pid = None
    for spec in specs:
        if spec.startswith("sleep="):
            time.sleep(float(spec[6:]))
            continue
        if spec.startswith("pid="):          # later keys go straight to this process
            pid = int(spec[4:])
            continue
        *mods, key = spec.split("+")
        print(f"==== keys {spec}: {fastinput.press_key(key, mods or None, pid=pid)}", flush=True)
        time.sleep(0.12)
    return 0


def _ensure_desktop_voice() -> None:
    """Make Desktop Voice an invisible engine. It is started on demand by the
    desktop bridge, the first time a screen action needs it - not at launch."""
    subprocess.run(["defaults", "write", "local.jev-use", "Headless", "-bool", "YES"], check=False)


LOG_MAX = 5 * 1024 * 1024     # mint.log is rotated past this size...
LOG_BACKUPS = 2               # ...into mint.log.1 and mint.log.2: about 15 MB at most (it grew for ever, mode 644)


def _shift_logs(path: Path) -> Path:
    """mint.log.1 -> .2 ... (the oldest dropped); -> the free mint.log.1."""
    for i in range(LOG_BACKUPS, 1, -1):
        older = path.with_name(f"{path.name}.{i - 1}")
        if older.exists():
            os.replace(older, path.with_name(f"{path.name}.{i}"))
    return path.with_name(f"{path.name}.1")


class _LogFile:
    """mint.log as stdout/stderr: owner-only (0600), rotated at LOG_MAX by copying it to mint.log.1 and emptying
    it in place - the file descriptor stays the same, which faulthandler (kill -USR1) and child processes hold."""

    CHECK_EVERY = 64 * 1024   # bytes written between size checks

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        os.fchmod(fd, 0o600)                       # an older log keeps its mode otherwise
        self._stream = os.fdopen(fd, "a", buffering=1)
        self._since = 0
        self._rotate_if_big()

    def _rotate_if_big(self) -> None:
        with self._lock:
            try:
                self._stream.flush()
                if os.fstat(self._stream.fileno()).st_size <= LOG_MAX:
                    return
                backup = _shift_logs(self.path)
                fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                os.fchmod(fd, 0o600)
                with open(self.path, "rb") as source, os.fdopen(fd, "wb") as target:
                    while chunk := source.read(1 << 20):
                        target.write(chunk)
                os.ftruncate(self._stream.fileno(), 0)     # O_APPEND: the next line goes at the start
            except OSError:
                pass

    def write(self, text: str) -> int:
        written = self._stream.write(text)
        self._since += len(text)
        if self._since >= min(self.CHECK_EVERY, LOG_MAX):
            self._since = 0
            self._rotate_if_big()
        return written

    def __getattr__(self, name):                   # flush, fileno, isatty, encoding, buffer, close...
        return getattr(self._stream, name)


def _open_log(path: Path) -> _LogFile:
    return _LogFile(path)


def _log_to_file() -> Path:
    """When there is no terminal (the app bundle), send all output to a log file."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    path = LOG_DIR / "mint.log"
    stream = _open_log(path)
    sys.stdout = sys.stderr = stream
    stamp = time.strftime('%Y-%m-%d %H:%M:%S')
    if os.environ.get("MINT_EAR_RELOAD") == "unload":
        # The Ear loads Mint again after it unloaded itself to free memory: not a restart, so no "started" banner
        # (twenty-five of them in a day read as crashes).
        print(f"[reloaded {stamp} - Mint had unloaded itself while idle]", flush=True)
    else:
        print(f"\n==== Mint started {stamp} ====", flush=True)
    return path


# --- main ------------------------------------------------------------------------

def _memory_profile() -> None:
    """While ~/Library/Application Support/Mint/profile-memory exists: what holds Mint's memory, by source line,
    into mint.log every 2 minutes (tracemalloc; off otherwise - it slows allocation a little)."""
    import threading
    import tracemalloc
    tracemalloc.start(6)

    def report() -> None:
        while True:
            time.sleep(120)
            snap = tracemalloc.take_snapshot().filter_traces([tracemalloc.Filter(False, tracemalloc.__file__)])
            total = sum(s.size for s in snap.statistics("filename"))
            lines = [f"  [memory] Python objects: {total / 1e6:.0f} MB; biggest:"]
            for stat in snap.statistics("lineno")[:18]:
                frame = stat.traceback[0]
                where = "/".join(frame.filename.split("/")[-2:])
                lines.append(f"    {stat.size / 1e6:6.1f} MB  {stat.count:7d}  {where}:{frame.lineno}")
            lines.append("  [memory] by caller (6 frames):")
            for stat in snap.statistics("traceback")[:6]:
                lines.append(f"    {stat.size / 1e6:6.1f} MB  {stat.count:7d}  " + " <- ".join(
                    f"{'/'.join(f.filename.split('/')[-2:])}:{f.lineno}" for f in list(stat.traceback)[:6]))
            print("\n".join(lines), flush=True)
    threading.Thread(target=report, name="memory-profile", daemon=True).start()


PENDING_MAX_AGE = 120.0
PENDING_MAX_LINES = 20


def take_pending_opens(folder) -> list:
    """Read and remove the Ear's queued notes (one small file each, pending-open.<n>.<what>; always removed, so a stale one
    never replays at a later start). A note the Ear writes while this runs is either read or lost, never replayed later: there
    is no file to rewrite. -> the newest PENDING_MAX_LINES lines, oldest first."""
    lines = []
    try:
        files = sorted(folder.glob("pending-open.*"))
    except OSError:
        return []
    for path in files:
        try:
            lines.append(path.read_text().strip())
        except OSError:
            pass
        try:
            path.unlink()
        except OSError:
            pass
    return lines[-PENDING_MAX_LINES:]


def run_pending_opens(lines, fire, now: float | None = None, launch_reason: str = "", since: float | None = None) -> list:
    """The Ear queues "<epoch ms> <what>" for what it was asked while Mint loaded; the answer happens here once Mint is up. A line
    counts when it is 0..120 s old (a future stamp is refused) and was queued before the observers began (`since`, taken just
    before they were registered: a later ask was heard live by them); each action runs once (its last occurrence decides the
    order); Settings is not opened again when the launch already opened it. -> the reasons acted on."""
    now = time.time() if now is None else now
    last: dict = {}
    for index, line in enumerate(lines[-PENDING_MAX_LINES:]):
        stamp, _, what = line.partition(" ")
        try:
            asked = float(stamp) / 1000.0              # the Ear stamps in milliseconds
            age = now - asked
            heard = since is not None and asked >= since
        except ValueError:
            continue
        what = what.strip()
        if 0 <= age <= PENDING_MAX_AGE and not heard and what in ("settings", "talk", "console"):
            last[what] = index
    done = []
    for what in sorted(last, key=last.get):
        if what == launch_reason:
            continue
        fire({"settings": "open_settings", "talk": "wake", "console": "console_open"}[what])
        done.append(what)
    return done


async def stop_all(mint) -> None:
    """The menu bar's "Stop what I'm doing": everything spoken "stop" ends, and the background jobs too."""
    from mint.agents.runtime import hub
    hub.cancel("all")
    await mint.stop_everything("menu")


def halt_from_menu(on: bool) -> None:
    """The menu bar icon (Mint Lite) asked to pause or resume everything: automations.halt stops running jobs, so off the main thread."""
    from mint.tools import automations
    threading.Thread(target=automations.halt, args=(on, "menu bar"), daemon=True).start()


SHOWS_MINT_REASONS = ("notch", "settings")      # a click on the Ear's resting notch / the app icon: something must show


def peek_if_hidden(reason: str, hud) -> bool:
    """Mint was started because the user clicked its notch (or the app icon). A Mint set to stay hidden would load
    into a plain black notch and look dead (the notch "crashed"): bring it out for the moment, as a reply does.
    It hides again by itself when it falls asleep. True when it was brought out."""
    if reason not in SHOWS_MINT_REASONS or hud is None or not getattr(hud, "hidden", False):
        return False
    hud.set_hidden(False, peek=True)
    return True


def hover_start(reason: str, notch_ui) -> bool:
    """Mint was started by the pointer resting on the Ear's notch (reason "notch"): its notch opens the hover at once
    if the pointer is still there. (A click starts it the same way; the pointer is on the notch then too.)"""
    if reason != "notch" or notch_ui is None or not hasattr(notch_ui, "start_hovered"):
        return False
    return bool(notch_ui.start_hovered())


def reopen_response(setup_unfinished: bool, resume_setup, fire) -> str:
    """The app opened again while Mint runs (Dock, Spotlight, Launchpad): something visible must answer. Setup not
    finished: setup again, where it was left. Otherwise Settings - the console would show nothing for a Mint that stays hidden."""
    if setup_unfinished:
        resume_setup()
        return "setup"
    fire("open_settings")
    return "settings"


def main() -> int:
    args = _parse()
    if args.doctor:
        from mint.app import doctor
        return doctor.run(verbose=args.verbose, as_json=args.json)
    if os.path.exists(os.path.expanduser("~/Library/Application Support/Mint/profile-memory")) and not args.say:
        _memory_profile()

    if args.say:
        return _say(args.say)
    if args.grant:
        return _grant()
    if args.tool:
        return _run_tool(*args.tool)
    if args.keys:
        return _post_keys(args.keys)
    if args.script:
        return _run_script(args.script)
    if args.ax:
        if not (sys.stdin and sys.stdin.isatty()):
            _log_to_file()
        from mint.screen import axkit
        print("==== ax\n" + axkit.dump(args.ax), flush=True)
        return 0
    if args.demo:
        if not (sys.stdin and sys.stdin.isatty()):
            _log_to_file()
        from mint.app import demo
        return demo.main()

    interactive = sys.stdin is not None and sys.stdin.isatty()
    log_path = None if interactive else _log_to_file()
    # `kill -USR1 <pid>` writes every thread's stack to the log: for a hang.
    import faulthandler
    import signal as _signal
    faulthandler.register(_signal.SIGUSR1, file=sys.stderr, all_threads=True)
    from mint.core import profiler
    profiler.install()                # kill -USR2 <pid>: a one-minute profile of where time goes

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )

    if args.voice:
        config.VOICE = args.voice
    if args.model:
        config.MODEL = args.model
    if args.allow_shell:
        config.ALLOW_SHELL = True
    if args.allow_search:
        config.ALLOW_SEARCH = True

    # The app (hands-free) starts without a key on a first run: onboarding asks for it, and the session waits.
    problems = [] if args.hands_free and not args.text else config.preflight()
    if problems:
        print("Cannot start:\n", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}\n", file=sys.stderr)
        return 1

    _ensure_desktop_voice()

    # The on-device text recognizer takes ~26s to load the first time and ~0.1s
    # after; load it now so the first click_text does not stall.
    from mint.screen import ocr
    threading.Thread(target=ocr.warm_up, name="ocr-warm-up", daemon=True).start()

    def app_map_start() -> None:
        """Once: link-only "connectors" go to the Trash; the app map is made on the first run and re-made when an
        app folder changed (a few stat calls)."""
        time.sleep(20)                                     # after the session is up: no competition at start
        try:
            from mint.tools import app_map
            app_map.cleanup_links()
            if not app_map.MAP_FILE.exists() or app_map.changed():
                logging.getLogger("mint.tools.app_map").info("app map: %s", app_map.rebuild("start"))
        except Exception:
            logging.getLogger("mint.tools.app_map").exception("app map at start")
    threading.Thread(target=app_map_start, name="app-map-start", daemon=True).start()

    def expire_recordings() -> None:
        """Dictation recordings older than dictation.AUDIO_DAYS go, starred ones' too (their text stays)."""
        time.sleep(30)
        try:
            from mint.voice import dictation
            dictation.expire_audio()
        except Exception:
            logging.getLogger("mint.voice.dictation").exception("expiring dictation recordings")
    threading.Thread(target=expire_recordings, name="expire-recordings", daemon=True).start()

    def recheck_connections() -> None:
        """Connected apps checked for real once Mint has settled: a revoked token or a lost vault key shows as
        "needs sign-in" instead of a stale "Connected" (audit, Dec 2026). In the background, time-boxed."""
        time.sleep(45)
        try:
            from mint.tools import hub
            hub.reverify_later(live=True)
        except Exception:
            logging.getLogger("mint.tools.hub").exception("re-checking connections at start")
    if not args.text:
        threading.Thread(target=recheck_connections, name="recheck-connections", daemon=True).start()

    def meetings_upkeep() -> None:
        """Meetings v2, once at start and then daily: meeting audio older than the 15/30-day window goes (the notes
        stay), the last days' minutes, the search index; the brief before calendar meetings when turned on."""
        time.sleep(60)
        log = logging.getLogger("mint.tools.meetings")
        from mint.core import prefs
        from mint.tools import meeting_context
        try:
            if prefs.get("meeting_brief"):       # (it rests by itself while Mint Meetings is off)
                meeting_context.start_watch()
        except Exception:
            log.exception("meeting brief")
        while True:
            try:
                from mint.tools import meeting_window, minutes
                steps = ((meeting_window, "sweep"), (minutes, "update_recent"), (meeting_context, "reindex_all"))
            except Exception:
                log.exception("meetings upkeep")
                steps = ()
            for module, step in steps:
                try:
                    getattr(module, step)()
                except Exception:
                    log.exception("%s.%s", module.__name__, step)
            time.sleep(24 * 3600)
    if not args.text:
        threading.Thread(target=meetings_upkeep, name="meetings-upkeep", daemon=True).start()

    def fetch_addons() -> None:
        """What this user relies on but the app doesn't carry (the voice lock's model, the Claude add-on): got
        quietly after an update or on a new Mac. Nothing runs when all of it is there."""
        time.sleep(10)
        try:
            from mint.core import extras
            extras.fetch_in_background(*extras.needed())
        except Exception:
            logging.getLogger("mint.core.extras").exception("fetching add-ons")
    threading.Thread(target=fetch_addons, name="fetch-addons", daemon=True).start()

    def tidy_old_files() -> None:
        time.sleep(90)
        try:
            from mint.core import housekeeping
            housekeeping.run()
        except Exception:
            logging.getLogger("mint.core.housekeeping").exception("removing old files")
    threading.Thread(target=tidy_old_files, name="old-files", daemon=True).start()

    from mint.tools import fastinput
    if not args.text and not fastinput.has_accessibility():
        print("Note: no Accessibility permission yet, so clicking, typing, scrolling and key presses in\n"
              "other apps wait for it. Mint asks for it the first time a request needs it.\n",
              file=sys.stderr)

    from mint.app.session import Mint

    hands_free = args.hands_free and not args.text
    use_ui = not args.no_ui

    if not use_ui:
        mint = Mint(text_mode=args.text, hands_free=hands_free, wake_word=args.wake_word,
                        wake_threshold=args.wake_threshold, sleep_after=args.sleep_after,
                        half_duplex=True if args.half_duplex else None)
        try:
            asyncio.run(mint.run())
        except (KeyboardInterrupt, asyncio.CancelledError):
            print("\nStopped.")
        finally:
            mint.close()
        return 0

    # With the menu bar and HUD, Cocoa owns the main thread (it will run nowhere
    # else) and the session runs on a worker thread beside it.
    # Started by Mint Ear (Mint.app)? Take the hand-over first: it holds what the
    # microphone heard while this app was not loaded (mint/app/ear.py).
    from mint.app import ear
    from mint.ui import presence as ui
    ear_link = ear.connect()
    presence = ui.Presence(wake_word=args.wake_word, hands_free=hands_free,
                           show_hud=not args.no_hud,
                           log_path=str(log_path) if log_path else None)
    mint = Mint(text_mode=args.text, hands_free=hands_free, wake_word=args.wake_word,
                    wake_threshold=args.wake_threshold, sleep_after=args.sleep_after,
                    half_duplex=True if args.half_duplex else None, ui=presence)
    mint.ear = ear_link

    def submit(coroutine) -> None:
        """Run a coroutine on the session's loop from the Cocoa thread, and
        report its failure - run_coroutine_threadsafe otherwise swallows it."""
        if mint.loop is None:
            coroutine.close()
            print("  [ignored: the session is not running yet]", flush=True)
            return
        future = asyncio.run_coroutine_threadsafe(coroutine, mint.loop)

        def report(done):
            if done.exception() is not None:
                print(f"  [request failed: {done.exception()!r}]", flush=True)
        future.add_done_callback(report)

    def in_session(coroutine_factory):
        def run():
            submit(coroutine_factory())
        return run

    presence.on("wake", in_session(lambda: mint.wake_up("menu bar")))
    presence.on("talk_hold", in_session(lambda: mint.hold_to_talk(True)))
    presence.on("talk_release", in_session(lambda: mint.hold_to_talk(False)))
    presence.on("grant", fastinput.request_accessibility)

    # The console (⌘J) is for typing. It does not open the microphone: in
    # testing, room audio picked up while the console was open was answered
    # as a request. "Hey Mint" still works as usual.
    presence.on("submit", lambda text: submit(mint.inject_text(text)))

    async def dismiss():
        mint.dismiss()
    presence.on("dismiss", in_session(dismiss))
    presence.on("sleep", in_session(dismiss))     # the moon button and "Go to sleep"
    presence.on("stop", in_session(lambda: mint.stop_everything("button")))
    presence.on("stop_all", in_session(lambda: stop_all(mint)))     # the menu's Stop: screen work, jobs and speech
    presence.on("new_session", in_session(lambda: mint.new_session("button")))

    async def compact():
        result = await mint.compact("button")
        if result.startswith(("There is nothing", "Could not")):
            presence.chat_note(result)
    presence.on("compact", in_session(compact))

    from mint.core import parts, prefs

    def setting_changed(key, value):
        if key == "mic":
            mint.set_paused(not prefs.hears())
        elif key == "voice_on":
            mint.set_paused(not prefs.hears())
            mint.set_voice(prefs.speaks())
            presence.refresh()
            from PyObjCTools import AppHelper
            AppHelper.callAfter(presence.register_shortcuts)      # (the talk keys are the voice's)
            revoice_later()                           # (the model is told whether the user talks or types)
            if not prefs.voice():
                presence.fire("talk_release")         # (the talk keys held right now: nobody sees them let go)
            if prefs.voice():
                mint.refresh_voice_lock()             # (left alone while it was off)
                threading.Thread(target=own_wake_word, daemon=True, name="wake-word-for-name").start()
        elif key == "assistant_on":
            if value is False and power.can_restart():
                power.restart("Notch and chat was switched off", code=power.SWITCHED_CODE)
            elif value is False:                 # run from a terminal: nobody is there to open Settings again
                power.quit_fully(reason="Notch and chat was switched off")
        elif key == "voice":
            mint.set_voice(prefs.speaks())
            presence.refresh()
        elif key == "shortcuts" or key in parts.SWITCHED.values() or key == parts.PREF:
            from PyObjCTools import AppHelper
            AppHelper.callAfter(presence.register_shortcuts)
            if key in (parts.SWITCHED["clipboard"], parts.PREF):        # (installed by itself: its switch may be on already)
                from mint.tools import clipboard as clip_tools
                clip_tools.switched()
            if key == parts.SWITCHED["meetings"] and not value:
                from mint.tools import meetings
                threading.Thread(target=meetings.switched_off, daemon=True, name="meetings-off").start()
        elif key.startswith("clipboard_") and "mint.tools.clipboard" in sys.modules:
            sys.modules["mint.tools.clipboard"].rule_changed(key)
        elif key == "listen_while_working":
            mint.listen_while_working = bool(value)
        elif key in ("voice_lock", "wake_phrase", "wake_models", "quiet_while_waiting", "wake_sensitivity"):
            mint.refresh_voice_lock()             # reloads the wake word models and the mic mode too
        elif key in ("theme", "position", "face"):
            presence.refresh()
        elif key in ("input_device", "output_device", "echo_cancellation", "bluetooth_mic"):
            mint.apply_audio_settings()
        elif key == "assistant_name":
            rename_later()
        elif key in RECONNECT_KEYS:
            revoice_later()                   # applies at a reconnect, once Mint is quiet

    # A new voice or speaking style (Settings, or set_voice): once the typing
    # stops, reconnect when Mint is quiet; the conversation carries on.
    revoice_timer = [None]

    def revoice_later():
        if revoice_timer[0] is not None:
            revoice_timer[0].cancel()
        revoice_timer[0] = threading.Timer(1.5, revoice_now)
        revoice_timer[0].start()

    def revoice_now():
        from mint.tools import extra as extra_tools
        print(f"  [voice setting: {prefs.get('voice_name') or config.VOICE}"
              + (f", style '{prefs.get('speaking_style')}'" if prefs.get("speaking_style") else "") + "]", flush=True)
        extra_tools.schedule_voice_reconnect(mint)

    # A new name: wait until the typing stops, then build "Hey <name>" if it
    # does not exist yet, and start a fresh conversation under the new name.
    rename_timer = [None]

    def rename_later():
        if rename_timer[0] is not None:
            rename_timer[0].cancel()
        rename_timer[0] = threading.Timer(2.0, rename_now)
        rename_timer[0].start()

    def rename_now():
        print(f"  [assistant renamed: {prefs.name()}]", flush=True)
        presence.refresh()
        own_wake_word()
        mint.refresh_voice_lock()           # reloads the wake model for the name
        restart = getattr(mint, "new_session", None)
        if restart is not None and mint.loop is not None:
            asyncio.run_coroutine_threadsafe(restart("rename"), mint.loop)

    def own_wake_word():
        """Build "Hey <name>" if there is none yet. (Not while voice is off: when it goes on.)"""
        from mint.voice import wake
        name = prefs.name()
        if prefs.voice() and not wake.ready(name):
            presence.action(f"Setting up “Hey {name}”…")
            try:
                report = wake.train_name(name, progress=presence.action)
                print(f"  [wake word ready: {report}]", flush=True)
                from mint.voice import voicelock
                presence.action(f"“Hey {name}” is ready" + (" - retrain your voice so the voice lock knows it"
                                                            if voicelock.lock.enrolled else
                                                            " - Settings ▸ Voice ▸ Record 4 takes makes it sure of "
                                                            "your voice"))
            except Exception as error:
                print(f"  [could not set up 'Hey {name}': {error}; 'Hey Mint' still works]", flush=True)
                presence.action(f"Could not set up “Hey {name}” - “Hey Mint” still works")
            mint.refresh_voice_lock()

    prefs.on_change(setting_changed)
    if not prefs.hears():
        mint.set_paused(True)

    def train_voice(plain: bool = False):
        """Guided enrolment: the window on the main thread, the audio from the session. plain: the low-power
        voiceprint, recorded through the plain microphone (no echo cancellation) - Mint then waits for "Hey Mint"
        on the plain mic with the voice lock still on (voicelock.plain)."""
        from PyObjCTools import AppHelper

        from mint.voice import enroll

        if mint.enroller is not None:
            return
        busy_with = getattr(mint, "_in_call", "") or getattr(mint, "_mic_lent_to", "")
        if busy_with:
            # 8 Oct: training started while Google Meet held the mic heard nothing, and was cancelled.
            presence.action(f"{busy_with} is using the microphone - end the call, then train your voice")
            print(f"  [voice training not started: {busy_with} is using the microphone]", flush=True)
            return
        if not prefs.hears():
            prefs.hear_again()                  # enrolment needs the microphone
        from mint.core import extras
        extras.fetch_in_background(extras.VOICE_MODEL)      # ready by the time the sentences are read
        # Record through the microphone this voiceprint will be checked on: echo cancellation (on speakers) for the
        # usual one, the plain mic for the low-power one - a voiceprint checked through the other mic turned the
        # user away (7-8 Oct).
        set_mode = getattr(mint.audio, "set_mode", None)
        if set_mode is not None:
            set_mode(quiet_asleep=plain, reason="voice training: the microphone this voiceprint is for")

        def start():
            enroller = None

            def cancel():
                if enroller is not None:
                    enroller.cancel()
                mint.enroller = None
                mint.refresh_voice_lock()           # back to the usual microphone mode
                print("  [voice training cancelled]", flush=True)

            window = enroll.EnrollWindow(on_cancel=cancel)
            window.show()

            def done(ok, message):
                mint.enroller = None
                mint.refresh_voice_lock()
                AppHelper.callAfter(window.done, ok, message)

            enroller = enroll.Enroller(
                on_update=lambda *a: AppHelper.callAfter(window.update, *a),
                on_done=done,
                on_level=lambda level: AppHelper.callAfter(window.level, level),
                plain=plain)
            mint.enroller = enroller
            enroller.start()
            print("  [voice training started]", flush=True)

        # The microphone switch above takes a moment; start once it has settled.
        threading.Timer(2.5 if set_mode is not None else 0.0, lambda: AppHelper.callAfter(start)).start()

    def forget_voice():
        from mint.voice import voicelock
        # The voiceprints, the enrolment audio they came from and the personal "Hey Mint" models (audit, Dec 2026:
        # only the voiceprint JSON was deleted; the raw recordings stayed on disk).
        try:
            gone = voicelock.forget_all()
        except OSError as error:
            from mint.core import prefs
            from mint.tools import everyday as skills
            mint.refresh_voice_lock()
            print(f"  [voice not fully forgotten: {error}]", flush=True)
            skills.notify(prefs.name(), f"Your voice wasn't fully forgotten: Mint {error}. Try again, or delete "
                                        "those files in Finder.")
            return
        mint.refresh_voice_lock()           # also reloads the wake word: back to the general model
        try:
            from mint.tools import meeting_voices  # the voices Mint learned from meetings go too
            meeting_voices.forget_all()
        except Exception:
            logging.getLogger("mint.tools.meetings").exception("forgetting meeting voices")
        print(f"  [voice forgotten: {len(gone)} file(s) deleted - voiceprints, enrolment recordings, "
              "personal wake model, meeting voices]", flush=True)

    settings_window = [None]

    def open_settings(page=None, anchor=""):    # page: a Settings page key ("accounts"...), else the last one;
                                                # anchor: a part of that page to scroll to ("telegram")
        from PyObjCTools import AppHelper

        from mint.ui.settings import SettingsWindow

        def show():
            if not page:
                prefs.check_file()                      # (Lite may just have written settings_goto)
            if page == "notch_board" or not page and prefs.get("settings_goto") == "notch_board":
                from mint.ui import notch_studio        # "Customize your notch" is a window of its own
                if not page:
                    prefs.set("settings_goto", "")
                notch_studio.open_studio()
                return
            if settings_window[0] is None:
                settings_window[0] = SettingsWindow({
                    "train_voice": lambda: presence.fire("train_voice"),
                    "train_voice_plain": lambda: presence.fire("train_voice_plain"),
                    "forget_voice": lambda: presence.fire("forget_voice"),
                    "audio_status": lambda: ((f"{mint._mic_lent_to} has the microphone - "
                                              if mint._mic_lent_to else "")
                                             + (f"in a {mint._in_call} call (wake word only) - "
                                                if getattr(mint, "_in_call", "") else "")
                                             + getattr(mint.audio, "status", "")),
                    "mic_test": lambda on_level, on_done: __import__("mint.voice.mictest", fromlist=["run"]).run(
                        mint, on_level, on_done),
                    "mic_on": prefs.hear_again,
                })
            settings_window[0].show(page)
            if anchor:
                settings_window[0].select(page or settings_window[0].page_key, anchor=anchor)
        AppHelper.callAfter(show)

    presence.on("open_settings", open_settings)
    from mint.tools import setup_guide  # "connect Telegram": Settings at Telegram (setup_guide.open_setup)
    setup_guide.set_opener(lambda page, anchor="": presence.fire("open_settings", page, anchor))

    # Meeting notes from the menu bar: one click starts a silent recording of the call and your mic.
    def meeting(action: str):
        from mint.tools import meetings

        def run():
            result = (meetings.start() if action == "start" else meetings.start(video=True) if action == "video"
                      else meetings.stop())
            print(f"  [meeting {action}] {result}", flush=True)
            presence.action(("● Recording the meeting" if meetings.is_recording() else result)[:90])
        if action == "folder":
            subprocess.run(["open", str(meetings.meetings_root())], check=False)
            return
        threading.Thread(target=run, daemon=True, name=f"meeting-{action}").start()
    presence.on("meeting_start", lambda *_: meeting("start"))
    presence.on("meeting_stop", lambda *_: meeting("stop"))
    presence.on("meeting_video", lambda *_: meeting("video"))
    presence.on("meeting_folder", lambda *_: meeting("folder"))
    presence.on("train_voice", train_voice)
    presence.on("train_voice_plain", lambda: train_voice(plain=True))
    presence.on("forget_voice", forget_voice)

    def customise():
        from mint.core import custom
        if not custom.PATH.exists():
            example = custom.PATH.with_name("custom.example.json")
            custom.PATH.write_text(example.read_text() if example.exists() else "{}\n")
        subprocess.run(["open", "-e", str(custom.PATH)], check=False)

    presence.on("customise", customise)

    def forget():
        """Menu ▸ Forget conversation history: everything said and what Mint learned from it (the log, its archive
        and search index, the summary, the memory bank). Asked first: it can't be undone. Skills stay."""
        def ask() -> None:
            import AppKit
            AppKit.NSApp.activateIgnoringOtherApps_(True)
            alert = AppKit.NSAlert.alloc().init()
            alert.setMessageText_("Forget your conversations and what Mint remembers?")
            alert.setInformativeText_("This deletes everything you and Mint said on this Mac, its search index, "
                                      "Mint's notes, the facts it remembered about you and the screen steps it kept to "
                                      "repeat. Your settings, skills and "
                                      "voice training stay. This can't be undone.")
            alert.addButtonWithTitle_("Forget")
            alert.addButtonWithTitle_("Cancel")
            if alert.runModal() != AppKit.NSAlertFirstButtonReturn:
                return
            from mint.knowledge.conversation import memory
            threading.Thread(target=lambda: (memory.clear(), print("  [memory cleared]", flush=True)),
                             daemon=True, name="mint-forget").start()
        import Foundation
        from PyObjCTools import AppHelper
        if Foundation.NSThread.isMainThread():
            ask()
        else:
            AppHelper.callAfter(ask)

    presence.on("forget", forget)
    from mint.app import power
    presence.on("quit", lambda *_: power.quit_fully(reason="menu"))

    from mint.ui import notch_search
    notch_search.deliver = lambda text: submit(mint.inject_text(text))         # (typed in the notch: the user's own words)

    def listen_for_say():
        """`mint --say "…"` lands here: the note says only that something waits; the words are in say_box's folder."""
        from Foundation import NSDistributedNotificationCenter, NSOperationQueue

        from mint.core import say_box

        def received(_note=None):
            if mint.loop is None:
                return                      # (still starting: read once it is up, below)
            for text in say_box.take():
                print(f"  [request: {text}]", flush=True)
                submit(mint.inject_text(text, scripted=True))

        # Keep the token: if it is garbage-collected, the observer goes with it.
        observers.append(
            NSDistributedNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
                say_box.NOTE, None, NSOperationQueue.mainQueue(), received))

        def debug(note):
            """Test probe: log what the chat holds."""
            import AppKit
            hud = presence.hud
            if hud is None or not getattr(hud, "_built", False):
                return
            chat = hud.chat
            print(f"  [debug: chat={chat.is_open} active={AppKit.NSApp.isActive()} "
                  f"key={chat.window.isKeyWindow()} holds={chat.holds_keyboard()} "
                  f"text={chat.field_text()!r} rows={len(chat._rows)} orb={hud.orb_center()}]", flush=True)

        observers.append(
            NSDistributedNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
                "local.mint.debug", None, NSOperationQueue.mainQueue(), debug))
        return received

    observers: list = []
    from mint.core import pools
    pools.install_thread_pools()            # before the session's threads start

    def worker():
        loop = pools.new_event_loop()       # it looks at windows and apps all day: what that leaves is freed each pass
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(mint.run())
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass
        except SystemExit:
            presence.set_state("offline", "stopped - see the log")
            return
        except Exception as error:
            logging.getLogger("mint").error("session ended: %s", error)
            presence.set_state("offline", str(error)[:60])
            return
        finally:
            mint.close()
        ui.quit_app()

    threading.Thread(target=worker, name="mint-session", daemon=True).start()

    # Logout and `killall Mint` send SIGTERM. Quit properly instead of dying on
    # the spot, so the conversation still gets folded into memory.
    import signal

    def told_to_end(*_) -> None:
        from mint.tools import mac
        mac.awake_ends()
        ui.quit_app()
    signal.signal(signal.SIGTERM, told_to_end)

    def build():
        presence.build()
        read_requests = listen_for_say()
        files_waiting = False
        try:
            from mint.tools import file_ops
            files_waiting = file_ops.has_requests()     # started for Finder's Quick Action: its panel, not the chat
            file_ops.setup()            # Finder's Quick Action and its requests
        except Exception:
            logging.getLogger("mint").exception("file actions setup")
        # Our orb and menu are up: Mint Ear (the launcher) hides its own.
        from Foundation import NSDistributedNotificationCenter
        NSDistributedNotificationCenter.defaultCenter().postNotificationName_object_userInfo_deliverImmediately_(
            "local.mint.ready", None, None, True)
        if ear_link is not None:
            ear_link.send("READY")
        from PyObjCTools import AppHelper
        for wait in (0.3, 3.0, 10.0):       # a `mint --say` that came while this app was starting (it may be what started it)
            AppHelper.callLater(wait, read_requests)
        reason = ear_link.reason if ear_link is not None else os.environ.get("MINT_EAR_REASON", "")
        peek_if_hidden(reason, getattr(presence, "hud", None))
        try:
            from mint.ui import notch as notch_ui
            if notch_ui.enabled():
                hover_start(reason, notch_ui.notch)
        except Exception:
            logging.getLogger("mint").debug("hover start", exc_info=True)
        if reason == "console" and not files_waiting:
            presence.fire("console")
        elif reason == "settings":
            presence.fire("open_settings")
        # A Settings page asked for while Mint already runs (Mint Lite's file wheel: "Turn on in Settings"). The Ear
        # only launches Mint for this note when Mint is not running, so a running Mint answers it itself.
        began = time.time()            # BEFORE the observers: a queued ask stamped before this is replayed, a later one was heard live
        observers.append(NSDistributedNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
            "local.mint.open", "settings", __import__("Foundation").NSOperationQueue.mainQueue(),
            lambda _note: presence.fire("open_settings")))
        observers.append(NSDistributedNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
            "local.mint.open", "talk", __import__("Foundation").NSOperationQueue.mainQueue(),
            lambda _note: presence.fire("wake")))
        for what, action in (("console", "console_open"), ("sleep", "sleep"),        # the icon's "Open chat" / "Go to sleep"
                             ("stop", "stop_all"), ("answer", "answer"), ("result", "result")):
            observers.append(NSDistributedNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
                "local.mint.open", what, __import__("Foundation").NSOperationQueue.mainQueue(),
                lambda _note, action=action: presence.fire(action)))
        for what, on in (("pause", True), ("resume", False)):       # the menu bar icon's "Pause / Resume everything"
            observers.append(NSDistributedNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
                "local.mint.open", what, __import__("Foundation").NSOperationQueue.mainQueue(),
                lambda _note, on=on: halt_from_menu(on)))
        # NSApplication's terminate exits the process directly, so a `finally`
        # never runs; this notification fires on every way of quitting (menu,
        # logout, SIGTERM) and is where memory gets its last summary.
        import AppKit
        from Foundation import NSNotificationCenter
        observers.append(NSNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
            AppKit.NSApplicationWillTerminateNotification, None, None, lambda note: _will_terminate(mint)))
        # First run: the welcome window (name, voice, permissions, shortcuts, a tour).
        # Later runs still ask for Accessibility once if it is missing, like macOS apps do.
        from mint.ui import onboarding
        if onboarding.due():
            onboarding.resume()
        elif not fastinput.has_accessibility():
            fastinput.request_accessibility()
        # The app icon clicked (Dock, Launchpad, Finder) while Mint runs: the launcher forwards it. Setup not
        # finished: setup again, where it was left. Otherwise Settings (always visible, even when Mint is set to stay
        # hidden). The menu bar icon's "Talk to Mint" (Mint Lite) posts local.mint.open "talk": wake it.
        from Foundation import NSDistributedNotificationCenter, NSOperationQueue

        def reopened(note):
            reopen_response(onboarding.needed(), onboarding.resume, presence.fire)
        observers.append(NSDistributedNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
            "local.mint.reopen", None, NSOperationQueue.mainQueue(), reopened))
        # The observers above exist now: say so FIRST (the Ear then stops queueing and notes answer themselves), then answer
        # what the Ear queued before (a note the observers also heard live is skipped: it is stamped at or after `began`),
        # then tell Lite this Mint is up (mint.pid).
        NSDistributedNotificationCenter.defaultCenter().postNotificationName_object_userInfo_deliverImmediately_(
            "local.mint.opens-ready", None, None, True)
        from mint.app import lite_client
        try:
            run_pending_opens(take_pending_opens(lite_client.lite_dir()), presence.fire, launch_reason=reason, since=began)
        except Exception:
            logging.getLogger("mint").exception("pending opens")
        lite_client.write_mint_pid()
        try:
            from mint.app import use_server
            use_server.start()                  # other AI apps' jobs: a socket, refused until the user turns it on
        except Exception:
            logging.getLogger("mint").exception("the socket for other apps")
        # Last: the main thread's heartbeat for Mint.app's watchdog (a hung Mint is restarted, its
        # stack logged) - see ear.py.
        from mint.app import ear
        ear.start_heartbeat()

    try:
        ui.run_cocoa(build)
    except KeyboardInterrupt:
        pass
    finally:
        _will_terminate(mint)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
