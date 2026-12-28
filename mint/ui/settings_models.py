# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings ▸ Models & agents: API keys for every model provider, the backup models, and the sub-agents.

Basic view: the Gemini keys, "AI models for your agents" with OpenAI (and every provider that already has a key),
More providers… to open the rest right there, and the agents. All settings (the switch at the top) also shows
every provider, how two Gemini keys share the work, your own endpoints, and the backups for every agent.
Each provider row: its brand tile, what it gives, a Set / Not set badge, Add key and Test.

- Gemini: key 1 (required, the voice) and up to four more (Add another key), each with Change and Remove; how they share the work (gemini_keys.py).
- OpenAI, Anthropic, OpenRouter, Groq, xAI: add / change / remove a key, and Test it (lists its models).
- Ollama: its address on this Mac, and Test. Custom OpenAI-compatible endpoints: add, test, remove.
- Backups for every agent: up to three models tried after an agent's own, and Gemini as the last resort.
- Agents: every agent with its model and backups; Edit (name, role, instructions, model, two backups,
  thinking, web tools) and Remove for agents the user made; Add an agent.

Keys go to .env (mode 600) through catalog.write_key and are never shown - only their last four
characters. Model menus are built from cached lists (catalog.cached_models); the live lists load in the
background when the page opens, so the page never waits on the network. What the page shows (keys,
the saved settings, the agents) is read by `facts` on Settings' reader thread, not the main thread.
"""

from __future__ import annotations

import logging
import os
import re
import threading

import AppKit
import objc
from PyObjCTools import AppHelper

from mint.agents import catalog, registry, screen_model
from mint.ui import settings_art

KEYED = ("openai", "anthropic", "openrouter", "groq", "xai")
ESSENTIAL = ("openai",)                  # shown in the basic view even without a key
# What each provider gives, in plain words (and where its key comes from).
GIVES = {"openai": "GPT models. Key: platform.openai.com/api-keys",
         "anthropic": "Claude - great at writing and code. Key: console.anthropic.com",
         "openrouter": "Hundreds of models, one key. Key: openrouter.ai/keys",
         "groq": "Very fast open models, free tier. Key: console.groq.com/keys",
         "xai": "Grok models. Key: console.x.ai",
         "ollama": "Free models that run on this Mac, no key. Get it at ollama.com"}
_refreshed = [0.0]


def facts() -> dict:
    """Settings' reader thread: the quick things the page shows (keys, saved settings, the agents) - and the
    background refresh of the model lists, every 5 minutes. The plans' sign-ins (slow: they ask each CLI) are read
    apart, by plan_facts, as their own part of the page."""
    import time

    from mint.core import gemini_keys
    if time.monotonic() - _refreshed[0] > 300:
        _refreshed[0] = time.monotonic()
        catalog.refresh_lists()
        threading.Thread(target=screen_model.refresh, daemon=True, name="screen-models").start()
    from mint.ui import settings_local
    screen_model.refresh(online=False)          # which local models see: asked of this Mac only
    return {"gemini_status": gemini_keys.status(), "gemini_keys": len(gemini_keys.keys()),
            "keys": {provider: catalog.key(provider) for provider in KEYED}, "settings": catalog.settings(),
            "custom": {cid: dict(spec, has_key=bool(catalog.key(cid)))
                       for cid, spec in catalog.custom_providers().items()},
            "agents": registry.load(), "pals": _pals(), "local": settings_local.facts()}


log = logging.getLogger("mint.settings")


def plan_facts(quick: bool = False) -> dict:
    """Settings' reader thread (the "plans" part): each plan's sign-in as its CLI says (cached by the plan modules),
    and Cody's engine with why each engine can't run. Never on the main thread: these run `claude auth status`,
    Codex's app-server and `agy`.

    quick=True runs no command at all (the page must not wait 8-25 s for `agy usage`, Codex's app-server...): each plan
    gives what its module has cached, "checking" when it has nothing yet (its check then starts in the background),
    and Cody's side is what the last full read said."""
    if quick:
        return quick_plan_facts()
    coder = next((a for a in registry.load() if registry.is_coder(a)), None)
    return {"claude": _claude_facts(), "chatgpt": _chatgpt_facts(), "google": _google_facts(),
            "coder": coder, "cody": _cody_facts(coder), "codex_models": _codex_models(),
            "pals": _pals() if coder else {}}


def quick_plan_facts() -> dict:
    """plan_facts without a single command: cached answers (a check starts behind them for what is not cached), and
    "checking": True on a plan whose sign-in is not known yet. Cody's engine and the pals are the last full read's."""
    from mint.ui import settings as sw
    last = sw._FACTS_CACHE.get("plans")
    old = last[1][1] if last and last[1][0] else {}
    out = {"claude": _quiet(_claude_quick), "chatgpt": _quiet(_chatgpt_quick), "google": _quiet(_google_quick),
           "coder": old.get("coder"), "cody": old.get("cody") or {}, "codex_models": old.get("codex_models") or
           {"list": [], "selected": ""}, "pals": old.get("pals") or {}}
    for kind in ("claude", "chatgpt", "google"):
        if out[kind].get("checking") and old.get(kind):
            out[kind] = old[kind]                # nothing cached, but a full read answered before: that, not "Checking…"
    out["checking"] = any(out[k].get("checking") for k in ("claude", "chatgpt", "google"))
    return out


def _quiet(read) -> dict:
    try:
        return read()
    except Exception:
        log.debug("settings: a quick plan read failed", exc_info=True)
        return {"installed": False, "status": {}, "checking": True}


def _claude_quick() -> dict:
    from mint.agents import claude_plan
    have = bool(claude_plan.binary())
    state = claude_plan._cached_or_refresh() if have else {}
    return {"installed": have, "status": state, "running": claude_plan.running(), "paused": claude_plan.auth_paused(),
            "problem": "", "checking": have and not state}


def _chatgpt_quick() -> dict:
    from mint.agents import codex_plan
    have = bool(codex_plan.binary())
    state = codex_plan._cached_or_refresh() if have else {}
    return {"installed": have, "status": state, "paused": codex_plan.auth_paused(), "blocked": codex_plan.plan_blocked(),
            "problem": "", "limits": codex_plan.limits_cached() if state.get("loggedIn") else None,
            "limits_age": codex_plan.limits_age(), "login_pending": codex_plan.login_pending(),
            "login_note": codex_plan.login_note(), "checking": have and not state}


def _google_quick() -> dict:
    agy = _agy()
    if agy is None:
        return {"available": False}
    have = bool(agy.binary())
    state = dict(agy._cached_or_refresh() or {}) if have else {}
    out = {"available": True, "installed": have, "status": state, "pending": False, "limits": None, "login_note": "",
           "checking": have and not state}
    try:
        out["pending"] = bool(agy.login_pending())
        out["login_note"] = str(agy.login_note() or "")
    except Exception:
        pass
    if state.get("signed_in"):
        out["limits"] = agy.limits_cached()           # never `agy usage` here: the Refresh button and the sheet do
    return out


def _agy():
    """agents/agy_plan.py (the Google AI Pro plan), or None in a Mint without it."""
    try:
        from mint.agents import agy_plan
        return agy_plan
    except ImportError:
        return None


def _google_facts() -> dict:
    """The Google AI Pro plan through Antigravity: is `agy` here, who is Mint's own sign-in, a sign-in waiting for
    its code, and its last limits reading."""
    agy = _agy()
    if agy is None:
        return {"available": False}
    have = bool(agy.binary())
    state = dict(agy.status() or {}) if have else {}
    out = {"available": True, "installed": have, "status": state, "pending": False, "limits": None, "login_note": ""}
    try:
        out["pending"] = bool(agy.login_pending())
        out["login_note"] = str(agy.login_note() or "") if hasattr(agy, "login_note") else ""
    except Exception:
        pass
    if state.get("signed_in"):
        try:
            out["limits"] = agy.limits(fresh=False)
        except Exception:
            out["limits"] = None
    return out


def _claude_facts() -> dict:
    """Think with Claude: is the CLI here, and who is Mint's Claude signed in as (claude_plan.status, cached)."""
    from mint.agents import claude_plan
    have = bool(claude_plan.binary())
    return {"installed": have, "status": claude_plan.status() if have else {}, "running": claude_plan.running(),
            "paused": claude_plan.auth_paused(),
            "problem": _safe(claude_plan.problem) if have else ""}    # why Claude can't take a job now ("" = ready)


def _chatgpt_facts() -> dict:
    """The ChatGPT plan: is the Codex CLI here, who is Mint's own ChatGPT signed in as (codex_plan.status, cached),
    and its last limits reading (never run here: the Refresh button and the page's own background check do)."""
    from mint.agents import codex_plan
    have = bool(codex_plan.binary())
    state = codex_plan.status() if have else {}
    return {"installed": have, "status": state, "paused": codex_plan.auth_paused(),
            "blocked": codex_plan.plan_blocked(), "problem": _safe(codex_plan.problem) if have else "",
            "limits": codex_plan.limits_cached() if state.get("loggedIn") else None,
            "limits_age": codex_plan.limits_age(), "login_pending": codex_plan.login_pending(),
            "login_note": codex_plan.login_note()}


def _safe(work) -> str:
    try:
        return str(work() or "")
    except Exception as error:
        return f"Mint couldn't check ({str(error)[:80]})."


def claude_account_words(status: dict) -> str:
    """Which account Mint's Claude uses: "Acme · Team plan" (org and plan from `claude auth status`; the
    email is shown nowhere else in Settings, so it isn't here either). "" when signed out."""
    if not status or not status.get("loggedIn"):
        return ""
    plan = str(status.get("subscriptionType") or "")
    return " · ".join(x for x in (str(status.get("orgName") or ""), _PLANS.get(plan, plan)) if x)


def claude_ready_words(info: dict) -> str:
    """Whether Claude can take a job right now, in plain words (the page's facts: info["problem"])."""
    if not info.get("installed"):
        return "Claude Code isn't installed on this Mac."
    return str(info.get("problem") or "") or "Ready - Claude can take a job now."


def claude_test() -> str:
    """One tiny question to Mint's Claude (what llm.think sends it, but without Gemini's fallback, so a Claude
    problem shows instead of being covered up). Blocking: off the main thread. -> "Works - answered in 2.3 s" or
    the plain problem."""
    import time

    from mint.agents import claude_plan
    from mint.core import llm
    started = time.monotonic()
    try:
        claude_plan.clear_limit()                # a real try: a limit still there benches it again at once
        problem = claude_plan.problem()
        if problem and not problem.startswith("Think with Claude is off"):
            return problem
        text = claude_plan.think("Reply with the single word: ok", llm.THINK_SYSTEM)
    except Exception as error:
        return " ".join(str(error).split())[:200] or "Claude didn't answer."
    if not str(text).strip():
        return "Claude answered with nothing."
    return f"Works - answered in {time.monotonic() - started:.1f} s"


def _pals() -> dict:
    """{agent name: (species, rgb)} - the critter each agent wears (critters.pal_for reads the registry: here, on
    the reader thread)."""
    from mint.ui import critters
    out = {}
    for agent in registry.load():
        try:
            pal = critters.pal_for(agent)
        except Exception:
            pal = None
        if pal:
            out[agent["name"]] = pal
    return out


def _codex_models() -> dict:
    """What Codex offers ([(slug, name)], from its own cache) and the model it is set to - read with the facts."""
    try:
        from mint.agents import codex as codex_runner
        return {"list": codex_runner.models(), "selected": codex_runner.selected()}
    except Exception:
        return {"list": [], "selected": ""}


def _cody_facts(agent: dict | None) -> dict:
    """Cody's engine (the chosen one, else the default), that engine's model, and why each engine can't run ('' =
    it can) - read with the facts: they may run `claude auth status` and `codex --version`."""
    if agent is None:
        return {}
    engine = registry.engine_of(agent)
    return {"engine": engine, "model": registry.model_of(agent, engine),
            "problems": {name: registry.engine_problem(name) for name in registry.ENGINES}}


def _codex_problem() -> str:
    """Why Codex can't run on this Mac ('' when it can) - read with the facts: it runs codex --version."""
    try:
        from mint.agents import codex as codex_runner
        return codex_runner.problem()
    except Exception as error:
        return f"Codex can't be checked ({error})."


def page(win, page, facts: dict) -> None:
    """AI models & agents, one question at a time: what Mint runs on (Gemini or this Mac, and under the picked one only what
    it needs), which plan of the user's own does the thinking, the agents, the coding apps - and what few people ever
    touch, one row each, under More."""
    _runs_section(win, page, facts)
    win._anchor(page, "plans")
    plans: dict = {}

    def own_plan(p, f) -> None:
        plans.update(f)
        _plan_section(win, p, f, runs_on(facts) or _looking_at(win, facts))
    win._part(page, "plans", own_plan, "Your own plan")
    _agents_section(win, page, facts, plans)
    win._part(page, "coding", win._coding_section, "Your coding apps")
    _more_card(win, page, facts)


# --- what Mint runs on ------------------------------------------------------------------------------------------

def runs_on(facts: dict) -> str:
    """What answers now: "mac", "gemini", or "" (no key, and no models here)."""
    from mint.core import gemini_keys
    return "mac" if (facts.get("local") or {}).get("here") else "gemini" if gemini_keys.keys() else ""


def _looking_at(win, facts: dict) -> str:
    """Whose rows are under the two cards: what is in use - or the other one, picked but not ready yet (no key, nothing
    downloaded)."""
    now = runs_on(facts)
    picked = win.__dict__.get("_runs_picked") or ""
    if picked == now:
        picked = win._runs_picked = ""
    going = ((facts.get("local") or {}).get("setup") or {}).get("state")
    return picked or now or ("mac" if going else "gemini")


def _runs_section(win, page, facts: dict) -> None:
    """The question everything else hangs on, as two cards: Gemini or this Mac. One click moves Mint there; the rows
    below are the picked one's own."""
    from mint.core import prefs
    local = facts.get("local") or {}
    now, view = runs_on(facts), _looking_at(win, facts)
    win._anchor(page, "local")
    page.section("What Mint runs on", icon=("cpu.fill", (0.55, 0.42, 0.95)))
    win._drawn["runs_on"] = prefs.get("runs_on")               # moved by a finished download or by voice: drawn again
    win._drawn["local_brain"] = prefs.get("local_brain")
    from mint.ui import settings as sw
    items = [{"title": "Gemini", "icon": "gemini", "chip": ("In use", "ok") if now == "gemini" else None, "on_click": lambda _t: _pick(win, facts, "gemini"),
              "sub": "Google's AI, with a free key. Best for long jobs, research and many languages."},
             {"title": "This Mac", "icon": sw._symbol_icon("laptopcomputer", (0.2, 0.72, 0.6)), "chip": _mac_chip(now, local),
              "on_click": (lambda _t: _pick(win, facts, "mac")) if local.get("supported") else None,
              "sub": _mac_words(local)}]
    tiles = win._tiles(page, items, cols=2 if page.width >= 520 else 1, tile_h=84.0)
    for tile, key, rgb in zip(tiles, ("gemini", "mac"), ((0.26, 0.52, 0.96), (0.2, 0.72, 0.6))):
        if key == view:                                        # the picked one: its colour, all round
            sw._tint(tile, rgb, 0.08, 0.9)
            tile.layer().setBorderWidth_(2.0)
        tile.setAccessibilityRole_(AppKit.NSAccessibilityRadioButtonRole)
        tile.setAccessibilityValue_(key == now)
    if view == "mac" and local.get("supported"):
        from mint.ui import settings_local
        settings_local.rows(win, page, local)
        page.end("Only what you look up on the web or give to an agent goes out" + _besides() if now == "mac" else "")
        return
    _gemini_rows(win, page, facts)
    page.end("Keys stay on this Mac, in a file only you can read.")


def _mac_chip(now: str, local: dict):
    setup = local.get("setup") or {}
    if setup.get("state") in ("downloading", "verifying"):
        return f"{int(100 * setup['done'] / max(1, setup['total']))}%", "info"
    if now != "mac":
        return None
    return ("Not ready", "warn") if setup.get("missing") else ("In use", "ok")


def _mac_words(local: dict) -> str:
    if local and not local.get("supported"):
        return "Needs a Mac with Apple silicon (M1 or later)."
    from mint.ui.settings_local import gb
    setup = local.get("setup") or {}
    return ("Free and private, no key. Best for quick requests: open, answer, remind."
            + (f" One download, {gb(setup['total'])}." if setup.get("missing") else ""))


def _pick(win, facts: dict, where: str) -> None:
    """A click on one of the two cards. What is ready is used from now on; what still needs a key or a download shows
    that first, and Mint stays where it is."""
    from mint.core import gemini_keys, prefs
    from mint.ui import settings_local
    local = facts.get("local") or {}
    ready = bool(gemini_keys.keys()) if where == "gemini" else bool(local.get("ready"))
    win._runs_picked = where
    if where == "gemini":
        settings_local.stay()
    elif (local.get("setup") or {}).get("state") in ("downloading", "verifying"):
        settings_local.coming(win)
    if ready and runs_on(facts) != where:
        # "" = Gemini while there is a key: it stays right when the key is taken away later.
        prefs.set("runs_on", "mac" if where == "mac" else "")
        if local:
            facts["local"] = dict(local, here=where == "mac")        # shown at once; the fresh read says the same
        print(f"  [settings: Mint runs on {'this Mac' if where == 'mac' else 'Gemini'}]", flush=True)
    AppHelper.callAfter(lambda: win.refresh(keep_scroll=True))


def _first_key(win) -> None:
    """The first Gemini key, asked for under the Gemini card: with it, Mint runs on Gemini."""
    from mint.core import gemini_keys, prefs
    _ask_key(win, "GEMINI_API_KEY", "Gemini Key 1", required=True)
    if gemini_keys.keys():
        prefs.set("runs_on", "")
        win.refresh(keep_scroll=True)


def _gemini_rows(win, page, facts: dict) -> None:
    from mint.core import gemini_keys, prefs
    if gemini_keys.keys():
        _keys_row(win, page, facts)
        return
    win._anchor(page, "keys")
    for_what = ("Mint's voice runs on it" if prefs.voice() else "The chat runs on it") if prefs.assistant() else \
        "Meeting notes are written with it"
    win._row_buttons(page, "Add your Gemini key", [("Get one free", 110, lambda: _open("https://aistudio.google.com/apikey")),
                                                   ("Add key", 90, lambda: _first_key(win), True)],
                     hint=f"{for_what}. Make one at Google, then paste it here.")


def _besides() -> str:
    """What else leaves this Mac, because the user connected it: a plan picked for thinking (also while it rests at its
    limit, or does only the long jobs), a screen model of their own."""
    from mint.agents import agy_plan, claude_plan, codex_plan
    own = screen_model.chosen()
    plan = any(p.enabled() for p in (claude_plan, codex_plan, agy_plan))
    theirs = (["what your plan works on"] if plan else []) + \
        (["the pictures your own screen model gets"] if own and not screen_model.is_local(own) else [])
    return f", and {' and '.join(theirs)}." if theirs else "."


# --- API keys: one row here, every key in the Keys sheet --------------------------------------------------------

def _keys_words(facts: dict) -> str:
    """What is set, in a line: "2 Gemini keys. Also OpenAI, TypeSafe." - and which Gemini key rests, and why."""
    from mint.core import gemini_keys
    have = [env for env, _ in gemini_keys.keys()]
    also = ["TypeSafe"] if os.environ.get("TYPESAFE_API_KEY", "").strip() else []
    also += [catalog.PROVIDERS[p]["label"] for p in KEYED if (facts.get("keys") or {}).get(p)]
    also += ["Ollama"] if str((facts.get("settings") or {}).get("ollama_base") or "").strip() else []
    also += [str(spec.get("label") or cid) for cid, spec in (facts.get("custom") or {}).items()]
    first = f"{len(have)} Gemini keys" if len(have) > 1 else "Your Gemini key" if have else ""
    words = f"{first} and {', '.join(also)}." if first and also else f"{first or ', '.join(also)}." if first or also else \
        "None yet. OpenAI, Anthropic, TypeSafe and others, for your agents."
    status = facts.get("gemini_status") or {}
    return words + "".join(f"\nGemini {gemini_keys.label(env).lower()} is resting: {status[env][:90]}" for env in have if status.get(env))


def _keys_row(win, page, facts: dict, first: bool = True) -> None:
    if first:                                                  # (else "Add your Gemini key" is above: links go there)
        win._anchor(page, "keys")
    win._anchor(page, "model_keys")
    win._row_buttons(page, "API keys", [("Add or remove keys", 160, lambda: open_keys_sheet(win))], hint=_keys_words(facts))


def open_keys_sheet(win, present: bool = True):
    """Every key: Gemini's (with how several share the work), the other providers' (Add key / Change / Remove /
    Test), Ollama's address and your own endpoints."""
    from mint.ui import settings_sheets

    def build(sheet, page) -> None:
        got = sheet._facts("models")
        if got is not None and not got[0]:
            sheet._problem_card(page, "models", got[1])         # said once, with Try again - never polled
            return
        if got is None:
            sheet._skeleton(page, "models", "API keys")
            if sheet.presented:
                AppHelper.callLater(0.4, lambda: sheet.panel is not None and sheet.refresh(keep_scroll=True))
            return
        facts = got[1]
        _gemini_section(sheet, page, facts)
        _providers_section(sheet, page, facts)
    return settings_sheets.open_sheet(win, "API keys", build, width=780, present=present)   # room for 4 controls


# --- More: what few people ever touch, one row each -------------------------------------------------------------

def _fresh(owner, key: str, facts: dict) -> dict:
    """The page's facts as they are now: a sheet that stays open is built again after each change. (Rows built right on the
    page have the facts it was just built from: asking again would start another read.)"""
    if getattr(owner, "parent", None) is None:
        return facts
    got = owner._facts(key)
    return got[1] if got and got[0] else facts


def _more_card(win, page, facts: dict) -> None:
    from mint.core import gemini_keys, prefs
    page.section("More", icon=("ellipsis.circle.fill", (0.45, 0.5, 0.62)))
    view, local = _looking_at(win, facts), facts.get("local") or {}
    if view == "mac" or not gemini_keys.keys():
        _keys_row(win, page, facts, first=view == "mac")       # (else it is under the Gemini card)
    if view != "mac" and local.get("supported"):
        from mint.ui import settings_local
        settings_local.kept_row(win, page, local)
    brain = prefs.get("brain")
    if brain in PLAN_NAMES:
        win._row_popup(page, "claude_for", f"What your {PLAN_NAMES[brain]} does",
                       [("everything", "Everything it can (recommended)"), ("long", "Long jobs only")], w=260,
                       hint=("Audio, video" if brain == "claude" else "Audio, pictures") + " and quick steps are never its job.")
    win._anchor(page, "backups")
    chain = [str(m) for m in (facts.get("settings") or {}).get("fallbacks", [])]
    win._more(page, "When a model can't answer", lambda p: _backup_rows(p.owner, p, _fresh(p.owner, "models", facts)), button="Choose",
              hint=f"Then Mint tries {len(chain)} other{'' if len(chain) == 1 else 's'}." if chain else "Which one Mint tries next.")
    own = screen_model.chosen()
    win._more(page, "Who looks at your screen", lambda p: _screen_rows(p.owner, p), button="Choose",
              hint=f"{screen_model.name(own)}, when Mint uses apps by itself." if own else
              "The one that thinks, when Mint uses apps by itself.")
    page.end()


def _backup_rows(win, page, facts: dict) -> None:
    """What Mint tries when a model can't answer, and how several Gemini keys share the work (the voice on key 1)."""
    from mint.core import gemini_keys
    data = facts.get("settings") or {}
    chain = [str(m) for m in data.get("fallbacks", [])]
    last = bool(data.get("gemini_last_resort", True))
    shown = " → ".join(chain + (["Gemini"] if last else [])) if (chain or last) else "Nothing - the request fails."
    win._row_buttons(page, "Backups", [("Choose", 100, lambda: _choose_backups(win))],
                     hint=f"Rate-limited, out of credit or down: tried in this order.\n{shown}")
    card, top, x, h = page.row("Gemini as the last resort", "After everything else, on your Gemini keys.",
                               control_w=38)

    def switch(on: bool) -> None:
        catalog.save_settings({"gemini_last_resort": on})
        data["gemini_last_resort"] = on
        win.refresh(keep_scroll=True)
    win._switch(card, x, top + (h - 22) / 2, last, switch)
    if len(gemini_keys.keys()) > 1:
        win._row_popup(page, "gemini_key_mode", "Several Gemini keys",
                       [("split", "Voice on key 1, the rest on the others"),
                        ("primary", "Key 1 first, the others as backup")],
                       hint="Either way each key covers for the others when it is rate-limited.", w=260)


# --- subscriptions: each plan signed in once -----------------------------------------------------------------

PLANS = [("claude", "Claude plan", "anthropic", "Claude Code"), ("chatgpt", "ChatGPT plan", "openai", "Codex"),
         ("google", "Google AI Pro plan", "gemini", "Antigravity")]
PLAN_NAMES = {kind: title for kind, title, *_ in PLANS}
PLAN_ICONS = {kind: icon for kind, _, icon, _ in PLANS}
PLAN_APPS = {kind: app for kind, _, _, app in PLANS}
GET_URLS = {"claude": "https://claude.com/download", "chatgpt": "https://openai.com/chatgpt/download/",
            "google": "https://antigravity.google/"}
MODEL_PREFS = {"claude": "claude_brain_model", "chatgpt": "chatgpt_model", "google": "google_model"}
ENGINE_PLAN = {"claude": "claude", "codex": "chatgpt"}       # Cody's engine -> the plan it runs on
_signing: dict = {}          # plan -> the sign-in process Settings is waiting for (Claude)


def plan_state(kind: str, info: dict) -> dict:
    """One plan in plain words: {"available", "installed", "connected", "pending", "words", "account", "trouble"}.
    `info`: plan_facts()[kind]."""
    info = info or {}
    out = {"available": True, "installed": bool(info.get("installed")), "connected": False, "pending": False,
           "words": "", "account": "", "trouble": ""}
    app = PLAN_APPS[kind]
    out["checking"] = bool(info.get("checking"))
    if kind == "google" and not info.get("available", True):
        out.update(available=False, installed=False, words="Not in this version of Mint yet")
        return out
    if not out["installed"]:
        out["words"] = f"Not installed - it needs {app} on this Mac"
        return out
    if out["checking"]:                      # the plan's own command is still being asked: the page says so, and fills in
        out["words"] = "Checking…"
        return out
    if kind == "claude":
        st = info.get("status") or {}
        proc = _signing.get("claude")
        out["pending"] = proc is not None and proc.poll() is None
        out["account"] = claude_account_words(st)
        if st.get("loggedIn") and not info.get("paused"):
            out["connected"] = True
            if st.get("authMethod") not in (None, "", "claude.ai"):
                out["trouble"] = "Signed in with an API account (it bills API usage) - reconnect with your plan"
        elif info.get("paused"):
            out["trouble"] = "Claude refused Mint's sign-in (it may have expired) - connect again"
        elif st.get("problem") == "unknown":
            out["trouble"] = "Claude Code didn't answer when Mint checked"
    elif kind == "chatgpt":
        st = info.get("status") or {}
        out["pending"] = bool(info.get("login_pending"))
        out["account"] = chatgpt_plan_words(st)
        if st.get("loggedIn") and not info.get("paused"):
            out["connected"] = True
            if st.get("authMethod") not in (None, "", "chatgpt"):
                out["trouble"] = "Signed in with an API key (it bills API usage) - reconnect with your ChatGPT account"
            elif info.get("blocked"):
                out["trouble"] = "Your ChatGPT plan doesn't include Codex"
        elif info.get("paused"):
            out["trouble"] = "ChatGPT refused Mint's sign-in (it may have expired) - connect again"
        elif st.get("problem") == "unknown":
            out["trouble"] = "Codex didn't answer when Mint checked"
    else:
        st = info.get("status") or {}
        out["pending"] = bool(info.get("pending"))
        out["account"] = " · ".join(x for x in (str(st.get("plan") or ""),) if x)
        out["connected"] = bool(st.get("signed_in"))
        if not out["connected"] and st.get("words") and str(st.get("words")).lower() not in ("not signed in",
                                                                                                 "signed out"):
            out["trouble"] = str(st.get("words"))
    note = str(info.get("login_note") or "")
    generic = kind == "google" and (info.get("status") or {}).get("problem") == "unknown"     # "couldn't check"
    if note and (not out["trouble"] or generic) and not out["connected"] and not out["pending"] \
            and kind in ("chatgpt", "google"):
        out["trouble"] = note                # why the last sign-in didn't work (failed, timed out)
    if out["pending"]:
        out["words"] = "Waiting for you to sign in in the browser…"
    elif out["connected"]:
        out["words"] = "Connected" + (f" · {out['account']}" if out["account"] else "")
    else:
        out["words"] = "Not connected"
    return out


def _used_for(kind: str, facts: dict) -> list[str]:
    from mint.core import prefs
    used = []
    if prefs.get("brain") == kind:
        used.append("Mint's long jobs")
    cody = facts.get("cody") or {}
    coder = facts.get("coder") or {}
    if cody and ENGINE_PLAN.get(cody.get("engine")) == kind and not coder.get("off"):
        used.append("Cody's engine")
    return used


def _plan_section(win, page, facts: dict, where: str = "gemini") -> None:
    """A plan the user already pays for can do the thinking: which one does (or Gemini, or this Mac), then one row per
    plan with one button - Connect, or Details once it is connected (its model, limits, Test, Disconnect). `where`: what
    Mint runs on, "mac" or "gemini"."""
    from mint.core import prefs
    from mint.ui import settings as sw
    base = "This Mac" if where == "mac" else "Gemini"
    brain = prefs.get("brain")
    states = {kind: plan_state(kind, facts.get(kind) or {}) for kind, *_ in PLANS}
    options = [("gemini", base, ("laptopcomputer", (0.2, 0.72, 0.6)) if base == "This Mac" else ("sparkles", (0.4, 0.45, 0.98)),
                "What Mint runs on")]
    options += [(kind, title, None, "Connected" if states[kind]["connected"] else "Not connected") for kind, title, *_ in PLANS]
    win._anchor(page, "brain")
    page.section("Your own plan", icon=("person.badge.key.fill", sw.PLANS_TINT))
    sw._tint(page.card, sw.PLANS_TINT, 0.05, 0.25)          # Mint's own sign-ins: purple; your coding apps: orange
    if brain in PLAN_NAMES and not states[brain]["connected"]:
        hint = f"Your {PLAN_NAMES[brain]} isn't connected, so {base} does them for now."
    elif brain in PLAN_NAMES:
        hint = ("Mail, research, notes and other long jobs." if prefs.get("claude_for") == "long" else
                "Mail, research, notes, and short thinking in the background.") + \
            f" {base} does the rest, and steps in when the plan can't."
    else:
        hint = "Pay for one of these already? It can do them: mail, research, notes."
    win._row_popup(page, "brain", "Long jobs are done by", options, w=200, on_change=lambda: _brain_changed(win), hint=hint)
    for kind, title, icon, app in PLANS:
        state = states[kind]
        used = _used_for(kind, facts)
        hint = state["trouble"] or state["words"]
        if state["trouble"] and state["connected"]:
            hint = f"{state['words']}\n{state['trouble']}"
        if used and state["connected"]:
            hint += f"\nUsed for: {', '.join(used)}"
        details = ("Details", 90, lambda k=kind: open_plan_sheet(win, k))
        if not state["available"]:
            page.row(title, hint, icon=icon)
            continue
        if state.get("checking") or state["connected"]:
            buttons = [details]
        elif not state["installed"]:
            buttons = [("Get it", 90, lambda k=kind: _open(GET_URLS[k]))]
        elif state["pending"]:
            buttons = [("Cancel", 90, lambda k=kind: plan_cancel(win, k)), (*details, True)]
        else:
            buttons = [("Connect", 90, lambda k=kind: plan_connect(win, k), brain == kind)]
        win._row_buttons(page, title, buttons, hint=hint, icon=icon)
    page.end("Mint signs in to a plan on its own, and never sees your password.")


_reloads = [0, 0]            # [reads of the plans started, the newest one whose answer was shown]
_reloads_lock = threading.Lock()


def _reload_plans(win, then=None) -> None:
    """Read the plans again off the main thread, then show it (the page and an open sheet). Reads can finish out of
    order: an answer older than one already shown is dropped."""
    with _reloads_lock:
        _reloads[0] += 1
        mine = _reloads[0]

    def run() -> None:
        try:
            fresh = plan_facts()
        except Exception:
            fresh = None

        def show() -> None:
            if fresh is not None and mine > _reloads[1]:       # never over a newer answer already shown
                _reloads[1] = mine
                win._put_facts("plans", fresh)
            if then is not None:
                then()
            win.refresh(keep_scroll=True)
        AppHelper.callAfter(show)
    _in_background(run)


def plan_connect(win, kind: str) -> None:
    """Connect: the plan's own sign-in in the browser (each CLI's flow, in Mint's own folder). Google's sign-in ends
    with a code to paste: its sheet opens with the paste box."""
    if kind == "claude":
        _claude_sign_in(win)
    elif kind == "chatgpt":
        _chatgpt_sign_in(win)
    else:
        agy = _agy()
        if agy is None:
            return

        def run() -> None:
            try:
                url = agy.sign_in()
            except Exception as error:
                url, why = "", str(error)[:200]
            else:
                why = ""
            pending = False
            try:
                pending = bool(agy.login_pending())
            except Exception:
                pass
            if not url and pending and not why:  # a sign-in is already starting (its link isn't printed yet)
                _reload_plans(win)
                return
            if not url:                          # nothing opened: say why (its login note), no sheet
                if not why:
                    try:
                        why = str(agy.login_note() or "") if hasattr(agy, "login_note") else ""
                    except Exception:
                        why = ""
                text = why or "Antigravity didn't open a sign-in page. Try again in a minute."
                AppHelper.callAfter(lambda: _confirm("Google didn't start the sign-in.", text, only_ok=True))
                _reload_plans(win)
                return
            _reload_plans(win, then=lambda: _show_plan_sheet(win, "google"))      # the sheet with the code box
            _wait_google(win, agy)
        _reload_plans(win)                       # "Waiting for you…" at once
        _in_background(run)
        return
    AppHelper.callLater(0.4, lambda: _reload_plans(win))


_google_waiter: list = [None]         # the thread waiting for Google's sign-in to end (one at a time)
_waiter_lock = threading.Lock()       # its own lock: a slow login_pending() never holds up _reload_plans


def _wait_google(win, agy) -> None:
    """Wait (on this thread) for Google's sign-in to end, then show how it ended - unless another thread already
    waits, which then also waits for any newer login (a Connect after a Cancel) before it stops."""
    me = threading.current_thread()
    with _waiter_lock:
        other = _google_waiter[0]
        if other is not None and other is not me and other.is_alive():
            return                           # it re-checks for a newer login (this one) before it stops
        _google_waiter[0] = me
    try:
        while True:
            try:
                if hasattr(agy, "wait_login"):
                    agy.wait_login()         # however it ends: code pasted, finished in the browser, timed out
            except Exception:
                log_debug("agy wait_login failed")
                import time
                time.sleep(1.0)              # never a tight loop on a failing wait
            _reload_plans(win)
            with _waiter_lock:              # (callers start their login before coming here: no gap)
                try:                         # a newer login (Connect after Cancel) started while this one ended
                    newer = hasattr(agy, "wait_login") and bool(agy.login_pending())
                except Exception:
                    newer = False
                if not newer:
                    _google_waiter[0] = None
                    return
    finally:
        with _waiter_lock:
            if _google_waiter[0] is me:
                _google_waiter[0] = None


def _show_plan_sheet(win, kind: str) -> None:
    from mint.ui import settings_sheets
    sheet = settings_sheets.current()
    if sheet is not None and getattr(sheet, "plan", None) == kind:
        return                                  # already open: the reload refreshes it
    open_plan_sheet(win, kind)


def plan_cancel(win, kind: str) -> None:
    if kind == "claude":
        proc = _signing.pop("claude", None)
        if proc is not None and proc.poll() is None:
            proc.terminate()
    elif kind == "chatgpt":
        from mint.agents import codex_plan
        _in_background(codex_plan.cancel_login)
    else:
        agy = _agy()
        if agy is not None:
            _in_background(agy.cancel_login)
    AppHelper.callLater(0.3, lambda: _reload_plans(win))


def plan_disconnect(win, kind: str) -> None:
    """Disconnect: after a plain yes, the plan's own sign-out (off the main thread)."""
    name = PLAN_NAMES[kind]
    if not _confirm(f"Disconnect your {name}?", "Mint stops using it - the thinking goes back to Gemini, and Cody "
                    "can't use it - until you connect it again."):
        return
    if kind == "claude":
        _claude_sign_out(win, confirm=False)
    elif kind == "chatgpt":
        _chatgpt_sign_out(win, confirm=False)
    else:
        agy = _agy()
        if agy is None:
            return

        def run() -> None:
            ok = False
            try:
                ok = bool(agy.sign_out())
            except Exception:
                log_debug("agy sign out failed")
            if not ok:
                AppHelper.callAfter(lambda: _confirm("Google didn't sign out.", "Try Disconnect again in a minute.",
                                                     only_ok=True))
        _in_background(run)
    AppHelper.callLater(0.5, lambda: _reload_plans(win))


def log_debug(words: str) -> None:
    import logging
    logging.getLogger("mint.settings").debug(words, exc_info=True)


_CODE = re.compile(r"^[0-9]/[0-9A-Za-z_\-]{8,}$|^[0-9A-Za-z_\-]{20,}$")


def clipboard_code(text: str) -> str:
    """What the Google paste box starts with: the clipboard when it holds a sign-in code ("4/0Ab…") or Antigravity's
    oauth-callback address - anything else, nothing. Never sent by itself."""
    text = (text or "").strip()
    if not text or len(text) > 2000 or "\n" in text:
        return ""
    agy = _agy()
    if agy is not None and hasattr(agy, "looks_like_code"):
        try:
            return text if agy.looks_like_code(text) else ""
        except Exception:
            pass
    if re.match(r"^https://(?:[\w-]+\.)*antigravity\.google/oauth-callback\b", text):
        return text
    return text if _CODE.match(text) else ""


def _clipboard_text() -> str:
    try:
        board = AppKit.NSPasteboard.generalPasteboard()
        return str(board.stringForType_(AppKit.NSPasteboardTypeString) or "")
    except Exception:
        return ""


def _model_options(kind: str) -> list[tuple[str, str]]:
    if kind == "claude":
        return [("claude-haiku-5-5", "Haiku 5.5 - fast (recommended)"),
                ("claude-sonnet-5-5", "Sonnet 5.5 - smarter, slower"),
                ("claude-opus-5-5", "Opus 5.5 - best; uses your limits fastest")]
    if kind == "chatgpt":
        from mint.agents import codex_plan
        names = codex_plan.MODELS
        return [("gpt-6-luna", f"{names.get('gpt-6-luna', 'GPT-6 Luna')} - fast (recommended)"),
                ("gpt-6.1-sol", f"{names.get('gpt-6.1-sol', 'GPT-6.1 Sol')} - smarter, slower"),
                ("gpt-6-astra", f"{names.get('gpt-6-astra', 'GPT-6 Astra')} - best; uses limits fastest")]
    agy = _agy()
    models = dict(getattr(agy, "MODELS", None) or {}) if agy is not None else {}
    if not models:
        models = {"gemini-4-hydrogen-low": "Hydrogen low", "gemini-4-hydrogen-medium": "Hydrogen medium",
                  "gemini-4-hydrogen-high": "Hydrogen high"}
    default = getattr(agy, "DEFAULT_MODEL", "gemini-4-hydrogen-low") if agy is not None else "gemini-4-hydrogen-low"
    return [(slug, f"{title}" + (" (recommended)" if slug == default else "")) for slug, title in models.items()]


def open_plan_sheet(win, kind: str, present: bool = True):
    """A plan's sheet: who it is signed in as, Connect and Disconnect (the one that doesn't apply greyed out), the
    sign-in under way (Google: the box for its code), the model, Test, the usage limits, and what uses it."""
    from mint.ui import settings_sheets

    def build(sheet, page) -> None:
        got = sheet._facts("plans")
        if got is not None and not got[0]:
            sheet._problem_card(page, "plans", got[1])          # said once, with Try again - never polled
            return
        if got is None:
            sheet._skeleton(page, "plans", PLAN_NAMES[kind])
            if sheet.presented:
                AppHelper.callLater(0.4, lambda: sheet.panel is not None and sheet.refresh(keep_scroll=True))
            return
        facts = got[1]
        info = facts.get(kind) or {}
        state = plan_state(kind, info)
        page.section()
        hint = state["words"] + (f"\n{state['trouble']}" if state["trouble"] else "")
        connect_on = state["installed"] and not state["connected"] and not state["pending"]
        made = sheet._row_buttons(page, PLAN_NAMES[kind],
                                  [("Connect", 100, lambda: plan_connect(sheet.parent, kind), connect_on),
                                   ("Disconnect", 100, lambda: plan_disconnect(sheet.parent, kind))],
                                  hint=hint, icon=PLAN_ICONS[kind])
        made[0].setEnabled_(bool(connect_on))
        made[1].setEnabled_(bool(state["connected"]))
        if not state["installed"] and state["available"]:
            sheet._row_buttons(page, f"{PLAN_APPS[kind]} isn't on this Mac", [("Get it", 90,
                                                                               lambda: _open(GET_URLS[kind]))],
                               hint=f"Mint signs in to your {PLAN_NAMES[kind]} through {PLAN_APPS[kind]}.")
        if state["pending"]:
            sheet._row_buttons(page, "Waiting for you in the browser…", [("Cancel", 90,
                                                                           lambda: plan_cancel(sheet.parent, kind))],
                               hint="Choose the account Mint should use, and allow it.")
            if kind == "google":
                _code_row(sheet, page)
        beta = " Beta: new in this version - if it can't answer, Gemini does." if kind == "google" else ""
        page.end(f"Mint's own sign-in through {PLAN_APPS[kind]}: the app and your terminal keep their own accounts.{beta}")

        page.section("Model")
        sheet._row_popup(page, MODEL_PREFS[kind], "Thinks with", _model_options(kind), w=260,
                         on_change=(lambda: _in_background(_close_claude)) if kind == "claude" else None)
        if state["connected"]:
            test = {"claude": _claude_test_row, "chatgpt": _chatgpt_test_row, "google": _google_test_row}[kind]
            where = {}
            problem = str(info.get("problem") or "")
            if problem.startswith(("Think with Claude is off", "The ChatGPT plan isn't the chosen")):
                problem = ""                   # not being the brain is no problem here
            sheet._row_buttons(page, "Ready now?", [("Test", 80, lambda: test(where.get("label")))],
                               hint=problem or "Asks it one tiny question.")
            where["label"] = page.hint
        page.end()

        limits = info.get("limits") if kind in ("chatgpt", "google") else None
        if state["connected"] and kind in ("chatgpt", "google"):
            page.section("Usage limits")
            if limits:
                sheet._limit_meters(page, kind, limits, state["account"] or "Usage limits")
            else:
                page.text("Its 5-hour and weekly limits show here once the plan reports them.", size=12, alpha=0.6)
            page.end()
            if kind == "chatgpt":
                sheet.extra_buttons.append(("Refresh limits", lambda: _limits_in_background(sheet.parent)))
        used = _used_for(kind, facts)
        page.section("Used for")
        cody_can = kind in ENGINE_PLAN.values()
        page.text(("Used as " + " and ".join(used) + ".") if used else
                  ("Nothing yet. Pick it for long jobs" + (", or as Cody's engine," if cody_can else "")
                   + " on the AI models & agents page."), size=12, alpha=0.7)
        page.end()

    sheet = settings_sheets.open_sheet(win, PLAN_NAMES[kind], build, present=present)
    sheet.plan = kind
    return sheet


def _code_row(sheet, page) -> None:
    """Google: the box for the code its sign-in page shows - the clipboard's code (or callback address) already in
    it, but only Submit sends it."""
    page.row("Paste the code Google shows", "After you allow Mint in the browser, Google shows a code. Paste it "
             "here, then press Submit.")
    card, top, x, h = page.row("", height=48)
    field = AppKit.NSTextField.alloc().initWithFrame_(AppKit.NSMakeRect(16, top + 12, page.width - 32 - 100, 24))
    field.setPlaceholderString_("Paste the code here")
    typed = sheet.__dict__.get("_code_typed")
    field.setStringValue_(typed if typed is not None else clipboard_code(_clipboard_text()))
    field.setBezelStyle_(AppKit.NSTextFieldRoundedBezel)
    field.setDelegate_(sheet.target)                # what is typed survives the sheet being built again
    sheet._handlers[objc.pyobjc_id(field)] = lambda c: sheet.__dict__.__setitem__("_code_typed", str(c.stringValue()))
    field.setUsesSingleLineMode_(True)
    field.setAccessibilityLabel_("The code Google shows")
    card.addSubview_(field)

    def submit() -> None:
        code = str(field.stringValue()).strip()
        agy = _agy()
        if not code or agy is None:
            return

        def run() -> None:
            try:
                ok = bool(agy.submit_code(code))
            except Exception as error:
                why = str(error)[:200]
                AppHelper.callAfter(lambda: _confirm("Google didn't take that code.", why, only_ok=True))
                return
            if not ok:
                AppHelper.callAfter(lambda: _confirm("Google didn't take that code.",
                                                     "Copy the whole code from the browser and try again.",
                                                     only_ok=True))
                AppHelper.callAfter(lambda: _reload_plans(sheet.parent))
                return
            _wait_google(sheet.parent, agy)      # the CLI finishes with the code: reload when it has
        _in_background(run)
    sheet._button(card, "Submit", page.width - 16 - 88, top + 10, 88, submit, primary=True)


def _google_test_row(label) -> None:
    if label is not None:
        label.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
        label.setTextColor_(AppKit.NSColor.controlAccentColor())
        label.setStringValue_("Testing…")

    def run() -> None:
        words = google_test()
        if label is not None:
            AppHelper.callAfter(label.setStringValue_, words)
            AppHelper.callAfter(label.setToolTip_, words)
    _in_background(run)


def google_test() -> str:
    """One tiny question to Mint's Google AI Pro plan. Blocking: off the main thread."""
    import time

    from mint.core import llm
    agy = _agy()
    if agy is None or not hasattr(agy, "think"):
        return "The Google AI Pro plan isn't in this version of Mint yet."
    started = time.monotonic()
    try:
        text = agy.think("Reply with the single word: ok", llm.THINK_SYSTEM)
    except Exception as error:
        return " ".join(str(error).split())[:200] or "Google didn't answer."
    if not str(text).strip():
        return "Google answered with nothing."
    return f"Works - answered in {time.monotonic() - started:.1f} s"


# --- who looks at the screen ------------------------------------------------------------------------------------

_screen_tests: dict[str, str] = {}      # model -> what the last test said ("" = it works)


def _screen_rows(win, page) -> None:
    """Who looks at the screen when Mint uses apps: the same as thinking, or one model of the user's own (only those
    that can see), with a Test and - off unless they turn it on - whether the usual ones may step in when it fails."""
    ref = screen_model.chosen()
    listed = screen_model.options()
    if ref and ref not in dict(listed):
        listed = [(ref, screen_model.name(ref))] + listed
    win._row_popup(page, screen_model.PREF, "Who looks at your screen", [("", "The one that thinks")] + listed, w=240,
                   on_change=lambda: _screen_changed(win),
                   hint="When Mint uses apps by itself: the one that thinks, or a model of your own that can see "
                        "pictures (add one under API keys, or with Ollama on this Mac).")
    if not ref:
        return
    local = screen_model.is_local(ref)
    words = _screen_tests.get(ref)
    if words is None:
        words = ("Only this model sees your screen for this; the pictures stay on this Mac." if local
                 else "Your screen pictures for this go to this model.")
    win._row_buttons(page, "Your screen model", [("Test", 70, lambda: _test_screen(win, ref))],
                     hint=words or "It works: it read a test picture.")
    card, top, x, h = page.row("If it fails, let the usual models look",
                               "On: your screen pictures then go to an online model." if local
                               else "Off: screen work stops and says what went wrong.", control_w=38)
    win._switch(card, x, top + (h - 22) / 2, screen_model.may_fall_back(), screen_model.allow_fallback)


def _screen_changed(win) -> None:
    """Another screen model: the old yes to the usual models goes, and the new one is tried on a test picture."""
    ref = screen_model.chosen()
    screen_model.choose(ref)
    if ref:
        _test_screen(win, ref)
    else:
        AppHelper.callAfter(lambda: win.refresh(keep_scroll=True))


def _test_screen(win, ref: str) -> None:
    _screen_tests[ref] = "Testing with a made-up picture…"
    AppHelper.callAfter(lambda: win.refresh(keep_scroll=True))

    def run():
        _screen_tests[ref] = screen_model.check(ref)
        AppHelper.callAfter(lambda: win.refresh(keep_scroll=True))
    threading.Thread(target=run, daemon=True, name="screen-model-test").start()


def _brain_changed(win) -> None:
    """The brain pop-up moved: one brain only, so the switch the older Claude row had follows it, the other brain's
    warm sessions close, and the page is rebuilt for the new one."""
    from mint.agents import claude_plan, codex_plan
    from mint.core import prefs
    brain = prefs.get("brain")
    prefs.set("claude_brain", brain == "claude")
    if brain != "claude":
        _in_background(claude_plan.close_idle)
    if brain == "chatgpt":
        _in_background(lambda: (codex_plan.status(fresh=True), codex_plan.limits(fresh=True)))
    AppHelper.callAfter(lambda: win.refresh(keep_scroll=True))


def _close_claude() -> None:
    from mint.agents import claude_plan
    claude_plan.close_idle()


# --- Gemini ----------------------------------------------------------------------------------------

def _gemini_section(win, page, facts: dict) -> None:
    """Key 1 (required) and every other key that is set, each with Change and Remove; then Add another key, up to
    five. Google's limits are per key, so each key adds its own (gemini_keys.py)."""
    from mint.core import gemini_keys
    page.section("Gemini")
    status = facts["gemini_status"]
    have = [env for env, _ in gemini_keys.keys()] or ["GEMINI_API_KEY"]
    for env in have:
        title = gemini_keys.label(env)
        hint = ("Required - Mint's voice runs on it. Free at aistudio.google.com/apikey." if env == "GEMINI_API_KEY"
                else "Another free key: its own limits, used for everything else and whenever another key is busy.")
        resting = status.get(env, "")
        win._key_row(page, title, hint + (f"\nResting now: {resting[:90]}" if resting else ""),
                     os.environ.get(env, ""),
                     lambda e=env, t=f"Gemini {title}": _ask_key(win, e, t, required=e == "GEMINI_API_KEY"),
                     icon="gemini", on_remove=lambda e=env, t=f"Gemini {title}": win._remove_key(e, t))
    nxt = gemini_keys.next_free()
    if nxt and os.environ.get("GEMINI_API_KEY", "").strip():
        win._row_buttons(page, "Add another key",
                         [("Add key", 110, lambda e=nxt: _ask_key(win, e, f"Gemini {gemini_keys.label(e)}"), True)],
                         hint=f"Up to {gemini_keys.MAX_KEYS} keys. Google's limits are per key, so each one adds its own "
                              "- fewer pauses on long jobs. Make more free at aistudio.google.com/apikey.",
                         icon="gemini")
    if facts["gemini_keys"] > 1:
        win._row_popup(page, "gemini_key_mode", "Using several keys",
                       [("split", "Voice on key 1, the rest on the others"), ("primary", "Key 1 first, the others as backup")],
                       hint="Either way each key covers for the others when it is rate-limited or refused.", w=280)
    page.end("Keys stay on this Mac, in a file only you can read.")


# --- Think with Claude (the user's Claude plan) ---------------------------------------------------------

_PLANS = {"team": "Team plan", "max": "Max plan", "pro": "Pro plan", "ultra": "Ultra plan",
          "enterprise": "Enterprise plan", "free": "Free plan"}


GET_CHATGPT = "https://openai.com/chatgpt/download/"


def chatgpt_plan_words(status: dict) -> str:
    """Which plan Mint's ChatGPT is signed in with: "Plus plan" (the account's email is shown nowhere in Settings).
    "" when signed out; "your plan" when ChatGPT didn't say."""
    from mint.agents import codex_plan
    if not status or not status.get("loggedIn"):
        return ""
    name = codex_plan._words(status.get("plan"))
    return f"{name} plan" if name else "your plan"


def chatgpt_state_words(info: dict, chosen: bool = True) -> tuple[str, str]:
    """(title, hint) of the ChatGPT row in plain words: Not installed / Sign in / Signed in as Plus plan / Problem.
    `info`: the page's facts ("chatgpt")."""
    from mint.agents import codex_plan
    st = info.get("status") or {}
    if not info.get("installed"):
        return ("ChatGPT plan · Not installed", "Install the ChatGPT app or the Codex CLI.")
    if info.get("login_pending"):
        return ("ChatGPT plan · Waiting for you", "Waiting for you to sign in in the browser…")
    if info.get("blocked"):
        return ("ChatGPT plan · Problem", codex_plan.PLAN_WORDS)
    if info.get("paused"):
        return ("ChatGPT plan · Sign in again", "ChatGPT refused Mint's sign-in (it may have expired). Gemini answers "
                                                "meanwhile.")
    if st.get("loggedIn"):
        if st.get("authMethod") not in (None, "", "chatgpt"):
            return ("ChatGPT plan · Problem", "This sign-in bills API usage, not your ChatGPT plan - sign out, then "
                                              "sign in with your ChatGPT account.")
        extra = str(info.get("problem") or "") if chosen else ""
        return (f"ChatGPT plan · Signed in as {chatgpt_plan_words(st)}",
                extra or "Mint's own sign-in. The ChatGPT app and your terminal keep their own accounts.")
    if st.get("problem") == "unknown":
        return ("ChatGPT plan · Problem", "Codex didn't answer when Mint checked its sign-in. Gemini answers meanwhile.")
    return ("ChatGPT plan · Sign in", str(info.get("login_note") or "") or
            "Opens your browser: choose the ChatGPT account Mint should use.")


_limits_busy = threading.Event()


def _limits_in_background(win, auto: bool = False) -> None:
    """codex_plan.limits(fresh=True) off the main thread, then the page is redrawn if the reading changed."""
    from mint.agents import codex_plan
    if _limits_busy.is_set():
        return
    _limits_busy.set()
    before = (codex_plan.limits_cached() or {}).get("at")

    def run():
        try:
            fresh = codex_plan.limits(fresh=not auto)
        finally:
            _limits_busy.clear()
        if not auto or (fresh or {}).get("at") != before:
            AppHelper.callAfter(lambda: win.refresh(keep_scroll=True))
    threading.Thread(target=run, daemon=True, name="chatgpt-limits").start()


def _chatgpt_test_row(label) -> None:
    """Test: "Testing…" where the status hint is, then the result, from a background thread."""
    if label is not None:
        label.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
        label.setTextColor_(AppKit.NSColor.controlAccentColor())
        label.setStringValue_("Testing…")

    def run():
        words = chatgpt_test()
        if label is not None:
            AppHelper.callAfter(label.setStringValue_, words)
            AppHelper.callAfter(label.setToolTip_, words)
    _in_background(run)


def chatgpt_test() -> str:
    """One tiny question to Mint's ChatGPT (what llm.think sends it, without Gemini's fallback, so a ChatGPT problem
    shows instead of being covered up). Blocking: off the main thread. -> "Works - answered in 2.3 s" or the plain
    problem."""
    import time

    from mint.agents import codex_plan
    from mint.core import llm
    started = time.monotonic()
    try:
        problem = codex_plan.problem()
        if problem and not problem.startswith("The ChatGPT plan isn't the chosen"):
            return problem
        text = codex_plan.think("Reply with the single word: ok", llm.THINK_SYSTEM)
    except Exception as error:
        return " ".join(str(error).split())[:200] or "ChatGPT didn't answer."
    if not str(text).strip():
        return "ChatGPT answered with nothing."
    return f"Works - answered in {time.monotonic() - started:.1f} s"


def _chatgpt_sign_in(win) -> None:
    """Sign in: the row says "Waiting for you to sign in in the browser…" (with Cancel) at once; a second click while
    one waits does nothing new (codex_plan.sign_in hands back the waiting login); the reason shows if it fails or
    times out after 10 minutes."""
    from mint.agents import codex_plan

    def run():
        already = codex_plan.login_pending()
        proc = codex_plan.sign_in()
        _reload_plans(win)
        if proc is not None and not already:
            if codex_plan.wait_login(proc):
                codex_plan.limits(fresh=True)
            _reload_plans(win)
    threading.Thread(target=run, daemon=True, name="chatgpt-sign-in").start()


def _chatgpt_cancel(win) -> None:
    from mint.agents import codex_plan
    codex_plan.cancel_login()
    AppHelper.callAfter(lambda: win.refresh(keep_scroll=True))


def _chatgpt_recheck(win) -> None:
    from mint.agents import codex_plan

    def run():
        codex_plan.status(fresh=True)
        AppHelper.callAfter(lambda: win.refresh(keep_scroll=True))
    threading.Thread(target=run, daemon=True, name="chatgpt-recheck").start()


def _chatgpt_sign_out(win, confirm: bool = True) -> None:
    from mint.agents import codex_plan
    if confirm and not _confirm("Sign out of ChatGPT?", "Mint's thinking goes back to Gemini until you sign in again."):
        return

    def run():
        if not codex_plan.sign_out():
            AppHelper.callAfter(lambda: _confirm("ChatGPT didn't sign out.",
                                                 "Mint keeps using this account until it does. Try Sign out again "
                                                 "in a minute, or pick Gemini under Thinking.", only_ok=True))
        _reload_plans(win)
    threading.Thread(target=run, daemon=True, name="chatgpt-sign-out").start()


def _claude_test_row(label) -> None:
    """Test: "Testing…" where the status hint is, then the result, from a background thread."""
    if label is not None:
        label.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
        label.setTextColor_(AppKit.NSColor.controlAccentColor())
        label.setStringValue_("Testing…")

    def run():
        words = claude_test()
        if label is not None:
            AppHelper.callAfter(label.setStringValue_, words)
            AppHelper.callAfter(label.setToolTip_, words)
    _in_background(run)


def _in_background(work) -> None:
    threading.Thread(target=work, daemon=True, name="claude-plan-settings").start()


def _open(url: str) -> None:
    AppKit.NSWorkspace.sharedWorkspace().openURL_(AppKit.NSURL.URLWithString_(url))


def _claude_sign_in(win) -> None:
    from mint.agents import claude_plan

    def run():
        proc = claude_plan.sign_in()
        if proc is not None:
            _signing["claude"] = proc
            AppHelper.callAfter(lambda: win.refresh(keep_scroll=True))      # "Waiting for you…"
            try:
                proc.wait(timeout=600)
            except Exception:
                proc.kill()
                proc.wait()
            if claude_plan.status(fresh=True).get("loggedIn"):
                claude_plan.clear_auth_pause()
                claude_plan.close_idle()     # sessions started on the old login go; new ones use the new one
            claude_plan.warm()
            if _signing.get("claude") is proc:
                _signing.pop("claude", None)
        _reload_plans(win)
    threading.Thread(target=run, daemon=True, name="claude-sign-in").start()


def _claude_recheck(win) -> None:
    from mint.agents import claude_plan

    def run():
        claude_plan.status(fresh=True)
        AppHelper.callAfter(lambda: win.refresh(keep_scroll=True))
    threading.Thread(target=run, daemon=True, name="claude-recheck").start()


def _claude_sign_out(win, confirm: bool = True) -> None:
    from mint.agents import claude_plan
    if confirm and not _confirm("Sign out of Claude?", "Mint's thinking goes back to Gemini until you sign in again."):
        return
    proc = _signing.pop("claude", None)
    if proc is not None and proc.poll() is None:
        proc.terminate()

    def run():
        if not claude_plan.sign_out():
            AppHelper.callAfter(lambda: _confirm("Claude Code didn't disconnect.",
                                                 "Mint keeps using this Claude account until it does. Try Sign "
                                                 "out again in a minute, or pick Gemini under Thinking.",
                                                 only_ok=True))
        _reload_plans(win)
    threading.Thread(target=run, daemon=True, name="claude-sign-out").start()


# --- providers ---------------------------------------------------------------------------------------

def _providers_section(win, page, facts: dict) -> None:
    """The Keys sheet, after Gemini: TypeSafe, every model provider (Add key / Change / Remove / Test), Ollama's
    address on this Mac, and your own OpenAI-compatible endpoints."""
    page.section("Other services")
    win._key_row(page, "TypeSafe (Jev)", "Optional - surer clicking and typing in any app.",
                 os.environ.get("TYPESAFE_API_KEY", ""),
                 lambda: _ask_key(win, "TYPESAFE_API_KEY", "TypeSafe (Jev)"), icon="typesafe",
                 on_remove=lambda: win._remove_key("TYPESAFE_API_KEY", "TypeSafe (Jev)"))
    for provider in KEYED:
        spec = catalog.PROVIDERS[provider]
        where = {}
        win._key_row(page, spec["label"], GIVES.get(provider, spec["hint"]),
                     os.environ.get(spec["env"], "").strip(),
                     lambda p=provider: _ask_key(win, catalog.PROVIDERS[p]["env"], catalog.PROVIDERS[p]["label"]),
                     icon=provider, test=lambda p=provider, w=where: _test(p, w.get("label")),
                     on_remove=lambda p=provider: win._remove_key(catalog.PROVIDERS[p]["env"],
                                                                  catalog.PROVIDERS[p]["label"]))
        where["label"] = page.hint
    page.end("Your agents can think with these too: each agent picks its models in Edit. Each provider bills you "
             "directly; Groq and OpenRouter have free models.")

    page.section("On this Mac and your own")
    _ollama_row(win, page, facts)
    for cid, spec in (facts.get("custom") or {}).items():
        card, top, x, h = page.row(spec["label"], f"OpenAI-compatible · {spec['base']}"
                                   + (" · key set" if spec["has_key"] else " · no key"), control_w=164,
                                   icon="custom")
        status = page.hint
        win._button(card, "Test", x, top + (h - 28) / 2, 64, lambda c=cid, s=status: _test(c, s))
        win._button(card, "Remove", x + 72, top + (h - 28) / 2, 92,
                    lambda c=cid, label=spec["label"]: (_confirm(f"Remove the endpoint {label}?",
                                                                 "Agents that use it move on to their backups.")
                                                        and (catalog.remove_custom(c), win.refresh())))
    win._row_buttons(page, "Another OpenAI-compatible endpoint", [("Add endpoint", 130, lambda: _add_endpoint(win))],
                     hint="LM Studio, vLLM, Together, DeepSeek, a company gateway - anything that speaks "
                          "/v1/chat/completions.", icon="custom")
    page.end()


def _ollama_row(win, page, facts: dict) -> None:
    """Ollama: an address on this Mac, not a key."""
    card, top, x, h = page.row("Ollama (on this Mac)", GIVES["ollama"], control_w=314, icon="ollama")
    status = page.hint
    field = AppKit.NSTextField.alloc().initWithFrame_(AppKit.NSMakeRect(x, top + (h - 24) / 2, 242, 24))
    field.setStringValue_(facts["settings"].get("ollama_base") or "")
    field.setPlaceholderString_(catalog.PROVIDERS["ollama"]["base"])
    field.setBezelStyle_(AppKit.NSTextFieldRoundedBezel)
    field.setDelegate_(win.target)
    save = lambda control: catalog.save_settings({"ollama_base": str(control.stringValue()).strip()})  # noqa: E731
    win._handlers[objc.pyobjc_id(field)] = save
    win._ended_handlers[objc.pyobjc_id(field)] = save
    card.addSubview_(field)
    win._button(card, "Test", x + 250, top + (h - 28) / 2, 64, lambda: (save(field), _test("ollama", status)))


def _test(provider: str, label) -> None:
    """Test: the result goes where the row's hint was, in the accent colour."""
    if label is not None:
        label.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
        label.setTextColor_(AppKit.NSColor.controlAccentColor())
        label.setStringValue_("Testing…")

    def run():
        words = " ".join(str(catalog.test(provider)).split())
        if label is not None:
            AppHelper.callAfter(label.setStringValue_, words)
            AppHelper.callAfter(label.setToolTip_, words)
    threading.Thread(target=run, daemon=True, name="provider-test").start()


def _secure_field(width: float = 320):
    return AppKit.NSSecureTextField.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, width, 24))


