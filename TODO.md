# TODO

## v0.2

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
