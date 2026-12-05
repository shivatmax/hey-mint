"""Settings ▸ Models & agents: API keys for every model provider, the backup models, and the sub-agents.

Basic view: the Gemini keys, "AI models for your agents" with OpenAI (and every provider that already has a key),
More providers… to open the rest right there, and the agents. All settings (the switch at the top) also shows
every provider, how two Gemini keys share the work, your own endpoints, and the backups for every agent.
Each provider row: its brand tile, what it gives, a Set / Not set badge, Add key… and Test.

- Gemini: key 1 (required, the voice) and up to four more (Add another key), each with Change and Remove; how they share the work (gemini_keys.py).
- OpenAI, Anthropic, OpenRouter, Groq, xAI: add / change / remove a key, and Test it (lists its models).
- Ollama: its address on this Mac, and Test. Custom OpenAI-compatible endpoints: add, test, remove.
- Backups for every agent: up to three models tried after an agent's own, and Gemini as the last resort.
- Agents: every agent with its model and backups; Edit… (name, role, instructions, model, two backups,
  thinking, web tools) and Remove for agents the user made; Add an agent….

Keys go to .env (mode 600) through catalog.write_key and are never shown - only their last four
characters. Model menus are built from cached lists (catalog.cached_models); the live lists load in the
background when the page opens, so the page never waits on the network. What the page shows (keys,
the saved settings, the agents) is read by `facts` on Settings' reader thread, not the main thread.
"""

from __future__ import annotations

import os
import threading

import AppKit
import objc
from PyObjCTools import AppHelper

from mint.ui import settings_art
from mint.agents import catalog
from mint.agents import registry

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
    """Settings' reader thread: everything the page shows that lives in files, the environment or
    another module's lock - and the background refresh of the model lists, every 5 minutes."""
    import time

    from mint.core import gemini_keys
    if time.monotonic() - _refreshed[0] > 300:
        _refreshed[0] = time.monotonic()
        catalog.refresh_lists()
    return {"gemini_status": gemini_keys.status(), "gemini_keys": len(gemini_keys.keys()),
            "keys": {provider: catalog.key(provider) for provider in KEYED}, "settings": catalog.settings(),
            "custom": {cid: dict(spec, has_key=bool(catalog.key(cid)))
                       for cid, spec in catalog.custom_providers().items()},
            "agents": registry.load(), "codex_problem": _codex_problem(), "codex_models": _codex_models(),
            "pals": _pals(), "claude": _claude_facts(), "chatgpt": _chatgpt_facts()}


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

    from mint.core import llm
    from mint.agents import claude_plan
    started = time.monotonic()
    try:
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


def _codex_problem() -> str:
    """Why Codex can't run on this Mac ('' when it can) - read with the facts: it runs codex --version."""
    try:
        from mint.agents import codex as codex_runner
        return codex_runner.problem()
    except Exception as error:
        return f"Codex can't be checked ({error})."


def page(win, page, facts: dict) -> None:
    advanced = win._advanced()
    _gemini_section(win, page, facts)
    _thinking_section(win, page, facts)
    win._anchor(page, "model_keys")                 # the AI model providers connector's Settings…
    _providers_section(win, page, facts)
    if advanced:
        _backups_section(win, page, facts)
    _agents_section(win, page, facts)
    win._part(page, "coding", win._coding_section, "Coding agents")     # Claude Code and Codex (their own reader)
    win._more_section(page, "Backup models for every agent, how two Gemini keys share the work, your own "
                            "OpenAI-compatible endpoints, and more for Claude Code and Codex.")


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
                         [("Add key…", 110, lambda e=nxt: _ask_key(win, e, f"Gemini {gemini_keys.label(e)}"), True)],
                         hint=f"Up to {gemini_keys.MAX_KEYS} keys. Google's limits are per key, so each one adds its own "
                              "- fewer pauses on long jobs. Make more free at aistudio.google.com/apikey.",
                         icon="gemini")
    if facts["gemini_keys"] > 1 and win._advanced():
        win._row_popup(page, "gemini_key_mode", "Using several keys",
                       [("split", "Voice on key 1, the rest on the others"), ("primary", "Key 1 first, the others as backup")],
                       hint="Either way each key covers for the others when it is rate-limited or refused.", w=280)
    page.end("Keys stay on this Mac, in a file only you can read.")


