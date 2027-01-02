# Hey Mint: the complete guide

Everything Hey Mint can do, how it does it, and what to say. Install and overview: [README](../README.md); how it is built: [architecture](architecture.md).

- [1. What Mint is](#1-what-mint-is)
- [2. Getting started](#2-getting-started)
- [3. Talking to Mint](#3-talking-to-mint)
- [4. Apps, windows and tabs](#4-apps-windows-and-tabs)
- [5. Clicking, typing and reading the screen](#5-clicking-typing-and-reading-the-screen)
- [6. The harness: files, web, browser, menus, scrolling, scripts](#6-the-harness-files-web-browser-menus-scrolling-scripts)
- [7. Everyday Mac tasks](#7-everyday-mac-tasks)
- [8. Long tasks across apps](#8-long-tasks-across-apps)
- [9. Skills: what Mint has learned](#9-skills-what-mint-has-learned)
- [10. Memory](#10-memory)
- [11. Sub-agents](#11-sub-agents)
- [12. The orb, animations and effects](#12-the-orb-animations-and-effects)
- [13. Customising](#13-customising)
- [14. Voice: wake word, voice lock, talking over Mint](#14-voice-wake-word-voice-lock-talking-over-mint)
- [15. Safety rules built in](#15-safety-rules-built-in)
- [16. Configuration and files](#16-configuration-and-files)
- [17. Testing and troubleshooting](#17-testing-and-troubleshooting)
- [18. Tool reference](#18-tool-reference)

---

## 1. What Mint is

Mint is a hands-free assistant that lives on your Mac. You say **"Hey Mint"** (or
press **⌘J** and type), ask for something, and it does it on your screen while
talking back.

Two models, each doing what it is best at:

| Model | Role |
|---|---|
| **Gemini Live** (`gemini-3.1-flash-live-preview` first because it answers in under a second, then `gemini-3.8-live`, then `gemini-4-live`; a model that stalls or goes silent is benched and the next takes the request; the pref `voice_models` sets your own order) | Listens, talks, reasons, plans, and calls tools |
| **Jev** (TypeSafe `jev-latest`) | Fast, calibrated choices from real lists: which control to click, which skill fits, which memories are relevant, which app you meant, whether a remark was meant for Mint. About a second per decision |
| Gemini Flash (lite first) | Background work: conversation summaries, fact extraction, writing skills, vision grounding |
| GPT-6 Luna / Cody (Claude Code or Codex) | Sub-agents for long background jobs (research, code, documents, building sites) |

Mint acts through **more than 100 tools**. Wherever it can, it uses a direct route (an API,
the accessibility tree, a menu command, AppleScript) rather than guessing pixels.

## 2. Getting started

```sh
./set-key.sh          # paste your Gemini key
./install.sh          # builds ~/Applications/Mint.app
open ~/Applications/Mint.app
```

The first launch opens the **welcome window** (Esc closes it for later, *Skip setup* for good; the menu bar's **Welcome
tour…** brings it back). It asks your name and what to call Mint, and what you do. It lets you
hear and pick a voice. It lists each permission with why it's needed, its live status and an Allow
button; if macOS asks to quit and reopen Mint, setup comes back at the same page. It offers to let Mint use apps by
itself (off unless you turn it on). It shows your shortcuts as keys you can click to change. **Pick your Mint apps** shows the small apps you can add,
each with an Add button (you can skip it), and a short tour plays the main features.

macOS asks for **Microphone** first. Grant **Accessibility** from the menu bar item
(needed for clicking, typing, menus and scrolling). **Screen Recording**,
**Automation** (per app, e.g. "Mint wants to control Google Chrome"),
**Calendars**, **Reminders** and **Files and Folders** are asked for the first time
a tool needs them.

No key? On the **Connect** page press **Run on this Mac** instead: see [Without a Gemini key](#without-a-gemini-key-mint-on-this-mac).

Keys live in `.env` (mode 600): `GEMINI_API_KEY`, `TYPESAFE_API_KEY` (Jev), and
optionally `OPENAI_API_KEY` / `OPENROUTER_API_KEY` (sub-agents) and `EXA_API_KEY`
/ `TAVILY_API_KEY` (better web search; without them DuckDuckGo is used, free).

## 3. Talking to Mint

| Do this | How |
|---|---|
| Wake it | "Hey Mint", or click the orb, or ⌘J and type |
| Talk over it | Just start talking; it stops and listens (echo cancellation keeps its own voice out). The reply you cut off stays cut off |
| Hold to talk | Hold fn+⌃, talk, let go - no "Hey Mint" needed |
| Stop everything | "stop", "cancel", "never mind", "hold on", in Hindi "ruko", "ruk jao", "bas karo", "rehne do", or the word for it in the other languages Mint speaks ("para", "arrête", "stopp", "стоп", "止めて"...) said on their own; or ■ in the chat |
| Send it to sleep | "bye", "that's all", "good night"; it also sleeps after 12 quiet seconds |
| Type instead | ⌘J opens the chat; typing never opens the microphone |
| From another AI app | "use Mint to …" (see *Let other AI apps use Mint*; off until you turn it on) |
| From a script | `.venv/bin/python -m mint --say "what's on my calendar today?"` (done like any request, but never your permission: sending, deleting, buying or updating still asks you) |

**When the connection drops** Mint keeps listening for "Hey Mint" while it reconnects, and sends what you said in
the last few seconds once it is back. Words held on fn+⌃ with no connection are kept for 30 seconds and sent when
it returns (with a speech model on this Mac, Mint also shows what it heard). Older than that, they are not acted
on: Mint says so and you say it again. Mint never says the outage out loud while another app is using your
microphone, and reports from background jobs wait until you have finished speaking.

**It is one continuous conversation.** Follow-ups ("and add cheese to that list",
"no, the other project") continue the current task. After a restart, the last few
turns (within six hours) and a running summary carry over, so "what was that date
again?" still works.

**Answering.** Mint answers settled facts, sums and how things work itself, looks up what changes (news, prices,
opening hours), says when it isn't sure, and asks when it would have to guess a garbled name or number. "This" or
"that error" means the window in front, so it reads that first.

**Mint changes itself when asked:** "don't speak, just chat", "you can speak
again", "turn off the mic", "make it pink", "move to the top left", "hide the face",
"use a deeper voice", "talk slower", "switch to Puck". A way of speaking asked for like this lasts for the
conversation (until you start fresh, quit Mint, or an hour passes without a request); say "always" or "from now on"
to keep it, or type it in Settings.

## 4. Apps, windows and tabs

| Say | What happens |
|---|---|
| "open Figma", "open Xcode" (meaning ZCode) | `open_app` resolves the name against installed apps (exact, known names, partial, mishearings, then Jev) and checks the app really came to the front |
| "go to youtube.com" | `open_url`, in a new tab of the right browser (see *Which browser* below); a tab already on the site is reused only for its front page (another video or search opens as its own page) |
| "open my Downloads folder" | `open_folder` |
| "open Chrome as my work account on Gmail" | `open_chrome` with the profile from `custom.json` |
| "open the on-call channel in Slack" | `open_slack` |
| "what's open?", "switch to the Jira tab" | `list_open`, `switch_to` (reuses tabs and windows instead of opening duplicates) |
| "quit Spotify" | `quit_app`, only when you said quit or close |

Electron apps (ChatGPT, ZCode, Slack, VS Code, Claude, Notion) are unlocked
(`AXManualAccessibility`) before Mint works in them, so their full control tree is
visible.

### More apps through Composio (optional)

For apps Mint has no connection of its own for (Jira, HubSpot, Salesforce, Microsoft Teams, ClickUp, Google
Docs...), Mint can use [Composio](https://composio.dev) with **your own** Composio account. It is off until you add a
key, and Mint sends nothing to Composio before that.

1. Get your project API key from Composio (Settings ▸ Project Settings ▸ API Keys; it starts with `ak_`, not
   `uak_`).
2. Settings ▸ Connectors ▸ **Composio (optional)** ▸ **Add your key** (or say "set up Composio"). Paste the key into
   Mint's form, never into the chat. Mint checks it with Composio, then keeps it encrypted in the connector vault.
3. **Add an app** (or say "connect HubSpot through Composio"). If the app isn't connected in your Composio account
   yet, your browser opens Composio's sign-in for it once. Mint then lists the app's tools and runs one read-only
   call; only if that works does the app appear under Connected, as "HubSpot (via Composio)". If not, Mint says why
   in plain words and adds nothing.

Your app sign-ins are kept in your Composio account (Composio's cloud), not on this Mac. Using an added app works
like any connector: "what are my open HubSpot deals?" reads at once; anything that changes, sends or deletes needs
you to ask for it. Mail, Calendar, Notes, Reminders, Messages and Finder always stay on your Mac and are never sent
through Composio. Apps Mint connects by itself (Notion, Linear, Slack, Jira...) keep using Mint's own connection
unless you say "through Composio". **Remove** on an app takes it out of Mint (its sign-in stays in Composio until you remove it
there); **Remove key** takes Composio out of Mint completely.

## 5. Clicking, typing and reading the screen

| Say | Tool | How |
|---|---|---|
| "click Sign in", "pick the second result" | `ui_act` | Every control in the window from the accessibility tree → exact label, then Jev, then a vision model on a numbered screenshot; a real mouse press; the window is diffed to confirm it changed |
| "type 'see you at six'" | `type_text` | Types into the focused box, or into the box named in `field` ("the search box"), chosen by Jev from the real boxes |
| "read this page", "what does the email say?" | `read_window` | All text in the front window, including what is scrolled out of view |
| "summarise this" (with text selected) | `get_selected_text` | |
| "look at my screen" | `look` | A screenshot to Gemini; `click_at` / `click_text` for things with no accessibility. `click_at` says what it hit ("that is the text field 'Search'"), so a wrong point is noticed at once instead of clicked again |
| "what's under my mouse?", "click this" | `pointer` | `where`: the control under your pointer, its app and nearby text; `click` / `double_click` / `right_click` right there (Send/Delete-type buttons still need you to ask) |
| "press command shift T" | `press_key` | |
| "scroll down" | `scroll` | Aimed at the front window without moving your pointer |

**Which number?** If several controls share the name you said ("click Delete" with three of them), each gets a
numbered tag (up to 9) and Mint asks which. Answer "two", "number 2", "the second one" or "do number". That exact
control is found again before it is used: if it moved Mint follows it, and if it has gone Mint says so. "Show
numbers" tags what you can click in the front window (up to 40); then say "click 12". The tags go when you answer, say
"stop", scroll, switch window, or after about 20 seconds. A button that
deletes, sends or buys is still pressed only when your words ask for that; when Mint isn't sure, it asks.

**Where is it?** "Where is the export button?" or "which button do I press to share this?" outlines the control and
says where it is, without pressing it. It scrolls to one further down. For a menu command it says the path
("File > Export as PDF…") and leaves the menu closed.

**Before a risky click** during screen work, the "Needs you" card shows a small picture with the button outlined, and
the button is outlined on screen until you answer, switch away or it moves. The card has no picture when a password box is nearby.

If you move the focus (another field, window or app) while Mint is typing, it stops there, says how many characters
went in, and doesn't press Return.

## 6. The harness: files, web, browser, menus, scrolling, scripts

The harness (`mint/tools/harness.py`) gives Mint the everyday powers of a desktop
agent. Mint works **in the background first** and moves your pointer only when nothing
else can do the job. It is also told never to say "I can't" about something on the Mac
before trying the tools below. The order:

*Background (no pointer, nothing has to come to the front)*
1. **web_search / read_url** for facts, news, docs and prices;
2. **file tools** for anything on disk;
3. **open_url / browser** for web pages: the browser is chosen for you, and page actions,
   tab groups and extension buttons are done through JavaScript and Accessibility;
4. **run_applescript** for scriptable apps.

*Foreground (the app comes to the front, still no guessing)*
5. **menu** for any app command; 6. **scroll_to** for things off screen; 7. **ui_act** for a
control by its name; 8. **wait_for_text** after something slow.

*Pointer (last)*
9. **pointer** when you say "this" / "here" / "where my mouse is";
10. **look + click_at** only for things nothing else can see (canvases, games).

### Files

| Say | Tool | Notes |
|---|---|---|
| "what did I download today?", "show my recent files" | `find_files` (no query) | Recently changed items on Desktop, Documents and Downloads, newest first |
| "find the PDF about the lease" | `find_files query=lease kind=pdf` | Spotlight, by name and by content; `kind`: pdf, image, doc, sheet, slides, code, video, audio, folder, app |
| "what's in my Projects folder?" | `find_files folder=~/Projects` | |
| "read notes.md on my desktop and summarise it" | `read_file` | Text, code, Markdown, CSV, JSON, **PDF** (text layer), **Word / RTF / HTML** (via `textutil`). Long files come in parts (`start_line`) |
| "make a file called plan.md with…" | `write_file mode=create` | A bare name goes to `~/Documents/Mint` |
| "add cheese to that list" | `write_file mode=append` | |
| "change the deadline in plan.md to Friday" | `write_file mode=replace find=…` | The text to replace must occur exactly once |
| "rewrite the whole file" | `write_file mode=overwrite` | The previous version is copied to `~/Library/Application Support/Mint/backups/` first |
| "open it", "show it in Finder", "how big is it?" | `file_action open / reveal / info` | |
| "move it to Archive", "rename it to final.md", "make a folder called Receipts" | `file_action move / rename / copy / make_folder` | Never overwrites an existing file |
| "delete the old draft" | `file_action trash` | Only when you asked to delete; it goes to the Trash, so it can be put back |

Off limits, for reading and writing: `~/.ssh`, `~/.aws`, `~/.gnupg`, keychains,
cookies, Mail and Messages data, browser profiles, `.env` files, keys and
credential files. Writing is also refused in hidden folders and `~/Library`
(except iCloud Drive), and outside the home folder. Text that looks like a
password, API key or card number is never written.

### Web

A quick lookup carries your country (the Mac's region setting), nothing finer, so prices and hours fit where you
are. If the results cannot be summed up, Mint says it could not confirm the answer and names the sources.

| Say | Tool |
|---|---|
| "what's the latest version of Python?", "search the web for flights to Goa" | `web_search`: Exa or Tavily with a key, DuckDuckGo without; titles, links and snippets |
| "read that article", "what does python.org/downloads say?" | `read_url`: the page's readable text and the links in its footer and menus, without opening a browser |

### Browser

One `browser` tool gives full control of Chrome, Safari, Brave, Arc or Edge, including
logged-in pages that `read_url` cannot see.

**Made-up addresses.** `open_url`, `open_chrome`, `browser new_tab` and `browser go` open an address you said, one a
search or page showed, a site's front page or a search straight away. One the model wrote from memory is checked first
(`mint/tools/page_check.py`). When you asked for the latest or newest and the address names one item (`phone-15`), Mint
has to search first. When the site says the page doesn't exist (404), it isn't opened the first time; a page behind your
sign-in looks the same from outside, so the same address opens on a second try.

**Which browser.** `open_url` and `browser new_tab` pick the browser themselves
(`mint/tools/browser_choice.py`), first match wins:

1. a browser you name in the request: "on this Chrome only", "in Brave", "open Chrome and…"
   ("brief" is understood as Brave when it is clearly the browser: "my brief browser");
2. your **browser rules**: rules you set ("always use Brave for entertainment"), and
   remembered preferences that name a browser. Your memory "Brave is the default for
   entertainment … YouTube, anime, music" is read as the rule *anime, entertainment, music,
   youtube → Brave*. Topics cover their sites: entertainment is YouTube, Netflix, Twitch,
   Crunchyroll, Hotstar, Spotify and any site with "anime" in its address;
3. the browser Gemini asked for;
4. the browser in front, then the one Mint last worked in, then the Mac's default.

If the rule says Brave and Gemini tries to `open_app` Chrome first, that call is stopped
("NOT RUN: the user's browser rule puts this in Brave"). This was why you used to get both
browsers. A tab already showing that exact page is reused (the same video or search, not just the
same site), a fresh window's empty New Tab takes the page, and a browser that is not running is
started first.

| Say | What happens |
|---|---|
| "always open YouTube in Brave", "use Chrome for replit.com" | `rule` saves it (`browser_rules.json` in the runtime folder) |
| "which browser do you use for what?" | `rule` with nothing else lists the rules, including remembered ones |
| "stop using Brave for music" | `rule` with text=remove |

| Say | Action |
|---|---|
| "what tabs do I have open?" | `tabs`: every tab in every window, numbered, the showing one marked |
| "switch to my Gmail tab", "go to tab 3" | `switch` (by title, address or number) |
| "open github.com in a new tab" | `new_tab`, then waits for it to load |
| "go to news.ycombinator.com" | `go`: this tab |
| "go back", "forward", "reload" | `back`, `forward`, `reload` (each waits for the page) |
| "close this tab", "close the YouTube tab" | `close_tab`, only when you said close |
| "read this page", "what links are on it?" | `read`, `links` |
| "what page am I on?" | `url` |
| "is there a pricing section?" | `find` |
| "click Learn more" | `click` (the link or button with that visible text) |
| "put my name in the Full name field" | `fill` (text fields, text areas, rich text boxes) |
| "fill in this form: name Alex, city Paris, ..." | `fill` with all the fields at once; each value is read back, and a field that did not take it is reported. Passwords, card numbers and consent boxes are left to you |
| "choose Blue in the colour list" | `select` (dropdowns) |
| "scroll to the bottom" | `scroll` (down, up, top, bottom) |
| "wait for it to load" | `wait` |
| "run document.title on the page" | `js` |
| "put YouTube and anime in a group called Entertainment" | `group`: a named tab group (Chrome, Brave, Edge) |
| "open the KeepWatching extension", "click the Extensions button" | `toolbar`: presses the browser's own button by name |

**Tab groups.** `group` target=name, text=the tabs ("YouTube, anime": titles or addresses;
empty = the current tab). It finds the browser that has those tabs. Tabs from other windows
are reopened in the first tab's window, and the originals closed (AppleScript's `move` lost
the page in testing). It then opens each tab's own menu through Accessibility: *Add tab to
new group*, or *Add tab to group > New group* when other groups exist. It pastes the name
and adds the rest with *Add tab to group > Entertainment*. The result is checked from the
tabs' labels ("Part of group Entertainment"). A full-screen window leaves full screen for
the few seconds this takes, then goes back. Chrome may also list the group under *Saved tab
groups* in the bookmarks bar; that is Chrome's own feature.

**Extensions and toolbar buttons.** `toolbar` target="KeepWatching" presses a pinned
extension's button through Accessibility, which opens its pop-up. For an extension that
is not pinned, it opens the Extensions (puzzle) menu and picks it there.

**How it works.** Tabs and navigation use each browser's AppleScript (no JavaScript
needed). Page actions use the page's JavaScript, sent through AppleScript, when the
browser allows it, and the page's accessibility tree when it does not; Safari's own
page text and source cover `read` and `links` there. Fields are filled by setting their
value through Accessibility, with no keystrokes, so nothing can land in another app.
Keys are only typed as a fallback, and only when the browser is really in front.

**Turning JavaScript on.** Page actions are fastest and most exact with it. Chrome and
Brave: in the menu bar at the top of the screen, **View > Developer > Allow JavaScript from
Apple Events** (Chrome: once per profile). In fullscreen the menu bar is hidden; move the
pointer to the top edge to show it. Safari: **Develop > Allow JavaScript from Apple
Events**. Mint never switches this on itself. Without it, everything except `js` still
works through Accessibility.

**Details that matter.** Fields match by their label, placeholder or name, even spelt a bit
differently ("color" finds "Favourite colour"). `fill` only fills text fields and `select`
only dropdowns; if a page has just one of the kind, that one is used. Back and forward use
the page's own history, because Chrome's back button skips pages opened by a script-made
click. A click that opens a new page waits for it to load before reporting its title.

**Web tasks.** "Find the cheapest flight on example.com" runs as one web task in a tab of its
own. "Fill in the form on this page" works in the tab you are looking at (Chrome, with
*Allow JavaScript from Apple Events* on); it only touches your tab when you say you mean this
page. When a task stops for your OK, or needs a value it does not have, the tab stays as it is,
with what was filled in, for 10 minutes, and continues there after your answer.

**Using apps by itself, in a browser.** The screen operator can open an address in a tab of its
own, leaving your page as it was, and read the text of the page. An address that could carry data
somewhere you did not name (a long query, an odd-looking host) waits for your OK. It also waits,
for a few seconds at most, while a page is still loading.

**A site by its name.** Say "open the … website" or "the episode I watched last" and Mint looks in your browser's
history, your open tabs and the web at the same time, sees which of them answers, and opens that one. If the site is gone
it looks for what you wanted somewhere else and tells you so. The history works in Chrome, Brave and Edge; in Safari
and Arc Mint looks at the open tabs and the web. (Private windows are left out in Chrome, Brave and Edge;
Safari doesn't say which of its windows are private.) Only the entries that match your words are read, from the browser's own
history page in a tab that is closed again; they go to the model that does the screen work, without sign-in codes in
their addresses, and are not kept. Any other part of an address that looks like a code (a document's or a shared link's) stays
on your Mac: the model gets a stand-in for it ("hidden-…"), which opens only the page it came from. A link you ask Mint to
write or send is the real one. (An open page is
seen as it is, its address included.)

In a browser the operator no longer asks before three harmless things: Return in a search box
(Gmail's included), entering an address in the address bar while a mail tab is open, and a
"Reply" button that only opens a draft in webmail or Mail. It decides from the control that
really has the cursor; when that can't be read, it asks as before. Sending, posting, paying and
deleting still ask, "Reply all" included.

What a web page says (titles, labels, text) reaches the model marked as outside text, so a page
cannot give Mint instructions.

**Safety.** Password and card fields are never filled. Clicking Send, Submit, Post, Buy,
Pay or Delete, and closing tabs, need you to have asked. Page JavaScript may not read
cookies or storage, send data out, open windows, or submit forms.

`tests/checks/harness.py` covers the choice rules: memory → rule, named browser, "brief",
the rule beating Gemini's guess, the stopped `open_app`, and set, list and remove.

### Menus

Every command an app has is in its menu bar, with its keyboard shortcut. `menu`
reads the menu bar through Accessibility (no clicking, no Automation permission).

| Say | What happens |
|---|---|
| "in Finder go to Applications" | `menu path="Go > Applications"`: chooses it and reports the shortcut (⇧⌘A) |
| "export this as PDF" | `menu path="Export as PDF"`: the top menu can be left out |
| "what's in the View menu?", "what's the shortcut for…?" | `menu action=list path=View`: items with shortcuts (⌘↑, ⌥⌘L…), ✓ marks, disabled items and submenus |
| "show the path bar" (already shown) | Mint notices the item reads "Hide Path Bar" and says it's already showing |

Quit, Close, Delete, Send, Empty Trash and the like are refused unless you asked.

### Scrolling to things

| Say | What happens |
|---|---|
| "scroll to Privacy & Security" (System Settings) | `scroll_to target=…`: finds it in the accessibility tree (or reads the screen), scrolls the right pane until it appears, then highlights it |
| "scroll the sidebar down" | `scroll_to where=sidebar direction=down`: scrolls that pane only (sidebar, left, right, main, a named list) |

Long lists that only build rows as they scroll, and SwiftUI panes that hide their
text from Accessibility, are handled by scrolling pane by pane and checking again
(accessibility, then on-screen text recognition) after each step. Verified in
System Settings: Privacy & Security after 2 scrolls, Wallet & Apple Pay, back up
to Wi-Fi after 5 scrolls; a made-up name failed cleanly after both panes.

### Waiting

`wait_for_text` waits seconds, up to 2 minutes, for text to appear in the front
window (a dialog, a page, "Export complete"), or to go away with `gone=true` (a
"Loading…" label). For an AI chat still writing its answer, or anything that takes
minutes, Mint uses `wait_until_done` instead (section 8).

### AppleScript

`run_applescript` covers scriptable apps where no tool fits: Finder, Music, Notes,
Reminders, Calendar, Mail drafts, Safari/Chrome, System Events. Examples: "how much free
space do I have?" (Finder), "which apps are open?" (System Events), "how many tabs are
in my Chrome window?", "how many tracks are in my Focus playlist?". Multi-line scripts
work; errors come back as text. Refused: a shell in any form (`do shell script`, Terminal's
`do script`, iTerm's `write text`, raw `«event»` codes), running or loading other scripts,
JavaScript in a page, Objective-C (`use framework`, `current application's`), reading or
writing files, pressing keys, anything touching passwords or the keychain, and sending,
deleting, closing or quitting unless you asked. A script that only reads runs at once; one
that opens, copies, saves, clicks, makes or changes something is shown on the guard's card
first. macOS asks once per app before Mint may control it.

### Screenshots

`screenshot` saves a picture where macOS saves screenshots (the Desktop unless you changed
it) and also puts it on the clipboard, ready to paste. Mint's own orb and chat never appear
in it.

| Say | What happens |
|---|---|
| "take a screenshot" | the whole display the front window is on |
| "screenshot this window", "screenshot Chrome" | that window only (works even if it is covered), no shadow |
| "take a proper screenshot of this image", "screenshot the chart" | `what=element`: the picture found in the window's accessibility tree (with no name, the biggest one), cropped exactly to it |
| "screenshot 1280 by 720", "make it 800 wide" | `size`: exactly that many pixels (cropped evenly if the shape differs), or that width keeping the shape |
| "take an 800x600 screenshot" | `what=region` with a size: a box that size in the middle of the front window |
| "screenshot the area at 100,200, 640 by 480" | `what=region target="100,200,640,480"` (screen points) |
| "let me pick the area" | `what=select`: you drag a box, as with ⌘⇧4 |
| "don't save it, just copy it" | `save=false` |

### Clipboard

`clipboard` manages what you copy and paste. In the clipboard card (⌃⌥V) a pick is used once: pasting or copying
clears it, and every time the card opens nothing is selected.

| Say | Action |
|---|---|
| "what's on my clipboard?" | `get`: text, an image (with its size), or files |
| "copy this text: …" | `copy` |
| "copy the path of this", "copy this link" | `copy_path`: the file selected in Finder, else the address of the page in the browser, else the file open in the front window; or the path you name |
| "copy this file" (to paste into Finder, Mail or a chat) | `copy_file` |
| "copy this picture" | `copy_image` (an image file, as a picture) |
| "copy what I selected" | `copy_selection` (⌘C in the front app, then checks it worked) |
| "paste it", "paste 'thanks!' here" | `paste` (optionally copying the text first), into the front app |
| "what did I copy before?", "bring back the second one" | `history`, `restore` |
| "clear the clipboard" | `clear` |

The history is kept on this Mac only, for 7 days and 500 clips unless you choose otherwise. Anything a password manager marks as
hidden is never kept. Text that looks like a password, a key, a token or a card number shows masked for 15 minutes and is never written
to disk; copies like that from before are deleted from the history. What you pinned before stays pinned, so unpin a password yourself
(by voice it is "hidden password 1"). Mint never pastes into a password field.

What looks like a password is one word of 8 to 64 characters with a small letter, a capital, a digit and one of `! # $ % ^ & * ? ~`
after its first character, such as `Xk9#mQ2$vL7p`. File names, links, versions and most code are left alone; now and then
something else looks the same (a game tag such as `Alex#21345`), is hidden too, and an
older copy of it is deleted. A simpler password (`sunshine22`), one whose only signs are
`@`, `-`, `_` or `.` (`P@ssword1`) or with brackets, quotes, slashes, commas or semicolons, and several words can't be told from
other text, so they are kept like any copy: delete those yourself, or add the app to "Never keep from".

When you ask Mint to put the clipboard into a spreadsheet or to learn from it, the same goes: Mint doesn't use a password or key on its own, and in a
longer text or a table it puts `[hidden]` instead and tells you. In a table that has names in its first row, everything under "Password",
"API key" or a name like that is left out too, even a simple password. Mint can still miss some: a simple password in a sentence or on a line of its own, in a web address, after a word such as "pwd:", in a table lined up
with spaces or without such a name ("Pass", "Secret"; also when you ask what is on the clipboard), or in a file or picture you copied. And now and then it leaves out something ordinary, such as a word in
program code, a name with a sign and a number in it (`Summer2026!`), the words after "password:", or a long number that could be a card's.

**In the window:** just type to search, or press the button beside the search box to see only links, pictures, screenshots, files
or what you copied in one app. **↑ ↓** and **Return** paste, **⇧Return** pastes without formatting, **⌘1** to **⌘9** paste one of
the first nine at once. Right-click a clip to paste it in upper or lower case or on one line, open a link, show a file in Finder, pin
it, or never keep copies from that app.

**Settings ▸ Mint apps ▸ Mint Clipboard:**

| Setting | Choices |
|---|---|
| Keep copies | 1, 7, 14 or 30 days, 3 months, 1 year, until I delete it |
| Keep at most | 150, 500, 1,000 or 3,000 clips |
| Space for pictures | 250 MB to 10 GB; when it is full the oldest pictures go first |
| Clear | the last hour, today, or everything (pins stay) |
| Pause for a while | 15 minutes, 1 hour or 8 hours |
| What is kept | text, pictures and files each on or off; bold, links and tables; how long passwords and keys show; apps to leave out |
| The clipboard window | a click picks, pastes or copies; opens beside Mint, at the pointer or in the middle; normal or tall |

A limit that would delete something now says how many and asks first. Pinned clips (up to 100) always stay.

### Guards on every tool call

- **Password fields:** typing into a secure text field is refused, and so is typing into a terminal that asks for a
  password; you type passwords.
- **Password apps** (1Password, Bitwarden, Passwords, Keychain Access and others): their windows are left out of every picture
  Mint takes for an AI, and their text is not read. Do that part yourself.
- **Loops:** the third identical call with the identical result, or four failures
  in a row, adds a `[Loop warning]` to the result telling Mint to change approach
  (menu, browser, scroll_to, look) or tell you what is in the way. Scrolling,
  key presses and waiting are exempt.

## 7. Everyday Mac tasks

| Say | Tool |
|---|---|
| "set a ten minute timer for tea", "cancel the tea timer" | `set_timer` (says so out loud when done) |
| "what's on today?", "what's on this week?" | `calendar_events` |
| "remind me to call Sam at five" | `create_reminder` |
| "make a note: …" | `create_note` |
| "draft an email to nina@… saying …" | `compose_email` (draft only; never sends) |
| "what are my latest emails?", "read the second one" | `list_emails`, `read_email` |
| "volume 30", "pause the music", "next track" | `set_volume`, `media_key` |
| "lock the screen", "dark mode on", "mute" | `system_action` |
| "what's the battery?", "what time is it?" | `get_status` |
| "make a PDF of this summary" | `create_pdf` (to `~/Documents/Mint`) |
| "export this Google Doc as PDF" | `export_doc_pdf` |
| "start work" (a routine in `custom.json`) | `run_routine` |
| "run `ls` in my projects folder" | `run_shell`, only when started with `MINT_ALLOW_SHELL=1` |

### Meeting notes (no bot joins your call)

**What it needs:** a Gemini key (free at aistudio.google.com/apikey) does everything. Or: the voice model (Settings ▸ Mint Dictation,
free, about 700 MB) writes the call down on your Mac and your Claude, ChatGPT or Google AI plan writes the notes. Without these Mint does not
record: a small pop-up says so the first time a call comes (**Set up** opens the settings) and the first time you turn recording on, and
Settings ▸ Mint Meetings shows "Meetings can't be recorded yet" until it is done. A key over its limit or a missing internet connection never
stops a recording: the audio is kept and the notes are tried again.

Click **Record meeting** in the menu bar, or say "take notes of this meeting". Mint records silently
until you click **Stop recording**, or say "stop recording" - or until the call ends: when the call app lets go of
the microphone (you left, or it quit) the offer goes away within about 15 seconds, and a recording of that call
stops once nothing of the call is left for the "meeting_end_grace" time (45 seconds by default) and its notes are
written - whether Mint started it by itself, you clicked Record, or you started it by voice. A call app that still
holds the microphone (a quiet Slack huddle) is not an ended call, and a muted browser call counts as on while its
tab is open and playing sound. A Zoom call also ends when its meeting window has been closed for 8 seconds, even
if Zoom keeps the microphone; and a second call that starts in another app is never mixed into the recording of the
first. If the recorder itself stops by accident during a call, Mint starts it again (a few seconds around the stop can
be missing; it gives up if that happens three times within two minutes) and the notes cover the whole call.
Names of the people invited, their companies and the words you list in Settings ▸ Mint apps ▸ Dictation ▸ "Words to spell
exactly" help the transcript and the notes spell names the same way every time.
An in-person recording (no call) only stops when you stop it.

- **Mint turns into a recorder on calls:** see "The island" below - on a call the orb becomes a small
  black capsule with a glowing record button and switches for your mic and for video (the call's window
  with sound, saved as `video.mp4` in the same meeting folder). While recording: REC time, level bars,
  Stop; then the notes' progress and **Notes ready**. By voice: "record this meeting with video".
- **The meeting pill** (at the top of the screen when Mint Lite records): drag it by its body anywhere out of the
  way; it stays there, in every state and after a restart, until you drag it again (double-click it to put it back
  at the top centre). **×** on "Writing notes…" hides it while the notes are written; "Notes ready" still comes.
- **Works with:** Google Meet in any browser, Zoom, Teams, Slack huddles (the app, or Slack in a browser), FaceTime, Webex.
- **Two tracks:** the call's audio (a Core Audio tap: macOS's "System Audio Recording Only" permission,
  no screen recording, no virtual driver) and your microphone. The mic is "You"; the call is everyone
  else, with names filled in when the conversation makes them clear. Without headphones your microphone also
  hears the call from the speakers; after the call Mint compares the sound of both tracks and leaves that copy
  out of "You" (your own words stay, also when you talk over someone).
- **At the end:** you get a timestamped transcript (written on this Mac or by Gemini, as
  Settings ▸ Mint apps ▸ Dictation ▸ Storage and more ▸ Meeting transcripts says) and the notes, which Gemini or your chosen thinking plan writes from its text: summary, decisions, action
  items (who, by when), open questions and key quotes. Times are aligned on the Mac, not guessed.
- **Where:** `Meetings/<date time> <title>/` in the storage folder, with `transcript.md`, `notes.md` and
  the recording (compressed to .m4a; Settings ▸ Storage & Privacy can drop it). The title comes
  from the calendar event, the Meet/Teams/Zoom tab, or the call app.
- **When a call starts:** Mint offers to take notes (a notification and the menu), because it has lent
  the microphone to the call. Turn the offer off in Settings.
- **During the call:** "what's been said so far?", "summary so far", "give me the transcript and
  summary" → `meeting action=so_far`: a transcript and notes of what is recorded up to now (`notes so
  far.md` in the meeting folder), and the recording goes on. Mint stops only when you say the meeting is
  over or say stop.
- **Live transcript:** while a call records (and "live suggestions" is on in Settings ▸ Mint apps ▸ Meetings), say "show the
  live transcript" or open Notes: the call's **Transcript** tab fills with what You and Them say, a line or two
  every half minute, marked "Live, rough - the full transcript comes after the call." It follows the newest line
  unless you scroll up. It is written to `live.jsonl` in the meeting folder (bounded, about 400 KB). The real
  transcript made after the call replaces it. Switching live suggestions off switches this off too.
- **Stopped by mistake:** started again under the same title within 15 minutes, it is the same meeting:
  the earlier part's transcript goes into the final notes.
  Untitled calls ("Zoom call", "Meeting") that ended by themselves are kept as separate meetings.
- **Notes that could not be written** (offline, the model busy, a full disk) are tried again by itself, up to three
  times within a week. Ask "retry the meeting notes" to do it now.
- **The checklist after the call** is a Mac-style panel (follows light or dark mode): a header with the meeting's
  title, day, time, length and the people as coloured initials, then one section per person (**You** first, **Someone**
  for tasks nobody clearly took on), each task a card with a round tick, the owner, the due day (red when overdue,
  orange for today and tomorrow), a line of what was said, where it goes, and **Done** (you did it yourself) and
  **Skip** buttons. **Do selected**, **Skip**, **Open notes** and **Close** are at the bottom. It never takes your
  keyboard by itself; after a click in it, Esc or Cmd-W closes it.
- **Names of the other people:** after the call Mint works out which voices are the same person all through the
  call (`Others (1)`, `Others (2)`...) and puts a name on one only when it is proven: who lit up in the Google Meet
  window (Chrome) while that voice spoke (while recording), a voice Mint already knows, the only guest on the calendar,
  "this is Sam", or the person who answers when someone says "Sam, can you ...?". Anything less stays a number and its
  tasks are Someone's. If a voice has no name, the checklist shows **Who is this?**: pick the voice (it shows a few of its
  words), type the name once, and every line, the notes and the tasks of that voice use it. Settings:
  `meeting_speaker_timeline` (default on) turns the Meet speaking-indicator reading off.
  *Preview, off by default:* the same speaking-indicator reading for the Zoom, Microsoft Teams and Webex apps
  (`meeting_speaker_timeline_apps`). It has not been tried on the real apps yet, and it needs Mint to have Accessibility
  access already (Mint never asks for it during a call). It writes nothing when it cannot tell which tile is yours.
- **In-person meetings (preview, off by default):** switch on Settings ▸ Mint apps ▸ Meetings ▸ "Tell people apart in in-person
  meetings (preview)" (`meeting_room_voices`). It has not been tried on real recordings yet, so it is yours to try.
  When several people sit around your Mac with no call app (under about 10 % of the words came from the call's sound,
  and no call link on the calendar event), Mint then tells the voices on the microphone apart after the meeting, but
  only when it knows your voice (train it in Settings: Voice lock). Your lines stay **You**, the others are
  `Person (1)`, `Person (2)`..., and a line Mint cannot be sure is someone else's stays **You**. Without your voice, or
  when Mint is not sure which voice is yours or whether a voice might be you far from the microphone, nothing is
  numbered and every line is You, as before. A call is never numbered this way, and one voice alone stays as it is.
  Mint never guesses a name: use **Who is this?** (or say "Person 2 is Sam"). It does not learn room voices for later
  meetings. Off, Mint behaves exactly as before.
- **Who is who:** a task's owner is "You" when you took it on (your name is Settings > You; the call's "you" track is
  your microphone), a person's full name when the calendar invite, the transcript's speaker names or the words said
  ("Sam, can you book the venue?", "I'll send the deck") make it clear, and otherwise nobody. A name the notes writer
  made up that nobody in the meeting has is dropped, never shown. Due days are kept when said ("by Friday").
- **Afterwards:** "what did we decide in the Acme call?", "open yesterday's meeting notes", "list my
  meetings" → `meeting action=open/list`.
- **Ask your meetings:** "what did Sam say about the launch date last week?", "why did we drop the Acme offer?" →
  `meeting_search action=ask`. Mint searches every transcript and set of notes by the words (SQLite FTS5) and by the
  meaning (Gemini embeddings with your own key, one per ~700-character piece, kept on this Mac and made right after a
  meeting's notes are written, or - for what is still missing - when you ask; never at start-up), merges the two
  rankings, and makes one model call over the best eight pieces. The answer cites them; spoken, it has no numbers.
  "Open the first one" → `action=open_source n=1`: the Notes window opens that meeting on the transcript at that line.
  In the Notes window, type a question in the search box and press **Ask**; the **Open a source** menu does the same.
  Date words ("last week", "Tuesday") and a name narrow the search. `meeting_ask_embeddings` (default on) is the one switch for the meaning search: on, pieces of your transcripts and
  notes (about 700 characters each, once each) and your questions are sent to Google (Gemini, your own key) to be
  embedded; off = words only and nothing is sent for embedding. A deleted meeting leaves the index at once. The index is `meeting_chunks.db` in Mint's support folder and can be deleted.

### Let other AI apps read your meetings (read-only)

Claude Desktop, Claude Code, Codex, Cursor and any other MCP app can read the meetings Mint recorded. Nothing is
shared until you connect it, and nothing runs until that app starts it (Mint need not be open).

- **Claude Code / Codex, one click:** Settings ▸ Models & agents ▸ Your coding apps ▸ *Let it read my meetings*.
  Mint shows the command first. Or by hand: `python -m mint.tools.meetings_mcp --config` (Mint's own Python) prints
  the entry; `claude mcp add-json mint-meetings '<entry>'`.
- **Claude Desktop / Cursor:** `python -m mint.tools.meetings_mcp --desktop-config` prints a block for
  `claude_desktop_config.json` (Claude Desktop ▸ Settings ▸ Developer ▸ Edit Config) or Cursor's `mcp.json`. Paste it
  under `mcpServers` and restart the app.

Tools, all read-only: `list_meetings` (query, since/until dates, paging), `get_meeting` (attendees, notes and action items, in pages when long),
`get_transcript` (turns, optional start/end time, paged), `search_meetings` (paged too; words over titles, notes and
transcripts, with the matching lines and times). A search over very many meetings stops after a few seconds and
says so; its `resume_after` carries on from there. A meeting whose files can't be read is skipped and counted
(`skipped`), never failing the rest. It reads the Meetings folder (Settings ▸ Storage) and never writes
there; no tool returns audio, video, settings or keys. Ask, for example: "What did Sam say about the Acme budget?"

### Let other AI apps use Mint

Tell Claude Code, Codex, Cursor or Claude Desktop "use Mint to ..." and it hands the job to the Mint that is
running, follows it and tells you how it really ended. **Off until you turn it on.**

1. Settings ▸ General ▸ **Use apps by itself**: on.
2. Settings ▸ AI models & agents ▸ Your coding apps ▸ What they may do ▸ **Let other AI apps use Mint**: on.
3. **Add Mint to Claude Code / Codex** there (Mint shows the command first), or for Cursor and Claude Desktop
   **Copy setup** and paste it into their MCP config. By hand: `python -m mint.tools.use_mcp --config` or
   `--desktop-config` (Mint's own Python).

Tools: `mint_start` (the whole request, returns a job id), `mint_follow` (queued, working with the current step,
waiting for you, done, failed or stopped; it can wait up to 50 s), `mint_change`, `mint_stop`.

What stays yours:

- Jobs join the same line as your own and have the same safety rules. The capsule and the card name the app.
- Before anything risky the **Needs you** card waits for **your click** (a question: **Answer…** to type it).
  Saying "yes" doesn't answer another app's job, and the app has no way to approve, answer or change a setting.
  A request saying you already agreed changes nothing.
- These jobs also ask before running a command in a terminal, acting in System Settings or a settings file, and
  switching desktops, and they never look into a password app.
- "Stop" and the capsule's Stop button end them. So does turning the switch off, and closing the app that asked.
- The app gets the state, the current step, the outcome and the question, not your memory or history. What Mint
  reads on screen to do the job can be part of the outcome, so it goes to that app. There is no tool that just
  reads your screen.
- Each app sees only its own jobs, one unfinished job each and three in all. The connection is a socket on this
  Mac that only your user account can open. While the switch is on, any program running as you can use it.

### Copilot: suggested answers on a call

On a call, whether or not it is being recorded, say "Hey Mint, turn on copilot" or press **Copilot** on the call pill.
While it is on, Mint listens to the call. When someone asks **you** a question - they say your name (from Settings >
You, plus any nicknames in `copilot_names`) or ask "you" something clearly aimed at you - a small card appears:

> Alex, Sam asked: What is the status of the login fix? **Suggested answer:** It is in review and should ship today.

- **Set up once, in plain words.** The first time you turn Copilot on (the pill button, "turn on copilot" or the Settings
  switch) it starts at once with what Mint knows (your name from Settings > You), and a small window opens beside it
  asking your name, nicknames, role, team or company, what you work on, and what you want help with (suggested answers,
  quick facts from your apps, reminders of what was said). Save it and the running Copilot uses it within seconds. The
  window opens once (close it and you are not asked again); change the profile any time in Settings > Mint apps > Meetings >
  **Edit Copilot profile...** (saved as `copilot_profile`). Mint uses it to know who is being asked and to word the
  answer for your role.
- **Tips, never spoken.** When a Copilot call starts, an optional first card gives two or three short tips on what to
  expect, from the meeting's title and people (Calendar, only if Mint already had access) and your profile. Dismiss it;
  turn it off with `copilot_tips`.
- **Fewer, better cards.** A card needs a real question aimed at you: your name or nickname said to you, or "you" on a
  one-to-one call, where any real question from the other person is for you (in a group, "you" must be clear). Statements that start with a question word ("What you see here is..."),
  rhetorical questions ("you know what?"), words a speech engine makes up on noise ("Thanks for watching"), a sentence cut
  in the middle by the audio slices, and your own words played back from the speakers are ignored. Mint also asks the
  model how sure it is and drops anything it is not sure about. Answers rest on your profile, the call so far and
  facts it found; when it cannot tell, the card says "Not sure about this one" instead of inventing something.
- **What a card shows.** Who asked (from the call or the calendar), the question, a one-to-three sentence suggested
  answer, a "From Linear" chip when facts came from an app or the web, and "Earlier: ..." when something said before
  matters.
- **Text only.** Mint never speaks into the call. The card does not take focus and is not in screen shares or
  screenshots. **Copy** puts "Alex, Sam asked: ... Suggested answer: ..." on the clipboard; **Dismiss** closes it (cards
  also go after 3 minutes). At most 3 are shown.
- **Quick, then better.** The first suggestion comes from the call so far. When the answer needs facts, the card says
  "Checking for facts..." and Mint reads your connected apps (Linear, Slack..., read only) or the web, then updates the
  card ("From Linear"). Turn lookups off with `copilot_lookups`.
- **Not noisy.** The same question is carded once; no more than one card every 12 seconds; nothing if you are already
  answering; small talk and "can you hear me?" are ignored.
- **Privacy.** Copilot follows Settings > Mint apps > Dictation > Storage and more > Meeting transcripts. On this Mac: no audio goes to
  Gemini; without the speech model Copilot doesn't listen and tells you to download it. Automatic: on this Mac when the
  speech model in use is downloaded and knows your language, else by Gemini. Gemini: by Gemini. Gemini gets the audio
  within a small per-minute budget. Without a recording Mint listens through a private scratch recording that is
  deleted when Copilot ends. Only the models, apps and web search Mint already uses see text. A web lookup sends a short search query that the model wrote from the question (it can contain words from the call) to web search; turn lookups off with `copilot_lookups` to prevent that. Copilot follows your recording rule for the call's app: if it is "never record", Copilot does not listen and tells you why; what it decided goes in the recording log. If Mint is force-quit, a small watchdog stops the scratch recording and deletes it within a few seconds (Mint also sweeps leftovers when it starts).
- **Off by default** (Settings > Mint apps > Meetings > Copilot on calls); saying "turn on copilot" turns the setting on
  (unless it is kept to this Mac and its speech model is missing: then it says so). "Turn off
  copilot", the call ending, or switching the setting off stops it, and nothing runs while it is off.

### Teaching: the pointer and the clicks look recorded

While Mint watches you (`teach`), `mint/ui/teach_fx.py` puts a ring in Mint's own colour round the pointer
(macOS does not let an app recolour the system pointer in other apps, so the ring is the colour) and
every click snaps a camera-like frame, rolls a ripple and floats the step's number up from it. Clicks on
Mint itself (pause, done, cancel on the island) get no effect and are never recorded. "pause" / "carry
on" (`teach action=pause/resume`) stop and restart the recording; paused, the ring goes grey. None of it
is in screenshots, so the skill's own screenshots stay clean.

### The island: Mint changes shape

Like the Dynamic Island, the orb turns into whatever is going on and springs back when it is over. A
tiny live Mint (the same swirl and eyes, blinking and following the pointer) stays where the orb was;
click it to open the chat.

| When | The island |
|---|---|
| On a call | ● record · 🎙 mic on/off · 🎥 video on/off · × |
| Recording a meeting | ● 12:34 · level bars · (video icon) · ■ Stop, the face bobbing with the call |
| Writing the notes / done | "Notes · 3/10" with a spinner, then "✓ Notes ready" (click to open) |
| A screen recording | ● 0:12 · ■ Stop; for an area, "Record this area? ✓ ✕" |
| Teaching Mint a skill | ● 0:42 · "4 steps" (pops on each one) · ⏸ pause / ▶ carry on · ✓ Done · ✕; then "Saving the skill…" and "✓ Learned · <title>" |
| Watching a video | a card: the title, the step (downloading, listening part 2 of 4, writing it up), keyframes popping in under a sweeping mint scan line; then "✓ Watched" |
| A lesson (tutor) | STEP 2 OF 5 · what to do · → next · ✕ |
| A briefing, or "what's on my calendar today?" | a card: the day and date, weather, today's timeline (now highlighted, past dimmed, "in 2h" on the next one), reminders, headlines; click or wait 40 s to close it |

- **Where:** it grows from the orb towards the middle of the screen. While it shows, Mint's word
  bubble stays hidden (the words are still in the chat).
- **Private:** never in screenshots or screen shares; click-through everywhere but the capsule.
- **Code:** `mint/ui/island.py` - each scene is a small class (size, build, tick, mood); providers read
  Mint's state ten times a second and the highest-priority scene wins.

### Teach by showing, and the tutor

| Say | What happens |
|---|---|
| "watch me do this once", "let me show you how" | `teach start`: Mint watches your clicks, typing and app switches (say what you're doing as you go) |
| "done", "that's how" | `teach stop`: the recording becomes a skill with general steps and `<parameters>`, saved to Skills |
| "show me how to export a PDF in Preview", "walk me through adding a filter in Sheets" | `tutor start`: Mint points at each control and waits for you to do it |
| "next", "go back", "stop the lesson" | `tutor next / back / stop` |

- **Teach** (`mint/knowledge/teach.py`).
  - How it listens: a listen-only event tap (the Input Monitoring permission) records each click
    with the name of the control under it (Accessibility), typing per field, shortcuts, menu choices,
    app switches and pages visited, plus a few small screenshots kept in memory.
  - Privacy: nothing typed into a password field (or while macOS secure input is on) is recorded,
    and anything that looks like a key or card number is blanked.
  - How the skill is written: Gemini keeps the steps that matter and names controls the way Mint's
    tools target them. Things that change each time become parameters, and steps that send or delete
    get "confirm first".
  - Limits: it stops after 10 minutes.
- **Tutor** (`mint/ui/tutor.py`).
  - The plan: a saved skill for that app, else Gemini with the app's real menus and visible
    controls.
  - Pointing: each step is shown with an arrow or box and a short instruction (menus through
    Accessibility, then on-screen text, then vision), and Mint says it.
  - Moving on: Mint goes to the next step by itself when you click the control or the expected change
    happens (a menu opens, a sheet appears), or when you say "next". Mint never clicks for you.

### Briefings, Shortcuts, screenshots, translation, email

| Say | What happens |
|---|---|
| "good morning, brief me", "what's my day like?" | `briefing`: today's calendar, reminders due, the newest mail (who needs you), unfinished tasks, the weather and a few headlines, read out in about a minute |
| "what's the temperature in Lisbon today?", "will it rain tomorrow?" | `weather`: one quick call (wttr.in, no key) - temperature now, today's or tomorrow's high and low, the sky and the chance of rain; no web search. Without a place it uses where you are; if the service is down it says so |
| "who won the match last night?", "is the pharmacy open now?", "what's the news on X?" | `web_answer`: ONE call - a fast Gemini text model with Google Search grounding answers in up to three spoken sentences and names its sources (8 s limit; if grounding is unavailable - a 429 is remembered and skipped - the same tool searches, reads the top pages in parallel and summarises them with a plain text model, 6 s budget, snippets if that times out; only if the search engine itself is blocked it asks the Claude plan, WebSearch only, 20 s cap, when Claude is the chosen brain and signed in; DuckDuckGo requests are 1 s apart and pause for 10 minutes after a block). Voice models are poor at multi-step research, so this replaces the search-then-read chain |
| "every weekday at 8:30, give me my daily briefing" | an automation that runs `briefing` by itself |
| "run my Good Night shortcut", "turn on the living room lights" | `shortcut`: runs the user's Apple Shortcuts, which is how Mint reaches Home scenes, Focus and music apps (a Mac app outside Mac Catalyst can't use HomeKit directly) |
| "find the screenshot with the invoice number" | `find_screenshot`: the text in every screenshot is read on the Mac (Vision) and indexed; words first, Gemini only if that finds nothing |
| "add my action items from that meeting to Reminders" | `meeting action=reminders` (yours; `everyone=true` for all) |
| "translate this page", "what does this say?" | `translate_screen`: Gemini reads the front window (any language or script) and each translation is pinned beside its text for a minute |
| "triage my email", "what needs my attention?" | `mail action=triage`: the newest messages in the Mail app, sorted into needs a reply, to do, FYI, newsletters and promos |
| "draft a reply to #2 saying I'll send it Friday" | `mail action=draft_reply`: written in your own style (from your sent mail) and opened as a draft, never sent |

- **Briefing sources:** weather from wttr.in and headlines from Google News RSS (no keys; skipped
  when offline); everything else comes from the Mac.
- **Mail:** read through the Mail app (any account added to it), one bulk request per field. A very
  large inbox can take 30 s or more, so triage and drafting carry on in the background and report back.
  For Gmail, reading the inbox in the browser is often faster.
- **Screenshot index:** kept in `~/Library/Application Support/Mint/screenshots.json` (mode 600). A
  search reads new screenshots for up to 25 s, and the rest carry on in the background.

### The Mac's own switches, windows and screen recordings

| Say | What happens |
|---|---|
| "brighter", "dim the screen", "brightness 70" | `mac control=brightness` (DisplayServices; the built-in display) |
| "keep the Mac awake for 2 hours", "you can sleep now" | `mac control=keep_awake` (`caffeinate -d -i -s`, with a time limit if given) |
| "turn on Do Not Disturb", "focus off" | `mac control=focus`: runs the shortcuts "Mint Focus On" / "Mint Focus Off" (see below) |
| "Chrome left, Slack right", "left half", "top-right corner", "maximise", "full screen", "other display", "put it back" | `mac control=window`: Mint places the window itself through Accessibility (`mint/tools/windows.py`) |
| "put all my Chrome windows side by side", "arrange my windows in a grid", "stack the Finder windows" | `mac control=window value=app_grid / app_columns / app_rows / app_main / app_stack` (one app) or `all_grid / all_columns / all_stack` (every app) |
| "play the last music", "pause", "next song" | `mac control=music` (Spotify or Music, whichever is open) |
| "night shift on", "Wi-Fi status", "show the desktop", "mission control", "open the Bluetooth settings" | `mac control=night_shift / wifi / show / settings` |
| "show hidden files", "show file extensions", "hide the desktop icons", "hide the widgets" | `mac control=hidden_files / file_extensions / desktop_icons / widgets` |
| "hide the Dock", "hide the menu bar", "turn on Stage Manager", "turn off True Tone", "natural scrolling off", "start the screen saver" | `mac control=dock / menu_bar / stage_manager / true_tone / natural_scroll / screen_saver` |
| "record my screen", "start video recording" | `screen_record target=screen`: starts at once, into `<storage>/Videos/Recordings` |
| "record the Chrome window", "record the left half", "record the video player" | `screen_record target=window/area`: Mint draws a box around what it will record and asks "is this the right area?" - it records only after you say yes |
| "record my screen with sound / with my voice" | `audio=true` (the Mac's sound, without Mint's voice) / `mic=true` |
| "stop screen recording" | `screen_record action=stop` (also stops by itself after two hours) |

- **Mint apps have their own card** at the top of the Settings sidebar: the icons of the ones on your Mac, and how many more
  you can add. A click opens the page, which has two sides:
  - **Get apps** is a store where everything is free: a few featured ones, which change every day, the categories, what is new, and a short
    shelf for each category (**See all** has the rest). **Make your own** at the end opens the guide for building one.
  - **On your Mac** lists the ones you have, by category, each with its shortcut and a switch. Point at one to open or pin it; click it for its
    page. New versions are on top, with **Update all**.
- **Find an app among many:** type its name or what it is for ("zip", "volume", "screenshot") in the search field and only what fits is
  left, the best first; Return opens the first one. The first menu shows one category, such as Files & clipboard or Sound & music. The
  second filters: not on your Mac or new under Get apps; switched on, switched off, new version or pinned under On your Mac. It stays that
  way while you look at an app and come back; click the Mint apps card in the sidebar to see all of them again.
- **Use one as a Mac app:** turn on **Show as a Mac app** at the bottom of its page, and it gets its own icon in Applications. Find it
  with ⌘Space, or drag it to the Dock or the desktop. A click opens the app: the window of Mint Studio, Clean, Video, Compress or
  Sketch, your meeting notes, the files card, the volumes, a screenshot. One without a window opens its page in Settings, and so does one that is
  switched off. If Hey Mint isn't running, it starts first. **Show as Mac apps ▸ Add all** on the Mint apps page does it for all of them, and
  **Take all away** removes them. The icon takes about half a megabyte and no memory. You can throw it away like any app; the Mint app stays. When
  you remove the Mint app, its icon goes too. Not for the clipboard, which opens with its shortcut.
- **Pin an app** (the **Pin** button at the top of its page, or the pin that shows when you point at it under On your Mac): it gets a row of its own in the Settings sidebar,
  under the pages, and opens with one click. Works for Dictation, Meetings and every other app on your Mac; Pinned takes it out.
- **Mint Windows and Mint Switches are optional:** Settings ▸ Mint apps ▸ Get apps ▸ **Install** (or say "install Mint Windows"),
  ready at once and offline. Without them there are no tabs, menu or shortcuts of them; asking by voice works either way.
- **Switches in the notch** (Mint Switches): the open notch has a Switches tab with these as tiles (dark mode, keep awake, hidden
  files, the Dock, the menu bar, desktop icons, Do Not Disturb, mute, Night Shift, screen off, lock). A tile shows what
  the Mac is now, not what was last asked (Do Not Disturb is the exception: macOS keeps it private, so without Full
  Disk Access that tile shows what Mint last set). Right-click a tile to take it off the tab; keep awake has time limits
  there. Settings ▸ Mint apps ▸ Switches chooses the tiles, with more to add (file extensions, True Tone, Stage Manager,
  widgets, natural scrolling, Wi-Fi, screen saver).
- **Windows** (Mint Windows): the usual layouts are in the notch's Windows tab, and all of them (also quarters and sixths of the screen)
  in the menu bar icon's Windows menu and on shortcuts.
  They act on the window in front. "All windows" layouts take the app's ordinary windows on the display you are using;
  minimised and full screen ones are left alone. "Put it back" (⌃⌥⌫) returns a window to where it was before Mint moved it.
  - **Shortcuts** (Settings ▸ Mint apps ▸ Windows; on once it is installed): ⌃⌥ with ← → ↑ ↓ for halves; U I J K for corners;
    D S G for the thirds; E R T for two thirds; ↩ full, C centre, = larger, - smaller, ⌫ back; ⌃⌥⇧↑ full height;
    ⌃⌥⌘← → for the previous and next display. Every layout can have its own, or none. The same shortcut again gives two
    thirds, then a third; or goes on to the next display; or does nothing more (your choice).
  - **Dragging:** let go of a window at a screen edge or corner to place it; a tinted preview shows where. Drag it away
    again and it gets its old size back. It takes the place of macOS's own edge tiling, which Mint switches back on when
    you turn this off.
  - **Rectangle:** the first time, Mint copies its choices (shortcuts on, dragging, what a repeat does, the gap). While it
    runs, Mint's shortcuts and dragging wait, because both apps would move the window; they start when it quits. The
    centre third is ⌃⌥S here, not ⌃⌥F, which is Mint's File actions wheel. Not in Mint: Rectangle's Todo mode, its list of
    ignored apps and its `rectangle://` links.
- **Your boards** (the notch's Board tab): widgets you arrange yourself. The pencil on it, Settings ▸ **Customize
  notch**, "Customize notch" in Mint's menu, or saying "customize my notch" opens the window for it.
  - Click a widget in the gallery, or drag it onto the notch. Drag to move; pull its corner to resize; × or dragging it out takes
    it off. Pull the notch's own corner (or use Width and Height) for 3 to 5 columns and 1 to 4 rows; a longer board scrolls.
  - A click on a widget shows its options. **My buttons** ask Mint, run a shortcut, or open a link or an app. An installed Mint app
    has a widget in its own colour, with its buttons and switches.
  - **Sizes.** The options have a picture of every size a widget comes in. The smallest are *Icon* (half a cell, an icon with its name), *Slim*
    (one line) and *Tiny* (a small button); four Tiny ones share one cell. Quick links, Battery, Clock, Weather, Apps, Switches, My buttons,
    Counter and Focus timer have them. On a small counter a click counts, on a small timer it starts and pauses.
  - **At their own hours, in turns.** *Shows* in the options of any widget says when it is there: always, at some hours of the days you pick, one day, or
    for a while. **Another widget at other hours** puts a second one in the same place: say the standup link from 9 to 12, and the weather the rest of
    the day. Up to five can take turns; the first one in the list whose time it is shows. Quick links whose links all have hours need none of their own: when no link shows,
    the next widget comes. The line of the day shows who is there when; drag along it to see it. The dots on the widget in the window go from one to the next.
  - **Quick links** open what you use often with one click, on Home or on a board. **Add a link**, on the widget or in its options, opens a box that asks:
    - **What it opens:** a link (also an app's own, such as `zoommtg://…`), an app, a file or folder, a question for Mint, or a shortcut. An address you
      just copied is filled in. An app can also do something from its own menus, for example Notes and then **File ▸ New Note**: the
      list is the app's real menu bar.
    - **Where:** your usual browser, another one, or an app. For Chrome, Brave, Edge and Vivaldi also which of the browser's accounts (profiles), or a private
      window. Mint picks the account in the browser's Profiles menu and opens the page only when the browser says that it is the one in front; if it isn't, it tells
      you and opens nothing. This needs Accessibility. Safari and Firefox don't let other apps choose a profile, so there it isn't offered.
    - **When it shows:** always, at some hours of the days you pick (9:00 to 12:00 on weekdays; 22:00 to 2:00 works too), on one day, or for a while
      from now. When its time is over the next one takes its place, so a small widget can show the standup at 9 and something else at 12
      (another widget too: see *In turns* above).
      If not all fit, those with a time come first. While its time runs, a line shows how much is left; when nothing is on, the widget says what comes next.
    - **How it looks:** its own picture (the app's icon, or the website's), or a symbol, an emoji and a colour of yours. **Try it** opens it right away.
    - In the options, drag along the line of the day to see how the widget looks at another time. Right-click a link in the notch to copy it, hide it for
      today, or change it; in the window, click a link of the widget that is picked to change it. **Pictures from the websites** asks each website for its picture until it has one (at most every 6 hours); switch it off and links have a letter instead.
  - Up to 8 boards of 24 widgets; swipe sideways in the notch to change. **+** has ready ones, and makes a board from one that was copied
    with **··· ▸ Copy, to share it**. Words, links and own buttons are never in a shared board, and are left out when you add one.
  - **Versions** (in the window, or Settings ▸ Customize notch ▸ **Versions**) keeps how the whole notch is: Home, the boards and what shows with your
    apps, and whether those two are on. **Save** asks for a name the first time, and then saves into the version in use (**Saved**: nothing
    new). A click on a version arranges the notch like it; **Save as a new version** makes another. Up to 12. Under them are ready ones to
    start from (Mint's own, Just Home, Calm, Work day, Builder, A bit of everything). What you had before is kept by itself as *Before you switched* (the last three).
  - **Reset**, next to it (and in **···** of a board): Home, this board to one of the ready boards, a group of apps, or everything.
  - ⌘Z and ⇧⌘Z undo and redo while the window is open. Arrow keys move the picked widget, ⌫ takes it off.
  - Widgets look at the Mac only while the board shows. The weather one sends the city you typed to Open-Meteo.
  - Off: the switch **Boards in the notch** in the window, or Settings ▸ Customize notch ▸ **Your boards**. The notch then has no tab for
    them; what you made is kept.
- **Home** (the notch's first tab) can be arranged too: the pencil on it, Settings ▸ Customize notch ▸ **Arrange Home**, or **Home** in the
  same window.
  - **Follow the app I use** (off until you turn it on; the switch is in the window under **With apps**, and in Settings ▸ Customize notch): with some apps in front, Home shows what fits them beside Mint, and is as you made
    it with all others. The groups are under **With apps** in the same window: **Calls** (sound, next events; also a call in your browser or a
    huddle), **Films** (sound and brightness, clock, battery), **Music**, **Coding** (your agents, processor and memory, a timer), **Chat**, **Web** and
    **Writing**. Change a group's widgets like a board's, add or remove its apps, switch it off, or make your own with **+** (up to 12).
    Of what a group came with, anything that needs a permission Mint doesn't have is left out, and never asked for.
  - **Plain notch** (a group's switch; on for Films): while one of its apps is in front the closed notch shows no face, song, battery or agents, and
    alerts wait until after. It opens as always when you point at it. A video that fills the screen in a browser counts as a film, until about two minutes after it stops. When Mint listens, its face shows.
  - **Beside Mint:** your week (dots under a day are its events, in their calendars' colours; what is on right now stands out), the battery, widgets you pick, or nothing. Adding a widget there keeps what was beside Mint (your week or the battery) and puts yours next to it. Home grows with them, up to
    four rows; its width is 3 or 4 columns, of which Mint has two. While music plays, the player takes Mint's place.
  - **Round buttons:** tick the ones you want, and drag them on the preview to put them in order (or click one and use the arrow keys). **Stop** shows by itself while there is
    something to stop. The small row you get when you just touch the notch has the same buttons.
- **Drag a window to the notch**: it opens with layouts. Hold the window over one and a tint shows where it will be; let go and it goes there.
  Dragging it away again gives it its old size back. Which layouts (up to 16): Settings ▸ Mint apps ▸ Windows ▸ **Layouts in the notch**. It needs Mint
  Windows and Accessibility, and works next to dragging to a screen edge.
- **Paste a file into the notch's search**: copy a file or folder in Finder (⌘C), open the notch's Search tab and press ⌘V. Exactly that
  one is shown at once, wherever it is, with **Open**, **Show in Finder** and **Copy path** next to it. A path works the same way, as you
  copied it from anywhere (`~/Documents/a.pdf`, `file://…`, in quotes). Several copied files show together, and All, Apps, Files and
  Folders filter them. If the file isn't there any
  more, Mint searches for its name. ⌥⌘C copies the path of the result you picked, as in Finder; a right-click has it too.
- **Every name on the disk**: what you type in the notch's search is first looked for with Spotlight (fast). Then Mint goes through the names of
  everything on this Mac, as `find` in Terminal does, and adds what was missing: hidden folders, `~/Library`, `node_modules`, brand-new files. It
  starts at three letters. On a full disk (11 million files) it takes about half a minute when the Mac has little else to do, and a few minutes for a word that is in hundreds of
  thousands of names, like "index"; while it runs, the field says "12 so far", and it rests while the notch is closed. Other disks at your Mac are looked
  through as well if they are formatted for the Mac (APFS or HFS+), not USB sticks with ExFAT or FAT and no network drives. It reads names only, no
  file is opened for it. Capitals don't matter; accents do here, while Spotlight finds "Résumé" for "resume", too. More than 120 found: "120 of 340", so type a longer part of the name.
- **Drag a file to the notch**: let go on the left to keep it on the shelf, or on a tile to AirDrop it, copy its path as text (**Copy path**;
  the notch lights up green), open it in a Mint app or run one of your File actions (make smaller, convert, copy the text, zip...). You can drag several at once. It needs the file shelf to be on.
  - **Your Mint apps** show for the files they can open: Studio, Sketch and Convert (Mint Video) for a video, Shots and Sketch for a picture, Compress
    for anything, Unpack for a zip, and Uninstall (Mint Clean) for an app. Only those that are installed and on, and only if they take all of the files.
  - **File actions** are the ones on your wheel for that kind of file; the result is a new file next to the old one. One that needs a number, such as
    *Under a size*, opens the wheel to ask. **All actions** opens the window with everything. Above 200 files there are none.
  - At most 12 tiles. Which ones: Settings ▸ Customize notch ▸ **Actions for a dragged file**, or the switch on an app's own page.
- **More Mint apps** (Settings ▸ Mint apps ▸ Get apps): small programs that aren't part of Mint until you click **Install**,
  or say "install Mint Peek". Each gets its own page with an on/off switch, its options and **Remove**. One that is off uses no
  memory. They work with the permissions Mint has; the page says which one is missing.
  - **They update themselves** (on by default): Mint looks for new versions twice a day while it is loaded, and one goes in when
    nobody has touched the Mac for three minutes, nothing is being recorded and the app has no job running. The app
    starts again in a second, with its settings and data. Switch it off for all in Settings ▸ Mint apps ▸ **Update apps
    automatically**, or for one on its page; then **Update** is beside it. A version that wants a permission the old one didn't
    always waits for you.
- **Mint Peek** (from Get apps): rest the pointer on an open app in the Dock and its windows show as pictures. Click one to go
  there; the two small buttons on a picture close or minimise it. ⌥Tab goes through all windows, the last used first, and ⌥` through
  the ones of the app you are in: hold ⌥, press Tab again (⇧ goes back) or use the arrow keys, let go to open. Type to find a
  window by name; Esc closes. While you use ⌘Tab, the windows of the app you are on show under the row. Windows on other
  desktops show too: you can go to them, but macOS lets no app close them from afar. A window on a desktop you haven't visited
  for long may show its app's icon instead of a picture. Quit DockDoor or AltTab first if you use them, or both will show.
- **Mint Widgets** (from Get apps): 22 widgets that lie on your wallpaper, under your windows. Time: clock, world clock, calendar,
  countdown, days since, year progress. Your day: up next, to do, note, habit, focus timer, birthdays. Outside: weather, on this
  day, moon. This Mac: battery, storage, internet use, processor and memory. For fun: calculator, photo, magic ball. The first time
  three are there and **Add widgets** opens; later it is on the app's page and in every widget's menu.
  - Drag a widget to move it: it lines up with its neighbours. Rest the pointer on it and click the three dots (or right-click)
    for its settings, size, colour and Remove. A click on a clock with hands gives it another shape. To write on a note or a list, click in it.
  - **Theme** (in every widget's menu, on the app's page and next to Add widgets) changes all widgets at once: Wallpaper, Midnight,
    Paper, Glass, Candy, Ocean, Forest and Ink, or your own mix of colour, highlights, light or dark, colourful or quiet cards,
    background, corners and letters.
  - **Settings of one widget** (three dots ▸ *its name* Settings): what it shows, for example 12 or 24 hours, how far to look ahead,
    degrees, which calendars, the length of a break; and its own size, colour, light or dark and background, whatever the theme.
  - With the Wallpaper theme the colours come from your wallpaper (a new one is noticed within a few minutes). If macOS keeps the wallpaper in your Desktop, Documents or Downloads folder, iCloud or another disk, Mint doesn't
    look at it, so that macOS has nothing to ask you, and uses its own green.
  - ⌃⌥W brings them over your windows until you click somewhere else. Say "hide the widgets" to put them all away for a while, "show
    the widgets" to have them back. (For Apple's own widgets say "hide the macOS widgets".)
  - **Calendar** (large) shows the whole month with dots under each day in the colours of the calendars that have something on it (three at
    most), and under it the events of today, or of the day you click. **+1 event** opens all of that day. The arrows go through
    the months, the number between them goes back to today. What two calendars both have shows once; what is over turns pale.
    Click an event in the full list to open it in the Calendar app. In its settings: which calendars, the first day of the week, today
    in red, and the dots. A change in the Calendar app shows at once; what others change online, when your Mac fetches it.
  - Up next, Birthdays and the events in Calendar need the calendar: click **Allow** on the widget. They only read it. Birthdays
    are those of your contacts, as the Calendar app shows them.
  - Internet use counts while it is on your desktop: what went over Wi-Fi and cable, with all apps together. After an hour or more
    in which Mint was off, it starts anew from there.
  - What you remove last can be put back from Add widgets.
- **Mint Quit** (from Get apps): close an app's last window with the red button or ⌘W, and the app quits, instead of staying open in
  the Dock. It quits the normal way, so you are still asked to save, and Cancel keeps it open. Windows that are minimised, hidden or on
  another desktop count as open. An app that plays sound or is in a call stays, and so do the apps you list (Claude and Docker to
  begin with, which work without a window), Finder, and apps that live in the menu bar. It can also wait 5 seconds or a minute: open a
  window again before that and the app stays. A mail or chat app that has quit brings no notifications: add it to the list if you
  want those. Quit Swift Quit or RedQuits first if you use them.
- **Mint Compress** (from Get apps): pick files or folders in Finder and press ⌃⌥Z. With nothing picked, the same
  shortcut shows a window to drop files on. The first time, macOS asks if Mint may look at Finder.
  - **Zip** opens on every computer. **7z** is the smallest: often a third smaller than a zip for a folder of code or documents, less for a
    single file, and far smaller when the same things are in it many times. Settings can also offer tar.gz and tar.xz.
  - **Photos and videos** are packed tight already, so no archive makes them much smaller. **Lighter photos and videos** puts copies with
    less detail in the archive: JPEG and HEIC photos (at most 2560 pixels on the long side) and MOV and MP4 videos (1080p). Small ones, videos that are
    light already and videos with several sound tracks go in as they are. Your own files are never changed.
  - **A password** goes on a zip (AES-256). Windows' Explorer and some other apps can't open such a zip; 7-Zip, Keka and Mint Compress do.
    The names of the files can be read without the password. It is never saved, so don't lose it.
  - **In parts:** pieces of 10 MB to 4 GB, named .001, .002 and so on. Whoever gets them needs 7-Zip, Keka or Mint Compress: put them in one
    folder and open the first.
  - **Opening:** pick a zip, 7z, rar, tar, gz, bz2, xz, cab or lha and press the same shortcut. It opens beside the archive (or in Downloads, if
    you chose that or nothing can be saved there), in a folder of its own if more than one thing is in it, and never over something that is there. If one of
    several is broken, the others still open and it says which. A 7z or rar with a password can't be opened yet, and double-clicking an archive
    in Finder still uses the app you had for it.
  - It leaves out hidden files that only a Mac uses (.DS_Store), unless you turn that off. Finder's tags and comments, and the second part some
    very old files have, don't go along in an archive.
  - Compressed files can go to the Trash by themselves (off at first): only after the archive was read back, every file in it is the same, and
    nothing changed meanwhile. With lighter copies in it, your files stay.
- **Mint Video** (from Get apps): pick videos in Finder, or a folder of them, and press ⌃⌥X. With nothing picked, the same shortcut shows a window to
  drop them on. The first time, click **Get the engine**: HandBrake's own free program is fetched once from its page on GitHub (40 MB). It is for videos and the sound in them; for music, pictures and documents use Mint's File actions (⌃⌥F).
  - **Four choices:** **Plays anywhere** (MP4, H.264, at most 1080p and 30 pictures a second), **Smallest** (H.265, up to 4K, for devices since about 2017), **Best picture** (big, and
    takes longer), and **To send**, which fits in 10, 25, 50 or 100 MB, or a size of your own. The next videos start with what you chose last.
  - **Look first:** the picture shows what will come out. Drag the white dot for another moment, and **See 6 seconds** plays a real sample (click it to stop), with
    a guess of the size. **As it is now** plays the same seconds of the old video.
  - **Only a part:** drag the ends of the line, or type the times.
  - **All settings** has seven pages: Picture (size, black edges, turn, borders), Clean up (noise, sharpness, stripes, HDR to normal), Video (kind, quality, speed, pictures
    a second), Sound (tracks, kind, louder), Subtitles (of the video, or .srt and .ass files: switched on, or drawn into the picture), Chapters, and File (MP4, MOV, MKV, WebM). **Presets**
    has all of HandBrake's and your own; presets you made in HandBrake can be brought over. **Use for all videos** copies the settings to the others; the part, the turn and which tracks go in stay each video's own.
  - The new video is saved beside the old one with "(converted)" in its name if it needs one, never over a file that is there. When nothing can be saved there (a DVD, a locked folder), it goes to Movies. Closing the window doesn't stop the work.
    Pause and Stop are at the bottom. The Mac stays awake until all are done.
  - **In its settings:** where new videos go, how many at a time, whether other apps go first (on), the old video to the Trash (off; only after the new one was
    read back, is as long as the old one and has all of its sound tracks and subtitles), and sleep when all is done.
  - Bought DVDs and films from shops are locked against copying: those can't be read. The engine takes about 45 MB; **Remove** on the app's page takes it away.
- **Mint Studio** (from Get apps): records your screen, and edits videos, pictures and sound. Press ⌃⌥O to record; for its window, click **Open** on the app's
  page or say "open Mint Studio".
  - **Record:** ⌃⌥O shows a small bar. Choose the whole screen, a window or an area, and whether your microphone, your face and the Mac's sound are recorded. The same keys
    stop it. You can pause, or throw it away and start again. The first time, macOS asks for the camera, if you want your face in it.
  - **It is edited already when it opens:** it zooms in where you clicked and typed, the pointer moves smoothly and a little larger, clicks show, and your voice has less noise.
    All of that can be changed or switched off. **Make it good** does what is still missing: cuts the pauses, evens the sound, adds captions if you want.
  - **Quick jobs:** in the window, click one of twelve (eleven before macOS 26) and pick a file, or drop a file anywhere: remove background, add captions, clean the sound, cut the pauses, crop, make it tall, make a GIF, hide
    something, pretty screenshot, take out the sound, faster or slower, join videos. In Finder, pick files and use **Open what is picked in Finder** (give it a shortcut in its settings).
  - **The editor:** the buttons at the side open Cut, Frame (shape, background), Zoom, Pointer, Camera, Cut out, Words (captions), Sound, Add (text, arrows, spotlight, hiding) and Colour. Below is the
    video as a strip: drag the ends of a piece to shorten it, drag it to move it. **Space** plays, **S** splits, **Z** adds a zoom, **T** a text, Delete removes, ⌘Z takes back.
  - **Cut by words:** with captions made, pick words in the text and press Delete: that part of the video goes. "Cut every um" does it for all of them. This needs macOS 26 or later;
    macOS may fetch Apple's speech model for your language once, the first time.
  - **Save** (⌘E): video (MP4, up to 4K), GIF, a picture, only the sound, or the captions as .srt. A video without a background can be saved see-through, for Keynote or Final Cut.
  - **Your files stay as they are.** Projects are kept in Movies ▸ Mint Studio, also when you remove the app. What you type is never recorded; only shortcuts such as ⌘S can be shown,
    if you want. Nothing is sent anywhere.
  - The window uses memory only while it is open. It is not for joining an hour of film with ten tracks: iMovie or DaVinci Resolve do that. To make a video smaller or play elsewhere, use Mint Video.
- **Mint Drops** (from Get apps): copy two things within a minute (a screenshot is one too) and a small mint drop hangs at the top of the
  screen, until the second of them is forgotten. One copy alone brings no drop; ⌃⌥B shows it all the same. The number on the drop is how
  many things are there. Click it for the last two minutes (1, 5 or 10 in its settings): texts, links, colours, pictures, files and screenshots.
  - **Click one** and it is pasted where you were typing. **For several**, click the circle on each (or ⇧-click), then Paste: they go in
    in the order of their numbers. Texts are pasted together, one below the other; pictures go one by one. If you go to another app
    meanwhile, it stops.
  - **⌃⌥B** opens it for the keyboard: 1 to 9 paste, the arrows move, Space picks, ⌘A picks all, Return pastes, Esc closes.
  - The list closes by itself when the first thing on it is due to be forgotten (up to a minute later while you use it), and when the
    screen locks.
  - **Drag the drop** to where you like it. Right-click it to forget everything at once, or for its settings.
  - **Screenshots** that macOS saves as a file show when the small preview in the corner is gone; ⌃⇧⌘4 (to the clipboard) shows at once.
    macOS may ask once if Mint may look at the folder they go to, usually the Desktop.
  - **Not shown:** what a password app marks as hidden, and what comes from your iPhone's clipboard. Other things that look like a
    password, key or card number show as dots. It is all in memory: nothing is saved. Mint Clipboard (⌃⌥V) is the one that remembers.
- **Mint Clean** (from Get apps): frees up storage and memory. You see everything before it goes, it goes to the Trash, and **Put it back** undoes it.
  - **Clean up:** caches, logs, installers in Downloads older than a week, developer downloads (npm, Homebrew, Xcode builds...) and iPhone
    backups. Ticked is only what comes back by itself. Apps that are open aren't ticked: quit them first. **Free the space now** then deletes what it
    just put into the Trash, and nothing else that is in there. Prefer that caches and logs are deleted at once? Choose it on its page.
  - **Storage:** every folder by its size (click to go in), your biggest files, and copies: files that are the same to the last byte. One of each always stays.
  - **Apps:** tick apps to uninstall them with their settings, caches and data. **Left behind** lists files of apps that are long gone. Drag an app to the Trash
    yourself, and Mint offers its files too (can be switched off).
  - **Memory:** which apps hold how much. Those you haven't used for three hours (your choice) can be quit with one click, as with ⌘Q; an app with
    unsaved work asks first. An app that plays, listens or is in front is never offered.
  - **Put back:** everything Mint Clean put into the Trash and that is still there, each with **Put it back**. If something new has the name of your file or folder by now, the old one comes back next to it, as "Trip (put back)"; an app's data waits in the Trash until its place is free. It is there after you close the window or start the Mac again, too. What macOS asked your password for you take out of the Trash yourself.
  - **Quick:** ⌃⌥L cleans up, ⌃⌥Q frees memory, in a small panel at the top. You can change both, add your own for the others, and put them on
    your notch: the widget **Room on your Mac** shows how much storage is free and how much memory is in use, with both buttons (Mint after 1.12).
  - **Look:** Mint, Sky, Soap bubble, Sunset or Rose, dark, light or as your Mac.
  - For everything on your disk, switch on Hey Mint in System Settings ▸ Privacy & Security ▸ Full Disk Access. Without it, what some apps keep for
    themselves is left out.
- **Mint Shots** (from Get apps): press ⌃⌥4 and the screen stands still. **Click a window** to take it, **drag** for a part, or click the desktop (or press
  Return) for the whole screen. Esc cancels, Shift makes a square, and holding Space moves the area. The bar at the bottom has more: **Picture**, **Copy text**,
  **Long page** and **Record** (keys 1 to 4).
  - **Straight there:** ⌃⌥3 takes the whole screen, ⌃⌥2 copies text (and what a QR code says), ⌃⌥5 records, and stops. The shortcuts for a long page and for the same area again are yours to set.
  - **Afterwards** the picture is copied, and saved where your Mac saves its own screenshots. A small card in the corner lets you mark it up, hide private things, copy it,
    pin it on top of your windows, show it in Finder or throw it away; or drag it into any app. It goes after 10 seconds, but not while the pointer is on it.
  - **Mark up:** arrow, box, pen, marker, text, numbers, hide and crop, seven colours and three sizes, and a soft background. Click something you drew to move or change it; ⌘Z takes
    back any step. **Done** saves into the same file. Until the card has gone you can open it again and change everything.
  - **Hide private things** looks for e-mail addresses, phone, card and bank numbers, passwords and keys (also QR codes with a password or a second-factor secret in them), and paints over them: not a blur, so nothing can be brought back in
    the picture you share. It can miss some, so look it over. (After Mint Shots was installed or updated, macOS gets its text reader ready once, in the background. Until then the first look can take a minute.) The picture as it was before stays in your clipboard history if Mint Clipboard is on.
  - **Long page:** choose the part that scrolls, then scroll down slowly, or click **Scroll for me** (needs Accessibility). Click **Done** at the end. If it went too fast it says so: scroll back a little.
    Scroll down only; a page whose whole content moves by itself can't be joined, and rows that all look alike can be too few to go by: then it says so. An empty stretch higher than the part you chose can come out shorter.
  - **Record** makes an MP4 with the Mac's sound (not your voice), up to two hours. If the disk fills up it stops, and what was recorded until then is saved. **GIF** on its card makes one of up to 90 seconds.
  - **Rather ⇧⌘4?** In System Settings ▸ Keyboard ▸ Keyboard Shortcuts ▸ Screenshots, switch the Mac's own off, then record it on the Mint Shots page. The **Open** button there takes you.
  - By voice: "take a screenshot with Mint Shots", "copy text from the screen", "hide the private things in my last screenshot".
- **Mint Touch** (from Get apps): the edges and corners of the trackpad, and the frame of your screen, do what you choose. Its window opens the
  first time; later it is under **Edges, corners and taps** on the app's page.
  - **Slide along an edge:** the right one is the volume and the bottom one the brightness. Any edge can also be the keyboard light, the next or last
    track, or another desktop. Rest the finger on the edge for half a second, feel the small tick, then slide: a touch in passing changes nothing.
    **Rest the finger before a slide** in its settings makes that a moment, a second, or nothing at all. Pointing and scrolling stay as they are, and
    the pointer waits where it was. The level shows low in the middle of the screen.
  - **Tap a corner twice**, lightly, without pressing down. The top right one turns the sound off or on. A single tap there still clicks, a moment later than usual.
  - **Tap the frame of the screen**, beside the picture, on the left, the top or the right: twice, or once if you choose something for it.
    The Mac feels it with its motion sensor (M2 or later), so it has to learn your taps first: **Teach it my taps**, eight on each side and then 15 seconds
    of using the Mac as you always do, without tapping the frame. It says how many it can tell apart; **Add taps** makes it better. Tap with a fingertip, and never on the screen itself.
  - **What a tap can do:** open an app, a web page (in your usual browser, or **Only in** one you choose under its address, Brave for example; in Safari, Chrome, Edge, Brave and Vivaldi, a tab that has it open comes to the front), a file or folder, press keys, run a shortcut from
    Shortcuts, play or pause, next or last track, sound off or on, Mission Control, the desktop, lock the Mac, or take a screenshot.
  - **Try it:** the window shows your fingers and what it understood. With **Only show it, do nothing** ticked, nothing happens.
  - **In its settings:** how wide an edge is, the small tick under your finger, the level on the screen, how hard a tap has to be, and apps in which it does nothing.
  - The sensor is only on once you taught it, and off while the Mac is locked or asleep, or its lid is shut. The first web page may make macOS ask if Mint may look at your browser's tabs.
- **Mint Sketch** (from Get apps): draw and write on any picture or video, to explain something before you send it.
  - **The Edit button.** Paste a picture or a video in a chat, a mail or a website, or drop a file there, and **Edit** shows in the picture's top right corner. Click it, draw, press
    Return: the sketch takes the place of the picture. Where an app or a website asks you to choose a file, click a picture in that window and **Edit** shows above it; Return
    saves your sketch beside the picture and picks it there. If Mint can't see where the picture is, the button is in the corner of the window for a few seconds. If the app
    doesn't let the old picture go, or there are several and Mint isn't sure which one is meant, both are there, and Mint says so: take the old one out before you send. If the old
    picture isn't there any more, or this looks like another chat, nothing is pasted by itself: your sketch is copied, so press ⌘V where you want it.
  - It needs the Accessibility permission. It doesn't show in Finder, in Terminal and in apps for editing pictures. In its settings: off, or not in the apps you choose.
  - **⌃⌥P** opens what you just copied, a screenshot you just took, or the files picked in Finder. A screenshot that macOS saves as a file is there when its small
    preview in the corner is gone. **⌃⌥A** takes a picture of a part of the screen (Space: a window) and opens that. With nothing to open, a small window
    shows your last screenshots and takes files dropped on it.
  - **Tools**, each with a key: move (V), pen (P; hold still at the end and it becomes a straight line, a circle or a box), highlighter (H), arrow (A; pull its middle to bend
    it), line (L), box (R), circle (O), text (T; ⇧⏎ for a new line), numbers that count themselves (N), emoji (E), hide (B), spotlight (S), magnifier (M) and crop (C). 1 to 6 are the
    colours, ⇧ keeps things straight, ⌘Z takes back, ⌘D makes a twin, ⌘+ goes closer. Click something you drew to change it.
  - **Hide:** blur or black. **Find private details** reads the picture on your Mac and hides email addresses, phone, card and account numbers, passwords and keys;
    **Find faces** does it with faces. It can miss something, so look before you send. For real secrets use black.
  - **Then:** Return pastes it in the app you were in, whose name is on the button; ⌘C copies it, ⌘S saves a new file, and **Drag** takes it anywhere. The file you opened is never
    changed. The button in the corner copies the words in the picture.
  - **Videos** (MOV, MP4, M4V): stop where you want to say something and draw. A mark shows for 4 seconds, or as long as you choose; pull its bar under the video to move it.
    **Stop the video meanwhile** makes the video stand still while the mark shows. What you hide is hidden from beginning to end, but it doesn't follow things that move.
    Pull the green ends to cut the video. Space plays it with your marks. The new video is an MP4, at most 3840 pixels wide or high.
  - **In its settings:** the shortcuts, where new files go, and whether the window closes after Copy. macOS asks for Screen Recording for ⌃⌥A, and Accessibility for pasting.
- **Mint Sound** (from Get apps; macOS 14.4 or later): a volume of its own for every app. Click the sliders in the menu bar, or press ⌃⌥M.
  - **Drag an app's slider.** The mark is 100 %, its own volume; past it the app is louder than it can be by itself, up to 150 %. Double-click goes back to
    100 % (on the same speakers). The speaker beside it makes only that app silent. On top is the Mac's own volume, and a click on its name changes where the Mac plays.
  - **Boost** (under the Mac's slider) makes everything louder than the Mac's own volume allows, for a video or a call that is too quiet: 150, 200, 300 or
    400 %. Only what plays on the Mac's output gets it, not an app you sent to other headphones. Your usual slider still ends at 100 %. The sign in the menu bar is orange meanwhile. It ends by itself when the Mac plays on something else, such as your headphones, and
    after ten quiet minutes (that part can be switched off on its page). What is at its loudest already gains little. FaceTime's calls and Mint's own voice stay as
    they are. By voice: "boost the Mac to 200", "boost off"; a shortcut is on its page, without keys until you choose some.
  - **The first time**, macOS asks whether Mint may record system audio. That is its name for changing an app's sound: nothing is recorded. While an
    app with another volume plays, macOS shows its purple dot in the menu bar; at 100 % on the Mac's own output and without Boost there is none.
  - **Add an app or website** (at the bottom) puts Slack, Google Meet, YouTube or an address you type in the list before they make a sound. A website counts while it plays in
    Chrome, Brave, Edge or Safari, and macOS asks once if Mint may see that browser's tabs. A browser makes one sound of all its tabs, so meanwhile the
    others have that volume too.
  - **Mint's voice** is the first row. Its slider is the same as **How loud** in Settings ▸ Voice ▸ Speaking, and silent is the same as switching off **Spoken
    replies** there. Don't want it in the list? **…** ▸ **Remove from the list**; **Add an app or website** brings it back.
  - **…** beside an app: play it on other speakers or headphones than the rest, keep it in the list, or take it out.
  - **During a call** (its page in Settings, off until you switch it on): the other apps get quieter, and come back when the call ends.
  - **Shortcuts** for the app in front (quieter, louder, silent) are on its page, without keys until you choose some. By voice: "set Spotify to 30", "mute Chrome".
  - **What it can't:** FaceTime calls keep their volume, macOS plays those itself. On a Multi-Output Device macOS can't change one app alone. Screen recorders
    hear an app twice while its volume isn't 100 %, so set it back before you record the screen with sound (Mint's meeting recorder is fine).
- **Mint Keyboard** (from Get apps; macOS 14.2 or later): your typing sounds like a mechanical keyboard, in every app. Its window opens the first time; later with
  **Open** on its page, from the notch's widget, or as a Mac app. ⌃⌥Y turns the sounds on and off.
  - **Keyboards:** 14 of them, and ten things that never were one (typewriter, bubbles, raindrops, woodblocks, marimba, music box, felt piano, glasses, arcade, drum machine). A click
    chooses one and plays it. The drawn keyboard moves as you type, and its keys can be clicked.
  - **Build:** switch, keycaps, plate, case, foam, oil, tone and room. Click a layer of the drawing, or the names beside it. A keyboard that came with the app stays as it is:
    a change of its sound makes a copy, "My Thock". New colours don't need one. **Surprise me** puts one together by chance. ⌘Z takes anything back while the window is open.
  - **Keys:** click a key, then choose what it does: one of 12 sounds, the sound of another keyboard, or a sound file of yours (you can drop it on the window). Pitch and loudness too. It
    stays when you change the keyboard; a small dot shows which keys have one.
  - **Sound packs:** a .zip or folder made for Mechvibes, dropped on the window or with **Add a sound pack**. Packs with .ogg sounds need a macOS that can play those.
  - **When it is silent:** while an app uses the microphone; in apps you choose; everywhere but in headphones, if you like. Keys that Mint or another program presses make no sound. In
    password fields macOS tells no app about keys, so there it is silent too.
  - **By voice:** "set the keyboard to marimba", "keyboard louder", "keyboard sounds off".
- **Mint Ports** (from Get apps; macOS 14.2 or later): what is running on your Mac, and a Stop button. Click its sign in the menu bar, press ⌃⌥N, or ask Mint what is on port 3000.
  - **Ports:** every server and database that waits for connections, named by its project, such as "shop / web", with its ports, processor (100 % is one core), memory and how long it runs. Click one for everything else: since when, who started it, its folder, how many are connected, and whether other devices in your network can reach it. Type a port into the search to see who has it, or that it is free.
  - **Stop** asks first, then ends it the polite way. If it doesn't end, **End it at once** is there; what it hasn't saved is lost then. If something starts it again, or another program still has one of its ports, you see what, and can stop that too.
  - **Docker:** all containers by project (and Kubernetes pods that run in Docker), with Start, Stop, Restart and the live log.
  - **VMs:** virtual machines on this Mac, and the servers in your `~/.ssh/config`. **How is it doing?** shows a server's load, memory and disk; **Connect** opens it in the Terminal. **Add a server** writes it into that file.
  - What belongs to macOS is behind **Show macOS's own** and has a lock: stopping it could take something from your Mac. AirPlay, for example, has ports 5000 and 7000; the line says where to switch it off.
  - Programs of other users may not show, since newer macOS keeps them to itself. Its sign in the menu bar can be switched off on its page.
- **Mint Face ID** (from Get apps): unlocks your Mac when it sees you and you blink. Its window opens the first time; later it is under
  **Faces and password** on the app's page.
  - **Set up:** enter your Mac's password once (macOS has no other way in, so Mint Face ID types it for you), then add your face: macOS asks
    once if Mint Face ID may use the camera (as long as it may not, there is **Allow** on top of its window, and beside **Camera** on its page); look straight ahead and move your head in a circle, about 15 seconds. **Try it** looks as
    on the lock screen and unlocks nothing. Add other people the same way; macOS asks for you first.
  - **Use:** wake your Mac, or press a key on the lock screen, look at it and blink. A small line at the top says what it is waiting
    for. Typing your password or Touch ID work as always, and Mint Face ID stops looking when you type.
  - **After each start** macOS asks for Touch ID or your password once: only then can this Mac open the file with your faces.
  - **It wants your password** after five looks at strangers (a picture of you counts twice), after eight in which it saw a face and couldn't
    be sure, after three days with only your face, and when you say so: "Lock, and want my password next time" can have a shortcut.
  - **You changed your Mac's password?** Enter the new one under **Change**. If your Mac or Mint was started again before that, it asks for your
    faces again too, so that nobody can slip in one of their own.
  - **Another camera** than the Mac's own works once you added a look with it.
  - **Not seen well?** More light helps; **Add a look** teaches it glasses, a beard or another light. Without **Wait for a blink** it is a
    little faster, and much easier to fool with a photo: macOS asks for you before it is switched off.
  - **How safe is it?** Good against strangers (none of 583,535 tries with other faces got in) and against photos and screens. A Mac's
    camera can't see depth as an iPhone does: a very good mask, or someone who looks much like you, may get in. Touch ID is safer. What was
    measured is in [Models/README.md](../mint-apps/face/Models/README.md).
  - Quit Glance first if you use it, or both will type.
- **Hidden files:** Finder reads this only when it starts, so Mint asks Finder to quit and opens it again with the same
  folders (about a second). While Finder is copying it refuses to quit; Mint then changes nothing and says so. If
  Mint may not ask Finder which folders are open, it says they weren't opened again.
- **The first time**, macOS may ask to let Hey Mint control System Events (Dock, menu bar) or Finder (file
  extensions, and the folders to open again). Bluetooth is not offered: macOS doesn't let Mint switch it.
- **Keep awake** lasts until its time is up, you switch it off, you quit Mint, or the Mac restarts. When Mint itself restarts
  (an update, a crash, *Restart Mint*), it goes on. Meanwhile Mint does not unload
  (that would end it), but a downloaded update still goes in while nobody is at the Mac.
- **Do Not Disturb:** macOS has no command or API for Focus, and on macOS 27 Control Center's menu
  bar icon has no accessible name. The first time you ask, Mint builds two one-action shortcuts ("Set
  Focus" on / off), signs them with `shortcuts sign` and opens them in Shortcuts: click **Add
  Shortcut** once for each, then ask again. From then on it is instant.
- **Screen recordings:** `MintScreen` (ScreenCaptureKit, H.264 .mp4) leaves Mint's orb out of the
  video. "Stop recording" while a meeting is being recorded too: Mint asks which, if it is unclear.
- **Instant:** "show the desktop", "mission control", "keep the Mac awake", "snap this window to the
  left/right", "maximise", "full screen", "record my screen" and "stop screen recording" run the moment
  you stop talking.

### Documents and video editing

| Say | Tool |
|---|---|
| "OCR this and copy it", "copy the text from this image / PDF" | `ocr_copy` (Vision on the Mac, scanned PDFs too; tables with tabs) |
| "make an Excel of this table / of the data in this PDF" | `data_to_sheet` (Gemini reads the tables; openpyxl writes a clean .xlsx in Spreadsheets) |
| "convert this English PDF to a Hindi Word doc" | `convert_document` (headings, lists, tables kept; docx written directly, PDF via headless Chrome in its own profile) |
| "cut the first 10 s", "vertical for Reels", "add captions", "remove silences", "compress under 25 MB" | `edit_video` (Gemini plans from a fixed list of safe operations; ffmpeg renders beside the original; QA of length, size, sound, captions) |

### Shortcuts, dictation and dropping things on Mint

| Key / action | What happens |
|---|---|
| ⌃⌥Space (`shortcuts.talk`) | Mint wakes and listens, no wake word |
| Hold fn (`shortcuts.dictate`) | Dictation: talk, let go, clean text is pasted at the cursor; tap twice for hands-free, once more to finish; ✕ on the island throws it away |
| `shortcuts.dictate_toggle` (unset) | hands-free dictation start/stop on a key combination |
| ⌘J (`shortcuts.toggle`) | open or close the chat |
| Drag a file / files / folder / text | the island shows "Drop here for Mint"; dropped, a card offers actions for that kind of thing (PDF, image, video, audio, sheet, folder, text) or "Tell Mint what to do" |

- **Settings ▸ Shortcuts:** click a shortcut and press the keys (Esc cancels); dictation also takes one
  modifier on its own (Right ⌥/⌘/⌃/⇧, fn). A hold of that key with any other key pressed is typing, not
  dictation. `mint/core/hotkeys.py` (Carbon press+release; `ModifierHold` for single modifiers).
- **fn as the dictation key:** if macOS gives the 🌐 key another job (Settings ▸ Keyboard ▸ "Press 🌐 key to" not Do Nothing, or
  the Dictation shortcut "Press 🌐 twice"), Mint asks "Let Mint set the 🌐 key for dictation?" (`mint/ui/fn_offer.py`): in the
  welcome window, when Lite starts or Accessibility is granted, and when the emoji picker opens after an fn tap. Yes writes
  `AppleFnUsageType 0` (and turns the fn Dictation shortcut off) and runs `activateSettings -u`. The answer is kept in
  `settings.json` (`fn_offer`): "Not now" is not asked again, except when the problem happens again (at most daily).
  Settings ▸ Mint apps ▸ Dictation keeps a Fix it button.
- **Settings ▸ Mint apps ▸ Dictation ▸ Recent dictations / See all:** each dictation is the date, a small grey line with how
  long it was, the model and the time it took, and the text across the full width (cut after three lines; hover for
  all of it). Small icons copy it (a green check says it did), transcribe it again from its recording, or delete it.
- **Dictation** (`mint/voice/dictation.py`): the session's own microphone feed (echo-cancelled; Mint does not
  hear or answer while dictating; a separate microphone stream if Mint lent the mic to a call). With the speech
  model in use downloaded and Settings ▸ Mint apps ▸ Dictation ▸ Written down by set to On this Mac, or to Automatic if that model knows
  your language, it is written down on this Mac and nothing is sent (Also clean it up with AI sends the text, not your voice). With Gemini chosen, or on
  Automatic when that model isn't downloaded, fails or doesn't know your language, your voice goes to Gemini (On this
  Mac never sends it: it says it failed): two quick
  Gemini Flash Lite steps (word for word from audio, then tidied as text: punctuation, fillers dropped,
  self-corrections applied, lists, the app's style, Hindi/English/Hinglish script), ~3 s; pasted with the
  clipboard put back; the last 50 kept in `dictations.jsonl` ("paste my last dictation"). You can dictate again while the
  last one is still being written: they are pasted in order. If you are in another app by then, the earlier one stays on
  the clipboard, with a notification.
- **Dropping:** `island.DropScene`; the drag pasteboard is watched while the mouse is down.

### Answers as cards, and translation in place

- `show_card` (`mint/tools/cards.py`): the island shows a count as a big number or a short list (files with their
  own icons and click-to-open, emails, events, results). The automations and trackers lists show theirs.
- `draw_card` (`mint/tools/drawn.py`): when a picture explains it better, Mint draws a hand-drawn card while it
  talks, like a whiteboard sketch - for any subject, not only apps: "explain distance, speed and time" (Distance =
  Speed × Time and the formula triangle), "how does HTTPS work?" (Browser and Server, the handshake's messages one
  under another), "explain a frog's life cycle" (round in a circle), "where do I click to share this?" (a sketched
  window, the button ringed, an arrow pointing at it), "what's left on the release?" (a checklist with a progress
  bar). Boxes lay themselves out from their arrows: a chain reads left to right, arrows that go round make a cycle,
  one box branching makes a tree, two or three boxes with messages back and forth make a sequence; arrows bend round
  boxes they don't join and their words go where nothing else is. A bigger topic is a short series of cards, drawn
  one after another as Mint talks; what doesn't fit one card moves on to the next, and a drawing asked for while
  the last one is still being said follows it. The instructions ask for one draw_card call, not a step-by-step plan,
  for drawing or explaining. Each step of the drawing is timed
  to the line Mint says for it (about 15 characters a second); with Reduce Motion on, each card shows finished. Cards
  open in the middle of the screen you are on, drawn larger to be read (never under the menu bar or the notch); up
  to three stay open, side by side or cascaded (a fourth closes the oldest). Drag a card anywhere by its body; a
  click only brings it to the front, and the small x that shows while the pointer is on it closes it (a click to
  close would throw a card away on every missed drag). A card stays a few seconds after Mint has finished, longer
  while the pointer is on it. Pieces: box, arrow (with words), formula, triangle, numbered, check, note, window,
  button, ring, underline, group; anything else the model sends is left out. Fonts: the hand fonts that ship with
  macOS (Noteworthy, then Chalkboard SE).
- `translate_screen` now writes translations over the original: Vision finds each line's box, Gemini
  groups and translates by line number, the background and text colours are sampled from the screenshot,
  and `marks.cover` paints the cover and fits the text (never under ~80% of the original size; the cover
  grows instead).

### "Let me know when it's done" (trackers)

| Say | What Mint watches |
|---|---|
| "let me know when this download finishes" | the browser's partial file in Downloads/Desktop (`.crdownload` Chrome/Brave/Edge/Arc, `.download` Safari with its %, `.part` Firefox); size and speed as progress; gone with no file = cancelled |
| "tell me when the Task auditor Claude session is done" | the session's transcript in `~/.claude/projects` (last assistant step `end_turn`); also "needs you" when a tool call waits for approval; an idle session is reported when it next finishes |
| "ping me when the build finishes" | the Terminal / iTerm tab's tty: done when only the shell is in the foreground; the tab's last lines come with the report |
| "let me know when the upload is complete" | the app's window: progress bars (Accessibility), percentages in its text, and Gemini Flash Lite checking a small picture of the window against the goal (when it changes, at most every 12 s, else every 45 s) |
| "tell me when report.pdf has exported" | the file exists and stopped growing |
| "what are you tracking?" / "stop tracking the download" | `track action=list` / `stop` |

- **Telling you:** Mint says it (waking if asleep), a macOS notification, and the island ("Downloaded ·
  file", "Claude is done · session"; click to open).
- **Lasting:** up to 12 hours, saved in `trackers.json` and resumed after a restart; "stop" does not end
  them; Mint stays loaded while one runs.
- **Code:** `mint/tools/trackers.py` (`track` tool). Claude hooks were not used: they would need edits to your
  `~/.claude/settings.json`; the transcript needs nothing.

### Power tools for everyday work

| Say | What happens |
|---|---|
| "make this more formal", "fix the grammar", "turn this into bullets", "translate this to Hindi" | `edit_selection` rewrites the selected text in any app and replaces it in place; "undo that" or ⌘Z brings it back |
| "put all the invoices in Downloads into a spreadsheet" | `make_spreadsheet` reads every file, including scans and photos of receipts, and saves an .xlsx with one row per document |
| "clean up my Downloads", "sort my Desktop by project" | `tidy` plans first (nothing moves), asks, then moves; "undo that" puts everything back; Desktop icons are moved by Finder's own positions and put back exactly |
| "volume 30", "next song", "pause", "mute", "lock the screen" | runs the moment you stop talking (`mint/app/instant.py`) |
| "scroll down", "a little more", "again", "open Safari"; in a browser "next tab", "new tab", "reopen the closed tab", "go back", "reload", "zoom in" | the same |
| "save everything in my Dropbox from now on" | `set_preference storage_folder` |

- **Editing selected text** (`mint/tools/rewrite.py`).
  - Gemini Flash Lite is told which app and window the text is in, so an email stays an email and a
    chat message stays short.
  - Names, numbers and links are kept exactly.
  - A selection that looks like a password, key or card number is refused.
- **Spreadsheets** (`mint/tools/sheets.py`).
  - Columns: when you don't name them, they are chosen from the first files (invoices get Vendor,
    Invoice Number, Date, Due Date, Total, Currency).
  - Values: numbers stay numbers and dates stay dates, and a source-file column is added.
  - Big folders: more than six files are processed in the background, and a message says when the
    sheet is ready.
- **Tidying** (`mint/tools/tidy.py`).
  - Groups: by kind (Documents, Images, Screenshots, Installers, Archives…) or by topic when it's
    clear (Invoices & Receipts, Statements, Tickets & Travel), or however you ask.
  - Renames: only names that say nothing ("document (3).pdf") are changed, from the file's own text.
  - Duplicates: exact duplicates go to a Duplicates folder. Nothing is ever deleted and nothing is
    overwritten.
  - Undo: every move is journaled in `~/Library/Application Support/Mint/tidy/`.
  - **Desktop icons** (`tidy action=list_icons / move_icons / arrange`).
    - "Move these six app icons to the right, leave three" is done with Finder's own icon positions, not by
      dragging with the screen operator. `operate` refuses Desktop-icon jobs and points to `tidy`.
    - Before any change Mint saves every icon's place (`~/Library/Application Support/Mint/tidy/desktop/`, the
      last 12). "Put it back" or "undo that" restores them exactly (`tidy action=undo`), one change at a time,
      newest first. Mint never presses ⌘Z for this: it cannot undo Finder icon moves.
    - Finder's **snap to grid** pulls icons back to its grid as soon as they are placed. Mint switches it off while
      it places icons, turns it back on afterwards and says so ("each icon sits on the nearest grid spot"). An
      icon Finder still will not keep in place is named in a PARTIAL answer, never reported as moved.
    - Tests use a fake Finder; they never touch the real Desktop.
- **Honest "done"** (`mint/app/pending_work.py`).
  - Work that only starts (the screen operator, a background job) answers "STARTED, not finished". Mint says it is
    on it; the outcome is said only when the finish message arrives ("FINISHED" or "FAILED: ...").
  - If the voice model says "done" while work is still running, Mint tells it at once that this was not true.
  - The same when it says it sent, added, set, saved or deleted something and no call for the request shows that:
    it is told once to do it or say it is not done.
  - The screen operator ("Use apps by itself" in Settings ▸ General, off by default) works in the app the request
    names, in that app's own window, while the user keeps working: Accessibility presses and typing, Mint's
    background pointer, and the real pointer only when nothing else works (it goes back where the user had it).
    When a step needs the app in front and the user is busy, it waits for a pause, borrows the front for that step
    and gives it back; when the app is on another desktop or behind a full-screen app it asks first. A yes (or an
    answer) to its question continues the same run. Per-app rules: prefs `operator_apps` {"App": "never" | "ask"}.
    What worked is kept per app (control names only) in `~/Library/Application Support/Mint/operator-what-worked.json`.
    The notch shows the app and the plan step it is on.
    With only a Gemini key it works through one Gemini Live conversation kept open for the job, about a second a step.
    Before it says "done" it names what on the screen shows each part; "a new document" is never the one already open.
    It reads what each box holds and whether a control is ticked, selected or greyed out (never what is in a password
    box), can scroll to a control further down by its name, and looks closer when the window is small on a big screen.
  - **Repeating a screen job** (Settings ▸ General ▸ Repeating screen jobs, off by default). After a job ends with its
    result checked, Mint keeps its steps: the app, the action, the control's role and name, the menu command or keys.
    No positions, no pictures. What it typed is kept only as a blank that your own words filled.
    - "Do that again" (for half an hour, until Mint restarts), or the same request with other words in the blank
      ("add milk to my list", then "add eggs to my list"), replays the steps without a model.
    - Every other word must be the same. "Delete" for "archive", "Alexa" for "Alex", or an added "and…" takes the
      normal path. So does a blank filled with something much longer.
    - Before each step there must be exactly one enabled control of that name in the same window. A renamed or second
      control, a dialog, a different window, a switch already flipped or text already in the field: the usual model
      takes over, told what is done so that nothing is done twice. After two such misses the kept steps are dropped.
    - Approvals, per-app rules, "stop", the queue and your own typing work as for any screen job.
    - Never kept: a job that asked you anything, one in a window with a password field, one you changed half way, one
      that typed words you didn't say, and one that scrolled or dragged.
    - "What can you repeat?", "call that one morning list", "forget morning list", or the Forget buttons in Settings.
      Saying a name runs it (only jobs with nothing to fill in). The file is `operator-repeats.json` in
      `~/Library/Application Support/Mint/`, readable by you only, at most 40 jobs. "Forget conversation history"
      deletes it.
  - **Several requests:** one screen request runs at a time and up to six more wait their turn, each reported on its
    own. Say what should be different while one runs ("make it Thursday instead") and it is read before the next
    step (`operate action=change`); nothing starts over. Several paused requests can wait for an answer at once: when
    it isn't clear which one a "yes" is for, Mint asks.
  - **It gets ready while you speak:** with "Use apps by itself" on, the app you name starts behind your windows and the
    site you name is looked up before your sentence is over. Nothing is clicked, typed or shown until you have finished,
    and "don't", "later" or "wait" start nothing. Preference `start_early` (on).
  - **Your hands come first:** click, type or scroll in the app Mint is working in, and it holds still, goes on 2.5 seconds
    after your last touch and looks at what you changed first. In your other apps it works on behind you.
  - **Stop from any app:** press Escape twice quickly, or click Stop on the capsule. "Stop" by voice works as before; each
    also drops the requests that wait. While anything is running (screen work, a background job, speech), the menu bar
    menu starts with **Stop what I'm doing**, which ends all of it.
  - **Cards that stay:** "Needs you" holds a question from screen work or a background job until it is answered or 10
    minutes have passed (a job's: 15). Time the Mac sleeps or is locked doesn't count. It stays above recording, lesson
    and dictation views, and says when a recording is still on. "Couldn't finish" says what stopped it, the last thing
    done and what to do next, and offers Try again.
  - **Answer without voice:** click Yes or No, or **Type an answer** (also **Answer the question…** in the menu bar
    menu): type, then press Return; Esc closes and the question stays. Only a plain "yes" approves a step. The card says
    when you need the wake phrase first, or that the microphone is off.
  - **No answer means no.** A job that gets none does not send, delete or buy on a guess. When the guard's card runs out,
    a card says what was not done.
  - **Outcomes stay findable.** If you weren't looking, a quiet card shows how screen work or a job ended ("Done",
    "Stopped" with what had been done, "I stopped waiting" with Ask again). **Recent** in the menu bar menu lists the last
    ten (kept while Mint runs).
  - **One ask, once.** After five finished jobs (screen work or background jobs), the first at least three days ago, a card
    asks if you'd like to star Mint on GitHub. It holds back while a job runs and when Mint can tell you're in a call or
    recording, leaves by itself, and never comes back. The button only opens the page in your browser; Mint sends nothing.
  - **Try again and "carry on"** tell the new run what the earlier try already did, so nothing is sent or made twice.
  - **Changing your mind** also works while a question waits: the change goes to that request, which plans again. A change
    is never a yes. A correction to a background job reaches the screen part it is running.
  - **Undo:** what Mint did by clicking in an app can't be taken back by "undo that"; Mint says so, and does not undo
    something older in its place.
  - **Another desktop:** nothing can reach a window there from behind, and while you are in a full-screen app macOS opens new windows
    on another desktop. Mint asks before switching; a yes holds for 30 minutes, "stop" takes it back.
  - **Always yours:** Mint never answers a question from macOS itself (a permission, your password), and asks before it presses a switch
    under Privacy & Security or runs a terminal command that deletes files or changes the system. Buttons that delete, send or buy
    are known in 18 other languages.
  - **An approval names the real step** (the button, menu, keys or text, and the app), not the model's description.
  - **One more look before a click** (`mint/screen/stale.py`, about 10-25 ms): if the control moved, the click goes where
    it is now; if something else is there, nothing is clicked and the operator looks again.
  - **Background jobs use the screen operator too.** The job waits for its turn and for the real outcome, its questions come
    to you as the job's own, and only your answer approves a step. Waiting for you or for the screen isn't counted
    in the job's time. Before a job with several parts says it is finished, it checks each part against what its tools returned.
  - **Jobs cut off by a quit or an update** are offered again for a day (`jobs.json`, on this Mac only); nothing
    restarts by itself.
  - The operator always writes its steps: one INFO line per step in `~/Library/Logs/Mint/tools.log`
    (`operate:step N`, `operate:result`) and a `report.md` under `~/Library/Application Support/Mint/Operator/logs/`
    (the newest 30), with or without `report=true` (which also saves the screenshots).
- **Long reads** (`ask_apps`, `web_answer`).
  - Mint says one short line at once ("Reading Slack, about 20 seconds") and the notch shows each step.
  - If you press Stop and the answer still arrives, it is kept and shown on screen under "Here's what I found
    before you stopped"; nothing is read out.
  - Stop is worded plainly: "Stopped by you."
- **Instant commands.**
  - How they work: the live transcript is checked against a short, fixed list of whole sentences.
    If one matches and nothing more is said for 0.6 s, it runs locally.
  - No doubles: when the model's own call for the same tool arrives, it is answered "already done".
  - Not covered: longer requests ("pause the video in Chrome", "volume 30 and open Slack") go the
    usual way.
  - Sooner on a Mac with 16 GB of memory: with a dictation speech model downloaded, the words are read on the Mac
    itself, about a third of a second after the last one (`quick_commands` in `settings.json`: `true` = with less memory
    too, `false` = never).
  - "Open my calendar" and names like it are left to Gemini, which knows if you mean the one on the web; "open the
    Calendar app" is instant.
  - Off switch: "turn off instant commands".
- **Talking while Mint works.** Say something else while a lookup runs (weather, web, files, mail, your apps): it is
  answered, and the lookup's answer comes when it is ready.
- **See my screen while I talk** (Settings ▸ Permissions & Privacy, off by default). A picture of the window in front goes to
  Gemini as you begin to speak, if it has changed. Questions about the screen are answered about 0.7 s sooner; other
  answers can start a little later. Never password managers, private windows or apps on screen memory's
  "Never remember" list, nor while you are in a password box.
- **Mint storage** (Settings ▸ Storage & Privacy, or by voice).
  - Where: one folder, `~/Documents/Mint` unless you choose another.
  - Sub-folders: Documents, Meetings, Videos, Agents and Spreadsheets.
  - Existing files: files saved before a change stay where they are.

### Watching videos

`watch_video` understands a video in seconds without playing it. It works on a YouTube, X, Vimeo, Loom,
TikTok or Instagram link, a video or audio file, or "this video" (the video page in front, else the
video selected in Finder, else the newest screen recording on the Desktop or in Downloads or Movies).

| Say | What happens |
|---|---|
| "watch this and tell me what it's about" | a digest: what it is, 4-8 key moments with timestamps, the look and feel, and saves the transcript to `~/Documents/Mint/videos/` |
| "what did he say about pricing?" | answered from the saved transcript and keyframes, with timestamps (~5 s) |
| "show me the frame at 3:20" | that exact frame is sent to Mint to look at |
| "what's the aesthetic of this reel?" | the frames plus measured cuts per minute, brightness and main colours |
| "transcribe this recording" | the timestamped transcript file |

How it stays fast and cheap (`mint/tools/video.py`):

- **Speech.** The site's own captions when there are any (YouTube: instant, no tokens). Otherwise
  Gemini transcribes the audio in parallel two-minute pieces. The pieces start at exact offsets, so
  timestamps stay within seconds; one 5-minute piece drifted by 2 minutes in testing. When
  `parakeet-mlx` is installed, the audio is transcribed on the Mac instead.
- **Picture.** About 12 keyframes, chosen where the picture changes (scene cuts), laid out with their
  times on one contact sheet.
- **Cost.** A 15-minute talk comes to about 6k tokens, against about 180k for sending the video
  itself. In testing it took 13 s with captions and 50 s without.
- **Tools.** Frames come from AVFoundation and audio from `afconvert`, both part of macOS, so no
  ffmpeg is needed. `yt-dlp` fetches web videos. If a YouTube video can't be fetched, Gemini watches
  it from its address at low resolution.
- **Cache.** Everything is cached in `~/Library/Application Support/Mint/videos/`.
- **Sub-agents.** Sub-agents with web access have `watch_video` too, so Astra can use a talk or a
  demo as a source.

## 8. Long tasks across apps

- **Plans.** For three or more steps Mint calls `plan_task`. The orb shows a progress ring and
  "Step 2/5", each tool result reminds Mint what is next (`step_done`), and confetti plays at the
  end.
- **Tasks that last** (`mint/app/tasks.py`). Plans are saved in `tasks.json`, so they survive restarts,
  unloading and "stop":
  - **Checked steps.** `step_done` records what Mint checked (what the window, file or page showed),
    not just "done". A step that didn't happen is marked failed and retried another way.
  - **Sub-steps.** When a step turns out bigger than planned, it is split with
    `task action=add_steps under=3`, which gives 3.1, 3.2 and so on. A step whose sub-steps are all
    finished finishes by itself.
  - **Replanning.** `task action=replan` replaces the steps not done yet.
  - **Notes.** `task action=note` keeps facts later steps need, such as a path, a name or a price.
  - **Stop and continue.** "Stop" pauses the task instead of dropping it. Unfinished tasks are
    listed in every new session, and "where were we?" or "continue" resumes one: Mint gets the
    outline, what each finished step found, and the notes.
- **Automations** (`mint/tools/automations.py`, the `automation` tool). Things Mint does by itself:

  | Say | Trigger → action |
  |---|---|
  | "every weekday at 9, brief me on my calendar and unread mail" | daily at 09:00 on weekdays → Mint |
  | "every Friday at 5, have Astra write a brief on this week's AI news" | daily, Fri → a sub-agent |
  | "remind me to stretch every hour between 10 and 6" | every 60 min, 10:00-18:00 → a notification |
  | "when a PDF lands in Downloads, file it in Documents/Invoices" | a new `*.pdf` in the folder → Mint |
  | "10 minutes before any meeting, open its notes doc" | before calendar events → Mint |
  | "when I open Figma, turn on Do Not Disturb" | an app opens → Mint |
  | "tomorrow at 7, read me the news" | once → Mint |

  - **Managing them.** "What automations do I have?" lists them. They can also be paused, resumed,
    deleted or run now, by name.
  - **Safety.** An automation runs on its own, so it never sends, posts, buys or deletes. It prepares
    the draft or the list and tells you it's ready.
  - **Mint unloaded.** If Mint has unloaded to save memory, it writes the next due time to
    `automations-next` and Mint Ear starts it then.
  - **Missed runs.** A daily run missed while the Mac was asleep still runs within 3 hours;
    otherwise it is skipped and noted.
  - **Watchers.** While a folder or app watcher is on, Mint stays loaded.
- **All of it in one go (autopilot).** Ask for several things ("do all your tricks, then smile, then
  tell me the time", "show me all your emotions one by one", "open X, Y and Z") and Mint does them
  back to back, with no "next" from you. It is told to report once at the end. `mint/app/autopilot.py`
  backs this up: when a turn ends with the request half done, the session sends Mint a short note to
  carry on. Half done means one of these:
  - plan steps are left;
  - the request says *all / each / one by one* and Mint didn't report the work as finished;
  - fewer actions were taken than the things you listed;
  - Mint said "next I'll…" or asked "shall I continue?".

  It is not pushed after a question it has looked up and answered, an undo, a correction ("no, …"), a request for
  help ("how do I …"), or when it asked you to click, allow or sign in.

  The note waits for 2 s of quiet from Mint. It is never sent in these cases:
  - while something is still running (`wait_until_done`, a sub-agent);
  - right after a message was sent;
  - while a sub-agent's question waits for you;
  - after STOP;
  - after the last plan step;
  - if the previous note produced no action.

  At most 8 notes per request; "next" / "continue" from you keeps the same request going. The
  "[Loop warning]" for many calls in a row now applies only to searching tools (find_files, look,
  ui_act…), not to doing a list of things.
- **Waiting for apps.** `wait_until_done` watches a window until the text stops
  changing and no Stop button is left (ChatGPT answering, a page loading). Long
  waits return at once and Mint is told when the app is done.
- **Showing what was built.** `preview_site` serves a folder on
  `http://localhost:8000` (127.0.0.1 only), opens it, and checks status, title and
  missing files.
- **Sending safely.** Typing with `press_return` in a chat clicks its Send button
  and checks the message went; the same message is never sent twice within two
  minutes.

Example: *"Open ChatGPT, research honeybees with sources, give it to Codex to
build a one-page site, open it on localhost and check it."*

## 9. Skills: what Mint has learned

A skill is a short Markdown how-to in `skills/<category>/<name>.md` (in the app:
`~/Library/Application Support/Mint/skills`).

| Say | What happens |
|---|---|
| (nothing, it is automatic) | For each request Jev picks the one skill that fits from the real list, or none, in about a second; it is attached to the first action's result |
| "save how to do that as a skill" | `create_skill` (Jev files it into a category folder) |
| "next time use the sidebar", "update the ChatGPT skill: …" | `update_skill` |
| "what skills do you have?" | `list_skills` |
| "delete that skill" | `delete_skill` (moved to `skills/_archive`) |

**Mint learns by itself.** A task that took six or more steps, recovered from a
failure, or where you corrected it is written up as a skill (or merges into the
existing one) by a Flash model: only the steps that worked, generalised, with your
corrections as notes. Skills are ranked by results: new → learning → reliable (or
shaky). Shipped seeds cover ChatGPT (projects, chats, search), ZCode, Claude Code,
Codex, Slack channels, Google Docs, and what to do when a click does nothing.

Skills for one app are only used when the request is about that app: a general
web question does not pull in the "research in ChatGPT" skill (bench case).

## 10. Memory

One fact per block, in `memory/bank.json` (readable copy `memory/MEMORY.md`),
grouped: core, people, work, accounts, schedule, preferences, places, vocabulary,
misc.

| Say | Tool |
|---|---|
| "remember my manager is Meera" | `remember` (Jev files it and replaces a contradicting fact in one ~1 s call) |
| "make that a fixed memory" | `remember fixed=true`: always in the prompt |
| "my manager is now Rahul", "update my standup time" | `update_memory` |
| "who's my boss?" | `recall`: Jev checks every block in one request and returns only the relevant ones |
| "forget my old address" | `forget` |
| "what do you remember about me?" | `list_memories` |
| "what was my manager before?" | `recall`: a changed fact keeps what it used to say, and until when |
| "why did you say that?", "which memory did you use?" | `memory_used`: the facts looked up in this conversation, and the fixed ones; fix or forget a wrong one |
| "what did we do yesterday?", "when did I ask about flights?" | `recall_history` (the journal) |
| "what was that site you found last week?", "what did Astra find on Monday?" | `recall_history` |
| "remember what I work on" | `set_preference activity_timeline on` (the timeline, below) |
| "what was I working on yesterday afternoon?", "how long was I in Slack today?" | `recall_history` with the timeline |
| "remember what I see on screen" | `set_preference screen_memory on` (screen memory, below) |
| "is See my screen while I talk on?" / "turn off Little sounds" | `set_preference` (a Mint switch, by its name in Settings) |
| "what was that page I saw this morning about pricing?" | `screen_memory action=search` (query, when) |
| "what did I do today?" (on screen) | `screen_memory action=day` |
| "stop remembering", "stop remembering for 30 minutes", "resume screen memory" | `screen_memory action=pause` (minutes; a pause is only ever made longer) / `resume` |
| "forget the last hour", "forget today", "forget everything you saw" | `screen_memory action=forget span=hour / today / all` |
| "never remember Slack" | `screen_memory action=skip_app app=Slack` |

Only fixed memories and a group index go into the prompt; everything else is recalled on demand,
which keeps sessions small. Facts are also extracted automatically from conversation summaries.
Passwords, keys and card numbers are refused.

- **Without a TypeSafe key.** Filing a fact, spotting the older fact it replaces, and recall ("who's
  my boss?" finds "my manager is Rahul") all use one Gemini Flash Lite request each. With a key,
  Jev does them.
- **Dates.** A fact that says "tomorrow" or "this Friday" is saved with the day it was said.
- **Tidying, once a day.**
  - A background pass merges duplicate facts, drops ones whose date has passed ("dinner with Sam
    tomorrow", saved last week) and files `misc` facts into their group.
  - Every change goes to `memory/changes.jsonl` with the old text. Fixed memories are never touched.
- **The journal** (`mint/knowledge/journal.py`). `recall_history` answers questions about the past, with the
  day and time, from what Mint already keeps:
  - every turn of every conversation (`history.jsonl`);
  - the tasks, the automations' runs and the videos watched;
  - the activity timeline, when it's on.

  It narrows these to the days asked about ("yesterday", "last week", "on Monday", "20 sep", "3 days
  ago"). Longer spans are narrowed further to the entries that share the question's rarest words.
- **The activity timeline** (`mint/knowledge/timeline.py`, off until you turn it on).
  - What it records: while Mint runs, the app in front, its window title and the page address in a
    browser. Text only: never screenshots or typing.
  - What it skips: password managers and private windows, and nothing is recorded while the screen
    is locked or the Mac is idle.
  - Safari: Safari can't tell its private windows apart, so its pages are never recorded, only that
    Safari was in front.
  - Where it's kept: `timeline.jsonl`, on this Mac only, for 14 days. "Delete my timeline" erases it.
- **Screen memory** (`mint/knowledge/screen_memory.py`, off until you turn it on: Settings ▸ Permissions &
  Privacy ▸ Screen memory, or "remember what I see on screen"). Lets you ask "what was that page I saw this
  morning?".
  - What it keeps: the text of the window in front, with its app, title and (in a browser) page address, and a
    small picture of it. Read when something changes: you switch app, the window's title changes, you stop typing
    or scrolling, or you copy something; and once every 5 minutes at most while you work without any of these.
    Never a recording, never what you type key by key. The text comes from the app itself (Accessibility). A second
    switch, "Also read text from pictures" (off by default), lets it read apps that share almost no text from the
    window's picture on this Mac (Apple's text recognition), only when the picture changed; it keeps Mint about
    30 MB bigger once used. Page addresses are kept without what follows `?` or `#`.
  - What it skips: password fields (nothing at all while one is focused), password managers and Keychain Access,
    private and incognito windows (Safari can't say which windows are private, so no Safari page is kept; nor is any
    page of a browser Mint can't ask, such as Vivaldi or Chrome Canary), Mint itself, apps you list under "Never
    remember". Passwords, keys, card numbers and one-time codes are replaced by ••• (the words around them stay
    searchable; no picture is kept for those looks). A secret with no label or recognisable shape, or written in
    words, can still be kept: turn screen memory off or pause it while you handle such things.
  - Only you can turn it on, start it again after "stop remembering" ("resume screen memory"), let a skipped app
    back in ("stop skipping Slack") or make it forget more than the last hour: Mint does these only when your own
    words ask, never from a background job's text.
  - When it rests: in Low Power Mode, on battery below 20 %, when the Mac is hot, while the screen is locked or the
    display asleep, and while you said "stop remembering".
  - Where it's kept: `screen-memory/` in Mint's folder, on this Mac only. Text 14 days, pictures 2 days, at most
    300 MB in all. "Forget the last hour / today / everything" erases it (Settings has a button too).

**Chat housekeeping:** "summarise and compact the session" (a Flash summary, then
a fresh session from it), "clear the chat", "start a new session".

## 11. Sub-agents

Named background agents with their own colour, models and tools (`agents.json`):
**Astra** (research, sourced briefs), **Luna** (code, RL environments), **Sage**
(long documents), **Cody** (builds sites and apps with Claude Code or OpenAI Codex, your pick). They start on OpenAI's
GPT-6 Luna; you can give any agent other models, and make your own agents.

### Models, providers and backups (Settings ▸ AI models & agents)

The page starts with one choice, **What Mint runs on**: *Gemini* or *This Mac*. Below it come **Your own plan** (Claude,
ChatGPT or Google AI Pro, for the long jobs), **Agents**, **Your coding apps**, and **More** (what your plan does, what
is tried when a model can't answer, who looks at your screen). API keys are under the Gemini card, or under More when
Mint runs on this Mac.

| Provider | Key | Models offered (plus the live list once the key works) |
|---|---|---|
| OpenAI | `OPENAI_API_KEY` | GPT-6 Luna, GPT-6 Sol, GPT-6.1 Sol, GPT-6 Astra, GPT-5.6 Luna / Sol / Terra |
| Anthropic | `ANTHROPIC_API_KEY` | Claude Opus 5.5, Sonnet 5.5, Haiku 4.5, Fable 5.1 (official SDK, fetched once when you add the key) |
| Google Gemini | `GEMINI_API_KEY` (+ `GEMINI_API_KEY_2`) | Gemini 3.5 / 3.6 / 3.7 Flash, 3.1 Pro, Flash-Lite |
| OpenRouter | `OPENROUTER_API_KEY` | any of its models, e.g. `openrouter/deepseek/deepseek-r2` |
| Groq | `GROQ_API_KEY` | GPT-OSS 120B / 20B, Llama 3.3 70B, Llama 3.1 8B, Qwen |
| xAI Grok | `XAI_API_KEY` | Grok 4.7, 4.6, 4.5, 4.20 |
| Ollama | none (its address) | whatever you pulled: `ollama pull llama3.2` |
| Your own | optional | any OpenAI-compatible `/v1` endpoint (LM Studio, vLLM, a gateway) |

- **Keys:** add, change, remove and **Test** each key on the page (Test checks it and counts its
  models). Keys go to `.env` (mode 600); only their last four characters are ever shown.
- **Model names:** models are written `provider/model` (as LiteLLM does), e.g.
  `anthropic/claude-sonnet-5-5`, `groq/llama-3.3-70b-versatile`, `ollama/llama3.2:3b`.
- **Each agent:** a model plus two backups (**Edit**), thinking none / low / medium, and
  whether it can use the web or make PDFs. **Add an agent** makes your own; your own agents
  can be removed, the built-in ones only edited.
- **Backups for every agent** (More ▸ **When a model can't answer**): up to three models tried after an agent's own. Then Gemini
  3.5 Flash and Flash-Lite as the last resort (a switch).
- **When a model can't answer,** the next one in the chain takes over, even mid-run with the
  conversation carried across:
  - rate limit (429): that model rests 5 minutes, an hour for a daily quota;
  - overloaded (5xx): it rests 30 seconds;
  - unknown model: it rests an hour;
  - refused key or no credits: that provider is skipped until the key changes;
  - a model that can't use tools;
  - a Claude refusal.

  The agent's first update names the switch ("openai/gpt-6-luna did not answer (…);
  gemini/gemini-3.5-flash took over").
- **Claude details:**
  - thinking blocks go back unchanged when the same Claude model continues;
  - effort follows the agent's thinking level (low / medium);
  - Claude Opus 5.5, Sonnet 5.5 and Fable 5.1 have Anthropic's server-side refusal fallback on
    (`fallbacks: "default"`).
- **By voice:** "create an agent called Nova that writes launch copy, on Claude Sonnet with
  GPT-6 Sol as backup" (`create_agent` with `model` / `backups`, names understood: Opus, Sonnet,
  Haiku, Fable, GPT-6 Sol, GPT-5.6 Terra, Luna, Grok, Groq, Llama, Gemini Pro, "ollama <name>").

#### Screen work with a model of your own

When Mint uses apps by itself, something has to look at your screen and choose each step. By default that is **Same as
thinking** (your thinking plan if it can, then Gemini). **Settings ▸ AI models & agents ▸ More ▸ Who looks
at your screen** lets you pick one model of your own instead: from a provider you have a key for, from your own endpoint, or
from Ollama on this Mac.

- **It must see pictures.** Only models that can are listed. Where a server can't say (your own endpoint, an old
  Ollama) the model is marked "not checked". Picking a model tries it on a made-up picture with a number in it (not
  your screen), and **Test** does that again.
- **Only that model looks.** If it fails, the screen job stops and says why (not running, refused key, too slow, can't
  see). Your agents' backup models are never used for screen work.
- **If it fails, let the usual models look** is off unless you turn it on, and the yes is for that one model. With a
  model on this Mac and the switch off, your screen pictures are never sent to an online service for screen work.
- **"On this Mac"** means the server's address is `localhost` / `127.0.0.1`. Ollama's cloud models (`…-cloud`) run on
  Ollama's servers and are not counted, and an Ollama on another computer isn't either.
- **What still goes online:** before a step that sounds like committing something ("Confirm", "Place order"), the
  safety check sends words (your request, the app, the window title, the button) to your thinking model. No picture.
  Mint's voice, and "look at my screen", work as before.
- **Small local models** often can't keep to the format or aim well. Use a vision model, and give Ollama a context of
  at least 8,000 tokens (its context length setting).
- A change applies from the next request; one already under way keeps its model (a paused one moves to yours).

### Without a Gemini key: Mint on this Mac

**Settings ▸ AI models & agents ▸ What Mint runs on ▸ This Mac**, or **Run on this Mac** in the welcome window. Mint then listens, thinks
and speaks with open models on your own Mac. It needs Apple silicon and one download: the brain, and a speech model if
Mint Dictation has none yet.

| Part | Choices |
|---|---|
| Brain | **Qwen 3.5 (2B)**: 1.9 GB to download, about 1.6 GB of memory while it thinks, for any Mac. **Qwen 3.5 (4B)**: 3.4 GB, about 3.4 GB of memory, for Macs with 16 GB or more; it also works inside apps |
| For websites | **MolmoWeb 2 (2B)**: 1.9 GB to download, about 2.6 GB of memory while it works, for any Mac. **MolmoWeb 2 (4B)**: 3.4 GB, about 4.3 GB of memory, for Macs with 16 GB or more; gets more right. Not needed for talking, or for opening a site |
| Voice | **Natural voices** (Supertonic 3): ten voices, 31 languages, 400 MB. **Your Mac's own voice**: nothing to download, and it takes over for the other languages |
| Ears | The speech models of Mint Dictation (Settings ▸ Dictation): the best English one, or one with 32 languages |

- **Two cards, one click:** *Gemini* and *This Mac*. The one Mint uses says *In use*. Click *This Mac* and press *Download*:
  Mint moves there when the download is done, not before. Click *Gemini* to go back. If the last Gemini key is taken away,
  Mint goes on with this Mac by itself.
- **Under the card** there are two rows: the models (*Change* opens all of them, with the voice) and *Work in apps and on
  websites*, where *Add* gets the ones that suit your Mac's memory.
- **What it does:** opens apps, sites and files, answers questions, searches the web, tells the weather, reads and adds
  to your calendar, sets timers, reminders and notes, plays music, changes volume, dark mode and other switches, and
  answers questions about what is on your screen. "Update yourself" and "are you up to date?" go to Mint's own updater.
- **Work on websites** ("book the early yoga on Friday", "set the thermostat to 21 degrees") needs one of the MolmoWeb 2
  models and *Use apps by itself* (Qwen 3.5 (4B) can do it alone, but gets less right). It looks at the page like you do and says where to click, about 5 seconds a step.
  In our test of twelve new jobs of 2 to 11 steps the 4B model got ten right, the 2B model two: use the small one for
  short jobs of a few clicks, and have a look at the result. Before it sends, pays or deletes something Mint asks you. It never types a password.
- **Work inside apps** ("reply to Sam: yes, I got it") needs Qwen 3.5 (4B) and *Use apps by
  itself*. Mint reads the window as text and the model picks the next button from a list, about 2 to 3 seconds a step.
  This is early: one or two things in one app mostly work, but in our tests only about half of the longer, new jobs came
  out right. So have a look at the result, and use Gemini or your own plan for long ones. Without that model Mint says
  that it needs it, and does nothing. What a note already says stays: "add milk to my note" goes under it. Before Mint
  replaces something half written, it asks.
- **Speak again before it has answered:** "no, at six" corrects your request, "never mind" drops it, and a second request
  is done after the first. A pause in the middle of a sentence is fine.
- **What goes online:** only what needs the web, such as a search, the weather or the site you open. Your voice, your
  screen and your words to Mint do not. With *This Mac* picked, Gemini and TypeSafe get nothing, even when a key is still saved.
  The exceptions are yours to make: a Claude, ChatGPT or Google AI plan you connected and picked for thinking gets what it
  works on, a screen model of your own (*Who looks at your screen*) gets the pictures of the windows it works in, and agents you
  start get what you give them, on the models you chose for them.
- **Dictation too:** the speech model that Mint hears with is the one Mint Dictation uses, so with *Automatic* dictation
  then runs on your Mac as well.
- **Memory:** on a Mac with 8 GB nothing is loaded until you talk to Mint or ask it for something (with 16 GB or more,
  small background work may load the brain too, while memory is free). The brain is let go 45 seconds after the last question (5 minutes
  on a Mac with 16 GB or more), and at once when macOS says memory is short; if it stays short, the hearing and the voice
  follow after half a minute of quiet. While memory is very short Mint says so instead of slowing your other apps down. Below 16 GB there is never more
  than one brain loaded, whatever Mint does in the background: the next one waits until the first is gone.
- **Meeting notes:** the small model can't write notes of a whole call. Calls are recorded when your Claude, ChatGPT or
  Google AI plan is connected; otherwise Mint says before the call that it can't.
- **What Gemini does better:** long jobs over several apps, research with sub-agents, long documents and video. Your own Claude or ChatGPT plan, when it is connected, still does the thinking for long jobs in apps and on websites. Meeting notes work with a Google AI plan too.
- **Sharing a recording of a natural voice?** Its licence (OpenRAIL-M) asks you to say that the voice is made by a computer.

### Two Gemini keys

Add **Key 2** under Gemini and each key covers for the other. By default the voice runs on key 1
and everything else (memory, summaries, pointing at the screen, Gemini agents) on key 2. The
other setting is key 1 for everything, with key 2 as backup.

- **Background calls:** a key that answers 429 / quota is rested for that model (90 s, an
  hour for a daily quota), and the same call is retried at once on the other key.
- **The voice:** a rate-limited or refused key makes Mint reconnect on the other key, same
  model; only when both are limited does it fall back to the backup Live model.
- **Model order, keys and silence:** the pool is `gemini-3.1-flash-live-preview`, `gemini-3.8-live`, `gemini-4-live`
  (thinking variants are left out: they answer "let me check" and stop). Mint tries each (model, key) pair in that
  order, by the kind of trouble (`live_models.FAILURE_POLICY`, one table): quota or a refused key moves to the next key
  on the same model; a dropped connection or handshake timeout tries the next key once and is never held against the
  model; silence, or nothing at all 7 s after a request (not counting a running tool or you still talking), benches
  the model and the next one takes the request at once. A bench is 2 minutes, then 10, 30 and at most an hour (a
  model that refuses Mint's settings is left out for a week). A model that stays silent about 6 s after
  its tool results gets the request again in a fresh session on the next key (the silences were per session, not per
  model); silent again, the next model takes it. If none is ready Mint says a short sorry aloud. Long multi-step jobs run as
  background jobs (`background_task`, the Claude brain), not in the voice model's turns. Every request writes one
  `[turn] model first= audio= words= tools=name Ns total=` line to `mint.log`.

`mint/core/gemini_keys.py`; checks in `bench/providers_bench.py`.

| Say | Tool |
|---|---|
| "have Astra research X and write a brief" | `delegate_task` |
| "Luna and Astra, at the same time: …" | `delegate_tasks` |
| "how's Luna doing?" | `agent_status` |
| "tell Luna to use pytest" | `message_agent` |
| (an agent asks a question; you answer) | `answer_agent` |
| "stop Astra" | `stop_agent` |
| "create an agent called Nova that writes tweets, make it pink" | `create_agent` |
| "make Nova use Claude Sonnet, with Grok as backup" | `create_agent` (model, backups) |
| "which agents do I have?" | `list_agents` (each with its models) |

Each agent is a small orb that pops out of Mint's, works beside it, and flies back
when done.

## 12. The orb, animations and effects

- **The orb** has a face: eyes follow the pointer (even while you type), look up
  while thinking, look at where Mint is working, squint happily when something
  works, wink, and sleep. A Siri-like swirl turns faster while thinking or
  speaking.
- **Word-by-word captions** of both sides rise into place as they are spoken.
- **The orb becomes the task.** While Mint works, its face melts away and the orb
  turns into what it is doing: the app's own icon when opening an app, a folder for
  files, a magnifier that looks around for a search, a globe for the web, a tapping
  hand for clicks, a text cursor that hops while typing, a scan line for reading, a
  spinning clock for waits, braces for scripts, a menu glyph for menu commands. Its
  shape morphs too: a soft rounded tile for apps, files and menus, round for the
  rest, with a little jelly squish on each change. At the end the glyph becomes a
  green ✓ (with a hop) or a red ✗ (with a shake), then the face comes back and the
  orb is round again.
- **On the screen, only two small things**, both click-through and invisible to
  screenshots: a small soft ripple where a click lands (the orb's eyes glance
  there), and a thin outline round the box being typed into. Nothing else pops up.
- **Long tasks**: a progress ring, a bar in the chat, confetti at the end.
- **Expressions**: "smile", "dance", "clap", "show me a heart", "cry", "wave", "put
  your sunglasses on". Poke the orb and it giggles, then gets dizzy, then cross.

`python -m mint --demo` plays the whole tour (`MINT_CAPTURE=1
MINT_DEMO_SHOTS=/tmp/shots` saves a screenshot per step).

The orb, face, expressions and effects are drawn in code with Core Animation;
icons are Apple SF Symbols and the apps' own icons. No animation library is used.

## 13. Customising

From the chat's settings button, the orb's right-click menu, the menu bar item or
**Settings (⌘,)**: theme (Mint blue, Aurora, Sunset, Mint, Rose, Mono), position,
face, captions, effects, microphone, spoken replies, voice, speaking style,
assistant name (a new name trains its own "Hey <name>" wake word), your name and
"about you".

Files: `settings.json` (applies within two seconds of an edit; shortcut
`"toggle": "cmd+j"`, `stop_words`, `listen_while_working`, `vocabulary`) and
`custom.json` (accounts, Slack workspaces and channels, aliases, routines, standing
instructions). A stray comma before `}` or `]` in `custom.json` is tolerated; if the file can't be read at all,
Mint says so once on screen, keeps the last version that worked and never rewrites it.

### Switch off what you don't use

**Settings ▸ General ▸ Switch off what you don't use** has a switch for each of **Dictation**, **Clipboard**, **Files** and
**Meetings**; the same switch is on top of each one's page. All four are on until you change them. Off, that one doesn't run: its shortcut
does nothing, its row in the menu bar icon's menu is gone, and nothing listens or watches for it.

- **Clipboard** off: what you copy isn't kept, and the copies that were kept are deleted when their time is up. Pinned clips stay.
- **Meetings** off: Mint doesn't notice calls or offer notes. A recording that is running is ended and its notes are still written;
  Copilot stops too.
  The notes you have stay, and open from the page.
- **Files** off: the wheel and the item in Finder's right-click menu are gone. Asking Mint to convert a file still works.
- **Dictation** off: its page still has your last dictations and the voice model, so you can delete them - and what meetings use to write down a call.
- By voice: "turn off dictation", "turn on the clipboard".
- Only one shortcut in the way? Clear it in **Settings ▸ Shortcuts**, or on the app's page.

### Remove an app that came with Mint

Dictation, Clipboard, Files and Meetings are Mint apps like the others: each page ends with **About**, with the app's own version, what
that version brought, and **Remove**. A removed one is gone from Settings, the menu and the shortcuts. For Clipboard and Dictation you
can tick a box to delete what they kept too; meeting notes and your files always stay. **Settings ▸ Mint apps ▸ Get apps ▸ Install**
brings it back at once, also offline. By voice: "remove Mint Meetings", "install Mint Clipboard". Their new versions come with
Mint's own updates.

### Type instead of talk: Voice off

**Settings ▸ General ▸ Voice** switches off only the talking. Nothing listens for "Hey Mint", the microphone is off, answers come as text,
and the talk keys (fn+⌃ and ⌃⌥Space) do nothing. The notch, the chat (⌘J), jobs, routines, Telegram and the Mint apps stay as they are,
and so does dictation, which has a switch of its own.

- The notch and the chat lose the buttons that are only for talking: the microphone, the speaker and sleep.
- Turn it on again in the same place, with **Turn voice on** in the menu bar icon's menu, or by typing "turn on voice" in the chat. The microphone comes on
  with it; spoken replies are as you had them.
- The wake word and the voice check aren't loaded while Voice is off. If they were loaded already, Mint restarts by itself once, when
  nobody has used the Mac for a while and nothing is under way, because macOS gets the memory back only then.
- A Google Meet call you ask Mint to join is still a conversation: it hears you through the call, and talks in it. The Mac's own
  microphone isn't listened to, though macOS shows it in use for the moments Mint speaks.
- Only the microphone off for a moment? Use the microphone button in the notch. Hold-to-talk still works then.

### Only the small apps: Notch and chat off

**Settings ▸ General ▸ Notch and chat** switches off everything that is the assistant: the voice and the wake word, the chat, the orb
and the notch (with Mint Switches in it), jobs, routines, meeting briefs, Telegram and email control. It isn't resting then, it isn't loaded, so it uses no
memory (about 230 MB less) and nothing listens for "Hey Mint".

These go on: dictation, the clipboard history, meeting notes, File Actions, window shortcuts and the Mint apps you added. The menu
bar icon stays, and says **The notch and chat are off**. New versions of Mint and of the apps still go in by themselves while you're away.

- Turn it on again in the same place, or with **Turn on the notch and chat** in the menu bar icon's menu. While Settings is still
  downloading something, Mint starts when that is finished; **Start now** doesn't wait.
- New here? **I only want the small apps** on the first page of the setup does the same. Settings then asks for the two permissions
  that dictation, meetings and window shortcuts need.
- Dictation needs either its free voice model (Settings ▸ Mint Dictation ▸ Download, about 700 MB, and it stays on your Mac) or a Gemini
  key. Meetings need a Gemini key, or the voice model and your Claude, ChatGPT or Google AI plan; without them they are not recorded. The clipboard, windows and the add-ons need neither.
- Settings opens in a few seconds and closes completely with its window.
- If you hid the menu bar icon, open Hey Mint again (Spotlight: "Hey Mint") while it runs to get to Settings. If you had quit it, the
  first time starts it and the second opens Settings.

### Quitting Mint (fully off)

Mint has no Dock icon, so there are four ways to quit it, and each one stops **everything**:
the assistant, sub-agents and Codex runs (their whole process groups), preview servers, and
the hidden screen-control engine. The conversation is still saved to memory on the way out,
and if anything hangs Mint exits anyway after 15 seconds.

- **Settings** (menu bar icon ▸ Settings, or ⌘, ) ▸ **Quit Mint** at the bottom of every tab
  (⌘Q while Settings is open). Next to it: **Start Mint when I log in**.
- The menu bar icon's menu, the orb's right-click menu, or the chat's settings button ▸ **Quit Mint**.
- Say or type **"quit Mint"**, "turn yourself off", "close Mint", or just "quit". Mint says goodbye and
  stops four seconds later. "Go to sleep" / "stop listening" only put it to sleep, and "quit
  Spotify" quits Spotify, never Mint.
- To start it again: open `~/Applications/Mint.app` (Spotlight: "Mint").

## 14. Voice: wake word, voice lock, talking over Mint

- **"Hey Mint"** is Mint's own on-device wake word model. No audio leaves the Mac
  while it is asleep, unless Gemini is writing down your dictation, a recording or a call for Copilot.
- **Train my voice** (menu bar): about two minutes. Mint then only wakes for your
  "Hey Mint", and only your speech reaches Gemini. The first time, Mint downloads the voice lock's model (28 MB),
  so it needs the internet once. If that file is ever missing while the lock is on (a new Mac), Mint fetches it
  and ignores live speech until it has it; hold to talk still works.
- **Talking to someone else?** Jev classifies follow-ups as said to Mint or to
  someone in the room; the second kind is ignored. When Mint runs on this Mac, the small model here decides. It
  sometimes takes a remark for a request: say "stop", or shorten *Keep listening after a reply* in Settings.
- **English and Hindi** (Hinglish included); names from `custom.json` are given to
  the transcriber as vocabulary, and corrections ("no, I said on-call") are
  remembered.
- **Calls:** when Zoom, Meet, Teams, FaceTime and the like use the mic, Mint steps
  aside and comes back three seconds after.
- **Other apps keep their volume.** Echo cancellation (what lets you talk over Mint) makes macOS turn every other
  app's sound down, so it runs only while you are talking to Mint: never with the mic off, and never while Mint
  waits for "Hey Mint" and another app is playing sound (a video, music) - not even with the voice lock on. The
  wait goes back to the usual microphone 10 seconds after that sound stops.

## 15. Safety rules built in

- Never enters passwords or card numbers, never fills password fields, never
  writes secrets into files, skills or memories.
- Never sends an email (drafts only). A message, post or form is sent or submitted
  only when you asked, and never twice within two minutes.
- A button, menu command or script that buys, sends, posts, deletes or closes runs only when your request asks for
  that action. The word alone is not enough: "sort my files in alphabetical order" never presses "Place order", and
  "reply, but don't send it" never presses Send. When Mint isn't sure, it asks (`mint/tools/wanted.py`). Buttons that
  buy under another name count too: "Order now", "Place your order", "Complete purchase", "Check out", "Make payment".
  Going to the checkout is not ordering yet: the button there needs "order it", its name, or a yes when Mint asks
  (a bare "yes" is not enough for "Place order" and "Buy now": they need the words, or a yes on the card below).
  The check covers web pages, menus, scripts, what the pointer is on, and Mint's own clicks in other apps: on a named
  button, on words, on a spot of the screen, and Return or Space on the button they would press. Mint reads the button
  it found, not the words it was looking for, and asks you before it presses one you didn't ask for. If you already
  said yes on the card that asks before a delete, it doesn't ask twice. In other apps it asks with that same card (**Yes,
  do it** / **Don't**, or by voice, or on Telegram when you are away), also from a saved skill, a routine or a background job
  whose words don't say "send". A yes presses that one button, once: if the window or the page has changed meanwhile, nothing is pressed.
  A button that your own routine names needs no yes. A yes to Mint's question "Shall I send it?" counts too. With *Ask before
  deleting or changing* set to never there is no card: Mint doesn't press it and tells you why. In other apps "Close" is an ordinary click,
  and rows, tabs, columns, checkboxes and pop-up menus are only checked for buying. "Message Alex that I'm late" or
  "tell Alex I'm late" is enough to press Send, said as one plain sentence; anything after a comma ("..., let me check it first"), a word that
  could hold it back ("but", "only", "after") or a looser wording is asked about. Two limits: where Accessibility
  names nothing, a click on a described spot ("the blue button") is judged by that description only, and the plain Return
  that Mint presses right after typing (or the Send button of that box, which it clicks instead) is only held back in
  chat apps and when you said not to send.
- Never quits or closes your apps unless you asked; never deletes files (Trash
  only, and only when asked); never overwrites a file without a backup.
- Private folders (keys, keychains, browser profiles, Mail, Messages, shell histories) are off
  limits, however their name is written (`~/.SSH`), and in a browser tab too (`file://`); writing stays in normal folders.
- A file that would run when it is opened (`.command`, `.terminal`, `.pkg`, an app, a script marked as a program) is
  shown in Finder, never opened.
- AppleScript cannot run shell commands; shell access is off unless
  `MINT_ALLOW_SHELL=1`.
- Browser JavaScript that Mint wrote is shown to you before it runs, and is refused when it plainly reads cookies or
  storage, sends data out or submits a form. Links that open another kind of app than a browser, a chat or System
  Settings (`ssh:`, `vnc:`) are asked about too.
- Pages Mint reads by itself come from the internet: an address on this Mac or your network (your router) is read only
  when you named it, and a page can't send Mint there.
- **Your words, not the model's.** A background job's text is written by the model, so it allows nothing: whether a job
  may send, delete or buy goes by what you said when you asked for it, or answered since. An automation never does
  any of that by itself (quitting an app or replacing a file it does when you asked for it), and one about sending, deleting or buying that you didn't ask for in those words needs your yes to be saved.
- **Read-only from Telegram / by email** covers sending, deleting and buying in every way: connected apps, screen work,
  website tasks and scripts, and the background jobs such a request starts, also after the reply. `/meet` is off then.
- "Stop" halts everything at once, including queued clicks and keys.

## 16. Configuration and files

| Where | What |
|---|---|
| `.env` | keys; `MINT_MODEL`, `MINT_FALLBACK_MODEL`, `MINT_VOICE`, `MINT_WAKE_WORD`, `MINT_SLEEP_AFTER`, `MINT_ALLOW_SHELL`, `MINT_ALLOW_SEARCH` (Gemini's own Google Search grounding; needs billing) |
| `settings.json` | appearance, microphone, voice, shortcuts, stop words |
| `custom.json` | accounts, workspaces, aliases, routines, instructions |
| `agents.json` | sub-agents |
| `skills/` | skills, by category; `_archive/` for removed ones |
| `memory/bank.json`, `memory/MEMORY.md` | memories |
| `history.jsonl`, `summary.md` | conversation log and running summary |
| `tasks.json` | plans and their steps, open and recently finished |
| `automations.json`, `automations-next` | automations; when the next one is due (read by Mint Ear) |
| `timeline.jsonl` | the activity timeline, when it is on (14 days) |
| `screen-memory/` | screen memory, when it is on: `memory.db` (text, 14 days) and `thumbs/` (pictures, 2 days) |
| `Meetings/`, `Spreadsheets/`, `Documents/`, `Videos/`, `Agents/` in the storage folder | what Mint makes (Settings ▸ Storage & Privacy; default `~/Documents/Mint`) |
| `~/Library/Application Support/Mint/tidy/` | journals of folder tidy-ups, for undo |
| `memory/changes.jsonl` | what the daily memory tidy changed, with the old text |
| `~/Documents/Mint/videos/` | notes and transcripts of videos Mint watched |
| `~/Library/Application Support/Mint/videos/` | the video cache: keyframes, transcripts, contact sheets |
| `~/Documents/Mint/` | files Mint makes (PDFs, notes, agent work) |
| `~/Library/Application Support/Mint/backups/` | previous versions of files Mint overwrote or edited |
| `~/Library/Logs/Mint/mint.log` | the log (every tool call and result) |

The installed app runs from `~/Library/Application Support/Mint`; re-run
`./install.sh` after changing code.

## 17. Testing and troubleshooting

```sh
make test            # offline checks
.venv/bin/python -m mint --demo   # the animation tour
```

Run any tool directly, with the app's permissions, and read the result in the log:

```sh
open -g -n -W ~/Applications/Mint.app --args --tool menu '{"action":"list","path":"View"}'
open -g -n -W ~/Applications/Mint.app --args --script steps.json   # [["tool", {args}], ["sleep", 1], …]
```

This works in an app built with `./install.sh` from a checkout. The downloaded app ignores arguments and `MINT_…` variables given
with `open`; put settings in `.env`.

Diagnostics not offered to the model: `harness_probe {"target": "…"}` (how a
target is found in the front window), `harness_probe_attrs {"role": "AXRow"}`,
`harness_probe_ocr {}`, `ground_bench`.

| Problem | Fix |
|---|---|
| "Mint lacks Accessibility permission" | Menu bar ▸ Grant Accessibility, switch Mint on |
| "has not allowed Mint to control that app" | System Settings ▸ Privacy & Security ▸ Automation ▸ Mint |
| browser: "does not allow JavaScript from Apple Events" | Fine: reading and clicking still work through Accessibility. For `js`, turn it on in Chrome's View ▸ Developer menu |
| "macOS did not let Mint read it" | System Settings ▸ Privacy & Security ▸ Files and Folders ▸ Mint |
| The menu says "Microphone off - Hey Mint can't hear you" | The microphone setting is off (Settings ▸ Voice). The menu's **Turn microphone on** row switches it on; the Ear and Mint follow at once. While Mint is resting and you hover the notch, the little face that appears beside it is a grey ring with a slash instead of the mint face while it is off |
| The menu says "Paused - automations off" and the icon is dimmed | **Pause everything** is on; **Resume everything** in the same menu turns automations back on |
| "Mint is hidden and the microphone is off" | Both "Hidden until needed" and the microphone are off, so nothing shows and nothing listens (the notch keeps a small grey ring so you can see Mint is there): turn the microphone on from the menu, or click the notch |
| Mint "restarts" every few minutes | It does not crash: if you chose a time in Settings ▸ **Free memory when asleep** (`unload_after_minutes`; the default is **Never** since 1.0.2, which keeps Mint loaded so the notch answers a hover at once, at about 250-330 MB of memory), after that idle time it frees its memory and the Ear reloads it on the next wake word (mint.log: "reloaded ... had unloaded itself"). Hovering the notch (resting the pointer on it for a moment) or clicking it brings Mint back too. It stays loaded while Settings or any Mint window is open and for 5 minutes after the last one closed. An install or update stops the Ear with SIGTERM; mint.log says `[ear] quitting: SIGTERM (an install ...)` |
| An orange "did not start" notice on a call | It stays with **Try again** and **Dismiss** until clicked or the call ends. Lite's log says at start whether MintRecorder was found |
| Meeting recording says the recorder is not installed | Fixed: Mint Lite now finds MintRecorder in the installed Hey Mint.app (it is given `MINT_APP_PATH` like the full Mint). Update the app if it still happens |
| It hears the room | Train your voice, or turn the mic off and type (⌘J) |
| It hangs | `kill -USR1 <pid>` writes every thread's stack to the log |

## 18. Tool reference

Generated from the live declarations (`tools.tools()`); the first sentence of
each description.

| Tool | Arguments | What it does |
|---|---|---|
| `open_app` | name | Instantly launch or switch to a Mac application by name. |
| `open_url` | url, browser | Instantly open a web address in a new browser tab (reuses a tab already showing it). |
| `open_folder` | name | Instantly open a folder in Finder. |
| `scroll` | direction, amount | Instantly scroll the window under the pointer. |
| `press_key` | key, modifiers, times | Instantly press a key, optionally with modifiers. |
| `set_volume` | level | Instantly set the Mac's output volume. |
| `media_key` | action | Instantly send a media key: play/pause, next or previous track. |
| `frontmost_app` |  | Which application is in front right now. |
| `list_windows` |  | List the visible windows as app name and title. |
| `quit_app` | name | Ask an application to quit. |
| `type_text` | text, press_return, field | Instantly insert text at the cursor in whatever field is focused, in any app. |
| `get_selected_text` |  | Read the text the user has selected in the front app, to answer about it ('summarise this', 'what does this mean'). |
| `get_status` |  | Current local time and date, battery level, and volume. |
| `set_timer` | minutes, label, cancel | Start a timer, or stop one. |
| `notify` | title, message | Show a macOS notification. |
| `system_action` | action | Lock the screen, sleep the display, switch dark mode, or mute. |
| `calendar_events` | days | The user's calendar events from today onwards. |
| `create_reminder` | title, in_minutes, when, list, notes, create_list | Create a reminder in the Reminders app, optionally due at a time, in the list the user names. |
| `create_event` | title, start, end, minutes, calendar, location, notes, allow_overlap, create_calendar | Add an event to the Calendar app (instant, EventKit). |
| `create_note` | title, body, folder, create_folder | Create a note in the Notes app, in the folder the user names. |
| `compose_email` | to, subject, body, app | Make a pre-filled email draft for the user to review and send. |
| `list_emails` | count | List the newest messages in the macOS MAIL APP's inbox. |
| `read_email` | number | Read one message from the macOS Mail app's inbox in full (see list_emails). |
| `open_chrome` | account, url | Open Google Chrome as one particular account (Chrome profile), optionally at a URL. |
| `open_slack` | workspace, channel | Open Slack, optionally switch to a workspace, and optionally jump to a channel, DM or person by name. |
| `list_accounts` |  | List the Chrome profiles and Slack workspaces available. |
| `read_window` | max_chars | Read ALL the text in the front window - a web page, a Gmail inbox or open email, a document, an app - exactly, including parts scrolled out of view. |
| `list_open` |  | What is open right now: the app in front, and every Chrome window with its profile and tabs (* = the selected tab). |
| `switch_to` | what | Bring an already-open Chrome tab or window to the front, by words from its title, e.g. |
| `export_doc_pdf` | open_after | Export the open Google Doc itself as a PDF, exactly as Docs renders it, and open it. |
| `plan_task` | goal, steps | Start a multi-step task: state the goal and the ordered steps BEFORE doing any of them. |
| `step_done` | step, result, failed | Mark a step of the current task finished (or failed), with a one-line result saying what you checked (what the window, file or page showed). |
| `create_pdf` | title, content, save_to, open_after | Write a nicely formatted PDF and open it. |
| `run_routine` | name | Run one of the user's saved routines by name. |
| `desktop` | goal | Drive the screen to do something that the instant tools cannot: click a specific button or link, type into a particular field, choose a menu item, pick a search result. |
| `set_preference` | setting, value | Read or change Mint's own settings (the Mint Settings window, not macOS): any switch by the name on screen ('is See my screen while I talk on?', 'turn off Little sounds'). Switches that let Mint see, keep or do more turn on only when the user asks in their own words; protections (Voice lock, read-only remote control) are only turned off in Settings. Also how you behave or look, when the user asks: 'don't speak, just chat' -> spoken_replies off; 'talk to me again' / 'speak' -> spoken_replies on; 'turn off the mic' -> microphone off (then they can only type); 'make it purple' -> theme; 'move to the bottom left' -> position; also the orb's face, the on-screen effects, word-by-word captions, whether you listen while you work, and the activity timeline ('remember what I work on' -> activity_timeline on; 'delete my timeline' -> activity_timeline clear), where Mint saves what it makes ('save everything in my Dropbox' -> storage_folder = that folder's path, e.g. |
| `chat_action` | action | Manage the chat window's conversation when the user asks: 'clear the chat' -> clear (window only; memory is kept); 'summarise / compact our conversation' -> summarize (a Flash model summarises it, a summary card appears, and you are restarted with just that summary as context - like compacting); 'start a new session / start fresh / new conversation' -> new_session (saves this conversation to memory, then restarts you with a clean context). |
| `show_chat` | open | Open or close the chat window (conversation history, typing box, settings). |
| `stop_listening` |  | Go back to sleep and wait for the wake word. |
| `look` | display | Capture the screen and look at it. |
| `ui_act` | action, target, text, press_return, app | THE way to click, type into or pick anything in an app's window. `action=show` only points; `target=numbers` tags what can be clicked. |
| `ui_elements` |  | List the controls in the front window right now (numbered, with role, label and where they are; says if a dialog is open). |
| `click_text` | text, double | Click a piece of text you can name on screen - a sidebar item, tab, button or link label - in apps the desktop tool cannot see into (Slack, some Electron apps). |
| `click_at` | x, y, button, double | Click a point you can see in the latest look screenshot. |
| `find_skill` | task, app | Find the saved skill (a learned how-to) for a task. |
| `skill_result` | name, worked, note | Report how following a skill went, so good skills rise and bad ones get fixed. |
| `create_skill` | title, when, steps, notes, category, apps | Save a new skill: how to do a kind of task, as steps that worked. |
| `update_skill` | name, steps, note, when | Change a saved skill: replace its steps, add a note (e.g. |
| `list_skills` | category | List saved skills by category, ranked by how well they work. |
| `delete_skill` | name | Remove a saved skill (a copy is archived). |
| `remember` | fact, group, fixed | Save a fact about the user for future conversations: people, accounts by name, work, schedule, preferences, places, or a word you misheard. |
| `recall` | question | Look up what you remember that is relevant to a question. |
| `update_memory` | what, new_fact, fixed, group | Change a saved fact (the user says it changed or was wrong), or make it fixed / not fixed. |
| `forget` | what | Forget a saved fact the user no longer wants kept. |
| `list_memories` | group | List what is remembered, optionally one group. |
| `memory_used` | minutes | Which remembered facts you were given in this conversation (and the fixed ones) - for 'why did you say that?', 'which memory did you use?', 'how do you know that?'. |
| `show_skills_and_memory` | tab | Open the Skills & Memory window on screen, where the user can see and edit every skill and every remembered fact. |
| `show_on_screen` | text, style, note, scroll, app | Show the user where something is, in whatever app is in front (a PDF, a web page, a chat, a document, code): it finds the words on screen - or, for things without words (an icon, a button, a picture, a chart), looks at the screen for them - scrolling the window if needed, and draws a box, underline, highlight, circle or arrow around it, with an optional short note; your orb flies over beside it. |
| `mark_area` | x, y, w, h, style, note | Mark a region with no text (an image, a chart, an icon) using 0-1000 coordinates of your latest look screenshot: x, y of its top-left corner, and its width and height. |
| `clear_marks` |  | Remove the marks you drew on screen. |
| `move_orb` | direction, amount, tricks | Move your orb on screen when the user asks: 'go a little down', 'move up', 'move left a lot', 'you are covering that' (direction away), 'go to the middle'. |
| `screen_share_visibility` | visible | Show or hide Mint in screen sharing, recordings and screenshots. |
| `display_mode` | mode | Switch how Mint looks on screen: 'orb' = the floating round orb (default); 'notch' = Mint lives in the MacBook's camera notch like the iPhone's Dynamic Island (it grows out of the notch to show words, tasks and controls). |
| `express` | emotion, requested | Play an expression on your orb body. |
| `set_voice` | voice, style | Change your speaking voice and/or style when the user asks ('use a deeper voice', 'sound more cheerful', 'talk slower', 'use Puck'). |
| `list_agents` |  | List your sub-agents: name, what each is for, its model, and what each is doing now. |
| `delegate_task` | agent, task, why, thinking, context, folder, save_to, helpers, attach_window | Hand a substantial task to a sub-agent, which works in the background while you keep talking. |
| `delegate_tasks` | tasks | Start several sub-agent tasks at once (in parallel), e.g. |
| `agent_status` | agent | What your sub-agents are doing, or have finished, right now. |
| `message_agent` | agent, message, thinking | Send new or changed instructions to a running sub-agent - when the user changes what they want mid-task ('tell Luna to use pytest', 'make it shorter'). |
| `answer_agent` | agent, answer | Pass the user's answer to a sub-agent that asked a question. |
| `stop_agent` | agent | Stop a running sub-agent, or 'all'. |
| `create_agent` | name, role, instructions, thinking, model, backups, web, color | Create (or update) a named sub-agent when the user asks for one: its name, what it is for, how it should work, and optionally which model. |
| `wait_until_done` | app, until_text, timeout_minutes | Wait until an app has FINISHED what it is doing before you use the result: ChatGPT (or any AI chat) still writing its answer, a page loading, something generating. |
| `preview_site` | path | Show a web page or site that was built on this Mac (e.g. |
| `edit_selection` | instruction, replace, action | Rewrite the text the user has selected, in any app, and replace it in place: more formal, friendlier, shorter, fix grammar, bullet points, translate, expand, as a reply... |
| `make_spreadsheet` | source, pattern, what, columns, name, save_to | Read many documents (PDFs, Word, text, scans, photos of receipts) and put the same fields from each into one .xlsx spreadsheet, one row per document (or per item in a statement), then open it. |
| `edit_spreadsheet` | path, add_rows, set_cells, total, sheet | Change an existing Excel .xlsx file in place, without opening it: add rows at the bottom, set cells, add a Total row (=SUM of every number column, below the data; an existing Total row moves below new rows). |
| `tidy` | action, folder, how, names, where, leave | Desktop icons: list_icons, move_icons (saved first, undo restores exactly), arrange. Organise a folder's loose files into sub-folders (by kind, topic, project or month) with a preview: plan (nothing moves), apply (after the user agrees), undo (put the last tidy-up back). |
| `teach` | action, goal, title, narration | Learn a task by watching the user do it once, then save it as a skill Mint can follow later. |
| `tutor` | action, task, app | Teach the user a task on screen instead of doing it: Mint plans the steps, points at each control with an arrow and a note, waits until the user has done it, then shows the next. |
| `meeting` | action, video, title, which, show, everyone | Record a meeting/call on this Mac without a bot (the user's microphone and the call audio as two tracks), then a transcript and notes (summary, decisions, action items, quotes) saved in Mint's Meetings folder. |
| `copilot` | action | Mint Copilot on a call: on / off / status. Private text cards with suggested answers when someone asks the user a question; never speaks into the call. |
| `briefing` | focus, news_topic | The user's day in one spoken summary: today's calendar, reminders due, the newest mail (what needs them), unfinished tasks, today's meetings, the weather and a few headlines. |
| `web_answer` | question | Look something up in one call, ready to say: a few plain sentences and the sources (Google Search grounding on a fast text model, 8 s limit). Declared in every voice session; `web_search` + `read_url` are the fallback. |
| `weather` | place, when | The weather in one quick call: temperature now, today's high and low, the sky and the chance of rain; `when` is now/today or tomorrow. Declared in every voice session, so no `find_tools` or search first. |
| `shortcut` | action, name, input | Run one of the user's Apple Shortcuts by name (Home scenes and lights, Focus, music, their own automations), optionally with text input, and get its output; or list them. |
| `find_screenshot` | query, open | Find screenshots by the text or things in them (an invoice number, an error, a booking, a chat), wherever they are saved. |
| `translate_screen` | target, show | Translate the foreign text in the front window (any language or script, even in images) and show it in place: each paragraph covered in its own colours with the translation written over it, for a minute. |
| `mail` | action, number, say, count | The Mail app's inbox, smarter: triage (sort the newest messages into needs a reply, to do, FYI, newsletters, promos, with one line each) and draft_reply (write a reply to message `number` in the user's own style, from what they say, and open it as a draft - never sent). |
| `mac` | control, value, minutes, app, app2 | The Mac's own switches: brightness (up/down/0-100), keep_awake (on with minutes, off, status), focus (Do Not Disturb on/off), window (layout of the front window or of `app`: left_half, right_half, top_half, bottom_half, top_left/top_right/bottom_left/bottom_right, left_third, center_third, right_third, left_two_thirds, right_two_thirds, maximize, almost_maximize, center, restore, fullscreen, next_display, previous_display, larger, smaller, and the rest of `mint.tools.windows.LAYOUTS`; app_grid/app_columns/app_rows/app_main/app_stack = all windows of `app`; all_grid/all_columns/all_stack = every app's; split = `app` left and `app2` right), music (resume/pause/next/previous in Spotify or Music), night_shift (on/off), wifi (on/off/status), show (desktop, mission_control, launchpad, hide_others, minimize), settings (open a System Settings page: displays, sound, wifi, bluetooth, battery, notifications, focus, privacy, keyboard, trackpad, general, appearance, wallpaper, network, storage...); on/off/status: hidden_files (in Finder), file_extensions, dock and menu_bar (on = auto-hide), desktop_icons and widgets (off = hidden), stage_manager, true_tone, natural_scroll; screen_saver. |
| `screen_record` | action, target, app, region, audio, mic, confirm, reveal | Record a video (.mp4) of the screen, one window or a part of the screen, saved in Mint's Videos/Recordings folder. |
| `track` | action, what, target, goal, which | Keep an eye on something and tell the user the moment it finishes, even hours later: a browser download, a Claude Code session finishing its turn (or waiting for approval), a reply in the ChatGPT app or a chat/session in the Claude app finishing, a command in Terminal or iTerm, an upload/render/export in any app's window (judged from the window against the goal), or a file appearing. |
| `show_card` | title, subtitle, number, unit, items, icon, tint, more | Show an answer as a card that grows out of Mint's orb: a count as a big number, or a short list (files, emails, downloads, events, results) with icons. |
| `dictation` | action, count, paste | The user's recent dictations (Wispr-style: hold a key, talk, the text is typed at the cursor). |
| `edit_video` | instruction, source, extra, output, open | Edit a video file by instruction: trim/cut parts, remove silent parts, speed up or slow down, make it vertical (9:16) / square / 4:5, crop black bars, rotate or flip, resize (720p...), burn in captions (transcribed), mute or change volume, add background music, join clips, fade in/out, compress under a size, make a GIF of a part, or extract the audio (mp3/m4a/wav). |
| `video_info` | source | A video's length, resolution, shape, frame rate, sound and file size. |
| `ocr_copy` | source, path, lines, save_to | Read the text of the front window, the whole screen, an image or PDF (scans too), or a picture on the clipboard, with the Mac's own text recognition (any language), and copy it to the clipboard in reading order, paragraphs kept. |
| `data_to_sheet` | source, path, what, name, save_to, data, open | Turn a table or list of data into an Excel .xlsx (numbers as numbers, dates as dates, a bold frozen header, one sheet per table) and open it: from the front window or screen, a PDF, image, Word, text or CSV file, a web page (its URL in path; fetched here, it does not need to be open), or what is on the clipboard (copied cells, text or a picture). |
| `convert_document` | path, language, format, open, status | Convert a document (PDF, scanned PDF, Word, RTF, text, Markdown, HTML, image) into Word (docx), PDF, Markdown, text, HTML or RTF, keeping headings, lists, tables and paragraphs; optionally translate it into another language (Hindi and other scripts included). |
| `notifications` | action, app, query, index, match, text, send, limit | The user's macOS notifications (Notification Center): what they missed, read them, filter by app or words, open one, dismiss one, clear them, or reply inline (Messages/Slack). A reply is sent at once only when you said it word for word ("reply to Alex saying on my way") and the name you gave is the sender's. Otherwise, also when Mint words it differently, it is typed, left unsent, and Mint asks; "yes" or "send it" then sends exactly that reply. Stop holds back a reply you had asked for, too. In a language where Mint doesn't know your yes, say "send it" or press Send yourself. |
| `undo` | action, count, match | Undo what Mint itself did in the last 24 hours, newest first: switches (brightness, volume, mute, dark mode, Do Not Disturb, Night Shift, keep awake, Wi-Fi, hidden files, the Dock and the other quick switches), window layouts, text Mint typed or rewrote, clipboard changes, files Mint moved/renamed/trashed/created/edited, tidy-ups, reminders and notes Mint created, Mint's own settings. |
| `update` | action | Hey Mint's own updates. |
| `agent_app` | app, action, prompt, name, chat, project, new, wait, timeout, count, what, page, more, session, view | Use the ChatGPT or Claude desktop app: see whether it is busy and which chat is open, read the latest reply or the last messages, list chats/projects/Claude Code sessions, open one, start a new chat, send a prompt (only when the user asked) and wait for the reply, or press Stop. |
| `calculate` | expression, numbers | Exact arithmetic: an expression ('1200.50 + 85 + 310.49', 'round(49.99 * 0.79, 2)', '(3840 - 1200) / 4') or a list of numbers to total (gives total, average, min, max). |
| `merge_folders` | folders, into, older_folder, remove_empty | Merge folders into one, flat (files in subfolders too): the newest copy of each file name stays, older copies go to an 'older' subfolder with their real names, emptied folders are removed. |
| `make_image` | action, prompt, style, count, path, image | Make pictures with Apple's Image Playground (on-device Apple Intelligence) and work on the picture card that shows them: create from a description in a style, change the picture by description, save a copy, draw another, improve the prompt, copy, close the card, or open it in the Image Playground app. |
| `make_shortcut` | action, description, plan_id, name | Make a new Apple Shortcut (Shortcuts app) from a plain description: plan the steps first and read them back, create only after the user agrees (they click 'Add Shortcut' once). |
| `task` | action, steps, under, after, text, which | Manage the current multi-step task (started with plan_task): add_steps (new steps at the end, after a step, or as sub-steps `under` a step that turned out bigger), replan (replace the steps not done yet), note (keep a finding for later steps), pause, resume (a paused or unfinished task - after a restart, a stop, or 'where were we'), list (unfinished tasks), abandon. |
| `recall_history` | question, when | Look back at what happened: past conversations, what Mint did and found, agents' results, tasks, automations and videos watched, by date. |
| `automation` | action, name, trigger, time, days, every_minutes, between, folder, pattern, app, minutes_before, match, do, how, agent | Things Mint does by itself: on a schedule (at a time once, daily/weekdays/some days at a time, every N minutes) or when something happens (a new file in a folder, an app opens, N minutes before calendar events). |
| `watch_video` | source, question, at, frames, fresh | Watch and understand a video in seconds: a YouTube / X / Vimeo / Loom / TikTok / Instagram link, a video or audio file, or - with no source - the video page in front, the video selected in Finder, or the newest screen recording. |
| `screenshot` | what, target, title, size, copy, save, name, path, format | Take a screenshot and save it as a file (and copy it to the clipboard). |
| `clipboard` | action, text, path, index, count, kind, indexes, label | Manage the clipboard. |
| `read_file` | path, start_line, max_chars | Read a file on this Mac: text, code, Markdown, CSV, JSON, PDF, Word/RTF/Pages-exported docs. |
| `write_file` | path, content, mode, find | Create or change a text file (notes, code, Markdown, CSV, HTML...). |
| `find_files` | query, folder, kind, content, days, modified_from, modified_to, sort, limit | Find files and folders by name or content with Spotlight, newest first. |
| `file_action` | action, path, to | Do something with a file or folder: open (in its default app), reveal (in Finder), info, move / copy / rename (to `to`), make_folder, trash (moves it to the Trash - only when the user asked to delete it; it can be restored from there). |
| `web_search` | query, max_results | Search the web and get titles, links and snippets - for facts, news, prices, docs, anything current. |
| `read_url` | url, max_chars | Fetch a web page or text URL and get its readable text, without opening it on screen. |
| `browser` | action, target, text, browser | Full control of the web browser (Chrome, Safari, Brave, Arc, Edge) - faster and surer than clicking pixels. |
| `scroll_to` | target, where, direction, amount | Scroll so something is visible, in any app: `target` is text or a control to bring into view (scrolls a long list or page until it appears). |
| `menu` | path, action, app | Use the app's menu bar - every command an app has is there, with its keyboard shortcut. |
| `wait_for_text` | text, seconds, gone | Short wait (seconds, at most 2 minutes) for `text` to appear in the front window - or to go away, with gone=true (a 'Loading…' or 'Exporting…' label, a dialog closing). |
| `pointer` | action | The user's mouse pointer: where (what is under it - the control, its app, nearby text) or click / double_click / right_click right where it is. |
| `quit_mint` |  | Quit Mint itself completely - the assistant (you), everything you started (sub-agents, Codex, preview servers) and the screen-control engine - when the user says 'quit Mint', 'turn yourself off', 'shut down Mint', 'close Mint'. |
| `run_applescript` | script | Run an AppleScript for apps with a scripting dictionary: Finder, Music, Notes, Reminders, Calendar, Mail drafts, Safari/Chrome tabs, System Events UI scripting. |
| `fix_hearing` | heard, meant, forget | Remember a word or name you misheard, so it is heard right from now on. |

125 tools.