def _ask_key(win, env: str, title: str, required: bool = False) -> None:
    """Paste a key; it goes to .env (mode 600). Empty removes an optional key."""
    alert = AppKit.NSAlert.alloc().init()
    alert.setMessageText_(f"{title} API key")
    alert.setInformativeText_("Paste the key. It is saved on this Mac only." +
                              ("" if required else " Leave it empty and press Save to remove it."))
    field = _secure_field()
    alert.setAccessoryView_(field)
    alert.addButtonWithTitle_("Save")
    alert.addButtonWithTitle_("Cancel")
    alert.window().setInitialFirstResponder_(field)
    if alert.runModal() != AppKit.NSAlertFirstButtonReturn:
        return
    value = str(field.stringValue()).strip()
    if required and not value:
        return
    try:
        catalog.write_key(env, value)
    except ValueError as error:
        _confirm("That key was not saved.", str(error), only_ok=True)
        return
    if env.startswith("GEMINI_API_KEY"):
        from mint.core import gemini_keys, llm
        gemini_keys._bench.clear()
        llm._client_cache = None
    if env == "TYPESAFE_API_KEY":
        from mint.core import jev
        jev._key = None                          # it keeps the one it first saw
    win.refresh()


def _confirm(title: str, text: str = "", only_ok: bool = False) -> bool:
    alert = AppKit.NSAlert.alloc().init()
    alert.setMessageText_(title)
    if text:
        alert.setInformativeText_(text)
    alert.addButtonWithTitle_("OK")
    if not only_ok:
        alert.addButtonWithTitle_("Cancel")
    return alert.runModal() == AppKit.NSAlertFirstButtonReturn


