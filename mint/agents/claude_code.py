# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Cody's Claude Code engine: Claude Code, run headless, builds a project for Mint (the other engine is codex.py).

Same contract as the Codex engine: a project folder, progress events (a command running, a file written), a result,
changes while it works or after it finished (the same Claude Code session is resumed), and stop. It starts
`claude -p --output-format stream-json` in the project folder and turns the event stream into hub events.

Which CLI, which login. The user's own `claude` CLI, found the way claude_plan finds it, signed in with MINT'S OWN
config folder (CLAUDE_CONFIG_DIR, claude_plan.config_dir()) - the same login "Think with Claude" uses, apart from
the one in the user's terminal or the Claude app. Mint never reads, copies or sends Claude credentials, and keys that
would make the CLI bill an API account are removed from its environment (claude_plan._env).

What a coding run can and cannot do (the Codex engine's `-s workspace-write`, here). Exactly this, no more:
* Environment: the CLI and everything it runs get ONLY an allow-list (job_env): PATH, HOME, USER, LOGNAME, SHELL,
  TERM, TMPDIR, LANG/LC_*, TZ, proxy and CA-bundle variables, Mint's CLAUDE_CONFIG_DIR, git's no-credentials
  settings and cache-folder variables.
  Mint's own keys (Gemini, OpenAI, Telegram, ...) and every other variable of Mint's process are not passed, so
  `env` in a job shows none of them.
* `--permission-mode acceptEdits`, and Edit, Write and MultiEdit rules scoped to the project folder; anything else
  asks - with nobody to answer, that is a refusal. Never bypassPermissions.
* Bash is allowed - building and checking code needs npm, python, git, tests - but only inside Claude Code's own
  OS sandbox (macOS Seatbelt): `sandbox.enabled` with `failIfUnavailable` (no sandbox, no shell: it never runs
  unconfined) and `allowUnsandboxedCommands: false` (a command cannot ask to leave it). Inside it:
  - WRITES: only the project folder, a cache folder of the run (npm / pip caches are pointed there) and the temp
    folders the sandbox itself allows.
  - READS: besides the home folder, /Users and /Volumes are denied, and so are Mint's own folders wherever they are
    (its storage, install and support folders) and the temp folder that holds other runs' scratch folders; this run's
    own scratch folder, the project folder and the toolchains below are allowed back in. /Library and /System stay
    readable (developer tools live there). The whole home folder is denied, except the project folder and read-only toolchain / cache folders
    (~/.nvm, ~/.volta, ~/.pyenv, ~/.cargo/bin, ~/.local/bin, and only the specific cache folders ~/.npm/_cacache,
    ~/.cache/pip|uv|node|puppeteer|ms-playwright, ~/Library/Caches/pip|node-gyp|Homebrew/downloads; known token
    paths are also named in denyRead). So ~/.netrc, ~/.npmrc, ~/.ssh,
    ~/.aws, ~/Library (Keychains, cookies), ~/Documents, ~/Desktop, Mint's own folder (where its logins live)
    and the Claude / Codex config folders cannot be read by a command. System folders (/usr, /opt/homebrew, ...) stay readable.
  - NETWORK: only the package, font and CDN hosts in NETWORK (domain names, never IP addresses), so a command
    cannot reach 169.254.x, 10.x, 192.168.x or localhost, and cannot send anything elsewhere.
* GIT: no system or global git config, no prompts, an empty credential helper (job_env), so `git push` has no stored
  GitHub login from git's own helpers; commits work (author and committer are set to Cody).
* The Keychain is reachable (plainly). The sandbox profile Claude Code writes always allows the Keychain service
  (com.apple.SecurityServer) and its settings have no way to deny it (sandbox.network.allowMachLookup only adds
  services), so it cannot be denied. Tried and shown NOT to work: denyRead on /usr/bin/security (a command can still
  run the program by a variable-built name or from python; only the PATH lookup fails). The `Bash(security:*)` deny
  below stops only the plain spelling - a speed bump, not a barrier. What does help: git's credential helper is
  off, and macOS asks the user before it releases most Keychain items to a program. A command that runs `security`
  another way, or uses the Security framework directly, can still ask the service; github.com is open for clones and
  raw files, so a stored token that macOS releases could be used. Do not treat the sandbox as a Keychain barrier.
* Where it works: run() refuses a project folder that is the home folder, a parent of it, a credential, Library or
  hidden folder, or outside the home folder except temp / Volumes (registry.folder_problem).
* The symlink scan before a run (registry.symlink_problem) is ONE level deep (the top of the project folder, .claude
  and .git). A link further down is stopped for Bash only by the sandbox; nothing here claims Claude Code's own
  Edit / Write tools are contained against it.
* Reading files with Claude Code's own Read tool is not pre-allowed: it reads inside the project folder only.
* WebFetch is off (it could send what it read to any site); WebSearch is on.
* No settings, hooks, MCP servers or slash commands are loaded (`--setting-sources ""`, --strict-mcp-config,
  --disable-slash-commands): a project folder of unknown origin cannot run a hook of its own.
* Stop, timeout and any error end the whole process group (SIGTERM, then SIGKILL).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import signal
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

from mint.agents import claude_plan
from mint.agents import codex

log = logging.getLogger("mint.agents")

TIME_LIMIT = codex.TIME_LIMIT
AUTO = "auto"                      # the agent's model "auto": Claude Code's own default (no --model)
EFFORT = {"none": "low", "low": "low", "medium": "medium"}
ALLOWED_TOOLS = "Bash,WebSearch"
# WebFetch could send what a command read to any site. `security` is macOS's Keychain tool.
DENIED_TOOLS = ["WebFetch", "Bash(security:*)", "Bash(/usr/bin/security:*)"]
# Hosts a build may fetch from (package registries, fonts, CDNs, GitHub); everything else is refused by the sandbox.
NETWORK = ["registry.npmjs.org", "*.npmjs.org", "registry.yarnpkg.com", "pypi.org", "files.pythonhosted.org",
           "github.com", "*.githubusercontent.com", "cdn.jsdelivr.net", "unpkg.com", "cdnjs.cloudflare.com",
           "fonts.googleapis.com", "fonts.gstatic.com", "crates.io", "static.crates.io", "index.crates.io",
           "proxy.golang.org", "rubygems.org", "nodejs.org", "codeload.github.com", "api.github.com",
           "cdn.playwright.dev", "playwright.azureedge.net"]
# Domain syntax of the sandbox (from the CLI's own settings text): a host, an optional leading "*." for subdomains and
# an optional ":port". Known gap, not added: storage.googleapis.com (too wide - it serves anyone's buckets).
# Read-only folders under the home folder a build needs: toolchains, and the SPECIFIC cache folders package managers
# reuse (never a whole cache parent such as ~/.npm or ~/.cache: ~/.npm/_auth and ~/.cache/huggingface/token live there).
TOOLCHAIN_DIRS = (".nvm", ".volta", ".fnm", ".pyenv", ".rbenv", ".asdf", ".local/share/mise", ".rustup", ".cargo/bin", ".bun", ".deno",
                  ".local/bin", ".local/share/pnpm", ".local/share/uv", ".local/share/fnm",
                  ".npm/_cacache", ".cache/pip", ".cache/uv", ".cache/node", ".cache/puppeteer",
                  ".cache/ms-playwright", "Library/pnpm", "Library/Caches/pip", "Library/Caches/node-gyp",
                  "Library/Caches/Homebrew/downloads")
# Known token and credential places, named in denyRead as well - in case an allowed folder ever covers one.
TOKEN_PATHS = (".npm/_auth", ".npmrc", ".netrc", ".git-credentials", ".cache/huggingface", ".config", ".docker",
               ".kube", ".pypirc", ".cargo/credentials.toml", ".cargo/credentials", ".gem/credentials", ".ssh", ".aws",
               ".gnupg", ".claude", ".codex", ".gemini", "Library/Keychains", "Library/Cookies",
               "Library/Application Support", "Library/Safari", "Library/Mail", "Library/Messages")
ENV_KEEP = ("HOME", "USER", "LOGNAME", "SHELL", "TERM", "TMPDIR", "LANG", "TZ", "SSL_CERT_FILE", "SSL_CERT_DIR",
            "NODE_EXTRA_CA_CERTS", "REQUESTS_CA_BUNDLE")
PROXY_VARS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")
SYSTEM = ("You are Mint's coding agent, working for the user through Mint (their voice assistant). Work only in "
          "the current folder. Build complete, working things and check them by running what can be run. Never "
          "start servers that keep running - Mint serves and opens the result itself.")


def models() -> list[tuple[str, str]]:
    """[(id, name)] for the model pop-up: the Claude models Mint already knows (claude_plan.MODELS), Sonnet first."""
    names = {slug: re.sub(r"^Claude\s+", "", label) for slug, label in claude_plan.MODELS.items()}
    order = ("sonnet", "opus", "haiku")
    return sorted(names.items(), key=lambda item: next((i for i, w in enumerate(order) if w in item[0]), 9))


def binary() -> str:
    return claude_plan.binary()


def problem() -> str:
    """Why Claude Code can't take a coding job here ('' = it can): not installed, not signed in (in Mint's own config
    folder), or signed in to an API account. Like claude_plan.problem, but "Think with Claude" being off is no
    reason - this is a different feature. May run `claude auth status` (cached; never on the event loop)."""
    if not binary():
        return "Claude Code isn't installed on this Mac (claude.com/download)."
    if claude_plan.auth_paused():
        return "Claude Code isn't signed in any more."
    state = claude_plan.status() if not claude_plan._on_loop() else claude_plan._cached_or_refresh(assume_ok=True)
    if state.get("problem") == "unknown":
        return "Mint couldn't check Claude Code's sign-in just now (it didn't answer)."
    if not state.get("loggedIn"):
        return "Claude Code isn't signed in."
    if state.get("authMethod") not in (None, "", "claude.ai"):
        return "Claude Code is signed in with an API account (it bills API usage), not your Claude plan."
    until = claude_plan.limit_state()["until"] if claude_plan.limited() else 0.0
    if until:                                   # the same login as Mint's Claude: the same plan limit
        return f"Your Claude plan is at its limit until {claude_plan._clock(until)}."
    return ""


def scratch_root() -> Path:
    """The folder that holds every run's scratch folder: its own, private (mode 700, ours), inside the temp folder.
    Only this folder is made unreadable for a job, never the whole temp folder. One that already exists is used only
    if it is a real folder of ours with mode 700 (never a symlink or a loose one, and never chmod'ed); otherwise a
    fresh private folder is made."""
    root = codex.secure_dir(Path(tempfile.gettempdir()) / "mint-cody")
    return root if root is not None else Path(tempfile.mkdtemp(prefix="mint-cody-"))


def _clean_proxy(value: str) -> str:
    """A proxy address rebuilt from its scheme, host and port only - never carrying a login, whatever characters the
    password has (http://u:p@ss@host, http://u:pa/ss@host). '' (drop the variable) when it can't be understood."""
    try:
        text = value.strip()
        scheme, sep, rest = text.partition("://")
        if not sep:
            scheme, rest = "", text
        if "@" in rest:
            rest = rest.rpartition("@")[2]                       # what follows the last @ is the host
        parts = urlsplit("//" + rest.split("/", 1)[0])
        host, port = parts.hostname, parts.port
        if not host or not re.fullmatch(r"[A-Za-z0-9._:-]+", host):
            return ""
        host = f"[{host}]" if ":" in host else host
        return (f"{scheme}://" if scheme else "") + host + (f":{port}" if port else "")
    except ValueError:
        return ""


def _tool_dirs() -> list[str]:
    """Where the user's version managers keep node, python and friends (nvm, Volta, fnm, asdf, mise, pyenv, cargo,
    bun, deno) - only those that exist. Mint starts from Finder with a short PATH and a job's shell is not
    to read ~/.zshrc, so these are named here; every one is under the toolchain folders the sandbox lets it read."""
    home = Path.home()
    found = []
    for pattern in (".nvm/versions/node/*/bin", ".fnm/node-versions/*/installation/bin", ".volta/bin", ".asdf/shims",
                    ".local/share/mise/shims", ".pyenv/shims", ".cargo/bin", ".bun/bin", ".deno/bin"):
        found += sorted((str(p) for p in home.glob(pattern) if p.is_dir()), reverse=True)    # newest version first
    return found


def job_env(cache: Path | None = None) -> dict:
    """The environment of a coding run: an allow-list, nothing inherited (see the module notes). `cache`: a folder
    the run may write, where npm, pip and yarn keep their caches."""
    env = {k: os.environ[k] for k in ENV_KEEP if k in os.environ}
    env.update({k: v for k, v in os.environ.items() if k.startswith("LC_")})
    for name in PROXY_VARS:
        for key in (name, name.lower()):
            if key in os.environ:
                value = os.environ[key] if "NO_PROXY" in key.upper() else _clean_proxy(os.environ[key])
                if value:
                    env[key] = value
    env["PATH"] = os.pathsep.join([os.environ.get("PATH", "/usr/bin:/bin")] + [str(p) for p in claude_plan._SEARCH])
    env["CLAUDE_CONFIG_DIR"] = str(claude_plan.config_dir())
    # (Not CLAUDE_CODE_SUBPROCESS_ENV_SCRUB: with it the CLI silently drops GIT_CONFIG_GLOBAL, GIT_ASKPASS,
    # SSH_ASKPASS and the cache variables from its commands and ignores acceptEdits. The env is already an allow-list.)
    env["DISABLE_AUTOUPDATER"] = "1"
    env.update(codex.GIT_ENV)                               # git never uses stored credentials (see codex.GIT_ENV)
    env.setdefault("HOME", str(Path.home()))
    env["PATH"] = os.pathsep.join([env["PATH"]] + _tool_dirs())   # (the user's node / python / cargo, found without a shell)
    if cache is not None:
        env["TMPDIR"] = str(cache.parent / "tmp")             # the run's own temp folder (never the shared one)
        # every package manager's store and cache lives in the run's own cache folder (the only place it may write)
        env.update(npm_config_cache=str(cache / "npm"), PIP_CACHE_DIR=str(cache / "pip"),
                   YARN_CACHE_FOLDER=str(cache / "yarn"), XDG_CACHE_HOME=str(cache / "xdg"),
                   npm_config_store_dir=str(cache / "pnpm-store"), PNPM_HOME=str(cache / "pnpm"),
                   GOCACHE=str(cache / "go-build"), GOMODCACHE=str(cache / "go-mod"), GOPATH=str(cache / "go"),
                   CARGO_HOME=str(cache / "cargo"), YARN_GLOBAL_FOLDER=str(cache / "yarn-global"),
                   GEM_HOME=str(cache / "gem"), BUNDLE_PATH=str(cache / "bundle"),
                   npm_config_devdir=str(cache / "node-gyp"), PLAYWRIGHT_BROWSERS_PATH=str(cache / "playwright"))
    return env


def build_args(exe: str, folder: Path, model: str, effort: str, prompt: str, session: str | None,
               cache: Path | None = None) -> list[str]:
    """The command line of one Claude Code turn in `folder` (see the module notes for what each flag is for)."""
    from mint.agents import registry
    home = registry.real_case(Path.home().resolve())
    # the settings name the real path in the disk's own spelling (not a symlinked or differently-cased one)
    folder = registry.real_case(Path(folder).expanduser().resolve())
    if registry.GLOB_CHARS & set(str(folder)):             # defence in depth: the permission rules are globs
        raise ValueError(f"a project folder name with glob characters is not allowed: {folder}")
    for private in registry.private_roots():              # defence in depth: a project never covers Mint's own folders
        if registry._inside(registry._cf(private), registry._cf(folder)):
            raise ValueError(f"the project folder {folder} contains one of Mint's own folders ({private})")
    scratch = cache.parent if cache is not None else None
    # Everything outside the project that could hold something private is denied (the sandbox lets a more specific
    # allowRead back in): the home folder, other users' folders and mounted volumes, Mint's own folders wherever they
    # are, the temp folder that holds other runs' scratch folders, and the known token files.
    deny = (["/Users", "/Volumes", str(home)] + [str(home / d) for d in TOKEN_PATHS] + registry.private_roots()
            + ([str(registry.real_case(scratch.parent.resolve()))] if scratch is not None else []))
    allow_read = ([str(folder)] + ([str(registry.real_case(scratch.resolve()))] if scratch is not None else [])
                  + [str(home / d) for d in TOOLCHAIN_DIRS])
    allow_write = [str(folder)] + ([str(registry.real_case(scratch.resolve()))] if scratch is not None else [])
    # Edits and writes are allowed in the project folder only. "//" = an absolute path.
    scope = f"/{folder}/**"
    settings = {"permissions": {"allow": [f"Edit({scope})", f"Write({scope})", f"MultiEdit({scope})"],
                                "deny": DENIED_TOOLS},
                "sandbox": {
        "enabled": True, "failIfUnavailable": True, "allowUnsandboxedCommands": False,
        "autoAllowBashIfSandboxed": True,
        "filesystem": {"denyRead": deny, "allowRead": allow_read, "allowWrite": allow_write},
        "network": {"allowedDomains": NETWORK}}}
    args = [exe, "-p", "--output-format", "stream-json", "--verbose", "--permission-mode", "acceptEdits",
            "--allowedTools", ALLOWED_TOOLS, "--disallowedTools", ",".join(DENIED_TOOLS),
            "--settings", json.dumps(settings), "--setting-sources", "", "--strict-mcp-config",
            "--disable-slash-commands", "--append-system-prompt", SYSTEM,
            "--effort", EFFORT.get(effort, "low")]
    if model and model != AUTO:
        args += ["--model", model]
    if session:
        args += ["--resume", session]
    return args + ["--", prompt]


async def run(hub, run, folder: Path) -> tuple[str, str]:
    """Run (or continue) one coding task with Claude Code. -> (status, result). Emits hub events."""
    exe = binary()
    blocked = problem() if exe else "Claude Code isn't installed on this Mac (claude.com/download)."
    if blocked:
        return "failed", blocked
    from mint.agents import registry
    unsafe = registry.folder_problem(folder) or registry.symlink_problem(folder)
    if unsafe:
        return "failed", unsafe
    folder = Path(folder).expanduser().resolve()
    folder.mkdir(parents=True, exist_ok=True)
    before = codex._snapshot(folder)
    model = (run.agent.get("models") or [AUTO])[0]
    shown = "Claude Code's default" if model == AUTO else dict(models()).get(model, model)
    prompt = codex.build_prompt(run.task, run.context, folder)
    if run.thread_id and run.inbox:
        # A follow-up to a finished run: continue the same Claude Code session.
        prompt = "[Changes from the user, via Mint]\n" + "\n".join(run.inbox)
        run.inbox.clear()
    started = time.monotonic()
    run.model = f"claude/{model if model != AUTO else 'default'}"
    scratch = Path(tempfile.mkdtemp(prefix=f"{run.id}-", dir=scratch_root()))      # the JOB's folder, never shared
    mint_dir = codex.private_dir(run.id)         # Mint's own files (stderr): outside everything the job can write
    err_file = mint_dir / "stderr.txt"
    cache = scratch / "cache"
    cache.mkdir(exist_ok=True)
    (scratch / "tmp").mkdir(exist_ok=True)
    claude_plan.config_dir().mkdir(parents=True, exist_ok=True)
    try:
        while True:
            last_message, error_text, final = "", "", ""          # each turn answers for itself
            state: dict = {"model": "", "usage": {}, "result": False}
            args = build_args(exe, folder, model, run.effort, prompt, run.thread_id, cache)
            log.info("claude code: %s", " ".join(args[:-1])[:400])
            err = codex.open_private(err_file)      # stderr to a file: an unread pipe fills up and stalls a run
            try:
                process = await asyncio.create_subprocess_exec(
                    *args, cwd=str(folder), env=job_env(cache), stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE, stderr=err, start_new_session=True, limit=16 * 1024 * 1024)
            finally:
                os.close(err)
            interrupted = False
            try:
                while True:
                    if run.stop or (run.inbox and run.thread_id):
                        interrupted = not run.stop
                        await _stop(process)
                        break
                    if time.monotonic() - started > TIME_LIMIT:
                        await _stop(process)
                        return "failed", f"Claude Code took longer than {TIME_LIMIT / 60:g} minutes and was stopped."
                    try:
                        line = await asyncio.wait_for(process.stdout.readline(), 0.5)
                    except asyncio.TimeoutError:
                        continue
                    if not line:
                        break
                    kind, text = _event(hub, run, line.decode(errors="replace"), model, state)
                    if kind == "message":
                        last_message = text
                    elif kind == "error":
                        error_text = text
                    elif kind == "result":
                        final = text
                        break                       # the turn is over (a grandchild holding the pipe must not stall it)
                try:
                    await asyncio.wait_for(process.wait(), KILL_GRACE)
                except asyncio.TimeoutError:
                    await _stop(process)
            finally:
                # Whatever ended this turn (a stop, a timeout, an exception, a cancel): no Claude Code is left
                # running and editing, and what it already used is counted.
                _hard_kill(process)                 # (also after a clean exit: its children share the group)
                _count_partial(model, state)
            if run.stop:
                return "stopped", "Stopped on request."
            if interrupted:
                updates = "\n".join(run.inbox)
                run.inbox.clear()
                prompt = ("[Updated instructions from the user, via Mint - they override the earlier ones where "
                          f"they conflict]\n{updates}\nContinue from where you are.")
                hub.emit("progress", run, "changing course")
                continue
            if run.inbox and run.thread_id and not error_text:
                # A change that arrived before the session had a name (or as the turn ended): resume with it now.
                prompt = "[Changes from the user, via Mint]\n" + "\n".join(run.inbox)
                run.inbox.clear()
                hub.emit("progress", run, "making the changes")
                continue
            break

        stderr = codex.read_private(err_file)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)       # (rmtree never follows a link out of the folder)
        shutil.rmtree(mint_dir, ignore_errors=True)
    final = final or ("" if error_text else last_message)
    changed = sorted(p for p, t in codex._snapshot(folder).items() if before.get(p) != t)
    run.files = list(dict.fromkeys(run.files + changed))
    took = int(time.monotonic() - started)
    if error_text or (process.returncode != 0 and not final):
        reason = error_text or (stderr.strip().splitlines() or ["no output"])[-1]
        if error_text and claude_plan._classify(error_text).kind == "auth":   # only the CLI's own error event
            # Settings' sign-in state follows (and the pause)
            reason = f"Claude Code needs signing in again (Settings ▸ Models & agents): {reason[:200]}"
        return "failed", f"Claude Code stopped with an error after {took}s: {reason[:300]}"
    files = ", ".join(changed[:8]) + (f" and {len(changed) - 8} more" if len(changed) > 8 else "")
    page = next((p for p in changed if p.endswith("index.html")), None) or \
        next((p for p in changed if p.endswith(".html")), None)
    show = f" To show it: preview_site with path {folder / page}." if page else ""
    return "done", (f"Claude Code ({shown}) finished in {took}s, in {folder}. "
                    + (f"Files changed: {files}." if changed else "No files changed.") + show
                    + f"\nIts summary: {final[:1000]}")


