# Mint Lite: dictation and meetings without the full Mint

User decision (5 Dec 2026): a small resident Python helper ("Mint Lite"), launched by the Ear, owns dictation
and meetings. The full Mint (~420 MB: Gemini Live, notch UI, tools) loads only when the user talks to Mint.

## Why
- Dictation is used many times a day, Mint once or twice. Today dictation lives in the full Mint process, and with
  Mint unloaded (after 10 min asleep in notch mode) holding fn does nothing at all.
- Meetings (1-2/day) only need: detect a call, record (MintRecorder, Swift), transcribe + notes (one-shot work).

## Processes after the change
| Process | Lives | RSS target | Owns |
|---|---|---|---|
| Ear (Swift, the app's main executable) | always | ~80 MB (as today) | wake word, launches/supervises Lite and Mint |
| Mint Lite (`python -m mint.app.lite`) | always (started by the Ear at launch, restarted if it dies) | <= 90 MB idle | fn dictation, clipboard history (watcher, ⌃⌥V window, save), meeting detection + offer + compact recorder + notes |
| Speech helper (`local_speech --worker`) | on demand, unloads after 5 min idle | ~270 MB while loaded | transcription, diarization |
| Meeting worker (`python -m mint.tools.meetings process <folder>`) | one-shot per meeting, exits | small + speech helper | transcript, speaker names, notes |
| Full Mint (`python -m mint`) | only while the user uses Mint (unloads after 10 min asleep) | ~420 MB | everything else |

## Rules
1. ONE owner of the dictation key: Lite, always (whether the full Mint is loaded or not). The full Mint never
   registers the dictation hotkey while Lite runs (Lite writes a heartbeat/pid file; Mint checks it; if Lite is
   gone Mint registers dictation itself as a fallback - so dictation never breaks).
2. ONE owner of meeting detection/recording: Lite. The full Mint's mic-share watch keeps "stepping aside" for calls
   (unchanged) but no longer offers/starts meetings while Lite runs. Mint's voice tools for meetings ("take notes of
   this meeting", "stop recording", "show the recorder", "what did we decide") ask Lite over a small local socket
   (`~/Library/Application Support/Hey Mint/lite.sock`, line JSON, owner-only permissions) or read the Meetings
   folder for past notes.
3. Lite imports only what it needs (no google.genai, no session/notch/tools): AppKit/Quartz (pill, NSEvent
   monitors), dictation, dictation_live, local_speech (client), speech_text, prefs, audio_devices, meetings (detection +
   recorder control), a small recorder pill. Gemini (dictation engine "gemini" or AI tidy) imports google.genai
   lazily only when that path runs. A test pins the import list (no google.genai / session / notch at import).
4. Dictation in Lite uses the plain mic path (no echo-cancelled stream - that only exists in the full Mint; the
   plain path already mixes channels and levels speech).
5. Mic contention: Lite releases the mic the moment a dictation ends; while the Ear listens for the wake word,
   dictation capture must coexist (the Ear's EarAudio and Lite both reading the mic is fine on macOS); during a
   call Lite never starts dictation capture that would steal the call's mic exclusivity (it never does today).
6. Permissions: Lite runs from the same app bundle's Python as the full Mint (child of the Ear), so Microphone,
   Accessibility and Input Monitoring are attributed to Hey Mint as today. Verify the paste works from Lite.
7. Settings: both read settings.json (prefs reload on change). Dictation history file and Meetings folder are
   shared as today.
8. The Ear starts Lite at launch (packaged and install.sh setups), restarts it with backoff if it exits, stops it on
   quit. Lite exits by itself if the Ear (its parent) dies.
9. Battery: Lite idle = no timers faster than the meeting mic poll (event-driven where possible; mic-user poll every
   3 s only while the display is awake, 15 s away), no animation while nothing shows, speech helper unloaded.

## Phases
- L1: Lite process + Ear supervision + dictation ownership (fallback to Mint) + socket skeleton + import-budget test.
- L1b: clipboard history in Lite (user, 5 Dec): the changeCount watcher (adaptive 1 s / idle 4 s + input monitor), history store,
  the ⌃⌥V clipboard window, Save (window button, ⌘S), image/file entries - single owner like dictation, Mint falls back
  when Lite is gone; Mint's clipboard voice tools read the shared history or ask Lite over lite.sock.
- L2: meetings in Lite (detection, offer, compact recorder pill, MintRecorder control, one-shot meeting worker,
  notification when notes are ready, Mint's meeting tools over the socket).
- L3: measure (RSS/CPU idle and during dictation), audits, install, release.
