# Google AI Pro brain + "connect a subscription" onboarding step (6 Dec 2026)

User asks:
1. Use their Google AI Pro (Gemini) plan as a thinking brain, like the Claude and ChatGPT plans. Use the Antigravity CLI (`agy`, `~/.gemini/bin/agy`) and the fast "hydrogen" model. It takes audio and video, not just text.
2. Onboarding: after the Gemini API key step (and Jev), add an optional step, "Connect a subscription for reasoning and doing things", with three cards: Gemini (Google AI Pro), Claude, ChatGPT.

Decisions (made here; don't ask the user):
- **One brain at a time:** pref `brain` gains the value `"google"`, so it becomes gemini|claude|chatgpt|google. As today, the only fallback is the Gemini API key; no plan-to-plan fallback.
- **UI name:** "Google AI Pro plan" (the plan), with the subtitle "via Antigravity". The pref value is "google" so it can't be confused with "gemini" (the API key).
- **Model:** default `gemini-4-hydrogen-low`. Settings model popup: hydrogen low/medium/high (read the list from `agy models`, keep the known ids as fallback). Pref `google_model`.

## Module `mint/agents/agy_plan.py` (mirror `agents/codex_plan.py`: same public surface and same test style)
- **binary():** `~/.gemini/bin/agy`, then PATH search (/opt/homebrew/bin, ~/.local/bin). Missing means "Install Antigravity" (a link, no auto-install).
- **Credentials:** Mint never reads, copies or borrows the user's own agy/Gemini login (~/.gemini, keychain items).
  - Mint runs agy with its own HOME at `~/Library/Application Support/Mint/agy` (also set XDG_* and any GEMINI_* config dir vars inside it). Strip GEMINI_*/GOOGLE_* API key env vars.
  - Find out where agy keeps the login under that HOME (file vs keychain). If it is the keychain, make sure Mint's item is separate from the user's own (different service/account). If it can't be, document that honestly in the module docstring and the report; don't read the user's item either way.
- **sign_in():** start the login under Mint's HOME (`agy acp --login`, or whatever non-TUI login the CLI offers; check `agy help acp`). Open the browser through the CLI's own flow. Add `login_pending`, `cancel_login` and `wait_login`, as codex_plan does.
- **status(fresh):** signed in or out, plus the plan name if the CLI exposes it, with TTL caching as in codex_plan.
- **think(prompt, system, ...):** fully locked down with no tools.
  - Run `agy -p --output-format stream-json --model <m> --agent think --disable-slash-commands` with a custom agent in Mint's HOME (`.agents/agents/think.md` with `tools: []`) and `--mode plan`.
  - Put the prompt on stdin (`--input-format` if needed) to avoid argv size limits.
  - cwd is an empty scratch dir. Never pass `--dangerously-skip-permissions`.
  - Event-stream kill switch: any tool-call event that isn't on the allow-list kills the process, as in codex_plan.parse_events. Prove it with a real "read ~/.ssh/id_rsa" prompt, which must answer without touching a tool.
- **see(images/audio/video, prompt):** attach media. Find how agy takes files in print mode (the stream-json input with inline data? `@path`? `--add-dir` plus view_file?).
  - If attaching needs a file-read tool, allow only that one tool, scoped to a temp dir holding copies of the media.
  - If it isn't possible safely, ship text-only and say so.
- **limits():** `agy usage --json`, giving the weekly and 5-hour buckets shown in Settings like the ChatGPT ones. Use claude_plan's limit bench pattern (`limited()`, `note_rate_limit`) if it applies: on a quota error, bench for the reset time and fall back to the Gemini API with the existing notice.
- **_classify(errors):** not_installed, signed_out, plan (no Pro), limit, network, other. Use plain words for non-devs.

## Wiring
- `llm.py`: when `brain == "google"`, route thinking/research/see/translate the way `chatgpt_thinks` does (`google_thinks`). Follow the existing claude/chatgpt branches exactly, including the gemini hedge and the limit bench.
- `prefs.py`: `brain` accepts "google"; `google_model`.
- `settings_models.py`: add "Google AI Pro plan" to the Thinking section: a row with status, Sign in/Sign out, model popup and limits, like the ChatGPT row.

## Onboarding step (`onboarding.py`)
- **Placement:** after the Gemini API key step (and Jev), a new optional page, "Connect a subscription", with the subtitle "Optional - lets Mint reason and do bigger things with a plan you already pay for."
- **Cards:** three glass cards (Gemini / Claude / ChatGPT), each with logo/SF symbol, one line of what it's for, and status ("Signed in", "Sign in", "Not installed - Get it"). Clicking a card signs in through that plan's existing sign_in() and, on success, sets `brain` to it. Only one can be the brain: the selected card is highlighted and a second pick switches the brain. "Skip" keeps Gemini.
- Match the existing onboarding visual language (`_glass`, `_enter`, `_pop`, fonts). Light and dark. The page must work for people who have none of the CLIs.
- `resume_if_unfinished` and page indexes must stay correct for users mid-onboarding on upgrade.

## Tests (write first)
- agy_plan: binary discovery, env scrub, HOME isolation, args (no dangerous flags, agent think, plan mode, stdin prompt), event kill switch, _classify, usage parsing, status cache. Use fake `agy` scripts like the codex_plan tests; never run the real agy in tests.
- llm routing for brain=google; prefs default/merge; settings row builds; onboarding page builds (light and dark, offscreen); page index migration.
- Offscreen PNG shots of the onboarding page and the Settings row in /tmp/mint-x/shots/.

## Live proof (on the user's plan; no audible output)
- Sign in under Mint's HOME (the user may need to click through the browser once). Run think `{"ok":true,"sum":5}` and record its latency.
- The security prompt must answer with no tool use.
- Run see on one image, and on audio if supported. Read the limits.
