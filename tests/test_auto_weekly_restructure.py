"""Tests for automatic Monday week rollover and data-driven AI weekly restructuring."""

from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from backend.main import app
from backend import weekly_action_storage
from backend.routers import auth, exercises, planner, progress
import src.profile as profile_mod


def _reset_state():
    progress.reset_progress_state()
    planner.USER_SCHEDULES.clear()
    planner.USER_WEEK_NUMBERS.clear()
    planner._LOADED_PLAN_WEEKS.clear()
    with auth._SESSION_LOCK:
        auth.SESSION_TOKENS.clear()
        auth.CURRENT_SESSION["user_email"] = None
        auth.CURRENT_SESSION["is_logged_in"] = False


def test_auto_monday_rollover_is_idempotent_and_triggers_for_trained_default_users(monkeypatch):
    _reset_state()
    week1_day = date(2026, 12, 10)  # Thursday
    monday_w2 = date(2026, 12, 14)  # Next Monday
    tuesday_w2 = date(2026, 12, 15)

    client = TestClient(app)
    email = "auto.rollover@fitsense.vn"
    tok = client.post("/api/auth/register", json={
        "name": "Rollover User", "email": email, "password": "Password123",
    }).json()["session_token"]
    headers = {"X-FitSense-Session": tok}

    # Edit Week 1 under week1_day
    monkeypatch.setattr(planner, "_today", lambda: week1_day)
    upd = client.post("/api/planner/update-day", headers=headers, json={
        "day": "Thứ 2",
        "focus": "Thân trên: Ngực & Tay sau (Push Focus)",
        "is_rest": False,
        "exercises": [{"id": "push_up", "name": "Standard Push-up", "sets": 3, "reps": 10, "rest_sec": 60, "primary_muscle": "Ngực"}],
    })
    assert upd.status_code == 200
    assert client.get("/api/planner/week", headers=headers).json()["week_number"] == 1

    # Simulate opening app on next Monday -> automatically rolls over to Week 2 and persists
    monkeypatch.setattr(planner, "_today", lambda: monday_w2)
    w2_res = client.get("/api/planner/week", headers=headers)
    assert w2_res.status_code == 200
    w2_data = w2_res.json()
    assert w2_data["week_number"] == 2
    assert w2_data["week_restructure_summary"] is not None
    assert weekly_action_storage.read_plan(email, monday_w2) is not None
    assert weekly_action_storage.read_week_number(email, monday_w2) == 2

    # Subsequent requests in the same week (and after RAM cache clear) must NOT double-advance
    planner.USER_SCHEDULES.clear()
    planner.USER_WEEK_NUMBERS.clear()
    planner._LOADED_PLAN_WEEKS.clear()
    monkeypatch.setattr(planner, "_today", lambda: tuesday_w2)
    tue_data = client.get("/api/planner/week", headers=headers).json()
    assert tue_data["week_number"] == 2

    # User who never saved a custom plan file, only logged a workout in Week 1, also rolls over on Monday
    email2 = "default.trained@fitsense.vn"
    tok2 = client.post("/api/auth/register", json={
        "name": "Default Trained", "email": email2, "password": "Password123",
    }).json()["session_token"]
    progress.ensure_user_progress_loaded(email2)
    with progress._PROGRESS_LOCK:
        progress.WORKOUT_HISTORY.insert(0, {
            "id": "w-prev-1",
            "exercise_id": "squat",
            "actual_date": "2026-12-11",
            "completed_at": "2026-12-11T18:00:00",
            "reps": 24,
            "duration_sec": 600,
            "completion_rate": 100.0,
            "rpe": 5,
            "status": "completed",
        })
        progress._persist_user_progress(email2, allow_current=False)
    monkeypatch.setattr(planner, "_today", lambda: monday_w2)
    w2_default = client.get("/api/planner/week", headers={"X-FitSense-Session": tok2}).json()
    assert w2_default["week_number"] == 2