# --- Think with Claude (the user's Claude plan) ---------------------------------------------------------

_PLANS = {"team": "Team plan", "max": "Max plan", "pro": "Pro plan", "ultra": "Ultra plan",
          "enterprise": "Enterprise plan", "free": "Free plan"}


def _claude_buttons(win, page, title, buttons, hint="", icon="anthropic") -> None:
    """A Claude row: Claude's logo before it (unless the row brings its own), so the section reads as Claude's."""
    win._row_buttons(page, title, buttons, hint=hint, icon=icon or "anthropic")


BRAINS = [("gemini", "Gemini (default)"), ("claude", "Claude plan"), ("chatgpt", "ChatGPT plan")]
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


def _brain_changed(win) -> None:
    """The Thinking pop-up moved: one brain only, so the switch the older Claude row had follows it, the other
    brain's warm sessions close, and the rows below are rebuilt for the new one."""
    from mint.core import prefs
    from mint.agents import claude_plan
    from mint.agents import codex_plan
    brain = prefs.get("brain")
    prefs.set("claude_brain", brain == "claude")
    if brain != "claude":
        _in_background(claude_plan.close_idle)
    if brain == "chatgpt":
        _in_background(lambda: (codex_plan.status(fresh=True), codex_plan.limits(fresh=True),
                                AppHelper.callAfter(lambda: win.refresh(keep_scroll=True))))
    AppHelper.callAfter(lambda: win.refresh(keep_scroll=True))


def _thinking_section(win, page, facts: dict) -> None:
    """Which model does Mint's thinking: Gemini (default), your Claude plan or your ChatGPT plan - one at a time,
    each with its own sign-in (separate from the Claude / ChatGPT apps and the terminal)."""
    from mint.core import prefs
    brain = prefs.get("brain")
    claude, chatgpt = facts.get("claude") or {}, facts.get("chatgpt") or {}
    page.section("Thinking")
    win._row_popup(page, "brain", "Mint thinks with", BRAINS, w=190, on_change=lambda: _brain_changed(win),
                   hint="Long jobs - Linear or Slack, mail, research - meeting notes, drafts and connector research "
                        "run on the one you pick. Gemini stays the voice and answers whenever it can't. Only one at a "
                        "time.")
    _claude_rows(win, page, claude, brain == "claude")
    _chatgpt_rows(win, page, chatgpt, brain == "chatgpt")
    if brain in ("claude", "chatgpt"):
        name = "Claude" if brain == "claude" else "ChatGPT"
        win._row_popup(page, "claude_for", "Use it for",
                       [("everything", "Everything Mint thinks about (recommended)"), ("long", "Long jobs only")],
                       hint=f"Meeting notes, connector research and plans, summaries, briefings and drafts run on "
                            f"your {name} plan; Gemini answers when {name} can't. Audio, pictures and quick steps "
                            "stay on Gemini.", w=300)
        if brain == "claude":
            win._row_popup(page, "claude_brain_model", "Claude model",
                           [("claude-haiku-5-5", "Haiku 5.5 - fast (recommended)"),
                            ("claude-sonnet-5-5", "Sonnet 5.5 - smarter, slower"),
                            ("claude-opus-5-5", "Opus 5.5 - best, slowest and uses your plan's limits fastest")],
                           w=330, on_change=lambda *_: _in_background(_close_claude))
        else:
            from mint.agents import codex_plan
            win._row_popup(page, "chatgpt_model", "ChatGPT model",
                           [("gpt-6-luna", f"{codex_plan.MODELS['gpt-6-luna']} - fast (recommended)"),
                            ("gpt-6.1-sol", f"{codex_plan.MODELS['gpt-6.1-sol']} - smarter, slower"),
                            ("gpt-6-astra", f"{codex_plan.MODELS['gpt-6-astra']} - best, uses limits fastest")],
                           w=300)
        info = claude if brain == "claude" else chatgpt
        if info.get("installed"):
            _ready_row(win, page, brain, info)
    page.text("Claude and ChatGPT answer only through their own CLI, signed in by you. When the one you pick can't "
              "answer (signed out, over the limit), Gemini does.", size=12, alpha=0.7)
    page.end("Nothing leaves the CLI's own sign-in: Mint never sees your password or tokens.")