class _Form(AppKit.NSView):
    def isFlipped(self):
        return True


def _form_label(view, text, y, width=110):
    label = AppKit.NSTextField.labelWithString_(text)
    label.setFrame_(AppKit.NSMakeRect(0, y + 3, width, 18))
    label.setAlignment_(AppKit.NSTextAlignmentRight)
    view.addSubview_(label)


def _form_field(view, y, x=120, w=320, value="", placeholder="", secure=False):
    cls = AppKit.NSSecureTextField if secure else AppKit.NSTextField
    field = cls.alloc().initWithFrame_(AppKit.NSMakeRect(x, y, w, 24))
    field.setStringValue_(value)
    field.setPlaceholderString_(placeholder)
    field.setUsesSingleLineMode_(True)             # one line that scrolls: a long role was wrapped and cut in half
    field.cell().setWraps_(False)
    field.cell().setScrollable_(True)
    view.addSubview_(field)
    return field


def _add_endpoint(win) -> None:
    form = _Form.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 440, 132))
    rows = []
    for i, (title, placeholder, secure) in enumerate((("Name", "e.g. LM Studio", False),
                                                      ("Address", "http://localhost:1234/v1", False),
                                                      ("API key", "optional", True),
                                                      ("Models", "optional, comma-separated", False))):
        _form_label(form, title, i * 32)
        rows.append(_form_field(form, i * 32, placeholder=placeholder, secure=secure))
    alert = AppKit.NSAlert.alloc().init()
    alert.setMessageText_("Add an OpenAI-compatible endpoint")
    alert.setInformativeText_("Its address ends in /v1 (Mint calls /v1/chat/completions and /v1/models).")
    alert.setAccessoryView_(form)
    alert.addButtonWithTitle_("Add")
    alert.addButtonWithTitle_("Cancel")
    alert.window().setInitialFirstResponder_(rows[0])
    if alert.runModal() != AppKit.NSAlertFirstButtonReturn:
        return
    name, address, key, models = (str(r.stringValue()).strip() for r in rows)
    if not name or not address.startswith(("http://", "https://")):
        _confirm("Not added.", "It needs a name and an address starting with http:// or https://.", only_ok=True)
        return
    try:
        catalog.add_custom(name, address, key, [m.strip() for m in models.split(",") if m.strip()])
    except ValueError as error:
        _confirm("Not added.", str(error), only_ok=True)
        return
    win.refresh()


