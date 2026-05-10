# Garmin MCP

Talk to your Garmin Connect data through Claude. An MCP server that surfaces activities, sleep, HRV, and recovery so you can have actual conversations about your training instead of squinting at the Garmin app.

> **What this is for:** asking Claude things like *"am I overtrained?"*, *"how did this week's runs compare to last week's?"*, *"why is my sleep score down?"* and getting an answer grounded in your real data.

## Why this exists

The Garmin Connect app is a great data store and a fine dashboard, but it's not a coach. It can show you that your HRV is down and your training load is up, but it can't reason about those two facts together in the context of your goals.

An MCP server bridges that gap: Claude calls the tools, reads the data, and you get a thinking partner that's actually looking at *your* numbers.

## Status

Working on macOS with Claude Desktop. Built on the unofficial Garmin Connect API via [`python-garminconnect`](https://github.com/cyberjunky/python-garminconnect) — see the [unofficial-API caveat](#unofficial-api-caveat) below.

## Setup

*Setup is ~10 minutes. The profile step (4) is the difference between Claude reading numbers at you and Claude actually understanding your training — don't skip it.*

### 1. Install

```bash
git clone https://github.com/YOURUSERNAME/garmin-mcp.git
cd garmin-mcp
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

### 2. Log in once

```bash
garmin-mcp-login
```

You'll be prompted for your Garmin Connect email and password (and an MFA code if you have it on). Tokens are cached at `~/.garminconnect/garmin_tokens.json` and auto-refresh from there. **The MCP server itself never sees your password.**

### 3. Auto-derive your baselines

```bash
garmin-mcp-baseline
```

This writes `~/.garmin-mcp/baseline.json` with stats from your last 7/30/90 days: resting HR, HRV, sleep, weekly volume, dominant activity types, VO2 max, body battery range. Takes ~50 seconds (paced to avoid Garmin's rate limits). The interview in step 4 reads this so it doesn't ask you for anything the watch already knows.

### 4. Build your training profile

This is the step that turns the project from a Garmin data wrapper into a personalised coaching context system.

Open a Claude conversation and paste the contents of [`setup_interview.md`](setup_interview.md). The interview reads your `baseline.json`, asks you the things the watch can't see (goals, phase, training rules, coaching preferences), reconciles divergent 7d/30d numbers as coaching questions rather than silently picking one, and writes a complete `profile.md`. Save its output to `~/.garmin-mcp/profile.md`.

> *In v0.3 this becomes a `/setup_interview` slash command — until then, it's a paste.*

**Prefer to skip the interview?** Hand-edit the template instead:

```bash
mkdir -p ~/.garmin-mcp
cp profile.example.md ~/.garmin-mcp/profile.md
$EDITOR ~/.garmin-mcp/profile.md
```

The template carries `[auto]` / `[user]` / `[default — refine]` / `[historical]` markers — keep them. They're load-bearing for `propose_profile_update()` (v0.2), which refuses to overwrite `[auto]` fields because those refresh by re-running `garmin-mcp-baseline`, not by hand.

### 5. Wire up Claude Desktop

Edit `~/Library/Application Support/Claude/claude_desktop_config.json` and add:

```json
{
  "mcpServers": {
    "garmin": {
      "command": "/absolute/path/to/garmin-mcp/.venv/bin/garmin-mcp-server"
    }
  }
}
```

Restart Claude Desktop. You should see "garmin" listed in the tool selector.

## Available tools

| Tool | What it does |
|---|---|
| `get_user_context` | Reads your training profile (`~/.garmin-mcp/profile.md`). Claude is instructed to call this first in any analytical conversation. |
| `get_baseline` | Reads your auto-derived baselines (`~/.garmin-mcp/baseline.json`) — RHR, HRV, sleep, training volume, fitness markers, edge-case flags. Pair with `get_user_context` for full context. |
| `create_initial_profile` | Writes the initial `profile.md` at the end of the setup interview. One-shot: refuses if a profile already exists. |
| `propose_profile_update` | Proposes a profile rewrite when conversation reveals a durable change. Refuses to touch `[auto]` fields. Returns content for review; does not write. |
| `get_recent_activities` | Last N activities (default 5) |
| `get_activity_by_date` | All activities on a given date |
| `get_sleep` | Sleep duration, stages, score, HRV |
| `get_daily_stats` | Steps, resting HR, body battery, stress |
| `get_hrv` | HRV summary with status vs baseline |
| `get_training_readiness` | Garmin's 0–100 readiness score with input factors |
| `get_week_summary` | 7-day rollup of the above |

## Things to ask Claude

A few prompts that show what's actually possible:

- *"How were my runs this week? Any concerning patterns?"*
- *"My HRV has been low. Walk me through what Garmin is showing and whether I should back off."*
- *"Compare my sleep over the last 7 days. Is my body battery recovering properly?"*
- *"Look at my training readiness today and my last activity — should I do the planned hard run, or swap it for a recovery day?"*

The point is conversational continuity. Claude can call several tools in one turn, hold the data in context, and reason across them.

## Why I built this on `python-garminconnect` and not `garth`

Originally planned to use [`garth`](https://github.com/matin/garth), the most popular Python client for Garmin. Mid-build I checked the repo and found garth was deprecated as of early 2026 — Garmin changed their auth flow and the maintainer stepped away. The same author then released `garth-mcp-server` on PyPI in February 2026, but that inherits the same broken auth.

`python-garminconnect` (v0.3.x, late 2025) replaced its `garth` dependency with a native auth engine that uses TLS impersonation (`curl_cffi`) to bypass Garmin's Cloudflare blocking. It's actively maintained and currently the working unofficial path.

The lesson for the portfolio: when picking a dependency for a niche, reverse-engineered API, *always* check the maintenance status before you build on top of it. Cost me 10 minutes; would have cost a weekend if I hadn't checked until something broke.

## Unofficial API caveat

This uses Garmin's *internal* mobile API, not their public Health API. That means:

- Garmin can change or block it at any time without notice.
- It's against Garmin's TOS to scrape Connect for commercial purposes — this is a personal-use tool only.
- If your account gets flagged, you may need to log in via the official app to clear it.

For commercial / production use, register for the [Garmin Health API](https://developer.garmin.com/gc-developer-program/health-api/), which is the supported path.

## Architecture

```
┌──────────────┐  JSON-RPC over stdio  ┌─────────────────┐  HTTPS  ┌─────────────┐
│ Claude       │ ─────────────────────▶ │ garmin-mcp      │ ──────▶ │ Garmin      │
│ Desktop      │ ◀───────────────────── │ (Python, MCP)   │ ◀────── │ Connect API │
└──────────────┘                        └─────────────────┘          └─────────────┘
                                                │
                                                ▼
                                  ~/.garminconnect/garmin_tokens.json
                                  (cached OAuth token, written once
                                   by `garmin-mcp-login`)
```

Three files do the work:

- `garmin_mcp/auth.py` — one-off interactive login. Run once, writes token file.
- `garmin_mcp/server.py` — the MCP server. Reads cached token, exposes 11 tools.
- `garmin_mcp/formatters.py` — turns Garmin's massive JSON blobs into compact, LLM-friendly summaries. The single biggest quality lever.

See [`docs/BUILD_LOG.md`](docs/BUILD_LOG.md) for the build narrative — design decisions, gotchas, and what I learned about MCP along the way.

## License

MIT.
