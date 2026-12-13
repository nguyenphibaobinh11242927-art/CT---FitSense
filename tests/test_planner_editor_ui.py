"""Regression tests for Weekly Planner custom lesson plan editor UI and validation."""

import os
import re
import unittest
from copy import deepcopy
from unittest.mock import patch

from fastapi.testclient import TestClient


class TestPlannerEditorUI(unittest.TestCase):
    """Verify planner editor combobox, number inputs, spinner removal, validation, and cache-busters."""

    @classmethod
    def setUpClass(cls):
        cls.base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        cls.planner_js_path = os.path.join(cls.base_dir, "frontend", "js", "views", "planner.js")
        cls.css_path = os.path.join(cls.base_dir, "frontend", "css", "style.css")
        cls.html_path = os.path.join(cls.base_dir, "frontend", "index.html")
        cls.app_js_path = os.path.join(cls.base_dir, "frontend", "js", "app.js")

    def test_planner_js_uses_custom_combobox_without_datalist(self):
        with open(self.planner_js_path, "r", encoding="utf-8") as f:
            js = f.read()

        self.assertNotIn("catalog-exercises-datalist", js)
        self.assertNotIn('list="catalog-exercises-datalist"', js)

        for token in (
            'class="ex-combobox"',
            'class="ex-combobox-toggle"',
            'role="combobox"',
            "planner-ex-dropdown",
            "getBoundingClientRect()",
            "showAll: true",
            "ArrowDown",
            "ArrowUp",
            "Escape",
            "escapeHtml(",
            "buildEditExerciseRowHtml(",
        ):
            self.assertIn(token, js)

    def test_planner_js_marks_all_four_numeric_inputs_and_validation_helpers(self):
        with open(self.planner_js_path, "r", encoding="utf-8") as f:
            js = f.read()

        for cls_name in (
            "ex-num-input ex-row-sets",
            "ex-num-input ex-row-reps",
            "ex-num-input ex-row-hold",
            "ex-num-input ex-row-rest",
        ):
            self.assertIn(cls_name, js)

        for token in (
            "parseStrictInt(",
            "validateRepsInput(",
            "is-invalid",
            'max="180"',
            "Sets phải là số nguyên từ 1 đến 10.",
            "Reps phải từ 1–100 hoặc dạng thời gian 5s–300s (vd: 45s).",
        ):
            self.assertIn(token, js)

    def test_css_hides_number_spinners_and_supports_two_digit_inputs(self):
        with open(self.css_path, "r", encoding="utf-8") as f:
            css = f.read()

        self.assertIn('#table-edit-day-exercises input[type="number"]::-webkit-outer-spin-button', css)
        self.assertIn('#table-edit-day-exercises input[type="number"]::-webkit-inner-spin-button', css)
        self.assertIn("-moz-appearance: textfield;", css)
        self.assertIn("appearance: textfield;", css)
        self.assertIn("#table-edit-day-exercises .form-control.is-invalid", css)

        num_block = re.search(r"#table-edit-day-exercises\s+\.ex-num-input\s*\{([^}]+)\}", css)
        self.assertIsNotNone(num_block)
        self.assertIn("min-width:", num_block.group(1))
        self.assertIn("text-align: center;", num_block.group(1))

        self.assertIn(".ex-combobox-menu", css)
        self.assertIn('[data-theme="light"] .ex-combobox-menu', css)

    def test_asset_cache_busters_bumped(self):
        with open(self.html_path, "r", encoding="utf-8") as f:
            html = f.read()
        with open(self.app_js_path, "r", encoding="utf-8") as f:
            app_js = f.read()

        self.assertIn("/css/style.css?v=3.1.5", html)
        self.assertIn("/js/app.js?v=3.1.19", html)
        self.assertIn("./views/planner.js?v=3.0.12", app_js)

        with open(self.planner_js_path, "r", encoding="utf-8") as f:
            planner_js = f.read()
        self.assertNotIn("AI Camera:", planner_js)
        self.assertIn("Tự do (Không dùng Camera AI)", planner_js)

    def test_cross_view_sync_contracts(self):
        with open(self.app_js_path, "r", encoding="utf-8") as f:
            app_js = f.read()
        workout_js_path = os.path.join(self.base_dir, "frontend", "js", "views", "workout.js")
        profile_js_path = os.path.join(self.base_dir, "frontend", "js", "views", "profile.js")
        progress_js_path = os.path.join(self.base_dir, "frontend", "js", "views", "progress.js")
        with open(workout_js_path, "r", encoding="utf-8") as f:
            workout_js = f.read()
        with open(profile_js_path, "r", encoding="utf-8") as f:
            profile_js = f.read()
        with open(progress_js_path, "r", encoding="utf-8") as f:
            progress_js = f.read()
        with open(self.planner_js_path, "r", encoding="utf-8") as f:
            planner_js = f.read()

        for token in (
            'document.addEventListener("capy:plan-updated", handleAppDataSync)',
            'document.addEventListener("capy:schedule-changed", handleAppDataSync)',
            "ProgressView.lastRenderTime = 0;",
            "ProfileView.profileData = null;",
            "WorkoutView.markScheduleDirty();",
            "WorkoutView.resetState();",
            "todayDay.exercises || [firstEx]",
        ):
            self.assertIn(token, app_js)

        for token in (
            "syncTodayScheduleIfIdle()",
            "markScheduleDirty()",
            "this.renderManualBulkList();",
            "resetState()",
        ):
            self.assertIn(token, workout_js)

        self.assertIn('Store.set("user", savedProfile);', profile_js)
        self.assertIn("#nav-user-chip .user-avatar", profile_js)
        self.assertIn("autoApplied: Boolean(autoApply)", progress_js)
        self.assertIn("lastAutoMuscle", planner_js)
        self.assertIn("muscleCustomized", planner_js)
        next_week_match = re.search(
            r"#btn-next-week.*?// Toggle upload custom plan box", planner_js, re.DOTALL
        )
        self.assertIsNotNone(next_week_match)
        self.assertIn("capy:schedule-changed", next_week_match.group(0))


