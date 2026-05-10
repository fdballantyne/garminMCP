"""
Formatters: Garmin API blob → LLM-friendly text.

The Garmin Connect API returns *enormous* JSON. A single activity has 200+
fields, most of which are uninteresting to a coaching conversation. Handing
the raw blob to Claude wastes tokens and dilutes attention.

The formatters here are opinionated about what matters:
  - Activities: type, distance, duration, pace, HR, training effect, vo2max
  - Sleep: duration, stages, score, restless moments
  - Daily: steps, resting HR, body battery, stress, HRV

If you find yourself wanting more detail, add it here rather than dumping
the whole blob — the goal is signal, not completeness.
"""

from __future__ import annotations

from typing import Any


# --- helpers ---------------------------------------------------------------

def _fmt_seconds(s: float | None) -> str:
    """Seconds → 'Hh Mm Ss' (skipping zero-valued parts)."""
    if s is None:
        return "—"
    s = int(s)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    parts = []
    if h:
        parts.append(f"{h}h")
    if m:
        parts.append(f"{m}m")
    if sec or not parts:
        parts.append(f"{sec}s")
    return " ".join(parts)


def _fmt_pace(meters: float | None, seconds: float | None) -> str:
    """Compute pace as min/km from raw distance + time."""
    if not meters or not seconds or meters < 100:
        return "—"
    pace_sec_per_km = seconds / (meters / 1000)
    m, s = divmod(int(pace_sec_per_km), 60)
    return f"{m}:{s:02d}/km"


def _safe(d: dict, key: str, default: Any = "—") -> Any:
    """dict.get with None → default coercion."""
    v = d.get(key)
    return default if v is None else v


# --- activity formatting ---------------------------------------------------

def format_activity_summary(act: dict) -> str:
    """One-line-ish summary of a single activity."""
    name = _safe(act, "activityName", "Untitled")
    type_ = act.get("activityType", {}).get("typeKey", "activity")
    start = _safe(act, "startTimeLocal", "?")
    distance_m = act.get("distance")  # meters
    duration_s = act.get("duration")  # seconds
    avg_hr = act.get("averageHR")
    max_hr = act.get("maxHR")
    calories = act.get("calories")

    distance_str = f"{distance_m / 1000:.2f} km" if distance_m else "—"
    pace_str = _fmt_pace(distance_m, duration_s) if type_ in {"running", "treadmill_running", "trail_running"} else None

    lines = [
        f"**{name}** ({type_})",
        f"  Started: {start}",
        f"  Distance: {distance_str}  •  Duration: {_fmt_seconds(duration_s)}",
    ]
    if pace_str:
        lines.append(f"  Pace: {pace_str}")
    if avg_hr or max_hr:
        lines.append(f"  HR: avg {avg_hr or '—'} / max {max_hr or '—'} bpm")
    if calories:
        lines.append(f"  Calories: {int(calories)}")

    # Training effect — Garmin's gold here
    aerobic_te = act.get("aerobicTrainingEffect")
    anaerobic_te = act.get("anaerobicTrainingEffect")
    if aerobic_te or anaerobic_te:
        lines.append(
            f"  Training Effect: aerobic {aerobic_te or 0:.1f} / anaerobic {anaerobic_te or 0:.1f}"
        )

    return "\n".join(lines)


def format_activity_list(activities: list[dict]) -> str:
    if not activities:
        return "No activities found."
    return "\n\n".join(format_activity_summary(a) for a in activities)


# --- sleep -----------------------------------------------------------------

def format_sleep(data: dict) -> str:
    """Format the dailySleepDTO + sleepScores blob."""
    dto = data.get("dailySleepDTO") or {}
    score_obj = dto.get("sleepScores") or {}

    total_sleep_s = dto.get("sleepTimeSeconds")
    deep_s = dto.get("deepSleepSeconds")
    light_s = dto.get("lightSleepSeconds")
    rem_s = dto.get("remSleepSeconds")
    awake_s = dto.get("awakeSleepSeconds")
    score_overall = (score_obj.get("overall") or {}).get("value")
    score_qual = (score_obj.get("overall") or {}).get("qualifierKey")
    avg_hrv = dto.get("avgOvernightHrv")

    lines = [
        f"**Sleep on {dto.get('calendarDate', '?')}**",
        f"  Total: {_fmt_seconds(total_sleep_s)}  •  Score: {score_overall or '—'} ({score_qual or '—'})",
        f"  Deep: {_fmt_seconds(deep_s)}  •  Light: {_fmt_seconds(light_s)}  •  REM: {_fmt_seconds(rem_s)}  •  Awake: {_fmt_seconds(awake_s)}",
    ]
    if avg_hrv:
        lines.append(f"  Avg overnight HRV: {avg_hrv:.1f} ms")
    return "\n".join(lines)


