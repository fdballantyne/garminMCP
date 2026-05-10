"""
garmin-mcp-baseline — auto-derive personal training baselines from Garmin.

Run after `garmin-mcp-login`, then re-run whenever you want refreshed
numbers. Output: `~/.garmin-mcp/baseline.json`. Consumed by the setup
interview and downstream MCP tools as the source of truth for any field
marked `[auto]` in `profile.md`.

Auth model: identical to server.py — token-only, never sees a password.

Rate limits: Garmin 429s aggressively. We pace per-day calls at 0.5s and
don't parallelize. A fresh run is ~50s.

Call budget per run:
  - 1× get_activities(0, 200)         — covers the full 90-day activity window
  - 30× get_user_summary(date)        — RHR / body battery / stress
  - 30× get_sleep_data(date)          — sleep duration / score / overnight HRV
  - 30× get_hrv_data(date)            — fallback HRV source for FR-class watches
  Total: 91 calls.
"""

from __future__ import annotations

import json
import logging
import os
import statistics
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

logging.basicConfig(
    level=os.environ.get("GARMIN_MCP_LOG_LEVEL", "INFO"),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stderr,
)
log = logging.getLogger("garmin-mcp-baseline")


TOKEN_DIR = Path.home() / ".garminconnect"
BASELINE_DIR = Path.home() / ".garmin-mcp"
BASELINE_PATH = BASELINE_DIR / "baseline.json"


# Garmin's typeKey taxonomy is granular (treadmill_running, trail_running,
# indoor_cycling, …). Coalesce to parent types so a runner who sometimes
# treadmills doesn't get split across categories when computing dominance.
PARENT_TYPE = {
    "running": "running",
    "treadmill_running": "running",
    "trail_running": "running",
    "track_running": "running",
    "indoor_running": "running",
    "virtual_run": "running",
    "cycling": "cycling",
    "road_biking": "cycling",
    "mountain_biking": "cycling",
    "indoor_cycling": "cycling",
    "virtual_cycling": "cycling",
    "gravel_cycling": "cycling",
    "cyclocross": "cycling",
    "swimming": "swimming",
    "lap_swimming": "swimming",
    "open_water_swimming": "swimming",
    "pool_swimming": "swimming",
    "strength_training": "strength",
    "indoor_climbing": "climbing",
    "rock_climbing": "climbing",
    "bouldering": "climbing",
    "hiking": "hiking",
    "walking": "walking",
    "treadmill_walking": "walking",
}

# Parent types where distance is the meaningful volume metric. Strength /
# climbing get session count + duration only.
DISTANCE_TYPES = {"running", "cycling", "swimming", "walking", "hiking"}

ACTIVITY_WINDOWS = (7, 30, 90)
RECOVERY_WINDOWS = (7, 30)
PER_DAY_METRIC_WINDOW = 30

CALL_PACING_S = 0.5
RETURN_FROM_BREAK_DAYS = 60
LOW_CONFIDENCE_MIN_DATA = 5
DIVERGENCE_THRESHOLD = 0.10  # 7d vs 30d, fraction of the 30d value


# ---------------------------------------------------------------------------
# Garmin client
# ---------------------------------------------------------------------------

def _load_client():
    """Token-only login; mirrors server._get_client to keep the auth model identical."""
    if not (TOKEN_DIR / "garmin_tokens.json").exists():
        raise RuntimeError(
            f"No Garmin tokens found at {TOKEN_DIR}. "
            "Run `garmin-mcp-login` once before running garmin-mcp-baseline."
        )
    from garminconnect import Garmin

    log.info("Loading cached Garmin tokens from %s", TOKEN_DIR)
    client = Garmin()
    client.login(str(TOKEN_DIR))
    log.info("Authenticated as %s", client.full_name)
    return client


def _safe_call(fn, *args, **kwargs) -> Any:
    """Wrap a Garmin call. Return value on success, None on failure (logged)."""
    try:
        return fn(*args, **kwargs)
    except Exception as e:  # noqa: BLE001 — we want a catch-all here
        log.warning("API call %s failed: %s", getattr(fn, "__name__", repr(fn)), e)
        return None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parent_type(activity: dict) -> str:
    raw = (activity.get("activityType") or {}).get("typeKey") or "unknown"
    return PARENT_TYPE.get(raw, raw)