class TestPlannerUpdateDayValidationAPI(unittest.TestCase):
    """Verify /api/planner/update-day strictly validates sets, reps, hold_seconds, and rest_sec."""

    @classmethod
    def setUpClass(cls):
        from backend.main import app
        cls.client = TestClient(app)

    def _headers_and_schedule(self, tag: str):
        from backend.routers import auth, planner

        email = f"planner-validate-{tag}@example.invalid"
        token = f"tok-planner-validate-{tag}"
        saved = deepcopy(planner.DEFAULT_WEEKLY_SCHEDULE)
        return email, {"X-FitSense-Session": token}, saved, auth, planner

    def test_rejects_invalid_sets_reps_hold_rest_without_overwriting_schedule(self):
        email, headers, saved, auth, planner = self._headers_and_schedule("invalid")
        original_mon_focus = saved[0]["focus"]

        invalid_exercises = [
            ("sets_zero", {"name": "Squat", "sets": 0, "reps": "12"}),
            ("sets_negative", {"name": "Squat", "sets": -1, "reps": "12"}),
            ("sets_over_max", {"name": "Squat", "sets": 11, "reps": "12"}),
            ("sets_bool", {"name": "Squat", "sets": True, "reps": "12"}),
            ("reps_zero_str", {"name": "Squat", "sets": 3, "reps": "0"}),
            ("reps_zero_int", {"name": "Squat", "sets": 3, "reps": 0}),
            ("reps_negative", {"name": "Squat", "sets": 3, "reps": "-5"}),
            ("reps_zero_sec", {"name": "Plank", "sets": 3, "reps": "0s"}),
            ("reps_over_max", {"name": "Squat", "sets": 3, "reps": "101"}),
            ("reps_non_numeric", {"name": "Squat", "sets": 3, "reps": "abc"}),
            ("hold_negative", {"name": "Squat", "sets": 3, "reps": "12", "hold_seconds": -1}),
            ("hold_over_max", {"name": "Squat", "sets": 3, "reps": "12", "hold_seconds": 181}),
            ("rest_below_min", {"name": "Squat", "sets": 3, "reps": "12", "rest_sec": 9}),
            ("rest_over_max", {"name": "Squat", "sets": 3, "reps": "12", "rest_sec": 301}),
        ]

        with patch.dict(auth.CURRENT_SESSION, {headers["X-FitSense-Session"]: email}), \
             patch.dict(planner.USER_SCHEDULES, {email: saved}):
            for label, ex in invalid_exercises:
                with self.subTest(case=label):
                    res = self.client.post(
                        "/api/planner/update-day",
                        json={
                            "day": "Thứ 2",
                            "focus": "Should Not Save",
                            "is_rest": False,
                            "exercises": [ex],
                        },
                        headers=headers,
                    )
                    self.assertEqual(res.status_code, 422, f"{label} got {res.status_code}: {res.text}")
                    self.assertEqual(planner.USER_SCHEDULES[email][0]["focus"], original_mon_focus)

    def test_accepts_valid_boundary_values_and_rest_day(self):
        email, headers, saved, auth, planner = self._headers_and_schedule("valid")

        with patch.dict(auth.CURRENT_SESSION, {headers["X-FitSense-Session"]: email}), \
             patch.dict(planner.USER_SCHEDULES, {email: saved}):
            res = self.client.post(
                "/api/planner/update-day",
                json={
                    "day": "Thứ 2",
                    "focus": "Boundary Check",
                    "is_rest": False,
                    "exercises": [
                        {
                            "name": "Squat thể dục",
                            "sets": 1,
                            "reps": "1",
                            "hold_seconds": 0,
                            "rest_sec": 10,
                        },
                        {
                            "name": "Hít đất chuẩn",
                            "sets": 10,
                            "reps": 100,
                            "hold_seconds": 180,
                            "rest_sec": 300,
                        },
                        {
                            "name": "Plank cơ bản",
                            "sets": 3,
                            "reps": "45S",
                        },
                    ],
                },
                headers=headers,
            )
            self.assertEqual(res.status_code, 200, res.text)
            day_exercises = res.json()["day_data"]["exercises"]
            self.assertEqual(day_exercises[0]["sets"], 1)
            self.assertEqual(day_exercises[0]["reps"], "1")
            self.assertEqual(day_exercises[0]["hold_seconds"], 0)
            self.assertEqual(day_exercises[0]["rest_sec"], 10)
            self.assertEqual(day_exercises[1]["sets"], 10)
            self.assertEqual(day_exercises[1]["reps"], 100)
            self.assertEqual(day_exercises[1]["hold_seconds"], 180)
            self.assertEqual(day_exercises[1]["rest_sec"], 300)
            self.assertEqual(day_exercises[2]["reps"], "45s")
            self.assertEqual(day_exercises[2]["hold_seconds"], 0)
            self.assertEqual(day_exercises[2]["rest_sec"], 60)

            res_rest = self.client.post(
                "/api/planner/update-day",
                json={
                    "day": "Thứ 3",
                    "focus": "Nghỉ phục hồi",
                    "is_rest": True,
                    "exercises": [],
                },
                headers=headers,
            )
            self.assertEqual(res_rest.status_code, 200, res_rest.text)
            self.assertTrue(res_rest.json()["day_data"]["is_rest"])
            self.assertEqual(res_rest.json()["day_data"]["exercises"], [])

    def test_update_day_normalizes_equipment_muscles_and_realign_respects_equipment(self):
        import tempfile
        from pathlib import Path
        from backend import weekly_action_storage
        from src import profile as profile_mod

        email, headers, saved, auth, planner = self._headers_and_schedule("sync-norm")
        token = headers["X-FitSense-Session"]

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            with patch.object(weekly_action_storage, "STORE", tmp_path / "plans"), \
                 patch.object(profile_mod, "PROFILE_DIR", tmp_path / "profiles"), \
                 patch.dict(auth.SESSION_TOKENS, {token: {"user_email": email, "is_logged_in": True}}), \
                 patch.dict(planner.USER_SCHEDULES, {email: saved}):
                from datetime import date
                from src.adaptive_weekly_plan import DAYS
                today_name = DAYS[date.today().weekday()]
                res_upd = self.client.post(
                    "/api/planner/update-day",
                    json={
                        "day": today_name,
                        "focus": "Custom Sync Focus",
                        "is_rest": False,
                        "exercises": [
                            {
                                "id": "push_up",
                                "name": "Hít đất chuẩn",
                                "sets": 2,
                                "reps": "5",
                                "rest_sec": 60,
                                "primary_muscle": "Ngực",
                                "secondary_muscle": "triceps",
                                "equipment": [],
                            }
                        ],
                    },
                    headers=headers,
                )
                self.assertEqual(res_upd.status_code, 200, res_upd.text)
                norm_ex = res_upd.json()["day_data"]["exercises"][0]
                self.assertEqual(norm_ex["equipment"], "Bodyweight")
                self.assertEqual(norm_ex["secondary_muscle"], "Tay sau")

                res_start = self.client.post(
                    "/api/planner/start-day-workout",
                    json={"source_day": today_name, "use_ai": False},
                    headers=headers,
                )
                self.assertEqual(res_start.status_code, 200, res_start.text)
                active_ex = res_start.json()["active_workout"]["exercises"][0]
                self.assertEqual(active_ex["id"], "push_up")
                self.assertEqual(active_ex["sets"], 2)
                self.assertEqual(active_ex["reps"], "5")

                # Realign with knee restriction + Bodyweight-only equipment should not pick mat/chair/band exercises
                res_prof = self.client.put(
                    "/api/profile",
                    json={
                        "name": "Sync Tester",
                        "email": email,
                        "age": 24,
                        "gender": "Nam",
                        "height_cm": 172.0,
                        "weight_kg": 66.0,
                        "days_per_week": 4,
                        "session_duration_minutes": 45,
                        "goal": "Tăng cơ & Sức mạnh",
                        "fitness_level": "Beginner (Người mới bắt đầu)",
                        "environment": "Tại nhà (Home Workout)",
                        "restrictions": ["Khớp gối yếu (Tránh Squat quá sâu, Jumping)"],
                        "equipment": ["Không có dụng cụ (Chỉ tập Bodyweight)"],
                    },
                    headers=headers,
                )
                self.assertEqual(res_prof.status_code, 200, res_prof.text)
                res_week = self.client.get("/api/planner/week", headers=headers).json()["schedule"]
                from src.exercise_library import load_catalog
                catalog_by_id = {c["id"]: c for c in load_catalog()}
                for day in res_week:
                    for ex in day.get("exercises", []):
                        cat = catalog_by_id.get(ex.get("id"))
                        if cat and "knee" in cat.get("avoid_if", []):
                            self.fail(f"Unsafe knee exercise remained after realign: {ex}")
                        if "Thay thế" in (ex.get("substitute") or "") and cat:
                            self.assertEqual(cat.get("equipment", []), [])


if __name__ == "__main__":
    unittest.main()
