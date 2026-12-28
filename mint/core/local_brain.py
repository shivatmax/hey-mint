# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A small open model that thinks on this Mac: no key, no account, nothing sent anywhere.

Made for an 8 GB Mac with a video editor open. So the model is a guest in memory, never a resident:

* nothing is loaded until something needs it, and it is let go LINGER seconds after the last question (a load takes a
  second or two: the file stays in the system's file cache for as long as nothing else wants that memory);
* the half that sees pictures is a file of its own, loaded only for a question with a picture;
* the system says memory is short: it goes at once, and while it is very short it isn't loaded at all (TooTight);
* one model for all of Mint: another Mint process that needs one (the notes helper, Mint Lite) asks for it with a file, and
  the first lets go when it is quiet. Below ROOMY the second waits for that; from there on it may start meanwhile;
* the engine's own caches are cut to what one conversation needs (it keeps up to 8 GB of old prompts by default).

The engine is llama.cpp's `llama-server` (MIT), run as a helper process: its memory comes back whole when it ends, and
a crash in it can't take Mint down. It listens on 127.0.0.1 only, on a port and with a key made for that one run, and
it ends when Mint does, however Mint ends (_KEEPER). Files are pinned (revision, size, sha256) and fetched only when
the user asks for a brain (Settings, or the welcome window).

    CATALOG              the brains to choose from      ready() download() remove() status()
    ask(...)             one question -> text, or a dict when a form (JSON schema) is given
    next_step(...)       a website model's next step from the picture of the page
"""

from __future__ import annotations

import base64
import json
import logging
import os
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path

from mint.core import download as fetching

log = logging.getLogger("mint.core.local_brain")

FOLDER = Path(os.environ.get("MINT_LOCAL_BRAIN") or Path.home() / "Library" / "Application Support" / "Mint" / "local-brain")
HF = "https://huggingface.co/{repo}/resolve/{revision}/{file}"
ENGINE = {"version": "b13733", "file": "llama-b13733-bin-macos-arm64.tar.gz", "size": 17926738,
          "sha256": "e7a93db6f52dbf89dfb17ea6eafcf74727b31a7fde5b7f3aece06a0ed54e5aa5",
          "url": "https://github.com/ggml-org/llama.cpp/releases/download/b13733/llama-b13733-bin-macos-arm64.tar.gz"}
DEFAULT = "qwen3.5-2b"

# "gb": memory it takes at work, measured here (most of it is the file, which macOS takes back when another app needs it).
# "mac": the least memory a Mac should have for it. "apps": it is good enough to press buttons in apps (screen/local_screen.py):
# the 2B one went on pressing other switches after the right one, the 4B one stopped when it was done.
# "web": it was made for one thing, working on a website from its picture (screen/local_web.py). Mint never talks with it.
CATALOG = [
    {"id": "qwen3.5-2b", "name": "Qwen 3.5 (2B)", "mac": 8, "gb": 1.6,
     "blurb": "Quick and light. Talks, answers, opens things, sets timers, and looks at your screen.",
     "repo": "unsloth/Qwen3.5-2B-GGUF", "revision": "f6d5376be1edb4d416d56da11e5397a961aca8ae", "license": "Apache-2.0",
     "text": {"file": "Qwen3.5-2B-Q4_K_M.gguf", "size": 1280835840,
              "sha256": "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223"},
     "eyes": {"file": "mmproj-F16.gguf", "size": 668227264,
              "sha256": "7035e9cb8d7c6a9681d07eef9a364783e86ea4cd73faab2eabb4f43a101830c7"}},
    {"id": "qwen3.5-4b", "name": "Qwen 3.5 (4B)", "mac": 16, "gb": 3.4, "apps": True,
     "blurb": "Also does short jobs inside your apps and websites: finds the button, fills in the form. Slower, needs more memory.",
     "repo": "ggml-org/Qwen3.5-4B-GGUF", "revision": "8d43d974efc48399cb58957ad49c8b26bf5a109c", "license": "Apache-2.0",
     "text": {"file": "Qwen3.5-4B-Q4_K_M.gguf", "size": 3032091584,
              "sha256": "217002fa8008ef4fc6d548353a3aebef055a96e6ff8e0e2c0953ef8254a89c14"},
     "eyes": {"file": "mmproj-Qwen3.5-4B-Q8_0.gguf", "size": 366894560,
              "sha256": "5a5ba634d46f9888599963bfc52194eadf099e1efdbee46d71957d911cf62654"}},
    {"id": "molmoweb2-2b", "name": "MolmoWeb 2 (2B)", "mac": 8, "gb": 2.6, "web": True, "context": 12288,
     "blurb": "Works on websites by looking at the page, like you do. The light one, for short jobs of a few clicks.",
     "repo": "bartowski/molmoweb2_2B-GGUF", "revision": "6c7f8b254818e27a21dba46b15eec24e631ad8d1", "license": "Apache-2.0",
     "text": {"file": "molmoweb2_2B-Q4_K_M.gguf", "size": 1239858880,
              "sha256": "c1a82ce95ff7622771c243f7d18ef643fd3c40e7a7b93ae4a4c0cda662241d83"},
     "eyes": {"file": "mmproj-molmoweb2_2B-f16.gguf", "size": 668227744,
              "sha256": "b7bc36b944dd751f076e632825561c2a6fa1333593d0294ff28ae10eb87b3052"}},
    {"id": "molmoweb2-4b", "name": "MolmoWeb 2 (4B)", "mac": 16, "gb": 4.3, "web": True, "context": 12288,
     "blurb": "Works on websites by looking at the page. Gets far more of the longer jobs right than the 2B one.",
     "repo": "bartowski/allenai_molmoweb2_4B-GGUF", "revision": "7fc51969e228425413f4b7fcacbf90f69f9e822b", "license": "Apache-2.0",
     "text": {"file": "allenai_molmoweb2_4B-Q4_K_M.gguf", "size": 2736584640,
              "sha256": "d6027bbe39737934a119564871050a1e8c1b323e66aa529c91e5cfcaf5fbbbaa"},
     "eyes": {"file": "mmproj-allenai_molmoweb2_4B-f16.gguf", "size": 672424096,
              "sha256": "595e1abe17df37342f64592b9484ffa5d50f1f13b5018559628c22ae238a1b1a"}},
]
NO_HANDS = ("Working inside apps needs the bigger model that runs on this Mac, Qwen 3.5 (4B); for websites MolmoWeb 2 does it too. "
            "Download one in Settings, Models & agents, or add a Gemini key.")
ROOMY = 16               # GB: from here on a brain may stay a while
LINGER, LINGER_ROOMY = 45.0, 300.0      # s a brain stays after the last question
BETWEEN_STEPS = 20.0     # s without a question after which a job is taken to be over
LOOK_EVERY = 5.0         # s between looks at the clock and the memory while one is loaded
START_TIMEOUT = 60.0
OTHER_LETS_GO = 10.0     # s another Mint process gets to let go of its model (the notes helper, Mint Lite)
HELPERS_QUIET = 30.0     # s without work after which the hearing and the voice go too when memory is short (what was made
                         # last may still be playing: the rest of an answer must not come in another voice)
CONTEXT, CONTEXT_EYES = 4096, 8192

# The engine ends with Mint: this shell holds the other end of a pipe from Mint and stops it when the pipe closes
# (a quit, a crash, a kill -9 alike).
# When the engine ends by itself the shell ends too, so that Mint sees it. One that doesn't listen is killed after 3 s.
_KEEPER = """"$@" </dev/null & p=$!
exec 3<&0
(read -r _ <&3; kill $p; sleep 3; kill -9 $p) 2>/dev/null & w=$!
trap 'kill $p 2>/dev/null' TERM INT HUP
while kill -0 $p 2>/dev/null; do wait $p; done
kill $w 2>/dev/null"""


class BrainError(RuntimeError):
    """Why there is no answer, in words for the user."""


class TooTight(BrainError):
    """The Mac has no memory to spare right now."""


# --- this Mac -----------------------------------------------------------------------------------------------------

def _sysctl(name: str) -> int:
    try:
        return int(subprocess.run(["/usr/sbin/sysctl", "-n", name], capture_output=True, text=True,
                                  timeout=3).stdout.strip() or 0)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


_memory: list[int] = []


def mac_gb() -> int:
    """This Mac's memory in GB (0 when it can't be told)."""
    if not _memory:
        _memory.append(round(_sysctl("hw.memsize") / 2**30))
    return _memory[0]


def pressure() -> int:
    """The system's own word on memory: 1 fine, 2 short, 4 very short."""
    return _sysctl("kern.memorystatus_vm_pressure_level") or 1