def _close_claude() -> None:
    from mint.agents import claude_plan
    claude_plan.close_idle()


def _ready_row(win, page, brain: str, info: dict) -> None:
    """Ready now? + Test (a tiny real question), and for ChatGPT its live 5-hour / weekly bars with Refresh."""
    st = info.get("status") or {}
    where = {}
    if brain == "claude":
        ready = claude_ready_words(info)
    else:
        ready = str(info.get("problem") or "") or "Ready - ChatGPT can take a job now."
    if st.get("loggedIn"):
        test = _claude_test_row if brain == "claude" else _chatgpt_test_row
        win._row_buttons(page, "Ready now?", [("Test", 80, lambda: test(where.get("label")))], hint=ready,
                         icon="anthropic" if brain == "claude" else "openai")
        where["label"] = page.hint
    else:
        page.text(ready, size=12, alpha=0.7)
    if brain == "chatgpt" and st.get("loggedIn") and st.get("authMethod") in (None, "", "chatgpt"):
        _chatgpt_limits(win, page, info)


def _chatgpt_limits(win, page, info: dict) -> None:
    """The 5-hour and weekly bars of the account Mint's ChatGPT is signed in to (codex_plan.limits: the CLI's own
    app-server, Mint's own CODEX_HOME), a Refresh link, and a background check when the reading is old."""
    limits = info.get("limits")
    if limits:
        plan = chatgpt_plan_words(info.get("status") or {})
        win._limit_meters(page, "chatgpt", limits, f"ChatGPT plan · {plan}" if plan else "Usage limits")
    age = info.get("limits_age")
    if age is None or age > 300:
        _limits_in_background(win, auto=True)
    win._note_link(page, ("Couldn't refresh just now - these figures may be out of date." if limits.get("stale")
                          else "Limits of the account Mint's ChatGPT is signed in to.") if limits else
                   "Usage limits show here once ChatGPT reports them.", "Refresh limits",
                   lambda: _limits_in_background(win))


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


def _claude_rows(win, page, info: dict, chosen: bool) -> None:
    """Claude Code: install, sign in (Mint's own login), sign out."""
    st = info.get("status") or {}
    if not info.get("installed"):
        _claude_buttons(win, page, "Claude plan · Not installed",
                        [("Get it…", 90, lambda: _open("https://claude.com/download"))],
                        hint="Install Claude Code (it comes with Pro, Max and Team plans), then sign in here.")
    elif info.get("paused"):
        _claude_buttons(win, page, "Claude plan · Sign in again",
                        [("Sign in…", 100, lambda: _claude_sign_in(win), True),
                         ("Sign out", 100, lambda: _claude_sign_out(win))],
                        hint="Claude refused Mint's sign-in (it may have expired). Gemini answers meanwhile.")
    elif st.get("loggedIn"):
        who = claude_account_words(st)
        api_billed = st.get("authMethod") not in (None, "", "claude.ai")
        _claude_buttons(win, page, "Claude plan · Signed in",
                        [("Sign out", 100, lambda: _claude_sign_out(win))],
                        hint=("Problem: this sign-in bills API usage, not your Claude plan - sign out, then sign in "
                              "with your Claude account." if api_billed else
                              (f"{who}. " if who else "") + "Mint's own sign-in. Your Claude app and terminal "
                              "keep their own accounts."))
    elif st.get("problem") == "unknown":
        _claude_buttons(win, page, "Claude plan · Problem", [("Check again", 100, lambda: _claude_recheck(win))],
                        hint="Claude Code didn't answer when Mint checked its sign-in. Gemini answers meanwhile.")
    else:
        _claude_buttons(win, page, "Claude plan · Sign in", [("Sign in…", 100, lambda: _claude_sign_in(win), True)],
                        hint="Opens claude.ai in your browser: choose the account Mint should use (e.g. your Team "
                             "plan). Your Claude app and terminal keep their own accounts.")


