# Architecture

How Hey Mint is put together. For what it can do and what to say, see the
[README](../README.md), the [usage reference](usage.md) and the [guide](https://hey-mint.pages.dev/).

## The big picture

```
 microphone ─▶ wake word (on device) ─▶ voice lock ─▶ Gemini Live ─▶ speaker
                                                        │   ▲
                                              tool calls│   │results
                                                        ▼   │
                            mint.tools ── mint.screen ── mint.knowledge ── mint.agents
                                                        │
                                                        ▼
                                  mint.ui: the orb, captions, chat, marks, critters
```

One process, one conversation. **Gemini Live** listens, speaks and decides which tool to
call. **Jev** (a fast chooser) picks from real lists wherever a guess would be risky: which
control to press, which skill fits, which memories matter, which app was meant. Long jobs go
to **agents** that run in the background and report back.

## Packages

| Package | Responsibility | Key modules |
|---|---|---|
| `mint.app` | Startup, the Live session, lifecycle | `main` (entry point, flags), `session` (audio in/out, tool calls, wake/sleep, reconnects), `autopilot` (finishing multi-part requests), `control` (stop), `power` (quit, login item), `ear` (hand-over to the low-memory listener), `tasks` (plans that survive restarts: sub-steps, replanning, resuming), `instant` (simple voice commands run locally), `pending_work` (no "done" before the outcome: STARTED results, finish messages, corrections, the line said during a long read), `telegram` (remote control from your own Telegram bot: pairing, live mirror, buttons, voice notes), `updater` (in-place updates from GitHub releases), `report` (Report a problem) |
| `mint.core` | Shared configuration and services | `config` (keys, models, the system instruction), `prefs` (settings.json), `custom` (custom.json), `jev`, `llm` (Gemini requests for background jobs, with retries across models), `pools` (autorelease pools for Mint's own threads: a thread that calls AppKit wraps each pass in `with pools.pool():`, or its objects are never freed), `logs` (capped append-only logs for child processes), `hotkeys`; `hotkeys` also reports key release and watches single modifier keys (`ModifierHold`), `usage` (tokens per model per day), `recent` (short-term working context: the folder just listed or opened and the last result, handed to the model and the router for follow-ups) |
| `mint.voice` | Listening and speaking | `engine` (AVAudioEngine with voice processing; rebuilt rarely: resting only stops it, a "setup changed" notice rebuilds only if the devices or format really changed, and nothing automatic rebuilds it while Mint speaks), `wake` + `features` (the "Hey Mint" detector), `voicelock` + `enroll` (speaker verification), `hearing` + `vocab` (words it gets wrong), `voices`, `dictation` (hold a key, talk, clean text pasted at the cursor), `wake_train` (train a custom wake phrase on this Mac) |
| `mint.knowledge` | What Mint knows | `conversation` (history and rolling summary), `memory` (one fact per block; Jev or Gemini recall; keeps earlier values; daily tidy), `journal` (what happened when: `recall_history`), `timeline` (the opt-in activity timeline), `teach` (skills from one demonstration), `skills` (Markdown how-tos by category), `learner` (writes skills from experience) |
| `mint.tools` | Everything Gemini can call | `registry` (declarations and dispatch), `harness` (files, web, browser, menus, scrolling, AppleScript), `everyday` (calendar, reminders, notes, mail drafts), `clipboard` (clipboard history, pins, Keychain secrets, screenshots), `apps`, `browser_choice`, `workspace`, `work` (long tasks), `video` (watching videos: captions or transcription, keyframes, digest), `automations` (schedules and triggers), `meetings` (meeting recording and notes, with the `MintRecorder` helper), `rewrite` (editing selected text), `sheets` (documents to .xlsx), `tidy` (folder clean-up with undo), `mac` (brightness, keep awake, Do Not Disturb, window layouts, music, Night Shift), `screenrec` (screen recordings, with the `MintScreen` helper), `extra` (skills, memory, expressions, marks, moving the orb), `trackers` ("let me know when it's done"), `cards` (answers as island cards), `convert` (OCR to clipboard, tables to .xlsx, documents translated and converted), `video_edit` (voice video editing with QA), `agentapps` (drive the ChatGPT and Claude apps), `notifications` (read and act on Notification Center), `undo` (the undo journal), `accounts` (Google through Internet Accounts) |
| `mint.screen` | Seeing and acting on the screen | `axkit` (Accessibility), `ground` (finding the control you meant), `ocr` (on-device text recognition), `vision` (screenshots for the model), `pointer` (finding words and marking them) |
| `mint.ui` | Everything drawn | `presence` (menu bar and wiring), `hud` + `orb` (the orb, its face and morphs), `chat`, `settings`, `brain` (skills and memory window), `effects` + `flourishes`, `emotes`, `motion` (60 fps paths and tricks), `marks`, `critters` (agents as creatures), `labels` (pure, no AppKit: tool ids to plain words, fenced outside text removed, counts "9+", "+N more" caps for the notch, bar and agents lists), `sharing` (screen-share visibility), `tutor` (step-by-step guides on screen), `island` (the orb morphing into a recorder, cards, lessons, drop target - Dynamic Island style), `teach_fx` (the pointer ring and click captures while teaching), `clipboard_window` (the orb turned into the clipboard card), `onboarding` (the first-run welcome window: profile, voice, permissions, shortcuts, tour) |
| `mint.agents` | Background agents | `runtime` (the hub and each agent's tool loop), `registry` (agents.json), `providers` (OpenAI: every agent runs on GPT-6 Luna), `codex` (OpenAI Codex runner), `team` (agents asking agents), `orchestrator` (the tools Gemini uses to delegate) |

`launcher/` holds Mint.app's Swift launcher and **Mint Ear**, which keeps the wake word
running in about 70 MB while the Python process is unloaded (Mint exits with code 75 to unload, or 77 when the pointer was on the notch just before: the Ear then starts it again at once; an older Ear treats 77 as an unexpected stop and restarts Mint, which is harmless, and both ship together in the app), and the **screen-control engine**
(`launcher/engine`, adapted from [jev-use](https://github.com/savka777/jev-use)). The engine
ships inside Mint.app as `MintEngine`; `mint.tools.desktop` starts it as a child of Mint on the
first `desktop` goal, so it shares Mint's Accessibility permission, and it quits with Mint.
It reads the front app's Accessibility tree, lets Jev choose each action, performs it and
checks the result, step by step until the goal is met.

**MintScreen** (`launcher/screenrec`) records the screen, one window or a rectangle with
ScreenCaptureKit into an H.264 .mp4 (optionally with the Mac's sound and the microphone as AAC
tracks), leaving Mint's own orb out. `mint.tools.screenrec` shows a window or an area as a box
first and records only after you confirm it.

**MintRecorder** (`launcher/recorder`) is the meeting recorder. It takes a global Core Audio
process tap (the call's audio; the "System Audio Recording Only" permission) and the microphone
to two 16 kHz WAV files on one clock. `mint.tools.meetings` starts it when you click Record
meeting, stops it, and transcribes both tracks in parallel. On-Mac speech detection sets the
times, and Gemini writes the notes.

**Meeting windows on every Space.** The meeting pill ("On a call?", the recording, "Notes ready"), the Copilot cards
and the notes review panel are configured by `mint.ui.spaces.configure`: on every desktop and over full-screen apps
(`CanJoinAllSpaces | FullScreenAuxiliary | Stationary | IgnoresCycle`), status level plus one, never hidden when Mint is
not the front app. They open on the display with the call window (the front app's biggest window), else the one under
the mouse. While one is on screen a `SpaceWatcher` listens for Space and display changes (notifications only, no timer;
registered when the window appears, removed when it goes) and moves it to the display the user is on and to the front.

**Who said what** (`mint.tools.meeting_speakers`, `meeting_active`). Once the call has ended, the notes worker cuts the call
track where the speaker changes (Sortformer's turns only mark where; `speaker_runs`, `cut_windows`), gives every piece a
CAM++ voiceprint (the voice lock's model, loaded for the job and freed) and groups the pieces of the whole call into
voices (`group_voices`: average linkage on the voiceprints, the diarizer's label as a small hint, two labels in one
2-minute Gemini piece never one voice). A voice is named only by evidence with a confidence (`decide`: noisy-or of the
sources, a name must beat the runner-up by 0.25 and belong to one voice; below `CONFIDENT` = 0.7 it stays `Others (n)`):
the Meet window's speaking indicator (`meeting_active.Sampler` reads `[data-participant-id]` tiles in the user's Chrome
through the CDP bridge while a Meet call records, about 0.2 CDP calls a second, only if Chrome is already allowed;
`active_evidence` lines it up with the voices and finds the clock offset), a voice Mint knows (`meeting_voices`), the
only guest on the calendar, a self-introduction, or the voice that answers "Name, ...?" (`talk_evidence`). The result
is `speakers.json` in the meeting folder (voices, names, how each was proven) and the labels of `transcript.md`; items
carry `voice` for tasks an unnamed voice took on, so `rename_voice` (the review panel's **Who is this?**, or "Speaker 2
is Sam") updates lines, notes and tasks together. The microphone's rows that are the call heard through the speakers
are dropped by `drop_echo` (overlap in time, then word by word, then a fuzzy copy test).

**Mint Copilot** (`mint.tools.copilot`, cards in `mint.ui.copilot_card`) runs only while it is on, as one worker
process (`python -m mint.tools.copilot`, a flock on `copilot.lock` says whether it lives), started by the voice tool or the
call pill's button. It reads the call's audio from the meeting recorder's files (`meeting_live.Tail`) or, without a
recording, from a private scratch recorder (deleted when it ends); transcribes on the Mac when a speech model is
installed; finds questions aimed at the user (name, nicknames, "you"); drafts a card with `llm.think`, then refines it
with read-only connector (`connector_agent.ask`) and web (`web_answer`) lookups. Cards are text only and excluded from
screen sharing. The scratch recorder is stopped and deleted by a small watchdog shell if the worker dies, and `copilot_scratch` sweeps leftovers (at worker start and, in a one-shot process, at Lite start). The call app's "never record" rule stops Copilot listening too. Pure parts (questions, dedupe, limits, card text) are tested without audio or a screen.
The profile (`mint.tools.copilot_profile`, pref `copilot_profile`) is asked once in a small setup window
(`python -m mint.ui.copilot_setup`, spawned by `copilot.start()` the first time and from Settings > Meetings); it feeds
the names used for detection, the answer prompt (role, work, meeting title and people from `meeting_context.event_now`)
and the start-of-call tips card. Precision: openers need the verb before the subject, `clean_heard` drops made-up text,
`join_slices` repairs sentences cut between audio slices, the user's own words (`Engine.said_by_you`) are never carded,
and the model's `is_question` / `confidence` / `grounded` fields gate each card.

## How a request flows

1. **Wake.** `mint.voice.wake` scores 80 ms frames on device. With a trained voice,
   `mint.voice.voicelock` checks the speaker before any audio leaves the Mac.
2. **Understand.** Audio streams to Gemini Live (`mint.app.session`). The phrase "Hey Mint"
   itself is cut out so it is not transcribed as a word.
3. **Act.** Gemini calls tools (`mint.tools.registry`). Direct routes come first: menus and the
   accessibility tree, AppleScript, the browser's own scripting, file and web APIs. The pointer
   moves only when nothing else can do the job (`mint.screen.ground`), and every action is
   checked by comparing the window before and after.
4. **Show.** `mint.ui` turns each tool call into an orb morph, a caption and a small flourish.
   None of it appears in Mint's own screenshots.
5. **Remember.** Turns go into the conversation history; facts into memory; tasks that took
   many steps or needed correcting become skills (`mint.knowledge.learner`). Plans are saved as
   they go (`mint.app.tasks`), so "where were we?" works after a restart, and the journal
   (`mint.knowledge.journal`) answers questions about any of it by date.

**Follow-ups.** `mint.core.recent` keeps what was just listed, found or opened (15 minutes, in memory). The router
(`mint.tools.router`) decides tool groups from the words alone (`decide_locally`, milliseconds, no network) when one
group is clearly ahead on its own words; otherwise a model decides (at most `MODEL_WAIT`, words as the fallback). The
context only adds: a follow-up (short, and it refers to the last result or names something in the listing) also gets
the files group, or the previous groups when its words name none; no group the request needs is ever dropped.
The snapshot (which tells the model to answer a local recommendation from the listing, not the web) is appended to the first tool result's context and to `find_tools`' answer only for a follow-up or when the files group was chosen.

**Running by itself.** `mint.tools.automations` checks its schedules and watchers every 15
seconds and hands what is due to the session through the agents' hub, as a message Mint acts on.
When the Python process has unloaded, it has already written the next due time to
`automations-next`; Mint Ear checks that file every 30 seconds and starts Mint in time.

**Watching a video.** `mint.tools.video` runs two jobs in parallel:
- speech: the site's captions (through yt-dlp), or `afconvert` audio sent to Gemini in two-minute
  pieces;
- pictures: AVFoundation samples about 100 small frames, picks the frames where the picture changes,
  and lays about 12 of them out on one contact sheet with their times.

A Flash model then writes the digest from the transcript, the sheet and the measured pace and
colours. Everything is cached per video.

## What a resting Mint costs

Mint stays loaded by default (`unload_after_minutes` 0), so a hover on the notch is answered at once. Asleep, with the
pointer away, nothing repeats on a short timer: every UI ticker (`gfx.pace`: notch, orb, island, agents bar, sharing
keeper, the notch views) falls from 30 a second to a calm 1 s and then to `gfx.STANDBY` (30 s) once nothing has
kicked for `gfx.LIVELY` seconds and its hover zone is armed (`gfx.rest_pace`). Whatever can change what the notch shows
calls `gfx.kick()` / `kick_soon()`, which runs every resting ticker now at its fastest pace: the pointer reaching
the hover zone (a tracking area, no polling), words and state changes (`hud._touch`), settings and screen changes
(`gfx.follow_changes`), agents' news (`agent_watch` `on_change`), the battery, music, menus, and a pressed button near
the top edge (a global mouse monitor: macOS sends Mint no hover events during another app's drag). A tool whose state
the island or notch shows calls `mint.core.nudge.poke()` where it changes it (or keeps it in a `nudge.NudgeDict`);
`gfx` registers `kick_soon` as the listener. A new source of
change must kick; a new repeating timer must use `gfx.pace` and `rest_pace`. Background loops sleep on events
(`threading.Event.wait` without a timeout) rather than a clock, and ask which processes run in-process
(`mint.core.procs`) instead of starting `pgrep`. `tests/test_notch_standby.py` builds a real notch off screen and
fails if a repeating timer faster than 5 s is left on the run loop.

## Safety by construction

- Password fields are never typed into, and secrets are refused by the file, memory and skill
  writers.
- Sending, submitting, deleting and quitting need an explicit request, and the same message is
  never sent twice within two minutes.
- AppleScript cannot run shell commands; the shell tool is off unless `MINT_ALLOW_SHELL=1`.
- "Stop" (`mint.app.control`) cancels queued clicks and keys immediately.

## Data on your Mac

The installed app runs from `~/Library/Application Support/Mint`: keys (`.env`, mode 600),
`settings.json`, `custom.json`, `agents.json`, `memory/`, `skills/`, `voice/` (your enrolment),
the conversation history, `tasks.json`, `automations.json` and, when it is on, `timeline.jsonl`. Logs go to `~/Library/Logs/Mint/mint.log`. None of this is in
the repository.

## Tool calls and the Live server

While a tool call is pending, any realtime input to the Live session (text, audio) is read by the server as the
user talking over it and cancels the call (`tool_call_cancellation`). `Mint._send_note` therefore holds Mint's own
notes (nudges, corrections, carry-on) until the call has its answer, and the "reading ..." line is only shown, not
sent. A cancelled call goes on in the background (`background.detach`). `background.duplicate_of` and
`Mint._duplicate_call` make a repeated call join the running or just-answered one (reads in `background.FUZZY` match
on the same text after a small clean-up: case, quotes, trailing punctuation, please/now), and `background.SAME_TOOL_MAX` caps background calls of one tool. The answer of an interrupted read
is reported once by `background.report` and said to the user.