def supported() -> bool:
    """Apple silicon: on an Intel Mac these models are too slow to talk to."""
    import platform
    return platform.system() == "Darwin" and platform.machine() == "arm64"


def linger() -> float:
    return LINGER_ROOMY if mac_gb() >= ROOMY else LINGER


# --- files --------------------------------------------------------------------------------------------------------

def entry(brain: str) -> dict | None:
    return next((m for m in CATALOG if m["id"] == brain), None)


def talks(brain: str) -> bool:
    """One Mint can think and speak with (a website model only knows how to work on a page)."""
    model = entry(brain)
    return bool(model) and not model.get("web")


def selected() -> str:
    from mint.core import prefs
    chosen = str(prefs.get("local_brain") or DEFAULT)
    return chosen if talks(chosen) else DEFAULT


def _home(model: dict) -> Path:
    return FOLDER / model["id"]


def _file(model: dict, part: str) -> Path | None:
    spec = model.get(part)
    if not spec:
        return None
    path = _home(model) / spec["file"]
    return path if path.is_file() and path.stat().st_size == spec["size"] else None


def engine() -> Path | None:
    path = FOLDER / f"engine-{ENGINE['version']}" / "llama-server"
    return path if path.is_file() else None


def ready(brain: str | None = None, eyes: bool = False) -> bool:
    model = entry(brain or selected())
    return bool(model and engine() and _file(model, "text") and (not eyes or _file(model, "eyes")))