# --- model menus ---------------------------------------------------------------------------------

OTHER = "__other__"


def _model_menu(win, current: str, allow_none: bool, width: float = 320):
    """A pop-up of every provider's models, grouped; providers without a key are shown but disabled.
    "Other model…" asks for any "provider/model"."""
    popup = settings_art.popup(AppKit.NSMakeRect(0, 0, width, 26))
    popup.setAutoenablesItems_(False)
    menu = popup.menu()

    def add(title, value, enabled=True, indent=0):
        item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, None, "")
        item.setRepresentedObject_(value)
        item.setEnabled_(enabled)
        item.setIndentationLevel_(indent)
        menu.addItem_(item)
        return item

    selected = None
    if allow_none:
        selected = add("None", "")
    for provider, spec in catalog.all_providers().items():
        ready = catalog.configured(provider)
        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        add(spec["label"] + ("" if ready else " - add a key first"), None, enabled=False)
        names = catalog.cached_models(provider)
        if provider == "ollama" and not names:
            names = []
        for name in names:
            ref = catalog.join(provider, name)
            item = add(name, ref, enabled=ready, indent=1)
            if ref == current:
                selected = item
    if current and (selected is None or selected.representedObject() != current):
        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        selected = add(current, current)
    menu.addItem_(AppKit.NSMenuItem.separatorItem())
    add("Other model", OTHER)
    if selected is not None:
        popup.selectItem_(selected)

    def picked(control):
        item = control.selectedItem()
        if item is None or item.representedObject() != OTHER:
            return
        typed = _ask_text("Which model?", "Write it as provider/model - e.g. openrouter/deepseek/deepseek-r2, "
                          "groq/qwen/qwen3.8-27b, ollama/llama3.2:3b, anthropic/claude-sonnet-5-5 - or just "
                          "the model's name ('Claude Opus', 'GPT-6 Sol').")
        ref = catalog.resolve(typed) or (typed if "/" in typed else "")
        if not ref:
            control.selectItemAtIndex_(0)
            return
        new = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(ref, None, "")
        new.setRepresentedObject_(ref)
        control.menu().insertItem_atIndex_(new, control.numberOfItems() - 2)
        control.selectItem_(new)
    win._on(popup, picked)
    return popup


