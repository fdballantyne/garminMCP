"""
Unit + e2e tests for baseline.py.

Aggregations are pure — they get straightforward fixture-based tests with
synthesized payloads we control. The end-to-end test mocks the Garmin
client and runs main() against a tmp baseline path. No live API.

Where /tmp/garmin-probe/*.json exists (developer machines that ran the
audit), an additional smoke test runs against the real captured payload
shape to catch field-path regressions.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import MagicMock

import pytest

import baseline


# ---------------------------------------------------------------------------
# Synthesized fixtures (always available, no probe-data dependency)
# ---------------------------------------------------------------------------

def _activity(days_ago, type_key, distance_m=None, duration_s=None,
              vo2=None, training_load=None, device_id=None):
    today = date.today()
    return {
        "activityName": f"{type_key} session",
        "activityType": {"typeKey": type_key},
        "startTimeLocal": (today - timedelta(days=days_ago)).strftime("%Y-%m-%d 07:00:00"),
        "distance": distance_m,
        "duration": duration_s,
        "vO2MaxValue": vo2,
        "activityTrainingLoad": training_load,
        "deviceId": device_id,
    }


def _user_summary(days_ago, rhr=None, stress=None, bb_low=None, bb_high=None):
    today = date.today()
    return {
        "calendarDate": (today - timedelta(days=days_ago)).isoformat(),
        "restingHeartRate": rhr,
        "averageStressLevel": stress,
        "bodyBatteryLowestValue": bb_low,
        "bodyBatteryHighestValue": bb_high,
    }


def _sleep(days_ago, sleep_h=None, score=None, hrv=None):
    today = date.today()
    return {
        "dailySleepDTO": {
            "calendarDate": (today - timedelta(days=days_ago)).isoformat(),
            "sleepTimeSeconds": sleep_h * 3600 if sleep_h else None,
            "sleepScores": (
                {"overall": {"value": score, "qualifierKey": "GOOD"}}
                if score is not None else {}
            ),
            "avgOvernightHrv": hrv,
        }
    }


def _hrv(days_ago, last_night=None):
    today = date.today()
    return {
        "startTimestampLocal": (today - timedelta(days=days_ago)).strftime("%Y-%m-%dT00:30:00.0"),
        "hrvSummary": (
            {"lastNightAvg": last_night} if last_night is not None else {}
        ),
    }


# ---------------------------------------------------------------------------
# aggregate_activities
# ---------------------------------------------------------------------------

def test_aggregate_activities_lumps_running_subtypes():
    acts = [
        _activity(1, "running", 8000, 2400),
        _activity(3, "treadmill_running", 5000, 1800),
        _activity(5, "trail_running", 12000, 4200),
    ]
    out = baseline.aggregate_activities(acts, days=7)
    assert out["session_count"] == 3
    assert out["dominant_type"] == "running"
    assert out["by_type"]["running"]["sessions"] == 3
    assert out["by_type"]["running"]["total_km"] == 25.0
    assert out["by_type"]["running"]["weekly_km"] == 25.0  # 7d window
    assert out["by_type"]["running"]["longest_km"] == 12.0
    assert out["longest_session_km"] == 12.0


def test_aggregate_activities_dominance_by_session_count():
    acts = [
        _activity(1, "running", 5000, 1800),
        _activity(2, "running", 5000, 1800),
        _activity(3, "running", 5000, 1800),
        _activity(4, "strength_training", duration_s=3600),
        _activity(5, "strength_training", duration_s=3600),
    ]
    out = baseline.aggregate_activities(acts, days=7)
    assert out["dominant_type"] == "running"
    assert out["by_type"]["strength"]["sessions"] == 2
    # No distance metrics for strength
    assert "total_km" not in out["by_type"]["strength"]
    assert "longest_km" not in out["by_type"]["strength"]
    assert out["by_type"]["strength"]["total_duration_h"] == 2.0


def test_aggregate_activities_30d_window_weekly_math():
    acts = [_activity(i, "running", 10000, 3000) for i in [1, 5, 10, 15, 20, 25]]
    out = baseline.aggregate_activities(acts, days=30)
    # 6 sessions over ~4.29 weeks → weekly_km ≈ 60/4.29 ≈ 14.0
    assert out["by_type"]["running"]["sessions"] == 6
    assert out["by_type"]["running"]["weekly_km"] == round(60 / (30 / 7), 1)


def test_aggregate_activities_empty():
    out = baseline.aggregate_activities([], days=7)
    assert out["session_count"] == 0
    assert out["dominant_type"] is None
    assert out["longest_session_km"] is None


# ---------------------------------------------------------------------------
# aggregate_recovery
# ---------------------------------------------------------------------------

def test_aggregate_recovery_basic_stats():
    daily = [(f"d{i}", _user_summary(i, rhr=50 + i % 3, stress=20,
                                     bb_low=18, bb_high=85)) for i in range(10)]
    sleeps = [(f"d{i}", _sleep(i, sleep_h=7.5, score=80, hrv=60)) for i in range(10)]
    hrvs = [(f"d{i}", _hrv(i, last_night=58)) for i in range(10)]
    rec = baseline.aggregate_recovery(daily, sleeps, hrvs)
    assert rec["resting_hr"]["count"] == 10
    # mean of 50,51,52,50,51,52,50,51,52,50 = 509/10 = 50.9
    assert rec["resting_hr"]["avg"] == 50.9
    assert rec["resting_hr"]["low_confidence"] is False
    assert rec["sleep_hours"]["avg"] == 7.5
    # When sleep DTO carries HRV, that's preferred over the endpoint value
    assert rec["hrv_overnight"]["avg"] == 60.0
    assert rec["body_battery_high"]["avg"] == 85.0


def test_aggregate_recovery_low_confidence_under_5_samples():
    daily = [(f"d{i}", _user_summary(i, rhr=50)) for i in range(3)]
    rec = baseline.aggregate_recovery(daily, [], [])
    assert rec["resting_hr"]["low_confidence"] is True
    assert rec["resting_hr"]["count"] == 3
    assert rec["hrv_overnight"] is None  # no data at all


def test_aggregate_recovery_hrv_falls_back_to_endpoint():
    sleeps = [(f"d{i}", _sleep(i, sleep_h=7)) for i in range(7)]  # no HRV in DTO
    hrvs = [(f"d{i}", _hrv(i, last_night=55)) for i in range(7)]
    rec = baseline.aggregate_recovery([], sleeps, hrvs)
    assert rec["hrv_overnight"]["avg"] == 55.0
    assert rec["hrv_overnight"]["count"] == 7


def test_aggregate_recovery_handles_none_payloads():
    # Mix of populated and None — common when a day's endpoint failed.
    daily = [
        ("d1", None),
        ("d2", _user_summary(2, rhr=50)),
        ("d3", _user_summary(3, rhr=52)),
    ]
    rec = baseline.aggregate_recovery(daily, [("d1", None)], [("d1", None)])
    assert rec["resting_hr"]["count"] == 2
    assert rec["sleep_hours"] is None


def test_aggregate_recovery_all_empty():
    rec = baseline.aggregate_recovery([], [], [])
    assert rec["resting_hr"] is None
    assert rec["hrv_overnight"] is None
    assert rec["sleep_hours"] is None


# ---------------------------------------------------------------------------
# fitness_markers
# ---------------------------------------------------------------------------

def test_fitness_markers_picks_latest_per_discipline():
    # Garmin returns newest-first; the first VO2 per type wins.
    acts = [
        _activity(1, "running", 8000, 2400, vo2=54),
        _activity(2, "cycling", 30000, 5400, vo2=48),
        _activity(5, "running", 8000, 2400, vo2=53, training_load=312),
    ]
    fit = baseline.fitness_markers(acts)
    assert fit["vo2_max_running"] == 54
    assert fit["vo2_max_cycling"] == 48


def test_fitness_markers_null_when_missing():
    fit = baseline.fitness_markers([_activity(1, "strength_training", duration_s=3600)])
    assert fit["vo2_max_running"] is None
    assert fit["vo2_max_cycling"] is None
    assert fit["latest_training_load"] is None


def test_fitness_markers_training_load_from_first_with_value():
    acts = [
        _activity(1, "running", 8000, 2400),  # no training load
        _activity(2, "running", 8000, 2400, training_load=298),
    ]
    fit = baseline.fitness_markers(acts)
    assert fit["latest_training_load"] == 298


# ---------------------------------------------------------------------------
# edge_flags
# ---------------------------------------------------------------------------

def test_edge_flag_returning_from_break_when_last_activity_old():
    today = date.today()
    flags = baseline.edge_flags(
        [_activity(70, "running", 5000, 1800)],
        today,
        {"7d": {}, "30d": {}},
    )
    assert flags["returning_from_break"] is True


def test_edge_flag_returning_from_break_false_when_recent():
    today = date.today()
    flags = baseline.edge_flags(
        [_activity(30, "running", 5000, 1800)],
        today,
        {"7d": {}, "30d": {}},
    )
    assert flags["returning_from_break"] is False


def test_edge_flag_returning_from_break_when_no_activities():
    flags = baseline.edge_flags([], date.today(), {"7d": {}, "30d": {}})
    assert flags["returning_from_break"] is True


def test_edge_flag_divergent_windows_rhr_above_threshold():
    flags = baseline.edge_flags(
        [_activity(2, "running", 5000, 1800)],
        date.today(),
        {
            "7d": {"resting_hr": {"avg": 52, "count": 7, "low_confidence": False}},
            "30d": {"resting_hr": {"avg": 47, "count": 28, "low_confidence": False}},
        },
    )
    # |52-47| / 47 ≈ 0.106 → flagged
    assert flags["divergent_windows"]["resting_hr"] is True


def test_edge_flag_divergent_windows_within_threshold():
    flags = baseline.edge_flags(
        [_activity(2, "running", 5000, 1800)],
        date.today(),
        {
            "7d": {"resting_hr": {"avg": 49, "count": 7, "low_confidence": False}},
            "30d": {"resting_hr": {"avg": 48, "count": 28, "low_confidence": False}},
        },
    )
    assert flags["divergent_windows"]["resting_hr"] is False


def test_edge_flag_low_confidence_for_missing_30d_metric():
    flags = baseline.edge_flags(
        [_activity(2, "running", 5000, 1800)],
        date.today(),
        {"7d": {}, "30d": {"resting_hr": None, "hrv_overnight": None}},
    )
    assert flags["low_confidence"]["resting_hr"] is True
    assert flags["low_confidence"]["hrv_overnight"] is True


# ---------------------------------------------------------------------------
# build_baseline (orchestration, pure)
# ---------------------------------------------------------------------------

def test_build_baseline_top_level_structure():
    today = date.today()
    activities = [
        _activity(i + 1, "running", 8000, 2400, vo2=54, device_id=99)
        for i in range(10)
    ]
    daily = [(f"d{i}", _user_summary(i, rhr=50, stress=25, bb_low=20, bb_high=85))
             for i in range(7)]
    sleeps = [(f"d{i}", _sleep(i, sleep_h=7.5, score=80, hrv=60)) for i in range(7)]
    hrvs = [(f"d{i}", _hrv(i, last_night=58)) for i in range(7)]

    out = baseline.build_baseline(today, activities, daily, sleeps, hrvs)

    assert set(out.keys()) >= {
        "generated_at", "device_id", "device_model",
        "activity_windows", "recovery_windows", "fitness", "flags",
    }
    assert set(out["activity_windows"].keys()) == {"7d", "30d", "90d"}
    assert set(out["recovery_windows"].keys()) == {"7d", "30d"}
    assert out["device_id"] == 99
    assert out["device_model"] is None
    assert out["fitness"]["vo2_max_running"] == 54
    assert out["flags"]["returning_from_break"] is False


def test_build_baseline_with_no_activities_flags_returning():
    today = date.today()
    daily = [(f"d{i}", _user_summary(i, rhr=50)) for i in range(7)]
    out = baseline.build_baseline(today, [], daily, [], [])
    assert out["flags"]["returning_from_break"] is True
    assert out["activity_windows"]["90d"]["session_count"] == 0
    assert out["activity_windows"]["90d"]["dominant_type"] is None


# ---------------------------------------------------------------------------
# main() — mocked client, tmp output path
# ---------------------------------------------------------------------------

def _wire_mock_methods(fake):
    """Set __name__ on each MagicMock attribute so _safe_call's logger doesn't crash."""
    for name in ("get_activities", "get_user_summary", "get_sleep_data", "get_hrv_data"):
        getattr(fake, name).__name__ = name


def test_main_writes_pretty_sorted_json(tmp_path, monkeypatch, capsys):
    activities = [_activity(i + 1, "running", 8000, 2400, vo2=54, device_id=99)
                  for i in range(15)]

    fake = MagicMock()
    fake.full_name = "Test User"
    fake.get_activities.return_value = activities
    fake.get_user_summary.return_value = _user_summary(0, rhr=50, stress=25,
                                                       bb_low=20, bb_high=85)
    fake.get_sleep_data.return_value = _sleep(0, sleep_h=7.5, score=80, hrv=60)
    fake.get_hrv_data.return_value = _hrv(0, last_night=58)
    _wire_mock_methods(fake)

    monkeypatch.setattr(baseline, "_load_client", lambda: fake)
    monkeypatch.setattr(baseline, "BASELINE_PATH", tmp_path / "baseline.json")
    monkeypatch.setattr(baseline, "BASELINE_DIR", tmp_path)
    monkeypatch.setattr(baseline, "CALL_PACING_S", 0)

    rc = baseline.main()
    assert rc == 0

    out_path = tmp_path / "baseline.json"
    assert out_path.exists()

    written = json.loads(out_path.read_text())
    assert "generated_at" in written
    assert written["device_id"] == 99
    assert written["fitness"]["vo2_max_running"] == 54

    # Top-level keys must be alphabetized (sort_keys=True).
    raw = out_path.read_text()
    top_keys = [
        line.strip().split('"')[1]
        for line in raw.split("\n")
        if line.startswith('  "') and line.rstrip().endswith(("{", "[", "null,", "null"))
        or (line.startswith('  "') and ':' in line and not line.startswith('    '))
    ]
    # Simpler: just check JSON loads sorted at top level.
    assert list(written.keys()) == sorted(written.keys())

    err = capsys.readouterr().err
    assert "Baseline written" in err
    assert "returning_from_break" in err


def test_main_aborts_when_no_data(tmp_path, monkeypatch, capsys):
    fake = MagicMock()
    fake.full_name = "Empty User"
    fake.get_activities.return_value = []
    fake.get_user_summary.return_value = None
    fake.get_sleep_data.return_value = None
    fake.get_hrv_data.return_value = None
    _wire_mock_methods(fake)

    monkeypatch.setattr(baseline, "_load_client", lambda: fake)
    monkeypatch.setattr(baseline, "BASELINE_PATH", tmp_path / "baseline.json")
    monkeypatch.setattr(baseline, "CALL_PACING_S", 0)

    rc = baseline.main()
    assert rc == 3
    assert not (tmp_path / "baseline.json").exists()
    err = capsys.readouterr().err
    assert "No Garmin data found" in err


def test_main_no_token_returns_clear_error(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(baseline, "TOKEN_DIR", tmp_path / "no-tokens")
    rc = baseline.main()
    assert rc == 2
    err = capsys.readouterr().err
    assert "garmin-mcp-login" in err


# ---------------------------------------------------------------------------
# Real-shape smoke test (skipped on machines without the audit captures)
# ---------------------------------------------------------------------------

PROBE_DIR = Path("/tmp/garmin-probe")


@pytest.mark.skipif(
    not (PROBE_DIR / "activities.json").exists(),
    reason="no /tmp/garmin-probe captures on this machine",
)
def test_aggregations_against_real_probe_payloads():
    """Smoke test: aggregations don't crash on the real captured shapes."""
    activities = json.loads((PROBE_DIR / "activities.json").read_text())
    user_summary = json.loads((PROBE_DIR / "user_summary_active.json").read_text())
    sleep = json.loads((PROBE_DIR / "sleep_active.json").read_text())
    hrv = json.loads((PROBE_DIR / "hrv_active.json").read_text())

    # Reuse a single payload across the window — fine for shape verification.
    # Use real ISO date strings so the build_baseline window filter accepts them.
    today = date.today()
    iso_dates = [(today - timedelta(days=i)).isoformat() for i in range(7)]
    daily = [(d, user_summary) for d in iso_dates]
    sleeps = [(d, sleep) for d in iso_dates]
    hrvs = [(d, hrv) for d in iso_dates]

    out = baseline.build_baseline(date.today(), activities, daily, sleeps, hrvs)
    assert "activity_windows" in out
    assert "recovery_windows" in out
    # If the field paths are wrong, these would all be None — at least one
    # of the recovery metrics should resolve from real captured data.
    rec = out["recovery_windows"]["7d"]
    assert any(rec[k] is not None for k in rec), \
        f"all recovery metrics None — field-path regression? {rec}"
