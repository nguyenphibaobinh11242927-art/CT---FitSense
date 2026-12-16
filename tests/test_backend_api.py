"""Comprehensive Unit Tests for FitSense REST API (FastAPI Backend)."""

import unittest
import json
from datetime import date, timedelta
from pathlib import Path
import tempfile
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend.main import app
from backend.routers import auth, planner, progress, session
import backend.weekly_action_storage as weekly_action_storage
import src.profile as profile_mod
from src.local_ai import LocalAIServiceError


class TestBackendAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp_dir = tempfile.TemporaryDirectory()
        tmp_root = Path(cls._tmp_dir.name)
        cls._class_patchers = [
            patch.object(auth, "USERS_FILE", tmp_root / "users.json"),
            patch.object(auth, "OAUTH_CONFIG_FILE", tmp_root / "oauth_config.json"),
            patch.object(profile_mod, "PROFILE_DIR", tmp_root / "profiles"),
            patch.object(weekly_action_storage, "STORE", tmp_root / "api_weekly_plans"),
            patch.object(progress, "PROGRESS_STORE", tmp_root / "api_progress"),
        ]
        for patcher in cls._class_patchers:
            patcher.start()
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        for patcher in reversed(getattr(cls, "_class_patchers", [])):
            patcher.stop()
        if hasattr(cls, "_tmp_dir"):
            cls._tmp_dir.cleanup()

    def test_health_check(self):
        res = self.client.get("/api/health")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["status"], "online")
        self.assertIn("FitSense", data["platform"])

    def test_mjs_assets_are_served_as_javascript_modules(self):
        for path in ("/assets/webcam/voice_coach.mjs", "/js/camera_position.mjs"):
            with self.subTest(path=path):
                res = self.client.get(path)
                self.assertEqual(res.status_code, 200)
                self.assertIn("javascript", res.headers.get("content-type", ""))

    def test_pose_worker_is_served_as_a_versioned_javascript_asset(self):
        response = self.client.get("/js/workers/pose_landmarker.worker.js?v=3.0.1")
        self.assertEqual(response.status_code, 200)
        self.assertIn(
            response.headers.get("content-type", "").split(";", 1)[0],
            ("application/javascript", "text/javascript"),
        )
        self.assertEqual(
            response.headers.get("cache-control"),
            "public, max-age=31536000, immutable",
        )

    def test_only_versioned_static_assets_receive_immutable_cache_headers(self):
        versioned_asset = self.client.get("/js/app.js?v=3.0.0")
        unversioned_asset = self.client.get("/js/app.js")
        api_response = self.client.get("/api/health")

        self.assertEqual(
            versioned_asset.headers.get("cache-control"),
            "public, max-age=31536000, immutable",
        )
        self.assertEqual(
            unversioned_asset.headers.get("cache-control"),
            "no-cache, no-store, must-revalidate",
        )
        self.assertEqual(
            api_response.headers.get("cache-control"),
            "no-cache, no-store, must-revalidate",
        )

    def test_auth_me_and_login(self):
        import tempfile
        import uuid
        from pathlib import Path
        import src.profile as profile_mod

        unique_email = f"user_{uuid.uuid4().hex[:8]}@fitsense.vn"

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_root = Path(tmpdir)
            with (
                patch.object(auth, "USERS_FILE", tmp_root / "users.json"),
                patch.object(profile_mod, "PROFILE_DIR", tmp_root / "profiles"),
            ):
                # Initial state: not logged in (no demo user pre-created)
                self.client.post("/api/auth/logout")
                res = self.client.get("/api/auth/me")
                self.assertEqual(res.status_code, 200)
                data = res.json()
                self.assertFalse(data["is_logged_in"])
                self.assertIsNone(data["user"])

                # Register a new user
                reg_payload = {
                    "name": "Vận Động Viên Mới",
                    "email": unique_email,
                    "password": "Password123",
                    "height_cm": 172.0,
                    "weight_kg": 66.0,
                }
                res_reg = self.client.post("/api/auth/register", json=reg_payload)
                self.assertEqual(res_reg.status_code, 200)
                self.assertTrue(res_reg.json()["success"])

                # Me check after register
                res_me = self.client.get("/api/auth/me")
                self.assertTrue(res_me.json()["is_logged_in"])
                self.assertEqual(res_me.json()["user"]["email"], unique_email)

                # Login existing user
                res_login = self.client.post("/api/auth/login", json={"email": unique_email, "password": "Password123"})
                self.assertEqual(res_login.status_code, 200)
                self.assertTrue(res_login.json()["success"])

                # Test Auth Config
                res_cfg = self.client.get("/api/auth/config")
                self.assertEqual(res_cfg.status_code, 200)
                self.assertIn("google_client_id", res_cfg.json())

                # Test Google Auth - existing user
                res_g_exist = self.client.post("/api/auth/google", json={"email": unique_email, "name": "Google User"})
                self.assertEqual(res_g_exist.status_code, 200)
                self.assertFalse(res_g_exist.json()["is_new_user"])

                # Test Google Auth - brand new user
                new_g_email = f"googler_{uuid.uuid4().hex[:8]}@gmail.com"
                res_g_new = self.client.post("/api/auth/google", json={"email": new_g_email, "name": "Google Newbie"})
                self.assertEqual(res_g_new.status_code, 200)
                self.assertTrue(res_g_new.json()["is_new_user"])
                self.assertIn("google_data", res_g_new.json())

                # Complete Google registration onboarding
                res_g_complete = self.client.post("/api/auth/google/complete-registration", json={
                    "email": new_g_email,
                    "name": "Google Newbie",
                    "height_cm": 175.0,
                    "weight_kg": 68.0,
                    "age": 23,
                    "gender": "Nam",
                    "goal": "Tăng cơ & Sức mạnh",
                    "fitness_level": "Beginner (Người mới bắt đầu)",
                    "environment": "Tại nhà (Home Workout)",
                    "restrictions": ["Không có hạn chế nào (Thể trạng hoàn toàn khỏe mạnh)"],
                    "equipment": ["Không có dụng cụ (Chỉ tập Bodyweight)"],
                })
                self.assertEqual(res_g_complete.status_code, 200)
                self.assertTrue(res_g_complete.json()["success"])

                # Logout
                res_logout = self.client.post("/api/auth/logout")
                self.assertEqual(res_logout.status_code, 200)
                self.assertTrue(res_logout.json()["success"])

    def test_profile_bmi_calculation(self):
        res = self.client.post("/api/profile/bmi", json={"weight_kg": 65.0, "height_cm": 170.0})
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertAlmostEqual(data["bmi"], 22.5, places=1)
        self.assertEqual(data["category"], "Cân đối lý tưởng")
        self.assertTrue(data["healthy_weight_min"] > 50)

    def test_profile_get_and_update(self):
        # Login test user
        self.client.post("/api/auth/login", json={"email": "athlete@fitsense.vn", "password": "Password123"})
        res = self.client.get("/api/profile")
        self.assertEqual(res.status_code, 200)
        profile = res.json()
        self.assertIsNotNone(profile)
        self.assertIn("weight_kg", profile)

        profile_update = {
            "name": "Nguyễn Văn A",
            "email": "athlete@fitsense.vn",
            "age": 24,
            "gender": "Nam",
            "height_cm": 175.0,
            "weight_kg": 70.0,
            "days_per_week": 4,
            "session_duration_minutes": 45,
            "goal": "Tăng cơ & Sức mạnh",
            "fitness_level": "Intermediate (Đã có nền tảng)",
            "environment": "Tại nhà (Home Workout)",
            "restrictions": ["Không có hạn chế nào (Thể trạng hoàn toàn khỏe mạnh)"],
            "equipment": ["Không có dụng cụ (Chỉ tập Bodyweight)"],
        }
        res_update = self.client.put("/api/profile", json=profile_update)
        self.assertEqual(res_update.status_code, 200)
        self.assertTrue(res_update.json()["success"])

    def test_exercises_endpoints(self):
        res_meta = self.client.get("/api/exercises/meta")
        self.assertEqual(res_meta.status_code, 200)
        meta = res_meta.json()
        self.assertIn("muscles", meta)
        self.assertIn("levels", meta)
        self.assertTrue(meta["total_exercises"] >= 28)

        # Detail with anatomical SVG
        res_detail = self.client.get("/api/exercises/squat")
        self.assertEqual(res_detail.status_code, 200)
        detail = res_detail.json()
        self.assertIn("muscle_svg", detail)
        self.assertIn("<svg", detail["muscle_svg"])

        # Raw SVG endpoint
        res_svg = self.client.get("/api/exercises/squat/svg")
        self.assertEqual(res_svg.status_code, 200)
        self.assertIn("image/svg+xml", res_svg.headers.get("content-type", ""))

        # Filtering tests: single muscle, multi-muscle, and no equipment
        res_hip = self.client.get("/api/exercises?muscle=hip_flexors")
        self.assertEqual(res_hip.status_code, 200)
        hip_data = res_hip.json()
        self.assertEqual(hip_data["count"], 2)
        hip_ids = [x["id"] for x in hip_data["exercises"]]
        self.assertIn("dead_bug", hip_ids)
        self.assertIn("march_in_place", hip_ids)

        res_multi = self.client.get("/api/exercises?muscle=chest,shoulders")
        self.assertEqual(res_multi.status_code, 200)
        self.assertTrue(res_multi.json()["count"] > 2)

        res_none_equip = self.client.get("/api/exercises?equipment=__none__")
        self.assertEqual(res_none_equip.status_code, 200)
        self.assertTrue(all(len(x.get("equipment", [])) == 0 for x in res_none_equip.json()["exercises"]))

    def test_planner_endpoints(self):
        res_week = self.client.get("/api/planner/week")
        self.assertEqual(res_week.status_code, 200)
        data = res_week.json()
        self.assertEqual(len(data["schedule"]), 7)
        self.assertIn("today_name", data)

        res_reset = self.client.post("/api/planner/reset")
        self.assertEqual(res_reset.status_code, 200)
        self.assertEqual(len(res_reset.json()["schedule"]), 7)

        # Download sample template
        res_tmpl = self.client.get("/api/planner/template")
        self.assertEqual(res_tmpl.status_code, 200)
        self.assertIn("template", res_tmpl.json())

        # Update single day
        res_update_day = self.client.post("/api/planner/update-day", json={
            "day": "Thứ 2",
            "focus": "Thử nghiệm Thân trên Cá nhân",
            "is_rest": False,
            "exercises": [
                {"name": "Custom Pushup", "sets": 4, "reps": "15", "rest_sec": 45, "primary_muscle": "Ngực"}
            ],
        })
        self.assertEqual(res_update_day.status_code, 200)
        self.assertTrue(res_update_day.json()["success"])

        # Check recovery warnings
        res_rec = self.client.get("/api/planner/check-recovery/Thứ 2")
        self.assertEqual(res_rec.status_code, 200)
        self.assertIn("has_warnings", res_rec.json())

        # Start workout with out-of-order day (triggers AI rescheduling)
        res_start_day = self.client.post("/api/planner/start-day-workout", json={
            "source_day": "Thứ 5",
            "use_ai": True,
        })
        self.assertEqual(res_start_day.status_code, 200)
        data_day = res_start_day.json()
        self.assertTrue(data_day["success"])
        self.assertIn("schedule", data_day)
        self.assertIn("active_workout", data_day)
        self.assertIn("replan_method", data_day)

    def test_fastapi_plan_preserves_saved_schedule_on_error_and_keeps_catalog_ids(self):
        email = "planner-audit@example.invalid"
        token = "planner-audit-test-token"
        headers = {"X-FitSense-Session": token}
        saved = [{"day": "Thứ 2", "focus": "Lịch đã lưu", "exercises": []}]
        profile = {
            "goal": "Sức bền & Tim mạch", "fitness_level": "Beginner",
            "restrictions": ["Khớp gối yếu"], "equipment": [],
        }
        candidate = {
            "exercise_id": "wall_push_up", "sets": 2, "reps": 8, "hold_seconds": 3, "rest_seconds": 0,
            "alternative": {"exercise_id": "push_up", "sets": 1, "reps": 5, "hold_seconds": 2, "rest_seconds": 30},
        }
        output = {"goal": "endurance", "days": [
            {"day": day, "exercises": [candidate, candidate] if day == 1 else []}
            for day in range(1, 8)
        ]}
        with (
            patch.dict(auth.SESSION_TOKENS, {token: {"user_email": email, "is_logged_in": True}}),
            patch.dict(planner.USER_SCHEDULES, {email: saved}),
            patch.object(planner, "load_profile", return_value=profile),
            patch.object(planner, "complete_with_ollama", side_effect=[
                LocalAIServiceError("Ollama mất kết nối"), "{}", json.dumps(output),
            ]),
        ):
            for status in (503, 422):
                rejected = self.client.post("/api/planner/generate", json={}, headers=headers)
                self.assertEqual(rejected.status_code, status)
                self.assertIs(planner.USER_SCHEDULES[email], saved)
            generated = self.client.post("/api/planner/generate", json={}, headers=headers)
            self.assertEqual(generated.status_code, 200, generated.text)
            exercise = generated.json()["schedule"][0]["exercises"][0]
            self.assertEqual((exercise["id"], exercise["hold_seconds"], exercise["rest_sec"]), ("wall_push_up", 3, 0))
            self.assertEqual(exercise["ai_alternative"]["id"], "push_up")
            self.assertEqual(self.client.get("/api/planner/week", headers=headers).json()["schedule"][0]["exercises"][1]["id"],
                             "wall_push_up")

            swap = {"day": "Thứ 2", "current_exercise_id": "wall_push_up", "exercise_index": 1}
            for excluded in ("squat", "incline_push_up"):
                response = self.client.post("/api/planner/swap", json={**swap, "new_exercise_id": excluded}, headers=headers)
                self.assertEqual(response.status_code, 422, response.text)
            response = self.client.post("/api/planner/swap", json={**swap, "new_exercise_id": "push_up"}, headers=headers)
            self.assertEqual(response.status_code, 200, response.text)
            first, second = response.json()["day"]["exercises"]
            self.assertEqual(first["id"], "wall_push_up")
            self.assertEqual((second["id"], second["sets"], second["hold_seconds"]), ("push_up", 1, 2))

    def test_fastapi_voice_events_use_completed_attempts_and_tracking_grace(self):
        with patch.dict(session.ACTIVE_SESSIONS, {}, clear=True):
            session_id = self.client.post("/api/session/start", json={"exercise_id": "squat"}).json()["session_id"]

            def frame(angle, **extra):
                response = self.client.post("/api/session/fsm-rep", json={"session_id": session_id, "angle": angle, **extra})
                self.assertEqual(response.status_code, 200, response.text)
                return response.json()

            frame(145)
            self.assertIsNone(frame(130)["voice_event"])
            self.assertFalse(frame(None)["tracking_lost"])
            self.assertFalse(frame(None)["tracking_lost"])
            self.assertEqual(frame(165)["voice_event"], {"kind": "shallow_squat"})
            self.assertIsNone(frame(170)["voice_event"])
            for angle in (145, 130):
                frame(angle)
            self.assertTrue(frame(None, tracking_interrupted=True)["tracking_lost"])
            self.assertIsNone(frame(165)["voice_event"])
            for angle in (145, 90, 120):
                frame(angle)
            self.assertEqual(frame(165)["voice_event"], {"kind": "rep", "count": 1})

    def test_rep_feedback_resets_for_new_sets_and_obeys_the_current_exercise(self):
        with patch.dict(session.ACTIVE_SESSIONS, {}, clear=True):
            start = self.client.post("/api/session/start", json={"exercise_id": "squat", "total_sets": 2})
            session_id = start.json()["session_id"]

            def frame(angle, current_set):
                return self.client.post("/api/session/fsm-rep", json={
                    "session_id": session_id, "angle": angle, "current_set": current_set,
                })

            for current_set in (1, 2):
                for angle in (170, 145, 90, 120, 165):
                    response = frame(angle, current_set)
                    self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["voice_event"], {"kind": "rep", "count": 1})
            self.assertEqual(frame(145, 1).status_code, 409)

            for exercise_id, cue in (("push_up", None), ("squat", {"kind": "shallow_squat"})):
                switched = self.client.post("/api/session/switch-exercise", json={
                    "session_id": session_id, "exercise_id": exercise_id,
                })
                self.assertEqual(switched.status_code, 200, switched.text)
                for angle in (170, 145, 130, 165):
                    response = frame(angle, 1)
                self.assertEqual(response.json()["voice_event"], cue)

    def test_ai_workout_summary_uses_all_sets_and_saves_once(self):
        with (
            patch.dict(session.ACTIVE_SESSIONS, {}, clear=True),
            patch.object(progress, "WORKOUT_HISTORY", []),
            patch.object(progress, "HAS_WORKED_OUT_TODAY", False),
        ):
            start = self.client.post("/api/session/start", json={
                "exercise_id": "squat", "target_reps": 12, "total_sets": 2,
            })
            session_id = start.json()["session_id"]
            frame_id = 0
            for current_set in (1, 2):
                for _ in range(12):
                    for angle in (170, 145, 90, 120, 165):
                        frame_id += 1
                        frame = self.client.post("/api/session/fsm-rep", json={
                            "session_id": session_id, "angle": angle, "current_set": current_set,
                            "exercise_index": 0, "frame_id": frame_id,
                        })
                        self.assertEqual(frame.status_code, 200, frame.text)
                self.assertEqual(frame.json()["rep_count"], 12)

            summary = self.client.get(f"/api/session/summary/{session_id}").json()
            self.assertEqual((summary["total_reps"], summary["total_target_reps"]), (24, 24))
            self.assertEqual([entry["reps"] for entry in summary["sets"]], [12, 12])
            finish = {"session_id": session_id, "exercise_id": "squat", "completed_reps": 12, "duration_seconds": 180}
            first = self.client.post("/api/session/finish", json=finish).json()
            self.assertEqual(first["record"]["reps"], 24)
            self.assertEqual(first["record"]["status"], "completed")
            self.assertEqual(first["record"]["mode"], "ai")
            self.assertEqual(self.client.post("/api/session/finish", json=finish).json(), first)
            self.assertEqual(len(progress.WORKOUT_HISTORY), 1)
            self.assertEqual(self.client.post("/api/session/fsm-rep", json={
                "session_id": session_id, "angle": 170,
            }).status_code, 409)

    def test_tracking_loss_and_explicit_pause_require_a_fresh_attempt(self):
        with patch.dict(session.ACTIVE_SESSIONS, {}, clear=True):
            session_id = self.client.post("/api/session/start", json={"exercise_id": "squat"}).json()["session_id"]

            def frame(angle, **extra):
                return self.client.post("/api/session/fsm-rep", json={
                    "session_id": session_id, "angle": angle, **extra,
                })

            for angle in (170, 145, 85, 120):
                self.assertEqual(frame(angle).status_code, 200)
            lost = frame(None, tracking_interrupted=True).json()
            self.assertEqual((lost["status"], lost["rep_count"]), ("paused", 0))
            self.assertEqual(frame(120).json()["status"], "paused")
            restored = frame(170).json()
            self.assertEqual((restored["status"], restored["rep_count"]), ("active", 0))
            self.assertFalse(restored["rep_incremented"])

            for paused in (True, False):
                response = self.client.post("/api/session/pause", json={"session_id": session_id, "paused": paused})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(frame(170).status_code, 409 if paused else 200)
            self.assertEqual(frame(145, frame_id=10).status_code, 200)
            self.assertEqual(frame(85, frame_id=10).status_code, 409)
            for angle in (85, 120):
                frame(angle)
            self.assertEqual(frame(170).json()["rep_count"], 1)

    def test_manual_and_abandoned_workouts_keep_their_own_results(self):
        with (
            patch.dict(session.ACTIVE_SESSIONS, {}, clear=True),
            patch.object(progress, "WORKOUT_HISTORY", []),
            patch.object(progress, "HAS_WORKED_OUT_TODAY", False),
        ):
            ai_id = self.client.post("/api/session/start", json={"exercise_id": "squat"}).json()["session_id"]
            manual_id = self.client.post("/api/session/start", json={"exercise_id": "squat", "mode": "manual"}).json()["session_id"]
            self.assertEqual(self.client.post("/api/session/fsm-rep", json={
                "session_id": manual_id, "angle": 170,
            }).status_code, 409)
            for angle in (170, 145, 85, 120, 170):
                self.client.post("/api/session/fsm-rep", json={"session_id": ai_id, "angle": angle})
            abandoned = self.client.post("/api/session/finish", json={
                "session_id": ai_id, "exercise_id": "squat", "duration_seconds": 20, "outcome": "abandoned",
            }).json()["record"]
            self.assertEqual((abandoned["status"], abandoned["reps"]), ("abandoned", 1))
            self.assertIsNone(abandoned["rpe"])
            self.assertFalse(progress.HAS_WORKED_OUT_TODAY)
            manual = self.client.post("/api/session/finish", json={
                "session_id": manual_id, "exercise_id": "squat", "duration_seconds": 45, "completed_reps": 6,
            }).json()["record"]
            self.assertEqual((manual["status"], manual["mode"], manual["reps"]), ("completed", "manual", 6))
            self.assertEqual(self.client.get("/api/progress/history").json()["history"], [manual, abandoned])

    def test_profile_update_and_auto_realign_restrictions(self):
        # Reset schedule first to ensure standard baseline with squat
        self.client.post("/api/planner/reset")
        
        # Update profile with knee joint restriction
        res_prof = self.client.put("/api/profile", json={
            "name": "Knee Care Athlete",
            "email": "knee_user@fitsense.vn",
            "age": 25,
            "gender": "Nam",
            "height_cm": 172.0,
            "weight_kg": 68.0,
            "days_per_week": 4,
            "session_duration_minutes": 45,
            "goal": "Tăng cơ & Sức mạnh",
            "fitness_level": "Beginner (Người mới bắt đầu)",
            "environment": "Tại nhà (Home Workout)",
            "restrictions": ["Khớp gối yếu (Tránh Squat quá sâu, Jumping)"],
            "equipment": ["Không có dụng cụ (Chỉ tập Bodyweight)"],
        })
        self.assertEqual(res_prof.status_code, 200)
        prof_data = res_prof.json()
        self.assertTrue(prof_data["success"])
        self.assertTrue(prof_data["schedule_updated"])
        self.assertTrue(len(prof_data["schedule_changes"]) > 0)

        # Verify that squat in schedule was replaced with a knee-safe exercise
        email = auth.CURRENT_SESSION.get("user_email") or "knee_user@fitsense.vn"
        token = "planner-knee-restriction-test-token"
        with patch.dict(auth.SESSION_TOKENS, {token: {"user_email": email, "is_logged_in": True}}):
            res_sched = self.client.get("/api/planner/week", headers={"X-FitSense-Session": token})
        self.assertEqual(res_sched.status_code, 200)
        all_exercises = [ex for d in res_sched.json()["schedule"] for ex in d.get("exercises", [])]
        ex_ids = [ex.get("id") for ex in all_exercises]
        self.assertNotIn("squat", ex_ids)

    def test_workout_session_and_fsm(self):
        # SCRUM-19: Test default exercises endpoint for HUD & Up Next List
        res_defaults = self.client.get("/api/session/default-exercises")
        self.assertEqual(res_defaults.status_code, 200)
        data_defaults = res_defaults.json()
        self.assertIn("exercises", data_defaults)
        self.assertTrue(len(data_defaults["exercises"]) >= 3)
        self.assertEqual(data_defaults["exercises"][0]["id"], "squat")

        # SCRUM-19: Start session with multi-exercise list & sets tracking
        res_start = self.client.post("/api/session/start", json={
            "exercise_id": "squat",
            "target_reps": 12,
            "total_sets": 3,
            "current_set": 1,
            "exercise_list": data_defaults["exercises"],
        })
        self.assertEqual(res_start.status_code, 200)
        data = res_start.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["current_set"], 1)
        self.assertEqual(data["total_sets"], 3)
        session_id = data["session_id"]

        # Step 1: Up
        res_up = self.client.post("/api/session/fsm-rep", json={"session_id": session_id, "angle": 170.0})
        self.assertEqual(res_up.json()["state"], "STATE_UP")

        # Step 2: Going down (< 150)
        res_going_down = self.client.post("/api/session/fsm-rep", json={"session_id": session_id, "angle": 130.0})
        self.assertEqual(res_going_down.json()["state"], "STATE_GOING_DOWN")

        # Step 3: Bottom squat (<= 90)
        res_down = self.client.post("/api/session/fsm-rep", json={"session_id": session_id, "angle": 85.0})
        self.assertEqual(res_down.json()["state"], "STATE_DOWN")

        # Step 4: Going up (> 105)
        res_going_up = self.client.post("/api/session/fsm-rep", json={"session_id": session_id, "angle": 120.0})
        self.assertEqual(res_going_up.json()["state"], "STATE_GOING_UP")

        # Step 5: Stand back up (>= 160) -> Rep completes!
        res_finish_rep = self.client.post("/api/session/fsm-rep", json={"session_id": session_id, "angle": 165.0})
        self.assertTrue(res_finish_rep.json()["rep_incremented"])
        self.assertEqual(res_finish_rep.json()["rep_count"], 1)

        # SCRUM-19: Test switch/jump to next exercise
        res_switch = self.client.post("/api/session/switch-exercise", json={
            "session_id": session_id,
            "exercise_id": "pushup",
            "exercise_name": "Chống đẩy (Push-up)",
            "target_reps": 10,
            "current_set": 1,
            "total_sets": 3,
        })
        self.assertEqual(res_switch.status_code, 200)
        self.assertTrue(res_switch.json()["success"])
        self.assertEqual(res_switch.json()["exercise_id"], "pushup")

        res_finish = self.client.post("/api/session/finish", json={
            "session_id": session_id,
            "exercise_id": "pushup",
            "completed_reps": 10,
            "duration_seconds": 180,
            "rpe": 8,
            "feedback_notes": "Tập luyện AI rất chuẩn xác",
        })
        self.assertEqual(res_finish.status_code, 200)
        self.assertTrue(res_finish.json()["success"])

    def test_progress_and_heatmap(self):
        res_stats = self.client.get("/api/progress/stats")
        self.assertEqual(res_stats.status_code, 200)
        stats = res_stats.json()
        self.assertIn("total_workouts", stats)
        self.assertIn("current_streak_days", stats)
        self.assertIn("personal_records", stats)
        self.assertIn("weekly_volume", stats)

        res_heat = self.client.get("/api/progress/heatmap")
        self.assertEqual(res_heat.status_code, 200)
        self.assertIn("muscles", res_heat.json())
        self.assertTrue(len(res_heat.json()["muscles"]) >= 5)

        # Test evaluation meta & submission
        res_meta = self.client.get("/api/progress/evaluation-meta")
        self.assertEqual(res_meta.status_code, 200)
        self.assertIn("rpe_descriptions", res_meta.json())

        # Overload strategy test
        res_eval_overload = self.client.post("/api/progress/evaluate", json={
            "completion_rate": 95,
            "rpe": 5,
            "soreness": ["Cơ đùi trước (Quads)"],
            "note": "Rất sung sức!",
            "auto_apply": True,
        })
        self.assertEqual(res_eval_overload.status_code, 200)
        data_overload = res_eval_overload.json()["evaluation"]
        self.assertEqual(data_overload["recommendation"]["strategy"], "overload")

        # Deload strategy test
        res_eval_deload = self.client.post("/api/progress/evaluate", json={
            "completion_rate": 60,
            "rpe": 9,
            "soreness": ["Khớp gối", "Cổ tay"],
            "note": "Khá mỏi cơ và đau khớp",
            "auto_apply": True,
        })
        self.assertEqual(res_eval_deload.status_code, 200)
        data_deload = res_eval_deload.json()["evaluation"]
        self.assertEqual(data_deload["recommendation"]["strategy"], "deload")

    def test_stats_preserves_streak_over_a_scheduled_rest_day(self):
        from src.adaptive_weekly_plan import DAYS

        yesterday = date.today() - timedelta(days=1)
        history = [{
            "actual_date": (date.today() - timedelta(days=2)).isoformat(),
            "completion_rate": 50,
            "reps": 1,
            "duration_sec": 30,
            "status": "completed",
        }]
        schedule = [{
            "day": DAYS[yesterday.weekday()],
            "is_rest": True,
            "exercises": [],
        }]
        with patch.object(progress, "WORKOUT_HISTORY", history), patch.object(
            planner, "get_user_schedule", return_value=schedule
        ):
            response = self.client.get("/api/progress/stats")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["current_streak_days"], 1)

    def test_evaluation_rejects_boolean_completion_rate(self):
        for completion_rate in (True, False):
            with self.subTest(completion_rate=completion_rate):
                response = self.client.post("/api/progress/evaluate", json={
                    "session_id": "boolean-completion-rate",
                    "completion_rate": completion_rate,
                    "rpe": 5,
                    "auto_apply": False,
                })
                self.assertEqual(response.status_code, 422)

    def test_capybara_status(self):
        res = self.client.get("/api/capybara/status")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIn("mood", data)
        self.assertIn("quote", data)
        self.assertIn("<svg", data["svg"])