def test_data_driven_deload_and_easier_variant_swap_on_high_fatigue(monkeypatch):
    _reset_state()
    week1_day = date(2026, 12, 10)
    monday_w2 = date(2026, 12, 14)

    client = TestClient(app)
    email = "fatigue.deload@fitsense.vn"
    tok = client.post("/api/auth/register", json={
        "name": "Fatigue User", "email": email, "password": "Password123",
    }).json()["session_token"]
    headers = {"X-FitSense-Session": tok}

    monkeypatch.setattr(planner, "_today", lambda: week1_day)
    client.post("/api/planner/update-day", headers=headers, json={
        "day": "Thứ 2",
        "focus": "Thân trên: Ngực & Tay sau (Push Focus)",
        "is_rest": False,
        "exercises": [
            {"id": "push_up", "name": "Standard Push-up", "sets": 3, "reps": 20, "rest_sec": 60, "primary_muscle": "Ngực", "difficulty": "Intermediate"},
            {"id": "plank", "name": "Plank Tĩnh", "sets": 3, "reps": "40s", "rest_sec": 45, "primary_muscle": "Bụng / core", "difficulty": "Beginner"},
        ],
    })

    # Record low-completion, high-RPE, intense-DOMS week-1 data + RPE 9 on push_up
    progress.ensure_user_progress_loaded(email)
    with progress._PROGRESS_LOCK:
        progress.WORKOUT_HISTORY[:] = [{
            "id": "w-fat-1",
            "exercise_id": "push_up",
            "actual_date": "2026-12-10",
            "completed_at": "2026-12-10T18:00:00",
            "reps": 24,
            "duration_sec": 420,
            "completion_rate": 58.0,
            "rpe": 9,
            "status": "completed",
            "exercises": [{"id": "push_up", "name": "Standard Push-up", "reps": 24, "completion_rate": 58.0, "rpe": 9}],
        }]
        progress.EVALUATION_HISTORY[:] = [{
            "id": "eval-fat-1",
            "session_id": "w-fat-1",
            "scope": "exercise",
            "exercise_id": "push_up",
            "completion_rate": 58.0,
            "rpe": 9,
            "doms_severity": "intense",
            "satisfaction": "unsatisfied",
            "soreness": ["Cơ ngực (Chest)"],
            "evaluated_at": "2026-12-10T18:10:00",
        }]
        progress._persist_user_progress(email, allow_current=False)

    monkeypatch.setattr(planner, "_today", lambda: monday_w2)
    res = client.get("/api/planner/week", headers=headers).json()
    assert res["week_number"] == 2
    summary = res["week_restructure_summary"]
    assert summary["strategy"] == "deload"
    assert summary["swapped_exercises"], "Expected push_up (RPE 9) to swap to an easier compatible variant"

    # Find Push day in Week 2 (after Split Rotation + fatigue avoidance)
    all_exs = [ex for d in res["schedule"] for ex in d.get("exercises", [])]
    plank_ex = next(ex for ex in all_exs if "plank" in str(ex.get("id") or ex.get("name")).lower())
    # Beginner plank should be deloaded (~34s) and rest increased (+15s -> 60s)
    assert plank_ex["rest_sec"] == 75 or plank_ex["rest_sec"] == 60
    assert "deload" in summary["volume_note"].lower() or "giảm tải" in summary["volume_note"].lower()
    assert any(ch in res["schedule"][0]["ai_reason"] for ch in ("Tuần 2", "giảm tải", "Deload", "phục hồi"))


def test_data_driven_progressive_overload_on_mastery(monkeypatch):
    _reset_state()
    week1_day = date(2026, 12, 10)
    monday_w2 = date(2026, 12, 14)

    client = TestClient(app)
    email = "overload.pro@fitsense.vn"
    tok = client.post("/api/auth/register", json={
        "name": "Overload User", "email": email, "password": "Password123",
    }).json()["session_token"]
    headers = {"X-FitSense-Session": tok}

    monkeypatch.setattr(planner, "_today", lambda: week1_day)
    client.post("/api/planner/update-day", headers=headers, json={
        "day": "Thứ 2",
        "focus": "Thân trên: Ngực & Tay sau (Push Focus)",
        "is_rest": False,
        "exercises": [{"id": "push_up", "name": "Standard Push-up", "sets": 3, "reps": 10, "rest_sec": 60, "primary_muscle": "Ngực"}],
    })

    progress.ensure_user_progress_loaded(email)
    with progress._PROGRESS_LOCK:
        progress.WORKOUT_HISTORY[:] = [
            {
                "id": "w-ov-1", "exercise_id": "push_up", "actual_date": "2026-12-08",
                "completed_at": "2026-12-08T18:00:00", "reps": 30, "duration_sec": 600,
                "completion_rate": 100.0, "rpe": 5, "status": "completed",
            },
            {
                "id": "w-ov-2", "exercise_id": "squat", "actual_date": "2026-12-10",
                "completed_at": "2026-12-10T18:00:00", "reps": 36, "duration_sec": 650,
                "completion_rate": 100.0, "rpe": 5, "status": "completed",
            },
        ]
        progress._persist_user_progress(email, allow_current=False)

    monkeypatch.setattr(planner, "_today", lambda: monday_w2)
    res = client.get("/api/planner/week", headers=headers).json()
    assert res["week_number"] == 2
    assert res["week_restructure_summary"]["strategy"] == "overload"
    push_ex = next(
        ex for d in res["schedule"] for ex in d.get("exercises", [])
        if ex.get("id") == "push_up"
    )
    assert int(push_ex["reps"]) > 10