def for_apps() -> str:
    """The brain that works inside apps: the chosen one when it can, else one that is here for it; "" for none."""
    able = [m["id"] for m in CATALOG if m.get("apps") and ready(m["id"])]
    return selected() if selected() in able else able[0] if able else ""


def for_web() -> str:
    """The model that works on websites from their picture: the best one here that suits this Mac, else the one they
    fetched all the same; "" for none."""
    here = [m for m in CATALOG if m.get("web") and ready(m["id"], eyes=True)]
    here.sort(key=lambda m: (not mac_gb() or mac_gb() >= m["mac"], m["gb"]))
    return here[-1]["id"] if here else ""


def _for(brain: str | None, picture: bool) -> str:
    """Who answers a question that named nobody: the chosen brain - or the one that is at work already (a swap would
    cost both seconds) - and for a picture, one whose picture half is here."""
    if brain:
        return brain
    first = [_server.brain] if _server.alive() and talks(_server.brain) and ready(_server.brain, picture) else []
    if not first and picture and not ready(selected(), True):
        first = [m["id"] for m in CATALOG if talks(m["id"]) and ready(m["id"], True)]
    return (first or [selected()])[0]


def size(model: dict) -> int:
    return sum(model[part]["size"] for part in ("text", "eyes") if model.get(part))


def _begun(model: dict) -> int:
    """Bytes of the half that is here when the other half isn't."""
    here = [part for part in ("text", "eyes") if _file(model, part)]
    return model[here[0]]["size"] if len(here) == 1 and model.get("web") else 0


_jobs = fetching.Jobs()


def downloading(brain: str) -> bool:
    return _jobs.busy(brain)


def job(brain: str) -> dict:
    return _jobs.get(brain)


def status() -> list[dict]:
    """Every brain, for Settings: installed, selected, whether it suits this Mac, and a download in progress."""
    chosen, memory = selected(), mac_gb()
    rows = []
    for model in CATALOG:
        rows.append(dict(model, size=size(model), installed=ready(model["id"], eyes=bool(model.get("web"))), selected=model["id"] == chosen,
                         suits=not memory or memory >= model["mac"], job=_jobs.get(model["id"]),
                         partial=fetching.partial(_home(model)) + _begun(model)))
    return rows


def download(brain: str, on_change=None) -> bool:
    """Start fetching it in the background; False when it is unknown, here already or on its way. on_change() is
    called on the download's thread."""
    model = entry(brain)
    if model is None or not supported() or ready(brain, eyes=bool(model.get("eyes"))):
        return False
    files = [(HF.format(repo=model["repo"], revision=model["revision"], file=spec["file"]),
              _home(model) / spec["file"], spec["size"], spec["sha256"])
             for part in ("text", "eyes") if (spec := model.get(part))]
    if engine() is None:
        files.insert(0, (ENGINE["url"], _archive(), ENGINE["size"], ENGINE["sha256"]))
    return _jobs.start(brain, files, on_change, after=_unpack_engine)