def _ask_text(title: str, text: str) -> str:
    alert = AppKit.NSAlert.alloc().init()
    alert.setMessageText_(title)
    alert.setInformativeText_(text)
    field = AppKit.NSTextField.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 340, 24))
    alert.setAccessoryView_(field)
    alert.addButtonWithTitle_("OK")
    alert.addButtonWithTitle_("Cancel")
    alert.window().setInitialFirstResponder_(field)
    if alert.runModal() != AppKit.NSAlertFirstButtonReturn:
        return ""
    return str(field.stringValue()).strip()


def _chosen(popup) -> str:
    item = popup.selectedItem()
    value = item.representedObject() if item is not None else ""
    return "" if value in (None, OTHER) else str(value)


# --- backups for every agent -------------------------------------------------------------------------

def _choose_backups(win) -> None:
    chain = [str(m) for m in catalog.settings().get("fallbacks", [])] + ["", "", ""]
    form = _Form.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 440, 100))
    menus = []
    for i in range(3):
        _form_label(form, f"Backup {i + 1}", i * 34)
        popup = _model_menu(win, chain[i], allow_none=True)
        popup.setFrameOrigin_(AppKit.NSMakePoint(120, i * 34))
        form.addSubview_(popup)
        menus.append(popup)
    alert = AppKit.NSAlert.alloc().init()
    alert.setMessageText_("Backups for every agent")
    alert.setInformativeText_("Tried in order after an agent's own models.")
    alert.setAccessoryView_(form)
    alert.addButtonWithTitle_("Save")
    alert.addButtonWithTitle_("Cancel")
    if alert.runModal() != AppKit.NSAlertFirstButtonReturn:
        return
    picked = [m for m in (_chosen(p) for p in menus) if m]
    catalog.save_settings({"fallbacks": list(dict.fromkeys(picked))})
    win.refresh()


