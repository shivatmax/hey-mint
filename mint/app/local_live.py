# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint without Gemini: everything a Live connection does, done on this Mac.

session.py talks to Gemini through one object: audio, text and tool results go in; the words it heard, tool calls,
words and sound come out. LocalLive is that object made of parts that run here:

    microphone -> end of speech (turns.Endpoint) -> words (local_speech) -> one action (local_brain + local_actions)
               -> Mint's own tool, run by session.py like any other -> what to say -> sound (local_voice)

So the notch, the guard, the history, stop and undo are the ones Mint has always had. Nothing is sent anywhere by
this; the tools that look something up still go to the web.

Each part is loaded for a request and let go when it has been quiet, so between requests this takes no memory.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import math
import re
import time
from types import SimpleNamespace

from mint.app import local_actions, local_again
from mint.voice import listening, turns

log = logging.getLogger("mint.app.local_live")

MODEL = "local"
LONGEST = 45.0           # s of speech in one request
LEAD = 0.35              # s kept from before the first loud frame: a word's soft beginning
SILENT = 2.0             # s without a sound from the microphone: it was switched off, nobody is in the middle of a word
REMEMBER = 5200          # characters of conversation the model reads again; past this only the last of it stays
KEEP = 4                 # messages kept then
RESULT = 2400            # characters of a tool's result the model reads
TOOL_WAIT = 900.0
HOLD = 5.0               # s something to be done waits for the words being said meanwhile
KNOCK = 0.6              # s after a sound over Mint's voice in which the first word would have been noticed
PATIENCE = 4.0           # s an answer waits for talk in the room to pause: then it is said over it
AHEAD = 0.8              # s before a sentence is over: the next one is handed over
RATE_OUT = 24000         # samples a second of what it says (local_voice.RATE)
PIECE = 4800             # bytes of sound in one piece (0.1 s): an interruption cuts between two of them

_NOTE = re.compile(r"^\s*[(\[]\s*Mint note\b", re.I)          # corrections written for a model with all the tools
# ... but these tell how the call they asked for went.
_CALL = re.compile(r"^\W*Mint note - not the user: (?:the Google Meet the user asked for: |the user just joined your Google Meet)")
_SYSTEM = re.compile(r"^\s*[(\[]")                              # a timer rang, a job reported: to be told to the user
# What session.py and the harness put under a result for a big model: how-tos, what is in front, the user's words.
_ADDED = re.compile(r"\n\s*(?:\(Mint note\b|\[(?:Mint note|Context for|Now in front|The user's|Before that|Saved skills))")
_SENDER = re.compile(r"^\s*\((?:Mint's [^()]{1,60}, not the user\b[^()]*|Meeting notes)\)\s*")
_TELL_THEM = re.compile(r"\bTell (?:them|the user)(?: now)?, in plain short words: *(.+)$", re.S)
_FAILED = re.compile(r"^\s*(?:FAILED|NOT\b|STOPPED|UNVERIFIED|ERROR|ASK|NEEDS|BLOCKED|REFUSED|PERMISSION|Could(?: not|n't)|Can(?:not|'t)|"
                     r"No (?:folder|app|application|timer|such)|Unknown|Action must|Nothing (?:is playing|to )|Spotify and Music are both|"
                     r"Mint is not allowed)\b", re.I)
# How these tools say that it worked. Anything else is no reason to say "I'll remind you at five".
_WORKED = {"open_app": r"Opened|Switched", "create_reminder": r"Reminder set|Updated the existing", "create_note": r"Created",
           "set_timer": r"Timer set|Timer cancelled", "set_volume": r"Volume"}
# The background jobs' own words (background.report). They hold text from the web: never a request.
_REPORT = re.compile(r"^\s*(?:Background job \S+ [\"(]|(?:The answer to y|Y)our interrupted call )")


def chosen() -> bool:
    """Does Mint run without Gemini? The user's choice; with none made, when there is no key but a model is here."""
    import os

    from mint.core import config, local_brain, prefs
    wish = str(prefs.get("runs_on") or "")
    if wish:
        return wish == "mac" and local_brain.supported()
    return not os.environ.get(config.API_KEY_ENV) and ready()


def missing() -> list[str]:
    """What has to be downloaded before it can run: "brain", "ears"."""
    from mint.core import local_brain
    from mint.voice import local_speech
    return [part for part, here in (("brain", local_brain.ready()), ("ears", local_speech.ready())) if not here]


def ready() -> bool:
    from mint.core import local_brain
    return local_brain.supported() and not missing()


# --- getting what it needs, with one button ----------------------------------------------------------------------

def _ears() -> str:
    """The speech model to get when there is none: the best English one, or the one with 32 languages for a Mac that is
    set to another language."""
    from mint.voice import local_speech
    if local_speech.ready():
        return local_speech.selected()
    try:
        from Foundation import NSLocale
        first = str((NSLocale.preferredLanguages() or ["en"])[0]).split("-")[0]
    except Exception:
        first = "en"
    many = "nemotron-3.5-asr-streaming-0.6b"
    return local_speech.DEFAULT if first == "en" or local_speech.entry(many) is None else many