def cancel(brain: str) -> None:
    _jobs.cancel(brain)


def _archive() -> Path:
    return FOLDER / ENGINE["file"]


_unpacking = threading.Lock()


def _unpack_engine() -> None:
    with _unpacking:                             # (two brains fetched at once bring it twice)
        if engine() is None and _archive().is_file():
            _unpack(_archive())
        _archive().unlink(missing_ok=True)


def _unpack(archive: Path) -> None:
    import tarfile
    into = FOLDER / f"engine-{ENGINE['version']}"
    fresh = into.with_name(into.name + ".new")
    shutil.rmtree(fresh, ignore_errors=True)
    fresh.mkdir(parents=True)
    with tarfile.open(archive) as tar:
        # Only what the server needs, flat: the server, its libraries, the licence.
        for member in tar.getmembers():
            name = Path(member.name).name
            if name == "llama-server" or name == "LICENSE" or (name.endswith(".dylib") and "-impl" not in name) \
                    or name == "libllama-server-impl.dylib":
                if member.issym():
                    (fresh / name).symlink_to(Path(member.linkname).name)
                elif member.isfile():
                    (fresh / name).write_bytes(tar.extractfile(member).read())
    (fresh / "llama-server").chmod(0o755)
    shutil.rmtree(into, ignore_errors=True)
    os.replace(fresh, into)


def remove(brain: str) -> str:
    """Delete its files (and the engine with the last one). -> what happened, in words."""
    model = entry(brain)
    if model is None:
        return "Unknown model."
    if not _jobs.settle(brain):
        return "Still stopping the download - try again in a moment."
    if _server.brain == brain:
        _server.stop()
    had = _home(model).exists()
    shutil.rmtree(_home(model), ignore_errors=True)
    if not any(_home(m).exists() for m in CATALOG):
        _server.stop()
        for old in FOLDER.glob("engine-*"):
            shutil.rmtree(old, ignore_errors=True)
        if not any(_jobs.busy(m["id"]) for m in CATALOG):    # (another brain may be fetching the engine right now)
            for left in (_archive(), _archive().with_name(_archive().name + ".part")):
                left.unlink(missing_ok=True)
    from mint.core import prefs
    if had and selected() == brain:              # (else Mint has no brain, with another one lying there)
        other = next((m["id"] for m in CATALOG if talks(m["id"]) and ready(m["id"])), None)
        if other:
            prefs.set("local_brain", other)
    return "Removed." if had else "It wasn't downloaded."


# --- running ------------------------------------------------------------------------------------------------------