# --- agents --------------------------------------------------------------------------------------

BUILT_IN = {"astra", "luna", "sage", "cody"}
WEB_TOOLS = ["web_search", "fetch_url"]
BASE_TOOLS = ["write_file", "read_file", "list_files", "ask_user", "report_progress"]
ENGINES = [("claude", "Claude Code"), ("codex", "Codex")]        # Cody's engine pop-up: the values, and what is shown


def _agents_section(win, page, facts: dict, plans: dict) -> None:
    """Cody with its engine and switch, then the others: one row that names them and opens them all (their models, Edit,
    Remove, a new one). `plans`: the plans' facts, {} until they are read (Cody comes with them)."""
    win._anchor(page, "cody")
    page.section("Agents")
    coder = plans.get("coder")
    if coder:
        _cody_rows(win, page, coder, plans, _face_icon(coder, (plans.get("pals") or {}).get(coder["name"])))
    names = [str(a["name"]) for a in facts["agents"] if not registry.is_coder(a)]
    listed = f"{', '.join(names[:-1])} and {names[-1]}" if len(names) > 1 else "".join(names) or "Your own agents"
    win._more(page, listed if len(names) < 5 else f"{', '.join(names[:3])} and {len(names) - 3} more",
              lambda p: _agent_rows(p.owner, p, facts, plans), button="See and edit",
              hint="Research, small apps, long reads. Mint picks one by its job, or ask by name.")
    page.end()


