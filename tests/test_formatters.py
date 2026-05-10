"""Pure-unit tests for the formatters layer."""

from __future__ import annotations

import formatters


def test_fmt_seconds_handles_none():
    assert formatters._fmt_seconds(None) == "—"


def test_fmt_seconds_drops_zero_parts():
    # Impl skips zero-valued h and m; only emits seconds if nothing else was added.
    assert formatters._fmt_seconds(3600) == "1h"
    assert formatters._fmt_seconds(60) == "1m"
    assert formatters._fmt_seconds(45) == "45s"
    assert formatters._fmt_seconds(0) == "0s"
    assert formatters._fmt_seconds(3725) == "1h 2m 5s"


def test_fmt_pace_running():
    # 1km in 5:00
    assert formatters._fmt_pace(1000, 300) == "5:00/km"
    # 5km in 25 minutes → 5:00/km
    assert formatters._fmt_pace(5000, 1500) == "5:00/km"


def test_fmt_pace_rejects_short_distance():
    assert formatters._fmt_pace(50, 300) == "—"
    assert formatters._fmt_pace(None, 300) == "—"
    assert formatters._fmt_pace(1000, None) == "—"


def test_format_activity_summary_running(sample_activity):
    out = formatters.format_activity_summary(sample_activity)
    assert "Morning run" in out
    assert "running" in out
    assert "8.54 km" in out
    assert "/km" in out      # pace shown for runs
    assert "152" in out      # avg HR
    assert "Training Effect" in out


def test_format_activity_summary_no_pace_for_non_run(sample_activity):
    sample_activity["activityType"]["typeKey"] = "cycling"
    out = formatters.format_activity_summary(sample_activity)
    assert "/km" not in out


def test_format_activity_list_empty():
    assert formatters.format_activity_list([]) == "No activities found."


def test_format_sleep(sample_sleep):
    out = formatters.format_sleep(sample_sleep)
    assert "2026-05-10" in out
    assert "82" in out                # score
    assert "GOOD" in out
    assert "48.2 ms" in out           # HRV


def test_format_daily_stats(sample_user_summary):
    out = formatters.format_daily_stats(sample_user_summary)
    assert "9421" in out
    assert "52 bpm" in out
    assert "Body Battery" in out


def test_format_hrv_header_uses_date_only(sample_hrv):
    """Header should show YYYY-MM-DD from startTimestampLocal, not the full ts."""
    out = formatters.format_hrv(sample_hrv)
    assert "**HRV on 2026-05-10**" in out


def test_format_hrv_header_falls_back_when_no_timestamp(sample_hrv):
    sample_hrv["startTimestampLocal"] = None
    out = formatters.format_hrv(sample_hrv)
    assert "**HRV on ?**" in out


def test_format_training_readiness(sample_training_readiness):
    out = formatters.format_training_readiness(sample_training_readiness)
    assert "72/100" in out
    assert "MODERATE" in out
    assert "Recovery is on track" in out


def test_format_training_readiness_renders_real_factor_names(sample_training_readiness):
    """Regression for audit #5 — 3 of 7 factor names were wrong."""
    out = formatters.format_training_readiness(sample_training_readiness)
    # Now using real field names: previously these would silently be missing.
    assert "sleepHistoryFactorPercent: 80" in out
    assert "stressHistoryFactorPercent: 87" in out
    assert "hrvFactorPercent: 88" in out
    # And the wrong names should NOT be in the output.
    assert "sleepHistory:" not in out  # bare name (with colon to disambiguate)
    assert "stressHistory:" not in out
    assert "hrvStatus" not in out


def test_format_training_readiness_empty():
    assert formatters.format_training_readiness([]) == "No training readiness data."