class _Server:
    """The one engine process: started by the first question, ended by quiet or by short memory."""

    def __init__(self) -> None:
        self.lock = threading.RLock()          # one question at a time: a second one would need memory of its own
        self.proc: subprocess.Popen | None = None
        self.brain, self.eyes = "", False
        self.port, self.key = 0, ""
        self.used_at = 0.0
        self.since = 0.0                       # (by the clock on the wall: other processes read it from a file)
        self.job = False                       # a job in an app or on a website is under way (on_a_job, job_over)
        self.watching = False
        self.claim = None                      # the open lock file: no other Mint process loads one meanwhile

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def need(self, brain: str, eyes: bool, wait: bool = True) -> None:
        with self.lock:
            if self.alive() and self.brain == brain and (self.eyes or not eyes):
                return
            model = entry(brain)
            if model is None or not ready(brain, eyes):
                raise BrainError("The model that runs on this Mac isn't downloaded yet. Open Settings, Models & agents.")
            self._unload()                       # (first: what is loaded may be what makes it short. The lock stays:
            if pressure() >= 4:                  # a change of model in the middle of a job lets nobody in between)
                self.stop()
                raise TooTight("Your Mac is short of memory right now. Close an app you don't need, then ask me again.")
            self._have_it_alone(wait)
            try:
                self._start(model, eyes)
            except OSError as problem:           # (no memory for one more process)
                log.info("brain not started: %s", problem)
                raise BrainError("The model on this Mac couldn't start. Try again in a moment.") from problem
            finally:
                if not self.alive():
                    self.stop()                  # (or no other Mint process could have one)

    def _claimed(self) -> bool:
        """Is this the process with the model now? The lock goes with the process, however it ends."""
        import fcntl
        if self.claim is not None:
            return True
        try:
            claim = open(FOLDER / "engine.lock", "ab")
        except OSError:
            return True                          # (no lock to be had: as if alone)
        try:
            fcntl.flock(claim, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            claim.close()
            return False
        self.claim, self.since = claim, time.time()          # (what was asked for before is settled)
        return True

    def _ask_for_it(self) -> None:
        try:
            (FOLDER / "engine.wanted").touch()
        except OSError:
            log.debug("asking for the model", exc_info=True)

    def _have_it_alone(self, wait: bool) -> None:
        """Another Mint process with a model is asked to let go of it. With memory to spare nobody waits for that."""
        if self._claimed():
            return
        if mac_gb() >= ROOMY and pressure() < 2:
            return                               # (_mind asks for it)
        self._ask_for_it()
        until = time.monotonic() + (OTHER_LETS_GO if wait else 0)
        while time.monotonic() < until:
            time.sleep(0.1)
            self._ask_for_it()                   # (again and again: the other one may have loaded something since)
            if self._claimed():
                return
        raise TooTight("Mint is using the model on this Mac for something else right now. Ask me again in a moment.")

    def _wanted(self) -> bool:
        try:
            return (FOLDER / "engine.wanted").stat().st_mtime > self.since
        except OSError:
            return False

    def _start(self, model: dict, eyes: bool) -> None:
        import socket
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.key = secrets.token_urlsafe(24)
        args = [str(engine()), "-m", str(_file(model, "text")), "--host", "127.0.0.1", "--port", str(self.port),
                "--ctx-size", str(model.get("context") or (CONTEXT_EYES if eyes else CONTEXT)), "--parallel", "1", "-ngl", "99", "--jinja",
                "--offline", "--no-webui", "--no-slots", "--no-warmup", "--cache-ram", "0", "--ctx-checkpoints", "2",
                "--threads-http", "2"]
        if eyes:
            args += ["--mmproj", str(_file(model, "eyes"))]
        # The key goes by environment: arguments are seen by every program that lists processes.
        env = {"PATH": "/usr/bin:/bin", "HOME": str(Path.home()), "LLAMA_API_KEY": self.key,
               "GGML_METAL_NO_RESIDENCY": "1"}        # (see local_speech: without it the graphics chip never rests)
        started = time.monotonic()
        self.proc = subprocess.Popen(["/bin/sh", "-c", _KEEPER, "mint-brain", *args], stdin=subprocess.PIPE,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, close_fds=True)
        self.brain, self.eyes = model["id"], eyes
        while time.monotonic() - started < START_TIMEOUT:
            if self._healthy():
                break
            if self.proc.poll() is not None:
                break
            time.sleep(0.05)
        else:
            self.stop()
            raise BrainError("The model on this Mac didn't start in time. Try again.")
        if not self.alive():
            self.stop()
            raise BrainError("The model on this Mac couldn't start. Try again, or download it again in Settings.")
        log.info("brain %s%s up in %.1fs", self.brain, " with eyes" if eyes else "", time.monotonic() - started)
        self.used_at = time.monotonic()
        self._watch()

    def _healthy(self) -> bool:
        import httpx
        try:
            return _http().get(f"http://127.0.0.1:{self.port}/health", timeout=1.0).status_code == 200
        except httpx.HTTPError:
            return False

    def _watch(self) -> None:
        if self.watching:
            return
        self.watching = True
        threading.Thread(target=self._mind, daemon=True, name="brain-watch").start()

    def _mind(self) -> None:
        """While it is loaded: let it go after the quiet, or the moment memory gets short or another process needs it."""
        while True:
            time.sleep(LOOK_EVERY)
            short = pressure() >= 2
            helpers = short and _helpers_stay()
            if not self.lock.acquire(timeout=0 if short else 0.1):
                continue                         # answering: it goes right after
            try:
                quiet = time.monotonic() - self.used_at
                if self.job and quiet >= BETWEEN_STEPS:
                    self.job = False
                wanted = self.alive() and (self._wanted() if self._claimed() else self._ask_for_it())
                if self.alive() and (quiet >= linger() or (short and quiet >= 1.0) or (wanted and quiet >= 1.0 and not self.job)):
                    log.info("brain let go (%s)", "memory is short" if short else "another part of Mint needs it" if wanted
                             else f"unused {quiet:.0f}s")
                    self.stop()
                if not self.alive():
                    self.stop()                  # (it ended by itself: tidy up after it)
                    if helpers:
                        continue                 # (they go as soon as they are quiet)
                    self.watching = False
                    return
            finally:
                self.lock.release()

    def _unload(self) -> None:
        proc, self.proc, self.brain, self.eyes = self.proc, None, "", False
        if proc is not None:
            self._end(proc)

    def stop(self) -> None:
        with self.lock:
            try:
                self._unload()
            finally:
                claim, self.claim = self.claim, None
                if claim is not None:
                    claim.close()

    @staticmethod
    def _end(proc) -> None:
        try:
            proc.stdin.close()                   # the keeper ends the engine
            proc.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            proc.terminate()                     # (its trap ends the engine too)
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()


def _helpers_stay() -> bool:
    """Memory is short: the hearing and the voice go as well, unless they are at work. -> one of them is still here"""
    import sys
    stays = False
    for name, held in (("mint.voice.local_voice", "_worker"), ("mint.voice.local_speech", "_engine")):
        helper = getattr(sys.modules.get(name), held, None)
        if helper is None or helper.proc is None:
            continue
        if not helper.lock.acquire(blocking=False):
            stays = True
            continue
        try:
            if time.monotonic() - helper.used_at < HELPERS_QUIET:
                stays = True
            else:
                log.info("%s let go (memory is short)", name.rpartition(".")[2])
                helper.stop()
        except Exception:                        # (it did not end in time: the watch goes on all the same)
            log.debug("stopping a helper", exc_info=True)
        finally:
            helper.lock.release()
    return stays


_server = _Server()
_client: list = []


def _http():
    """Never through a proxy: what is asked here stays on this Mac."""
    if not _client:
        import httpx
        _client.append(httpx.Client(trust_env=False))
    return _client[0]


def warm(brain: str | None = None, eyes: bool = False) -> None:
    """Start loading now, in the background: the user began to speak."""
    brain = brain or selected()
    if ready(brain, eyes) and not _at_work() and pressure() < 2:
        threading.Thread(target=_quietly, args=(brain, eyes), daemon=True, name="brain-warm").start()


def _quietly(brain: str, eyes: bool) -> None:
    try:
        _server.need(brain, eyes, wait=False)    # (their question comes right after this, and waits if it has to)
    except BrainError as problem:
        log.info("brain not loaded ahead: %s", problem)


def on_a_job() -> None:
    """A job in an app or on a website decides its next step: its model is not given away before the job is over."""
    _server.job = True


def job_over() -> None:
    """(Or BETWEEN_STEPS without a question.)"""
    _server.job = False


def _at_work() -> bool:
    """Is a model loaded that should stay: one that talks, or a website model in the middle of a job?"""
    if not _server.alive():
        return False
    if talks(_server.brain) or time.monotonic() - _server.used_at < BETWEEN_STEPS or not _server.lock.acquire(blocking=False):
        return True                              # (the lock: it is answering right now)
    _server.lock.release()
    return False


def may_think() -> bool:
    """For work nobody waits for: only where there is memory to spare, or while it is loaded anyway."""
    if _at_work():
        return talks(_server.brain)
    return mac_gb() >= ROOMY and pressure() < 2


def ask(system: str, said: str | list[dict], form: dict | None = None, picture: bytes | None = None,
        brain: str | None = None, most: int = 300, timeout: float = 60.0) -> str | dict:
    """One question. `said`: the user's words, or whole messages. `form`: a JSON schema the answer has to fit (then a
    dict comes back). `picture`: a JPEG or PNG. Raises BrainError with words for the user."""
    brain = _for(brain, picture is not None)
    messages = [{"role": "system", "content": system}] if system else []
    messages += said if isinstance(said, list) else [{"role": "user", "content": said}]
    if picture is not None:
        messages[-1] = _pictured(messages[-1]["content"], picture)
    body = {"messages": messages, "temperature": 0, "max_tokens": most, "cache_prompt": True,
            "chat_template_kwargs": {"enable_thinking": False}}
    if form is not None:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "strict": True,
                                                                          "schema": form}}
    choice = _post(body, brain, picture is not None, timeout)
    text = str((choice.get("message") or {}).get("content") or "").strip()
    if form is None:
        if choice.get("finish_reason") == "length":              # half of a tidied dictation is worse than none
            raise BrainError("That was too long for the model on this Mac.")
        return text
    try:
        return json.loads(text)
    except ValueError:                           # cut off at `most`
        raise BrainError("The model on this Mac didn't finish its answer. Try a shorter request.") from None