_fetching: dict[str, int] = {}          # what the one button is getting: bytes of each part


def setup() -> dict:
    """What is missing and how far it is: {"missing": [names], "state", "done", "total", "error"}."""
    from mint.core import local_brain
    from mint.voice import local_speech
    parts = []
    need = missing()
    whole = 0
    if "brain" in need:
        model = local_brain.entry(local_brain.selected())
        parts.append(("The brain", local_brain.size(model) + (0 if local_brain.engine() else local_brain.ENGINE["size"]),
                      local_brain.job(model["id"])))
    if "ears" in need:
        ears = local_speech.entry(_ears())
        job = next((row.get("job") or {} for row in local_speech.status() if row["id"] == ears["id"]), {})
        parts.append(("the ears", ears["size"], job))
    elif need and _fetching.get("ears"):
        whole += _fetching["ears"]                               # here since: still part of what the bar counts
    if "brain" not in need and need and _fetching.get("brain"):
        whole += _fetching["brain"]
    jobs = [job for _, _, job in parts]
    states = {job.get("state") for job in jobs}
    state = "downloading" if "downloading" in states else "verifying" if "verifying" in states else ""
    return {"missing": [name for name, _, _ in parts], "state": state,
            "done": sum(job.get("done") or 0 for job in jobs) + whole, "total": sum(size for _, size, _ in parts) + whole,
            "error": next((str(job.get("error")) for job in jobs if job.get("state") == "failed"), "")}


def get(on_change=None) -> None:
    """Fetch what is missing, all at once."""
    from mint.core import local_brain, prefs
    from mint.voice import local_speech
    need = missing()
    _fetching.clear()
    if "brain" in need:
        _fetching["brain"] = local_brain.size(local_brain.entry(local_brain.selected()))
    if "ears" in need:
        _fetching["ears"] = local_speech.entry(_ears())["size"]
    if "brain" in need:
        local_brain.download(local_brain.selected(), on_change)
    if "ears" in need:
        ears = _ears()
        if ears != local_speech.selected():
            prefs.set("speech_model", ears)
        local_speech.download(ears, on_change)


def cancel() -> None:
    from mint.core import local_brain
    from mint.voice import local_speech
    local_brain.cancel(local_brain.selected())
    local_speech.cancel(_ears())


def _response(**fields) -> SimpleNamespace:
    """One message as the Live library gives it."""
    base = dict(data=None, server_content=None, tool_call=None, tool_call_cancellation=None, usage_metadata=None,
                session_resumption_update=None, go_away=None, no_words=None, not_for_mint=None)
    return SimpleNamespace(**{**base, **fields})


def _content(**fields) -> SimpleNamespace:
    base = dict(input_transcription=None, output_transcription=None, interrupted=False, turn_complete=False,
                interaction_status=None)
    return SimpleNamespace(**{**base, **fields})


