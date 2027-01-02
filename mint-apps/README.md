# Mint apps: add-ons for Hey Mint

Small apps that people add to Hey Mint in **Settings ▸ Mint apps ▸ Get apps**. Each folder here is one app. They are not part
of Hey Mint's download: an app is fetched when someone clicks Install, and only the ones that are on use any memory.

You can make one. When your pull request is merged, GitHub builds it, signs it, and it shows up in everyone's Hey Mint.

| Folder | App |
|---|---|
| [`peek`](peek) | Mint Peek: windows as pictures from the Dock, ⌥Tab through all windows |
| [`widgets`](widgets) | Mint Widgets: 22 soft widgets for the desktop, coloured from the wallpaper |
| [`quit`](quit) | Mint Quit: close an app's last window and the app quits |
| [`clean`](clean) | Mint Clean: frees up storage and memory, and uninstalls apps with all they kept |
| [`compress`](compress) | Mint Compress: files into a small zip or 7z, and archives back into files |
| [`video`](video) | Mint Video: makes videos play anywhere, smaller, or fit a size, with HandBrake's engine |
| [`studio`](studio) | Mint Studio: records the screen with zooms, your face and your voice, and edits videos, pictures and sound |
| [`drops`](drops) | Mint Drops: what was copied in the last two minutes, one click away |
| [`shots`](shots) | Mint Shots: screenshots, long pages, text from the screen and recordings, with things to draw on them |
| [`touch`](touch) | Mint Touch: slides along the trackpad's edges, taps in its corners and on the frame of the screen |
| [`sketch`](sketch) | Mint Sketch: draw and write on a picture or a video before you send it, with an Edit button on what you paste |
| [`sound`](sound) | Mint Sound: a volume of its own for every app and website, and a boost for the whole Mac |
| [`keyboard`](keyboard) | Mint Keyboard: your typing sounds like a mechanical keyboard, or one you build yourself |
| [`ports`](ports) | Mint Ports: every server, container and virtual machine that runs, and a Stop button |
| [`face`](face) | Mint Face ID: unlocks the Mac when it sees you |
| [`kit`](kit) | Not an app: the code every app shares |

## Make one in five minutes

You need a Mac with Apple silicon, Xcode (or its Command Line Tools), Hey Mint installed, and this repository set up
(`make setup`).

**1. A folder with a short name**, small letters and digits: `mint-apps/hello`.

**2. `app.json`** says what it is. Mint draws the app's tile and its whole Settings page from this file:

```json
{
  "id": "hello",
  "name": "Mint Hello",
  "version": "1.0.0",
  "api": 1,
  "mint": "1.7.0",
  "about": "Says hello",
  "text": "Press the shortcut and a little hello shows in the middle of the screen.",
  "privacy": "It sees nothing and sends nothing.",
  "words": "hello hi greeting",
  "kind": "mac",
  "features": ["A hello whenever you need one"],
  "symbol": "hand.wave",
  "tint": "#E8833A",
  "author": "Alex",
  "needs": [],
  "run": "MintHello",
  "mac_app": "hello",
  "commands": [{"key": "hello", "title": "Say hello"}],
  "widget": [
    {"command": "hello", "title": "Hello", "symbol": "hand.wave.fill"},
    {"switch": "loud", "title": "Loud", "symbol": "speaker.wave.3.fill"}
  ],
  "settings": [
    {"title": "Hello", "rows": [
      {"key": "keys", "type": "shortcut", "title": "Say hello", "command": "hello", "default": "ctrl+option+h"},
      {"key": "loud", "type": "switch", "title": "In big letters", "default": false}
    ]}
  ]
}
```

**3. `Sources/main.swift`** is the app:

