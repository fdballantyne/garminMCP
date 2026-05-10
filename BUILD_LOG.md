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

## v0.2: the personalisation system

v0.1 shipped a working MCP server with seven Garmin tools. It was a *data
wrapper*: Claude could fetch your sleep, your activities, your HRV, but
every conversation started from zero. Every analysis was generic because
the model had no context for what *your* numbers meant. The same RHR
reading is a green light during base-build and a red flag during taper;
the same HRV drop is normal after a hard race week and concerning in a
recovery week. Without context, you get fortune-cookie advice.

v0.2 is the work to fix that. It's not new tools so much as an
*architecture* for personalisation: a baseline the watch fills in, a
profile the user fills in, a marker convention that says which is which,
and an update pattern that keeps the user as source of truth even as
Claude proposes changes. Below is the reasoning trail.

### Insight 1: the watch knows half the answer already

Original onboarding had the user copy `profile.example.md` and fill in
~30 fields by hand: resting HR, weekly mileage, typical sleep, longest
recent run, dominant activity types, and so on. Two problems with this
in practice:

- **Friction.** Most users won't actually do it. Of the ones who do,
  many will skip fields or eyeball numbers ("my RHR is around 55, I
  think").
- **Accuracy.** The user's estimate is the *worst* source of truth for
  data the watch already records. If you type "RHR ~55" but your actual
  30-day average is 52, the model now has slightly wrong context for
  every future conversation.

The insight: split the profile by *who knows the answer*. Things the
watch records (RHR, HRV, sleep, training volume, VO2 max, body battery
range, dominant activity types, recovery window divergence) become
`[auto]` — derived by `garmin-mcp-baseline`, refreshed by re-running it.
Things only the human knows (goals, current training phase, why they
train, red flags, training rules, lifestyle constraints, coaching
preferences) become `[user]` — captured in an interview, never derived.

`garmin-mcp-baseline` runs once at setup, takes ~50s (deliberately paced
to avoid Garmin's rate limits), and writes `~/.garmin-mcp/baseline.json`.
The setup interview then reads that file and asks only for the things
it can't see. Onboarding goes from "fill in 30 fields by hand" to
"answer eight conversational questions about yourself." Higher
completion rate, more accurate output, and the conversation feels less
like a form.

### Insight 2: edge cases live in the data, not the user

The baseline script computes the same metrics over 7-day, 30-day, and
90-day windows. Why three? Because the divergence between them is
diagnostic.

If your 7-day RHR is 58 and your 30-day average is 52, that's a story.
Maybe you're sick. Maybe you're in a heavy training block. Maybe you
travelled and slept badly. The baseline can't know which, but it can
*flag the divergence* and let the interview ask you. The flag is the
useful thing; the resolution is a coaching conversation.

Same pattern for `returning_from_break`: if your last activity was 60+
days ago, baselines describe your *current detrained state*, not your
athlete identity. Treating that as a normal baseline would be a
disaster — Claude would tell a returning runner with a 55 RHR (because
they've been on the couch for two months) that they look great. The
flag tells the interview to branch: capture pre-break fitness as
`[historical]`, current state as `[auto]`, treat them as different
things.

The general lesson: when you derive metrics, derive *flags about the
metrics* in the same pass. Mean RHR is a number. "Mean RHR diverges
between recent and trailing windows" is a coaching question. The
coaching question is what the model can act on.

### Insight 3: source markers are load-bearing semantics

Every field in `profile.md` carries one of four markers:

- `[auto]` — derived from `baseline.json` by `garmin-mcp-baseline`.
- `[user]` — stated by the user during the interview.
- `[default — refine]` — a starter value the user accepted but should
  revisit (e.g. "long run pace ~5:30/km" inferred from recent activity,
  flagged because the user didn't confirm it).
- `[historical]` — pre-break or pre-injury context preserved verbatim
  (e.g. "before injury: ran 60km/wk, 3:15 marathon").

These aren't decoration. They're the input to `propose_profile_update()`.
That tool refuses to write any change that mutates an `[auto]` line:

```python
if _auto_lines(current) != _auto_lines(proposed_content):
    return "Refused: ... auto-derived values are owned by garmin-mcp-baseline"
```

This enforces a single source of truth per field. If your RHR changes,
the right move is to re-run `garmin-mcp-baseline` so it picks up the new
30-day average from your activity history. The wrong move is to
hand-edit the profile, because then `[auto]` no longer means "what the
watch sees" — it means "what the watch saw whenever you last bothered
to update by hand."

The general lesson: when you encode invariants, encode them in the *file
format*, not in a separate schema or runtime check. The marker is
human-readable, machine-checkable, and travels with the data. Anyone
reading `profile.md` knows immediately why a line can't be edited and
what to do instead.

### Insight 4: propose-then-apply, not auto-write

Once `profile.md` exists, conversations will inevitably reveal updates.
"Actually I'm now training for the 1:22 half, not 1:25." "We pushed the
race back six weeks." "I tweaked my hamstring, dialling back to 4 days a
week." Three options for handling these:

1. **Hand-edit only.** High friction. Profile drifts stale. The whole
   point of having a coach is *not* having to manually update an
   athlete-profile spreadsheet every time something changes.
2. **Auto-write from Claude.** The model detects a durable change and
   silently rewrites the profile. Fast, but: no user review, no undo,
   no audit trail. Compounds across conversations — the profile slowly
   becomes a thing Claude wrote about you, not a thing you wrote about
   yourself.
3. **Propose-then-apply.** Claude proposes a full new profile via
   `propose_profile_update()`, returning the content for the user to
   review. The user pipes it through `garmin-mcp-apply`, which writes
   the new file and creates a `.bak` of the previous version. Three
   steps, all reversible.

Option 3 is the right default for anything where the user is the source
of truth. The pattern is the same as Cursor and Claude Code's edit
flow: model proposes, user reviews, change lands. The review step isn't
friction — it's the mechanism by which the user remains the author. If
Claude could silently mutate `profile.md`, you'd have delegated
self-knowledge construction to the model. That's the wrong shape.

The `.bak` is non-negotiable. Every destructive operation should be
trivially reversible. `cp profile.md profile.md.bak` before write costs
one line of code and turns "oops" into "git mv".

### Insight 5: write-once is a safety exception, not a hole in the rule

The original v0.2 plan was strict: *no* MCP tool ever writes
`~/.garmin-mcp/profile.md`. All changes route through `propose →
review → apply`.

That rule produced a clumsy first-run flow. After a 15-minute interview
where the user has reviewed every field in conversation, Claude says
"here's your profile, copy this markdown and run `garmin-mcp-apply`"
— a three-step ceremony where the safety story doesn't actually apply.
There's no prior profile to clobber. The user has just reviewed every
field. The review step that `propose_profile_update()` exists to
provide already happened, in the interview itself.

So `create_initial_profile()` writes the file directly — but only if it
doesn't already exist:

```python
if PROFILE_PATH.exists():
    return ("Profile already exists ... Use propose_profile_update + "
            "garmin-mcp-apply to modify it.")
```

The existence check preserves the safety property. *Initial* creation
can write directly because there's nothing to overwrite. *Modifications*
still route through propose/apply because the user spent weeks tuning
the file and silent overwrites would be a trust disaster.

The general lesson: when you find yourself bending a strict safety rule
for a specific case, ask *what is the safety property actually
defending against?* If the answer is "silent overwrite of user-authored
content," then the absence of prior content is sufficient to lift the
constraint. Two lifecycle stages, two invariants:

- Creation: write-once, guarded by existence check.
- Modification: propose-then-apply, guarded by source-marker check.

Don't apply a uniform rule when the underlying invariant differs.

### Workflow lesson: verify in the main tree before declaring done

Task 1 of v0.2 was built in a parallel worktree. After merging back, I
moved on to Task 3 and noticed `setup_interview.md` was missing from
the working tree but still tracked (showed `deleted` in `git status`).
Most likely a stray drag-to-Desktop earlier in the session. `git
checkout HEAD -- setup_interview.md` restored it; HEAD already had the
baseline-aware version from `d5dcf27`, so no work was lost.

But it could have been. The "task complete" signal in a worktree
doesn't always survive the merge: file moves, deletions, and untracked
files behave differently than commits. Rule for v0.3: after merging a
worktree, run `git status` in the main tree and visually confirm every
expected file exists *before* declaring the task done and moving on.
Trust but verify — the worktree branch is the truth, the main tree is
what users see.

### Interview test: what worked, what to iterate

Ran the full setup interview end-to-end on 2026-05-11 with my own
baseline data. Notes:

**Worked:**

- The opening preamble landed well. Claude read `baseline.json` and
  led with "Here's what I see in your last 90 days: 1 logged run, RHR
  57, HRV 42, returning-from-break flag set." That framing — *the
  watch already told me this, I'm not going to re-ask you* — set the
  tone for the whole interview. The user feels heard before answering
  the first question.
- The 7d-vs-30d divergence reconciliation worked as designed. Instead
  of silently picking a window, Claude surfaced "your last 7 days are
  lighter than your 30-day average — is that planned recovery, taper,
  or have you been busy?" That's the right shape: divergence becomes a
  coaching question, not a data anomaly the model resolves on its own.
- Source markers carried through cleanly. Every field in the emitted
  `profile.md` had the right marker. Manual spot-check confirmed
  `[auto]` lines matched `baseline.json` verbatim.

**To iterate:**

- `create_initial_profile()` timed out at the end of the interview.
  Fell back to manual `pbpaste > ~/.garmin-mcp/profile.md`. Filed as
  v0.2.1 in `TODO.md` — diagnosis pending. Suspected: payload size
  through Claude Desktop's stdio bridge, or a serialization edge case
  with the markdown body containing backticks / source markers.
- Interview ran longer than ideal (~12 minutes). Could be tightened
  with adaptive depth — a beginner doesn't need to be asked about HR
  zones in detail; an experienced runner doesn't need the *concept* of
  zones explained. Detect experience early from the first two
  questions and branch.
- The returning-from-break branch worked but was wordier than it
  needed to be. Captured pre-break fitness in three turns when one
  would have done. Tighten the historical-capture prompt.

Net assessment: the architecture is right. The output is a profile
that's substantially more accurate and less effort to produce than the
v0.1 hand-fill version, and the propose-then-apply update path means
it stays current without me ever opening an editor. The implementation
has rough edges (the timeout, the verbosity) but those are bugs, not
design problems.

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
