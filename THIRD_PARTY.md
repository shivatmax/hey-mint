# Third-party components

Hey Mint's own code is GPL-3.0.

**Included:** the screen-control engine in `launcher/engine` is adapted from
[jev-use](https://github.com/savka777/jev-use) by Savva Bojko, under the MIT licence
(`launcher/engine/LICENSE`).

**Adapted:** how `mint/tools/video.py` picks a video's caption track (the uploader's own before
automatic ones, and the language it is spoken in) follows `select_caption` in
[claude-video](https://github.com/bradautomates/claude-video) (MIT).

**Adapted:** the test-output parsing rules in `agent_tests.py` (how Mint reads a coding agent's test runs: which
runner, what passed and failed, and why) are ported from [dotpals](https://github.com/Rikinshah787/dotpals)
(MIT, Copyright (c) 2026 dotpals contributors), whose parsers are in turn adapted from
[claude-referee](https://github.com/ismaildasci/claude-referee) (MIT, Copyright (c) 2026 İsmail Daşcı).

**Adapted:** the meeting words (`mint/tools/meeting_words.py`: the company in a work e-mail address, the mail
providers to skip) follow `app/src/main/vocab.ts` of [yogurt](https://github.com/FrigadeHQ/yogurt) (MIT); the
restart policy for a recorder that dies mid-call and the parts joined at the end (`mint/tools/meeting_parts.py`, the
restart in `meetings.py`), and the window-gone and process-on-the-mic call-end signals, follow `crashPolicy.ts`,
`capture.ts` and `detect.ts` of yogurt, re-implemented in Python.

**Adapted design:** notch mode's look and motion - the notch shape, sizes, springs, the music, calendar,
battery and shelf views - follow [boring.notch](https://github.com/TheBoredTeam/boring.notch) by TheBoredTeam
(GPL-3.0, the same licence as Hey Mint), re-implemented in Python.

**Adapted:** the way "ask my meetings" (`mint/tools/meeting_ask.py`) fuses word and meaning search by reciprocal rank
and tidies the answer's `[n]` citations (unknown numbers dropped, runs merged, a pile over many meetings dropped), and its
prompt rules, are re-implemented from `app/src/main/library/retrieve.ts`, `agentPrompt.ts` and `app/src/shared/citations.ts`
of [yogurt](https://github.com/frigadehq/yogurt) (MIT).

**Adapted:** the reading rules of `mint/tools/meeting_ax.py` (Zoom's tile and participant words in ten languages, the
Teams tile and talking-mark rules, the Webex roster rows) are ported from `app/src/main/callNames/parse.ts` in
[yogurt](https://github.com/frigadehq/yogurt) (MIT, Copyright (c) Frigade); the bounded tree copy follows its
`call-watch` helper (`app/native/yogurt-mac/main.swift`).

**Ideas, not code**, from these open-source projects (all MIT or BSD):
- **In-person voices** (`mint/tools/meeting_speakers.py`, `attribute_room`): number the voices on the microphone only for a room
  heard on one microphone (under 10 % of the words from the call track), never on a call, follows
  [yogurt](https://github.com/frigadehq/yogurt)'s `app/src/shared/micVoice.ts` and `app/src/main/voices/index.ts` (MIT).
- **ChatGPT and Claude app control** (`mint/tools/agentapps.py`): driving the apps through native accessibility - the Stop button and Claude's "Running …" sidebar rows as the busy signal, "Show N more" paging, and checking the pasted prompt before sending - follows
  [m'kay](https://github.com/maxipesfix/mkay)'s `multi-agent-cli` (BSD-2).
- **Echo detection in meetings** (`mint/tools/meeting_echo.py`): finding the call's leak into the microphone by matching
  loudness curves in 2 s windows at a steady lag, and judging a line on its own span, follows the idea of
  [Yogurt](https://github.com/FrigadeHQ/yogurt)'s `app/src/main/asr/echoDetect.ts` (MIT), re-implemented in Python with numpy.
- **Meeting recorder** (`launcher/recorder`): the Core Audio process tap follows
  [AudioCap](https://github.com/insidegui/AudioCap) (BSD-2) and
  [Meetily](https://github.com/Zackriya-Solutions/meeting-minutes) (MIT).
- **Teach by showing** (`mint/knowledge/teach.py`): events are compressed into steps the way
  [OpenAdapt](https://github.com/OpenAdaptAI/OpenAdapt) (MIT) and
  [microsoft/skill-recorder](https://github.com/microsoft/skill-recorder) (MIT) do it.
- **Tutor mode** (`mint/ui/tutor.py`): pointing one step at a time and repairing a missing target follow
  [Clicky](https://github.com/farzaa/clicky), [MudrikNow](https://github.com/abdallahmagdy15/mudriknow) and
  [ClickTutor_AI](https://github.com/Nishant8677/ClickTutor_AI) (all MIT).

It uses, but does not include, the following; each keeps its own license, which you should
review before redistributing a build:

| Component | How it is used | Where it comes from |
|---|---|---|
| openWakeWord code (Apache-2.0) and its shared melspectrogram / embedding feature models (Apache-2.0, from Google's speech embedding) | Speech features for the “Hey Mint” detector. None of openWakeWord's own pre-trained wake word models (CC BY-NC-SA 4.0) are used | `pip install openwakeword`; feature models downloaded by `install.sh` |
| 3D-Speaker CAM++ speaker model (Apache-2.0) | The voice lock | Downloaded by `install.sh` from the sherpa-onnx releases |
| Google Gemini API | Voice, reasoning, background work | Your own API key |
| OpenAI API | Background agents (GPT-6 Luna) and Codex | Your own API key or ChatGPT sign-in |
| TypeSafe Jev | Fast choices, and every action of the screen-control engine | Your own API key |
| PyObjC, NumPy, Pillow, mss, onnxruntime, PyAudio, kaldi-native-fbank | Runtime libraries | `requirements.txt` |
| transcribe.cpp / `transcribe-cpp` (MIT, by the Handy authors, built on ggml) | Speech to text on this Mac | `requirements.txt` |
| Speech models from Handy's catalog (huggingface.co/handy-computer): NVIDIA Parakeet (CC-BY-4.0), NVIDIA Nemotron and Sortformer (NVIDIA Open Model License), Qwen3-ASR and Whisper (Apache-2.0), Silero VAD (MIT) | Optional local transcription; downloaded only when you choose one in Settings ▸ Dictation | Hugging Face, at the pinned revision |
| yt-dlp (Unlicense) | Fetching web videos and their captions for `watch_video` | `requirements.txt` |
| openpyxl (MIT) | Writing .xlsx files for `make_spreadsheet` | `requirements.txt` |
| parakeet-mlx (Apache-2.0), optional | On-device transcription for `watch_video`, when installed | `pip install parakeet-mlx` |
| Google Fonts (Bricolage Grotesque, Atkinson Hyperlegible, JetBrains Mono) | The guide's typography | Loaded from fonts.googleapis.com |
| Simple Icons (CC0-1.0) and svgl (MIT) logo SVGs | App logos in the app library and Settings (`mint/assets/brands/`); each logo is a trademark of its owner, shown only to name the app Mint works with | simpleicons.org, svgl.app |

`models/hey_mint.json` and `models/hey_mint_data.npz` were trained for this project from
synthetic “Hey Mint” phrases (macOS system voices) and public speech (LibriSpeech, CC BY 4.0)
features; see `scripts/train_hey_mint.py`.

**Wake word training data, note for commercial builds:** the synthetic phrases were spoken by macOS system
voices (`say`). Apple's macOS licence allows those voices for personal, non-commercial use, so any paid,
hosted or commercial build must first retrain the detector from commercially licensed recordings (your own
voice recordings, or a text-to-speech service whose terms allow it). LibriSpeech (CC BY 4.0) only needs
attribution.