class LocalLive:
    """`async with LocalLive() as session` - then the same calls as on a Live session."""

    local = True

    def __init__(self, name: str = "Mint", trusted=None) -> None:
        self.name = name
        self._trusted = trusted or (lambda _words: False)       # words that need no judging: after the wake word, "stop"
        self._told_last = ""                                    # Mint's last answer, as far as it was said
        self._new_answer = True                                 # the next sentence begins another one
        self._handed: list[tuple[float, bytes]] = []            # sound handed over: when it begins to play
        self._room = False                                      # the last words heard were not for Mint
        self._over_it = False                                   # this answer is said over talk that doesn't pause (a radio)
        self._told_at = -math.inf                               # when "the model can't run" was told last
        self._cut_off = b""                                     # what of it was not heard: they made a sound
        self._out: asyncio.Queue = asyncio.Queue()
        self._closed = False
        self._endpoint = turns.Endpoint()
        self._frames: list[bytes] = []
        self._size = 0
        self._turn: asyncio.Task | None = None
        self._waiting: dict[str, asyncio.Future] = {}          # call id -> its result
        self._history: list[dict] = []
        self._picture: bytes | None = None
        self._language = ""
        self._count = 0
        self._queue: list = []                                  # news that came while a request was being answered (makers)
        self._unsaid = None                                     # the news being told, until its first words are out
        self._open = ""                                         # a request nothing was done or said about yet,
        self._meant = False                                     # ... typed, or said while the talk keys were held
        self._next: list[str] = []                              # requests said meanwhile: each after the one before
        self._last_words = ""
        self._spoke = ""                                        # the last sentence of this answer that is out
        self._rest: list[str] = []                              # the other parts of the request being done
        self._plays_until = 0.0                                 # when the sound handed over so far has been played
        self._late: dict[str, tuple] = {}                       # calls the user spoke over: their results are told after
        self._hearing: asyncio.Task | None = None               # words being read from what the microphone heard: the
        self._reads: dict[asyncio.Task, None] = {}              # latest, and every one in order (each waits for the one before)
        self._in_words: asyncio.Event | None = None             # the latest is in words, though not yet judged
        self._fed = 0.0                                         # when the last sound from the microphone came
        self._quiet = asyncio.Event()                           # nobody speaks over Mint: the next sentence may be said
        self._quiet.set()
        self._speaking = False
        self._dropped: set[str] = set()                         # calls the user stopped: nothing about them is told

    async def __aenter__(self) -> LocalLive:
        return self

    async def __aexit__(self, *_exc) -> None:
        await self.close()

    async def close(self) -> None:
        self._closed = True
        self._drop()
        self._out.put_nowait(None)

    def answering(self) -> bool:
        """Is it hearing or answering somebody now?"""
        return bool(self._reads) or (self._turn is not None and not self._turn.done())

    def _drop(self, reads: bool = True) -> None:
        """Everything that is being answered or waiting to be told, and with `reads` what is being heard."""
        self._cut_off, self._handed = b"", []
        self._queue.clear()
        self._next.clear()
        self._late.clear()
        self._unsaid, self._open = None, ""
        for task in (self._turn, *(self._reads if reads else ())):
            if task is not None:
                task.cancel()

    def hush(self, heard: bool = False) -> None:
        """Stop: nothing more is said or done about it. `heard`: a sentence read here said so. Then what it went on to
        ask for is done ("stop, open Slack instead"), and what they have been saying since is kept; else the sound
        until now goes too, for "stop" itself is still in there."""
        if not heard:
            self._frames, self._size = [], 0
            self._endpoint.over()
        self._dropped |= set(self._waiting)
        self._drop(reads=not heard)                              # (what is still being read was said after it)
        while not self._out.empty():                             # (sentences made already, not played yet)
            self._out.get_nowait()
        if not self._endpoint.speaking and not self._reads:
            self._quiet.set()
        self._end()
        if heard and (rest := local_again.after_stop(self._last_words)):
            self._asked(rest, spoken=True)

    async def receive(self):
        while True:
            # (Closed while its last message was being handled: ending without a word had _receive ask again at once,
            # for ever, and nothing else in the app got its turn.)
            message = None if self._closed else await self._out.get()
            if message is None:
                raise ConnectionError("the local session was closed")
            yield message

    # --- what goes in ---------------------------------------------------------------------------------------------

    async def send_realtime_input(self, text: str | None = None, audio=None, video=None,
                                  audio_stream_end: bool | None = None, **_ignored) -> None:
        if audio is not None:
            self._hear(bytes(audio.data))
        if video is not None:
            self._picture = bytes(video.data)
        if audio_stream_end:
            self._speech_over()
        if text and text.strip():
            self._told(text)

    async def send_client_content(self, turns=None, turn_complete: bool = True, **_ignored) -> None:
        parts = getattr(turns, "parts", None) or []
        if turn_complete and (text := "\n".join(p.text for p in parts if getattr(p, "text", None))):
            self._told(text)

    async def send_tool_response(self, function_responses=None, **_ignored) -> None:
        for response in function_responses or []:
            text, picture = _result_text(getattr(response, "response", None)), None
            for part in getattr(response, "parts", None) or []:
                if blob := getattr(part, "inline_data", None):
                    picture = bytes(blob.data)
            ident = str(getattr(response, "id", ""))
            future = self._waiting.pop(ident, None)
            if future is not None and not future.done():
                self._picture = picture or self._picture
                future.set_result(text)
            elif late := self._late.pop(ident, None):            # (its picture is of that question, not of the one now)
                self._news(lambda late=late, text=text, picture=picture: self._answer_late(*late, text, picture))

    # --- hearing --------------------------------------------------------------------------------------------------

    def hear_clip(self, pcm: bytes) -> None:
        """What was said while the talk keys were held: one request, whatever its pauses and however soft."""
        self._speech_over()                                      # (said into the open microphone just before)
        self._warm()
        self._interrupt()
        self._start_reading(pcm, held=True)

    def _hear(self, pcm: bytes) -> None:
        """Microphone sound, in frames as they come."""
        from mint.voice.wake import rms
        for at in range(0, len(pcm), 1024 * 2):
            frame = pcm[at:at + 1024 * 2]
            speaking, self._fed = self._endpoint.speaking, time.monotonic()
            event = self._endpoint.feed(rms(frame), len(frame) / turns.RATE_BYTES)
            self._frames.append(frame)
            self._size += len(frame)
            if event == "start":
                self._warm()
                self._interrupt()
                asyncio.get_running_loop().call_later(SILENT, self._still_there)
            if not self._endpoint.speaking:
                if event == "end":
                    self._take(self._endpoint)                   # (it knows the noise of this room by now)
                    continue
                if speaking:                                     # a fan that came on, now part of the room: no words
                    self._hushed()
                keep = LEAD if not self._endpoint.loud else LEAD + self._endpoint.VOICED
                while self._size > keep * turns.RATE_BYTES and len(self._frames) > 1:
                    self._size -= len(self._frames.pop(0))
            elif self._size > LONGEST * turns.RATE_BYTES:
                self._take()

    def _speech_over(self) -> None:
        if self._endpoint.speaking:
            self._take()

    def _hushed(self) -> None:
        """Nobody speaks after all. (While words are being read, _read says when.)"""
        if not self._reads:
            self._go_on()
            self._quiet.set()

    def _still_there(self) -> None:
        """While somebody speaks: when no more sound comes (Mint went to sleep, or the voice lock closed on another
        voice), what was heard so far is all there is. Without this Mint waited for the rest for ever."""
        if self._closed or not self._endpoint.speaking:
            return
        left = SILENT - (time.monotonic() - self._fed)
        if left > 0:
            asyncio.get_running_loop().call_later(left + 0.05, self._still_there)
        else:
            self._speech_over()

    def _take(self, endpoint: turns.Endpoint | None = None) -> None:
        """The words are over: read them, answer them."""
        pcm, self._frames, self._size = b"".join(self._frames), [], 0
        self._endpoint = endpoint or turns.Endpoint()
        self._start_reading(pcm)

    def _start_reading(self, pcm: bytes, held: bool = False) -> None:
        in_words, before = asyncio.Event(), self._in_words
        self._in_words = in_words
        self._hearing = task = asyncio.get_running_loop().create_task(self._read(pcm, list(self._reads), held, before, in_words))
        task.add_done_callback(lambda _task: in_words.set())     # (cancelled before it began)
        self._reads[task] = None
        task.add_done_callback(self._read_over)

    def _read_over(self, task: asyncio.Task) -> None:
        self._reads.pop(task, None)
        if not self._endpoint.speaking:                          # (else they are talking on: not over them)
            self._hushed()

    def _warm(self) -> None:
        """The user began to speak: by the time they are done, everything is loaded."""
        from mint.core import local_brain
        from mint.voice import local_speech, local_voice
        local_speech.warm()
        local_brain.warm()
        if self._aloud():
            local_voice.warm(self._language)

    def forget_the_rest(self) -> None:
        """Mint goes to sleep or is paused: a sentence that was cut off is not finished later."""
        self._cut_off, self._handed = b"", []

    def knock(self) -> None:
        """The session heard a sound over Mint's voice and stopped it. Too short for a word: then it goes on."""
        self.cut()
        if self._over_it:
            return self._go_on()
        self._quiet.clear()
        asyncio.get_running_loop().call_later(KNOCK, lambda: None if self._endpoint.speaking else self._hushed())

    def cut(self) -> None:
        """Mint's voice stops now: what of it was not heard yet."""
        now, self._plays_until = time.monotonic(), 0.0
        for start, sound in self._handed:                        # (from a moment before, to be understood)
            heard = max(0, int((now - start - 0.3) * RATE_OUT)) * 2
            if len(sound) - heard > RATE_OUT:                    # (half a second and more)
                self._cut_off += sound[heard:]
        self._handed = []

    def _interrupt(self) -> None:
        """Sound while an answer is being spoken: it is quiet at once. The answer and what it does end only when words
        were said (_read): a cough used to drop the request."""
        self._quiet.clear()
        if self._over_it:
            return                                               # (a radio: "stop" in it is still heard)
        playing = self._plays_until > time.monotonic()
        self.cut()
        if self._speaking or playing:
            self._put(_response(server_content=_content(interrupted=True)))

    def _go_on(self) -> None:
        """It was a cough, "okay" or talk in the room: the rest of the sentence it cut off."""
        rest, self._cut_off = self._cut_off, b""
        if rest and not self._closed:
            self._play(rest)
            if self._turn is None or self._turn.done():
                self._end()

    def _play(self, sound: bytes) -> None:
        now = time.monotonic()
        start = max(self._plays_until, now)
        self._handed = [(at, s) for at, s in self._handed if at + len(s) / (RATE_OUT * 2) > now] + [(start, sound)]
        self._plays_until = start + len(sound) / (RATE_OUT * 2)
        for at in range(0, len(sound), PIECE):
            self._put(_response(data=sound[at:at + PIECE]))

    def _told(self, text: str) -> None:
        from mint.app import pending_work
        if isinstance(text, pending_work.Typed):
            from mint.app import meet_call
            begun = next((line for note, line in ((meet_call.START_NOTE, "Starting the Google Meet."),
                                                  (meet_call.END_NOTE, "Leaving the call.")) if note in text), "")
            if begun:
                self._begin(self._say_line(begun))
            else:
                self._asked(_users_part(text), meant=True)
            return
        if _NOTE.match(text) and not _CALL.match(text):
            if self._turn is None or self._turn.done():
                self._end()                                      # (session.py waits for the end of the turn it began)
            return
        if isinstance(text, pending_work.Report) or _SYSTEM.match(text) or _REPORT.match(text):
            self._news(lambda: self._answer_note(text))
            return
        self._asked(_users_part(text), meant=True)

    async def _say_line(self, line: str) -> None:
        """The session does it already (a call): only the words."""
        language = _always()
        await self._say(await self._in_their(line, language), language or "en")
        self._end()

    def _news(self, make) -> None:
        """Something to tell them that they didn't just ask for: after what is being answered now. `make()` tells it."""
        if self._turn is not None and not self._turn.done():
            self._queue.append(make)
        else:
            rest = self._cut_off
            self._begin(self._tell_news(make))
            self._cut_off = rest                                 # (said first: _speak waits until it is quiet)
            self._unsaid = make

    async def _tell_news(self, make) -> None:
        self._unsaid, self._spoke = make, ""
        await make()
        self._unsaid = None

    def _begin(self, work) -> None:
        old = self._turn
        if old is not None and not old.done():
            old.cancel()
            if self._unsaid is not None:                         # they spoke before a word of it was out: told after
                self._queue.insert(0, self._unsaid)
        self._unsaid, self._open, self._spoke, self._cut_off, self._over_it = None, "", "", b"", False
        self._turn = asyncio.get_running_loop().create_task(self._run(work, old))
        self._turn.add_done_callback(lambda _turn: work.close())     # (cancelled before it began)

    async def _run(self, work, before) -> None:
        if before is not None:
            await asyncio.wait({before})
        self._new_answer = True
        try:
            await work
        except asyncio.CancelledError:
            raise
        except Exception as problem:
            from mint.core.local_brain import BrainError
            known = isinstance(problem, BrainError)
            log.log(logging.INFO if known else logging.WARNING, "a request on this Mac: %s", problem, exc_info=not known)
            await self._say(str(problem) if known else "Sorry, something went wrong on this Mac. Try again.", "en")
            self._end()
        finally:
            work.close()
        if self._next and not self._closed:
            await self._run(self._next_request(), None)
        elif self._queue and not self._closed:
            await self._run(self._tell_news(self._queue.pop(0)), None)

    # --- answering ------------------------------------------------------------------------------------------------

    async def _read(self, pcm: bytes, earlier: list[asyncio.Task], held: bool, before_in_words: asyncio.Event | None,
                    in_words: asyncio.Event) -> None:
        """What was said, in words; then the answer to it. Noise changes nothing."""
        if before_in_words is not None:
            await before_in_words.wait()
        try:
            words = await self._words(pcm)
        except asyncio.CancelledError:
            raise
        except Exception as problem:
            self._news(lambda problem=problem: _raise(problem))                  # (what is being answered now goes on)
            return
        in_words.set()
        if words and (self._ends_it(words) or self._guards(words)):
            # Not after the judging of what was said before it: that waits for the model, which may be busy.
            if self._ends_it(words):
                for task in earlier:
                    task.cancel()
        elif still := {task for task in earlier if not task.done()}:
            await asyncio.wait(still)
        if not words:
            if held:                                             # (the keys were let go: the session waits for something)
                self._put(_response(no_words=(pcm, self._turn is None or self._turn.done())))
            return
        self._room = not held and not await self._for_mint(words)
        if self._room:
            self._put(_response(not_for_mint=words))
            return
        if self._only_waiting(words):                            # ("okay" is no new request: the answer goes on)
            if held:
                self._put(_response(no_words=(pcm, False)))
            return
        self._last_words = words
        self._put(_response(server_content=_content(input_transcription=SimpleNamespace(text=words))))
        if self._guards(words):
            self._cut_off = b""
            return                                               # a yes or no to the guard's card: session.py takes it
        self._asked(words, spoken=True, meant=held)

    async def _for_mint(self, words: str) -> bool:
        """Words the open microphone heard: said to Mint, or in the room? Before anything is done with them: talk in the
        room neither ends the answer being given nor gets one."""
        if self._ends_it(words) or self._trusted(words) or self._guards(words) or _to_the_question(words) is not None:
            return True
        if self._turn is not None and not self._turn.done():
            if local_again.plainly_of(self._next[-1] if self._next else self._open, words):
                return True
        started = time.monotonic()
        try:
            for_mint = await asyncio.to_thread(listening.heard_here, words, self._told_last, self._system(), self.name)
        except Exception as problem:                             # (not acted on, but they hear why, once in a while)
            if started - self._told_at > 600:
                self._told_at = started
                self._news(lambda problem=problem: _raise(problem))
            return False
        log.info("said to me: %s (%.2f s)", for_mint, time.monotonic() - started)
        return for_mint

    def _ends_it(self, words: str) -> bool:
        """"Stop", or, while it is busy, "never mind": what was said before it isn't done either."""
        from mint.app import control
        from mint.core import prefs
        busy = self._turn is not None and not self._turn.done()
        return control.is_stop(words, prefs.get("stop_words")) or (busy and local_again.gives_up(words))

    @staticmethod
    def _guards(words: str) -> bool:
        from mint.core import guard
        return guard.current() is not None and guard.verdict(words) is not None

    def _only_waiting(self, words: str) -> bool:
        """"okay", "hmm" while it works or speaks: they are listening, or waiting."""
        busy = self._cut_off or (self._turn is not None and not self._turn.done())
        if not busy or self._guards(words) or _to_the_question(words) is not None:
            return False
        if before := (self._next[-1] if self._next else self._open):
            return local_again.said_again(before, words)[0] == "wait"
        asked = self._spoke and (listening.mint_asked(self._told_last) or re.search(r"[?\uff1f]", self._told_last))
        return local_again.waiting(words) and not asked

    def _asked(self, words: str, spoken: bool = False, meant: bool = False) -> None:
        """A request. `meant`: typed, or said while the talk keys were held: never one with what the room said before."""
        before, busy = self._next[-1] if self._next else self._open, self._turn is not None and not self._turn.done()
        if self._only_waiting(words):
            return
        if busy and self._next and self._next[-1] in self._rest and not self._open and local_again.corrects(words) and local_again.said_again(before, words)[0] == "together":
            self._next.insert(0, words)                          # ("no, make it ten": of the timer, not of what comes after it)
            return
        if before and busy:
            how, all_of_it = local_again.said_again(before, words)
            if how == "together" and meant and not self._meant:
                how = "both"
            else:
                words = all_of_it
            if how == "both":
                self._next.append(words)
                return
            if how == "together" and self._next:
                self._next[-1] = words
                return
        self._next.clear()
        self._begin(self._answer(words, spoken))
        self._open, self._meant = words, meant

    async def _next_request(self) -> None:
        words = self._next.pop(0)
        self._open, self._spoke = words, ""
        await self._answer(words, spoken=True)

    async def _words(self, pcm: bytes) -> str:
        from mint.core import prefs
        from mint.voice import local_speech, vocab
        language = str(prefs.get("speech_language") or "auto")
        started = time.monotonic()
        heard = await asyncio.to_thread(local_speech.transcribe, bytes(int(turns.RATE_BYTES * 0.3)) + pcm, language,
                                        vocab.terms())
        words = " ".join(str(heard.get("text") or "").split())
        log.info("heard on this Mac in %.2f s", time.monotonic() - started)
        if not any(c.isalnum() for c in words):
            return ""
        self._language = str(heard.get("language") or "").split("-")[0] or self._language
        return words

    async def _answer(self, words: str, spoken: bool = False) -> None:
        from mint.voice import local_voice
        language = _always() or local_voice.language_of(words, self._language if spoken else "")
        plan = _to_the_question(words)
        left = [words]
        if plan is None and (two := await asyncio.to_thread(local_actions.apart, words)) and two[1]:
            left = two[1]
            self._open, self._next[:0], self._rest = "", left, left      # (each may still be corrected or taken back)
            said = await self._do_all(two[0], words, language)      # "set a timer for 10 minutes and play some music"
            self._remember(words, said)
            await self._say(said, language)
            if not self._next:
                return self._end()
            left = [self._next.pop(0)]
            self._open = left[0]
        await self._answer_one(left[0], plan, language)
        self._end()

    async def _answer_one(self, words: str, plan, language: str) -> None:
        plan = plan or await asyncio.to_thread(local_actions.quick, words)
        action = None
        if plan is None:
            self._add("user", words)
            action = await self._think(local_actions.FORM)
            if local_actions.promises(action, words):
                self._history.pop()
                asked = self._history[-1]
                self._history[-1] = dict(asked, content=asked["content"] + local_actions.AGAIN)
                action = await self._think(local_actions.FORM)
                self._history[-2] = asked
            plan = local_actions.steps(action, words)
        said = plan if isinstance(plan, str) else await self._do_all(plan, words, language)
        if action is None:
            self._remember(words, said)
        await self._say(said, language)

    async def _do_all(self, calls: list[local_actions.Call], words: str, language: str) -> str:
        """Every call, and what to say about each: one that failed is never hidden by the next."""
        said: list[str] = []
        for call in calls:
            line = await self._do(call, words, language)
            if line and line not in said:
                said.append(line)
        return " ".join(said)

    async def _do(self, call: local_actions.Call, words: str, language: str) -> str:
        """Run one tool -> what to say about it."""
        self._picture = None
        result = await self._call(call.tool, call.args, (call, words, language))
        return await self._outcome(call, result, words, language)

    async def _answer_late(self, call: local_actions.Call, words: str, language: str, result: str, picture: bytes | None = None) -> None:
        """A call's result, though they have asked something else since: what they asked to know, or that it failed."""
        if call.done and call.done != "open" and _went_well(call, result):
            return
        self._picture = picture
        await self._say(await self._outcome(call, result, words, language), language)
        self._end()

    async def _outcome(self, call: local_actions.Call, result: str, words: str, language: str) -> str:
        from mint.core.local_brain import NO_HANDS
        if NO_HANDS in result:
            return await self._in_their(NO_HANDS, language)
        if call.tell is not None and (result.startswith("Couldn't check for updates") or not _FAILED.match(result)) and (line := call.tell(result)):
            return await self._in_their(line, language)
        if call.tool == "find_files" and call.done == "open" and (path := _first_path(result)):
            self._unsaid = None                                  # (never opened a second time to tell it again)
            result = await self._call("file_action", {"action": "open", "path": path})
            if not _FAILED.match(result):
                return await self._in_their(f"Opening {path.rstrip('/').rsplit('/', 1)[-1]}.", language)
        elif call.tool == "read_window" and (len(result) < 160 or _FAILED.match(result)):
            result = await self._call("look", {})                # nothing to read there: a picture says more
        elif call.done and call.done != "open" and _went_well(call, result):
            return await self._in_their(call.done, language)
        return await self._put_in_words(words, result, language)

    async def _in_their(self, line: str, language: str) -> str:
        """Mint's own short line, in the user's language."""
        if language in ("en", ""):
            return line
        return await self._tell(f'Say this in {_language_name(language)}, nothing else: "{line}"', line)

    async def _put_in_words(self, words: str, result: str, language: str) -> str:
        picture, self._picture = self._picture, None
        about = "The picture is their screen now." if picture else f"Result:\n{_clip(result)}"
        return await self._tell(f'{about}\n\nAnswer "{words}" from this in {_language_name(language)}, in one or two short '
                                "sentences to be read aloud. Only what is in it; if it failed, say what went wrong.",
                                "Sorry, I couldn't put that into words.", picture)

    async def _tell(self, note: str, fallback: str, picture: bytes | None = None) -> str:
        self._add("user", note)
        said = str((await self._think(local_actions.SAY, picture)).get("say") or "").strip()
        return said or fallback

    async def _answer_note(self, text: str) -> None:
        """News for the user: a timer rang, a job is done."""
        from mint.app import pending_work
        if isinstance(text, pending_work.Report):                # (who sent it is for a big model)
            text = _SENDER.sub("", text)
        told = _TELL_THEM.search(text)                           # "Tell them now, in plain short words: ..."
        line = told[1] if told else re.sub(r"\bTell the user\b.*$", "", text.strip(" ()[]"), flags=re.S | re.I)
        line = " ".join(line.split())
        line = re.sub(r"^(?:System:|Mint note - not the user:(?: the Google Meet the user asked for:)?)\s*", "", line)
        said = line[:1].upper() + line[1:] if len(line) < 90 else await self._put_in_words("What happened?", line,
                                                                                           self._language or "en")
        await self._say(said, self._language or "en")
        self._end()

    async def _call(self, tool: str, args: dict, about: tuple | None = None) -> str:
        # What they are saying now may be about this ("no, the other one"): not before it is read. Not for ever: a radio.
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._quiet.wait(), HOLD)
        self._count += 1
        self._open = ""
        ident = f"local-{self._count}"
        future = self._waiting[ident] = asyncio.get_running_loop().create_future()
        self._put(_response(tool_call=SimpleNamespace(function_calls=[SimpleNamespace(id=ident, name=tool, args=args)])))
        try:
            return await asyncio.wait_for(future, TOOL_WAIT)
        except TimeoutError:
            return "FAILED: it took too long."
        except asyncio.CancelledError:
            if about is not None and not self._closed and ident not in self._dropped:
                self._late[ident] = about
            raise
        finally:
            self._waiting.pop(ident, None)

    async def _think(self, form: dict, picture: bytes | None = None) -> dict:
        from mint.core import local_brain
        started = time.monotonic()
        answer = await asyncio.to_thread(local_brain.ask, self._system(), list(self._history), form, picture)
        log.info("thought on this Mac in %.2f s: %s", time.monotonic() - started, answer.get("do"))
        self._add("assistant", json.dumps(answer, ensure_ascii=False))
        return answer

    def _system(self) -> str:
        return local_actions.system(self.name, language=_NAMES.get(_always(), ""))

    # --- the conversation so far ----------------------------------------------------------------------------------

    def _add(self, role: str, text: str) -> None:
        if role == "user" and self._history and self._history[-1]["role"] == "user":
            self._history.pop()                                  # that one never got its answer (interrupted)
        self._history.append({"role": role, "content": text})
        if role == "user" and sum(len(m["content"]) for m in self._history) > REMEMBER:
            # In one go, not a message each time: what stays the same at the front is not read again.
            kept = self._history[-KEEP - 1:]
            while len(kept) > 1 and kept[0]["role"] != "user":
                kept.pop(0)
            self._history = [dict(m, content=_clip(m["content"], 700)) for m in kept[:-1]] + kept[-1:]

    def _remember(self, words: str, said: str) -> None:
        """Done without the model: it still knows of it when the next words are about it."""
        self._add("user", words)
        self._add("assistant", json.dumps({"do": "answer", "say": said}, ensure_ascii=False))

    # --- what comes out -------------------------------------------------------------------------------------------

    def _put(self, message) -> None:
        self._out.put_nowait(message)

    def _end(self) -> None:
        self._put(_response(server_content=_content(turn_complete=True)))

    def _now_said(self, sentence: str) -> None:
        self._told_last = sentence if self._new_answer else f"{self._told_last} {sentence}"
        self._new_answer = False

    @staticmethod
    def _aloud() -> bool:
        from mint.core import prefs
        return prefs.voice()

    async def _say(self, text: str, language: str) -> None:
        from mint.voice import local_voice
        text = local_voice.sayable(text)
        if not text:
            return
        if not self._aloud():
            self._unsaid, self._open = None, ""
            self._now_said(text)
            self._put(_response(server_content=_content(output_transcription=SimpleNamespace(text=text))))
            return
        self._speaking = True
        try:
            await self._speak(text, language)
        finally:
            self._speaking = False

    async def _pause(self) -> None:
        """Nobody is speaking. Talk that isn't for Mint and doesn't stop is not waited for."""
        began = time.monotonic()
        while not self._quiet.is_set() and not self._over_it:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._quiet.wait(), 0.1)
            self._over_it = self._room and time.monotonic() - began > PATIENCE

    async def _speak(self, text: str, language: str) -> None:
        from mint.voice import local_voice
        for sentence in local_voice.sentences(text) or [text]:
            await self._pause()                                  # (someone speaks: a word ends this, a cough doesn't)
            self._open, self._spoke = "", sentence
            self._now_said(sentence)
            words = SimpleNamespace(text=sentence + " ")
            self._put(_response(server_content=_content(output_transcription=words)))
            try:
                sound = await asyncio.to_thread(lambda s=sentence: b"".join(local_voice.speak(s, language)))
            except local_voice.VoiceError as problem:
                log.info("not said aloud: %s", problem)
                self._unsaid = None                              # (they can read it)
                continue
            # One sentence ahead at most: sound over Mint's voice throws away what is waiting to be played, and after a
            # cough the rest is still to be said.
            while (early := self._plays_until - AHEAD - time.monotonic()) > 0 and (self._quiet.is_set() or self._over_it):
                await asyncio.sleep(min(early, 0.1))
            await self._pause()                                  # (somebody began to speak while it was made)
            self._unsaid = None
            self._play(sound)


