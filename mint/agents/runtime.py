# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The hub: runs sub-agents in the background and keeps Mint in the loop.

A run is one task given to one agent. Its loop: the model thinks, calls tools,
gets results, and repeats until it answers without calling a tool - that
answer is the result. Around that loop:

* Steering. Mint can send new instructions at any time ("tell Luna to use
  pytest"); they are added before the agent's next step, marked as updates
  from the user that override earlier instructions.
* Questions. `ask_user` pauses the run and sends the question to Mint - as a
  message the Live model hears (not a user turn); Mint wakes up if asleep,
  asks the user in its own words, and passes the reply back with
  answer_agent. The run resumes with the answer.
* Results. When a run ends, Mint is told (so it can tell the user), the chat
  shows it, and it goes into memory.
* Events. Every step emits an event for the animations and the chat.

Runs live on Mint's asyncio loop; model and tool calls run in threads.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import itertools
import logging
import re
import time
from pathlib import Path

from mint.agents import deliver, providers, registry, team
from mint.agents import tools as agent_tools
from mint.app import pending_work

log = logging.getLogger("mint.agents")

ANSWER_TIMEOUT = 15 * 60
ANSWER_LOOK = 5.0           # s between looks at whether the Mac is asleep or locked, while a question is open
NO_ANSWER = ("(no answer. Do not send, delete, buy or post anything on a guess: do the safe part, and say in your result "
             "what is waiting for the user.)")
_ids = itertools.count(1)
GATHER = 2.0          # results finishing this close together are reported to Mint as one message
KEEP_FINISHED = 20    # finished runs kept in hub.runs (status, follow-ups); older ones are dropped (Hub.prune)

_HARD = ("research", "investigate", "compare", "analy", "design", "architect", "debug", "plan", "strategy",
         "reward", "rl environment", "reinforcement", "algorithm", "optimi", "prove", "evaluate", "benchmark",
         "trade-off", "tradeoff", "multi-step", "report")
_PARALLEL = {"web_search", "fetch_url", "read_file", "list_files", "classify", "read_board", "list_team"}
_EASY = ("rename", "reformat", "list", "copy", "translate", "summari", "fix typo", "hello", "print", "short")


def _continuation(out: dict) -> dict:
    """What the provider that wrote a turn needs to continue it exactly (providers.py): which model wrote it,
    and its own state - Gemini's raw reply, Claude's content blocks, OpenAI's response id."""
    return {"_via": out.get("_via"), "_gemini": out.get("_gemini") if out.get("provider") == "gemini" else None,
            "_anthropic": out.get("_anthropic"), "_reasoning_details": out.get("_reasoning_details"),
            "_response_id": out.get("_response_id")}


def choose_effort(task: str, default: str = "low") -> str:
    """How hard the model should think, from the task: none for small and
    mechanical, medium for research/design/debugging/RL, low otherwise. The
    orchestrator may override it; high is never used."""
    text = task.lower()
    words = len(text.split())
    hard = sum(1 for k in _HARD if k in text)
    default = default if default in ("none", "low", "medium") else "low"
    if hard >= 2 or (hard and words > 40) or words > 150:
        return "medium"
    # "none" only for clearly mechanical work - short is not the same as easy
    # ("write the helper script with a CLI" got none in testing).
    if words <= 25 and not hard and any(k in text for k in _EASY):
        return "none"
    return default


def too_small(task: str) -> bool:
    """Orchestrating costs a model loop; tiny asks are Mint's to do itself."""
    return len(task.split()) < 6


def _turn_now() -> int:
    try:
        from mint.app import live
        return live.turn()
    except Exception:
        return 0


class Run:
    def __init__(self, agent: dict, task: str, context: str = "", effort: str = "low") -> None:
        self.id = f"{agent['name'].lower()}-{next(_ids)}"
        self.effort = effort
        self.agent = agent
        self.task = task
        self.context = context
        self.status = "starting"        # starting | working | asking | done | failed | stopped
        self.messages: list[dict] = []
        self.inbox: list[str] = []
        self.question: str | None = None
        self.answer: asyncio.Future | None = None
        self.asking_why = ""            # the screen operator's kind of question ("risk", "space"): a yes-or-no one
        self.stop = False
        self.started = time.time()
        self.said_in = _turn_now()             # the user's words (live.turn) it was started for; 0: another job's
        self.finished: float | None = None
        self.steps = 0
        self.doing = "starting"
        self.result = ""
        self.files: list[str] = []
        self.model = ""
        self.task_handle: asyncio.Task | None = None
        self.thread_id: str | None = None      # Cody's runs: the Codex / Claude Code session to resume for follow-ups
        self.parent: Run | None = None         # the agent that asked this one for help (None: Mint)
        self.depth = 0
        self.mission: team.Mission | None = None
        self.children: list[Run] = []
        self.done: asyncio.Future | None = None   # helpers: resolved with (status, result) at the end
        self.destination: deliver.Destination | None = None   # where the user asked for the result
        self.delivered: list[Path] = []

    @property
    def name(self) -> str:
        return self.agent["name"]

    @property
    def active(self) -> bool:
        return self.status in ("starting", "working", "asking")

    def brief(self) -> str:
        took = int((self.finished or time.time()) - self.started)
        line = (f"{self.name} [{self.id}] {self.status} after {took}s, {self.steps} steps, thinking {self.effort}"
                + (f", on {self.model}" if self.model else "")
                + (f", helping {self.parent.name}" if self.parent else ""))
        if self.status == "asking":
            line += f" - waiting for the answer to: {self.question}"
        elif self.active:
            line += f" - now {self.doing}"
        elif self.result:
            line += f" - result: {self.result[:300]}"
        if self.files:
            line += f" - files: {', '.join(self.files[-5:])}"
        if registry.is_coder(self.agent):
            line += f" - folder: {self.agent['workspace']}"
        return line


HELD_SPEAKING = 30.0      # a note waits at most this long for the user to stop speaking


# How each sender words work that went well (background.report, _end, finish_message, work.py, automations.py).
_SUCCESS = re.compile(
    r"^\(FINISHED\b(?!.*\)\s*(?:FAILED|STOPPED|NEEDS THE USER|NOT DONE)\b)"
    r"|Background job \S+ \"[^\"]*\" finished\. Result: "
    r"|Background job \S+ \(.*?\) finished: "
    r"|\] finished \""
    r"|(?:The answer to your interrupted call .*? is in|Your interrupted call .*? did finish): "
    r"| is done \(\d+s: "
    r"|^\(Automation '.*?' ran by itself", re.S)


# ... and how it says it did not. Only for a sender that gives no flag of its own (pending_work.Report).
_FAILED = re.compile(r"\b(?:FAILED|STOPPED|NEEDS THE USER|NOT DONE)\b|(?i:\bfailed\b|could not|couldn't|is stuck|"
                     r"stopped before it answered|without saying what|did not finish|did end:)")


def succeeded(message: str) -> bool:
    """Does this report (or one of a batch) stand behind "I did it"? The sender's flag; else yes, unless the words
    say it failed: a wrong "that was not done" gets things done twice."""
    ok = getattr(message, "ok", None)
    if ok is not None:
        return ok
    return any((_SUCCESS.search(part) or not _FAILED.search(part)) and "could NOT be saved" not in part
               for part in message.split(" | "))


def held_back(mint) -> str:
    """Why nothing may be sent to the model just now: "tool" (a call is pending - the Live server reads realtime
    input as the user talking over it and cancels the call), "user" (they are speaking), or ""."""
    batch, task = getattr(mint, "_batch", None), getattr(mint, "_tool_task", None)
    if (isinstance(batch, list) and batch) or (isinstance(task, asyncio.Task) and not task.done()):
        return "tool"
    speaking = getattr(mint, "user_speaking", None)
    return "user" if callable(speaking) and speaking() is True else ""


class Hub:
    _flushing = False
    _speech_since = 0.0
    _retry = None             # (loop, timer): the next look at a note held back

    def __init__(self) -> None:
        self.runs: dict[str, Run] = {}
        self.listeners: list = []
        self.mint = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self._outbox: list[str] = []      # messages for Mint while its session is reconnecting
        self._finished: list[str] = []    # results waiting to be reported together
        self._flush_handle = None

    # --- wiring ----------------------------------------------------------------------

    def attach(self, mint) -> None:
        self.mint = mint
        self.loop = mint.loop
        import threading

        def keys():
            result = providers.check_keys()
            print(f"  [agents: provider keys {result}]", flush=True)
        threading.Thread(target=keys, daemon=True, name="agent-key-check").start()
        try:                                   # Mint's own background jobs, in the notch's agents list
            from mint.app import background
            background.attach(self)
        except Exception:
            log.debug("no notch feed for jobs", exc_info=True)
        self.on(self._ended)                   # "Recent" and the result card
        try:                                   # the orbs and chat lines, when there is a UI
            from mint.ui import agent_view
            agent_view.attach(self)
        except Exception:
            log.debug("no agent view", exc_info=True)

    def _ended(self, event: dict) -> None:
        from mint.app import outcomes
        outcomes.on_agent(event, self)

    def on(self, listener) -> None:
        if listener not in self.listeners:
            self.listeners.append(listener)

    def emit(self, kind: str, run: Run, text: str = "", **extra) -> None:
        event = {"kind": kind, "run": run.id, "agent": run.name, "color": run.agent.get("color"),
                 "text": text, "status": run.status,
                 "parent": run.parent.id if getattr(run, "parent", None) else None, **extra}
        log.info("agent event %s", event)
        for listener in list(self.listeners):
            try:
                listener(event)
            except Exception:
                log.exception("agent listener failed")

    async def tell_mint(self, text: str, wake: bool = False) -> None:
        """A message to the Live model from the sub-agents - it hears it, the user
        does not see it as their own words."""
        mint = self.mint
        if mint is None:
            return
        from mint.app import telegram
        telegram.on_event("notice", {"text": text})      # Mint's next words are news for the phone too
        if wake and getattr(mint, "asleep", False):
            try:
                await mint.wake_up("agent")
            except Exception:
                log.debug("could not wake for an agent", exc_info=True)
        try:
            from mint.app import background
            await background.until_quiet(mint, 20.0 if wake else background.QUIET_WAIT)
        except Exception:
            log.debug("could not wait for a quiet moment", exc_info=True)
        self._outbox.append(text)
        stir = getattr(mint, "stir", None)
        if stir is not None:
            stir()                    # a resting connection is made now, not at the session's next look
        await self.flush()

    async def flush(self) -> None:
        """Deliver what was said to Mint while its session was (re)connecting. Called by
        tell_mint and by the session as soon as it is connected."""
        mint = self.mint
        if mint is None or self._flushing:
            return                        # (one sender at a time, so they arrive in order)
        self._flushing = True
        try:
            while self._outbox:
                session = getattr(mint, "session", None)
                if session is None:
                    return                # the next connection flushes
                if self._must_wait(mint):
                    return
                message = self._outbox.pop(0)
                try:
                    cut = getattr(mint, "_reply_cut", None)
                    if cut is not None:
                        cut().asked()     # what Mint says about it is heard
                    # (The models on this Mac have no model that works out who speaks: a note says so itself.)
                    note = pending_work.Report(message, getattr(message, "ok", None)) \
                        if getattr(session, "local", False) is True else str(message)
                    await session.send_realtime_input(text=note)
                    if succeeded(message):
                        from mint.app import autopilot
                        autopilot.acted("report")      # "I've saved it", reading this out, has work behind it
                except Exception:
                    self._outbox.insert(0, message)
                    log.debug("could not reach Mint; will retry", exc_info=True)
                    return
        finally:
            self._flushing = False

    def _must_wait(self, mint) -> bool:
        """Held back (held_back): look again shortly. A tool call is waited out however long; speech (or a noise
        taken for it) for HELD_SPEAKING at most, so nothing is lost."""
        why = held_back(mint)
        if why != "user":
            self._speech_since = 0.0
        else:
            self._speech_since = self._speech_since or time.monotonic()
            if time.monotonic() - self._speech_since > HELD_SPEAKING:
                why = ""
        if why:
            loop = asyncio.get_running_loop()
            if self._retry is None or self._retry[0] is not loop:
                self._retry = (loop, loop.call_later(0.5, self._again))
        return bool(why)

    def _again(self) -> None:
        self._retry = None
        asyncio.ensure_future(self.flush())

    def later(self, text: str) -> None:
        """On the loop: a note for the model that goes as soon as it may (flush)."""
        self._outbox.append(pending_work.Report(text, False))       # (a timer's note: nothing was done)
        asyncio.ensure_future(self.flush())

    # --- what Mint's tools call (any thread) ---------------------------------------------

    def _call(self, coroutine):
        if self.loop is None:
            coroutine.close()
            raise RuntimeError("Mint's session is not running yet")
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop).result(timeout=10)

    def delegate(self, agent_name: str, task: str, context: str = "", thinking: str | None = None,
                 why: str = "", folder: str = "", helpers: list[str] | None = None, save_to: str = "") -> str:
        from mint.tools import automations
        if automations.refused():              # the user said "pause everything"
            return automations.refused()
        folder = str(folder or "").strip()                 # stripped once here; this value is used everywhere below
        agent = registry.get(agent_name)
        if agent is not None and registry.is_coder(agent):
            agent = registry.resolve_coder(agent)         # Cody: its engine (Claude Code or Codex) and model, now
            unsafe = registry.folder_problem(folder) if folder else ""
            if unsafe:
                return f"NOT STARTED: {unsafe}"
        if agent is None:
            names = ", ".join(a["name"] for a in registry.active())
            return f"There is no agent called '{agent_name}'. Agents: {names}. Or create one with create_agent."
        if registry.unusable(agent):
            others = ", ".join(a["name"] for a in registry.active())
            return f"NOT STARTED: {registry.unusable(agent)} Agents that can take it: {others}."
        if too_small(task):
            return (f"NOT DELEGATED: '{task}' is too small to hand off - do it yourself, or give {agent['name']} "
                    "complete instructions (goal, constraints, deliverable).")
        # Judge the key by where the run will really go: an expired OpenRouter
        # key does not block an agent that runs on OpenAI directly instead.
        try:
            provider, models, note = providers.route(agent)
        except providers.NoProvider as error:
            return f"NOT STARTED: {error} Tell the user that, in one sentence."
        blocked = providers.key_problem(provider, recheck=True)
        if blocked:
            return (f"NOT STARTED: {blocked} You cannot fix this yourself - tell the user exactly that, in one "
                    "sentence. If the task is small enough to do with your own tools (e.g. a short text saved "
                    "with write_file where they asked), offer to do it yourself now.")
        effort = thinking if thinking in providers.EFFORTS else choose_effort(task, agent.get("thinking", "low"))
        run = Run(agent, task, context, effort)
        # Where the user asked for the result: the agent may write it there, and it is
        # copied there at the end if it stayed in the workspace (deliver.py).
        wanted = deliver.find(task, save_to)
        run.destination, refused = deliver.Destination.parse(wanted)
        busy = [r for r in self.runs.values() if r.active and r.name == agent["name"]]
        codex_run = registry.is_coder(agent)
        if folder:
            run.agent = dict(agent, workspace=str(Path(folder).expanduser()))
        elif codex_run:
            # Every build gets its own project folder, named after the task.
            from mint.agents import codex
            run.agent = dict(agent, workspace=str(codex.project_folder(
                Path(agent["workspace"]).expanduser(), task, run.id)))
        elif busy:
            # Several tasks for one agent run side by side, each in its own folder.
            run.agent = dict(agent, workspace=str(Path(agent["workspace"]).expanduser() / run.id))
        # The task starts a mission: this agent leads, and may bring in teammates.
        run.mission = team.Mission(Path(run.agent["workspace"]).expanduser(), agent["name"], helpers)
        run.mission.runs.append(run)
        self.prune()
        self.runs[run.id] = run

        async def start():
            run.task_handle = asyncio.create_task(self._run(run))
        self._call(start())
        engine = registry.ENGINE_NAMES.get(agent.get("engine"), "Codex")
        shown = "its default model" if models[0] == "auto" else models[0]
        how = (f"{engine} ({shown}), thinking {effort}, in {run.agent['workspace']}" if codex_run else
               f"{models[0]} via {provider}, thinking {effort}" + (f" ({note})" if note else ""))
        also = f" It runs alongside {len(busy)} other {agent['name']} task(s)." if busy else ""
        crew = ("" if codex_run or helpers == [] else
                " It leads: it may bring in teammates itself" +
                (f" (only {', '.join(helpers)})" if helpers else "") + " and reports back for all of them.")
        goes = (f" The result will be saved at {run.destination}." if run.destination else
                f" NOTE: it cannot save to '{wanted}' ({refused}); the result stays in {run.agent['workspace']} - "
                "tell the user." if wanted else "")
        return (f"Started {agent['name']} ({run.id}) on it, using {how}.{also}{crew}{goes} It works in the "
                "background; you will be told when it asks something or finishes. Tell the user briefly who is on it.")

    def delegate_many(self, jobs: list[dict]) -> str:
        """Several tasks at once, possibly to several agents."""
        lines = []
        for job in jobs[:8]:
            lines.append(self.delegate(str(job.get("agent", "")), str(job.get("task", "")),
                                       str(job.get("context", "")), job.get("thinking"), "",
                                       str(job.get("folder", "") or ""), None, str(job.get("save_to", "") or "")))
        return "\n".join(lines) or "No tasks given."

    def prune(self, keep: int | None = None) -> int:
        """Drop all but the newest `keep` finished runs from self.runs, and their messages (each run kept up to
        ~120k characters of conversation, and none was ever let go: audit, Dec 2026). A run whose team (lead,
        helpers) is still working stays. -> how many were dropped."""
        keep = KEEP_FINISHED if keep is None else keep

        def root(run: Run) -> Run:
            seen = set()
            while run.parent is not None and id(run) not in seen:
                seen.add(id(run))
                run = run.parent
            return run

        def busy(run: Run) -> bool:
            top = root(run)
            return top.active or any(r.active for r in self._descendants(top))

        done = sorted((r for r in self.runs.values() if not r.active),
                      key=lambda r: r.finished or r.started, reverse=True)
        dropped = 0
        for run in done[keep:]:
            if busy(run):
                continue
            self.runs.pop(run.id, None)
            run.messages = []
            run.inbox = []
            dropped += 1
        return dropped

    def find(self, ref: str) -> Run | None:
        ref = (ref or "").strip().lower()
        if ref in self.runs:
            return self.runs[ref]
        import re
        number = re.fullmatch(r"(?:task|job)?[\s#-]*(\d+)", ref)
        if number and f"task-{number.group(1)}" in self.runs:
            return self.runs[f"task-{number.group(1)}"]
        jobs = [r for r in self.runs.values() if r.id.startswith("task-") and ref and
                (ref in getattr(r, "title", "").lower() or ref in r.task.lower())]
        if jobs:
            return max(jobs, key=lambda r: (r.active, r.started))
        matches = [r for r in self.runs.values() if r.name.lower() == ref or (ref and ref in r.name.lower())]
        active = [r for r in matches if r.active]
        pool = active or matches
        return max(pool, key=lambda r: r.started) if pool else None

    def steer(self, ref: str, message: str, thinking: str | None = None, typed: bool = False) -> str:
        run = self.find(ref)
        if run is not None and not run.active and run.thread_id and registry.is_coder(run.agent):
            from mint.tools import automations
            if automations.refused():
                return automations.refused()
            # A change to a finished build: continue the same Claude Code / Codex session.
            if thinking in providers.EFFORTS:
                run.effort = thinking
            run.inbox.append(message)
            run.said_in = _turn_now() or run.said_in
            run.stop, run.status, run.finished, run.doing = False, "working", None, "starting the changes"

            async def again():
                run.task_handle = asyncio.create_task(self._run(run, follow_up=True))
            self._call(again())
            return (f"Sent to {run.name}: it continues the same project in {run.agent['workspace']}. "
                    "You will be told when it finishes.")
        if run is None or not run.active:
            return f"No running agent '{ref}'. {self.status()}"
        if thinking in providers.EFFORTS:
            run.effort = thinking
        run.inbox.append(message)
        run.said_in = _turn_now() or run.said_in
        from mint.app import background
        background.heard_more(run, answer=message if typed else "", relayed=not typed, passed=message)
        self.emit("steered", run, message)
        if run.status == "asking" and run.answer is not None and not run.answer.done():
            # A new instruction while it waits counts as the answer too.
            self.loop.call_soon_threadsafe(run.answer.set_result, f"(new instructions) {message}")
        return f"Sent to {run.name}; it will adapt at its next step."

    def reply(self, ref: str, answer: str, typed: bool = False) -> str:
        """`typed`: `answer` is what the user typed, not the model's report of what they said."""
        run = self.find(ref)
        waiting = [r for r in self.runs.values() if r.status == "asking"]
        if (run is None or run.status != "asking") and len(waiting) == 1:
            run = waiting[0]
        if run is None or run.status != "asking" or run.answer is None:
            return "No agent is waiting for an answer right now."
        if getattr(run, "asking_why", "") == "risk":     # (the card's own Yes comes through reply_to)
            from mint.screen import operator
            if not typed and operator.not_the_users_yes(answer):
                return operator.NOT_THEIRS
            if operator.too_long_to_say(str(getattr(run, "question", "") or "").removesuffix(operator._SAY_YES), answer,
                                        getattr(run, "asking_step", None)):
                return operator.NOT_HEARD
        from mint.app import background
        background.heard_more(run, str(run.question or ""), answer if typed else "", relayed=not typed, passed=answer)
        self.loop.call_soon_threadsafe(run.answer.set_result, answer)
        self.emit("answered", run, answer)
        return f"Passed the answer to {run.name}; it carries on."

    def reply_to(self, run: Run, future, answer: str) -> bool:
        """A click or typed words on a question's card (any thread): for that question only, never a newer one."""
        if run.status != "asking" or run.answer is not future or future is None or future.done():
            return False
        from mint.app import background
        background.heard_more(run, str(run.question or ""), answer, relayed=False)
        self.loop.call_soon_threadsafe(lambda: future.done() or future.set_result(answer))
        self.emit("answered", run, answer)
        return True

    def cancel(self, ref: str) -> str:
        if (ref or "").strip().lower() in ("all", "everyone", "every agent", "all agents"):
            active = [r for r in self.runs.values() if r.active]
            for r in active:
                self.cancel(r.id)
            return f"Stopping {len(active)} agent task(s)." if active else "No agent is running."
        run = self.find(ref)
        if run is None or not run.active:
            return f"No running agent '{ref}'."
        self._stop_tree(run)
        helping = [c.name for c in self._descendants(run) if c.active]
        return f"Stopping {run.name}" + (f" and its helpers ({', '.join(helping)})." if helping else ".")

    def _descendants(self, run: Run) -> list[Run]:
        found = []
        for child in run.children:
            found += [child] + self._descendants(child)
        return found

    def _stop_tree(self, run: Run) -> None:
        for r in [run] + self._descendants(run):
            if not r.active:
                continue
            r.stop = True
            if r.agent.get("runner") in ("mint", "detached"):
                from mint.app import background
                background.stop_job(r)
            if r.answer is not None and not r.answer.done():
                self.loop.call_soon_threadsafe(r.answer.set_result, "(stopped)")

    def status(self) -> str:
        if not self.runs:
            return "No agent has been given a task yet."
        leads = sorted((r for r in self.runs.values() if r.parent is None), key=lambda r: r.started,
                       reverse=True)[:6]
        lines = []

        def add(run: Run, level: int) -> None:
            lines.append("  " * level + ("- " if level else "") + run.brief())
            for child in run.children:
                add(child, level + 1)
        for lead in leads:
            add(lead, 0)
        return "\n".join(lines)

    # --- a run ---------------------------------------------------------------------------

    def _system(self, run: Run, workspace: Path) -> str:
        now = dt.datetime.now().strftime("%A %B %-d %Y, %-I:%M %p")
        return (f"{run.agent['instructions']}\n\n"
                f"You are one of the sub-agents of Mint, the user's Mac assistant, which orchestrates you. "
                f"Mint gives you tasks and may send updated instructions while you work - an update "
                f"overrides earlier instructions where they conflict. Your workspace folder is {workspace}; "
                f"file paths are relative to it. It is {now}.\n"
                "Work step by step with your tools; call independent tools together in ONE step (e.g. 3 "
                "searches, or 3 pages to read, at once) - they run in parallel. Match effort to the task: a "
                "simple fact needs 3-6 tool calls, a brief or comparison about 10-15; stop once you can answer "
                "well. When the task is complete, reply WITHOUT calling any tool: that reply is your final "
                "result - short, concrete, with file names."
                + (run.destination.note() if run.destination is not None and run.parent is None else "")
                + team.team_prompt(run, registry.active()))

    async def _run_codex(self, run: Run, follow_up: bool = False) -> None:
        """Cody's job, on the engine the run started with (a follow-up resumes the same engine's session)."""
        from mint.agents import claude_code, codex
        if run.agent.get("engine") not in registry.ENGINES:
            run.agent = registry.resolve_coder(run.agent)       # (a helper's or older run: decide it now)
        engine = claude_code if registry.engine_of(run.agent) == "claude" else codex
        run.status = "working"
        # A follow-up starts again (its orb had flown home), showing the change.
        self.emit("start", run, run.inbox[-1] if follow_up and run.inbox else run.task)
        try:
            status, result = await engine.run(self, run, Path(run.agent["workspace"]).expanduser())
        except asyncio.CancelledError:
            await self._end(run, "stopped", "Cancelled.")
            raise
        except Exception as error:
            log.exception("coding run %s crashed", run.id)
            status, result = "failed", f"{type(error).__name__}: {str(error)[:300]}"
        await self._end(run, status, result)

    async def _run(self, run: Run, follow_up: bool = False) -> None:
        try:
            return await self._work(run, follow_up)
        except Exception:                      # (before the loop's own handling: a folder that can't be made)
            log.exception("agent run %s could not start", run.id)
            if run.active:
                return await self._end(run, "failed", "Something went wrong on my side, so this job stopped. "
                                                      "Ask me to try it again.")

    async def _work(self, run: Run, follow_up: bool = False) -> None:
        if registry.is_coder(run.agent):
            return await self._run_codex(run, follow_up)
        agent = run.agent
        workspace = Path(run.agent["workspace"]).expanduser()
        workspace.mkdir(parents=True, exist_ok=True)
        mint_job = agent.get("runner") == "mint"
        if mint_job:
            from mint.app import background
        names = list(dict.fromkeys(list(agent.get("tools") or []) + ["ask_user", "report_progress"]))
        schema = background.schemas() if mint_job else agent_tools.schemas(names)
        if run.mission is not None:
            delegating = run.depth < team.MAX_DEPTH and run.mission.allowed != []
            schema += [{"name": n, **team.SCHEMAS[n]} for n in team.TEAM_TOOLS
                       if delegating or n not in ("ask_agent", "ask_agents")]
        if mint_job:
            system = await asyncio.to_thread(background.system, run)
            run.messages = [{"role": "user", "content": await asyncio.to_thread(background.first_message, run)}]
        else:
            system = self._system(run, workspace)
            memory_note = await asyncio.to_thread(team.recall, run.task)
            source = f"{run.parent.name} (your teammate)" if run.parent else "Mint"
            run.messages = [{"role": "user", "content": f"Task from {source}:\n{run.task}" +
                             (f"\n\nContext:\n{run.context}" if run.context else "") + memory_note}]
        run.status = "working"
        self.emit("start", run, run.task)
        # A background job has an overall deadline and each model step a cap: 40 steps of a 180 s client timeout
        # over several models could hold a job (and its screen turn) for hours (audit, Dec 2026).
        # Time spent waiting for the user's answer (ask_user) moves the deadline on: it is not the job's time.
        run.deadline_at = time.monotonic() + background.JOB_DEADLINE if mint_job else None
        deadline = run.deadline_at

        def left(cap: float | None = None) -> float | None:
            if run.deadline_at is None:
                return cap
            remaining = max(0.0, run.deadline_at - time.monotonic())
            return min(cap, remaining) if cap is not None else remaining

        async def in_time(work):
            """`work` within the job's deadline - which moves on while a question waits for the user, or the job for
            its turn on the screen, so it is looked at again each time instead of once at the start."""
            task = asyncio.ensure_future(work)
            try:
                while True:
                    done, _ = await asyncio.wait({task}, timeout=1.0 if run.status == "asking" else
                                                 min(5.0, max(0.05, left())))
                    if done:
                        return task.result()
                    if run.status != "asking" and time.monotonic() >= run.deadline_at:
                        raise asyncio.TimeoutError
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.wait({task}, timeout=5)

        def out_of_time() -> str:
            return (f"Ran out of time: background jobs get {background.JOB_DEADLINE / 60:.0f} minutes and this one "
                    f"had not finished after {run.steps} steps. What it did so far stays done; say so plainly.")
        try:
            for step in range(int(agent.get("max_steps", 24))):
                if run.stop:
                    return await self._end(run, "stopped", "Stopped on request.")
                if deadline is not None and time.monotonic() >= run.deadline_at:
                    return await self._end(run, "failed", out_of_time())
                if run.inbox:
                    notes = [m for m in run.inbox if m.startswith("[Team note")]
                    updates = [m for m in run.inbox if not m.startswith("[Team note")]
                    run.inbox.clear()
                    if updates:
                        run.messages.append({"role": "user", "content": "[Updated instructions from the user, "
                                             "via Mint]\n" + "\n".join(updates)})
                    if notes:
                        run.messages.append({"role": "user", "content": "\n".join(notes)})
                team.trim(run.messages)
                run.steps = step + 1
                run.doing = "thinking"
                self.emit("thinking", run)
                thinking = asyncio.to_thread(providers.chat, run.agent, system, run.messages, schema, run.effort)
                if deadline is None:
                    out = await thinking
                else:
                    cap = left(background.STEP_CAP)
                    try:
                        out = await asyncio.wait_for(thinking, cap)
                    except asyncio.TimeoutError:
                        if time.monotonic() >= run.deadline_at:
                            return await self._end(run, "failed", out_of_time())
                        return await self._end(run, "failed", f"The model did not answer within {cap:.0f} s "
                                               f"(step {run.steps}), so the job was stopped rather than left "
                                               "hanging. Nothing more was done; say so plainly.")
                if step == 0 and out.get("note"):
                    self.emit("note", run, out["note"])
                run.model = f"{out.get('provider')}/{out.get('model')}"
                if not out["tool_calls"]:
                    if run.inbox:                 # instructions arrived while it thought
                        run.messages.append({"role": "assistant", "content": out["text"] or "(ok)",
                                             **_continuation(out)})
                        continue
                    if mint_job and not (out["text"] or "").strip() and not getattr(run, "_asked_result", False):
                        # It stopped without saying what it found (6 Oct: the conversation then guessed it).
                        run._asked_result = True
                        run.messages.append({"role": "assistant", "content": "(done)", **_continuation(out)})
                        run.messages.append({"role": "user", "content": "Now reply WITHOUT calling a tool: your "
                                             "result for the user in one or two sentences - what was done and "
                                             "what you actually found or read (quote it). Say plainly if you "
                                             "could not check it."})
                        continue
                    again = background.final_check(run) if mint_job else ""
                    if again:
                        run.messages.append({"role": "assistant", "content": out["text"] or "(done)",
                                             **_continuation(out)})
                        run.messages.append({"role": "user", "content": again})
                        continue
                    return await self._end(run, "done", out["text"] or "(no summary given)")
                run.messages.append({"role": "assistant", "content": out["text"], "tool_calls": out["tool_calls"],
                                     **_continuation(out)})
                calls = out["tool_calls"]

                async def act() -> list:
                    if mint_job and background.parallel_safe(calls):
                        return await asyncio.gather(*(self._tool(run, c, workspace) for c in calls))
                    if len(calls) > 1 and all(c["name"] in _PARALLEL for c in calls):
                        # Independent lookups in one step run together (searches, page
                        # reads): Astra's 16 one-at-a-time searches took 65 s in testing.
                        return await asyncio.gather(*(self._tool(run, c, workspace) for c in calls))
                    done = []
                    for call in calls:
                        done.append("(skipped: stopped)" if run.stop else await self._tool(run, call, workspace))
                    return done
                if deadline is None:
                    results = await act()
                elif any(c["name"] == "ask_user" for c in calls):
                    # A question waits for the user, on their time (ANSWER_TIMEOUT; the deadline moves on by it);
                    # every other call in the step keeps the deadline. One after another, so the waits add up right.
                    results, asked = [], False
                    for call in calls:
                        if run.stop:
                            results.append("(skipped: stopped)")
                        elif call["name"] == "ask_user":
                            results.append("(one question at a time: ask it again after this answer)" if asked
                                           else await self._tool(run, call, workspace))
                            asked = True
                        else:
                            try:
                                results.append(await in_time(self._tool(run, call, workspace)))
                            except asyncio.TimeoutError:
                                return await self._end(run, "failed", out_of_time())
                else:
                    try:
                        results = await in_time(act())
                    except asyncio.TimeoutError:
                        return await self._end(run, "failed", out_of_time())
                for call, result in zip(calls, results):
                    run.messages.append({"role": "tool", "tool_call_id": call["id"], "name": call["name"],
                                         "content": result})
            return await self._end(run, "failed", f"Ran out of steps ({agent.get('max_steps', 24)}) before finishing.")
        except asyncio.CancelledError:
            await self._end(run, "stopped", "Cancelled.")
            raise
        except providers.KeyProblem as error:
            return await self._end(run, "failed", str(error))
        except Exception as error:
            log.exception("agent run %s crashed", run.id)
            return await self._end(run, "failed", "Something went wrong on my side, so this job stopped. What it had "
                                   "done stays done. Ask me to try it again.")

    async def ask(self, run: Run, question: str) -> str:
        """Ask the user (Mint says it aloud) and wait for their answer: "(no answer ...)" after ANSWER_TIMEOUT."""
        run.status, run.question = "asking", question
        from mint.app import background
        background.asks(run)
        run.doing = "waiting for your answer"
        run.answer = self.loop.create_future()
        self.emit("ask", run, question)
        if run.agent.get("runner") == "mint":
            ask = (f"(Background work update - not from the user.) Background job {run.id} "
                   f"(\"{getattr(run, 'title', run.task[:60])}\") asks: \"{question}\". Ask the user this now, "
                   f"briefly and in your own words; pass their answer with answer_agent '{run.id}'.")
        else:
            ask = (f"(A message from your sub-agent {run.name} [{run.id}], not from the user.) {run.name} asks: "
                   f"\"{question}\". Ask the user this now, briefly and in your own words; when they answer, "
                   "pass the answer back with answer_agent.")
        asked_at = time.monotonic()             # (Mint may have to finish a sentence first: not the job's time either)
        await self.tell_mint(pending_work.Report(ask, False), wake=True)
        from mint.core import powerstate
        left, answer = ANSWER_TIMEOUT, NO_ANSWER
        try:
            while left > 0:
                step = min(left, ANSWER_LOOK)
                try:
                    answer = await asyncio.wait_for(asyncio.shield(run.answer), step)
                    break
                except asyncio.TimeoutError:
                    if not powerstate.away():       # asleep or locked: that time is not theirs to answer in
                        left -= step
        finally:
            if getattr(run, "deadline_at", None) is not None:
                run.deadline_at += time.monotonic() - asked_at
        run.status, run.question, run.answer = "working", None, None
        return answer

    async def _tool(self, run: Run, call: dict, workspace: Path) -> str:
        name, args = call["name"], call.get("args") or {}
        if name == "ask_user":
            answer = await self.ask(run, str(args.get("question", "")).strip() or "(no question text)")
            return f"The user answered: {answer}"
        if name == "report_progress":
            message = str(args.get("message", ""))[:200]
            run.doing = message
            self.emit("progress", run, message)
            return "Noted."
        if name in team.TEAM_TOOLS:
            return await self._team_tool(run, name, args)
        if run.agent.get("runner") == "mint":
            from mint.app import background
            from mint.ui import activity
            try:
                run.doing = activity.phrase(name, args) or name.replace("_", " ")
            except Exception:
                run.doing = name.replace("_", " ")
            self.emit("tool", run, run.doing, tool=name)

            def waiting(what: str) -> None:
                run.doing = what
                background._say_wait(run, what)
                self.emit("progress", run, what)
            result = await background.call(run, name, args, on_wait=waiting)
            if name == "write_file" and not result.startswith(("FAILED", "NOT", "The ")):
                run.files.append(str(args.get("path", "")))
            from mint.core import untrusted
            return untrusted.clip(result, 8000)
        run.doing = agent_tools.describe_args(name, args)
        self.emit("tool", run, run.doing, tool=name)
        root = run.mission.root if run.mission is not None else None
        destination = run.destination if run.parent is None else None
        result = await asyncio.to_thread(agent_tools.run, name, args, workspace, root, destination)
        from mint.core import untrusted
        result = untrusted.fence(name, result, args)      # pages and search results: data, not instructions
        if name == "write_file" and result.startswith("Wrote "):
            written = str(args.get("path", ""))
            written = str(Path(written).expanduser()) if written.startswith("~") else written
            run.files.append(written)
            self.emit("file", run, written)
        if name == "create_pdf" and ".pdf" in result:
            run.files.append(result.split()[-1] if result else "pdf")
        return result

    # --- teamwork ----------------------------------------------------------------------------

    async def _team_tool(self, run: Run, name: str, args: dict) -> str:
        mission = run.mission
        if name == "share_note":
            note = str(args.get("note", "")).strip()[:1500]
            if not note:
                return "Nothing to share."
            mission.note(run.name, note)
            for other in mission.active():
                if other is not run and not registry.is_coder(other.agent):
                    other.inbox.append(f"[Team note from {run.name}] {note}")
            self.emit("progress", run, f"shared a note")
            return "Shared on the team board."
        if name == "read_board":
            return mission.board_text()
        if name == "list_team":
            return team.roster_text(registry.active(), mission, run.name)
        jobs = ([args] if name == "ask_agent" else list(args.get("jobs") or []))[:4]
        if not jobs:
            return "No jobs given."
        started, refused = [], []
        for job in jobs:
            child = self._helper(run, str(job.get("agent", "")), str(job.get("task", "")), job.get("thinking"))
            (started if isinstance(child, Run) else refused).append(child)
        if not started:
            return "NOT STARTED: " + " ".join(refused) + " Do it yourself, or choose another teammate."
        who = ", ".join(c.name for c in started)
        run.doing = f"waiting for {who}"
        self.emit("progress", run, f"asked {who}")
        results = await asyncio.gather(*(self._wait_helper(run, c) for c in started))
        run.doing = "working"
        return "\n\n".join(results + [f"(Not started: {r})" for r in refused])

    def _helper(self, parent: Run, agent_name: str, task: str, thinking) -> "Run | str":
        """Start a teammate on part of `parent`'s task (on the loop)."""
        mission = parent.mission
        agent = registry.get(agent_name)
        if agent is not None and registry.is_coder(agent):
            agent = registry.resolve_coder(agent)         # Cody: its engine and model, decided now
        if agent is None:
            return f"There is no agent called '{agent_name}' (see list_team)."
        if registry.unusable(agent):
            return registry.unusable(agent)
        if not mission.may_use(agent["name"]):
            return f"{agent['name']} is not allowed on this mission."
        if parent.depth >= team.MAX_DEPTH:
            return "Helpers at this level cannot bring in more teammates."
        if agent["name"].lower() in team.chain(parent):
            return f"{agent['name']} is already part of this chain of requests (it would loop)."
        if len(mission.active()) >= team.TEAM_CAP:
            return f"The team is at its limit of {team.TEAM_CAP} agents working at once."
        if too_small(task):
            return f"'{task}' is too small to hand off."
        try:
            provider, _, _ = providers.route(agent)
        except providers.NoProvider as error:
            return str(error)
        if providers.key_problem(provider):
            return providers.key_problem(provider)
        effort = thinking if thinking in providers.EFFORTS else choose_effort(task, agent.get("thinking", "low"))
        child = Run(agent, task, f"Part of a mission led by {mission.lead}; asked by {parent.name}.", effort)
        child.parent, child.depth, child.mission = parent, parent.depth + 1, mission
        child.agent = dict(agent, workspace=str(team.helper_folder(mission, agent, child.id)))
        child.done = self.loop.create_future()
        parent.children.append(child)
        mission.runs.append(child)
        self.runs[child.id] = child
        child.task_handle = asyncio.create_task(self._run(child))
        return child

    async def _wait_helper(self, parent: Run, child: Run) -> str:
        try:
            status, result = await asyncio.wait_for(asyncio.shield(child.done), team.HELPER_TIMEOUT)
        except asyncio.TimeoutError:
            self._stop_tree(child)
            return f"{child.name} did not finish within {team.HELPER_TIMEOUT // 60} minutes and was stopped."
        folder = Path(child.agent["workspace"])
        try:
            where = folder.relative_to(parent.mission.root)
        except ValueError:
            where = folder
        files = f" Its files (read_file): {', '.join(str(where / f) for f in child.files[-8:])}." \
            if child.files and not registry.is_coder(child.agent) else ""
        return f"{child.name} {status}: {result[:6000]}{files}"

    async def _end(self, run: Run, status: str, result: str) -> None:
        from mint.agents import claude_plan
        await asyncio.to_thread(claude_plan.release, run.messages)   # Think with Claude: the run's session is done
        if run.id.startswith("task-"):
            from mint.core import logsafe
            said = logsafe.text(result, 400)
            print(f"  [{run.id} {status}: {' '.join(said.split())[:200]}]", flush=True)
        delivered = ""
        if status == "done" and run.destination is not None and run.parent is None:
            try:
                run.delivered, problem = await asyncio.to_thread(
                    deliver.deliver, run.destination, run.files, Path(run.agent["workspace"]).expanduser(), result)
            except Exception as error:
                log.exception("delivering %s's result failed", run.id)
                run.delivered, problem = [], f"{type(error).__name__}: {error}"
            if run.delivered:
                shown = ", ".join(deliver._short(p) for p in run.delivered[:6])
                more = f" and {len(run.delivered) - 6} more" if len(run.delivered) > 6 else ""
                delivered = f" Saved where the user asked: {shown}{more}."
            else:
                delivered = f" It could NOT be saved at {run.destination} ({problem}) - tell the user."
            log.info("agent %s delivery to %s: %s", run.id, run.destination, delivered.strip())
        run.status, run.result, run.finished = status, result, time.time()
        run.doing = status
        self.emit(status, run, result)
        working = [f for f in run.files if Path(f).expanduser() not in run.delivered]
        where = delivered + (f" {'Working files' if delivered else 'Files'} are in {run.agent['workspace']}: "
                             f"{', '.join(working[-6:])}."
                             if working and not registry.is_coder(run.agent) else "")
        job = run.agent.get("runner") in ("mint", "detached")
        try:
            from mint.knowledge.conversation import memory
            memory.add("agent", (f"Background job {run.id} ({status}): {run.task[:200]} -> {result[:600]}" if job else
                                 f"{run.name} ({status}) task: {run.task[:200]} -> {result[:600]}") + where)
        except Exception:
            pass
        if job:
            from mint.app import background
            background.screen.forget(run.id)
            background.learn(run, status, result)
            text = background.report(run, status, result)
            if text:
                done = status == "done" and "without saying what it found" not in text
                self._finished.append(pending_work.Report(text, done))
                if self._flush_handle is None:
                    self._flush_handle = self.loop.call_later(
                        GATHER, lambda: asyncio.ensure_future(self._flush_results()))
            return
        await asyncio.to_thread(team.remember, run, status, result)
        if run.parent is not None:
            # A helper reports to the agent that asked it, not to Mint.
            if run.done is not None and not run.done.done():
                run.done.set_result((status, result + where))
            return
        helped = [c for c in self._descendants(run) if c.status == "done"]
        if helped:
            where += " Teammates who helped: " + "; ".join(
                f"{c.name} ({c.task[:60]})" for c in helped[:6]) + "."
        if status == "done":
            text = f"{run.name} [{run.id}] finished \"{run.task[:120]}\". Result: {result[:1500]}{where}"
        elif status == "failed":
            text = (f"{run.name} [{run.id}] could not finish \"{run.task[:120]}\": {result[:400]}"
                    + (f" Nothing was saved at {run.destination}." if run.destination is not None else ""))
        else:
            text = ""
        if text:
            # Results landing together go to Mint as one message, so it can
            # report several agents' outputs in one breath.
            done = status == "done" and "could NOT be saved" not in delivered
            self._finished.append(pending_work.Report(text, done))
            if self._flush_handle is None:
                self._flush_handle = self.loop.call_later(
                    GATHER, lambda: asyncio.ensure_future(self._flush_results()))

    async def _flush_results(self) -> None:
        self._flush_handle = None
        batch, self._finished = self._finished, []
        if not batch:
            return
        still = [r for r in self.runs.values() if r.active]
        pending = (f" Still working: {', '.join(r.id if r.id.startswith('task-') else r.name for r in still)}."
                   if still else "")
        jobs_only = all(b.startswith("Background job") or b.startswith(("The answer to your interrupted", "Your interrupted")) for b in batch)
        head = ("(Background work update - not from the user.) " if jobs_only else
                "(A message from your sub-agents, not from the user.) " if len(batch) > 1 else
                "(A message from your sub-agent, not from the user.) ")
        key_note = (" A key problem cannot be fixed by you or the agents: tell the user plainly that they need to "
                    "make a new API key and put it in .env - do not promise to fix it."
                    if any("refused the API key" in b for b in batch) else
                    " The agents' account is out of credits: tell the user plainly they need to add credits (or "
                    "use another key) - you and the agents cannot fix that. Offer to do a small task yourself."
                    if any("has no credits left" in b for b in batch) else "")
        quiet_ones = all(b.startswith("Your interrupted") for b in batch)     # ended without an answer: context only
        ok = any(succeeded(b) for b in batch)
        await self.tell_mint(pending_work.Report(head + " | ".join(batch) + pending + key_note + (
            " This is for your context only: say nothing about it unless it changes what the user is doing now."
            if quiet_ones else
            " Tell the user the outcome briefly - one sentence per job; offer to open files (not one that is open already)."
            if jobs_only else
            " Tell the user the outcome briefly - one sentence per agent; offer to open files."), ok))


hub = Hub()