```swift
// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Alex and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
import AppKit

@MainActor
final class Hello: MintApp {
    private let panel = GlassPanel()
    private var settings = Settings()

    func start(_ mint: Mint) { settings = mint.settings }
    func changed(_ settings: Settings) { self.settings = settings }

    func run(_ command: String, keys: String) {
        let words = label("Hello!", size: settings.on("loud") ? 60 : 24, weight: .bold, color: Look.mint)
        words.sizeToFit()
        words.setFrameOrigin(NSPoint(x: 30, y: 20))
        panel.glass.subviews.forEach { $0.removeFromSuperview() }
        panel.glass.addSubview(words)
        let screen = NSScreen.main?.frame ?? .zero
        let size = NSSize(width: words.frame.width + 60, height: words.frame.height + 40)
        panel.show(NSRect(x: screen.midX - size.width / 2, y: screen.midY, width: size.width, height: size.height))
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { self.panel.hide() }
    }
}

Mint.run { Hello() }
```

**4. Try it** in your own Mint. This builds it, puts it in the installed app and switches it on:

```sh
make try-app APP=hello
```

Change the code, run it again. Settings ▸ Mint apps has its page, with Remove at the bottom. When a newer version than the one you
try is published, it takes its place: raise `version` while you work on it, or switch off "Update automatically" on its page.

**Checks of its own**, if it has something that can go wrong quietly: Swift files in `Tests/` (with a `main.swift` that ends
with 0 or 1), run by `python scripts/mint_apps.py test hello` and by Mint's tests. What needs real signatures or a keychain is a script
to run by hand (`face/Tests/handover.py`).

**Networks**, if it needs some: Core ML packages in `Models/`, with a `README.md` that says where they are from and how they
were made, and a `LICENSES.txt` (free ones only). They are compiled into the app: `Bundle.main.resourceURL` has `<name>.mlmodelc`.
Mint Face ID brings `.net` files instead, which it works out itself (`face/Sources/Net.swift`); those are copied as they are.

**Logos**, if it shows some: `.svg` files in `Pictures/`. `Bundle.main.resourceURL` has them.

**5. Open a pull request.** `python scripts/mint_apps.py check` tells you first if something is missing.

## Let people use it as a Mac app

One line in `app.json` lets everyone put your app in Applications with its own icon, like any other app:

```json
"mac_app": "hello"
```

It names the command that opening the icon gives: for an app with a window, the one that shows it. `"settings"` opens your app's page in
Mint instead, for an app with nothing to show. `false` means that it has no icon. You have to say one of the three; `check` asks for it.

You only allow it. Each person decides: your app's page gets a switch, **Show as a Mac app**, which is off until they turn it on. Then Mint
puts "Mint Hello" in Applications. It opens with ⌘Space, and can be dragged to the Dock or the desktop. There is nothing to build:

