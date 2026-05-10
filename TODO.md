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
