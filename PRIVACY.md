# Privacy

Hey Mint runs on your Mac. There is no Hey Mint server, no account and no analytics in the app: it tells the
Project nothing about you or how you use it. What leaves your Mac goes straight from your Mac to the AI services
**you** choose, using **your own** API keys, under those services' terms.

## Stays on your Mac

- **Asleep:** the wake word ("Hey Mint"), the voice lock and speaker checks run on your Mac. While Mint is
  asleep, no audio leaves it.
- **Your data:** memory, learned skills, settings, chat history, clipboard history, dictation history,
  meeting notes and recordings are saved as local files (in `~/Library/Application Support/Mint` and
  your Mint folder). Delete them any time.
- **Passwords and keys** you ask Mint to keep go into the macOS Keychain. They are never kept in the
  clipboard history, memory or logs.
- **Text recognition** of screenshots and documents uses Apple's Vision framework on your Mac.

## Sent from your Mac

| When | What is sent | To |
|---|---|---|
| Mint is awake (after the wake word, a shortcut or a typed request) | Your voice and words, and screenshots or text from the screen when a task needs them | Google Gemini API |
| Dictation | The audio you hold the key for | Google Gemini API |
| Meeting notes, video watching and editing, translations, documents | The recorded audio, video frames or captions, and the document text being worked on | Google Gemini API |
| Thinking, background agents, web tasks or screen work with another AI provider (optional; only once you add its key, connect its plan or pick its model; for coding jobs, also when Codex is already signed in on your Mac) | The task and what it works on: files, pages, and pictures or text from the screen | That provider: Anthropic (Claude), OpenAI (ChatGPT, Codex), OpenRouter, Groq, xAI, or an address of your own. A model that runs on your Mac through Ollama gets it without it leaving your Mac (Ollama's cloud models do not run there) |
| Memory | Short pieces of what Mint remembers, so it can find the ones that fit a request | Google Gemini API |
| Looking things up on the web (when you ask, or a task needs it) | The search words or the address of the page, and for a quick answer the country set on your Mac | Google (through Gemini), DuckDuckGo, Yahoo or Wikidata, and the sites it opens; Exa or Tavily if you add their key |
| The Weather and On this day widgets of Mint Widgets (optional; only once you install it and put them on your desktop) | The city you choose and the words you look for it with; the date | Open-Meteo; Wikipedia |
| The Weather widget on a notch board (optional; only once you put it there and type a city) | The city you typed, and the place that was found for it | Open-Meteo |
| Mint Face ID (optional; only once you install it) | Nothing. The camera is on only while your Mac is locked and awake, or while you add or try a face. Pictures are looked at in memory and dropped; a face is kept as numbers, with your Mac's password, in a file only this Mac's Secure Enclave can open | Nobody |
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

Read each provider's terms: Google's for the Gemini API, TypeSafe's, and those of any provider you added. Some free tiers
may use your data to improve their models. Paid tiers usually don't.

## The website

[hey-mint.pages.dev](https://hey-mint.pages.dev/) counts visits with
[Cloudflare Web Analytics](https://www.cloudflare.com/web-analytics/): which pages, the country, the page people came
from, the browser, system and kind of device, and how fast pages load. It sets no cookies, and the Project sees totals,
not who you are. Some pages load their fonts from Google, and the download button asks GitHub for the latest version.
The app is not part of this.

## You are in control

- "Stop" halts everything at once. "Go to sleep" stops listening until the wake word.
- Meeting and screen recordings start only when you press record.
- Dictation listens only while you hold the key.
- Mint is invisible in screen shares unless you ask it to show.
- Never sends email on its own (drafts only). The one exception is email control, which you set up: Mint
  replies by email only to the allowed senders who wrote to it. Messages, posts and forms go out only when you
  asked.
- Watching your coding agents (Claude Code, Codex) reads their own session logs on your Mac; nothing from them
  is sent anywhere, apart from what you ask about out loud.

## Contact

Questions or concerns: open an issue, or contact the Maintainer through
[github.com/shivatmax](https://github.com/shivatmax).

*Last updated: 26 December 2026.*