def _agent_rows(win, page, facts: dict, plans: dict) -> None:
    """Every agent: Cody's model, then each other one with its job, Edit (and Remove for your own); Add an agent."""
    facts, plans = _fresh(win, "models", facts), _fresh(win, "plans", plans)
    if plans.get("coder"):
        _cody_model_row(win, page, plans["coder"], plans)
    for agent in facts["agents"]:
        if registry.is_coder(agent):
            continue
        models = agent.get("models") or []
        detail = agent.get("role", "") + (f"\nModel: {models[0] if models else '?'}"
                                          + (f"  ·  backups: {', '.join(models[1:])}" if models[1:] else ""))
        buttons = [("Edit", 80, lambda a=agent["name"]: _edit_agent(win, a))]
        if agent["name"].lower() not in BUILT_IN:
            buttons.append(("Remove", 84, lambda a=agent["name"]: _remove_agent(win, a)))
        face = _face_icon(agent, (facts.get("pals") or {}).get(agent["name"]))
        win._row_buttons(page, agent["name"], buttons, hint=detail, icon=face)
    win._row_buttons(page, "", [("Add an agent", 140, lambda: _edit_agent(win, None), True)],
                     hint="Your own agent: its job, how it should work, and which models it uses.")


def cody_models(engine: str, offered: dict | None = None, chosen: str = "") -> list[tuple[str, str]]:
    """The model pop-up's [(value, title)] for one of Cody's engines. Auto first: the engine's own default (for
    Codex, the model picked in Codex itself). A chosen model the engine no longer lists is still there."""
    offered = offered or {}
    if engine == "claude":
        from mint.agents import claude_code
        options = [("auto", "Auto (Claude Code's default)")] + claude_code.models()
    else:
        names = dict(offered.get("list") or [])
        selected = offered.get("selected") or ""
        options = [("auto", f"Auto ({names.get(selected, selected)})" if selected else "Auto (Codex's default)")] \
            + list(offered.get("list") or [])
    if chosen and chosen not in [v for v, _ in options]:
        options.append((chosen, chosen))
    return options


def _engine_trouble(engine: str, problem: str) -> str:
    """An engine's problem in the user's words (codex.problem and claude_code.problem speak to Mint)."""
    if engine == "codex" and "not installed" in problem:
        return "Codex comes with the ChatGPT app - install the app to use it."
    return problem.replace("The user needs to", "To use it,")


def _cody_engine(facts: dict) -> tuple[dict, str, str, bool]:
    """(what is known about Cody's engine, the engine, why it can't run or "", does it only need its plan connected)."""
    info = facts.get("cody") or {"engine": "claude", "model": "auto", "problems": {"claude": "", "codex": ""}}
    engine = info.get("engine") if info.get("engine") in registry.ENGINES else "claude"
    problem = str((info.get("problems") or {}).get(engine) or "")
    return info, engine, problem, bool(problem) and bool(re.search(r"isn't signed in|API account|signed in any more", problem))


def _cody_rows(win, page, agent, facts: dict, face=None) -> None:
    """Cody: the engine it works with (Claude Code on the Claude plan, or Codex on the ChatGPT one) and an on/off switch.
    An engine that can't run says why, and the switch is off: Mint never offers Cody then, and hands building work to
    Luna instead. The other engine can still be picked."""
    info, engine, problem, needs_plan = _cody_engine(facts)
    plan = ENGINE_PLAN.get(engine, "")
    hint = agent.get("role", "")
    if needs_plan and plan:
        hint += f"\nNeeds your {PLAN_NAMES[plan]}: connect it above, under Your own plan."
    elif problem:
        hint += f"\n{_engine_trouble(engine, problem)}"
    engine_w, switch_w = 130, 38
    card, top, x, h = page.row(agent["name"], hint, control_w=engine_w + 12 + switch_w, icon=face)
    picker = settings_art.popup(AppKit.NSMakeRect(x, top + (h - 26) / 2, engine_w, 26))
    for value, title in ENGINES:
        picker.addItemWithTitle_(title)
    picker.selectItemAtIndex_([v for v, _ in ENGINES].index(engine))

    def engine_picked(control) -> None:
        value = ENGINES[control.indexOfSelectedItem()][0]
        registry.set_engine(agent["name"], value)
        print(f"  [agents: {agent['name']} works with {value}]", flush=True)
        win.refresh(keep_scroll=True)
    win._on(picker, engine_picked)
    picker.setToolTip_("Which coding tool Cody uses for Mint's jobs: Claude Code (your Claude plan) or Codex "
                       "(the ChatGPT app).")
    card.addSubview_(picker)

    def switched(on: bool) -> None:
        registry.set_on(agent["name"], on)
        print(f"  [agents: {agent['name']} {'on' if on else 'off'}]", flush=True)
    switch = win._switch(card, x + engine_w + 12, top + (h - 22) / 2, not agent.get("off") and not problem, switched)
    if problem:
        switch.setEnabled_(False)
        switch.setToolTip_(problem)


def _cody_model_row(win, page, agent, facts: dict) -> None:
    """The model Cody's engine runs on (Auto = that engine's own default)."""
    info, engine, problem, _ = _cody_engine(facts)
    options = cody_models(engine, facts.get("codex_models") if engine == "codex" else None, info.get("model") or "auto")
    values = [v for v, _ in options]
    chosen = info.get("model") if info.get("model") in values else "auto"
    card, top, x, h = page.row(f"{agent['name']}'s model", ("Auto follows the model you picked in Codex." if engine == "codex"
                                                            else "Auto is Claude Code's own choice."), control_w=240)
    popup = settings_art.popup(AppKit.NSMakeRect(x, top + (h - 26) / 2, 240, 26))
    for _, title in options:
        popup.addItemWithTitle_(title)
    popup.selectItemAtIndex_(values.index(chosen))

    def picked(control) -> None:
        model = values[control.indexOfSelectedItem()]
        registry.set_model(agent["name"], model)
        print(f"  [agents: {agent['name']} runs on {model} ({engine})]", flush=True)
        win.refresh(keep_scroll=True)
    win._on(popup, picked)
    popup.setToolTip_(f"The model {registry.ENGINE_NAMES[engine]} runs Mint's jobs on.")
    card.addSubview_(popup)
    popup.setEnabled_(not problem)


# --- critter faces ---------------------------------------------------------------------------------------

