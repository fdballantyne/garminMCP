# TODO

## v0.2

**Build order: baseline → revised interview → context tools → propose-update tools.**
Lower layers first; each step assumes the previous one is in place.

- **`garmin-mcp-baseline` CLI script — auto-derives observable metrics.**
  Foundation for the whole onboarding flow: don't ask users for what the
  watch already knows. Runs after login, before the interview. Calls
  Garmin endpoints over the last 7/30/90 days and computes:

  - Resting HR average + range
  - HRV baseline + balanced range (if device supports)
  - Typical sleep duration + score range
  - Recent training: weekly volume by activity type, session frequency,
    longest run/ride, dominant zones
  - VO2 max estimate if available
  - Body battery typical peak/floor
  - Stress avg

  Writes to `~/.garmin-mcp/baseline.json` with timestamps and confidence
  indicators (e.g. `"low confidence: only 4 days of data in last 30"`).

  Edge cases to handle:
  - Returning-from-break: if last activity > 60 days ago, set
    `returning_from_break: true` so downstream consumers know baselines
    describe the user's *current detrained state*, not their athlete
    identity.
  - Missing endpoints: older watches won't have HRV / VO2 max / readiness
    — degrade gracefully, don't fail the whole baseline.
  - Recency bias: compute multiple windows (7d / 30d / 90d) and surface
    divergence between them so the interview can ask about it.

- **`setup_interview` MCP prompt — first-run profile generator (uses
  baseline.json).** Solves the blank-page problem: most users won't fill
  in `profile.example.md` properly, but they will answer questions in a
  conversation. This is an MCP **prompt** (the third primitive —
  alongside tools and resources), so it surfaces in Claude Desktop as a
  slash command (e.g. `/setup_interview`).

  Reads `~/.garmin-mcp/baseline.json` first and uses it as context — does
  NOT ask the user for data the watch already knows. Flow defined in
  `setup_interview.md` in repo root; key behaviours:

  1. Reads baseline.json as a hard prerequisite. Refuses to proceed
     without it (no asking the user to substitute values manually).
  2. Opens by presenting the auto-detected summary (RHR, HRV baseline,
     typical weekly volume, etc.) — asks the user to confirm or correct.
  3. Handles the "returning from break" branch when
     `returning_from_break: true`: distinguishes return-to-training (capture
     pre-break fitness as `[historical]` plus current re-entry state) from
     a sync issue (stop the interview).
  4. Reconciles 7d vs 90d divergence as a coaching question rather than
     silently picking one window.
  5. Pivots to user-only fields the watch can't know: goals, current
     phase, why they train, red flags, training rules, lifestyle,
     coaching preferences.

  Adaptive depth: detects experience early. Beginner gets simpler zone
  questions; experienced runner gets HR + pace + RPE.

  Output: a complete filled-in profile.md content block, ready to save
  to `~/.garmin-mcp/profile.md` (or pipe into `garmin-mcp-apply`). Every
  field carries a source marker: `[auto]` (from baseline.json), `[user]`
  (stated), `[default — refine]` (accepted proposal), `[historical]`
  (pre-break context). These markers are load-bearing — see
  `propose_profile_update` below.

  Update README setup flow to: install → login → `garmin-mcp-baseline` →
  `/setup_interview` → save profile → start training conversations.

- **`get_user_context()` tool — killer feature.** Loads
  `~/.garmin-mcp/profile.md`, the Markdown file produced by the setup
  interview (or hand-edited): training context, current phase
  (base/build/peak/taper/recovery), pace zones, HR zones, baselines
  (resting HR, weekly mileage), red flags ("HRV down 3+ nights → back
  off"), training rules ("no two hard days in a row"), and goals (target
  race / date / pace).

  Ship `profile.example.md` in the repo as a fallback starting template
  for users who'd rather hand-write than run the interview. README should
  document both paths.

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

  **Must refuse to modify `[auto]` fields.** Auto-derived values (RHR,
  HRV baseline, sleep range, weekly volume, etc.) refresh by re-running
  `garmin-mcp-baseline` — that's their single source of truth. If the
  user says "my resting HR is actually higher now," the right answer is
  "re-run `garmin-mcp-baseline`," not patching the profile by hand. The
  tool should detect `[auto]` markers in the target line and reject the
  proposed edit with a message pointing at the baseline script. `[user]`,
  `[default — refine]`, and `[historical]` fields are fair game.

  Tool docstring should instruct Claude to call this when the conversation
  reveals a *durable* change to a user-owned field (new goal, phase
  change, updated rules, injury, coaching preference shift). NOT for
  transient state ("had a bad night's sleep"), and NOT for anything
  marked `[auto]`.

- **`garmin-mcp-apply` CLI helper — applies diffs from
  `propose_profile_update()`.** Small script that takes a diff (from
  stdin, clipboard, or file argument) and applies it to
  `~/.garmin-mcp/profile.md` cleanly, with a backup of the previous
  version at `~/.garmin-mcp/profile.md.bak`. Add a `garmin-mcp-apply`
  entry to `[project.scripts]` in `pyproject.toml`.

  Workflow: conversation → Claude proposes diff → user runs
  `garmin-mcp-apply` → diff applied with backup. Three steps, all
  reversible.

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

## v0.3

- **Resolve `device_model` in `baseline.json`.** Cosmetic. Currently
  `baseline.py` stores the `deviceId` from the most recent activity but
  leaves `device_model: null`. Resolve via `client.get_device_settings()`
  (or whatever the garminconnect lib exposes) so downstream consumers can
  display "Forerunner 955" instead of an opaque integer. Single extra API
  call at baseline-build time; no big deal.

- **Use dedicated `client.get_max_metrics()` for VO2 max in baseline.**
  `baseline.py` currently scrapes `vO2MaxValue` from per-activity
  payloads — fine for a first pass, but lags actual estimate updates
  and won't surface readings from days you didn't activity-record.
  See `# TODO v0.3` in `baseline.fitness_markers`.
