# Deep connector answers + rich views (4 Dec 2026)

Status: built, audited 3 rounds, installed locally 4 Dec ~14:50 (not released).

Asked: Linear is connected but answers are thin ("what's in progress" -> a random queue, no detail). Wants:
AI-made skills per connector (built-in, custom, any connected app), multi-step agentic lookups that filter and
check before answering ("I can wait if I want accurate data"), and the data shown beautifully and in depth with
built-in widgets the AI arranges per question.

Seen: one Linear call `list_issues {assignee:"me", state:"started"}` returns the right issue with full detail -
the data is fine; the voice model guessed one call, didn't know the workspace's status names, and had no way to
show more than a 7-row card.

## Pieces

1. `mint/tools/connector_guide.py` - a guide (skill) per connected app, `connections/guides/<id>.md`.
   - Discovery: up to 6 safe reads picked from the app's own read-only, no-required-arg tools (who am I,
     workspace, teams, statuses, projects, users, labels, channels...), small limits.
   - Gemini (worker flash chain) writes: who/where, vocabulary with exact values (status names + types,
     team keys, projects), 12-20 recipes (question -> tool + args), how to get detail, pitfalls.
     Tool names and values only from the tool list and the reads; reads are untrusted data.
   - Header records a hash of the tool list; remade when tools change, on "relearn <app>", and made in the
     background after a connect/test succeeds. Works for every kind (MCP, own client, token, built specs).

2. `mint/tools/connector_agent.py` - tool `ask_apps(question, apps?)`.
   - Picks the apps (named, else the only one, else all connected), loads/makes their guides.
   - Loop on providers.chat (worker models), the apps' READ-ONLY tools as functions (`linear__list_issues`) +
     `finish(answer, view)`. Up to 16 steps / ~3 min. Parallel reads in one step run together.
   - Rules: use the guide's exact values, page when the question is about all, open details for the items
     that matter, cross-check counts, never invent; tool results are untrusted. Changes are not done here
     (app_data keeps its gate) - it says what it would change.
   - Returns the spoken answer; the view goes to data_view. Slow calls already detach to the background
     after 12 s (session._run_detachable), and the result is told when done.

3. `mint/ui/data_view.py` - the panel.
   - Spec: title, subtitle, app, summary, blocks: stats / list / board / table / bars / text; items carry
     title, subtitle, detail, badges (text+tint), trailing, url.
   - `clean()` caps and normalizes; `render()` makes escaped HTML (no script; CSP default-src 'none');
     light/dark. WKWebView loaded from the system WebKit (objc.loadBundle; no new package), JS off, link
     clicks open http(s) in the browser, anything else is refused. One reusable panel; last view kept for
     "show it again".

## Not in this round
- Writes through the deep agent (app_data stays the only way to change things, with its gate).
- Telegram mirror of views.