def _chatgpt_rows(win, page, info: dict, chosen: bool) -> None:
    """The ChatGPT plan through Codex: install, sign in (Mint's own CODEX_HOME), sign out."""
    st = info.get("status") or {}
    title, hint = chatgpt_state_words(info, chosen)
    if not info.get("installed"):
        buttons = [("Get it…", 90, lambda: _open(GET_CHATGPT))]
    elif info.get("login_pending"):
        buttons = [("Cancel", 100, lambda: _chatgpt_cancel(win))]
    elif st.get("loggedIn") or info.get("blocked"):
        buttons = [("Sign out", 100, lambda: _chatgpt_sign_out(win))]
        if info.get("paused"):
            buttons.insert(0, ("Sign in…", 100, lambda: _chatgpt_sign_in(win), True))
    elif st.get("problem") == "unknown" and not info.get("paused"):
        buttons = [("Check again", 100, lambda: _chatgpt_recheck(win))]
    else:
        buttons = [("Sign in…", 100, lambda: _chatgpt_sign_in(win), True)]
    win._row_buttons(page, title, buttons, hint=hint, icon="openai")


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

    from mint.core import llm
    from mint.agents import codex_plan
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
        AppHelper.callAfter(lambda: win.refresh(keep_scroll=True))
        if proc is not None and not already:
            if codex_plan.wait_login(proc):
                codex_plan.limits(fresh=True)
            AppHelper.callAfter(lambda: win.refresh(keep_scroll=True))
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


def _chatgpt_sign_out(win) -> None:
    from mint.agents import codex_plan
    if not _confirm("Sign out of ChatGPT?", "Mint's thinking goes back to Gemini until you sign in again."):
        return

    def run():
        if not codex_plan.sign_out():
            AppHelper.callAfter(lambda: _confirm("ChatGPT didn't sign out.",
                                                 "Mint keeps using this account until it does. Try Sign out again "
                                                 "in a minute, or pick Gemini under Thinking.", only_ok=True))
        AppHelper.callAfter(lambda: win.refresh(keep_scroll=True))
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
            try:
                proc.wait(timeout=600)
            except Exception:
                proc.kill()
                proc.wait()
            if claude_plan.status(fresh=True).get("loggedIn"):
                claude_plan.clear_auth_pause()
                claude_plan.close_idle()     # sessions started on the old login go; new ones use the new one
            claude_plan.warm()
        AppHelper.callAfter(lambda: win.refresh(keep_scroll=True))
    threading.Thread(target=run, daemon=True, name="claude-sign-in").start()


def _claude_recheck(win) -> None:
    from mint.agents import claude_plan

    def run():
        claude_plan.status(fresh=True)
        AppHelper.callAfter(lambda: win.refresh(keep_scroll=True))
    threading.Thread(target=run, daemon=True, name="claude-recheck").start()


def _claude_sign_out(win) -> None:
    from mint.agents import claude_plan
    if not _confirm("Sign out of Claude?", "Mint's thinking goes back to Gemini until you sign in again."):
        return

    def run():
        if not claude_plan.sign_out():
            AppHelper.callAfter(lambda: _confirm("Claude Code didn't disconnect.",
                                                 "Mint keeps using this Claude account until it does. Try Sign "
                                                 "out again in a minute, or pick Gemini under Thinking.",
                                                 only_ok=True))
        AppHelper.callAfter(lambda: win.refresh(keep_scroll=True))
    threading.Thread(target=run, daemon=True, name="claude-sign-out").start()


# --- providers ---------------------------------------------------------------------------------------