def _activity_date(activity: dict) -> date | None:
    raw = activity.get("startTimeLocal") or ""
    head = raw.split(" ")[0].split("T")[0]
    try:
        return date.fromisoformat(head)
    except ValueError:
        return None


def _in_window(date_str: str, cutoff: date) -> bool:
    try:
        return date.fromisoformat(date_str) > cutoff
    except ValueError:
        return False


def _stat_summary(values: list[float]) -> dict | None:
    """Avg/min/max/count for a list of numbers, with low-confidence flag."""
    vals = [v for v in values if v is not None]
    if not vals:
        return None
    return {
        "avg": round(statistics.mean(vals), 1),
        "min": round(min(vals), 1),
        "max": round(max(vals), 1),
        "count": len(vals),
        "low_confidence": len(vals) < LOW_CONFIDENCE_MIN_DATA,
    }


# ---------------------------------------------------------------------------
# Aggregations (pure)
# ---------------------------------------------------------------------------

def aggregate_activities(activities: list[dict], days: int) -> dict:
    """Per-window activity rollup: sessions, weekly volume by parent type, dominant."""
    if not activities:
        return {
            "session_count": 0,
            "by_type": {},
            "dominant_type": None,
            "longest_session_km": None,
        }

    weeks = days / 7
    by_type: dict[str, list[dict]] = {}
    for a in activities:
        by_type.setdefault(_parent_type(a), []).append(a)

    type_summaries: dict[str, dict] = {}
    for ptype, acts in by_type.items():
        durations_s = [a.get("duration") or 0 for a in acts]
        distances_km = [(a.get("distance") or 0) / 1000 for a in acts]
        real_distances = [d for d in distances_km if d > 0]
        summary: dict[str, Any] = {
            "sessions": len(acts),
            "sessions_per_week": round(len(acts) / weeks, 2),
            "total_duration_h": round(sum(durations_s) / 3600, 1),
        }
        if ptype in DISTANCE_TYPES and real_distances:
            summary["total_km"] = round(sum(real_distances), 1)
            summary["weekly_km"] = round(sum(real_distances) / weeks, 1)
            summary["longest_km"] = round(max(real_distances), 1)
        type_summaries[ptype] = summary

    dominant = max(by_type, key=lambda t: len(by_type[t]))
    all_distances_km = [(a.get("distance") or 0) / 1000 for a in activities]
    real_all = [d for d in all_distances_km if d > 0]
    longest = round(max(real_all), 1) if real_all else None

    return {
        "session_count": len(activities),
        "by_type": type_summaries,
        "dominant_type": dominant,
        "longest_session_km": longest,
    }


def aggregate_recovery(
    daily_stats: list[tuple[str, dict | None]],
    sleeps: list[tuple[str, dict | None]],
    hrvs: list[tuple[str, dict | None]],
) -> dict:
    """Per-window recovery rollup. Each metric is a stat_summary dict or None."""
    rhr_vals: list[float] = []
    stress_vals: list[float] = []
    bb_low_vals: list[float] = []
    bb_high_vals: list[float] = []
    for _, s in daily_stats:
        if not s:
            continue
        rhr_vals.append(s.get("restingHeartRate"))
        stress_vals.append(s.get("averageStressLevel"))
        bb_low_vals.append(s.get("bodyBatteryLowestValue"))
        bb_high_vals.append(s.get("bodyBatteryHighestValue"))

    sleep_hours: list[float] = []
    sleep_score: list[float] = []
    sleep_hrv: list[float] = []
    for _, s in sleeps:
        if not s:
            continue
        dto = s.get("dailySleepDTO") or {}
        secs = dto.get("sleepTimeSeconds")
        if secs:
            sleep_hours.append(secs / 3600)
        overall = (dto.get("sleepScores") or {}).get("overall") or {}
        if overall.get("value") is not None:
            sleep_score.append(overall["value"])
        if dto.get("avgOvernightHrv"):
            sleep_hrv.append(dto["avgOvernightHrv"])

    # Prefer per-night HRV from the sleep DTO; fall back to the HRV
    # endpoint's lastNightAvg when sleep doesn't carry it (older firmware,
    # or nights the watch wasn't worn for the full window).
    hrv_endpoint: list[float] = []
    for _, h in hrvs:
        if not h:
            continue
        ln = (h.get("hrvSummary") or {}).get("lastNightAvg")
        if ln is not None:
            hrv_endpoint.append(ln)
    hrv_values = sleep_hrv if sleep_hrv else hrv_endpoint

    return {
        "resting_hr": _stat_summary(rhr_vals),
        "hrv_overnight": _stat_summary(hrv_values),
        "sleep_hours": _stat_summary(sleep_hours),
        "sleep_score": _stat_summary(sleep_score),
        "body_battery_low": _stat_summary(bb_low_vals),
        "body_battery_high": _stat_summary(bb_high_vals),
        "stress": _stat_summary(stress_vals),
    }