def _pictured(text: str, picture: bytes) -> dict:
    kind = "png" if picture[:4] == b"\x89PNG" else "jpeg"
    url = f"data:image/{kind};base64,{base64.b64encode(picture).decode()}"
    return {"role": "user", "content": [{"type": "image_url", "image_url": {"url": url}}, {"type": "text", "text": text}]}


def next_step(messages: list[dict], picture: bytes, brain: str, most: int = 700, timeout: float = 90.0) -> str:
    """A website model's next step (screen/local_web.py): its reply as it wrote it, the picture going with the last message."""
    body = {"messages": [*messages[:-1], _pictured(messages[-1]["content"], picture)], "temperature": 0, "max_tokens": most,
            "cache_prompt": True, "chat_template_kwargs": {"enable_thinking": False}}
    message = _post(body, brain, True, timeout).get("message") or {}
    said = str(message.get("content") or "").strip()
    for call in message.get("tool_calls") or []:             # (the engine takes the step out of the text when it knows its form)
        does = call.get("function") or {}
        try:
            step = json.dumps({"name": does.get("name"), "arguments": json.loads(does.get("arguments") or "{}")}, ensure_ascii=False)
        except ValueError:
            continue
        said += f"\n<tool_call>\n{step}\n</tool_call>"
    return said.strip()