def test_scrum24_streak_preserves_actual_completion_rate(monkeypatch):
    from backend.routers import progress
    from backend.schemas import EvaluationSubmitRequest

    monkeypatch.setattr(progress, "WORKOUT_HISTORY", [])
    monkeypatch.setattr(progress, "EVALUATION_HISTORY", [])
    monkeypatch.setattr(progress, "HAS_WORKED_OUT_TODAY", False)
    workout = progress.record_workout("squat", 49, 60, 7, completion_rate=49.25)
    result = progress.submit_evaluation(
        EvaluationSubmitRequest(session_id=workout["id"], completion_rate=100, rpe=7, auto_apply=False)
    )
    assert progress.WORKOUT_HISTORY[0]["completion_rate"] == 49.25
    assert result["evaluation"]["completion_rate"] == 49.25
    assert progress.get_stats()["current_streak_days"] == 0

    progress.record_workout("squat", 50, 60, 7, completion_rate=50)
    assert progress.get_stats()["current_streak_days"] == 1


def test_scrum25_evaluation_uses_stored_rate_and_rejects_invalid_streak_records(monkeypatch):
    from backend.routers import progress
    from backend.schemas import EvaluationSubmitRequest

    monkeypatch.setattr(progress, "WORKOUT_HISTORY", [])
    monkeypatch.setattr(progress, "EVALUATION_HISTORY", [])
    monkeypatch.setattr(progress, "HAS_WORKED_OUT_TODAY", False)

    workout = progress.record_workout(
        "squat", 0, 600, 7, completion_rate=0, record_id="zero-reps"
    )
    response = progress.submit_evaluation(
        EvaluationSubmitRequest(
            session_id=workout["id"],
            completion_rate=80.5,
            rpe=7,
            auto_apply=False,
        )
    )
    assert response["evaluation"]["completion_rate"] == 0
    assert progress.HAS_WORKED_OUT_TODAY is False
    assert progress.get_stats()["current_streak_days"] == 0

    abandoned = progress.record_workout(
        "squat", 10, 600, 7, completion_rate=100, status="abandoned"
    )
    progress.submit_evaluation(
        EvaluationSubmitRequest(
            session_id=abandoned["id"],
            completion_rate=100,
            rpe=7,
            auto_apply=False,
        )
    )
    assert progress.get_stats()["current_streak_days"] == 0

    invalid_rate = progress.record_workout(
        "squat", 10, 600, 7, completion_rate=float("nan"), record_id="invalid-rate"
    )
    progress.submit_evaluation(
        EvaluationSubmitRequest(
            session_id=invalid_rate["id"],
            completion_rate=100,
            rpe=7,
            auto_apply=False,
        )
    )
    assert progress.WORKOUT_HISTORY[0]["status"] == "completed"
    assert progress.HAS_WORKED_OUT_TODAY is False
    assert progress.get_stats()["current_streak_days"] == 0
    stats = progress.get_stats()
    assert stats["average_completion_rate"] == 50.0
    assert stats["invalid_completion_rate_records"] == 1

    progress.WORKOUT_HISTORY[:] = [{
        "id": "exercise-scope",
        "actual_date": progress.date.today().isoformat(),
        "completion_rate": 49.0,
        "reps": 20,
        "duration_sec": 30,
        "status": "completed",
        "exercises": [{
            "id": "push_up",
            "reps": 20,
            "completion_rate": 100.0,
        }],
    }]
    progress.HAS_WORKED_OUT_TODAY = False
    result = progress.submit_evaluation(
        EvaluationSubmitRequest(
            session_id="exercise-scope",
            scope="exercise",
            exercise_id="push_up",
            completion_rate=100,
            rpe=7,
            auto_apply=False,
        )
    )
    assert result["evaluation"]["completion_rate"] == 100
    assert progress.HAS_WORKED_OUT_TODAY is False