def _providers_section(win, page, facts: dict) -> None:
    """AI models for your agents: the common providers (and every one with a key) first; More providers… opens the
    rest right here, without All settings."""
    ui = win.__dict__.setdefault("_models_ui", {"more": False})
    every = win._advanced() or ui["more"]
    keys = facts["keys"]
    ollama = str(facts["settings"].get("ollama_base") or "").strip()
    shown = [p for p in KEYED if every or p in ESSENTIAL or keys.get(p)] + (["ollama"] if every or ollama else [])
    hidden = [p for p in KEYED + ("ollama",) if p not in shown]
    page.section("AI models for your agents")
    page.text("Your agents can think with other AI models too. To add one: get a key on the provider's site, press "
              "Add key… and paste it. Test checks the key and lists its models; each agent picks its models below.",
              size=12, alpha=0.7)
    for provider in shown:
        spec = catalog.PROVIDERS[provider]
        if provider == "ollama":
            _ollama_row(win, page, facts)
            continue
        where = {}
        win._key_row(page, spec["label"], GIVES.get(provider, spec["hint"]), keys.get(provider, ""),
                     lambda p=provider: _ask_key(win, catalog.PROVIDERS[p]["env"], catalog.PROVIDERS[p]["label"]),
                     icon=provider, test=lambda p=provider, w=where: _test(p, w.get("label")),
                     on_remove=lambda p=provider: win._remove_key(catalog.PROVIDERS[p]["env"], catalog.PROVIDERS[p]["label"]))
        where["label"] = page.hint

    if every:
        for cid, spec in facts["custom"].items():
            card, top, x, h = page.row(spec["label"], f"OpenAI-compatible · {spec['base']}"
                                       + (" · key set" if spec["has_key"] else " · no key"), control_w=164,
                                       icon="custom")
            status = page.hint
            win._button(card, "Test", x, top + (h - 28) / 2, 64, lambda c=cid, s=status: _test(c, s))
            win._button(card, "Remove", x + 72, top + (h - 28) / 2, 92,
                        lambda c=cid, label=spec["label"]: (_confirm(f"Remove the endpoint {label}?",
                                                "Agents that use it move on to their backups.")
                                       and (catalog.remove_custom(c), win.refresh())))
        win._row_buttons(page, "Another OpenAI-compatible endpoint",
                         [("Add endpoint…", 130, lambda: _add_endpoint(win))],
                         hint="LM Studio, vLLM, Together, DeepSeek, a company gateway - anything that speaks "
                              "/v1/chat/completions.", icon="custom")

    def toggle(more: bool) -> None:
        ui["more"] = more
        AppHelper.callAfter(lambda: win.refresh(keep_scroll=True))      # after the click: the button is rebuilt
    if hidden:
        names = ", ".join(catalog.PROVIDERS[p]["label"].replace(" (on this Mac)", "") for p in hidden)
        win._row_buttons(page, "More providers…", [(f"Show {len(hidden)} more", 120, lambda: toggle(True))],
                         hint=f"{names} - and your own endpoint.", icon="models")
    elif ui["more"] and not win._advanced():
        win._row_buttons(page, "", [("Show fewer", 120, lambda: toggle(False))])
    page.end("Keys stay on this Mac, in a file only you can read. Each provider bills you directly; Groq and "
             "OpenRouter have free models, Ollama is free.")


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
        from mint.core import gemini_keys
        from mint.core import llm
        gemini_keys._bench.clear()
        llm._client_cache = None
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
    add("Other model…", OTHER)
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

def _backups_section(win, page, facts: dict) -> None:
    data = facts["settings"]
    chain = [str(m) for m in data.get("fallbacks", [])]
    page.section("Backups for every agent")
    shown = " → ".join(chain) if chain else "None of your own yet."
    win._row_buttons(page, "Backup models", [("Choose…", 110, lambda: _choose_backups(win))],
                     hint=f"Tried in this order after an agent's own models, when they are rate-limited, out of "
                          f"credit, refused or down.\n{shown}")
    card, top, x, h = page.row("Gemini as the last resort", "Gemini 3.5 Flash, then Flash-Lite, after everything "
                               "else - on your Gemini keys.", control_w=38)

    def switch(on: bool) -> None:
        catalog.save_settings({"gemini_last_resort": on})
    win._switch(card, x, top + (h - 22) / 2, bool(data.get("gemini_last_resort", True)), switch)
    page.end()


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

