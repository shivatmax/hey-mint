# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Who the sub-agents are: agents.json next to the package.

Each agent:
    {
      "name": "Astra",
      "color": "#8B7CFF",
      "role": "research",                  one line, shown to Mint when it picks an agent
      "models": ["openai/gpt-6-luna", "anthropic/claude-sonnet-5-5"],   its model, then its own backups,
                                           as "provider/model" (catalog.py); the backups set for every
                                           agent follow ("use_backups": false turns them off)
      "provider": "openai",                the first model's provider (kept for older code)
      "thinking": "none" | "low" | "medium",   the usual reasoning effort; Mint may pick per task
      "tools": ["web_search", "fetch_url", "write_file", ...],
      "instructions": "…",                 the agent's own system prompt
      "workspace": "~/Documents/Mint/agents/astra",   where its files go
      "max_steps": 24
    }

"runner": "cody" makes an agent Cody, Mint's coding agent (the old "Codex" agent): not a model loop but a front
for a coding CLI that plans, writes and runs the code itself in the agent's project folder. Its "engine" is
"claude" (Claude Code, claude_code.py) or "codex" (OpenAI Codex, the CLI inside the ChatGPT app, codex.py);
"engine_models" keeps the model chosen for each ("auto": the engine's own default). Without an "engine" the
default is Claude Code when it is installed and signed in, else Codex when that is here, else Claude Code.
Old files with a "Codex" agent (runner "codex") are read as Cody, keeping its on/off and chosen model.

Edit the file by hand, or ask Mint ("create an agent called Nova that…").
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import threading
from pathlib import Path

from mint.core import config

log = logging.getLogger("mint.agents")

PATH = config.PROJECT_ROOT / "agents.json"
WORK_ROOT = Path.home() / "Documents" / "Mint" / "agents"      # default; new agents use config.storage("Agents")

# The default for the built-in agents and new ones: Gemini Flash, newest first, on the Gemini key(s) every Mint
# user already has (8 Oct: GPT-6 Luna needed an OpenAI API key most people don't have - they only ran on the
# last-resort backup). Each model falls back to the next; both Gemini keys are tried (gemini_keys). The user can
# give any agent other models, and backups, in Settings ▸ Models & agents (or by asking Mint).
GEMINI_FLASH = ["gemini/gemini-3.8-flash", "gemini/gemini-3.7-flash", "gemini/gemini-3.6-flash"]
ONLY_PROVIDER, ONLY_MODEL = "gemini", "gemini-3.8-flash"
DEFAULT_MODEL = GEMINI_FLASH[0]
OLD_DEFAULT = "openai/gpt-6-luna"     # the built-ins' default before 8 Oct
CODEX_MODEL = "gpt-6-luna"
ENGINES = ("claude", "codex")
CODER = "cody"                         # the runner (and the lower-cased name) of the coding agent
ALIASES = {"codex": CODER, "claude code": CODER, "claude-code": CODER, "claudecode": CODER}   # "ask Codex to..."
ENGINE_NAMES = {"claude": "Claude Code", "codex": "Codex"}
ENGINE_PROVIDERS = {"claude": "claudecode", "codex": "codex"}

GEMINI_FAST = ["gemini-3.5-flash-lite", "gemini-3.7-flash", "gemini-3.5-flash", "gemini-3.1-flash-lite"]
GEMINI_DEEP = ["gemini-3.1-pro-preview", "gemini-3.5-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]

DEFAULTS = [
    {
        "name": "Astra",
        "color": "#8B7CFF",
        "role": "Research: searches the web, reads sources, and writes a sourced brief.",
        "provider": ONLY_PROVIDER,
        "models": list(GEMINI_FLASH),
        "thinking": "medium",
        "tools": ["web_search", "fetch_url", "write_file", "read_file", "list_files", "ask_user",
                  "report_progress"],
        "instructions": (
            "You are Astra, a meticulous research agent. Plan briefly, search, open the best "
            "sources with fetch_url (and watch_video for a talk, demo or tutorial video), and cross-check facts. Save your findings with write_file "
            "(a Markdown brief with a Sources section with URLs). Never invent facts or sources; "
            "say what you could not verify. Keep the final answer short: what you found, and "
            "where it is saved."),
        "max_steps": 24,
    },
    {
        "name": "Luna",
        "color": "#2EC4B6",
        "role": "Builder: RL environments and code - plans, writes files, and revises on request.",
        "provider": ONLY_PROVIDER,
        "models": list(GEMINI_FLASH),
        "thinking": "medium",
        "tools": ["write_file", "read_file", "list_files", "web_search", "fetch_url", "ask_user",
                  "report_progress"],
        "instructions": (
            "You are Luna, a builder agent for reinforcement-learning environments and code. "
            "Follow the instructions you are given exactly; they come from Mint, who tracks what "
            "the user wants and may send you updated instructions mid-task - when one arrives, "
            "adapt the plan at once and say what changed. Work in your workspace: write complete, "
            "runnable files (no placeholders). If a requirement is ambiguous and matters, ask with "
            "ask_user instead of guessing. Finish with a short summary of the files and how to run them."),
        "max_steps": 30,
    },
    {
        "name": "Cody",
        "color": "#10A37F",
        "role": ("Coding: builds websites, apps and scripts in a project folder, runs and checks them, and "
                 "takes follow-up changes. Works with Claude Code or Codex (Settings picks which)."),
        "runner": CODER,
        "provider": "codex",
        "models": ["auto"],                  # auto: the engine's own default model (Settings picks another)
        "thinking": "low",
        "tools": [],
        "instructions": "",
        "max_steps": 1,
        "builtin": True,
    },
    {
        "name": "Sage",
        "color": "#FFB547",
        "role": "Writer: long documents, reports and PDFs from notes or research.",
        "provider": ONLY_PROVIDER,
        "models": list(GEMINI_FLASH),
        "thinking": "low",
        "tools": ["write_file", "read_file", "list_files", "create_pdf", "ask_user", "report_progress"],
        "instructions": (
            "You are Sage, a writing agent. Produce well-structured, complete documents: clear "
            "headings, no filler. Save drafts with write_file (Markdown) and make a PDF with "
            "create_pdf when asked. Ask with ask_user only if the audience or purpose is unclear."),
        "max_steps": 20,
    },
]

_lock = threading.Lock()


def _normal(agent: dict) -> dict:
    agent = dict(agent)
    if not isinstance(agent.get("models"), list):
        agent["models"] = []                              # a hand-edited file: never a reason to fail every agent
    if "engine_models" in agent and not isinstance(agent["engine_models"], dict):
        agent["engine_models"] = {}
    agent["name"] = str(agent.get("name", "Agent")).strip() or "Agent"
    agent.setdefault("color", "#7FD1FF")
    agent.setdefault("role", "")
    if is_coder(agent):
        agent = _normal_coder(agent)
    else:
        agent["models"] = normal_models(agent)
        agent["provider"] = agent["models"][0].split("/", 1)[0]
        agent.pop("fallback", None)                   # folded into "models"
        agent.pop("allow_other_models", None)
    if agent.get("thinking") not in ("none", "low", "medium"):
        preset = next((d for d in DEFAULTS if d["name"].lower() == agent["name"].lower()), None)
        agent["thinking"] = preset["thinking"] if preset else "low"
    agent.setdefault("tools", ["web_search", "fetch_url", "write_file", "read_file", "ask_user",
                               "report_progress"])
    if "web_search" in agent["tools"] and "watch_video" not in agent["tools"]:
        # Any agent that reads the web can watch a video on it (saved agents too).
        agent["tools"] = [*agent["tools"], "watch_video"]
    agent.setdefault("instructions", f"You are {agent['name']}, a helpful agent.")
    agent.setdefault("max_steps", 24)
    slug = re.sub(r"[^a-z0-9]+", "-", agent["name"].lower()).strip("-") or "agent"
    agent.setdefault("workspace", str(config.storage("Agents") / slug))
    return agent


def is_coder(agent: dict) -> bool:
    """Is this Cody (the coding agent)? Its runner was "codex" before the rename."""
    return agent.get("runner") in (CODER, "codex")


def _codex_installed() -> bool:
    """Is the Codex program on this Mac? (Signed out is still "installed": that gets a clear sign-in message, not a
    silent switch to Claude Code. An upgrader WITHOUT Codex is not pinned to an engine that can't run.)"""
    try:
        from mint.agents import codex
        return bool(codex.binary())
    except Exception:
        return False


def _normal_coder(agent: dict) -> dict:
    """Cody's shape: the runner, its name (the old "Codex" entry carries over), its role (built in: always the
    current one), the saved engine ("" = the default one) and each engine's model. A file from before the engines
    kept one model, which was Codex's: it becomes Codex's, and a model other than "auto" keeps Cody on Codex."""
    legacy = "engine_models" not in agent
    was_codex = agent.get("runner") == "codex"          # read from a file written before Cody
    agent["runner"] = CODER
    if agent["name"].lower() == "codex":
        agent["name"] = "Cody"
    agent["role"] = next(d["role"] for d in DEFAULTS if d.get("runner") == CODER)
    chosen = {k: str(v) for k, v in (agent.get("engine_models") or {}).items()
              if k in ENGINES and isinstance(v, str) and v}
    old = [str(m).split("/", 1)[-1] for m in (agent.get("models") or []) if m]
    if legacy and old:
        chosen["codex"] = old[0]
    agent["engine_models"] = chosen
    engine = agent.get("engine") if agent.get("engine") in ENGINES else ""
    if legacy and not engine and (chosen.get("codex", "auto") != "auto"
                                  or (was_codex and not agent.get("off") and _codex_installed())):
        engine = "codex"          # a working Codex (or one with a model chosen) is never moved to Claude Code silently
    agent["engine"] = engine
    agent["provider"] = ENGINE_PROVIDERS.get(engine, "codex")
    agent["models"] = [chosen.get(engine or "codex", "auto")]
    if "workspace" not in agent:
        # Its projects stay where the Codex agent put them.
        old_folder = config.storage("Agents") / "codex"
        agent["workspace"] = str(old_folder if old_folder.exists() else config.storage("Agents") / "cody")
    return agent


# --- where Cody may work ------------------------------------------------------------------------------------------

HIDDEN_OR_SYSTEM = ("library", "applications", "public")          # (every dot-folder in the home folder is refused too)
# Outside the home folder only these hold projects (below a disk: /Volumes/Disk/proj - the disk's own root is refused). The temp folders do
# not: they are shared (other runs' scratch folders, Mint's own temp files) and nobody keeps a project there.
SHARED = "/Users" + "/Shared"                                # (written so: the publish scan reads a literal as a home path)
OUTSIDE_HOME_OK = ("/Volumes", SHARED)
MIN_DEPTH = {SHARED: 1, "/Volumes": 2}                              # (levels below the root; 1 when not listed)
CLOUD_FOLDERS = (("library", "cloudstorage"), ("library", "mobile documents", "com~apple~clouddocs"))
GLOB_CHARS = set("*?[]{}\\\n\r\0")


def _cf(path) -> str:
    """A path as text for comparing: case-folded (the Mac's disks ignore case: ~/library is ~/Library), no trailing /."""
    return str(path).casefold().rstrip("/") or "/"


def _inside(path: str, root: str) -> bool:
    """`path` is `root` or below it (both from _cf)."""
    return path == root or path.startswith(root.rstrip("/") + "/")


def real_case(path: Path) -> Path:
    """`path` spelled the way the disk spells it. The Mac's disks ignore case, so ~/documents/site is a real folder
    whose true name is ~/Documents/site; the sandbox's rules compare text, so they must be given the true spelling.
    (Each component is looked up in its parent folder; a part that does not exist yet stays as written.)"""
    try:
        current = Path("/")
        parts = Path(path).parts[1:]
        for i, part in enumerate(parts):
            try:
                names = os.listdir(current)
            except OSError:
                return current.joinpath(*parts[i:])
            exact = part if part in names else next((n for n in names if n.casefold() == part.casefold()), part)
            current = current / exact
        return current
    except (OSError, ValueError):
        return Path(path)


def private_roots() -> list[str]:
    """Mint's own folders as real paths: its storage root, its install folder and its support folders (and their
    "Hey Mint" / "Mint" siblings). The sandbox denies reading them wherever they are (claude_code.build_args)."""
    from mint.agents import claude_plan
    support = Path(claude_plan.SUPPORT).resolve()
    found = [config.storage().resolve(), config.PROJECT_ROOT.resolve(), support, support.parent / "Hey Mint",
             support.parent / "Mint"]
    return list(dict.fromkeys(str(real_case(p)) for p in found))


def folder_problem(folder) -> str:
    """'' when `folder` is a place for one of Cody's projects, else why not (in words for Mint to say). The model
    chooses the `folder` argument, and the sandbox opens whatever it names for reading and writing: so never a name
    with glob characters (they would widen the permission rules), the home folder or a parent of it, a direct child of
    it (Documents, Desktop...), a hidden or Library folder (credentials, Keychains, Mint's own folders and the Claude /
    Codex settings - but cloud drives below ~/Library/CloudStorage/<provider> and iCloud Drive are fine), Mint's
    support folders and storage root, a temp folder, or anything outside the home folder except /Volumes and
    the Mac's shared folder. Symlinks are followed first, and every comparison ignores case. Cody's own Agents/cody folder is
    always fine, wherever the storage folder is."""
    raw = str(folder or "").strip()
    refuse = (f"Cody can't work in {raw or 'that folder'}: it's a system, private or Mint folder. Pick a project "
              "folder like ~/Projects/site, or leave it out.")
    if not raw:
        return refuse
    if GLOB_CHARS & set(raw) or any(ord(c) < 32 or ord(c) == 127 for c in raw):
        return f"Cody can't work in {raw!r}: folder names with [ ] {{ }} * ? or a backslash aren't supported."
    if not (raw.startswith("~") or os.path.isabs(raw)):
        return f"Cody can't work in {raw}: give the full path, like ~/Projects/site."
    try:
        resolved = Path(raw).expanduser().resolve()
        if GLOB_CHARS & set(str(resolved)) or any(ord(c) < 32 or ord(c) == 127 for c in str(resolved)):
            return f"Cody can't work in {raw!r}: folder names with [ ] {{ }} * ? or a backslash aren't supported."
        path = _cf(resolved)
        home = _cf(Path.home().resolve())
        agents = config.storage("Agents").resolve()
        roots = [_cf((Path.home() / "Documents" / "Mint").resolve()), _cf(agents.parent), _cf(agents)]
        own = _cf(agents / "cody")
        from mint.agents import claude_plan
        support = Path(claude_plan.SUPPORT).resolve()
        mint_support = [_cf(support), _cf(support.parent / "Hey Mint"), _cf(support.parent / "Mint")]
        project_root = _cf(config.PROJECT_ROOT.resolve())
        # the legacy Agents/codex folder is Cody's own only while it is Cody's stored workspace (nothing else counts)
        legacy = _cf(agents / "codex")
        legacy_is_stored = any(
            is_coder(agent) and agent.get("workspace") and _cf(Path(str(agent["workspace"])).expanduser().resolve()) == legacy
            for agent in load())
        workspaces = [legacy] if legacy_is_stored else []
    except Exception:
        return refuse
    if any(_inside(path, m) for m in mint_support):
        return refuse                                        # Mint's own support folders (its Claude login lives there)
    if any(_inside(_cf(r), path) for r in private_roots()):
        return refuse                                        # Mint's own folders, and any folder that contains one
    if _inside(path, own):
        return ""                                            # Cody's own project folders
    if _inside(home, path):
        return refuse                                        # the home folder, or something that contains it
    if any(_inside(r, path) or _inside(path, r) for r in roots) and not any(_inside(path, w) for w in workspaces):
        return refuse                                        # Mint's storage folders: the root, its parents, what is in it
    if _inside(path, home):
        parts = path[len(home):].strip("/").split("/")
        cloud = (any(tuple(parts[:len(c)]) == c and len(parts) >= len(c) + (1 if len(c) == 3 else 2)
                     for c in CLOUD_FOLDERS)           # a folder below CloudStorage/<provider> or iCloud's CloudDocs
                 or (len(parts) >= 5 and parts[:2] == ["library", "mobile documents"] and parts[3] == "documents"))
        #                                                a folder in an app's iCloud container (Mobile Documents/<app>/Documents/<x>)
        if not cloud and len(parts) == 1 and not parts[0].startswith(".") and parts[0] not in HIDDEN_OR_SYSTEM:
            return (f"Cody can't work directly in {raw}: pick a folder inside it, like {raw.rstrip('/')}/site.")
        if not cloud and (len(parts) < 2 or parts[0].startswith(".") or parts[0] in HIDDEN_OR_SYSTEM):
            return refuse
    else:
        for root in OUTSIDE_HOME_OK:
            rest = path[len(_cf(root)):].strip("/").split("/") if _inside(path, _cf(root)) else []
            if rest and rest != [""] and len(rest) >= MIN_DEPTH.get(root, 1):
                break
        else:
            return refuse
    if _inside(path, project_root):
        return refuse                                        # Mint's own folder
    return ""


def symlink_problem(folder) -> str:
    """'' when no top-level entry of the project folder (nor of its .claude or .git folders) is a symlink that leads
    out of it - a project made elsewhere could aim one at the home folder or a credential file. Cheap: ONE level only.
    A link deeper down is not found here; for Bash it is the sandbox (Seatbelt) that stops it, and nothing here claims
    that Claude Code's own Edit / Write tools are contained against such a link."""
    root = Path(folder)
    try:
        base = root.resolve()
        for where in (root, root / ".claude", root / ".git"):
            if where.is_symlink() or not where.is_dir():
                continue                                     # (a link at the top is itself found by the scan of its parent)
            with os.scandir(where) as entries:
                for count, entry in enumerate(entries):
                    if count > 5000:
                        break
                    if entry.is_symlink():
                        target = Path(os.path.realpath(entry.path))
                        if target != base and base not in target.parents:
                            return (f"The project folder has a link ({entry.name}) that leads outside it, so Cody "
                                    "won't work there.")
    except OSError:
        return ""
    return ""


def default_engine() -> str:
    """Claude Code when it is installed and signed in (in Mint's own config folder), else Codex when it is here,
    else Claude Code (the row then says what to set up)."""
    from mint.agents import claude_code, codex
    for engine, module in (("claude", claude_code), ("codex", codex)):
        try:
            if not module.problem():
                return engine
        except Exception:
            log.debug("could not check %s", engine, exc_info=True)
    return "claude"


def engine_of(agent: dict) -> str:
    """The engine Cody runs on: the one the user chose, else the default."""
    return agent.get("engine") if agent.get("engine") in ENGINES else default_engine()


def model_of(agent: dict, engine: str | None = None) -> str:
    """The model chosen for an engine (the agent's own when not given): a slug, or "auto"."""
    return (agent.get("engine_models") or {}).get(engine or engine_of(agent), "auto")


def resolve_coder(agent: dict) -> dict:
    """Cody with its engine decided now: "engine", "models" (that engine's model) and "provider" filled in."""
    engine = engine_of(agent)
    return dict(agent, engine=engine, models=[model_of(agent, engine)], provider=ENGINE_PROVIDERS[engine])


def engine_problem(engine: str) -> str:
    """Why this engine can't run here ('' when it can)."""
    try:
        if engine == "claude":
            from mint.agents import claude_code
            return claude_code.problem()
        from mint.agents import codex
        return codex.problem()
    except Exception as error:
        return f"{ENGINE_NAMES.get(engine, engine)} can't be checked here ({error})."


def normal_models(agent: dict) -> list[str]:
    """The agent's models as "provider/model", in order. Older agents.json files had "provider" + bare model
    ids (and, before that, only GPT-6 Luna was allowed: agents made then said OpenRouter "openai/gpt-6-luna"),
    plus an optional "fallback" block. An agent the user never set models for (legacy, or still on the old
    GPT-6 Luna default) runs on the Gemini Flash chain."""
    from mint.agents import catalog
    provider = str(agent.get("provider") or "")
    legacy = not agent.get("models_v2")
    refs = []
    for raw in agent.get("models") or []:
        raw = str(raw).strip()
        if not raw:
            continue
        if legacy and not agent.get("allow_other_models"):
            refs += GEMINI_FLASH             # never chosen by the user: today's default, not the old GPT-6 Luna
            continue
        head = raw.split("/", 1)[0]
        if head in catalog.all_providers() and "/" in raw and not (legacy and provider == "openrouter"):
            refs.append(raw)
        else:
            refs.append(catalog.join(provider or catalog.guess_provider(raw), raw))
    fb = agent.get("fallback")
    if isinstance(fb, dict) and agent.get("allow_other_models"):
        refs += [catalog.join(fb.get("provider", "gemini"), m) for m in fb.get("models") or []]
    out = list(dict.fromkeys(refs)) or list(GEMINI_FLASH)
    if out == [OLD_DEFAULT] and not agent.get("chose_models"):
        out = list(GEMINI_FLASH)             # the old stock default, never changed by the user
    return out


def load() -> list[dict]:
    raw_text = None
    with _lock:
        if not PATH.exists():
            _write(DEFAULTS)
        try:
            raw_text = PATH.read_text()
            data = json.loads(raw_text)
            agents = data.get("agents", data) if isinstance(data, dict) else data
            removed = {str(n).lower() for n in (data.get("removed", []) if isinstance(data, dict) else [])}
        except (OSError, json.JSONDecodeError) as error:
            log.warning("agents.json unreadable (%s); using the defaults", error)
            agents, removed = DEFAULTS, set()
    migrated = any(isinstance(a, dict) and a.get("runner") == "codex" for a in agents)   # a file from before Cody
    agents = [_normal(a) for a in agents if isinstance(a, dict)]
    removed = {_removed_name(n) for n in removed}
    # Built-in agents added after agents.json was written appear too, unless the user removed them. (An old
    # "Codex" entry has become Cody above, so it is not added twice.)
    have = {a["name"].lower() for a in agents}
    agents += [_normal(dict(d)) for d in DEFAULTS if d.get("builtin") and d["name"].lower() not in removed
               and (d["name"].lower() not in have or (d.get("runner") == CODER and not any(is_coder(a) for a in agents)))]
    # A user-made agent already called "Cody" must not swallow (or be swallowed by) the built-in one: it becomes
    # "Cody 2" (its own folder too, when it was on the default one).
    renamed = False
    if any(is_coder(a) for a in agents):
        taken = {a["name"].lower() for a in agents}
        for a in agents:
            if a["name"].lower() == "cody" and not is_coder(a):
                n = 2
                while f"cody {n}" in taken:
                    n += 1
                old_folder = config.storage("Agents") / "cody"
                if a.get("workspace") == str(old_folder):
                    new_folder = config.storage("Agents") / f"cody-{n}"
                    try:                                    # its files go with it (the built-in Cody starts clean)
                        if old_folder.exists() and not new_folder.exists():
                            shutil.move(str(old_folder), str(new_folder))
                    except OSError:
                        log.warning("could not move %s to %s", old_folder, new_folder)
                    a["workspace"] = str(new_folder)
                a["name"] = f"Cody {n}"
                taken.add(a["name"].lower())
                renamed = True
    seen: set[str] = set()
    agents = [a for a in agents if not (a["name"].lower() in seen or seen.add(a["name"].lower()))]
    if renamed or migrated:                                  # saved at once: a rename, or the migration's result, never flips
        try:
            with _lock:
                if PATH.read_text() == raw_text:             # only if nobody saved meanwhile (a save wins; this
                    _write(agents, sorted(removed))          # migration is simply redone on the next load)
        except OSError:
            log.warning("could not save the renamed agent", exc_info=True)
    return agents


def _write(agents: list[dict], removed: list[str] | None = None) -> None:
    data = {"agents": agents}
    if removed:
        data["removed"] = sorted(set(removed))
    tmp = PATH.with_suffix(".tmp")           # a quit in the middle of a write loses no agent
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    os.chmod(tmp, 0o600)
    tmp.replace(PATH)


def _alias(name: str) -> str:
    """"codex" (the agent's old name) and "claude code" are Cody; anything else is itself, lower-cased."""
    wanted = str(name).strip().lower()
    return ALIASES.get(wanted, wanted)


def _removed_name(name) -> str:
    """A name from the file's removed list: only the old built-in's own name, "codex", means Cody ("claude code"
    there is some user's own deleted agent and must not hide Cody)."""
    typed = str(name).strip().lower()
    return CODER if typed == "codex" else typed


def _removed() -> list[str]:
    try:
        data = json.loads(PATH.read_text())
        return [_removed_name(n) for n in data.get("removed", [])] if isinstance(data, dict) else []
    except (OSError, json.JSONDecodeError):
        return []


def get(name: str) -> dict | None:
    """An agent by name. An exact name always wins ("Codex" is a user's own agent if they made one); only without
    one do the old names ("codex", "claude code") mean Cody; then a part of a name."""
    typed = name.strip().lower()
    agents = load()
    exact = next((a for a in agents if a["name"].lower() == typed), None)
    if exact:
        return exact
    wanted = _alias(typed)
    aliased = next((a for a in agents if a["name"].lower() == wanted), None)
    if aliased:
        return aliased
    return next((a for a in agents if wanted and wanted in a["name"].lower()), None)


def unusable(agent: dict) -> str:
    """Why this agent can't take work now ('' when it can): turned off in Settings, or (Cody) its engine - Claude
    Code or Codex - not set up on this Mac."""
    if agent.get("off"):
        return f"{agent['name']} is turned off (Settings ▸ Models & agents)."
    if is_coder(agent):
        return engine_problem(engine_of(agent))
    return ""


def active() -> list[dict]:
    """The agents that can take work: on, and (Cody) its engine set up."""
    return [a for a in load() if not unusable(a)]


def set_model(name: str, model: str) -> dict | None:
    """Cody's model on its current engine: a slug from that engine's list, or "auto" (the engine's own default)."""
    agent = get(name)
    if agent is None:
        return None
    if is_coder(agent):
        engine = engine_of(agent)                      # (the stored engine - possibly "" - is left as it is)
        return save(dict(agent, engine_models={**agent.get("engine_models", {}), engine: model}))
    return save(dict(agent, models=[model]))


def set_engine(name: str, engine: str) -> dict | None:
    """Which engine Cody runs on: "claude" (Claude Code) or "codex". Each keeps the model chosen for it."""
    agent = get(name)
    if agent is None or not is_coder(agent) or engine not in ENGINES:
        return None
    return save(dict(agent, engine=engine))


def set_on(name: str, on: bool) -> dict | None:
    """Turn an agent on or off (kept in agents.json; off agents are left out of the roster and refuse work)."""
    agent = get(name)
    if agent is None:
        return None
    agent = dict(agent)
    if on:
        agent.pop("off", None)
    else:
        agent["off"] = True
    return save(agent)


def save(agent: dict) -> dict:
    agent = _normal(dict(agent, models_v2=True))
    agents = [a for a in load() if a["name"].lower() != agent["name"].lower()]
    agents.append({k: v for k, v in agent.items()})
    removed = [n for n in _removed() if n.lower() != agent["name"].lower()]
    with _lock:
        _write(agents, removed)
    return agent


def remove(name: str) -> bool:
    agents = load()
    typed = name.strip().lower()
    gone = typed if any(a["name"].lower() == typed for a in agents) else _alias(typed)    # an exact name wins
    victim = next((a for a in agents if a["name"].lower() == gone), None)
    if victim is None:
        return False
    kept = [a for a in agents if a is not victim]
    with _lock:
        # (only a built-in is remembered as removed: a user's own agent that shares an old name must not take Cody with it)
        _write(kept, _removed() + ([gone] if victim.get("builtin") or is_coder(victim) else []))
    return True


def color_rgb(agent: dict) -> tuple:
    value = str(agent.get("color", "#7FD1FF")).lstrip("#")
    try:
        return tuple(int(value[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError:
        return (0.5, 0.82, 1.0)


PALETTE = ["#8B7CFF", "#2EC4B6", "#FFB547", "#FF6B9A", "#4DA3FF", "#7BE07B", "#FF8A4C", "#C77DFF"]


def next_color() -> str:
    used = {a["color"].upper() for a in load()}
    return next((c for c in PALETTE if c.upper() not in used), PALETTE[len(used) % len(PALETTE)])