def test_scrum25_known_workout_duration_overrides_payload_duration(monkeypatch):
    from backend.routers import progress
    from backend.schemas import EvaluationSubmitRequest

    today = date.today().isoformat()
    workout = {
        "id": "stored-duration",
        "actual_date": today,
        "exercise_id": "squat",
        "completion_rate": 49.0,
        "reps": 1,
        "completed_reps": 1,
        "duration_sec": 30,
        "status": "completed",
    }
    monkeypatch.setattr(progress, "WORKOUT_HISTORY", [workout])
    monkeypatch.setattr(progress, "EVALUATION_HISTORY", [])
    monkeypatch.setattr(progress, "HAS_WORKED_OUT_TODAY", False)

    result = progress.submit_evaluation(EvaluationSubmitRequest(
        session_id="stored-duration",
        completion_rate=100,
        duration_sec=900,
        rpe=5,
        auto_apply=False,
    ))

    assert result["evaluation"]["duration_sec"] == 30
    assert progress.HAS_WORKED_OUT_TODAY is False
    assert progress.get_stats()["current_streak_days"] == 0


def test_scrum25_ad_hoc_zero_rep_evaluation_does_not_record_workout(monkeypatch):
    from backend.routers import progress
    from backend.schemas import EvaluationSubmitRequest

    monkeypatch.setattr(progress, "WORKOUT_HISTORY", [])
    monkeypatch.setattr(progress, "EVALUATION_HISTORY", [])
    monkeypatch.setattr(progress, "HAS_WORKED_OUT_TODAY", False)

    progress.submit_evaluation(EvaluationSubmitRequest(
        session_id="ad-hoc-zero-reps",
        completion_rate=80,
        duration_sec=600,
        rpe=5,
        auto_apply=False,
    ))

    assert progress.WORKOUT_HISTORY == []
    assert progress.HAS_WORKED_OUT_TODAY is False


def test_scrum25_unknown_exercise_id_falls_back_to_schedule_for_auto_apply(monkeypatch):
    from backend.routers import planner, progress
    from backend.schemas import EvaluationSubmitRequest
    from src.adaptive_weekly_plan import DAYS

    today = date.today()
    workout = {
        "id": "custom-row-session",
        "actual_date": today.isoformat(),
        "exercise_id": "inverted_row",
        "completion_rate": 60.0,
        "reps": 12,
        "completed_reps": 12,
        "duration_sec": 60,
        "status": "completed",
    }
    schedule = [{
        "day": DAYS[(today.weekday() + 1) % 7],
        "is_rest": False,
        "workout_status": "planned",
        "exercises": [{
            "id": "inverted_row",
            "name": "Inverted Row",
            "primary_muscle": "Back",
            "reps": "12/hiệp",
            "target_reps": "30-45s",
            "weight_kg": 10.0,
            "duration_sec": None,
            "hold_seconds": None,
            "rest_sec": None,
        }],
    }]
    monkeypatch.setattr(progress, "WORKOUT_HISTORY", [workout])
    monkeypatch.setattr(progress, "EVALUATION_HISTORY", [])
    monkeypatch.setattr(progress, "HAS_WORKED_OUT_TODAY", False)
    monkeypatch.setattr(progress, "AUTO_APPLIED_BASELINES", {})
    monkeypatch.setattr(planner, "get_user_schedule", lambda email: schedule)
    synchronized = []
    monkeypatch.setattr(
        planner,
        "_sync_action_plan",
        lambda email, updated: synchronized.append(updated),
    )

    result = progress.submit_evaluation(EvaluationSubmitRequest(
        session_id="custom-row-session",
        completion_rate=60,
        rpe=7,
        auto_apply=True,
    ))

    assert result["success"] is True
    assert synchronized
    adjusted = synchronized[0][0]["exercises"][0]
    assert adjusted["id"] == "inverted_row"
    assert adjusted["reps"] == "12/hiệp"
    assert adjusted["target_reps"] == "30-45s"
    assert adjusted["weight_kg"] == 8.5
    assert adjusted["rest_sec"] == 75


