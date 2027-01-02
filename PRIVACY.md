# Privacy

Hey Mint runs on your Mac. There is no account and no analytics in the app, and your requests never pass through a
server of the Project: it tells the Project nothing about you or how you use it. What leaves your Mac goes straight from your Mac to the AI services
**you** choose, using **your own** API keys, under those services' terms.

## Stays on your Mac

- **Asleep:** the wake word ("Hey Mint"), the voice lock and speaker checks run on your Mac. While Mint is
  asleep, no audio leaves it, except a dictation, a recording or a call Copilot listens to, when Gemini is
  the one writing it down (see the table).
- **Everything you say and show Mint, when it runs on *This Mac*** (Settings ▸ AI models & agents ▸ *What Mint runs on*). Open
  models on your Mac listen, think and speak, and Gemini gets nothing, even if a key is still saved. Where the
  table below says Google Gemini API, nothing is sent there. What needs the web still goes out (searches, the weather, sites Mint opens),
  and so does what you give to a plan, an agent or a screen model of your own.
- **Speech to text, when your Mac does the writing.** Your Mac writes down dictation (Settings ▸ Mint apps ▸ Dictation ▸
  *Written down by*) and meetings (Settings ▸ Mint apps ▸ Dictation ▸ Storage and more ▸ *Meeting transcripts*) when the
  speech model marked *✓ in use* in Settings ▸ Mint apps ▸ Dictation is downloaded and the setting is *On this Mac*, or
  *Automatic* and that model knows the language you picked. It works offline. On *Gemini*, or when *Automatic*
  can't use a model, Gemini does it. *On this Mac* never sends the audio; without a working model it says so.
- **Your data:** memory, learned skills, settings, chat history, clipboard history, dictation history,
  meeting notes and recordings are saved as local files (in `~/Library/Application Support/Mint` and
  your Mint folder). Delete them any time.
- **Passwords and keys** you ask Mint to keep go into the macOS Keychain. They are never kept in the
  clipboard history, memory or logs.
- **Text recognition** of screenshots and documents uses Apple's Vision framework on your Mac.

## Sent from your Mac