def test_sunday_fatigue_rotates_fatigued_muscles_out_of_monday_and_applies_injuries(monkeypatch):
    _reset_state()
    sunday_w2 = date(2026, 12, 13)  # Week 2 Sunday
    monday_w3 = date(2026, 12, 14)  # Odd Week 3 Monday (normal Split Rotation would put Push on Monday!)

    client = TestClient(app)
    email = "sunday.fatigue@fitsense.vn"
    tok = client.post("/api/auth/register", json={
        "name": "Sunday Trainer", "email": email, "password": "Password123",
    }).json()["session_token"]
    headers = {"X-FitSense-Session": tok}

    # Add knee injury restriction to profile
    client.put("/api/profile", headers=headers, json={
        "name": "Sunday Trainer",
        "email": email,
        "restrictions": ["Khớp gối yếu (Tránh Squat quá sâu, Jumping)"],
        "equipment": ["Không có dụng cụ (Chỉ tập Bodyweight)"],
    })

    # Seed Week 2 plan & mark week_number = 2 on sunday_w2
    monkeypatch.setattr(planner, "_today", lambda: sunday_w2)
    client.post("/api/planner/reset", headers=headers)
    weekly_action_storage.save_week_number(email, 2, sunday_w2)
    planner.USER_WEEK_NUMBERS[email] = 2

    # Heavy Chest/Triceps workout right on Sunday evening (still fatigued Monday morning!)
    progress.ensure_user_progress_loaded(email)
    with progress._PROGRESS_LOCK:
        progress.WORKOUT_HISTORY[:] = [{
            "id": "w-sun-1",
            "exercise_id": "push_up",
            "actual_date": "2026-12-13",
            "completed_at": "2026-12-13T20:00:00",
            "reps": 45,
            "duration_sec": 700,
            "completion_rate": 95.0,
            "rpe": 8,
            "status": "completed",
            "exercises": [{"id": "push_up", "name": "Standard Push-up", "reps": 45, "completion_rate": 95.0, "rpe": 8}],
        }]
        progress._persist_user_progress(email, allow_current=False)

    # Monday Week 3 rollover: must avoid Push/Chest on Monday AND avoid knee-unsafe squat
    monkeypatch.setattr(planner, "_today", lambda: monday_w3)
    res = client.get("/api/planner/week", headers=headers).json()
    assert res["week_number"] == 3
    summary = res["week_restructure_summary"]
    assert summary["fatigued_muscles_avoided"], "Expected Chest/Triceps fatigue from Sunday to be avoided on Monday"

    monday_focus = res["schedule"][0]["focus"].lower()
    assert "ngực" not in monday_focus and "push" not in monday_focus
    all_ids = [ex.get("id") for d in res["schedule"] for ex in d.get("exercises", [])]
    assert "squat" not in all_ids


def test_planner_ui_removes_next_week_button_and_renders_auto_banner():
    planner_js = (Path(__file__).resolve().parents[1] / "frontend" / "js" / "views" / "planner.js").read_text(encoding="utf-8")
    assert "btn-next-week" not in planner_js
    assert "Sang tuần mới" not in planner_js
    assert "week_restructure_summary" in planner_js
    assert "planner-auto-restructure-banner" in planner_js
