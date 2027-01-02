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

**Adapted:** Mint Peek (`mint-apps/peek`, an app that is added, not part of Mint's download; the part it shares with the other added
apps is `mint-apps/kit/Access.swift`) takes window pictures, brings a window
forward and hears of the Dock and of ⌘Tab's row the way [DockDoor](https://github.com/ejbills/DockDoor) does (Copyright (C) 2024
Ethan Bills, GPL-3.0, the same licence as Hey Mint), which itself follows [AltTab](https://github.com/lwouis/alt-tab-macos)
(GPL-3.0); rewritten, much smaller, in Swift.

**Ideas:** Mint Widgets (`mint-apps/widgets`, added too) has code and drawings of its own. Its soft shapes and waving progress lines are
in the manner of Google's Material 3 Expressive. The weather comes from [Open-Meteo](https://open-meteo.com) (CC BY 4.0), what
happened on a day from Wikipedia (CC BY-SA 4.0).

**Used, not included:** the Weather widget of the notch's boards (`mint/widgets/weather`) shows the weather from
[Open-Meteo](https://open-meteo.com) (CC BY 4.0).

**Adapted:** the rules by which Mint Quit (`mint-apps/quit`, an app that is added, not part of Mint's download) leaves an app open (act only on a
window the user closed, look twice, keep it when anything is unclear) follow [CloseQuit](https://github.com/MehbubRashid/CloseQuit)
(MIT, Copyright (c) 2026 MehbubRashid); the code is Mint's own.

**Used, not included:** Mint Compress (`mint-apps/compress`, an app that is added) packs and opens archives with macOS's own copy of
[libarchive](https://www.libarchive.org) (BSD), the library behind its `tar`. Nothing of it is bundled.

**Used, not included:** Mint Video (`mint-apps/video`, an app that is added) has the work done by
[HandBrake](https://handbrake.fr)'s command-line program (Copyright (C) 2003-2026 The HandBrake Team, GPL-2.0). It is a program of its own:
nothing of it is in Mint, in the app or in this repository. The app fetches HandBrake's own release from GitHub when the user clicks **Get the
engine**, keeps the half for this kind of Mac with its licence beside it, and starts it as it is. Its [source](https://github.com/HandBrake/HandBrake) is
with HandBrake. HandBrake is a name of its makers, who have nothing to do with Mint Video.

**An idea, no code:** in Mint Drops (`mint-apps/drops`, an app that is added), recent copies hang from the top of the screen, as in
[Tendedero](https://github.com/alejandrobujan/tendedero) (© 2026 Alejandro Buján).

**Adapted:** in Mint Shots (`mint-apps/shots`, an app that is added), the shape of the arrow follows
[capcap](https://github.com/realskyrin/capcap) (Copyright (c) 2026 realskyrin, MIT); the code is Mint's own. **Ideas, no code:** that frames of a long page have to be
proved before they are joined, from capcap too, the screen that stands still first, from [screvia](https://github.com/satotek/screvia) (satotek, MIT), and which of macOS's text readers to ask, from [TRex](https://github.com/amebalabs/TRex) (Ameba Labs, MIT).

**Adapted:** Mint Face ID (`mint-apps/face`, added too) follows [Glance](https://github.com/jonnyoo/glance) (Copyright (c) 2026 Jonathan
Zhou, MIT) in how a face is put in place for the network, how the password is typed into the lock screen alone, and how a window
shows above it, which is from [SkyLightWindow](https://github.com/Lakr233/SkyLightWindow) (Copyright (c) 2025 Lakr Aream, MIT).
Its networks are [GhostFaceNets](https://github.com/HamadYA/GhostFaceNets) (Copyright (c) 2022 HamadYA, MIT;
trained by its authors on MS1MV3, a research collection) and [Silent-Face-Anti-Spoofing](https://github.com/minivision-ai/Silent-Face-Anti-Spoofing)
(Copyright 2020 Minivision, Apache-2.0), written in another format with 8-bit weights: `mint-apps/face/Models/README.md`.

**Adapted:** Mint Touch (`mint-apps/touch`, added too) reads the trackpad and the motion sensor the way these projects found out, and is
otherwise written anew: how a touch is laid out in macOS's private MultitouchSupport follows
[OpenMultitouchSupport](https://github.com/Kyome22/OpenMultitouchSupport) (Copyright (c) 2019 TakutoNakamura, MIT); slides along an
edge, and telling them from pointing, [SlideSense](https://github.com/shashvat1965/slidesense) (Copyright (c) 2026 SlideSense
contributors, MIT), [Edgy](https://github.com/garavitgabriel/edgy) (Copyright (c) 2026 Gabriel Garavit, MIT; holding the pointer still, too) and
[TocaPad](https://github.com/getguruhat/tocapad-macos) (Copyright (c) 2026 GuruHat contributors, MIT); the motion sensor
[apple-silicon-accelerometer](https://github.com/olvvier/apple-silicon-accelerometer) (Copyright (c) 2026 olvvier, MIT) and
[Tapify](https://github.com/versacecrispies/Tapify) (Copyright (c) 2026 versacecrispies, MIT). Tapping the frame of the screen is an idea
of LidTap by Yemcube; none of its code was read or used.

**Adapted:** Mint Clean (`mint-apps/clean`, added too) follows [PureMac](https://github.com/momenbasel/PureMac) (Copyright (c) 2026 PureMac
Contributors, MIT) in which folders of apps and developer tools are only copies, which never may be touched, and where an app leaves
files. The code is written anew.

**Ideas:** Mint Sketch (`mint-apps/sketch`, added too) is written anew. Which tools are useful on a screenshot, and that a mark on a video can hold the picture, are
ideas from what [macshot](https://github.com/sw33tLie/macshot) by sw33tLie and its fork [Markclip](https://github.com/dixmcmillan/markclip) (both GPL-3.0) say
they do; none of their code was read or used.

**Adapted:** Mint Sound (`mint-apps/sound`, added too) changes an app's volume the way [Smorza](https://github.com/rokoov/smorza) (Copyright
(c) 2026 rokoov, MIT) does: how the tap, the private device and its streams are put together, a headset's microphone left alone, and the
check whether macOS allows it. From [Fader](https://github.com/pantafive/fader) (Copyright (c) 2026 pantafive, MIT) are the rules for which app a
sound belongs to, the new way built before the old one ends, and the volume faded frame by frame. That macOS's own quieting during a call
can be kept away from it was found by Charlie Baker for [FineTune](https://github.com/ronitsingh10/FineTune) (pull request 482); written anew. That a boost to 400 % needs a limiter that looks ahead was shown by
[Subele](https://github.com/carlostapiacl/subele) (Carlos Tapia, MIT); only the idea was taken.

**Ideas:** Mint Keyboard (`mint-apps/keyboard`, added too) makes every sound with its own code; no recording comes with it. That a keyboard can be built from the
sounds of its parts, and that those are short bands of noise rather than tones, are ideas from [thockyard](https://github.com/nirajkhetre/thockyard) (MIT) by Niraj Khetre and
[Clatterbox](https://github.com/zordhalo/clatterbox) (Apache-2.0); the code is written anew. It reads the sound packs people made for
[Mechvibes](https://github.com/hainguyents13/mechvibes) by Hai Nguyen, whose list (`config.json`) is described there. Packs belong to those who made them, and none is part of Mint.

**Ideas:** Mint Ports (`mint-apps/ports`, added too) looks at what BarCtl (no source published that we found), [PortKiller](https://github.com/productdevbook/port-killer) (MIT)
and [LeftOpen](https://github.com/SonghaiFan/leftopen) (MIT) show: ports beside containers and servers, the project's name instead of the program's, and a
second, clearer question before something is ended at once. No code of theirs is in it.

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
| llama.cpp (MIT, by the ggml authors) | Runs the brain when Mint works without Gemini; downloaded only when you choose that | github.com/ggml-org/llama.cpp releases, at a pinned build |
| Qwen 3.5 2B and 4B (Apache-2.0, by the Qwen team, Alibaba Cloud), in GGUF form | The optional brain on this Mac; downloaded only when you choose one | Hugging Face, at the pinned revision |
| Supertonic 3 (OpenRAIL-M, by Supertone) | Optional natural voices on this Mac; downloaded only when you choose them. Its licence has use restrictions and asks that generated speech is disclosed as such | Hugging Face, at the pinned revision |
| yt-dlp (Unlicense) | Fetching web videos and their captions for `watch_video` | `requirements.txt` |
| openpyxl (MIT) | Writing .xlsx files for `make_spreadsheet` | `requirements.txt` |
| parakeet-mlx (Apache-2.0), optional | On-device transcription for `watch_video`, when installed | `pip install parakeet-mlx` |
| Google Fonts (Bricolage Grotesque, Atkinson Hyperlegible, JetBrains Mono) | The guide's docs pages | Loaded from fonts.googleapis.com |
| Schibsted Grotesk (SIL Open Font License 1.1, The Schibsted-Grotesk Project Authors) | The landing page's typography | `guide/assets/fonts/`, with its licence in `OFL.txt` |
| Simple Icons (CC0-1.0) and svgl (MIT) logo SVGs | App logos in the app library and Settings (`mint/assets/brands/`), in Mint Sound (`mint-apps/sound/Pictures/`) and on the landing page (`guide/assets/brands/`); each logo is a trademark of its owner, shown only to name the app Mint works with | simpleicons.org, svgl.app |

`models/hey_mint.json` and `models/hey_mint_data.npz` were trained for this project from
synthetic “Hey Mint” phrases (macOS system voices) and public speech (LibriSpeech, CC BY 4.0)
features; see `scripts/train_hey_mint.py`.

**Wake word training data, note for commercial builds:** the synthetic phrases were spoken by macOS system
voices (`say`). Apple's macOS licence allows those voices for personal, non-commercial use, so any paid,
hosted or commercial build must first retrain the detector from commercially licensed recordings (your own
voice recordings, or a text-to-speech service whose terms allow it). LibriSpeech (CC BY 4.0) only needs
attribution.
