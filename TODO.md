# TODO

## v0.2

- **`get_user_context()` tool — killer feature, do first.** Loads
  `~/.garmin-mcp/profile.md`, a user-maintained Markdown file with their
  training context: current phase (base/build/peak/taper/recovery), pace
  zones, HR zones, baselines (resting HR, weekly mileage), red flags
  ("HRV down 3+ nights → back off"), training rules ("no two hard days
  in a row"), and goals (target race / date / pace).

  Ship `profile.example.md` in the repo as a starting template; users
  copy it to `~/.garmin-mcp/profile.md` and edit. README should walk
  through the copy step.

  The tool docstring must explicitly instruct Claude to call this FIRST
  in any analytical conversation — same numbers mean different things in
  base vs taper, easy day vs threshold day. This is what turns the
  project from "Garmin data wrapper" into "personalised training context
  system."

- **`propose_profile_update()` tool — companion to `get_user_context()`.**
  Lets Claude propose updates when conversation reveals a meaningful
  change ("you mentioned bumping your goal to 1:22 — want me to update?").
  Critical constraint: this tool does NOT write to disk. It returns a
  unified diff (or before/after blocks) for the user to review.

  Pattern: propose → review → apply, modelled on Cursor / Claude Code
  edits. Auto-write loses the user's authorship, has no undo, and
  compounds silent drift across conversations. Propose-diff keeps the
  user as source of truth.

  Tool docstring should instruct Claude to call this when the conversation
  reveals a *durable* change (new goal, phase change, new baseline,
  updated rules, injury). NOT for transient state ("had a bad night's
  sleep") — only changes worth persisting.

- **`garmin-mcp-apply` CLI helper — applies diffs from
  `propose_profile_update()`.** Small script that takes a diff (from
  stdin, clipboard, or file argument) and applies it to
  `~/.garmin-mcp/profile.md` cleanly, with a backup of the previous
  version at `~/.garmin-mcp/profile.md.bak`. Add a `garmin-mcp-apply`
  entry to `[project.scripts]` in `pyproject.toml`.

  Workflow: conversation → Claude proposes diff → user runs
  `garmin-mcp-apply` → diff applied with backup. Three steps, all
  reversible.

- **`setup_interview` MCP prompt — first-run profile generator.** Solves
  the blank-page problem: most users won't fill in `profile.example.md`
  properly, but they will answer questions in a conversation. This is an
  MCP **prompt** (the third primitive — alongside tools and resources),
  so it surfaces in Claude Desktop as a slash command (e.g.
  `/setup_interview`).

  When invoked, Claude conducts a structured but adaptive interview:
  1. Athlete identity (open-ended, builds context)
  2. Current training block (highest-leverage info)
  3. Structured data — pace zones, baselines (skipping/simplifying for
     less experienced users)
  4. Red flags
  5. Coaching preferences

  Adaptive: detects experience level early and adjusts question depth.
  Beginner gets simpler zone questions; experienced runner gets HR +
  pace + RPE.

  Output: a complete filled-in profile.md content block, ready for the
  user to save to `~/.garmin-mcp/profile.md` (or pipe into
  `garmin-mcp-apply` for the full circle).

  Update README setup flow to: install → login → run `/setup_interview`
  → save profile → start training conversations.

- **Wire to Claude Desktop and run real prompts.** Add the
  `claude_desktop_config.example.json` setup steps to README with the
  absolute-path pattern (`/Users/.../garmin-mcp/.venv/bin/garmin-mcp-server`).
  Goal for the session: one real conversation where Claude calls 2-3
  tools and gives a useful answer about the user's training. Capture a
  screenshot for the README.

- **HRV endpoint returns empty despite FR955 hardware support.** Investigate:
  (a) was watch worn overnight in last 7 nights / is baseline populated yet,
  (b) is `get_hrv_data` hitting the right endpoint for newer devices,
  (c) does response shape match formatter expectations.
  Capture raw response for one known-good night.

- **Training readiness `feedbackLong`/`feedbackShort` are codes** like
  `HIGH_NAP` / `ENERGIZING_NAP`, not sentences. Build a lookup table to
  human-readable phrases.

- **Caching layer.** Garmin API rate-limits aggressively (we observed 429s
  on first login). 5-minute cache on daily-stats / sleep / readiness would
  let Claude ask the same question multiple ways without burning quota.

- **Activity details tool.** `get_activity_details(id)` returning splits,
  HR zones, GPS track summary. Companion to the existing list/summary tools.

- **Compare tool.** `compare_periods(this_start, this_end, last_start, last_end)`
  returning a delta — more elegant than 14-call rollups.

- **Surface body-battery time-series.** `user_summary` has
  `bodyBatteryActivityEventList` and `bodyBatteryDynamicFeedbackEvent` —
  potentially useful for "what drained me today" analysis.

- **`_safe_call` fragility.** Logs `fn.__name__`; crashes if `fn` lacks one
  (rare in practice, hit only via mock testing). Replace with
  `getattr(fn, '__name__', repr(fn))`.

- **`get_recent_activities` silent clamp.** Limit silently capped at 20.
  Either raise the cap or return a note in the response so Claude knows.