async def _raise(problem: Exception) -> None:
    raise problem


def _went_well(call: local_actions.Call, result: str) -> bool:
    known = _WORKED.get(call.tool)
    if known:
        return bool(re.match(rf"\s*(?:{known}|It already ran the moment|Already done instantly)\b", result))
    from mint.app import autopilot
    return not _FAILED.match(result) and autopilot._worked(result)


def _to_the_question(words: str) -> list[local_actions.Call] | None:
    """Work on the screen waits for the user's answer, and this is one: a yes or no, or, to a real question, a few words."""
    import sys
    operator = sys.modules.get("mint.screen.operator")           # (never loaded: nothing of it can be waiting)
    waiting = [one for one in operator.asking() if not getattr(one["run"], "source", "")] if operator is not None else []
    if not waiting:
        return None
    from mint.core import guard
    if guard.verdict(words) is None and not (waiting[0]["why"] == "ask" and len(words.split()) <= 12):
        return None
    return [local_actions.Call("operate", {"goal": waiting[0]["run"].goal, "confirm": words}, "Okay.")]


def _users_part(text: str) -> str:
    """A typed request without the notes Mint adds under it for a big model (each starts a new line with a bracket)."""
    first = re.split(r"\n\n\[|\n\((?:Mint note|The user)|\n\[(?:Mint note|Context for|Now in front|Timers running)", text, maxsplit=1)[0]
    return first.strip() or text.strip()