| When | What is sent | To |
|---|---|---|
| Mint is awake (after the wake word, a shortcut or a typed request) | Your voice and words, and screenshots or text from the screen when a task needs them; when you name a site or page you had open, the entries of your browser's history that match (title and address, without codes in it); the same when Mint checks an address it isn't sure of | Google Gemini API |
| Dictation, when your Mac writes it down | Nothing: not your voice, not the text (unless you later ask Mint what you dictated) | Nobody |
| *Also clean it up with AI* for that dictation (optional; off until you turn it on) | The text, not your voice, with your name if you set one, the app you are typing in and your *Words to spell exactly* | Google Gemini API. Anthropic instead if your Claude plan does Mint's thinking and the full Mint does the clean-up, not its small helper (for example when you transcribe a dictation again) |
| Dictation, when Gemini writes it down: you chose *Gemini*, or, on *Automatic*, the model in use isn't downloaded, doesn't know the language you picked or fails. Never with *On this Mac*: it tells you it failed instead | Your voice: the whole dictation with your *Words to spell exactly*, and short clips while you speak for the live words (off with *Show the words as you speak*). Then its text, to tidy it, with the same details as in the row above | Google Gemini API; for the tidying, the same as in the row above |
| Meeting transcripts, and the live transcript during a call | When your Mac writes them down: nothing. When Gemini does (you chose *Gemini*, or, on *Automatic*, the model in use isn't downloaded, doesn't know the language you picked or, for the transcript after the meeting, fails; never with *On this Mac*): the recorded audio, with names and words to spell right (from the calendar event, your list and what Mint has learned) | Google Gemini API |
| Meeting notes, action items and suggestions during a call, also when your Mac wrote the transcript | The transcript's text and the notes, with your name, the names of the people invited, and names and words to spell right; not the audio | Google Gemini API, or the Claude, ChatGPT or Google AI Pro plan that does Mint's thinking |
| Questions about your meetings | The question and the parts of transcripts and notes that fit it | Google Gemini API, or Anthropic if your Claude plan does Mint's thinking |
| Finding things in your meetings by meaning (on by default; off with `meeting_ask_embeddings` in `settings.json`) | Short pieces of the transcripts and notes, after each meeting, and your questions | Google Gemini API |
| Copilot on calls (optional; off until you turn it on) | What was said, as text, and your Copilot profile; for facts, a short search in your connected apps or on the web. The call's audio too when Gemini writes it down: you chose *Gemini* for *Meeting transcripts*, or, on *Automatic*, the model in use isn't downloaded or doesn't know the language you picked. Never with *On this Mac*: without a model, Copilot doesn't listen and tells you to download one | The same as for meeting notes; the audio only to the Google Gemini API |
| Video watching and editing, translations, documents | The recorded audio, video frames or captions, and the document text being worked on | Google Gemini API |
| Thinking, background agents, web tasks or screen work with another AI provider (optional; only once you add its key, connect its plan or pick its model; for coding jobs, also when Codex is already signed in on your Mac) | The task and what it works on: files, pages, and pictures or text from the screen; for a site or page you name, the matching entries of your browser's history (title and address) | That provider: Anthropic (Claude), OpenAI (ChatGPT, Codex), OpenRouter, Groq, xAI, or an address of your own. A model that runs on your Mac through Ollama gets it without it leaving your Mac (Ollama's cloud models do not run there) |
| Memory | Short pieces of what Mint remembers, so it can find the ones that fit a request | Google Gemini API |
| Looking things up on the web (when you ask, or a task needs it) | The search words or the address of the page, and for a quick answer the country set on your Mac | Google (through Gemini), DuckDuckGo, Yahoo or Wikidata, and the sites it opens; Exa or Tavily if you add their key |
| The Weather and On this day widgets of Mint Widgets (optional; only once you install it and put them on your desktop) | The city you choose and the words you look for it with; the date | Open-Meteo; Wikipedia |
| The Weather widget on a notch board (optional; only once you put it there and type a city) | The city you typed, and the place that was found for it | Open-Meteo |
| Quick links in the notch (optional; only for links you add, and only with *Pictures from the websites* on, as it is at first) | Once the link is added or tried: a request for the front page and the icon of the website, until Mint has the picture (at most every 6 hours, and after a restart); not the rest of the link, nothing about you | That website, the server it keeps its icon on, and where they redirect to |
| Mint Face ID (optional; only once you install it) | Nothing. The camera is on only while your Mac is locked and awake, or while you add or try a face. Pictures are looked at in memory and dropped; a face is kept as numbers, with your Mac's password, in a file that takes this Mac's Secure Enclave and a key in your keychain to open | Nobody |
| Weather and headlines | The place or topic. Without a place, the weather service works out roughly where you are from your IP address | wttr.in; Google News |
| Apps you connect in Settings ▸ Connectors, such as Notion, Linear or Slack (optional) | What a request needs to read or change there; the app's name, when you ask Mint to find a new one | That app; for finding one, the MCP Registry (registry.modelcontextprotocol.io), your thinking model with web search, and the app's own site; Composio as well, for the apps you connect through it with your Composio key |
| Downloading an extra, such as a speech model or the voice lock (when you turn on a feature that needs one) | A request for the file, with no data about you | GitHub, Hugging Face (blob.handy.computer if it is down) or PyPI |
| Other AI apps (optional; off until you turn it on) | The state and outcome of the jobs they ask Mint for, which can include text read from the screen | The AI app you connected, and its provider |
| Quick choices and the screen-control engine (optional) | The request and what Mint is choosing between: names of controls, apps, accounts and skills, text on the screen, and on a web task the page's address, text and filled-in fields. Also the latest words of your conversation, and words Mint heard while awake, to tell whether they were meant for it. No screenshots | TypeSafe Jev, once you add its key |
| Telegram remote control (optional; off until you add your own bot token and switch it on) | The requests and voice notes you send your bot, Mint's steps and replies, and screenshots or files from those requests | Telegram (your own bot, through the Bot API; voice notes are transcribed by the Google Gemini API) |
| Email control (optional; off until you set it up) | Mint reads new mail in the address you give it (only messages from senders you allowed, with the subject prefix) and sends its replies to them | Your mail provider (IMAP / SMTP, or Apple Mail) |
| Google Meet calls (optional; only when you ask for a call) | Mint's voice, and your screen while it is shared, to the people in the call | Google Meet (in a separate Chrome window) |
| Downloading a video (when you ask) | Requests for the page and the video, as a browser would; for a signed-in video, your Chrome's cookies for that one site go to that site (kept in a private file, deleted after) | The video's own site |
| Watching or editing a web video | The video's address | The video site (via yt-dlp) |
| Opening Settings ▸ Mint apps or the Mint apps page of the welcome window, and adding an app | A request for the list of apps, or for the app, with no data about you | GitHub |
| Checking for updates of the Mint apps you added (every 12 hours, only if you added one; off with Settings ▸ Mint apps ▸ Update apps automatically) | A request for the list of apps, or for the new version, with no data about you | GitHub |
| Checking for updates (the downloaded app, at launch and every 12 hours; off with Settings ▸ Automatic updates) | A request for the latest release, with no data about you (GitHub sees your IP address, as with any download) | GitHub |
| The welcome window and *What I can do* in the downloaded app, when they show their short clips | A request for the clip, with no data about you (Cloudflare, which hosts our website, sees your IP address, as with any download) | hey-mint.pages.dev |

Read each provider's terms: Google's for the Gemini API, TypeSafe's, and those of any provider you added. Some free tiers
may use your data to improve their models. Paid tiers usually don't.

## The website

[hey-mint.pages.dev](https://hey-mint.pages.dev/) counts visits with
[Cloudflare Web Analytics](https://www.cloudflare.com/web-analytics/): which pages, the country, the page people came
from, the browser, system and kind of device, and how fast pages load. It sets no cookies, and the Project sees totals,
not who you are. Some pages load their fonts from Google, and the download button asks GitHub for the latest version.
The small badges at the bottom are pictures from opensourcealternatives.to, macappindex.com and trymacapps.com, which see
your IP address when you scroll down to them.
The app is not counted here. It only fetches the clips of its welcome window and *What I can do* from the same address (see the table).

## You are in control

- "Stop" halts everything at once. "Go to sleep" stops listening until the wake word.
- Meeting and screen recordings start only when you press record or ask for one; calls also by themselves if you
  set them to record automatically (off until you turn it on).
- Dictation listens only while you hold the key or, after a double tap, until you tap it again (the same with
  the hands-free shortcut, if you set one: press to start, press to stop).
- Mint is invisible in screen shares unless you ask it to show.
- Never sends email on its own (drafts only). The one exception is email control, which you set up: Mint
  replies by email only to the allowed senders who wrote to it. Messages, posts and forms go out only when you
  asked.
- Watching your coding agents (Claude Code, Codex) reads their own session logs on your Mac; nothing from them
  is sent anywhere, apart from what you ask about out loud.

## Contact

Questions or concerns: open an issue, or contact the Maintainer through
[github.com/shivatmax](https://github.com/shivatmax).

*Last updated: 2 January 2027.*