# --- daily stats / body battery / HRV --------------------------------------

def format_daily_stats(stats: dict) -> str:
    """Format the user_summary endpoint response."""
    date = stats.get("calendarDate", "?")
    steps = stats.get("totalSteps")
    rhr = stats.get("restingHeartRate")
    stress_avg = stats.get("averageStressLevel")
    bb_charged = stats.get("bodyBatteryChargedValue")
    bb_drained = stats.get("bodyBatteryDrainedValue")
    bb_highest = stats.get("bodyBatteryHighestValue")
    bb_lowest = stats.get("bodyBatteryLowestValue")
    active_kcal = stats.get("activeKilocalories")

    lines = [
        f"**Daily summary for {date}**",
        f"  Steps: {steps or '—'}  •  Active kcal: {int(active_kcal) if active_kcal else '—'}",
        f"  Resting HR: {rhr or '—'} bpm  •  Avg stress: {stress_avg or '—'}/100",
        f"  Body Battery: low {bb_lowest or '—'} → high {bb_highest or '—'} (charged {bb_charged or '—'}, drained {bb_drained or '—'})",
    ]
    return "\n".join(lines)


def format_hrv(hrv: dict) -> str:
    summary = hrv.get("hrvSummary") or {}
    weekly_avg = summary.get("weeklyAvg")
    last_night = summary.get("lastNightAvg")
    status = summary.get("status")
    baseline = summary.get("baseline") or {}

    # startTimestampLocal looks like "2026-05-10T00:30:00.0"; take the date part.
    ts = hrv.get("startTimestampLocal") or ""
    when = ts[:10] if ts else "?"
    lines = [
        f"**HRV on {when}**",
        f"  Last night avg: {last_night or '—'} ms  •  7-day avg: {weekly_avg or '—'} ms",
        f"  Status: {status or '—'}",
    ]
    if baseline:
        lines.append(
            f"  Baseline: low {baseline.get('lowUpper', '—')} / "
            f"balanced {baseline.get('balancedLow', '—')}–{baseline.get('balancedUpper', '—')} / "
            f"high {baseline.get('markerValue', '—')}"
        )
    return "\n".join(lines)


def format_training_readiness(items: list[dict]) -> str:
    """Garmin's training readiness rolls sleep + HRV + recovery into one score."""
    if not items:
        return "No training readiness data."
    latest = items[0]
    score = latest.get("score")
    level = latest.get("level")
    feedback = latest.get("feedbackLong") or latest.get("feedbackShort")
    # Field names verified against live FR955 response 2026-05-10. The
    # `*FactorPercent` fields are the per-input contribution (0-100); raw
    # values like `acuteLoad` and `recoveryTime` are absolute. There is no
    # `hrvStatus` field on this endpoint — `hrvFactorFeedback` (GOOD/POOR)
    # is the closest categorical label, alongside `hrvFactorPercent`.
    factors = []
    for k in [
        "sleepScore",
        "sleepHistoryFactorPercent",
        "recoveryTime",
        "hrvWeeklyAverage",
        "hrvFactorPercent",
        "stressHistoryFactorPercent",
        "acuteLoad",
    ]:
        v = latest.get(k)
        if v is not None:
            factors.append(f"{k}: {v}")

    lines = [
        f"**Training Readiness**",
        f"  Score: {score or '—'}/100 ({level or '—'})",
    ]
    if feedback:
        lines.append(f"  Feedback: {feedback}")
    if factors:
        lines.append(f"  Inputs — " + ", ".join(factors))
    return "\n".join(lines)
