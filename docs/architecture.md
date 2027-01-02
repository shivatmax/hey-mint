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
| `mint.app` | Startup, the Live session, lifecycle | `main` (entry point, flags), `questions` (every question waiting for the user - screen work, jobs, the guard - in one shape; an answer reaches only that question), `outcomes` (how things ended, in memory: the result card and the menu's "Recent"; writes `menu-work.json` for Mint Lite's menu, only when it changes), `star` (the one ask for a GitHub star: counts finished jobs in the `star_ask` setting, picks a quiet moment, shows once ever), `session` (audio in/out, tool calls, wake/sleep, reconnects), `autopilot` (finishing multi-part requests), `control` (stop), `power` (quit, login item), `ear` (hand-over to the low-memory listener), `desk` + `upkeep` (Settings on its own and the background upkeep while "Notch and chat" is off), `tasks` (plans that survive restarts: sub-steps, replanning, resuming), `background` (a job's worker: its tools, its turn on the screen, the check before "done"), `job_store` (jobs.json: jobs cut off by a quit are offered again, never restarted), `instant` (simple voice commands run locally), `pending_work` (no "done" before the outcome: STARTED results, finish messages, corrections, the line said during a long read), `use_server` (the socket for jobs from other AI apps), `telegram` (remote control from your own Telegram bot: pairing, live mirror, buttons, voice notes), `updater` (in-place updates from GitHub releases), `report` (Report a problem) |
| `mint.core` | Shared configuration and services | `config` (keys, models, the system instruction), `prefs` (settings.json), `custom` (custom.json), `jev`, `llm` (Gemini requests for background jobs, with retries across models), `pools` (autorelease pools for Mint's own threads: a thread that calls AppKit wraps each pass in `with pools.pool():`, or its objects are never freed; the session's loop comes from `pools.new_event_loop()` and executor jobs are wrapped by `install_thread_pools()`), `logs` (capped append-only logs for child processes), `logsafe` (masks keys and passwords in what Mint writes to its own logs), `clock` (today's date, for a model), `hotkeys`; `hotkeys` also reports key release and watches single modifier keys (`ModifierHold`), `usage` (tokens per model per day), `recent` (short-term working context: the folder just listed or opened and the last result, handed to the model and the router for follow-ups) |
| `mint.voice` | Listening and speaking | `plain_mic` (the microphone without voice processing: an AudioQueue on one chosen device; an AVAudioEngine input would take hold of the default one first and put earbuds in call mode; `launcher/ear/PlainMic.swift` is the same for the Ear), `engine` (AVAudioEngine with voice processing - only in a conversation: never with the mic off (`mic_off`) or, while waiting for the wake word, while another app plays sound (`media`, from `devices.others_playing`, polled with the call check), since it ducks every other app; rebuilt rarely: resting only stops it, a "setup changed" notice rebuilds only if the devices or format really changed, and nothing automatic rebuilds it while Mint speaks - but a stopped engine is not speaking: it is started again; a start or rebuild mid-reply schedules again what was not yet played, and while audio is queued a one-shot check notices a reply that makes no progress (the first buffer after a start gets 4 s, for a waking Bluetooth speaker), starts the engine again - at most 3 starts in 30 s that did not lead to playback, on any path - and then gives it up (what is still queued is cleared) in the log instead of silently; a call taking the speaker drops what was queued), `wake` + `features` (the "Hey Mint" detector), `voicelock` + `enroll` (speaker verification), `hearing` + `vocab` (words it gets wrong), `voices`, `dictation` (hold a key, talk, clean text pasted at the cursor), `loud` (loudness, gain and the microphone's format without numpy, for Mint Lite), `turns` (whose turn it is: a cut-off reply stays dropped until the server ends that turn, the end of the user's speech without a voice lock, the few seconds of audio kept while reconnecting), `wake_train` (train a custom wake phrase on this Mac) |
| `mint.knowledge` | What Mint knows | `conversation` (history and rolling summary), `memory` (one fact per block; Jev or Gemini recall; keeps earlier values; daily tidy), `journal` (what happened when: `recall_history`), `timeline` (the opt-in activity timeline), `screen_memory` (the opt-in screen memory, below), `teach` (skills from one demonstration), `skills` (Markdown how-tos by category), `learner` (writes skills from experience) |
| `mint.tools` | Everything Gemini can call | `registry` (declarations and dispatch), `harness` (files, web, browser, menus, scrolling, AppleScript), `wanted` (does the request ask for this risky action, or only contain its word? also for a reply to a notification), `webgoal` (multi-step web tasks in one tab), `chrome_script` + `cdp` (the two ways into Chrome), `everyday` (calendar, reminders, notes, mail drafts), `clipboard` (clipboard history, pins, Keychain secrets, screenshots), `apps`, `browser_choice`, `workspace`, `work` (long tasks), `video` (watching videos: captions or transcription, keyframes, digest), `automations` (schedules and triggers), `meetings` (meeting recording and notes, with the `MintRecorder` helper), `meetings_mcp` (a read-only stdio MCP server over the Meetings folder for other AI apps: list, get, transcript pages, keyword search; standard library only, started by the AI app, never by Mint; Settings adds it to Claude Code and Codex as `mint-meetings`), `use_mcp` (the stdio MCP server through which another AI app hands the running Mint a screen job; standard library only, see *Jobs from other AI apps*), `rewrite` (editing selected text), `sheets` (documents to .xlsx), `tidy` (folder clean-up with undo), `mac` (brightness, keep awake, Do Not Disturb, window layouts, music, Night Shift), `screenrec` (screen recordings, with the `MintScreen` helper), `extra` (skills, memory, expressions, marks, moving the orb), `trackers` ("let me know when it's done"), `cards` (answers as island cards), `drawn` (`draw_card`: hand-drawn explainer cards for any subject, one card or a series; validates the model's steps and pieces and splits an overfull card onto the next), `convert` (OCR to clipboard, tables to .xlsx, documents translated and converted), `video_edit` (voice video editing with QA), `agentapps` (drive the ChatGPT and Claude apps), `notifications` (read and act on Notification Center), `undo` (the undo journal), `accounts` (Google through Internet Accounts), `hub` + `mcp_client` (connectors to apps' own data over MCP), `composio` (optional: more apps through Composio with the user's own key) |
| `mint.screen` | Seeing and acting on the screen | `browser_page` (the operator's view of a browser: address, loading, `goto` in a tab of its own, page text, and which addresses need a yes), `axkit` (Accessibility), `ground` (finding the control you meant), `ocr` (on-device text recognition), `vision` (screenshots for the model), `pointer` (finding words and marking them), `memory_sources` (screen memory's reads of the front window), `hands` (every click, drag, scroll, key and piece of typing the screen operator does, by the quietest route: Accessibility, then Mint's background pointer, the real pointer last and handed back; borrows the front only for a step, never switches the user's Space), `stale` (right before acting: is the target still what the model saw - the control re-read, and a small patch of the screen compared), `live_brain` (Gemini Live deciding the operator's steps, in one session kept for the job), `browser_history` (a site or page by name: history, open tabs and the web at once, with whether each answers; and the guard against made-up addresses), `operator` (the screen operator: it works in one app's window - pictured alone, even behind the user's windows or on another Space - with a plan, ranked elements, verify, close-ups and step batches; a reviewer and per-app rules for steps that can't be undone; a pause is continued, not restarted; one run at a time with a line of up to six, changes read before the next step, and a background job's run reports to its job), `repeat` (off by default: keeps a checked run's steps by control name and replays them as a stand-in brain inside the operator's loop, so the same rules apply; strict request matching, hands over to the model at the first doubt), `outside` (what differs for another AI app's job), `keep_out` (password apps, macOS's own questions, privacy switches, dangerous commands), `risk_words` (risky buttons in other languages), `terminals` (is a terminal waiting for a password) |
| `mint.ui` | Everything drawn | `presence` (menu bar and wiring), `hud` + `orb` (the orb, its face and morphs), `chat`, `settings`, `brain` (skills and memory window), `effects` + `flourishes`, `emotes`, `motion` (60 fps paths and tricks), `marks`, `critters` (agents as creatures), `labels` (pure, no AppKit: tool ids to plain words, fenced outside text removed, counts "9+", "+N more" caps for the notch, bar and agents lists), `sharing` (screen-share visibility), `tutor` (step-by-step guides on screen), `island` (the orb morphing into a recorder, cards, lessons, drop target - Dynamic Island style), `teach_fx` (the pointer ring and click captures while teaching), `sketch` (pure, no AppKit: a drawn card's layout - boxes laid out from their arrows as a flow, cycle, tree or message sequence, arrows routed round other pieces, formulas, formula triangles, numbered steps, groups - its hand-drawn strokes, their timing to the speech, a series' timing, pagination and zoom) + `card_desk` (pure: the screen the user is on, the zoom, where open cards go - centred, side by side or cascaded - at most 3 open, dragging) + `drawn_card` (draws cards with CAShapeLayer strokeEnd animations in non-activating panels, drag to move, a close x on hover; no timer while shown, one call-later per card still to come in a series, everything freed on close), `clipboard_window` (the orb turned into the clipboard card), `onboarding` (the first-run welcome window: profile, voice, permissions, shortcuts, tour; its last page lists what is still off), `answer_window` (answering a question by typing: the only key window of the set) |
| `mint.agents` | Background agents | `runtime` (the hub and each agent's tool loop), `screen_model` (the user's own model for screen work: which can see, which run on this Mac, one call through `providers`, errors in plain words), `registry` (agents.json), `providers` (OpenAI: every agent runs on GPT-6 Luna), `codex` (OpenAI Codex runner), `team` (agents asking agents), `orchestrator` (the tools Gemini uses to delegate) |

`launcher/` holds Mint.app's Swift launcher and **Mint Ear**, which keeps the wake word
running in about 70 MB while the Python process is unloaded (Mint exits with code 75 to unload, or 77 when the pointer was on the notch just before: the Ear then starts it again at once; an older Ear treats 77 as an unexpected stop and restarts Mint, which is harmless, and both ship together in the app), and the **screen-control engine**
(`launcher/engine`, adapted from [jev-use](https://github.com/savka777/jev-use)). The engine
ships inside Mint.app as `MintEngine`; `mint.tools.desktop` starts it as a child of Mint on the
first `desktop` goal, so it shares Mint's Accessibility permission, and it quits with Mint.
It reads the front app's Accessibility tree, lets Jev choose each action, performs it and
checks the result, step by step until the goal is met.

**MintOpener** (`launcher/opener`) is the program in the icons of Mint apps in Applications. **MintScreen** (`launcher/screenrec`) records the screen, one window or a rectangle with
ScreenCaptureKit into an H.264 .mp4 (optionally with the Mac's sound and the microphone as AAC
tracks), leaving Mint's own orb out. `mint.tools.screenrec` shows a window or an area as a box
first and records only after you confirm it.

**MintRecorder** (`launcher/recorder`) is the meeting recorder. It takes a global Core Audio
process tap (the call's audio; the "System Audio Recording Only" permission) and the microphone
to two 16 kHz WAV files on one clock. `mint.tools.meetings` starts it when you click Record
meeting, stops it, and transcribes both tracks in parallel. On-Mac speech detection sets the
times, and Gemini writes the notes.
The microphone track comes from one device, opened with the Ear's `PlainMic` (never `AVAudioEngine`): `MicChoice.swift` takes
earbuds' own mic only when the call has it open already, else the one chosen in Settings, else the Mac's. Every 2 s it is
checked again, and so is the output device the system-audio tap keeps time with: what goes away mid-call is replaced.
The new microphone runs before the old one is let go, and one that won't open or gives nothing is left alone for 30 s,
then longer each time, while the next best records.

**A call's end and a recorder that dies** (`meetings._watch_call`, `_same_call`, `_restart_recorder`,
`meeting_parts`). `MintRecorder meeting-status` also says which processes of the call app hold the mic (`call_pids`)
and the titles of that app's windows, minimised and other-desktop ones included (`call_windows`). A recording binds to
the call app first seen on the mic: another call app taking the mic while the first still runs is another call and
never merges into it; any process of the same app is the same call (helpers hand the mic over). `call_apps` lists every call app on the mic
(`call_app` is only the first, which can flip), so the call goes on while the bound app is among them; if it has no
process on the mic and another app holds it, that is another call. A window list with no readable title says
nothing. The live tail and the Copilot follow the newest part. A Zoom call whose
"Zoom Meeting" window, once seen, has been gone for 8 s ends the recording at once even while Zoom keeps the mic;
titles that cannot be read (no Screen Recording permission, another language) never count as gone. If the recorder
exits without a "stopped" or "error" line, `_reader` starts it again as part N in `folder/parts/N` with
`part.json {"offset"}` (seconds from the recording's start): at most 2 restarts in 120 s (waits 1 s, then 3 s), 20
parts, none with under a minute of the 4 h limit left; then the recording is finished with the audio so far. The WAV
header is patched every 5 s, so a crashed file is read by its size. `meetings.process` joins the parts first
(`meeting_parts.join`): part 1 is `others.wav`/`you.wav`, gaps are silence, both tracks end together; it can be
interrupted (a `READY` marker) and is also run for a recording left over after Mint quit. The live transcript
(`meeting_live.Tail`, the Copilot) follows the newest part; "notes so far" joins all parts into a scratch folder. A part whose `part.json`
is missing or unusable is placed right after the one before it and is never deleted. Only "Words to spell exactly"
rewrite the transcript text; titles, companies and the other terms are hints to the model only.

**Notes that failed** (`meetings.resume_pending`: at start, and in Lite every 6 h and on wake) are picked up again,
`AUTO_RETRIES` times at most and only within a week (`auto_retries` in `meta.json`). When not one piece of the audio
could be transcribed, the meeting is "failed": no notes are written and an earlier transcript stays.

**What a recording needs** (`meeting_needs`). `missing()` asks whether a call could become notes: something that writes it down (a Gemini key,
or the voice model, by `meeting_transcriber`) and something that writes the notes (a key, or the chosen plan used for everything). `""` is
ready; else `key`, `model`, `both`, `either` or `signin` (the chosen plan is signed out). `meetings.start` refuses with it, Lite's `Detector` and the full Mint's `_offer_meeting_notes`
neither offer nor auto-record (nor write it in the recording log), and Settings shows it. `start` asks the chosen plan whether it is signed in (`ask=True`, at most 3 s); elsewhere the last known answer counts. The meeting
workers are new processes and ask once before they think (`llm.check_brain`). A key added during a blocked call is noticed
(`Detector.blocked`). Only what is certainly not set up counts: a failing check, a sign-in that could not be
checked or a key over its limit never stop a recording. The key is looked up in `.env` as well as the environment (`config.read_dotenv`,
`config.FROM_FILE`): Settings may write it in another process while Lite runs. `tell_once` keeps the pop-up to one per place
(`meeting_needs_told`), again only after it had worked meanwhile.

**Names in the prompts** (`meeting_words`). Up to 100 names and terms - "Words to spell exactly" (Settings ▸
Dictation), the invited people, their companies (from work addresses), the calendar title, then `voice.vocab` - go into
the on-Mac model's vocabulary, the Gemini transcription prompts and the notes prompt, so names are spelled one way.

**Ask your meetings** (`mint.tools.meeting_ask`). Transcripts (`transcript.md`, one line per turn with its time) and
notes are cut into ~700-character pieces stored in `meeting_chunks.db` (pieces, an FTS5 table - a small BM25 in Python
when SQLite lacks FTS5 - and one embedding per piece keyed by the text's hash, via `memory._embed`). A question is
narrowed by date words, `days` and `person` (`meeting_context.date_ranges`), ranked by words and by cosine to the
question, merged by reciprocal rank fusion (k=60), and the top 8 pieces go to one `llm.generate` call whose prompt asks
for `[n]` citations. `tidy_citations` drops numbers never given, repairs `[n2]`, merges runs and drops a "pile" over many
meetings; `citations_for` maps each number to meeting, line and time; `spoken` removes the brackets for the voice. Pieces
are embedded after a meeting's notes and minutes (the last hook step starts `meeting_ask.embed_meeting` on a daemon thread, time-boxed to 40 s with each request limited to 20 s; the notes worker waits for it, bounded, only after the notes lock is released and the review started) and, newest first up to 160, when a
question finds some missing; an embedding failure means words only for five minutes. Moving a meeting to the Trash calls `meeting_ask.forget`, which removes its pieces, search entries and any embedding no piece uses. Every removal (a delete in the app, a folder deleted in Finder, an edited meeting re-indexed) goes through one `_purge`: connections run with `secure_delete`, the FTS index is merged, the file vacuumed and the write-ahead log truncated, so the text is gone from the file. If another connection holds the database the purge retries for 3 s, then leaves a `meeting_chunks.purge` marker that the next `index_all` or `forget` pays; a delete racing a background index or embedding wins (the write transaction re-checks the folder, vectors are stored only for pieces that exist). The notes worker skips waiting for the embedding while other meetings are waiting for their notes, and otherwise waits at most 5 s. Deleting a meeting runs `forget` on a thread. A meeting is re-chunked only when `meta.json`, `notes.md` or `transcript.md` changed and the pieces really differ (an action-item change or a touch costs nothing). A question reads at most 4000 pieces in full (newest meetings first) plus its word hits. `meeting_search` actions `ask` and
`open_source`; the Notes window has an **Ask** button and `open_notes(folder=, line=)` (`NotesModel.show_source` marks
the line and scrolls to it).

**The meeting pill can be dragged.** Its body (`meeting_pill.MintMeetingPillRoot`) moves the panel by hand - no
`mouseDownCanMoveWindow`, so a click on the small pill still opens it - and the spot is kept as an offset from the
screen's top centre (`placed` / `offset_of`, pure), clamped onto whichever display it shows on, in
`meeting-pill.json` (its own file: Mint Lite's cached settings must not be written over the full Mint's).

**Meeting windows on every Space.** The meeting pill ("On a call?", the recording, "Notes ready"), the Copilot cards
and the notes review panel are configured by `mint.ui.spaces.configure`: on every desktop and over full-screen apps
(`CanJoinAllSpaces | FullScreenAuxiliary | Stationary | IgnoresCycle`), status level plus one, never hidden when Mint is
not the front app. They open on the display with the call window (the front app's biggest window), else the one under
the mouse. While one is on screen a `SpaceWatcher` listens for Space and display changes (notifications only, no timer;
registered when the window appears, removed when it goes) and moves it to the display the user is on and to the front.

**Calls in a browser** (`meetings.meeting_tabs`). A browser on the microphone is a call only while one of its tabs is one: by its
address (`MEETING_SITES`), or, for a Slack huddle, a window with no address and Slack's title next to an open Slack tab
(`huddle_window`: Slack fills an `about:blank` window from its own tab). Every running copy of Chrome,
Brave or Edge is asked for its tabs by process number (`browser_tabs`): a script by name may reach a coding agent's own Chrome,
often one with no window. Safari and Arc, and a copy that doesn't answer, are asked with that script.

**Who said what** (`mint.tools.meeting_speakers`, `meeting_active`). Once the call has ended, the notes worker cuts the call
track where the speaker changes (Sortformer's turns only mark where; `speaker_runs`, `cut_windows`), gives every piece a
CAM++ voiceprint (the voice lock's model, loaded for the job and freed) and groups the pieces of the whole call into
voices (`group_voices`: average linkage on the voiceprints, the diarizer's label as a small hint, two labels in one
2-minute Gemini piece never one voice). A voice is named only by evidence with a confidence (`decide`: noisy-or of the
sources, a name must beat the runner-up by 0.25 and belong to one voice; below `CONFIDENT` = 0.7 it stays `Others (n)`):
the Meet window's speaking indicator (`meeting_active.Sampler` reads `[data-participant-id]` tiles in the user's Chrome
through the CDP bridge while a Meet call records, about 0.2 CDP calls a second, only if Chrome is already allowed;
`meeting_ax.Sampler` does the same, as a preview behind `meeting_speaker_timeline_apps` (default off, and independent of the Meet switch: with it off no reader or Accessibility call runs; only a leftover note of Teams switches from an earlier run is still undone), for the Zoom, Teams and Webex apps by reading their windows through Accessibility once a second (a bounded walk: at most 0.8 s and 1,500-4,000 elements, read-only; only if Mint already has the permission, which it checks with `AXIsProcessTrusted` and never asks for, and the thread ends with the recording), writing the same `active.jsonl`. Zoom's own tile is also known by its "(me)" tag when the Participants panel is closed. The user's own tile is never written, and the rule is the same for every app: a reading is written only when the user's own tile or row is positively in it ("(me)", "(You)", "Myself video", or a participant whose full name (two words or more) is the user's from Settings, the calendar or the Mac account; names are compared without regard to word order, commas, accents, suffixes and middle names, and CJK names without spaces), and a short form ("Alex", "Alex M.") counts as the user but another person with the same first name does not; a reading cut short by its time or element budget never writes "nobody speaking". A reader whose recording is stopped during its own start is stopped too (Meet's reader as well). Teams is asked for its page tree once per call (again at most every 30 s while that fails), and the two switches it was asked with are put back exactly as they were (recovery never touches a call in progress: it waits while a reader of this process runs, a recording is on, or the Mint process named in the note is alive; a note in Mint's support folder lets the next call's reader undo them, in its own thread and only with the permission, if Mint died mid-call);
`active_evidence` lines it up with the voices and finds the clock offset), a voice Mint knows (`meeting_voices`), the
only guest on the calendar, a self-introduction, or the voice that answers "Name, ...?" (`talk_evidence`). The result
is `speakers.json` in the meeting folder (voices, names, how each was proven) and the labels of `transcript.md`; items
carry `voice` for tasks an unnamed voice took on, so `rename_voice` (the review panel's **Who is this?**, or "Speaker 2
is Sam") updates lines, notes and tasks together. The microphone's rows that are the call heard through the speakers
are dropped in two steps. First `meeting_echo` decides from the audio (`meetings._drop_leaked`, before the word check):
each track's WAV is streamed in 30 s chunks into a loudness curve (RMS per 10 ms; about 3 MB an hour of call); in 2 s
windows where both tracks have sound the microphone's curve is matched to the call's at lags of -0.2..2 s, and only when
a good share of the windows follow at one steady lag is there evidence of a leak (`find_leak`; none with headphones,
so nothing is dropped); the leak is then predicted (call curve at that lag times the gain, read from the same windows)
and a mic line is echo when the microphone stays within it, follows its shape and the call has sound
(`Leak.is_echo`), while a line with more than a sixth of its sound above the prediction (double talk), one where the call is quiet,
or one too short is kept. Then `drop_echo` (overlap in time, then word by word, then a fuzzy copy test) runs as the safety
net. It is a detector, not an echo canceller: the audio is not changed and the speech model reads the original mic
track (AEC3 / WebRTC would need a native build, and Apple's voice processing changed the mic's sound in the recorder).
Idea adapted from Yogurt's `echoDetect.ts` (see `THIRD_PARTY.md`); the report gets `echo_found`, `echo_lag`,
`echo_gain` and `echo_dropped`.

**Live transcript** (`mint.tools.meeting_live_log`, shown by `mint.ui.meeting_notes_window`). There is no second
transcription loop: the live session of `meeting_live` already transcribes the new audio of `you.wav` / `others.wav`
every `meeting_live_every` seconds (local model or Gemini within `meeting_live_budget`), and each tick now also appends
that text as short lines to `live.jsonl` in the meeting folder (`{"t": seconds into the call, "who": "You"|"Them",
"text"}`; one `write` per batch on an `O_APPEND` descriptor, so a crash leaves at most one cut-off line, which readers
skip and the next append ends; above 400 KB the file is atomically rewritten with its newest half). With `meeting_live`
off, paused, or in Low Power Mode nothing is transcribed or written. The Notes window opens a recording meeting on its
Transcript tab: while no `transcript.md` exists and the recorder really works on that folder (the one recording, or whose notes are being written; never a meeting that only `meta.json` says is recording after a crash) and `meeting_live` is on, that tab is the live view ("Live, rough - the full transcript comes
after the call."). A 2-second `NSTimer` exists only while that page is on screen; each tick does nothing when the
window is hidden, minimised or covered, and otherwise reads `meta.json` and the file's size/mtime and, only if they
changed, swaps the page's text in with one `evaluateJavaScript` call that keeps the reader's place (scrolls to the end
only when they were within ~48 px of it). When `transcript.md` appears the page is redrawn from it and the timer
stops. A slice that had speech but gave no text (budget used up, model error) is logged as "(not transcribed)"; each line carries `e`, the end of its audio chunk, so a restarted worker resumes after it instead of logging the same minute again. The recorder counts as working on a folder while it records, while it is being stopped, and while its notes are written; a live page also survives 30 s without that (the stop window) before it drops back. `meeting_notes action=live` passes the recording folder to `open_notes(key=...)`, so that meeting is selected even if Notes was open on another one, and it says DONE only if it was found. The page's script returns whether it found the page (acks carry a page generation, so a late answer of an older page is ignored), and the first scroll-to-end is retried until it did. The after-call transcript never reads `live.jsonl`; the voice tool `meeting_notes action=live` opens the window
on the call. Pure parts (split, bounds, reader, page text, model, script) are tested without AppKit.

**In-person meetings** (preview, off by default: pref `meeting_room_voices`, Settings ▸ Mint apps ▸ Meetings ▸ "Tell people apart in
in-person meetings (preview)"; `meeting_speakers.in_room`, `attribute_room`, `run_room`; `meetings._attribute_room`).
With the switch off nothing runs (no probe, no model load), the output is exactly what it was, and an existing room `speakers.json` with its names is left alone. The `Person` label aliases (`meeting_speakers.is_room`: `meta.json` says `room`, which every run sets or clears, so an old `speakers.json` does not count) apply to room meetings only, so a participant really called "Person" is a name everywhere else. A call is never
touched by this code: `attribute`, `group_voices` and `_Embedder` are unchanged, and a test compares a call's output
with the 1.2.0 function row by row. With no call app, everyone is on the microphone track and the call track is silent.
Main labels every mic line `You`, and this path must never be worse for the user's own words, so it does nothing unless
all of these hold: the switch is on, under 10 % of all the words came from the call track (`ROOM_SHARE`, yogurt's rule),
`meta.json` shows no call (`meetings._a_call`: no `app` and no `call_seen` in `meta.json`, which the recorder writes at the stop when a call app held
the mic at the start or was noticed later; no call link on the event; no failed call-track transcription; and the
system-audio tap worked: `meta["tracks"]["others"]` is not False and there is no "system audio" warning, since without
the tap the call's voices could be on the microphone. A silent call track, or an older meta without those keys, says
nothing. When unsure it is a call, so an in-person recording whose tap failed is simply not numbered), Mint has the user's voiceprint (the voice lock's processed and plain profiles), at least 4 lines of
1.4 s or more, and a probe of 8 lines spread over the meeting finds more than one voice (so a voice memo costs 8
voiceprints and the model is not loaded for a few lines). Then the mic rows get voiceprints and are grouped like a call
(`_group_rows`; more than `MAX_ROWS` = 600 voiceprinted lines are grouped on 600 spread evenly over the meeting, so a
late joiner is in the sample, and the rest join the nearest group: `_group_bounded`). `pick_mine` takes the voice closest
to the user's print (cosine >= 0.45) plus every voice that sounds like it (>= 0.30 to it and >= 0.45 to the print: one
person split into two clusters). The room is left alone (every line `You`) when no voice sounds like the user, when a
different voice is just as close (within 0.10), or when any other voice scores 0.10 or more against the print
(`CLEAR_GAP`: it might be the user far from the mic) unless at least 30 % of that voice's speech is at the same time as the user's own lines (`OVERLAP_SHARE`; one overlapping pair proves nothing). In practice that exception cannot fire today: the microphone's lines are consecutive speech stretches that never overlap in time (`_stretches`; Gemini rows end where the next begins), so a doubtful voice (0.10 or more to the print) is never numbered and the room is left alone, which is the safe outcome. Otherwise the user's
voices, and any line that sounds more like the user than like its own voice, are `You`; the other voices are
`Person (1)`, `Person (2)`... by first appearance; a line with no voice of its own (too short to tell) stays `You`: no
borrowing from a neighbour, no bare `Person`. Names are never guessed: only `rename_voice` (**Who is this?**) names a
Person. `speakers.json` gets `room: true` and `"room": true` on those voices, `meta.json` gets `room: true`; a
reprocessed meeting that is decided not to be a room loses the old room file, one whose try failed keeps it
(`run_room` raises on failure). A room meeting is never matched or learned against `others.wav`, whoever named a Person
(`meeting_voices.learn` returns at once when `is_room`). `_RoomEmbedder` (room only) stops when the model cannot load or after three failed
pieces in a row. One pass over the mic track after the meeting, nothing while recording. The mic track is not diarized
first, so two people talking in one stretch of speech without a pause share a voiceprint.

**Mint Copilot** (`mint.tools.copilot`, cards in `mint.ui.copilot_card`) runs only while it is on, as one worker
process (`python -m mint.tools.copilot`, a flock on `copilot.lock` says whether it lives), started by the voice tool or the
call pill's button. It reads the call's audio from the meeting recorder's files (`meeting_live.Tail`) or, without a
recording, from a private scratch recorder (deleted when it ends); transcribes on the Mac when a speech model is
installed (with `meeting_transcriber` "local" never through Gemini: `no_model` stops it and tells the user); finds questions aimed at the user (name, nicknames, "you"); drafts a card with `llm.think`, then refines it
with read-only connector (`connector_agent.ask`) and web (`web_answer`) lookups. Cards are text only and excluded from
screen sharing. The scratch recorder is stopped and deleted by a small watchdog shell if the worker dies, and `copilot_scratch` sweeps leftovers (at worker start and, in a one-shot process, at Lite start). The call app's "never record" rule stops Copilot listening too. Pure parts (questions, dedupe, limits, card text) are tested without audio or a screen.
The profile (`mint.tools.copilot_profile`, pref `copilot_profile`) is asked once in a small setup window
(`python -m mint.ui.copilot_setup`, spawned by `copilot.start()` the first time and from Settings > Mint apps > Meetings); it feeds
the names used for detection, the answer prompt (role, work, meeting title and people from `meeting_context.event_now`)
and the start-of-call tips card. Precision: openers need the verb before the subject, `clean_heard` drops made-up text,
`join_slices` repairs sentences cut between audio slices, the user's own words (`Engine.said_by_you`) are never carded,
and the model's `is_question` / `confidence` / `grounded` fields gate each card.

**Connectors to apps' data** (`mint.tools.hub`, `mcp_client`, the vault `mint.core.vault`). Each connector is a
`Service` (oauth, own_client, token, open, spec, composio) reached through Mint's own small MCP client; it counts as
connected only after its tools listed and one small read worked (`hub.test`). Its tools reach the model per request
through find_tools / use_tool (`mint.tools.diet`), never in the always-on prompt. **Composio** (`mint.tools.composio`,
optional) adds apps Mint has no connector for: the user's own Composio project key is kept in the vault (checked
with Composio first; form in `mint.ui.composio_setup`); adding an app makes a Composio session for that one app
(`POST /api/v3.1/tool_router/session` with its tools listed directly and Composio's helper tools off), opens
Composio's sign-in link if the app isn't connected there (polling its toolkit status only while that one request
runs), and then runs `hub.test` against the session's MCP address with the same `x-api-key` header. Only an app that
passed is shown (`composio_<slug>` in `connections/state.json`; the session address stays in the vault). App
sign-ins live in Composio's cloud. Mail, Calendar, Notes, Reminders, Messages and Finder are refused before any
request, by their words ("iCloud Mail", "text message", "Microsoft Outlook Calendar"). An app Mint connects itself
(Notion, Linear, Slack...) never goes through Composio unless the user says "through Composio"; an app found with
Composio's search is taken only on an exact name, and its name is cleaned and capped before it is shown or put in
the prompt. Only the app's own tools (`JIRA_...`) are listed or run, never Composio's `COMPOSIO_*` helpers or another
app's; their descriptions and argument text are cleaned of hidden characters and scanned like outside text (a
likely prompt injection loses its description, the tool stays); a result whose JSON says `"successful": false`
counts as a failure; Composio's and the app's error text (whatever its length, also in the status line) is capped
and fenced as outside data. The key is only sent to `composio.dev` addresses. With no key nothing runs: no apps, no
requests, no timer.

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

**The fixed prompt.** `config.SYSTEM_INSTRUCTION` says when to answer, look up, ask or read the front window, and
which messages are Mint's own. Most tools are hidden behind `find_tools`; `diet.prompt_line` names the everyday ones
(timers, reminders, calendar, files, selection, Mac switches, `browser`, `web_goal`) so they are one step. The budgets
in `tests/test_prompt_budget.py` (heaviest user, with and without the screen operator) and `tests/test_tool_diet.py`
keep it small.

**Follow-ups.** `mint.core.recent` keeps what was just listed, found or opened (15 minutes, in memory). The router
(`mint.tools.router`) decides tool groups from the words alone (`decide_locally`, milliseconds, no network) when one
group is clearly ahead on its own words (groups that share everyday words, such as videos and PDFs, also need one
word of their own kind, and a web request - Gmail, "this site", a form, flights - always gets the web group, with
`browser` and `web_goal` listed first); otherwise a model decides (at most `MODEL_WAIT`, words as the fallback; Gemini, which needs about a second, is waited for only when the words found nothing). The
context only adds: a follow-up (short, and it refers to the last result or names something in the listing) also gets
the files group, or the previous groups when its words name none; no group the request needs is ever dropped.
The snapshot (which tells the model to answer a local recommendation from the listing, not the web) is appended to the first tool result's context and to `find_tools`' answer only for a follow-up or when the files group was chosen.

**Claims and results.** After a turn, "I've sent it" or "Added to your calendar" is checked against a successful
call for this request (`pending_work.unbacked`, ledger in `autopilot`); with none, the model is told once to do it
or take it back. A call belongs to the utterance (`live.turn`), so late pieces of its transcript change nothing. When
the request only asked to look, a successful lookup backs how things are ("your standup is scheduled for 10"), never
a deed ("I've scheduled it"). A report counts when its sender flags it as success (`pending_work.Report`), or, from
a sender with no flag, unless it says it failed (`runtime.succeeded`). A "thanks" mid-turn starts no new utterance; a yes to Mint's own question does.
Questions about earlier work, offers, quotes and Mint's own notes are not checked. When every call
of a batch is a lookup (`Mint._TOGETHER`), they run side by side. A new session replays only whole history entries
(web text keeps its frame) and leaves out weather, scores, prices and times older than ten minutes.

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

## Web pages

Everything a page says (title, labels, text, address) reaches a model framed as outside text
(`core.untrusted`): the `browser`, `web_goal`, `switch_to`, `list_open` and `open_url` results, a
background job's running note, and the screen operator's element list in a browser. The tool's own
first words ("Clicked", "FAILED") stay outside the frame.

`webgoal.SNAPSHOT_JS` sees open shadow roots and same-origin frames (not cross-origin ones);
`chrome_script.INPUT_JS` sends events into them. `web_goal` uses its own tab, or the user's current
one when their words mean this page. When it stops for approval or a missing value the tab is kept
(`HELD_FOR`, 600 s) and `resume` continues there if the page is still the same; the guard asks again.

In a browser the screen operator also has `goto` (a new tab of its own, without activating the app)
and `page_text`, and `find` (below). `browser_page.url_risk` pauses an address that could carry data to a host the task
did not name. A page that is still loading is not taken as settled (`LOAD_CAP`, 3.5 s).

**Sites by name** (`browser_history`). `find` asks the browser's history, the open tabs and a web search at the same
time and connects to each host to see whether it answers (`answers`, kept 60 s). The history is read from the browser's
own `chrome://history/?q=` page through Accessibility, in a tab opened for the look and closed again
(`browser_page.Glance`: never the tab Mint works in, and the tab in front is in front again): the profile's files are not opened (macOS guards
them) and no history is kept or logged. The entries that match the words go to the model that works the screen, framed
as outside text and with token-like parts of the address cut (`shown`); `session._trace` leaves them out. `doubt(url)` guards `goto`, `open_url` and an address typed into the address bar: an address the user
didn't say and hasn't visited, for a site they named, is refused in favour of the one they have visited; a host that
doesn't answer is refused with what to do instead; asking again for the same one opens it.

Two approval words are dropped when Accessibility shows they cannot commit anything
(`operator._enter_field`, `_opens_draft`, `browser_page.focused_field`): "send" and the typed words
for a plain Return in a search box or the address bar (only the first action of a batch; `act` looks
again before typing), and "reply" for a button or the Mail menu command that only opens a draft. The
table of cases is in `tests/test_browser_jobs.py`.

## Steps run while the reply is written

A `steps` reply is run as it streams (`operator._Live`, fed by `claude_plan._Session.ask(on_text=...)` from a session
started with `--include-partial-messages`; prefs `operator_stream` turns it off). Only Claude: the ChatGPT CLI, the
screen-model providers and both Gemini brains either give no partial text or one action per reply.

- **Before the first step** the reply must be the object itself and have said `"action": "steps"` and `"risky": false`
  before `"steps"` (`_StepReader`); `SYSTEM` asks for that order. Anything else runs when the reply is complete.
- **Whole-turn holds** (`_may_stream`): guided runs, another app's job, kept steps, an approved step (a yes is to
  exactly one batch), two recent bad steps, a step being repeated, an unseen background click still pending.
- **Each step** gets the batch's checks just before it runs: Stop, a change from the user, the batch rules, the
  name/number check, app rules, risk words and the reviewer, then `act` with its fresh look and password rule. The
  first one that can't simply run ends the early running.
- **A step needing the user's yes:** the steps before it have run; it and the rest are asked about as one batch, and
  the model is told what ran (`Run.carry`).
- **Nothing runs twice:** the whole reply must start with exactly the steps that ran (`_Live.whole`). A reply that
  breaks off, changes or isn't valid runs nothing more, is not asked for again, and the model is told which steps ran.
  A new path that runs a step must keep this.

## Without Gemini: everything on this Mac

`mint/app/local_live.chosen()` decides (pref `runs_on`; with none set, no key and the models here). `session.py` talks to
Gemini through one connection object. `LocalLive` is that object made of local parts, so the notch, the guard, history,
stop and undo are the same code as with Gemini:

```
microphone -> end of speech (voice/turns) -> words (voice/local_speech) -> one action (core/local_brain + app/local_actions)
           -> Mint's own tool, run by session.py -> what to say -> sound (voice/local_voice)
```

- **One short form instead of 160 tools.** A model this small says "I've opened it" and opens nothing. So it fills in one
  JSON form with one of 16 actions (the engine lets it answer nothing else), and `local_actions` does the rest in code:
  numbers, times and addresses are read from the user's own words, and the goal of a job is always what they said.
  Mint's own version is not among them: `_own_update` sends such a request to the updater, and an answer that claims to be the newest
  is replaced by a look (`pending_work.says_newest`). As a 17th action it made the 2B model take "is Chrome up to date" for it.
- **Said to Mint, or in the room?** (`LocalLive._for_mint`, `listening.heard_here`) Decided before anything else is done
  with a follow-up, so that talk in the room neither ends the answer being given nor gets one. Only words
  that can't be meant for anybody else skip the model ("open ...", Mint's name, the answer to its question); for the
  rest it says how far it leans to "said to me" (one letter and its probability, 0.3 s). Tried on 225 sentences in six
  languages: about nine in ten requests kept, eight in ten others ignored. "Stop" never waits for this, and nothing is
  done while newer words are still being read (5 s at most): they may be "no, the other one". It can't hear a tone of
  voice: "no thanks" to somebody at the table ends an answer too. A sentence of
  Mint's that a cough or talk in the room cut off goes on from there.
- **Speaking again before it has answered** (`local_again.said_again`): "okay" changes nothing, "never mind" drops the
  request, "no, at six" corrects it, "that I will be late" goes on from it, and anything else is done after it. Once
  something was done or said, new words end it, as with Gemini. News (a timer, a job) spoken over is told again.
- **Who works where** (`screen/local_web.Here`, one more brain for `operator._brains()`): on a website the page model, in
  apps the list model. When one gives up on a website the other goes on from there, once, and is told what was done.
  When the job names an app while a website is in front, the 4B model says where it begins (`BEGINS`).
- **Work inside apps** (`screen/local_screen.LocalBrain`) uses no pictures: small talking
  models point badly at them. One step goes like this:
  1. `rows()` turns the window into lines and names each control as a person would: "press Hallway: more (+)", "press
     Share (Old notes)", "press Desk light to turn it on". A bare sign gets the words of its own card or its own part of
     the line. Every step starts with the same few words on purpose: the model picks a line word by word, and an unusual
     first word is never picked.
  2. The request is split once into parts ("the reply is on", "it is saved"). After each step the model says for each
     part whether it is true; the job is done when all are. Before that is believed, it is asked whether a button that
     would finish it ("Confirm booking", "Add to cart") is still there.
  3. `possible()` takes out what makes no sense: a control that was used, a number's button that goes the wrong way, the
     other rows once the named one was dealt with, the other days once Monday is chosen, extras nobody spoke of, and
     anything that deletes, undoes or pays when they didn't ask for that.
  4. The model picks one of the lines that are left. A box or menu that just opened is asked about by itself first.
     "Nothing here fits" gets a second, shorter look: what the last step brought up, then the lines that speak of what is
     missing. A number that was said of a thing ("two adults") is set by code, without the model.
  5. Before a button that finishes ("Search", "Add to bag") it is asked whether a choice they named is still open. After
     "Save" or "Send", four steps without progress end the job, and Mint says what it couldn't see.
  6. Text that is already in a note or a document stays: new words go under it. Only "replace", "rewrite" or "change the
     note to ..." puts them in its place, and a half-written message is replaced only after a yes.

  Every step still goes through the operator's own checks. Only a brain marked `apps` in the catalog may do this.

  How good is the list model? On the 52 practice jobs this was built with it gets all right, and that number says nothing: on two
  sets of 12 jobs it had never seen (worded loosely, up to ten steps) it got 6 and 5 right, at about 2.5 seconds a step.
  Short jobs mostly work, long ones often don't. Letting the model write a sentence of reasoning before each pick made it
  worse (1 of 12) and slower. Measure a change on jobs you have not looked at.
- **Work on websites** (`screen/local_web.PageBrain`): MolmoWeb 2 was trained for this one thing. It gets the picture of the
  page (cut out of the window, at most 1280 px wide), says what it thinks and gives one step: click there, type, scroll. It
  is asked in exactly the messages it was trained with.
  - *What needs a yes.* Its steps go through the operator's checks like any brain's, which judge the name on a button. It
    never marks a step as risky by itself, and a button can have no name or only say "Yes", so `_commits` looks at what it
    thinks. When its words speak of paying, sending, deleting and the like (`_speaks`), the talking model is asked whether
    this one press does that (`COMMITS`); without the 4B model, which is the better judge, the 2B one first says whether a
    button of that name can commit anything (`BY_NAME`). When it can't tell, the user is asked. Return and the space bar count as a press,
    except Return in a search box. On a checkout page, a button without a name (or one that only says "Yes") always needs a yes. A yes is for the page it
    was given on: another address, title or picture around the place, and it is asked again. A yes or no with more in it ("yes, the red one") puts the step off;
    the talking model says whether it changes the job (`CHANGES`, in `Here.decide`: never under the operator's lock).
  - *When it is stuck.* The same step twice for nothing, or the same step from the same page for the third time (a switch
    turned on, off, on), ends its turn, and so do 25 steps on one task. When its last words have a "not" in them, the
    talking model judges whether that means "I couldn't" or is the answer ("they don't deliver to India").
  - *How good is it?* See the table. The jobs take 2 to 11 steps, were written by somebody who didn't know
    the code, and nothing was tuned on them. On eight easy jobs of a few clicks the 2B model got all
    right. A "done"
    is not always true: the 4B run had one.

  | Works on the page first | 12 new jobs right | A job takes |
  |---|---|---|
  | The list model (Qwen 3.5 4B) | 4 | 31 s |
  | MolmoWeb 2 (4B), then the list model | 10 | 51 s |
  | MolmoWeb 2 (2B) alone, as on an 8 GB Mac | 2 | 38 s |
- **The engine** is llama.cpp's `llama-server`, a helper process on 127.0.0.1 with a port and key made for that run. A
  small shell holds the other end of a pipe from Mint and stops the engine when Mint ends, however it ends. One brain is
  loaded at a time (on a website job a question to the talking model costs about 1 second to change over, and about 6 seconds back,
  the next step included); its picture half is a file of its own, loaded only for a question with a picture.
- **Memory.** Loaded on the first request, let go after `LINGER` seconds, at once when the system reports pressure, and
  not loaded at all while it is very short (`TooTight`). Work nobody waits for (`llm.here`) does not load it on a small Mac.
  Mint is several processes (the full one, Mint Lite, the notes helper): `engine.lock` in the models folder says who has a
  model, and touching `engine.wanted` asks that one to let go when it is quiet (not in the middle of a job: `on_a_job`, `job_over`). Below `ROOMY` the second waits for it (at
  most `OTHER_LETS_GO` seconds, then `TooTight`); from there on both may be loaded until the first is quiet. Memory
  that gets short while a brain is loaded, and stays short, also ends the hearing and voice helpers of that process, after
  `HELPERS_QUIET` seconds without work; without a brain they go by their own clocks.
- **Files** are pinned by revision, size and sha256 (`core/download.py`), fetched only when the user asks.
- **Plain Gemini requests** (`llm.gemini`) go to the same brain when Mint runs here. Sound, video and long documents
  raise an error there, as when Gemini is down. A connected plan of the user's own (Claude, ChatGPT, Google AI) goes first.

Adding a brain: an entry in `local_brain.CATALOG`. Give it `apps` only after it finishes whole jobs and stops by itself;
the 2B model goes on pressing switches after the right one. One marked `web` only works on pages: Mint never talks with it.

## Who looks at the screen

`operator._brains()` orders the models that decide screen steps. With prefs `screen_model` empty (the default): the
thinking plan if it is one, then Gemini Live, then Gemini computer use. With a model picked, `OwnModelBrain` goes first
and **alone** unless `screen_model_fallback` names that same model. It calls `providers._call` for exactly that
provider and model, never `providers.chat` and its backup chain. The promise this keeps: with a local screen model and
no permission, no screen picture leaves the Mac for screen work. It rests on four things, each tested in
`tests/test_screen_model.py`: the brain list has nothing else in it (and `_loop` takes no fallback from a brain with
`keeps_pictures`); a run paused with another brain is handed to the user's model; a provider that no longer exists is
an error, not guessed as OpenAI; and the shared HTTP client never proxies localhost. A new code path that sends a
picture of the screen somewhere during a run has to respect `screen_model`.

## What a screen step sees

Each turn the model gets one picture and a list of controls. The list (`operator.elements_text`) gives a control's name,
what it holds (cut to 40 characters, 900 for the whole list) and its state; a password field's content is dropped where
it is read (`ground.inventory`). Controls scrolled out of view are named on one line, and `reveal` reaches them. When
the pictured windows cover less than 60% of the display, only the area around them is captured (`operator._crop`):
nothing else is drawn in that picture, and `Shot.origin`/`scale` map pixels back to screen points. The stuck check names
a step by what it acts on, not by its list number, which changes on every look. The log has one `times:` line per step
(look, read, think, act, settle).

**What it keeps out of** is in `screen/keep_out.py`. Windows of password apps are left out of the picture's window list
(`operator.capture`, `vision.grab_screen`), their text is not read, and a job that goes into one ends. macOS's own questions
(processes such as UserNotificationCenter and SecurityAgent) are never clicked or typed into. A switch under Privacy & Security and a terminal
command that `guard.shell_danger` calls destructive need a yes. `screen/risk_words.py` has the buttons that delete, send or
buy in other languages, for short labels only; a word that mostly means something else ("ordenar" sorts) is left out.

**A check** (`operator._verify`) can name a state ("on", "off"). Without one, a switch that is off is `unsure`, and so are words
the run typed into a search box and never sent (`Run.typed`).

**Keys** go through `tools/keyboard_layout.py`: which key gives the character on the user's layout, read on the main thread
only (the calls can crash elsewhere). Several lines are pasted in one piece where Return may send. `screen/terminals.py` knows
a terminal that is waiting for a password.

**Gemini Live** (`live_brain.GeminiLiveBrain`) keeps one session for the job. Its first turn has the request, the picture
and a list of 45 controls (`elements_text(most=, about=)`); it answers only by calling `act` (up to eight steps) or
`finish`. What came of the call goes back as its result, and the next picture right after it as a turn of its own. Things to know before changing it:

- A picture inside a call's result reaches the model as a thumbnail: small buttons were missed by 20-70 px and small print
  misread (`bench/live_sight_probe.py`). So `_turn` sends the result first, marked `SILENT` (no answer wanted yet), then the
  picture. A picture sent before the result isn't seen at all.
- An ordinary flash model on a free key answered the same picture in 6-60 s or with a 503 (27 Dec 2026). That is why
  Live is first, and why the voice's own model and key are tried last (`candidates`).
- Every turn pays for the conversation so far. Past `CONTEXT_MAX`, or near the key's tokens a minute, the next step
  opens a fresh session on another model or key with a recap and the model's own notes.
- An element is named by id **and** name ("e12 Multiply"), and the name wins (`operator._by_name`): with ids alone the
  model picked the neighbour in a grid of buttons.
- The end of the turn that called a function is only read with the next answer (`_answer`). Talk with no step in it is
  cut short after `TALKS_S`; nobody hears it.
- `finish` has to say what on the screen shows each part (`seen`). "Not seen" sends it back once, and so does giving up
  on something the user did before without having used `find`.

**One request, one pair of hands.** A guessed address that is no good hands the request, as the user said it, to the
operator (`page_check.handed_over`), but only when it is all there: it names that site, nothing was said before it in the
same breath, and nothing that changes something ran for it (`harness.changed_something`: anything not in
`_CHANGES_NOTHING` counts). Else the voice model is told to call `operate` with what is left. While the operator works on the request of this turn (`operator.of_this_turn`), the voice model's own
clicks and typing are not run (`harness.by_hand`). `web_goal` in a conversation goes to the operator when no TypeSafe key
is set (`registry._web_goal`).

**Mint's own jobs on a Gemini key** (`agents/live_chat.py`). `providers.chat` for the runners `mint` and `detached` asks the
ordinary Gemini model and, when that fails or takes longer than `HEAD_START` (`THINKING_START` for a job that needs thought), a Live model beside it
(`race`); the first answer counts, and a model that queued twice in a row is left out for 90 s. A Live step is a session of its own that gets the job so
far as text, results as JSON strings so that a page can't speak as the user (`_told`). It is given the tools that fit
the job (`_fewer`) and can ask for others by name: all of them in full would be 25,000 tokens a step, and a free key has
65,000 a minute.

**Whose document** (`operator._not_over_theirs`): when a new document was asked for, typing into (or selecting all of) a
text that was there before is refused until a new one was opened.

Gemini computer use gets the list on every turn (positions 0-999, like its clicks). It has no system prompt or custom
functions: Google's documentation shows them only for the browser and mobile environments. An action Mint's hands don't
have (holding a button or key, middle click) is answered with what to do instead.

## The chat keeps the order things happened

- A reply is one bubble. `session.py` says when it is complete (`ui.reply_done()` at the turn's end); the next words start a new bubble
  (`hud._another_reply`), except the last words of the same sentence that arrive just after.
- A job on the screen has one line that changes with it (`nudge.job`, sent by `operator._launch`): working on it, worked on it, paused,
  stopped, couldn't finish. "On it." said just after the job began goes above its line, everything later below it.

## Voice off, with the notch and the chat

The setting `voice_on` ("Voice", Settings ▸ General) is above the two quick buttons `mic` and `voice` (spoken replies). Code asks
`prefs.hears()`, `prefs.speaks()` and `prefs.muted()` (the microphone button is off, which is worth a sign), never `mic` alone.

- Off, Mint is paused as with the microphone off, `Presence` registers no talk keys, and the notch, the chat and both menus leave out what
  is only for talking. The state shown is "Ready", not "Mic off".
- `Mint._load_wake()` loads the wake word only when `hears()`: it costs about 37 MB, and freeing it inside the process gives macOS nothing
  back. So a Mint that had it loaded when Voice went off restarts once (`_unload_watch`), after `updater.idle_enough()` says nobody is
  there and `_can_unload()` says nothing is under way.
- `paused` doesn't hold work back when nobody could have spoken: `_goes_on()` lets the autopilot and "the permission is on now" carry on with
  a typed request. Mint's own Meet call lifts `paused` for the call alone, without the Mac's microphone (`_meet_begin`).
- The voiceprint isn't loaded or renewed until Voice is on again (`refresh_voice_lock`).
- The launcher reads the same setting (`Settings.voice` in `launcher/ear/Listener.swift`): with Mint unloaded, it doesn't listen.

## Only the small apps: "Notch and chat" off

The setting `assistant_on` (Settings ▸ General) decides whether the full Mint is ever loaded. The launcher reads it before every
start (`launcher/ear/Start.swift`): off, nothing starts `python -m mint`, no wake-word listener runs, ⌘J and the notch are gone and no
automation is waited for. The launcher (about 10 MB) then only watches `settings.json` through a kernel event, to start Mint when the switch goes on.

- **Mint Lite** goes on as always (dictation, clipboard, meetings, files, windows, the Mint apps, the menu bar icon). While it is off,
  Lite also answers Finder's "Mint File Actions", and its menu has no rows for the voice.
- **Settings** opens in a process of its own, `mint.app.desk`: the same window without the voice, the agents or the Gemini SDK. It ends
  20 seconds after its last window is closed, unless an update, a download or a sign-in is still under way.
- **Upkeep**: what the full Mint does in the background - new versions of Mint and of the Mint apps, deleting old recordings and
  old screen memory - is done by `mint.app.upkeep`, a process Lite starts twice a day in a quiet moment and that ends when it is done. Before it puts a new Mint in, it reads the
  settings again and asks Lite whether it is busy (socket command `work`): with Settings open, Notch and chat on again, a recording, a file
  being converted or a Mint app whose own program runs (`lite_apps.Service.at_work`), it leaves the update for the next hour. An update somebody asked for in Settings, offline or closed too early,
  stays in `update.json` ("requested") and is this process's at the next quiet moment, with automatic updates off too.
- **Switching** ends the running process with exit code 79, and the launcher starts the right one again, onto Settings.
  Switched on while Settings is still downloading or installing something, Mint starts when that is done (30 minutes at most); the
  page says so and has "Start now".

## Dictation, Clipboard, Files and Meetings: on, off or removed

`mint.core.parts.SWITCHED` maps each of the four to its setting (`dictation_on`, `clipboard_on`, `file_actions_on`, `meetings_on`; all true
unless switched off), and `parts.on(key)` is the one question everybody asks: Lite, the full Mint's fallbacks, both menus, the tools and Settings.

- **Mint Lite** loads the code of what is on (`Lite.load`); `Lite.follow_parts` starts and stops them, one change at a time, when a
  setting changes in any process. It keeps claiming the job of one that is off in `lite.pid` ("owns"), so the full Mint doesn't take it over.
- **What was kept** still goes when it is due: with the clipboard off, Lite looks once a day for copies whose time is up (`Lite.old_copies`).
  The same for meetings: an unfinished recording still gets its notes (`Lite.old_meetings`).
- A tool that is asked for one that is off answers with `parts.off_words(key)`: where to turn it on. What needs none of it still works:
  "make this a PDF" converts the file with Mint Files off, and a copy or a screenshot Mint makes goes on the clipboard (without a history).
- All four share Lite's process and most of its imports, so one that is off saves little memory (0.3 to 1 MB each); what goes is its work.

- **Removed** is one step more: `parts.remove(key)` switches it off (that is what stops it) and then notes `false` in `mint_parts`, so
  `parts.has(key)` is false and its page, tile and rows are gone too. `parts.add(key)` does it the other way round. `parts.forget(key)`
  deletes what it kept (copies and pins; past dictations and, unless meetings use it, the voice model), only when the box was ticked.
- **Versions.** `mint.core.own_apps.APPS` has the version, "What's new" and the words of each of the six apps in Mint. Their code
  runs inside Mint, with the microphone and Accessibility, so a new version comes only with an update of Mint, never on its own.

## Mint Clipboard

`mint.tools.clipboard` keeps the history, `mint.ui.clipboard_window` shows it, and `mint.core.clip_rules` holds the choices
(`clipboard_*` settings) both ask each time. All of it is in `clipboard/` in Mint's folder (mode 700): `history.json`, `pins.json`,
`images/`, and `texts/` for what is too long for the list (over 4,000 characters; the list holds the first 2,000) and for
formatting (`.rtf`, `.html`). A file that no clip or pin names is deleted at the next save.

- `_over()` is the one place that says what is too old, too many or too big. It runs at each copy, once an hour in the watcher, when a
  rule changes (`rule_changed`), and before Settings deletes anything (`would_go`).
- **Where a copy is from** is the app in front at this look or at the last one, or what the clipboard says itself
  (`org.nspasteboard.source`). If either is in "Never keep from", the copy is left out: someone may change the app within the second.
- **A pause** counts as switched off in the watcher, and ends by the clock.
- **What is secret** (`_secret`): `safe_paths.has_secret`, a known key or a random-looking token (`_token`), or one short word shaped like a
  password (`_password`, the same rule as Mint Drops' `Words.looksSecret`, less what `_NO_PASSWORD` knows: file names, links, versions,
  code). It is only in memory, masked, for `clipboard_secret_minutes`; rows on disk that match are dropped when the history is read.
- **What a tool gets of it** (`for_ai`): `learn_skill`, `read_clipboard` (by `read_text`) and `data_to_sheet` take copied text only through it: `_read_out`, and what is
  under a name such as "Password" in a table (`_clean_rows`). None means "a password and little else": don't use it. A copied table is cleaned by
  `_clean_table` before it goes into the `.xlsx`. Barcodes and order numbers, which `_read_out` takes for a card's, are set aside
  (`_apart`) and stay, unless a number is written like a card's and its check digit fits.
- The window builds only the rows in sight (`fill`), so 3,000 clips open as fast as 30.

## What a resting Mint costs

The Mac's quick switches are one list, `mint.tools.switches` (each with its way to read and to change the Mac), used by
the notch's Switches tab (`mint.ui.notch_switches`), Settings ▸ Mint apps ▸ Switches and the `mac` tool. The tab reads the
states on a background thread when it shows and every 3 s while it does, and never while the notch is closed. Mint does
not unload while it keeps the Mac awake: its `caffeinate` ends with it (`-w`).

Window layouts are one list too, `mint.tools.windows.LAYOUTS`: the geometry is pure functions, and everything that
touches the Mac (Accessibility, displays, the window list) is in its `Mac` class. Mint Lite owns them (job `windows`,
`mint.app.lite_windows`): it holds the shortcuts, watches the drags to an edge (`mint.ui.window_snap`) and remembers where
windows were, so the notch's Windows tab (`mint.ui.notch_windows`), the menu bar and the `mac` tool ask it over its socket
(`window`) and only lay out windows themselves when it isn't there. While Rectangle runs the shortcuts and the drag are
off; Lite watches NSWorkspace's list of running apps for it (macOS sends no launch or quit notification about an app
without a Dock icon). The drag is a global mouse monitor, there only while dragging to
an edge is on. The tab reads the window in front on a background thread every 2 s while it shows.

**Boards and widgets.** The notch's Board tab (`mint.ui.notch_board`) shows a board of widgets that the user arranges in
"Customize your notch" (`mint.ui.notch_studio`). A widget (`mint/widgets/<id>`) never draws: `read()` looks at the Mac on a
background thread, `card()` turns what it found into *blocks* (plain dictionaries, `mint.widgets.kit`), `do()` handles a press.
`mint.widgets.arrange` works out where each block goes (pure, no AppKit) and one view per widget draws them
(`mint.ui.card_view`), so text, hover, sliders and VoiceOver are the same for all. Boards are plain data in the settings
(`notch_boards`): an ordered list that `mint.widgets.boards.pack` puts on a grid of 3 to 5 columns; every change returns a new board, which is
all that undo needs. Sizes go down to half a cell each way: `pack` counts in halves, fills a cell before the next one, and starts what is a cell wide or
tall where a cell starts. An item may have a `when` and `more`, the widgets that take turns in its place (`boards.turns`); `mint.widgets.hours`
has the rules of time, also for quick links. `boards.turn` picks the first whose time it is and that isn't `idle()`; the board asks when it is drawn, after a press
and every 10 s while it shows, and only when something on it takes turns. The studio shows the same `Board` class as the notch with a view on top that catches the pointer. Readings
stop while the board isn't visible, and a widget's code is loaded when it is first on a board or the gallery opens. An installed
Mint app has a widget by itself (`mint/widgets/_apps.py`): the buttons and switches that `widget` in its `app.json` lists, else its
`commands` with shortened names. None of this is loaded in Mint Lite.
**Your week** is the exception to "never draws": its `view()` gives the notch's own calendar (`mint.ui.notch_calendar`), which `notch_board.Item` puts on the
card instead of blocks while Mint may see the calendar. The view reads its events itself, only while it shows.
**Quick links** (`mint/widgets/links`) are plain data: `spots` cleans what is stored and works out what shows at a time (pure: hours over midnight, one day, for a
while, hidden for today, who gives way when there is no room), `faces` how a link looks (a site's icon is fetched until there is one, at most every 6 hours, by its front page only, into
`~/Library/Caches/Mint/site-icons`), and `mint.tools.quick_open` opens it. macOS lets no app read a browser's list of profiles, so the
accounts are the rows of its Profiles menu (found by their action, `switchToProfileFromMenu:`, so in every language). `_become` presses the row
and waits until the menu marks it as the one in use; only then the page goes to the front window, by process number. An app's menus are read and pressed
the same way. The box that makes a link is `mint.ui.link_editor`; its slow questions run on threads. Its time controls are `mint.ui.when_rows`, shared with the options of
every widget (`mint.ui.studio_place`: size, hours, turns). Links never leave in a shared board.

The Home tab can hold widgets too (`mint.widgets.home`): it is a board whose first two by two cells are Mint's, so `pack` leaves them free,
and it is as tall as what is on it. `home.now()` puts its three settings together as one board (with `side`, what is beside Mint, and `buttons`)
and `home.save()` takes it apart again. `notch_board.HomePane` lies over the whole of Home and lets clicks through where no widget is. In
the studio Home is one more board; `mint.ui.home_stage` draws Mint's part of it.

**With the app in front** (the setting `notch_follow`, off at first). `mint.ui.notch_follow.follow` hears from macOS which app is in front (no polling), and `mint.widgets.moments` says which
group that is: a small Home with its own widgets, its apps, and whether the closed notch stays plain. `notch_board.home_now()` gives the notch
that group's Home, or the user's. Whether a call is on in that app is asked when the app comes to the front and when the notch opens (does it use the
microphone?), whether a video plays in a full-screen browser too (does it keep the display on?). During a call and while a browser fills the
screen it is looked at again after 4 s, then ever less often, at most every 20 s. A paused film is one for two more minutes. A quiet group makes
`Notch._quiet()` true: the closed notch is "plain" and `notch_state.hush` makes every alert wait until the notch is opened or the film is over. Mint listening shows as always. The ready groups are files in
`mint/widgets/with_apps`.

**Versions.** `mint.widgets.versions` reads and writes the whole arrangement (`now()`, `put()`): Home, the boards, the groups, and the two switches (`show`: are the boards in
the notch, does it follow the apps). Every change in the studio goes
through it, which is what undo keeps. Saved ones are in the setting `notch_versions`, and `notch_version` is the one that **Save** goes
on with; the ready looks are files in `mint/widgets/looks`.

**Dragging to the notch.** `mint.ui.notch_drop` has the two scenes. A *file*: the notch's own drop target asks `mint.drops.offers(paths)` once per
drag; a drop (`mint/drops/<id>`) says which tiles it has for these files and does the one that was picked, after the drag has ended. The
shelf stays the default everywhere outside a tile. The drop `mint_apps` speaks for the added apps: `files` in an `app.json` names the kinds an
app takes (`tools.mint_apps.takes_files`, by name alone), the tile sends the paths to Mint Lite (`mint_app_files` over `lite.sock`), and Lite
gives them to the running app as one line (`lite_apps.Service.give`), which the kit turns into `open(_:as:)`. A *window*: `WindowDrag` is the same listener that Mint Lite uses for the screen's edges
(`mint.ui.window_snap.Drag`), with other places to let go. It runs in the full Mint because the notch does, opens only when the pointer
reaches the notch itself, and its tiles lie below the menu bar, so they never compete with an edge. The window itself is placed by Mint Lite
(`windows.do(key, drop=...)`), which remembers where windows were: so "Put it back" works, and Lite listens too, also without edge dragging, to give
a window its old size when it is dragged away again. Between drags neither costs anything.

The small apps inside Mint (windows, switches, files, dictation, clipboard, meetings) are one entry in the Settings
sidebar: `settings.MINT_APPS`, with their pages and scenes in `mint.ui.settings_apps`. A new one needs its page in `settings.PAGES`, a
colour, a line and a scene in `settings_apps`, and its version and words in `mint.core.own_apps`.

**Optional parts.** Mint Windows and Mint Switches are for who installs them (`mint.core.parts`, setting `mint_parts`; who used one
before it was optional keeps it, `prefs._migrate`). Their code ships with Mint (about 120 KB), so Install is a setting: without it the
notch has no tab, the menu bar no menu, Lite registers no shortcut and watches nothing, and the modules aren't loaded. The `mac`
tool places windows and throws switches either way.

**Mint apps that are added** are separate programs, not part of the download. Their sources are in `mint-apps/<id>` (an
`app.json` and Swift files; `mint-apps/kit` is what they share, `mint-apps/README.md` is the guide for making one).
`.github/workflows/mint-apps.yml` builds and signs the ones on `main` and publishes them, with a list (`index.json`), on the
release named `mint-apps` (a pre-release, so the updater never takes it for a new Mint). `mint.tools.mint_apps` reads that list
when Settings ▸ Mint apps opens, downloads one app when Install is clicked, and refuses it unless its sha256 is the one in the
list, its signature is whole and by the same certificate as Mint's own, and it wants no more permissions than the list says. It
goes to `installed-apps/<id>` in Mint's folder. Mint Lite runs the ones that are on (`mint.app.lite_apps`), each as its child:
macOS then counts it as part of Mint, so it needs no permissions of its own, and a crash is only its own. They talk in lines
of JSON over standard input and output; the app ends when its input closes. Lite holds the shortcuts (Mint's own win) and starts
a crashed app again after 1, 5 and 20 s, then leaves it off. What was chosen is one setting, `mint_apps`. The app's page in
Settings is drawn from its `app.json` (`settings_apps.app_page`). The card above the pages in the Settings sidebar
(`settings_apps.front_card`) counts what is there from the files alone. Under it come `settings.SIDE_ROWS` and the pinned apps
(`settings_apps.pins`, setting `mint_apps_pinned`), which scroll when there are many. At the bottom, always in sight, are the
blocks: `SIDE_BLOCKS` and `SIDE_FOOT`. `settings.TABS` puts two pages under one name (Voice: Listening and Speaking). The welcome window's `extras` page offers the same apps
with the same pictures, the featured ones first, and asks for the list too. The search, the two
sides and the menus are in `mint.ui.settings_apps_find`: they draw only what is below them again (`SettingsWindow.redraw_page`), so typing
is never interrupted. Below them, `mint.ui.settings_apps_store` draws the store (`front`) and what is on this Mac (`library`) from the same
`Item`s. It is made for a hundred apps: a row is a few views, and only the three featured ones have a scene. Which are featured and since when
there was an app comes with the list (`featured`, and `added` of each), from `mint-apps/store.json`; `publish` gives a new app its day.
An app's category (`mint_apps.KINDS`) is in its `app.json` or in `own_apps`; for one that doesn't say, the list's word counts. New versions go in from the loop that updates Mint (`updater.start` ▸
`mint_apps.keep_up`, once a minute, no thread of its own): the list is fetched when the one on disk is 12 hours old, and an app is
replaced after 3 minutes without input, with nothing being recorded, and only if its program has no child process (a job it
started), asked before the download and again before the swap. A failure waits 1, 4, then 12 hours; a version with a new permission is left for the Update button. Settings:
`mint_apps_auto_update`, and `auto` per app. Nothing runs, and nothing is asked for on a timer, when no app is added.

**Mint apps as Mac apps** (`mint.tools.mac_apps`). "Show as a Mac app" on an app's page makes a bundle in `/Applications` (or
`~/Applications` for who may not write there): `Info.plist` with `MintApp: <id>`, the picture of the app's tile (`mint.ui.mac_icons`) and a copy of
`MintOpener` (`launcher/opener`, shipped in Hey Mint.app), signed ad hoc on the spot. Opened, it asks Mint Lite (`open_app` over `lite.sock`; it
starts Hey Mint first if nobody answers), and ends. What opens is decided in `lite_apps.Service.open`, so old icons keep working. No setting
remembers them: what is on the disk counts, found by name or, when it was moved, by bundle id. Only a bundle with that mark is ever removed, and a copy where
Mint can't write (a disk image, a backup) doesn't count. Which apps offer it
is `mac_app` in `app.json` and in `own_apps`; the list's word counts instead for the version that is here, and for one that doesn't say.
An app that keeps stopping, like one that is off, shows its page when its icon is opened.

**Mint Peek** (`mint-apps/peek`) hears of the Dock through one Accessibility observer (the Dock's selected item changes under
the pointer) and takes window pictures from the window server when a panel opens. A timer runs only while a panel is open, or
while ⌘ is held until macOS's ⌘Tab row is there.

**Mint Widgets** (`mint-apps/widgets`) puts each widget in a window of its own just over the desktop's icons (`CardWindow`). A card
(`Card`) draws itself on a `Canvas`, which also collects what can be clicked, for the pointer and for VoiceOver; `Kinds.swift`
lists them all. `Board` keeps the places and options (`widgets.json` in the app's folder), and has one timer for all cards: it
fires when the first card that can be seen is due, so covered widgets cost nothing. Cards are drawn into plain bitmaps, not on
the graphics processor, which kept 40 MB for a few of them. The window with Add widgets and Theme (`Gallery`, `ThemePage`) does the
same with only the part that is seen (`Page`). A `Theme` is a few chosen parts; it and the card's own choices become the card's
`Tone`. The options of a kind in `Kinds.swift` make its settings window (`Form`). Its own checks are in `Tests/` (`scripts/mint_apps.py test widgets`).

**Mint Quit** (`mint-apps/quit`) acts only on what the user does: a window's red button, or ⌘W (keys reach it
only while ⌘ is held). A click in a window's top corner has it ask the app where that button is; an app that draws its own can't
say, and gets two seconds instead of a moment. Then it looks whether that window has gone and whether the
app has others (on the screen, minimised, on another desktop), looks again, and then quits the app the way ⌘Q does, never by
force. `Rules.swift` has the rules alone, so tests try them without a screen; whatever is unclear leaves the app open. It has no timer
while no window is being closed.

**Mint Compress** (`mint-apps/compress`) does each piece of work in a process of its own (the same program with `--job`): the memory a 7z
needs is given back when it ends, and an archive made to break things breaks only that. The order goes in as one line of JSON, progress
comes out as lines, and closing its input cancels it. It uses macOS's `/usr/lib/libarchive.2.dylib`, whose functions are looked up by name
(the SDK has no header for it). Everything is made in a hidden folder beside the result and moved into place at the end, under a name that
is free. What comes out of an archive is not trusted: no absolute names, no `..`, no writing through a link, no setuid, the download mark is
passed on, and any wrong checksum is an error, also where the library only warns or, for gzip, doesn't look. (Two gaps: a file that is stored, not packed, in a rar, and a
plain tar, which has no checksums; a tar that ends too early is told.) Several parts are read as one by its own reader (`Source`):
`archive_read_open_filenames` in macOS's version crashes now and then.

**Mint Video** (`mint-apps/video`) is a window and a queue round HandBrake's command-line program, which is GPL-2.0 only: so none of its code
is here, and it runs as a program of its own. `Engine` fetches one named release on the user's click, compares its SHA-256, checks that HandBrake's
makers signed it, and keeps the arm64 half (45 MB instead of 111) in `mint.data`, so it goes with the app. `Run` starts it with `--json` and reads the
blocks it prints (`Blocks`). A `Recipe` is a preset in HandBrake's own JSON format: what the window has no control for stays as the preset has it. A `Plan` is that
and everything about one video, and `Plan.words` turns it into the engine's arguments. Pictures and six-second samples come from the engine
too (`Pictures`), so they show the real result. A new video is made in a hidden folder beside the old one and moved to a free name at the end; the
engines that run are noted, and ended at the next start if the app was killed. Its checks (`Tests/`) run without the engine;
`tests/video_app.sh` runs the app with it: once through everything, every kind (`kinds`), and every preset (`presets`).

**Mint Studio** (`mint-apps/studio`) is three programs in one file. The one Mint Lite starts waits for a shortcut (8 MB). `--studio` is the window, the
recorder and the editor, and it ends when its window is closed and nothing is being recorded or saved. `--camera` films the face; it is responsible for
itself (`Spawn`), so macOS asks for the camera in the app's own name. They talk in lines of JSON. Only Apple's frameworks are used, and the app sends nothing over the network.
- **A project** is a folder in Movies ▸ Mint Studio: the recorded files, `project.json` (`Model`) and the pointer's path. It isn't in Mint's folder,
  because Remove would delete it. Files the user opens are left where they are and never changed.
- **Everything is fixed to the time of the footage**, not of the finished video: a zoom, a caption or an arrow stays with its moment when something before
  it is cut, made faster or moved (`Times` goes from one to the other).
- **One function draws a frame** (`Scene.draw`), for the window and for the saved file, so what you see is what you get. The pointer isn't in the
  recording: it is drawn from its path (`Pointer`), so it can be smoothed, made larger or hidden later. `Pointer` also decides on the automatic zooms, from clicks and typing (*that*
  a key was pressed, never which; shortcuts such as ⌘S are kept as names if the user wants them shown).
- **The recorder** (`Recorder`) uses ScreenCaptureKit for the picture and the Mac's sound, and writes in short fragments, so a recording that was broken off can be read
  (`Works.recover` finds it at the next start). A pause is left out of picture, sound, camera and pointer alike.
- **Sound** (`Sounds`): the voice is separated from noise by macOS's own unit (`AUSoundIsolation`), evened out, and music goes down while somebody speaks. **Words** (`Words`): `SpeechAnalyzer`
  on macOS 26 and later (macOS fetches the model of a language once, from Apple). **Cutting out** (`Cutter`): Vision's masks, or a colour.
- `Tests/` checks times, zooms, cuts and captions without any media. `tests/studio_app.sh` saves real videos, uses the editor and draws the windows, without showing or
  playing anything; `tests/studio_app.sh record` also films a window of its own.

**Mint Drops** (`mint-apps/drops`) keeps what was copied in memory, for minutes. macOS tells nobody of a copy, so it is the one app with a
timer: it reads the clipboard's change count every 0.8 s, every 3 s when no key or pointer moved for a minute, and never while the screen is
off or locked (9 MB, 0 % CPU). Saved screenshots come from a watch on their folder, known by macOS's own mark on the file
(`kMDItemIsScreenCapture`), so in any language. A tool that borrows the clipboard for a paste (dictation, Mint's or another's) puts back what
was there within a second: `Shelf` sees the old contents return and drops what was in between. Mint also marks what it puts
back (`app.heymint.put-back`), for when all of that fell between two looks. Only after that
second does the drop show for a text, and only when two things were copied within a minute, until the second of them is forgotten (`Shelf.due`). What is marked concealed, transient or automatic, or comes from another device, is never read.

**Mint Shots** (`mint-apps/shots`) takes the picture of every screen first (`Grab`, about 60 ms) and lets the user choose on that still (`Pick`), so a menu that
is open stays. `Shot` is one picture for as long as its card (`Cards`) or its window (`Editor`) is there: the first version is kept in the app's own folder, so
drawing can always be changed. A `Sheet` is a plain value with the marks, the cut and the ground; `Painter` draws it, for the window and the file alike.
Hidden places are painted with tiles of made-up tones round the colour at their edge: `Tests/` checks that different words under them give the very same
picture. What to hide comes from `Read` (macOS's text reader) and `Private` (rules for addresses, numbers and keys, with their check digits). The
reader leaves out whole lines now and then, a third of them in small letters: so `Read` looks at smaller pieces that lap over each other, at two sizes, and once more at
every row that looks like words and wasn't read. A long page is
joined from the frames of a stream (`Long`): `Match` cuts each into cells, one row high and a sixteenth wide, with a number for what is in
each, and takes a movement only if the cells that changed are found again that far away and no other movement explains as much. Bars, side bars and films are told
apart by the same numbers. What it can't prove it says, and joins nothing (`Tests/pages.swift` scrolls through pages of all kinds: some may be given up, none may be wrong); `Roll` keeps the page in a file that has no name, not in memory. Reading, recording and making a GIF run
in a program of their own (the same one with `--job`), so that the memory goes when they end, and a recording is whole even if Mint quits: it is put in its place at
the next start. A GIF is written picture by picture (`Gif.Strip`), only the part that changed: macOS's own writer keeps all of them until the end, 3.4 GB for 90 seconds; this one stays under 150 MB. macOS makes its text reader ready once for every new program, which takes up to a minute, so `Ready` has
it done in the background after an install or an update. What was drawn and isn't in a file when the app has to end goes to such a program too (`Late`): a long page takes longer to
save than there is left. A file whose picture was also copied carries `app.heymint.copied`, so that Mint Clipboard and Mint Drops keep it once. At rest: 10 MB, no timer.

**Mint Touch** (`mint-apps/touch`) has two senses. `Pad` gets the fingers from macOS's private MultitouchSupport, and `Strokes` decides what they do:
a slide counts only if the finger rests in the strip along an edge first (`hold`, half a second unless the user chose another time) and then goes along it, alone, not while typing or pressing. The level's pill is low on the screen and above Mint's notch, which can hang down over the top. `Hold`
listens to macOS's events only during a slide or a tap in a corner, so that the pointer stays where it is and the tap's click can be given
back. (macOS reports `tapDisabledByUserInput` also when the app switches its own event tap off: answer it only by switching on, or it never ends.) `Motion` reads the MacBook's motion sensor (800 readings a second, fetched from the driver's buffer 30 times a second) and only while a
tap on the frame can do something, or its window is open to try it. `Knocks` finds taps in it, and `Ear` compares each with the ones the user taught and with
everyday bumps: too far from all of them, or too close to call, is no tap. ("Bumps" that look like taps are left out, unless they are much more like each other: then they are a habit, and no tap.) `Pairs` waits for the second tap: the
lid still swings from the first, so one that is clear is enough, if the other follows in the rhythm of two taps, about as hard and the same way (the swing goes the other way). A key, a click, a scroll or a finger on the trackpad at that moment
rules it out. `Pages` opens a web page: in the browser macOS uses, or only in the one chosen for that place (kept by its bundle id; removed, it says so and opens no other). `Strokes`, `Knocks` and `Ear` know no Mac, so `Tests/` plays them fingers and a simulated MacBook. What was taught is
in `taps.json` in the app's own folder, as summed-up movements, not sound; what each place does is in `plan.json`.

**Mint Clean** (`mint-apps/clean`) is two processes of one program. `Keeper` is always there and does next to nothing (10 MB, 0 % CPU): it
remembers which app was in front when, watches the Applications folders for an app that is thrown away, and lets macOS ask it about once an hour
whether the disk is nearly full. For anything that shows, it starts the program again with `--window` (`Studio`), over the same JSON lines
Mint uses, and that half ends with its window, so its memory goes back. The two agree on the end: the window half says how many commands it
heard, and the keeper lets it go only if that is all it sent.

What may be removed is decided in one place, `Rules.why(path)`, asked again for each thing right before it goes: a list of what is closed
(keychains, mail, messages, photo libraries, iCloud, `~/.ssh`, macOS's own, Mint's own), the real path behind links, and never a whole shelf such
as `~/Documents` or `~/Library/Caches`. `Rules.hides` then looks into a folder: with a photo library or an editor's history in it, it stays. `Bin` moves things to the Trash and writes a receipt with each one's place and file number, so
"Put it back" works later (`Bin.open` is the list on the page "Put back"), and "Free the space now" deletes only what Mint Clean put there itself, never the rest of the Trash. A receipt is kept for as long as something of it is in the Trash; what can't be written down isn't moved. Only caches
and logs can be deleted at once, if the user chose that. What belongs to the administrator goes through Finder, which asks for the
password; Mint never sees it. An app goes first and its files after it (`Load.after`), so that one that stays keeps its data. `Apps.traces` gives an app only files with its whole identifier or its exact name, never a part of a
name. `Walk` measures the disk several folders at a time and downloads nothing from iCloud. `Twins` compares files byte for byte (by their hash), and once more
right before a copy goes. There is no "purge memory" button: macOS gives idle memory away by itself, and emptying it only makes the Mac
slower. What helps is quitting apps nobody uses, politely, so that they can ask about unsaved work.

Without Full Disk Access, macOS would ask one question for each app's private folder. `Disk.shut` leaves those out until the user switched it on, and the window says so.
`Tests/` works in a made-up home folder with a Trash of its own; `CLEAN_PICTURES=folder` draws every page in every theme into a folder.

**Mint Sketch** (`mint-apps/sketch`) is two programs in one file too. The one Mint Lite starts (`Sketch`) waits for a command, remembers which app was in front and runs
macOS's `screencapture`; it stays at a few megabytes. The windows are in a second one (`Studio`), started when there is something to open and gone with the
last window, so what pictures and Vision need doesn't stay behind. If Mint ends meanwhile, a sketch that isn't copied yet can still be finished. `Found.meant` decides what ⌃⌥P opens:
a screenshot of the last minute, then the clipboard, then a screenshot of the last ten minutes; what was opened already isn't meant again. Marks (`Mark`) are numbers
in the picture's own pixels, `Paper` keeps them with every step back, and `Painter` alone draws them: on the screen, on the
picture that is sent, and on each picture of a video, so all three look the same. A video has two clocks (`Times`): its own, and that of the new one, which is cut and stands still
in places. Preview and new video are one composition with a compositor of its own (`Weaver`), because macOS's ready-made one makes a single picture for as long as the video
stands still, and marks move then. What is hidden stays hidden in the magnifier, in "copy the words", and a little before and after its time in a video;
a blur keeps two or three rows of averaged colours with some noise. ⌘V is pressed only when the app the user came from really is in front.
The Edit button: `Watch`, in the small program, is told by macOS of keys and clicks and looks only for ⌘V with a picture on the clipboard, a picture file that was just
dropped (the drag clipboard has a new number), and a window that chooses a file, for which it asks the app in front once after a click. It then has the second program look (`Offer`). `Near` reads the other app's window
through Accessibility, from the field with the keyboard outwards, for at most half a second: places and kinds, the names of buttons and of the picture, and the window's title. The picture is the one for which two of three are right: it is
new, it has the shape of what was pasted, a button to remove it is on it. (An app that says what is in its windows only since it was asked can't show what is new: there a small square with such a button, right at the field, will do too.) When more than one could be meant, or the window has another title by then (`Near.chat`), nothing is taken out. In a text a picture is one character (U+FFFC) before the cursor. It is certainly the new one once the text has grown since the first look; where that leaves a doubt, it stays. Apps made with Electron are asked to tell what is in their windows (`AXManualAccessibility`) and no longer when the second program ends. To exchange it, that button is pressed, or that character is picked,
and the sketch is pasted. macOS makes the window that chooses files, so `Chooser` reads and sets what is picked in it the same way in every app. The checks do all this with a second program whose windows nobody can see.

**Mint Sound** (`mint-apps/sound`) changes an app's volume with a Core Audio process tap. `Route` is one app's way: the tap silences the app and
hears it, and a private device plays what `Mix` made of it (volume, a fade for every change, a limiter) on the real output. macOS takes both
away when the program ends, however it ends, and the app plays as before. An app at 100 % on the usual output has no route at all: no delay, no purple dot, no
work. `Engine` decides, on a queue of its own: a route lets go of the output 5 s after its app went quiet (AirPods can move on) but keeps it silent, so that its
first sound isn't loud; a new route starts before the old one ends. `Mix`'s limiter looks 5 ms ahead (a delay, the lowest gain needed within 20 ms, and its mean
over those 5 ms), so that it turns a whole note down instead of bending it: at 400 % a 50 Hz tone has under 0.001 % distortion, where the one without
looking ahead had 5.6 %. While one of them is made louder, routes that play on the same device share a `Room`: the loud ones get what the quiet ones leave, so that the sum doesn't clip either. The boost (`Boost`, 1 to 4 times) is a factor on every app that
plays on the Mac's output (not one that was sent elsewhere), in `Engine.needed`; `Engine.ended` says when it is over (another output, a long silence, which also counts while the Mac sleeps), and it is never kept in the file. Before the first route, `Permission` plays something at -100 dB and
listens for it: a tap that isn't allowed hears silence, and would make the app silent. `Whose` finds the app behind a helper; `Calls` sees a call (an app that plays and uses the
microphone). FaceTime's calls belong to macOS and are left alone. Mint's own voice never has a route either: played by another program, macOS's echo cancelling
wouldn't know it and Mint would hear itself. Its row (`Own`) only tells Mint Lite, which writes `voice_loudness` and `voice`; `VoiceAudio` sets its player's volume (and
bends what is louder than 100 % in the samples, `voice/loudness.py`), and looks at the settings file five times a second while it speaks. A Multi-Output Device can't be part of a private one: there it says so.
A browser is one sound, whatever its tabs are. So for an added website `Browsers` asks a browser that plays, every 2 s, for its tabs' addresses (Apple
events, only their hosts are kept in memory), `Choice` works out which one plays (a call with the microphone, else the tab in front, else the last one), and the
browser has that website's volume meanwhile. Whoever records everything hears an adjusted app twice, once from the app and once from Mint Sound: Mint's recorder
leaves Mint Sound out (`soundObjects`), and `mic_users` too, since listening to a tap counts as using a microphone. ScreenCaptureKit has no
way to leave it out: Mint's screen recordings and others' hear it twice.

**Mint Keyboard** (`mint-apps/keyboard`) is two programs in one file, as Mint Studio is. The small one hears keys with a listen-only event tap on a thread of its own (`Listener`; only
real fingers: events another program sent are left out) and plays them through an output unit of its own (`Engine`, steps of 128 frames). The sounds lie ready in memory, so the audio thread
only adds up what is sounding (`Mixer`) and never waits. After 20 s without a key the line to the speakers is closed: then it costs nothing, and the Mac can sleep. The first key after that is some
tens of ms late; one that would be later than 350 ms stays silent. No recording comes with the app: `Knock` makes a press from `Parts` (a short push that rings through the switch, the cap, the plate and
the case, each a few bands of noise that die away), `Tune` makes everything that isn't a keyboard, and `Bank` brings all to the same loudness and never plays the same sound twice in a row. `Hush` asks Core
Audio who uses a microphone, by the same rules as `mic_users`: when macOS tells of a new device, or of a program that begins or ends using sound, and with a key press once a second at most while a microphone runs, never by the clock. Whether a
Bluetooth device sits on the ears only `system_profiler` says, asked once, and again when devices change. `Pack` reads Mechvibes' `config.json` (both kinds), copies only the sounds it names, and nothing from outside the pack. The window (`Room`, drawn keyboard in
`BoardView`) is the second program; it ends when it closes. The two talk in lines of JSON, and only the small one writes `keyboard.json`. A file no key uses any more is deleted when the window closes, so ⌘Z can bring it back.

**Mint Ports** (`mint-apps/ports`) is two processes of one program, as Mint Clean is: `Keeper` has the sign in the menu bar and does nothing else (8 MB, 0 % CPU);
the window (`Studio`, 28 MB) is there while it is open and asks nothing while nobody can see it. `Scanner` looks every two seconds with libproc: which programs of this user
listen on a TCP port (3 ms for all of them), what they are (`What`), what they use, and what they started. Several programs become one line when they belong together
(`heads`: same port, same group, or same project below each other). It never opens a file or a folder of the user: names come from a program's path, its
words (never its environment; what is named or looks like a password, token or key is masked) and the path of its folder. Other users' programs, such as macOS's own, can only be named by `netstat`,
which newer macOS leaves empty for programs that aren't Apple's; so a port somebody searches for that nobody in the list has is tried with a short `bind`, and called taken or free.
`Safe` decides what may be stopped: nothing in macOS's own folders, nothing of another user, not Mint or what runs it, and not what carries the ports of containers (Docker, Lima's `ssh`, `gvproxy`). `Stopper` asks
again right before it acts (number, start time and path of the program must be the same), asks politely (⌘Q for an app, in the copy of it the program belongs to, `launchctl bootout` for a service, SIGTERM for the rest), and says
if it stays or comes back; SIGKILL only after a second question. `Docker` speaks HTTP over Docker's own socket. Docker Desktop lets its Linux rest when nothing runs in it and every question
wakes it, so it is asked only while its page is open or a container has a port; on a queue of its own, and one that hangs is left alone for a minute. A virtual machine is
switched off through its own app or through `limactl` and `tart`, never by quitting the terminal it was started from. `Servers` reads `~/.ssh/config`, adds to its end (or before `Host *`, since ssh takes the first word it finds), and connects only on a click:
"How is it doing?" runs one read-only command through the Mac's `ssh`, which never asks for a password there; Connect opens the Terminal.

**Mint Face ID** (`mint-apps/face`) is two programs in one file. The one Mint Lite starts (`FaceID`) keeps the password and types it, and never
sees a picture; for each look it starts itself again as "the eye" (`Eye.swift`), which has the camera and the networks, never the password,
answers yes or no as a line of JSON, and ends. So nothing of the camera or the networks is in memory between two looks, and macOS asks for
the camera in the app's own name, not Mint's (the eye is started as responsible for itself). `Judge` decides from picture to picture (whose
face, a real one, a blink) and `Rules` when to look and when only the password will do; both do nothing themselves, so `Tests/` tells them
stories. `Safe` keeps faces and password in one file, sealed for a Secure Enclave key that macOS opens only after Touch ID or the
password, and with a second secret from the keychain (`Half.swift`), because the chip answers any program of the user. macOS gives that
item only to the very build that made it, so each version leaves a copy of itself in its data folder (`keeper/`), and the next one has the
secret handed over by it: the copy checks the audit token of the Mach message that asks against Hey Mint's certificate (compiled in), and
encrypts the answer to the key in it. `Tests/handover.py` tries that with real signatures. A build without a certificate has no second secret. Anyone who can write files could make such a file, so one counts only if the password in it is this Mac's. The eye is started
suspended and runs only if the kernel says that it is the same program (its code hash), and checks its own files against the signature. `Net` works the three networks out itself, with Accelerate: each file is read once into memory, must have the sum compiled into the program (`Who.sums`), and nothing else is read or written for it, so it is ready in milliseconds; the numbers it has to give are in `Tests/`. `Typist` sends keys to loginwindow alone and looks before every one if the lock is still up. While the lock screen is lit it asks
2.5 times a second if a key was pressed; otherwise the eye is started only to add or try a face, or, without the camera, to
ask macOS if it may use it by now (`may`: at the start and when its window comes to the front) or to have macOS ask the user (`allow`, the button). The `camera` in an app's `needs` is never Mint's own
(`mint_apps.ITS_OWN`): the app says when it misses it.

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

## Screen memory

`mint.knowledge.screen_memory` (off by default; pref `screen_memory`) keeps the text of what was on screen so "what was
that page I saw this morning?" can be answered. While the switch is off nothing of it runs: no thread, no observer, no
timer (`start()` only registers a settings listener; a stored database gets one retention pass at start).

- **When it looks.** Events only (`Gate`): an app switch (`NSWorkspaceDidActivateApplicationNotification`) and the
  front window's focus / title changes (one `AXObserver` on the front app, on the main run loop; the callbacks only
  queue the event); a pause after typing, a scroll that stopped and a clipboard change, from the window server's
  counters (`CGEventSourceSecondsSinceLastEventType`, the pasteboard's change count: never which key, never the
  clipboard's content), read every 3 s (5 s on battery) only while someone is working and every 30 s otherwise; an
  idle fallback every 5 minutes while someone works without any of those. Settles (0.8 s after a switch, 1.5 s after a
  title change) and gaps (3 s between switches, 10 s for the rest, 20 s on battery, 30-60 s for an app whose
  Accessibility walk is slow: `Budget`) bound the rate; a title that ticks every second never postpones a look.
- **What it reads** (`mint.screen.memory_sources`): Accessibility first, one `AXUIElementCopyMultipleAttributeValues` per
  element, at most 1,200 elements, 150 ms and 8,000 characters; the browser's address from its `AXWebArea`'s `AXURL`.
  OCR (Apple Vision, fast level) is a second switch, off by default (`screen_memory_ocr`: Vision keeps ~25-30 MB
  resident once used); when on, only when that text is thin (under 200 characters) AND the window's text area changed
  since that app's last OCR (`OcrGate`: a hash of 96 x 72 greys cut to 8 levels), at most every 30 s per app (120 s on
  battery). Title and window events only queue (an app switch wakes the loop). With no input for 90 s nothing is
  looked at, whatever triggers; the first trigger missed meanwhile is looked at once when input comes back. Pictures stay in CoreGraphics (`CGWindowListCreateImage` of the one window at 1x, scaled by
  `CGBitmapContext`, JPEG by ImageIO), never copied whole into Python.
- **Privacy.** Skipped: password managers and Keychain Access, Mint itself, a focused password field (the whole look),
  private / incognito windows (title markers; Chromium browsers are asked once per window; every Safari window counts
  as private, since Safari can't say; any other app registered to open https pages counts as private when its window
  shows a page), and the user's own list (`screen_memory_skip`). The switch, the pause and the watcher's stop are
  checked again right before a row is written. A pause is only ever made longer.
- **Secrets are masked in place** (`scrubbed`: `•••`), so the words around them stay searchable; only a
  `-----BEGIN ... KEY-----` block goes whole. Masked: the password of `user:pass@host` (any scheme, or none); the rest
  of the line after "seed phrase", "recovery phrase", "passphrase"; a label's value (password in the usual languages,
  pw / pwd / passwd, token, secret, api key, cvv, pin, otp, code, bearer, `NAME_SECRET` / `NAME_TOKEN` / `NAME_KEY`)
  - after `=` any value that is not code (`getToken()`, `os.environ[...]`), after `:` / "is" or with no separator a
  value with a digit, a symbol or a capital inside it ("Password strength: strong" stays); a word that is a key by its
  prefix (`sk-`, `ghp_`, `xoxb-`, `AKIA`..., any length), a JWT, `0x` + 40 hex, a bare base64 run of 40+, or a
  random-looking 20+ character run (upper, lower and digits, no letter run longer than 3, so CamelCase names stay); a
  card number; and a 4-8 digit group (spaces or dashes allowed) only when a code word sits right before it ("code:
  482913", "PIN 4821", "verify with ..."), the line says so right after it ("... is your passcode", "to sign in"), it
  is a short line in another script, or it is just the code ("G-482913"). Values: 4+ characters (3 for cvv); a quoted
  value is masked whole; after `password=` to the end of the line; `Authorization: Bearer|Basic <x>` and any value
  over 200 characters always; backup / recovery codes: the rest of the line. "State: CA", "Pin 3 items", "Call
  555-1234 or login" and "12:30@Cafe" stay. A capital-letter id stays only after a ticket label or an
  error / status / exit / HTTP / response code ("Ticket: ABC-1234", "Error Code: E1001"); after any other label
  ("Pass: XKQ-9231", "Ref code: AB1234") it is masked, and a "G-482913"-style code is always masked.
  Any masking means no thumbnail for that look. Addresses keep scheme, host and path only; path parts with `@`, 6+
  digit numbers, 20+ character runs of one kind, an id after a one-letter route (`/r/<id>`), token-like parts, and
  every part after a sign-in word (matched by prefix: `/password-reset/`, `/verify-email/`, `/invite/`, `/auth/`...)
  become `-`, in the page address and in every link inside the stored text and title. Every pattern is linear or
  bounded (a hostile 8,000-character line costs a few milliseconds).
  **Known limits** (an opt-in feature whose data never leaves the Mac): a secret with no label, prefix or shape
  (a lower-case key, "hunter" after "Password:", "pwd letmein"), one written in words, one split across lines, or a
  number with no code words around it ("Enter 4821 to continue") is kept. These are not chased with more patterns.
  The other way round, a short dashed id such as `PR-4521` or `E-1001` is masked wherever it stands: it has the shape
  of a one-time code (`G-482913`), and masking too much is the cheaper error.
- **Consent.** Turning on, resuming, unskipping and forgetting more than an hour (everything, or a span as long as
  what is kept, counts as everything) need the user's own words (`user_asked` / `user_span_covers`, from
  `live.current_request`, never inside a background job, whose request is the model's text); `set_preference` and
  undo go through it too. It is an allowlist: the request must be one action phrase (`_ACTIONS`: "turn on screen
  memory", "resume screen memory", "stop skipping Slack", "forget everything you saw", "forget the last 2 hours of
  screen memory", "forget what you saw yesterday"...) and nothing else but polite / address words ("please", "could
  you", "hey mint", "ok", "now", "thanks") and, as the very end, "and tell me when it's done". Any other word
  ("never mind", "oops", "I guess", "only for today", "Alex asked:", and a purpose such as "so I can find things
  later", after which anything may follow) refuses, and the model asks the user once - the cheap mistake. A forget
  span may be shorter than the user's, never longer.
  Tool calls use a database connection of their own. Stopping never waits on the main thread; the old
  watcher closes its own store, and a new one starts only once it has ended. Pauses: "stop remembering" (`screen_memory_paused_until`), Low Power Mode,
  battery under 20 %, thermal state serious or critical, the display asleep or the screen locked.
- **Retention while off.** One pass at start and then once a day, only while something is stored (a sleeping
  thread, `screen-memory-prune`); nothing else of it runs.
- **Circuit breakers.** A window capture the system does not really allow (no Screen Recording grant for this
  process even when the preflight says yes) blocked 30 s and left a ReplayKit reconnect loop burning 13-25 % of a
  core. A capture slower than 2 s, or two empty ones in a row while `CGPreflightScreenCaptureAccess` says no (an empty
  capture with the permission is a blank tab or a dark player, and doesn't count), rests pictures (thumbnails and
  OCR) for 30 minutes; then one capture is tried, and each new trip doubles the rest up to 4 hours - never more than
  one capture per rest (and one per look: the OCR's picture is also the thumbnail's), and after a rest a single failed
  probe trips it again. A good capture ends it (so granting the permission later brings pictures back). Text keeps
  being kept throughout. A Chromium browser's private-window question: an error or a timeout counts as a failure
  ("no front window" does not); a failed ask is retried for that window after 10 minutes; three failures in a row
  rest the browser for 10 minutes (its windows count as private), then one probe. "normal" is trusted for 10 minutes
  only (it is the front window's mode at the time of asking), "private" for 6 hours.
- **Search in unspaced scripts.** FTS5's unicode61 tokenizer keeps a run of Chinese, Japanese, Thai... as one token,
  where `"word"*` finds only its start: such words are matched with LIKE (`%` and `_` escaped) inside the time range,
  Latin words keep the index and its prefixes; every word first, then any word, as for Latin queries.
- **Store.** `screen-memory/memory.db` (mode 600, folder 700): one row per look (time, app, bundle, title, URL, text,
  source, trigger, hash) and an FTS5 index with external content (the text is stored once; deletes go through the
  `'delete'` command in a trigger), `secure_delete` on, incremental vacuum. The same text again within 6 hours is not
  stored. Thumbnails `screen-memory/thumbs/<day>/<id>.jpg` (480 px, q45) for 2 days, text 14 days
  (`screen_memory_days`), the folder capped at 300 MB (oldest rows first).
- **Asking.** The `screen_memory` tool (memory family, behind `find_tools`, so the always-on prompt does not grow):
  search (FTS words, prefixes, AND then OR, bm25 with the title weighted, one hit per window), the day's summary (time
  per app from the gaps between looks, capped at 5 minutes), pause / resume, forget the last hour / day / all, on / off,
  status, skip_app. Results are fenced as outside text (`untrusted.OUTSIDE`).
- **Cost** (measured on an M1 in Dec 2026, one look at a browser window): the Accessibility read 2-3 ms of CPU, the
  window picture plus the hash and thumbnail ~15-20 ms, a whole stored look ~10-15 ms of Mint's CPU; an OCR ~40-60 ms
  (the first ~150-200 ms). Vision's text recognizer is the only large memory item: ~60 MB while it runs, ~25-30 MB
  after (shared with Mint's other OCR: click_text, look), which is why OCR is opt-in; without it the extra memory is a
  few MB.

Its design follows ideas from studying screenpipe's public design notes (event-triggered capture, Accessibility
before OCR, a pixel-hash OCR gate, power profiles, FTS5 with external content); no code, prompt or text of theirs.

## Jobs from other AI apps

`mint.tools.use_mcp` (run by the AI app, one per open session) talks to `mint.app.use_server` in the running Mint
over `~/Library/Application Support/Mint/use.sock` (0600, peer user checked with `getpeereid`, one JSON line each
way, 64 KB at most). One connection is held for the session: when it closes, that app's jobs are stopped. No
polling: `follow` waits on a condition, and Mint's side is one thread asleep in `accept()`.

A job is `operator.start_for(goal, on_end, source)`, so it uses the operator's queue and safety. `Run.source`
marks it as another program's words: the model is told they are not the user's (`screen/outside.py`); no operator
memory goes in or comes out; a question is parked in `use_server`, not with the user's own paused runs, so a
spoken or typed "yes" to Mint can't reach it and only the card does (`operator.asking()` / `click_answer()`); and
its words are kept out of what Mint's voice model reads (`operator.status()`, the queue's lines). The switch is
`agents_use_mint`, checked on every request.

## Safety by construction

- Password fields are never typed into, and secrets are refused by the file, memory and skill
  writers.
- Sending, submitting, deleting and quitting need an explicit request, and the same message is
  never sent twice within two minutes.
- AppleScript cannot run shell commands; the shell tool is off unless `MINT_ALLOW_SHELL=1`. `harness.never_in_a_script`
  refuses, `guard._script_danger` asks; both read the script with its lines joined, with and without comments
  (`guard.script_texts`).
- Permission is the user's own words: `live.authority()`, never `live.request()`, which in a background job is the
  model's text. `background.remember_asker` keeps those words (`live.permission()`), a yes to Mint's offer and a read-only
  origin with the job; `heard_more` adds what the user says to it. Automations start with none.
- Paths are compared in the form the disk compares them (`safe_paths.same_case`): case and Unicode form don't matter.
  `safe_paths.runs` tells a file that runs when opened.
- `tools/web_reach.py`: an address that a model or a page chose never leads to this Mac or its network; each redirect and
  the address that answered are checked. `named()` lets through one the user said.
- Read-only: `telegram.read_only_from()` / `read_only_refusal()`, asked by the conversation, by each call of a job and by
  the screen operator before a risky step.
- "Stop" (`mint.app.control`) cancels queued clicks and keys immediately.

## Numbers, pointing and the picture on a question

- `screen/numbers.py`: when controls tie on their name, `ground.act` tags them (`ui/tags.py` on the overlay of
  `ui/effects.py`, which captures leave out) and keeps each element with its row's words. `number 2` is found again in
  a fresh reading (same reference and row, else the only one alike) and never guessed. The session replaces the number
  with the control's own name before any guard reads the target (`numbers.named`). A thread watches for Stop, scroll,
  window and time only while tags are up.
- `screen/where.py` (`ui_act action=show`): window, scrolled-off controls, menu bar (read closed), remembered pop-ups,
  then `screen/pointer.py`.
- `screen/ask_picture.py`: `operator._park` crops the picture the run already holds. No crop without a complete
  reading of the window, with other apps in the picture, or with a secure field in it. It lives in the parked entry
  and goes with it. The guard has no picture, so it only outlines.

## Which job the user means

The voice model often picks the wrong tool for a follow-up (a second `background_task` for "make it five instead", three
times out of four - `bench/routing_eval.py`), so code decides where it lands. `background._meant_for_a_running_one`
turns a new job into a change of the running one when the user's own words say it is a change and the job is mostly the
same one; `operator._background_instead` passes a change, status or stop to the background job when no screen work is
meant. A job of its own ("also…", "while you do that…") always starts one, and so does the same request for another name
("also do that for Globex"): a job is never overwritten on a guess. With two alike, the one the user's words name is
changed; if neither, the tool answers "WHICH job". `background_task("stop task-3")` stops that job.

## Turns, drops and the microphone

- **A cut-off reply** (talk keys, Stop, a typed "stop", talking over Mint): the server goes on sending it, so its audio
  and transcript are dropped (`turns.ReplyCut`) until `turn_complete`, `interrupted` or a new connection; a gap in the
  stream or a new request ends it too, so the next reply is always heard.
- **Notes to the model** (job reports, timers) are realtime input, which cancels a pending tool call and talks over a
  speaking user: they wait for both (`runtime.held_back`; speech for 30 s at most) and keep their order.
- **The microphone loop** runs once for the whole run, not once per connection. While reconnecting the wake word still
  works and awake speech is kept (`turns.Backlog`, 8 s, nothing over 10 s old is sent). Stop and sleep drop it; Stop
  also drops requests typed while there was no connection.
- **Held words** (hold to talk) are kept until answered: sent when the connection is back, once more if it drops before
  anything comes back, and given up after 30 s with a line saying so. Older typed requests go first; one typed
  after them replaces them. A tap that heard nothing plays an answer that had not started yet, with what arrived of it
  under the keys.
- **End of speech** comes from the voice lock's gate; without one, from `turns.Endpoint` (loudness over the room's
  noise, then 0.7 s of quiet), and only counts once words were transcribed. It starts the same stall watch and resend.
  Both watches are dropped when silence is the right answer (not for Mint, half a sentence, only a "hmm", Stop).

- **Short commands are heard twice.** `turns.ShortWords` keeps the sound of the utterance under way; 0.35 s after its
  last word the dictation model reads it on this Mac (`Mint._quick_check`, ~0.05 s) and "stop" or an instant command
  (`instant.match`) runs at once. Gemini's transcript has the same words about a second later and finds them done
  (`_ears_had`); the model's own call is answered "already done" (`instant.claim`). Anything else is left to the model.
- **Ready before the end** (`app/early.py`): every 1.2 s of a request that goes on, the same model reads what was said so far
  (`ShortWords.so_far`, `Mint._get_ready`; without it, Gemini's transcript as it comes). `early.wanted` takes an app or a
  site only when its name is over, and nothing after "don't", "remind", "tomorrow" or "wait". The app is started with
  `open -g`; the site goes to `browser_history.look_ahead` (the web and the list of open tabs; the history is a page in a
  tab, so it waits for the end), whose answer the operator's `find` takes when it asks for the same name in the same browser
  within a minute. Only words that are for Mint without a doubt count: after the wake word or the keys, or with its name.
- **Their hands** (`operator._on_touch`): a run watches clicks, keys and scrolls. One from the real keyboard or mouse (no
  sending process on the event) in the app it works in holds it (`_wait_for_their_hands`), and a step decided on an older
  picture is refused (`THEIRS`), which counts as no failure. A click with the real pointer is not made when the pointer is
  no longer where Mint put it.
  Not while Mint speaks, not for a voice the lock turned away, never Google Meet. The pref `quick_commands` is
  automatic: only with the model downloaded and 16 GB of memory, since the model (~190 MB) is loaded on waking and given
  back after five idle minutes.
- **The end of a turn stays at 700 ms of quiet.** Less gained nothing (`bench/turn_end_probe.py`: 1.15 s to the first
  sound at 700, 350 and with the audio closed by hand) and cut sentences with a pause in them in two.
- **See my screen while I talk** (`mint.app.seeing`, pref `see_while_talking`, off): one picture of the window in front as
  the user begins to speak. `screen_memory.may_not_see` decides what is never shown; the model takes the newest picture
  for the screen now, so when the window may not be shown after another was, it gets a picture saying so.

## What is fetched when needed

The app leaves out what many people never use; `mint/core/extras.py` gets it into
`~/Library/Application Support/Hey Mint`, which app updates keep.

| Add-on | Fetched when | Where | Checked by |
|---|---|---|---|
| Video downloads (yt-dlp, Deno, ffmpeg) | the first video download | `extras/py3.12/video` | pip |
| Claude library (`anthropic`) | there is an `ANTHROPIC_API_KEY` | `extras/py3.12/claude` | a pinned wheel's sha256 |
| Voice lock model (`campplus.onnx`) | a voice is trained, or learned in meetings | `models/` | size and sha256 |

The last two are also fetched quietly after start when this Mac already relies on them, with retries while offline.
Until the voice lock model is there the lock fails closed: every score is 0, a "Hey Mint" is refused (during a
call too), and hold to talk still works. Training waits for the download and saves nothing if it can't be had.

## Data on your Mac

The installed app runs from `~/Library/Application Support/Mint`: keys (`.env`, mode 600),
`settings.json`, `custom.json`, `agents.json`, `memory/`, `skills/`, `voice/` (your enrolment),
the conversation history, `tasks.json`, `automations.json` and, when they are on, `timeline.jsonl` and
`screen-memory/`. Logs go to `~/Library/Logs/Mint/mint.log`. None of this is in
the repository.

A damaged `memory/bank.json` is kept as `bank.json.broken-<time>` and the newest backup takes its place; a damaged
`memory/history.db` or `screen-memory/memory.db` is replaced when it is next opened. Once a day Mint removes its own
leftovers (`mint/core/housekeeping.py`): compiled files in `~/Library/Caches/Hey Mint/pycache` that no source or
Python uses any more, and `profile-*.txt` older than 14 days.

## Tool calls and the Live server

While a tool call is pending, any realtime input to the Live session (text, audio) is read by the server as the
user talking over it and cancels the call (`tool_call_cancellation`). Slow lookups are therefore declared
`NON_BLOCKING` (`session.TALK_OVER`): the model goes on listening and answering while one runs. If it repeats the call
meanwhile, the repeat gets the first one's result (`Mint._while_running`); a different call after new words moves the
first to the background, so it doesn't wait. Everything that acts on the screen stays blocking. `Mint._send_note` therefore holds Mint's own
notes (nudges, corrections, carry-on) until the call has its answer, and the "reading ..." line is only shown, not
sent. A cancelled call goes on in the background (`background.detach`). `background.duplicate_of` and
`Mint._duplicate_call` make a repeated call join the running or just-answered one (reads in `background.FUZZY` match
on the same text after a small clean-up: case, quotes, trailing punctuation, please/now), and `background.SAME_TOOL_MAX` caps background calls of one tool. The answer of an interrupted read
is reported once by `background.report` and said to the user.