def test_evaluate_exercise_scope_does_not_leak_other_session_exercises(monkeypatch):
    from backend.routers import planner, progress
    from backend.schemas import EvaluationSubmitRequest
    from src.adaptive_weekly_plan import DAYS

    today = date.today()
    workout = {
        "id": "multi-scope-session",
        "actual_date": today.isoformat(),
        "exercise_id": "plank",
        "completion_rate": 60.0,
        "reps": 20,
        "completed_reps": 20,
        "duration_sec": 300,
        "status": "completed",
        "sets": [
            {"exercise_id": "push_up", "reps": 10},
            {"exercise_id": "plank", "reps": 10},
        ],
        "exercises": [
            {"id": "push_up", "name": "Standard Push-up", "reps": 10, "completion_rate": 60.0, "primary_muscle": "Ngực (Chest)"},
            {"id": "plank", "name": "Plank Tĩnh", "reps": 10, "completion_rate": 100.0, "primary_muscle": "Bụng & Core"},
        ],
    }
    schedule = [{
        "day": DAYS[(today.weekday() + 1) % 7],
        "is_rest": False,
        "workout_status": "planned",
        "exercises": [
            {"id": "push_up", "name": "Standard Push-up", "reps": "12", "rest_sec": 60, "primary_muscle": "Ngực (Chest)"},
            {"id": "plank", "name": "Plank Tĩnh", "reps": "45s", "rest_sec": 45, "primary_muscle": "Bụng & Core"},
        ],
    }]
    monkeypatch.setattr(progress, "WORKOUT_HISTORY", [workout])
    monkeypatch.setattr(progress, "EVALUATION_HISTORY", [])
    monkeypatch.setattr(progress, "HAS_WORKED_OUT_TODAY", False)
    monkeypatch.setattr(progress, "AUTO_APPLIED_BASELINES", {})
    monkeypatch.setattr(planner, "get_user_schedule", lambda email: schedule)
    synchronized = []
    monkeypatch.setattr(
        planner,
        "_sync_action_plan",
        lambda email, updated: synchronized.append(updated),
    )

    result = progress.submit_evaluation(EvaluationSubmitRequest(
        session_id="multi-scope-session",
        scope="exercise",
        exercise_id="push_up",
        exercise_name="Standard Push-up",
        completion_rate=60,
        rpe=9,
        auto_apply=True,
    ))

    assert result["success"] is True
    assert synchronized
    adjusted_push_up, adjusted_plank = synchronized[0][0]["exercises"]
    assert adjusted_push_up["reps"] == "10"
    assert adjusted_push_up["rest_sec"] == 75
    assert adjusted_plank["reps"] == "45s"
    assert adjusted_plank["rest_sec"] == 45


def test_evaluate_prefers_active_seconds_over_duration_sec_like_analytics(monkeypatch):
    from backend.routers import progress
    from backend.schemas import EvaluationSubmitRequest

    workout = {
        "id": "active-seconds-precedence",
        "actual_date": date.today().isoformat(),
        "exercise_id": "squat",
        "completion_rate": 20.0,
        "reps": 5,
        "completed_reps": 5,
        "active_seconds": 120,
        "duration_sec": 700,
        "status": "completed",
    }
    monkeypatch.setattr(progress, "WORKOUT_HISTORY", [workout])
    monkeypatch.setattr(progress, "EVALUATION_HISTORY", [])
    monkeypatch.setattr(progress, "HAS_WORKED_OUT_TODAY", False)

    result = progress.submit_evaluation(EvaluationSubmitRequest(
        session_id="active-seconds-precedence",
        completion_rate=20,
        rpe=7,
        auto_apply=False,
    ))

    assert result["evaluation"]["duration_sec"] == 120
    assert progress.HAS_WORKED_OUT_TODAY is False
    assert progress.get_stats()["current_streak_days"] == 0


def test_session_finish_active_seconds_streak_boundary_and_calories(monkeypatch):
    from backend.main import app
    from backend.routers import progress, session

    client = TestClient(app)
    now = [0.0]
    monkeypatch.setattr(session, "monotonic", lambda: now[0])
    monkeypatch.setattr(progress, "WORKOUT_HISTORY", [])
    monkeypatch.setattr(progress, "HAS_WORKED_OUT_TODAY", False)
    monkeypatch.setattr(session, "ACTIVE_SESSIONS", {})

    s1 = client.post("/api/session/start", json={
        "exercise_id": "squat", "target_reps": 20, "total_sets": 1, "mode": "manual",
    }).json()["session_id"]
    for at in (0, 120, 240, 360, 480, 599):
        now[0] = float(at)
        assert client.post("/api/session/activity", json={"session_id": s1}).status_code == 200
    res_599 = client.post("/api/session/finish", json={
        "session_id": s1, "exercise_id": "squat", "completed_reps": 5,
        "duration_seconds": 900, "active_seconds": 599,
    })
    assert res_599.status_code == 200
    body_599 = res_599.json()
    assert body_599["record"]["active_seconds"] == 599
    assert body_599["calories_burned"] == round(5 * 0.4 + (599 / 60) * 4, 1)
    assert progress.HAS_WORKED_OUT_TODAY is False
    assert progress.get_stats()["current_streak_days"] == 0

    s2 = client.post("/api/session/start", json={
        "exercise_id": "squat", "target_reps": 20, "total_sets": 1, "mode": "manual",
    }).json()["session_id"]
    for at in (0, 120, 240, 360, 480, 600):
        now[0] = float(at)
        assert client.post("/api/session/activity", json={"session_id": s2}).status_code == 200
    res_600 = client.post("/api/session/finish", json={
        "session_id": s2, "exercise_id": "squat", "completed_reps": 5,
        "duration_seconds": 900, "active_seconds": 600,
    })
    assert res_600.status_code == 200
    assert res_600.json()["record"]["active_seconds"] == 600
    assert progress.HAS_WORKED_OUT_TODAY is True
    assert progress.get_stats()["current_streak_days"] == 1


def test_session_finish_does_not_count_duration_without_verified_activity(monkeypatch):
    from backend.main import app
    from backend.routers import progress, session

    client = TestClient(app)
    monkeypatch.setattr(session, "monotonic", lambda: 10_000.0)
    monkeypatch.setattr(progress, "WORKOUT_HISTORY", [])
    monkeypatch.setattr(progress, "HAS_WORKED_OUT_TODAY", False)
    monkeypatch.setattr(session, "ACTIVE_SESSIONS", {})

    sid = client.post("/api/session/start", json={
        "exercise_id": "squat", "target_reps": 20, "total_sets": 1, "mode": "manual",
    }).json()["session_id"]
    res = client.post("/api/session/finish", json={
        "session_id": sid, "exercise_id": "squat", "completed_reps": 5,
        "duration_seconds": 600,
    })
    assert res.status_code == 200
    body = res.json()
    assert body["record"]["active_seconds"] == 0
    assert body["calories_burned"] == 2.0
    assert progress.HAS_WORKED_OUT_TODAY is False
    assert progress.get_stats()["current_streak_days"] == 0


def test_manual_activity_idle_gap_is_capped_and_still_allows_valid_no_camera_workouts(monkeypatch):
    from backend.main import app
    from backend.routers import progress, session

    client = TestClient(app)
    now = [0.0]
    monkeypatch.setattr(session, "monotonic", lambda: now[0])
    monkeypatch.setattr(progress, "WORKOUT_HISTORY", [])
    monkeypatch.setattr(progress, "HAS_WORKED_OUT_TODAY", False)
    monkeypatch.setattr(session, "ACTIVE_SESSIONS", {})

    sid = client.post("/api/session/start", json={
        "exercise_id": "squat", "target_reps": 20, "total_sets": 1, "mode": "manual",
    }).json()["session_id"]
    assert client.post("/api/session/activity", json={"session_id": sid}).status_code == 200
    now[0] = 600
    assert client.post("/api/session/activity", json={"session_id": sid}).status_code == 200
    result = client.post("/api/session/finish", json={
        "session_id": sid, "exercise_id": "squat", "completed_reps": 5,
        "duration_seconds": 600, "active_seconds": 600,
    }).json()
    assert result["record"]["active_seconds"] == 120
    assert progress.HAS_WORKED_OUT_TODAY is False


def test_ai_static_angles_idle_10_minutes_do_not_earn_streak(monkeypatch):
    from backend.main import app
    from backend.routers import progress, session

    client = TestClient(app)
    now = [0.0]
    monkeypatch.setattr(session, "monotonic", lambda: now[0])
    monkeypatch.setattr(progress, "WORKOUT_HISTORY", [])
    monkeypatch.setattr(progress, "HAS_WORKED_OUT_TODAY", False)
    monkeypatch.setattr(session, "ACTIVE_SESSIONS", {})

    sid = client.post("/api/session/start", json={
        "exercise_id": "squat", "target_reps": 20, "total_sets": 1, "mode": "ai",
    }).json()["session_id"]
    for fid, ang in enumerate((170.0, 140.0, 85.0, 120.0, 170.0), start=1):
        now[0] += 1.0
        assert client.post("/api/session/fsm-rep", json={
            "session_id": sid, "angle": ang, "landmark_type": "knee", "frame_id": fid,
        }).status_code == 200
    # User stands still in front of camera for 10 minutes with minor jitter (< 8 deg)
    for idx in range(1, 11):
        now[0] += 60.0
        assert client.post("/api/session/fsm-rep", json={
            "session_id": sid,
            "angle": 172.0 + (idx % 2) * 2.0,
            "landmark_type": "knee",
            "frame_id": 10 + idx,
        }).status_code == 200

    res = client.post("/api/session/finish", json={
        "session_id": sid, "exercise_id": "squat", "duration_seconds": 605, "active_seconds": 605,
    })
    assert res.status_code == 200
    assert res.json()["record"]["reps"] == 1
    assert res.json()["record"]["active_seconds"] == 123.0
    assert progress.HAS_WORKED_OUT_TODAY is False
    assert progress.get_stats()["current_streak_days"] == 0


def test_manual_workout_with_rest_and_active_10m_qualifies_for_streak(monkeypatch):
    from backend.main import app
    from backend.routers import progress, session

    client = TestClient(app)
    now = [0.0]
    monkeypatch.setattr(session, "monotonic", lambda: now[0])
    monkeypatch.setattr(progress, "WORKOUT_HISTORY", [])
    monkeypatch.setattr(progress, "HAS_WORKED_OUT_TODAY", False)
    monkeypatch.setattr(session, "ACTIVE_SESSIONS", {})

    sid = client.post("/api/session/start", json={
        "exercise_id": "squat", "target_reps": 20, "total_sets": 2, "mode": "manual",
    }).json()["session_id"]
    for t in (0.0, 100.0, 200.0, 300.0):
        now[0] = t
        assert client.post("/api/session/activity", json={"session_id": sid}).status_code == 200
    now[0] = 300.0
    assert client.post("/api/session/activity", json={"session_id": sid, "resting": True}).status_code == 200
    for t in (400.0, 500.0, 600.0, 700.0):
        now[0] = t
        assert client.post("/api/session/activity", json={"session_id": sid}).status_code == 200

    res = client.post("/api/session/finish", json={
        "session_id": sid, "exercise_id": "squat", "completed_reps": 5,
        "duration_seconds": 700, "active_seconds": 600,
    })
    assert res.status_code == 200
    assert res.json()["record"]["active_seconds"] == 600
    assert progress.HAS_WORKED_OUT_TODAY is True
    assert progress.get_stats()["current_streak_days"] == 1


def test_manual_completion_rate_threshold_qualifies_without_camera(monkeypatch):
    from backend.main import app
    from backend.routers import progress, session

    client = TestClient(app)
    monkeypatch.setattr(session, "monotonic", lambda: 1_000.0)
    monkeypatch.setattr(progress, "WORKOUT_HISTORY", [])
    monkeypatch.setattr(progress, "HAS_WORKED_OUT_TODAY", False)
    monkeypatch.setattr(session, "ACTIVE_SESSIONS", {})

    sid = client.post("/api/session/start", json={
        "exercise_id": "squat", "target_reps": 20, "total_sets": 1, "mode": "manual",
    }).json()["session_id"]
    assert client.post("/api/session/activity", json={"session_id": sid}).status_code == 200
    result = client.post("/api/session/finish", json={
        "session_id": sid, "exercise_id": "squat", "completed_reps": 10,
        "duration_seconds": 10, "active_seconds": 0,
    })
    assert result.status_code == 200
    assert result.json()["record"]["completion_rate"] == 50
    assert progress.HAS_WORKED_OUT_TODAY is True


