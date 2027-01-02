# Changelog

## Unreleased

- **The website shows more of Hey Mint.** [Features](https://hey-mint.pages.dev/features), with a page for voice control, your phone, coding
  agents, automations, teaching, your notch and documents. [What's new](https://hey-mint.pages.dev/whats-new), with the big releases and the
  launch. And six more [comparisons](https://hey-mint.pages.dev/compare): Alcove, Alfred, Apple Dictation, VoiceInk, Fathom and ChatGPT.
- **Mint Sound 1.1: Boost, for when 100 % isn't enough.** A row under the Mac's slider makes everything louder: 150, 200, 300 or 400 %. It is there when you need it
  and ends by itself on another output or after ten quiet minutes. By voice ("boost the Mac to 200"), a key or the widget too. Apps past 100 % sound cleaner: loud
  parts are turned down just before they come, instead of being cut.

## 1.22.3 (2027-01-02)

- **Stop also holds back a reply you had asked for.** After Stop on the screen, a reply to a notification that Mint was still working on is typed at
  most, and Mint asks. So is one that ends in "never mind", "forget it", "cancel that" or "hold on".
- **Clipboard window:** a Save that takes longer than half a minute after you closed the window no longer ends in a hidden error.

## 1.22.2 (2027-01-01)

- **A reply to a notification goes out only when you asked for it.** "Reply to Alex saying on my way" sends those words at once. If Mint words it
  itself, or anything is unclear, it types the reply, leaves it there and asks; your "yes" or "send it" then sends exactly that one. "Don't send it"
  holds. The same goes for Telegram, email, a reply step in a routine of your own, and background jobs, which ask again if you have said anything
  since. Until now nothing checked what you had said.

## 1.22.1 (2026-12-31)

- **Mint Face ID 1.1.1: safer, and ready from the first look on.** Only Mint Face ID itself can open its safe now; faces you already taught
  it move over by themselves. It works out its face networks by itself, from memory, and only the exact ones it was made with. macOS no longer
  has to prepare them first. Please update.
- **Mint Shots 1.1.1:** if private things couldn't be looked for while quitting, the picture says so in its name and isn't copied.
- **Copied passwords stay out of spreadsheets and skills.** Putting the clipboard into a spreadsheet, or "learn this" from it, no longer uses a password
  or key you copied. In a longer text or a table it says [hidden] instead, also in a column named "Password", and Mint tells you.
  A lesson you record doesn't note such a copy, and the text read off a copied picture isn't read out when it holds one.

## 1.22.0 (2026-12-31)

- **The notch's search finds every file and folder on your Mac by its name,** as `find` in Terminal does: also in hidden folders, in Library, in
  `node_modules`, and what Spotlight doesn't know yet. The quick results come first, the rest joins them by itself. When there are more than fit, it says how many.
- **A copied password is hidden in the clipboard, too.** One word with small and capital letters, a digit and one of `! # $ % ^ & * ? ~` now
  shows as "Secret", is never saved to disk and is gone after 15 minutes, like keys and tokens already were. Copies like that from before are
  deleted from the history, also the rare one that only looks like a password, such as a game tag; what you pinned stays, so unpin a password yourself. File names, links, versions and most code are left alone.
- **The clipboard's answers hide them, too.** "Put my last copies in a file" leaves them out, the clipboard card in
  Telegram hides them, and "what's on my clipboard" says only that it looks like one (in a longer
  text, the words that do are left out). An old pinned password is listed as "hidden password 1".

## 1.21.0 (2026-12-31)

- **Paste a file into the notch's search and there it is.** Copy a file or folder in Finder and press ⌘V in the search box: exactly that one,
  at once, with Open, Show in Finder and Copy path next to it. A pasted path works too.
- **Copy path** is a tile now when you drag a file to the notch, and in the shelf's right-click menu. ⌥⌘C copies the path of a search result.
- **New: Mint Ports. See what is running on your Mac, and stop it.** Every server, database, Docker container and virtual machine in one clean
  list, with the name of its project instead of "node": its ports, how much memory and processor it takes, since when, and who started it. Stop one
  with a click and its port is free; if something starts it again, Mint Ports says what, and can stop that too. Containers start, stop and restart
  there, with their live log. Servers you reach over SSH are on the third page. What macOS itself needs is kept apart and can't be stopped.
  <kbd>⌃⌥N</kbd> opens it, or say "what is on port 3000".

## 1.20.0 (2026-12-31)

- **Drag a file to the notch and open it in a Mint app.** Next to AirDrop and your File actions there is now a tile for every app that can open
  it: *Studio* and *Sketch* for a video or a picture, *Shots* for a picture, *Convert* (Mint Video) for a video, *Compress* for anything, *Unpack* for
  a zip, *Uninstall* (Mint Clean) for an app. Drag several files at once and they go in together. Only apps you have installed and switched on show;
  each has a switch for it on its page.
- **All your File actions are there, too,** also those that ask for a number, such as *Under a size*, and *All actions* opens the rest. The notch
  grows for them.
- **For makers of Mint apps:** `files` in `app.json` says what your app opens, and Mint shows its tile.
  [How it works](mint-apps/README.md#let-people-drag-files-to-your-app).
- **The Mint apps page is a store.** *Get apps* opens with a few featured apps, the categories and what is new, then a short shelf for each
  category. New categories: Sound & music, Writing & text, Focus & time, For developers, Just for fun. A second menu shows only what you don't
  have or what is new.
- **On your Mac is a tidy list,** made for many apps: by category, each app with its shortcut and a switch. Point at one to open or pin it. New
  versions are on top, with *Update all*, and a menu shows what is switched on, switched off or pinned.
- **Install with Homebrew:** `brew install --cask shivatmax/tap/hey-mint`.
- **A page for every Mint app** on the website, with what it does, how it compares and who should pick something else. And
  [comparisons](https://hey-mint.pages.dev/compare) with Superwhisper, MacWhisper, Otter, Raycast, Siri and NotchNook.

## 1.19.0 (2026-12-31)

**A security release.** We read the whole of Hey Mint the way an attacker would, and closed what we found. We know of nobody who was
harmed. Please update.

- **Only your own words allow something risky.** A web page, an email, a file or a helper's own notes can no longer pass for you when Mint is
  about to send, delete, buy or replace something. That holds for background jobs, automations and `mint --say` too. You may see a
  yes/no card where there was none before, but not for what you just asked for in your own words.
- **Read-only means read-only.** With *Read-only* on for Telegram or email, everything that could send, delete, buy, start a call or run an
  automation is refused, also in jobs that go on after the answer went out.
- **Email control checks the sender more strictly.** It works by itself with Gmail, iCloud, Yahoo and Fastmail. Outlook and
  Microsoft 365 addresses no longer work for this, as their mail doesn't say who checked the sender. Any other provider needs the setting
  `email_auth_server` first. Mint says in Settings when it refuses your emails, and why.
- **A file or message you forward to Mint from somebody else** is saved and shown with its buttons. What it says is never done by itself.
- **Private folders stay closed** however their name is written, and more of them are covered. A file that would run when opened is shown
  in Finder instead.
- **Scripts and commands that Mint writes** are read more carefully before they run. More of them ask you first, and some never run.
- **Mint reads pages on the internet, not on your home network,** unless you name the address yourself.
- **Programs on your Mac** can't answer Mint's questions for you, listen in through it, or slip into its browser connection.
  `mint --say` now tells you when no running Mint picked the request up.
- **Installing and updating:** the installer checks Hey Mint's signature on a download before it installs it. Everything the app is built from
  is pinned to exact, checked versions. The helper for online videos is fetched once more (about 75 MB) the next time you use it.
- **The website** sends the security headers browsers look for.

## 1.18.0 (2026-12-31)

- **Quick links in your notch.** A new widget for Home and your boards: a meeting link, an app, a folder, a question for Mint, one click away.
  - **Each at its own time.** The standup from 9 to 12 on weekdays, something else from 12, a link for one day or for the next hour. When
    its time is over, the next one takes its place. Drag along the line of the day to see how it looks at another time.
  - **In the right browser and the right account.** Pick Chrome, Brave or another browser, one of its accounts, or a private window. Mint opens the
    page only once the browser really is in that account.
  - **Apps can do something, too:** choose anything from an app's own menus, such as Notes ▸ File ▸ New Note.
  - Real icons, or a symbol, emoji and colour of yours. Right-click one to copy it or hide it for today.
- **Widgets as small as a button.** *Icon*, *Slim* and *Tiny* are new sizes for quick links, battery, clock, weather, apps, switches, your buttons,
  the counter and the focus timer. Four Tiny ones fit where one small widget was.
- **Widgets take turns.** Give a widget its own hours and let another one come in the same place: a link from 9 to 12, the weather the rest of the day.
  The line of the day shows who is there when.

## 1.17.0 (2026-12-30)

- **New: Mint Keyboard. Your typing sounds like a mechanical keyboard, in every app.** Choose one of 14 keyboards, from a deep thock to a sharp
  click, or a typewriter, bubbles, raindrops, a marimba, a drum machine. Or build your own: switch, keycaps, plate, case, foam and oil, and you hear
  each change at once. Click any key in its window to give it a sound of its own, also from a file. Sound packs made for Mechvibes work too. It is
  silent while an app uses the microphone, and in password fields. <kbd>⌃⌥Y</kbd> turns it on and off, or say "set the keyboard to typewriter".

## 1.16.0 (2026-12-30)

- **Use your Mint apps like Mac apps.** Turn on *Show as a Mac app* on an app's page (Settings ▸ Mint apps) and it gets its own icon in
  Applications. Open Mint Studio with ⌘Space, or keep it in the Dock or on the desktop. *Add all* on the Mint apps page does it for every app at
  once. It is off until you want it and takes no memory. All Mint apps have it, except the clipboard.
- **For makers of Mint apps:** `mac_app` in `app.json` says what the icon opens. [How it works](mint-apps/README.md#let-people-use-it-as-a-mac-app).
- **Mint sees small buttons and small print in your apps.** From the second look on, Gemini got the screenshot as a
  thumbnail and clicked beside small buttons. It now gets every screenshot whole. On drawn practice screens, five clicks a job,
  2 of 15 jobs worked before and 14 of 15 do now, just as fast.
- **"Done" means it is on.** Mint took the name of a switch on the screen for a yes, also when the switch was off. It now checks
  on or off, doesn't press a checkbox a second time by mistake, and knows words only typed in a search box from a search.
- **It keeps out of what is yours.** Password apps are left out of every picture and never read, also for your own requests. A
  question from macOS itself (may this app use the camera? your password?) is only answered by you. Mint asks before
  it presses a switch under Privacy & Security or runs a terminal command that deletes or changes the system.
- **"Löschen", "Enviar" and "购买" are asked about like "Delete", "Send" and "Buy".** In 18 languages: before, only the English
  words made Mint stop and ask when it works in apps by itself.
- **Shortcuts work on every keyboard layout.** On a French keyboard ⌘A was sent as ⌘Q. Mint now asks macOS where each key is.
- **A message of several lines is no longer sent after its first line,** and an address typed into the browser's address bar opens.
- **Mint knows what day it is** when it works in apps and on websites: "next Friday" is the right one.
- **A list that changed under the click:** when every row has the same button ("Remove"), Mint checks that it is still the same row.
- **Mint never types into a terminal that waits for a password.**
- **Keys and passwords are masked in Mint's logs** where they can be told by their label, field or shape.
- **"Stop" works in more languages** when it is all you say: "para", "arrête", "stopp", "стоп", "止めて" and more.
- **Where Google doesn't offer Gemini,** Mint says so and points to running on this Mac. It tries again only every few minutes.
- **Without Gemini,** Mint recovers by itself when its speech helper gets stuck.
- **The website, README and installer say that Mint needs no key.** They still called Gemini a must. A new page,
  [hey-mint.pages.dev/local-voice-assistant](https://hey-mint.pages.dev/local-voice-assistant), says what works on your Mac
  alone, on which Macs, and what Gemini does better.
- **The website and README say who makes Hey Mint,** with links to LinkedIn, GitHub and X.
- **Two small badges at the bottom of the website,** for Mac App Index and TryMacApps, two lists of Mac apps that ask for one.
- **"Update yourself" works on This Mac too.** Without Gemini, Mint said "I am already the newest version" without looking. It now
  asks its own updater, in several languages, and a made-up "I'm up to date" is looked up before it is said.
- **An update put in by a script ends the old Mint** and opens the new one. The old one went on running until it was restarted.
- **Mint Touch 1.1.0: a web page in the browser you choose.** Under the address of a page is a menu now with the browsers on your Mac. Choose
  **Only in Brave Browser**, for example, and two taps open that page there, whichever browser your Mac uses for everything else.
- **Mint Touch no longer changes the volume by accident.** Rest a finger on the edge for half a second, feel the small tick, then slide. A touch
  in passing does nothing. Its settings make that a moment, a second, or no rest at all, as it was before.
- **Mint Touch always shows the level.** Mint's notch could hang down over it, with coding agents at work above all. It is low in the
  middle of the screen now, over everything, and also shows when the volume is already at its end.
- **Mint Face ID 1.0.2: a button for the camera.** After it was removed and installed again, macOS had to be asked anew, but nothing on its
  page or in its window did that. **Allow** does it now, in both places.
- **A Mint app's page keeps up with its buttons.** Press **Allow** there, answer macOS, and the page says so right away.

## 1.15.0 (2026-12-28)

- **Mint runs without a Gemini key.** Choose *Run on this Mac* in the welcome window, or Settings ▸ AI models & agents ▸
  *What Mint runs on* ▸ *This Mac*. One download (about 2.7 GB) and Mint listens, thinks and speaks on your Mac: no key, no account, no
  limits, and your voice and screen stay here. Only what has to go out does: a web search, the weather, a site you open.
  It opens apps and sites, answers questions, reads your calendar, sets timers and reminders, looks at your screen, in
  many languages. It is made for Macs with 8 GB: nothing is loaded until you talk, it is let go soon after, and it steps
  aside when your other apps need the memory. Add a key later and Mint moves over to Gemini by itself.
- **It works on websites by looking at them.** MolmoWeb 2, an open model made for this, sees the page and clicks, types and
  scrolls like you do. In our test of twelve new jobs (book a class, report a sick child, change a delivery) the 4B model, for Macs
  with 16 GB, got ten right. The 2B one also runs with 8 GB, but is only good for a few clicks: it got two.
  Mint still asks before it sends, pays or deletes. Get it in Settings ▸ AI models & agents ▸ *This Mac*.
- **Choose the brain and the voice.** Qwen 3.5 (2B) is the light one. Qwen 3.5 (4B) also does short jobs
  inside your apps, step by step, and is for Macs with 16 GB. That part is early: check what it did. Voices: ten natural ones in 31 languages, or your Mac's own.
  Gemini is still the better choice for long jobs and research.
- **AI models & agents starts with one choice.** *What Mint runs on*: Gemini or This Mac, two cards, one click. The rest is
  optional and shorter: your own plan, your agents, your coding apps, and *More* for what you rarely change. The page is
  less than half as long, and nothing was taken away. After the download Mint moves to your Mac by itself.
- **The chat shows things in the order they happened.** Words, what Mint did, words. Several answers no longer run
  together in one bubble, and work in your apps shows as a line that says how it went: working on it, worked on it, paused
  because it asks you, stopped, or couldn't finish.
- **A search that is refused doesn't stop the job.** When the search engine turns Mint's own look-up away, it goes on
  searching in your browser instead of asking you for the address.
- **Mint gets ready while you speak.** With "Use apps by itself" on, "Open the Acme website on Brave, then..." already
  starts Brave behind your windows and looks the site up before the sentence is over. Nothing is clicked, typed or shown
  until you have finished, and "don't", "later" or "wait" start nothing.
- **Your hands come first.** Click, type or scroll in the app Mint is working in and it holds still, goes on 2.5 seconds
  after your last touch and looks at what you changed first. It no longer clicks with the real pointer while you are
  moving it.
- **Updates go in while the Mac is kept awake.** With "keep awake" on, or a Settings window left open, a downloaded update
  never installed itself, not even with nobody at the Mac. Keep awake is on again in the new version.
- **"Update yourself" does just that.** Mint could answer with the time, or search the web for its own version, and then ask
  whether you really want it. It now uses its own updater at once and asks nothing you have just said.
- **Website:** a wrong address now says the page isn't there, instead of showing the front page. The docs pages have
  titles that say what is on them, and the link to *File actions* on the Configuration page works again. The footer
  has the badge of the Open Source Alternatives directory.

## 1.14.0 (2026-12-27)

- **Mint gets things done in apps and on websites with only a Gemini key.** Using apps by itself was slow, gave up and
  sometimes said "done" when it wasn't. It now keeps one Gemini Live conversation open for the whole job and answers in
  about a second a step, where the ordinary free models took 6 to 60 seconds or were overloaded. "Set the hallway to 21
  degrees" on a test page took over 80 seconds without finishing; now it takes about 25. The voice you talk to keeps its
  own model, so it no longer changes in the middle of a job.
- **"Open the X website" opens the one you use.** Mint no longer makes up an address and waits for it. It looks at the
  sites you visited in that browser, your open tabs and the web at the same time, checks which of them answer, and opens
  that one. "The episode I watched last" or "the article I was reading" is looked up in the browser's history. When a
  site is gone, Mint looks for the same thing elsewhere and tells you it is a different site.
- **"Done" means it is there.** Before saying so, Mint has to name what on the screen shows each part you asked for.
- **"In a new document" never writes over the one that is open.**
- **Text typed over a selection no longer appears twice** in some apps ("milkmilk").
- **Buttons under a floating banner:** Mint clicks beside the banner, or closes it first, so an advert no longer gets
  the click. The same button several times ("two degrees warmer") is pressed that often in one step.
- **Long jobs go to the right helper.** When Mint starts working through an app click by click in the conversation, it
  hands the job over. If "Use apps by itself" is off, it tells you once that you can turn it on. Without a TypeSafe key,
  jobs on a website go there too: they took over a minute and often got nowhere.
- **Longer jobs in the background move along with only a Gemini key.** "Look this up and write it into a document" did
  two steps in four minutes while Google's ordinary models were overloaded. Mint now also asks a Gemini Live model when
  the ordinary one hasn't answered in 2.5 seconds (6 for a job that needs thought), and takes the first answer: about two seconds a step.
- **A finished request stays finished.** Asked for three things one after the other, Mint could do the first two again
  together with the third.
- **"Keep the Mac awake" stays on when Mint restarts** (an update, a crash, *Restart Mint*). It used to end without a word,
  and asked again, Mint answered "I just did that". When Mint says the Mac is kept awake and it isn't, it is now told so
  and switches it on.
- **Looking in the browser's history leaves your tabs alone.** With no window open, Brave and Chrome bring your last tabs
  back into the first new one; Mint then tried to close that whole window.
- **It begins instead of asking what it is for.** "Is this for work or personal?" is no longer a reason to stop before
  anything is done.
- **A button that finishes something is pressed once.** Pressing Equals again "to be sure" turned a right 736 into 92.
- **"In TextEdit" means open in TextEdit.** A longer job that wrote a file for an app now opens it there too.
- **One pair of hands.** While that job runs, Mint no longer also clicks and types in the same page, and text for a page
  never goes into the browser's address bar.

## 1.13.2 (2026-12-27)

- **Mint knows more buy buttons.** "Order now", "Place your order", "Complete purchase", "Check out", "Pre-order" and
  "Make payment" are now treated like "Place order": on web pages, in menus and in scripts Mint presses them only when
  you asked to buy, and asks you when it isn't sure. A task it does for you in the browser stops there and asks first. A
  long button that ends in "...black, buy now" no longer slips through. "Order it, no wait" and "order it, I'll confirm
  it myself" now hold "Place order" and "Buy now" back too. "View order", "Purchase history" and "Check out our blog"
  open as before.
- **The same check for clicks in other apps.** When Mint clicked inside an app (a named button, words on screen, a spot
  you described), nothing stopped it from pressing "Place order", "Send" or "Delete" that you hadn't asked for. It now
  reads the button it is about to press and asks you first. "Order" columns, Arrange > Order, "Close" and "Send to Back"
  work as before, and so does most of what you ask for by name. "Write to Alex but don't send it" now types the words and
  leaves them there, even when Mint would have pressed Return.
- **When Mint isn't sure about a button in an app, you get a card.** A saved skill, a routine or a request in other words ("ise
  bhej do") may not say "send". Mint then shows the card you know from deleting, with Yes and Don't, and goes on when you
  say yes. The yes is for that one button: if the window changed meanwhile, nothing is pressed. A yes to "Shall I send it?" counts too.
- **Some questions are no longer read as orders.** "Can I order this online?", "order kar diya kya?", "send karne se
  pehle dikhao" and "why did it send twice?" could let Mint press Place order or Send. They don't now. Return after typing
  no longer presses a window's Place order button, and Command-Return in Mail, Slack and other chat apps counts as Send.
- **Copilot keeps a call on your Mac when you asked for that.** With Meeting transcripts set to On this Mac and no speech
  model downloaded, Copilot still sent the call's sound to Gemini. It never does now: it tells you to download a model in
  Settings ▸ Mint apps ▸ Dictation instead, or that the model keeps failing. In Mint Lite, choosing On this Mac during a
  call now also stops the live transcript from using Gemini, from the next words on.
- **The privacy page says where your dictation goes.** It said your voice always goes to Gemini. When a speech model
  on your Mac writes it down, it doesn't. The page now lists each case for dictation and meetings: on this Mac, by
  Gemini, and with the AI clean-up, which sends the text and not your voice. The README, SECURITY.md and the guide are
  corrected too.

## 1.13.1 (2026-12-27)

- **The calendar has more depth.** On Home and as a widget: today is lit, every event is a card in its calendar's colour (stronger while it is on), and
  dots under a day show which calendars have something then. As a widget it no longer cuts off the dates when it is narrow, it comes beside Mint when
  there is room, and adding another widget only takes the calendar away when that one gets its place.
- **The website's yellow button is Install now.** A click copies the line for Terminal and shows the three steps. Installing this way
  skips the "Open Anyway" step in System Settings. The app as a file is still there, one link below.

## 1.13.0 (2026-12-27)

- **Mint Sketch, a new Mint app** (Settings ▸ Mint apps ▸ Get more). Paste a picture in a chat or a mail, and a small **Edit** button shows on it: click, draw,
  press Return, and your sketch takes the place of the picture. It works with dropped files too, and where an app or a website asks you to choose a file.
  Or press ⌃⌥P after copying a picture or taking a screenshot, and it opens at once: draw, write, point with arrows and numbers,
  blur what is private, or let it find email addresses, phone and card numbers, passwords and faces. ⌃⌥A takes a picture of a part of the screen first. Return pastes the result in the app you were in. Videos work too: each mark
  shows when you want it, and the video can wait while you explain. The file you opened is never changed.
- **Mint Studio, a new Mint app** (Settings ▸ Mint apps ▸ Get more): press ⌃⌥O and record your screen, a window or an area, with your voice and your face. It is edited when it
  opens: it zooms in where you clicked, the pointer moves smoothly, and the noise is gone. **Make it good** cuts the pauses and adds captions if you want.
  It also does twelve quick jobs on any video, picture or sound: remove the background, add captions, clean the sound, cut the pauses, crop, make it tall,
  make a GIF, hide something, pretty screenshot, take out the sound, faster or slower, join. With captions you can cut a video by
  deleting words from its text. Everything is done on your Mac, and your files are never changed. Captions, and cutting by words, need macOS 26.
- **Mint Shots, a new Mint app** (Settings ▸ Mint apps ▸ Get more). Press ⌃⌥4 and the screen stands still: click a window or drag over a part, and the picture is copied and
  saved. Draw on it, hide private things for good, put it on a soft background, pin it, or drag it into any app. It also takes pages longer than the screen, copies text and QR codes
  from anything you see, records the screen with its sound, and makes GIFs. Everything stays on your Mac.
- **A picture that Mint Shots saves and copies is in your clipboard history once**, as a screenshot, not twice. The same in Mint Drops 1.0.3.
- **Mint Sound, a new Mint app: a volume of its own for every app.** Click the sliders in the menu bar: every app that plays has one, up to 150 %.
  Mint remembers each. **Add an app or website** sets Slack or Google Meet before they make a sound (websites in Chrome, Brave, Edge and
  Safari; the browser has the website's volume while it plays). Send one app to the headphones and the rest to the speakers, let the other
  apps get quieter during a call, or say "set Spotify to 30". Mint's own voice has a slider there too, from the start. In Settings ▸ Mint apps ▸ Get more, for macOS 14.4 and later.
- **How loud Mint speaks:** a slider in Settings ▸ Voice ▸ Speaking, for its voice alone. It works while Mint is speaking.
- **For makers of Mint apps:** a command can take words by voice (`takes` in `app.json`), an app can have logos of its own (`Pictures/`), and it
  can show and change how loud Mint speaks (`"voice": true`).
- **A failed install keeps the Hey Mint you had.** The install command used to remove the old app before it copied the new one, so a full disk
  or a damaged copy could leave you with none. It now copies and checks the new one first, then swaps them.
- **The calendar as a widget.** **Your week** is in the list of Customize your notch: the days on top and what is on under them, as Home always had
  it, in five sizes, and it is one of the widgets you begin with there. So Home can have the calendar and your switches, the sound or anything else beside it. Adding a first widget to Home
  no longer takes the calendar (or the battery) away.
- **Find a Mint app quickly.** Settings ▸ Mint apps has a search field: type a name or what you want to do ("zip", "screenshot") and only
  the apps that fit are left. **All**, **On your Mac** and **Get more** are one click apart, and a menu shows only one kind, such as
  Files & clipboard or Pictures & video. The bar stays in sight while you scroll.
- **One name: Hey Mint.** The project lives at github.com/shivatmax/hey-mint, and the README, the website's front and comparison pages and the
  headings of the docs say "Hey Mint" in full. So do the names of the releases. Old github.com/shivatmax/heymint links and the updater in installed copies keep working.
- **Mint Clean: a new add-on that frees up storage and memory** (Settings ▸ Mint apps ▸ Get more). It finds caches, logs, old installers and
  developer downloads; shows what fills the disk, your biggest files and files that are there twice; uninstalls apps with everything they kept,
  also what long gone apps left behind; and offers to quit apps that hold memory while you don't use them. You see everything first, it goes to
  the Trash, and one click puts it back, also days later. <kbd>⌃⌥L</kbd> cleans up quickly, <kbd>⌃⌥Q</kbd> frees memory. Five colour themes, dark or light.
- **A notch widget for it: Room on your Mac.** How much storage is free and how much memory is in use, with a button for each. It is in Customize notch when Mint
  Clean is installed.
- **Mint Touch 1.0.2: two taps on the frame of the screen are recognised.** A tap in everyday use differs a little from the ones in the lesson, and the
  lid still swings when the second one comes; both made it miss nearly every double tap. A tap on the frame in the last part of the
  lesson no longer spoils it either. What you taught it stays: no need to teach it again.
- **Mint Touch 1.0.3: quiet again after a slide or a tap.** After the first slide on an edge or tap in a corner of the trackpad, Mint Touch kept
  itself and macOS busy for as long as it ran, about half a processor core. At rest it uses next to nothing now.

## 1.12.0 (2026-12-26)

- **Customize your notch.** The open notch has a new tab, **Your boards**: widgets you choose and arrange yourself. Click the pencil on it (or
  Settings ▸ Customize notch, or say "customize my notch") and a window opens with your notch in it. Drag
  widgets from the gallery onto it, move them, pull a corner to make one bigger, and pull the notch's own corner to make it wider or
  taller. ⌘Z takes anything back, and **Save** keeps it all under a name.
- **A plain notch if you want one.** Switch off your boards right in the window: what you made is kept for when you switch them on again.
  Or pick **Just Home** under Versions: the notch as it always was.
- **Home is yours too.** Beside Mint on the notch's Home you can have your week, the battery, nothing, or widgets of your own, and Home
  grows with them. Choose which round buttons are under Mint and drag them into the order you like. It is the first page in the same
  window (the pencil on Home opens it there).
- **The notch can follow the app you use.** Off until you switch on **Follow the app I use** (in the window under With apps, or in Settings): until
  then Home always has your calendar, as before. On, with Spotify in front Home has the sound and a timer beside the player, with the Terminal or Claude your coding
  agents, with Slack what is next, and so on: calls, films, music, coding, chat, the web and writing, with any other app Home as you made it. Change
  what each group shows and which apps it is for, or make your own. During a film the closed notch stays plain, and alerts wait; point at
  it for the sound and the brightness.
- **Save versions of your notch.** **Save** asks for a name once and then saves into that version; it says **Saved** when there is nothing
  new. Go back to one with a click, start from a ready one, or reset Home, one board or everything. What you had before you switched is kept too (the last three).
- **Customize notch is a page in Settings**, second in the list: your boards on top, then everything the notch shows, what you can drag
  to it, and how it behaves. These were spread over Appearance & Sound.
- **17 widgets to begin with**: music, next events, reminders, weather, a focus timer, sound and brightness sliders, Mac switches, window
  layouts, recent copies, your coding agents, battery, processor and memory, a counter, day progress, clocks, your apps, and **My buttons**: buttons
  of your own that ask Mint something, run a shortcut, or open a link or an app. Each Mint app you installed has a widget too, in the app's own
  colour, with its buttons and switches.
- **Up to 8 boards**, for work and for home: swipe sideways in the notch to change. Five ready ones to start from, and you can copy a
  board to give it to someone.
- **Drag a window to the notch** and it opens with layouts: halves, thirds, full. Let go on one and the window goes there; a tint shows where
  before you do. You choose which layouts show (Settings ▸ Mint apps ▸ Windows). Needs Mint Windows.
- **Drag a file to the notch** and next to the shelf are the things to do with it: AirDrop, make smaller, convert, copy the text, zip.
  AirDrop always works; the rest needs Mint Files.
- **For developers: a widget is one small Python file.** `python scripts/widget.py new coffee "Coffee"` makes one that works
  ([how](mint/widgets/README.md)). A Mint app says in its `app.json` what is on its widget ([how](mint-apps/README.md)). So is something new to do with a dragged file ([how](mint/drops/README.md)).
- **Mint Touch, a new Mint app** (Settings ▸ Mint apps ▸ Get more). Slide a finger up the right edge of the trackpad for the volume, along
  the bottom for the brightness, or tap a corner twice. On a MacBook with an M2 or later you can also tap the frame of the screen, on the
  left, the top or the right, once you have shown it how you tap (about a minute). A tap can open an app, a web page or a file, press
  keys, run a shortcut and more; a slide can also change the keyboard light, the track or the desktop. Its window is a drawing of your MacBook: click a place, choose, and try it right there.
- **“Featured on Product Hunt”** at the top of the website and in the README, with a link to Mint's page there.

## 1.11.0 (2026-12-26)

- **Mint Clipboard 2: keep more, your way.** Choose how long copies are kept (1, 7, 14 or 30 days, 3 months, a year, or until you delete
  them), how many (up to 3,000) and how much space pictures may use. It was always 7 days and 150 clips, and 150 was often reached
  long before the 7 days; it starts with 500 now. Leave out pictures, files or whole apps, keep bold text and tables, pause it for a while,
  and clear only the last hour or today. A shorter limit says how many copies it deletes and asks first.
- **The clipboard window does more.** Each clip shows the app it is from. Show only links, pictures or one app. Just type to search; ↑ ↓ and
  Return paste, ⌘1 to ⌘9 paste at once. Right-click to paste in upper case or without formatting, open a link, or never keep copies from
  an app. A click can paste or copy, the window can open at the pointer, and it can be taller. Up to 100 pins instead of 20.
- **Dictation, Clipboard, Files and Meetings are real Mint apps.** Each has a version of its own and "What's new" on its page, and can
  be removed, with what it kept if you want. **Get more** brings it back at once, also offline. Your meeting notes always stay.
- **A copied key or token can no longer be pinned** from the clipboard window. Pins are saved on disk, and a key never should be.
- **Turn off just the voice.** Settings ▸ General has a new switch, **Voice**. Off, nothing listens for "Hey Mint", the microphone is off,
  answers come as text and the talk keys do nothing. The notch, the chat, jobs and dictation stay. By voice or chat: "turn off voice".
- **"Talk to Mint" is now called "Notch and chat"**, because that is what it turns off: the notch, the chat and the voice together. If you
  had it off, it stays off.
- **Less memory with the microphone off.** The wake word (about 40 MB) is no longer loaded while nothing may listen. Turn Voice off while
  Mint runs and it restarts by itself once, when nobody is at the Mac, to give that memory back.
- **Mint Video, a new Mint app** (Settings ▸ Mint apps ▸ Get more). Pick videos in Finder and press ⌃⌥X: they become videos that play on
  anything, get much smaller, or fit in 10, 25 or 100 MB to send. You see a picture of the result before you start, can play six
  seconds of it, and can keep only a part. Under **All settings** is what HandBrake can do: its presets, size, cropping,
  turning, noise, H.264, H.265, AV1 and more, sound tracks, subtitles and chapters. HandBrake's own free engine does the work; the app
  fetches it once (40 MB) when you click. Your own videos stay as they are.
- **An update waits for a Mint app too.** While Mint Video or Mint Compress is making files, Mint doesn't put a new version of itself in.
- **Get more is always there.** With every Mint app installed, the button and its part of the page were gone, so there was no place to
  look for new ones. Now it says that there is nothing more right now, and new apps show up when you open the page.
- **Mint Video 1.0.1:** the line on its tile is no longer cut off.
- **A call Mint can't write down is no longer recorded.** Without a Gemini key (or the voice model and your Claude, ChatGPT or Google AI
  plan), Mint used to record the call, show "Writing notes…" and then fail. Now it says what is missing: a small pop-up the first time a
  call comes and the first time you turn recording on, and a notice on Settings ▸ Mint Meetings until it is done, with buttons to add the
  key or get the voice model. Once it's there, calls are offered again, even the one you are on.
- **Meeting notes on your Claude, ChatGPT or Google AI plan work without a Gemini key.** The part of Mint that writes them did not know yet that
  you were signed in, asked Gemini instead, and failed without a key.
- **Small texts in the meeting pill** no longer lose their last letters.
- **The website counts visits** with Cloudflare Web Analytics, without cookies. PRIVACY.md and the docs say what it counts. The app
  still sends us nothing about how you use it.

## 1.10.0 (2026-12-26)

- **Slack huddles in the browser are noticed.** With Slack open in Chrome, Brave, Edge, Arc or Safari, Mint never saw a huddle: no
  button and no recording, even with Slack huddles set to Always. Slack puts a huddle in a window without a web address, and Mint only
  looked at addresses. The notes are named after the conversation, like "Huddle with Ana Ruiz".
- **Calls in the browser get their real name again.** Mint never received the titles of your browser's tabs, so a call without a
  calendar event was always "Google Meet call". Now it is "Weekly sync", if that is what the tab says.
- **A second Chrome no longer hides your call.** When a coding agent had its own Chrome open, Mint could look at that one instead of yours.
- **Only want the small apps? Turn the voice off.** Settings ▸ General has a new switch, **Talk to Mint**. Off, the voice, the chat, the
  notch and Mint's jobs are not loaded at all, which frees about 230 MB of memory, and nothing listens for "Hey Mint". Dictation, the
  clipboard, meetings, files, window shortcuts and the add-ons go on. Mint Switches lives in the notch, so it rests too. New people can pick
  "I only want the small apps" on the first page of the setup: no key needed, and dictation works with its free voice model. Turn it on
  again in the same place, or from the menu bar icon.
- **Switch off what you don't use.** Dictation, Clipboard, Files and Meetings each have an on/off switch now, together in Settings ▸
  General and on top of their own page. All are on, as before. One that is off doesn't run at all: its shortcut and its row in the menu
  are gone, and nothing watches for it. Without Clipboard nothing you copy is kept, and what was kept still goes after its 7 days; without
  Meetings your notes stay. Any single shortcut can still be cleared in Settings ▸ Shortcuts.
- **An update no longer cuts off a file being converted.** Mint waits until File Actions, a dictation or a recording is done before it
  puts a new version in.
- **Mint Compress keeps a photo's details on macOS 26.** A lighter copy of a big photo lost the name of its camera there. Comes with
  Mint Compress 1.0.1, which goes in by itself from Mint 1.8 on, unless you switched off its updates.
- **The one-line install comes first** on the website, in the README and in the release notes: it does macOS's "Open Anyway" step for you.
  The download is still there, right below.

## 1.9.2 (2026-12-25)

- **One small ask, once.** After Mint has finished a few jobs for you over a few days, a card asks if you'd like to star it on
  GitHub. It holds back when Mint can tell you're in a call or recording, and never comes back, whatever you press.

## 1.9.1 (2026-12-25)

- **The welcome tour shows the small apps** you can add, and Mint Face ID.
- **Fixed on macOS 14 and 15:** the tour at the end of the setup, and "What Mint can do", stopped half drawn.
- **New pictures.** The README and the website show the new Settings, the Mint apps page and Mint Face ID.

## 1.9.0 (2026-12-25)

- **Mint Face ID.** A new small app under Settings ▸ Mint apps ▸ Get more: look at your locked Mac, blink, and it unlocks. Teaching
  it your face takes about 15 seconds, and you can add other people, or more looks of yourself. The camera is on only while your
  Mac is locked and awake or you add or try a face, no picture is kept, and nothing is sent. Your faces and your password are locked with this Mac's
  Secure Enclave. After a few wrong tries, or three days, it wants your password. It is a comfort: Touch ID is safer.
- **For who makes Mint apps:** an app can ask for the camera, in its own name, and bring Core ML networks.
- **A shorter Settings sidebar.** Twelve rows became four: General, AI models & agents, Voice, and Appearance & Sound. Voice joins the
  microphone page and the speaking page, with a switch between them. Accounts, Connectors, Shortcuts, Memory, Privacy, Usage and
  Help are blocks at the bottom, always in sight. The apps you pinned are under the four pages.
- **Nothing is cut off any more.** The tiles in Settings (Connectors, Shortcuts, Skills & Memory) show their whole description and grow
  with it, the voice menu fits its names, and buttons and menu rows no longer end in "…", which looked like missing words. The dots
  stay only where something is going on ("Checking…").
- **The website answers more searches.** New pages put Mint next to Skydive, Wispr Flow, Granola and other notch apps, with prices,
  limits and when each was checked, and one page shows every Mint app. The comparison on the front page now says that
  Skydive answers in text on screen.

## 1.8.0 (2026-12-25)

- **Mint Widgets.** A new small app under Settings ▸ Mint apps ▸ Get more: 22 widgets for your desktop, in soft shapes and the colours
  of your wallpaper. Clocks, calendar, weather, notes, to do, habits, a focus timer, countdowns, birthdays, battery, storage,
  internet use, a calculator, the moon, a photo and more. Drag them where you like; most come in two or three sizes.
  Eight themes or your own mix change all of them at once, and each widget has settings of its own.
- **Mint Compress, a new Mint app** (Settings ▸ Mint apps ▸ Get more). Pick files in Finder and press ⌃⌥Z: they become one small zip
  that opens everywhere, or a 7z that is as small as it gets. Pick a zip, 7z or rar and the same shortcut opens it. A zip can have
  a password (AES-256), a big archive can come in parts, and photos and videos, which no archive makes much
  smaller, can go in as lighter copies. Your own files are never changed, and nothing is ever written over.
- **Mint Drops, a new Mint app** (Settings ▸ Mint apps ▸ Get more). Copy two things within a minute, screenshots too, and a small mint
  drop hangs at the top of the screen. Click it to see what you copied in the last two minutes, with previews. Click one thing to paste it, or
  pick several and paste them in your order. ⌃⌥B opens it for the keyboard. Nothing is saved: it is all forgotten after two minutes.
- **Mint Quit, a new small app under Get more.** Close an app's last window with the red button or ⌘W, and the app quits instead
  of staying open in the Dock. It asks you to save as always, and leaves an app alone that has a minimised window or one on another
  desktop, plays sound, is in a call, or is on your list of apps that stay open.
- **Mint apps, up front.** Mint apps have their own card at the top of the Settings sidebar: the icons of the ones on your Mac,
  and how many more you can add. **Pin** the ones you use most, on their page or tile, and they are in the sidebar right under
  it: Dictation or Meetings, one click away. On the Mint apps page, **Get more** goes straight to the ones you can add, and **Make your own** opens the guide.
- **Pick your apps while setting up.** The welcome window has a new page with the Mint apps as pictures, each with an Add button.
  Skip it if you like: they are in Settings any time.
- **Mint apps update themselves.** Like Mint itself: it looks twice a day, and a new version goes in while you're away from the
  Mac, and waits while the app has a job running. An update that wants a new permission waits for you to press Update. Don't want it? Turn off
  **Update apps automatically** in Settings ▸ Mint apps, or only for one app on its own page.
- **Less memory in the background.** The part of Mint that is always on takes about 40 MB when it starts and stays under
  50 MB after you dictate or open the clipboard, instead of 60 to 70 MB.
- **For who makes Mint apps:** `app.json` can have a `button` on the app's page and `apps`, a list of apps the user picks. It can
  ask for the calendar, and an app can bring checks of its own.

## 1.7.0 (2026-12-24)

- **Get more Mint apps.** Settings ▸ Mint apps has a new part, **Get more**: small apps that are not on your Mac until you click
  Install. Each has its own page, an on/off switch and Remove, and uses no memory while it is off. They are free, reviewed
  before they show there, and Mint installs only what is signed by its own maker.
- **Mint Windows and Mint Switches are now optional.** A new Mint starts without their tabs, menu and shortcuts; both are under
  Get more, and Install has them ready at once. If you use the window shortcuts, dragging, or the switches in the notch, they
  stay; if the Windows tab or menu is all you used, install Mint Windows once to have it back. "Put Chrome on the left" and "dark mode"
  work by voice with or without them.
- **Mint Peek, the first new one.** Rest the pointer on an app in the Dock and see its windows as pictures: click one to go there,
  close it or minimise it. ⌥Tab goes through all windows, not just apps, and typing finds one by name. ⌘Tab shows the windows of
  the app you are on.
- **Make your own.** An app is a folder in `mint-apps` with one small file that describes it and its Swift sources. Send a pull
  request and it can show up for everyone. The guide is `mint-apps/README.md`.

## 1.6.0 (2026-12-24)

- **Windows, the way Rectangle does it.** Mint now lays out windows itself: halves, corners, thirds, quarters, sixths,
  full height, larger, smaller, centred, the next display, and back to where it was. The open notch has a **Windows** tab
  with the usual ones as pictures, the menu bar icon has a Windows menu with all of them, and you can still just say it.
- **All windows of an app at once.** Put every Chrome window in a grid, side by side, one above the other, one big and the
  rest beside it, or in a stack. Or do it with every app's windows.
- **Shortcuts and dragging to an edge** (Settings ▸ Mint apps ▸ Windows): ⌃⌥← and the others, each one changeable, and a
  preview when you drag a window to a screen edge or corner. Press the same shortcut again for two thirds, then a third,
  or to go on to the next display.
- **Coming from Rectangle?** Mint takes over your choices from it. While Rectangle runs, Mint leaves the shortcuts and the
  dragging to it, so nothing moves twice. Quit Rectangle (there is a button in Settings ▸ Mint apps ▸ Windows)
  and Mint's work at once.
- **Mint apps: a tidier Settings.** The small apps inside Mint now share one page: Mint Windows, Mint Switches, Mint Files,
  Mint Dictation, Mint Clipboard and Mint Meetings. Each is a tile that shows what it does and opens its own options, and the
  sidebar is shorter. The clipboard has a page of its own now: open it, change its shortcut, choose where screenshots go,
  clear the history (it asks first). Search and "open the dictation settings" still take you straight there, "open
  settings" opens Settings, and "open my Mac's settings" means macOS's own.
- **Fixed: the Notes window opens every time.** Once closed, it would not open again until Mint was restarted.

## 1.5.4 (2026-12-24)

- **A word in passing is not a yes.** "Sort my files in alphabetical order" counted as asking for a "Place order" button,
  because the word "order" was in it. The same went for "check my mail" and Send, "open the payment folder" and Pay, and
  "reply, but don't send it". Mint now presses a button that buys, sends, deletes or closes only when you ask for that,
  and asks you when it isn't sure. Asking for a draft ("write an email to Alex") is not asking to send it.

## 1.5.3 (2026-12-23)

A release of repairs: every part of Mint was gone through for bugs, and the repairs come with tests.

**Talking to Mint**

- **A held key is heard.** After a rest, Mint's audio engine could stop while you held the key, and what you said was lost
  as "nothing heard". It keeps recording now, no longer mixes in old sound, and says so when the microphone never started.
- **A short network drop keeps the conversation.** A request with no answer is sent again instead of being dropped, and
  speaking again ends the wait to reconnect. After sleep, Mint starts a new connection and timers ring on time.
- **Long dictation survives a brushed key.** Touching Shift or Command well into a dictation no longer throws it away.
- **Dictate again at once.** A second dictation, started while the first was still being written, did nothing. Both are kept
  now and written in order. If you move to another app meanwhile, the first is put on the clipboard, never into the wrong app.
  No words are lost when Mint's own microphone starts in the middle of one.
- **Quicker on music, connected apps and drawing cards:** Mint can go straight to the right tool, without searching for it
  first.
- **Mint's own settings by voice.** "Turn off your clipboard history" changes Mint's setting, by the name on the screen,
  not something in System Settings. Asking whether something is on never switches it.
- **Recording your wake word** ends by itself in a quiet room.

**Meetings**

- **Your earbuds keep their full sound while a meeting is recorded:** Mint records with the Mac's own microphone when your
  earbuds are the default one. A microphone or speaker that goes away in the middle of a meeting is replaced.
- **Notes that failed are tried again**, up to three times. A silent recording gets no made-up notes. Two calls in a
  row are two meetings, each with its own name. A full disk is told, and a long meeting takes less memory.
- **The review panel never takes your keyboard**, and Return in another app can't run its items. An edit you were typing is
  saved before "Do selected". Copilot stays on when you mute yourself in a browser call.

**Before Mint changes something**

- **Only a clear yes counts.** "Okay, don't" was taken as a yes. It isn't any more, nor is a new request that begins with
  "ok". A spoken yes waits a moment in case you go on, Hindi answers are understood, and an old yes expires.
- **A stopped drag or paste is reported as stopped**, not as done.
- **A yes is for the one thing it was asked about,** not for the Delete button of the next row. Overwriting a file asks also
  when you gave only its name.
- **Two notes with the same title** are a question, not a guess, before Mint changes or deletes one.
- **"No answer" is not "failed".** When an app or a page answers too late, Mint says it may have been done and looks first,
  so a note, message or draft isn't made twice.

**Your files and clipboard**

- **Pasting gives your clipboard back whole,** pictures and files too.
- **Long keys are kept whole.** A password or key longer than 128 characters, saved with "save this key", was cut short in
  the Keychain. If you saved one like that, save it again.
- **More careful with files:** exporting a Google Doc no longer picks up another PDF that was downloaded meanwhile, a second
  video with the same title is really downloaded, a tidy-up that was cut short can be undone, and "2,5" in a sheet no
  longer turns into 25.
- **Merging folders keeps documents that are really folders in one piece** (some Keynote files, an Xcode project), and
  nothing takes a name that is in use. A spreadsheet is saved in one step, so a crash can't leave half of one. Undo says so
  when only part of it worked.
- **Settings and memory survive a damaged file.** The damaged one is kept beside and the last good copy is used. "Forget
  everything" removes the copies too.

**Mint on the screen**

- **Stop really stops:** dragging, typing and scrolling end at once, and the mouse button is never left held down.
  Slow text fields don't get the text twice.
- **Recording an area works on a second display.** The last picture Mint looked at is no longer left on the disk.
- **Settings:** permission rows show at once with "Checking…" ([#15](https://github.com/shivatmax/heymint/issues/15)), the
  menus show what is in effect, and an open window follows changes made by voice. A Telegram bot token pasted there is
  still there after a restart (paste it once more if Telegram went quiet), and a Wi-Fi sign-in page no longer leaves the
  key check hanging.
- Answer windows open over a full-screen app, long titles and chat rows are no longer cut, and the little Mint moves along
  when you change displays.

**Lighter over days**

- Every click and drag leaked a little memory, thousands of times an hour. That is fixed at its root, and closed cards let
  their pictures and timers go. Mint also clears its own old compiled files, and its records of what was done have a size limit
  and can be read only by you.

**Agents and automations**

- A Claude Code request that is only trying again isn't shown as failed. Automations "before an event" notice
  meetings added later. A stopped command leaves nothing running, and Mint never types into a terminal whose agent has quit.
- A "before a meeting" automation runs once per meeting, also when Mint is restarted in between.
- "Pause everything" also holds a change to a finished build, and a job that cannot start ends instead of hanging.

## 1.5.2 (2026-12-22)

- **Your earbuds keep their full sound.** With Bluetooth earbuds connected, everything you played sounded thin and quiet for
  as long as Mint was open. Mint listened with the Mac's own microphone, but for a moment took hold of the earbuds' one
  too, and macOS kept them in call quality (16 kHz, mono). Mint now opens only the microphone it listens with, also in the
  background. (With Echo cancellation set to On, Mint may still use macOS's echo canceller, which can do this to earbuds;
  Auto, the default, doesn't use it while you listen through earbuds.)
- **A microphone you plug in is noticed** also when the one before it had stopped working.
- **Recording takes of your wake word** follows the same rule and doesn't switch your earbuds to call quality.

## 1.5.1 (2026-12-22)

- **Setting Mint up with a coding agent works.** The instructions the README tells Claude Code, Codex or Cursor to read
  were missing from the repository. They are now in `docs/agent-setup/SKILL.md`.
- **A new README:** short, with moving pictures of what Mint does.
- **`./set-key.sh` keeps your other keys.** Run from a new clone, it replaced the installed app's whole key file, so keys
  saved in Settings (another provider's, a Telegram bot token) were lost. Now it changes the Gemini key only. Before the
  dependencies are installed it saves the key and says it is not checked yet, instead of stopping with an error.
- **[PRIVACY.md](PRIVACY.md) says more:** it now names the other AI providers you can add, web searches, weather and
  headlines, connected apps and model downloads.
- **A new website.** The landing page is made again from scratch around the notch: a live one you can try, with Mint on
  the page doing what you type (find a button, number everything you can press, compare, turn the lights off), a small
  moving scene for each big feature, the crew, a comparison with Skydive, Freefall and Boring Notch with its sources,
  and Download and Star always at the top. It says plainly that Mint is free with a free Gemini API key. It works on
  phones, in the dark, with Reduce Motion and without scripts. The docs are unchanged.
- **Mint stays light all day.** Every Settings window you had closed, and other leftovers, stayed in memory for as long as
  Mint ran (seen at 460 MB after five hours). They are freed now.
- **Less battery.** The on-Mac speech engine looked for work about 160 times a second while it waited, and a closed "show it
  on screen" window kept the display clock running. Both rest now.
- **Fewer made-up web pages.** Asked for "the page of the newest model", Mint could open an address it had made up, and say
  it was the right one. When you want the latest or newest and the address names one item (`phone-15`), it now looks on the
  web first. An address it wrote from memory isn't opened the first time when the site says there is no such page (a page
  behind your sign-in looks the same from outside, so a second try opens it).
- **Quicker start on some requests:** up to a second less before Mint picks its tools.
- **No question about a note that isn't there.** Mint looks for the note before it asks if it may delete, move or change it.

## 1.5.0 (2026-12-22)

- **Keep talking while Mint looks something up.** Ask for the weather, a file or your mail, and say something else
  before the answer is there: both are answered. Until now the voice model could lose the first request, or never hear
  the second.
- **More instant commands:** "scroll down", "a little more", "again", "open Safari" and, in a browser, "next tab", "new
  tab", "reopen the closed tab", "go back", "reload" and "zoom in".
- **Instant commands are quicker.** On a Mac with 16 GB of memory and a dictation speech model downloaded, the words are
  read on the Mac itself: "next tab" and "stop" act about half a second after you say them instead of a second and a
  half. They work without a connection on the talk keys, too.
- **See my screen while I talk** (Settings ▸ Permissions & Privacy, off by default). Mint gets a picture of the window in
  front as you start speaking, so "what does this error mean?" is answered about 0.7 seconds sooner. Never password
  managers or private windows, nor while you are in a password box.
- **"Which number?"** When several buttons share a name ("click Delete" with three of them), Mint puts a number on each
  and asks. Say "two" and it presses exactly that one, or tells you it has gone. Say "show numbers" to number
  everything you can click, then "click 12".
- **"Where is the export button?"** Mint outlines it and says where it is, and doesn't press it. It scrolls to one
  further down, and tells you the menu path for one that lives in a menu.
- **You see what you are saying yes to.** The "Needs you" card shows a small picture with the button outlined, and the
  real button is outlined on screen for as long as it stays in view. No picture is shown where there is a password box.
- **Screen work starts sooner.** When Mint plans several clicks and keystrokes in one go with Claude, it now does the
  first ones while the rest are still being worked out. A step that needs your yes still waits and asks.
- **A much smaller download.** The disk image is about half what it was (55 MB instead of 114), and the app takes
  188 MB instead of 310.
- **Two parts now come when you need them.** The voice lock's model (28 MB) and the Claude library for your own
  Anthropic key (3 MB to download) are no longer in the app. If you already use them, Mint keeps them or fetches
  them by itself after the update. New voice training needs the internet once. While the voice lock's model is
  missing, Mint ignores live speech (hold to talk still works) rather than letting anyone in.
- **Your voice data does what you say.** "Forget my voice" and Cancel now hold even while Mint is still learning your
  voice or renewing an old voiceprint: nothing is saved afterwards. While an old voiceprint is renewed the voice lock
  stays shut, and Mint tells you if it could not renew it.

## 1.4.0 (2026-12-22)

- **"Check for updates" really checks.** Mint could answer "I'm up to date" without looking; it now has to look first.
- **Switches in the notch.** A new tab in the open notch has the Mac's quick switches as tiles, each showing what the
  Mac really is now: dark mode, keep awake (right-click for 30 minutes to 5 hours), hidden files, hide the Dock, hide
  the menu bar, desktop icons, Do Not Disturb, mute, Night Shift, screen off and lock. More to add: file extensions,
  True Tone, Stage Manager, desktop widgets, natural scrolling, Wi-Fi and the screen saver.
- **Settings ▸ Mac switches** picks which ones the tab shows (or none: the tab can go altogether).
- **By voice too:** "show hidden files", "hide the Dock", "hide the desktop icons", "turn on Stage Manager"; "undo
  that" puts it back.
- **Keep awake ends with Mint.** It used to carry on after Mint quit, with nothing left to switch it off; and Mint no
  longer unloads itself while it keeps the Mac awake.
- **Quick voice commands say what really happened.** One that ran the moment you stopped speaking and failed could still be
  confirmed as done.

## 1.3.0 (2026-12-22)

- **Fewer needless lookups.** Sums, jokes and common knowledge are answered straight away.
- **"Look at my screen" sees the screen.** The picture now goes to the voice model inside the answer to its own
  `look` request. Sent separately, as a video frame, the model answered before it had seen it, describing a made-up
  or an earlier screen.
- **Several things at once.** Ask for more screen work while Mint is busy: up to six requests wait their turn and each
  gets its own answer. Change one that is under way ("make it Thursday instead") and Mint picks it up at the next step.
- **Background jobs finish what they start.** A job can now work in your apps: it waits for the screen, asks you when a step
  needs your yes, and reports what really happened. Before it says "done" it goes through every part again. Time spent
  waiting for you no longer counts against the job. Change one under way ("make it five instead") and that job
  changes; it used to start a second one beside it. The same job for someone else ("also do that for Globex") is a job of
  its own, and with two alike Mint asks which one you mean.
- **Nothing is lost on a restart.** Jobs cut off by a quit or an update are offered again; none starts by itself. One
  that is started again knows what was already done, so a mail isn't sent twice. Mint no longer unloads itself, or
  installs an update, in the middle of screen work.
- **Safer clicks.** Right before each click Mint looks once more: it follows a button that moved, and holds back when
  something else is there now.
- **Better at working in your apps.** Mint reads what boxes hold and whether things are ticked or greyed out (never
  passwords), reaches controls further down a list by name, notices sooner when it is stuck, is told the nearest real
  menu items when it guesses one wrong, and finishes short jobs a step earlier. Small windows on big screens are
  pictured closer.
- **Clear approvals.** The question names the exact button, menu, keys or text, and the app. A yes counts only for the
  request that asked, and ends when you change that request. Long text shows whole on the card; when it is too long to say
  aloud, only an answer on the card counts, not a spoken yes.
- **Stop from anywhere:** press Escape twice, or click Stop on Mint's capsule, which also shows how many requests wait.
  Saying "stop" now ends requests in line and open questions too.
- **"Needs you" stays on screen.** When Mint waits for your answer, a card shows the question with Yes and No; when it couldn't
  finish, one says why and offers Try again. VoiceOver reads both. Yes ignores a click in the first moment, so one meant
  for something else doesn't approve (the guard's card too).
- **Working in full screen.** macOS opens other apps on another desktop then, and Mint asks before it switches your
  screen. One yes now holds for 30 minutes ("stop" takes it back) instead of a question for every request.
- **Setup offers "Use apps by myself"** (off unless you turn it on), with three harmless things to try. The switch now works
  right away, from Settings too.
- **Setup keeps its place** when macOS asks to quit and reopen Mint after a permission. Esc closes setup for later instead
  of ending it.
- **Let other AI apps use Mint.** Tell Claude Code, Codex, Cursor or Claude Desktop "use Mint to …" and it hands the job
  over, follows it and reports how it really ended. Off until you turn it on in Settings ▸ AI models & agents; only your
  own click approves anything, and every command in Terminal or a code editor needs its own. Also a setup skill for coding agents, `llms.txt` and `mint --doctor --json`.
- **Do that again.** Mint can repeat a screen job it has done and checked: say "do that again", or ask again with other
  words ("add eggs to my list"). It works from the kept steps, without a model, and hands back to the usual one when
  anything looks different. What was typed isn't kept. Off by default: Settings ▸ General ▸ Repeating screen jobs.
- **Screen work with your own model.** In Settings ▸ AI models & agents, pick any model that can see pictures, including
  one on this Mac with Ollama, to look at the screen when Mint uses apps. A model on this Mac keeps your screen pictures
  on this Mac unless you let the usual models step in.
- **What Mint says it did, it did.** If it claims to have sent, added or saved something and nothing shows that it did,
  it corrects itself. It answers common knowledge directly, says when it isn't sure, asks when it didn't catch a name,
  and no longer repeats an old score, price or forecast as current. After an answer, an undo or a correction it stops
  instead of carrying on by itself.
- **A reply you cut off stays cut off,** and job reports and timers wait until you have finished speaking.
- **No lost words.** What you say while the connection drops is sent when it returns (or Mint says it wasn't), and Mint
  keeps listening while it reconnects. Stop and sleep drop what was still waiting to be sent. Talk that wasn't for Mint no
  longer makes it reconnect. Your own internet trouble no longer makes it switch voice models.
- **Timers can be cancelled,** and "how long is left on my timer?" is answered. A typed "cancel the timer" or "cancel my
  3pm meeting" is a request, no longer taken as "stop" (spoken too, when it is heard in one piece). "Cancel", "cancel
  that" and "cancel the job" still stop everything at once.
- **Stop in Hindi too:** "ruko", "ruk jao", "bas karo", "rehne do". The message about an outage stays silent in a call.
- **A voice or manner you ask for lasts for that conversation,** unless you say to keep it.
- **Better in the browser.** Another video or search on the same site opens as its own page instead of reusing the open
  tab. Mint can work on "this page", fills a whole form in one go and says which fields didn't take, goes straight to an
  address, reads the whole page instead of scrolling, waits for it to load, and finds buttons inside embedded parts.
  Reading a page keeps its footer and menu links. Searching, going to an address or opening a reply draft no longer
  asks first; sending still does.
- **"Already there" is checked.** Text typed into an app but never saved looked like a finished job; Mint now makes sure
  before it says so.
- **Nothing ends silently.** A quiet card and **Recent** in the menu bar show how work ended, including questions nobody
  answered. "Try again" and "carry on" know what was already done. "Undo that" after screen work says it can't be undone
  instead of undoing something older. "Stop what I'm doing" is in the menu bar.
- **Answer without your voice:** "Type an answer" on every "Needs you" card, which now covers background jobs, stays above
  recordings and dictation, and doesn't count time asleep or locked. If the question closed while you typed, the window
  says so and keeps your words.
- **Right key, right line.** Clicks land on the control Mint named, lines typed into an app on another desktop stay
  separate lines, and a job that stopped half way is checked before Mint says it is done.
- **"Forget conversations" clears Recent too,** also in the menu bar.
- **A stray comma in `custom.json`** no longer stops it loading, and Mint tells you when it can't read the file.
- **Plain words when it can't go on,** such as a refused Gemini key or no internet.
- **Typing stays where it began.** If you click another field or window, or switch apps, while Mint is typing a long
  text, it stops, says how much went in, and doesn't press Return. The rest is never typed somewhere else.

## 1.2.2 (2026-12-22)

- **Videos and music keep their volume while Mint waits.** With the voice lock on, Mint (and the Ear, while Mint is
  unloaded) waited for "Hey Mint" through echo cancellation, which makes macOS turn every other app down - even with
  the mic off. Now echo cancellation never runs with the mic off, and while another app plays sound Mint waits on the
  plain microphone; it comes on only once you talk to Mint.
- **The clipboard forgets an old pick.** Pasting or copying clears the selection, and every open starts with nothing
  selected (before, clips picked for one paste stayed picked and came along with the next one).
- **Cards you can close.** A long job's card in the notch (watching or transcribing a video, converting a file) has a
  ×: it hides the card for that job and the job goes on. Every × on Mint's cards is easier to see when the pointer is
  elsewhere.
- **Move the meeting pill.** Drag it anywhere by its body (it stays there, after a restart too; double-click puts it
  back), and "Writing notes…" has a × to hide it while the notes are written.

## 1.2.1 (2026-12-11)

- **New repository address:** the project lives at github.com/shivatmax/heymint. Links in the app, the guide, the
  install script and the docs now point there directly (the old `hey-mint` address still redirects).
- **Tests:** a connect flow in a test no longer leaves a background thread that calls Gemini during a later test, and
  the process-list test accepts a venv's Python under either of its names. A meetings test no longer leaves a meeting
  marked as being processed for the tests after it.
- **Other people's words are no longer written as "You" when the call comes out of your speakers.** The old check only
  compared words, so a copy the speech model wrote differently (muffled, another engine, a different cut) stayed in your
  lines. After the call, in the notes worker, Mint now also compares how loud your microphone and the call are over
  time (a loudness curve for each, read in chunks, a few MB for a two-hour call): when the microphone follows the call a
  little late and quieter, again and again at the same delay, the call is leaking, and the lines that are only that
  leak are dropped. Your own voice stays, also when you talk over the others, and with headphones (no leak found)
  nothing is dropped. The word check still runs afterwards as a safety net. Nothing runs while no call is recorded.
- **Read the call as it happens.** While a call records, the Notes window's Transcript tab for that meeting is a live
  transcript (You and Them, with times), marked "Live, rough - the full transcript comes after the call." It updates
  every few seconds, follows the newest line unless you scroll up, and is replaced by the real transcript when the
  notes are written. Say "show the live transcript" to open it. It reuses the 45-second live listening that already
  ran for action suggestions (same switch, same budget), saved to `live.jsonl` in the meeting folder; nothing new runs
  when no call is recording, and the window only refreshes while you can see it.
- **Meetings end and survive more reliably.** A Zoom recording stops at once when its meeting window has been closed
  for 8 seconds, even if Zoom keeps the microphone. A recording is tied to the processes that held the microphone for
  its call, so a second call in another app is not merged into it. If the recorder dies in the middle of a call it
  is started again as the next part (two restarts per two minutes at most) and the parts are joined in order, with
  silence over the gap, before the transcript is made.
- **Names are spelled right in meeting transcripts and notes.** The invited people, their companies, the calendar
  title, your "Words to spell exactly" list and Mint's vocabulary (up to 100 terms) are given to the speech model and
  to the notes writer.
- **Ask your meetings.** "What did Sam say about the launch date last week?" Mint now searches every past transcript
  and set of notes by the words and by the meaning, and answers from the best pieces with numbered sources (a meeting,
  a line and a time each). Spoken, the answer has no numbers; "open the first one" opens that meeting in the Notes
  window on that line. The Notes window has an **Ask** button next to the search box. Meaning search uses Gemini
  embeddings with your own key, made after a meeting's notes are written and when you ask (never while Mint is idle);
  turn it off with `meeting_ask_embeddings` for words only.
- **Other AI apps can read your meetings (read-only).** Claude Desktop, Claude Code, Codex and Cursor can list your
  Mint meetings, read a meeting's notes, attendees and action items, read its transcript a page at a time and search
  them all (`python -m mint.tools.meetings_mcp`). It never writes or deletes anything and never hands out the
  recordings. It is off until you connect it: Settings ▸ Models & agents ▸ *Let it read my meetings* for Claude Code
  and Codex, or paste the block from `--desktop-config` into Claude Desktop or Cursor. It runs only when that app
  starts it and imports nothing heavy. Tool names follow yogurt's MCP server (MIT).
- **In-person meetings can get separate voices (preview, off by default).** Switch on Settings ▸ Meetings ▸ "Tell people
  apart in in-person meetings (preview)". It has not been tried on real recordings, so it stays off until you turn it
  on; off, nothing new runs and meetings come out exactly as before. On, and when people sit around your Mac with no call
  (under about 10 % of the words from the call's sound, no call link on the event) and Mint knows your voice (Voice
  lock), the voices on the microphone are told apart after the meeting: your lines stay **You** (so does any line Mint
  cannot be sure is someone else's), the others become `Person (1)`, `Person (2)`... and **Who is this?** (or "Person 2
  is Sam") names them everywhere, like a call's voices. If Mint is not sure which voice is yours, or a voice might be
  you far from the microphone, nothing is numbered. Calls are never touched; names are never guessed; room voices are
  not saved for later meetings. One pass after the meeting with the voice model Mint already uses (a few voiceprints
  first to see if there is more than one voice; long meetings are grouped on a sample of 600 pieces), nothing while
  recording. The idea (numbering in a room only, never on a call) follows yogurt (MIT).
- **Preview: names of the other people on Zoom, Microsoft Teams and Webex calls.** Off by default
  (`meeting_speaker_timeline_apps`), because it has not been tried on the real apps yet. When turned on, and only if
  Mint already has Accessibility permission (it never asks during a call), Mint reads whose tile shows the speaking
  mark in the app's window while it records, as it does for Google Meet, and uses that after the call to name voices
  (still only when proven). It writes nothing for a reading where it cannot tell which tile is yours. With the
  switch off nothing new runs, except that a Teams setting left on by an earlier preview run is still put back. One change also reaches Google Meet, with or without the preview: if a recording is
  stopped at the very moment its speaker reader is starting, the reader is now stopped too instead of being left
  running.

## 1.2.0 (2026-12-11)

- **Tests never reach this Mac's apps or Keychain.** `make ci` could ask your Chrome for its tabs while you were in
  a call (a meeting lookup that outlived its test) and showed "Keychain Not Found" dialogs (headless Chrome under
  the empty test home). The meeting detection's readings of the Mac are faked for the whole run, a test's Chrome runs
  with its own profile and `--use-mock-keychain` (Mint's PDF rendering now too: its throwaway profile needs no
  Keychain), the installed recorder is off limits, and a guard hit names the thread that made it.
- **Fixed: Mint's reply sometimes showed on screen but made no sound.** When the audio engine had to be rebuilt as
  Mint started to speak (common after a hold-to-talk request with a long tool call), the fresh engine could stop
  itself a moment later and the whole reply went into it unheard. A stopped engine no longer counts as "speaking":
  it is started again and the part of the reply not yet played is played then; a start or rebuild in the middle of
  a reply keeps the rest of it instead of cutting it; and a reply that makes no progress for about 2 s is noticed,
  the engine started again (at most three fruitless tries in 30 s, so an engine that keeps stopping is not
  restarted every second, while a slow speaker that needs one start per reply is never cut off), and - if it still will not play - said in the log and the console instead of dropped silently. A call
  taking the speaker mid-reply no longer leaves a piece of the reply to play after the call.
- **The screen operator uses apps behind your windows, without taking your pointer.** It works in the app you name -
  even when your own window covers it or it is on another desktop - pressing controls and typing through
  Accessibility, with Mint's own background pointer next and your real pointer only as a last resort (put back where
  you had it). When a step really needs the app in front and you are typing elsewhere, it waits for a pause, borrows
  the front for that one step and gives it back; it never switches your desktop or full-screen app without asking.
  New: a short plan shown on the notch, a check (`verify`) before it says done, close-ups for tiny controls, several
  simple steps in one go, selecting text and scrolling controls into view from behind, a reviewer for steps that may
  commit something ("Place order", "Approve"), per-app rules, a yes that continues where it paused, and a memory of
  what worked in each app (control names only). Settings ▸ General ▸ "Use apps by itself" (off by default).
  `scripts/operator_bench.py` measures it on real apps.
- **Drawn cards: Mint explains anything with a hand-drawn sketch, drawn stroke by stroke while it speaks.** Science,
  maths, how tech works or where to click: "explain distance, speed and time" draws Distance = Speed × Time and the
  formula triangle; "how does HTTPS work?" draws the handshake as messages between Browser and Server; a life cycle
  goes round in a circle, a classification branches as a tree, "where do I click to share?" draws a sketched window
  with the button ringed. Boxes lay themselves out from their arrows, arrows bend round what they don't join, and
  their words never sit on a box. A bigger topic becomes a short series of cards drawn one after another as Mint
  talks; what doesn't fit one card moves to the next, and a second drawing asked for while the first is still
  being said comes after it, not on top of it. Arrow words are kept whole (two lines when long). The other ways
  models write a drawing are understood too (`visuals` for steps, `{"formula": "..."}`, `"arrow": "from client
  to server"`, an arrow naming a box by its label); a call that draws nothing says which key was wrong. Each step's strokes take about as long as the line Mint says
  for it (Reduce Motion: each card finished at once). Cards open in the middle of the screen you're on, larger, never
  under the menu bar or the notch; up to three stay open, side by side or cascaded. Drag a card anywhere; the small x
  that shows on hover closes it; it stays while the pointer is on it and frees everything when it goes. New
  `draw_card` tool (found through find_tools, so the everyday prompt does not grow); what the model sends is checked
  first, and unknown pieces are left out. Uses the hand fonts that ship with macOS.
- **use_tool takes a group's name for its tool.** A toolkit heading ("drawn sketches") called as a tool now runs the
  group's only tool (or names the group's tools); the headings also say which names to call.
- **Composio as an optional connection, with your own key.** Settings ▸ Connectors ▸ Composio (optional): paste your
  Composio project API key into Mint's own form (checked with Composio, kept encrypted in the connector vault), then
  Add an app… (or "connect HubSpot through Composio"). Mint makes a Composio session for that one app, opens
  Composio's sign-in in the browser if the app isn't connected there yet, and adds it ("HubSpot (via Composio)")
  only after its tools list and one read-only call work through Mint's own MCP client; failures are said in plain
  words and nothing is added. Its tools reach the model per request like any connector's (find_tools / use_tool),
  never in the always-on prompt. App sign-ins live in Composio's cloud; Mint keeps only the key. Mail, Calendar,
  Notes, Reminders, Messages and Finder never go through Composio, and apps Mint connects itself (Notion, Linear,
  Slack...) only do when you say "through Composio". No key, no Composio: nothing runs and nothing is
  sent (`mint.tools.composio`, `mint.ui.composio_setup`).
- **Screen memory: ask "what was that page I saw this morning?"** Off until you turn it on (Settings ▸ Permissions &
  Privacy ▸ Screen memory, or "remember what I see on screen"). When something changes on screen (you switch app, a
  page's title changes, you stop typing or scrolling, you copy something) Mint notes the front window's text, its
  title and the page address, on this Mac only: never a frame-by-frame recording, never what you type key by key.
  The text comes from the app itself; reading apps that share almost no text from their picture (Apple's on-device
  text recognition) is a second switch, off by default because it keeps Mint about 30 MB bigger. Page addresses are
  kept without their query, and browsers Mint can't ask about private windows are left out. Password fields, password managers,
  private windows, Safari pages (Safari can't say which windows are private) and the apps you list are never kept,
  and passwords, keys, card numbers and one-time codes are replaced by •••. It rests in Low Power Mode, on battery below 20 %, when the Mac
  is hot and while the screen is locked. Text is kept 14 days, small pictures 2 days, 300 MB at most. Say "what did
  I do today?", "stop remembering", "forget the last hour" or "never remember Slack".

## 1.1.1 (2026-12-10)

- **Action items go to the right person: voices are the same person all through the call, and a name is only
  put on a voice when something proves it.** Root causes (found on a real Google Meet call): the call's voices were
  numbered again in every 2-minute piece (or limited to four by the speaker model) and then **named by a model from the
  words alone**, so "Sam, can you ...?" gave Sam's name to the voice that asked or to the next one to speak, and
  every task shifted one person along; a stretch of speech that held a question and its reply came out as one line;
  and the microphone, hearing the call from the speakers, wrote other people's words as "You" (a 12-minute stretch
  was one line, and the old echo check only compared start times within 6 seconds and dropped or kept a whole line).
  Now (after the call, in the notes worker): speech is cut where the speaker changes; every piece gets a voiceprint
  (the voice lock's model) and the whole call is grouped into stable voices (`Others (1)`, `Others (2)`...), which also
  finds a fifth voice where the four-voice speaker model had merged two; a voice is named only from evidence with a
  confidence (who lit up in the Google Meet window while it spoke, a voice Mint knows, the only guest on the
  calendar, "this is Sam", or the voice that **answers** "Sam, ...?"), never below 70 %: otherwise it stays
  `Others (n)` and its tasks are "Someone's". The microphone's copy of the call is dropped by overlap in time and
  word by word (a long line is cut, not kept or dropped whole; muffled, mis-heard copies are caught too).
  **Who is this?** in the review panel names a voice once and updates every line, the notes and the tasks that were
  that voice's. For Google Meet in Chrome, while recording, Mint notes whose tile shows the speaking indicator
  (`active.jsonl` in the meeting folder; only when Chrome already allows Mint, never a new prompt; turn off with
  `meeting_speaker_timeline`). The model that asks for names from the words is gone (`_name_speakers`).

## 1.1.0 (2026-12-10)

- **The recording pill, the "On a call?" offer, the Copilot cards and the notes review now show on every desktop.**
  They stay visible over full-screen Zoom or Meet, open on the display with the call (or the one you are on), and
  come back to the front when you switch desktop. No timer: they listen for Space changes only while on screen
  (`mint/ui/spaces.py`).
- **Copilot gives fewer, truer cards and knows who you are.** Why it felt random: any sentence that merely began with
  a question word and contained "you" became a card ("What you see here is..."), the model's own confidence was
  never used, your voice played back on the call counted as someone asking you, sentences cut between audio slices
  and words a speech engine invents on noise ("Thanks for watching") were read as questions, and the answer prompt knew
  neither the meeting nor anything about you. Now a card needs a real question aimed at you, the model must say how
  sure it is (and that the answer rests on the call, your profile or looked-up facts: otherwise the card says "Not
  sure about this one"), and the prompt gets your role, what you work on, the meeting title and who is on it.
- **Copilot setup window.** The first time Copilot is turned on (pill, voice or Settings) it starts at once and a small window (it never holds Copilot back; the running Copilot reads the profile when you save) asks your
  name, nicknames, role, team or company, what you work on and what you want help with; editable later in Settings >
  Meetings > Edit Copilot profile.... An optional first card at the start of each Copilot call gives 2-3 short
  tips (never spoken; `copilot_tips` turns it off). Cards show who asked, the question, a short answer, the source chip
  and, when useful, what was said earlier.
- **The post-meeting checklist looks like a Mac app, and knows who is who.** The panel follows light or dark mode
  (frosted material, SF Symbols, system fonts) with a header showing the meeting title, day, time, length and the
  people as coloured initials, one section per person (You first, "Someone" last), a card per task with a round tick,
  owner, due day (red if overdue, orange for today or tomorrow), a line of what was said, the place it goes, and
  **Done** / **Skip** buttons per task. Esc or Cmd-W closes it; rows fade softly when done. Owners are now checked
  against the meeting: "You" is you (Settings > You or the calendar's own attendee), first names become the invited
  person's full name, speaker turns ("I'll send it", "Sam, can you ...?") fill the gaps, and a name nobody in the
  meeting has is dropped (shown as "Someone") instead of being guessed. The notes writer and the action-item
  extractor are both told who the user and the invited people are. New `meeting_review.mark_done`.

## 1.0.3 (2026-12-09)

- **A cleaner notch with many agents and web searches.** A background job now reads "Searching the web" instead of
  "web_answer(web answer ...)", and outside text markers ("untrusted_content", "Outside text", `source=...`) never
  show in the notch, the bar or the agents pane (one plain-words function, `mint/ui/labels.py`). With many agents
  nothing overflows any more: the wing and the row show "+N" (at most "+9+"), the chip list and the face column keep
  only what fits and say "+N more", and the collapsed bar shows "+N" beside the lead agent. A burst of agents arriving or leaving repaints as one
  change (one short one-shot wait, never a repeating timer), and the closed notch's faces glide and shrink when the
  count changes instead of being rebuilt. Reduce Motion still gives plain fades.
- **Fix: Mint's voice and the microphone no longer cut out and come back (fewer audio rebuilds).** One evening of
  hold-to-talk showed 212 "audio: restarting" lines in `mint.log`: the engine was rebuilt every time Mint spoke after
  the microphone had been off (the key-hold flow), every "the audio setup changed" notice from the engine itself was
  taken as a real change (or dropped while the engine had really stopped, which the "microphone went silent" watchdog
  then rebuilt), and a quiet microphone was rebuilt even while Mint was talking. Now resting only stops the engine and
  waking starts it again in place; a setup notice rebuilds only if the microphone or speaker, or the microphone's
  format, really changed (a stopped engine is started again in place first); no automatic rebuild or mode switch runs
  while Mint is speaking (it waits for the last word, unless the speaker itself has gone); the silent-mic watchdog
  starts the engine again in place before it rebuilds. The 0.9.9 crash protection for real rebuilds is unchanged.
- **Fix: a slow web search no longer starts dozens of copies of itself.** The "Reading the web, about 15 seconds" line
  was sent to the voice model while the search was still running; the Live server took it as you talking over the
  call and cancelled it, the model asked again, and again (14 runs of one question in 17 seconds). Mint's own notes
  now wait until the running call has answered, a repeat of a call that is running or was just answered (the same
  web question in other words) joins it instead of starting new work, at most two background reads of one tool run at
  once (a third waits its turn), and the answer of a read that went to the background is told to you once, in full. Different requests still
  run side by side, each under its own task number.
- **Follow-ups understand what you were just looking at, and answer faster.** Mint now remembers the folder it just
  listed or opened (`mint.core.recent`): "open it", "recommend from my local movies", "give me three, in order" mean
  that folder, and the model is told so (and not to search the web or start a sub-agent for it); the context only
  ever adds the files group and never removes a group the request needs. Folder listings show
  the title, year and quality of movie files (and play time when Spotlight knows it). The tool router decides
  from the request's words in a few milliseconds when one group is clearly ahead; any other request waits for a model
  for at most one second (it used to wait 2 to 4 seconds), with the word match as the fallback.

## 1.0.2 (2026-12-08)

- **Notch mode: Mint stays loaded and costs almost nothing while it waits.** "Free memory when asleep" is now **Never**
  by default (and recommended for the notch): hovering the notch is answered at once, for about 250-330 MB of memory.
  Everybody's saved choice is reset to Never once, on the first start of this version; a time picked in Settings
  afterwards stays. Measured on a Mac with Mint loaded in the notch, asleep, microphone off, pointer away: 17-25
  wake-ups a second and 1.1-2.9% of a core. The notch, orb, island, sharing and agents tickers (1 s each) and the
  notch views' 5 s timers now rest (30 s safety net) while nothing can change; the pointer reaching the notch, words,
  a state change, a setting, an agent's news, a battery event, a menu, a screen change or a drag started near the top
  of the screen wake them at once. The agent watcher and music watcher no longer start `pgrep` every few
  seconds (the kernel's process list is read in-process), the agent approvals thread sleeps until an approval is held,
  and the sleeping session looks for a call or an agent's report every 5-10 s instead of every 1-3 s.
- **An update is no longer lost to the idle unload.** With a download under way or waiting for a quiet moment, Mint
  does not unload (it installs the update instead when the Mac is idle, and gives up holding after two hours); after
  a reload a download found before is picked up again without asking GitHub, and the cleanup keeps it however old.
- The island, which now rests while nothing shows, is told when a tool's state changes (a call or recording, a
  dictation's "done" pill, a download, a conversion, a video job, a lesson, a tracker, a screen recording): producers
  call `mint.core.nudge.poke()`. Every Mint window is dressed for screen sharing when it first comes on screen, becomes key or is exposed (known
  windows return at once; nothing runs per display pass), not at the keeper's next look. A report from an agent and the start of a call connect a resting session at once.
  A failed install from the unload watch is not tried again for an hour, and the two-hour hold only counts real holding.
- Settings are written atomically (a temporary file renamed over `settings.json`), and two Mint processes migrating
  at the same moment no longer write over each other.

## 1.0.1 (2026-12-08)

- **Fixed: hovering the notch did nothing while Mint was resting.** After Mint unloads itself (10 minutes asleep),
  only a click on the notch brought it back, so hovering looked broken. Now resting the pointer on the notch
  (a fifth of a second) starts Mint with its hover already open, and a small face appears beside the camera while it
  loads (a grey ring with a slash if the microphone is off). Nothing is drawn while Mint rests: the camera notch is a
  hole in the screen, so the face shows beside it.

## 1.0.0 (2026-12-08)

- **Mint Copilot:** on a call (recorded or not), say "turn on copilot" or press **Copilot** on the call pill. When someone
  asks you a question, a private text card (not in screen shares, never spoken) suggests an answer, first from the call
  so far, then refined with facts from your connected apps or the web. Same question once, rate limited, **Copy** and
  **Dismiss**. Off by default (Settings > Meetings); no process runs while it is off.
- **A recording now stops when the call ends, in every case:** a recording that belongs to a call (started
  automatically, from the offer, by voice or from the menu, before or during the call) stops and gets its notes once
  the call app has let go of the microphone and the recorder agrees the call is over for the usual wait
  (`meeting_end_grace`); before, a recording started by hand could run on for ever. The offer goes 15 seconds after
  the call leaves the microphone (was 30), also with call sharing off. A call app that still holds the microphone
  (a quiet Slack huddle) or a muted browser call is not taken for an ended call, the same call is not offered or
  auto-started twice, and a recording stopped by hand is not offered again for that call.
- **The fn (🌐) key sets itself up for dictation:** on a Mac where "Press 🌐 key to" is not "Do Nothing" (it opens emoji or
  switches the keyboard) or where macOS's own Dictation shortcut is "Press 🌐 twice", Mint now asks one plain question,
  "Let Mint set the 🌐 key for dictation?", with **Yes, set it** / **Not now** (in the welcome window's Shortcuts step, when Lite
  starts or Accessibility is granted, and when the emoji picker opens after an fn tap) and sets it itself, with no trip to System
  Settings. It asks once: a "Not now" is respected, and only the problem happening again asks once more (at most daily).
- **The notch never looks crashed when Mint is hidden:** a Mint set to "Hidden until needed" showed only the plain
  black notch (and, with the microphone off, nothing at all), so it looked dead, unlike the resting notch of Mint Ear,
  which has a small dot. The hidden notch now shows the same dot (a dim ring while the microphone is off), and a
  click on the resting notch brings a hidden Mint out for the moment instead of loading into a blank notch.

## 0.9.9 (2026-12-08)

- **The meeting action-items panel can be closed:** it has a **Close** button (Esc could not reach it, because the
  panel never takes focus from the call, so it stayed on screen and on every Space), and it closes by itself a few
  seconds after every item is done or skipped. A failed item keeps it open.
- **Mint no longer crashes when the microphone comes back on:** rebuilding the audio engine (after a pause, a device
  change or a switch to echo cancellation) freed the old engine while the new one was being built, and macOS could
  still deliver a queued notification to it (a crash in Apple's audio unit). The old engine is now kept for a few
  seconds and released afterwards, and echo cancellation is switched on only once the new engine has settled.

## 0.9.8 (2026-12-07)

- **Hey Mint no longer looks broken when it is not:** the menu bar menu says why nothing happens ("Microphone off - Hey Mint
  can't hear you" with a **Turn microphone on** row, "Paused - automations off", or one line when Mint is hidden and the
  microphone is off) and the icon is dimmed while everything is paused and grey while the microphone is off. The Ear's
  resting notch has a soft mint dot (a grey ring when the microphone is off) and a tooltip; it is a still picture, no timer.
- **Meetings record from Lite again:** Mint Lite gets `MINT_APP_PATH` from the Ear, and MintRecorder, MintScreen, the
  screen engine and the updater also look in the installed Hey Mint.app (`config.app_bundles`).
- **A recording that did not start stays on screen:** the pill keeps the reason with **Try again** and **Dismiss** until
  you click, the call ends or 10 minutes pass (it flashed by in 4 s, mid-call). Lite checks for MintRecorder at start and
  logs one line if it is missing. Meeting Notes hides the Transcript and Action items tabs on a day's "Minutes" row.
  The day's minutes cut a request's outcome at a word with "…" (170 characters, requests 300), record a plain "Stopped."
  as "stopped by you" and a clarifying question as "asked a question".
- **Fewer "crashes":** Mint does not unload while Settings or any Mint window is open or was open in the last 5
  minutes, a reload after an unload writes one quiet "reloaded" line instead of a "Mint started" banner, the Ear logs why it
  quit (menu, SIGTERM from an install or update, logout), and `scripts/dev_install.sh` stops it with SIGTERM and waits up to 5 s.
- **Updates tidy up:** old `updates/` folders (an installed or older version, strays, downloads nobody finished) are
  swept at start, and a failed download, extract or check removes its half-made folder.
- **Settings ▸ Subscriptions opens at once:** it shows what is cached ("Checking…" for a plan not yet known) and fills in
  when the slow `agy` / `claude` / Codex checks finish in the background, instead of waiting 8-25 s.
- **Mint Lite memory:** copying a picture (a screenshot to the clipboard) no longer leaves ~50 MB behind per copy: the
  clipboard watcher turns a TIFF copy into PNG straight from its bytes instead of through an NSImage, and every look
  runs in an autorelease pool (the watcher's thread had none: 30,000 looks left 11 MB behind). Meeting watchers and
  every thread of a running Lite do the same. The dictation pill and the clipboard card are given back 20 and 30 s
  after they close (about 10 and 30 MB). Scratch Lite after using every feature once: 133 MB before, 89-100 MB now
  (the first use of AppKit's drawing keeps about 45 MB that no code of ours can free).
- **Tool arguments sent as text:** a JSON string, or anything that is not an object, is normalised before the loop check
  and the dispatch (4 failed calls in `mint.log` with `'str' object has no attribute 'items'`).
- **`ui_act` no longer fails with "the main thread did not answer"** when its click opens a window that keeps the main
  thread busy for a few seconds: only a main thread that never starts the call is an error now.
- **Microphone restarts are bounded:** a restart that fails backs off (10 s, 20 s, 40 s), and after three failed
  rounds Mint stops trying by itself, says so once ("the microphone will not start...") and tries again when you
  change a setting, wake it or a call ends.
- **Log caps:** `tools.log` rotates at 4 MB into `tools.log.1` like `mint.log` (and is owner-only); the meeting worker
  and Chrome bridge logs rotate at 2 MB. "Forget conversation history" clears `tools.log.1` too.
- **Honest desktop tasks:**
  - No false "done": work that only starts (the screen operator, background jobs) answers "STARTED, not finished";
    the outcome is said only from the finish message, and a "done" said while work still runs is corrected at once
    (`mint/app/pending_work.py`).
  - Desktop icons: `tidy action=list_icons / move_icons` place icons with Finder's own positions. Every icon's place
    is saved before any move or arrange; "put it back" restores them exactly (never Cmd-Z), one change at a time.
    Snap to grid is switched off while placing and back on after, and Mint says so. The operator no longer takes
    Desktop-icon jobs.
  - The screen operator always logs its steps (`tools.log`, plus a `report.md`), not only with `report=true`.
  - Long reads (`ask_apps`) say "Reading Slack, about 20 seconds" at once; an answer that arrives after you pressed
    Stop is kept and shown ("Here's what I found before you stopped").
  - Stopping says "Stopped by you." instead of a bare "Stopped.".
  - Tests no longer write to your real undo journal.

## 0.9.7 (2026-12-07)

- **Spoken tool syntax:** the leading-comma form (",name:web_goal}") is cut too.
- **Faster simple questions:** Gemini 3.1 Live is the default voice model (answers in under a second), then 3.8, then 4 (thinking variants are
  left out: they stop after "let me check"); your `voice_models` pref still wins. Fallbacks are ordered (model, key)
  attempts from one table: quota or a refused key tries the next key on the same model, silence or a stall the next
  model, a dropped connection the next key once and then the next model. New `weather` tool
  (wttr.in, no key) and `web_answer` tool (a fast Gemini text model with Google Search grounding answers in a few
  spoken sentences with its sources, 8 s limit; without grounding it searches, reads the top pages in parallel and summarises, inside the same call; a 429 is remembered; if the search engine is blocked, the Claude plan answers with WebSearch only; DuckDuckGo gets a 1 s gap and a 10 minute back-off after a block; the voice model says "one moment" first) are declared in every session, so
  "what's the temperature in ..." or "who won ..." is one call instead of `find_tools`, a search and page reads. If the
  model goes quiet about 6 s after its tools, the request goes again in a fresh session on the next key, then to the
  next model; if none can, Mint says a short sorry aloud instead of only showing "ask me again". Each
  request writes one `[turn]` line to `mint.log` (model, time to first output/audio/words, every tool with its seconds).
- **`make ci`:** everything GitHub's CI checks, run on your Mac before you push (Python 3.11, 3.12 and 3.13).

## 0.9.6 (2026-12-06)

- **Faster tests:** `make test` runs about a quarter faster (workers follow cores and RAM, slow waits are events or short fake timeouts, the DMG check builds its disk images side by side) and `find_tools` ranking no longer recomputes word weights per tool.
- **Settings feel:** obvious actions (copy, delete, transcribe again, refresh, open folder, edit, clear) are small
  icon buttons with tooltips and VoiceOver labels; the filled main actions (Connect, Add key) keep their words.
  Dictation history rows give the text the whole width, with duration, model and speed on a small line under the date
  (the text is cut after three lines, all of it on hover), and Copy shows a green check. Personality is a full-width
  field with Presets beside it and the counter inline. Tiles, sidebar entries and buttons show a pointing hand, light
  up under the pointer and dim while pressed; switches, copy and tiles tap a Force Touch trackpad (new switch
  Appearance & Sound ▸ Haptic feedback). Call apps in Meetings show the app's own icon when it is installed.
- **Open development:** Hey Mint is now developed in the open, one pull request at a time, by everyone including
  the maintainer. New: `AGENTS.md` (also read by Claude Code via `CLAUDE.md`), `NOTICE`, a licence header in every
  source file, `CODEOWNERS`, `scripts/release.sh` (releases through a pull request), `make dev-install`, and
  parallel tests (`make test`).
- **Clipboard window:** the Paste, Copy, Pin, Save and Delete buttons size themselves to their titles, so none
  is cut off on Macs whose system font draws wider.
- **CI:** tests no longer depend on the Mac they run on (time zone, installed apps, ffmpeg, speed), so pull
  requests get a true green or red.
  Tests also ignore a contributor's own `.env` keys and never write the real Telegram pairing file or app map.
  CI retries a failed test up to twice and flags each retry as a flaky-test warning.

## 0.9.5 (2026-12-06)

- **Settings, simpler and more colourful:** pages are shorter, with coloured tiles instead of long lists.
  AI models & agents keeps "Your coding apps" (Claude Code, Codex) apart from "Subscriptions" (Claude, ChatGPT,
  Google AI Pro), each with one Connect button. Dictation shows only the model you use (others under "More") and a
  recent-dictations tile at the top to copy one again. Connectors shows the ones you connected as tiles, plus a picker
  to add more; "Suggested for you" and the confusing "Not checked" text are gone, and the Brave row no longer talks
  about Chrome. Meetings is shorter: call apps as tiles and a "Mint notes" button. Permissions show as chips.
- **Mint is always in the menu bar:** a small Mint icon stays in the menu bar even when Mint is resting. Its menu has
  Talk to Mint, Meeting notes, Record meeting, Clipboard history, File actions, Pause everything and Settings.
  Opening the Hey Mint app again opens Settings. You can hide the icon in General ▸ Behaviour.
- **Google AI Pro works:** signing in no longer ends in a "missing event field" error. Mint uses Google's model for
  text only, with every tool switched off (checked before each run); Gemini still looks at pictures. Still Beta.
  Faster: Mint starts Google's app while you are still speaking, so an answer takes about 3 s instead of 8.
- **Lighter:** Mint Lite starts with fewer imports, the usage line reads a small file instead of asking Claude, and
  Mint no longer checks your Claude account while idle.

## 0.9.4 (2026-12-06)

- **Settings, rebuilt:** pages in four groups with a search field; most-used first. AI models & agents is now short:
  API keys as a compact list (add or remove in a sheet), backups right after them, then one Subscriptions list -
  Claude, ChatGPT and Google AI Pro, each signed in once with Connect/Disconnect and a Details sheet (model, test,
  limits) - then "Mint thinks with", then Cody. Rarely used options sit behind "More…"; the raw settings files moved
  to Updates & Help ▸ Advanced. Pages show at once with placeholder rows and fill in behind them: General and
  Permissions & Privacy went from ~21 s to under 1 s (a screen-permission check that took a test picture held them;
  it now runs in the background and never blocks a page). Meetings has its own page.
- **Cody, the coding agent:** the Codex agent is now Cody, and you pick its engine - Claude Code (on your Claude plan)
  or Codex (on your ChatGPT plan). Upgrading keeps a working Codex setup on Codex. Claude Code jobs run in a sandbox:
  only the project folder is readable and writable (plus its own caches), the rest of your Mac, Mint's own folders,
  credentials and other drives are off limits, the network is limited to package registries and GitHub, and the job
  gets none of Mint's keys. Cody refuses system, private and Mint folders with a plain reason, and works in iCloud
  Drive, Google Drive/OneDrive/Dropbox, external drives and the Mac's shared-folder projects.
- **Google AI Pro plan (Beta):** think with your Google AI Pro plan (Gemini 4 Hydrogen through Antigravity), with
  Mint's own Google sign-in - paste the code Google shows. Text only, no tools; it can look at a picture or listen to
  audio you ask about. Its limits show in Settings; when it can't answer, Gemini does.
- **Onboarding:** a new optional step, "Connect a subscription" - Google AI Pro, Claude or ChatGPT.
- **Meetings:** per-app recording rules (always, ask, never) with a consent check for outside guests; action items
  after a call that you approve before anything runs; "OK, do it" during a call; a Notes window with search,
  transcript and action-item tabs; 15 or 30 days of audio; calendar matching.
- **Claude plan limits:** when your Claude plan hits its limit Mint says so once, uses Gemini until the reset, and
  goes back on its own. A slow Gemini answer is raced so you're not left waiting.
- **Memory:** clipboard history no longer decodes every saved screenshot at full size (Mint Lite was reaching 580 MB
  with 70 screenshots; opening the history now costs ~10 MB), and redraws reuse unchanged rows.

## 0.9.3 (2026-12-05)

- **Think with your ChatGPT plan:** Settings ▸ Models ▸ "Mint thinks with" now offers Gemini (default), your Claude
  plan, or your ChatGPT plan - one at a time; Gemini stands in when the chosen plan can't answer. ChatGPT runs through
  the Codex CLI that ships inside the ChatGPT app (or one you installed), signed in with Mint's own login (never the
  app's). It thinks with no shell, no file access and no tools (proven against the real CLI); only connector research
  may search the web. Its 5-hour and weekly limits show under it, read from Mint's own sign-in only. A plan without
  Codex is told plainly and Mint uses Gemini.
- **Dictation pill:** a tiny status line ("Listening", "Hands-free · tap fn to paste") and your words live as you
  speak (local model every ~0.6 s; with Gemini a light model about every 1.5 s, capped), a level meter, "Writing…",
  a check when done, the reason in orange when not. Nothing overlaps.
- **The fn key and Emoji & Symbols:** if macOS opens the emoji picker on fn, Settings ▸ Dictation (and the welcome
  screen) offer a one-click fix; and a picker that pops up during a dictation is closed before the paste, which goes
  back to the app you dictated in - or stays on the clipboard ("Copied - paste with ⌘V") if that app isn't back.

## 0.9.2 (2026-12-05)

- **Memory and battery: Mint's Agent MCP server** (the "mint" tools in Claude Code and Codex: check_my_work and the
  rest) idled at 52-57 MB and woke the CPU every 0.6-4 s for as long as a session was open. It now does nothing
  between tool calls (no background thread), reads the agents' logs in small pieces only when a tool is asked, skips
  oversized log lines (screenshots) unread, lets go of the history after each answer, and no longer loads the Mac's
  UI frameworks (about 75 MB it never used): ~28 MB, 0% CPU idle. Finished requests read twice from a log (by two
  copies of Mint) are no longer recorded twice in "today".

## 0.9.1 (2026-12-05)

- **File Actions:** pressing a chip or a wheel slice never drags the whole window any more (the editor, the card and
  the order sheet move by their title bar); dragging an action moves just that action.
- **Memory:** Mint Lite hands memory it freed back to macOS every few minutes (never mid-dictation or recording). The
  full Mint now unloads after 20 idle minutes by default (Settings ▸ General ▸ Free memory when asleep; "Never" is
  still there) - dictation, the clipboard, meetings and file actions keep working in Lite meanwhile.

## 0.9.0 (2026-12-05)

- **Mint Lite: dictation, clipboard, meetings and File Actions no longer need the full Mint.** A small helper (about
  50 MB) starts with the app and owns fn dictation, the clipboard history (⌃⌥V), meeting detection and recording,
  and the file keys. The full Mint (~420 MB) now loads only when you talk to it, and still unloads when idle. If the
  helper ever stops, the full Mint takes those keys over within ~30 s, so they never go dead; the app restarts the
  helper with a backoff, and restarts a frozen one only after it stops answering.
- **Meetings in the helper:** calls are detected the same way (one offer per call, auto-record and end-grace
  settings), the compact recorder pill can be hidden, and a red ● with the minutes sits in the menu bar while
  recording (Show recorder · Stop and save notes · Minimise). Notes are written by a one-shot process that exits when
  done; a failed run retries once, then tells you plainly. Mic use is noticed from CoreAudio events instead of a poll.
- **File Actions quick wheel (⌃⌥F):** a radial menu at the pointer with the few actions that fit the selection - one
  PDF (to Word, copy text, smaller, split, summarise, zip), several PDFs (merge in an order you drag, copy all text),
  images (under a size, to JPG, remove background, make one PDF) and more. Its centre opens the full card (also
  ⌃⌥⇧F). The card is redesigned (frosted glass, colour-coded chips, a progress bar, a result card).
- **Customize the wheel:** Settings ▸ File actions - on/off, which kinds of file, AI actions on/off, shortcuts, the
  Finder item - and a wheel editor: pick a file type, drag actions onto the wheel, drag them off, reorder, 4-8 slots.
- **Zip like Keka:** no `__MACOSX`, `._*` or `.DS_Store` in archives (unzip skips them too); links are kept as links;
  already-compressed files are stored, not squeezed again. Unzip refuses zip bombs and links that point outside.
- **AI file actions never read private files** (`.env`, keys, `~/.ssh`, keychains).
- **Dictation** says why it failed ("Add your Gemini key in Settings", "Gemini is busy - try again in a minute",
  "Your Gemini key was refused") and Gemini dictation in the helper uses a plain HTTPS call (no 70 MB library).
- **Battery and memory:** the Ear's call check reads settings only when they change; clipboard and timers sleep
  with the display; the clipboard history is shared safely between two processes; many fixes from independent
  reviews (key retries, sleep/wake hand-offs, ⌘V/⌘C in the helper's windows, the Accessibility grant on first run).

## 0.8.4 (2026-12-05)

- **Live Claude plan limits:** Settings ▸ Models & agents and ▸ Usage ask Claude for your real 5-hour / weekly use
  (a tiny request on your plan) instead of showing an old reading; Refresh, "Updated N min ago", one bar per window
  your plan has (weekly-only plans show just the week).
- **Calmer notch for coding agents:** new "Notch pop-ups" choice - only when a session finishes or needs you (the
  default) or every update.
- **Meetings:**
  - Detection: a call app, or Meet/Zoom/Teams open in your browser - never ChatGPT/Claude/Gemini voice, dictation or
    a chat app's voice note.
  - A compact recorder you can minimise or hide while Mint stays usable; recording stops by itself shortly after the
    call ends (Settings: after 15 s-5 min) and the notes are written.
  - Optional "Record meetings automatically". Clearer notes: summary, decisions, action items, open questions.
- **Your Claude plan does Mint's thinking:** with Think with Claude on, meeting notes, connector research and plans,
  summaries, briefings, mail drafts and plans run on Claude (no tools, so text in mail or transcripts can't make it
  fetch anything); Gemini answers when Claude can't. Settings: "Use Claude for", the account it uses, and a Test
  button.
- **Live dictation:** hold fn and your words appear under the notch as you speak (on your Mac's own speech model),
  then they're typed when you let go. ✕ or Esc cancels.

## 0.8.3 (2026-12-05)

- **Add any connector in plain words:** Settings has a new **Connectors** page (Accounts keeps Mint's own keys,
  Google, Telegram and Email). Type an app the way you'd say it - "Zepto", "connect my Swiggy Instamart" - or say
  it, and a small window finds the app's official MCP server (Mint's list, the MCP Registry, then a web search with
  Claude Haiku or Gemini), checks it answers, shows who runs it and how you sign in, and connects on your Connect.
- **Add by link:** paste any MCP server link (like a custom connector in Claude or ChatGPT). Servers that sign in
  in the browser, take a key, or need nothing at all all work; added ones have Test and Remove.
- **Sign-ins that refused Mint now work:** some sign-in servers (Zepto) refused a registration naming 127.0.0.1;
  Mint tries "localhost" once more. Errors from a web page read as words, not HTML.

## 0.8.2 (2026-12-04)

- **Lighter listening:** the voice lock and wake word do less work per sound, and with the notch (on Macs with a
  camera notch) Mint can now unload when idle and hand listening to its small Ear, as it does without the notch.
  Idle timers slow down when the display sleeps, the lid is closed or Low Power Mode is on.
- **See what Mint is checking:** while it answers about your apps, a small line beside the orb in the notch says
  what it's reading. App guides refresh when an app's teams, statuses or projects change.
- **"Forget conversations and memories" really forgets:** besides the log and summary it now deletes the history
  archive, its search index, the facts Mint remembered about you (with their embeddings and backups), helpers'
  notes and the full tool-result logs - and it asks first. A summary or fact extraction already running can't write
  them back. Skills and settings stay.
- **"Forget my voice" deletes your enrolment recordings and personal wake models too**, and says so if a file
  couldn't be deleted. A voiceprint that can't be read keeps live speech out (and tells you) instead of silently
  turning the voice lock off.
- **Safer outside text:** results from Mail/Notes scripts, shell commands and file searches are marked as data; a
  page can't slip past by starting like an error or by faking the marker; notes drawn from past conversations drop
  lines that give the assistant orders.
- **Connections stay honest:** "Connected" is re-checked in the background (a revoked sign-in shows as needing
  sign-in; a busy sign-in server doesn't sign you out); apps that are only installed show "Ready to open"; Mint asks
  apps for fewer permissions; a tool an app calls read-only but whose name says it changes things is treated as a
  change; app answers keep their 50 s limit; a Test of a many-part app is capped.
- **Bounded growth:** mint.log rotates (about 15 MB at most, readable only by you); dictation recordings are deleted
  after 30 days (the text stays); failed meeting recordings are tidied after 7 days; finished background jobs are
  pruned; a background job has a 20-minute limit (time waiting for your answer doesn't count); a stuck hold-to-talk
  key stops recording after 6 minutes.

## 0.8.1 (2026-12-04)

- **Usage shows Gemini and Claude apart:** Settings ▸ Usage groups tokens by provider, each with its logo, and
  counts Think with Claude's turns too (they weren't counted). Claude's 5-hour and weekly plan limits show there,
  with when they were last reported. The page updates by itself while it's open.
- **Claude is easy to spot in Settings ▸ Models:** Claude's logo on its rows and section.
- **Connectors check with a real read for every app:** Notion, Jira and Confluence, Todoist, Sentry, Canva,
  Trello, Cal.com, Airtable, Google, GitHub, Linear and Slack each check their connection with a read that needs
  no details (who you are, your organisations, your bases...). Google could never pass its check before (Sheets
  has no such read), and Trello's reads were taken for changes.
- **Honest status:** a connection whose last check failed shows "Didn't work" with Test and Reconnect, never
  "Connected". The same for apps on this Mac: a Test that fails takes the row out of Connected, and Calendar,
  Reminders, Contacts and Google-in-Calendar say "Didn't work" when Mint has no access.
- **Google setup:** a Web application client with a fixed redirect URI Mint copies for you (Google's own setup
  for AI agents). If one Google part (Tasks...) isn't turned on, the others still work.
- **GitHub setup:** the steps say a token sees one owner's repositories - pick your organization for work repos.
  Answers say "none that Mint can see" instead of "none".
- **Safer app actions:** a tool that changes something (e.g. "get or create a label", "find and replace") is no
  longer taken for a read because of a word in its name: Mint asks before it runs, and never uses it as a check.

## 0.8.0 (2026-12-04)

- **Clipboard: Save.** Select clips and press Save (or ⌘S), or say "save the last copy": text becomes a
  .txt named from its first words, a picture or screenshot a .png, copied files are copied - into Downloads,
  or a folder you name. Never overwrites (adds " 2"), never writes a copied key or token, and leaves keys and
  password files out of a copied folder.
- **Clipboard:** copying something you copied before moves it back to the top of the list instead of
  adding it again (matched by a hash of the whole text, file list or picture). Two long texts that start the
  same way are no longer merged into one.
- **Think with Claude:** Mint's long jobs - what's in Linear or Slack, going through mail, analysing, research -
  can run on your own Claude plan (Pro, Max, Team...) through Claude Code. Gemini stays the voice and the quick
  replies, and takes over if Claude can't answer. Claude is ready by the time you finish speaking (it starts on
  the wake word or the talk keys) and closes after 5 minutes unused. Mint's Claude has its own sign-in, so your
  Claude app and terminal keep their own accounts. Settings ▸ Models & agents ▸ Claude (your plan).
- **Deep answers from your apps:** ask "what's in progress for me in Linear?" or "how is the onboarding project
  going?" and Mint reads the app with the right filters, opens what matters, checks the numbers and answers -
  usually in 10-20 seconds. The line under the orb says what it is reading meanwhile.
- **What Mint found, on screen:** the answer comes with a clean panel - a short summary, then a table or list of
  the items with their status, priority and due date as coloured tags. Item ids open in your browser. "Show that
  again" brings it back.
- **A guide for every connected app:** when you connect an app (built in or one Mint built for you), Mint reads a
  few safe things - your workspace, teams, statuses, projects, people - and writes itself a guide to that app's
  words and the best way to ask it. "Relearn Linear" writes it again.
- **Fixed:** the Test button on an app that is really connected said it wasn't connected.
- **Fixed:** after "open YouTube and search ..." worked, Mint still showed an error: it read its own how-to
  notes added after the result as a failure.
- **Fixed:** Linear signed in but said "reading from it didn't work": its check picked a tool that needs an
  issue id. The check now picks a who-am-I or list read by whole words and tries the next one if it fails.
- **Fixed:** Slack said "Invalid client_id parameter" when its Client secret or Signing secret had been pasted as
  the Client ID (they sit side by side on Slack's page). Mint's setup form now checks the value and says which one
  to copy (Slack's Client ID is digits with a dot; Google's ends in .apps.googleusercontent.com).
- **Fixed:** Slack's sign-in said "redirect_uri did not match": Mint came back on a different port each time, and
  Slack matches the port. Slack now always uses http://localhost:47651/callback, which the app manifest lists (an
  app made before this: add that address under OAuth & Permissions ▸ Redirect URLs). A stray visit to that
  address no longer cancels a sign-in.
- **Fixed:** Slack connected but its check failed: Mint's manifest now turns on Slack's MCP server access
  (an older app: Agents & AI Apps ▸ Model Context Protocol), the check reads your own profile instead of an
  empty search, and an app server's error is said in plain words instead of raw JSON.
- **Agents stay in the notch:** with Mint in the notch, its helpers and background jobs show as small faces in
  the notch's wing with what they're doing, instead of a toy box and critters on the desktop.

## 0.7.1 (2026-12-04)

- **Dictation on this Mac:** dictation (and, if you like, meeting transcripts) can now be written down by open speech
  models running on your Mac - nothing you say leaves it, and it works offline. It uses the engine and models of the
  open-source dictation app [Handy](https://github.com/cjpais/Handy) (transcribe.cpp, on the Mac's GPU): 7 seconds of
  speech is text in about a tenth of a second.
  - Settings ▸ **Dictation** (new page): choose who writes it down (Automatic, On this Mac, Gemini), the language,
    and download models: **Parakeet Unified** (English, the most accurate and fastest, the default), **Nemotron 3.5**
    (32 languages, the best for Hindi), **Parakeet V3** (25 European languages), **Qwen3-ASR** (Asian languages and
    Hindi), **Whisper Large v3 Turbo** and **Whisper Small** (about 100 languages). Each shows its size, accuracy and
    speed; downloads resume and are checked before use. A model the Handy app already downloaded is used as it is -
    never downloaded twice.
  - Like Handy: your own words spelled right ("Charge B" -> "ChargeBee"), filler words removed ("um", "uh"), a word
    stuttered three times kept once. Optional: the AI clean-up on top (sends the text, not your voice). Handy's
    custom words can be added with one click.
  - **History** of dictations with their recordings: copy, transcribe again with another model, delete, keep the
    last 5-200 or none.
  - **Meetings** recorded by Mint can be transcribed on this Mac too, with the call's voices told apart ("Speaker 1",
    "Speaker 2") by the Sortformer speaker model.
  - The model is loaded when you press the dictation key and let go of after 5 idle minutes.
- **Microphone with the lid closed:** with a MacBook shut on an external display, Mint now listens with the headset's
  mic instead of the Mac's own (which hears nothing then).

## 0.7.0 (2026-12-04)

- **Hold-to-talk you can see:** while fn+⌃ is held, the notch glows and its bars move with your voice, also with the
  mic off (it showed the crossed-out mic, and a connection waking up mid-hold switched the glow off). Letting go
  shows "thinking" at once, and with the mic off Mint goes back to rest about a second after answering instead of
  looking like it listened for 6 more seconds. Pressing fn a moment before ⌃ no longer flashes the dictation bar.
- **Pauses while holding:** a long pause mid-sentence no longer cuts the request in half ("Tell me the capital…
  of Japan" was answered as "Tell me the capital").
- **Hidden until needed** (Settings ▸ General): just the plain notch until you point at it, hold the talk keys or
  Mint answers; ⌃⌥H now remembers its choice across restarts. Mint's on-screen work roughly halves while hidden.
- **Notch hover:** the controls show sooner (0.15 s) and the full notch opens after half a second (was 0.8 s). When
  you move away, the shape folds right after its countdown - the empty black shape stayed up to 5 s longer.
- **Microphones:** hold-to-talk with the mic off uses the mic chosen in Settings, skips a Bluetooth headset's mic
  like Mint's listening does (AirPods keep their full sound), and opens the mic again if it disappears mid-hold.
  A microphone that gives pure silence (no permission) is named in the log.

- **Connector check fixed:** after signing in, Linear could show "reading from it didn't work": Mint's check picked a
  Linear tool that needs an issue. It now picks a plain read (like the workspace) and tries a few before failing.
  With many connected tools, asking for Mint's own things ("add bread to my grocery note") no longer gets the
  app's tools first.
- **Real connectors:** Mint now connects to your apps' own data, the way MCP clients do. "What's assigned to me in
  Linear?", "add a row to the budget sheet" or "find the onboarding page in Notion" are answered from the app
  itself, without opening anything.
  - **Just sign in, nothing to paste:** Linear, Notion, Jira and Confluence, Todoist, Airtable, Sentry and Canva.
    "Connect Linear" opens your browser; press Allow.
  - **One-time setup, guided:** Google (Gmail, Drive, Docs, Sheets, Calendar, Tasks) with your own Google client
    ("personal mode"), Slack with an internal app made from the manifest Mint copies for you, and GitHub with a
    token. Mint shows the steps and its own form for what to paste; secrets never go through the chat.
  - **Any other app:** "connect Cal.com" makes Mint research the app (the official MCP Registry, then the app's own
    docs) and plan a connector. Only servers and APIs on the app's own website are used, and nothing counts as
    connected until a live read works.
  - Reading runs at once; anything that changes, sends or deletes needs your request to ask for it.
  - Sign-ins are kept encrypted on this Mac (the key is in your Keychain); Disconnect revokes and deletes them.
- **Apps vs connectors:** the apps Mint drives on this Mac (through their windows, links and scripting) are now
  listed as "Apps on this Mac" and never as connected. Old "connectors" that only opened a web page were moved to
  the Trash once. Mint maps your apps when it starts for the first time, again when an app folder changes, and
  when you say "map my apps again".
- **A much smaller app:** about 258 MB instead of 632 MB (the download about 96 MB instead of 258 MB).
  - Wake-word training uses plain numpy: scikit-learn and SciPy are gone.
  - Video downloads fetch their tools (yt-dlp, ffmpeg, Deno) the first time you ask for one: a one-time add-on of
    about 75 MB.
  - Python's library files are compiled on first use instead of shipped twice.

## 0.6.28 (2026-12-04)

- The coding-agent watcher, with no Claude Code or Codex process running, still follows the sessions it already
  shows (a quick check of each file). In 0.6.27 an agent started under another name stopped updating there.

## 0.6.27 (2026-12-04)

- **Much lighter at rest (battery):** an idle, paused Mint used about 5% of a core all day. Now it's about 1%, and
  its energy impact dropped by about two thirds. Mint's animations stop when nothing is happening, and nothing
  polls your pointer any more. Moving onto the notch or the orb wakes Mint at once (macOS reports it), and so do
  a click, words or a new song.
  - The eyes follow the pointer only while it is on Mint.
  - The colour swirl inside every orb turns only while Mint is awake or you hover it.
  - The red "visible to screen sharing" dot no longer pulses.
  - The "watch me" lesson overlay no longer ticks 60 times a second when there's no lesson.
  - The notch's battery, calendar, shelf, search and music views refresh slowly while the notch is closed.
- **The connection rests while paused:** paused (microphone off) and quiet for 3 minutes, Mint closes its Gemini
  connection. Before, it stayed open and was replaced about every 10 minutes, all day. Typing, the shortcuts,
  turning the mic on or an agent's report bring it back in about a second.
- **About 90 MB less memory while paused:** the voice-lock model loads only when the microphone is on.
- **No apps you didn't ask for:**
  - A bare "play" (including half-heard words) no longer opens a closed Spotify or Music. Naming a song or playlist
    still does.
  - Mac controls for music no longer open Apple Music.
  - The activity timeline asks the browser only when the page changes, and never a browser that has quit.
  - A briefing no longer opens Mail.
- **The coding-agent watcher sleeps without Claude Code:** with no `claude` or `codex` process running, it reads no
  session files at all. Before, it scanned them every 4 s, and every 0.6 s for a minute after any write. Now it
  checks for a running process every 10 s.
- **Mail stays quit:** Mail is checked every 15 minutes instead of every 30 s, and only while it is open. If Mail
  was quit during a check and the check reopened it, Mint closes it again.
- **Clipboard history is cheaper:** the screenshot folder is read only when it changes, without starting a process
  every 3 seconds.

## 0.6.26 (2026-10-14)

- **No more black notch during meetings:** a card under the notch (the meeting recorder offer, a list Mint shows)
  could leave the notch as an empty black box - you had to swipe through pages before it appeared. Since 0.6.23
  the cards' window was put away while nothing showed (to save battery), and put back it didn't always come
  into a full-screen Space. Now it stays on screen at 1 x 1 point while idle (same battery saving) and grows back
  for the card; if it is ever missing while a card shows, Mint brings it back. Cursor effects and on-screen
  marks work the same way.
- **Cards that the model wraps oddly still show:** a card request like {"card": "{...title...}"} was refused for a
  missing title (and Mint then said it had shown it); one extra layer holding everything the tool needs is now
  unwrapped.

## 0.6.25 (2026-10-14)

- **AirPods keep their full sound:** with Bluetooth earbuds connected, videos and music sounded muddy even while
  nobody talked to Mint - listening for "Hey Mint" on the earbuds' own mic switches them to call quality. Mint now
  listens with the Mac's own microphone whenever the default mic is a Bluetooth headset (and so does the Ear, the
  small listener that runs before Mint loads). Settings ▸ Microphone & voice ▸ "Listen with AirPods' mic" turns it
  back (for a closed lid, where the Mac's mic hears nothing); a microphone you chose is always used.
- **A quit Spotify stays quit:** Mint asked the music player what was playing every few seconds - a question that
  landed while you quit Spotify reopened it. Mint now reads Spotify's and Music's own "now playing" announcements
  instead and asks the app only at start, when you act, and for a new song's cover. Fewer questions also means
  less work for both apps.
- **Lighter while idle:** Mint's on-screen timers now really slow down when nothing moves (10 a second instead of
  30; the coding-agents bar 2 a second while hidden), and macOS may group their wake-ups.

## 0.6.24 (2026-10-12)

- **A closed app stays closed:** quitting Mail (or Spotify, or Music) no longer brings it back.
  - Mail: email control used to reopen Mail in the background whenever it found it closed. Now it leaves Mail
    alone, says once "Mail is closed - email control waits until you open Mail", checks (without asking Mail)
    once a minute, and picks up again by itself within a minute of you opening Mail.
  - Every question Mint asks Mail, Spotify or Music in the background first checks, inside the script, that the
    app runs - and the app's part is only compiled then. (Even guarded, compiling `tell application "Mail"` could
    launch the app: that is how a quit Spotify kept coming back.) Opening an app is left to what you ask for.

## 0.6.23 (2026-10-12)

- **Much lighter on the battery:** while Mint only waits for "Hey Mint" it does far less. Measured on a MacBook Air,
  listening and asleep: ~41% of a CPU core before, ~7-12% now (the low end in a quiet room). The speaker is no longer
  kept running (and keeping the Mac awake) while Mint is silent; only the microphone stays on, to hear "Hey Mint".
  - **The plain microphone while waiting** (echo cancellation only during a conversation): echo cancellation all the
    time cost ~10-15% of a core all day. Pausing mid-conversation also goes back to the plain microphone.
  - **Fixed: a reconnect loop that drained the battery.** If the audio engine failed half-way through starting, every
    later start failed too ("nullptr == Tap()"), and Mint reconnected every 2 seconds for hours. The microphone is
    now always cleaned up first, and a connection that keeps dropping right away waits longer each time (up to a
    minute).
  - **Fixed: the chat window grew forever** (one row per note, ~28,000 after a day of reconnects, all re-laid out
    on every frame). It keeps the last 400 rows.
  - **A still face while asleep:** the little Mint stops breathing and following the room's sound when asleep and
    nothing is near (it changed 30 times a second, each a redraw of the screen); it wakes the moment the pointer
    comes. The "Zzz" plays for the first 45 seconds of a nap, not all night.
  - **No invisible full-screen windows:** the cursor effects, on-screen marks and the island now leave the screen
    when they show nothing (an empty full-screen window on top is blended again every frame of a video).
  - **Silence is free for the wake word:** after 1.3 s of near-silence the wake-word model stops computing until
    there is sound again (it hears "Hey Mint" after a quiet spell exactly as before - tested with two voices).
  - **The speaker side pauses when Mint is silent** (4 s after its last sound) and starts again in a few
    milliseconds before the next one - it used to play silence all day.
  - Background checks sleep longer when they have nothing to watch (coding-agent files, approvals, trackers), the
    notch skips redraws that change nothing, and the music widget repaints only when the song changes.
  - For developers: `kill -USR2 <Mint's pid>` writes a one-minute profile of where Mint's time goes.

## 0.6.22 (2026-10-10)

- **Hold fn ⌃ to talk works:** holding the keys woke Mint and put it straight back to sleep (the "no reply for a
  while" clock counted from Mint's last answer, minutes before). Now your words are recorded while you hold the keys
  and sent to Mint the moment you let go - it wakes, answers, and if it was paused, pauses again after.
- **Dictation and hold-to-talk start instantly:** recording begins the moment the key goes down (it used to wait
  0.28 s to be sure it was a hold, losing your first word), keeps the half second before it, and when Mint is
  paused uses the microphone directly instead of waiting for Mint's audio engine to restart - which gave silence for
  a moment and "Didn't hear anything".
- **Clearer dictation errors:** a microphone that sent nothing says "The mic was still starting - try again"; a quiet
  room still says "Didn't hear anything". Neither is sent to Gemini.

## 0.6.21 (2026-10-10)

- **The walkthrough shows one page, cleanly:** closing setup, finishing it or closing "What I can do" left its
  page behind in the window, so opening the walkthrough again drew the welcome, About you and the tour on top of
  each other. Every page is cleared now before the next one comes in.

## 0.6.20 (2026-10-10)

- **A request never ends in silence:** when the model ran a tool and then said nothing (seen: a file search found
  nothing, the turn ended empty and Mint fell asleep 6 s later - "it just died"), Mint now waits a few quiet seconds
  and asks it to answer or carry on, twice at most, then tells you plainly. Talking over Mint's reply no longer puts
  it to sleep in the same second, and tool-call text the model sometimes says out loud (",name:find_files}") is cut
  and turned into the real call.
- **Finding files works again, and finds the right one:** Spotlight's answer is kept when it is slow (under load the
  search came back empty); "the build folder in my Chrome extension" finds `chrome-plugin/build` - words from your
  request and the path rank results, and a short walk of your folders backs up Spotlight. When macOS blocks a folder,
  Mint asks for Files access and opens the right switch.
- **Hold to talk:** hold <kbd>fn</kbd> <kbd>⌃</kbd>, talk, let go - no "Hey Mint" - and Mint works on what you said;
  it works while Mint is paused (and pauses again after). Dictation is now <kbd>fn</kbd> held on its own by default;
  fn, then ⌃, switches from dictation to talking without typing anything. Both are in Settings ▸ Shortcuts.
- **No repeat jobs on a key switch:** moving to the next Gemini key right after an answer no longer redoes the job.
- **Fewer wasted steps:** asking for the same tools twice now gets their arguments again, not "given earlier".
- A crash while pasting into Settings (a stale window in the paste-key handler) is guarded against.

## 0.6.19 (2026-10-10)

- **Claude Code isn't asked extra questions by Mint:** when you run Claude Code with "bypass permissions", Mint's
  hooks no longer make it ask (only a command that deletes or overwrites Mint's own files or Claude/Codex settings
  still does); in other modes only deletes and system commands ask - moving or writing files, everyday work, doesn't.
- **Claude usage shows again:** the Claude app notes its numbers only now and then, and Mint hid anything older than
  20 minutes. Claude's 5-hour figure now shows for up to five hours and the weekly one for a day, marked "As of".
- **Mint knows when it can't see:** a test picture of another app's window, not macOS's answer, decides whether
  Screen Recording works; when it doesn't, the Set up chip, Settings and Mint itself say so and System Settings opens
  at the Screen Recording switch (macOS shows its own box only once per app).
- **App routes:** when Mint opens an app it learns its direct ways in first - links (tg://resolve?domain=… opens a
  Telegram chat), scripting, the files it opens (a GenOffice spreadsheet is made as the .xlsx, then opened) - and a
  job that keeps failing changes route, then ends and says what it tried, instead of "processing" forever.
- **Mint no longer clicks its own words:** read off the whole screen, "BotFather" matched the notch's own "Clicking
  'BotFather'" and the step card above it - Mint clicked its notch twenty times, each "confirmed". Words are now read
  from the app's own window first (a picture of that window alone), for clicking, reading and a look's word list.
- **Telegram's window is found:** its four empty 1440 x 29 strips across the top were taken for "the window", so
  reading it found nothing.
- **A search box takes one query:** typing into a search field replaces what is there ("botfatherbot father" after
  two tries matched only lookalike bots).
- **No more guessing loops:** after three rough-point clicks miss in one request, click_at is off until the next one
  - words on screen or the keyboard instead.
- **A sleeping voice connection is renewed** after 11 minutes (resumed, same conversation): a connection that had
  gone quiet without closing swallowed the user's words after "Hey Alex".

## 0.6.18 (2026-10-09)

- **What you ask to see done on screen, Mint does in front of you:** "open Telegram and search BotFather" was handed
  to a background job that waited minutes "for you to pause typing" while Mint went to sleep. Opening, searching,
  clicking and typing that you just asked for now happen step by step where you see them (background jobs are for
  research, files and drafts - or when you say "in the background").
- **A window that gives no picture for a moment is read again** (Telegram right after opening it: "could not capture
  window", and Mint couldn't see it).
- **A "Set up" chip spins 10 seconds at most:** close macOS's box without answering and the chip is clickable again
  after 10 s (it used to spin for a minute). Mint still watches quietly for a minute and a half, so turning it on in
  System Settings a bit later still lands as the green tick.

## 0.6.17 (2026-10-09)

- **Settings' apps list never freezes on a quit app:** macOS's check of whether Mint may control an app can hang
  for good right after that app quits (Spotify); Mint now gives up after 3 seconds and shows it as unknown.
- **The "Set up" pill no longer overlaps the little Mint:** over a song it sits just above the player, under the
  tabs ("✦ Set up · 4"), instead of in the header where the tabs already run up to the little Mint.

## 0.6.16 (2026-10-09)

- **"Stop the music" stops it, and a quit Spotify stays quit.** Play / pause by voice tells Spotify or Music
  directly: pause only pauses, play only plays (it used to press Play/Pause - so "stop" could start a paused song,
  and with Spotify quit the key made macOS open it again). With neither open, nothing is sent: "Nothing is playing".
  It works without Accessibility too.
- **The "Set up" chips show up more:** whenever the Mint pane is up and Mint isn't busy - also while your words or
  its reply show (not only when it's fully idle). While a song has the notch, a small "Set up · 2" pill sits in
  the header; click it and the chips come over the player for a while.
- **Up to five Gemini keys:** Settings ▸ Models & agents lists each key with Change and Remove, then Add another key.
  Google's per-minute limit is per key, so when the voice's key nears it, Mint's voice moves to the next key on the
  same model (it used to switch to another model and forget the job); background work spreads over the other keys.
- **Every saved key has a Remove button** (Gemini, TypeSafe, OpenAI and the agent providers), with a plain question
  first. Removing a Gemini key moves the next one up.

## 0.6.15 (2026-10-09)

- **Settings' Install button always answers:** the progress row shows the moment you press it; the page follows
  the updater by itself (it went on showing "Install now" while the update was already being swapped in, and every
  press failed silently); a failure is shown on the page. After you press Install, the update installs as soon as
  it's downloaded - Mint being awake or an old plan no longer makes it wait for a second press.

- **The notch's settings button opens Settings** straight away (no menu first) and the notch folds. Mic, spoken
  replies and sleep have their own buttons right beside it; Show / Hide stays in the menu bar and on ⌃⌥H.

## 0.6.14 (2026-10-09)

- **Each step is about 3-4k tokens, not 26k.** The voice model keeps a short core instruction and about twenty
  everyday tools (open, click, type, scroll, read, look, plan, background jobs, stop); everything else - the other
  tools and the how-to for them - is picked for each request and handed over in one step: by Jev when a TypeSafe
  key is set (about 0.4 s), otherwise by a small Gemini model, else by word match. Long multi-step jobs no longer hit
  Google's per-minute token limit, which rested or switched the model mid-job and made it forget.
- **The basics are built in, not skills.** How to work any app, the browser, chat apps, files, the web and Mint's own
  settings is know-how Mint carries; a new install starts with no starter skills - skills are what Mint learns as it
  works and in teach mode. Starter skills from earlier versions that were never used or edited are archived.
- **Big skill libraries stay fast:** with thousands of skills the best word matches are short-listed and Jev (or
  Gemini, without a TypeSafe key) picks one in a second or two; the list is never part of the prompt.
- **The prompt stays small for heavy users too:** memory notes, accounts, routines and the recent conversation are
  capped (under about 6.5k tokens for the heaviest setups); the rest is one recall away.
- **Long conversations are summarised once the context passes about 60k tokens** (at a quiet moment), well before
  Google's window starts dropping the oldest turns.
- **Mint has a mouse of its own.** A click on a spot (apps that list nothing to accessibility, like Telegram for
  Mac, canvases, some Qt and Java apps), a double or right click, a scroll and a drag inside one window are sent
  straight to that window: your pointer doesn't move and the window isn't raised. Mint checks the window changed;
  an app that ignores its pointer gets your real one (for the rest of the run), and every answer says which was
  used. Nothing is sent when the window has gone, moved off the spot, been minimised or is on another desktop.
- **Mint no longer forgets mid-job.** A turn's token count adds up every tool step, so ten clicks looked like a full
  memory and Mint compacted - starting over from a summary - right after the user spoke. It now judges the context
  by one step's share. The user's words during a job are pinned to every step ("they override your plan").
- **Corrections while Mint works are heard:** "you opened the wrong one, go back" was dropped as "not for me". While
  a job is under way, anything the user says is for Mint unless it surely isn't.
- **The main voice model stays:** "session not found" (an expired resume handle) set the best models aside for a
  week, so everything ran on the fallback. It now just starts a fresh session.
- **Changes method instead of retrying, checks before saying done, doesn't give up early:** after two misses each
  screen result says the next way to try; "the window changed" isn't success - Mint reads back what it opened;
  "try it yourself" sends it back to try another way (twice) first; a look now lists the words on screen with their
  positions; a rough click on the bare desktop is refused; a window still opening is read again.
- **A key or token you copy shows in the clipboard window** (it was silently left out, so "copy the bot token"
  looked like it did nothing): masked as *Secret · 7840…qmGa*, never previewed in full, never written to disk or
  pinned, gone after 15 minutes - and Copy still works.
- **Fewer retries, no stray typing:** the same words in a search box and its results pick the top result, not the
  words just typed; a rough click that would land in another app's window (Finder behind Telegram) is refused; the
  app being worked in stays the target while Mint keeps working in it, and Mint never types or clicks into its own
  window (the clipboard card's search box got a token once); typing that went on in the background is never typed
  again.
- **Mint's own cursor:** a pointer in Mint's colour glides to each place it clicks, types, scrolls or drags, with a
  ripple and a name tag on a click, bouncing dots while typing, chevrons for a scroll and a dotted trail for a drag.
  Your own pointer never moves for it; it fades after Mint's last action.
- **Drag and drop** (the new `drag` tool): both ends found by name like a click, dragged with the pointer, which
  goes back where you had it.
- **The glow round the window Mint works in is half as strong and thinner.**
- **Finding your way in apps:** Mint's own click-through glow no longer counts as a window over the app (every
  click in Telegram failed with "Mint's own window covers that spot"); named clicks are allowed in chat apps (only
  unnamed ones or Send are refused); the same words are never typed twice into a field; a misnamed tool call
  (`pressed_key`) is taken for the right one; and "switch to Telegram" opens it when it isn't running.
- **Mint asks for a permission the moment it needs it.** It knows which permissions it has from the start of every
  conversation. A request that needs a missing one (typing in Telegram needs Accessibility) brings up macOS's box at
  once, or System Settings at the right switch, with one plain sentence on what to switch on - and Mint carries on by
  itself once it's on. Asked again after a no, it says plainly it can't without it and opens the switch again. A
  macOS permission box on screen is now named to the user instead of silently blocking.
- **Clicking and typing in Telegram for Mac:** Mint's own Settings window lying over the app no longer blocks a
  click (Mint brings the app forward and checks again); search boxes are found by their placeholder even when the
  app shares nothing with Accessibility ("Search (⌘K)"); a refused Return no longer counts as a sent message.
- **Coding agents moved to Settings ▸ Models & agents** (it was "Claude mode" under Appearance & Sound - it covers
  Codex too). It shows only the tools on this Mac and only rows that apply: Claude Code with its Connect button,
  Codex, their usage limits, and the two pop-up switches; the rest under All settings, again only what applies.
- **Usage limits you can trust:** Codex's are asked from Codex itself, live (they were read from its logs and could
  be hours old - 7% shown while 43% was used). Claude's come from Claude Code while it runs, or the Claude app. A
  figure that may be wrong now is not shown at all: the 5 hours after 20 minutes, the week after an hour, and never
  a window that has reset since. "Live" or "As of 5 min ago" says how fresh it is.

## 0.6.13 (2026-10-09)

- **Setting up from the notch, smoothly:** click a "Set up" chip and it shows it's on it (a ring spins round its
  icon), the Mint pane says exactly what to do ("Choose “Allow Full Access” in the box macOS just opened"), and the
  notch stays open while you answer. The moment it's allowed the chip turns green with a tick, Mint hops, the pane
  says what you can try now, and the chip shrinks away while the others glide over. A "no" shakes it and says how to
  turn it on in System Settings. Resting on a chip explains it in the pane (no tooltip).
- **Reminders and Calendar from the notch actually ask now:** macOS only shows those boxes for the app in front, so
  the chip spun forever with nothing on screen. Mint comes to the front for the box (and gives the front back), and if
  macOS still can't ask, System Settings opens on the right page. Turning it on there is noticed at once too.
- **No more folding by accident:** a click between the chips or on "Set up" used to fold the notch.
- **A calmer resting notch:** asleep, the right side is empty - no moon, no crossed-out mic. With the mic off, a tiny
  crossed-out mic sits against the little Mint instead.

## 0.6.12 (2026-10-08)

- **The open notch is whole again in the app from the DMG:** it showed only the music player - Search, the file shelf,
  the calendar, the battery, the coding agents and the setup tips were missing, because the notch looked them up by
  names that exist only in a developer's copy of Mint. It finds them in the installed app now (a test keeps it so).
- **Sounds stay quiet while you dictate or are on a call** in the installed app too (the same kind of lookup).

- **Updates show their progress:** after Install, Settings ▸ Updates & Help shows a spinner, "Downloading Hey Mint X ·
  42% · 107 of 254 MB" and a bar, live, then "Checking…" and "Installing…" - instead of the same button again. Once it
  is downloaded and checked, "Install X now" restarts into it at once (otherwise it installs itself when Mint is idle).

## 0.6.11 (2026-10-08)

- **Clipboard: preview and copy.** Rest the pointer on a clip and its preview opens beside the card (a picture
  large with its size, or the whole text, scrollable; Space toggles it, Esc closes it). Each clip has a ⧉ Copy
  button: it goes on the clipboard and to the top of the list, ready to paste whenever you like (nothing is pasted).
  The card's × is bigger and sits above the pick circles; the card and the preview have a visible border so they
  stand out on a black screen, and the rows and buttons are a little smaller.
- **Copied keys and tokens are never kept in the clipboard history** (an OAuth token, a base64 secret, a JWT, a
  GitHub/AWS/Slack/OpenAI-style key, a private key): before, only text like "password:" or a few known key shapes
  were caught. Ones kept earlier are removed from the saved history.
- **The notch's menu rolls down under its button** (the gear, or the small row's settings button) instead of popping
  up in the middle; it rolls back up on a pick, a click elsewhere or Esc, and *Settings…* also folds the open notch.
- **Notch timing:** an opened notch now folds 1 s after the pointer leaves (was 8 s), its countdown line starting the
  moment the pointer leaves, and resting on the small row opens the full notch in under a second. Both are settings
  (Appearance & Sound: "Open the full notch after", "Fold it after you move away": 1 to 8 s).

## 0.6.10 (2026-10-08)

- **Settings dropdowns that belong to the window:** every dropdown is a rounded control in the window's own style
  (light and dark), showing the chosen option's icon and its whole name - never cut off. The options are visual:
  each theme shows a little Mint orb in its colours, "Where Mint lives" and the orb's position show small screen
  pictures, languages a flag and their own name (हिन्दी, 日本語…), microphones and speakers an AirPods, headphones,
  built-in or virtual icon, and every other list a fitting coloured icon, often with a one-line explanation.
- **Voices you can tell apart:** each of the 30 voices has a coloured avatar, a female / male tag and its character
  word ("warm", "upbeat"…).
- **Usage limits as bars:** Claude and Codex each show the 5-hour and weekly windows as slim bars with the percent
  and when they reset, green, amber or red.
- **Each agent wears a critter:** Astra the owl, Luna the bunny, Sage the kit, Codex the sprout, and every new agent
  the first character nobody else wears, in its own colour - in Settings, on the desktop when it works, and in the
  notch. Edit / Add agent lets you pick its character and colour.
- **Real app logos** in the app library and Settings for apps that aren't installed (Notion, Zoom, Slack, Spotify,
  Figma, GitHub, Google and Microsoft apps and more).
- **Tidier buttons:** buttons size to their words and no longer end in "…" ("Add key", "Connect", "Set up").
- **Setup:** the key buttons say "Connect" (Gemini) and "Save" (Jev) and check the key typed in the field; a setup
  closed half-way opens again where it was left when you click Mint (the orb or the notch), as the app icon already
  did. Jev stays optional.
- **Fixes:** Refresh on Settings ▸ Apple Shortcuts updates in place instead of reloading the page at the top; the
  Chrome connection helper writes its key only once it's ready to answer.

## 0.6.9 (2026-10-08)

- **Only connections that fully work:** an app Mint can't plan and test a connection for is no longer marked
  connected through "its window" - it says it couldn't connect. On a web app that loads any address (Trello,
  Linear, Notion, Asana, Office…), deep links can't be checked, so its connection keeps only the home page and Mint
  works inside it with the browser - no link that lands on a missing page. Sites whose pages can be checked (GitHub,
  YouTube, Google Drive, Dropbox, Canva, Todoist…) keep every page that is really there.
- **Fewer, surer apps:** Jira is gone (every Jira site has its own address), and Figma and the Telegram app connect
  through their web apps, where every page is checked, instead of in-app links whose formats can't be.

## 0.6.8 (2026-10-08)

- **No app in the library without real support:** every app listed now works through something Mint really has -
  its own built-in tools, a connector planned from the app's scripting or links and tested, the web app, or an
  account. Signal, Bear, Things, OmniFocus, Fantastical, LibreOffice, Photoshop, Firefox, Cursor and the Gemini app
  are gone: Mint had nothing specific for them (an installed app that can be scripted still shows under "More on
  your Mac", where Connect plans and tests a connector for it).
- **"Use in browser" is a real connection now:** it plans what Mint can open in the web app (search, inbox, new
  page…), fetches every page once and leaves out any that isn't there, shows you the plan, saves it and checks it.
  Notion, Linear, Todoist, Discord, Evernote, OneNote, Google Drive, Dropbox, Word, Excel, PowerPoint, Canva and
  GitHub work this way - even when their Mac app is installed - and are offered in the browser instead of as a
  download. A site that answers any address is reported as such, not as "every page checked". Word, Excel and
  PowerPoint (all office.com) each get their own connection.
- **Test on every connected app in the library too:** each connected tile has a Test button; the result shows on the
  tile.

## 0.6.7 (2026-10-08)

- **Settings, clearer and more colourful:** real brand marks (the installed app's own icon, else a drawn mark),
  coloured buttons and status badges, and an Essentials | All settings switch at the top right. Models & agents
  shows OpenAI and any provider you already have a key for; "More providers…" opens the rest in place.
- **Permissions & Privacy:** General shows a "Needs your OK" card for only the important permissions still missing
  (what stops working, and Allow…). The full list, with Allowed / Not allowed on each, is its own page. Statuses
  update by themselves after you allow one.
- **Connected apps, rethought:** Settings ▸ Accounts & connections lists what is connected, the apps on this Mac
  Mint can work with (Connect), a few popular ones you don't have (Get it / Use in browser), and "Browse all apps…"
  opens a library of 76 apps by category, with search and each app's real icon.
- **Connecting is checked for real:** nothing shows "Connected" until it works. An app Mint works through its window
  (Figma, LibreOffice…) is connected only after Mint has read its menus through Accessibility; without that
  permission, Connect opens the right System Settings page instead. An app the planner can't make a connector for
  (Linear) falls back to that same check instead of being marked connected anyway. Connect plans for exactly the
  app on the row (the Telegram app, not the Telegram bot remote control).
- **Every connector is tested:** a connector you make runs one read-only action live; one that only opens links or
  web pages is checked too - each link scheme must open that app and the website must answer - instead of "no live
  test". Every built-in connector has a check now (installed, macOS lets Mint control it, its links open it, its
  status), and each connected app has a Test button in Settings and in the library. Mint is told about the
  connectors you made and the apps you connected, so it uses them without being asked to look.
- **Mint as setup guide:** "what can you do?" shows a card of what works and what still needs your OK; "connect
  Telegram / Gmail / Meet / a shortcut" opens exactly the right Settings spot - only when it isn't set up already.
- **Setup chips on the notch:** with nothing on it yet, the notch offers to connect your calendar, try the shelf /
  AirDrop, connect Claude Code and allow missing permissions, each one tap.
- **Updates install themselves:** after you ask for an update, it downloads and installs once Mint is idle or asleep.
- **Meet setup:** "set up Meet" no longer reopens sign-in when you are already signed in.

- **Agents run on Gemini out of the box:** Astra, Luna, Sage and new agents default to Gemini Flash - 3.8, then 3.7,
  then 3.6, then older Flash models - on the Gemini key everyone already has. They were set to GPT-6 Luna from the
  OpenAI API, which needs a key most people don't have (they quietly fell back to a single Gemini model). Agents
  still on that old default move over by themselves; a model you picked yourself stays. Both Gemini keys back each
  other up here as everywhere. Agents also think at their own effort level on Gemini (low answered in ~3 s instead
  of 6-12 s), and a model that says it's overloaded is skipped for 90 s instead of 30 (each try cost ~10 s).

## 0.6.6 (2026-10-08)

- **Simpler Settings:** 11 pages instead of 14, and only the everyday settings until you turn on "Show advanced
  settings" (General) or press "Show more" at the bottom of a page.
  - **Microphone & voice** (was Voice & wake word + Audio): one Test microphone button (microphone, wake word and
    voice lock in one check), one Train my voice (it trains both the wake word and the voice lock), the voice lock,
    sensitivity, microphone and speaker, and one "During calls" choice (keep listening for the wake word / stop
    listening until the call ends / do nothing special). A different wake phrase, strictness, echo cancellation and
    the call apps list are under Show more.
  - **Shortcuts** now holds Apple Shortcuts too; **Accounts & connections** holds keys, accounts and connectors.
    Links to the old pages still land on the right place.

- **What Mint can do, with real clips:** the tour plays a clip of Mint actually doing each thing (25 features,
  up from 17: files, drop, translate, video editing, watching a video, teaching, trackers and pointing added), from
  `media/tour` shipped in the app. New guide clips: Telegram from the phone, and the inbox checked in the notch.
- **Codex's model:** Settings ▸ Models & agents ▸ Codex has a model menu: **Auto** (whatever model you picked in
  Codex itself - shown, e.g. "Auto (GPT-6.1-Sol)") or any model Codex offers your account, read from Codex's own
  list. New installs start on Auto.

## 0.6.5 (2026-10-08)

- **"Sleep" just sleeps:** "sleep", "for now sleep", "go sleep", "so jao" are caught on the Mac and Mint goes to
  sleep at once without a word (only "bye" gets a two-word goodbye). "For now sleep" used to reach the voice model,
  and a fallback model answered "A system error occurred." instead of sleeping. Sentences that only mention sleep
  ("what time should I sleep") are not taken as a command.

## 0.6.4 (2026-10-08)

- **Video downloads, completed:** pages whose player streams the video with no file or playlist to fetch are now
  recorded from the player itself (played muted at ~4x in Mint's background Chrome, re-sent pieces skipped by their
  timestamps, quality switches joined into one .mp4, played-out data released so the player never stalls; never
  for DRM). New: "download the whole playlist" (up to 50, into a folder), "with subtitles" (the video's own
  captions embedded; translations never requested), "stop the download" (removes the half-done file), a free-space
  check before big downloads, and a long download asked from Telegram is sent back there when it's saved (up to
  50 MB). Fixed: the video tools' guide on find_tools now carries download_video's instructions.
- **"What Mint can do", any time:** Settings ▸ General ▸ Getting to know Mint ▸ Show me (or the menu bar's "What Mint
  can do…") opens setup's "What I can do" page on its own - no Back, no Skip, Done puts it away and setup's own state
  stays as it was. "Welcome tour…" next to it runs the whole setup again.

## 0.6.3 (2026-10-08)

- **Deaf after the first answer, fixed:** Mint switched its microphone between two modes on waking and on falling
  asleep - the switch lost the first words of a request, and once the audio engine failed to come back
  ("-10875 outputHWFormat") and Mint heard nothing until restarted. It now keeps one microphone mode (calls still get
  the plain microphone), and a restart that fails is retried. The microphone, which closes while Mint speaks on
  speakers, could also stay closed for good when a reply was cut by a restart (the microphone test then said "No
  sound at all reached Mint"); it now always reopens, and a watchdog reopens it within 1.5 s if anything is missed.
- **Tools found with their guidance:** with long tool descriptions (the video tools) the usage guidance was left out
  of a tool search, and the first call was then refused with "read it first". Room for it is kept now.
- **Your assistant's name everywhere:** renamed in onboarding (say "Alex"), the notch, the chat, Settings and the
  log still said "Say Hey Mint". They now show the wake phrase that actually works.
- **Wake word sensitivity:** Settings ▸ Voice & wake word ▸ Sensitivity (Normal / High / Low). Near misses are
  logged with their score ("heard something like Hey Alex - score 0.62, needs 0.85"), and the microphone test shows
  it too.
- **A new name learns your voice:** a custom wake phrase is built from the Mac's own voices; onboarding now
  recommends the four takes of yours for it (15 seconds), and so does the "ready" notice.

## 0.6.2 (2026-10-08)

- **"Hey Mint" works during calls:** in Google Meet, Zoom, FaceTime and other call apps Mint used to let go of the
  microphone and could not hear the wake word. Now it keeps listening for "Hey Mint" on the plain microphone (no
  second echo canceller beside the call's own) and goes back to its usual microphone when the call ends. If the call
  app takes the microphone for itself, Mint says so. Settings ▸ Voice & wake word ▸ Listen during calls (on).
- **Microphone test:** Settings ▸ Voice & wake word ▸ Test, then say "Hey Mint" - a live level, whether the wake word
  was caught, whether the voice lock recognised you, and in plain words what is in the way: Mint's mic switched off
  (with a Turn mic on button), macOS permission, a call app, a muted or silent microphone, or too quiet.
- **Onboarding: "Say Hey Mint":** a new step after Permissions runs the microphone test. No voice training is needed;
  "Teach it my voice" (four takes, about 15 s, learned in the background) is optional. The last page no longer
  suggests voice training.
- **The voice lock lets you in again:** it now listens through the echo-cancelled microphone it was trained with
  (the plain microphone used while waiting heard the same voice so differently that the owner was turned away as
  "another voice"). A second "Hey Mint" within 15 s after a refusal is let in. Voice training is refused during a
  call, with the reason, and records through the right microphone. Call apps show by name ("Google Chrome", not
  "helper").

- **A quieter Mint:** Claude Code and Codex no longer show while they work. Mint pops up only when one asks you
  something or finishes (Settings ▸ Appearance & Sound ▸ Claude Code and Codex: two switches); the old live view is
  "Live" under More options. Existing settings move to this once (an old "auto" becomes pop-ups only).
- **Answer Claude's questions from the pop-up:** with Claude Code connected, a question with choices shows each choice
  as a button; a click answers it through Claude Code's own hook and it carries on (several questions or several
  picks still open its window). An "Allow" can no longer turn a question down by mistake.
- **Hide stays hidden:** a hidden Mint that comes out for "Hey Mint" hides again a few seconds after it goes back to
  sleep. The Show button or ⌃⌥H brings it back for good.
- **Little sounds are off by default** (new installs; a choice you made stays). Appearance & Sound is one short page
  now - view, sounds, coding agents - with everything else behind More options.
- **Claude's usage limits, visible:** read from the Claude app's own usage samples (no status line needed), shown in
  Settings, the menu bar menu and the empty Agents tab ("Claude 5h 3% · week 36%"), and spoken on "how much Claude
  do I have left?".
- **No Claude Code or Codex, no Claude mode:** on a Mac without either, Claude mode is off by itself - no Agents
  tab, nothing watched, and Settings just says "Not on this Mac". Install one and the pop-ups turn on by themselves
  (checked every 10 minutes); a mode you chose yourself always wins.
- **Codex on or off:** a switch on Codex in Settings ▸ Models & agents. Off - or without the ChatGPT app on the Mac -
  Mint never offers it, refuses work for it and gives building work to Luna.

- **Download videos:** "download this video" saves it to Downloads - from a link (YouTube and ~1,800 sites via
  yt-dlp, in the best quality QuickTime plays: H.264 + AAC up to 1080p, or real 4K / just the audio when asked), or
  from any page: Mint opens it in its own background Chrome, starts the player muted and catches what it loads - HLS
  and DASH streams, video files, players from Vimeo/Wistia/JW Player/Brightcove - then downloads the best with the
  page's headers and cookies (in a private file, deleted after) and joins it into one .mp4 (a .webm is made
  QuickTime-ready). "Show me how" also saves a .command with the address and download command. Signed-in videos use
  your Chrome's sign-in when you've allowed Mint to use Chrome. DRM-protected streams (Netflix, Prime...) are refused.
  Progress shows in the island; long downloads finish in the background. The app now ships Deno (YouTube's player),
  a static ffmpeg (imageio-ffmpeg), pycryptodomex and curl_cffi (`mint/tools/video_download.py`).

## 0.6.1 (2026-10-07)

- **A livelier Mint (character system):** a small status badge on Mint's face - dots while it works, red on an
  error, green when done, the word when you point at it - with the lower half of the face tinted to match. The eyes
  curve round the ball as they follow your cursor, blink like a real blink, and change shape with the mood (flat,
  half-moon, happy arcs). Poke Mint: a slap; three quick ones make it dizzy; keep going and it gets annoyed. The menu
  bar icon is Mint's face too, showing its state.
- **The notch, smoother and clearer:** it opens in one smooth move (cards blur in one after another, Mint's face
  travels into the open card) and closes 8 s after you leave, with a thin countdown line; sliding past never pops it
  open. Its outline says the state - a light sweeping while busy, amber when something needs you, a green flash when
  done, a red shake on an error - and alerts come one at a time.
- **New notch scenes:** a sparkly hello the first time Mint wakes each day; an error card with a Retry button; a
  drop zone where Mint turns into a folder; a progress bar with Mint's face as the moving thumb; and a "+" to type a
  request right in the notch.
- **Coding agents get faces:** each Claude Code or Codex session gets its own critter. The closed notch shows them
  as a little cluster; the open notch has a focus card with a rolling list of steps, test results and risk flags, and
  colored chips for the others (click one to focus it). A new diff line types itself in. A compact, centred bar under
  the notch shows the lead agent's current step.
- **A glow round the window Mint is working in** (Apple-Intelligence colours), so you can see where it is; windows in
  front still cover it, and it never catches your clicks.
- **Soft sounds,** made by Mint itself: the notch opening, a task done or failed, pokes, the morning hello. Quiet while
  you dictate or are on a call.
- **Settings > Appearance & Sound,** one page for all of it: where Mint lives (orb or notch), theme, what the open
  notch shows first; how much it moves (Full, Calm - no bounce, fewer idle tricks - or Minimal, fades only; macOS
  Reduce motion always means Minimal); every effect on its own switch; sounds on/off, a volume slider, and the notch,
  task and play sounds each on their own.
- **Fixes:** after "+" in the notch, the header buttons and the chat button work again and an empty box no longer
  keeps the notch open; a hidden Mint no longer shows the coding agents' faces poking out of the notch.

- **Your videos and music keep their volume while Mint waits:** echo cancellation (Apple's voice processing) used
  to run all the time on the Mac's speakers, and macOS turns every other app down while it runs - so a YouTube
  video or an anime played quieter with Mint just sitting there, and the mic heard you differently. Now, waiting
  for "Hey Mint", Mint uses the plain microphone: nothing else is turned down. Echo cancellation comes on once you
  have said your request (about 1 s, while Gemini thinks), so you can still talk over Mint's reply, and goes off
  when Mint is asleep again. Headphones never needed it. The voice lock allows a little for the plain mic
  (`voicelock.PLAIN_MIC`); Settings key `quiet_while_waiting: false` brings back the old behaviour.

## 0.6.0 (2026-10-07)

- **Optional Jev key in setup:** the welcome window has a new optional page after Connect - open TypeSafe's console
  (console.typesafe.ai/keys) in one click, paste the key, and Mint checks it with TypeSafe before saving it
  (`TYPESAFE_API_KEY`, in .env, mode 600). Skip keeps Gemini making those choices. install.sh asks the same,
  optionally, after the Gemini key.
- **Web tasks in seconds (`web_goal`):** a flight search, a form, a result to click through to - done in one go in
  Mint's own browser tab, usually in seconds, with what the page shows at the end. Ported from browser-use's
  jev-ultrafast (MIT): each step reads the visible page in one call, and Jev picks the operation and the element in
  one decision; a small model writes text only for typing (Gemini flash-lite, then OpenAI nano/mini, then Jev
  choosing from the request's own words). Event-based waits, no screenshots (`mint/tools/webgoal.py`).
  - Jev is optional: without a TypeSafe key (or while Jev is down) a fast Gemini model makes the same step
    decision, checked the same way - first through a Gemini Live model's tool call (Live quota is far larger; never a model the conversation needs: its own only with room to spare that minute), then the regular models in one JSON answer (only offered operations and observed elements; no DONE
    while parts of the goal are undone; told what was typed but not submitted yet), then OpenAI as a last resort.
  - Headless (nothing on screen, side by side with other jobs), as a window to watch, or in your own Chrome with
    your logins after a one-time OK - Mint never clicks Chrome's prompt (`mint/tools/cdp.py`).
  - Your own Chrome, with your logins, the best way available - each one hands over to the next instead of
    failing: (1) a connection you allowed, held by a small helper so restarting Mint never asks again (Chrome asks
    "Allow remote debugging?" once per Chrome start; only Mint's own process can use the helper); (2) Chrome's
    "Allow JavaScript from Apple Events" switch - turned on once, it stays on and nothing is ever asked again; the
    same engine runs in a background tab through it (`mint/tools/chrome_script.py`); (3) on screen, the old way.
    When nothing is set up, Mint brings Chrome forward, says in plain words where the switch is, waits, and starts
    the task by itself. After a "no" it doesn't ask again on its own. A site that turns away Mint's hidden browser
    with a robot check is tried once as a visible window.
  - With several Chrome profiles, the task goes to the profile signed in to that site (its tabs and cookies for
    it, counted, never read), and Mint says which profile it used.
  - Checked before each action: same page, element still there, nothing covering it; a step that did nothing isn't
    repeated, and no element is tried more than three times. No passwords, card numbers or codes; sending, buying,
    booking, deleting asked first; money never moved; page text fenced as data.
  - `python -m mint.tools.webbench`: five tasks with independent checks (Google Flights, Wikipedia, DuckDuckGo, a
    form, a local page). 15/15 verified; medians 3-11 s.
- **Mint checks your coding agents' work:** for Claude Code and Codex sessions, Mint now reads what really happened
  instead of trusting the agent's word: each test run's result from its own output (pytest, jest, vitest, go, cargo,
  node:test, mocha and more; "2 of 48 failed - expected 3, got -1"), whether code changed after the last run, retries
  ("fixed on try 2"), risky steps (`.env` changed, force-push, `reset --hard`, `curl | sh`, a command failing 3
  times), a test weakened while failing, and two agents changing the same file. Ask "did Claude's tests pass?",
  "what did my agents do today?", "recap", "how much Codex do I have left?" or "hand this to Codex" (writes a
  hand-off note and starts Codex on it). Telegram's done messages carry the verdict. A week of finished requests is
  kept on this Mac (`agent-history.json`). Rules adapted from dotpals (MIT).
- **Optional fix loop** (Settings > Appearance & Sound > Claude mode, off by default; needs Mint's Claude Code hooks): when Claude tries to
  finish, commit or push while its tests fail, weren't run after its last change, or pass only because a test was
  weakened, it's sent back with the reason - at most twice per request. Failures that were there before it changed
  anything, and requests that changed no code, are never held up. Before an edit, Claude Code asks you if another
  agent changed that file minutes ago.
- **Claude's usage limits** (optional): Settings > Appearance & Sound > Claude mode > Show Claude's usage limits sets a small status line that
  saves Claude Code's 5-hour and weekly limits for Mint and still shows your own status line. Codex's limits are
  read from its logs.
- **Agents can ask Mint (MCP):** a small read-only MCP server (`mint/tools/agent_mcp.py`) lets Claude Code, Codex or
  any MCP client call `check_my_work` before saying "done" ("Not done yet: you changed calc.py after the last test
  run", then "Looks ready"), plus `test_status`, `recap`, `today`, `risky_steps`, `handoff_note`, `usage_limits` and
  `agents_now`. Settings > Appearance & Sound > Claude mode > Let agents ask Mint adds it with each tool's own
  `mcp add`. Tested with a real Codex session.
- **Newer Codex versions read properly:** commands and patches Codex runs from its tool scripts (`exec`), and its
  `patch_apply_end` events, now show as steps, test runs and changed files.
- **An accuracy suite** for the checks: 36 hand-labeled real sessions (from dotpals) score Mint's test verdicts,
  failure reasons, retries, risky steps and weakened tests - 162 of 174 right, 4 wrong - and CI fails if that drops.
- **`mint --doctor`** (and Settings > Updates & Help > Check my setup): one checklist for the key, voice models,
  permissions, the app and updates, Claude Code and Codex, Telegram, email control and disk space.

- **Mint stops taking over your mouse (computer use, after Cua Driver - MIT):** buttons, checkboxes, rows, menus,
  pop-ups and Send are pressed through Accessibility with the app left where it is - behind your window, even on
  another Space; your pointer and your front app stay yours. The pointer is only a last resort (web content that
  ignores Accessibility, double clicks), then said as "(foreground)", with your pointer and front app given back.
  On the new test app: pointer moved in 0 of 26 tasks and the front app changed in 0 of 26 (was 24 of 26 each).
  - Every action reports one of CONFIRMED / PARTIAL / UNVERIFIED / SUSPECTED NO-OP / FAILED, with evidence read
    back from the target and what to try next (`mint/screen/effect.py`). An app that acts and then returns an
    error is never pressed a second time.
  - Typing goes straight into the field (accessibility insert, read back), then key events; the clipboard is only
    a last resort.
  - Pop-up and context menus: the choices are read and the right one picked through Accessibility, without leaving
    a menu open in front of you.
  - A focus guard puts your app back in front if a background press makes the target app jump forward.
- **Seeing the screen:** window-only captures (another window on top can't confuse it; Mint's own overlays never
  appear), a 1x/2x pixel check, a 2 s accessibility timeout so a frozen app can't freeze Mint, Electron apps
  switched on by polling for their web content, apps opened in the background found through their windows, rows
  scrolled out of view listed as "off screen", web-page buttons inside apps named, and element ids like [s12:7]
  that stay valid for one look, with "what changed since" (`mint/screen/capture.py`).
- **Choosing the target:** a strict Jev chooser (at most 24 candidates plus "look again" and "not sure",
  a confidence floor, ids from role + label + row; delete/send/buy/close never offered), a near-miss check ("Save
  all" never becomes "Save"), zoomed second looks for small targets, and click_at now finds what you named - the
  voice model's rough point is only a hint (`mint/screen/choose.py`).
- **verify_state:** checks up to 8 conditions (window, front app, control value/state, text, file) until they hold
  twice in a row; "unknown" never counts as done (`mint/screen/verify.py`).
- **Computer-use test bench:** a fixture app that records what really happened, 26 tasks scored only from its state
  file, a desktop-disturbance check (did the pointer or front app move?), ScreenSpot-style grounding with "not on
  screen" items, and offline replay (`bench/run_cu.sh`, `bench/cu_tasks.py`, `mint.groundbench replay`).
- **Install: approve once, never again.** The DMG is no longer signed with the free certificate (macOS Sequoia
  and later refused to even open a disk image signed but not notarized; an unsigned one opens), so macOS now asks
  only once, for the app, with "Open Anyway". Opened from the DMG, Downloads or the Desktop, Hey Mint offers to
  move itself into Applications (where it can update itself) and opens there without a second question. Updates
  install themselves without asking and keep the permissions. README, website, release notes and the DMG window
  now show both ways: the download with the three "Open Anyway" clicks, or one line in Terminal that asks nothing
  (GitHub link first; some networks block pages.dev).
## 0.5.10 (2026-10-06)

- **No more silent or very late answers:** sometimes Gemini had your words (they showed on screen) but never heard
  you finish - the voice lock had cut the audio mid-word, or noise kept the turn open - so Mint went to sleep, or
  answered long after. Now, 1.2 s after your voice stops with nothing back, Mint tells the voice service you're
  done; if there's still no answer 5 s later and you had just said "Hey Mint", it sends your words as text. Mint
  stays listening meanwhile, and a transcript alone no longer counts as an answer for the stall watch.
- **Always the quickest voice model:** Mint now uses a pool of Gemini Live models - 3.8 Live, 3.1
  Flash Live and 3.8 Live Extended Thinking (its own quota; last, as it sometimes promises an action and doesn't
  call the tool - such a promise with no action in 10 s goes to the next model) - found from your key once a day (newer ones join on their own;
  transcribe/translate/old native-audio models are skipped). Each has its own input-tokens-a-minute limit, and every
  turn re-sends the whole conversation (~23K input tokens), so one model fills up after a couple of quick turns and then
  stalls. Mint counts each model's input tokens and moves on before the limit; a request with nothing back in 3 s moves
  to the next model at once and is asked again; slow answers (median over 2 s) move at the next quiet moment.
  A model that misbehaves rests 5 min, then 20 min, 1 h, 5 h, a day, a week; good answers and a clean day forgive
  it, and Mint moves back to the best model when it's ready (`mint/voice/live_models.py`, voice-models.json;
  settings `switch_when_slow`, `voice_models`, `live_tpm_limit`).

## 0.5.9 (2026-10-06)

- **No more lost questions when the connection ends:** Google ends every voice connection after about an hour (and
  the backup voice model after ~2.5 idle minutes). Mint now reconnects ahead of Google's warning at a quiet moment,
  keeping the conversation; an ordinary drop reconnects in half a second with just "Reconnecting…" instead of an
  outage message, and words you said just before a drop that got no answer are sent again, so you don't have to
  repeat them. The outage caption and spoken notice now come only when reconnecting fails twice in a row.
- **Easier first run:** the welcome window has a Connect page - get a free Gemini key at Google AI Studio, paste it,
  and Mint checks it right there (a refused key says why and is never saved). Mint waits for the key instead of
  showing an alert. You also choose where Mint lives (in the notch or floating), and the tour is shorter.

## 0.5.8 (2026-10-06)

- **Much lighter at rest:** idle CPU went from 35-45% of a core to about 6%, with nothing looking different.
  - Claude mode's session list was deep-copied ~90 times a second; it is now copied only when a session changes.
  - The audio engine stops while the microphone is off, and comes back to speak or when the mic is turned on.
  - The notch looks 10 times a second instead of 30 while nothing on it moves (back to full speed the moment the
    pointer comes near or Mint wakes).
- **Memory stays low after big jobs:** ~255 MB at rest, instead of ~600 MB kept after a helper agent or
  background job. The shelf's first thumbnail used to load a framework in a way that wrapped every Objective-C
  class: 232 MB, never freed. Night Shift and the privacy checks had the same pattern; also fixed. The system
  dictionary is no longer kept in memory either (19 MB).
- **Google Meet:**
  - "End the call" ends it directly; the model had tried clicking around Chrome instead.
  - A crash when a call started (two audio rebuilds at once) is fixed.
  - The "who joined" message shows the person's name.
- **Several things at once:** hand Mint a job, then another, and keep talking. Long or multi-step requests
  ("research…and put it in a note", "tidy my Downloads", "also…", "meanwhile…") become background jobs that run
  side by side with Mint's own tools, each in its own context, and report when they end - when Mint is quiet,
  never over your words. Quick questions are still answered at once (`mint/app/background.py`).
  - The screen takes turns: jobs that only search, read, write files or mail run in parallel; clicking and typing
    are taken in turns (a job keeps the screen for its consecutive steps, your own request goes first, and a job
    waits while you type).
  - Nothing is thrown away: a tool that runs long, or that you talk over, carries on in the background instead of
    being cancelled, and Mint is told when it finishes. A second plan no longer pauses the one in progress.
  - Jobs show in the notch's Agents tab with Claude Code and Codex, step by step; reply there to change one or
    answer its question. `agent_status`, `message_agent`, `answer_agent` and `stop_agent` work on jobs (task-N).
    "Stop" stops what is in front of you (and a job clicking at that moment); jobs working off-screen go on.
- **Memory, rebuilt:** three kinds - about you (how you like things), facts, and a daily journal.
  - Every conversation starts with the facts that matter most, ranked and never cut mid-line (before, the most
    important pinned facts could be dropped by a length limit). The rest is found by words and by meaning, with
    no model call per question; typed, phone and email requests carry what's relevant.
  - Saying a thing twice confirms it; a change supersedes the old fact and keeps it as history; only lasting
    things are saved (not prices, battery levels or clicks). A daily pass merges duplicates and retires facts
    unused for three months (still findable).
  - Conversations are summarised from disk, so a crash or restart loses nothing; history is rotated past 4 MB
    (`mint/knowledge/memory.py`, `mint/knowledge/conversation.py`).
- **Fix:** in the notch's Agents card, the time label no longer runs under the minimize button.
- **Pages and emails can't give Mint orders:** web pages, email, files, search results, window and screen text reach
  the AI fenced as outside data; fake fence markers and invisible characters are removed and a fast pattern scan
  flags likely prompt injections (`mint/core/untrusted.py`). Memory and skills refuse instruction-like or
  data-sending notes; one already saved shows as [BLOCKED] until you fix it.
- **Guard:** Mint's own memory, skills, settings and app, and Claude Code's / Codex's settings, always ask first -
  even with the guard off, and in the Claude Code hook too. Three noes to the same task and Mint stops and asks
  what to do instead. "Yes to all" by voice and an "Allow all (N)" Telegram button when several jobs ask at once.
- **Skills that learn safely:** after a task, one cheap review learns from corrections, long tasks and
  recoveries - patching the skill it used first, writing rules not logs, refusing one-off or broken-setup lessons,
  and judging whether the skills used worked. Automatic learning only rewrites Mint's own skills (yours get
  "Suggested" notes; pinned ones are never touched). Every change is recorded with before/after text and can be
  undone ("undo what you learned about X", or Undo change in Skills & Memory) (`mint/knowledge/skill_ledger.py`).
  Unused skills go stale after a month; Mint's own are archived after three. The full skill list is in every
  conversation; skills can carry reference files; "learn this" turns a page, window, clipboard or the
  conversation into a skill; background jobs use and feed skills.
- **History search, indexed:** a private SQLite full-text index of every conversation; "what did I ask about…"
  answers in 1-3 s from just the matching moments, and can read a conversation word for word
  (`mint/knowledge/history_index.py`).
- **Long conversations keep your instructions:** near the voice model's limit Mint compacts at a quiet moment into
  a sectioned summary with your rules and requests quoted verbatim, the files/apps/links involved and the task in
  progress; plans and background jobs carry on (`mint/app/compaction.py`, setting `auto_compact`).
- **Lighter sessions:** 68 tools declared instead of 143 (about half the tokens per connect); rarer tools are found
  with `find_tools` and run with `use_tool` through the same safety checks (`mint/tools/diet.py`, setting
  `tool_diet`). A repeated identical call with nothing changing is stopped; results over 20k characters are
  trimmed with the full text saved under ~/Library/Logs/Mint/results/.
- **Outages explained:** a one-line caption (quota, Google's side, network, key) and a countdown to the next try;
  a short spoken notice if you were waiting.
- **Automations:** "tell me when this page/file changes" (no AI call until it changes), quiet runs when there's
  nothing new, notes kept between runs, natural schedules ("every weekday at 9", "every 2 hours", "tomorrow at 7"),
  no double runs after a crash, stalled runs stopped, an offer to pause after three failures, and an offer to
  automate a request made three days running. Work automations run as background jobs.
- **Pause everything / resume everything:** by voice or the menu bar; holds automations, background jobs and helper
  agents, even across a restart.

## 0.5.7 (2026-10-06)

- **Google Meet with Mint:** "start a Google Meet" (by voice, Telegram `/meet`, or email). Mint makes a meeting,
  joins it, shares the Mac's screen and sends you the link. Join from your phone and talk with Mint as on a call:
  the call is Mint's microphone and speaker. The call's chat works too, and Mint answers there as well. Whoever
  asks to join is let in (Settings ▸ Voice ▸ Google Meet calls), and Telegram tells you who. Mint leaves when
  everyone has gone. A red camera in the notch shows while a call is on.
  - How: Mint's own Chrome profile, driven over a private pipe (no port, no server, no audio driver). The first
    call opens Google's sign-in there; you type the password, Mint never does (`mint/app/meet_call.py`).
- **Email control:** email Mint a request with a subject starting `Mint:`. It does it and answers in the same
  thread, as a formatted HTML email with the steps, files, screenshots and a Join button for calls.
  - Gmail with an app password (kept in the Keychain) and IMAP IDLE, so mail is seen in a second or two. Apple
    Mail is the fallback.
  - Only verified senders on your list, or anyone with your secret word. Requests run one at a time, each with
    its whole answer (`mint/app/email_remote.py`).
- **Fixes:**
  - A request to start a call is started by Mint itself; the model had answered from an earlier failed try.
  - Finding the running session no longer scans memory from background threads, which could crash Mint.

## 0.5.6 (2026-10-05)

- **Hide Mint:** a hide button in the notch's hover row (and the menu, "hide yourself", ⌃⌥H) takes the little Mint
  and the icons beside the camera away - the notch still opens on hover - or fades the orb away. It comes back on
  "Hey Mint", when it has something to say, with the Show button or ⌃⌥H (Settings ▸ Shortcuts).
- **Notch buttons:** bigger (30 pt), bright white and fully opaque again - a pop-in that kept restarting had left
  them flickering at almost no opacity and shifted half outside the notch.
- **Stop button:** while Mint talks or works, ■ Stop shows first in the hover row - the same as saying "stop".

## 0.5.5 (2026-10-05)

- **Listens only when you mean it.** After a reply Mint keeps listening for a follow-up only a few seconds
  (Settings ▸ General ▸ Keep listening after a reply, default 6 s), then waits for "Hey Mint" again; other voices
  and background audio no longer keep it awake. Before answering or acting on words heard without the wake word,
  a quick check (rules, then Jev) decides they are meant for Mint and ask something - talk with others, videos,
  calls and stray phrases get no reply and no action; its own reply waits for that verdict (`mint/voice/listening.py`).
- **Never stuck again:** Settings pages read their data off the main thread (Loading… / Try again instead of a
  frozen window), settings changes notify on a worker. A watchdog in Mint.app restarts a frozen Mint by itself
  (⚠ in the menu bar after ~10 s, its stacks to the log, restart after ~40 s), ⌃⌥⌘M or Settings ▸ Restart Mint
  restart it any time, and Quit always works.
- **Teach and clicks in apps like VS Code:** fixed a crash while teach recorded (Accessibility asked about Mint's
  own windows off the main thread); clicks land on the centre of the target's own words, pointing snaps to the
  named button nearby; clicking into a text box counts as success and typing works in Electron editors; skills are
  matched to the right app (VS Code's "Code" no longer pulls in Claude Code skills); teach records what you click
  even where Accessibility shows nothing. "Format Document" / "Reset Zoom" no longer trigger the guard.
- **VS Code and other Electron apps, for real:** text boxes VS Code hides (a 1×1 input under a drawn placeholder)
  are found and typed into; ui_elements lists named things only (up to 140) and says which row a button is in
  ("button 'Install' in 'CSV Colorful Table…'"), and "Install CSV Colorful Table" picks that row's button; apps
  are found under all their names ("Visual Studio Code" runs as "Code"); typing the same search again is no longer
  blocked as a duplicate message (that rule is for messaging apps); Mint stays awake while its task has steps
  left; a run you stopped or that never finished is never saved as a skill. Every tool call and its full result
  is in ~/Library/Logs/Mint/tools.log.
- **Knows when not to speak:** words that stop mid-sentence ("I want to do", "can you"), fillers and a stray word
  right after "Hey Mint" get silence while Mint keeps listening for the rest - no more "your request got cut off" or
  "could you repeat that".
- **Rides out Gemini outages:** when the main voice model fails ("1011 Internal error"), Mint moves to the backup
  model after one fresh retry (it used to take ~30 s), and spoken words that get nothing back within 10 s make it
  reconnect on the backup and say so ("say that again") instead of silently falling asleep.
- **Reads the Terminal properly:** a terminal is read from its newest lines (the command just run and its output, then
  the prompt), not from the top of a scrollback that can be a million characters long.

## 0.5.4 (2026-10-01)

- **The guard: nothing deleted or changed without your yes.** Before Mint trashes, overwrites, moves or renames
  files, deletes notes / reminders / events / skills / memories, clears notifications, runs a script or command that
  deletes, overwrites, force-pushes, uses sudo or changes system settings, presses ⌘⌫ or clicks "Delete", it shows
  exactly what (files with sizes, the command) on a card under the notch or by the orb and waits: say or type
  "yes" / "no", or click. From the phone or while you're away the question comes on Telegram with ✅ / ❌. No answer
  in 90 s (5 min on the phone) means no. Helper agents ask the same way, and with Claude Code connected a
  destructive shell command makes Claude Code ask first even where it was allowed (PreToolUse hook). Settings ▸
  General ▸ Ask before deleting or changing (all / deleting only / never); a log in guard.log (`mint/core/guard.py`).

## 0.5.3 (2026-10-01)

- **Claude mode: coding agents in the notch.** Claude Code and Codex sessions show live in the notch, read from
  their own session logs (nothing to install): the project, each step (Read, Edit, Run...) with a spinner, tick or
  cross, the lines read, the diff written (red out, green in), the command and its output, the question it asks,
  and its final answer. The wing shows Claude's sparkle while it works, an amber pulse when it waits for you and a
  green tick when it is done; the notch opens by itself when an agent needs you or finishes. ‹ › switches sessions,
  ↗ opens the session's own Terminal/iTerm tab, VS Code or app. Orb mode gets the same view as a card by the orb.
  Voice: "Claude mode", "what is Claude Code doing?" (`mint/tools/agent_watch.py`, `mint/ui/notch_agents.py`).
- **Approve Claude Code from the notch (opt-in).** Settings ▸ Appearance ▸ Claude mode ▸ Connect Claude Code adds
  one hook to `~/.claude/settings.json` (shows the change first, keeps a backup, removes only its own entries on
  Disconnect). Permission requests open the notch with Allow, Always allow (Claude Code's own suggested rule) and
  Deny; the terminal still asks too and the first answer wins, so Claude Code never waits on Mint
  (`mint/tools/agent_hooks.py`).
- **Control your agents from your phone.** While you're away, Claude Code and Codex message you on Telegram when
  they need you or finish: Allow / Always / Deny a permission there, or reply to their message ("push") and Mint
  types it into that session - its Terminal or iTerm tab (by tty, no focus change) or the Claude / Codex app.
  /agents lists them. By voice or chat: "tell Claude in korus to push" (`mint/tools/agent_remote.py`,
  `mint/app/telegram_agents.py`; Settings ▸ Claude mode ▸ Message me on Telegram: away / always / never).
- **Claude mode, small or full:** a minimize button folds the Agents tab into one line (live clock, current step,
  Allow / Deny inline, a dot per step); it opens small by itself. The app you're in (Claude, a terminal, VS Code,
  Codex) shows its session first, even idle ones from the last hours; Codex threads show their names; stopped
  servers get a grey mark instead of a red failure; the face carries the app's icon.
- **Livelier motion:** the notch opens on a gentle spring and folds back quicker; content grows in a beat after
  the shape and fades out instead of vanishing; the small row's buttons pop in one after another; Mint's hop
  squashes and stretches. (Off with "Playful motion".)
- **Notch:** resting on the small row's plain part opens the full notch; a folded notch closes sooner; pulling the
  little Mint out of the notch carries the orb with the pointer; dragging the orb near the notch opens a drop zone
  (it squeezes, swells and jiggles in). Fixed: a flight into the notch interrupted by a mouse press left a black
  shape and the orb stuck under the notch; "100%" was cut off in the battery wing.

## 0.5.2 (2026-10-01)

- **Paste works everywhere:** the first-run prompt for the Gemini (and other) keys is a native window of the
  launcher, which had no Edit menu, so ⌘V did nothing there. It now has one, and its key fields paste on their
  own (`launcher/ear/EditMenu.swift`). Every text field inside Mint also pastes, copies, cuts, selects all and undoes
  even without the menu (`mint/ui/pasteable.py`).
- **Install without the approval hunt:** `curl -fsSL https://hey-mint.pages.dev/install.sh | bash` downloads the
  latest release, checks it, installs it, approves it with macOS (removes the download mark a free, un-notarized
  app would otherwise be stopped by) and opens it (`packaging/install.sh`).
- **A proper DMG window:** the app, a dashed arrow to Applications, what to do if macOS blocks the app and a link
  to the install command (`packaging/dmg*`, built with dmgbuild, no Finder needed on the build Mac).

## 0.5.1 (2026-10-01)

- **Notch you control:** hovering only shows the small row of controls; a click on the notch opens the full notch
  and a second click folds it back (it also folds by itself after a few unvisited seconds). Drag the little Mint
  away from the notch to pull it out: it stretches on an elastic, springs back if let go, and leaves the notch
  (orb mode) when pulled far enough.
- **Fixed:** the small row's buttons (mic, voice, chat, sleep, eye, menu) didn't react to clicks: the full notch
  opened under the pointer while reaching for them, and a faded-out label sat over them.

## 0.5.0 (2026-10-01)

- **Files into apps** (`mint/tools/handoff.py`): "compress it with Keka", "open these in Preview", "extract this".
  Mint hands files over like Finder's Open With (sandboxed apps included), answers the app's save-location
  question for the job asked, and names the file it made. "Drag it into Keka" really drags: the file is shown in
  the notch, the pointer carries it onto the app's window, then goes back. Misheard app names are matched.
- **A richer notch** (`mint/ui/notch*.py`, with ideas from boring.notch): hover opens a home with Mint or the
  player, this week's calendar and the battery; a Shelf for files (drop on the notch, drag out, AirDrop, share);
  search in the notch (files, folders and apps as tiles, 3 × 1 to 3 × 3 grids, path on hover); a charging peek.
  Found files and a new song open the notch at once, even while Mint talks; "Hey Mint" always shows the little
  Mint, also over a song; hovering while Mint talks shows its words.
- **Connectors for file jobs:** a connector action can hand files to its app (Keka's scripted "compress" does
  nothing from a script); "compress", "zip", "extract" and other verbs count as asking for the action.
- **Calmer notch:** hovering is two-stage (a short rest shows a small row of controls, staying opens the full
  notch); clicking the notch no longer opens the chat (there is a chat button; a click only closes it). The
  right-click menu is down to Microphone, Spoken replies and Settings; the rest moved into Settings.
- **Fixed:** asking for the notch again while Mint was still leaving it was ignored, leaving the orb on screen
  (or hiding the notch); "stop" clears the words on screen.
- **Fixed:** closing the chat could hide every Mint window, so Mint looked crashed; "stop" now also refuses
  tool calls the model sends after it in the same turn; notch search and shelf tiles start a drag from their
  picture too.
- **Music: Spotify and Apple Music** (`mint/tools/music.py`, `mint/ui/music_player.py`): "play Blinding Lights",
  "play some lo-fi", "next", "pause", "what's playing", volume, shuffle, repeat, seek. Spotify links are found
  without a Spotify login or developer account; genres use Spotify's own playlists. A mini player (cover, progress,
  controls) shows while music plays; in notch mode the notch becomes the player (cover and bars in its wings,
  controls on hover). Settings ▸ Appearance turns it off.
- **Apple apps, all the way** (`mint/tools/apple_apps.py`): Notes (search, read, add to, change, rename, move),
  Reminders (due/overdue, complete, reschedule, move), Calendar (move, rename, edit; clash warnings), Contacts
  (lookups), Maps (directions and travel time), Safari (Reading List, bookmarks), Photos (find, export copies) and
  Pages/Keynote/Numbers (new documents). Every change can be undone; deleting only when asked.
- **Settings ▸ Connectors** (`mint/tools/connectors.py`, `connector_maker.py`): everything Mint can connect to and
  its status on this Mac, and "integrate <app>": Mint reads an app's scripting dictionary, plans a small tested
  connector and saves it after a yes. Connectors only talk to their own app and never send, delete or pay unless
  asked in that request.
- **Fixed:** a tool schema with an empty choice made the voice session refuse to connect; a new test
  (`tests/test_declarations.py`) checks every tool against the Live API's rules. Settings text no longer gets cut off.

## 0.4.0 (2026-09-30)

- **Notch mode (Dynamic Island at the camera):** Mint can live in the MacBook notch instead of the floating orb -
  its face beside the camera, the island dropping down from the notch for cards, calls and progress (menu bar
  toggle, or "become the notch" / "go out of my notch"). Switching is live, with no restart: the orb flies into the
  notch or drops back out. In notch mode the notch wraps each card into one black shape (compact sizing, Settings ▸
  Appearance ▸ Notch). Mint doesn't unload itself while in notch mode.
- **Feelings from the conversation, and a cuter face:** Mint now reads the moment (Jev, about 0.4 s) - a sad
  face when you share something sad, a laugh at a joke, applause for your good news, hearts when it comforts
  you - and stays neutral for ordinary requests. The orb has sparkly eyes, rosy cheeks, a tiny cat mouth at
  rest and floating "z"s while asleep.
- **A close (×) button on every pop-up:** island scenes, the schedule and info cards, video, trackers, drop, lessons,
  meetings, the picture card and the clipboard, in both modes. Closing hides the card; it never stops the work under
  it (a recording keeps recording).
- **Settings ▸ Models & agents:** keys for OpenAI, Anthropic (Claude), OpenRouter, Groq, xAI, Ollama and custom
  OpenAI-compatible endpoints, each with Test; up to three backup models for every agent with Gemini as the last
  resort; edit or add agents (name, role, instructions, model, backups, thinking, web tools). A second Gemini key
  is optional: "split" gives the voice its own key, or it is a backup that takes over on rate limits. OpenAI and
  Gemini were tested live; Claude, Groq, xAI and Ollama against local test servers only.

## 0.3.1 (2026-09-30)

- **Signed releases:** the app is signed with the Hey Mint Release certificate, so from now on updates install themselves and keep Microphone, Accessibility and Screen Recording. Coming from 0.3.0 (unsigned), install this version by hand once.

## 0.3.0 (2026-09-30)

- **Telegram: files and quick share.** Send Mint a PDF, document, photo, video or audio file from your phone:
  with a caption it is saved in the Mint folder's "From phone" and done ("summarise this"); without one you get
  buttons (Summarise, Translate, To spreadsheet, Copy text, Show on Mac). Albums arrive as one request. From the
  Mac: /clip (the clipboard), /last (the last screenshots), /files (what Mint made), /send <file or folder>,
  /paste <text> (onto the Mac's clipboard). The user's own words, not a file's name, decide what they asked.
- **Telegram looks like an app:** a command menu, buttons on every step (Pause, Stop, Screen, Run again, Undo),
  a quick keyboard, a live plan with a spinner and timings, Mint's cards as pictures, a welcome card.
- **Screenshots of any window:** "screenshot my Claude Code window / the Chrome window" now works when the window
  is covered, on another Space, or a full-screen app (live, not stale), saves exactly where asked
  (`~/Folder/name.png`), and is sent to your phone when the request came from Telegram.
- **Never sends by accident:** in a messaging app, Mint refuses Return, Send buttons and blind clicks unless you
  asked to send, reply or message someone.
- **Keys survive reinstalls:** install.sh merges .env instead of overwriting it; ⌘C/⌘V/⌘X/⌘A/⌘Z work in Mint's
  text fields (a hidden Edit menu).
- **Pictures with Image Playground** (`mint/tools/imagegen.py`, `mint/ui/image_card.py`): "make an illustration of…"
  draws on your Mac in seconds through two small shortcuts Mint installs ("Mint Draw", "Mint Redraw"; one Add
  Shortcut click each). A card by the orb shows the picture with "Describe a change…" (redraws, every version kept),
  Save…, Another, Improve (a richer prompt), Copy and Open in Image Playground; all by voice too.
- **Apple Shortcuts, made for you** (`mint/tools/shortcut_maker.py`, `shortcut_library.py`): "make me a shortcut
  that…" plans it from 39 verified Shortcuts actions, reads the steps back and, after a yes, opens it for one Add
  click. Settings ▸ Apple Shortcuts lists Mint's own shortcuts (Add), yours (Run, "Mint may run it"), and Create a
  shortcut. Never sends messages or deletes; email is a draft; shell commands are always shown.
- **Autopilot:** no nudge after a question that was answered; a bare "All done." to a new request is caught and the
  request is done.
- **Welcome tour:** pictures and Shortcuts added (14 features), the list fits, three things to try.
- **Welcome window, light theme:** pale sky-blue background with drifting light, Liquid Glass (NSGlassEffectView)
  cards, fields, chips and buttons, deep-navy text and sky-blue highlights.
- **Reliability, from the benchmark (67% -> 96% on 70 tasks):**
  - **Save and create where asked:**
    - spreadsheets and PDFs save where the user says (`save_to`, or the path in the request)
    - `data_to_sheet` takes `data` (no scratch CSVs) and writes a correct Total row
    - new `edit_spreadsheet` edits an .xlsx in place
    - web tables are read directly
  - **Apple apps:** reminders, notes and calendar events go into the named list/folder/calendar, matched ignoring spaces and case. New `create_event` checks clashes. Mail drafts really open in Mail.
  - **Dates:** "today/tomorrow" come from the user's words; Mint reconnects after midnight so the date is right.
  - **Files:**
    - a missing file with a close name is used (typo) or offered (a lookalike)
    - `find_files` suggests the same name in another format
    - listings show exact ages
    - "Markdown" means .md
    - creating a file that exists adds below instead of replacing
    - a guard stops overwrites that would lose the user's lines
  - **Tidy and merge:** tidy only skips files still being written; duplicates are by content. New `merge_folders` keeps the newest copy, puts older ones in `older/`, is undoable.
  - **New `calculate` tool:** exact arithmetic for totals and conversions.
  - **Clipboard:** `to_file` writes copies into a file exactly; restore reports the right item; Mint's own pastes are no longer recorded as the user's copies.
  - **TextEdit:** .rtf files are edited directly (formatting kept); stale windows are reopened; saves are verified.
  - **OCR:** `ocr_copy` returns the full text and can save it.
  - **Video:** "cut out 0:05-0:15 as clip.mp4" keeps that part.
  - **Agents:** save to the named path; a clear message (no retries) when the OpenAI account is out of credits.
  - **Session:** a typed request is resent after a dropped session; hearing fixes are never saved from typed requests.
  - **Also new:** Telegram remote control and ChatGPT/Claude desktop app control (from a parallel session).
- **Telegram remote control** (`mint/app/telegram.py`): text or send voice notes to your own Telegram bot from
  anywhere; Mint runs them on the Mac and mirrors its work live into the chat (one "working" message updated step
  by step, then the reply, plus screenshots and files it made). Pairing with a 6-digit code (only your account),
  /stop /status /screenshot /pause /resume, read-only mode, alerts from trackers and agents, an audit log.
  Outbound long polling only: no server, no port forwarding.
- **ChatGPT and Claude app control** (`mint/tools/agentapps.py`): "ask ChatGPT to …", "what did Claude answer?",
  "is Claude still working?", open, list and start chats or Claude Code sessions, stop a reply. Native
  accessibility, the prompt verified before one Send, replies treated as quoted data. Trackers: "tell me when
  ChatGPT finishes", "let me know when Claude is done".
- **Your own wake word** (`mint/voice/wake_train.py`): type "Hey Jarvis" (or any two-three words) in Settings ▸
  Voice & wake word and train it on your Mac in about 90 s, from system voices plus optional takes of your own
  voice. Checked before it is used (93% of unseen voices, ~1 false wake an hour in testing); "Hey Mint" can stay
  on too. Both the Python detector and the Swift Mint Ear load it.
- **Reliability benchmark** (`bench/reliability/`): 50 sandboxed long-horizon tasks with complications (typos,
  locked files, interruptions, slow and failing pages, two-turn follow-ups), each set up, run against the live
  app and checked by its end state. Mint prints `[done]` when a request is finished.
- **Deaf-session watchdog:** a typed request that gets nothing back in 30 s reconnects with a fresh session and
  is sent again (seen after a voice-change reconnect: the resumed session accepted requests but never answered).
- **Automatic updates** (`mint/app/updater.py`): the packaged app checks GitHub releases at launch and twice a
  day, downloads in the background, verifies the checksum and that the new app is signed with the same
  certificate, then swaps it in place while the Mac is idle and reopens it. No second copy; permissions stay. A
  free self-signed release certificate (`packaging/make_release_cert.sh`) keeps macOS permissions across updates
  without a paid Apple Developer ID.
- **Settings, redesigned:** a sidebar of pages like System Settings, with grouped cards. New pages: Accounts &
  keys (Gemini required; OpenAI and TypeSafe optional; Google via Internet Accounts), Usage, and Updates & Help.
- **Usage** (`mint/core/usage.py`): tokens per model per day (requests, input, output, thinking), counted from
  every Gemini request, the Live session and the OpenAI agents. Counts only, never content.
- **Language:** Mint answers in the language you speak, or always in one you pick (Settings ▸ Speaking, or "always
  answer in Hindi").
- **Notifications** (`mint/tools/notifications.py`): "what did I miss?", read, filter, open, dismiss and clear
  notifications, and reply where the app allows (read back first, sent only when asked). Through Accessibility:
  no new permission.
- **Undo** (`mint/tools/undo.py`): "undo that", "undo the last 3 things", "redo". A 24-hour journal of Mint's own
  reversible actions: Mac switches, window layouts, rewritten and typed text, reminders, notes, file moves and
  renames, clipboard changes, settings changed by voice.
- **Report a problem:** the menu bar and Settings open a prefilled GitHub issue; recent errors (paths, emails,
  keys and speech removed) go on the clipboard to paste in if you choose.
- **Google, locally:** Settings shows which Google accounts Mail and Calendar have, with a button to add one in
  Internet Accounts. No Mint sign-in, no server.

## 0.2.0 (2026-09-29)

- **Welcome window** (`mint/ui/onboarding.py`): the first launch opens a guided setup. It covers:
  - your name and what to call Mint, with a live preview (a new name gets its own wake word)
  - what you do
  - a voice, tap to hear it
  - Microphone, Accessibility, Screen Recording, Input Monitoring, Calendars and Reminders: each with why it's needed, its live status, and Allow (macOS's prompt, then the right Settings pane)
  - the shortcuts as keycaps, click to change
  - a 12-feature tour with clips
  - "try this first" cards

  Esc or Skip ends it on any page; the menu bar's **Welcome tour…** opens it again. The shortcut recorder is shared with Settings.
- **Clipboard** (`mint/tools/clipboard.py`, `mint/ui/clipboard_window.py`): everything you copy (⌘C), every
  screenshot and everything Mint copies, kept on this Mac for 7 days. ⌃⌥V or "open my clipboard" turns the orb into
  a compact card (All · Mint · Pinned, search): tap the circles to pick several in order, then paste, copy, pin (up
  to 20) or delete; double-click pastes one; drag a clip out. By voice: "paste the last 5 screenshots in the chat",
  labelled clips, pins, and secrets saved to the macOS Keychain (never in the history, cleared after 60 s).
- **Documents** (`mint/tools/convert.py`): `ocr_copy` (screen, window, image, PDF or clipboard picture to the
  clipboard), `data_to_sheet` (tables on screen or in files to a clean .xlsx), `convert_document` (PDF/DOCX/text
  into another language and format - e.g. an English PDF to a Hindi Word doc - keeping headings, lists, tables).
- **Video editing by voice** (`mint/tools/video_edit.py`): trim, cut, speed, vertical crops, captions, silence
  removal, compress, GIF, join, music, fades - planned by Gemini from safe operations, rendered with ffmpeg, and
  checked (QA) before Mint reports.
- **Dictation, Wispr-Flow style** (`mint/voice/dictation.py`): hold Right ⌥ (or your key), talk, let go - clean
  text typed at the cursor in any app (fillers dropped, corrections applied, Hindi/English), ~3 s. Tap twice for
  hands-free. A live waveform on the island.
- **Your own shortcuts** (Settings ▸ Shortcuts): talk without the wake word (⌃⌥Space), dictate, open the chat.
- **Drop things on Mint:** drag files, a folder or text to the orb; the island offers what fits (summarize,
  translate to a Word doc, spreadsheet, copy text, captions, transcribe) or "Tell Mint what to do".
- **Answers as cards** (`show_card`): counts as a big number, lists with icons (files open on click).
- **Translation in place:** foreign text is covered in its own colours with the translation written over it.
- **Trackers** (`track`, `mint/tools/trackers.py`): "let me know when the download finishes / this Claude session
  is done / the build finishes / the upload completes". Downloads by the browser's partial file, Claude Code
  sessions by their transcript (and "needs you" on a pending approval), Terminal/iTerm commands by the tab's
  foreground process, any window by its progress bars and a Gemini check against your words, files by size.
  Told by voice, notification and the island; up to 12 hours, kept across restarts.
- **Guide recordings** are checked frame by frame: a clip where anything but the demo backdrop shows is
  rejected before it can be published.
- **Teaching looks recorded** (`mint/ui/teach_fx.py`): a Mint-coloured ring on the pointer, and each click
  captured with a ripple, a snapping frame and its step number. The island's teach recorder counts steps,
  pauses and carries on (`teach action=pause/resume`), then shows "Saving the skill…" and "Learned".
- **Watching a video on the island:** the title, each step and the keyframes popping in as they are picked.
- **Guide:** new sections for the island and the Mac switches, and clips of every island scene.
- **Pointing at things without words:** `show_on_screen` ("where's the share button?", "point at the gear
  icon") now looks at the screen for icons, buttons and pictures when the words search finds nothing - a
  tight box around that one thing, found on a fresh screenshot with the mouse position as a hint.
- **The island** (`mint/ui/island.py`): like the Dynamic Island, the orb morphs into a black capsule with a
  tiny live Mint face for whatever is going on, and springs back after: a meeting recorder on calls
  (record, mic and video switches; REC timer, level bars, Stop; notes progress, Notes ready), screen
  recording and "Record this area?", teaching a skill (Learning, clicks, Done), tutor lessons (step, next),
  and a schedule card for briefings and today's calendar (weather, timeline, reminders, headlines).
- **Meetings with video** (`meeting action=start video=true`, or the island's video switch): the call's
  window with sound into the meeting folder; `mic=false` records only the call.
- **Meeting notes so far** (`meeting action=so_far`): a summary of the call up to now while it keeps
  recording. Asking for "the transcript and summary" mid-call had stopped the recording; it no longer
  does, and a meeting restarted within 15 minutes under the same title is one meeting in the notes.
- **Mac switches** (`mac`): brightness, keep awake, Do Not Disturb (through two small shortcuts Mint
  prepares), window layouts through Rectangle (halves, thirds, quarters, two apps side by side, full
  screen, other display), resume music, Night Shift, Wi-Fi, show desktop / Mission Control, Settings pages.
- **Screen recording** (`screen_record`): the whole screen, one window or an area you describe ("the left
  half", "the video player"); Mint shows a box and records only after you confirm. New Swift helper
  `MintScreen` (`launcher/screenrec`, ScreenCaptureKit).
- **More instant commands:** show desktop, Mission Control, keep awake, snap left/right, maximise, full
  screen, start and stop screen recording.
- **Agents on GPT-6 Luna only:** Astra, Luna and Sage run on OpenAI's `gpt-6-luna`; OpenRouter is no
  longer used by any agent.

- **Moods:** Mint shows feelings by itself as you talk (a smile at good news, a blush at thanks, a laugh at a
  joke) and slides on its sunglasses when it finishes a task. Off with the `auto_emotions` setting.

- **Daily briefing** (`briefing`): calendar, reminders, mail, tasks, weather and headlines in one spoken
  minute; schedule it with an automation.
- **Apple Shortcuts by voice** (`shortcut`): Home scenes and lights, Focus modes, music, your own shortcuts.
- **Screenshot search** (`find_screenshot`): finds screenshots by the text in them, read on the Mac.
- **Meeting action items to Reminders** (`meeting action=reminders`).
- **Translate the screen** (`translate_screen`): any language on screen, with the translations pinned beside
  the text.
- **Mail triage and replies in your style** (`mail`): what needs you in the inbox; drafts written the way you
  write, never sent. The Mail app's inbox is now read in bulk (a big inbox had timed out).

- **Meeting notes, no bot** (`meeting`, menu bar ▸ Record meeting):
  - Recording: `MintRecorder` (new Swift helper, `launcher/recorder`) records the call's audio through
    a Core Audio tap, which needs only the "System Audio Recording" permission, plus your mic, as two
    tracks.
  - Output: Gemini writes a timestamped transcript (You vs. the others, names when said) and notes:
    decisions, action items, open questions.
  - Where it goes: the Meetings folder.
  - Offer: Mint offers to take notes when a call starts.
- **Teach by showing** (`teach`): Mint watches you do a task once and saves it as a skill with
  parameters. Passwords are never recorded.
- **Tutor mode** (`tutor`): "show me how to…" points at each control on screen and moves on when you do
  it.
- **Edit selected text by voice** (`edit_selection`): rewrite, fix, shorten, translate in place, in any
  app.
- **Documents to spreadsheet** (`make_spreadsheet`): many PDFs, scans or receipts into one .xlsx (new
  dependency: openpyxl).
- **Tidy a folder** (`tidy`): a plan first, then apply, then undo. It never deletes.
- **Instant commands:** "volume 30", "next song", "pause", "mute" run the moment you stop talking,
  never twice.
- **"Which memory did you use?"** (`memory_used`).
- **Mint storage folder** (Settings ▸ Storage & Privacy, or by voice): everything Mint makes goes into
  one folder with Documents, Meetings, Videos, Agents and Spreadsheets.

- **Watching videos** (`watch_video`):
  - What it takes: a YouTube, X, Vimeo, Loom, TikTok or Instagram link, a video or audio file, or
    "this video" on screen.
  - What it gives: what the video is, the key moments with timestamps, and its look and feel (from
    about 12 scene-change keyframes on one contact sheet, plus measured pace and colours).
  - How speech is read: captions when there are any, otherwise Gemini transcribes it in parallel
    two-minute pieces (optionally `parakeet-mlx` on the Mac).
  - Follow-ups and frames: follow-up questions are answered from the cache, and `at` shows an exact
    frame.
  - Tools: frames come from AVFoundation and audio from `afconvert`, so no ffmpeg is needed. Web
    videos come through `yt-dlp` (new dependency).
  - Sub-agents with web access can watch videos too.
- **Automations** (`automation`):
  - Triggers: once, daily at a time on some days, every N minutes (optionally between two times), a
    new file in a folder, an app opening, N minutes before calendar events.
  - Actions: Mint does it, a sub-agent does it, or a notification.
  - Safety: automations never send, buy or delete.
  - When Mint has unloaded: Mint Ear starts Mint when one is due.
- **Tasks that last** (`task`):
  - Plans are saved and survive restarts and "stop" (which now pauses the task).
  - Steps can be split into sub-steps (3.1, 3.2), replanned or annotated.
  - "Where were we?" resumes with the outline and notes.
  - `step_done` records what was checked.
- **Memory:**
  - Without a TypeSafe key, filing facts, replacing outdated ones and recall now use Gemini Flash
    Lite instead of word matching.
  - Changed facts keep their earlier value.
  - Relative dates are stamped with the day they were said.
  - A daily tidy merges duplicates and drops facts whose date has passed, logging every change.
- **The journal** (`recall_history`): "what did we do yesterday?", "when did I ask about flights?",
  "what did Astra find on Monday?", answered from the conversation history, tasks, automations and
  videos.
- **Activity timeline** (opt-in): the app, window title and page address in front, text only, for
  14 days. It answers "what was I working on?" and "how long was I in Slack today?".

## 0.1.2 (2026-09-28)

- A developer handbook ([docs/development.md](docs/development.md)): running from a checkout,
  where new code goes, testing, building the Mac app and releasing.
- One app: the screen-control engine behind the `desktop` tool (from jev-use / Desktop Voice) is
  now built into Mint.app as `MintEngine`. It starts on demand as part of Mint, uses Mint's
  Accessibility permission and quits with it. The separate Desktop Voice app is no longer needed.
- Fix: Mint no longer refuses to start without Desktop Voice, which made the 0.1.1 app unusable on
  other Macs. Without a TypeSafe key the `desktop` tool is hidden and Mint uses `ui_act`.
- `install.sh` creates its own persistent signing identity, so macOS keeps Mint's permissions
  across rebuilds without jev-use installed.
- `run.sh` no longer needs the Desktop Voice app.

## 0.1.1 (2026-09-28)

- Fix: the voice package and the example skills were left out of the repository (and the
  0.1.0 app) by an over-broad `.gitignore`. Tests now import every module.

## 0.1.0 (2026-09-27)

First public release.

- Voice assistant for macOS on Gemini Live, with an on-device "Hey Mint" wake word and voice lock.
- 88 tools: apps and windows, clicking and typing through Accessibility, files, web search,
  full browser control, menus, screenshots, clipboard, calendar, reminders, notes, mail drafts.
- Showing things on screen (box, underline, highlight, circle, arrow) and 60 fps orb motion.
- Skills learned from experience and a searchable memory, both editable.
- Background agents (research, code, documents, Codex builds) shown as critters, with teams.
- Illustrated guide at https://hey-mint.pages.dev/.
- A downloadable app (DMG) with Python, libraries and models bundled, and a first-run window for the API keys.
