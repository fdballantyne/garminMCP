# Build Log: Garmin MCP

This is the actual reasoning trail for building the project — what I picked, what I rejected, what bit me, what I learned. Written for someone who wants to build their own MCP and is wondering what the real considerations are, not the marketing version.

## The premise

I wear a Garmin every day. The watch generates great data. The Garmin Connect app is fine for showing me that data but bad at *reasoning* about it. I wanted to ask Claude things like "am I overtrained?" and have it actually look at my numbers.

MCP (Model Context Protocol) is exactly the bridge: Claude Desktop launches a local server, the server exposes tools that fetch Garmin data, Claude calls them in conversation. No browser extensions, no copy-paste, no scraping the app's UI.

## What MCP actually is, in 4 sentences

It's a JSON-RPC protocol for letting an AI client call functions on a separate program. The transport is either stdio (subprocess on stdin/stdout) or HTTP/SSE. The server registers "tools" (callable functions), "resources" (read-only data), and "prompts" (templates). Claude Desktop talks to your server, your server talks to whatever API or system you want — the protocol is the standardisation in between.

For a single-user, local, "talk to my own data" use case, stdio is the right choice — no network, no auth between Claude and the server, just a subprocess pipe.

## Decision 1: Python SDK or FastMCP-the-package?

There are two FastMCPs that confusingly share a name:

1. **`mcp.server.fastmcp`** — bundled with the official `mcp` Python SDK by Anthropic. This is FastMCP 1.0, frozen in the SDK.
2. **`fastmcp`** — separate PyPI package by Prefect (Jeremiah Lowin), now at 3.x. Adds composition, transforms, OAuth proxy, etc.

I picked the bundled one. Two reasons:

- Fewer dependencies for someone reading my repo. `pip install mcp[cli]` and you're done.
- The bundled API is identical for what we need (decorators, type-hint schemas, stdio transport). The advanced stuff in `fastmcp` 3.x is mostly for hosted servers with auth — not relevant to a local single-user tool.

If I were building a multi-tenant hosted MCP, I'd reach for the standalone `fastmcp` package. For local, the bundled one is right.

## Decision 2: which Garmin library?

Three serious options:

1. **`garth`** — most popular Python client, ~350k downloads/month at peak. **Deprecated as of early 2026.** Garmin changed their auth flow, maintainer stepped away.
2. **`garth-mcp-server`** — Matin's MCP wrapper around garth. Released Feb 2026. Inherits garth's broken auth.
3. **`python-garminconnect`** (cyberjunky) — actively maintained, replaced its garth dependency with a native auth engine in v0.3.0, uses `curl_cffi` for TLS impersonation to bypass Cloudflare.
4. **`garmy`** (bes-dev) — newer, AI-focused, ships its own MCP server, has a SQLite local store concept.

I went with `python-garminconnect`.

Why not `garth-mcp-server`? It already exists; if I just wrap garth I'm shipping nothing new. Worse, it's broken — my GitHub repo would 404 the moment someone tried to use it.

Why not `garmy-mcp`? It's the closest competitor to what I'm building. The differentiator is that `garmy` ships a heavier abstraction (local DB sync, dashboards) — I want a *thin* server where Claude does the analysis. Different design, different audience.

The lesson: **always check maintenance status of niche reverse-engineered libraries before building on them.** I almost wrote a whole project on garth before noticing the deprecation banner. Five minutes of due diligence vs. a wasted weekend.

## Decision 3: where do credentials live?

Garmin auth flow: email + password (+ MFA) → mobile SSO endpoint → OAuth bearer token. Token cached locally, auto-refreshes.

Three places I could put the credentials:

- **Claude Desktop config (env vars).** Easy but bad — your password ends up in JSON on disk, and ends up in Claude's context as soon as the server boots.
- **Inline in the MCP server.** Worse. Server reads env vars at every call; password is in the process forever.
- **One-off login script writes a token file. Server reads token file only.** Cleanest.

I went with option 3. The `garmin-mcp-login` script runs interactively in Terminal once, gets the token, writes it to `~/.garminconnect/garmin_tokens.json`. The MCP server reads that file and never sees the password.

This pattern generalises: **for any MCP that needs credentials to a third-party service, separate the "get credentials" flow from the "use credentials" flow.** Login should be an explicit one-time act, not something that happens silently in the server's process.

## Decision 4: how much data to surface?

Naive approach: each tool returns the raw API response.

Problem: Garmin's API is *enormous*. A single activity object has 200+ fields. A daily summary has 80+. Most of them are uninteresting (`activityIdStrType`, `parentTypeId`, `splitSummaries[].activityId`...).

If I dump the raw blob into Claude's context:

- 3-5k tokens per call wasted on noise
- Model attention diluted across irrelevant fields
- Slower responses, more cost per turn

So I built `formatters.py`. Each function picks the 5-10 fields that actually matter for a coaching conversation and formats them as readable Markdown. A formatted activity is ~150 tokens vs ~3000 raw.

This is the single biggest quality lever in any MCP server I've seen. Tools aren't measured by what data they expose — they're measured by what data they *don't* expose. Strip aggressively.

## Decision 5: error handling