def test_active_seconds_validation_rejects_invalid_values():
    import pytest
    from pydantic import ValidationError
    from backend.schemas import EvaluationSubmitRequest, SessionFinishRequest

    for bad in (True, False, -1, float("nan"), float("inf")):
        with pytest.raises(ValidationError):
            SessionFinishRequest(
                session_id="s-val",
                exercise_id="squat",
                duration_seconds=60,
                active_seconds=bad,
            )
        with pytest.raises(ValidationError):
            EvaluationSubmitRequest(active_seconds=bad)


def test_evaluate_cannot_override_server_recorded_active_seconds(monkeypatch):
    from backend.main import app
    from backend.routers import progress

    client = TestClient(app)
    workout = {
        "id": "explicit-active-sec",
        "actual_date": date.today().isoformat(),
        "exercise_id": "squat",
        "completion_rate": 20.0,
        "reps": 5,
        "completed_reps": 5,
        "active_seconds": 120,
        "duration_sec": 900,
        "status": "completed",
    }
    monkeypatch.setattr(progress, "WORKOUT_HISTORY", [workout])
    monkeypatch.setattr(progress, "EVALUATION_HISTORY", [])
    monkeypatch.setattr(progress, "HAS_WORKED_OUT_TODAY", False)

    res_599 = client.post("/api/progress/evaluate", json={
        "session_id": "explicit-active-sec",
        "completion_rate": 20,
        "rpe": 6,
        "active_seconds": 599,
        "auto_apply": False,
    })
    assert res_599.status_code == 200
    assert res_599.json()["evaluation"]["active_seconds"] == 120
    assert progress.HAS_WORKED_OUT_TODAY is False

    res_600 = client.post("/api/progress/evaluate", json={
        "session_id": "explicit-active-sec",
        "completion_rate": 20,
        "rpe": 6,
        "active_seconds": 600,
        "auto_apply": False,
    })
    assert res_600.status_code == 200
    assert res_600.json()["evaluation"]["active_seconds"] == 120
    assert progress.HAS_WORKED_OUT_TODAY is False


def test_evaluate_does_not_invent_active_seconds_for_legacy_workout(monkeypatch):
    from backend.main import app
    from backend.routers import progress

    client = TestClient(app)
    monkeypatch.setattr(progress, "HAS_WORKED_OUT_TODAY", False)
    monkeypatch.setattr(progress, "WORKOUT_HISTORY", [{
        "id": "legacy-workout",
        "completion_rate": 20.0,
        "reps": 5,
        "duration_sec": 120,
        "status": "completed",
    }])

    response = client.post("/api/progress/evaluate", json={
        "session_id": "legacy-workout",
        "completion_rate": 20.0,
        "rpe": 7,
        "soreness": [],
        "active_seconds": 600,
        "auto_apply": False,
    })

    assert response.status_code == 200
    evaluation = response.json()["evaluation"]
    assert evaluation["duration_sec"] == 120
    assert "active_seconds" not in evaluation
    assert progress.HAS_WORKED_OUT_TODAY is False


def test_exercise_catalog_upper_body_descriptions_and_alternatives():
    from backend.main import app

    client = TestClient(app)
    w_raise = client.get("/api/exercises/standing_w_raise").json()
    self_curl = client.get("/api/exercises/self_resisted_curl").json()

    assert "Lateral Lunge" not in w_raise["description"]
    assert "Chùng chân" not in w_raise["description"]
    assert "squat" not in w_raise["alternatives"]
    assert "Wall Sit" not in self_curl["description"]
    assert "Ngồi dựa tường" not in self_curl["description"]
    assert "squat" not in self_curl["alternatives"]


def test_profile_and_exercises_use_per_client_session_token(monkeypatch):
    from backend.main import app
    from backend.routers import auth

    client = TestClient(app)
    token_user_a = "tok-e2e-reg-user-a"
    email_a = "reg.user.a@fitsense.local"
    email_other = "other.global@fitsense.local"
    saved_profiles = {}

    monkeypatch.setattr(auth, "CURRENT_SESSION", {"user_email": email_other, "is_logged_in": True})
    monkeypatch.setattr(
        "backend.routers.profile.load_profile",
        lambda e: saved_profiles.get(e),
    )
    monkeypatch.setattr(
        "backend.routers.profile.save_profile",
        lambda e, data: saved_profiles.__setitem__(e, data),
    )
    monkeypatch.setattr(
        "backend.routers.profile.realign_schedule_with_profile",
        lambda e, data: [],
    )
    monkeypatch.setattr(
        "backend.routers.exercises.load_profile",
        lambda e: saved_profiles.get(e),
    )

    with patch.dict(auth.SESSION_TOKENS, {token_user_a: {"user_email": email_a, "is_logged_in": True}}):
        headers = {"X-FitSense-Session": token_user_a}
        put_res = client.put("/api/profile", json={
            "name": "User A",
            "email": email_a,
            "age": 24,
            "gender": "Nam",
            "height_cm": 172.0,
            "weight_kg": 66.0,
            "days_per_week": 4,
            "session_duration_minutes": 45,
            "goal": "Sức bền",
            "fitness_level": "Beginner (Người mới bắt đầu)",
            "environment": "Tại nhà (Home Workout)",
            "restrictions": ["Khớp gối yếu (Tránh Squat quá sâu, Jumping)"],
            "equipment": ["Không có dụng cụ (Chỉ tập Bodyweight)"],
        }, headers=headers)
        assert put_res.status_code == 200
        assert email_a in saved_profiles
        assert email_other not in saved_profiles

        got_prof = client.get("/api/profile", headers=headers).json()
        assert got_prof["email"] == email_a

        alts = client.get("/api/exercises/squat/alternatives", headers=headers).json()["alternatives"]
        assert all("knee" not in alt.get("avoid_if", []) for alt in alts)


def test_planner_swap_stores_vietnamese_muscle_and_equipment_labels(monkeypatch):
    from copy import deepcopy
    from backend.main import app
    from backend.routers import auth, planner

    client = TestClient(app)
    token = "tok-e2e-reg-swap-vi"
    email = "reg.swap.vi@fitsense.local"
    monkeypatch.setattr(planner, "load_profile", lambda e: {})
    schedule = deepcopy(planner.DEFAULT_WEEKLY_SCHEDULE)
    schedule[1]["exercises"] = schedule[1]["exercises"][:2]  # keep squat & glute_bridge so calf_raise isn't already in Thứ 3
    with (
        patch.dict(auth.SESSION_TOKENS, {token: {"user_email": email, "is_logged_in": True}}),
        patch.dict(planner.USER_SCHEDULES, {email: schedule}),
    ):
        res = client.post("/api/planner/swap", json={
            "day": "Thứ 3",
            "current_exercise_id": "squat",
            "new_exercise_id": "calf_raise",
            "exercise_index": 0,
        }, headers={"X-FitSense-Session": token})
        assert res.status_code == 200
        swapped = res.json()["day"]["exercises"][0]
        assert swapped["id"] == "calf_raise"
        assert swapped["primary_muscle"] == "Bắp chân"
        assert swapped["equipment"] == "Bodyweight"


def test_planner_swap_rejects_duplicate_exercise_in_same_day(monkeypatch):
    from copy import deepcopy
    from backend.main import app
    from backend.routers import auth, planner

    client = TestClient(app)
    token = "tok-swap-reject-dup"
    email = "swap.nodup@fitsense.local"
    monkeypatch.setattr(planner, "load_profile", lambda e: {})
    schedule = deepcopy(planner.DEFAULT_WEEKLY_SCHEDULE)
    schedule[1]["exercises"] = schedule[1]["exercises"][:2]  # keep squat & glute_bridge so calf_raise isn't already in Thứ 3
    with (
        patch.dict(auth.SESSION_TOKENS, {token: {"user_email": email, "is_logged_in": True}}),
        patch.dict(planner.USER_SCHEDULES, {email: schedule}),
    ):
        # Thứ 3 default has: squat (idx 0), glute_bridge (idx 1), calf_raise (idx 2)
        res = client.post("/api/planner/swap", json={
            "day": "Thứ 3",
            "current_exercise_id": "squat",
            "new_exercise_id": "glute_bridge",
            "exercise_index": 0,
        }, headers={"X-FitSense-Session": token})
        assert res.status_code == 422, res.text
        assert "đã có trong buổi" in res.json()["detail"].lower()


def test_realign_schedule_avoids_duplicate_exercises_and_stale_timed_reps():
    from copy import deepcopy
    from backend.main import app
    from backend.routers import auth, planner

    client = TestClient(app)
    token = "tok-realign-no-dup"
    email = "realign.nodup@fitsense.local"
    saved_profiles = {}
    with (
        patch.dict(auth.SESSION_TOKENS, {token: {"user_email": email, "is_logged_in": True}}),
        patch.dict(planner.USER_SCHEDULES, {email: deepcopy(planner.DEFAULT_WEEKLY_SCHEDULE)}),
        patch("backend.routers.profile.load_profile", lambda e: saved_profiles.get(e)),
        patch("backend.routers.profile.save_profile", lambda e, data: saved_profiles.__setitem__(e, data)),
        patch("backend.routers.planner.load_profile", lambda e: saved_profiles.get(e)),
    ):
        res = client.put("/api/profile", json={
            "name": "Knee Bodyweight User",
            "email": email,
            "age": 22,
            "gender": "Nam",
            "height_cm": 170.0,
            "weight_kg": 65.0,
            "days_per_week": 4,
            "session_duration_minutes": 45,
            "goal": "Sức bền",
            "fitness_level": "Beginner (Người mới bắt đầu)",
            "environment": "Tại nhà (Home Workout)",
            "restrictions": ["Khớp gối yếu (Tránh Squat quá sâu, Jumping)"],
            "equipment": ["Không có dụng cụ (Chỉ tập Bodyweight)"],
        }, headers={"X-FitSense-Session": token})
        assert res.status_code == 200, res.text

        week = client.get("/api/planner/week", headers={"X-FitSense-Session": token}).json()["schedule"]
        catalog_by_id = {ex["id"]: ex for ex in planner.get_catalog()}
        for day in week:
            if day.get("is_rest"):
                continue
            exs = day.get("exercises", [])
            ids = [ex.get("id") for ex in exs if ex.get("id")]
            assert len(ids) == len(set(ids)), f"Duplicate exercises found in {day['day']}: {ids}"
            for ex in exs:
                cat = catalog_by_id.get(ex.get("id"), {})
                assert "knee" not in cat.get("avoid_if", []), f"Unsafe knee exercise kept in {day['day']}: {ex}"
                assert not set(cat.get("equipment", [])), f"Non-bodyweight exercise kept in {day['day']}: {ex}"
                if not planner._is_timed_exercise_id(ex.get("id")):
                    assert not planner._is_timed_reps_value(ex.get("reps")), (
                        f"Stale timed reps on rep-based exercise in {day['day']}: {ex}"
                    )


def test_frontend_modules_use_single_api_module_specifier():
    import re
    from pathlib import Path

    js_root = Path(__file__).resolve().parents[1] / "frontend" / "js"
    expected_versions = {
        "api.js": "api.js?v=3.0.4",
        "capybara.js": "capybara.js?v=3.0.14",
        "capybara_chat.js": "capybara_chat.js?v=3.0.16",
        "toast.js": "toast.js?v=3.0.2",
    }
    import_re = re.compile(r"""(?:from\s+|import\()\s*["']([^"']*(?:api|capybara|capybara_chat|toast)\.js[^"']*)["']""")
    seen: dict[str, set[str]] = {name: set() for name in expected_versions}
    for path in js_root.rglob("*.js"):
        text = path.read_text(encoding="utf-8")
        for match in import_re.finditer(text):
            spec = match.group(1)
            filename = spec.split("/")[-1]
            base = filename.split("?", 1)[0]
            if base in expected_versions:
                assert filename == expected_versions[base], (
                    f"{path} imports {spec} instead of {expected_versions[base]}"
                )
                seen[base].add(filename)
    for base, expected in expected_versions.items():
        assert seen[base] == {expected}, f"Unexpected specifiers for {base}: {seen[base]}"


