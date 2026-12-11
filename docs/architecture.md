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
| `mint.voice` | Listening and speaking | `engine` (AVAudioEngine with voice processing; rebuilt rarely: resting only stops it, a "setup changed" notice rebuilds only if the devices or format really changed, and nothing automatic rebuilds it while Mint speaks - but a stopped engine is not speaking: it is started again; a start or rebuild mid-reply schedules again what was not yet played, and while audio is queued a one-shot check notices a reply that makes no progress (the first buffer after a start gets 4 s, for a waking Bluetooth speaker), starts the engine again - at most 3 starts in 30 s that did not lead to playback, on any path - and then gives it up (what is still queued is cleared) in the log instead of silently; a call taking the speaker drops what was queued), `wake` + `features` (the "Hey Mint" detector), `voicelock` + `enroll` (speaker verification), `hearing` + `vocab` (words it gets wrong), `voices`, `dictation` (hold a key, talk, clean text pasted at the cursor), `wake_train` (train a custom wake phrase on this Mac) |
| `mint.knowledge` | What Mint knows | `conversation` (history and rolling summary), `memory` (one fact per block; Jev or Gemini recall; keeps earlier values; daily tidy), `journal` (what happened when: `recall_history`), `timeline` (the opt-in activity timeline), `screen_memory` (the opt-in screen memory, below), `teach` (skills from one demonstration), `skills` (Markdown how-tos by category), `learner` (writes skills from experience) |
| `mint.tools` | Everything Gemini can call | `registry` (declarations and dispatch), `harness` (files, web, browser, menus, scrolling, AppleScript), `everyday` (calendar, reminders, notes, mail drafts), `clipboard` (clipboard history, pins, Keychain secrets, screenshots), `apps`, `browser_choice`, `workspace`, `work` (long tasks), `video` (watching videos: captions or transcription, keyframes, digest), `automations` (schedules and triggers), `meetings` (meeting recording and notes, with the `MintRecorder` helper), `meetings_mcp` (a read-only stdio MCP server over the Meetings folder for other AI apps: list, get, transcript pages, keyword search; standard library only, started by the AI app, never by Mint; Settings adds it to Claude Code and Codex as `mint-meetings`), `rewrite` (editing selected text), `sheets` (documents to .xlsx), `tidy` (folder clean-up with undo), `mac` (brightness, keep awake, Do Not Disturb, window layouts, music, Night Shift), `screenrec` (screen recordings, with the `MintScreen` helper), `extra` (skills, memory, expressions, marks, moving the orb), `trackers` ("let me know when it's done"), `cards` (answers as island cards), `drawn` (`draw_card`: hand-drawn explainer cards for any subject, one card or a series; validates the model's steps and pieces and splits an overfull card onto the next), `convert` (OCR to clipboard, tables to .xlsx, documents translated and converted), `video_edit` (voice video editing with QA), `agentapps` (drive the ChatGPT and Claude apps), `notifications` (read and act on Notification Center), `undo` (the undo journal), `accounts` (Google through Internet Accounts), `hub` + `mcp_client` (connectors to apps' own data over MCP), `composio` (optional: more apps through Composio with the user's own key) |
| `mint.screen` | Seeing and acting on the screen | `axkit` (Accessibility), `ground` (finding the control you meant), `ocr` (on-device text recognition), `vision` (screenshots for the model), `pointer` (finding words and marking them), `memory_sources` (screen memory's reads of the front window), `hands` (every click, drag, scroll, key and piece of typing the screen operator does, by the quietest route: Accessibility, then Mint's background pointer, the real pointer last and handed back; borrows the front only for a step, never switches the user's Space), `operator` (the screen operator: it works in one app's window - pictured alone, even behind the user's windows or on another Space - with a plan, ranked elements, verify, close-ups and step batches; a reviewer and per-app rules for steps that can't be undone; a pause is continued, not restarted) |
| `mint.ui` | Everything drawn | `presence` (menu bar and wiring), `hud` + `orb` (the orb, its face and morphs), `chat`, `settings`, `brain` (skills and memory window), `effects` + `flourishes`, `emotes`, `motion` (60 fps paths and tricks), `marks`, `critters` (agents as creatures), `labels` (pure, no AppKit: tool ids to plain words, fenced outside text removed, counts "9+", "+N more" caps for the notch, bar and agents lists), `sharing` (screen-share visibility), `tutor` (step-by-step guides on screen), `island` (the orb morphing into a recorder, cards, lessons, drop target - Dynamic Island style), `teach_fx` (the pointer ring and click captures while teaching), `sketch` (pure, no AppKit: a drawn card's layout - boxes laid out from their arrows as a flow, cycle, tree or message sequence, arrows routed round other pieces, formulas, formula triangles, numbered steps, groups - its hand-drawn strokes, their timing to the speech, a series' timing, pagination and zoom) + `card_desk` (pure: the screen the user is on, the zoom, where open cards go - centred, side by side or cascaded - at most 3 open, dragging) + `drawn_card` (draws cards with CAShapeLayer strokeEnd animations in non-activating panels, drag to move, a close x on hover; no timer while shown, one call-later per card still to come in a series, everything freed on close), `clipboard_window` (the orb turned into the clipboard card), `onboarding` (the first-run welcome window: profile, voice, permissions, shortcuts, tour) |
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

**In-person meetings** (preview, off by default: pref `meeting_room_voices`, Settings ▸ Meetings ▸ "Tell people apart in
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
installed; finds questions aimed at the user (name, nicknames, "you"); drafts a card with `llm.think`, then refines it
with read-only connector (`connector_agent.ask`) and web (`web_answer`) lookups. Cards are text only and excluded from
screen sharing. The scratch recorder is stopped and deleted by a small watchdog shell if the worker dies, and `copilot_scratch` sweeps leftovers (at worker start and, in a one-shot process, at Lite start). The call app's "never record" rule stops Copilot listening too. Pure parts (questions, dedupe, limits, card text) are tested without audio or a screen.
The profile (`mint.tools.copilot_profile`, pref `copilot_profile`) is asked once in a small setup window
(`python -m mint.ui.copilot_setup`, spawned by `copilot.start()` the first time and from Settings > Meetings); it feeds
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
the conversation history, `tasks.json`, `automations.json` and, when they are on, `timeline.jsonl` and
`screen-memory/`. Logs go to `~/Library/Logs/Mint/mint.log`. None of this is in
the repository.

## Tool calls and the Live server

While a tool call is pending, any realtime input to the Live session (text, audio) is read by the server as the
user talking over it and cancels the call (`tool_call_cancellation`). `Mint._send_note` therefore holds Mint's own
notes (nudges, corrections, carry-on) until the call has its answer, and the "reading ..." line is only shown, not
sent. A cancelled call goes on in the background (`background.detach`). `background.duplicate_of` and
`Mint._duplicate_call` make a repeated call join the running or just-answered one (reads in `background.FUZZY` match
on the same text after a small clean-up: case, quotes, trailing punctuation, please/now), and `background.SAME_TOOL_MAX` caps background calls of one tool. The answer of an interrupted read
is reported once by `background.report` and said to the user.