When an MCP tool raises an exception, the protocol returns an opaque error to Claude. Claude can't see the message, can't reason about it, can't suggest a fix.

When a tool returns a string instead, Claude sees the actual content and can respond intelligently — "your token has expired, you need to run `garmin-mcp-login` again" is much more useful than "tool returned an error."

So `_safe_call` wraps every API call and returns errors as strings. The trade-off: programming bugs in *my* code still raise (good — that's a real bug), but expected failure modes (network blip, rate limit, expired token) become messages Claude can act on.

## Gotchas I hit

### Logging to stdout kills the connection

stdio MCP servers use stdout for the JSON-RPC protocol. One stray `print()` corrupts a frame and the connection dies — silently, with a confusing "server not responding" in Claude Desktop.

Fix: always log to stderr. Set `stream=sys.stderr` on your logging handler. If you're tempted to `print()` for debugging, don't — use `log.info()`.

### Eager client init kills error reporting

First version of the server constructed the Garmin client at import time. If the token file was missing, the server crashed before it could even register tools. Claude Desktop just showed "server failed to start" with no useful detail.

Fix: lazy-init. Construct the client on first tool call. Now a missing token file shows up as a clear error message in Claude's chat.

### Type hints become the JSON schema

I initially wrote tools with vague signatures and verbose docstrings explaining the parameters. Wasted effort: FastMCP generates the input schema from the type hints automatically, and the docstring becomes the tool description Claude sees. Tighter type hints = better tool calling. `target_date: str | None = None` is enough — no need to describe it twice.

### `print()` in `auth.py` is fine because it's not the server

The login script is a separate entrypoint that runs interactively in Terminal. Print to stdout there — that's the user-facing channel. Just don't conflate it with the server's stdio.

## What I'd add if this were going further

- **Caching layer.** Garmin's API rate-limits aggressively. A 5-minute cache on daily-stats calls would let Claude ask the same question multiple ways without burning quota.
- **Activity details tool.** Right now I expose summaries; for runs you'd often want splits, GPS track, HR zones. Need a `get_activity_details(id)` companion.
- **Compare tool.** "How did this week compare to last week" requires the model to make 14 calls and reason. A `compare_periods(this_start, this_end, last_start, last_end)` tool that returns a delta would be more elegant.
- **Tests.** This has zero. For a portfolio piece I'd add at least a smoke test that the server starts and registers the right tools, using MCP's in-memory transport.

## v0.2 verification notes

- **2026-05-10 — `setup_interview.md` is well-formed markdown.** Visual
  pass after the v0.2 onboarding redesign: HTML prerequisite-comment
  block at the top is closed, all six numbered Step H2s present, the
  4-backtick fence around the embedded `profile.md` template opens and
  closes cleanly (4-backtick is needed only stylistically — the inner
  template doesn't contain a 3-backtick fence, but it does contain
  source markers that read more cleanly inside an explicit fence). No
  orphan headings, no broken lists. Source-marker convention
  (`[auto]` / `[user]` / `[default — refine]` / `[historical]`) appears
  consistently in step 6 and matches `profile.example.md`.

- **2026-05-11 — `create_initial_profile()` breaks the no-write rule on
  purpose, once.** The original v0.2 plan was strict: no MCP tool ever
  writes to `~/.garmin-mcp/profile.md`; all changes route through
  `propose_profile_update()` → `garmin-mcp-apply` so the user has a
  review step and a `.bak`. That's still the right shape *for updates* —
  silent overwrites of a profile the user spent weeks tuning would be a
  trust disaster. But for *initial* creation the same rule produced a
  three-step ceremony (Claude prints markdown → user copies → runs
  `garmin-mcp-apply`) where the safety story doesn't actually apply: the
  user has just reviewed every field with Claude during the interview
  itself, and there's no prior file to clobber. So the new tool writes
  directly, but only when the file is absent — the existence check is
  what preserves the safety property. Two different lifecycle stages,
  two different invariants: write-once for creation, propose-then-apply
  for modification.

- **2026-05-10 — working tree drift caught at Task 3.** The repo-root
  `setup_interview.md` was missing from the working tree at the start
  of Task 3 (still tracked, showed as `deleted` in `git status`) — most
  likely a stray drag-to-Desktop earlier in the session. `git checkout
  HEAD -- setup_interview.md` restored it; HEAD content was already the
  baseline-aware version from `d5dcf27`. Reinforces the post-Task-1
  rule: always verify in the main tree before declaring a task done.

## What I'd tell someone building their first MCP

1. Start with stdio. Don't over-engineer with HTTP transport for a personal tool.
2. Use FastMCP (the bundled one). Decorators, type hints, done.
3. Build a formatters layer from day one. Raw API responses are an anti-pattern.
4. Log to stderr. Lazy-init clients. Return errors as strings.
5. The hard part isn't the MCP plumbing. It's deciding what data to surface and at what granularity. That's the actual product design.

## Useful references

- [MCP spec](https://modelcontextprotocol.io)
- [Python SDK](https://github.com/modelcontextprotocol/python-sdk)
- [FastMCP docs (the bundled one)](https://github.com/modelcontextprotocol/python-sdk#quickstart)
- [`python-garminconnect`](https://github.com/cyberjunky/python-garminconnect) — the working Garmin lib