KILL_GRACE = 5.0                   # seconds a stopped Claude Code gets to exit on SIGTERM before SIGKILL


async def _stop(process) -> None:
    """End a turn: SIGTERM to its process group, then SIGKILL if it hasn't gone within KILL_GRACE."""
    _kill(process)
    try:
        await asyncio.wait_for(process.wait(), KILL_GRACE)
    except asyncio.TimeoutError:
        pass
    _hard_kill(process)
    await process.wait()


# (A process id could in theory be reused between the leader exiting and this call; accepted: the group is probed first.)
def _hard_kill(process) -> None:
    """SIGKILL the run's process group - also after the leader has been reaped, for what it left behind. A group
    that no longer exists is left alone (signal 0 first): its id cannot be reused while a member lives, so a group
    that answers is ours."""
    try:
        os.killpg(process.pid, 0)
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        if process.returncode is None:
            try:
                process.kill()
            except (ProcessLookupError, OSError):
                pass


def _count_partial(model: str, state: dict) -> None:
    """A turn that ended without its result event (stopped, timed out, crashed) still used what its assistant
    messages reported: count the last usage seen for each."""
    if state.get("result") or not state.get("usage"):
        return
    total = {"input_tokens": 0, "output_tokens": 0}
    for used in state["usage"].values():
        total["input_tokens"] += sum(int(used.get(k) or 0) for k in
                                     ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        total["output_tokens"] += int(used.get("output_tokens") or 0)
    state["usage"] = {}
    try:
        from mint.core import usage
        usage.from_claude_code(state.get("model") or model, total)
    except Exception:
        log.debug("could not count a stopped turn's usage", exc_info=True)


def _kill(process) -> None:
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            process.terminate()
        except ProcessLookupError:
            pass


_WRITES = {"Write", "Edit", "MultiEdit", "NotebookEdit"}


def _event(hub, run, line: str, model: str = AUTO, state: dict | None = None) -> tuple[str, str]:
    """One JSON line of `claude -p --output-format stream-json` -> hub events. -> (kind, text): ("message", an
    assistant's words), ("result", the final answer), ("error", why it failed) or ("", "")."""
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        return "", ""
    if not isinstance(event, dict):
        return "", ""
    kind = event.get("type")
    state = {} if state is None else state
    if kind == "rate_limit_event":              # the plan's windows, as every Claude run reports them
        claude_plan.note_rate_limit(event)
        return "", ""
    if kind == "system" and event.get("subtype") == "init":
        state["model"] = str(event.get("model") or "")
        run.thread_id = str(event.get("session_id") or "") or run.thread_id
        run.steps += 1
        run.doing = "thinking"
        hub.emit("thinking", run)
    elif kind == "assistant":
        said = ""
        message = event.get("message") or {}
        if isinstance(message.get("usage"), dict):                # the latest figures per message, for a turn cut short
            state.setdefault("usage", {})[str(message.get("id") or len(state.get("usage", {})))] = message["usage"]
        for block in (event.get("message") or {}).get("content") or []:
            if not isinstance(block, dict):
                continue
            btype, data = block.get("type"), block.get("input") or {}
            if btype == "text" and str(block.get("text") or "").strip():
                said = str(block["text"]).strip()
                run.doing = said.splitlines()[0][:90]
                hub.emit("progress", run, run.doing)
            elif btype == "thinking":
                hub.emit("thinking", run)
            elif btype == "tool_use":
                name = str(block.get("name") or "")
                if name == "Bash":
                    run.doing = "running " + codex._command_words(str(data.get("command") or ""))
                    hub.emit("tool", run, run.doing, tool="run_command")
                elif name in _WRITES:
                    shown = Path(str(data.get("file_path") or data.get("notebook_path") or "")).name
                    if shown:
                        run.doing = f"wrote {shown}"
                        hub.emit("file", run, shown)
                else:
                    run.doing = f"using {name}"
                    hub.emit("thinking", run)
        return ("message", said) if said else ("", "")
    elif kind == "result":
        state["result"] = True
        claude_plan._count_usage(model, event)                # Settings ▸ Usage: under Claude, by the real model
        run.thread_id = str(event.get("session_id") or "") or run.thread_id
        text = str(event.get("result") or "").strip()
        if event.get("is_error") or event.get("subtype", "success") != "success":
            return "error", text or str(event.get("subtype") or "")
        return "result", text
    return "", ""
