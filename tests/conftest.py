"""
Shared fixtures: fake Garmin API payloads + a mocked Garmin client.

The fixtures here are best-guess shapes built from `python-garminconnect`'s
docs and example.py. Real responses may differ — that's exactly what the
audit will catch when we run against a live account.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest


@pytest.fixture
def anyio_backend():
    """anyio's pytest plugin needs to know which backend to drive tests on."""
    return "asyncio"


# ---------------------------------------------------------------------------
# Sample API payloads. Field names come from the formatters; if a field is
# wrong in the real API, the formatter renders "—" silently — these fixtures
# WON'T catch that, only a live call will.
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_activity():
    return {
        "activityId": 1234567890,
        "activityName": "Morning run",
        "activityType": {"typeKey": "running"},
        "startTimeLocal": "2026-05-09 07:30:00",
        "distance": 8543.2,        # meters
        "duration": 2710.0,        # seconds (~45 min)
        "averageHR": 152,
        "maxHR": 178,
        "calories": 612,
        "aerobicTrainingEffect": 3.4,
        "anaerobicTrainingEffect": 1.1,
    }


@pytest.fixture
def sample_sleep():
    return {
        "dailySleepDTO": {
            "calendarDate": "2026-05-10",
            "sleepTimeSeconds": 27000,    # 7h 30m
            "deepSleepSeconds": 5400,
            "lightSleepSeconds": 14400,
            "remSleepSeconds": 6300,
            "awakeSleepSeconds": 900,
            "avgOvernightHrv": 48.2,
            "sleepScores": {
                "overall": {"value": 82, "qualifierKey": "GOOD"},
            },
        }
    }


@pytest.fixture
def sample_user_summary():
    # NOTE: includes the bodyBattery* keys the formatter expects.
    # Real user_summary may not have these — flagged in audit.
    return {
        "calendarDate": "2026-05-10",
        "totalSteps": 9421,
        "restingHeartRate": 52,
        "averageStressLevel": 28,
        "bodyBatteryChargedValue": 71,
        "bodyBatteryDrainedValue": 45,
        "bodyBatteryHighestValue": 88,
        "bodyBatteryLowestValue": 17,
        "activeKilocalories": 487,
    }


@pytest.fixture
def sample_hrv():
    return {
        "userProfilePk": 12345,
        "startTimestampLocal": "2026-05-10T00:30:00.0",
        "hrvSummary": {
            "weeklyAvg": 52,
            "lastNightAvg": 48,
            "status": "BALANCED",
            "baseline": {
                "lowUpper": 38,
                "balancedLow": 42,
                "balancedUpper": 60,
                "markerValue": 51,
            },
        },
    }


@pytest.fixture
def sample_training_readiness():
    # Field names verified against live FR955 response (see /tmp/garmin-probe/
    # training_readiness_active.json). Returned as a list, most-recent first.
    return [{
        "score": 72,
        "level": "MODERATE",
        "feedbackLong": "Recovery is on track but acute load is elevated.",
        "feedbackShort": "Solid",
        "sleepScore": 82,
        "sleepScoreFactorPercent": 75,
        "sleepHistoryFactorPercent": 80,
        "recoveryTime": 14,
        "recoveryTimeFactorPercent": 90,
        "hrvWeeklyAverage": 52,
        "hrvFactorPercent": 88,
        "hrvFactorFeedback": "GOOD",
        "stressHistoryFactorPercent": 87,
        "acuteLoad": 312,
        "acwrFactorPercent": 100,
    }]


# ---------------------------------------------------------------------------
# Mock Garmin client wired to the fixtures above.
# ---------------------------------------------------------------------------

@pytest.fixture
def fake_garmin(
    sample_activity,
    sample_sleep,
    sample_user_summary,
    sample_hrv,
    sample_training_readiness,
):
    client = MagicMock()
    client.full_name = "Test User"

    # _safe_call() in server.py logs `fn.__name__` on error. Real bound methods
    # have __name__; bare MagicMocks do not, so we set it explicitly.
    methods = {
        "get_activities": [sample_activity],
        "get_activities_by_date": [sample_activity],
        "get_sleep_data": sample_sleep,
        "get_user_summary": sample_user_summary,
        "get_hrv_data": sample_hrv,
        "get_training_readiness": sample_training_readiness,
    }
    for name, return_value in methods.items():
        method = getattr(client, name)
        method.return_value = return_value
        method.__name__ = name
    return client


@pytest.fixture
def server_with_fake_client(fake_garmin):
    """Import `server`, swap in the fake client, yield the FastMCP instance."""
    import server as srv

    original = srv._client
    srv._client = fake_garmin
    try:
        yield srv
    finally:
        srv._client = original
