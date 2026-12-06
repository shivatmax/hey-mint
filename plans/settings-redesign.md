# Settings redesign (6 Dec 2026)

Before shots: /tmp/mint-x/shots/settings-before/ (every page, light + dark, window + full page). After shots:
/tmp/mint-x/shots/settings-after/. Shot + timing tool: /tmp/mint-x/shots/tools/settings_shots.py (offscreen, never
shows the window, prefs on a temp copy, Claude's live limits request stubbed).

## Measured before (this Mac, offscreen harness, light)
- Open: main thread blocked 341 ms. Page switch: main thread blocked 29-351 ms per page (waits up to LOAD_WAIT
  0.25 s for the page's facts, twice on pages with a part).
- Time to real content: General and Permissions & Privacy >20 s (permissions.snapshot -> screen-recording probe),
  Connectors 4.7 s, Models & agents 3.4 s (claude auth status, codex app-server, engine checks), the rest 0.2-0.7 s.
- "Loading…" spinner card in place of the whole page while it waits; the whole page appears at once.

## Problems the user named
1. Order: most-used things buried; Backup (fallback models) and the Gemini voice setup are at the bottom, advanced
   only.
2. Models & agents is messy: every key is a big row with 3-4 buttons; the plan sign-ins are big rows too.
3. Coding agents: Claude asked for twice (Claude plan sign-in at the top, "Claude Code Connect" and "Claude Code ·
   account" at the bottom, plus Cody's own "Sign in…" row); Codex/ChatGPT mixed up; only Claude has
   Connect/Disconnect.
4. The same clutter on every page: duplicates (API keys on both Accounts and Models & agents; "Show advanced settings"
   on General and the Essentials | All settings switch), long rows of rarely used switches.
5. Speed: spinners, page waits, slow status reads.

## New page list and order (sidebar, grouped with small gaps, search field on top)
| # | Key (unchanged) | Title | Notes |
|---|---|---|---|
| 1 | general | General | Needs your OK (own part), Assistant, Behaviour; Getting to know + Restart/Quit at the end |
| 2 | models | AI models & agents | was "Models & agents"; second because it is where setup happens |
| 3 | voice | Microphone & voice | |
| 4 | speaking | Speaking | |
| 5 | speech | Dictation | |
| - | | | gap |
| 6 | looks | Appearance & Sound | |
| 7 | shortcuts | Shortcuts | |
| 8 | files | File actions | |
| - | | | gap |
| 9 | accounts | Accounts | Google, Telegram, Email (no API keys any more: a link row to AI models & agents) |
| 10 | connectors | Connectors | |
| 11 | meetings | Meetings | NEW page: the Meetings rows + settings_meetings.build_rules_rows (moved off Permissions & Privacy) |
| - | | | gap |
| 12 | brain | Skills & Memory | |
| 13 | storage | Permissions & Privacy | permissions as their own part (the rest shows at once) |
| 14 | usage | Usage | Claude/ChatGPT limit meters live here (the AI page links to them) |
| 15 | help | Updates & Help | |

Page keys never change (setup_guide, connectors' settings_page, main.open_settings use them). ALIASES gain
"meeting"/"meetings"/"recording" -> meetings, "ai"/"agents"/"subscriptions"/"keys"/"api keys" -> models.
Anchors that moved: select(page, anchor) looks the anchor up in ANCHOR_PAGES first (keys -> models, telegram/email/
google/meet -> accounts, meetings -> meetings, claude_code -> models), so old links land on the right page.

Search: a field at the top of the sidebar. Typing filters the sidebar to pages whose title, section titles or
keywords match, each with the matching part ("Speaking ▸ Language"); Enter or a click opens it scrolled there.

## AI models & agents (settings_models.py) - order
1. **API keys** - compact: one slim row per key that is set (Gemini key 1 "voice and thinking", Gemini key 2-5,
   TypeSafe, OpenAI, Anthropic, …): brand tile, name, a short "••••1234" badge (orange "Resting" when Google benched
   it). No Gemini key: a single prominent "Add your Gemini key" row. Last row: **Add or remove keys…** -> Keys sheet.
2. **Backups** (was advanced-only, at the bottom) - "When a model can't answer": the chain "A → B → Gemini" +
   Choose…; Gemini as the last resort (switch); with 2+ Gemini keys, "Using several keys" (voice on key 1 / key 1
   first) - the Gemini voice setup.
3. **Subscriptions** - one compact row each: Claude plan (Claude Code), ChatGPT plan (Codex), Google AI Pro plan
   (Antigravity). Row: tile, "Claude plan", status line ("Connected · Acme · Team plan", "Not connected",
   "Not installed", "Waiting for you in the browser…"), small "Brain"/"Cody" tags when it is used, and
   **Connect…** (signed out) or **Disconnect** (signed in) + **Details…**. Not installed: Get it… + Details….
   Status comes from a part with its own reader (skeleton rows meanwhile); nothing here calls a CLI on the main thread.
4. **Thinking brain** - "Mint thinks with": Gemini (default) / Claude plan / ChatGPT plan / Google AI Pro plan (each
   plan's menu item says "not connected" when it isn't). "Use it for" when a plan is chosen. Picking a plan that is
   not connected shows one row "Connect Claude plan first" with Connect…. The model is chosen in the plan's sheet.
5. **Cody, the coding agent** - engine pop-up (Claude Code / Codex, each marked ready / not ready), on/off switch,
   model pop-up. A problem says why, with **Connect Claude plan…** (opens that sheet) instead of a second sign-in row.
6. **Agents** - the other agents, compact (Edit…, Remove for your own), Add an agent….
7. **Notch pop-ups from coding apps** (the user's own Claude Code / Codex in Terminal): Claude Code: Connect /
   Disconnect (hooks); Codex: "Followed automatically" (nothing to connect). "Notch pop-ups" pop-up; the rest in
   "Pop-up options…" (More sheet). Usage limits: a link to Usage.

### Sheets (settings_sheets.py, NEW)
A sheet is an NSPanel attached to the Settings window (beginSheet), built by a SheetBuilder - a SettingsWindow
subclass with its own handlers, so every row helper works inside it and a rebuild of the page behind does not
break it. Title, cards, Done at the bottom right; scrolls when taller than 520 pt; rebuilt in place (refresh) when a
background result arrives. In tests: built offscreen (present=False).
- **Keys sheet**: Gemini (key 1..5 with Change/Remove, Add another key, Using several keys), Other providers
  (TypeSafe, OpenAI, Anthropic, OpenRouter, Groq, xAI: Add key… / Change… / Remove / Test), Ollama address + Test,
  your OpenAI-compatible endpoints (Add endpoint…, Test, Remove). Add/change still asks with the secure field alert.
- **Plan sheet** (one per plan): tile + name + account; Connect… and Disconnect (both always there, the one that
  doesn't apply disabled); while signing in: "Waiting for you in the browser…" + Cancel; Google: a paste box
  "Paste the code Google shows" prefilled from the clipboard when it holds a code or an
  antigravity.google/oauth-callback URL, never submitted by itself (Submit button); Model pop-up
  (claude_brain_model / chatgpt_model / google_model); Ready now? + Test; usage limits (ChatGPT, Google) with
  Refresh; "Used for": thinking brain / Cody engine.
- **More… sheets**: rarely used rows of a page (when All settings is off they live in a sheet; with All settings on
  they show inline as before).

## Other pages (same rules: group, fewer rows, plain words, More… for the rare ones, no duplicates)
- General: drop the "Settings window ▸ Show advanced settings" card (the Essentials | All settings switch does it).
  Behaviour's technical rows -> "More behaviour options…". Restart / Quit / tour in one closing card.
- Accounts: no API keys section (one link row); Telegram and Email: one row each (Set up… / status + Settings…),
  their full cards in sheets.
- Appearance & Sound: View + Sounds; Animation, Notch parts, Which sounds -> More… sheets.
- Microphone & voice: test, your voice, wake word, devices, calls; custom wake phrase / echo / strictness -> More….
- Dictation, Speaking, File actions, Permissions & Privacy, Connectors: group related rows, rare ones in More….
- Meetings: its own page; settings_meetings.py content untouched (owned by the meetings session).

## Speed
- Facts are cached per page (module level, survives closing the window): a page with cached facts builds at once
  from them and reads fresh ones in the background; the page is rebuilt only when they changed.
- No cache yet: the main thread waits at most LOAD_WAIT = 0.05 s, then shows a SKELETON (shimmering rounded bars)
  in the page's last known shape (or a default per page) and swaps in the real rows when the facts arrive.
- Slow parts are their own parts (permissions on General and Permissions & Privacy, subscriptions status, coding
  apps), each with its own skeleton, so the rest of the page is never held up.
- Plan status in sheets and rows is read only on reader threads (cached by the plan modules); buttons hand off.

## Tests (publish/overlay/tests/test_settings_redesign.py, written first)
- every page builds (light and dark appearance) without exceptions, with realistic facts.
- the Subscriptions section has exactly one row per plan; no other sign-in rows on the page (no "Sign in…" outside).
- each subscription row: Connect… when signed out, Disconnect when signed in; the plan sheet has both.
- Google sheet: paste box prefilled from a clipboard code / callback URL, not submitted by itself; Submit calls
  submit_code off the main thread.
- status calls (claude_plan/codex_plan/agy_plan status, registry.engine_problem, permissions.snapshot,
  agent_watch.installed) are never made on the main thread while every page and every sheet is built.
- skeleton shows while a read is slow and is replaced by the real rows; cached facts build without waiting.
- page_for / ALIASES / ANCHOR_PAGES / setup_guide features all resolve to a page (and anchors exist there).

# Round 2 (6 Dec, after trying 0.9.4): concise, colourful, clear for a new user

Before shots: /tmp/mint-x/shots/r2-before/ (all 15 pages, light + dark, window + full page). Shot tools:
/tmp/mint-x/shots/tools/settings_shots.py (real data, temp prefs) and jarvis/guide/make_settings_shots.py (demo data).

## Principles (every page)
- **Hero tile on key pages** (AI models, Dictation, Meetings, Connectors): a coloured card with the one thing to know
  and the one or two things to do (e.g. "Mint thinks with Claude plan · Haiku 5.5", "Open Mint notes").
- **Tiles and chips** for quick actions and status: coloured chips Ready / Needs setup / Not tested / Connected;
  tiles in a grid for connectors and call apps. Details live in sheets.
- **Tinted section icons** on every section (page colour when a section has none).
- **Essentials is truly minimal**: what a new user needs; everything else behind one "More…" row per card (All
  settings shows it inline).
- **Text never wraps into a narrow column**: a row whose controls leave its words less than MIN_TEXT_W (220 pt)
  puts the controls on their own line under the words (_Page.row "stacked" rows; callers unchanged).
- No duplicate connect controls anywhere.

## Pages
- **AI models & agents**: hero (thinking brain + model, Cody's engine, key status); API keys; Backups;
  **Subscriptions** (purple: Mint's own sign-ins - Claude plan, ChatGPT plan, Google AI Pro - for Mint's thinking and
  Cody); Thinking brain; Cody; Agents; **Your coding apps** (orange: the user's own Claude Code and Codex on this Mac)
  - ONE card per app with its single Connect/Disconnect (Claude Code: notch pop-ups hook; Codex: "let it ask Mint")
  and its options inside (Claude Code: let it ask Mint, status line); then one small **Coding app options** card
  (which pop-ups, Telegram, check their work, send back to fix tests). No "Let them ask Mint" row elsewhere.
- **Dictation**: hero = **Recent dictations** tile (last 3 with one-click Copy, See all → history sheet with Copy,
  Again, Delete); the dictate key; the **selected speech model** as one card (Show other models → sheet); Words to
  spell exactly; More… (history keep/recordings/speaker labels → storage sheet).
- **Connectors**: hero with counts + **Add a connector…** (searchable picker sheet with everything not connected);
  connected/working ones as compact coloured tiles with status chips (Ready / Needs setup / Not tested), details in
  a sheet; "Suggested for you" removed; "Make your own" as tiles (one-line summary + "3 actions · tested" chip,
  details in a sheet). Bug: a browser row (Brave) said "Google Chrome is installed" - the check uses the row's own
  app.
- **Meetings**: hero with **Open Mint notes** and the last few meetings; Which calls to record as a grid of app
  chips (each chip: app name + Always / Ask / Never, click to change); the rest in More….
- **All other pages**: the same rules (concise Essentials, coloured icons, tiles for quick actions, sheets for
  details).

## Tests (publish/overlay/tests/test_settings_round2.py, first)
Every page builds light + dark; no row's text column narrower than MIN_TEXT_W; no duplicate Connect for Claude
Code / Codex / the plans; "Suggested for you" gone; the Brave row never mentions Chrome; the dictation tile's Copy
puts the text on the clipboard (a fake pasteboard); Essentials shows fewer rows than All settings on every page.