def test_session_finish_records_multi_exercise_breakdown_for_evaluation_and_heatmap():
    from backend.main import app
    from backend.routers import auth, progress, session

    client = TestClient(app)
    token = "tok-multi-ex-breakdown"
    email = "multi.ex@fitsense.local"
    saved_history = []
    saved_evals = []
    with (
        patch.dict(auth.SESSION_TOKENS, {token: {"user_email": email, "is_logged_in": True}}),
        patch.object(progress, "WORKOUT_HISTORY", saved_history),
        patch.object(progress, "EVALUATION_HISTORY", saved_evals),
        patch.dict(session.ACTIVE_SESSIONS, {}, clear=True),
    ):
        # 1) Manual multi-exercise payload records exercises breakdown + fuels per-exercise evaluation & heatmap
        start_res = client.post("/api/session/start", json={
            "exercise_id": "squat",
            "target_reps": 12,
            "day": "Thứ 3",
            "total_sets": 3,
            "mode": "manual",
            "exercise_list": [
                {"id": "squat", "name": "Squat Thể dục", "sets": 3, "reps": 12},
                {"id": "glute_bridge", "name": "Glute Bridge", "sets": 3, "reps": 20},
            ],
        })
        assert start_res.status_code == 200
        sid = start_res.json()["session_id"]

        fin_res = client.post("/api/session/finish", json={
            "session_id": sid,
            "exercise_id": "squat",
            "completed_reps": 35,
            "duration_seconds": 120,
            "active_seconds": 120,
            "rpe": 7,
            "outcome": "completed",
            "exercises": [
                {"id": "squat", "name": "Squat Thể dục", "reps": 15, "target_reps": 36, "primary_muscle": "Đùi trước"},
                {"id": "glute_bridge", "name": "Glute Bridge", "reps": 20, "target_reps": 60, "primary_muscle": "Mông"},
            ],
        })
        assert fin_res.status_code == 200
        record = fin_res.json()["record"]
        assert [e["id"] for e in record["exercises"]] == ["squat", "glute_bridge"]
        assert record["exercises"][0]["completion_rate"] == 41.7
        assert record["exercises"][1]["completion_rate"] == 33.3

        eval_res = client.post("/api/progress/evaluate", json={
            "session_id": record["id"],
            "scope": "exercise",
            "exercise_id": "glute_bridge",
            "exercise_name": "Glute Bridge",
            "completion_rate": 33.3,
            "rpe": 6,
            "soreness": [],
            "doms_severity": "moderate",
            "satisfaction": "satisfied",
            "auto_apply": False,
        }, headers={"X-FitSense-Session": token})
        assert eval_res.status_code == 200

        heatmap_res = client.get("/api/progress/heatmap")
        assert heatmap_res.status_code == 200
        muscles = {m["muscle_key"]: m["recovery_pct"] for m in heatmap_res.json()["muscles"]}
        assert muscles["quads"] < 100.0
        assert muscles["glutes"] < 100.0

        # 2) AI mode with set_reps across switched exercises also populates exercises
        ai_start = client.post("/api/session/start", json={
            "exercise_id": "pushup",
            "target_reps": 10,
            "total_sets": 3,
            "mode": "ai",
            "exercise_list": [
                {"id": "push_up", "name": "Hít đất chuẩn", "sets": 3, "reps": 10},
                {"id": "plank", "name": "Plank Tĩnh", "sets": 3, "reps": 30},
            ],
        })
        ai_sid = ai_start.json()["session_id"]
        for fid, ang in enumerate((170.0, 130.0, 85.0, 120.0, 165.0), start=1):
            client.post("/api/session/fsm-rep", json={
                "session_id": ai_sid,
                "angle": ang,
                "landmark_type": "elbow",
                "frame_id": fid,
            })
        client.post("/api/session/switch-exercise", json={
            "session_id": ai_sid,
            "exercise_id": "plank",
            "target_reps": 30,
            "current_set": 1,
            "total_sets": 3,
            "exercise_index": 1,
        })
        ai_fin = client.post("/api/session/finish", json={
            "session_id": ai_sid,
            "exercise_id": "plank",
            "completed_reps": 1,
            "duration_seconds": 30,
            "rpe": 6,
            "outcome": "completed",
        })
        assert ai_fin.status_code == 200
        ai_ex = ai_fin.json()["record"]["exercises"]
        assert len(ai_ex) == 1 and ai_ex[0]["id"] == "pushup" and ai_ex[0]["reps"] == 1

        # 3) Zero-rep zero-duration session yields no exercises so heatmap stays un-fatigued
        z_start = client.post("/api/session/start", json={"exercise_id": "squat", "target_reps": 10, "mode": "manual"})
        z_fin = client.post("/api/session/finish", json={
            "session_id": z_start.json()["session_id"],
            "exercise_id": "squat",
            "completed_reps": 0,
            "duration_seconds": 0,
            "outcome": "abandoned",
        })
        assert z_fin.status_code == 200
        assert "exercises" not in z_fin.json()["record"]


def test_auth_config_exposes_is_default_client_id(monkeypatch, tmp_path):
    from backend.main import app

    monkeypatch.setattr(auth, "OAUTH_CONFIG_FILE", tmp_path / "missing_oauth.json")
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    client = TestClient(app)
    res = client.get("/api/auth/config")
    assert res.status_code == 200
    body = res.json()
    assert body["google_auth_enabled"] is True
    assert body["is_default_client_id"] is True

    monkeypatch.setenv("GOOGLE_CLIENT_ID", auth.DEFAULT_GOOGLE_CLIENT_ID)
    res_default = client.get("/api/auth/config")
    assert res_default.status_code == 200
    assert res_default.json()["is_default_client_id"] is True

    monkeypatch.setenv("GOOGLE_CLIENT_ID", "999999-custom.apps.googleusercontent.com")
    res_custom = client.get("/api/auth/config")
    assert res_custom.status_code == 200
    assert res_custom.json()["is_default_client_id"] is False
    assert res_custom.json()["google_client_id"] == "999999-custom.apps.googleusercontent.com"


def test_frontend_css_has_no_undefined_variables():
    import re
    from pathlib import Path

    css_dir = Path(__file__).resolve().parents[1] / "frontend" / "css"
    css_text = "\n".join(p.read_text(encoding="utf-8") for p in css_dir.glob("*.css"))
    defined = set(re.findall(r"(--[a-zA-Z0-9_-]+)\s*:", css_text))
    used = set(re.findall(r"var\(\s*(--[a-zA-Z0-9_-]+)", css_text))
    missing = sorted(used - defined)
    assert missing == [], f"Undefined CSS variables: {missing}"


def test_progress_persists_per_user_across_switches_and_restart():
    progress.reset_progress_state()
    session.ACTIVE_SESSIONS.clear()
    with auth._SESSION_LOCK:
        auth.SESSION_TOKENS.clear()
        auth.CURRENT_SESSION["user_email"] = None
        auth.CURRENT_SESSION["is_logged_in"] = False

    client_a = TestClient(app)
    client_b = TestClient(app)

    reg_a = client_a.post("/api/auth/register", json={
        "name": "User Alpha",
        "email": "alpha.persist@fitsense.vn",
        "password": "Password123",
    })
    assert reg_a.status_code == 200
    tok_a = reg_a.json()["session_token"]

    start_res = client_a.post("/api/session/start", json={
        "exercise_id": "squat",
        "target_reps": 10,
        "mode": "manual",
        "day": "Thứ 2",
    }, headers={"X-FitSense-Session": tok_a})
    assert start_res.status_code == 200
    sid = start_res.json()["session_id"]

    fin_res = client_a.post("/api/session/finish", json={
        "session_id": sid,
        "exercise_id": "squat",
        "completed_reps": 10,
        "duration_seconds": 660,
        "active_seconds": 660,
        "outcome": "completed",
        "rpe": 6,
    }, headers={"X-FitSense-Session": tok_a})
    assert fin_res.status_code == 200
    workout_id = fin_res.json()["record"]["id"]

    eval_res = client_a.post("/api/progress/evaluate", json={
        "session_id": workout_id,
        "completion_rate": 100,
        "rpe": 6,
        "auto_apply": False,
    }, headers={"X-FitSense-Session": tok_a})
    assert eval_res.status_code == 200

    # User B signs up -> clean empty progress & does not erase User A's persisted records
    reg_b = client_b.post("/api/auth/register", json={
        "name": "User Beta",
        "email": "beta.persist@fitsense.vn",
        "password": "Password123",
    })
    assert reg_b.status_code == 200
    tok_b = reg_b.json()["session_token"]
    assert client_b.get("/api/progress/history", headers={"X-FitSense-Session": tok_b}).json()["count"] == 0
    assert client_b.get("/api/progress/evaluations", headers={"X-FitSense-Session": tok_b}).json()["count"] == 0

    # User A queries again while User B was active -> User A's history & evaluation are restored
    hist_a = client_a.get("/api/progress/history", headers={"X-FitSense-Session": tok_a}).json()
    evals_a = client_a.get("/api/progress/evaluations", headers={"X-FitSense-Session": tok_a}).json()
    assert hist_a["count"] == 1
    assert evals_a["count"] == 1

    # Simulate server restart (in-memory state wiped) then User A logs in again
    progress.reset_progress_state()
    with auth._SESSION_LOCK:
        auth.SESSION_TOKENS.clear()
        auth.CURRENT_SESSION["user_email"] = None
        auth.CURRENT_SESSION["is_logged_in"] = False

    client_a2 = TestClient(app)
    login_a = client_a2.post("/api/auth/login", json={
        "email": "alpha.persist@fitsense.vn",
        "password": "Password123",
    })
    assert login_a.status_code == 200
    tok_a2 = login_a.json()["session_token"]
    assert client_a2.get("/api/progress/history", headers={"X-FitSense-Session": tok_a2}).json()["count"] == 1
    assert client_a2.get("/api/progress/evaluations", headers={"X-FitSense-Session": tok_a2}).json()["count"] == 1


def test_profile_dir_patch_and_dotenv_setdefault(tmp_path, monkeypatch):
    import os
    from backend.main import _load_dotenv

    patched_dir = tmp_path / "profiles"
    sample_profile = {
        "name": "Patched User",
        "email": "patched.dir@fitsense.vn",
        "goal": "Tăng cơ & Sức mạnh",
        "fitness_level": "Beginner (Người mới bắt đầu)",
        "environment": "Tại nhà (Home Workout)",
        "age": 24,
        "gender": "Nam",
        "height_cm": 170.0,
        "weight_kg": 65.0,
        "days_per_week": 4,
        "session_duration_minutes": 45,
        "restrictions": ["Không có hạn chế nào (Thể trạng hoàn toàn khỏe mạnh)"],
        "equipment": ["Không có dụng cụ (Chỉ tập Bodyweight)"],
    }
    with patch.object(profile_mod, "PROFILE_DIR", patched_dir):
        saved_path = profile_mod.save_profile("patched.dir@fitsense.vn", sample_profile)
        assert saved_path.parent == patched_dir
        assert profile_mod.load_profile("patched.dir@fitsense.vn")["name"] == "Patched User"

    env_file = tmp_path / ".env"
    env_file.write_text("# comment\nOLLAMA_MODEL='from-dotenv'\nTEST_DOTENV_ONLY=\"hello\"\n", encoding="utf-8")
    monkeypatch.setenv("OLLAMA_MODEL", "")
    monkeypatch.delenv("TEST_DOTENV_ONLY", raising=False)
    _load_dotenv(env_file)
    assert os.environ["OLLAMA_MODEL"] == ""
    assert os.environ["TEST_DOTENV_ONLY"] == "hello"


