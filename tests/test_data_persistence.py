"""Comprehensive regression tests for all data-persistence paths across FitSense."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date, timedelta
import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import app
from backend import weekly_action_storage
from backend.routers import auth, capybara, planner, progress, session
from src import capybara_history, profile as profile_mod


def _reset_runtime_state():
    progress.reset_progress_state()
    session.ACTIVE_SESSIONS.clear()
    planner.USER_SCHEDULES.clear()
    planner.USER_WEEK_NUMBERS.clear()
    planner._LOADED_PLAN_WEEKS.clear()
    with auth._SESSION_LOCK:
        auth.SESSION_TOKENS.clear()
        auth.CURRENT_SESSION["user_email"] = None
        auth.CURRENT_SESSION["is_logged_in"] = False


def test_auth_session_persists_across_restart_and_sets_max_age():
    _reset_runtime_state()
    client = TestClient(app)

    reg = client.post("/api/auth/register", json={
        "name": "Session Persister",
        "email": "session.persist@fitsense.vn",
        "password": "Password123",
    })
    assert reg.status_code == 200
    token = reg.json()["session_token"]
    set_cookie = reg.headers.get("set-cookie", "")
    assert "Max-Age=" in set_cookie or "max-age=" in set_cookie.lower()
    assert auth.SESSIONS_FILE.exists()

    # Simulate Uvicorn restart: wipe in-memory SESSION_TOKENS & CURRENT_SESSION
    with auth._SESSION_LOCK:
        auth.SESSION_TOKENS.clear()
        auth.CURRENT_SESSION["user_email"] = None
        auth.CURRENT_SESSION["is_logged_in"] = False

    restarted_client = TestClient(app)
    me = restarted_client.get("/api/auth/me", headers={"X-FitSense-Session": token})
    assert me.status_code == 200
    assert me.json()["is_logged_in"] is True
    assert me.json()["user"]["email"] == "session.persist@fitsense.vn"

    # Logout must remove persisted token so another restart stays logged out
    out = restarted_client.post("/api/auth/logout", headers={"X-FitSense-Session": token})
    assert out.status_code == 200
    with auth._SESSION_LOCK:
        auth.SESSION_TOKENS.clear()
    after_out = TestClient(app).get("/api/auth/me", headers={"X-FitSense-Session": token})
    assert after_out.json()["is_logged_in"] is False


def test_corrupt_users_file_raises_instead_of_wiping_all_users():
    _reset_runtime_state()
    auth.USERS_FILE.parent.mkdir(parents=True, exist_ok=True)
    auth.USERS_FILE.write_text("{corrupt users json", encoding="utf-8")

    client = TestClient(app)
    reg = client.post("/api/auth/register", json={
        "name": "Should Not Wipe",
        "email": "nowipe@fitsense.vn",
        "password": "Password123",
    })
    assert reg.status_code == 500
    assert auth.USERS_FILE.read_text(encoding="utf-8") == "{corrupt users json"


def test_concurrent_registrations_preserve_all_users():
    _reset_runtime_state()

    def register_one(idx: int):
        c = TestClient(app)
        return c.post("/api/auth/register", json={
            "name": f"User {idx}",
            "email": f"concurrent{idx}@fitsense.vn",
            "password": "Password123",
        })

    with ThreadPoolExecutor(max_workers=8) as pool:
        responses = list(pool.map(register_one, range(8)))

    assert all(r.status_code == 200 for r in responses)
    saved = json.loads(auth.USERS_FILE.read_text(encoding="utf-8"))
    for idx in range(8):
        assert f"concurrent{idx}@fitsense.vn" in saved


def test_unauthenticated_requests_cannot_read_or_overwrite_active_user_progress():
    _reset_runtime_state()
    c_auth = TestClient(app)
    c_anon = TestClient(app)

    reg = c_auth.post("/api/auth/register", json={
        "name": "Private Athlete",
        "email": "private.athlete@fitsense.vn",
        "password": "Password123",
    })
    assert reg.status_code == 200
    tok = reg.json()["session_token"]

    start = c_auth.post("/api/session/start", headers={"X-FitSense-Session": tok}, json={
        "exercise_id": "squat", "target_reps": 10, "mode": "manual",
    })
    sid = start.json()["session_id"]
    fin = c_auth.post("/api/session/finish", headers={"X-FitSense-Session": tok}, json={
        "session_id": sid,
        "exercise_id": "squat",
        "completed_reps": 10,
        "duration_seconds": 620,
        "active_seconds": 620,
        "outcome": "completed",
    })
    assert fin.status_code == 200
    wid = fin.json()["record"]["id"]

    # Unauthenticated client must NOT see User A's workout history, evaluations, stats, analytics, or heatmap
    assert c_anon.get("/api/progress/history").json()["count"] == 0
    assert c_anon.get("/api/progress/evaluations").json()["count"] == 0
    assert c_anon.get("/api/progress/stats").json()["total_workouts"] == 0
    assert c_anon.get("/api/progress/analytics").json()["labels"] == []
    assert all(m["recovery_pct"] == 100 for m in c_anon.get("/api/progress/heatmap").json()["muscles"])

    # Unauthenticated evaluation must NOT overwrite Private Athlete's disk progress file
    c_anon.post("/api/progress/evaluate", json={
        "session_id": wid,
        "completion_rate": 50,
        "rpe": 9,
        "auto_apply": False,
    })
    workouts_disk, evals_disk = progress.read_progress_snapshot("private.athlete@fitsense.vn")
    assert len(workouts_disk) == 1
    assert len(evals_disk) == 0


def test_demo_progress_persists_across_switch_and_restart():
    _reset_runtime_state()
    c_demo = TestClient(app)
    c_other = TestClient(app)

    login_demo = c_demo.post("/api/auth/login", json={"email": auth.DEMO_EMAIL, "password": "demo123"})
    assert login_demo.status_code == 200
    tok_demo = login_demo.json()["session_token"]
    initial_count = c_demo.get("/api/progress/history", headers={"X-FitSense-Session": tok_demo}).json()["count"]
    assert initial_count >= 4

    start = c_demo.post("/api/session/start", headers={"X-FitSense-Session": tok_demo}, json={
        "exercise_id": "push_up", "target_reps": 12, "mode": "manual",
    })
    fin = c_demo.post("/api/session/finish", headers={"X-FitSense-Session": tok_demo}, json={
        "session_id": start.json()["session_id"],
        "exercise_id": "push_up",
        "completed_reps": 12,
        "duration_seconds": 300,
        "active_seconds": 300,
        "outcome": "completed",
    })
    assert fin.status_code == 200

    # Switch to another user, simulate restart, and log back into Demo
    c_other.post("/api/auth/register", json={
        "name": "Other User",
        "email": "other.demo.check@fitsense.vn",
        "password": "Password123",
    })
    _reset_runtime_state()

    login_demo_2 = TestClient(app).post("/api/auth/login", json={"email": auth.DEMO_EMAIL, "password": "demo123"})
    tok_demo_2 = login_demo_2.json()["session_token"]
    reloaded = TestClient(app).get("/api/progress/history", headers={"X-FitSense-Session": tok_demo_2}).json()
    assert reloaded["count"] == initial_count + 1


def test_interleaved_finish_and_other_user_history_keeps_each_file_isolated():
    _reset_runtime_state()
    c_a = TestClient(app)
    c_b = TestClient(app)

    tok_a = c_a.post("/api/auth/register", json={
        "name": "Iso A", "email": "iso_a@fitsense.vn", "password": "Password123",
    }).json()["session_token"]
    tok_b = c_b.post("/api/auth/register", json={
        "name": "Iso B", "email": "iso_b@fitsense.vn", "password": "Password123",
    }).json()["session_token"]

    sid_a = c_a.post("/api/session/start", headers={"X-FitSense-Session": tok_a}, json={
        "exercise_id": "squat", "target_reps": 15, "mode": "manual",
    }).json()["session_id"]

    # Switch active global progress to User B right before User A finishes
    assert c_b.get("/api/progress/history", headers={"X-FitSense-Session": tok_b}).json()["count"] == 0
    progress.record_workout(exercise_id="plank", reps=40, duration_sec=120, rpe=5, email="iso_b@fitsense.vn")

    fin_a = c_a.post("/api/session/finish", headers={"X-FitSense-Session": tok_a}, json={
        "session_id": sid_a,
        "exercise_id": "squat",
        "completed_reps": 15,
        "duration_seconds": 300,
        "active_seconds": 300,
        "outcome": "completed",
    })
    assert fin_a.status_code == 200

    w_a, _ = progress.read_progress_snapshot("iso_a@fitsense.vn")
    w_b, _ = progress.read_progress_snapshot("iso_b@fitsense.vn")
    assert [w["exercise_id"] for w in w_a] == ["squat"]
    assert [w["exercise_id"] for w in w_b] == ["plank"]


def test_corrupt_progress_json_is_quarantined_and_ids_never_collide():
    _reset_runtime_state()
    corrupt_email = "corrupt.prog@fitsense.vn"
    p_path = progress._progress_path(corrupt_email)
    p_path.parent.mkdir(parents=True, exist_ok=True)
    p_path.write_text("{corrupt progress json", encoding="utf-8")

    workouts, evals = progress.read_progress_snapshot(corrupt_email)
    assert (workouts, evals) == ([], [])
    backups = list(p_path.parent.glob(f"{p_path.name}.corrupt.*.bak"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{corrupt progress json"

    # Non-colliding IDs when higher numbered record already exists
    progress.load_user_progress_state("idcheck@fitsense.vn")
    r1 = progress.record_workout(exercise_id="squat", reps=10, duration_sec=60, rpe=5, record_id="w-05", email="idcheck@fitsense.vn")
    r2 = progress.record_workout(exercise_id="squat", reps=12, duration_sec=60, rpe=5, email="idcheck@fitsense.vn")
    assert r1["id"] == "w-05"
    assert r2["id"] == "w-06"


def test_auto_applied_baselines_survive_restart_without_double_compounding():
    _reset_runtime_state()
    client = TestClient(app)
    email = "baseline.persist@fitsense.vn"
    tok = client.post("/api/auth/register", json={
        "name": "Baseline User", "email": email, "password": "Password123",
    }).json()["session_token"]

    sid = client.post("/api/session/start", headers={"X-FitSense-Session": tok}, json={
        "exercise_id": "squat", "target_reps": 10, "mode": "manual", "day": "Thứ 2",
    }).json()["session_id"]
    wid = client.post("/api/session/finish", headers={"X-FitSense-Session": tok}, json={
        "session_id": sid,
        "exercise_id": "squat",
        "completed_reps": 10,
        "duration_seconds": 600,
        "active_seconds": 600,
        "outcome": "completed",
    }).json()["record"]["id"]

    # First evaluation: 100% completion & RPE 4 -> overload (+2 reps / +10%)
    eval1 = client.post("/api/progress/evaluate", headers={"X-FitSense-Session": tok}, json={
        "session_id": wid, "completion_rate": 100, "rpe": 4, "auto_apply": True,
    })
    assert eval1.status_code == 200
    sched_after_first = deepcopy(client.get("/api/planner/week", headers={"X-FitSense-Session": tok}).json()["schedule"])

    # Simulate full server restart (clear RAM progress, baselines, and schedules)
    progress.reset_progress_state()
    planner.USER_SCHEDULES.clear()
    planner.USER_WEEK_NUMBERS.clear()

    # Re-evaluate the SAME session after restart with overload -> reps MUST NOT compound a second time!
    eval2 = client.post("/api/progress/evaluate", headers={"X-FitSense-Session": tok}, json={
        "session_id": wid, "completion_rate": 100, "rpe": 4, "auto_apply": True,
    })
    assert eval2.status_code == 200
    sched_after_second = client.get("/api/planner/week", headers={"X-FitSense-Session": tok}).json()["schedule"]
    assert sched_after_second == sched_after_first


def test_active_workout_session_survives_server_restart_on_finish():
    _reset_runtime_state()
    client = TestClient(app)
    email = "session.restart@fitsense.vn"
    tok = client.post("/api/auth/register", json={
        "name": "Workout Survivor", "email": email, "password": "Password123",
    }).json()["session_token"]

    start = client.post("/api/session/start", headers={"X-FitSense-Session": tok}, json={
        "exercise_id": "squat", "target_reps": 10, "mode": "ai", "day": "Thứ 2",
    })
    sid = start.json()["session_id"]

    # Complete 1 AI rep
    for angle in (170.0, 90.0, 170.0):
        res = client.post("/api/session/fsm-rep", headers={"X-FitSense-Session": tok}, json={
            "session_id": sid, "angle": angle, "landmark_type": "knee",
        })
        assert res.status_code == 200
    assert res.json()["rep_count"] == 1

    # Simulate Uvicorn restart mid-workout
    session.ACTIVE_SESSIONS.clear()
    with auth._SESSION_LOCK:
        auth.SESSION_TOKENS.clear()
    progress.reset_progress_state()

    client2 = TestClient(app)
    summary = client2.get(f"/api/session/summary/{sid}", headers={"X-FitSense-Session": tok})
    assert summary.status_code == 200
    assert summary.json()["total_reps"] == 1

    finish = client2.post("/api/session/finish", headers={"X-FitSense-Session": tok}, json={
        "session_id": sid,
        "exercise_id": "squat",
        "duration_seconds": 120,
        "rpe": 6,
        "outcome": "completed",
    })
    assert finish.status_code == 200
    assert finish.json()["record"]["reps"] == 1
    w_disk, _ = progress.read_progress_snapshot(email)
    assert len(w_disk) == 1 and w_disk[0]["reps"] == 1


def test_planner_persists_across_monday_rollover_week_number_and_partial_upload():
    _reset_runtime_state()
    client = TestClient(app)
    email = "planner.persist@fitsense.vn"
    tok = client.post("/api/auth/register", json={
        "name": "Planner User", "email": email, "password": "Password123",
    }).json()["session_token"]
    headers = {"X-FitSense-Session": tok}

    # Edit Thứ 2 and preserve completion metadata
    upd = client.post("/api/planner/update-day", headers=headers, json={
        "day": "Thứ 2",
        "focus": "Focus Bền Bỉ Tuần 1",
        "is_rest": False,
        "exercises": [{"id": "push_up", "name": "Standard Push-up (Hít đất chuẩn)", "sets": 4, "reps": "15", "rest_sec": 45}],
    })
    assert upd.status_code == 200

    # Advance to Week 2, then simulate restart before advancing to Week 3
    w2 = client.post("/api/planner/next-week", headers=headers)
    assert w2.status_code == 200 and w2.json()["week_number"] == 2
    planner.USER_SCHEDULES.clear()
    planner.USER_WEEK_NUMBERS.clear()
    planner._LOADED_PLAN_WEEKS.clear()
    w3 = client.post("/api/planner/next-week", headers=headers)
    assert w3.status_code == 200 and w3.json()["week_number"] == 3

    # Upload partial 2-day JSON -> must normalize to canonical 7 days and survive restart
    partial_json = json.dumps([
        {"day": "Thứ 2", "focus": "Uploaded Monday", "is_rest": False, "exercises": [{"name": "Squat", "sets": 3, "reps": 12}]},
        {"day": "Thứ 4", "focus": "Uploaded Wednesday", "is_rest": False, "exercises": [{"name": "Plank", "sets": 3, "reps": "30s"}]},
    ], ensure_ascii=False)
    up_res = client.post("/api/planner/upload", headers=headers, json={
        "content": partial_json, "filename": "my_plan.json",
    })
    assert up_res.status_code == 200
    assert len(up_res.json()["schedule"]) == 7

    planner.USER_SCHEDULES.clear()
    reloaded = client.get("/api/planner/week", headers=headers)
    assert reloaded.json()["schedule"][0]["focus"] == "Uploaded Monday"

    # Simulate Monday rollover (next week): custom plan carries forward with is_completed reset!
    current_monday = date.today() - timedelta(days=date.today().weekday())
    next_week_day = current_monday + timedelta(days=7)
    # Mark Monday completed in disk file first to verify rollover resets completion flag
    curr_plan = weekly_action_storage.read_plan(email, current_monday)
    curr_plan[0]["is_completed"] = True
    curr_plan[0]["workout_status"] = "completed"
    weekly_action_storage.save_plan(email, curr_plan, current_monday)
    assert weekly_action_storage.read_plan(email, next_week_day) is None

    carried = weekly_action_storage.read_latest_plan(email, next_week_day)
    assert carried is not None
    assert carried[0]["focus"] == "Uploaded Monday"
    assert carried[0]["is_completed"] is False
    assert "workout_status" not in carried[0]
    assert weekly_action_storage.read_latest_week_number(email, next_week_day) == 3

    # Also verify update_single_day preserves day status metadata
    planner.USER_SCHEDULES.clear()
    upd2 = client.post("/api/planner/update-day", headers=headers, json={
        "day": "Thứ 2", "focus": "Updated Focus Keep Status", "is_rest": False,
        "exercises": [{"id": "squat", "name": "Squat", "sets": 3, "reps": "10"}],
    })
    assert upd2.status_code == 200
    assert upd2.json()["day_data"]["is_completed"] is True


def test_profile_update_preserves_omitted_fields_syncs_name_and_recovers_corrupt_json():
    _reset_runtime_state()
    client = TestClient(app)
    email = "google.profile@gmail.com"
    reg = client.post("/api/auth/google/complete-registration", json={
        "name": "Google Athlete",
        "email": email,
        "avatar_url": "https://example.com/avatar.png",
        "gender": "Nữ",
        "environment": "Ngoài trời / Công viên",
        "age": 24,
        "height_cm": 162.0,
        "weight_kg": 54.0,
        "days_per_week": 4,
        "session_duration_minutes": 40,
        "goal": "Sức bền & Tim mạch",
        "fitness_level": "Intermediate (Đã có nền tảng)",
        "restrictions": ["Không có hạn chế nào (Thể trạng hoàn toàn khỏe mạnh)"],
        "equipment": ["Xà đơn gắn cửa"],
    })
    assert reg.status_code == 200
    tok = reg.json()["session_token"]

    # Frontend profile form update without avatar_url / gender / environment
    upd = client.put("/api/profile", headers={"X-FitSense-Session": tok}, json={
        "name": "Renamed Athlete",
        "email": "spoofed@evil.invalid",
        "age": 25,
        "height_cm": 162.0,
        "weight_kg": 53.0,
        "days_per_week": 4,
        "session_duration_minutes": 40,
        "goal": "Sức bền & Tim mạch",
        "fitness_level": "Intermediate (Đã có nền tảng)",
        "restrictions": ["Không có hạn chế nào (Thể trạng hoàn toàn khỏe mạnh)"],
        "equipment": ["Xà đơn gắn cửa"],
    })
    assert upd.status_code == 200
    saved = upd.json()["profile"]
    assert saved["email"] == email
    assert saved["avatar_url"] == "https://example.com/avatar.png"
    assert saved["gender"] == "Nữ"
    assert saved["environment"] == "Ngoài trời / Công viên"

    users = json.loads(auth.USERS_FILE.read_text(encoding="utf-8"))
    assert users[email]["name"] == "Renamed Athlete"

    # Corrupt profile file must NOT crash GET /api/profile with 500
    prof_path = profile_mod.profile_path(email)
    prof_path.write_text("{broken profile json", encoding="utf-8")
    recovered = client.get("/api/profile", headers={"X-FitSense-Session": tok})
    assert recovered.status_code == 200
    assert recovered.json()["email"] == email
    assert len(list(prof_path.parent.glob(f"{prof_path.name}.corrupt.*.bak"))) == 1


def test_capybara_context_uses_content_key_and_concurrent_appends_safe(tmp_path):
    _reset_runtime_state()
    email = "capy.context@fitsense.vn"
    client = TestClient(app)
    tok = client.post("/api/auth/register", json={
        "name": "Capy Context User", "email": email, "password": "Password123",
    }).json()["session_token"]

    capybara_history.append_chat_exchange(
        email,
        "Hôm qua tôi mới tập squat 40 cái",
        {"reply": "Tuyệt vời quá!", "intent": "QA_FITNESS_APP"},
    )
    ctx = capybara._build_chat_user_context(email, date.today())
    assert "Hội thoại gần đây:" in ctx
    assert "Hôm qua tôi mới tập squat 40 cái" in ctx

    # Concurrent append_chat_exchange from multiple threads must not lose any exchange
    chat_dir = tmp_path / "concurrent_chat"

    def append_one(idx: int):
        return capybara_history.append_chat_exchange(
            "thread.chat@fitsense.vn",
            f"Tin nhan so {idx}",
            {"reply": f"Tra loi so {idx}"},
            storage_dir=chat_dir,
        )

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(append_one, range(6)))

    final_hist = capybara_history.load_chat_history("thread.chat@fitsense.vn", storage_dir=chat_dir)
    assert len(final_hist) == 12


def test_frontend_persistence_contracts_for_profile_and_capybara():
    root = Path(__file__).resolve().parents[1] / "frontend" / "js"
    profile_js = (root / "views" / "profile.js").read_text(encoding="utf-8")
    capy_storage_js = (root / "components" / "capybara_storage.js").read_text(encoding="utf-8")
    capy_chat_js = (root / "components" / "capybara_chat.js").read_text(encoding="utf-8")

    # profile.js must preserve gender, environment, avatar_url, and unknown saved equipment/restrictions
    assert "this.profileData?.gender" in profile_js
    assert "this.profileData?.environment" in profile_js
    assert "this.profileData?.avatar_url" in profile_js

    # capybara_storage & capybara_chat must track offline dirty flag and reconcile server-empty clears
    assert "isLocalDirty" in capy_storage_js
    assert "setLocalDirty" in capy_storage_js
    assert "isLocalDirty(" in capy_chat_js
    assert "setLocalDirty(" in capy_chat_js
    assert "removeLocalHistory(" in capy_chat_js


def test_fsm_rep_persists_via_background_task_without_blocking_response():
    import asyncio
    from fastapi import BackgroundTasks
    from backend.schemas import FSMRepRequest

    _reset_runtime_state()
    session._PERSISTED_SESSION_SEQ.clear()
    client = TestClient(app)
    email = "nonblocking.rep@fitsense.vn"
    tok = client.post("/api/auth/register", json={
        "name": "Fast Rep User", "email": email, "password": "Password123",
    }).json()["session_token"]

    sid = client.post("/api/session/start", headers={"X-FitSense-Session": tok}, json={
        "exercise_id": "squat", "target_reps": 10, "mode": "ai", "day": "Thứ 2",
    }).json()["session_id"]

    # Reach down state synchronously via TestClient
    for idx, angle in enumerate((170.0, 88.0), start=1):
        r = client.post("/api/session/fsm-rep", headers={"X-FitSense-Session": tok}, json={
            "session_id": sid, "angle": angle, "landmark_type": "knee", "frame_id": idx,
        })
        assert r.status_code == 200
        assert r.json()["rep_incremented"] is False

    # Completing the rep schedules disk persistence onto BackgroundTasks instead of calling fsync inline
    bg = BackgroundTasks()
    res = asyncio.run(
        session.process_frame_angle(
            FSMRepRequest(session_id=sid, angle=170.0, landmark_type="knee", frame_id=3),
            background_tasks=bg,
            request=None,
        )
    )
    assert res["rep_incremented"] is True
    assert res["rep_count"] == 1
    assert len(bg.tasks) == 1

    # Response has already returned with rep_count=1 while disk still holds 0 until background task runs
    pre_flush_data = json.loads(session.ACTIVE_SESSIONS_FILE.read_text(encoding="utf-8"))
    assert pre_flush_data[sid]["fsm_rep_count"] == 0

    # Running the scheduled background task persists rep_count=1 to disk cleanly
    asyncio.run(bg())
    disk_data = json.loads(session.ACTIVE_SESSIONS_FILE.read_text(encoding="utf-8"))
    assert disk_data[sid]["fsm_rep_count"] == 1

    # Also verify immutable Cache-Control header on versioned MP3 voice bundle
    mp3_resp = client.get("/assets/webcam/voice/vi-mai-anh.mp3?v=mai-anh-2")
    assert mp3_resp.status_code == 200
    assert "immutable" in mp3_resp.headers.get("cache-control", "")


def test_stale_background_session_snapshot_never_overwrites_newer_rep_count():
    _reset_runtime_state()
    session._PERSISTED_SESSION_SEQ.clear()
    client = TestClient(app)
    sid = client.post("/api/session/start", json={
        "exercise_id": "squat", "target_reps": 10, "mode": "ai",
    }).json()["session_id"]

    sess = session.ACTIVE_SESSIONS[sid]
    sess["fsm"].rep_count = 2
    snap2 = session._serialize_session(sess)
    session._write_session_snapshot(snap2, seq=2)

    sess["fsm"].rep_count = 1
    snap1 = session._serialize_session(sess)
    session._write_session_snapshot(snap1, seq=1)

    disk_data = json.loads(session.ACTIVE_SESSIONS_FILE.read_text(encoding="utf-8"))
    assert disk_data[sid]["fsm_rep_count"] == 2
