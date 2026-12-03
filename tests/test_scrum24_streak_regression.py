"""SCRUM-24 regression: streak qualifies at >=50% completion or >10 minutes."""
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.progress_analytics import compute_streak


TODAY = date(2026, 11, 30)


def record(rate, active_seconds, day=TODAY, status="completed"):
    return {"actual_date": day.isoformat(), "completion_rate": rate,
            "active_seconds": active_seconds, "status": status}


@pytest.mark.parametrize("rate,active_seconds,expected", [
    (49, 599, 0), (49, 600, 0), (49, 601, 1), (49.99, 1200, 1),
    (0, 3600, 1), (50, 0, 1), (50, 599, 1), (50, 600, 1),
    (51, 30, 1), (100, 0, 1), (None, 600, 0), ("invalid", 600, 0),
    (-1, 600, 0), (101, 600, 0), (float("nan"), 600, 0),
    (float("inf"), 600, 0), (True, 600, 0), (None, 601, 1),
    ("invalid", 1200, 1), (49, float("inf"), 0), (49, True, 0),
])
def test_streak_qualifies_at_completion_or_active_time_threshold(rate, active_seconds, expected):
    assert compute_streak([record(rate, active_seconds)], TODAY) == {
        "current_streak_days": expected,
        "longest_streak_days": expected,
        "has_worked_out_today": bool(expected),
    }


def test_duration_over_ten_minutes_qualifies_without_completion_rate():
    row = {"actual_date": TODAY.isoformat(), "active_seconds": 1200}
    assert compute_streak([row], TODAY)["has_worked_out_today"] is True


def test_separate_short_active_durations_do_not_accumulate_into_streak():
    rows = [record(49, 350), record(49, 350)]
    assert compute_streak(rows, TODAY)["current_streak_days"] == 0


def test_active_time_threshold_qualifies_a_day_in_a_streak():
    rows = [record(50, 30), record(49, 1200, TODAY - timedelta(days=1)),
            record(50, 30, TODAY - timedelta(days=2))]
    assert compute_streak(rows, TODAY) == {
        "current_streak_days": 3, "longest_streak_days": 3,
        "has_worked_out_today": True,
    }


def test_multiple_qualifying_records_on_one_day_count_once():
    rows = [record(49, 1200), record(50, 10, status="abandoned"),
            record(50, 20)]
    assert compute_streak(rows, TODAY)["current_streak_days"] == 1
    assert compute_streak(rows, TODAY)["longest_streak_days"] == 1


@pytest.mark.parametrize("rate,active_seconds,expected", [(49, 600, 0),
                                                      (49, 601, 1),
                                                      (49.99, 1200, 1),
                                                      (50, 30, 1)])
def test_stats_endpoint_uses_completion_or_active_time_gate(monkeypatch, rate, active_seconds, expected):
    # Use the real progress router; isolate history, not the analytics algorithm.
    from backend.routers import progress
    monkeypatch.setattr(progress, "WORKOUT_HISTORY", [record(rate, active_seconds, date.today())])
    monkeypatch.setattr(progress, "HAS_WORKED_OUT_TODAY", True)
    app = FastAPI()
    app.include_router(progress.router)
    with TestClient(app) as client:
        response = client.get("/api/progress/stats")
    assert response.status_code == 200
    result = response.json()
    assert result["current_streak_days"] == expected
    assert result["longest_streak_days"] == expected
    assert result["has_worked_out_today"] is bool(expected)