def test_auth_switch_local_google_avatar_and_focus_ring_regressions():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "frontend"
    app_js = (root / "js" / "app.js").read_text(encoding="utf-8")
    css = (root / "css" / "style.css").read_text(encoding="utf-8")

    # A2-04: account switch resets all cached SPA views and forces active view refresh
    for view_name in ("DashboardView", "PlannerView", "LibraryView", "ProgressView", "ProfileView"):
        assert f"{view_name}.resetState();" in app_js
    for view_file in ("dashboard.js", "planner.js", "library.js", "profile.js", "progress.js"):
        view_src = (root / "js" / "views" / view_file).read_text(encoding="utf-8")
        assert "resetState()" in view_src, f"Missing resetState() in {view_file}"
    assert "this.resetUserViewCaches();" in app_js
    assert 'this.switchView(VIEWS[initialHash] ? initialHash : "dashboard", true, true)' in app_js

    # A2-05: real Google OAuth chooser on configured client + no hardcoded personal seeds + onboarding avatar fallback
    assert "!this.useLocalGoogleChooser && this.googleClientId && window.google?.accounts?.oauth2" in app_js
    assert "this.useLocalGoogleChooser = !clientId;" in app_js
    assert "nntkhanh2540" not in app_js
    assert "nguyenkhanhyu07" not in app_js
    assert "_renderAvatarNode" in app_js
    assert 'img.addEventListener("error"' in app_js
    assert "onboardAvatar" in app_js

    # S1-06: accessible focus-visible ring not suppressed globally by outline: none !important
    assert "button:focus-visible" in css
    assert "outline: none !important;" not in css


def test_audit_regression_catalog_persistence_auth_security_and_dom_safety(tmp_path):
    import json
    from copy import deepcopy
    from pathlib import Path
    from backend.main import app
    from backend import weekly_action_storage
    from backend.routers import auth, exercises, planner, progress, session
    from src.planner_generation import extract_supported_profile_filters, profile_goal_id
    import src.profile as profile_mod

    repo_root = Path(__file__).resolve().parents[1]

    # 1) Zero git merge conflict markers anywhere in source or tests
    for folder in ("backend", "frontend/js", "frontend/css", "src", "tests"):
        for file_path in (repo_root / folder).rglob("*"):
            if file_path.is_file() and file_path.suffix in {".py", ".js", ".mjs", ".css", ".html"}:
                content = file_path.read_text(encoding="utf-8", errors="ignore")
                assert not any(line.startswith(("<<<<<<< ", "=======\n", "=======\r", ">>>>>>> ")) for line in content.splitlines(True)), f"Conflict marker found in {file_path}"

    # 2) All default weekly exercises map to valid catalog IDs and default profile goal maps cleanly
    catalog_ids = {ex["id"] for ex in exercises.get_catalog()}
    for day in planner.DEFAULT_WEEKLY_SCHEDULE:
        for ex in day.get("exercises", []):
            assert ex["id"] in catalog_ids, f"Missing catalog id {ex['id']} in {day['day']}"
    assert profile_goal_id("Tăng cơ & Sức mạnh") == "endurance"
    _, wrist_limits = extract_supported_profile_filters({"restrictions": ["Bắp tay săn chắc", "Cổ tay đau"]})
    assert wrist_limits == {"wrist"}

    # 3) Worker bitmap close, safe toast/modal/library DOM, and logout cleanup
    worker_js = (repo_root / "frontend/js/workers/pose_landmarker.worker.js").read_text(encoding="utf-8")
    toast_js = (repo_root / "frontend/js/components/toast.js").read_text(encoding="utf-8")
    modal_js = (repo_root / "frontend/js/components/modal.js").read_text(encoding="utf-8")
    app_js = (repo_root / "frontend/js/app.js").read_text(encoding="utf-8")
    workout_js = (repo_root / "frontend/js/views/workout.js").read_text(encoding="utf-8")
    assert "if (!detector) {\n    data.bitmap.close();" in worker_js
    assert ".innerHTML" not in toast_js
    assert ".innerHTML" not in modal_js
    assert "WorkoutView.leave();" in app_js
    assert "fitsense_welcome_shown" in app_js
    assert "DashboardView.lastRenderTime = 0;" in app_js
    assert "this.recordManualActivity()" in workout_js

    # 4) Planner disk persistence without prior Capybara file + scrypt + session isolation & ownership
    with (
        patch.object(auth, "USERS_FILE", tmp_path / "users.json"),
        patch.object(profile_mod, "PROFILE_DIR", tmp_path / "profiles"),
        patch.object(weekly_action_storage, "STORE", tmp_path / "api_weekly_plans"),
        patch.object(progress, "PROGRESS_STORE", tmp_path / "api_progress"),
    ):
        planner.USER_SCHEDULES.clear()
        planner.USER_WEEK_NUMBERS.clear()
        planner._LOADED_PLAN_WEEKS.clear()
        session.ACTIVE_SESSIONS.clear()
        with auth._SESSION_LOCK:
            auth.SESSION_TOKENS.clear()
            auth.CURRENT_SESSION["user_email"] = None
            auth.CURRENT_SESSION["is_logged_in"] = False

        client_a = TestClient(app)
        client_b = TestClient(app)

        reg = client_a.post("/api/auth/register", json={
            "name": "Planner Saver",
            "email": "saver@fitsense.vn",
            "password": "Password123",
        })
        assert reg.status_code == 200
        tok_a = reg.json()["session_token"]
        users_saved = json.loads((tmp_path / "users.json").read_text(encoding="utf-8"))
        assert users_saved["saver@fitsense.vn"]["password_hash"].startswith("scrypt$")

        # Update day on planner persists to disk even before any Capybara action
        upd = client_a.post("/api/planner/update-day", headers={"X-FitSense-Session": tok_a}, json={
            "day": "Thứ 2",
            "focus": "Custom Saved Focus",
            "is_rest": False,
            "exercises": [{"id": "squat", "name": "Squat", "sets": 3, "reps": "15"}],
        })
        assert upd.status_code == 200
        planner.USER_SCHEDULES.clear()
        reloaded = client_a.get("/api/planner/week", headers={"X-FitSense-Session": tok_a})
        assert reloaded.status_code == 200
        assert reloaded.json()["schedule"][0]["focus"] == "Custom Saved Focus"

        # Google onboarding cannot overwrite existing registered email (409), Google-only user rejects password login (401)
        g_reg = client_b.post("/api/auth/google/complete-registration", json={
            "email": "onlygoogle@gmail.com",
            "name": "Only Google",
        })
        assert g_reg.status_code == 200
        tok_b = g_reg.json()["session_token"]
        dup_g = client_b.post("/api/auth/google/complete-registration", json={
            "email": "saver@fitsense.vn",
            "name": "Hijack Attempt",
        })
        assert dup_g.status_code == 409
        pw_login = TestClient(app).post("/api/auth/login", json={
            "email": "onlygoogle@gmail.com",
            "password": "Password123",
        })
        assert pw_login.status_code == 401

        # Cross-user workout session access blocked (403)
        s_start = client_a.post("/api/session/start", headers={"X-FitSense-Session": tok_a}, json={
            "exercise_id": "squat", "target_reps": 10, "mode": "manual",
        })
        sid = s_start.json()["session_id"]
        hijack_summary = client_b.get(f"/api/session/summary/{sid}", headers={"X-FitSense-Session": tok_b})
        assert hijack_summary.status_code == 403

        # User B logging out while User A has loaded progress must NOT clear User A's in-memory progress if active
        progress.load_user_progress_state("saver@fitsense.vn")
        client_b.post("/api/auth/logout", headers={"X-FitSense-Session": tok_b})
        assert progress._CURRENT_PROGRESS_EMAIL == "saver@fitsense.vn"


def test_equipment_realignment_mixed_timed_manual_finish_and_dynamic_weekly_volume(tmp_path):
    from backend.routers import auth, planner, progress
    from backend import weekly_action_storage
    from src import profile as profile_mod

    with (
        patch.object(auth, "USERS_FILE", tmp_path / "users.json"),
        patch.object(profile_mod, "PROFILE_DIR", tmp_path / "profiles"),
        patch.object(progress, "PROGRESS_STORE", tmp_path / "progress"),
        patch.object(weekly_action_storage, "STORE", tmp_path / "plans"),
    ):
        auth.SESSION_TOKENS.clear()
        auth.CURRENT_SESSION.clear()
        planner.USER_SCHEDULES.clear()
        progress.WORKOUT_HISTORY.clear()
        progress.EVALUATION_HISTORY.clear()
        progress.IS_DEMO_PROGRESS_LOADED = False
        progress._CURRENT_PROGRESS_EMAIL = None

        client = TestClient(app)
        reg = client.post("/api/auth/register", json={
            "name": "Equip Tester",
            "email": "equip@fitsense.vn",
            "password": "Password123",
            "restrictions": ["Không có hạn chế nào (Thể trạng hoàn toàn khỏe mạnh)"],
            "equipment": ["Thảm yoga/thể dục", "Ghế tựa / Điểm tựa cao"],
        })
        assert reg.status_code == 200
        headers = {"X-FitSense-Session": reg.json()["session_token"]}

        # Inject a chair-requiring exercise (tricep_dip) into schedule, then switch to Bodyweight only
        client.post("/api/planner/update-day", headers=headers, json={
            "day": "Thứ 2",
            "focus": "Thân trên",
            "is_rest": False,
            "exercises": [{"id": "tricep_dip", "name": "Dips trên ghế", "sets": 3, "reps": "10", "equipment": "Ghế tựa / Điểm tựa cao"}],
        })
        prof_res = client.put("/api/profile", headers=headers, json={
            "name": "Equip Tester",
            "email": "equip@fitsense.vn",
            "restrictions": ["Không có hạn chế nào (Thể trạng hoàn toàn khỏe mạnh)"],
            "equipment": ["Không có dụng cụ (Chỉ tập Bodyweight)"],
        })
        assert prof_res.status_code == 200
        assert prof_res.json()["schedule_updated"] is True
        updated_sched = client.get("/api/planner/week", headers=headers).json()["schedule"]
        mon_ids = [ex["id"] for ex in updated_sched[0]["exercises"]]
        assert "tricep_dip" not in mon_ids

        # Mixed rep + timed manual finish preserves reps=16 and completion_rate=100.0
        s_start = client.post("/api/session/start", headers=headers, json={
            "exercise_id": "push_up",
            "target_reps": 8,
            "total_sets": 2,
            "mode": "manual",
            "exercise_list": [
                {"id": "push_up", "name": "Hít đất chuẩn", "sets": 2, "reps": 8},
                {"id": "plank", "name": "Plank khuỷu tay", "sets": 2, "reps": "30s"},
            ],
        })
        sid = s_start.json()["session_id"]
        fin = client.post("/api/session/finish", headers=headers, json={
            "session_id": sid,
            "exercise_id": "push_up",
            "completed_reps": 16,
            "duration_seconds": 65,
            "rpe": 6,
            "outcome": "completed",
            "exercises": [
                {"id": "push_up", "name": "Hít đất chuẩn", "reps": 16, "target_reps": 16},
                {"id": "plank", "name": "Plank khuỷu tay", "reps": 0, "duration_sec": 60, "target_duration_sec": 60, "is_timed": True},
            ],
        })
        assert fin.status_code == 200
        rec = fin.json()["record"]
        assert rec["reps"] == 16
        assert rec["completion_rate"] == 100.0

        # Add an abandoned session and verify stats exclude it from completed totals/PRs while weekly_volume is dynamic
        ab_start = client.post("/api/session/start", headers=headers, json={
            "exercise_id": "squat", "target_reps": 10, "mode": "manual",
        }).json()["session_id"]
        client.post("/api/session/finish", headers=headers, json={
            "session_id": ab_start, "exercise_id": "squat", "completed_reps": 99,
            "duration_seconds": 60, "outcome": "abandoned",
        })
        stats = client.get("/api/progress/stats", headers=headers).json()
        assert stats["total_workouts"] == 1
        assert stats["abandoned_workouts"] == 1
        assert stats["total_reps"] == 16
        assert stats["personal_records"]["Standard Push-up"] == "16 reps"
        assert stats["personal_records"]["Plank Tĩnh"] == "1p 0s"
        assert stats["personal_records"]["Squat Thể dục"] == "Chưa ghi nhận"
        assert stats["weekly_volume"][-1]["reps"] == 16

    def test_pushup_session_counts_soft_lockout_and_fast_up_transitions(self):
        with patch.dict(session.ACTIVE_SESSIONS, {}, clear=True):
            start = self.client.post("/api/session/start", json={
                "exercise_id": "push_up", "target_reps": 5, "total_sets": 1,
            })
            self.assertEqual(start.status_code, 200)
            session_id = start.json()["session_id"]

            frame_id = 0
            # First 3 reps realistic 2D curve (144 -> 125 -> 105 -> 120 -> 144), last 2 reps fast bounce 105 -> 144
            sequences = [
                (144, 125, 105, 120, 144),
                (144, 125, 105, 120, 144),
                (144, 125, 105, 120, 144),
                (144, 105, 144),
                (144, 105, 144),
            ]
            last = None
            for seq in sequences:
                for angle in seq:
                    frame_id += 1
                    res = self.client.post("/api/session/fsm-rep", json={
                        "session_id": session_id,
                        "angle": angle,
                        "landmark_type": "elbow",
                        "current_set": 1,
                        "exercise_index": 0,
                        "frame_id": frame_id,
                    })
                    self.assertEqual(res.status_code, 200, res.text)
                    last = res.json()
            self.assertEqual(last["rep_count"], 5)
            self.assertTrue(last["set_target_reached"])

            # A 6th push-up cycle after target_reps=5 is reached must never increment to 6
            for angle in (144, 120, 92, 125, 148):
                frame_id += 1
                extra = self.client.post("/api/session/fsm-rep", json={
                    "session_id": session_id,
                    "angle": angle,
                    "landmark_type": "elbow",
                    "current_set": 1,
                    "exercise_index": 0,
                    "frame_id": frame_id,
                })
                self.assertEqual(extra.status_code, 200, extra.text)
                body = extra.json()
                self.assertEqual(body["rep_count"], 5)
                self.assertFalse(body["rep_incremented"])
                self.assertTrue(body["set_target_reached"])


