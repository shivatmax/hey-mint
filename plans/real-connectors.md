# Real connectors for Mint: plan

Status: phases 0-6 built 2026-12-04 overnight (not released). See memory.md for what was verified; a real browser sign-in by the user is still the open check.

## 1. The problem

Today Mint has two lists that both call themselves "connectors":

- `mint/tools/connectors.py` (`LIBRARY`, 33 entries) and `mint/tools/app_library.py` (`CATALOG`, 62 apps).
- `mint/tools/connector_maker.py` makes custom ones in `~/Library/Application Support/Mint/connectors/*.json`.

None of them talks to an app's API. Each one is a way to *drive* an app on the Mac:

- AppleScript;
- a URL scheme;
- macOS Internet Accounts (Gmail through Mail.app);
- the app's window;
- the browser.

The user's Linear "connector" has one action, "Open Linear" (`https://linear.app/`). It can't read or write a single
issue. That is a **map of the apps**, not a connector.

What we want instead has two parts:

1. **App map.** Mint knows every app on this Mac and how to drive it. It is built automatically at setup and rebuilt
   when the user asks ("map my apps again", "I installed Figma, connect it") or when apps change.
2. **Connectors.** Real data connections, the way MCP works: "what's assigned to me in Linear?" is answered from
   Linear's API without opening anything. Sign-in is OAuth in the browser where the vendor supports it. Mint asks
   only for what is truly needed, such as a client ID and secret or an API key, with plain step-by-step
   instructions. An AI builder can add a new connector from the app's name alone.

## 2. What was checked (facts the plan rests on)

### Live probe from this Mac, 2026-12-04

Each vendor MCP endpoint was sent a POST and the OAuth metadata was read.

- **Keyless sign-in works today** (the server offers Dynamic Client Registration, so Mint needs no keys of its own):

  | App | Endpoint | Also supports CIMD |
  |---|---|---|
  | Linear | `https://mcp.linear.app/mcp` | yes |
  | Notion | `https://mcp.notion.com/mcp` | yes |
  | Sentry | `https://mcp.sentry.dev/mcp` | yes |
  | Todoist | `https://ai.todoist.net/mcp` | yes |
  | Canva | `https://mcp.canva.com/mcp` | yes |
  | Atlassian (Jira, Confluence) | `https://mcp.atlassian.com/v1/mcp` | no |
  | Figma | `https://mcp.figma.com/mcp` | no |

  Figma may only allow approved clients through its DCR. That is untested until a real sign-in.
- **Need a pre-registered client** (no DCR): Slack `https://mcp.slack.com/mcp`, Asana `https://mcp.asana.com/v2/mcp`,
  HubSpot `https://mcp.hubspot.com`.
- **Metadata at a non-standard path**, so the probe couldn't confirm: Airtable `https://mcp.airtable.com/mcp`, GitHub
  `https://api.githubcopilot.com/mcp/`. Both also accept a personal access token.

### MCP auth spec