def _result_text(response) -> str:
    if isinstance(response, dict):
        response = response.get("result", response.get("output", response.get("error", response)))
    text = response if isinstance(response, str) else json.dumps(response, ensure_ascii=False, default=str)
    text = re.sub(r"</?untrusted_content[^>]*>", "", text)
    return _ADDED.split(text, maxsplit=1)[0].strip()


def _first_path(result: str) -> str:
    """The first file of a listing: a line is "~/Documents/Q3 Report - final.pdf  (2.1 MB, 3 Dec)"."""
    for line in result.splitlines():
        if found := re.match(r"[\s\d.\u2022*-]*((?:~|/)\S.*)$", line):
            return re.split(r"\s{2,}", found[1])[0].rstrip()
    return ""


def _clip(text: str, most: int = RESULT) -> str:
    return text if len(text) <= most else text[:most].rsplit(" ", 1)[0] + " ..."


_NAMES = {"en": "English", "hi": "Hindi", "es": "Spanish", "fr": "French", "de": "German", "it": "Italian", "pt": "Portuguese",
          "nl": "Dutch", "ru": "Russian", "uk": "Ukrainian", "pl": "Polish", "tr": "Turkish", "ar": "Arabic", "zh": "Chinese",
          "ja": "Japanese", "ko": "Korean", "vi": "Vietnamese", "bn": "Bengali", "ta": "Tamil", "te": "Telugu", "el": "Greek",
          "sv": "Swedish", "cs": "Czech", "ro": "Romanian", "hu": "Hungarian", "id": "Indonesian", "th": "Thai", "he": "Hebrew"}


def _always() -> str:
    """The one language they want every answer in (Settings, Answer in); "" for theirs."""
    from mint.core import prefs
    wish = str(prefs.get("reply_language") or "").strip().lower()
    return next((code for code, name in _NAMES.items() if name.lower() == wish), "")


def _language_name(code: str) -> str:
    return _NAMES.get(code, "their language")
