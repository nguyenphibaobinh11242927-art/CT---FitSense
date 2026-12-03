"""SCRUM-24/SCRUM-25 regression: streak qualifies by completion or duration."""
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.progress_analytics import compute_streak


TODAY = date(2026, 11, 30)


def record(rate, duration, day=TODAY, status="completed"):
    return {"actual_date": day.isoformat(), "completion_rate": rate,
            "duration_sec": duration, "status": status, "reps": 1}


@pytest.mark.parametrize("rate,duration,expected", [
    (49, 599, 0), (49, 600, 1), (49, 601, 1), (49.99, 1200, 1),
    (0, 3600, 1), (50, 0, 1), (50, 599, 1), (50, 600, 1),
    (51, 30, 1), (100, 0, 1), (None, 600, 1), ("invalid", 600, 0),
    (-1, 600, 0), (101, 600, 0), (float("nan"), 600, 0),
    (float("inf"), 600, 0), (True, 600, 0),
])
def test_scrum24_scrum25_completion_or_duration_gate(rate, duration, expected):
    assert compute_streak([record(rate, duration)], TODAY) == {
        "current_streak_days": expected,
        "longest_streak_days": expected,
        "has_worked_out_today": bool(expected),
    }


def test_scrum24_duration_qualifies_when_rate_is_missing():
    row = {"actual_date": TODAY.isoformat(), "duration_sec": 600,
           "reps": 1, "status": "completed"}
    assert compute_streak([row], TODAY)["has_worked_out_today"] is True


def test_scrum24_duration_does_not_accumulate_into_streak():
    rows = [record(49, 350), record(49, 350)]
    assert compute_streak(rows, TODAY)["current_streak_days"] == 0


def test_scrum24_duration_can_bridge_gap():
    rows = [record(50, 30), record(49, 1200, TODAY - timedelta(days=1)),
            record(50, 30, TODAY - timedelta(days=2))]
    assert compute_streak(rows, TODAY) == {
        "current_streak_days": 3, "longest_streak_days": 3,
        "has_worked_out_today": True,
    }


def test_scrum24_partial_50_counts_once_even_with_short_duration():
    rows = [record(49, 1200), record(50, 10, status="abandoned"),
            record(50, 20)]
    assert compute_streak(rows, TODAY)["current_streak_days"] == 1
    assert compute_streak(rows, TODAY)["longest_streak_days"] == 1


def test_scrum25_zero_reps_and_abandoned_records_never_qualify():
    rows = [
        {**record(50, 600), "reps": 0},
        record(50, 600, TODAY - timedelta(days=1), status="abandoned"),
    ]
    assert compute_streak(rows, TODAY)["current_streak_days"] == 0


@pytest.mark.parametrize("rate,duration,expected", [(49, 599, 0), (49, 600, 1),
                                                      (49.99, 1200, 1),
                                                      (50, 30, 1)])
def test_scrum24_stats_endpoint_duration_gate(monkeypatch, rate, duration, expected):
    # Use the real progress router; isolate history, not the analytics algorithm.
    from backend.routers import progress
    monkeypatch.setattr(progress, "WORKOUT_HISTORY", [record(rate, duration, date.today())])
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
