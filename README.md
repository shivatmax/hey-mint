<p align="center">
  <img src="docs/media/readme/hero.webp" width="100%" alt="Hey Mint in the MacBook notch. “Your notch woke up.” Hey Mint answers requests such as “Hey Mint, what's on today?” and “find my launch files.”">
</p>

<div align="center">

# Hey Mint

### The privacy-first, open-source voice assistant that lives in your MacBook's notch

Say “Hey Mint”. It talks back, sees your screen, and clicks and types for you. An open alternative to OpenAI Skydive.<br>
**No account, no analytics in the app, and your requests never pass through a server of ours.** Run it on open models on your Mac with no key, for lighter work,<br>
or with your own free Gemini key. [What stays on your Mac](#privacy-first)

**Install it: paste this into Terminal** (Apple silicon, macOS 14.2 or later)

```bash
curl -fsSL https://raw.githubusercontent.com/shivatmax/hey-mint/main/packaging/install.sh | bash
```

[![Download for macOS](https://img.shields.io/badge/Download_for_macOS-FFD166?style=for-the-badge&logo=apple&logoColor=0B1114)](https://github.com/shivatmax/hey-mint/releases/latest)
[![See the guide](https://img.shields.io/badge/See_the_guide-5FE0CF?style=for-the-badge&labelColor=5FE0CF)](https://hey-mint.pages.dev/)
[![Star on GitHub](https://img.shields.io/badge/Star_on_GitHub-0B4B46?style=for-the-badge&logo=github&logoColor=white)](https://github.com/shivatmax/hey-mint)

[![Latest release](https://img.shields.io/github/v/release/shivatmax/hey-mint?color=0B4B46&label=release)](https://github.com/shivatmax/hey-mint/releases/latest)
[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0-0B4B46)](LICENSE)

<a href="https://www.producthunt.com/products/hey-mint?embed=true&amp;utm_source=badge-featured&amp;utm_medium=badge&amp;utm_campaign=badge-heymint"><picture><source media="(prefers-color-scheme: dark)" srcset="https://api.producthunt.com/widgets/embed-image/v1/featured.svg?post_id=1381362&amp;theme=dark"><img src="https://api.producthunt.com/widgets/embed-image/v1/featured.svg?post_id=1381362&amp;theme=light" width="250" height="54" alt="Hey Mint, featured on Product Hunt"></picture></a>

[![As seen on Open Source Alternatives](https://www.opensourcealternatives.to/badge-osa.svg)](https://www.opensourcealternatives.to)

If Hey Mint is useful to you, a star helps other people find it.

</div>

https://github.com/user-attachments/assets/165b3c07-b49e-4b4e-9660-080de831b36c

<p align="center"><sub>Turn the sound on. 1:51, also on <a href="https://youtu.be/dmxK-wFhuow">YouTube</a>.</sub></p>

## Privacy first

What you say never passes through a server of ours. Your Mac talks straight to the AI you picked, or the AI runs on your Mac.
You choose in the welcome window or in Settings. Running on your Mac needs a one-time download.

| | **Run on this Mac** | **With your Gemini key** |
|---|---|---|
| Listening for “Hey Mint” | On your Mac | On your Mac |
| What you say to it | Stays on your Mac | Goes to Google once it is awake |
| What is on your screen | Stays on your Mac | Goes to Google when a task needs it |
| Dictation (unless you turn on AI clean-up) | Stays on your Mac | Stays on your Mac with a speech model set to *On this Mac*, or goes to Google |
| Memory, clipboard, notes, recordings | Saved on your Mac | Saved on your Mac. Google gets what Hey Mint works on: a meeting's transcript for its notes, a recording's audio or pictures when Gemini writes it down or works on it, and short pieces of memory and transcripts so it can find them |

<sub>Google's free tier may use what it gets to improve its products. On *This Mac*, what needs the web still goes out: a search, the weather,
a site you open, downloads and update checks, and what you give to an app, an AI plan, an agent or a remote control you connect yourself.</sub>

- **We don't track you.** The app sends us nothing about how you use it. There is no account to make.
- **Asleep means asleep.** No audio leaves your Mac until Hey Mint is awake, unless Gemini is writing down your dictation,
  a recording or a call for Copilot.
- **You say yes first.** Doing whole jobs in your apps by itself is off until you turn it on. By default it then asks
  before it sends, pays or deletes. A quick “send Alex a message that I'm late” counts as your yes; when it isn't sure, it asks.
- **Passwords are yours.** Hey Mint stays out of password fields, and leaves the password apps it knows out of
  the pictures it takes to click and type in your apps.
- **You can always stop it.** Say “stop”. While it is using your apps by itself, <kbd>esc</kbd> twice stops it too.
- **Check it yourself.** All the code is here, and [PRIVACY.md](PRIVACY.md) lists everything that is sent, when and to whom.

## It uses your Mac

<p align="center">
  <img src="docs/media/readme/hands.webp" width="100%" alt="“Say it. It does the clicks.” Hey Mint searches for a flight in the browser by itself: it fills in the cities and the date and opens the results.">
</p>
<p align="center">
  <img src="docs/media/readme/point.webp" width="49%" alt="“Where's the deadline?” Hey Mint finds the line in a document, draws a box around it and says the date.">
  <img src="docs/media/readme/translate.webp" width="49%" alt="“Reads it in your words.” Hey Mint translates what is on the screen, in place.">
</p>

## It lives in your notch

<p align="center">
  <img src="docs/media/readme/notch.webp" width="100%" alt="“Your notch does things now.” The MacBook notch opens into a small home with the calendar, a file shelf and Hey Mint's buttons.">
</p>
<p align="center">
  <img src="docs/media/readme/music.webp" width="49%" alt="“Plays your music.” The song, its cover and the controls in the notch.">
  <img src="docs/media/readme/search.webp" width="49%" alt="“Finds your files.” Search for files and apps from the notch.">
</p>

**And you arrange it.** Click the pencil in the open notch to put your own widgets there: music, next events, a focus timer, sliders,
switches, your apps, buttons of your own. Make the notch bigger or smaller, and keep one board for work and one for home. A widget is
[one small Python file](mint/widgets/README.md), so you can add yours.

**Drag things to it.** A window: the notch opens with layouts, let go on one. A file: keep it on the shelf, AirDrop it, make it smaller,
convert it or zip it, right there.

## It works while you don't

<p align="center">
  <img src="docs/media/readme/coding.webp" width="100%" alt="“Keeps an eye on Claude Code.” The notch shows what each coding agent is doing and when one needs an answer.">
</p>
<p align="center">
  <img src="docs/media/readme/crew.webp" width="100%" alt="“Big jobs get a crew.” Hey Mint's helpers, a row of small animals, dance and wave next to the orb.">
</p>

## And the small tools are in there too

<p align="center">
  <img src="docs/media/readme/dictate.webp" width="49%" alt="“Types what you meant.” Hold a key and talk: dictation puts clean text where the cursor is.">
  <img src="docs/media/readme/meeting.webp" width="49%" alt="“Takes notes. No bot in the call.” Hey Mint records a meeting on the Mac and writes the notes.">
</p>
<p align="center">
  <img src="docs/media/readme/clipboard.webp" width="49%" alt="“Remembers every copy.” Clipboard history you can search and paste from.">
  <img src="docs/media/readme/video.webp" width="49%" alt="“Edits video by voice.” Hey Mint cuts a clip, makes it vertical and burns in captions.">
</p>

<p align="center"><a href="https://hey-mint.pages.dev/"><b>See everything it does</b></a></p>

## Add-ons: take what you want, or make your own

Small apps that stay out of Hey Mint until you click Install, in **Settings ▸ Mint apps ▸ Get apps**. They are free, each one is
reviewed first, and one that is off uses no memory. They update themselves, and the ones you **pin** stay in the sidebar.
Search them by what you want to do, or look through the categories, the featured ones and what is new.
Drag a file to the notch and the apps that can open it are there: let a video go on Studio, a picture on Sketch.
Dictation, Meetings, Clipboard and Files come with Hey Mint.

**Rather type than talk?** Turn off **Voice** in Settings ▸ General: nothing listens any more, and the notch and the chat stay.
**Only want these small apps?** Turn off **Notch and chat** there. The notch, the chat and the voice are then not loaded at all, which frees
about 230 MB of memory. Dictation, Clipboard, Files and Meetings have a switch each in the same place.

<p align="center">
  <img src="docs/media/readme/apps.webp" width="100%" alt="“Small apps. Add what you like.” Hey Mint's Settings, on the Mint apps page: Mint Face ID is installed with one click, opened, and pinned to the sidebar.">
</p>
<p align="center">
  <img src="docs/media/readme/mint-apps.webp" width="100%" alt="All 19 Mint apps: Windows, Switches, Files, Dictation, Clipboard, Meetings, Clean, Compress, Drops, Face ID, Peek, Quit, Shots, Sketch, Sound, Studio, Touch, Video and Widgets. The last tile says Make your own.">
</p>
<p align="center">
  <img src="docs/media/readme/face.webp" width="49%" alt="“Look. Blink. You're in.” A drawing of a locked Mac: Mint Face ID says “Looking for you”, “Blink to unlock” and “Hello, Alex”, and the desktop opens.">
  <img src="docs/media/readme/settings.webp" width="49%" alt="“Settings made simple.” A short sidebar: Mint apps on top, four pages, the apps you pinned, and blocks for the rest at the bottom.">
</p>

| Add-on | What it does |
|---|---|
| **Mint Face ID** | Look at your locked Mac and blink, and it unlocks. The camera is off while you work |
| **Mint Peek** | Your windows as pictures from the Dock, and <kbd>⌥Tab</kbd> through all of them |
| **Mint Quit** | Close an app's last window and the app quits, instead of staying open in the Dock |
| **Mint Windows** | Halves, corners, thirds and grids: with shortcuts, by dragging to an edge, or from the notch |
| **Mint Switches** | Dark mode, keep awake, hidden files and more, one click away in the notch |
| **Mint Widgets** | 22 soft widgets on your desktop: calendar, clocks, weather, notes, to do, focus timer and more, with themes |
| **Mint Clean** | Free up storage and memory: caches, big files, copies, and apps with all they kept. You see everything first, and can put it back |
| **Mint Compress** | Files into a small zip or 7z with <kbd>⌃⌥Z</kbd>, and archives back into files |
| **Mint Video** | Make videos play anywhere, smaller, or fit a size to send, with <kbd>⌃⌥X</kbd>. HandBrake's engine does the work |
| **Mint Studio** | Record your screen and it zooms in where you click, with your face and voice. Also edits videos, pictures and sound: background away, pauses cut, crop, GIF, and captions on macOS 26. <kbd>⌃⌥O</kbd> |
| **Mint Shots** | Screenshots with <kbd>⌃⌥4</kbd>: draw on them, hide private things, take pages longer than the screen, copy text, record, make GIFs |
| **Mint Touch** | Slide along the trackpad's edges for volume and brightness; tap its corners, or your screen's frame, to open what you chose |
| **Mint Sketch** | An **Edit** button on pictures you paste: draw, write, blur what is private, and it goes back in its place. Or press <kbd>⌃⌥P</kbd> |
| **Mint Sound** | A volume of its own for every app, and for websites such as Google Meet; one app on the headphones, the rest on the speakers |
| **Mint Keyboard** | Your typing sounds like a mechanical keyboard. 14 to choose from, a typewriter, a marimba, bubbles; or build your own and click any key to change its sound. <kbd>⌃⌥Y</kbd> |
| **Mint Ports** | See every server, container and virtual machine that runs, with its project, memory and how long, and stop it with a click. <kbd>⌃⌥N</kbd> |
| **Mint Drops** | What you copied in the last two minutes, one click away, to paste one thing or several |

**Anyone can make one.** An add-on is a folder in [`mint-apps`](mint-apps): one small file that describes it, and your Swift
code. Hey Mint draws its Settings page for you, and `make try-app APP=your-folder` puts it in your own Hey Mint. Open a pull request, and once
it is reviewed and merged, everyone can install it. **[Make your first one in five minutes](mint-apps/README.md)**, or
[suggest one](https://github.com/shivatmax/hey-mint/issues/new/choose).

## One app instead of two

| | **Hey Mint** | **OpenAI Skydive** | **Boring Notch** |
|---|:---:|:---:|:---:|
| Sees your screen, clicks and types | ✅ | ✅ | – |
| Music, calendar and files in the notch | ✅ | – | ✅ |
| Dictation, meeting notes, clipboard | ✅ | – | – |
| Open source | ✅ | – | ✅ |
| AI models | Gemini, Claude, ChatGPT, Ollama, or models on your Mac | OpenAI | – |
| Price | Free, with your own AI key or without one | ChatGPT Pro or Business Premium | Free |

<sub>Checked on 22 December 2026 on [OpenAI's page](https://openai.com/index/meet-skydive/) and in
[Boring Notch's README](https://github.com/TheBoredTeam/boring.notch); “–” means not offered or not mentioned there.
ChatGPT Pro has Skydive outside the EEA, UK and Switzerland only. Skydive also runs on Windows, and Boring Notch also shows volume and brightness. Hey Mint's voice is Google's Gemini
Live, or an open model on your Mac; the other models do the thinking, the long jobs and the screen work.</sub>

## Install

You need a Mac with Apple silicon and macOS 14.2 or later. For the brain, take a free
[Gemini key](https://aistudio.google.com/apikey) (Google's free limits apply), or press *Run on this Mac* for open models
that need no key and no account.

```bash
curl -fsSL https://raw.githubusercontent.com/shivatmax/hey-mint/main/packaging/install.sh | bash
```

This is the quickest way: it opens without the trip to System Settings that a download needs. With [Homebrew](https://brew.sh):

```bash
brew install --cask shivatmax/tap/hey-mint
```

Or [download the app](https://github.com/shivatmax/hey-mint/releases/latest), drag it onto Applications and approve it once.
A welcome window does the rest in about two minutes, and asks for the permissions Hey Mint needs.

**Then say:** “Hey Mint, what's on today?” Or press <kbd>⌘J</kbd> and type.

<details>
<summary><b>What the install line does</b></summary>

<br>

It downloads the latest release, checks its checksum, puts Hey Mint in Applications, removes the “downloaded from the
internet” mark from that copy (what **Open Anyway** does) and opens it. [Read the script](packaging/install.sh) first if
you like; it is also at `https://hey-mint.pages.dev/install.sh`.

</details>

<details>
<summary><b>macOS says “Apple could not verify Hey Mint”</b></summary>

<br>

You see this once, if you downloaded the app yourself. Click **Done**, then:

- open **System Settings ▸ Privacy & Security**, scroll down to *“Hey Mint” was blocked…* and click **Open Anyway**;
- on macOS 14, right-click **Hey Mint** in Applications, choose **Open**, then **Open**.

Apple lets an app skip this only if its developer pays a yearly fee, and Hey Mint is free.

</details>

<details>
<summary><b>Let Claude Code, Codex or Cursor set it up</b></summary>

<br>

Paste this to it:

```text
Set up Hey Mint on this Mac. Read https://raw.githubusercontent.com/shivatmax/hey-mint/main/docs/agent-setup/SKILL.md
and follow it. Tell me what you will install and wait for my yes. Leave the API key, the macOS permissions and
Mint's switches to me, and tell me exactly which ones I need. When I have done them, connect the MCP server and
check it with a small job.
```

Afterwards it can hand screen work to Hey Mint over MCP, once you turn on **Settings ▸ AI models & agents ▸ Your coding
apps ▸ What they may do ▸ Let other AI apps use Mint**. It can't approve anything for you. [More](docs/usage.md#let-other-ai-apps-use-mint)

</details>

<details>
<summary><b>Build from source</b></summary>

<br>

You need Python 3.11+, the Xcode command line tools (`xcode-select --install`) and [Homebrew](https://brew.sh).

```sh
brew install portaudio
git clone https://github.com/shivatmax/hey-mint.git
cd hey-mint
./set-key.sh          # paste your Gemini key (stored in .env, readable only by you)
./install.sh          # builds ~/Applications/Mint.app
open ~/Applications/Mint.app
```

To update it, run `git pull` and `./install.sh` again. More keys and settings:
[docs/usage.md](docs/usage.md#16-configuration-and-files).

</details>

### Updates

The downloaded app updates itself while your Mac is idle, and your data and permissions stay. It installs an update
only if the checksum is right and it is signed by the same certificate as the app you have. Switch it off or check by
hand in **Settings ▸ Updates & Help**.

## Questions

<details>
<summary><b>Is there a private voice assistant for Mac?</b></summary>
<br>
Hey Mint can be one. Press <b>Run on this Mac</b> and it listens, thinks and speaks with open models on your Mac, with no key and no account: your voice
and your screen stay there, unless you connect an AI plan, a screen model, an agent or a remote control of your own. With a Gemini key it does more, and then what you say and the screen it needs go to Google. <a href="PRIVACY.md">Everything that is sent</a>
</details>

<details>
<summary><b>Is there an open-source alternative to OpenAI Skydive?</b></summary>
<br>
Yes, Hey Mint is one: a GPL-3.0 Mac app that hears you, sees your screen, and clicks and types in your apps. It runs on
your own AI key or plan, or on open models on your Mac with no key. It is an independent project, not made by or connected with OpenAI.
</details>

<details>
<summary><b>Is it free?</b></summary>
<br>
The app is. The AI runs on your own Gemini key, which has a free tier with Google's limits, or on open models on your own
Mac, with no key and no limits (lighter work; Gemini is better at long jobs). Other keys, or a Claude or
ChatGPT plan you already pay for, are optional.
</details>

<details>
<summary><b>Can it replace my notch app?</b></summary>
<br>
For music, calendar, a file shelf with AirDrop, charging, search and quick switches, yes. It doesn't replace the macOS
volume and brightness overlays.
</details>

<details>
<summary><b>Can it replace Rectangle?</b></summary>
<br>
For most people, yes, with Mint Windows (Settings ▸ Mint apps ▸ Get apps ▸ Install): halves, corners, thirds, the next display, the same shortcuts, dragging to an edge, and all windows
of an app in a grid or side by side. Hey Mint takes over your choices. It has no Todo mode, list of ignored apps or
<code>rectangle://</code> links.
</details>

<details>
<summary><b>Can I add more small apps, or make one?</b></summary>
<br>
Yes. Settings ▸ Mint apps ▸ Get apps has apps that are there only when you click Install: Mint Windows,
Mint Switches, Mint Peek (your windows as pictures from the Dock, and ⌥Tab through all of them), Mint Widgets (22 soft
widgets on your desktop, in the colours of your wallpaper), Mint Quit (close an app's last window and the app quits),
Mint Clean (frees up storage and memory, and uninstalls apps with all their files),
Mint Compress (files into a small zip or 7z, and back),
Mint Video (videos that play anywhere, or get smaller),
Mint Studio (record your screen and edit videos, pictures and sound),
Mint Shots (screenshots to draw on, long pages, text from the screen, recordings),
Mint Drops (what you just copied, one click away),
Mint Touch (the trackpad's edges and taps on the screen's frame do what you choose),
Mint Sketch (draw and write on any picture or video before you send it),
Mint Sound (a volume of its own for every app),
Mint Keyboard (your typing sounds like a mechanical keyboard),
Mint Ports (what runs on your Mac, with a Stop button)
and Mint Face ID, which unlocks your Mac when it sees you. An app is a folder in <a href="mint-apps"><code>mint-apps</code></a>:
follow <a href="mint-apps/README.md">its guide</a>, open a pull request, and it can show up for everyone.
The four that come with Hey Mint (Dictation, Clipboard, Files and Meetings) can be switched off or removed too.
</details>

<details>
<summary><b>Can I open a Mint app like a normal Mac app?</b></summary>
<br>
Yes. Turn on <b>Show as a Mac app</b> on its page (Settings ▸ Mint apps) and Mint Studio, for example, gets its own icon in Applications: open it
with ⌘Space, or keep it in the Dock or on the desktop. It works for every Mint app but the clipboard, and it takes no memory. If you make
an app, one line in its <code>app.json</code> allows it: <a href="mint-apps/README.md#let-people-use-it-as-a-mac-app">how</a>.
</details>

<details>
<summary><b>Does it work without a notch, or on Windows, Linux or Intel Macs?</b></summary>
<br>
Without a notch, yes: Hey Mint floats as an orb, or draws a notch at the top of the screen. The app is for Apple silicon Macs
only.
</details>

<details>
<summary><b>Does it work offline, or with local models?</b></summary>
<br>
With local models, yes: press <b>Run on this Mac</b> in the welcome window, or choose <i>This Mac</i> in Settings ▸ AI models &amp; agents. After one download of
about 2.7 GB, Hey Mint hears you and thinks with open models and answers in your Mac's own voice, with no API key and no account.
(Ten more natural voices are 400 MB extra.) Your voice and your screen stay on your Mac, unless you connect a plan or a screen model of your own. It is made
for Macs with 8 GB and up. Only what needs the web goes online, such as a search, the weather or a site you open. Clicking and typing
needs <i>Use apps by itself</i> turned on and one more model: for websites on any Mac, for apps on one with 16 GB. Gemini is still
better at that, at long jobs and at research, and you can switch between the two with one click.
<a href="https://hey-mint.pages.dev/local-voice-assistant">What works on your Mac alone</a>
</details>

<details>
<summary><b>Will it click something I didn't want?</b></summary>
<br>
It can make mistakes, like every screen agent. In a whole job it asks, by default, before it sends,
pays or deletes. For a quick request, asking for it counts as your yes. Deleted files go to the Trash, and <kbd>esc</kbd> twice stops it.
</details>

More help: [troubleshooting](https://hey-mint.pages.dev/docs/troubleshooting) ·
[discussions](https://github.com/shivatmax/hey-mint/discussions) ·
[report a problem](https://github.com/shivatmax/hey-mint/issues/new/choose)

## Join in

**A ⭐ helps other people find Hey Mint.** Want to change something? Start with [CONTRIBUTING.md](CONTRIBUTING.md) or a
[good first issue](https://github.com/shivatmax/hey-mint/labels/good%20first%20issue), or [make an add-on](mint-apps/README.md). `make setup && make demo`
plays the animations without a key. How it is built: [architecture](docs/architecture.md), [development](docs/development.md),
[every command](docs/usage.md).

## License

[GPL-3.0-or-later](LICENSE), © 2026 shivatmax and the Hey Mint contributors. Code you copy from here must stay under the
GPL, with its notices ([NOTICE](NOTICE)). The name, logo and orb character are [trademarks](TRADEMARKS.md), so forks need
their own. For a closed-source product, ask about a [commercial licence](https://github.com/shivatmax).

Made by **Shiv Awasthi**: [LinkedIn](https://www.linkedin.com/in/shivawasthi/) · [GitHub](https://github.com/shivatmax) · [X](https://x.com/ShivAwasthi007)

<sub>Built with [Gemini Live](https://ai.google.dev/), [Qwen](https://github.com/QwenLM) and
[llama.cpp](https://github.com/ggml-org/llama.cpp) (on your Mac), [openWakeWord](https://github.com/dscripka/openWakeWord),
[3D-Speaker CAM++](https://github.com/modelscope/3D-Speaker) via
[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx), [PyObjC](https://pyobjc.readthedocs.io/),
and Apple's Accessibility, Vision and Core Animation frameworks. Hey Mint is an independent
project, not affiliated with Apple, Google or OpenAI. Skydive and ChatGPT are OpenAI's names; Boring Notch belongs to its authors.</sub>