- The icon is your tile's picture from `mint/ui/settings_apps.py` (`ADDED_SCENES`). Without one it is the first letter of your app's name on
  your `tint`. (Apple doesn't allow SF Symbols in app icons.)
- It is no second copy of your app. It asks Mint to give your command and ends, so it takes no memory. Mint isn't running: it starts first.
- While your app is switched off, or when it keeps stopping, the icon opens its page. When your app is removed, the icon goes too.
- Your command comes with empty `keys`, as by voice, and the app that was in front stays in front, as with a shortcut.
- Changing this line needs no new version: Mint reads it from the list as well. (A command that is itself new comes
  with your app's next version.) After `false`, people can still take an icon away that they already have.

The apps that come with Mint say the same in `mint/core/own_apps.py` (`mac_app`).

## Let people drag files to your app

When somebody drags files to the notch, Mint shows a tile for every app that takes them: *Studio* and *Sketch* for a video, *Compress* for
anything. They let go on it, and your app gets the files. Two steps:

```json
"files": [{"key": "open", "title": "Hello", "types": ["picture", "video", ".mkv"]}]
```

```swift
func open(_ files: [URL], as key: String) { … }
```

- `types`: `video` (mp4, mov, m4v), `picture` (png, jpg, heic, tiff, gif, webp, bmp, avif), `sound` (mp3, m4a, wav, aiff, aac, caf, flac),
  `archive` (zip, 7z, rar, tar and others), `folder`, `any` (everything, folders too), or an ending in small letters, such as `.mkv`
  (`.zip.001` stands for all the parts of a split zip). Name only what your app really opens: the tile is a promise.
- The tile shows only if **all** the files fit, and no more than `most` of them (100 if you don't say, 500 at most).
- `title` is its name, one word if it can be (14 characters at most). It has your app's `symbol` and `tint`; `"symbol"` in the entry is
  another picture for this tile.
- An app shows one tile at a time. With several entries, the first that fits counts: Mint Compress says `unpack` for archives, then `pack` for
  `any`. `key` tells you which it was.
- Your app is running then, but nothing of it may be on the screen: show your window, and bring it to the front.
- Leave the files as they are. What you make is a new file.

People can switch it off on your app's page and in Settings ▸ Customize notch. It works from Mint 1.20.0; an older Mint leaves the line out, so
you needn't raise `mint` for it.

## What `app.json` can say

| Key | |
|---|---|
| `id` | The folder's name: 2 to 24 small letters and digits |
| `name`, `about` | Its name (24 characters at most) and one line for its tile (about 38 fit; a test looks whether yours does) |
| `text`, `features`, `privacy` | For its page: a few sentences, a list of what it does (each fits one line: about 60 characters), and what happens to what it sees |
| `words` | Words people may look for it by, in Settings' search and by voice |
| `kind` | Its category in the store: `"windows"` (Windows & desktop), `"files"` (Files & clipboard), `"voice"` (Voice & calls), `"pictures"` (Pictures & video), `"sound"` (Sound & music), `"write"` (Writing & text), `"focus"` (Focus & time), `"mac"` (Mac controls), `"dev"` (For developers) or `"fun"` (Just for fun). Changing it needs no new version. A category shows once an app is in it |
| `version` | `1.0.0`. **A change reaches people only when this goes up.** Then it goes in by itself while they are away |
| `api` | `1` |
| `mint`, `macos` | The oldest Mint and macOS it works with |
| `symbol`, `tint` | An [SF Symbol](https://developer.apple.com/sf-symbols/) and a colour |
| `author`, `credits` | You; and whose work you built on |
| `needs` | `"accessibility"` (move, close, read windows), `"screen"` (pictures of the screen), `"calendar"` (events; Mint asks for it only once your app says it `needs` it), `"camera"` (see below), or nothing. Ask for as little as you can |
| `uses` | `["microphone"]`, if a program of yours records it. Mint has the permission already, so nobody is asked; macOS still wants it declared |
| `asks` | `{"camera": "…"}`: what macOS says when it asks for the camera, in a sentence of up to 120 letters. Without it: that nothing is kept or sent |
| `run` | The program's name |
| `commands` | What it can be asked to do: by a shortcut, or by voice ("Mint, *say hello* with Mint Hello"). One with `takes` ("the app and a number, such as: set Spotify 30") gets those words in `asked`, and what you return is said back; from Mint 1.13.0 |
| `mac_app` | The command its icon in Applications gives, `"settings"` for its page, or `false`: see [above](#let-people-use-it-as-a-mac-app). A command with `takes` can't be one |
| `files` | The files it takes when they are dragged to the notch: see [above](#let-people-drag-files-to-your-app); from Mint 1.20.0 |
| `voice` | `true`: your app is told how loud Mint speaks (`mint.voice`, `changed(voice:)`) and may change it (`mint.speak`). For an app about sound; from Mint 1.13.0 |
| `widget` | Your app's [widget in the notch](../mint/widgets/README.md): up to 8 buttons, each a `command` or a `switch` of yours with a `title` of one or two short words (14 characters at most) and a `symbol`. The most useful first: the usual size shows four, the smallest one. Mint draws it in your `tint`. Without it Mint shortens the names of your commands |
| `settings` | Sections with rows: `switch` (true or false), `choice` (`options`: `[value, words]` pairs), `shortcut` (gives a `command`), `button` (a `label`, gives a `command`), `apps` (a list of apps the user picks: bundle identifiers; from Mint 1.8.0, so say `"mint": "1.8.0"`) |

**The camera** is never Mint's: macOS has to ask for it in your app's name. A program Mint starts counts as part of Mint, so the one that uses
the camera has to be started once more by your app, as responsible for itself: `Gaze` in [`face/Sources/Eye.swift`](face/Sources/Eye.swift) does it.
Tell Mint with `status(…, needs: ["camera"])` when it was refused, and its page shows the way to System Settings.

Mint keeps the settings, records the shortcuts and holds them. Your app is told: `mint.settings` at the start, `changed` after
that, `run` for a command.

**New and featured.** An app is under *New* for 45 days from the day it is published; you have nothing to do for that. The large pictures on top
of the store are the ids in `featured` in [`store.json`](store.json), 12 at most: Mint shows three a day and starts with those a person
doesn't have yet. We choose them, so please leave that file alone in a pull request for an app.

## What the kit gives you

- `Mint.run { … }`, `MintApp`: start, settings, commands, files from the notch, the end. `mint.status("Watching", needs: ["screen"])` puts words on
  the app's page; `mint.data` is a folder of your own; `mint.openSettings()` opens the page; `mint.log("…")` writes to Mint's log
  (never what the user has on the screen).
- `settings.on("key")`, `.choice("key")`, `.apps("key")`: what the user chose.
- `Access.swift`: for apps that need `"accessibility"`, short ways to read and press what is on the screen, and which desktop a
  window is on.
- `Look`, `GlassPanel`, `label`: Mint's look for a floating panel that doesn't take the place of the app in front.

An app runs as part of Mint: it has the permissions Mint was given, and none of its own. It ends when Mint ends, and when a new
version of it goes in: that waits until nobody has touched the Mac for three minutes and until every program your app started has
ended. So do long work in a program of its own, and keep what must last in `mint.data`. A version that `needs` more than the last
one waits for the person to press Update.

## What we look at before merging

An app can see and do what its permissions allow, on many people's Macs. So:

- **It does what its page says,** and the page says all it does. Every option works.
- **No network** unless the app is about it and the page says where it connects. No analytics, no ads, no accounts.
- **Only sources.** No built files, no packages fetched while building, nothing downloaded and run later. One exception: a well-known
  program of others that the app is about and can't bring, fetched from its makers when the person clicks a button that says so. The
  code names one file by its SHA-256 and checks its makers' signature before it runs (`Engine` in
  [`video/Sources/Engine.swift`](video/Sources/Engine.swift)). Ask first: it is rarely worth it.
- **Light.** No timer while nothing is happening; ask macOS to tell you instead. Mint has to feel weightless on an 8 GB Mac: a few
  megabytes of memory at rest, no processor time.
- **Plain words** in everything people read, and it works with Reduce Motion and VoiceOver.
- **GPL-3.0-or-later**, with the licence line in every file. Code from elsewhere only if its licence allows it, with credit in
  `credits`, in the source file and in [THIRD_PARTY.md](../THIRD_PARTY.md).
- A name of its own. "Mint Something" is fine for an app that lives here; see [TRADEMARKS.md](../TRADEMARKS.md) for anywhere else.

## Without the kit

The kit is Swift, but what goes over the wire is simple: one JSON object a line, on standard input and output.

| Mint says | |
|---|---|
| `{"type": "hello", "api": 1, "name": "Mint", "settings": {…}, "data": "/path"}` | First, once |
| `{"type": "settings", "settings": {…}}` | An option changed |
| `{"type": "do", "command": "hello", "keys": "ctrl+option+h"}` | A command; `keys` is empty when it came by voice |
| `{"type": "files", "do": "open", "files": ["/path", …]}` | Files let go on the app's tile in the notch; `do` is the `key` of the entry they fit |
| `{"type": "voice", "voice": {"level": 0.8, "silent": false}}` | Only with `"voice": true`, and `hello` has it too: how loud Mint speaks now, `null` while its voice is switched off |
| `{"type": "quit"}` | End now. So does the input closing |

| The app says | |
|---|---|
| `{"type": "ready"}` | It has started |
| `{"type": "status", "text": "…", "needs": ["screen"]}` | Words for its page; the permissions it misses |
| `{"type": "voice", "voice": {"level": 0.5, "silent": false}}` | Mint should speak like this (0 to 1.5) |
| `{"type": "settings"}` | Open its page |
| `{"type": "log", "text": "…"}` | A line for the log |