def test_realign_and_restructure_avoid_duplicate_exercises_and_auto_repair(tmp_path):
    from copy import deepcopy
    from datetime import date, timedelta
    from backend import weekly_action_storage
    from backend.routers import planner
    from src.adaptive_weekly_plan import restructure_schedule_for_new_week
    from src.exercise_library import TIMED_EXERCISE_IDS

    catalog = planner.get_catalog()
    cat_by_id = {c["id"]: c for c in catalog}

    with (
        patch.object(weekly_action_storage, "STORE", tmp_path / "api_weekly_plans"),
        patch.dict(planner.USER_SCHEDULES, {}, clear=True),
        patch.dict(planner.USER_WEEK_NUMBERS, {}, clear=True),
        patch.dict(planner._LOADED_PLAN_WEEKS, {}, clear=True),
    ):
        email = "dedup.realign@fitsense.vn"
        planner.USER_SCHEDULES[email] = deepcopy(planner.DEFAULT_WEEKLY_SCHEDULE)

        # 1) Bodyweight-only realign: zero same-day duplicates, split-aware substitutions, no "45s" on rep exercises
        bw_profile = {
            "equipment": ["Không có dụng cụ (Chỉ tập Bodyweight)"],
            "restrictions": ["Không có hạn chế nào (Thể trạng hoàn toàn khỏe mạnh)"],
        }
        changes = planner.realign_schedule_with_profile(email, bw_profile)
        assert changes
        realigned = planner.USER_SCHEDULES[email]
        for day in realigned:
            ids = [e["id"] for e in day.get("exercises", [])]
            assert len(ids) == len(set(ids)), f"Duplicate IDs in {day['day']}: {ids}"
            for ex in day.get("exercises", []):
                if isinstance(ex.get("reps"), str) and ex["reps"].strip().lower().endswith("s"):
                    assert ex["id"] in TIMED_EXERCISE_IDS, f"Timed reps remained on {ex}"

        push_day = next(d for d in realigned if d["day"] == "Thứ 2")
        pull_day = next(d for d in realigned if d["day"] == "Thứ 5")
        assert [e["id"] for e in push_day["exercises"]] == ["push_up", "wall_push_up", "jumping_jack"]
        assert [e["id"] for e in pull_day["exercises"]] == ["standing_w_raise", "self_resisted_curl"]

        # 2) Order independence + Bodyweight-only with knee/wrist limits
        for restrictions, forbidden_tag in (
            (["Khớp gối yếu (Tránh Squat quá sâu, Jumping)"], "knee"),
            (["Cổ tay đau (Tránh Hít đất áp lực cao, Plank thẳng tay)"], "wrist"),
        ):
            email_lim = f"lim.{forbidden_tag}@fitsense.vn"
            plan_rev = deepcopy(planner.DEFAULT_WEEKLY_SCHEDULE)
            plan_rev[0]["exercises"] = [
                deepcopy(plan_rev[0]["exercises"][1]),  # bench_dip first
                deepcopy(plan_rev[0]["exercises"][0]),  # push_up second
                deepcopy(plan_rev[0]["exercises"][2]),  # plank third
            ]
            planner.USER_SCHEDULES[email_lim] = plan_rev
            planner.realign_schedule_with_profile(
                email_lim,
                {"equipment": ["Không có dụng cụ (Chỉ tập Bodyweight)"], "restrictions": restrictions},
            )
            for day in planner.USER_SCHEDULES[email_lim]:
                ids = [e["id"] for e in day.get("exercises", [])]
                assert len(ids) == len(set(ids)), f"Duplicate IDs under {forbidden_tag} in {day['day']}: {ids}"
                for ex in day.get("exercises", []):
                    cat = cat_by_id.get(ex["id"])
                    if cat:
                        assert forbidden_tag not in cat.get("avoid_if", [])
                        if "Thay thế" in (ex.get("substitute") or ""):
                            assert cat.get("equipment", []) == []

        # 3) Legacy auto-duplicated saved plan is repaired on load, while manual duplicates are untouched
        legacy_email = "legacy.dup@fitsense.vn"
        legacy_plan = deepcopy(planner.DEFAULT_WEEKLY_SCHEDULE)
        pull_idx = next(i for i, d in enumerate(legacy_plan) if d["day"] == "Thứ 5")
        legacy_plan[pull_idx]["exercises"] = [
            deepcopy(legacy_plan[pull_idx]["exercises"][0]),
            {
                "id": "standing_w_raise",
                "name": "Đưa tay chữ W đứng",
                "sets": 3,
                "reps": "15",
                "rest_sec": 45,
                "primary_muscle": "Lưng / xô, Vai",
                "secondary_muscle": "Tay sau",
                "equipment": "Bodyweight",
                "difficulty": "Beginner",
                "substitute": "Thay thế cho Superman giữ tĩnh (Superman Hold) do thiếu dụng cụ (Thảm)",
            },
        ]
        # Manual duplicate without auto-substitute prefix on Thứ 6
        fri_idx = next(i for i, d in enumerate(legacy_plan) if d["day"] == "Thứ 6")
        legacy_plan[fri_idx]["exercises"] = [
            deepcopy(legacy_plan[fri_idx]["exercises"][0]),
            deepcopy(legacy_plan[fri_idx]["exercises"][0]),
        ]
        today_ref = date.today()
        weekly_action_storage.save_plan(legacy_email, legacy_plan, today_ref)
        with patch("backend.routers.planner._safe_load_profile", return_value=bw_profile):
            loaded = planner.get_user_schedule(legacy_email, today=today_ref)
        assert [e["id"] for e in loaded[pull_idx]["exercises"]] == ["standing_w_raise", "self_resisted_curl"]
        assert [e["id"] for e in loaded[fri_idx]["exercises"]] == ["jumping_jack", "jumping_jack"]
        persisted = weekly_action_storage.read_plan(legacy_email, today_ref)
        assert [e["id"] for e in persisted[pull_idx]["exercises"]] == ["standing_w_raise", "self_resisted_curl"]

        # 4) Weekly restructure avoids same-day duplicates on both profile alignment & RPE >= 9 downgrade
        curr_plan = deepcopy(planner.DEFAULT_WEEKLY_SCHEDULE)
        curr_plan[0]["exercises"] = [
            {"id": "push_up", "name": "Hít đất chuẩn", "sets": 3, "reps": "12", "rest_sec": 60, "difficulty": "Intermediate"},
            {"id": "bench_dip", "name": "Dips trên ghế", "sets": 3, "reps": "12", "rest_sec": 60, "difficulty": "Beginner"},
            {"id": "wall_push_up", "name": "Hít đất vào tường", "sets": 3, "reps": "12", "rest_sec": 60, "difficulty": "Beginner"},
        ]
        prev_day = (today_ref - timedelta(days=today_ref.weekday() + 3)).isoformat()
        new_plan, _ = restructure_schedule_for_new_week(
            curr_plan,
            week_number=2,
            workouts=[{
                "actual_date": prev_day,
                "completion_rate": 85.0,
                "rpe": 8.0,
                "exercises": [{"id": "push_up", "name": "Hít đất chuẩn", "rpe": 9.5, "completion_rate": 70.0}],
            }],
            evaluations=[],
            profile=bw_profile,
            catalog=catalog,
            reference_date=today_ref,
        )
        for day in new_plan:
            ids = [e["id"] for e in day.get("exercises", [])]
            assert len(ids) == len(set(ids)), f"Duplicate IDs after weekly restructure in {day['day']}: {ids}"


def test_session_switch_ready_state_honest_depth_and_calf_raise_classification():
    from backend.main import app
    from backend.routers import session

    assert session._uses_elbow_angle("calf_raise") is False
    assert session._uses_elbow_angle("standing_w_raise") is True
    assert session._uses_elbow_angle("push_up") is True

    client = TestClient(app)
    with patch.dict(session.ACTIVE_SESSIONS, {}, clear=True):
        start = client.post("/api/session/start", json={
            "exercise_id": "squat",
            "target_reps": 5,
            "total_sets": 2,
            "exercise_list": [
                {"id": "squat", "name": "Squat", "sets": 2, "reps": 5},
                {"id": "push_up", "name": "Push-up", "sets": 2, "reps": 5},
            ],
        })
        assert start.status_code == 200
        sid = start.json()["session_id"]

        # WAITING_FOR_UP reports depth_pct == 0.0 (never 100%)
        lost = client.post("/api/session/fsm-rep", json={
            "session_id": sid, "angle": None, "tracking_interrupted": True, "frame_id": 1,
        }).json()
        assert lost["state"] == "WAITING_FOR_UP"
        assert lost["depth_pct"] == 0.0

        while_waiting = client.post("/api/session/fsm-rep", json={
            "session_id": sid, "angle": 85.0, "frame_id": 2,
        }).json()
        assert while_waiting["state"] == "WAITING_FOR_UP"
        assert while_waiting["depth_pct"] == 0.0

        # switch-exercise resets immediately into ready STATE_UP
        sw = client.post("/api/session/switch-exercise", json={
            "session_id": sid,
            "exercise_id": "squat",
            "target_reps": 5,
            "current_set": 1,
            "total_sets": 2,
            "exercise_index": 0,
        })
        assert sw.status_code == 200
        assert sw.json()["state"] == "STATE_UP"

        # Near-bottom angle (> 92.0) must never report 100.0% depth
        near_bottom = client.post("/api/session/fsm-rep", json={
            "session_id": sid, "angle": 92.4, "frame_id": 3,
        }).json()
        assert near_bottom["depth_pct"] <= 99.0

        # Bottom angle (<= 92.0) hits 100.0%, and soft lockout 154° counts rep #1 cleanly
        at_bottom = client.post("/api/session/fsm-rep", json={
            "session_id": sid, "angle": 90.0, "frame_id": 4,
        }).json()
        assert at_bottom["state"] == "STATE_DOWN"
        assert at_bottom["depth_pct"] == 100.0

        soft_lock = client.post("/api/session/fsm-rep", json={
            "session_id": sid, "angle": 154.0, "frame_id": 5,
        }).json()
        assert soft_lock["rep_incremented"] is True
        assert soft_lock["rep_count"] == 1


def test_capybara_status_partial_workout_keeps_fair_streak_and_uses_partial_quote():
    from datetime import date
    from backend.main import app
    from backend.routers import capybara, progress

    client = TestClient(app)
    today_iso = date.today().isoformat()
    partial_history = [
        {
            "id": "partial-1",
            "actual_date": today_iso,
            "exercise_id": "squat",
            "exercise_name": "Squat Thể dục",
            "reps": 4,
            "completed_reps": 4,
            "duration_sec": 45,
            "completion_rate": 20.0,
            "status": "completed",
        }
    ]

    with patch.object(progress, "_resolve_progress_lists_for_request", return_value=(None, partial_history, [], False)):
        res = client.get("/api/capybara/status")
        assert res.status_code == 200
        data = res.json()
        assert data["has_worked_out_today"] is False
        assert data["mood"] == "reminder"
        assert data["quote"] in capybara.QUOTES_PARTIAL
        assert data["all_quotes"] == capybara.QUOTES_PARTIAL


if __name__ == "__main__":
    unittest.main()