def leaning(system: str, said: str, first: str, second: str, brain: str | None = None, timeout: float = 20.0) -> float:
    """A question answered with one of two letters: how much surer it is of `first` than of `second` (0: it can't tell)."""
    body = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": said}], "temperature": 0,
            "max_tokens": 1, "logprobs": True, "top_logprobs": 20, "cache_prompt": True,
            "chat_template_kwargs": {"enable_thinking": False}}
    found: dict[str, float] = {}
    for word in ((_post(body, _for(brain, False), False, timeout).get("logprobs") or {}).get("content") or [{}])[0].get("top_logprobs") or []:
        letter = str(word.get("token") or "").strip().upper()
        found[letter] = max(found.get(letter, -20.0), float(word.get("logprob") or 0.0))
    return found.get(first, -20.0) - found.get(second, -20.0)


def _post(body: dict, brain: str, eyes: bool, timeout: float) -> dict:
    """The engine's answer to one question, started when it has to be."""
    import httpx
    with _server.lock:
        for attempt in (1, 2):
            _server.need(brain, eyes)
            try:
                response = _http().post(f"http://127.0.0.1:{_server.port}/v1/chat/completions", json=body,
                                        headers={"Authorization": f"Bearer {_server.key}"}, timeout=timeout)
                break
            except httpx.TimeoutException:
                _server.stop()                   # it would go on with the old question while the next one waits
                raise BrainError("The model on this Mac took too long. Try a shorter request.") from None
            except httpx.HTTPError as problem:
                _server.stop()                   # it died (memory, a crash): a fresh one, once
                log.info("brain connection: %s", problem)
                if attempt == 2:
                    raise BrainError("The model on this Mac stopped. Try again.") from None
            finally:
                _server.used_at = time.monotonic()
    if response.status_code != 200:
        log.info("brain answered %s: %s", response.status_code, response.text[:200])
        raise BrainError("That was too long for the model on this Mac." if "context" in response.text.lower()
                         else "The model on this Mac couldn't answer that.")
    return response.json()["choices"][0]


def shutdown() -> None:
    """Mint quits: not after the question that is being answered (its lock), the engine goes at once."""
    if _server.lock.acquire(timeout=0.5):
        try:
            _server.stop()
        finally:
            _server.lock.release()
    elif (proc := _server.proc) is not None and proc.stdin is not None:
        try:
            proc.stdin.close()                   # the keeper ends the engine
        except OSError:
            log.debug("closing the engine's pipe", exc_info=True)


import atexit  # noqa: E402

atexit.register(shutdown)