The current draft follows protocol 2026-07-28 ([modelcontextprotocol.io authorization](https://modelcontextprotocol.io/specification/draft/basic/authorization)).

- OAuth 2.1 with PKCE, the RFC 8707 `resource` parameter, and Protected Resource Metadata discovery.
- Client registration, in order of preference:
  1. pre-registered;
  2. **CIMD**, a JSON file Mint hosts at an HTTPS URL that *is* the client_id;
  3. DCR, deprecated but supported for at least 12 more months.
- A desktop client uses a loopback redirect on `127.0.0.1` with a random port.

### Python SDK

`mcp` 2.3.0 is MIT licensed. It has `OAuthClientProvider`, which does discovery, CIMD-then-DCR, PKCE and refresh, with
a pluggable `TokenStorage`. It needs Python 3.11 or later; Mint's runtime venv is 3.12.14. It also has
`streamable_http_client`.

### Google

Google Workspace has official remote MCP servers: Gmail, Drive, Docs, Sheets, Slides, Calendar, Chat, Tasks and
People ([developers.google.com configure-mcp-servers](https://developers.google.com/workspace/guides/configure-mcp-servers)).
They are **not keyless**:

- They need an OAuth client in a Google Cloud project, marked for AI agents, with the MCP services enabled.
- Google documents a "personal mode" that sets this up for one user's own account with no app verification.
- Shipping one Mint-owned Google client would mean verification. Gmail and full Drive scopes are *restricted*, which
  means a yearly CASA security assessment; unverified apps are capped at 100 users.
- The exact endpoint hostnames are UNVERIFIED. Read them from the setup page when building.

### Slack

Slack's MCP server needs a registered Slack app, published in the directory or internal, plus workspace admin
approval. There is no DCR.

### Licenses for borrowing

| Project | License | How to use it |
|---|---|---|
| `mcp` SDK | MIT | use directly |
| `keyring` | MIT | use directly |
| taylorwilsdon/google_workspace_mcp | MIT | Python; reference for Google tools and scopes |
| mcp-remote | MIT | reference for loopback-flow edge cases |
| Klavis | Apache-2.0 | server code reusable |
| Metorial catalog | Apache-2.0 | catalog reusable |
| Activepieces | MIT outside `ee/` | auth URLs and scopes per app |
| Nango | Elastic 2.0 | reference only, don't copy wholesale |
| n8n | Sustainable Use | avoid |
| Pipedream | source-available | avoid |

The safe route is to re-derive auth URLs and scopes from vendor docs.

### Registry

The MCP Registry (`https://registry.modelcontextprotocol.io/v0/servers?search=linear`) lists remote servers with
their URLs, but carries no auth info, so Mint probes the 401 and the metadata itself. That is exactly what the probe
above did.

Full research notes with sources come from this session's research agent; anything marked UNVERIFIED there stays
unverified until built.

## 3. Design

### 3.1 Words in the product

- **Apps** (the map): "Mint can use 41 apps on this Mac." Shown with *how* (scripting, links, window, browser),
  never as "Connected".
- **Connectors**: "Connected to Linear, Notion, Google Sheets." Only things with a real API session and a passing
  live check. This follows the standing rule in memory note fewer-but-perfect-connections.

### 3.2 Connector kinds (best first)

| Kind | When | What the user does |
|---|---|---|
| `mcp_oauth` | vendor MCP server with DCR or CIMD (Linear, Notion, Atlassian, Sentry, Todoist, Canva, Figma?) | "Connect Linear", then the browser opens and they click Allow. Nothing to paste. |
| `mcp_oauth_client` | vendor MCP needs a registered client (Google, Slack, Asana, HubSpot) | Guided one-time setup: Mint opens the right console page, says what to click, and the user pastes the client ID and secret. Google uses "personal mode". Then Allow in the browser. |
| `mcp_token` | server accepts a personal token (GitHub PAT, Airtable PAT, Linear API key as fallback) | Mint opens the token page, says which boxes to tick, and the user pastes the token. |
| `http_spec` | no MCP server, but a documented REST API | AI-built declarative spec (section 3.5) with OAuth or a key. |
| `mcp_local` | an MCP server that runs locally (stdio via `uvx` or `npx`) | Advanced only; hidden from non-dev setup. Needs Node or uv. |

### 3.3 Runtime: the connector hub (new `mint/hub/`)

- **`hub/store.py`.** Tokens and client info live in the macOS Keychain via `keyring`, one JSON blob per connector
  (service `Hey Mint connectors`). Connector settings, with no secrets, go in
  `~/Library/Application Support/Mint/connectors2/<id>.json`.
- **`hub/oauth.py`.**
  - A loopback callback server on `127.0.0.1:<random>`, plus `redirect_handler` (opens the default browser) and
    `callback_handler`, wired into the SDK's `OAuthClientProvider`.
  - A CIMD document for Mint is hosted at a stable HTTPS URL (for example on the guide site,
    `…/oauth/client.json`), so servers that support CIMD skip DCR.
  - Refresh happens shortly before expiry, one at a time per connector. On `invalid_grant` the state becomes
    "needs reconnect" and Mint says so once, in plain words.
- **`hub/session.py`.**
  - One `streamable_http_client` + `ClientSession` per connected server, in a single asyncio thread.
  - Sessions are opened lazily on first use and closed after N minutes idle, which fits the battery work: 0 sockets
    while resting.
  - `tools/list` is cached per server, with a version hash.
- **`hub/catalog.py`.**
  - A curated list: id, name, brand slug, MCP URL, kind, setup steps, a read-only test call (for example Linear
    `list_my_issues limit=1`), and which tools change things.
  - Starts with the probe list above.
  - Every entry must pass a live end-to-end check before it is listed.
- **`hub/gate.py`.** The safety layer:
  - Uses MCP tool annotations (`readOnlyHint` / `destructiveHint`) plus a per-catalog override, merged with the
    existing rule: changing actions need the user's request to ask for them, and send, delete and pay need those
    words or a yes.
  - Every result is wrapped as untrusted data (`mint/core/untrusted.py`), because issue text, emails and docs can carry
    prompt injection.

### 3.4 How the model uses connector tools (token budget)

Gemini Live already hits the 65k TPM per-model limit (memory.md 2026-10-09). Linear's server alone exposes about 20
tools with large schemas, so they must **not** be declared up front.

- They plug into the existing bridge in `mint/tools/diet.py`. `find_tools("linear issues")` returns matching connector
  tools (`linear.list_issues`, …) with their schemas; `use_tool(name, args)` routes to the hub. Both go through the
  same guard, trace and undo path as built-in tools.
- The prompt gets one line, "Connected: Linear, Notion, Google Sheets. Use find_tools to reach them.", plus a
  one-line hint per connector.
- Big results are trimmed head and tail with the full text in a file, as `tool_diet` already does.
- Background jobs (the parallel-task agents) can call the hub directly with full tool lists. They aren't on the Live
  budget.

### 3.5 AI connector builder ("connect X", for apps not in the catalog)

`mint/hub/builder.py` replaces the web-connector part of `connector_maker.py`. The steps:

1. **Catalog.** If X is in the catalog, connect it.
2. **MCP Registry.** Search `registry.modelcontextprotocol.io` for X, prefer the vendor's own namespace (for example
   `app.linear/*`), then probe the remote URL: a 401 plus metadata tells which kind it is.
3. **Web research.** Use Gemini with Google Search grounding, plus a fetch of the vendor's docs. Find out: is there
   an official MCP server, else a REST API; how auth works (OAuth app? personal token?); where the token page is.
4. **Write a spec, not code.** For `http_spec`:
   - base URL, auth scheme, and 3-10 actions (method, path, JSON schema, read/write, risk);
   - the same rules as today's connector_maker: placeholders are never spliced into anything executable, host
     pinned to the vendor's domain, no redirects off-domain.
5. **Plain setup steps** for whatever the user must do or paste, with deep links.
6. **Live check.** Run one read-only call with the user's credentials. Only a pass saves it as a connector; a fail
   says exactly what went wrong and saves nothing.
7. **Remember it.** The new spec goes to `connectors2/` and can be offered to the curated catalog later (a "promote"
   step done by us, not automatic).

### 3.6 App map: automatic, rebuildable

- **First run** (onboarding): "Getting to know your Mac…" scans installed apps (`connectors.installed_apps`),
  scripting dictionaries, URL schemes, accessibility support and web-app equivalents, and writes `app-map.json`.
  This reuses the existing scan in `connectors.py` and `app_library.py`; it moves, it isn't rewritten.
- **Rebuild** in three ways:
  - by voice or text: "map my apps again" / "I installed X";
  - automatically when `/Applications` changes (an FSEvents watch, debounced, cheap);
  - when the model can't find an app it was asked about (refetch once, then answer).
- **Suggestions.** The map feeds connector suggestions: if Slack is installed, offer "Connect Slack for real
  (read messages without opening it)". Suggestions are never made from browser history.

### 3.7 Cleanup (remove what isn't true)

- Delete `~/Library/Application Support/Mint/connectors/linear.json` (open-a-link only) and every custom "web"
  connector whose only action opens a page. List them for the user first.
- In `connectors.LIBRARY`, entries that only open a URL or app move to the app map and stop claiming "Connected":
  `notion`, `todoist`, `things`, `obsidian`, `vscode`, `whatsapp`, `facetime`, `podcasts`, `maps`, `slack`
  (open-channel only).
- These become real connectors once their `mcp_*` connector is live: `notion`, `todoist`, `slack`, and `google` for
  Sheets, Drive and Docs.
- Keep as real local connectors, because they do read and write data through a macOS API: Mail, Calendar,
  Reminders, Notes, Contacts, Photos, Messages (read), Music, Spotify, Shortcuts, Finder, iWork.
- `app_library` rows with `how="browser"`: shown under Apps as "works in your browser", never as Connected.

## 4. Phases (each ends with a live check on the user's Mac)

Shipped only when the user asks (memory note release-only-when-asked).

### Phase 0: honest split

- Rename in the UI: Apps vs Connectors.
- Remove the open-a-link connectors.
- Migrate the `LIBRARY` entries listed in 3.7.
- **Done when:** Settings and the library window show no "Connected" row without a real API or macOS-API check
  behind it, and the tests are updated.

### Phase 1: hub core + Linear end to end

- `hub/store`, `oauth`, `session`, `gate`, and the `tool_diet` bridge; `mcp` + `keyring` added to `requirements.txt`
  and `build_app.sh`.
- **Done when:**
  - "Connect Linear" opens the browser, the user clicks Allow, and Mint says "Connected to Linear".
  - "What's assigned to me in Linear?" answers from the API with Linear closed.
  - "Make an issue: fix the notch glow" asks first, then creates it.
  - Token refresh is checked by forcing expiry.
  - Disconnect revokes the token and deletes it from the Keychain.
  - Zero sockets while idle.

### Phase 2: more keyless servers

- Notion, Atlassian, Todoist, Sentry, Canva, then Figma if its DCR accepts Mint.
- **Done when:** each has a passing read-only test call and one write the user approves.
- Host the CIMD JSON on the guide site.

### Phase 3: guided-client connectors

- **Google** (Sheets, Drive, Docs, Calendar, Gmail through Google's MCP): a "personal mode" walkthrough with
  screenshots in the guide.
- **Slack.** Decide first whether we register one Slack app (directory review) or the user makes an internal app
  from a manifest Mint gives them.
- **GitHub and Airtable** through a token.
- **Done when:** a non-developer can finish Google setup from Mint's own instructions in under 5 minutes. Measure it.

### Phase 4: AI builder

- Registry search, the probe, web research, `http_spec`, and the live check.
- **Done when:** "connect Cal.com" and "connect Trello" each produce a working connector with zero hand edits, or a
  clear "can't, here's why".

### Phase 5: app map automation

- Onboarding scan, the FSEvents rebuild, the "map my apps again" tool, and suggestions from the map.

### Phase 6: guide + clips

- Each new connector goes into the guide site with a real clip (memory note guide-with-every-feature).

## 5. Decisions (user, 2026-12-04)

1. **Google.** The user's own Google Cloud client through "personal mode", guided by Mint. No Mint-owned verified
   client.
2. **Slack.** Mint gives the user a ready app manifest; they create an internal app in their workspace. No public
   Slack app.
3. **Fake connectors.** Delete them. Show the list to the user first, then remove the open-a-link files. Link-only
   apps move to the app map.
4. **Local MCP servers.** None. Remote vendor servers and AI-built `http_spec` connectors only.
5. **CIMD JSON host.** Not decided by the user. Default is the guide site's domain.

## 6. Risks

- **Prompt injection through connector data.** Results are untrusted data; writes are gated; no tool chaining from
  data into send, delete or pay without the user's words.
- **TPM.** Tool schemas are found on demand only. Measure tokens per step before and after Phase 1.
- **Vendor DCR restrictions** (Figma and others may allowlist clients). The catalog only lists servers that passed a
  real sign-in from Mint.
- **Token theft.** Tokens live only in the Keychain, never in logs, the trace or memory.md; the existing trace
  redaction is extended to `Authorization` headers.
- **Battery.** Sessions open lazily and close after idle; no polling. Push or webhooks are out of scope.