def fitness_markers(activities: list[dict]) -> dict:
    """Latest VO2 max per discipline + most recent training-load reading."""
    # TODO v0.3: prefer the dedicated client.get_max_metrics() endpoint for
    # authoritative VO2 max — embedded values are per-activity and can lag.
    vo2_running: float | None = None
    vo2_cycling: float | None = None
    training_load: float | None = None
    for a in activities:  # garminconnect returns newest-first
        ptype = _parent_type(a)
        v = a.get("vO2MaxValue")
        if v is not None:
            if ptype == "running" and vo2_running is None:
                vo2_running = v
            elif ptype == "cycling" and vo2_cycling is None:
                vo2_cycling = v
        if training_load is None and a.get("activityTrainingLoad") is not None:
            training_load = a["activityTrainingLoad"]
        if vo2_running is not None and vo2_cycling is not None and training_load is not None:
            break
    return {
        "vo2_max_running": vo2_running,
        "vo2_max_cycling": vo2_cycling,
        "latest_training_load": training_load,
    }


def _latest_device_id(activities: list[dict]) -> int | None:
    for a in activities:
        d = a.get("deviceId")
        if d:
            return d
    return None


def edge_flags(
    activities: list[dict],
    today: date,
    recovery_windows: dict[str, dict],
) -> dict:
    """Returning-from-break / low-confidence / divergent-windows flags."""
    last_dates = [d for d in (_activity_date(a) for a in activities) if d]
    if last_dates:
        returning = (today - max(last_dates)).days > RETURN_FROM_BREAK_DAYS
    else:
        # No activities in the 90-day window at all — same downstream meaning.
        returning = True

    rec_30 = recovery_windows.get("30d") or {}
    low_conf: dict[str, bool] = {}
    for key in (
        "resting_hr",
        "hrv_overnight",
        "sleep_hours",
        "sleep_score",
        "body_battery_low",
        "body_battery_high",
        "stress",
    ):
        s = rec_30.get(key)
        if s is None or s.get("low_confidence"):
            low_conf[key] = True

    rec_7 = recovery_windows.get("7d") or {}
    divergent: dict[str, bool] = {}
    for key in ("resting_hr", "hrv_overnight"):
        s7, s30 = rec_7.get(key), rec_30.get(key)
        if s7 and s30 and s30.get("avg"):
            delta = abs(s7["avg"] - s30["avg"]) / s30["avg"]
            divergent[key] = delta > DIVERGENCE_THRESHOLD

    return {
        "returning_from_break": returning,
        "low_confidence": low_conf,
        "divergent_windows": divergent,
    }


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def build_baseline(
    today: date,
    activities: list[dict],
    daily_stats: list[tuple[str, dict | None]],
    sleeps: list[tuple[str, dict | None]],
    hrvs: list[tuple[str, dict | None]],
) -> dict:
    """Pure: assemble the baseline dict from already-fetched data."""
    activity_windows: dict[str, dict] = {}
    for n in ACTIVITY_WINDOWS:
        cutoff = today - timedelta(days=n)
        wa = [a for a in activities if (_activity_date(a) or date.min) > cutoff]
        activity_windows[f"{n}d"] = aggregate_activities(wa, days=n)

    recovery_windows: dict[str, dict] = {}
    for n in RECOVERY_WINDOWS:
        cutoff = today - timedelta(days=n)
        wd = [(d, s) for d, s in daily_stats if _in_window(d, cutoff)]
        ws = [(d, s) for d, s in sleeps if _in_window(d, cutoff)]
        wh = [(d, s) for d, s in hrvs if _in_window(d, cutoff)]
        recovery_windows[f"{n}d"] = aggregate_recovery(wd, ws, wh)

    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "device_id": _latest_device_id(activities),
        "device_model": None,  # TODO v0.3: resolve via client.get_device_settings()
        "activity_windows": activity_windows,
        "recovery_windows": recovery_windows,
        "fitness": fitness_markers(activities),
        "flags": edge_flags(activities, today, recovery_windows),
    }