def _face_view(x: float, y: float, size: float, species: str, rgb: tuple, face: float | None = None):
    """An NSView holding critters.mini_face(species) in `rgb`, `size` points square."""
    from mint.ui import critters
    host = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(x, y, size, size))
    host.setWantsLayer_(True)
    layer = critters.mini_face(species, face or size, rgb)
    layer.setPosition_((size / 2, size / 2))
    host.layer().addSublayer_(layer)
    host.setAccessibilityElement_(True)
    host.setAccessibilityRole_(AppKit.NSAccessibilityImageRole)
    host.setAccessibilityLabel_(f"{species} character")
    return host


def _face_icon(agent: dict, pal):
    """A row icon (_Page.row's callable icon): the agent's critter face in its colour; a plain dot in its colour
    if it has none."""
    species, rgb = pal if pal else (None, registry.color_rgb(agent))

    def draw(card, x, y, size):
        if species:
            card.addSubview_(_face_view(x, y, size, species, rgb))
            return
        dot = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(x + size / 2 - 6, y + size / 2 - 6, 12, 12))
        dot.setWantsLayer_(True)
        dot.layer().setCornerRadius_(6)
        dot.layer().setBackgroundColor_(AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*rgb, 1.0).CGColor())
        card.addSubview_(dot)
    return draw


class _SettingsPickTile(AppKit.NSView):
    """A clickable square in the agent editor (a character or a colour); .pick() runs on click. Not flipped: the
    critter layers are drawn y-up."""

    def acceptsFirstMouse_(self, event):
        return True

    def mouseDown_(self, event):
        self.pick()

    def accessibilityPerformPress(self):
        self.pick()
        return True


def _hex(rgb) -> str:
    return "#%02X%02X%02X" % tuple(max(0, min(255, round(c * 255))) for c in rgb[:3])


def _character_rows(form, y: float, species: str, color: str) -> tuple:
    """The editor's Character row (the eight critters in the agent's colour, the chosen one ringed) and Colour row
    (registry.PALETTE swatches and a colour well for any colour). -> (state dict with "pal" and "color", new y)."""
    from mint.ui import critters
    state = {"pal": species if species in critters.SPECIES else critters.SPECIES[0], "color": color.upper()}
    tiles, swatches = {}, {}
    accent = AppKit.NSColor.controlAccentColor()

    def ring(tile, on: bool) -> None:
        tile.layer().setBorderWidth_(2.0 if on else 0.5)
        tile.layer().setBorderColor_((accent if on else AppKit.NSColor.separatorColor()).CGColor())

    def paint() -> None:
        rgb = registry.color_rgb({"color": state["color"]})
        for sp, tile in tiles.items():
            for layer in list(tile.layer().sublayers() or []):
                layer.removeFromSuperlayer()
            face = critters.mini_face(sp, 28, rgb)
            face.setPosition_((18, 18))
            tile.layer().addSublayer_(face)
            ring(tile, sp == state["pal"])
        for hexv, tile in swatches.items():
            ring(tile, hexv == state["color"])
        well.setColor_(AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*rgb, 1.0))

    _form_label(form, "Character", y + 8)
    for i, sp in enumerate(critters.SPECIES):
        tile = _SettingsPickTile.alloc().initWithFrame_(AppKit.NSMakeRect(120 + i * 40, y, 36, 36))
        tile.setWantsLayer_(True)
        tile.layer().setCornerRadius_(9)
        tile.layer().setBackgroundColor_(AppKit.NSColor.labelColor().colorWithAlphaComponent_(0.05).CGColor())
        tile.setAccessibilityElement_(True)
        tile.setAccessibilityRole_(AppKit.NSAccessibilityButtonRole)
        tile.setAccessibilityLabel_(sp)
        tile.setToolTip_(sp.capitalize())

        def pick(sp=sp) -> None:
            state["pal"] = sp
            paint()
        tile.pick = pick
        tiles[sp] = tile
        form.addSubview_(tile)
    y += 44
    _form_label(form, "Colour", y + 4)
    for i, hexv in enumerate(registry.PALETTE):
        tile = _SettingsPickTile.alloc().initWithFrame_(AppKit.NSMakeRect(120 + i * 30, y + 1, 24, 24))
        tile.setWantsLayer_(True)
        tile.layer().setCornerRadius_(12)
        tile.layer().setBackgroundColor_(AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(
            *registry.color_rgb({"color": hexv}), 1.0).CGColor())
        tile.setAccessibilityElement_(True)
        tile.setAccessibilityRole_(AppKit.NSAccessibilityButtonRole)
        tile.setAccessibilityLabel_(f"Colour {hexv}")

        def choose(hexv=hexv) -> None:
            state["color"] = hexv.upper()
            paint()
        tile.pick = choose
        swatches[hexv.upper()] = tile
        form.addSubview_(tile)
    well = AppKit.NSColorWell.alloc().initWithFrame_(AppKit.NSMakeRect(120 + len(registry.PALETTE) * 30 + 6, y, 44, 26))
    if hasattr(well, "setColorWellStyle_"):
        well.setColorWellStyle_(getattr(AppKit, "NSColorWellStyleMinimal", 1))
    well.setToolTip_("Any colour")
    form.addSubview_(well)
    state["well"] = well
    state["paint"] = paint
    paint()
    return state, y + 34


def _well_changed(state: dict) -> None:
    color = state["well"].color().colorUsingColorSpace_(AppKit.NSColorSpace.sRGBColorSpace())
    if color is not None:
        state["color"] = _hex((color.redComponent(), color.greenComponent(), color.blueComponent()))
        state["paint"]()


def _remove_agent(win, name: str) -> None:
    if _confirm(f"Remove the agent {name}?", "Its files stay where they are."):
        registry.remove(name)
        win.refresh()


def _edit_agent(win, name: str | None) -> None:
    agent = registry.get(name) if name else None
    models = list(agent.get("models") or []) if agent else list(registry.GEMINI_FLASH)
    form = _Form.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 460, 494))
    y = 0
    _form_label(form, "Name", y)
    name_field = _form_field(form, y, value=agent["name"] if agent else "", placeholder="e.g. Nova")
    if agent:
        name_field.setEditable_(False)
        name_field.setSelectable_(True)
    y += 32
    _form_label(form, "What it's for", y)
    role_field = _form_field(form, y, value=agent.get("role", "") if agent else "",
                             placeholder="One line, e.g. Writes marketing copy")
    y += 36
    from mint.ui import critters
    if agent:
        pal = critters.pal_for(agent)
        species, color = (pal[0] if pal else critters.SPECIES[0]), str(agent.get("color") or registry.next_color())
    else:                                        # a new agent: the first character and colour nobody wears yet
        worn = {p[0] for p in (critters.pal_for(a) for a in registry.load()) if p}
        species = next((sp for sp in critters.SPECIES if sp not in worn), critters.SPECIES[0])
        color = registry.next_color()
    looks, y = _character_rows(form, y, species, color)
    win._on(looks["well"], lambda c: _well_changed(looks))
    y += 6
    _form_label(form, "How it works", y)
    scroll = AppKit.NSScrollView.alloc().initWithFrame_(AppKit.NSMakeRect(120, y, 320, 96))
    scroll.setHasVerticalScroller_(True)
    scroll.setBorderType_(AppKit.NSBezelBorder)
    text = AppKit.NSTextView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 316, 96))
    text.setString_(agent.get("instructions", "") if agent else "")
    text.setFont_(AppKit.NSFont.systemFontOfSize_(12))
    text.setRichText_(False)
    scroll.setDocumentView_(text)
    form.addSubview_(scroll)
    y += 106
    menus = []
    for i, title in enumerate(("Model", "Backup 1", "Backup 2")):
        _form_label(form, title, y)
        popup = _model_menu(win, models[i] if i < len(models) else "", allow_none=i > 0)
        popup.setFrameOrigin_(AppKit.NSMakePoint(120, y))
        form.addSubview_(popup)
        menus.append(popup)
        y += 34
    _form_label(form, "Thinking", y)
    thinking = settings_art.popup(AppKit.NSMakeRect(120, y, 200, 26))
    levels = [("none", "None (fastest)"), ("low", "Low"), ("medium", "Medium (careful)")]
    for _, title in levels:
        thinking.addItemWithTitle_(title)
    current = agent.get("thinking", "low") if agent else "low"
    thinking.selectItemAtIndex_([v for v, _ in levels].index(current) if current in dict(levels) else 1)
    form.addSubview_(thinking)
    y += 34
    web = AppKit.NSButton.checkboxWithTitle_target_action_("Can search and read the web", None, None)
    web.setFrame_(AppKit.NSMakeRect(118, y, 320, 20))
    tools = list(agent.get("tools") or []) if agent else WEB_TOOLS + BASE_TOOLS
    web.setState_(AppKit.NSControlStateValueOn if "web_search" in tools else AppKit.NSControlStateValueOff)
    form.addSubview_(web)
    y += 24
    pdf = AppKit.NSButton.checkboxWithTitle_target_action_("Can make PDFs", None, None)
    pdf.setFrame_(AppKit.NSMakeRect(118, y, 320, 20))
    pdf.setState_(AppKit.NSControlStateValueOn if "create_pdf" in tools else AppKit.NSControlStateValueOff)
    form.addSubview_(pdf)
    form.setFrameSize_(AppKit.NSMakeSize(460, y + 26))     # just as tall as what is in it

    alert = AppKit.NSAlert.alloc().init()
    alert.setMessageText_(f"Edit {agent['name']}" if agent else "Add an agent")
    alert.setInformativeText_("If its model can't answer (rate limit, no credit, down), the backups take over, "
                              "then the backups for every agent.")
    alert.setAccessoryView_(form)
    alert.addButtonWithTitle_("Save")
    alert.addButtonWithTitle_("Cancel")
    alert.window().setInitialFirstResponder_(role_field if agent else name_field)
    while True:
        if alert.runModal() != AppKit.NSAlertFirstButtonReturn:
            return
        name_value = str(name_field.stringValue()).strip()
        chosen = [m for m in (_chosen(p) for p in menus) if m]
        problem = ""
        if not name_value:
            problem = "It needs a name."
        elif not agent and registry.get(name_value) and registry.get(name_value)["name"].lower() == name_value.lower():
            problem = f"There is already an agent called {name_value}."
        elif not chosen:
            problem = "Pick a model."
        if not problem:
            break
        _confirm("Not saved yet.", problem, only_ok=True)

    new = dict(agent) if agent else {"name": name_value}
    new["pal"], new["color"] = looks["pal"], looks["color"]
    new["role"] = str(role_field.stringValue()).strip() or new.get("role", "")
    instructions = str(text.string()).strip()
    new["instructions"] = instructions or f"You are {name_value}. {new['role']} Work carefully and report concisely."
    new["models"] = list(dict.fromkeys(chosen))
    new["models_v2"] = new["chose_models"] = True
    new["thinking"] = levels[thinking.indexOfSelectedItem()][0]
    kept = [t for t in (agent.get("tools") or []) if t not in WEB_TOOLS + ["create_pdf", "watch_video"]] if agent \
        else list(BASE_TOOLS)
    if web.state() == AppKit.NSControlStateValueOn:
        kept = WEB_TOOLS + kept
    if pdf.state() == AppKit.NSControlStateValueOn:
        kept.append("create_pdf")
    new["tools"] = list(dict.fromkeys(kept))
    registry.save(new)
    missing = sorted({m.split("/", 1)[0] for m in new["models"] if not catalog.configured(m.split("/", 1)[0])})
    if missing:
        _confirm(f"Saved {new['name']}.", f"{', '.join(catalog.all_providers()[p]['label'] for p in missing)} has no "
                 "key yet - add it under AI models for your agents on this page; until then the backups run.", only_ok=True)
    win.refresh()