BUILT_IN = {"astra", "luna", "sage", "codex"}
WEB_TOOLS = ["web_search", "fetch_url"]
BASE_TOOLS = ["write_file", "read_file", "list_files", "ask_user", "report_progress"]


def _agents_section(win, page, facts: dict) -> None:
    page.section("Agents")
    for agent in facts["agents"]:
        codex = agent.get("runner") == "codex"
        models = agent.get("models") or []
        detail = (f"{agent.get('role', '')}\n"
                  + ("Runs in OpenAI Codex (the ChatGPT app), on " + (models[0] if models else "gpt-6-luna")
                     if codex else f"Model: {models[0] if models else '?'}"
                     + (f"  ·  backups: {', '.join(models[1:])}" if models[1:] else "")
                     + f"  ·  thinking {agent.get('thinking', 'low')}"))
        buttons = [] if codex else [("Edit…", 80, lambda a=agent["name"]: _edit_agent(win, a))]
        if agent["name"].lower() not in BUILT_IN:
            buttons.append(("Remove", 84, lambda a=agent["name"]: _remove_agent(win, a)))
        face = _face_icon(agent, (facts.get("pals") or {}).get(agent["name"]))
        if codex:
            _codex_row(win, page, agent, facts.get("codex_problem", ""), facts.get("codex_models") or {}, face)
        elif buttons:
            win._row_buttons(page, agent["name"], buttons, hint=detail, icon=face)
        else:
            page.row(agent["name"], detail, icon=face)
    win._row_buttons(page, "", [("Add an agent…", 140, lambda: _edit_agent(win, None), True)],
                     hint="Your own agent: its job, how it should work, and which models it uses.")
    page.end("Mint picks an agent by its role; you can also ask by name (\"ask Nova to…\").")


def _codex_row(win, page, agent, missing: str, offered: dict, face=None) -> None:
    """Codex: which model it runs (Auto = whatever Codex itself is set to, or one of the models Codex offers this
    account) and an on/off switch. Without Codex on this Mac (it comes with the ChatGPT app) both are off: Mint never
    offers it, and hands building work to Luna instead."""
    chosen = (agent.get("models") or ["auto"])[0]
    names = dict(offered.get("list") or [])
    selected = offered.get("selected") or ""
    auto = f"Auto ({names.get(selected, selected)})" if selected else "Auto (Codex's default)"
    options = [("auto", auto)] + list(offered.get("list") or [])
    if chosen not in [v for v, _ in options]:
        options.append((chosen, chosen))                 # a model Codex no longer lists: still shown, still chosen
    hint = (f"{agent.get('role', '')}\nRuns in OpenAI Codex (the ChatGPT app). Auto: the model you picked in Codex."
            + ("\n" + missing.replace("The user needs to", "To use it,") if missing else ""))
    card, top, x, h = page.row(agent["name"], hint, control_w=210 + 12 + 38, icon=face)
    popup = settings_art.popup(AppKit.NSMakeRect(x, top + (h - 26) / 2, 210, 26))
    for _, title in options:
        popup.addItemWithTitle_(title)
    values = [v for v, _ in options]
    popup.selectItemAtIndex_(values.index(chosen))

    def picked(control) -> None:
        model = values[control.indexOfSelectedItem()]
        registry.set_model(agent["name"], model)
        print(f"  [agents: {agent['name']} runs on {model}]", flush=True)
        win.refresh(keep_scroll=True)
    win._on(popup, picked)
    popup.setToolTip_("The model Codex runs Mint's jobs on. Auto follows the model you picked in Codex.")
    card.addSubview_(popup)

    def switched(on: bool) -> None:
        registry.set_on(agent["name"], on)
        print(f"  [agents: {agent['name']} {'on' if on else 'off'}]", flush=True)
    switch = win._switch(card, x + 222, top + (h - 22) / 2, not agent.get("off") and not missing, switched)
    if missing:
        switch.setEnabled_(False)
        popup.setEnabled_(False)
        switch.setToolTip_(missing)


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