def fetch_all(client) -> tuple[list[dict], list[tuple[str, dict | None]],
                                list[tuple[str, dict | None]],
                                list[tuple[str, dict | None]]]:
    """One activities call + 30 days × 3 daily endpoints, paced."""
    activities = _safe_call(client.get_activities, 0, 200) or []

    today = date.today()
    daily_stats: list[tuple[str, dict | None]] = []
    sleeps: list[tuple[str, dict | None]] = []
    hrvs: list[tuple[str, dict | None]] = []
    for i in range(PER_DAY_METRIC_WINDOW):
        d = (today - timedelta(days=i)).isoformat()
        daily_stats.append((d, _safe_call(client.get_user_summary, d)))
        sleeps.append((d, _safe_call(client.get_sleep_data, d)))
        hrvs.append((d, _safe_call(client.get_hrv_data, d)))
        if CALL_PACING_S:
            time.sleep(CALL_PACING_S)

    return activities, daily_stats, sleeps, hrvs


def write_baseline(data: dict, path: Path) -> None:
    """Pretty-print, sorted keys, terminating newline. Human-readable for debugging."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def _print_summary(baseline: dict) -> None:
    aw = (baseline.get("activity_windows") or {}).get("90d") or {}
    rec_7 = (baseline.get("recovery_windows") or {}).get("7d") or {}
    rec_30 = (baseline.get("recovery_windows") or {}).get("30d") or {}
    flags = baseline.get("flags") or {}
    div = flags.get("divergent_windows") or {}

    rhr_7 = (rec_7.get("resting_hr") or {}).get("avg")
    rhr_30 = (rec_30.get("resting_hr") or {}).get("avg")
    hrv_7 = (rec_7.get("hrv_overnight") or {}).get("avg")
    hrv_30 = (rec_30.get("hrv_overnight") or {}).get("avg")

    rhr_div = " [divergent]" if div.get("resting_hr") else ""
    hrv_div = " [divergent]" if div.get("hrv_overnight") else ""

    print(f"Baseline written to {BASELINE_PATH}", file=sys.stderr)
    print(
        f"  {aw.get('session_count', 0)} activities (last 90d), "
        f"dominant: {aw.get('dominant_type') or 'none'}",
        file=sys.stderr,
    )
    print(
        f"  RHR: 7d={rhr_7 if rhr_7 is not None else '—'}, "
        f"30d={rhr_30 if rhr_30 is not None else '—'}{rhr_div}",
        file=sys.stderr,
    )
    print(
        f"  HRV: 7d={hrv_7 if hrv_7 is not None else '—'}, "
        f"30d={hrv_30 if hrv_30 is not None else '—'}{hrv_div}",
        file=sys.stderr,
    )
    print(
        f"  returning_from_break: {flags.get('returning_from_break', False)}",
        file=sys.stderr,
    )


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

def main() -> int:
    try:
        client = _load_client()
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 2

    log.info("Fetching baseline data (this may take ~50s due to rate-limit pacing)…")
    activities, daily_stats, sleeps, hrvs = fetch_all(client)

    has_daily = (
        any(s for _, s in daily_stats)
        or any(s for _, s in sleeps)
        or any(s for _, s in hrvs)
    )
    if not activities and not has_daily:
        print(
            "No Garmin data found in the last 90 days. "
            "Sync your watch via Garmin Connect and re-run.",
            file=sys.stderr,
        )
        return 3

    baseline = build_baseline(date.today(), activities, daily_stats, sleeps, hrvs)
    write_baseline(baseline, BASELINE_PATH)
    _print_summary(baseline)
    return 0


if __name__ == "__main__":
    sys.exit(main())
