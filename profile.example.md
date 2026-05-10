<!--
  profile.example.md — hand-editable training context template.

  Copy this to ~/.garmin-mcp/profile.md and edit. Or skip the editing and
  paste setup_interview.md into a Claude conversation — the interview will
  fill these fields in by reading your auto-derived baseline.json plus
  asking you the things the watch can't see.

  This file is read by the get_user_context() MCP tool at the start of
  every analytical conversation about your Garmin data.

  ---

  ABOUT THE [auto] / [user] / [default — refine] / [historical] MARKERS

  Each line is tagged with where its value comes from. The markers exist
  for tool compatibility: propose_profile_update() (v0.2) refuses to edit
  [auto] fields because they refresh by re-running garmin-mcp-baseline,
  not by hand. Hand-editors filling this template should:

    - Fill [auto] fields by running `garmin-mcp-baseline` first, then
      copy values out of ~/.garmin-mcp/baseline.json. Or leave the
      placeholders and let the next baseline run + a future
      "refresh from baseline" feature populate them. Editing them
      by hand works but they'll get overwritten.
    - Fill [user] fields with your own answers — these are things the
      watch can't see. This is the bulk of the profile.
    - Use [default — refine] for values you accepted but want to revisit.
    - Use [historical] for pre-break context if you're returning to
      training and the auto-derived numbers describe a detrained state.

  Delete sections that don't apply to you. Keep the markers on lines you
  do fill in.
-->

# Training Context — <Your Name>

*Last updated: <YYYY-MM-DD>*
*Hand-edited from `profile.example.md`*
*Auto-derived fields refresh by re-running `garmin-mcp-baseline`*

## About me

<2-3 sentences. Who you are as an athlete (sport, level, history) plus the
life context that shapes how to read your data — career stage, family
situation, why you train, what role training plays in your life. Only
the second part needs you; an LLM can summarise the first part from your
baseline once you've run `garmin-mcp-baseline`.>

## Current state

**Auto-detected (last 90 days):**
- Weekly volume: [auto] <Xkm running, Y sessions/week — copy from baseline.json `activity_windows.90d`>
- Dominant types: [auto] <e.g. running, lifting, cycling — copy from baseline.json>
- Longest recent run: [auto] <Xkm — copy from baseline.json>
- VO2 max: [auto] <X — copy from baseline.json `fitness.vo2_max_running` if present>

**User-confirmed corrections:**
- [user] <anything the auto-detected numbers get wrong, e.g. "just back from a 6-week break, the volume above is rebuilding". Delete this section if there's nothing to add.>

## Personal baselines

*All values from `baseline.json`. Re-run `garmin-mcp-baseline` to refresh.*

- **Resting HR:** [auto] <avg X bpm, 30-day range Y-Z>
- **HRV:** [auto] <baseline X ms, balanced range Y-Z> OR [auto] <not tracked by device / no overnight data>
- **Sleep:** [auto] <typical X.Yh, score range A-B>
- **Body Battery:** [auto] <floor X, peak Y>
- **Avg daily stress:** [auto] <X/100>

## Current training block

- **Phase:** [user] <base / build / specific prep / peak / taper / recovery / maintenance / "consistency">
- **Block week:** [user] <N of M, or "ongoing">
- **Primary goal of this block:** [user] <specific — what does success look like *this block*, not this year>
- **Secondary goals:** [user] <if any>
- **Next race / target event:** [user] <event, date, target — or "no race targeted">

## Goals

**Hard non-negotiables:**
- [user] <things you will not compromise on, e.g. "stay healthy", "no missed long runs">

**Primary goal:**
- [user] <specific, dated, e.g. "sub-1:25 half marathon by 2026-10-12">
- *Why this matters:* [user] <your stated reason — this gets used to weight tradeoff decisions>

**Secondary goals:**
- [user] <if any>

## Red flags — when to back off

<List the patterns that mean stop / deload / see a doctor. Use your actual
baseline numbers in thresholds, not generic ones. Examples:>

- [user] <HRV below X for 3 consecutive nights → take a day off>
- [user] <RHR more than Y bpm above baseline for 2+ days → likely getting sick>
- [default — refine] <body battery never crosses 80 for a week → cumulative fatigue, deload>
- [user] <any pain that changes gait → stop, no exceptions>

## Training rules I follow

<Numbered list. Mark each. Examples:>

1. [user] <e.g. "80/20 — at most 1 hard day in 5">
2. [user] <e.g. "no two hard days back-to-back">
3. [default — refine] <e.g. "deload every 4th week">
4. [user] <e.g. "long run ≤ 30% of weekly volume">

## Lifestyle factors

*Skip lines that don't apply.*

- **Diet phase:** [user] <cut / bulk / maintenance / recomp>
- **Caffeine:** [user] <e.g. "morning only, ~200mg, none after 14:00">
- **Alcohol:** [user] <e.g. "rare, <2 drinks/week" or "weekend only">
- **Sleep schedule:** [user] <e.g. "consistent 23:00–06:30, occasional travel disruption">
- **Current life stress:** [user] <e.g. "moderate, demanding work project until <date>">
- **Travel / shift work:** [user] <if relevant>

## How I want to be coached

- **Tone:** [user] <e.g. "direct, no hedging" / "encouraging" / "data-heavy" / "metaphor-friendly">
- **What 'helpful' looks like:** [user] <concrete, e.g. "actionable advice rooted in my numbers, not generic">
- **What 'unhelpful' looks like:** [user] <concrete, e.g. "'see a doctor' for routine fatigue", "generic training advice that ignores my baselines">
- **Push back when:** [user] <e.g. "I'm rationalising a hard session through fatigue", "I'm setting a goal that doesn't match my training reality">
- **Don't push back when:** [user] <e.g. "I'm reporting how I feel — that's data, not opinion">

## Working notes

*This section is for context that changes week-to-week. Update casually
as needed; the rest of the profile is more durable.*

- [user] <anything timely: returning from break, recent injury, new program, specific focus this block, current life situation, what you're noticing in your data right now>
